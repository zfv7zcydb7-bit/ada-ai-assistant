"""寫入 D:\\Jarvis\\briefs 總結頁，並用系統開啟畀用戶睇。"""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from . import config
from .actions import open_path

APP = lambda: str(getattr(config, "ASSISTANT_APP_NAME", "Ada AI Assistant"))


def briefs_dir() -> Path:
    d = Path(str(config.MEMORY_DIR)) / "briefs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_slug(title: str) -> str:
    t = re.sub(r"[\\/:*?\"<>|]", " ", title or "")
    t = re.sub(r"\s+", " ", t).strip()[:40] or "brief"
    return t


def _body_html(body: str) -> str:
    t = (body or "").replace("\r\n", "\n").strip()
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(
        r"(?<!\d)(\d{1,2}[\.、．])\s*",
        r"\n\n\1 ",
        t,
    )
    t = re.sub(
        r"(根因|可以點改善|一句總結|最有效|結構問題|出場原因|標的最差|即刻|中期|出場／執行)",
        r"\n\n\1",
        t,
    )
    chunks = [p.strip() for p in re.split(r"\n{2,}|(?<=。)", t) if p.strip()]
    if not chunks:
        return f"<p>{html.escape(body or '')}</p>"
    return "".join(f"<p>{html.escape(p)}</p>" for p in chunks)


def write_brief(*, title: str, user: str, body: str, extra_html: str = "") -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    file_stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"{APP()} - {_safe_slug(title)} - {file_stamp}.html"
    path = briefs_dir() / name
    q = html.escape(user or "")
    t = html.escape(title or APP())
    paras = _body_html(body)
    doc = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8"/>
<title>{html.escape(APP())} · {t}</title>
<style>
  body {{ margin:0; background:#05070c; color:#d7eef8; font-family:"Segoe UI","Microsoft JhengHei",sans-serif; }}
  header {{ padding:28px 36px 12px; border-bottom:1px solid rgba(79,210,255,.2); }}
  .brand {{ letter-spacing:.28em; color:#4fd2ff; font-size:13px; }}
  h1 {{ margin:8px 0 0; font-size:22px; font-weight:600; }}
  .meta {{ color:#7d93a3; font-size:12px; margin-top:6px; }}
  main {{ max-width:760px; padding:28px 36px 64px; line-height:1.75; font-size:16px; }}
  p {{ margin:0 0 14px; }}
  .q {{ color:#9ec4d4; font-size:14px; margin-bottom:18px; }}
</style>
</head>
<body>
<header>
  <div class="brand">{html.escape(APP())}</div>
  <h1>{t}</h1>
  <div class="meta">{stamp} · A.D.A.</div>
</header>
<main>
  <div class="q">問：{q}</div>
  {paras}
  {extra_html}
</main>
</body>
</html>
"""
    path.write_text(doc, encoding="utf-8")
    return path


def publish(*, title: str, user: str, body: str, open_it: bool = True) -> Path:
    path = write_brief(title=title, user=user, body=body)
    if open_it:
        open_path(path)
    print(f"[brief] {path}")
    return path
