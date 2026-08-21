"""圖譜 HUD：文字指令、焦點同資料流量。"""

from __future__ import annotations

import queue
import threading
import time

_inbox: queue.Queue[str] = queue.Queue()
_focus: dict | None = None
_lock = threading.Lock()
_seq = 0
_pulses: list[dict] = []
_state = "idle"
_MAX_PULSES = 80
_stream: dict = {"seq": 0, "user": "", "body": "", "done": True}

TOOL_NODES = {
    "read_file": ["super:vault", "super:memory", "super:cosmos"],
    "read": ["super:vault", "super:memory", "super:cosmos"],
    "view": ["super:vault", "super:cosmos"],
    "list_dir": ["super:vault", "super:cosmos"],
    "grep": ["super:vault", "super:cosmos"],
    "glob": ["super:vault", "super:cosmos"],
    "search_replace": ["super:vault", "super:cosmos"],
    "strreplace": ["super:vault", "super:cosmos"],
    "write": ["super:vault", "super:cosmos"],
    "create_file": ["super:vault", "super:cosmos"],
    "web_search": ["super:google"],
    "search_tool": ["super:google"],
    "web_fetch": ["super:google"],
    "run_terminal_command": ["super:tools", "hw:cpu"],
    "spawn_subagent": ["super:grok"],
    "todo_write": ["super:ada"],
}

LABEL_NODES = {
    "memory": "super:memory",
    "記憶": "super:memory",
    "冷記憶": "super:memory",
    "cookie": "super:cookie",
    "快取": "super:cookie",
    "熱快取": "super:cookie",
    "grok": "super:grok",
    "grok cli": "super:grok",
    "cursor": "super:grok",
    "cursor cli": "super:grok",
    "google": "super:google",
    "gmail": "super:google",
    "calendar": "super:google",
    "norton": "super:norton",
    "自動化": "super:auto",
    "gmail check": "super:auto",
    "宇宙": "super:cosmos",
    "話題": "super:cosmos",
    "待批准技能": "kg:pending-skills",
    "vault": "super:vault",
    "brain vault": "super:vault",
    "brain": "super:vault",
    "tools": "super:tools",
    "whatsapp": "kg:whatsapp",
    "電話": "super:tools",
    "螢幕": "super:tools",
    "桌面": "super:tools",
    "cpu": "hw:cpu",
    "gpu": "hw:gpu",
    "ram": "hw:ram",
}


def enqueue_text(text: str) -> None:
    t = (text or "").strip()
    if t:
        _inbox.put(t)


def poll_text() -> str | None:
    try:
        return _inbox.get_nowait()
    except queue.Empty:
        return None


def request_focus(label: str, *, meta: str = "") -> None:
    global _focus
    lab = (label or "").strip()
    if not lab:
        return
    _focus = {"label": lab, "meta": meta, "ts": time.time()}
    print(f"[graph] focus → {lab}")
    pulse([lab], kind=meta or "focus", extra=lab, intensity=0.9)


def poll_focus() -> dict | None:
    return _focus


def _resolve(token: str) -> str:
    t = (token or "").strip()
    if not t:
        return ""
    if t.startswith(("super:", "hw:", "kg:", "note:", "path:")):
        return t
    key = t.lower()
    if key in LABEL_NODES:
        return LABEL_NODES[key]
    for alias, nid in LABEL_NODES.items():
        if alias in key or key in alias:
            return nid
    return t


def pulse(
    targets: str | list[str] | tuple[str, ...],
    *,
    kind: str = "read",
    intensity: float = 1.0,
    extra: str = "",
) -> None:
    global _seq
    if isinstance(targets, str):
        items = [targets]
    else:
        items = list(targets or [])
    now = time.time()
    intensity = max(0.15, min(1.4, float(intensity or 1.0)))
    extra = (extra or "").strip()[:240]
    with _lock:
        for raw in items:
            nid = _resolve(raw)
            if not nid:
                continue
            _seq += 1
            _pulses.append(
                {
                    "seq": _seq,
                    "id": nid,
                    "label": raw,
                    "kind": kind or "read",
                    "intensity": intensity,
                    "extra": extra,
                    "ts": now,
                }
            )
        if len(_pulses) > _MAX_PULSES:
            del _pulses[: len(_pulses) - _MAX_PULSES]


def pulse_state(state: str) -> None:
    global _state
    st = (state or "idle").strip() or "idle"
    with _lock:
        prev = _state
        _state = st
    if st == prev:
        return
    if st == "thinking":
        pulse(["super:ada", "super:grok", "super:memory", "super:cookie"], kind="think", intensity=0.7)
    elif st == "speaking":
        pulse(["super:ada"], kind="speak", intensity=0.45)
    elif st in {"vision", "browser"}:
        pulse(["super:tools", "super:google"], kind="read", intensity=0.7)
    elif st == "phone":
        pulse(["super:tools"], kind="read", intensity=0.6)


def _tool_kind(key: str) -> str:
    k = (key or "").lower()
    if any(w in k for w in ("compact", "merge", "integrat", "cluster")):
        return "integrate"
    if any(w in k for w in ("create_file", "create")):
        return "create"
    if any(w in k for w in ("write", "replace", "edit", "strreplace")):
        return "write"
    if any(w in k for w in ("read", "view", "list", "grep", "glob")):
        return "read"
    return "read"


def pulse_tool(spec: str) -> None:
    raw = (spec or "").strip()
    if not raw:
        return
    name, _, extra = raw.partition("|")
    key = name.lower()
    nodes = ["super:ada", "super:grok"]
    for needle, mapped in TOOL_NODES.items():
        if needle in key:
            nodes = ["super:ada", "super:grok", *mapped]
            break
    extra_l = extra.lower().replace("\\", "/")
    if "memory.md" in extra_l or "冷記憶" in extra_l:
        nodes.append("super:memory")
    if "/brain/" in extra_l or extra_l.endswith("brain") or "/topics/" in extra_l:
        nodes.extend(["super:vault", "super:cosmos"])
    kind = _tool_kind(key)
    if kind in {"read", "write", "create", "integrate"} and "super:cosmos" not in nodes:
        nodes.append("super:cosmos")
    # 去重，保持順序
    seen: list[str] = []
    for nid in nodes:
        if nid not in seen:
            seen.append(nid)
    pulse(seen, kind=kind, extra=extra or name, intensity=1.15)


def poll_traffic(*, since: int = 0) -> dict:
    with _lock:
        events = [p for p in _pulses if int(p.get("seq") or 0) > int(since or 0)]
        state = _state
        seq = _seq
    return {"pulses": events[-40:], "state": state, "seq": seq}


_brief: dict | None = None
_brief_seq = 0


def push_brief(
    title: str,
    body: str,
    links: list | None = None,
    *,
    user: str = "",
) -> None:
    global _brief, _brief_seq
    serial = []
    for item in links or []:
        if hasattr(item, "url"):
            serial.append(
                {
                    "title": str(getattr(item, "title", "") or item.url),
                    "url": str(item.url),
                }
            )
        elif isinstance(item, dict) and item.get("url"):
            serial.append(
                {
                    "title": str(item.get("title") or item.get("url")),
                    "url": str(item.get("url")),
                }
            )
    with _lock:
        _brief_seq += 1
        _brief = {
            "seq": _brief_seq,
            "title": (title or "總結").strip(),
            "body": (body or "").strip(),
            "user": (user or "").strip(),
            "links": serial,
            "ts": time.time(),
        }
    pulse(["super:ada", "super:google"], kind="brief", intensity=0.7)


def poll_brief() -> dict:
    with _lock:
        return dict(_brief) if _brief else {}


def push_stream(*, user: str = "", body: str = "", done: bool = False) -> None:
    """HUD Ask 即時輸出，對齊 Grok Build CLI 書面 markdown。"""
    global _stream
    with _lock:
        seq = int(_stream.get("seq") or 0) + 1
        prev_user = str(_stream.get("user") or "")
        _stream = {
            "seq": seq,
            "user": (user or prev_user).strip(),
            "body": body or "",
            "done": bool(done),
            "ts": time.time(),
        }


def poll_stream() -> dict:
    with _lock:
        return dict(_stream)
