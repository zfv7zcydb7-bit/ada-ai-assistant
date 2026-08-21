"""edge-tts 朗讀：按真實音訊能量驅動光團，並用時長等待播完。"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import traceback
from collections.abc import Callable

import edge_tts
import numpy as np
import pygame

from . import config

EnergyCb = Callable[[float], None]
_SSML_UNSAFE = re.compile(r"[&<>]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_TTS_MARK = re.compile(r"[\"'“”‘’「」『』（）()\[\]【】《》<>*_`#~|\\/@^•·…]+")
_TTS_DASH = re.compile(r"[-–—/]+")
_TTS_PAUSE = re.compile(r"[，,、;；:：]+")
_TTS_END = re.compile(r"[!！?？]+")
_TTS_MULTI_DOT = re.compile(r"[.．]{2,}")
_TTS_LOOSE_DOT = re.compile(r"(?<!\d)[.．](?!\d)")


def _mp3_duration_s(path: str) -> float:
    try:
        from mutagen.mp3 import MP3

        return max(0.2, float(MP3(path).info.length))
    except Exception:
        return max(0.5, os.path.getsize(path) * 8 / 32000)


def _pcm_envelope(path: str, hop_s: float = 0.04) -> tuple[np.ndarray, float] | None:
    """嘗試解出 PCM，回傳 (每 hop 正規化 RMS, hop 秒)。失敗則 None。"""
    try:
        snd = pygame.mixer.Sound(path)
    except Exception:
        return None
    try:
        arr = pygame.sndarray.array(snd)
    except Exception:
        return None
    if arr.ndim > 1:
        mono = arr.astype(np.float32).mean(axis=1)
    else:
        mono = arr.astype(np.float32)
    if mono.size < 32:
        return None
    init = pygame.mixer.get_init()
    sr = int(init[0]) if init else 22050
    hop = max(64, int(sr * hop_s))
    n = max(1, mono.size // hop)
    env = np.zeros(n, dtype=np.float32)
    for i in range(n):
        seg = mono[i * hop : (i + 1) * hop]
        env[i] = float(np.sqrt(np.mean(seg * seg)))
    peak = float(np.percentile(env, 95)) + 1e-6
    env = np.clip(env / peak, 0.0, 1.0)
    # 語音感：抬高中段對比
    env = np.power(env, 0.75)
    return env, hop / sr


class Mouth:
    def __init__(self):
        if not pygame.mixer.get_init():
            pygame.mixer.init(frequency=22050, size=-16, channels=2, buffer=512)
        self._lock = threading.Lock()
        self._last_synth = 0.0
        self._cancel = threading.Event()
        self._sapi_proc = None

    def voice_for(self, lang: str | None) -> str:
        key = (lang or config.DEFAULT_LANG).lower()
        if key in {"zh", "zh-cn", "zh-hans", "cmn", "mandarin", "auto", "yue-hans"}:
            key = "yue"
        return config.VOICES.get(key, config.VOICES[config.DEFAULT_LANG])

    def _voices_for(self, lang: str | None) -> list[str]:
        key = (lang or config.DEFAULT_LANG).lower()
        if key in {"zh", "zh-cn", "zh-hans", "cmn", "mandarin", "auto", "yue-hans"}:
            key = "yue"
        primary = config.VOICES.get(key, config.VOICES[config.DEFAULT_LANG])
        extras = list(getattr(config, "VOICE_FALLBACKS", {}).get(key, []))
        out: list[str] = []
        for name in [primary, *extras]:
            if name and name not in out:
                out.append(name)
        return out

    def _prepare(self, text: str) -> str:
        """朗讀用：標點改做停頓，唔好讀出逗號句號問號。"""
        text = _CTRL.sub("", text or "")
        text = text.replace("&", "同").replace("<", " ").replace(">", " ")
        text = re.sub(r"https?://\S+", "連結", text)
        text = _TTS_END.sub("。", text)
        text = _TTS_MULTI_DOT.sub("。", text)
        text = _TTS_PAUSE.sub(" ", text)
        text = _TTS_LOOSE_DOT.sub(" ", text)
        text = _TTS_MARK.sub(" ", text)
        text = _TTS_DASH.sub(" ", text)
        text = text.replace("%", " percent ").replace("％", " percent ")
        text = re.sub(r"。{2,}", "。", text)
        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"\s*。\s*", "。", text).strip(" 。")
        if _SSML_UNSAFE.search(text):
            text = text.replace("&", "同")
        return text[:1800]

    async def _synth(self, text: str, voice: str, path: str, *, rate: str = "+8%") -> None:
        pitch = str(getattr(config, "VOICE_PITCH", "-6Hz") or "-6Hz")
        await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(path)

    def _sleep_or_cancel(self, sec: float) -> bool:
        end = time.monotonic() + max(0.0, float(sec))
        while time.monotonic() < end:
            if self._cancel.is_set():
                return True
            time.sleep(min(0.05, end - time.monotonic()))
        return self._cancel.is_set()

    def _synth_blocking(self, text: str, voice: str, path: str) -> None:
        gap = 0.28 - (time.monotonic() - self._last_synth)
        if gap > 0 and self._sleep_or_cancel(gap):
            raise RuntimeError("tts-cancel")
        last_exc: Exception | None = None
        preferred = str(getattr(config, "VOICE_RATE", "-8%") or "-8%")
        for attempt in range(2):
            if self._cancel.is_set():
                raise RuntimeError("tts-cancel")
            try:
                rate = preferred if attempt == 0 else "+0%"
                asyncio.run(self._synth(text, voice, path, rate=rate))
                self._last_synth = time.monotonic()
                if os.path.getsize(path) >= 200:
                    return
                last_exc = RuntimeError("合成檔太細")
            except Exception as extra:
                last_exc = extra
                self._last_synth = time.monotonic()
                if self._cancel.is_set() or str(extra) == "tts-cancel":
                    raise RuntimeError("tts-cancel")
                if self._sleep_or_cancel(0.4 * (attempt + 1)):
                    raise RuntimeError("tts-cancel")
        if last_exc:
            raise last_exc

    def _sapi_speak(self, text: str) -> bool:
        """Edge TTS 全滅時用 Windows 系統朗讀，避免完全無聲。"""
        if os.name != "nt" or not text or self._cancel.is_set():
            return False
        try:
            payload = json.dumps(text, ensure_ascii=False)
            cmd = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female) } catch {}; "
                f"$s.Speak({payload})"
            )
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-STA", "-Command", cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._sapi_proc = proc
            while proc.poll() is None:
                if self._cancel.is_set():
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    return False
                time.sleep(0.05)
            return proc.returncode == 0
        except Exception as extra:
            print(f"[mouth] 系統朗讀亦失敗：{extra}")
            return False
        finally:
            self._sapi_proc = None

    def speak(
        self,
        text: str,
        lang: str | None = None,
        *,
        on_energy: EnergyCb | None = None,
    ) -> None:
        text = self._prepare(text)
        if not text or self._cancel.is_set():
            return
        with self._lock:
            if self._cancel.is_set():
                return
            voices = self._voices_for(lang)
            fd, path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            played = False
            try:
                last_exc: Exception | None = None
                for voice in voices:
                    if self._cancel.is_set():
                        return
                    try:
                        self._synth_blocking(text, voice, path)
                        if self._cancel.is_set():
                            return
                        if os.path.getsize(path) < 200:
                            continue
                        self._play(path, on_energy=on_energy)
                        played = True
                        break
                    except Exception as extra:
                        last_exc = extra
                        if str(extra) == "tts-cancel" or self._cancel.is_set():
                            return
                        print(f"[mouth] {voice} 失敗，試下一個聲：{extra}")
                if not played and not self._cancel.is_set():
                    print(f"[mouth] Edge TTS 朗讀失敗：{last_exc}")
                    self._sapi_speak(text)
            finally:
                if on_energy:
                    try:
                        on_energy(0.0)
                    except Exception:
                        pass
                for _ in range(30):
                    try:
                        os.remove(path)
                        break
                    except OSError:
                        time.sleep(0.05)

    def _play(self, path: str, *, on_energy: EnergyCb | None = None) -> None:
        duration = _mp3_duration_s(path)
        envelope = _pcm_envelope(path) if on_energy else None

        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=22050, size=-16, channels=2, buffer=512)

            # 優先用 Sound：方便跟能量；失敗就退回 music
            used_sound = False
            channel = None
            try:
                snd = pygame.mixer.Sound(path)
                if pygame.mixer.music.get_busy():
                    pygame.mixer.music.stop()
                channel = snd.play()
                used_sound = channel is not None
            except Exception:
                used_sound = False

            if not used_sound:
                if pygame.mixer.music.get_busy():
                    pygame.mixer.music.stop()
                    time.sleep(0.05)
                pygame.mixer.music.load(path)
                pygame.mixer.music.play()

            t0 = time.time()
            deadline = t0 + duration + 0.25
            while time.time() < deadline:
                if self._cancel.is_set():
                    break
                if on_energy:
                    elapsed = time.time() - t0
                    if envelope is not None:
                        env, hop_s = envelope
                        idx = int(elapsed / hop_s)
                        if 0 <= idx < len(env):
                            e = float(env[idx])
                        else:
                            e = 0.0
                    else:
                        # 無 PCM：用柔和假包絡，仍跟播放進度
                        e = 0.35 + 0.35 * abs(np.sin(elapsed * 9.0)) * (
                            0.6 + 0.4 * abs(np.sin(elapsed * 2.3))
                        )
                    try:
                        on_energy(min(1.0, 0.15 + 0.85 * e))
                    except Exception:
                        pass

                busy = False
                if used_sound and channel is not None:
                    busy = bool(channel.get_busy())
                else:
                    busy = bool(pygame.mixer.music.get_busy())
                if not busy and time.time() > t0 + 0.15:
                    # Sound 完咗就走；music 可能假完，靠 deadline
                    if used_sound:
                        break
                pygame.time.wait(30)

            if used_sound and channel is not None and channel.get_busy():
                channel.stop()
            if pygame.mixer.music.get_busy():
                pygame.mixer.music.stop()
        except Exception as extra:
            print(f"[mouth] 播放失敗：{extra}")
            traceback.print_exc()
        finally:
            try:
                pygame.mixer.music.unload()
            except Exception:
                pass

    def stop(self) -> None:
        """即時停口：打斷而家呢句，唔好等到播完。"""
        self._cancel.set()
        try:
            if pygame.mixer.get_init():
                pygame.mixer.stop()
                if pygame.mixer.music.get_busy():
                    pygame.mixer.music.stop()
        except Exception:
            pass
        proc = self._sapi_proc
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass

    def resume(self) -> None:
        """解除打斷，下一句可以即刻播。"""
        self._cancel.clear()
