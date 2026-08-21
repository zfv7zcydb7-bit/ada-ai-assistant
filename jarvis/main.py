"""Ada AI Assistant — 三語語音管家。

用法：
    python -m jarvis.main              # 語音 + 藍色光團
    python -m jarvis.main --no-orb     # 語音，無桌面光團
    python -m jarvis.main --text       # 文字模式
    python -m jarvis.main --mute       # 語音但不朗讀
    python -m jarvis.main --google-login  # 授權 Gmail／行事曆（瀏覽器）
"""

from __future__ import annotations

import sys

from . import config

try:
    import ctypes

    ctypes.windll.kernel32.SetConsoleTitleW(
        str(getattr(config, "ASSISTANT_APP_NAME", "Ada AI Assistant"))
    )
except Exception:
    pass

# 授權唔使載入咪高峰／光團套件；系統 Python 都唔會卡喺 sounddevice
if "--google-login" in sys.argv:
    from .google_brief import login_cli

    raise SystemExit(login_cli())

import faulthandler
import os
import queue
import re
import socket
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import numpy as np
import sounddevice as sd

from .actions import extract_links, wants_open
from .heartbeat import HeartbeatService
from .panel import PanelBridge
from .phrases import (
    is_filler,
    is_no,
    is_wake_only,
    is_wake_text,
    is_yes,
    looks_uncertain,
    normalize_asr,
    strip_wake_prefix,
)

CRASH_LOG = Path(config.BASE_DIR) / "jarvis_crash.log"
CJK_RE = re.compile(r"[一-鿿]")


def reply_lang(text: str, asr_lang: str | None = None) -> str:
    """預設粵語。只有整句英文先用英文；唔跟 ASR 標成普通話。"""
    t = text or ""
    cjk = len(CJK_RE.findall(t))
    latin = len(re.findall(r"[A-Za-z]", t))
    if cjk == 0 and latin >= 6:
        return "en"
    if cjk == 0 and latin >= 3 and (asr_lang or "").lower() in {"en", "eng", "english"}:
        return "en"
    return "yue"


def guess_lang(text: str) -> str:
    return reply_lang(text)


def acquire_single_instance() -> socket.socket:
    """佔用本地埠；已有實例則直接退出，避免叠聲。"""
    from .heartbeat import ensure_state_dir, write_heartbeat

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", config.INSTANCE_PORT))
        sock.listen(1)
    except OSError:
        sock.close()
        print(
            f"[Ada] 已有另一個 Ada 喺度跑（埠 {config.INSTANCE_PORT}）。"
            "請先關閉舊進程再開，否則會叠聲。"
        )
        raise SystemExit(1)
    try:
        from .corp import apply_corp_tls

        apply_corp_tls()
    except Exception:
        pass
    # 寫 PID，畀 health／啟動腳本可靠辨識（唔單靠 TCP connect）
    ensure_state_dir()
    pid_path = ensure_state_dir() / "jarvis.pid"
    pid_path.write_text(str(os.getpid()), encoding="utf-8")
    try:
        write_heartbeat(state="starting", model="", provider="")
    except Exception:
        pass
    return sock


def drain_queue(q: queue.Queue) -> None:
    while True:
        try:
            q.get_nowait()
        except queue.Empty:
            break


class _CrashLogFilter:
    """faulthandler 會把 Outlook RPC_E_CALL_REJECTED（0x80010001）當 fatal 寫入，
    其實 COM 已拒絕、行程繼續。濾走以免 steward／health 當近期 crash。"""

    _SKIP_MARKERS = ("0x80010001", "RPC_E_CALL_REJECTED")

    def __init__(self, raw) -> None:
        self._raw = raw
        self._buf = ""

    def write(self, data) -> int:
        if isinstance(data, bytes):
            data = data.decode("utf-8", errors="replace")
        text = str(data)
        self._buf += text
        if "\n" not in self._buf and len(self._buf) < 8000:
            return len(text)
        return self._flush(force=False)

    def _flush(self, *, force: bool) -> int:
        if not self._buf:
            return 0
        keep = True
        blob = self._buf
        if any(m in blob for m in self._SKIP_MARKERS):
            keep = False
        # 成段 dump 未完就等（Windows fatal exception 後面跟多條 thread）
        if not force and blob.startswith("Windows fatal exception") and "Current thread" not in blob:
            if len(blob) < 24000:
                return 0
        n = len(self._buf)
        if keep:
            try:
                self._raw.write(self._buf)
                self._raw.flush()
            except Exception:
                pass
        self._buf = ""
        return n

    def flush(self) -> None:
        self._flush(force=True)
        try:
            self._raw.flush()
        except Exception:
            pass

    def fileno(self) -> int:
        return self._raw.fileno()

    def close(self) -> None:
        self.flush()
        try:
            self._raw.close()
        except Exception:
            pass


def log_crash(where: str, exc: BaseException | None = None) -> None:
    try:
        with CRASH_LOG.open("a", encoding="utf-8") as f:
            f.write(f"\n---- {time.strftime('%Y-%m-%d %H:%M:%S')} [{where}] ----\n")
            if exc is not None:
                traceback.print_exception(type(exc), exc, exc.__traceback__, file=f)
            else:
                f.write("(no exception object)\n")
    except Exception:
        pass
    if exc is not None:
        print(f"[Ada] {where}: {exc}")
        traceback.print_exc()


class PresenceBridge:
    def __init__(self):
        self._orb = None
        self._lock = threading.Lock()

    def bind(self, orb) -> None:
        with self._lock:
            self._orb = orb

    def set(self, state: str, energy: float = 0.0) -> None:
        with self._lock:
            orb = self._orb
        if orb is not None:
            orb.set_presence(state, energy)


class Jarvis:
    def __init__(
        self,
        voice: bool = True,
        mute: bool = False,
        presence: PresenceBridge | None = None,
        panel: PanelBridge | None = None,
    ):
        from .brain import Brain

        self.brain = Brain()
        self.presence = presence or PresenceBridge()
        self.panel = panel or PanelBridge()
        self.wake = None
        self.ears = None
        self.mouth = None
        self.heartbeat = HeartbeatService(
            model=self.brain.model,
            provider=self.brain.provider,
        )
        self.heartbeat.start()
        self.reminders: queue.Queue = queue.Queue()
        from .calendar_watch import MeetingWatcher
        from .notify_watch import NotifyWatcher

        self.meetings = MeetingWatcher(self.reminders)
        self.meetings.start()
        self.notify = NotifyWatcher(self.reminders)
        self.notify.start()
        from .evolve import EvolveWatcher

        self.evolve = EvolveWatcher(self.reminders)
        self.evolve.start()
        try:
            from .steward import StewardWatcher

            self.steward = StewardWatcher(self.reminders)
            self.steward.start()
        except Exception as exc:
            print(f"[steward] 啟動失敗：{exc}")
            self.steward = None
        self.graph = None
        try:
            from .graph_ui import GraphServer

            self.graph = GraphServer()
            self.graph.start()
        except Exception as exc:
            print(f"[graph] 啟動失敗：{exc}")
        try:
            from .chat_log import prune_old

            prune_old(force=True)
        except Exception:
            pass
        self.telegram = None
        try:
            from .telegram_remote import TelegramWatcher, enabled as tg_enabled

            if tg_enabled():

                def _tg_handle(text: str) -> str:
                    from .tools import try_local
                    from .brain import FULL_BRAIN_RE

                    local = (
                        None
                        if FULL_BRAIN_RE.search(text or "")
                        else try_local(text, history=getattr(self.brain, "history", None))
                    )
                    if local and local.handled:
                        if local.refresh_memory:
                            try:
                                self.brain.refresh_memory()
                            except Exception:
                                pass
                        try:
                            self.brain.sync_mode()
                        except Exception:
                            pass
                        return local.spoken
                    try:
                        self.brain.sync_mode()
                    except Exception:
                        pass
                    return self.brain.think(text)

                self.telegram = TelegramWatcher(_tg_handle)
                self.telegram.start()
        except Exception as exc:
            print(f"[telegram] 啟動失敗：{exc}")
        self._pending_reminder = None
        if voice:
            from .ears import Ears
            from .wake import WakeListener

            try:
                self.wake = WakeListener()
            except Exception as exc:
                print(f"[wake] 啟動失敗（仍可用粵語短語喚醒）：{exc}")

                class _NoWake:
                    def score(self, frame):
                        return 0.0

                    def reset(self):
                        pass

                self.wake = _NoWake()
            try:
                self.ears = Ears()
            except Exception as exc:
                print(f"[ears] 啟動失敗（語音聽寫暫不可用，圖譜／文字仍可用）：{exc}")
                self.ears = None
        if voice:
            try:
                from .mouth import Mouth

                self.mouth = Mouth()
            except Exception as exc:
                print(f"[mouth] 啟動失敗（靜音文字模式仍可用）：{exc}")
                self.mouth = None
        from .voice_prefs import is_muted, register_listener, set_muted

        self.tts_muted = bool(mute) or is_muted()
        if mute:
            set_muted(True)
        register_listener(self._on_mute_pref)
        if self.tts_muted:
            print("[Ada] 靜音模式：文字照出，唔播讀。光球右鍵或 HUD「播讀／靜音」可切換。")

    def _on_mute_pref(self, on: bool) -> None:
        self.tts_muted = bool(on)
        mouth = getattr(self, "mouth", None)
        if mouth is not None:
            try:
                if on:
                    mouth.stop()
                else:
                    mouth.resume()
            except Exception:
                pass
        orb = getattr(self.presence, "_orb", None)
        if orb is not None:
            try:
                orb.set_muted(self.tts_muted)
            except Exception:
                pass

    def _set(self, state: str, energy: float = 0.0) -> None:
        self.presence.set(state, energy)
        if getattr(self, "heartbeat", None) is not None:
            self.heartbeat.set_state(state)
        try:
            from .graph_bridge import pulse_state

            pulse_state(state)
        except Exception:
            pass

    def _speak_energy(self, energy: float) -> None:
        self.presence.set("speaking", energy)
        if getattr(self, "heartbeat", None) is not None:
            self.heartbeat.set_state("speaking")

    def _say(self, text: str, lang: str = "yue") -> None:
        print(f"[Ada] {text}")
        try:
            from .chat_log import append as chat_append

            chat_append("Ada", text)
        except Exception:
            pass
        if self.mouth and not getattr(self, "tts_muted", False):
            self._set("speaking", 0.35)
            try:
                self.mouth.speak(text, lang, on_energy=self._speak_energy)
            except Exception as exc:
                print(f"[mouth] {exc}")
        self._set("idle")

    def _handle_reminder_yes(self, remind) -> None:
        kind = getattr(remind, "kind", "") or ""
        payload = getattr(remind, "payload", {}) or {}
        if kind == "whatsapp":
            from .whatsapp import open_app

            r = open_app()
            self._say(r.spoken, "yue")
            return
        if kind == "outlook_mail":
            from .outlook import handle_mail_yes

            self._say(handle_mail_yes(payload), "yue")
            return
        self._say("好。", "yue")

    def _capture_utterance(
        self,
        frames: queue.Queue,
        *,
        prompt: str | None = None,
        max_wait_s: float | None = None,
        min_utterance_s: float | None = None,
    ) -> np.ndarray | None:
        """等你開口 → 錄到靜音。用於喚醒後聽指令／確認答覆。"""
        if prompt:
            self._say(prompt)
            drain_queue(frames)
            time.sleep(0.15)
            drain_queue(frames)

        frame_s = config.FRAME_SAMPLES / config.SAMPLE_RATE
        max_wait_s = max_wait_s or config.LISTEN_TIMEOUT_S
        min_utterance_s = (
            config.MIN_UTTERANCE_S if min_utterance_s is None else min_utterance_s
        )
        preroll_n = max(1, int(getattr(config, "PREROLL_S", 0.4) / frame_s))
        preroll: deque[np.ndarray] = deque(maxlen=preroll_n)
        recording: list[np.ndarray] = []
        silence_s = 0.0
        wait_s = 0.0
        opened = False
        self._set("listening", 0.4)

        while True:
            frame = frames.get()
            rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
            if not opened:
                preroll.append(frame)
                wait_s += frame_s
                if rms >= config.SPEECH_RMS:
                    opened = True
                    silence_s = 0.0
                    recording = list(preroll)
                elif wait_s >= max_wait_s:
                    self._set("idle")
                    return None
                continue

            recording.append(frame)
            silence_s = config.silence_accum(rms, silence_s, frame_s)
            duration_s = len(recording) * frame_s
            hold = config.silence_hold_s(duration_s, short=(min_utterance_s < 0.4))
            if silence_s >= hold or duration_s >= config.MAX_UTTERANCE_S:
                self._set("idle")
                if duration_s < min_utterance_s:
                    return None
                return np.concatenate(recording).astype(np.float32) / 32768.0

    def _confirm(self, frames: queue.Queue, question: str, lang: str = "yue") -> bool | None:
        """True=係／False=唔好／None=聽唔清。短答「係」用更短最短時長。"""
        audio = self._capture_utterance(
            frames,
            prompt=question,
            max_wait_s=7.0,
            min_utterance_s=0.18,
        )
        if audio is None:
            return None
        text, _ = self.ears.transcribe(audio, fast=True)
        text = normalize_asr(text)
        print(f"[你·確認] {text!r}")
        if is_yes(text):
            return True
        if is_no(text):
            return False
        return None

    def _confirm_cloud(
        self, frames: queue.Queue | str, question: str, lang: str
    ) -> bool | None:
        """雲端確認；聽唔清會再問一次。"""
        if frames == "text":
            return self._confirm_text(question)
        if not self.mouth or not isinstance(frames, queue.Queue):
            return None
        ans = self._confirm(frames, question, lang)
        if ans is not None:
            return ans
        # 再問一次，避免短「係」被當靜音
        return self._confirm(
            frames,
            "聽唔清。要用 xAI 就講「好」，唔要用就講「唔好」。",
            lang,
        )

    def handle_utterance(self, audio: np.ndarray, frames: queue.Queue | None = None) -> bool:
        """處理一句語音。回傳 True = 要繼續聽補充（唔好即刻返待命）。"""
        text, asr_lang = self.ears.transcribe(audio)
        text = normalize_asr(text)
        if is_filler(text):
            print(f"[Ada] 聽唔到問題（識別到：{text!r}）")
            self._set("idle")
            return False

        # 「喂 Jarvis 今日新聞」一氣呵成
        if is_wake_text(text) and not is_wake_only(text):
            text = strip_wake_prefix(text)

        lang = reply_lang(text, asr_lang)
        print(f"[你] ({lang}) {text}")
        try:
            from .chat_log import append as chat_append

            chat_append("user", text, meta=lang)
        except Exception:
            pass

        from .memory import capture_profile, is_memory_command

        if not is_memory_command(text):
            if capture_profile(text):
                self.brain.refresh_memory()

        from .tools import try_local
        from .cursor_bridge import handoff_to_cursor, is_cursor_handoff
        from .brain import FULL_BRAIN_RE

        hist = getattr(self.brain, "history", None)
        # 「用完整 Grok／深度思考」跳過本機捷徑，直接交俾 Grok Build CLI
        local = None if FULL_BRAIN_RE.search(text or "") else try_local(text, history=hist)
        if local and local.handled:
            if getattr(local, "refresh_memory", False):
                self.brain.refresh_memory()
            print(f"[tools] {local.spoken}")
            self._say(local.spoken, lang)
            try:
                from .auto_act import present as auto_present

                auto_present(text, local.spoken, panel=self.panel)
            except Exception as exc:
                print(f"[auto] {exc}")
            if local.followup:
                self._set("listening", 0.45)
            return local.followup

        if is_cursor_handoff(text):
            q = "要我喺 Cursor 打開呢個任務？講「好」或者「唔好」。"
            if frames == "text":
                ans = self._confirm_text(q)
            elif frames is not None:
                ans = self._confirm_cloud(frames, q, lang)
            else:
                ans = True
            if ans is True:
                result = handoff_to_cursor(text)
                print(f"[handoff] {result.spoken}")
                self._say(result.spoken, lang)
                return False
            self._say("好，唔交俾 Cursor。", lang)
            return False

        # ASR 不穩 → 覆述確認（本地，唔使 Grok）
        if config.CONFIRM_ASR and looks_uncertain(text) and frames is not None and self.mouth:
            ans = self._confirm(frames, f"我聽成「{text}」，啱唔啱？講係或者唔好。", lang)
            if ans is False or ans is None:
                self._say("好，請再講一次你的問題。", lang)
                retry = self._capture_utterance(frames, max_wait_s=8.0, min_utterance_s=0.35)
                if retry is None:
                    self._say("冇聽到，稍後再試啦。", lang)
                    return False
                text2, lang2 = self.ears.transcribe(retry)
                text = normalize_asr(text2)
                if is_filler(text):
                    self._say("仍然聽唔清楚，下次再試。", lang)
                    return False
                lang = reply_lang(text, lang2)
                print(f"[你·重講] ({lang}) {text}")

        self._set("thinking", 0.7)
        return self._reply(text, lang, frames=frames)

    def _speak_stream(self, sentences, lang: str, *, label: str = "Ada") -> list[str]:
        """邊收到完整句子邊朗讀；太長就停口，等總結頁。"""
        from .brain import for_speech

        parts: list[str] = []
        live_chars = 0
        long_cut = False
        cap = int(getattr(config, "STREAM_SPEECH_MAX_CHARS", 280) or 280)
        for sentence in sentences:
            s = for_speech(sentence)
            if not s:
                continue
            parts.append(s)
            prefix = f"[{label}] " if len(parts) == 1 else ""
            print(f"{prefix}{s}", end="", flush=True)
            if long_cut:
                continue
            if self.mouth and not getattr(self, "tts_muted", False) and getattr(
                config, "STREAM_SPEECH", True
            ):
                if live_chars > 0 and live_chars + len(s) > cap:
                    long_cut = True
                    print(
                        "\n[Ada] 內容偏長，之後寫總結頁，唔再逐句朗讀。",
                        flush=True,
                    )
                    continue
                self._set("speaking", 0.25)
                try:
                    self.mouth.speak(s, lang, on_energy=self._speak_energy)
                except Exception as extra:
                    print(f"\n[mouth] {extra}")
                self._set("thinking", 0.55)
                live_chars += len(s)
        if parts:
            print()
            try:
                from .chat_log import append as chat_append

                raw = (getattr(self.brain, "last_raw_reply", "") or "").strip()
                chat_append("Ada", raw or "\n".join(parts), meta=label)
            except Exception:
                pass
        self._stream_muted = long_cut
        return parts

    def _reply(self, text: str, lang: str, frames: queue.Queue | str | None = None) -> bool:
        """可選：升級雲端前先確認 → 彈窗 → 朗讀。
        回傳 True = 回覆喺度問補充，應繼續聽（約 FOLLOWUP_TIMEOUT_S）。
        """
        from .brain import SEARCH_RE, FORCE_LOCAL_RE, for_speech, looks_incapable, route, wants_followup, wants_xai
        from .tools import is_local_task, try_local

        force_local = False
        backend, need_search = route(text)
        explicit_xai = wants_xai(text)
        cli_brain = self.brain.mode in {
            "grokcli",
            "grok-cli",
            "cli",
            "copilot",
            "copilotcli",
            "cursor",
            "cursorcli",
            "cursor-cli",
        }

        if (
            not cli_brain
            and backend == "grok"
            and self.mode_allows_cloud()
            and frames is not None
        ):
            if explicit_xai:
                print("[Ada] 句子已指定 xAI，直接使用 Grok")
            elif config.CONFIRM_CLOUD:
                intent = "上網搜尋最新資料" if need_search else "用雲端做深入分析"
                q = f"你係咪要我{intent}？要用 xAI 就講「好」，唔要用就講「唔好」。"
                ans = self._confirm_cloud(frames, q, lang)
                if ans is True:
                    print("[Ada] 已確認，使用 Grok")
                else:
                    force_local = True
                    if ans is False:
                        self._say("好，改用本地答你。", lang)
                    else:
                        self._say("聽唔清確認，改用本地答你。", lang)

        parts: list[str] = []
        try:
            parts = self._speak_stream(
                self.brain.think_stream(text, force_local=force_local), lang
            )
        except Exception as exc:
            print(f"\n[Ada] 生成失敗：{exc}")
            self._set("idle")
            return False

        if parts:
            print()
        else:
            print("[Ada] ……")
            self._set("idle")
            return False

        full = for_speech("".join(parts))
        raw = self.brain.last_raw_reply or full
        used_grok = cli_brain or (
            (not force_local) and backend == "grok" and self.mode_allows_cloud()
        )
        denied = bool(re.search(r"冇權限|没有权限|無權|无权|no permission", raw, re.I))
        if denied and not used_grok:
            retry = try_local(text)
            if retry:
                parts = [retry.spoken]
                raw = retry.spoken
                denied = False

        # 本地答完但承認做唔到 → 問一次要唔要 xAI（grokcli 底層唔使再問）
        if (
            (not used_grok)
            and (not cli_brain)
            and self.mode_allows_cloud()
            and frames is not None
            and looks_incapable(raw)
            and not explicit_xai
            and not FORCE_LOCAL_RE.search(text)
            and not is_local_task(text)
            and not denied
        ):
            print("[Ada] 本地似乎做唔到，詢問是否升級 xAI")
            ans = self._confirm_cloud(
                frames,
                "本地似乎做唔到你吩咐嘅事。係咪改用 xAI 再試？講「係」或者「唔好」。",
                lang,
            )
            if ans is True:
                print("[Ada] 用戶同意，改用 Grok 再答")
                hist = self.brain.history
                if hist and hist[-1].get("role") == "assistant":
                    hist.pop()
                if hist and hist[-1].get("role") == "user":
                    hist.pop()
                escalate_search = need_search or bool(SEARCH_RE.search(text)) or bool(
                    re.search(r"上網|搜尋|搜索|最新|新聞", raw)
                )
                parts = []
                try:
                    parts = self._speak_stream(
                        self.brain._stream_grok(text, search=escalate_search),
                        lang,
                        label="Ada·xAI",
                    )
                except Exception as exc:
                    print(f"\n[Ada] xAI 再試失敗：{exc}")
                    self._say("xAI 而家用唔到，稍後再試啦。", lang)
                    self._set("idle")
                    return False
                if not parts:
                    self._say("xAI 都答唔出，稍後再試啦。", lang)
                    self._set("idle")
                    return False
                print()
                full = for_speech("".join(parts))
                raw = self.brain.last_raw_reply or full
                used_grok = True
                need_search = escalate_search
            elif ans is False:
                self._say("好，維持本地結果。", lang)

        links = extract_links(raw)
        auto_open = True if links else wants_open(text)
        used_search = used_grok and (
            need_search or getattr(self.brain, "last_used_search", False)
        )
        app = getattr(config, "ASSISTANT_APP_NAME", "Ada AI Assistant")
        if used_search or auto_open or links:
            title = f"{app} · 搜尋" if used_search else f"{app} · 結果"
            self.panel.show(title, raw, links, auto_open=False)
            if links:
                print(f"[Ada] 連結已放入總結分頁（{min(5, len(links))} 個）")
        path = None
        try:
            from .auto_act import is_deep_report, present as auto_present, spoken_teaser

            path = auto_present(text, full, raw=raw, panel=self.panel)
            if path and (is_deep_report(text, raw) or getattr(self, "_stream_muted", False)):
                teaser = spoken_teaser(raw)
                if self.mouth:
                    self._say(teaser, lang)
                else:
                    print(f"[Ada] {teaser}")
        except Exception as exc:
            print(f"[auto] {exc}")

        # 串流模式已經邊諗邊講；長報告已改讀總結頁，唔好再全文朗讀
        if (
            self.mouth
            and not getattr(self, "tts_muted", False)
            and parts
            and not getattr(config, "STREAM_SPEECH", True)
            and not path
        ):
            self._set("speaking", 0.25)
            for chunk in parts:
                try:
                    self.mouth.speak(chunk, lang, on_energy=self._speak_energy)
                except Exception as exc:
                    print(f"[mouth] {exc}")

        await_more = wants_followup(raw)
        if await_more:
            print(f"[Ada] 等待補充（{config.FOLLOWUP_TIMEOUT_S:.0f}s）…")
            self._set("listening", 0.45)
        else:
            self._set("idle")
        try:
            from .cosmos import learn_turn

            learn_turn(text, raw or full)
        except Exception as exc:
            print(f"[cosmos] {exc}")
        try:
            from .graph_bridge import push_stream

            push_stream(user=text, body=raw or full, done=True)
        except Exception:
            pass
        return await_more

    def _dispatch_text(self, text: str, *, meta: str = "hud") -> None:
        """圖譜 HUD Ask：預設同 Grok Build CLI 一樣深度；短指令先走本機。"""
        from .memory import capture_profile, is_memory_command
        from .tools import is_hud_shortcut, try_local
        from .brain import FULL_BRAIN_RE
        from .chat_log import append as chat_append

        text = (text or "").strip()
        if not text:
            return
        lang = reply_lang(text)
        chat_append("user", text, meta=meta)
        try:
            from .graph_bridge import push_stream

            push_stream(user=text, body="", done=False)
        except Exception:
            pass
        if not is_memory_command(text):
            if capture_profile(text):
                self.brain.refresh_memory()
        local = (
            None
            if FULL_BRAIN_RE.search(text) or not is_hud_shortcut(text)
            else try_local(text, history=getattr(self.brain, "history", None))
        )
        if not (local and local.handled) and not FULL_BRAIN_RE.search(text):
            try:
                from .cookie import try_fast
                from .tools import ToolResult

                hit = try_fast(text)
                if hit:
                    local = ToolResult(hit)
            except Exception:
                pass
        if local and local.handled:
            if getattr(local, "refresh_memory", False):
                self.brain.refresh_memory()
            self._say(local.spoken, lang)
            try:
                from .graph_bridge import push_stream

                push_stream(user=text, body=local.spoken, done=True)
            except Exception:
                pass
            try:
                from .auto_act import present as auto_present

                auto_present(text, local.spoken, panel=self.panel)
            except Exception as exc:
                print(f"[auto] {exc}")
            try:
                from .cosmos import learn_turn
                from .tools import wants_resources, wants_time

                if not wants_time(text) and not wants_resources(text):
                    learn_turn(text, local.spoken)
            except Exception as exc:
                print(f"[cosmos] {exc}")
            return
        self._set("thinking", 0.7)
        self._reply(text, lang, frames="text")

    def mode_allows_cloud(self) -> bool:
        return self.brain.mode in {"hybrid", "grok"}

    def _confirm_text(self, question: str) -> bool | None:
        """文字模式確認。True/False/None。"""
        print(f"[Ada] {question}")
        try:
            ans = input("你(係/唔好): ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if is_yes(ans):
            return True
        if is_no(ans):
            return False
        return None

    def text_loop(self) -> None:
        print("[Ada] 文字模式，輸入 quit 離開")
        while True:
            try:
                text = input("你: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not text or text.lower() in {"quit", "exit"}:
                break
            from .memory import capture_profile, is_memory_command

            if not is_memory_command(text):
                if capture_profile(text):
                    self.brain.refresh_memory()
            self._set("thinking", 0.6)
            from .tools import try_local
            from .brain import FULL_BRAIN_RE
            from .cursor_bridge import handoff_to_cursor, is_cursor_handoff
            from .chat_log import append as chat_append

            chat_append("user", text, meta="text")
            local = (
                None
                if FULL_BRAIN_RE.search(text)
                else try_local(text, history=getattr(self.brain, "history", None))
            )
            if local and local.handled:
                if getattr(local, "refresh_memory", False):
                    self.brain.refresh_memory()
                print(f"[Ada] {local.spoken}")
                chat_append("tools", local.spoken)
                continue

            if is_cursor_handoff(text):
                ans = self._confirm_text("要我喺 Cursor 打開呢個任務？講好或者唔好。")
                if ans is True:
                    result = handoff_to_cursor(text)
                    print(f"[Ada] {result.spoken}")
                continue
            # 文字模式：雲端升級仍先問一次，慳 token
            self._reply(text, guess_lang(text), frames="text")

    def _to_float_audio(self, frames_int16: list[np.ndarray]) -> np.ndarray:
        return np.concatenate(frames_int16).astype(np.float32) / 32768.0

    def voice_loop(self) -> None:
        frames: queue.Queue[np.ndarray] = queue.Queue()

        def on_audio(indata, _frames, _time, status):
            frames.put(indata[:, 0].copy())

        standby_hint = "待命中…講「Hey Ada」「喂 Ada」或「Ada」喚醒"
        print(f"[Ada] {standby_hint}（{self.brain.provider} / {self.brain.model}）")
        if self.mouth:
            self._say(getattr(config, "BOOT_GREETING", "你好，我係 Ada。"), "yue")
        self._set("idle")

        recording: list[np.ndarray] = []
        silence_s = 0.0
        wait_s = 0.0
        skip_s = 0.0
        opened = False
        listening = False
        self._followup_listen = False
        frame_s = config.FRAME_SAMPLES / config.SAMPLE_RATE
        preroll_n = max(1, int(getattr(config, "PREROLL_S", 0.4) / frame_s))
        preroll: deque[np.ndarray] = deque(maxlen=preroll_n)
        ring_n = max(1, int(config.PHRASE_WAKE_SECONDS / frame_s))
        ring: list[np.ndarray] = []
        burst: list[np.ndarray] = []
        in_speech = False
        phrase_cooldown_until = 0.0

        with sd.InputStream(
            samplerate=config.SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=config.FRAME_SAMPLES,
            callback=on_audio,
        ):
            while True:
                frame = frames.get()

                # ---- 待命：Hey Jarvis（OWW）或 喂/Jarvis（短語 ASR）----
                if not listening:
                    ring.append(frame)
                    if len(ring) > ring_n:
                        ring = ring[-ring_n:]

                    score = self.wake.score(frame)
                    self._set("idle", min(0.35, score * 0.5))
                    if score >= config.WAKE_THRESHOLD:
                        print("[Ada] 喚醒！請講你的問題…")
                        self.wake.reset()
                        listening = True
                        self._followup_listen = False
                        recording = []
                        silence_s = 0.0
                        wait_s = 0.0
                        skip_s = 0.0
                        opened = False
                        in_speech = False
                        burst = []
                        drain_queue(frames)
                        self._set("listening", 0.4)
                        continue

                    try:
                        remind = self.reminders.get_nowait()
                    except queue.Empty:
                        remind = None
                    if remind is not None:
                        from .reminders import Reminder

                        if isinstance(remind, str):
                            remind = Reminder(spoken=remind)
                        self._say(remind.spoken, "yue")
                        drain_queue(frames)
                        self.wake.reset()
                        if remind.ask:
                            ans = self._confirm(frames, remind.ask, "yue")
                            if ans is True:
                                self._handle_reminder_yes(remind)
                            elif ans is False:
                                self._say("好，唔處理。", "yue")
                            else:
                                self._say("聽唔清，稍後再提你。", "yue")
                            drain_queue(frames)
                            self.wake.reset()
                        continue

                    try:
                        from .graph_bridge import poll_text

                        hud_q = poll_text()
                    except Exception:
                        hud_q = None
                    if hud_q:
                        print(f"[graph] HUD：{hud_q}")
                        self._dispatch_text(hud_q)
                        drain_queue(frames)
                        self.wake.reset()
                        continue

                    if not config.PHRASE_WAKE_ENABLED:
                        continue

                    rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
                    now = time.monotonic()
                    if rms >= config.SPEECH_RMS:
                        if not in_speech:
                            in_speech = True
                            burst = list(ring[-4:])  # 少少 pre-roll
                        burst.append(frame)
                        if len(burst) > int(16.0 / frame_s):
                            burst = burst[-int(16.0 / frame_s) :]
                        silence_s = 0.0
                    elif in_speech:
                        burst.append(frame)
                        silence_s += frame_s
                        if silence_s < getattr(config, "PHRASE_WAKE_SILENCE_S", 0.9):
                            continue
                        in_speech = False
                        duration_s = len(burst) * frame_s
                        paused_s = silence_s
                        if duration_s < 0.35 or now < phrase_cooldown_until:
                            burst = []
                            silence_s = 0.0
                            continue
                        audio = self._to_float_audio(burst)
                        kept_burst = burst
                        burst = []
                        silence_s = 0.0
                        try:
                            text, _ = self.ears.transcribe(audio, fast=True)
                        except Exception as exc:
                            print(f"[Ada] 喚醒 ASR 略過：{exc}")
                            continue
                        text = normalize_asr(text)
                        if not text or is_filler(text) or re.fullmatch(r"[.。…・·,，!！?？\s]+", text):
                            continue
                        print(f"[Ada] 喚醒候選：{text!r}")
                        phrase_cooldown_until = now + config.PHRASE_WAKE_COOLDOWN_S

                        if is_wake_only(text):
                            print("[Ada] 短語喚醒！請講你的問題…")
                            self.wake.reset()
                            listening = True
                            recording = []
                            wait_s = 0.0
                            skip_s = 0.0
                            opened = False
                            drain_queue(frames)
                            self._set("listening", 0.4)
                            continue

                        if is_wake_text(text):
                            cmd = strip_wake_prefix(text)
                            if cmd and not is_filler(cmd):
                                # 可能仲未講完：唔好即刻答，轉正式收音繼續錄
                                print(f"[Ada] 聽到指令，繼續聽完：{cmd}")
                                self.wake.reset()
                                listening = True
                                self._followup_listen = False
                                opened = True
                                recording = list(kept_burst)
                                silence_s = paused_s
                                wait_s = 0.0
                                skip_s = config.POST_WAKE_SKIP_S
                                in_speech = False
                                burst = []
                                self._set("listening", 0.5)
                                continue
                            print("[Ada] 短語喚醒！請講你的問題…")
                            self.wake.reset()
                            listening = True
                            recording = []
                            wait_s = 0.0
                            skip_s = 0.0
                            opened = False
                            drain_queue(frames)
                            self._set("listening", 0.4)
                        continue

                    continue

                # ---- 喚醒後：先跳過殘音，再等你開口 ----
                skip_s += frame_s
                if skip_s < config.POST_WAKE_SKIP_S:
                    continue

                listen_limit = (
                    config.FOLLOWUP_TIMEOUT_S
                    if getattr(self, "_followup_listen", False)
                    else config.LISTEN_TIMEOUT_S
                )
                rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
                if not opened:
                    preroll.append(frame)
                    wait_s += frame_s
                    self._set("listening", 0.25 + min(0.4, rms / 2000))
                    if rms >= config.SPEECH_RMS:
                        opened = True
                        silence_s = 0.0
                        recording = list(preroll)
                        print("[Ada] 收到，繼續講…")
                    elif wait_s >= listen_limit:
                        if getattr(self, "_followup_listen", False):
                            print("[Ada] 補充逾時，返回待命。")
                        else:
                            print("[Ada] 冇聽到問題，取消。")
                        listening = False
                        self._followup_listen = False
                        self._set("idle")
                        drain_queue(frames)
                        self.wake.reset()
                        print(f"[Ada] {standby_hint}")
                    continue

                # ---- 已開口：錄到靜音為止 ----
                recording.append(frame)
                energy = min(1.0, rms / max(config.SILENCE_RMS * 4, 1))
                self._set("listening", 0.35 + 0.65 * energy)
                silence_s = config.silence_accum(rms, silence_s, frame_s)
                duration_s = len(recording) * frame_s
                hold = config.silence_hold_s(duration_s)
                done = silence_s >= hold or duration_s >= config.MAX_UTTERANCE_S
                if not done:
                    continue

                print(f"[Ada] 講完（{duration_s:.1f}s，靜音 {silence_s:.1f}/{hold:.1f}）")

                audio = self._to_float_audio(recording)
                listening = False
                was_followup = getattr(self, "_followup_listen", False)
                self._followup_listen = False
                recording = []
                await_more = False
                if duration_s >= config.MIN_UTTERANCE_S:
                    try:
                        await_more = self.handle_utterance(audio, frames=frames)
                    except Exception as exc:
                        print(f"[Ada] 出錯：{exc}")
                        self._set("idle")
                else:
                    print("[Ada] 太短，當誤觸。")
                    if was_followup:
                        # 補充太短：再等一輪 followup，唔即刻死
                        await_more = True
                    else:
                        self._set("idle")

                drain_queue(frames)
                if self.wake:
                    self.wake.reset()
                time.sleep(config.POST_SPEECH_COOLDOWN_S)
                drain_queue(frames)
                if self.wake:
                    self.wake.reset()
                if await_more:
                    print(
                        f"[Ada] 繼續聽補充（{config.FOLLOWUP_TIMEOUT_S:.0f}s，唔使再喚醒）…"
                    )
                    listening = True
                    recording = []
                    silence_s = 0.0
                    wait_s = 0.0
                    skip_s = 0.0
                    opened = False
                    self._followup_listen = True
                    self._set("listening", 0.45)
                else:
                    print(f"[Ada] {standby_hint}")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleTitleW(
            str(getattr(config, "ASSISTANT_APP_NAME", "Ada AI Assistant"))
        )
    except Exception:
        pass

    crash_fp = None
    try:
        CRASH_LOG.parent.mkdir(parents=True, exist_ok=True)
        # faulthandler 只認 fileno()，會繞過 write()；用 pipe 先濾 0x80010001。
        raw_log = CRASH_LOG.open("a", encoding="utf-8")
        r_fd, w_fd = os.pipe()
        filt = _CrashLogFilter(raw_log)

        def _pump_crash_log() -> None:
            try:
                with os.fdopen(r_fd, "r", encoding="utf-8", errors="replace") as inp:
                    while True:
                        chunk = inp.read(4096)
                        if not chunk:
                            break
                        filt.write(chunk)
            except Exception:
                pass
            try:
                filt.close()
            except Exception:
                pass

        threading.Thread(target=_pump_crash_log, name="crash-log-filter", daemon=True).start()
        crash_fp = os.fdopen(w_fd, "w", encoding="utf-8", buffering=1, errors="replace")
        faulthandler.enable(file=crash_fp, all_threads=True)
    except Exception:
        faulthandler.enable()

    mute = "--mute" in sys.argv
    text_mode = "--text" in sys.argv
    orb_only = "--orb-only" in sys.argv
    no_orb = "--no-orb" in sys.argv or text_mode
    use_orb = orb_only or not no_orb

    # --orb-only 都佔鎖，避免同語音實例搶光團
    lock_sock = acquire_single_instance()
    try:
        if orb_only:
            from .orb import run_orb_app

            def preview(orb, _app):
                print("[Ada] 光團預覽：拖曳可移動；關閉視窗結束。")
                from PyQt6.QtCore import QTimer

                states = [("idle", 0.1), ("listening", 0.7), ("thinking", 0.5), ("speaking", 0.9)]
                idx = {"i": 0}

                def cycle():
                    s, e = states[idx["i"] % len(states)]
                    orb.set_presence(s, e)
                    idx["i"] += 1

                timer = QTimer()
                timer.timeout.connect(cycle)
                timer.start(1800)
                orb._preview_timer = timer
                cycle()

            raise SystemExit(run_orb_app(preview))

        presence = PresenceBridge()
        panel = PanelBridge()
        jarvis = Jarvis(voice=not text_mode, mute=mute, presence=presence, panel=panel)
        try:
            from .cosmos import compact as cosmos_compact

            cosmos_compact()
        except Exception as exc:
            print(f"[cosmos] compact 略過：{exc}")

        if not use_orb:
            try:
                if text_mode:
                    jarvis.text_loop()
                else:
                    jarvis.voice_loop()
            except KeyboardInterrupt:
                print("\n[Ada] 收工，bye。")
            return

        from .orb import run_orb_app

        stop = threading.Event()

        def on_ready(orb, app):
            presence.bind(orb)
            orb.set_muted(getattr(jarvis, "tts_muted", False))
            from .orb_chat import ChatDock

            dock = ChatDock(orb)
            orb._chat_dock = dock
            orb.toggled_chat.connect(dock.toggle)
            orb.moved.connect(dock.follow)

            def worker():
                while not stop.is_set():
                    try:
                        jarvis.voice_loop()
                    except Exception as exc:
                        log_crash("voice_loop", exc)
                        jarvis._set("idle")
                        time.sleep(1.0)
                        print("[Ada] 語音模組恢復中…")
                        continue
                    break

            threading.Thread(target=worker, name="jarvis-voice", daemon=True).start()

            def on_close():
                stop.set()
                dock.hide()
                print("\n[Ada] 光團已關閉，收工。")

            orb.closed.connect(on_close)

        print(
            f"[Ada] {getattr(config, 'ASSISTANT_STYLIZED', 'A.D.A.')} 已啟動。"
            "喚醒：Hey Ada / 喂 Ada / Ada。"
            "圖譜 HUD：http://127.0.0.1:"
            f"{getattr(config, 'GRAPH_PORT', 4719)} 。"
            "搜尋或升級 xAI 前會先問你；總結同連結喺圖譜左邊「總結」分頁。"
        )
        raise SystemExit(run_orb_app(on_ready))
    finally:
        lock_sock.close()


if __name__ == "__main__":
    main()
