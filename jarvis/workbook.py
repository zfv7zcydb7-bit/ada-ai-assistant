"""Excel：消費同 project 進度（D:\\Jarvis\\workbooks）。"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from . import config

APP = "Ada AI Assistant"


def _dir() -> Path:
    d = Path(str(config.MEMORY_DIR)) / "workbooks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def spend_path() -> Path:
    return _dir() / f"{APP} - 消費.xlsx"


def project_path() -> Path:
    return _dir() / f"{APP} - 專案進度.xlsx"


def _xlsx():
    try:
        import openpyxl
        from openpyxl.chart import BarChart, PieChart, Reference

        return openpyxl, BarChart, PieChart, Reference
    except ImportError as exc:
        raise RuntimeError("未裝 openpyxl，Excel 圖表暫不可用。") from exc


def add_spend(amount: float, note: str = "消費") -> Path:
    openpyxl, BarChart, PieChart, Reference = _xlsx()
    path = spend_path()
    if path.exists():
        wb = openpyxl.load_workbook(path)
        ws = wb.active
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "消費"
        ws.append(["日期", "金額", "備註"])
    ws.append([datetime.now().strftime("%Y-%m-%d %H:%M"), float(amount), note[:40]])
    # 重建簡單柱狀圖
    if "chart" in [c.title for c in getattr(ws, "_charts", [])]:
        ws._charts.clear()
    chart = BarChart()
    chart.title = "消費"
    n = ws.max_row
    if n >= 2:
        data = Reference(ws, min_col=2, min_row=1, max_row=n)
        cats = Reference(ws, min_col=3, min_row=2, max_row=n)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        chart.shape = 4
        ws.add_chart(chart, "E2")
    wb.save(path)
    try:
        from .graph_bridge import request_focus

        request_focus("消費", meta="excel")
    except Exception:
        pass
    return path


def set_project(name: str, pct: int) -> Path:
    openpyxl, BarChart, PieChart, Reference = _xlsx()
    path = project_path()
    name = re.sub(r"\s+", " ", name).strip()[:40]
    if path.exists():
        wb = openpyxl.load_workbook(path)
        ws = wb.active
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "專案"
        ws.append(["專案", "進度%", "更新"])
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    found = False
    for row in ws.iter_rows(min_row=2, max_col=1):
        cell = row[0]
        if str(cell.value or "") == name:
            ws.cell(cell.row, 2, int(pct))
            ws.cell(cell.row, 3, stamp)
            found = True
            break
    if not found:
        ws.append([name, int(pct), stamp])
    ws._charts.clear()
    chart = BarChart()
    chart.title = "專案進度"
    n = ws.max_row
    if n >= 2:
        data = Reference(ws, min_col=2, min_row=1, max_row=n)
        cats = Reference(ws, min_col=1, min_row=2, max_row=n)
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        ws.add_chart(chart, "E2")
    wb.save(path)
    try:
        from .graph_bridge import request_focus

        request_focus(name, meta="project")
        from .brain_vault import upsert_person

        # 專案頁
        from .brain_vault import BRAIN_DIR, ensure_brain

        ensure_brain()
        p = BRAIN_DIR / "projects" / f"{name}.md"
        p.write_text(f"# {name}\n\n- 進度：{pct}%\n- 更新：{stamp}\n", encoding="utf-8")
    except Exception:
        pass
    return path


def spoken_spend() -> str:
    try:
        openpyxl, *_ = _xlsx()
        path = spend_path()
        if not path.exists():
            return "未有消費表。同我講「花咗 50 蚊午餐」我就記。"
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        total = 0.0
        n = 0
        for row in ws.iter_rows(min_row=2, max_col=2):
            try:
                total += float(row[1].value or 0)
                n += 1
            except (TypeError, ValueError):
                continue
        return f"消費表有 {n} 筆，合計大約 {total:.0f} 蚊。檔案喺 D 盤 workbooks。"
    except Exception as exc:
        return f"讀消費表失敗：{exc}"


def spoken_projects() -> str:
    try:
        openpyxl, *_ = _xlsx()
        path = project_path()
        if not path.exists():
            return "未有專案進度表。可以講「project Jarvis 進度 70」。"
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        bits = []
        for row in ws.iter_rows(min_row=2, max_col=2):
            name = str(row[0].value or "").strip()
            pct = row[1].value
            if name:
                bits.append(f"{name} {pct}%")
        if not bits:
            return "專案表仲空。"
        return "專案進度：" + "；".join(bits[:6]) + "。"
    except Exception as exc:
        return f"讀專案表失敗：{exc}"


SPEND_CMD = re.compile(
    r"("
    r"消費表|開支表|"
    r"花咗\s*\d|"
    r"記(?:低|住)?.{0,6}(?:錢|消費|開支)|"
    r"(?:打開|睇下?|看看?).{0,8}(?:消費|開支)(?:表|excel)?|"
    r"(?:消費|開支).{0,6}(?:幾多|合計|總共|一共)"
    r")",
    re.I,
)
PROJECT_CMD = re.compile(
    r"("
    r"專案進度|project\s*進度|項目進度|"
    r"(?:打開|睇下?).{0,8}(?:專案|進度).{0,6}(?:excel|表)|"
    r"excel.{0,8}(?:消費|開支|進度)(?:表)?"
    r")",
    re.I,
)
# 長段計劃／產品構想入面提到 Excel，唔好當消費表指令
PLANNING_SKIP_RE = re.compile(
    r"("
    r"計劃|軟件|程式|通用工具|包括|"
    r"\bmep\b|revit|\bcad\b|承建|電力公司|load\s*estimation"
    r")",
    re.I,
)


def wants_workbook(text: str) -> bool:
    t = text or ""
    if not t:
        return False
    spend = bool(SPEND_CMD.search(t) or re.search(r"花咗\s*\d", t))
    proj = bool(PROJECT_CMD.search(t))
    if not spend and not proj:
        return False
    # 「做一個軟件，裡面有 Excel 分析」唔係問消費表
    if len(t) > 48 and PLANNING_SKIP_RE.search(t) and not spend:
        return False
    return True


def try_workbook(text: str):
    from .tools import ToolResult
    from .actions import open_path

    t = (text or "").strip()
    if not wants_workbook(t):
        return None
    from .habits import capture_life

    capture_life(t)
    spend = bool(SPEND_CMD.search(t) or re.search(r"花咗\s*\d", t))
    proj = bool(PROJECT_CMD.search(t))
    if proj and not spend:
        if re.search(r"打開|開啟|開", t):
            p = project_path()
            if p.exists():
                open_path(p)
                return ToolResult(f"已打開 {p.name}。")
        return ToolResult(spoken_projects())
    if re.search(r"打開|開啟|開", t) and re.search(r"消費|excel", t, re.I):
        p = spend_path()
        if p.exists():
            open_path(p)
            return ToolResult(f"已打開 {p.name}。")
    if spend:
        return ToolResult(spoken_spend())
    return None
