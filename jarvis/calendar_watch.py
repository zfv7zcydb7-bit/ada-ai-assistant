"""背景檢查 Google／Outlook 行事曆，會議前排隊語音提醒。"""

from __future__ import annotations

import queue
import threading
import time
from datetime import datetime

from . import config
from .google_brief import AuthNeeded, HK, list_upcoming_meetings
from .outlook import list_outlook_meetings
from .reminders import Reminder


def _short_title(title: str) -> str:
    t = " ".join((title or "會議").split())
    if len(t) <= 28:
        return t
    return t[:28].rstrip(" -—:：,，") + "等等"


def _dedup(events: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for ev in sorted(events, key=lambda e: e["start"]):
        key = (" ".join(ev["title"].split()).lower()[:40], ev["start"].strftime("%Y%m%d%H%M"))
        if key in seen:
            continue
        seen.add(key)
        out.append(ev)
    return out


def _speech_for(ev: dict, remaining_min: float) -> tuple[str, str]:
    title = _short_title(ev["title"])
    src = "Outlook" if ev.get("source") == "outlook" else "Google"
    mins = max(1, int(round(remaining_min)))
    prep_bits = []
    loc = (ev.get("location") or "").strip()
    desc = (ev.get("description") or "").strip()
    if loc:
        prep_bits.append(f"地點 {loc[:40]}")
    if desc:
        prep_bits.append(desc[:60])
    prep = ("。會議 prep：" + "；".join(prep_bits)) if prep_bits else ""
    if remaining_min <= 0.4:
        return "now", f"{src} 會議而家開始，{title}。{prep}".strip("。") + "。"
    if remaining_min <= 6:
        return "imminent", f"{mins}分鐘後有{src}會議，{title}。{prep}".strip("。") + "。"
    return "soon", f"{mins}分鐘後有{src}會議，{title}。{prep}".strip("。") + "。"


class MeetingWatcher:
    def __init__(self, out: queue.Queue) -> None:
        self._out = out
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._events: list[dict] = []
        self._fired: set[str] = set()
        self._last_refresh = 0.0
        self._auth_warned = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-meetings", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _refresh(self) -> None:
        hours = 18.0
        found: list[dict] = []
        try:
            found.extend(list_upcoming_meetings(hours=hours))
        except AuthNeeded:
            if not self._auth_warned:
                print("[calendar] Google 未授權，會議提醒先靠 Outlook／通知。")
                self._auth_warned = True
        except Exception as exc:
            print(f"[calendar] Google：{exc}")
        try:
            from .outlook import outlook_com_paused

            if outlook_com_paused():
                print("[calendar] Outlook 忙線，今輪跳過。")
            else:
                found.extend(list_outlook_meetings(hours=hours))
        except Exception as exc:
            print(f"[calendar] Outlook：{exc}")
        self._events = _dedup(found)
        self._last_refresh = time.monotonic()
        n = len(self._events)
        if n:
            nxt = self._events[0]
            print(
                f"[calendar] 之後 {n} 場會議，最近：{nxt['start'].strftime('%H:%M')} "
                f"[{nxt.get('source')}] {nxt['title'][:40]}"
            )

    def _due(self) -> list[Reminder]:
        now = datetime.now(HK)
        lines: list[Reminder] = []
        for ev in self._events:
            remaining_min = (ev["start"] - now).total_seconds() / 60.0
            if remaining_min < -2 or remaining_min > 16:
                continue
            kind, spoken = _speech_for(ev, remaining_min)
            key = f"{ev['uid']}:{kind}"
            if key in self._fired:
                continue
            self._fired.add(key)
            lines.append(Reminder(spoken=spoken, kind="meeting"))
        return lines

    def _loop(self) -> None:
        try:
            from .outlook import _ensure_com

            _ensure_com()
        except Exception:
            pass
        self._stop.wait(8.0)
        while not self._stop.is_set():
            try:
                if self._last_refresh == 0.0 or time.monotonic() - self._last_refresh >= config.MEETING_REFRESH_S:
                    self._refresh()
                for rem in self._due():
                    if self._out.qsize() < 4:
                        self._out.put(rem)
            except Exception as exc:
                print(f"[calendar] {exc}")
            self._stop.wait(config.MEETING_POLL_S)
