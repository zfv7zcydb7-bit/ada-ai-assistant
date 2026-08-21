"""自動排今日工作區塊：寫本地 schedule，嘗試寫入 Google 行事曆。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from . import config
from .google_brief import HK, list_upcoming_meetings


def schedule_path() -> Path:
    p = Path(str(config.MEMORY_DIR)) / "schedule.md"
    return p


def _overlaps(start: datetime, minutes: int, busy: list[datetime]) -> bool:
    end = start + timedelta(minutes=minutes)
    for b in busy:
        b_end = b + timedelta(minutes=50)
        if start < b_end and end > b:
            return True
    return False


def _try_insert(summary: str, start: datetime, minutes: int) -> bool:
    try:
        from .google_brief import _calendar_service

        svc = _calendar_service()
        end = start + timedelta(minutes=minutes)
        body = {
            "summary": f"[Ada] {summary}",
            "description": "Ada 自動安排。可喺 Google 行事曆改或刪。",
            "start": {"dateTime": start.isoformat(), "timeZone": "Asia/Hong_Kong"},
            "end": {"dateTime": end.isoformat(), "timeZone": "Asia/Hong_Kong"},
        }
        svc.events().insert(calendarId="primary", body=body).execute()
        return True
    except Exception as exc:
        print(f"[planner] Google 寫入略過：{exc}")
        return False


def plan_today(*, force: bool = False) -> str:
    today = datetime.now(HK).strftime("%Y-%m-%d")
    marker = Path(str(config.MEMORY_DIR)) / f"plan-{today}.flag"
    if marker.exists() and not force:
        return ""
    now = datetime.now(HK)
    try:
        upcoming = list_upcoming_meetings(hours=16)
    except Exception as exc:
        print(f"[planner] 讀行程：{exc}")
        upcoming = []
    busy = [e["start"] for e in upcoming if e["start"].date() == now.date()]
    blocks = [
        (now.replace(hour=9, minute=30, second=0, microsecond=0), 90, "專注工作／AI 研究"),
        (now.replace(hour=15, minute=0, second=0, microsecond=0), 45, "跟進郵件同任務"),
        (now.replace(hour=18, minute=30, second=0, microsecond=0), 40, "運動／休息"),
    ]
    lines = [f"# Ada 今日安排 {today}", ""]
    placed: list[str] = []
    for start, mins, title in blocks:
        if start < now - timedelta(minutes=20):
            continue
        if _overlaps(start, mins, busy):
            lines.append(f"- 跳過 {title}（同現有會議撞期）")
            continue
        wrote = _try_insert(title, start, mins)
        hh = start.strftime("%H:%M")
        tag = "已寫入 Google" if wrote else "本機建議"
        lines.append(f"- {hh} {title}（{mins} 分鐘，{tag}）")
        placed.append(f"{hh} {title}")
        busy.append(start)
    if upcoming:
        lines.append("")
        lines.append("## 已有會議")
        for e in upcoming[:8]:
            if e["start"].date() == now.date():
                lines.append(f"- {e['start'].strftime('%H:%M')} {e['title']}")
    text = "\n".join(lines) + "\n"
    schedule_path().write_text(text, encoding="utf-8")
    marker.write_text(today, encoding="utf-8")
    try:
        from .graph_bridge import request_focus

        request_focus("Google", meta="plan")
        from .briefing import publish

        publish(title="今日自動安排", user="管家循環", body="\n".join(placed) or "今日會議已滿，冇加新區塊。", open_it=False)
    except Exception:
        pass
    if not placed:
        return "今日會議已排滿，我冇再加新區塊。"
    return "我幫你排咗今日工作區塊：" + "；".join(placed) + "。"
