"""Jarvis 進程心跳：寫入 %LOCALAPPDATA%\\Jarvis\\heartbeat.json。"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from . import config

STATE_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jarvis"
HEARTBEAT_PATH = STATE_DIR / "heartbeat.json"
HEARTBEAT_INTERVAL_S = float(os.environ.get("JARVIS_HEARTBEAT_S", "20"))
HEARTBEAT_STALE_S = float(os.environ.get("JARVIS_HEARTBEAT_STALE_S", "60"))


def ensure_state_dir() -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return STATE_DIR


def write_heartbeat(
    *,
    state: str = "idle",
    model: str = "",
    provider: str = "",
    pid: int | None = None,
) -> None:
    ensure_state_dir()
    payload = {
        "pid": pid if pid is not None else os.getpid(),
        "ts": time.time(),
        "state": state,
        "model": model,
        "provider": provider,
        "port": config.INSTANCE_PORT,
    }
    tmp = HEARTBEAT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    last_exc: Exception | None = None
    for attempt in range(6):
        try:
            os.replace(tmp, HEARTBEAT_PATH)
            last_exc = None
            break
        except PermissionError as exc:
            last_exc = exc
            time.sleep(0.05 * (attempt + 1))
    if last_exc is not None:
        HEARTBEAT_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


class HeartbeatService:
    """背景定期寫心跳；可隨時更新 state。"""

    def __init__(self, *, model: str = "", provider: str = "") -> None:
        self._model = model
        self._provider = provider
        self._state = "idle"
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def set_state(self, state: str) -> None:
        with self._lock:
            self._state = state or "idle"

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-heartbeat", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                state = self._state
            try:
                write_heartbeat(state=state, model=self._model, provider=self._provider)
            except Exception as exc:
                print(f"[heartbeat] {exc}")
            self._stop.wait(HEARTBEAT_INTERVAL_S)
