"""冷記憶：跨對話事實，存 D:\\Jarvis（可用 JARVIS_MEMORY_DIR 改）。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import config
from .tools import ToolResult

MEMORY_DIR = Path(str(getattr(config, "MEMORY_DIR", r"D:\Ada AI Assistant")))
MEMORY_FILE = MEMORY_DIR / "memory.md"
PATHS_FILE = MEMORY_DIR / "paths.json"
MAX_FACTS = 80
MAX_FACT_LEN = 180
MAX_PATHS = 24

HEADER = """# Ada AI Assistant 冷記憶
# 一行一件事。愛好、工作、習慣寫喺呢度。唔好放密碼、金鑰。

"""

SECRET_RE = re.compile(
    r"(password|passwd|密碼|口令|api[_-]?key|secret|token|private[_-]?key|\.env\b|ssh)",
    re.I,
)
REMEMBER_RE = re.compile(
    r"^(?:請|麻烦|麻煩)?(?:幫我|帮我)?(?:記住|记住|記低|记低)\s*[，,.:：]?\s*(.+)$",
    re.I | re.S,
)
REMEMBER_EN_RE = re.compile(r"^remember\s+(?:that\s+|this\s+)?(.+)$", re.I | re.S)
FORGET_RE = re.compile(
    r"^(?:請|请)?(?:幫我|帮我)?(?:忘記|忘记|唔好記得|不要记得|刪除記憶|删除记忆|forget)\s*[，,.:：]?\s*(.+)$",
    re.I | re.S,
)
RECALL_RE = re.compile(
    r"("
    r"冷記憶|冷记忆|"
    r"你記得咩|你记得什么|記咗啲咩|记了什么|"
    r"有咩記憶|有什么记忆|讀返記憶|读回记忆|"
    r"what do you remember|list (your )?memor"
    r")",
    re.I,
)
TAG_RE = re.compile(r"<\|remember\|>\s*(.+)")
QUESTION_RE = re.compile(r"[？?]|嗎\s*$|咩嘢|乜嘢|係咪|是不是|唔知")
HOBBY_RE = re.compile(
    r"(?:我(?:好)?|本人)?(?:鍾意|鐘意|喜歡|爱好|愛好)\s*(.+)",
    re.I,
)
WORK_RE = re.compile(
    r"("
    r"我(?:嘅|的)?工作(?:係|是)\s*(.+)"
    r"|我(?:喺|在)\s*(.+?)(?:返工|上班|工作|做嘢)"
    r"|我(?:做|係|是)\s*((?:.+?)(?:工程師|工程师|開發|开发|律師|医生|醫生|分析|交易員|trader|engineer))"
    r"|i work (?:at|as|for)\s+(.+)"
    r"|i(?:'m| am) an?\s+(.+)"
    r")",
    re.I,
)
HABIT_RE = re.compile(
    r"(?:我(?:平時|成日|經常|每天|每日))(?:會|都)?\s*(.+)",
    re.I,
)


def ensure_dir() -> Path:
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    if not MEMORY_FILE.exists():
        MEMORY_FILE.write_text(HEADER, encoding="utf-8")
    try:
        from .brain_vault import ensure_brain

        ensure_brain()
    except Exception as exc:
        print(f"[memory] brain vault：{exc}")
    return MEMORY_DIR


def load_facts() -> list[str]:
    ensure_dir()
    facts: list[str] = []
    try:
        text = MEMORY_FILE.read_text(encoding="utf-8")
    except OSError:
        return facts
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        if line:
            facts.append(line)
    return facts


def _write_facts(facts: list[str]) -> None:
    ensure_dir()
    body = HEADER + "".join(f"- {f}\n" for f in facts[:MAX_FACTS])
    tmp = MEMORY_FILE.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(MEMORY_FILE)


def load_paths() -> list[dict]:
    ensure_dir()
    if not PATHS_FILE.exists():
        return []
    try:
        data = json.loads(PATHS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    out: list[dict] = []
    if not isinstance(data, list):
        return out
    for item in data:
        if isinstance(item, str):
            p = item.strip()
            if p:
                out.append({"path": p, "note": "", "added": ""})
            continue
        if not isinstance(item, dict):
            continue
        p = str(item.get("path") or "").strip()
        if not p:
            continue
        out.append(
            {
                "path": p,
                "note": str(item.get("note") or "").strip()[:80],
                "added": str(item.get("added") or ""),
            }
        )
    return out[:MAX_PATHS]


def _write_paths(items: list[dict]) -> None:
    ensure_dir()
    payload = [
        {
            "path": str(it.get("path") or "").strip(),
            "note": str(it.get("note") or "").strip()[:80],
            "added": str(it.get("added") or ""),
        }
        for it in items
        if str(it.get("path") or "").strip()
    ][:MAX_PATHS]
    tmp = PATHS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PATHS_FILE)


def add_path(raw: str, note: str = "") -> str:
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        return "記住邊條路徑？填完整路徑，例如 D:\\Projects\\foo"
    p = Path(text)
    if not p.is_absolute():
        return "請填完整路徑，例如 D:\\Projects\\foo"
    try:
        p = p.resolve()
    except OSError:
        return "呢條路徑無效。"
    loc = str(p)
    if SECRET_RE.search(loc):
        return "呢類路徑我唔會寫入記憶。"
    if not p.exists():
        return f"搵唔到呢個路徑：{loc}"
    items = load_paths()
    key = loc.lower()
    if any(str(it.get("path") or "").lower() == key for it in items):
        return "呢條路徑我已經記低咗。"
    items.append(
        {
            "path": loc,
            "note": re.sub(r"\s+", " ", (note or "").strip())[:80],
            "added": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
    )
    _write_paths(items)
    return f"好，已加入路徑記憶：{loc}"


def remove_path(raw: str) -> str:
    q = (raw or "").strip()
    if not q:
        return "刪邊條路徑？"
    items = load_paths()
    keep = [
        it
        for it in items
        if q.lower() not in it["path"].lower() and q.lower() not in (it.get("note") or "").lower()
    ]
    removed = len(items) - len(keep)
    if not removed:
        return f"路徑記憶入面搵唔到「{q}」。"
    _write_paths(keep)
    return f"已刪 {removed} 條路徑記憶。"


def snapshot() -> dict:
    return {"facts": load_facts(), "paths": load_paths()}


def as_prompt(*, slim: bool = False) -> str:
    facts = load_facts()
    if slim:
        if not facts:
            return ""
        lines = "\n".join(f"- {f}" for f in facts[:24])
        return f"冷記憶：\n{lines}"
    paths = load_paths()
    chunks: list[str] = []
    if facts:
        lines = "\n".join(f"- {f}" for f in facts)
        chunks.append(f"冷記憶（已存 {MEMORY_FILE}）：\n{lines}")
    if paths:
        plines = "\n".join(
            f"- {p['path']}" + (f"（{p['note']}）" if p.get("note") else "")
            for p in paths
        )
        chunks.append(
            "路徑記憶（用戶指定、可讀嘅資料夾／檔；需要時用 read_file / list_dir）：\n"
            + plines
        )
    try:
        from .skill_catalog import as_prompt_extra as skill_extra

        sx = skill_extra()
        if sx:
            chunks.append(sx)
    except Exception:
        pass
    return "\n\n".join(chunks)


def system_with_memory() -> str:
    from . import config

    base = (config.SYSTEM_PROMPT or "").rstrip()
    brain = Path(str(getattr(config, "BRAIN_DIR", MEMORY_DIR / "brain")))
    extra = (
        f"\n冷記憶檔係 {MEMORY_FILE}；第二大腦 vault 係 {brain}。"
        "用戶講「記住…」會寫入 memory.md 同腦圖頁。"
        "圖譜 HUD 可以新增／刪除冷記憶同路徑記憶。"
        "提到愛好、工作、職位、公司、長期習慣、人物關係、新話題同使用偏好，"
        "回覆最末加 <|remember|>短句（不要朗讀標記）。已經記過嘅唔好重複。"
        "唔好記住密碼或金鑰。圖譜 HUD Ask 要用同 Grok Build CLI 相近嘅深度同 markdown 輸出。"
    )
    mem = as_prompt()
    if mem:
        extra += f"\n已知冷記憶：\n{mem}"
    try:
        from .brain_vault import as_prompt_extra

        bx = as_prompt_extra()
        if bx:
            extra += f"\n{bx}"
    except Exception:
        pass
    try:
        from .cosmos import as_prompt_extra as cosmos_extra

        cx = cosmos_extra()
        if cx:
            extra += f"\n{cx}"
    except Exception:
        pass
    return base + extra


def _norm_fact(fact: str) -> str:
    t = re.sub(r"^(愛好|工作|習慣)[:：]\s*", "", (fact or "").strip())
    return re.sub(r"\s+", " ", t).lower()


def remember(fact: str, *, silent: bool = False) -> str:
    fact = re.sub(r"\s+", " ", (fact or "").strip()).strip("。．.！!？?")
    if not fact:
        return "記住啲咩？講一次你要我記低嘅嘢。"
    if SECRET_RE.search(fact):
        return "呢類敏感資料我唔會寫入冷記憶。"
    if len(fact) > MAX_FACT_LEN:
        fact = fact[:MAX_FACT_LEN].rstrip()
    facts = load_facts()
    nf = _norm_fact(fact)
    for existing in facts:
        of = _norm_fact(existing)
        if nf == of:
            return "呢條我已經記低咗。"
        if len(nf) >= 6 and (nf in of or of in nf):
            return "呢條我已經記低咗。"
    facts.append(fact)
    _write_facts(facts)
    try:
        from .whatsapp import sync_phone_fact

        synced = sync_phone_fact(fact)
        if synced:
            print(f"[memory] 已同步 WhatsApp 聯絡人 {synced[0]}")
    except Exception as exc:
        print(f"[memory] WhatsApp 同步略過：{exc}")
    brain_note = ""
    try:
        from .brain_vault import sync_fact as brain_sync

        path = brain_sync(fact)
        if path:
            brain_note = "，腦圖都更新咗"
            print(f"[memory] 腦圖：{path}")
    except Exception as exc:
        print(f"[memory] 腦圖同步略過：{exc}")
    if silent:
        return fact
    return f"好，已寫入冷記憶{brain_note}：{fact}"


def forget(query: str) -> str:
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not q or q in {"全部", "所有", "everything", "all"}:
        _write_facts([])
        return "好，冷記憶已清空。"
    facts = load_facts()
    keep = [f for f in facts if f != q and q.lower() not in f.lower()]
    removed = len(facts) - len(keep)
    if not removed:
        return f"冷記憶入面搵唔到同「{q}」有關嘅嘢。"
    _write_facts(keep)
    return f"已刪 {removed} 條冷記憶。"


def recall_spoken() -> str:
    facts = load_facts()
    if not facts:
        return "而家未有冷記憶。同我講「記住」再加一句就得。"
    shown = facts[:8]
    body = "；".join(shown)
    extra = f" 仲有 {len(facts) - 8} 條喺檔度。" if len(facts) > 8 else ""
    return f"冷記憶有 {len(facts)} 條：{body}。{extra}".strip()


def absorb_tags(raw: str) -> tuple[str, list[str]]:
    """抽出 <|remember|>，寫入檔，回傳清走標記後嘅正文。"""
    saved: list[str] = []

    def _keep(m: re.Match) -> str:
        fact = (m.group(1) or "").strip()
        if fact and not SECRET_RE.search(fact):
            msg = remember(fact)
            if "已寫入" in msg:
                saved.append(fact)
        return ""

    cleaned = TAG_RE.sub(_keep, raw or "")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, saved


def _clip_fact(chunk: str) -> str:
    chunk = re.sub(r"[，。．.！!？?、]+$", "", (chunk or "").strip())
    chunk = re.split(r"[，。；;]", chunk)[0].strip()
    chunk = re.sub(r"(啊|呀|喎|咯|啦)$", "", chunk).strip()
    return chunk


def capture_profile(text: str) -> list[str]:
    """從日常對白抽出愛好／工作，靜默寫入 D:\\Jarvis\\memory.md。"""
    t = (text or "").strip()
    if not t or len(t) < 4 or QUESTION_RE.search(t):
        return []
    saved: list[str] = []

    def _store(prefix: str, chunk: str) -> None:
        chunk = _clip_fact(chunk)
        if len(chunk) < 2 or len(chunk) > 80 or SECRET_RE.search(chunk):
            return
        fact = f"{prefix}：{chunk}"
        result = remember(fact, silent=True)
        if result == fact:
            saved.append(fact)
            print(f"[memory] 主動記低 {fact}")

    m = HOBBY_RE.search(t)
    if m:
        _store("愛好", m.group(1))
    m = WORK_RE.search(t)
    if m:
        chunk = next((g for g in m.groups()[1:] if g and len(g.strip()) >= 2), "")
        if chunk:
            _store("工作", chunk)
    m = HABIT_RE.search(t)
    if m and re.search(r"(健身|跑步|訓練|投資|交易|寫code|寫程式|睇書|早睡)", m.group(1)):
        _store("習慣", m.group(1))
    try:
        from .habits import capture_life

        saved.extend(capture_life(t))
    except Exception as exc:
        print(f"[memory] habits：{exc}")
    return saved


def is_memory_command(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    return bool(
        REMEMBER_RE.match(t)
        or REMEMBER_EN_RE.match(t)
        or FORGET_RE.match(t)
        or RECALL_RE.search(t)
    )


def try_memory(text: str) -> ToolResult | None:
    t = (text or "").strip()
    if not t:
        return None

    m = REMEMBER_RE.match(t) or REMEMBER_EN_RE.match(t)
    if m:
        spoken = remember(m.group(1))
        follow = spoken.startswith("記住啲咩")
        return ToolResult(spoken, followup=follow, refresh_memory=True)

    m = FORGET_RE.match(t)
    if m:
        return ToolResult(forget(m.group(1)), refresh_memory=True)

    if RECALL_RE.search(t) and not re.search(r"(記憶體|内存|內存|ram)", t, re.I):
        return ToolResult(recall_spoken())

    return None
