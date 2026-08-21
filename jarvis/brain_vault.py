"""第二大腦 vault：D:\\Jarvis\\brain（給 Logseq／Obsidian Graph 用）。"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from . import config

BRAIN_DIR = Path(str(getattr(config, "BRAIN_DIR", Path(r"D:\Ada AI Assistant") / "brain")))

INDEX = """# Ada 第二大腦

用本機 HUD `http://127.0.0.1:4719` 睇神經網絡／知識圖譜，或用 Logseq／Obsidian 開呢個資料夾。

- 人物：`people/`
- 專案：`projects/`
- 偏好：`prefs/`
- 硬體超節點：`hardware/`
- 宇宙話題：`topics/`（每個新話題會分類並長大）

語音「記住…」會同步寫入呢度同 `../memory.md`。

"""

PERSON_RE = re.compile(
    r"(?P<name>阿\s*[A-Za-z\u4e00-\u9fff]|我媽|我爸|媽媽|爸爸|細佬|弟弟|家姐)"
    r".{0,20}(?:電話|电话|係|是|:|：)?\s*(?P<phone>\d[\d\s\-]{6,})?",
    re.I,
)

PERSON_CANON = {
    "細佬": "阿B",
    "弟弟": "阿B",
    "happy": "阿B",
    "happi": "阿B",
    "哈皮": "阿B",
    "哈啤": "阿B",
    "媽媽": "我媽",
    "媽咪": "我媽",
    "老妈": "我媽",
    "老媽": "我媽",
}


def canon_person(name: str) -> str:
    """細佬／弟弟／Happy 一律當成阿B；媽媽當成我媽。"""
    raw = re.sub(r"\s+", "", (name or "").strip())
    if not raw:
        return raw
    if raw in PERSON_CANON:
        return PERSON_CANON[raw]
    low = raw.lower()
    if low in PERSON_CANON:
        return PERSON_CANON[low]
    if re.fullmatch(r"阿\s*[BbＢｂ]", raw):
        return "阿B"
    return raw


def ensure_brain() -> Path:
    BRAIN_DIR.mkdir(parents=True, exist_ok=True)
    for sub in ("people", "projects", "prefs", "hardware", "topics"):
        (BRAIN_DIR / sub).mkdir(exist_ok=True)
    idx = BRAIN_DIR / "index.md"
    if not idx.exists():
        idx.write_text(INDEX, encoding="utf-8")
    readme = BRAIN_DIR / "README.md"
    if not readme.exists():
        readme.write_text(
            "# 點樣睇腦圖\n\n"
            "1. 安裝 [Logseq](https://github.com/logseq/logseq) 或 [Obsidian](https://obsidian.md)\n"
            f"2. 打開資料夾：`{BRAIN_DIR}`\n"
            "3. 開 Graph／知識圖譜視圖\n"
            "4. 節點之間用 `[[wikilink]]` 相連\n",
            encoding="utf-8",
        )
    _merge_alias_people()
    # 種子頁（細佬＝阿B，唔再開第二個人）
    seeds = {
        "people/阿B.md": "# 阿B\n\n- 關係：弟弟（細佬，同一人）\n- 別名：細佬、Happy（ASR 誤聽）\n",
        "people/我媽.md": "# 我媽\n\n- 關係：母親\n",
        "prefs/語音.md": "# 語音偏好\n\n- 短答\n- 香港粵語\n",
        "projects/Ada.md": "# Ada\n\n- 本機個人 AI（A.D.A.）\n- 底層：[[Grok CLI]]\n- 記憶：[[index]]\n",
        "projects/Grok CLI.md": "# Grok CLI\n\n- Ada 底層大腦\n- 可換腦：OpenRouter / Ollama\n",
        "hardware/CPU.md": "# CPU\n\n- 硬體超節點\n- 連：[[Ada]]\n",
        "hardware/GPU.md": "# GPU\n\n- 硬體超節點（Whisper / 推論）\n",
        "hardware/RAM.md": "# RAM\n\n- 硬體超節點\n",
    }
    for rel, body in seeds.items():
        p = BRAIN_DIR / rel
        if not p.exists():
            p.write_text(body, encoding="utf-8")
    return BRAIN_DIR


def _merge_alias_people() -> None:
    """細佬.md 併入阿B.md，避免圖譜當兩個人。"""
    people = BRAIN_DIR / "people"
    if not people.exists():
        return
    aliases = {"細佬.md": "阿B.md", "弟弟.md": "阿B.md"}
    for src_name, dst_name in aliases.items():
        src = people / src_name
        if not src.exists():
            continue
        dst = people / dst_name
        try:
            if dst.exists():
                old = dst.read_text(encoding="utf-8")
                if "細佬＝阿B" not in old and "同一人" not in old:
                    dst.write_text(
                        old.rstrip() + "\n- 別名：細佬（同一人）\n",
                        encoding="utf-8",
                    )
            else:
                body = src.read_text(encoding="utf-8")
                dst.write_text(
                    re.sub(r"^#\s*.+$", "# 阿B", body, count=1, flags=re.M),
                    encoding="utf-8",
                )
            src.unlink()
        except OSError:
            pass


def _safe_name(name: str) -> str:
    t = re.sub(r"[\\/:*?\"<>|]", "", (name or "").strip())
    t = re.sub(r"\s+", "", t)
    return t[:40] or "未命名"


def upsert_person(name: str, *, note: str = "", phone: str = "") -> Path:
    ensure_brain()
    key = _safe_name(canon_person(name))
    path = BRAIN_DIR / "people" / f"{key}.md"
    lines = [f"# {key}", ""]
    if phone:
        lines.append(f"- 電話：{phone}")
    if note:
        lines.append(f"- {note}")
    lines.append(f"- 更新：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("")
    # 保留舊內容尾
    if path.exists():
        old = path.read_text(encoding="utf-8")
        extra = [
            ln
            for ln in old.splitlines()
            if ln.startswith("- ") and "更新：" not in ln and ln not in lines
        ]
        for ln in extra[:12]:
            if ln not in lines:
                lines.append(ln)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def upsert_pref(fact: str) -> Path:
    ensure_brain()
    path = BRAIN_DIR / "prefs" / "自動記下.md"
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"- {stamp} {fact.strip()}\n"
    if path.exists():
        prev = path.read_text(encoding="utf-8")
        if fact.strip() in prev:
            return path
        path.write_text(prev.rstrip() + "\n" + line, encoding="utf-8")
    else:
        path.write_text(f"# 自動記下\n\n{line}", encoding="utf-8")
    return path


def sync_fact(fact: str) -> str | None:
    """由冷記憶事實同步到 brain 頁。回傳寫入路徑描述。"""
    ensure_brain()
    fact = (fact or "").strip()
    if not fact:
        return None
    m = PERSON_RE.search(fact)
    if m:
        name = re.sub(r"\s+", "", m.group("name") or "")
        if name in {"媽媽"}:
            name = "我媽"
        if name in {"爸爸"}:
            name = "我爸"
        name = canon_person(name)
        phone = re.sub(r"\D", "", m.group("phone") or "")
        p = upsert_person(name, note=fact, phone=phone)
        return str(p)
    if re.search(r"(鍾意|喜歡|愛好|工作|習慣|偏好)", fact):
        p = upsert_pref(fact)
        return str(p)
    p = upsert_pref(fact)
    return str(p)


def as_prompt_extra() -> str:
    ensure_brain()
    people = list((BRAIN_DIR / "people").glob("*.md"))[:8]
    if not people:
        return ""
    names = "、".join(canon_person(p.stem) for p in people)
    uniq = []
    for n in names.split("、"):
        if n and n not in uniq:
            uniq.append(n)
    return f"腦圖人物節點：{'、'.join(uniq)}（細佬＝阿B 同一人；詳見 {BRAIN_DIR}）。"
