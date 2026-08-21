"""多模型換腦：語音切 provider。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import config

PREF = Path(str(config.MEMORY_DIR)) / "brain_provider.json"

SWITCH_RE = re.compile(
    r"("
    r"換腦|换脑|切換大腦|切换大脑|切腦|切脑|"
    r"用\s*(grokcli|grok|ollama|hybrid|openrouter|copilot|cursor)|"
    r"switch\s*(brain|model|provider)|"
    r"而家用緊邊個腦|现在用哪个脑|邊個大腦|哪个大脑|"
    r"公司電腦|公司机|zscaler"
    r")",
    re.I,
)

ALIASES = {
    "grokcli": "grokcli",
    "grok cli": "grokcli",
    "grok": "grok",
    "xai": "grok",
    "ollama": "ollama",
    "本地": "ollama",
    "hybrid": "hybrid",
    "混合": "hybrid",
    "openrouter": "openrouter",
    "or": "openrouter",
    "copilot": "copilot",
    "copilotcli": "copilot",
    "copilot cli": "copilot",
    "gh copilot": "copilot",
    "cursor": "cursor",
    "cursorcli": "cursor",
    "cursor cli": "cursor",
    "cursor agent": "cursor",
    "公司腦": "cursor",
    "公司脑": "cursor",
}


def wants_switch(text: str) -> bool:
    return bool(SWITCH_RE.search(text or ""))


def current_provider() -> str:
    if PREF.exists():
        try:
            data = json.loads(PREF.read_text(encoding="utf-8"))
            p = str(data.get("provider") or "").lower()
            if p:
                return p
        except Exception:
            pass
    return (config.BRAIN_PROVIDER or "cursor").lower()


def provider_label(provider: str | None = None) -> str:
    p = (provider or current_provider() or "").lower()
    if p in {"cursor", "cursorcli", "cursor-cli", "cursoragent"}:
        model = str(getattr(config, "CURSOR_CLI_MODEL", "") or "").strip()
        return "Cursor CLI" if not model else f"Cursor CLI（{model}）"
    if p in {"copilot", "copilotcli", "ghcopilot"}:
        model = str(getattr(config, "COPILOT_CLI_MODEL", "auto") or "auto")
        return "Copilot CLI" if model in {"auto", ""} else f"Copilot CLI（{model}）"
    if p in {"grokcli", "grok-cli", "cli"}:
        model = str(getattr(config, "GROK_CLI_MODEL", "grok-4.6") or "grok-4.6")
        return f"Grok Build CLI（{model}）"
    if p == "hybrid":
        return "hybrid"
    if p == "ollama":
        return f"Ollama（{getattr(config, 'OLLAMA_MODEL', '')}）"
    if p == "openrouter":
        return "OpenRouter"
    if p == "grok":
        return f"Grok API（{getattr(config, 'GROK_MODEL', 'grok-4.6')}）"
    return p or "Ada"


def set_provider(name: str) -> str:
    key = ALIASES.get(name.lower().strip(), name.lower().strip())
    if key not in {"grokcli", "grok", "ollama", "hybrid", "openrouter", "copilot", "cursor"}:
        return f"唔識「{name}」呢個腦。可選 grokcli、cursor、copilot、grok、ollama、hybrid、openrouter。"
    if key == "openrouter" and not (config.OPENROUTER_API_KEY or "").strip():
        return "OpenRouter 未設 OPENROUTER_API_KEY。"
    PREF.write_text(
        json.dumps({"provider": key}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    config.BRAIN_PROVIDER = key
    return f"已換腦去 {key}。"


def apply_saved() -> None:
    p = current_provider()
    config.BRAIN_PROVIDER = p


def try_switch(text: str):
    from .tools import ToolResult

    t = (text or "").strip()
    if not wants_switch(t):
        return None
    if re.search(r"公司電腦|公司机|zscaler|搬去公司|搬到公司", t, re.I):
        from .corp import diagnose

        return ToolResult(diagnose())
    if re.search(r"而家用緊|现在用|邊個大腦|哪个大脑|what\s*brain", t, re.I):
        return ToolResult(f"而家大腦係 {current_provider()}。")
    m = re.search(
        r"(?:換|换|切|用)\s*(?:腦|脑|去|到|成)?\s*"
        r"(grokcli|grok\s*cli|grok|ollama|hybrid|openrouter|copilot|copilot\s*cli|cursor|cursor\s*cli|本地|混合|or|xai|公司腦|公司脑)",
        t,
        re.I,
    )
    if not m:
        return ToolResult(
            f"而家係 {current_provider()}。"
            "可以講：換腦 cursor、換腦 copilot、換腦 grokcli。",
            followup=True,
        )
    return ToolResult(set_provider(m.group(1)))
