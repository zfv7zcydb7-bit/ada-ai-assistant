"""Telegram 遙控：文字指揮同一套 try_local + brain。"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

from . import config


def enabled() -> bool:
    return bool(
        getattr(config, "TELEGRAM_ENABLED", False)
        and (config.TELEGRAM_BOT_TOKEN or "").strip()
    )


def _api(method: str, **params) -> dict:
    token = config.TELEGRAM_BOT_TOKEN.strip()
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_message(chat_id: str | int, text: str) -> None:
    try:
        _api("sendMessage", chat_id=str(chat_id), text=(text or "")[:3500])
    except Exception as exc:
        print(f"[telegram] send：{exc}")


class TelegramWatcher:
    """長輪詢；只接受白名單 chat_id（若有設）。"""

    def __init__(self, on_text: Callable[[str], str]) -> None:
        self._on_text = on_text
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._offset = 0

    def start(self) -> None:
        if not enabled():
            print("[telegram] 未設 JARVIS_TELEGRAM_TOKEN，略過。")
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-telegram", daemon=True)
        self._thread.start()
        print("[telegram] 遙控已啟動。")

    def stop(self) -> None:
        self._stop.set()

    def _allowed(self, chat_id: int | str) -> bool:
        want = (config.TELEGRAM_CHAT_ID or "").strip()
        if not want:
            return True
        return str(chat_id) == want

    def _loop(self) -> None:
        self._stop.wait(3.0)
        while not self._stop.is_set():
            try:
                data = _api(
                    "getUpdates",
                    offset=self._offset,
                    timeout=25,
                )
                for upd in data.get("result") or []:
                    self._offset = int(upd.get("update_id", 0)) + 1
                    msg = upd.get("message") or upd.get("edited_message") or {}
                    chat = msg.get("chat") or {}
                    chat_id = chat.get("id")
                    text = (msg.get("text") or "").strip()
                    if not text or chat_id is None:
                        continue
                    if not self._allowed(chat_id):
                        send_message(chat_id, "呢個 chat 未授權。")
                        continue
                    try:
                        reply = self._on_text(text) or "（冇回覆）"
                    except Exception as exc:
                        reply = f"處理失敗：{exc}"
                    send_message(chat_id, reply)
            except urllib.error.URLError as exc:
                print(f"[telegram] 網絡：{exc}")
                self._stop.wait(5.0)
            except Exception as exc:
                print(f"[telegram] {exc}")
                self._stop.wait(3.0)
