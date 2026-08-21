"""聽 Windows Toast：WhatsApp／Outlook 新訊息主動提醒。"""

from __future__ import annotations

import asyncio
import queue
import re
import threading
import time
from typing import Any

from .reminders import Reminder

WA_HINT = re.compile(r"whatsapp|5319275a\.whatsapp", re.I)
OL_HINT = re.compile(
    r"outlook|microsoft\.outlookforwindows|microsoft\.office\.outlook",
    re.I,
)
NOISE = re.compile(r"(富途|futu|cursor|anysphere|icloud|chrome|截图|設定)", re.I)


def _short(text: str, n: int = 42) -> str:
    t = " ".join((text or "").split())
    t = re.sub(r"https?://\S+", "", t).strip()
    if len(t) <= n:
        return t
    return t[:n].rstrip(" -—:：,，") + "等等"


def _texts_from_toast(toast) -> list[str]:
    from winsdk.windows.ui.notifications import KnownNotificationBindings

    out: list[str] = []
    try:
        binding = toast.get_binding(KnownNotificationBindings.get_toast_generic())
        if binding:
            for el in binding.get_text_elements():
                s = (el.text or "").strip()
                if s:
                    out.append(s)
    except Exception:
        pass
    return out


def _classify(name: str, aumid: str) -> str | None:
    blob = f"{name} {aumid}"
    if WA_HINT.search(blob):
        return "whatsapp"
    if OL_HINT.search(blob):
        return "outlook"
    return None


def _wa_reminder(texts: list[str], nid: int) -> Reminder | None:
    if not texts:
        return None
    who = _short(texts[0], 18)
    body = _short(texts[1] if len(texts) > 1 else "", 48)

    # 夜間自動回覆規則
    try:
        from .whatsapp import dnd_active_now, try_dnd_autoreply

        if dnd_active_now():
            spoken = try_dnd_autoreply(who) or (
                f"而家係睡眠時間。WhatsApp，{who}有新訊息。"
            )
            return Reminder(spoken=spoken, kind="whatsapp_dnd", payload={"id": nid, "who": who})
    except Exception as exc:
        print(f"[notify] dnd：{exc}")

    if not body:
        spoken = f"WhatsApp，{who}有新訊息。"
    else:
        spoken = f"WhatsApp，{who}話：{body}。"
    return Reminder(
        spoken=spoken,
        ask="要唔要打開 WhatsApp？",
        kind="whatsapp",
        payload={"id": nid, "who": who, "body": body},
    )


def _ol_reminder(texts: list[str], nid: int) -> Reminder | None:
    if not texts:
        return None
    title = _short(texts[0], 24)
    body = _short(texts[1] if len(texts) > 1 else "", 40)
    if body:
        spoken = f"Outlook 有新電郵，{title}。大概係：{body}。"
    else:
        spoken = f"Outlook 有新電郵，{title}。"
    return Reminder(
        spoken=spoken,
        ask="要唔要摘要同打開 Outlook？",
        kind="outlook_mail",
        payload={"id": nid, "title": title, "body": body, "texts": texts[:4]},
    )


class NotifyWatcher:
    def __init__(self, out: queue.Queue) -> None:
        self._out = out
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._seen: set[int] = set()
        self._ready = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-notify", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _seed_and_poll(self) -> list[Reminder]:
        return asyncio.run(self._async_poll())

    async def _async_poll(self) -> list[Reminder]:
        from winsdk.windows.ui.notifications import NotificationKinds
        from winsdk.windows.ui.notifications.management import (
            UserNotificationListener,
            UserNotificationListenerAccessStatus,
        )

        listener = UserNotificationListener.current
        status = await listener.request_access_async()
        if status != UserNotificationListenerAccessStatus.ALLOWED:
            if not self._ready:
                print("[notify] 未批准讀取通知。設定 → 系統 → 通知 → 允許應用程式存取通知。")
            self._ready = True
            return []
        notifs = await listener.get_notifications_async(NotificationKinds.TOAST)
        items = list(notifs)
        if not self._ready:
            for n in items:
                self._seen.add(int(n.id))
            self._ready = True
            print(f"[notify] 已接通知中心，略過舊通知 {len(self._seen)} 則。監聽 WhatsApp／Outlook。")
            return []

        found: list[Reminder] = []
        for n in items:
            nid = int(n.id)
            if nid in self._seen:
                continue
            self._seen.add(nid)
            app = n.app_info
            name = ""
            aumid = ""
            try:
                name = app.display_info.display_name if app else ""
                aumid = app.app_user_model_id if app else ""
            except Exception:
                continue
            if NOISE.search(f"{name} {aumid}") and not _classify(name, aumid):
                continue
            kind = _classify(name, aumid)
            if not kind:
                continue
            texts = _texts_from_toast(n.notification)
            rem = _wa_reminder(texts, nid) if kind == "whatsapp" else _ol_reminder(texts, nid)
            if rem:
                found.append(rem)
        # 唔好一次講太多
        return found[:2]

    def _loop(self) -> None:
        self._stop.wait(10.0)
        while not self._stop.is_set():
            try:
                for rem in self._seed_and_poll():
                    if self._out.qsize() < 5:
                        self._out.put(rem)
            except Exception as exc:
                print(f"[notify] {exc}")
            self._stop.wait(8.0)
