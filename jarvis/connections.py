"""HUD 連線狀態：Google／Gmail／Outlook／OneDrive。"""

from __future__ import annotations

import os
import webbrowser
from pathlib import Path

from .actions import open_path, open_url


def _onedrive_roots() -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    env_keys = ("OneDriveCommercial", "OneDriveConsumer", "OneDrive")
    cands: list[Path] = []
    for key in env_keys:
        raw = (os.environ.get(key) or "").strip()
        if raw:
            cands.append(Path(raw))
    home = Path.home()
    cands.extend(
        [
            home / "OneDrive",
            home / "OneDrive - Personal",
        ]
    )
    try:
        for p in home.glob("OneDrive*"):
            if p.is_dir():
                cands.append(p)
    except OSError:
        pass
    for p in cands:
        try:
            loc = str(p.expanduser().resolve()) if p.exists() else ""
        except OSError:
            loc = ""
        if not loc or loc.lower() in seen:
            continue
        seen.add(loc.lower())
        found.append(Path(loc))
    return found


def _path_remembered(root: Path) -> bool:
    try:
        from .memory import load_paths

        key = str(root).lower()
        return any(str(it.get("path") or "").lower() == key for it in load_paths())
    except Exception:
        return False


def snapshot() -> dict:
    from .google_brief import account_status
    from .outlook import connection_info

    g = account_status()
    email = g.get("email") or ""
    g_on = bool(g.get("connected"))
    g_busy = bool(g.get("busy"))
    note = str(g.get("note") or "")
    g_detail = note if g_busy else (email or ("已授權 Gmail／行事曆" if g_on else "未授權"))
    if not g.get("has_client") and not g_on:
        g_detail = "未設定 OAuth client"

    ol = connection_info()
    if ol.get("paused"):
        ol_detail = "Outlook 忙線，稍後再試"
    elif ol.get("classic"):
        ol_detail = "經典 Outlook 已登入"
    elif ol.get("store"):
        ol_detail = "有新版 Outlook，經典介面未連"
    else:
        ol_detail = "未偵測到 Outlook"

    roots = _onedrive_roots()
    od_on = bool(roots)
    od_detail = str(roots[0]) if roots else "未搵到本機 OneDrive 資料夾"
    od_linked = bool(roots and _path_remembered(roots[0]))

    services = [
        {
            "id": "google",
            "name": "Google",
            "kind": "Gmail · Calendar",
            "connected": g_on,
            "busy": g_busy,
            "detail": g_detail,
            "actions": _google_actions(g_on, g_busy, has_client=bool(g.get("has_client"))),
        },
        {
            "id": "gmail",
            "name": "Gmail",
            "kind": "Google 郵件",
            "connected": g_on,
            "busy": g_busy,
            "detail": email or g_detail,
            "actions": _gmail_actions(g_on, g_busy),
        },
        {
            "id": "outlook",
            "name": "Outlook",
            "kind": "本機 Microsoft 365",
            "connected": bool(ol.get("connected")),
            "busy": False,
            "detail": ol_detail,
            "actions": [
                {"id": "connect", "label": "Connect" if not ol.get("connected") else "重新連接"},
                {"id": "open", "label": "打開"},
            ],
        },
        {
            "id": "onedrive",
            "name": "OneDrive",
            "kind": "本機同步資料夾",
            "connected": od_on,
            "busy": False,
            "detail": od_detail + (" · 已加入路徑記憶" if od_linked else ""),
            "actions": _onedrive_actions(od_on, od_linked),
        },
    ]
    return {"services": services}


def _google_actions(connected: bool, busy: bool, *, has_client: bool) -> list[dict]:
    if busy:
        return [{"id": "connect", "label": "授權中…"}]
    if connected:
        return [
            {"id": "reauth", "label": "重新驗證"},
            {"id": "open", "label": "打開 Calendar"},
            {"id": "disconnect", "label": "解除"},
        ]
    return [{"id": "connect", "label": "Connect"}]


def _gmail_actions(connected: bool, busy: bool) -> list[dict]:
    if busy:
        return [{"id": "connect", "label": "授權中…"}]
    acts = [{"id": "open", "label": "打開 Gmail"}]
    if connected:
        acts.insert(0, {"id": "reauth", "label": "重新驗證"})
    else:
        acts.insert(0, {"id": "connect", "label": "Connect"})
    return acts


def _onedrive_actions(found: bool, linked: bool) -> list[dict]:
    if not found:
        return [{"id": "connect", "label": "開網頁版"}]
    acts = [{"id": "open", "label": "打開資料夾"}]
    if linked:
        acts.append({"id": "disconnect", "label": "移走路徑記憶"})
    else:
        acts.append({"id": "connect", "label": "加入路徑記憶"})
    return acts


def act(service: str, action: str) -> dict:
    sid = (service or "").strip().lower()
    op = (action or "").strip().lower()
    msg = ""
    try:
        if sid in {"google", "gmail"}:
            msg = _act_google(sid, op)
        elif sid == "outlook":
            msg = _act_outlook(op)
        elif sid == "onedrive":
            msg = _act_onedrive(op)
        else:
            msg = "唔知呢個服務。"
    except Exception as exc:
        msg = str(exc)
    out = snapshot()
    out["ok"] = True
    out["message"] = msg
    return out


def _act_google(sid: str, op: str) -> str:
    from .google_brief import disconnect_google, start_browser_login

    if op in {"connect", "reauth"}:
        return start_browser_login(reauth=(op == "reauth"))
    if op == "disconnect":
        return disconnect_google()
    if op == "open":
        url = "https://mail.google.com" if sid == "gmail" else "https://calendar.google.com"
        open_url(url)
        return "已打開 " + ("Gmail" if sid == "gmail" else "Google Calendar")
    return "唔支援呢個 Google 動作。"


def _act_outlook(op: str) -> str:
    from .outlook import open_outlook, status_spoken

    if op in {"connect", "open", "reauth"}:
        open_outlook(classic=True)
        return "已請 Outlook 打開。登入完成後呢度會顯示已連線。"
    if op == "status":
        return status_spoken()
    return "唔支援呢個 Outlook 動作。"


def _act_onedrive(op: str) -> str:
    roots = _onedrive_roots()
    if op == "open":
        if roots:
            open_path(roots[0])
            return f"已打開 {roots[0]}"
        webbrowser.open("https://onedrive.live.com", new=2)
        return "未有本機資料夾，已開 OneDrive 網頁版。"
    if op == "connect":
        if not roots:
            webbrowser.open("https://onedrive.live.com", new=2)
            return "未搵到本機 OneDrive。已開網頁版；開咗電腦同步之後再撳一次。"
        from .memory import add_path

        return add_path(str(roots[0]), note="OneDrive")
    if op == "disconnect":
        if not roots:
            return "冇 OneDrive 路徑記憶。"
        from .memory import remove_path

        return remove_path(str(roots[0]))
    return "唔支援呢個 OneDrive 動作。"
