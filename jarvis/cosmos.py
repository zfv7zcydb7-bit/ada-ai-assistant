"""用戶宇宙：每個新話題分類、記偏好，圖譜節點會長大。"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path

from . import config

_lock = threading.Lock()
MAX_TOPICS = 24
SKIP_RE = re.compile(
    r"("
    r"^(喂|嘿|嗨|你好|hi|hey|ada)[\s,，.。!！?？]*$|"
    r"而家幾點|幾點鐘|記憶體用量|\bram\b|\bcpu\b|"
    r"待命|喚醒"
    r")",
    re.I,
)
FOLLOWUP_RE = re.compile(
    r"^("
    r"(可以)?詳細點(解釋)?(嗎|呀|吖)?|"
    r"再(講|說|解釋|講一次)|"
    r"繼續(講)?|"
    r"然後呢|"
    r"點解|"
    r"講清楚啲|"
    r"再詳細"
    r")[\s?？!！。.]*$",
    re.I,
)
LETTER_PASTE_RE = re.compile(r"^\s*dear\s+(sir|madam)", re.I)
PREF_RE = re.compile(
    r"("
    r"鍾意|鐘意|喜歡|習慣|偏好|下次|以後|記住|"
    r"要快|快啲|唔好再|不要再|改為|改做|用返"
    r")",
    re.I,
)
CATS: list[tuple[str, tuple[str, ...]]] = [
    ("交易", ("期權", "option", "美股", "futu", "富途", "倉", "trader", "vwap", "kdj", "止蝕")),
    (
        "工作",
        (
            "mep",
            "revit",
            "clp",
            "港燈",
            "工程",
            "發票",
            "crm",
            "承建",
            "load estimation",
            "hkust",
            "fsd",
            "nrb",
            "epd",
            "科技大學",
            "網絡路徑",
            "迪士尼",
            "p1500",
            "p1450",
            "wsp",
        ),
    ),
    ("家庭", ("阿b", "happy", "我媽", "我爸", "細佬", "弟弟")),
    ("技術", ("cursor", "python", "ui", "hud", "圖譜", "norton", "skill", "cli", "copilot", "grok")),
    ("安全", ("norton", "掃描", "有毒", "quarantine", "密碼", "zscaler")),
    ("生活", ("行程", "gmail", "會議", "飲水", "健身", "消費", "excel", "電影", "故事")),
    ("偏好", ("鍾意", "短答", "粵語", "語音", "記住")),
    ("專案", ("project", "專案", "倉庫", "auto trader")),
]
CANON_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(
            r"(hkust|科技大學|nrb).{0,80}(fsd|epd|letter)"
            r"|(fsd|epd)\s*letter"
            r"|那封\s*letter"
            r"|上次.{0,16}letter"
            r"|special gases|microelectroni",
            re.I,
        ),
        "HKUST FSD letter",
        "工作",
    ),
    (
        re.compile(r"迪士尼|p1500|p1450", re.I),
        "迪士尼項目路徑",
        "工作",
    ),
    (
        re.compile(r"人鬼情未了", re.I),
        "人鬼情未了",
        "生活",
    ),
]


def _root() -> Path:
    d = Path(str(getattr(config, "BRAIN_DIR", Path(str(config.MEMORY_DIR)) / "brain")))
    d.mkdir(parents=True, exist_ok=True)
    (d / "topics").mkdir(parents=True, exist_ok=True)
    return d


def catalog_path() -> Path:
    return _root() / "topics.json"


def load() -> dict:
    p = catalog_path()
    if not p.exists():
        return {"topics": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("topics"), list):
            return data
    except Exception:
        pass
    return {"topics": []}


def save(data: dict) -> None:
    p = catalog_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def classify(text: str) -> str:
    blob = (text or "").lower()
    best, score = "其他", 0
    for cat, keys in CATS:
        n = sum(1 for k in keys if k.lower() in blob)
        if n > score:
            best, score = cat, n
    if score == 0 and PREF_RE.search(text or ""):
        return "偏好"
    return best


def _canonical(text: str) -> tuple[str, str] | None:
    blob = text or ""
    for pat, label, cat in CANON_RULES:
        if pat.search(blob):
            return label, cat
    return None


def _norm(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text or "").lower()


def _is_noise(label: str, snippet: str = "") -> bool:
    blob = f"{label} {snippet}".strip()
    if FOLLOWUP_RE.search((label or "").strip()) or FOLLOWUP_RE.search((snippet or "").strip()):
        return True
    if LETTER_PASTE_RE.search(snippet or "") and not _canonical(snippet):
        return True
    if len(_norm(label)) < 2:
        return True
    return False


def _cluster(label: str, snippet: str = "") -> tuple[str, str, str]:
    """回傳 (merge_key, category, canonical_label)。"""
    blob = f"{label} {snippet}"
    hit = _canonical(blob)
    if hit:
        lab, cat = hit
        return _norm(lab), cat, lab
    lab = (label or "").strip() or _slug(snippet)
    try:
        from .brain_vault import canon_person

        person = canon_person(lab)
        if person and person != lab and len(lab) <= 8:
            lab = person
    except Exception:
        pass
    cat = classify(blob)
    return _norm(lab) or lab.lower(), cat, lab[:24]


def _slug(text: str) -> str:
    t = re.sub(r"https?://\S+", " ", text or "")
    t = re.sub(r"[^\w\u4e00-\u9fff]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^(喂|嘿|嗨|hey|ada)\s+", "", t, flags=re.I)
    words = t.split()
    if not words:
        return ""
    # 取資訊量較高嘅詞
    skip = {"我", "你", "唔", "係", "嘅", "咗", "喺", "啦", "啊", "同", "一個", "這個", "呢個"}
    keep = [w for w in words if w.lower() not in skip and len(w) >= 2][:4]
    label = "".join(keep) if keep else words[0]
    return label[:24]


def _write_md(cat: str, label: str, item: dict) -> Path:
    folder = _root() / "topics" / cat
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[\\/:*?\"<>|]", "", label)[:40] or "話題"
    path = folder / f"{safe}.md"
    prefs = item.get("prefs") or []
    lines = [
        f"# {label}",
        "",
        f"- 分類：[[{cat}]]",
        f"- 次數：{item.get('hits') or 1}",
        f"- 最近：{item.get('last') or ''}",
        f"- 連：[[Ada]] [[Memory]]",
        "",
    ]
    if prefs:
        lines.append("## 偏好")
        lines.append("")
        for p in prefs[-8:]:
            lines.append(f"- {p}")
        lines.append("")
    snippet = str(item.get("snippet") or "").strip()
    if snippet:
        lines.append("## 最近一句")
        lines.append("")
        lines.append(snippet[:240])
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def catalog() -> list[dict]:
    data = load()
    items = [
        it
        for it in data.get("topics") or []
        if isinstance(it, dict) and not _is_noise(str(it.get("label") or ""), str(it.get("snippet") or ""))
    ]
    items.sort(key=lambda it: int(it.get("hits") or 0), reverse=True)
    return items[:MAX_TOPICS]


def compact() -> int:
    """合併重複話題、丟掉跟進句／貼上信件，刪多餘 md。"""
    with _lock:
        data = load()
        groups: dict[str, list[dict]] = {}
        for it in data.get("topics") or []:
            if not isinstance(it, dict):
                continue
            label = str(it.get("label") or "")
            snippet = str(it.get("snippet") or "")
            if _is_noise(label, snippet):
                continue
            key, cat, lab = _cluster(label, snippet)
            if not key:
                continue
            groups.setdefault(key, []).append((it, cat, lab))
        merged: list[dict] = []
        keep_files: set[Path] = set()
        for items in groups.values():
            items.sort(
                key=lambda pair: (
                    int(pair[0].get("hits") or 0),
                    str(pair[0].get("last") or ""),
                ),
                reverse=True,
            )
            primary = dict(items[0][0])
            cat = items[0][1] or str(primary.get("category") or "其他")
            label = items[0][2] or str(primary.get("label") or "話題")
            hits = sum(int(pair[0].get("hits") or 0) for pair in items)
            prefs: list[str] = []
            for pair in items:
                for pref in pair[0].get("prefs") or []:
                    if pref not in prefs:
                        prefs.append(str(pref))
            latest = max(items, key=lambda pair: str(pair[0].get("last") or ""))[0]
            primary.update(
                {
                    "id": re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", label.lower())[:48],
                    "label": label,
                    "category": cat,
                    "hits": hits,
                    "prefs": prefs[-8:],
                    "snippet": str(latest.get("snippet") or primary.get("snippet") or "")[:180],
                    "last": latest.get("last") or primary.get("last"),
                }
            )
            merged.append(primary)
            keep_files.add(_write_md(cat, label, primary).resolve())
        data["topics"] = merged
        save(data)
        removed = 0
        topics_root = _root() / "topics"
        if topics_root.exists():
            for path in topics_root.rglob("*.md"):
                if path.resolve() in keep_files:
                    continue
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
            for folder in sorted((p for p in topics_root.rglob("*") if p.is_dir()), reverse=True):
                try:
                    next(folder.iterdir())
                except StopIteration:
                    try:
                        folder.rmdir()
                    except OSError:
                        pass
        print(f"[cosmos] compact -> {len(merged)} topics, removed {removed} duplicate md")
        try:
            from .graph_bridge import pulse

            pulse(["super:ada", "super:cosmos", "super:vault"], kind="integrate", extra="compact", intensity=1.05)
        except Exception:
            pass
        return removed


def as_prompt_extra() -> str:
    items = catalog()[:12]
    if not items:
        return ""
    bits = [f"{it.get('category')}／{it.get('label')}（{it.get('hits')}次）" for it in items]
    return "用戶宇宙主題（按次數）：" + "、".join(bits) + "。答題時跟分類同已知偏好。"


def learn_turn(user_text: str, reply: str = "") -> dict | None:
    """每條新話題：分類、記偏好、寫腦圖。跟進句同貼上信件唔開新節點。"""
    from .tools import wants_resources, wants_time

    t = re.sub(r"\s+", " ", (user_text or "").strip())
    if len(t) < 8 or SKIP_RE.search(t) or FOLLOWUP_RE.search(t):
        return None
    if wants_time(t) or wants_resources(t):
        return None
    if LETTER_PASTE_RE.search(t) and len(t) > 80 and not _canonical(t):
        return None
    if len(t) > 480 and not _canonical(t):
        return None
    hit_canon = _canonical(t)
    if hit_canon:
        label, cat = hit_canon
    else:
        label = _slug(t)
        cat = classify(t + " " + (reply or ""))
    if len(label) < 2:
        return None
    key = _cluster(label, t)[0]
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with _lock:
        data = load()
        hit = None
        for it in data.get("topics") or []:
            if not isinstance(it, dict):
                continue
            existing_key = _cluster(str(it.get("label") or ""), str(it.get("snippet") or ""))[0]
            if existing_key == key or str(it.get("label") or "") == label:
                hit = it
                break
            if len(label) >= 6 and label in str(it.get("label") or ""):
                hit = it
                break
        if hit is None:
            hit = {
                "id": re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", label.lower())[:48],
                "label": label,
                "category": cat,
                "hits": 0,
                "prefs": [],
                "snippet": "",
                "last": now,
            }
            data.setdefault("topics", []).append(hit)
        hit["hits"] = int(hit.get("hits") or 0) + 1
        hit["last"] = now
        hit["label"] = label
        hit["category"] = cat or hit.get("category") or "其他"
        hit["snippet"] = t[:180]
        pref = ""
        if PREF_RE.search(t):
            pref = t[:120]
            prefs = list(hit.get("prefs") or [])
            if pref not in prefs:
                prefs.append(pref)
                hit["prefs"] = prefs[-8:]
        save(data)
        path = _write_md(str(hit.get("category") or cat), str(hit.get("label") or label), hit)

    if pref:
        try:
            from .memory import remember

            remember(f"偏好：{pref}", silent=True)
        except Exception:
            pass
    try:
        from .graph_bridge import pulse, request_focus

        request_focus(str(hit.get("label") or label), meta="cosmos")
        pulse(
            ["super:ada", "super:cosmos", str(hit.get("label") or label)],
            kind="create",
            extra=str(path),
            intensity=1.2,
        )
    except Exception:
        pass
    print(f"[cosmos] {hit.get('category')}／{hit.get('label')} ×{hit.get('hits')} → {path}")
    return hit
