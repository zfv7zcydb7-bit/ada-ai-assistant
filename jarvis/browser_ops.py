"""本機 Playwright 瀏覽器操作（要明確准許）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import config

BROWSER_RE = re.compile(
    r"("
    r"(?:用|幫我|帮我)?(?:瀏覽器|浏览器|playwright)|"
    r"打開網頁|开启网页|開網址|开网址|"
    r"填表|browse\s+to|open\s+(?:the\s+)?(?:page|url|website)|"
    r"准許操作瀏覽器|允许操作浏览器"
    r")",
    re.I,
)
ALLOW_FILE = Path(str(config.MEMORY_DIR)) / "browser_allow.json"


def wants_browser(text: str) -> bool:
    if not getattr(config, "BROWSER_ENABLED", True):
        return False
    t = text or ""
    # 純「打開瀏覽器」交俾 tools 用系統預設瀏覽器，唔入 Playwright
    if re.search(
        r"^(?:請|请)?(?:幫我|帮我)?(?:打開|开启|開啟|開)\s*(瀏覽器|浏览器|chrome|edge|browser)\s*$",
        t.strip(),
        re.I,
    ):
        return False
    if re.search(r"准許操作瀏覽器|允许操作浏览器|允許瀏覽器|取消瀏覽器|playwright|填表", t, re.I):
        return True
    if _extract_url(t) and re.search(r"(瀏覽器|浏览器|網頁|网页|網址|网址|打開|开)", t, re.I):
        return True
    if ALLOW_FILE.exists() and re.search(r"(用瀏覽器|用浏览器|playwright|填表)", t, re.I):
        return True
    return bool(
        re.search(r"(用|幫我|帮我).{0,6}(playwright|瀏覽器操作|浏览器操作)", t, re.I)
    )


def _allowed() -> bool:
    if not ALLOW_FILE.exists():
        return False
    try:
        data = json.loads(ALLOW_FILE.read_text(encoding="utf-8"))
        return bool(data.get("allow"))
    except Exception:
        return False


def _set_allow(val: bool) -> None:
    ALLOW_FILE.write_text(
        json.dumps({"allow": val}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _extract_url(text: str) -> str | None:
    m = re.search(r"(https?://[^\s，,。]+)", text or "", re.I)
    if m:
        return m.group(1).rstrip(")。】]")
    m = re.search(
        r"(?:打開|开启|開啟|開|去|browse\s+to|open)\s*"
        r"((?:www\.)?[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s]*)?)",
        text or "",
        re.I,
    )
    if m:
        u = m.group(1)
        if not u.startswith("http"):
            u = "https://" + u
        return u
    return None


def _run_playwright(url: str) -> str:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        # fallback：系統瀏覽器
        from .actions import open_url

        ok = open_url(url)
        return (
            f"未裝 Playwright，已用系統瀏覽器打開 {url}。"
            if ok
            else "打唔開網頁。"
        )

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        title = page.title() or url
        # 唔自動關，方便用戶睇
        return f"已用瀏覽器打開，頁面標題：{title[:40]}。"


def try_browser(text: str):
    from .tools import ToolResult

    t = (text or "").strip()
    if not wants_browser(t):
        return None

    if re.search(r"准許操作瀏覽器|允许操作浏览器|允許瀏覽器|允许浏览器", t):
        _set_allow(True)
        return ToolResult("好，已准許本機瀏覽器操作。之後可以叫我打開網址。")

    if re.search(r"取消瀏覽器|取消浏览器|唔准瀏覽器|不准浏览器", t):
        _set_allow(False)
        return ToolResult("已取消瀏覽器操作准許。")

    if not _allowed():
        return ToolResult(
            "操作瀏覽器要你先講一句「准許操作瀏覽器」。確認之後我先幫你開頁。",
            followup=True,
        )

    url = _extract_url(t)
    if not url:
        return ToolResult("講吓要打開邊個網址。", followup=True)

    try:
        return ToolResult(_run_playwright(url))
    except Exception as exc:
        try:
            from .chat_log import route_fail

            route_fail(t, "browser_fail", detail=str(exc))
        except Exception:
            pass
        return ToolResult(f"瀏覽器操作失敗：{exc}")
