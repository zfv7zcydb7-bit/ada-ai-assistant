"""本機管家工具：時間、資源、開瀏覽器／信箱／行事曆。唔經 xAI。"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .actions import open_url

TIME_RE = re.compile(
    r"(幾點|几点|幾多點|现在几点|而家幾點|而家几点|現在幾點|现在时间|而家幾多點|"
    r"what\s*time|current\s*time|幾點鐘)",
    re.I,
)
# 記住／入 memory ≠ 查 RAM。裸字 memory／van／資源太易誤中。
REMEMBER_HINT_RE = re.compile(
    r"("
    r"記住|记住|記得|记得|記低|记低|"
    r"入.{0,8}memory|寫入.{0,6}memory|冷記憶|"
    r"記喺|记在|記返|记返"
    r")",
    re.I,
)
RES_USAGE_RE = re.compile(
    r"(用量|使用量|佔用|用緊幾多|用咗幾|剩幾|幾多|percent|％|%|how\s+much|used)",
    re.I,
)
RES_NOUN_RE = re.compile(
    r"("
    r"記憶體|内存|內存|"
    r"\bram\b|"
    r"我個\s*(ram|van|溫)|"
    r"\bcpu\b|處理器|处理器|"
    r"磁碟|磁盘|硬碟|硬盘|磁盤|"
    r"disk\s*space"
    r")",
    re.I,
)
RES_SHORT_RE = re.compile(
    r"^[\s,，.。!！?？]*(hey\s+)?(ada[\s,，]*)?(而家)?(嘅|的)?(記憶體|内存|內存|ram|cpu|處理器|磁碟|硬碟)(用量|用幾多)?[\s,，.。!！?？]*$",
    re.I,
)
BROWSER_RE = re.compile(r"(打開|开启|開啟|開)\s*(瀏覽器|浏览器|chrome|edge|browser)", re.I)
GMAIL_RE = re.compile(r"(電郵|电邮|郵件|邮件|gmail|信箱|邮箱|email|inbox)", re.I)
CAL_RE = re.compile(r"(行事曆|行事历|日曆|日历|會議|会议|行程|calendar|schedule|agenda)", re.I)
DRIVE_RE = re.compile(r"(google\s*drive|雲端硬碟|云端硬盘|\bdrive\b|雲端檔|云端档)", re.I)
OPEN_RE = re.compile(r"(打開|开启|開啟|開)\s*", re.I)
MAIL_CONTENT_RE = re.compile(
    r"(睇|看|讀|读|未讀|未读|unread|有冇|有没有|摘要|內容|内容|inbox|最新|留意|報告|报告)",
    re.I,
)
CAL_CONTENT_RE = re.compile(
    r"(睇|看|讀|读|今日|今天|而家|未讀|有冇|有没有|行程|會議|会议|提醒|安排)",
    re.I,
)
# 「幫我安排今日行程／work-life」係規劃，唔好只回傳行程摘要就當做完
PLAN_DAY_RE = re.compile(
    r"("
    r"(?:幫我|帮我|請|请)?(?:安排|規劃|规划|計劃|计划|排).{0,24}(?:行程|日程|一天|全日)|"
    r"work[\s\-]*life|工作生活平衡"
    r")",
    re.I,
)
DRIVE_CONTENT_RE = re.compile(
    r"(睇|看|讀|读|搵|找|搜|檔|档|文件|資料夾|文件夹|有冇|有没有)",
    re.I,
)
OPEN_SITE_RE = re.compile(
    r"(打開|开启|開啟|開)\s*(youtube|youtu|github|google|淘寶|淘宝|微博)",
    re.I,
)


SITES = {
    "youtube": "https://www.youtube.com",
    "youtu": "https://www.youtube.com",
    "github": "https://github.com",
    "google": "https://www.google.com",
    "淘寶": "https://www.taobao.com",
    "淘宝": "https://www.taobao.com",
    "微博": "https://weibo.com",
}


@dataclass
class ToolResult:
    spoken: str
    handled: bool = True
    followup: bool = False
    refresh_memory: bool = False


def _mem_cpu_disk() -> str:
    try:
        import psutil  # type: ignore

        vm = psutil.virtual_memory()
        used_gb = (vm.total - vm.available) / (1024**3)
        total_gb = vm.total / (1024**3)
        cpu = psutil.cpu_percent(interval=0.25)
        parts = []
        for d in "CD":
            p = Path(f"{d}:\\")
            if p.exists():
                du = shutil.disk_usage(p)
                parts.append(f"{d}盤用咗 {du.used/1024**3:.0f} 出面 {du.total/1024**3:.0f} GB")
        disk = "，".join(parts) if parts else ""
        extra = f"處理器大約 {cpu:.0f}%。" if cpu is not None else ""
        disk_s = f"{disk}。" if disk else ""
        return (
            f"而家記憶體用咗 {used_gb:.1f} GB，總共 {total_gb:.0f} GB，大約 {vm.percent:.0f}%。"
            f"{extra}{disk_s}"
        )
    except Exception:
        pass

    # ctypes fallback — 記憶體
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        total = stat.ullTotalPhys / (1024**3)
        avail = stat.ullAvailPhys / (1024**3)
        used = total - avail
        c_disk = ""
        if Path("C:\\").exists():
            du = shutil.disk_usage("C:\\")
            c_disk = f"C盤用咗 {du.used/1024**3:.0f} 出面 {du.total/1024**3:.0f} GB。"
        return (
            f"而家記憶體用咗 {used:.1f} GB，總共 {total:.0f} GB，大約 {stat.dwMemoryLoad}%。"
            f"{c_disk}"
        )
    except Exception as exc:
        return f"讀資源失敗：{exc}"


def _now_spoken() -> str:
    now = datetime.now()
    wd = "一二三四五六日"[now.weekday()]
    return f"而家係 {now.hour} 點 {now.minute:02d} 分，星期{wd}。"


def looks_remember(text: str) -> bool:
    t = text or ""
    if not REMEMBER_HINT_RE.search(t):
        return False
    # 「記憶體」先當資源，唔當冷記憶
    if re.search(r"記憶體|内存|內存", t) and not re.search(r"冷記憶|記住|记住|記得|记得", t):
        return False
    return True


def wants_resources(text: str) -> bool:
    """查 RAM／CPU／磁碟用量。唔好因為英文 memory／「記住」誤中。"""
    t = (text or "").strip()
    if not t:
        return False
    if looks_remember(t) and not re.search(r"記憶體|内存|內存", t):
        return False
    if re.search(r"\bmemory\b", t, re.I) and not re.search(r"記憶體|内存|內存|\bram\b", t, re.I):
        if not RES_USAGE_RE.search(t):
            return False
    if RES_SHORT_RE.match(t):
        return True
    if not RES_NOUN_RE.search(t):
        return False
    if RES_USAGE_RE.search(t):
        return True
    # 短句淨係名詞：「RAM 呢」「CPU」
    compact = re.sub(r"[\s,，.。!！?？喂嘿ada]+", "", t, flags=re.I)
    return len(compact) <= 12


def wants_time(text: str) -> bool:
    t = text or ""
    if looks_remember(t) or wants_resources(t):
        return False
    if not TIME_RE.search(t):
        return False
    # 長句夾「幾點」但主旨係開會／記住，唔好報時間
    if len(t) > 36 and re.search(r"(記住|開會|會議|行程|gmail|打開)", t, re.I):
        return False
    return True


def is_hud_shortcut(text: str) -> bool:
    """圖譜 Ask 只有真正嘅短指令先走本機，其餘一律 Grok CLI。"""
    t = text or ""
    if not t.strip():
        return False
    from .memory import is_memory_command
    from .google_brief import wants_brief
    from .brain_switch import wants_switch
    from .automations import wants_automations

    return bool(
        is_memory_command(t)
        or wants_time(t)
        or wants_resources(t)
        or wants_brief(t)
        or wants_switch(t)
        or wants_automations(t)
    )


def is_local_task(text: str) -> bool:
    t = text or ""
    from .memory import is_memory_command
    from .google_brief import wants_brief
    from .whatsapp import wants_whatsapp
    from .cursor_bridge import wants_cursor_local
    from .outlook import wants_outlook
    from .evolve import wants_evolve
    from .phone import wants_phone
    from .vision import wants_vision
    from .browser_ops import wants_browser
    from .crm_invoice import wants_crm
    from .brain_switch import wants_switch
    from .workbook import wants_workbook
    from .trader_coach import wants_coach
    from .automations import wants_automations
    from .skill_catalog import wants_skills

    return bool(
        is_memory_command(t)
        or wants_time(t)
        or wants_resources(t)
        or BROWSER_RE.search(t)
        or _open_web_only(t, GMAIL_RE)
        or _open_web_only(t, CAL_RE)
        or _open_web_only(t, DRIVE_RE, extra_content=DRIVE_CONTENT_RE)
        or OPEN_SITE_RE.search(t)
        or wants_brief(t)
        or (
            not looks_remember(t)
            and CAL_RE.search(t)
            and CAL_CONTENT_RE.search(t)
            and not OPEN_RE.search(t)
            and not PLAN_DAY_RE.search(t)
        )
        or (
            not looks_remember(t)
            and GMAIL_RE.search(t)
            and MAIL_CONTENT_RE.search(t)
            and not OPEN_RE.search(t)
        )
        or wants_whatsapp(t)
        or wants_cursor_local(t)
        or wants_outlook(t)
        or wants_evolve(t)
        or wants_phone(t)
        or wants_vision(t)
        or wants_browser(t)
        or wants_crm(t)
        or wants_switch(t)
        or wants_workbook(t)
        or wants_coach(t)
        or wants_automations(t)
        or wants_skills(t)
        or PLAN_DAY_RE.search(t)
    )


def _open_web_only(
    text: str,
    topic_re: re.Pattern[str],
    *,
    extra_content: re.Pattern[str] | None = None,
) -> bool:
    """只係「打開網頁」，唔包括讀內容／未讀／今日行程／Drive 檔。"""
    if not topic_re.search(text):
        return False
    if MAIL_CONTENT_RE.search(text) or CAL_CONTENT_RE.search(text):
        return False
    if extra_content and extra_content.search(text):
        return False
    return bool(OPEN_RE.search(text))


def try_local(text: str, *, history: list[dict] | None = None) -> ToolResult | None:
    result = _try_local_body(text, history=history)
    if result and result.handled:
        try:
            from .trace import local_tool

            local_tool("本機指令", result.spoken)
        except Exception:
            pass
    return result


def _try_local_body(text: str, *, history: list[dict] | None = None) -> ToolResult | None:
    """能本機完成就直接做，唔經模型。"""
    t = text or ""
    if not t:
        return None
    try:
        from .cookie import try_fast

        hit = try_fast(t)
        if hit:
            return ToolResult(hit)
    except Exception:
        pass

    from .memory import try_memory
    from .whatsapp import try_whatsapp
    from .cursor_bridge import try_cursor_local
    from .outlook import try_outlook
    from .evolve import try_evolve
    from .phone import try_phone
    from .vision import try_vision
    from .desktop import try_desktop
    from .browser_ops import try_browser
    from .crm_invoice import try_crm
    from .brain_switch import try_switch
    from .workbook import try_workbook
    from .trader_coach import try_coach
    from .automations import try_automations
    from .skill_catalog import try_skills

    sw = try_switch(t)
    if sw:
        return sw
    sk = try_skills(t)
    if sk:
        return sk
    auto = try_automations(t)
    if auto:
        return auto
    ev = try_evolve(t)
    if ev:
        return ev
    ph = try_phone(t)
    if ph:
        return ph
    wa = try_whatsapp(t, history=history)
    if wa:
        return wa
    crm = try_crm(t)
    if crm:
        return crm
    wb = try_workbook(t)
    if wb:
        return wb
    coach = try_coach(t)
    if coach:
        return coach
    if PLAN_DAY_RE.search(t):
        from .planner import plan_today

        spoken = plan_today(force=True)
        return ToolResult(spoken or "今日安排已寫喺 D 盤 schedule。")
    desk = try_desktop(t)
    if desk:
        return desk
    vis = try_vision(t)
    if vis:
        return vis
    br = try_browser(t)
    if br:
        return br
    ol = try_outlook(t)
    if ol:
        return ol
    cur = try_cursor_local(t)
    if cur:
        return cur

    mem = try_memory(t)
    if mem:
        return mem

    if wants_time(t) and not re.search(r"(新聞|天气|天氣|股)", t):
        return ToolResult(_now_spoken())

    if wants_resources(t):
        return ToolResult(_mem_cpu_disk())

    if BROWSER_RE.search(t):
        return _open_browser("https://www.google.com", "瀏覽器")

    m = OPEN_SITE_RE.search(t)
    if m:
        key = m.group(2).lower()
        url = SITES.get(key) or SITES.get(m.group(2))
        if url:
            return _open_browser(url, m.group(2))

    # 問行程／未讀信：本機 Google API，唔經 Grok
    from .google_brief import AuthNeeded, try_brief, wants_brief

    if (
        not looks_remember(t)
        and (
            wants_brief(t)
            or (
                CAL_RE.search(t)
                and CAL_CONTENT_RE.search(t)
                and not OPEN_RE.search(t)
                and not PLAN_DAY_RE.search(t)
            )
            or (GMAIL_RE.search(t) and MAIL_CONTENT_RE.search(t) and not OPEN_RE.search(t))
        )
    ):
        try:
            from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(try_brief, t)
                spoken = fut.result(timeout=35)
            return ToolResult(spoken)
        except FuturesTimeout:
            print("[google-brief] 整體逾時")
            try:
                from .chat_log import route_fail

                route_fail(t, "google_brief_timeout")
            except Exception:
                pass
            return ToolResult("讀 Google／Outlook 逾時，稍後再試。")
        except AuthNeeded as exc:
            return ToolResult(str(exc))
        except Exception as exc:
            print(f"[google-brief] {exc}")
            try:
                from .chat_log import route_fail

                route_fail(t, "google_brief_fail", detail=str(exc))
            except Exception:
                pass
            return ToolResult("讀 Google 資料失敗，稍後再試。")
    if _open_web_only(t, GMAIL_RE):
        return _open_browser("https://mail.google.com", "Gmail")
    if _open_web_only(t, CAL_RE):
        return _open_browser("https://calendar.google.com", "Google 行事曆")
    if _open_web_only(t, DRIVE_RE, extra_content=DRIVE_CONTENT_RE):
        return _open_browser("https://drive.google.com", "Google Drive")

    return None
