"""WhatsApp：開桌面版、聯絡人、夜間自動回覆規則。"""

from __future__ import annotations

import json
import os
import re
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import config
from .google_brief import HK
from .tools import ToolResult

CONTACTS = Path(str(getattr(config, "MEMORY_DIR", r"D:\Ada AI Assistant"))) / "whatsapp.md"
DND_FILE = Path(str(getattr(config, "MEMORY_DIR", r"D:\Ada AI Assistant"))) / "whatsapp_dnd.json"
PREFS_FILE = Path(str(getattr(config, "MEMORY_DIR", r"D:\Ada AI Assistant"))) / "whatsapp_prefs.json"
HEADER = """# WhatsApp 聯絡人
# 一行一個：名 國際電話（唔好空格）。例：阿B 85291234567

"""

WA_AUMID = "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"
WA_RE = re.compile(r"(whats\s*app|whatsapp|WA\b|雲恰|云恰|watsapp)", re.I)
OPEN_RE = re.compile(r"(打開|开启|開啟|開)\s*", re.I)
# 用戶講緊 WhatsApp 行為設定，唔係即刻搵人傾偈
META_WA_RE = re.compile(
    r"("
    r"(你|Jarvis|AI).{0,20}(傳|传|送|發|发).{0,12}(出去|出嚟|出去)|"
    r"(唔係|不是|不要|唔好).{0,12}(我|用戶).{0,8}(傳|传|送|撳|按)|"
    r"(標明|標示|让|讓|知道).{0,16}(AI|人工智能|機械|Jarvis)|"
    r"AI\s*訊[息息]|人工智能訊[息息]|"
    r"(自動|自己).{0,8}(發送|送出|傳出|传出)|"
    r"(每次|以後|以后|之後|之后).{0,20}(WhatsApp|whats\s*app).{0,30}(你|Jarvis|AI).{0,16}(傳|传|送)|"
    r"(輸入來源|優先|第一).{0,12}(WhatsApp|whats\s*app)"
    r")",
    re.I,
)
SAVE_RE = re.compile(
    r"(記住|记住|記低|记低|加).{0,10}(whats\s*app|whatsapp)\s+"
    r"(?P<name>[\u4e00-\u9fffA-Za-z]{1,20})\s+"
    r"(?P<phone>\+?\d[\d\s\-]{7,18})",
    re.I,
)
# 設定規則／自動回覆，唔好當「搵聯絡人」
RULE_RE = re.compile(
    r"("
    r"如果.*(whats\s*app|whatsapp)|"
    r"(whats\s*app|whatsapp).*(如果|自動|自动|回覆|回复|睡眠|瞓|睡覺|睡觉|勿擾|勿扰|夜間|夜间)|"
    r"(十|10|廿二|22)\s*點後|"
    r"睡眠時間|瞓覺時間|睡覺時間|"
    r"夜間.{0,12}(自動|自动|回覆|回复)|"
    r"夜间.{0,12}(自動|自动|回覆|回复)|"
    r"(設定|设置|開|开).{0,16}(規則|规则|自動回|自动回|勿擾|勿扰)|"
    r"自動.*(訊息|信息|回覆|回复)|"
    r"自动.*(訊息|信息|回覆|回复)|"
    r"auto.?reply|do\s*not\s*disturb|\bdnd\b"
    r")",
    re.I,
)
PHONE_RE = re.compile(r"\+?\d[\d\s\-]{7,18}")
KIN_NAME = (
    r"(?:我(?:嘅|的)?\s*)?(?:媽媽|妈咪|媽咪|老母|母親|母亲|爸比|爸爸|爹地|老豆|阿爹|父親|父亲)"
    r"|(?:我媽|我爸|老媽|老爸)"
)
NAME_TOKEN = (
    rf"(?:{KIN_NAME}|佢|他|她|阿\s*[A-Za-z\u4e00-\u9fff]{{1,8}}"
    r"|[\u4e00-\u9fff]{1,8}|[A-Za-z]{2,16})"
)
NAME_AFTER = re.compile(
    rf"(?:whats\s*app|whatsapp)\s*(?:俾|畀|給|给|話|同)\s*(?P<name>{NAME_TOKEN})",
    re.I,
)
# 「轉發給阿B／俾佢／給他／傳給我媽媽」等
NAME_BEFORE = re.compile(
    rf"("
    rf"(?:轉發|转发|傳|传|寄|送|發|发).{{0,8}}(?:俾|畀|給|给|to)\s*(?P<name>{NAME_TOKEN})"
    rf"|(?:俾|畀|給|给|同)\s*(?P<name2>{NAME_TOKEN}).{{0,20}}(?:whats\s*app|whatsapp)"
    rf")",
    re.I,
)
PRONOUN_RE = re.compile(r"^(佢|他|她|him|her|them)$", re.I)
PRONOUN_IN_RE = re.compile(
    r"(?<![\u4e00-\u9fff])(佢|他|她)(?![\u4e00-\u9fff])|(?<![A-Za-z])(him|her|them)(?![A-Za-z])",
    re.I,
)
COMPLEX_WA_RE = re.compile(
    r"(電郵|电邮|gmail|郵件|邮件|日結單|日结单|轉發|转发|富途|futu|附件|inbox)",
    re.I,
)
# 冷記憶／對話入面嘅「名 + 電話」（必須有「電話／手機／WhatsApp」字樣）
PHONE_FACT_RE = re.compile(
    rf"(?P<name>{KIN_NAME}|(?:細佬|家姐|哥哥|弟弟|妹妹|朋友|同事)?\s*阿?\s*[A-Za-z\u4e00-\u9fff]{{1,8}})"
    r"(?:嘅|的)?\s*(?:電話|电话|手機|手机|whats\s*app|whatsapp)\s*"
    r"(?:號碼|号码)?\s*(?:係|是|:|：)?\s*(?P<phone>\+?\d[\d\s\-]{7,18})",
    re.I,
)
PENDING_FILE = Path(str(getattr(config, "MEMORY_DIR", r"D:\Ada AI Assistant"))) / "whatsapp_pending.json"
SKIP_NAMES = {
    "whatsapp",
    "whats",
    "app",
    "聯絡人",
    "联系人",
    "電話",
    "电话",
    "號碼",
    "号码",
    "重複",
    "重复",
    "一次",
    "負圖",
    "证券",
    "證券",
    "訊息",
    "信息",
    "消息",
}
DEFAULT_DND_MSG = "而家係我睡眠時間，聽日先覆你。"
DEFAULT_PREFS = {
    "auto_send": True,
    "ai_sign": True,
    "ai_prefix": "【Ada】",
}


def load_prefs() -> dict:
    base = dict(DEFAULT_PREFS)
    if not PREFS_FILE.exists():
        return base
    try:
        data = json.loads(PREFS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            base.update(data)
    except Exception:
        pass
    return base


def save_prefs(prefs: dict) -> None:
    PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
    merged = dict(DEFAULT_PREFS)
    merged.update(prefs or {})
    tmp = PREFS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PREFS_FILE)


def _format_outgoing(text: str) -> str:
    """代發訊息加 AI 標記，等對方知唔係主人親手打。"""
    msg = (text or "").strip()
    if not msg:
        return ""
    prefs = load_prefs()
    if not prefs.get("ai_sign", True):
        return msg
    prefix = str(prefs.get("ai_prefix") or DEFAULT_PREFS["ai_prefix"]).strip()
    if not prefix:
        return msg
    if msg.startswith(prefix) or msg.startswith("【Jarvis"):
        return msg
    return f"{prefix}{msg}"


def setup_send_prefs(text: str) -> ToolResult:
    """記住：Jarvis 自己發送，並標明 AI 訊息。"""
    prefs = load_prefs()
    t = text or ""
    if re.search(r"(取消|唔使|不要|關掉|关闭).{0,12}(AI|自動|自己|標明)", t):
        prefs["auto_send"] = False
        prefs["ai_sign"] = False
        save_prefs(prefs)
        return ToolResult("好，之後 WhatsApp 只會填字，唔會自動發送，亦唔加 AI 標記。")
    prefs["auto_send"] = True
    prefs["ai_sign"] = True
    if not prefs.get("ai_prefix"):
        prefs["ai_prefix"] = DEFAULT_PREFS["ai_prefix"]
    save_prefs(prefs)
    # 同步寫入冷記憶一句，方便跨對話
    try:
        from .memory import remember

        remember("WhatsApp 訊息由 Jarvis AI 代發並標明【Jarvis AI】，唔好等用戶自己撳發送。", silent=True)
    except Exception:
        pass
    return ToolResult(
        "明白。之後我喺 WhatsApp 會自己代你發送，"
        "而且訊息前面會加「【Jarvis AI】」，等對方知係 AI 訊息，唔使你親手撳發送。"
    )


def wants_whatsapp(text: str) -> bool:
    t = text or ""
    if META_WA_RE.search(t) and WA_RE.search(t):
        return True
    if META_WA_RE.search(t) and re.search(r"(傳|传|送|發|发|訊息|信息|AI)", t):
        return True
    if WA_RE.search(t) or SAVE_RE.search(t) or RULE_RE.search(t):
        return True
    pending = _load_pending()
    if pending and pending.get("action") in {"ask_who", "await_msg"}:
        # 跟進糾正／補訊息——唔好因句長交俾 Grok
        if t.strip():
            return True
    # 短糾正：係阿B／唔係Happy
    if re.search(r"(唔係|不是|係|是|即是).{0,8}(阿\s*[Bb]|happy|我媽|媽媽)", t, re.I):
        return True
    return False


def _looks_like_message(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if len(re.sub(r"\s+", "", t)) >= 10 and re.search(
        r"(叫|問|话|話|說|说|講|讲|今晚|壽司|寿司|吃飯|食飯|電話|打俾|六點|6\s*點)",
        t,
    ):
        return True
    if re.search(r"^(叫|問|話|说|說|講).{2,}", t):
        return True
    return False


def _looks_like_name_token(text: str) -> bool:
    t = re.sub(r"[\s。．.！!？?，,、]+", "", text or "")
    if not t or len(t) > 12:
        return False
    if _looks_like_message(text):
        return False
    return True


def _ensure() -> Path:
    CONTACTS.parent.mkdir(parents=True, exist_ok=True)
    if not CONTACTS.exists():
        CONTACTS.write_text(HEADER, encoding="utf-8")
    return CONTACTS


def _norm_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if not digits:
        return None
    if digits.startswith("00") and len(digits) >= 12:
        digits = digits[2:]
    if len(digits) == 8:
        digits = "852" + digits
    if len(digits) < 10 or len(digits) > 15:
        return None
    return digits


def load_contacts() -> dict[str, str]:
    _ensure()
    out: dict[str, str] = {}
    try:
        text = CONTACTS.read_text(encoding="utf-8")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        line = line.replace("：", " ").replace(":", " ")
        parts = line.split()
        if len(parts) < 2:
            continue
        phone = _norm_phone(parts[-1])
        name = " ".join(parts[:-1]).strip()
        if name and phone:
            out[name] = phone
    return out


def _write_contacts(contacts: dict[str, str]) -> None:
    _ensure()
    body = HEADER + "".join(f"- {n} {p}\n" for n, p in contacts.items())
    tmp = CONTACTS.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(CONTACTS)


def _name_key(name: str) -> str:
    return re.sub(r"\s+", "", (name or "").strip().lower())


def _canonical_name(name: str) -> str:
    """統一親屬／常見叫法。長句唔當人名。"""
    raw = re.sub(r"\s+", "", (name or "").strip())
    raw = re.sub(r"[的嘅！!？?。．.、]+", "", raw)
    k = raw.lower()
    if not k:
        return ""
    if len(k) > 12 or re.search(r"(叫他|問我|吃不吃|壽司|打電話|今晚)", k):
        return ""
    if k in {"媽", "我媽", "媽媽", "我媽媽", "媽咪", "妈咪", "老母", "母親", "母亲", "老媽", "老妈"}:
        return "我媽"
    if any(x in raw for x in ("媽媽", "妈咪", "媽咪", "老母", "母親", "母亲")) and "爸" not in raw:
        return "我媽"
    if k in {"爸", "我爸", "爸爸", "我爸爸", "爹地", "老豆", "阿爹", "父親", "父亲", "老爸"}:
        return "我爸"
    if any(x in raw for x in ("爸爸", "爹地", "老豆", "阿爹", "父親", "父亲")):
        return "我爸"
    # 細佬／弟弟／Happy(ASR誤聽) = 阿B
    if k in {"弟弟", "細佬", "我弟弟", "我細佬", "弟", "細佬阿b", "happy", "happi", "哈皮", "哈啤"}:
        return "阿B"
    if "happy" in k:
        return "阿B"
    m = re.search(r"(阿[A-Za-z\u4e00-\u9fffＢｂ])", raw)
    if m:
        return m.group(1).replace("Ｂ", "B").replace("ｂ", "B")
    return raw


def _find_contact(name: str, contacts: dict[str, str]) -> tuple[str, str] | None:
    q = _canonical_name(name) or _name_key(name)
    qk = _name_key(q)
    if not qk or qk in {_name_key(x) for x in SKIP_NAMES}:
        return None
    for n, p in contacts.items():
        nk = _name_key(_canonical_name(n) or n)
        if qk == nk:
            return (_canonical_name(n) or n), p
    for n, p in contacts.items():
        nl = _name_key(n)
        nk = _name_key(_canonical_name(n) or n)
        if not nl:
            continue
        if qk in nl or nl in qk or qk in nk or nk in qk:
            return (_canonical_name(n) or n), p
        if qk.replace("阿", "") and (
            qk.replace("阿", "") in nl.replace("阿", "")
            or nl.replace("阿", "") in qk.replace("阿", "")
        ):
            if len(qk) >= 2 and len(nl) >= 2:
                return (_canonical_name(n) or n), p
    return None


def upsert_contact(name: str, phone: str) -> tuple[str, str] | None:
    """寫入／更新 WhatsApp 聯絡人。"""
    phone_n = _norm_phone(phone)
    short = _canonical_name(name) or re.sub(r"\s+", "", (name or "").strip())
    if not short or not phone_n or _name_key(short) in {_name_key(x) for x in SKIP_NAMES}:
        return None
    contacts = load_contacts()
    cleaned: dict[str, str] = {}
    for n, p in contacts.items():
        cn = _canonical_name(n) or n
        if _norm_phone(p) == phone_n or _name_key(cn) == _name_key(short):
            continue
        cleaned[cn if _canonical_name(n) else n] = p
    cleaned[short] = phone_n
    _write_contacts(cleaned)
    return short, phone_n


def _load_pending() -> dict:
    try:
        if not PENDING_FILE.exists():
            return {}
        data = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        ts = float(data.get("ts") or 0)
        if time.time() - ts > 300:
            _clear_pending()
            return {}
        return data
    except Exception:
        return {}


def _save_pending(action: str, **extra) -> None:
    payload = {"ts": time.time(), "action": action, **extra}
    try:
        PENDING_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        print(f"[whatsapp] pending：{exc}")


def _clear_pending() -> None:
    try:
        PENDING_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _extract_message(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return ""

    def _clean(msg: str) -> str:
        msg = (msg or "").strip(" ，,。．")
        msg = re.sub(
            r"(?:就是這樣|就係咁|就這樣|就是这样|OK|ok)[。．.!！]*\s*$",
            "",
            msg,
            flags=re.I,
        )
        msg = re.sub(r"(?:喺|在)\s*whats\s*app.*$", "", msg, flags=re.I).strip()
        return msg.strip(" ，,。．")

    patterns = [
        # 發個訊息給X，後面整段（唔好跨去下一個「給」）
        r"發(?:個)?(?:訊息|信息|消息)(?:給|给|畀|俾)[^，,]{0,12}[，,]\s*(?P<m>.+)",
        r"(?:傳|传)(?:畀|俾|給|给)[^，,]{0,12}[，,]\s*(?P<m>.+)",
        r"輸入(?:一個)?(?:訊息|信息|消息)[，,:：\s]*(?P<m>.+?)(?=[，,]|然後|然后|再|傳|传|給|给|喺|在|whats|$)",
        r"(?:跟|同)(?:佢|他|她|我媽|媽媽|媽咪|阿\s*[A-Za-z]|弟弟|細佬).{0,8}(?:說|说|講|讲)\s*[，,:：]?\s*(?P<m>.+?)(?:[。.！!？?]|ok|OK|$)",
        r"(?:訊息|信息|消息|內容)(?:是|為|係)?[：:，,\s]*(?P<m>[^，,。．]+)",
        r"[「「\"'](?P<m>[^」」\"']+)[」」\"']",
        r"(?:說|说|講|讲)\s*[：:，,]?\s*(?P<m>測試(?:\s*測試)?|test(?:\s*test)?)",
        r"(?:傳|传|送|發|发).{0,10}(?P<m>測試(?:\s*測試)?|test(?:\s*test)?)",
    ]
    for pat in patterns:
        m = re.search(pat, t, re.I | re.S)
        if not m:
            continue
        msg = _clean(m.group("m") or "")
        if len(msg) < 4 or msg in {"給他", "给他", "畀佢", "俾佢"}:
            continue
        if _canonical_name(msg) in {"我媽", "我爸", "阿B"}:
            continue
        if _name_key(msg) in {_name_key(x) for x in SKIP_NAMES}:
            continue
        return msg[:240]
    bits = []
    for m in re.finditer(
        r"((?:今晚|今日|明天|聽日).{2,40}|(?:叫|請).{0,8}(?:佢|他|她).{0,16}(?:打|致電|phone).{0,24})",
        t,
    ):
        bits.append(m.group(1).strip(" ，,"))
    if bits:
        return _clean("，".join(bits))[:240]
    return ""


def contacts_from_memory() -> dict[str, str]:
    """從冷記憶抽出電話聯絡人。"""
    out: dict[str, str] = {}
    try:
        from .memory import load_facts

        facts = load_facts()
    except Exception:
        return out
    for fact in facts:
        for m in PHONE_FACT_RE.finditer(fact):
            name = _canonical_name(m.group("name") or "") or re.sub(
                r"\s+", " ", (m.group("name") or "").strip()
            )
            phone = _norm_phone(m.group("phone") or "")
            if not name or not phone:
                continue
            if _name_key(name) in {_name_key(x) for x in SKIP_NAMES}:
                continue
            out[name] = phone
        # 後備：我媽的電話號碼97502602
        m2 = re.search(
            rf"(?P<name>{KIN_NAME}).{{0,8}}(?:電話|电话).{{0,8}}(?P<phone>\+?\d[\d\s\-]{{7,18}})",
            fact,
            re.I,
        )
        if m2:
            name = _canonical_name(m2.group("name") or "")
            phone = _norm_phone(m2.group("phone") or "")
            if name and phone:
                out[name] = phone
    return out


def sync_phone_fact(fact: str) -> tuple[str, str] | None:
    """冷記憶有「名+電話」就同步去 whatsapp.md。"""
    m = PHONE_FACT_RE.search(fact or "")
    if m:
        return upsert_contact(m.group("name") or "", m.group("phone") or "")
    m2 = re.search(
        rf"(?P<name>{KIN_NAME}).{{0,8}}(?:電話|电话).{{0,8}}(?P<phone>\+?\d[\d\s\-]{{7,18}})",
        fact or "",
        re.I,
    )
    if not m2:
        return None
    return upsert_contact(m2.group("name") or "", m2.group("phone") or "")


def _people_from_history(history: list[dict] | None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for msg in reversed(history or []):
        content = str(msg.get("content") or "")
        if not content or msg.get("role") == "system":
            continue
        for m in PHONE_FACT_RE.finditer(content):
            name = _canonical_name(m.group("name") or "") or re.sub(
                r"\s+", "", (m.group("name") or "").strip()
            )
            phone = _norm_phone(m.group("phone") or "")
            if not name or not phone:
                continue
            key = f"{_name_key(name)}|{phone}"
            if key in seen:
                continue
            seen.add(key)
            found.append((name, phone))
        if len(found) >= 5:
            break
    return found


def _is_pronoun(name: str) -> bool:
    return bool(PRONOUN_RE.match((name or "").strip()))


def _fuzzy_who(raw: str, contacts: dict[str, str]) -> str | None:
    """ASR 聽錯時（Happy／アピア→阿B）模糊對聯絡人。"""
    t = re.sub(r"[\s。．.！!？?，,、]+", "", raw or "")
    if not t:
        return None
    aliases = {
        "アピア": "阿B",
        "アビ": "阿B",
        "アビア": "阿B",
        "アビー": "阿B",
        "阿比": "阿B",
        "阿皮": "阿B",
        "阿啤": "阿B",
        "啊b": "阿B",
        "rb": "阿B",
        "rbi": "阿B",
        "abi": "阿B",
        "ahb": "阿B",
        "abby": "阿B",
        "happy": "阿B",
        "happi": "阿B",
        "哈皮": "阿B",
        "哈啤": "阿B",
        "happy呀": "阿B",
    }
    low = t.lower()
    if t in aliases:
        return aliases[t]
    if low in aliases:
        return aliases[low]
    if "happy" in low and _find_contact("阿B", contacts):
        return "阿B"
    if re.search(r"[アァアピビ]", t) and _find_contact("阿B", contacts):
        return "阿B"
    if t.upper() in {"B", "Ｂ"} and _find_contact("阿B", contacts):
        return "阿B"
    # 「係阿B／唔係Happy」
    m = re.search(r"(?:係|是|即是|就係)\s*(阿\s*[BbＢｂ])", raw or "", re.I)
    if m:
        return _canonical_name(m.group(1))
    if re.search(r"阿\s*[BbＢｂ]", raw or "") and _find_contact("阿B", contacts):
        return "阿B"
    return None


def _extract_who(text: str) -> str:
    t = text or ""
    # 1) 明確「即是／就是阿B」
    m = re.search(
        r"(?:即是|就是|又名|也就是|即係|就係)\s*(?P<name>阿\s*[A-Za-z\u4e00-\u9fffＢｂ]|我媽|媽媽|我爸|爸爸|細佬|弟弟)",
        t,
        re.I,
    )
    if m:
        return _canonical_name(m.group("name"))
    # 2) 阿X 優先於「給他」
    am = re.search(r"(阿\s*[A-Za-z\u4e00-\u9fffＢｂ])", t)
    if am:
        return _canonical_name(am.group(1))
    # 3) 弟弟／細佬 → 阿B
    if re.search(r"(我)?(弟弟|細佬)", t):
        return "阿B"
    km = re.search(rf"({KIN_NAME})", t, re.I)
    if km:
        return _canonical_name(km.group(1)) or km.group(1)
    nm = NAME_AFTER.search(t)
    if nm:
        who = (nm.group("name") or "").strip()
        if who and not _is_pronoun(who) and _name_key(who) not in {_name_key(x) for x in SKIP_NAMES}:
            return _canonical_name(who) or who
    bm = NAME_BEFORE.search(t)
    if bm:
        who = (bm.group("name") or bm.group("name2") or "").strip()
        if who and not _is_pronoun(who) and _name_key(who) not in {_name_key(x) for x in SKIP_NAMES}:
            return _canonical_name(who) or who
    if PRONOUN_IN_RE.search(t):
        return "他"
    return ""


def resolve_contact(
    text: str,
    *,
    history: list[dict] | None = None,
) -> tuple[str, str] | None:
    """WhatsApp 檔 + 冷記憶 + 近期對話。"""
    contacts = {**contacts_from_memory(), **load_contacts()}
    who = _extract_who(text)
    if who and not _is_pronoun(who):
        hit = _find_contact(who, contacts)
        if hit:
            upsert_contact(hit[0], hit[1])
            return hit
    need_pronoun = _is_pronoun(who) or bool(PRONOUN_IN_RE.search(text or ""))
    if need_pronoun or (not who and COMPLEX_WA_RE.search(text or "")):
        recent = _people_from_history(history)
        if recent:
            name, phone = recent[0]
            upsert_contact(name, phone)
            return name, phone
        mem = contacts_from_memory()
        phones = list({_norm_phone(p) for p in mem.values() if _norm_phone(p)})
        if len(phones) == 1:
            phone = phones[0]
            name = next(n for n, p in mem.items() if _norm_phone(p) == phone)
            short = next((n for n in mem if re.fullmatch(r"阿[A-Za-z\u4e00-\u9fff]", n)), name)
            upsert_contact(short, phone)
            return short, phone
    return None


def load_dnd() -> dict:
    if not DND_FILE.exists():
        return {"enabled": False, "after_hour": 22, "before_hour": 8, "message": DEFAULT_DND_MSG}
    try:
        data = json.loads(DND_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"enabled": False, "after_hour": 22, "before_hour": 8, "message": DEFAULT_DND_MSG}


def save_dnd(data: dict) -> None:
    DND_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DND_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(DND_FILE)


def dnd_active_now(now: datetime | None = None) -> bool:
    cfg = load_dnd()
    if not cfg.get("enabled"):
        return False
    now = now or datetime.now(HK)
    after = int(cfg.get("after_hour", 22))
    before = int(cfg.get("before_hour", 8))
    h = now.hour
    if after == before:
        return True
    if after > before:
        return h >= after or h < before
    return after <= h < before


def _parse_hour(text: str) -> int:
    # 「十點後／10點後」預設當夜晚 22:00
    m = re.search(r"(十|十一|十二|廿二|\d{1,2})\s*點", text)
    if not m:
        return 22
    token = m.group(1)
    named = {"十": 10, "十一": 11, "十二": 12, "廿二": 22}
    h = named.get(token, int(token) if token.isdigit() else 22)
    if h <= 12 and (
        re.search(r"(晚上|晚黑|夜晚|之後|以后|后)", text) or h in {10, 11}
    ):
        if h < 12:
            h += 12
    if h >= 24:
        h = 22
    return h


def _parse_dnd_message(text: str) -> str:
    # 常見口語：睡眠時間 + 聽日／明天
    if re.search(r"睡眠時間", text) and re.search(r"(明天|聽日)", text):
        return "而家係我睡眠時間，聽日先覆你。"
    m = re.search(
        r"(?:自動|自动|回覆|回复|發出|发出).{0,80}(?:說|说|講|讲)\s*[，,:：]?\s*(.+)$",
        text,
        re.S,
    )
    if m:
        msg = m.group(1).strip()
    else:
        parts = list(re.finditer(r"(?:說|说|講|讲)\s*[，,:：]?\s*", text))
        if not parts:
            return DEFAULT_DND_MSG
        msg = text[parts[-1].end() :].strip()
    msg = re.sub(r"\s+", " ", msg)
    msg = re.sub(r"[。.!！]+$", "。", msg)
    if len(msg) < 4:
        return DEFAULT_DND_MSG
    if len(msg) > 120:
        msg = msg[:120].rstrip() + "。"
    return msg


def setup_dnd(text: str) -> ToolResult:
    hour = _parse_hour(text)
    message = _parse_dnd_message(text)
    if re.search(r"(取消|關掉|关闭|唔使|不要).*(自動|回覆|勿擾|睡眠)", text):
        cfg = load_dnd()
        cfg["enabled"] = False
        save_dnd(cfg)
        return ToolResult("好，已取消 WhatsApp 夜間自動回覆。")
    cfg = {
        "enabled": True,
        "after_hour": hour,
        "before_hour": 8,
        "message": message,
    }
    save_dnd(cfg)
    contacts = load_contacts()
    extra = ""
    if not contacts:
        extra = "記住聯絡人電話之後，先可以自動開對話填好回覆；未記住嘅人我淨係會語音提醒你。"
    else:
        extra = f"已有 {len(contacts)} 個記住嘅聯絡人，對到名就會自動開對話填好回覆。"
    return ToolResult(
        f"好，已設定：每日 {hour} 點後到朝早 8 點，有人 WhatsApp 你，"
        f"我會用呢句回覆：「{message}」。{extra}"
    )


def try_dnd_autoreply(who: str) -> str | None:
    """夜間有通知時：對到聯絡人就開對話填好回覆字。回傳要朗讀嘅一句。"""
    if not dnd_active_now():
        return None
    cfg = load_dnd()
    message = str(cfg.get("message") or DEFAULT_DND_MSG)
    hit = _find_contact(who, load_contacts())
    if not hit:
        return (
            f"而家係睡眠時間。{who}有 WhatsApp，"
            f"但未記住電話，我開唔到自動回覆。你可以之後講「記住 WhatsApp {who}」再加號碼。"
        )
    name, phone = hit
    open_chat(phone, message)
    return f"而家係睡眠時間。已幫你開同{name}嘅 WhatsApp，回覆已填好：「{message}」請你撳發送。"


def _desktop_exe() -> Path | None:
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for p in (
        local / "WhatsApp" / "WhatsApp.exe",
        local / "Programs" / "WhatsApp" / "WhatsApp.exe",
    ):
        if p.exists():
            return p
    return None


def _open_store_app() -> bool:
    import subprocess

    try:
        subprocess.Popen(
            ["explorer.exe", f"shell:AppsFolder\\{WA_AUMID}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception as exc:
        print(f"[whatsapp] {exc}")
        return False


def _open_uri(uri: str) -> bool:
    try:
        os.startfile(uri)  # noqa: S606
        return True
    except Exception:
        try:
            return bool(webbrowser.open(uri, new=2))
        except Exception:
            return False


def open_app() -> ToolResult:
    exe = _desktop_exe()
    if exe:
        try:
            os.startfile(str(exe))  # noqa: S606
            return ToolResult("已經打開 WhatsApp 桌面版。")
        except Exception as exc:
            print(f"[whatsapp] {exc}")
    if _open_store_app():
        return ToolResult("已經打開 WhatsApp 桌面版。")
    if _open_uri("whatsapp://") or webbrowser.open("https://web.whatsapp.com", new=2):
        return ToolResult("已經打開 WhatsApp。")
    return ToolResult("打唔開 WhatsApp，請檢查有冇裝。")


def _focus_whatsapp_window() -> bool:
    """把 WhatsApp 視窗置前。"""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def _enum(hwnd, _lp):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value or ""
            if "whatsapp" in title.lower():
                found.append(hwnd)
            return True

        user32.EnumWindows(_enum, 0)
        if not found:
            return False
        hwnd = found[0]
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception as exc:
        print(f"[whatsapp] focus：{exc}")
        return False


def _press_enter() -> None:
    """用 SendInput 撳 Enter（比 keybd_event 穩）。"""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        INPUT_KEYBOARD = 1
        KEYEVENTF_KEYUP = 0x0002
        VK_RETURN = 0x0D

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
            ]

        class INPUT(ctypes.Structure):
            class _I(ctypes.Union):
                _fields_ = [("ki", KEYBDINPUT)]

            _anonymous_ = ("i",)
            _fields_ = [("type", wintypes.DWORD), ("i", _I)]

        def _tap(vk: int) -> None:
            down = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, 0, 0, 0, None))
            up = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, None))
            user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
            time.sleep(0.04)
            user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))

        _tap(VK_RETURN)
    except Exception as exc:
        print(f"[whatsapp] enter：{exc}")
        try:
            import ctypes

            VK_RETURN = 0x0D
            KEYEVENTF_KEYUP = 0x0002
            ctypes.windll.user32.keybd_event(VK_RETURN, 0, 0, 0)
            time.sleep(0.05)
            ctypes.windll.user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
        except Exception:
            pass


def _try_auto_send() -> bool:
    """聚焦 WhatsApp 後連撳 Enter 試發送。"""
    prefs = load_prefs()
    if not prefs.get("auto_send", True):
        return False
    for delay in (2.0, 1.2, 1.0):
        time.sleep(delay)
        if not _focus_whatsapp_window():
            continue
        time.sleep(0.3)
        _press_enter()  # 可能確認「用 App 打開」
        time.sleep(0.5)
        _press_enter()  # 發送
        time.sleep(0.35)
        _press_enter()
        return True
    return False


def open_chat(phone: str, text: str = "", *, try_send: bool = True) -> ToolResult:
    phone = _norm_phone(phone) or phone
    outgoing = _format_outgoing(text) if text else ""
    msg = quote(outgoing)
    proto = f"whatsapp://send?phone={phone}" + (f"&text={msg}" if msg else "")
    web = f"https://web.whatsapp.com/send/?phone={phone}&type=phone_number&app_absent=0"
    if msg:
        web += f"&text={msg}"
    opened = _open_uri(proto)
    if not opened:
        opened = bool(webbrowser.open(web, new=2))
        if opened:
            base = "已經用 WhatsApp 網頁打開對話。第一次要登入。"
        else:
            return ToolResult("打唔開 WhatsApp 對話。")
    else:
        base = "已經打開 WhatsApp 對話。"

    if outgoing and try_send and load_prefs().get("auto_send", True):
        sent = _try_auto_send()
        if sent:
            return ToolResult(f"{base}我已代你送出：「{outgoing}」。")
        return ToolResult(f"{base}訊息「{outgoing}」已填好；自動發送失敗，請你撳一下發送。")
    if outgoing:
        return ToolResult(f"{base}訊息「{outgoing}」已填好，請你撳發送。")
    return ToolResult(base)


def _deliver(phone: str, label: str, msg: str) -> ToolResult:
    _clear_pending()
    result = open_chat(phone, msg, try_send=bool(msg))
    if msg:
        return ToolResult(f"已代你 WhatsApp {label}。{result.spoken}")
    return ToolResult(f"已經打開同{label}嘅 WhatsApp。")


def try_whatsapp(text: str, *, history: list[dict] | None = None) -> ToolResult | None:
    t = text or ""
    if not wants_whatsapp(t):
        return None

    # 行為設定：Jarvis 代發 + AI 標記（唔好誤當成搵聯絡人）
    if META_WA_RE.search(t):
        looks_like_send = bool(
            _extract_who(t)
            and (
                _extract_message(t)
                or re.search(r"(今晚|不回來|唔返|吃飯|食飯|測試)", t)
            )
        )
        if not looks_like_send:
            return setup_send_prefs(t)

    # 跟進：上一句問「搵邊個」或等緊訊息
    pending = _load_pending()
    if pending.get("action") in {"ask_who", "await_msg"} and not (
        WA_RE.search(t) and _extract_who(t) and _extract_message(t)
    ):
        contacts = {**contacts_from_memory(), **load_contacts()}
        hint = str(pending.get("hint") or "")
        prior_msg = str(pending.get("msg") or "")
        new_msg = _extract_message(t) if _extract_message(t) else ""
        if not new_msg and _looks_like_message(t):
            new_msg = t.strip()

        # 糾正人名：係阿B／唔係Happy
        who = _extract_who(t) or _fuzzy_who(t, contacts) or ""
        if _looks_like_name_token(t):
            who = who or _canonical_name(t) or _fuzzy_who(t, contacts) or ""

        if hint and (not who or _is_pronoun(who) or not _find_contact(who, contacts)):
            if not who or _is_pronoun(who) or _looks_like_message(t):
                who = hint

        hit = _find_contact(who, contacts) if who and not _is_pronoun(who) else None
        if not hit:
            fuzzy = _fuzzy_who(t, contacts) or (_fuzzy_who(who, contacts) if who else None)
            if fuzzy:
                hit = _find_contact(fuzzy, contacts)
        if not hit and hint:
            hit = _find_contact(hint, contacts)
        # 唯一聯絡人後備
        if not hit and len(contacts) == 1:
            n, p = next(iter(contacts.items()))
            hit = (_canonical_name(n) or n, p)

        msg = new_msg or prior_msg
        if hit and msg:
            return _deliver(hit[1], hit[0], msg)
        if hit and not msg:
            _save_pending("await_msg", hint=hit[0], msg="")
            return ToolResult(f"好，WhatsApp {hit[0]}。請講要傳咩內容。", followup=True)
        if msg and not hit:
            _save_pending("ask_who", msg=msg, hint=hint or "")
            names = "、".join(list(dict.fromkeys(_canonical_name(n) or n for n in contacts))[:6])
            return ToolResult(
                f"訊息已記低。WhatsApp 要搵邊個？我有 {names}。" if names else "訊息已記低。講個聯絡人名同電話。",
                followup=True,
            )
        return ToolResult(
            "未對到聯絡人。請講「阿B」或「我媽」。",
            followup=True,
        )

    # 規則／自動回覆：優先處理，唔好落到「未有聯絡人」
    if RULE_RE.search(t) and not SAVE_RE.search(t):
        if re.search(r"(查|睇|看|而家|現在).{0,8}(規則|规则|自動回|夜间|夜間)", t):
            cfg = load_dnd()
            if not cfg.get("enabled"):
                return ToolResult("未開 WhatsApp 夜間自動回覆。同我講幾點後要自動回、同回覆內容。")
            return ToolResult(
                f"而家開緊：每日 {cfg.get('after_hour')} 點後到朝早 {cfg.get('before_hour')} 點，"
                f"回覆「{cfg.get('message')}」。"
            )
        return setup_dnd(t)

    m = SAVE_RE.search(t)
    if m:
        name = (m.group("name") or "").strip()
        phone = _norm_phone(m.group("phone") or "")
        if not name or not phone:
            return ToolResult("記住 WhatsApp 聯絡人要有名同電話。", followup=True)
        hit = upsert_contact(name, phone)
        label = hit[0] if hit else name
        _clear_pending()
        return ToolResult(f"好，已記 WhatsApp 聯絡人 {label}。")

    if re.search(r"(連結|鏈接|连接|登入|登录)", t) and WA_RE.search(t):
        r = open_app()
        return ToolResult(r.spoken + "聯絡人用「記住 WhatsApp 名，再加電話」。")

    if re.search(r"(規則|规则|勿擾|勿扰|睡眠.*(設定|设置)|夜間)", t) and WA_RE.search(t):
        cfg = load_dnd()
        if not cfg.get("enabled"):
            return ToolResult("未開 WhatsApp 夜間自動回覆。同我講幾點後要自動回、同回覆內容。")
        return ToolResult(
            f"而家開緊：每日 {cfg.get('after_hour')} 點後到朝早 {cfg.get('before_hour')} 點，"
            f"回覆「{cfg.get('message')}」。"
        )

    # 記住電話（唔一定要講 WhatsApp）：我媽的電話…
    if re.search(r"(記住|记低|記低).{0,8}(電話|电话|手機)", t) or (
        re.search(rf"({KIN_NAME}).{{0,6}}(電話|电话)", t) and PHONE_RE.search(t)
    ):
        synced = sync_phone_fact(t)
        if synced:
            return ToolResult(f"好，已記{synced[0]} WhatsApp／電話 {synced[1][-8:]}。")

    contacts = {**contacts_from_memory(), **load_contacts()}
    who = _extract_who(t)
    # Happy／アピア 等 ASR 誤聽
    if who:
        mapped = _canonical_name(who) or _fuzzy_who(who, contacts)
        if mapped:
            who = mapped
    hit = resolve_contact(t, history=history)
    if not hit and who and not _is_pronoun(who):
        hit = _find_contact(who, contacts)
    if not hit:
        fuzzy = _fuzzy_who(t, contacts) or (_fuzzy_who(who, contacts) if who else None)
        if fuzzy:
            hit = _find_contact(fuzzy, contacts)
            who = fuzzy

    direct = None
    if not hit:
        pm = PHONE_RE.search(t)
        if pm:
            direct = _norm_phone(pm.group(0))

    msg = _extract_message(t)

    # 複雜任務（轉發電郵等）：聯絡人就緒就交返大腦
    if COMPLEX_WA_RE.search(t) and WA_RE.search(t) and not msg:
        if hit:
            upsert_contact(hit[0], hit[1])
            return None
        if direct:
            return None
        if who and not _is_pronoun(who):
            return ToolResult(
                f"未有 WhatsApp 聯絡人叫{who}。你可以講「記住 WhatsApp {who}」再加電話。",
                followup=True,
            )
        return ToolResult(
            "轉發去 WhatsApp 要知係邊個。講個名，或者「記住 WhatsApp 阿B」再加電話。",
            followup=True,
        )

    want_send = bool(
        msg
        or re.search(r"(傳|传|送|發|发|輸入|输入|訊息|信息|話畀|话畀)", t)
    )

    if not who and not direct and not hit:
        if OPEN_RE.search(t) or re.fullmatch(
            r"[\s,，]*(whats\s*app|whatsapp)[\s,，.。!！?？]*", t, re.I
        ):
            return open_app()
        if WA_RE.search(t) and not want_send and not re.search(
            r"(俾|畀|給|给|話|传|傳|訊息|信息|轉發|转发|媽媽|我媽)", t
        ):
            return open_app()

    if not hit and not direct:
        # 最後再試模糊名，避免「未有聯絡人叫Happy」
        fuzzy = _fuzzy_who(who or t, contacts)
        if fuzzy:
            hit = _find_contact(fuzzy, contacts)
            who = fuzzy
        if hit:
            pass
        elif who and not _is_pronoun(who) and _looks_like_name_token(who):
            try:
                from .chat_log import route_fail

                route_fail(t, "whatsapp_unknown_contact", detail=who)
            except Exception:
                pass
            return ToolResult(
                f"未有 WhatsApp 聯絡人叫{who}。講一次名同電話我記低。",
                followup=True,
            )
        elif contacts:
            names = "、".join(list(dict.fromkeys(
                _canonical_name(n) or n for n in contacts
            ))[:6])
            hint = ""
            if who and not _is_pronoun(who) and _looks_like_name_token(who):
                hint = _canonical_name(who) or who
            elif re.search(r"阿\s*[BbＢｂ]|弟弟|細佬|happy", t, re.I):
                hint = "阿B"
            _save_pending("ask_who", msg=msg, hint=hint, prior=t[:200])
            try:
                from .chat_log import route_fail

                route_fail(t, "whatsapp_ask_who", detail=f"hint={hint}")
            except Exception:
                pass
            return ToolResult(f"WhatsApp 要搵邊個？我有 {names}。", followup=True)
        else:
            try:
                from .chat_log import route_fail

                route_fail(t, "whatsapp_no_contacts")
            except Exception:
                pass
            return ToolResult(
                "要開對話先記住聯絡人。例如：記住 WhatsApp 我媽 97502602。",
                followup=True,
            )

    phone = hit[1] if hit else (direct or "")
    label = hit[0] if hit else "呢個號碼"
    if hit:
        upsert_contact(hit[0], hit[1])
    return _deliver(phone, label, msg)
