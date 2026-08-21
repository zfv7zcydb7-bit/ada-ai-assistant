"""Cookie／熱快取：類似瀏覽器 cookie，把處理過嘅問題做法記住，下次同類走捷徑。"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import config

_lock = threading.Lock()
_cache: list[dict] | None = None
_last_hits: list[dict] = []
_last_q = ""

MAX_COOKIES = 80
TTL_DAYS = 21
LIVE_TTL_DAYS = 2
MAX_FILES = 8
MIN_SCORE = 0.34
STRONG_SCORE = 0.62
FAST_SCORE = 0.66

SECRET_RE = re.compile(
    r"(password|passwd|密碼|口令|api[_-]?key|secret|token|private[_-]?key|\.env\b|ssh)",
    re.I,
)
WIN_PATH_RE = re.compile(
    r"[A-Za-z]:\\(?:[^\\/:*?\"<>|\r\n]+\\)*[^\\/:*?\"<>|\r\n]{2,}"
)
LIVE_RE = re.compile(
    r"("
    r"有冇開|有沒有開|開咗未|開著|開緊|開着呢|有開嗎|開了嗎|開咗嗎|"
    r"進程|郵件|电邮|電郵|email|outlook|gmail|inbox|未讀|"
    r"天氣|股價|股价|匯率|"
    r"\bgpu\b|風扇|用量|而家.*用|幾點|几点|"
    r"有冇信|今日有咩email"
    r")",
    re.I,
)
CODE_RE = re.compile(
    r"(改|優化|优化|加一|修|安裝|安装|進化|进化|動畫|动画|bug|重構)",
    re.I,
)
FACT_RE = re.compile(
    r"(喺邊|在哪|邊度|边度|係咩|是什么|是甚麼|電話|电话|備份|备份|路徑|路径|幾號|几号)",
    re.I,
)
SKIP_Q_RE = re.compile(
    r"("
    r"^[\s達达嘿嗨]*$"
    r"|你好|有咩要我做|冇嘢|没嘢|收工|晚安|早晨"
    r"|正在思考|正在搜索|完成。"
    r")",
    re.I,
)
STOP = set("的了不是我你佢嘅咗喺唔係啦咯啊呀吓咧呢啲嗰個咁同再請幫一下吓噃噉")
ALIASES = (
    ("細佬", "阿b"),
    ("阿 b", "阿b"),
    ("市場台", "報價台8700"),
    ("視像台", "報價台8700"),
    ("wimworld", "rimworld"),
    ("美股奇權", "期權"),
    ("奇權", "期權"),
    ("g pu", "gpu"),
    ("opend", "futuopend"),
    ("喺邊", "在哪"),
    ("邊度", "在哪"),
    ("在哪裡", "在哪"),
    ("在哪里", "在哪"),
)


def _cookie_path() -> Path:
    root = Path(str(getattr(config, "MEMORY_DIR", r"D:\Ada AI Assistant")))
    root.mkdir(parents=True, exist_ok=True)
    return root / "cookies.json"


def _log_dir() -> Path:
    return Path(str(getattr(config, "CHAT_LOG_DIR", Path(str(config.MEMORY_DIR)) / "logs")))


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _parse_dt(raw: str) -> datetime | None:
    t = (raw or "").strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(t[:16], fmt)
        except ValueError:
            continue
    return None


def normalize(text: str) -> str:
    t = (text or "").strip().lower()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"[，。！？!?、,：:；;（）()【】\[\]\"'`]", " ", t)
    for src, dst in ALIASES:
        t = t.replace(src, dst)
    t = re.sub(r"[啦咯啊呀吓咧噃]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def tokens(text: str) -> set[str]:
    t = normalize(text)
    if not t:
        return set()
    out: set[str] = set()
    for w in re.findall(r"[a-z][a-z0-9._-]{1,}", t):
        if w not in {"http", "https", "www"}:
            out.add(w)
    for n in re.findall(r"\d+\.\d+|\d{2,}", t):
        out.add(n)
    cjk = [c for c in re.findall(r"[\u4e00-\u9fff]", t) if c not in STOP]
    for i in range(len(cjk) - 1):
        out.add(cjk[i] + cjk[i + 1])
    return out


def _kind(text: str) -> str:
    if LIVE_RE.search(text or ""):
        return "live"
    if CODE_RE.search(text or ""):
        return "code"
    if FACT_RE.search(text or ""):
        return "fact"
    return "task"


def _id_of(q: str) -> str:
    return hashlib.sha1(normalize(q).encode("utf-8", errors="replace")).hexdigest()[:12]


def _paths_from(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for m in WIN_PATH_RE.finditer(text or ""):
        p = m.group(0).rstrip("\\/.,;:)`'\"。．、 ")
        key = p.lower()
        if key in seen or SECRET_RE.search(p):
            continue
        if any(bad in key for bad in (".env", "\\ssh", "credentials", "token")):
            continue
        seen.add(key)
        found.append(p)
        if len(found) >= MAX_FILES:
            break
    return found


def _score(q_tokens: set[str], cookie: dict, q_norm: str) -> float:
    if not q_tokens:
        return 0.0
    ct = set(cookie.get("tokens") or [])
    if not ct:
        ct = tokens(str(cookie.get("q") or ""))
    inter = q_tokens & ct
    if not inter:
        cq = normalize(str(cookie.get("q") or ""))
        if q_norm and cq and (q_norm in cq or cq in q_norm):
            return 0.7
        return 0.0
    union = q_tokens | ct
    j = len(inter) / max(1, len(union))
    cover = len(inter) / max(1, min(len(q_tokens), len(ct)))
    bonus = 0.12 if len(inter) >= 3 else 0.0
    cq = normalize(str(cookie.get("q") or ""))
    if q_norm and cq and (q_norm in cq or cq in q_norm):
        bonus += 0.22
    vers_q = {t for t in q_tokens if re.match(r"^\d+\.\d+$", t)}
    vers_c = {t for t in ct if re.match(r"^\d+\.\d+$", t)}
    if vers_q & vers_c:
        bonus += 0.08
    return min(1.0, j * 0.55 + cover * 0.45 + bonus)


def _expired(item: dict) -> bool:
    used = _parse_dt(str(item.get("used") or item.get("created") or "")) or datetime.now()
    days = LIVE_TTL_DAYS if item.get("kind") == "live" else TTL_DAYS
    try:
        days = int(item.get("ttl_days") or days)
    except (TypeError, ValueError):
        pass
    return datetime.now() - used > timedelta(days=max(1, days))


def _load() -> list[dict]:
    global _cache
    with _lock:
        if _cache is not None:
            return _cache
        path = _cookie_path()
        items: list[dict] = []
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    items = [x for x in data if isinstance(x, dict)]
            except Exception:
                items = []
        _cache = items
        if not items:
            try:
                _cache = _ingest_unlocked()
                _save_unlocked(_cache)
            except Exception as exc:
                print(f"[cookie] ingest：{exc}")
                _cache = []
        return _cache


def _save_unlocked(items: list[dict]) -> None:
    global _cache
    keep = [it for it in items if not _expired(it)][:MAX_COOKIES]
    _cache = keep
    tmp = _cookie_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_cookie_path())


def _clip_answer(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    sents = [s.strip() for s in re.split(r"(?<=[。．!！?？])\s*", raw) if s.strip()]
    skip = re.compile(r"^(我先|我去|我喺本機|我再|初步|跟住|搵到備份)")
    useful = [s for s in sents if not skip.search(s)]
    if not useful:
        useful = sents[-2:] if sents else []
    with_path = [s for s in useful if WIN_PATH_RE.search(s)]
    chosen = with_path or useful
    t = " ".join(chosen[:3])
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\*{1,2}", "", t)
    return t[:220]


def _recipe(answer: str, files: list[str], extras: list[str]) -> str:
    bits: list[str] = []
    if files:
        bits.append("優先讀：" + "；".join(files[:6]))
    cmds = [x for x in extras if x and not WIN_PATH_RE.search(x) and len(x) > 4]
    if cmds:
        bits.append("用過：" + "；".join(cmds[:4])[:180])
    ports = re.findall(r"埠\s*(\d{4,5})", answer or "")
    if ports:
        bits.append("埠 " + "、".join(list(dict.fromkeys(ports))[:4]))
    ticks = re.findall(r"`([^`]{2,48})`", answer or "")
    if ticks:
        bits.append("關鍵：" + "、".join(list(dict.fromkeys(ticks))[:4]))
    return " ".join(bits)[:280]


def _ingest_unlocked() -> list[dict]:
    """由 traces／對話紀錄冷啟動 Cookie 罐。"""
    items: list[dict] = []
    by_id: dict[str, dict] = {}
    root = _log_dir()
    if not root.is_dir():
        return items

    def _put(q: str, answer: str, extras: list[str]) -> None:
        q = (q or "").strip()
        if len(q) < 6 or SKIP_Q_RE.search(q) or SECRET_RE.search(q):
            return
        if SKIP_Q_RE.search(answer or "") and len(answer or "") < 20:
            return
        files = _paths_from(answer) + [x for x in extras if WIN_PATH_RE.search(x or "")]
        files = list(dict.fromkeys(files))[:MAX_FILES]
        rec = {
            "id": _id_of(q),
            "q": q[:160],
            "tokens": sorted(tokens(q)),
            "kind": _kind(q),
            "files": files,
            "recipe": _recipe(answer, files, extras),
            "answer": _clip_answer(answer),
            "hits": 1,
            "created": _now(),
            "used": _now(),
            "ttl_days": LIVE_TTL_DAYS if _kind(q) == "live" else TTL_DAYS,
        }
        old = by_id.get(rec["id"])
        if old:
            old["hits"] = int(old.get("hits") or 1) + 1
            if files:
                old["files"] = list(dict.fromkeys([*(old.get("files") or []), *files]))[:MAX_FILES]
            if rec["answer"] and len(rec["answer"]) > len(str(old.get("answer") or "")):
                old["answer"] = rec["answer"]
                old["recipe"] = rec["recipe"] or old.get("recipe")
            return
        by_id[rec["id"]] = rec

    for p in sorted(root.glob("trace-*.jsonl"))[-5:]:
        q = ""
        extras: list[str] = []
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in lines:
            try:
                ev = json.loads(ln)
            except Exception:
                continue
            if not isinstance(ev, dict):
                continue
            kind = str(ev.get("kind") or "")
            if kind == "status" and "思考" in str(ev.get("title") or ""):
                if q:
                    _put(q, "", extras)
                q = str(ev.get("detail") or "")[:160]
                extras = []
                continue
            extra = str(ev.get("detail") or ev.get("extra") or "")
            if extra and extra.lower() not in {"read_file", "grep", "list_dir", "read", "tool"}:
                extras.append(extra[:180])
            if kind == "done" and q:
                _put(q, "", extras)
                q = ""
                extras = []
        if q:
            _put(q, "", extras)

    msg_re = re.compile(
        r"<!-- ada:msg role=(?P<role>[^\s]+) time=\d{2}:\d{2}:\d{2}(?: meta=(?P<meta>.*?))? -->\s*"
        r"(?P<body>.*?)"
        r"<!-- /ada:msg -->",
        re.S,
    )
    last_user = ""
    for p in sorted(root.glob("chat-*.md"))[-5:]:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        last_user = ""
        for m in msg_re.finditer(text):
            role = (m.group("role") or "").strip()
            body = (m.group("body") or "").strip()
            if role in {"你", "user"}:
                last_user = body
                continue
            if role in {"Ada", "ada", "assistant"} and last_user:
                _put(last_user, body, [])
                last_user = ""

    items = sorted(by_id.values(), key=lambda x: int(x.get("hits") or 1), reverse=True)
    return items[:MAX_COOKIES]


def lookup(text: str, *, limit: int = 2) -> list[dict]:
    global _last_hits, _last_q
    q = (text or "").strip()
    if len(q) < 4 or SKIP_Q_RE.search(q):
        _last_hits = []
        _last_q = ""
        return []
    q_norm = normalize(q)
    if q_norm and q_norm == _last_q:
        return _last_hits[:limit]
    q_tokens = tokens(q)
    ranked: list[tuple[float, dict]] = []
    for it in _load():
        if _expired(it):
            continue
        s = _score(q_tokens, it, q_norm)
        if s >= MIN_SCORE:
            ranked.append((s, it))
    ranked.sort(key=lambda x: x[0], reverse=True)
    hits = []
    for s, it in ranked[:limit]:
        row = dict(it)
        row["score"] = round(s, 3)
        hits.append(row)
    _last_hits = hits
    _last_q = q_norm
    if hits:
        try:
            from .graph_bridge import pulse

            pulse(["super:ada", "super:cookie", "super:memory"], kind="read", intensity=0.95)
        except Exception:
            pass
        _bump_hits([h["id"] for h in hits if h.get("id")])
    return hits


def _bump_hits(ids: list[str]) -> None:
    if not ids:
        return
    want = set(ids)
    items = _load()
    changed = False
    with _lock:
        for it in items:
            if it.get("id") in want:
                it["hits"] = int(it.get("hits") or 1) + 1
                it["used"] = _now()
                changed = True
        if changed:
            _save_unlocked(items)


def is_strong_hit(text: str) -> bool:
    hits = _last_hits or lookup(text, limit=1)
    return bool(hits) and float(hits[0].get("score") or 0) >= STRONG_SCORE


def as_prompt_extra(user_text: str = "") -> str:
    hits = lookup(user_text, limit=2) if user_text else []
    if not hits:
        return ""
    lines = [
        "熱快取／Cookie（類似瀏覽器快取；命中就跟住用，唔好由頭 glob／grep 成個倉庫）："
    ]
    for h in hits:
        kind = h.get("kind") or "task"
        q = str(h.get("q") or "")[:80]
        rec = str(h.get("recipe") or "").strip()
        files = h.get("files") or []
        ans = str(h.get("answer") or "").strip()
        score = h.get("score") or 0
        lines.append(f"- 「{q}」（命中 {score:.2f}，{kind}）")
        if rec:
            lines.append(f"  做法：{rec}")
        if files:
            lines.append("  檔：" + "；".join(str(f) for f in files[:6]))
        if kind == "live":
            lines.append("  即時狀態要重新核對，唔好直接覆誦舊答案。")
        elif ans:
            lines.append(f"  上次：{ans[:140]}")
    lines.append("靜態路徑／做法可以直接用；郵件、進程、GPU、天氣、股價要重新查。")
    return "\n".join(lines)


def try_fast(text: str) -> str | None:
    """靜態事實高命中：唔經大腦，直接用 Cookie（類似 304）。"""
    q = (text or "").strip()
    if len(q) < 6 or len(q) > 90:
        return None
    if LIVE_RE.search(q) or CODE_RE.search(q) or SKIP_Q_RE.search(q):
        return None
    if re.search(r"記住|记住|忘記|忘记|forget|刪除記憶", q):
        return None
    if not FACT_RE.search(q):
        return None
    hits = lookup(q, limit=1)
    if not hits:
        return None
    h = hits[0]
    if float(h.get("score") or 0) < FAST_SCORE:
        return None
    if h.get("kind") == "live":
        return None
    ans = str(h.get("answer") or "").strip()
    files = h.get("files") or []
    if not ans and not files:
        return None
    if ans and not SECRET_RE.search(ans):
        spoken = ans
        if files and files[0] not in spoken:
            spoken = f"{spoken.rstrip('。.')}。路徑：{Path(str(files[0])).name}"
        print(f"[cookie] 快取命中 {h.get('score')} ← {h.get('q')}")
        try:
            from .trace import emit

            emit("local", "Cookie 命中", detail=str(h.get("q") or "")[:120])
        except Exception:
            pass
        return spoken[:280]
    if files:
        loc = files[0]
        print(f"[cookie] 快取路徑 {h.get('score')} ← {h.get('q')}")
        return f"上次喺 {Path(loc).name}（{Path(loc).parent.name}）。"
    return None


def remember_from_trace(query: str, answer: str = "") -> None:
    extras: list[str] = []
    try:
        from .trace import turn_extras

        extras = turn_extras()
    except Exception:
        pass
    remember_turn(query, answer=answer, extras=extras)


def remember_turn(
    query: str,
    *,
    answer: str = "",
    extras: list[str] | None = None,
) -> None:
    q = (query or "").strip()
    if len(q) < 6 or SKIP_Q_RE.search(q) or SECRET_RE.search(q):
        return
    extras = [str(x).strip()[:180] for x in (extras or []) if str(x).strip()]
    files = _paths_from(answer) + [x for x in extras if WIN_PATH_RE.search(x)]
    files = list(dict.fromkeys(files))[:MAX_FILES]
    kind = _kind(q)
    rec = {
        "id": _id_of(q),
        "q": q[:160],
        "tokens": sorted(tokens(q)),
        "kind": kind,
        "files": files,
        "recipe": _recipe(answer, files, extras),
        "answer": "" if kind == "live" else _clip_answer(answer),
        "hits": 1,
        "created": _now(),
        "used": _now(),
        "ttl_days": LIVE_TTL_DAYS if kind == "live" else TTL_DAYS,
    }
    items = _load()
    q_tokens = set(rec["tokens"])
    q_norm = normalize(q)
    with _lock:
        merged = False
        for it in items:
            s = _score(q_tokens, it, q_norm)
            if it.get("id") == rec["id"] or s >= 0.78:
                it["hits"] = int(it.get("hits") or 1) + 1
                it["used"] = _now()
                it["kind"] = kind
                if files:
                    it["files"] = list(dict.fromkeys([*(it.get("files") or []), *files]))[:MAX_FILES]
                if rec["recipe"]:
                    it["recipe"] = rec["recipe"]
                if rec["answer"]:
                    it["answer"] = rec["answer"]
                it["tokens"] = sorted(set(it.get("tokens") or []) | q_tokens)
                merged = True
                break
        if not merged:
            items.insert(0, rec)
        _save_unlocked(items)


def forget(query: str = "") -> str:
    global _last_hits, _last_q
    q = (query or "").strip()
    items = _load()
    with _lock:
        if not q or q in {"全部", "所有", "all"}:
            n = len(items)
            _save_unlocked([])
            _last_hits = []
            _last_q = ""
            return f"已清空 {n} 條 Cookie。"
        keep = [
            it
            for it in items
            if q != str(it.get("id") or "")
            and q.lower() not in str(it.get("q") or "").lower()
        ]
        removed = len(items) - len(keep)
        if not removed:
            return f"Cookie 入面搵唔到「{q}」。"
        _save_unlocked(keep)
        _last_hits = []
        _last_q = ""
        return f"已刪 {removed} 條 Cookie。"


def snapshot() -> dict:
    items = _load()
    return {
        "count": len(items),
        "items": [
            {
                "id": it.get("id"),
                "q": it.get("q"),
                "kind": it.get("kind"),
                "hits": it.get("hits") or 1,
                "files": (it.get("files") or [])[:4],
                "recipe": it.get("recipe") or "",
                "used": it.get("used") or "",
            }
            for it in items[:40]
        ],
        "hits": [
            {"q": h.get("q"), "score": h.get("score"), "kind": h.get("kind")}
            for h in _last_hits
        ],
    }
