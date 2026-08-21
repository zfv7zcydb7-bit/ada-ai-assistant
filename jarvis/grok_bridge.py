"""把改碼任務交俾本機 Grok Build CLI（你已安裝嘅 grok / agent）。"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import config
from .heartbeat import STATE_DIR, ensure_state_dir
from .tools import ToolResult

GROK_RE = re.compile(
    r"("
    r"用\s*grok|叫\s*grok|grok\s*build|grok\s*cli|"
    r"自我更新|更新自己|改自己|改\s*jarvis|升級自己"
    r")",
    re.I,
)


def is_grok_request(text: str) -> bool:
    return bool(GROK_RE.search(text or ""))


def _grok_bin() -> str | None:
    found = shutil.which("grok")
    if found:
        return found
    guess = Path.home() / ".grok" / "bin" / "grok.exe"
    if guess.exists():
        return str(guess)
    agent = shutil.which("agent")
    if agent and "grok" in agent.lower():
        return agent
    return None


def handoff_to_grok(user_text: str) -> ToolResult:
    """開一個新終端跑 Grok Build（互動，工具仍要你喺視窗確認）。"""
    exe = _grok_bin()
    if not exe:
        return ToolResult("搵唔到 Grok Build CLI。請確認 grok 指令可用。")

    ensure_state_dir()
    prompt_path = STATE_DIR / "grok-task.txt"
    prompt = (
        f"你喺 Jarvis 專案工作目錄。用戶用語音交辦：\n{user_text.strip()}\n\n"
        "規則：只改呢個專案；不要 commit；不要讀或改 .env 同任何密鑰；"
        "完成後用兩句中文總結你改咗咩。\n"
        f"（交辦時間 {datetime.now().strftime('%Y-%m-%d %H:%M')}）\n"
    )
    prompt_path.write_text(prompt, encoding="utf-8")

    args = [exe, "--cwd", str(config.BASE_DIR), prompt]
    kwargs: dict = {
        "cwd": str(config.BASE_DIR),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE

    try:
        subprocess.Popen(args, **kwargs)
    except Exception as exc:
        return ToolResult(f"開 Grok Build 失敗：{exc}")

    return ToolResult(
        "已經開咗 Grok Build 視窗改 Jarvis。你喺嗰個視窗確認工具權限就得，我唔會擅自全自動批准。"
    )
