"""朗讀開關：靜音模式唔播 edge-tts，圖譜同光球共用。"""

from __future__ import annotations

import json
from pathlib import Path

from . import config

PREF = Path(str(config.MEMORY_DIR)) / "voice_prefs.json"
_listeners: list = []


def is_muted() -> bool:
    if not PREF.exists():
        return False
    try:
        data = json.loads(PREF.read_text(encoding="utf-8"))
        return bool(data.get("mute"))
    except Exception:
        return False


def set_muted(on: bool) -> bool:
    PREF.parent.mkdir(parents=True, exist_ok=True)
    flag = bool(on)
    PREF.write_text(json.dumps({"mute": flag}, ensure_ascii=False, indent=2), encoding="utf-8")
    for fn in list(_listeners):
        try:
            fn(flag)
        except Exception:
            pass
    return flag


def register_listener(fn) -> None:
    if fn not in _listeners:
        _listeners.append(fn)
