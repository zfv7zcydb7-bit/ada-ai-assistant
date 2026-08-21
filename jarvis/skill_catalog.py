"""GitHub 技能／agent 目錄：只搜尋，下載必須批准；D 盤 Excel 分類。"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from . import config

_lock = threading.Lock()
USER_AGENT = "Ada-AI-Assistant"
MAX_ZIP_BYTES = 18 * 1024 * 1024
MAX_SKILL_FILES = 40

SEEDS = [
    {
        "full_name": "anthropics/skills",
        "html_url": "https://github.com/anthropics/skills",
        "description": "Anthropic 公開 Agent Skills，教 AI 點做特定工作流程。",
        "stargazers_count": 0,
        "category": "開發",
    },
    {
        "full_name": "ComposioHQ/awesome-claude-skills",
        "html_url": "https://github.com/ComposioHQ/awesome-claude-skills",
        "description": "精選 Claude／agent skills 清單，方便揀現成工作流。",
        "stargazers_count": 0,
        "category": "生產力",
    },
]

SEARCHES = [
    "cursor skills SKILL.md",
    "claude agent skills SKILL.md",
    "awesome cursor skills",
    "codex agent skills",
]

CAT_RULES = [
    ("安全", ("security", "norton", "auth", "owasp", "secret", "掃描", "malware")),
    ("交易", ("trade", "trader", "option", "stock", "finance", "trading")),
    ("語音", ("voice", "speech", "whisper", "tts", "粵語", "asr")),
    ("文件", ("pdf", "excel", "docx", "invoice", "ocr", "notion")),
    ("生產力", ("calendar", "gmail", "todo", "notion", "obsidian", "mail")),
    ("開發", ("cursor", "skill", "agent", "code", "git", "refactor", "test")),
]


def catalog_path() -> Path:
    d = Path(str(getattr(config, "EVOLVE_DIR", config.MEMORY_DIR / "evolve")))
    d.mkdir(parents=True, exist_ok=True)
    return d / "pending-skills.json"


def inbox_dir() -> Path:
    d = Path(str(getattr(config, "EVOLVE_DIR", config.MEMORY_DIR / "evolve"))) / "inbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def skills_install_dir() -> Path:
    d = Path(str(config.BASE_DIR)) / ".cursor" / "skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ada_skills_dir() -> Path:
    d = Path(str(config.MEMORY_DIR)) / "skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cursor_home_skills_dir() -> Path:
    d = Path.home() / ".cursor" / "skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


def workbook_path() -> Path:
    d = Path(str(config.MEMORY_DIR)) / "workbooks"
    d.mkdir(parents=True, exist_ok=True)
    return d / "Ada AI Assistant - 待批准技能.xlsx"


def last_hunt_path() -> Path:
    return catalog_path().with_name("last-skill-hunt.json")


def _empty() -> dict:
    return {"items": []}


def load() -> dict:
    path = catalog_path()
    with _lock:
        if not path.exists():
            return _empty()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except Exception:
            pass
        return _empty()


def save(data: dict) -> None:
    path = catalog_path()
    with _lock:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)


def _github_token() -> str:
    return (
        os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
        or os.environ.get("COPILOT_GITHUB_TOKEN")
        or ""
    ).strip()


def _retry_after_s(exc: urllib.error.HTTPError, attempt: int) -> float:
    raw = (exc.headers.get("Retry-After") if exc.headers else None) or ""
    try:
        return max(1.0, float(raw))
    except (TypeError, ValueError):
        return min(60.0, 2.0 ** attempt)


def _github_json(url: str, timeout: int = 25):
    last_exc: Exception | None = None
    for attempt in range(4):
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": USER_AGENT,
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        token = _github_token()
        if token:
            req.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in {401, 403}:
                print(f"[skills] GitHub API {exc.code}：限額或未授權，改用種子清單。")
                raise
            if exc.code == 429 and attempt < 3:
                wait = _retry_after_s(exc, attempt)
                print(f"[skills] GitHub API 429，{wait:.0f}s 後重試…")
                time.sleep(wait)
                continue
            if exc.code == 429:
                print("[skills] GitHub API 429：限額用盡。")
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("GitHub API 失敗")


def _category(name: str, desc: str) -> str:
    blob = f"{name} {desc}".lower()
    for cat, keys in CAT_RULES:
        if any(k in blob for k in keys):
            return cat
    return "其他"


def _risk(stars: int, desc: str) -> str:
    blob = (desc or "").lower()
    if any(k in blob for k in ("exploit", "bypass", "steal", "keylogger", "malware", "crack")):
        return "高"
    if stars >= 200:
        return "低"
    if stars >= 20:
        return "中"
    return "中"


def _purpose_yue(name: str, desc: str, category: str) -> str:
    d = re.sub(r"\s+", " ", (desc or "").strip())[:160]
    lead = {
        "安全": "安全／掃描類技能",
        "交易": "交易或財務輔助",
        "語音": "語音或聽寫相關",
        "文件": "文件、Excel、發票類",
        "生產力": "日程、郵件、待辦生產力",
        "開發": "寫碼、Cursor、agent 工作流",
        "其他": "通用 agent／skill",
    }.get(category, "通用技能")
    if d:
        return f"{lead}：{d}"
    return f"{lead}（{name}）。批准前 Ada 只記錄，唔會下載。"


def _item_id(full_name: str, extra: str = "") -> str:
    raw = (full_name + ("/" + extra if extra else "")).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")[:80]
    return slug or "skill"


def _from_repo(repo: dict, extra: str = "", desc: str = "") -> dict:
    full = str(repo.get("full_name") or "")
    name = extra or full.split("/")[-1]
    description = desc or str(repo.get("description") or "")
    stars = int(repo.get("stargazers_count") or 0)
    cat = _category(name, description)
    html = str(repo.get("html_url") or f"https://github.com/{full}")
    if extra:
        html = f"{html}/tree/HEAD/{urllib.parse.quote(extra)}"
    return {
        "id": _item_id(full, extra),
        "name": name[:80],
        "full_name": full,
        "url": html,
        "category": cat,
        "stars": stars,
        "purpose": _purpose_yue(name, description, cat),
        "risk": _risk(stars, description),
        "status": "pending",
        "found_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "skill_path": extra,
        "description": description[:300],
    }


def _search_repos(q: str, per_page: int = 8) -> list[dict]:
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "sort": "stars", "order": "desc", "per_page": str(per_page)}
    )
    try:
        data = _github_json(url)
    except Exception as exc:
        print(f"[skills] GitHub 搜尋失敗：{exc}")
        return []
    return [it for it in (data.get("items") or []) if isinstance(it, dict)]


def _list_skill_dirs(full_name: str) -> list[tuple[str, str]]:
    """回傳 (subdir, description) 若 repo 係 skills 合集。失敗就空。"""
    try:
        data = _github_json(f"https://api.github.com/repos/{full_name}/contents")
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    found: list[tuple[str, str]] = []
    dirs = [it for it in data if isinstance(it, dict) and it.get("type") == "dir"]
    for folder in dirs[:12]:
        path = str(folder.get("path") or folder.get("name") or "")
        if not path or path.startswith("."):
            continue
        try:
            kids = _github_json(f"https://api.github.com/repos/{full_name}/contents/{urllib.parse.quote(path)}")
        except Exception:
            continue
        if not isinstance(kids, list):
            continue
        names = {str(k.get("name") or "").lower() for k in kids if isinstance(k, dict)}
        if "skill.md" not in names:
            continue
        desc = ""
        for k in kids:
            if str(k.get("name") or "").lower() == "skill.md" and k.get("download_url"):
                try:
                    req = urllib.request.Request(
                        k["download_url"], headers={"User-Agent": USER_AGENT}
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        raw = resp.read(2500).decode("utf-8", errors="replace")
                    m = re.search(r"^description:\s*(.+)$", raw, re.I | re.M)
                    desc = (m.group(1).strip().strip("\"'") if m else raw.splitlines()[0])[:180]
                except Exception:
                    desc = ""
                break
        found.append((path, desc))
    return found


def discover() -> tuple[int, str]:
    """搜 GitHub，寫 pending JSON + Excel。不下載。"""
    data = load()
    known = {str(it.get("id")) for it in data.get("items") or []}
    added = 0
    repos: list[dict] = []
    for q in SEARCHES:
        repos.extend(_search_repos(q, per_page=6))
    seen_repo: set[str] = set()
    merged: list[dict] = []
    for src in SEEDS + repos:
        full = str(src.get("full_name") or "")
        if not full or full.lower() in seen_repo:
            continue
        seen_repo.add(full.lower())
        merged.append(src)

    for i, repo in enumerate(merged[:18]):
        full = str(repo.get("full_name") or "")
        subs = _list_skill_dirs(full) if i < 6 else []
        if subs:
            for path, desc in subs[:8]:
                item = _from_repo(repo, extra=path, desc=desc or str(repo.get("description") or ""))
                if item["id"] in known:
                    continue
                data.setdefault("items", []).append(item)
                known.add(item["id"])
                added += 1
        else:
            item = _from_repo(repo)
            if item["id"] in known:
                continue
            data.setdefault("items", []).append(item)
            known.add(item["id"])
            added += 1

    save(data)
    try:
        last_hunt_path().write_text(
            json.dumps({"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "added": added}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass
    path = write_workbook(data)
    pending = sum(1 for it in data.get("items") or [] if it.get("status") == "pending")
    if added:
        spoken = (
            f"喺 GitHub 搵到 {added} 個新 skill／agent，已分類寫入 D 盤 Excel。"
            f"而家有 {pending} 個待批准。下載前要你批准。"
        )
        try:
            from .graph_bridge import request_focus

            request_focus("待批准技能", meta="skills")
        except Exception:
            pass
    else:
        spoken = f"GitHub 技能目錄已更新，冇新項目。待批准仲有 {pending} 個。Excel：{path.name}"
    return added, spoken


def pending_preview(limit: int = 12) -> list[dict]:
    return ui_skills(limit)


def ui_skills(limit: int = 16) -> list[dict]:
    data = load()
    items = [
        it
        for it in data.get("items") or []
        if it.get("status") in {"pending", "installing", "scanning", "approved"}
    ]
    return items[:limit]


def as_prompt_extra() -> str:
    data = load()
    installed = [it for it in data.get("items") or [] if it.get("status") == "installed"]
    if not installed:
        return ""
    bits = []
    for it in installed[:10]:
        name = str(it.get("name") or it.get("id") or "skill")
        purpose = re.sub(r"\s+", " ", str(it.get("purpose") or ""))[:90]
        bits.append(f"{name}：{purpose}" if purpose else name)
    return "已進化技能（批准＋掃毒後裝入 Ada）：" + "；".join(bits) + "。相關工作跟呢啲 skill。"


def ensure_workbook() -> Path:
    return write_workbook(load())


def write_workbook(data: dict | None = None) -> Path:
    data = data or load()
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        from openpyxl.worksheet.table import Table, TableStyleInfo
    except ImportError:
        print("[skills] 未裝 openpyxl，跳過 Excel")
        return workbook_path()

    path = workbook_path()
    wb = openpyxl.Workbook()
    headers = ["分類", "名稱", "GitHub", "星數", "用途", "風險", "狀態", "發現日期", "安裝路徑"]
    fills = {
        "pending": PatternFill("solid", fgColor="FFF3CD"),
        "approved": PatternFill("solid", fgColor="D4EDDA"),
        "rejected": PatternFill("solid", fgColor="F8D7DA"),
        "installed": PatternFill("solid", fgColor="D4EDDA"),
    }
    status_sheets = [
        ("待批准", "pending"),
        ("已批准", "approved"),
        ("已拒絕", "rejected"),
    ]

    def _fill_sheet(ws, status: str) -> None:
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="1B3A4B")
            cell.fill = PatternFill("solid", fgColor="B8E0F0")
        rows = [it for it in data.get("items") or [] if it.get("status") == status or (status == "approved" and it.get("status") == "installed")]
        rows.sort(key=lambda it: (str(it.get("category") or ""), str(it.get("name") or "")))
        for it in rows:
            ws.append(
                [
                    it.get("category") or "",
                    it.get("name") or "",
                    it.get("url") or "",
                    int(it.get("stars") or 0),
                    it.get("purpose") or "",
                    it.get("risk") or "",
                    {"pending": "待批准", "approved": "已批准", "rejected": "已拒絕", "installed": "已安裝"}.get(
                        str(it.get("status")), str(it.get("status"))
                    ),
                    it.get("found_at") or "",
                    it.get("install_path") or "",
                ]
            )
            fill = fills.get(str(it.get("status") or status))
            if fill:
                for cell in ws[ws.max_row]:
                    cell.fill = fill
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
        widths = [12, 28, 46, 8, 52, 8, 12, 18, 36]
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.auto_filter.ref = f"A1:I{max(1, ws.max_row)}"
        ws.freeze_panes = "A2"
        if ws.max_row >= 2:
            tname = {"待批准": "Tpending", "已批准": "Tapproved", "已拒絕": "Trejected"}.get(ws.title, "Tsheet")
            table = Table(displayName=tname, ref=f"A1:I{ws.max_row}")
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            try:
                ws.add_table(table)
            except Exception:
                pass

    first = True
    for title, status in status_sheets:
        ws = wb.active if first else wb.create_sheet(title)
        if first:
            ws.title = title
            first = False
        _fill_sheet(ws, status)

    cats = sorted({str(it.get("category") or "其他") for it in data.get("items") or []})
    for cat in cats:
        ws = wb.create_sheet(cat[:28] or "其他")
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for it in data.get("items") or []:
            if (it.get("category") or "其他") != cat:
                continue
            ws.append(
                [
                    it.get("category"),
                    it.get("name"),
                    it.get("url"),
                    int(it.get("stars") or 0),
                    it.get("purpose"),
                    it.get("risk"),
                    it.get("status"),
                    it.get("found_at"),
                    it.get("install_path") or "",
                ]
            )
        for i, w in enumerate([12, 28, 46, 8, 52, 8, 12, 18, 36], 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.auto_filter.ref = f"A1:I{max(1, ws.max_row)}"
        ws.freeze_panes = "A2"

    help_ws = wb.create_sheet("說明")
    help_ws["A1"] = "Ada 待批准技能"
    help_ws["A1"].font = Font(bold=True, size=14)
    help_ws["A3"] = (
        "Ada 會自己喺 GitHub 搜尋 Cursor／agent skills，只寫呢份表同 pending-skills.json，"
        "唔會擅自下載。圖譜 HUD「自動化」分頁可以批准或拒絕；語音講「批准某某」都可以。"
        "批准之後會自動下載到隔離區，用 Norton 識別庫掃描，清潔先複製入 Ada 技能庫（.cursor/skills 同 D 盤 skills）。"
        "圖譜 HUD「自動化」分頁撳「批准下載」就會跑呢條流程；語音講「批准某某」都可以。"
        "唔會自動執行嚟路不明嘅程式。"
    )
    help_ws["A3"].alignment = Alignment(wrap_text=True, vertical="top")
    help_ws.column_dimensions["A"].width = 88
    help_ws.row_dimensions[3].height = 90

    wb.save(path)
    return path


def _find_item(needle: str) -> dict | None:
    data = load()
    n = (needle or "").strip().lower()
    if not n:
        return None
    items = data.get("items") or []
    for it in items:
        if str(it.get("id") or "").lower() == n:
            return it
    hits = [it for it in items if n in str(it.get("name") or "").lower() or n in str(it.get("full_name") or "").lower()]
    if len(hits) == 1:
        return hits[0]
    pending = [it for it in hits if it.get("status") == "pending"]
    if len(pending) == 1:
        return pending[0]
    return hits[0] if hits else None


def _download_url(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    host = (urllib.parse.urlparse(url).netloc or "").lower()
    use_auth = host.endswith("api.github.com")
    last_exc: Exception | None = None
    for attempt in range(4):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        token = _github_token()
        if token and use_auth:
            req.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as fh:
                shutil.copyfileobj(resp, fh)
            return
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code == 429 and attempt < 3:
                wait = _retry_after_s(exc, attempt)
                print(f"[skills] 下載 429，{wait:.0f}s 後重試 {dest.name}…")
                time.sleep(wait)
                continue
            raise
    if last_exc:
        raise last_exc


def _optional_skill_file(name: str) -> bool:
    n = (name or "").lower()
    return n in {"license", "license.txt", "license.md", "copying", "notice", "notice.txt", "changelog.md", "readme.md"}


def _jsdelivr_url(full: str, rel: str, ref: str = "master") -> str:
    return f"https://cdn.jsdelivr.net/gh/{full}@{ref}/{rel.lstrip('/')}"


def _raw_url(full: str, rel: str, ref: str = "master") -> str:
    return f"https://raw.githubusercontent.com/{full}/{ref}/{rel.lstrip('/')}"


def _download_with_mirrors(full: str, rel: str, dest: Path, refs: tuple[str, ...] = ("master", "main", "HEAD")) -> None:
    errors: list[str] = []
    for ref in refs:
        for url in (_jsdelivr_url(full, rel, ref), _raw_url(full, rel, ref)):
            try:
                _download_url(url, dest)
                return
            except Exception as exc:
                errors.append(f"{url.split('://', 1)[-1][:60]}→{exc}")
                continue
    raise RuntimeError("; ".join(errors[-4:]) or "下載失敗")


def _list_repo_files(full: str, path: str = "") -> list[dict]:
    """遞迴列出 GitHub 目錄下嘅檔（只限檔案）。"""
    enc = urllib.parse.quote(path) if path else ""
    url = f"https://api.github.com/repos/{full}/contents/{enc}" if enc else f"https://api.github.com/repos/{full}/contents"
    data = _github_json(url)
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for it in data:
        if not isinstance(it, dict):
            continue
        typ = it.get("type")
        p = str(it.get("path") or "")
        if typ == "file" and p:
            out.append(it)
        elif typ == "dir" and p and p.count("/") < 6:
            try:
                out.extend(_list_repo_files(full, p))
            except Exception:
                continue
    return out


def _install_via_git_sparse(full: str, skill_path: str, dest: Path) -> int:
    """用 git sparse-checkout 只拎 skill 資料夾；失敗回傳 0。"""
    import subprocess
    import tempfile

    if shutil.which("git") is None:
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="ada-skill-git-"))
    repo = tmp / "repo"
    try:
        clone = subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--filter=blob:none",
                "--sparse",
                f"https://github.com/{full}.git",
                str(repo),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if clone.returncode != 0:
            print(f"[skills] git clone 失敗：{(clone.stderr or clone.stdout or '')[-200:]}")
            return 0
        paths = [skill_path] if skill_path else ["."]
        sparse = subprocess.run(
            ["git", "-C", str(repo), "sparse-checkout", "set", *paths],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if sparse.returncode != 0:
            print(f"[skills] sparse-checkout 失敗：{(sparse.stderr or sparse.stdout or '')[-200:]}")
            return 0
        src = repo / skill_path if skill_path else repo
        if not src.exists():
            return 0
        written = 0
        for p in src.rglob("*"):
            if not p.is_file():
                continue
            if any(part.startswith(".git") for part in p.parts):
                continue
            rel = p.relative_to(src)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
            written += 1
            if written >= MAX_SKILL_FILES:
                break
        return written
    except Exception as exc:
        print(f"[skills] git sparse 例外：{exc}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _extract_skill_from_zip(zpath: Path, dest: Path, skill_path: str = "") -> int:
    """由 zipball 抽出 skill；skill_path 有值就只留嗰個資料夾。回傳寫入檔數。"""
    prefix = skill_path.strip("/").replace("\\", "/")
    written = 0
    dest_res = dest.resolve()
    with zipfile.ZipFile(zpath) as zf:
        names = zf.namelist()
        if prefix:
            keep = []
            for n in names:
                parts = n.replace("\\", "/").split("/")
                if len(parts) < 2:
                    continue
                rel = "/".join(parts[1:])
                if rel == prefix or rel.startswith(prefix + "/"):
                    keep.append(n)
            if not keep:
                return 0
        else:
            skill_mds = [n for n in names if n.lower().endswith("skill.md")]
            if not skill_mds:
                keep = [
                    n
                    for n in names
                    if n.lower().endswith((".md", ".txt", ".json", ".yaml", ".yml"))
                    and n.count("/") <= 3
                ][:MAX_SKILL_FILES]
            else:
                roots = {"/".join(n.split("/")[:2]) for n in skill_mds}
                keep = [n for n in names if any(n.startswith(r) for r in roots)][:MAX_SKILL_FILES]

        for n in keep:
            if n.endswith("/") or ".." in Path(n).parts:
                continue
            parts = n.replace("\\", "/").split("/")
            if prefix:
                rel = "/".join(parts[1:])
                out_rel = rel[len(prefix) :].lstrip("/") if rel.startswith(prefix) else rel
                if not out_rel:
                    continue
                target = (dest / out_rel).resolve()
            else:
                target = (dest / n).resolve()
            if not str(target).startswith(str(dest_res)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(n) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
            written += 1
            if written >= MAX_SKILL_FILES:
                break
    return written


def _install_skill_tree(full: str, skill_path: str, dest: Path, item_id: str = "") -> tuple[int, str]:
    """優先 git sparse；再 API+CDN；最後先 zip（細倉庫）。回傳 (檔數, 方法說明)。"""
    if item_id:
        _set_progress(item_id, "installing", "git 稀疏下載")
    n = _install_via_git_sparse(full, skill_path, dest)
    if n > 0:
        return n, "git sparse"

    if item_id:
        _set_progress(item_id, "installing", "CDN 下載檔案")
    try:
        files = _list_repo_files(full, skill_path) if skill_path else _list_repo_files(full)
    except Exception as exc:
        files = []
        list_err = str(exc)
    else:
        list_err = ""
    written = 0
    if files:
        root_prefix = skill_path.strip("/").replace("\\", "/")
        for meta in files:
            rel = str(meta.get("path") or "").replace("\\", "/")
            if not rel:
                continue
            if root_prefix:
                if not (rel == root_prefix or rel.startswith(root_prefix + "/")):
                    continue
                out_rel = rel[len(root_prefix) :].lstrip("/")
            else:
                out_rel = rel
            if not out_rel or ".." in Path(out_rel).parts:
                continue
            target = dest / out_rel
            try:
                _download_with_mirrors(full, rel, target)
            except Exception as exc:
                if _optional_skill_file(Path(out_rel).name):
                    print(f"[skills] 略過可選檔 {out_rel}：{exc}")
                    continue
                raise RuntimeError(f"下載 {out_rel} 失敗：{exc}") from exc
            written += 1
            if written >= MAX_SKILL_FILES:
                break
        if written:
            return written, "cdn/api"

    if skill_path and list_err:
        # 大 monorepo 嘅全量 zip 好易 timeout／429；有 skill_path 就唔硬試。
        raise RuntimeError(list_err or "列目錄失敗，而且 git／CDN 都拎唔到檔。")

    if item_id:
        _set_progress(item_id, "installing", "下載 zip")
    zpath = dest / "repo.zip"
    _download_url(f"https://api.github.com/repos/{full}/zipball", zpath)
    if zpath.stat().st_size > MAX_ZIP_BYTES:
        zpath.unlink(missing_ok=True)
        raise RuntimeError("倉庫太大，唔自動下載。請你自己喺瀏覽器睇。")
    try:
        written = _extract_skill_from_zip(zpath, dest, skill_path=skill_path)
    finally:
        zpath.unlink(missing_ok=True)
    if written <= 0:
        raise RuntimeError("zip 入面搵唔到呢個技能資料夾／SKILL.md。")
    return written, "zipball"


def _skill_root(dest: Path) -> Path:
    mds = [p for p in dest.rglob("*") if p.is_file() and p.name.lower() == "skill.md"]
    if mds:
        return mds[0].parent
    return dest


def _copy_into_ada(src: Path, item: dict) -> Path:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(item.get("name") or item.get("id") or "skill")).strip("-")[:48] or "skill"
    root = _skill_root(src)
    targets = [
        skills_install_dir() / slug,
        ada_skills_dir() / slug,
        cursor_home_skills_dir() / slug,
    ]
    for installed in targets:
        if installed.exists():
            shutil.rmtree(installed, ignore_errors=True)
        shutil.copytree(root, installed, dirs_exist_ok=True)
        zpath = installed / "repo.zip"
        if zpath.exists():
            zpath.unlink(missing_ok=True)
    item["install_path"] = str(targets[0])
    item["ada_skill_path"] = str(targets[1])
    return targets[0]


def _set_progress(item_id: str, status: str, progress: str, **extra) -> None:
    data = load()
    for it in data.get("items") or []:
        if it.get("id") == item_id:
            it["status"] = status
            it["progress"] = progress
            for k, v in extra.items():
                it[k] = v
            break
    save(data)
    try:
        from .graph_bridge import pulse

        kind = "integrate" if status == "installed" else "read"
        pulse(
            ["kg:pending-skills", "super:norton", "super:auto", "super:cosmos"],
            kind=kind,
            extra=progress,
            intensity=1.05,
        )
    except Exception:
        pass


def _install_from_github(item: dict) -> tuple[bool, str]:
    from .norton import scan_path, scan_tree

    full = str(item.get("full_name") or "")
    if not full:
        return False, "冇 GitHub 倉庫名。"
    dest = inbox_dir() / str(item.get("id") or "skill")
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    item_id = str(item.get("id") or "")
    if item_id:
        _set_progress(item_id, "installing", "下載中")

    skill_path = str(item.get("skill_path") or "").strip()
    try:
        files_written, method = _install_skill_tree(full, skill_path, dest, item_id=item_id)
    except Exception as exc:
        return False, f"下載失敗：{exc}"
    print(f"[skills] 下載完成 via {method}，{files_written} 個檔")

    if not any(p.is_file() and p.name.lower() == "skill.md" for p in dest.rglob("*")):
        return False, "抽出嚟冇 SKILL.md，唔裝。"

    if item_id:
        _set_progress(item_id, "scanning", "Norton 掃描資料夾")
    tree = scan_tree(dest)
    if not tree.clean:
        return False, tree.spoken

    if item_id:
        _set_progress(item_id, "installing", "安裝入 Ada")
    installed = _copy_into_ada(dest, item)
    item["status"] = "installed"
    item["progress"] = "已安裝"
    item["install_path"] = str(installed)
    return True, f"Norton 掃描通過，已裝入 Ada（{installed.name}）。之後相關任務會用呢個 skill。"


def _install_job(item_id: str) -> None:
    data = load()
    item = next((it for it in data.get("items") or [] if it.get("id") == item_id), None)
    if not item:
        return
    try:
        ok, spoken = _install_from_github(item)
    except Exception as exc:
        ok, spoken = False, str(exc)
    fresh = load()
    for it in fresh.get("items") or []:
        if it.get("id") != item_id:
            continue
        if ok:
            it.update(item)
            it["status"] = "installed"
            it["progress"] = "已安裝"
            it["last_error"] = ""
        else:
            it["status"] = "pending"
            it["progress"] = "失敗"
            it["last_error"] = spoken
        break
    save(fresh)
    write_workbook(fresh)
    try:
        from .graph_bridge import pulse, request_focus

        request_focus(str(item.get("name") or "技能"), meta="skills")
        pulse(
            ["kg:pending-skills", "super:auto", "super:cosmos", "super:ada"],
            kind="integrate" if ok else "read",
            extra=spoken,
            intensity=1.2,
        )
    except Exception:
        pass
    print(f"[skills] {'installed' if ok else 'failed'} {item.get('name')}: {spoken}")


def start_install(needle: str) -> tuple[bool, str]:
    item = _find_item(needle)
    if not item:
        return False, "搵唔到呢個待批准技能。可以講全名，或者喺自動化分頁撳。"
    if item.get("status") == "installed":
        return True, f"「{item.get('name')}」已經裝過。"
    if item.get("status") in {"installing", "scanning"}:
        return True, f"「{item.get('name')}」已經喺度下載／掃描。"
    item_id = str(item.get("id") or "")
    _set_progress(item_id, "installing", "排隊下載")
    threading.Thread(target=_install_job, args=(item_id,), daemon=True, name="ada-skill-install").start()
    return True, f"已批准「{item.get('name')}」。而家下載、Norton 掃描，清潔就會裝入 Ada。"


def decide(needle: str, *, approve: bool) -> tuple[bool, str]:
    data = load()
    item = _find_item(needle)
    if not item:
        return False, "搵唔到呢個待批准技能。可以講全名，或者喺自動化分頁撳。"
    if not approve:
        item["status"] = "rejected"
        item["progress"] = "已拒絕"
        save(data)
        write_workbook(data)
        return True, f"已拒絕「{item.get('name')}」，唔會下載。"
    return start_install(str(item.get("id") or needle))


def maybe_discover(*, force: bool = False) -> str:
    if not force:
        p = last_hunt_path()
        if p.exists():
            try:
                prev = json.loads(p.read_text(encoding="utf-8"))
                ts = datetime.strptime(str(prev.get("ts") or ""), "%Y-%m-%d %H:%M:%S")
                from .automations import interval_s

                gap = interval_s("skill_hunt", 7 * 86400)
                if (datetime.now() - ts).total_seconds() < gap:
                    return ""
            except Exception:
                pass
    _, spoken = discover()
    return spoken


# 語音
_HUNT_RE = re.compile(
    r"("
    r"(搵|找|搜|更新).{0,10}(技能|skill|agent).{0,10}(github|進化|清單|excel)?|"
    r"(待批准).{0,8}(技能|skill|清單|excel)|"
    r"打開.{0,8}(待批准|技能).{0,6}(excel|表)?"
    r")",
    re.I,
)
_DECIDE_RE = re.compile(
    r"(?P<op>批准|拒絕|不准|同意下載|唔好下載)\s*(?P<name>.+)",
    re.I,
)


def wants_skills(text: str) -> bool:
    t = text or ""
    if _HUNT_RE.search(t):
        return True
    if _DECIDE_RE.search(t) and re.search(r"技能|skill|agent|github", t, re.I):
        return True
    if re.search(r"(批准|拒絕).{0,20}(技能|skill|agent)", t, re.I):
        return True
    return False


def try_skills(text: str):
    from .tools import ToolResult
    from .actions import open_path

    t = (text or "").strip()
    if not wants_skills(t):
        return None
    if re.search(r"打開.{0,8}(待批准|技能).{0,6}(excel|表)?", t, re.I):
        p = ensure_workbook()
        open_path(p)
        return ToolResult(f"已打開 {p.name}。")
    if re.search(r"(搵|找|搜|更新).{0,10}(技能|skill|agent)", t, re.I) or re.search(r"待批准", t):
        if re.search(r"待批准", t) and not re.search(r"搵|找|搜|更新", t):
            n = len(pending_preview(80))
            return ToolResult(f"而家有 {n} 個待批准技能。Excel 喺 D 盤 workbooks。批准先會下載。")
        _, spoken = discover()
        return ToolResult(spoken)
    m = _DECIDE_RE.search(t)
    if m:
        name = re.sub(r"(技能|skill|agent|呢個|嗰個)", "", m.group("name") or "", flags=re.I).strip()
        approve = not re.search(r"拒絕|不准|唔好", m.group("op") or "")
        ok, spoken = decide(name, approve=approve)
        return ToolResult(spoken)
    hit = re.search(r"(批准|拒絕).{0,6}(.+)", t)
    if hit:
        approve = hit.group(1) == "批准"
        name = re.sub(r"(技能|skill|agent)", "", hit.group(2), flags=re.I).strip()
        _, spoken = decide(name, approve=approve)
        return ToolResult(spoken)
    return None
