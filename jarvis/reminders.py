"""排隊語音提醒；可帶確認（係／唔好）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Reminder:
    spoken: str
    ask: str | None = None
    kind: str = "info"
    payload: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return self.spoken
