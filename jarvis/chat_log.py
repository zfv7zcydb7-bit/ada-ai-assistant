"""對話紀錄：寫入 D 盤 logs，預設保留 7 日。多行 markdown 用區塊儲存。"""

from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import config

_lock = threading.Lock()
_last_prune = 0.0

MSG_START = re.compile(
    r"^<!-- ada:msg role=(?P<role>[^\s]+) time=(?P<time>\d{2}:\d{2}:\d{2})(?: meta=(?P<meta>.*?))? -->\s*$"
)
MSG_END = "<!-- /ada:msg -->"
_LINE_RE = re.compile(
    r"^- (\d{2}:\d{2}:\d{2}) \*\*(.+?)\*\*(?:\s*\(([^)]*)\))?[：:](.*)$"
)


def log_dir() -> Path:
    d = Path(str(getattr(config, "CHAT_LOG_DIR", Path(str(config.MEMORY_DIR)) / "logs")))
    d.mkdir(parents=True, exist_ok=True)
    return d


def retention_days() -> int:
    return max(1, int(getattr(config, "CHAT_LOG_DAYS", 7)))


def _today_path() -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d")
    return log_dir() / f"chat-{stamp}.md"


def prune_old(*, force: bool = False) -> None:
    global _last_prune
    import time

    now = time.time()
    if not force and now - _last_prune < 3600:
        return
    _last_prune = now
    cutoff = datetime.now() - timedelta(days=retention_days())
    root = log_dir()
    for p in root.glob("chat-*.md"):
        m = re.match(r"chat-(\d{4}-\d{2}-\d{2})\.md$", p.name)
        if not m:
            continue
        try:
            day = datetime.strptime(m.group(1), "%Y-%m-%d")
        except ValueError:
            continue
        if day < cutoff.replace(hour=0, minute=0, second=0, microsecond=0):
            try:
                p.unlink()
            except OSError:
                pass


def _role_label(role: str) -> str:
    r = (role or "").strip().lower()
    if r in {"user", "你"}:
        return "你"
    if r in {"jarvis", "ada", "assistant", "tools", "system"}:
        return str(getattr(config, "ASSISTANT_NAME", "Ada"))
    return (role or "").strip() or str(getattr(config, "ASSISTANT_NAME", "Ada"))


def append(role: str, text: str, *, meta: str = "") -> None:
    """寫一段對話。role 例如 user / Ada / tools / system。保留換行同表格。"""
    body = (text or "").strip()
    if not body:
        return
    if re.search(r"(api[_-]?key|client_secret|bearer\s+[a-z0-9._-]{20,})", body, re.I):
        body = "[已省略疑似密鑰內容]"
    shown = _role_label(role)
    hhmmss = datetime.now().strftime("%H:%M:%S")
    meta_s = (meta or "").replace("-->", "").strip()
    meta_bit = f" meta={meta_s}" if meta_s else ""
    block = (
        f"<!-- ada:msg role={shown} time={hhmmss}{meta_bit} -->\n"
        f"{body}\n"
        f"{MSG_END}\n\n"
    )
    with _lock:
        prune_old()
        path = _today_path()
        if not path.exists():
            app = str(getattr(config, "ASSISTANT_APP_NAME", "Ada AI Assistant"))
            ver = str(getattr(config, "ADA_VERSION", "2.3"))
            header = (
                f"# {app} {ver} 對話紀錄 {datetime.now().strftime('%Y-%m-%d')}\n"
                f"# 保留 {retention_days()} 日，路徑 {path.parent}\n\n"
            )
            path.write_text(header + block, encoding="utf-8")
        else:
            with path.open("a", encoding="utf-8") as f:
                f.write(block)


def route_fail(user_text: str, reason: str, *, detail: str = "") -> None:
    bits = [reason]
    if detail:
        bits.append(detail[:200])
    append("route_fail", f"{user_text[:120]} → {'; '.join(bits)}", meta="fail")
    print(f"[route_fail] {reason}: {user_text[:80]}")


def _who(role: str) -> str:
    return "user" if role in {"你", "user"} else "ada"


def _parse_blocks(text: str, day: str) -> list[dict]:
    items: list[dict] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = MSG_START.match(lines[i].strip())
        if not m:
            i += 1
            continue
        buf: list[str] = []
        i += 1
        while i < len(lines) and lines[i].strip() != MSG_END:
            buf.append(lines[i])
            i += 1
        if i < len(lines) and lines[i].strip() == MSG_END:
            i += 1
        role = (m.group("role") or "").strip()
        items.append(
            {
                "day": day,
                "time": m.group("time"),
                "role": _who(role),
                "label": role,
                "meta": (m.group("meta") or "").strip(),
                "text": "\n".join(buf).strip(),
            }
        )
    return items


def _parse_legacy(text: str, day: str) -> list[dict]:
    items: list[dict] = []
    for ln in text.splitlines():
        m = _LINE_RE.match(ln.strip())
        if not m:
            continue
        role = (m.group(2) or "").strip()
        items.append(
            {
                "day": day,
                "time": m.group(1),
                "role": _who(role),
                "label": role,
                "meta": (m.group(3) or "").strip(),
                "text": (m.group(4) or "").strip(),
            }
        )
    return items


def recent(*, limit: int = 80) -> list[dict]:
    """最近對話（舊→新），畀圖譜 HUD。"""
    limit = max(1, min(int(limit or 80), 300))
    items: list[dict] = []
    root = log_dir()
    days = sorted(root.glob("chat-*.md"))[-3:]
    for path in days:
        mday = re.match(r"chat-(\d{4}-\d{2}-\d{2})\.md$", path.name)
        day = mday.group(1) if mday else path.stem
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        blocks = _parse_blocks(raw, day)
        items.extend(blocks if blocks else _parse_legacy(raw, day))
    return items[-limit:]


def last_preview(n: int = 220) -> str:
    """圖譜字幕用：最近一句預覽。"""
    items = recent(limit=1)
    if not items:
        return ""
    it = items[-1]
    who = it.get("label") or ("你" if it.get("role") == "user" else "Ada")
    body = re.sub(r"\s+", " ", it.get("text") or "").strip()
    return f"{who}：{body}"[:n]
