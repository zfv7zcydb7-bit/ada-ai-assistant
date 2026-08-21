"""Cursor 工作區：打開專案、交辦 Agent。跟意圖揀 Jarvis／Auto Trader／MEP。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import config
from .tools import ToolResult

HANDOFF_RE = re.compile(
    r"("
    r"用\s*cursor|叫\s*cursor|交俾\s*cursor|交给\s*cursor|"
    r"cursor\s*(幫我|帮我|改|做|睇|看)"
    r")",
    re.I,
)
OPEN_WS_RE = re.compile(
    r"("
    r"(打開|开启|開啟|開)\s*(cursor|工作區|工作区|專案|项目)|"
    r"(打開|开启|開啟|開).*(jarvis|auto\s*trader|交易|期權|期权|mep)|"
    r"cursor\s*(工作區|工作区|專案|项目)|"
    r"切去\s*(jarvis|auto\s*trader|交易|mep)"
    r")",
    re.I,
)
LIST_WS_RE = re.compile(
    r"("
    r"(有咩|邊個|哪些|列出).*(工作區|工作区|專案|项目)|"
    r"cursor.*(開緊|开着|工作區|工作区)|"
    r"而家.*(工作區|工作区|cursor)"
    r")",
    re.I,
)

STORAGE = Path.home() / "AppData/Roaming/Cursor/User/globalStorage/storage.json"
AGENTIC = Path.home() / "AI Agentic"
SMART = Path.home() / "AI 智能體"


def is_cursor_request(text: str) -> bool:
    t = text or ""
    return bool(HANDOFF_RE.search(t) or OPEN_WS_RE.search(t) or LIST_WS_RE.search(t))


def is_cursor_handoff(text: str) -> bool:
    return bool(HANDOFF_RE.search(text or ""))


def wants_cursor_local(text: str) -> bool:
    t = text or ""
    return bool(OPEN_WS_RE.search(t) or LIST_WS_RE.search(t)) and not HANDOFF_RE.search(t)


def _cursor_bin() -> str | None:
    found = shutil.which("cursor")
    if found:
        return found
    guess = Path.home() / "AppData/Local/Programs/cursor/resources/app/bin/cursor.cmd"
    if guess.exists():
        return str(guess)
    return None


def _decode_file_uri(uri: str) -> Path | None:
    if not uri.startswith("file:"):
        return None
    parsed = urlparse(uri)
    raw = unquote(parsed.path or "")
    if raw.startswith("/") and re.match(r"^/[A-Za-z]:", raw):
        raw = raw[1:]
    p = Path(raw)
    return p if p.exists() else None


def _known_roots() -> list[Path]:
    return [p for p in (AGENTIC, SMART) if p.is_dir()]


def _prefer_path(old: Path, new: Path) -> Path:
    def score(p: Path) -> tuple[int, int, float]:
        s = str(p)
        return (
            1 if "AI Agentic" in s else 0,
            1 if (p / "strategies").is_dir() else 0,
            p.stat().st_mtime if p.exists() else 0.0,
        )

    return new if score(new) >= score(old) else old


def catalog() -> list[tuple[str, Path]]:
    """(口語名, 路徑)。同名專案優先 AI Agentic。"""
    found: dict[str, Path] = {}

    def add(path: Path) -> None:
        if not path.is_dir():
            return
        key = path.name.lower()
        if key in found:
            found[key] = _prefer_path(found[key], path)
        else:
            found[key] = path

    if STORAGE.exists():
        try:
            data = json.loads(STORAGE.read_text(encoding="utf-8"))
            workspaces = ((data.get("profileAssociations") or {}).get("workspaces") or {})
            for uri in workspaces:
                p = _decode_file_uri(str(uri))
                if p:
                    add(p)
        except Exception:
            pass
    for root in _known_roots():
        for child in sorted(root.iterdir()):
            if child.is_dir() and child.name not in {".venv", "node_modules", ".git"}:
                add(child)
    return [(path.name, path) for path in found.values()]


def _match_workspace(text: str) -> Path | None:
    t = (text or "").lower()
    items = catalog()
    by_name = {name.lower(): path for name, path in items}

    rules = [
        (r"jarvis|賈維斯|贾维斯", "jarvis"),
        (r"mep", "mep agent"),
        (r"atm.?options|期權機械|期权机械", None),
        (r"auto\s*trader|交易|期權|期权|美股|機械人|机械人|trader", "auto trader"),
    ]
    if re.search(r"atm.?options|期權機械|期权机械", t):
        for name, path in items:
            if "atm_options" in str(path).lower() or path.name.lower() == "atm_options":
                return path
        trader = by_name.get("auto trader")
        if trader:
            nested = trader / "strategies" / "atm_options"
            if nested.is_dir():
                return nested
        agentic_nested = AGENTIC / "Auto Trader" / "strategies" / "atm_options"
        if agentic_nested.is_dir():
            return agentic_nested
    for pat, key in rules:
        if key and re.search(pat, t):
            if key in by_name:
                return by_name[key]
            for name, path in items:
                if key in name.lower():
                    return path
    # 講咗專案名
    for name, path in items:
        if name.lower() in t:
            return path
    return None


def _default_workspace() -> Path:
    items = catalog()
    for name, path in items:
        if name.lower() == "jarvis":
            return path
    return items[0][1] if items else config.BASE_DIR


def _spoken_name(path: Path) -> str:
    return path.name


def _launch(folder: Path | None = None, goto: Path | None = None) -> str | None:
    exe = _cursor_bin()
    if not exe:
        return "搵唔到 Cursor。請確認已安裝。"
    args = [exe]
    if folder:
        args.extend(["-r", str(folder)])
    else:
        args.append("-r")
    if goto:
        args.extend(["-g", str(goto)])
    try:
        subprocess.Popen(
            args,
            cwd=str(folder or config.BASE_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as exc:
        return f"開 Cursor 失敗：{exc}"
    return None


def try_cursor_local(text: str) -> ToolResult | None:
    t = text or ""
    if LIST_WS_RE.search(t) and not OPEN_WS_RE.search(t) and not HANDOFF_RE.search(t):
        names = [n for n, _ in catalog()]
        if not names:
            return ToolResult("未發現 Cursor 工作區。")
        if len(names) == 1:
            return ToolResult(f"工作區有 {names[0]}。")
        return ToolResult("工作區有 " + "、".join(names) + "。")
    if not OPEN_WS_RE.search(t) or HANDOFF_RE.search(t):
        return None
    ws = _match_workspace(t)
    if ws is None and re.search(r"jarvis|auto\s*trader|交易|期權|mep", t, re.I):
        return ToolResult("搵唔到呢個工作區。")
    if ws is None:
        err = _launch()
        if err:
            return ToolResult(err)
        return ToolResult("已經打開 Cursor。")
    err = _launch(ws)
    if err:
        return ToolResult(err)
    return ToolResult(f"已經喺 Cursor 打開 {_spoken_name(ws)} 工作區。")


def handoff_to_cursor(user_text: str) -> ToolResult:
    """寫入任務單並用 Cursor 打開對應工作區。"""
    exe = _cursor_bin()
    if not exe:
        return ToolResult("搵唔到 Cursor。請確認已安裝 Cursor，而且 cursor 指令喺 PATH。")

    ws = _match_workspace(user_text) or _default_workspace()
    inbox = ws / ".cursor" / "jarvis-inbox.md"
    inbox.parent.mkdir(parents=True, exist_ok=True)
    body = (
        f"# Jarvis 交辦\n\n"
        f"- 時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"- 來源：語音管家 Jarvis\n"
        f"- 工作區：{ws}\n\n"
        f"## 用戶原話\n\n{user_text.strip()}\n\n"
        f"## 請 Cursor Agent 做\n\n"
        f"喺呢個倉庫跟據上面意圖改碼或查問題。"
        f"不要 commit，除非用戶明確要求。不要改 `.env` 或把密鑰寫入檔案。\n"
    )
    inbox.write_text(body, encoding="utf-8")
    err = _launch(ws, inbox)
    if err:
        return ToolResult(err)
    return ToolResult(
        f"已經喺 Cursor 打開 {_spoken_name(ws)} 同任務單。你喺編輯器確認就可以用 Agent。"
    )


def handoff_evolution(brief: str, *, status: str = "進行中") -> ToolResult:
    """寫自主進化任務單並打開 Jarvis 工作區（可見、唔阻自動）。"""
    ws = config.BASE_DIR
    inbox = ws / ".cursor" / "jarvis-evolve.md"
    inbox.parent.mkdir(parents=True, exist_ok=True)
    body = (
        f"# Jarvis 自主進化\n\n"
        f"- 時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"- 狀態：{status}\n"
        f"- 引擎：Grok Build CLI（無人值守改碼）\n"
        f"- 工作區：{ws}\n\n"
        f"## 今次 brief\n\n{brief.strip()}\n\n"
        f"## 護欄\n\n"
        f"- 只改 `jarvis/`、`scripts/`、`.cursor/`\n"
        f"- 不要改 `.env`、OAuth、密鑰；不要 push\n"
        f"- smoke 失敗會自動回滾\n"
    )
    inbox.write_text(body, encoding="utf-8")
    err = _launch(ws, inbox)
    if err:
        return ToolResult(err)
    return ToolResult(f"已喺 Cursor 打開 Jarvis 進化任務單（{status}）。")
