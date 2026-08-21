"""語音識別：指令用 Whisper（GPU，港式粵英夾雜較準）；喚醒／短答用 SenseVoice。"""

from __future__ import annotations

import os
import re
import threading
import urllib.request

import numpy as np

from . import config
from .cuda_dlls import cublas_available, ensure_cuda_dlls
from .phrases import normalize_asr

TAG_RE = re.compile(r"<\|([^|]+)\|>")
LANG_TAGS = {"yue", "zh", "en", "ja", "ko"}
HALLUCINATION_RE = re.compile(
    r"("
    r"字幕|請訂閱|请订阅|thank you for watching|thanks for watching|"
    r"ご視聴|字幕by|www\.|http|"
    r"subscribe|like and subscribe"
    r")",
    re.I,
)


def _download(url: str, dest) -> None:
    print(f"[ears] 下載 {dest.name}（首次約 280MB）…")
    from .corp import apply_corp_tls

    apply_corp_tls()
    headers = {"User-Agent": "AdaAIAssistant/2.3 (requests)"}
    try:
        import requests

        with requests.get(url, stream=True, timeout=120, headers=headers) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or 0)
            done = 0
            with open(dest, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = min(100, done * 100 // total)
                        print(f"\r[ears] {dest.name} {pct}%", end="", flush=True)
        print()
    except Exception:
        dest.unlink(missing_ok=True)
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as fh:
            fh.write(resp.read())
        print()
    try:
        from .norton import scan_path

        result = scan_path(dest)
        if not result.clean:
            dest.unlink(missing_ok=True)
            raise RuntimeError(result.spoken or "Norton 掃描唔過，已刪除下載檔。")
        print(f"[ears] Norton：{result.detail}")
    except RuntimeError:
        raise
    except Exception as exc:
        print(f"[ears] Norton 掃描略過：{exc}")


def ensure_model_files() -> None:
    config.SENSE_VOICE_DIR.mkdir(parents=True, exist_ok=True)
    model = config.SENSE_VOICE_DIR / "model.int8.onnx"
    tokens = config.SENSE_VOICE_DIR / "tokens.txt"
    if not model.exists():
        _download(config.SENSE_VOICE_MODEL_URL, model)
    if not tokens.exists():
        _download(config.SENSE_VOICE_TOKENS_URL, tokens)


def _preprocess(samples: np.ndarray) -> np.ndarray:
    """音量正規化 + 去直流 + 輕微高通，提升細聲／近咪辨識。"""
    x = samples.astype(np.float32, copy=True)
    if x.size < 16:
        return x
    x = x - float(np.mean(x))
    y = np.empty_like(x)
    y[0] = x[0]
    y[1:] = x[1:] - 0.97 * x[:-1]
    peak = float(np.max(np.abs(y))) + 1e-6
    target = 0.28
    if peak < 0.02:
        y = y * min(target / peak, 8.0)
    elif peak < target:
        y = y * min(target / peak, 4.0)
    elif peak > 0.95:
        y = y * (0.9 / peak)
    return np.clip(y, -1.0, 1.0)


def _pad(samples: np.ndarray) -> np.ndarray:
    pad = int(config.SAMPLE_RATE * 0.32)
    return np.concatenate(
        [np.zeros(pad, dtype=np.float32), samples, np.zeros(pad, dtype=np.float32)]
    )


class Ears:
    def __init__(self, language: str | None = None):
        self.language = language or config.ASR_LANGUAGE
        self.engine = getattr(config, "ASR_ENGINE", "hybrid").lower()
        self._sense = None
        self._whisper = None
        self._init_sense()
        if self.engine in {"hybrid", "whisper"}:
            self._init_whisper()

    def _init_sense(self) -> None:
        try:
            ensure_model_files()
        except Exception as exc:
            print(f"[ears] SenseVoice 模型下載失敗：{exc}")
            self._sense = None
            return
        try:
            import sherpa_onnx
        except Exception as exc:
            print(f"[ears] sherpa_onnx 未裝，略過 SenseVoice：{exc}")
            self._sense = None
            return

        kwargs = dict(
            model=str(config.SENSE_VOICE_DIR / "model.int8.onnx"),
            tokens=str(config.SENSE_VOICE_DIR / "tokens.txt"),
            num_threads=4,
        )
        try:
            self._sense = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                language=self.language, use_itn=True, **kwargs
            )
        except Exception:
            self._sense = sherpa_onnx.OfflineRecognizer.from_sense_voice(**kwargs)
        print(f"[ears] SenseVoice（{self.language}）就緒 — 喚醒／短答")

    def _init_whisper(self) -> None:
        os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        bins = ensure_cuda_dlls()
        from faster_whisper import WhisperModel

        name = getattr(config, "ASR_WHISPER_MODEL", "large-v3-turbo")
        root = str(config.MODELS_DIR / "whisper")
        want_cuda = getattr(config, "ASR_WHISPER_DEVICE", "cuda") == "cuda"
        if want_cuda and not cublas_available():
            print("[ears] 未有 cublas64_12.dll，Whisper 改用 CPU（避免卡住）")
            want_cuda = False
        elif want_cuda and bins:
            print(f"[ears] CUDA 庫已載入（{len(bins)} 個 bin）")
        device = "cuda" if want_cuda else "cpu"
        compute = "float16" if device == "cuda" else "int8"
        try:
            print(f"[ears] 載入 Whisper {name}（{device}/{compute}）…")
            self._whisper = WhisperModel(
                name,
                device=device,
                compute_type=compute,
                download_root=root,
            )
            print(f"[ears] Whisper 就緒（{device}）")
        except Exception as fail:
            print(f"[ears] Whisper {device} 失敗：{fail}")
            if device != "cpu":
                try:
                    self._whisper = WhisperModel(
                        name, device="cpu", compute_type="int8", download_root=root
                    )
                    print("[ears] Whisper CPU int8 就緒")
                    return
                except Exception as fail2:
                    print(f"[ears] Whisper 未就緒，指令改回 SenseVoice：{fail2}")
            self._whisper = None

    def _decode_sense(self, samples: np.ndarray) -> tuple[str, str | None]:
        stream = self._sense.create_stream()
        stream.accept_waveform(config.SAMPLE_RATE, samples)
        decode = getattr(self._sense, "decode_stream", None) or self._sense.decode
        decode(stream)
        result = stream.result
        raw = result.text
        lang_field = getattr(result, "lang", "") or ""
        tags = TAG_RE.findall(raw) + TAG_RE.findall(lang_field)
        text = normalize_asr(TAG_RE.sub("", raw))
        lang = next((t for t in tags if t in LANG_TAGS), None)
        return text, lang or self.language

    def _transcribe_sense(self, samples: np.ndarray) -> tuple[str, str | None]:
        samples = _pad(_preprocess(samples))
        return self._decode_sense(samples)

    def _transcribe_whisper(self, samples: np.ndarray) -> tuple[str, str | None]:
        audio = _preprocess(samples.astype(np.float32, copy=False))
        prompt = getattr(
            config,
            "ASR_WHISPER_PROMPT",
            "香港粵語口語，用嘅咗喺唔係。可能夾英文專有名詞：Ada、Grok、MEP、Revit、CAD、CLP、港燈、Excel、WhatsApp、Gmail。",
        )
        lang = "yue" if self.language in {"yue", "zh", "auto"} else (self.language or "yue")
        kwargs = dict(
            language=lang,
            task="transcribe",
            beam_size=5,
            best_of=5,
            temperature=0.0,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
            initial_prompt=prompt,
            compression_ratio_threshold=2.4,
            log_prob_threshold=-0.85,
        )
        try:
            segments, _info = self._whisper.transcribe(audio, **kwargs)
        except ValueError:
            kwargs["language"] = "zh"
            segments, _info = self._whisper.transcribe(audio, **kwargs)
        parts: list[str] = []
        for seg in segments:
            t = (seg.text or "").strip()
            if not t:
                continue
            no_speech = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
            if no_speech > 0.72:
                continue
            if HALLUCINATION_RE.search(t):
                continue
            parts.append(t)
        raw = normalize_asr("".join(parts))
        if not raw:
            return "", "yue"
        return raw, "yue"

    def transcribe(self, samples: np.ndarray, *, fast: bool = False) -> tuple[str, str | None]:
        """samples: float32 [-1, 1] @16kHz。fast=True 用 SenseVoice（喚醒／係唔係）。"""
        if samples.size < config.SAMPLE_RATE * 0.2:
            return "", None
        duration_s = samples.size / float(config.SAMPLE_RATE)
        fast_max = float(getattr(config, "ASR_FAST_MAX_S", 1.15))
        sense = ("", self.language)
        if self._sense is not None:
            sense = self._transcribe_sense(samples)
        use_whisper = (
            self._whisper is not None
            and self.engine in {"hybrid", "whisper"}
            and not fast
            and duration_s >= fast_max
        )
        whisper = ("", None)
        if use_whisper:
            box: list = []

            def _run() -> None:
                try:
                    box.append(("ok", self._transcribe_whisper(samples)))
                except Exception as fail:
                    box.append(("err", fail))

            th = threading.Thread(target=_run, name="whisper-asr", daemon=True)
            th.start()
            wait_s = float(getattr(config, "ASR_WHISPER_TIMEOUT_S", 22) or 22)
            wait_s = max(8.0, min(40.0, wait_s + duration_s * 0.15))
            th.join(wait_s)
            if th.is_alive():
                print(f"[ears] Whisper 逾時（{wait_s:.0f}s），用 SenseVoice")
            elif box and box[0][0] == "ok":
                whisper = box[0][1]
                if not whisper[0]:
                    print("[ears] Whisper 空白")
            elif box and box[0][0] == "err":
                err = str(box[0][1])
                print(f"[ears] Whisper 失敗：{err}")
                if "cublas" in err.lower() or "cuda" in err.lower():
                    self._whisper = None
                    print("[ears] 已停用 Whisper GPU，之後用 SenseVoice")

        from .phrases import hk_mix_score, merge_hk_transcripts

        dual = bool(getattr(config, "ASR_DUAL", True))
        if whisper[0] and sense[0] and dual:
            picked = merge_hk_transcripts(sense[0], [whisper[0]])
            print(
                f"[ears] 雙路 Sense={sense[0]!r}（{hk_mix_score(sense[0]):.0f}） "
                f"Whisper={whisper[0]!r}（{hk_mix_score(whisper[0]):.0f}）→ {picked!r}"
            )
            return picked, "yue"
        if whisper[0] and (not sense[0] or self.engine == "whisper"):
            print(f"[ears] Whisper：{whisper[0]!r}")
            return whisper[0], whisper[1] or "yue"
        if sense[0]:
            if not fast:
                print(f"[ears] SenseVoice：{sense[0]!r}")
            return sense
        return "", None
