"""Ada 自主開工具 + 決定要唔要出總結頁。"""

from __future__ import annotations

import re
import time

from .actions import open_url
from . import config

_last: dict[str, float] = {}

BLOCK_RE = re.compile(r"(唔好打開|不要打开|唔使開|唔好開|不要開|別開|别开)", re.I)

TOOL_OPEN = [
    (re.compile(r"(gmail|郵件|電郵|电邮|未讀|未读|inbox|信箱)", re.I), "gmail", "https://mail.google.com"),
    (re.compile(r"(行事曆|行事历|日曆|日历|會議|会议|行程|calendar|agenda)", re.I), "calendar", "https://calendar.google.com"),
    (re.compile(r"(google\s*drive|雲端硬碟|云端硬盘|\bdrive\b)", re.I), "drive", "https://drive.google.com"),
    (re.compile(r"(whats\s*app|whatsapp)", re.I), "whatsapp", "whatsapp://"),
    (re.compile(r"\boutlook\b", re.I), "outlook", None),
]

# 只有用戶明確要求，或者真係長篇深度分析報告，先寫／打開總結頁
BRIEF_ASK_RE = re.compile(
    r"("
    r"(?:寫|出|開|打開|畀|給|發|做|整).{0,6}(?:總結頁|总结页|摘要頁|說明頁)|"
    r"(?:總結頁|总结页|摘要頁|說明頁).{0,8}(?:開|打開|畀我|給我|睇下|看看)|"
    r"打開總結|打开总结|開總結頁|开总结页|"
    r"(?:show|open|write)\s+(?:a\s+)?(?:brief|summary)\s*(?:page)?"
    r")",
    re.I,
)
ASK_DEEP_RE = re.compile(
    r"("
    r"深度分析|分析報告|審計|审计|post[\s\-]*mortem|"
    r"根因|點解虧|点解亏|虧錢原因|亏损原因|"
    r"交易檢討|交易检讨|策略檢討|回測分析|"
    r"詳細分析|详细分析|對比分析|对比分析"
    r")",
    re.I,
)
SECTION_RE = re.compile(
    r"("
    r"根因|可以點改善|一句總結|最有效|"
    r"結構問題|出場原因|標的最差|務實|"
    r"建議|下一步|結論|结论|改善"
    r")",
)
NUMBERED_RE = re.compile(r"(?:^|[。\s])(\d{1,2})[\.、．)]\s*\S")


def _compact_len(text: str) -> int:
    return len(re.sub(r"\s+", "", text or ""))


def is_deep_report(user_text: str, body: str = "") -> bool:
    """長篇、有結構嘅分析報告先算——短答／日常指令唔中。"""
    compact = _compact_len(body)
    if compact < 650:
        return False
    score = 0
    if compact >= 1800:
        score += 2
    elif compact >= 1000:
        score += 1
    nums = NUMBERED_RE.findall(body or "")
    if len(set(nums)) >= 4:
        score += 2
    elif len(set(nums)) >= 2:
        score += 1
    if SECTION_RE.search(body or ""):
        score += 1
    if ASK_DEEP_RE.search(user_text or "") or ASK_DEEP_RE.search(body or ""):
        score += 1
    # 交易／數字密集報告
    if len(re.findall(r"\$[\d,]+|\d+%", body or "")) >= 6:
        score += 1
    return score >= 3


def spoken_teaser(body: str) -> str:
    """深度報告朗讀用：拎最後一句總結，唔讀全文。"""
    text = re.sub(r"\s+", " ", body or "").strip()
    if not text:
        return "深度分析完成，總結喺圖譜左邊「總結」分頁。"
    m = re.search(
        r"(一句總結[^。]{8,180}。|最有效三刀[^。]{8,160}。|結論[^。]{8,160}。)",
        text,
    )
    if m:
        bit = m.group(0).strip()
    return f"分析完成，總結喺左邊「總結」分頁。{bit}"
    parts = [p.strip() for p in re.split(r"(?<=[。！？])", text) if p.strip()]
    tail = parts[-1] if parts else text
    if len(tail) > 140:
        tail = tail[:140].rstrip("，, ") + "。"
    return f"分析完成，總結喺左邊「總結」分頁。{tail}"


def _cooldown(key: str, sec: float = 90.0) -> bool:
    now = time.monotonic()
    if now - _last.get(key, 0) < sec:
        return False
    _last[key] = now
    return True


def wants_briefing(user_text: str, spoken: str = "") -> bool:
    if BRIEF_ASK_RE.search(user_text or ""):
        return True
    return is_deep_report(user_text, spoken)


def open_related_tools(user_text: str) -> list[str]:
    t = user_text or ""
    if BLOCK_RE.search(t):
        return []
    opened: list[str] = []
    for cre, key, url in TOOL_OPEN:
        if not cre.search(t):
            continue
        if not _cooldown(key):
            continue
        if key == "outlook":
            try:
                from .outlook import open_outlook

                open_outlook(classic=True)
                opened.append("Outlook")
            except Exception as exc:
                print(f"[auto] Outlook：{exc}")
            continue
        if key == "whatsapp":
            try:
                from .whatsapp import open_app

                open_app()
                opened.append("WhatsApp")
            except Exception as exc:
                print(f"[auto] WhatsApp：{exc}")
            continue
        if url and open_url(url):
            opened.append(key)
    return opened


def present(user_text: str, spoken: str, *, raw: str = "", panel=None) -> str | None:
    """開相關工具；需要時寫總結頁。回傳總結頁路徑。"""
    opened = open_related_tools(user_text)
    if opened:
        print(f"[auto] 已開：{', '.join(opened)}")
    body = (raw or spoken or "").strip()
    if not wants_briefing(user_text, body):
        return None
    from .briefing import publish

    title = "總結"
    if is_deep_report(user_text, body):
        title = "深度分析"
    elif re.search(r"(行程|會議|calendar)", user_text, re.I):
        title = "今日行程"
    elif re.search(r"(安排|計劃|規劃|work)", user_text, re.I):
        title = "安排建議"
    elif re.search(r"(解釋|分析|點解|點樣)", user_text, re.I):
        title = "說明"
    path = publish(title=title, user=user_text, body=body, open_it=False)
    try:
        from .graph_bridge import push_brief, request_focus
        from .actions import extract_links

        request_focus(title, meta="brief")
        push_brief(title, body, extract_links(body), user=user_text)
    except Exception:
        pass
    return str(path)
