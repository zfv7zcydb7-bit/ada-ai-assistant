"""Twilio 代打電話（白名單；貴價通話要語音確認）。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

from . import config

PENDING = Path(str(config.MEMORY_DIR)) / "phone_pending.json"

CALL_RE = re.compile(
    r"("
    r"(?:幫我|帮我)?(?:打|撥|拨)(?:個|个)?電話|"
    r"打電話|打电话|call\s+(?:the\s+)?|"
    r"訂(?:枱|位|桌)|订(?:枱|位|桌)|reservation"
    r")",
    re.I,
)
CONFIRM_YES = re.compile(r"^(係|是|好|要|確認|确认|yes|ok|打啦|打吧)\s*$", re.I)
CONFIRM_NO = re.compile(r"^(唔好|不要|取消|cancel|no|算吧|算啦)\s*$", re.I)


def wants_phone(text: str) -> bool:
    t = text or ""
    if PENDING.exists():
        return True
    return bool(CALL_RE.search(t)) and bool(
        re.search(r"(電話|电话|訂|订|枱|位|call|餐廳|餐厅|\d{8,})", t, re.I)
    )


def _digits(s: str) -> str:
    d = re.sub(r"\D", "", s or "")
    if d.startswith("852") and len(d) >= 11:
        return "+" + d
    if len(d) == 8:
        return "+852" + d
    if d.startswith("00"):
        return "+" + d[2:]
    if s.strip().startswith("+"):
        return "+" + d
    return ("+" + d) if d else ""


def _whitelist() -> list[str]:
    raw = list(getattr(config, "PHONE_WHITELIST", []) or [])
    # 亦讀 D:\Ada AI Assistant\phone_whitelist.md
    path = Path(str(config.MEMORY_DIR)) / "phone_whitelist.md"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith(("- ", "* ")):
                line = line[2:]
            # 名 電話 或只有電話
            m = re.search(r"(\+?\d[\d\s\-]{7,})", line)
            if m:
                raw.append(_digits(m.group(1)))
            label = re.sub(r"\d[\d\s\-+]*$", "", line).strip(" -：:")
            if label and m:
                # 存成 label|e164 方便對名
                raw.append(f"{label}|{_digits(m.group(1))}")
    out: list[str] = []
    for x in raw:
        if "|" in x:
            out.append(x)
        else:
            e = _digits(x)
            if e:
                out.append(e)
    return out


def _resolve_target(text: str) -> tuple[str, str] | None:
    """回傳 (label, e164)。"""
    t = text or ""
    # 直接號碼
    m = re.search(r"(\+?\d[\d\s\-]{7,})", t)
    if m:
        e164 = _digits(m.group(1))
        return (e164, e164)
    for item in _whitelist():
        if "|" in item:
            label, e164 = item.split("|", 1)
            if label and label in t:
                return label, e164
        else:
            if item and item[-8:] in re.sub(r"\D", "", t):
                return item, item
    # 冷記憶／WhatsApp 名
    try:
        from .whatsapp import load_contacts, _find_contact, _canonical_name

        contacts = load_contacts()
        for alias in ("餐廳", "饭店", "hotel"):
            pass
        # 抽「打去X」
        who_m = re.search(
            r"(?:打|撥|拨)(?:電話)?(?:去|俾|给|給)?\s*([^\s，,。]{1,20})",
            t,
        )
        who = (who_m.group(1) if who_m else "").strip()
        who = re.sub(r"(電話|订|訂|枱|位)$", "", who)
        if who:
            hit = _find_contact(_canonical_name(who) or who, contacts)
            if hit:
                return hit[0], _digits(hit[1])
    except Exception:
        pass
    return None


def _script(text: str, label: str) -> str:
    t = (text or "").strip()
    # 抽「話佢…／講…」
    m = re.search(r"(?:話|讲|講|說|说)(?:佢|他|她|對方)?[：:，,]?\s*(.+)$", t)
    if m:
        body = m.group(1).strip()
    else:
        body = "你好，我想訂位，稍後再確認詳情，多謝。"
    return (
        f"你好，呢度係 Jarvis 代用戶致電{label}。"
        f"{body}"
        "如果聽唔清請短訊回覆，多謝。"
    )


def _save_pending(data: dict) -> None:
    PENDING.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_pending() -> dict:
    if not PENDING.exists():
        return {}
    try:
        return json.loads(PENDING.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _clear_pending() -> None:
    try:
        PENDING.unlink(missing_ok=True)
    except OSError:
        pass


def _twilio_ready() -> bool:
    return bool(
        getattr(config, "PHONE_ENABLED", True)
        and config.TWILIO_ACCOUNT_SID
        and config.TWILIO_AUTH_TOKEN
        and config.TWILIO_FROM_NUMBER
    )


def _place_call(to_e164: str, script: str) -> str:
    if not _twilio_ready():
        return (
            "電話功能未接好。請喺 .env 設 TWILIO_ACCOUNT_SID、"
            "TWILIO_AUTH_TOKEN、TWILIO_FROM_NUMBER，同 JARVIS_PHONE_WHITELIST。"
        )
    try:
        from twilio.rest import Client  # type: ignore
    except ImportError:
        # 無 SDK 用 REST
        import base64
        import urllib.request

        twiml = f"<Response><Say language='zh-HK'>{escape(script[:500])}</Say></Response>"
        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/"
            f"{config.TWILIO_ACCOUNT_SID}/Calls.json"
        )
        data = (
            f"To={quote(to_e164)}&From={quote(config.TWILIO_FROM_NUMBER)}"
            f"&Twiml={quote(twiml)}"
        ).encode()
        req = urllib.request.Request(url, data=data, method="POST")
        token = base64.b64encode(
            f"{config.TWILIO_ACCOUNT_SID}:{config.TWILIO_AUTH_TOKEN}".encode()
        ).decode()
        req.add_header("Authorization", f"Basic {token}")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        sid = ""
        try:
            sid = json.loads(body).get("sid") or ""
        except Exception:
            pass
        return f"已代打去 {to_e164}。" + (f"通話編號 {sid[:10]}。" if sid else "")

    client = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)
    twiml = f"<Response><Say language='zh-HK'>{escape(script[:500])}</Say></Response>"
    call = client.calls.create(
        to=to_e164,
        from_=config.TWILIO_FROM_NUMBER,
        twiml=twiml,
    )
    return f"已代打去 {to_e164}。通話編號 {str(call.sid)[:10]}。"


def _ensure_whitelist_file() -> None:
    path = Path(str(config.MEMORY_DIR)) / "phone_whitelist.md"
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# 電話白名單（一行：名 電話）\n"
        "# 例如：餐廳ABC +85291234567\n"
        "# 或喺 .env：JARVIS_PHONE_WHITELIST=+8529...,+8528...\n",
        encoding="utf-8",
    )


def try_phone(text: str):
    from .tools import ToolResult

    t = (text or "").strip()
    if not t:
        return None

    pending = _load_pending()
    if pending.get("action") == "confirm":
        if CONFIRM_YES.match(t):
            _clear_pending()
            spoken = _place_call(pending["to"], pending.get("script") or "")
            try:
                from .memory import remember

                remember(
                    f"電話：已打去 {pending.get('label') or pending['to']}",
                    silent=True,
                )
            except Exception:
                pass
            return ToolResult(spoken)
        if CONFIRM_NO.match(t):
            _clear_pending()
            return ToolResult("好，取消通話。")
        return ToolResult(
            f"要唔要打去{pending.get('label') or pending.get('to')}？"
            "講「係」確認或「唔好」取消。",
            followup=True,
        )

    if not wants_phone(t):
        return None

    _ensure_whitelist_file()
    target = _resolve_target(t)
    if not target:
        return ToolResult(
            "電話要白名單號碼。喺 D 盤 Ada AI Assistant 嘅 phone_whitelist 加名同電話，"
            "或者講完整號碼。",
            followup=True,
        )

    label, e164 = target
    allowed = {_digits(x.split("|")[-1]) for x in _whitelist() if _digits(x.split("|")[-1])}
    if not allowed:
        return ToolResult(
            "未有電話白名單。喺 D:\\Ada AI Assistant\\phone_whitelist.md 加一行「名 電話」，"
            "或設 JARVIS_PHONE_WHITELIST。",
            followup=True,
        )
    if e164 not in allowed:
        try:
            from .chat_log import route_fail

            route_fail(t, "phone_not_whitelisted", detail=e164)
        except Exception:
            pass
        return ToolResult(f"{label} 唔喺電話白名單，我唔會打出去。")

    script = _script(t, label)
    _save_pending(
        {"action": "confirm", "to": e164, "label": label, "script": script}
    )
    return ToolResult(
        f"準備打去{label}，會講：{script[:60]}……講「係」就打，講「唔好」取消。",
        followup=True,
    )
