"""任務過程紀錄：Cursor 式思考／讀檔／改檔，寫 D 盤 logs，畀 HUD 顯示。"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from . import config

_lock = threading.Lock()
_seq = 0
_events: list[dict] = []
_MAX = 400
_turn_t0 = 0.0
_thought_t0 = 0.0
_thought_seq = 0
_current = "待命"
_user = ""
_turn_extras: list[str] = []

KIND_LABEL = {
    "thought": "思考",
    "read": "讀檔",
    "edit": "改檔",
    "write": "寫檔",
    "grep": "Grep",
    "search": "搜尋",
    "bash": "指令",
    "status": "狀態",
    "local": "本機",
    "result": "結果",
    "done": "完成",
    "error": "錯誤",
}


def log_dir() -> Path:
    d = Path(str(getattr(config, "CHAT_LOG_DIR", Path(str(config.MEMORY_DIR)) / "logs")))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _jsonl_path() -> Path:
    return log_dir() / f"trace-{datetime.now().strftime('%Y-%m-%d')}.jsonl"


def _md_path() -> Path:
    return log_dir() / f"trace-{datetime.now().strftime('%Y-%m-%d')}.md"


def current() -> str:
    with _lock:
        return _current


def snapshot(*, since: int = 0) -> dict:
    with _lock:
        items = [e for e in _events if int(e.get("seq") or 0) > int(since or 0)]
        return {
            "seq": _seq,
            "current": _current,
            "user": _user,
            "items": items[-120:],
        }


def _append_files(event: dict) -> None:
    line = json.dumps(event, ensure_ascii=False)
    try:
        with _jsonl_path().open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    try:
        p = _md_path()
        if not p.exists():
            p.write_text("# Ada 處理過程\n\n", encoding="utf-8")
        kind = event.get("kind") or ""
        title = event.get("title") or ""
        detail = event.get("detail") or ""
        ts = event.get("clock") or ""
        extra = f"  {detail}" if detail else ""
        with p.open("a", encoding="utf-8") as fh:
            fh.write(f"- `{ts}` **{kind}** {title}{extra}\n")
    except OSError:
        pass


def emit(kind: str, title: str, *, detail: str = "", extra: str = "") -> dict:
    global _seq, _current
    now = time.time()
    clock = datetime.now().strftime("%H:%M:%S")
    elapsed = 0.0
    with _lock:
        if _turn_t0:
            elapsed = time.monotonic() - _turn_t0
        _seq += 1
        event = {
            "seq": _seq,
            "ts": now,
            "clock": clock,
            "kind": kind,
            "title": (title or "")[:180],
            "detail": (detail or "")[:500],
            "extra": (extra or "")[:240],
            "elapsed_s": round(elapsed, 1),
            "label": KIND_LABEL.get(kind, kind),
        }
        last = _events[-1] if _events else None
        if (
            last
            and last.get("kind") == event["kind"]
            and last.get("title") == event["title"]
            and (last.get("detail") or "")[:80] == (event["detail"] or "")[:80]
        ):
            last["count"] = int(last.get("count") or 1) + 1
            last["ts"] = now
            last["clock"] = clock
            last["elapsed_s"] = event["elapsed_s"]
            return last
        _events.append(event)
        if len(_events) > _MAX:
            del _events[: len(_events) - _MAX]
        if kind == "done":
            _current = "完成"
        elif kind == "error":
            _current = title or "出錯"
        elif kind != "thought":
            _current = title or kind
    _append_files(event)
    return event


def begin_turn(user_text: str = "") -> None:
    global _turn_t0, _thought_t0, _thought_seq, _current, _user, _turn_extras
    with _lock:
        _turn_t0 = time.monotonic()
        _thought_t0 = _turn_t0
        _thought_seq = 0
        _user = (user_text or "").strip()[:160]
        _current = "思考中"
        _turn_extras = []
    emit("status", "思考中", detail=_user)


def turn_extras() -> list[str]:
    with _lock:
        return list(_turn_extras)


def tick_thought() -> None:
    global _thought_seq, _seq, _current
    with _lock:
        if not _thought_t0:
            return
        seconds = time.monotonic() - _thought_t0
        title = f"Thought for {max(1, int(seconds))}s" if seconds >= 1 else "Thought briefly"
        if _thought_seq:
            for ev in reversed(_events):
                if ev.get("seq") == _thought_seq:
                    ev["title"] = title
                    ev["elapsed_s"] = round(seconds, 1)
                    _current = title
                    return
        _seq += 1
        ev = {
            "seq": _seq,
            "ts": time.time(),
            "clock": datetime.now().strftime("%H:%M:%S"),
            "kind": "thought",
            "title": title,
            "detail": "",
            "extra": "",
            "elapsed_s": round(seconds, 1),
            "label": "Thought",
        }
        _events.append(ev)
        _thought_seq = _seq
        _current = title


def _file_label(path: str) -> str:
    raw = (path or "").replace("\\", "/").strip()
    if not raw:
        return ""
    name = raw.rstrip("/").split("/")[-1]
    m = re.search(r"[Ll](?:ines?\s*)?(\d+)(?:\s*[-–]\s*(\d+))?", raw)
    if m:
        a, b = m.group(1), m.group(2)
        return f"{name} L{a}" + (f"-{b}" if b else "")
    return name or raw[-48:]


def tool(spec: str) -> dict | None:
    global _thought_t0, _thought_seq
    raw = (spec or "").strip()
    if not raw:
        return None
    name, _, extra = raw.partition("|")
    key = name.lower().strip()
    path = _file_label(extra)
    extra_s = (extra or "").strip()
    if extra_s:
        with _lock:
            if extra_s not in _turn_extras and extra_s.lower() not in {
                "read_file",
                "grep",
                "list_dir",
                "read",
                "tool",
            }:
                _turn_extras.append(extra_s[:180])
                if len(_turn_extras) > 24:
                    del _turn_extras[: len(_turn_extras) - 24]
    if any(k in key for k in ("search_replace", "strreplace", "edit")):
        kind, title = "edit", f"改 {path or extra_s or name}"
    elif any(k in key for k in ("write", "create_file")):
        kind, title = "write", f"寫 {path or extra_s or name}"
    elif "grep" in key or key in {"rg", "search"}:
        kind, title = "grep", f"Grep {extra_s[:100] or name}"
    elif "glob" in key:
        kind, title = "search", f"Glob {extra_s[:100] or name}"
    elif any(k in key for k in ("web_search", "search_tool", "web_fetch")):
        kind, title = "search", f"上網 {extra_s[:100] or name}"
    elif any(k in key for k in ("bash", "terminal", "run_terminal", "powershell", "shell")):
        kind, title = "bash", extra_s[:120] or "跑指令"
    elif "list_dir" in key:
        kind, title = "read", f"列出 {path or extra_s or name}"
    elif any(k in key for k in ("read", "view")):
        kind, title = "read", f"讀 {path or extra_s or name}"
    else:
        kind, title = "status", extra_s[:120] or name
    with _lock:
        if _thought_t0:
            seconds = time.monotonic() - _thought_t0
            if _thought_seq:
                for ev in reversed(_events):
                    if ev.get("seq") == _thought_seq:
                        ev["title"] = (
                            f"想咗 {max(1, int(seconds))} 秒"
                            if seconds >= 1
                            else "稍想"
                        )
                        break
            _thought_t0 = time.monotonic()
            _thought_seq = 0
    return emit(kind, title, detail=extra_s, extra=name)


def tool_result(spec: str) -> dict | None:
    raw = (spec or "").strip()
    if not raw:
        return None
    name, _, extra = raw.partition("|")
    preview = (extra or "").strip()
    label = name.strip() if name.strip() and name.strip().lower() != "tool" else "指令"
    title = f"{label} 有結果" if preview else f"{label} 完成"
    return emit("result", title, detail=preview, extra=name)


def local_tool(name: str, spoken: str = "") -> dict:
    return emit("local", name, detail=(spoken or "")[:120])


def end_turn(*, ok: bool = True, detail: str = "") -> dict:
    global _thought_t0, _thought_seq
    with _lock:
        _thought_t0 = 0.0
        _thought_seq = 0
    return emit("done" if ok else "error", "完成" if ok else "失敗", detail=detail)
