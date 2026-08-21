"""打開網頁／檔案，並從回覆抽出連結。"""

from __future__ import annotations

import os
import re
import webbrowser
from dataclasses import dataclass
from pathlib import Path

URL_RE = re.compile(r"https?://[^\s\]\)>（）\"'<>]+")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
CITE_LINK_RE = re.compile(r"\[\[(\d+)\]\]\((https?://[^)]+)\)")

OPEN_INTENT_RE = re.compile(
    r"(打開|开启|開啟|彈出|弹出|顯示|显示|pop\s*up|open\s+(it|them|this|the)|show\s+me)",
    re.I,
)


@dataclass
class LinkItem:
    title: str
    url: str


def wants_open(user_text: str) -> bool:
    return bool(OPEN_INTENT_RE.search(user_text or ""))


def extract_links(text: str, limit: int = 8) -> list[LinkItem]:
    found: list[LinkItem] = []
    seen: set[str] = set()

    def add(title: str, url: str) -> None:
        url = url.rstrip(".,;:)。）]")
        if not url or url in seen:
            return
        seen.add(url)
        found.append(LinkItem(title=title.strip() or url, url=url))

    for m in CITE_LINK_RE.finditer(text or ""):
        add(f"來源 {m.group(1)}", m.group(2))
    for m in MD_LINK_RE.finditer(text or ""):
        add(m.group(1), m.group(2))
    for m in URL_RE.finditer(text or ""):
        add(m.group(0), m.group(0))
    return found[:limit]


def open_url(url: str) -> bool:
    try:
        webbrowser.open(url, new=2)
        return True
    except Exception as exc:
        print(f"[actions] 打開網頁失敗：{exc}")
        return False


def open_path(path: str | Path) -> bool:
    try:
        p = Path(path).expanduser().resolve()
        if not p.exists():
            print(f"[actions] 搵唔到：{p}")
            return False
        os.startfile(str(p))  # noqa: S606 — Windows 本機開啟
        return True
    except Exception as exc:
        print(f"[actions] 打開檔案失敗：{exc}")
        return False


def open_links(links: list[LinkItem], limit: int = 5) -> int:
    n = 0
    for item in links[:limit]:
        if open_url(item.url):
            n += 1
    return n
