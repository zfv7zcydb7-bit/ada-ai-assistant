"""從對白抽出工作、任務、習慣、消費（靜默寫入記憶同腦圖）。"""

from __future__ import annotations

import re

from .memory import SECRET_RE, remember

TASK_RE = re.compile(
    r"("
    r"(?:要|需要|記得|記住).{0,8}(?:完成|交|做|跟進)\s*(.+)"
    r"|(?:任務|task|todo|deadline|截止).{0,6}[:：]?\s*(.+)"
    r"|(?:今日|明天|聽日|呢個星期).{0,4}(?:要|會)\s*(.+)"
    r")",
    re.I,
)
HABIT2_RE = re.compile(
    r"(?:我(?:平時|成日|經常|每天|每日|習慣)).{0,4}(?:會|都)?\s*(.+)",
    re.I,
)
SPEND_RE = re.compile(
    r"(?:花咗|用咗|買咗|消費|spent)\s*(?:咗)?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:蚊|元|塊|港幣|HKD)?"
    r"(?:.{0,8}(?:喺|在|買|食|午餐|晚餐|咖啡))?(.{0,20})?",
    re.I,
)
PROJECT_RE = re.compile(
    r"(?:project|項目|專案)\s*([A-Za-z0-9\u4e00-\u9fff]{1,24}).{0,12}"
    r"(?:進度|progress)?\s*([0-9]{1,3})\s*%",
    re.I,
)


def capture_life(text: str) -> list[str]:
    t = (text or "").strip()
    if not t or len(t) < 5 or SECRET_RE.search(t):
        return []
    if re.search(r"[？?]|嗎\s*$|咩嘢|係咪", t):
        return []
    saved: list[str] = []

    def _put(fact: str) -> None:
        fact = re.sub(r"\s+", " ", fact).strip()[:180]
        if len(fact) < 6:
            return
        msg = remember(fact, silent=True)
        if msg == fact:
            saved.append(fact)
            print(f"[habits] {fact}")

    m = TASK_RE.search(t)
    if m:
        chunk = next((g for g in m.groups() if g and len(g.strip()) >= 2), "")
        if chunk:
            _put(f"任務：{chunk.strip()[:80]}")
    m = HABIT2_RE.search(t)
    if m and not re.search(r"(密碼|token)", m.group(1), re.I):
        _put(f"習慣：{m.group(1).strip()[:80]}")
    m = SPEND_RE.search(t)
    if m:
        amt = m.group(1)
        note = (m.group(2) or "消費").strip()[:40]
        _put(f"消費：{amt} {note}")
        try:
            from .workbook import add_spend

            add_spend(float(amt), note or "消費")
        except Exception as exc:
            print(f"[habits] excel spend：{exc}")
    m = PROJECT_RE.search(t)
    if m:
        name, pct = m.group(1).strip(), int(m.group(2))
        pct = max(0, min(100, pct))
        _put(f"專案：{name} 進度 {pct}%")
        try:
            from .workbook import set_project

            set_project(name, pct)
        except Exception as exc:
            print(f"[habits] excel project：{exc}")
    return saved
