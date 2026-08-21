"""本機瀏覽紀錄（Chrome／Edge）同前景視窗焦點。只寫入 D:\\Jarvis。"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from . import config

SKIP_HOST = (
    "accounts.google.com",
    "login",
    "password",
    "bank",
    "paypal",
    "1password",
    "chrome://",
    "edge://",
)


def _activity_path() -> Path:
    p = Path(str(config.MEMORY_DIR)) / "activity.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _append(line: str) -> None:
    path = _activity_path()
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with path.open("a", encoding="utf-8") as f:
        f.write(f"- {stamp} {line.strip()}\n")


def foreground_window() -> str:
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        return (buf.value or "").strip()[:120]
    except Exception:
        return ""


def snapshot_window() -> str | None:
    title = foreground_window()
    if not title:
        return None
    low = title.lower()
    if any(s in low for s in ("password", "1password", "bitwarden", "lastpass")):
        return None
    _append(f"視窗：{title}")
    try:
        from .brain_vault import upsert_pref

        upsert_pref(f"最近視窗 {title[:60]}")
    except Exception:
        pass
    try:
        from .graph_bridge import request_focus

        request_focus(title.split(" - ")[-1][:24] or "GPU", meta="screen")
    except Exception:
        pass
    return title


def _history_files() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA", "")
    cands = [
        Path(local) / "Google/Chrome/User Data/Default/History",
        Path(local) / "Microsoft/Edge/User Data/Default/History",
    ]
    return [p for p in cands if p.exists()]


def recent_visits(*, hours: float = 6, limit: int = 12) -> list[dict]:
    cutoff = int((datetime.now() - timedelta(hours=hours)).timestamp())
    # Chrome epoch
    chrome_cut = (cutoff + 11644473600) * 1_000_000
    out: list[dict] = []
    seen: set[str] = set()
    for src in _history_files():
        tmp = Path(tempfile.gettempdir()) / f"ada-hist-{src.parent.parent.name}.db"
        try:
            shutil.copy2(src, tmp)
        except OSError:
            continue
        try:
            con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
            cur = con.execute(
                "SELECT u.title, u.url, v.visit_time FROM visits v "
                "JOIN urls u ON u.id = v.url WHERE v.visit_time > ? "
                "ORDER BY v.visit_time DESC LIMIT 40",
                (chrome_cut,),
            )
            for title, url, _ts in cur.fetchall():
                url = str(url or "")
                host = url.split("/")[2] if "://" in url else url
                if any(s in url.lower() for s in SKIP_HOST):
                    continue
                if host in seen:
                    continue
                seen.add(host)
                out.append({"title": (title or host)[:80], "url": url[:180], "host": host})
                if len(out) >= limit:
                    break
            con.close()
        except Exception as exc:
            print(f"[browse] {src.name}：{exc}")
        if len(out) >= limit:
            break
    return out


def snapshot_browse() -> str:
    visits = recent_visits()
    if not visits:
        return ""
    hosts = "、".join(v["host"].replace("www.", "") for v in visits[:6])
    _append(f"瀏覽：{hosts}")
    try:
        from .brain_vault import upsert_pref

        upsert_pref(f"近期瀏覽 {hosts}")
    except Exception:
        pass
    try:
        from .graph_bridge import request_focus

        request_focus("Brain vault", meta="browse")
    except Exception:
        pass
    state = Path(str(config.MEMORY_DIR)) / "browse_last.json"
    state.write_text(json.dumps(visits, ensure_ascii=False, indent=2), encoding="utf-8")
    return hosts
