"""客戶／發票：本機 CRM + 範本；Gmail 只建 draft。"""

from __future__ import annotations

import json
import re
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path

from . import config

CRM_DIR = Path(str(config.MEMORY_DIR)) / "crm"
CRM_FILE = CRM_DIR / "crm.md"
INVOICE_DIR = CRM_DIR / "invoices"

CRM_RE = re.compile(
    r"("
    r"新客戶|新客户|加客戶|加客户|記客戶|记客户|"
    r"開發票|开发票|整發票|整发票|invoice|"
    r"客戶表|客户表|\bcrm\b"
    r")",
    re.I,
)


def wants_crm(text: str) -> bool:
    return bool(CRM_RE.search(text or ""))


def ensure_crm() -> None:
    CRM_DIR.mkdir(parents=True, exist_ok=True)
    INVOICE_DIR.mkdir(parents=True, exist_ok=True)
    if not CRM_FILE.exists():
        CRM_FILE.write_text(
            "# Jarvis CRM\n\n"
            "| 客戶 | 電郵 | 備註 | 更新 |\n"
            "|------|------|------|------|\n",
            encoding="utf-8",
        )
    tpl = CRM_DIR / "invoice_template.md"
    if not tpl.exists():
        tpl.write_text(
            "# 發票 {{invoice_id}}\n\n"
            "- 客戶：{{client}}\n"
            "- 電郵：{{email}}\n"
            "- 金額：{{amount}} {{currency}}\n"
            "- 日期：{{date}}\n"
            "- 說明：{{note}}\n\n"
            "多謝惠顧。\n",
            encoding="utf-8",
        )


def _parse_client(text: str) -> dict:
    t = text or ""
    email_m = re.search(r"([\w.+-]+@[\w.-]+\.\w+)", t)
    amount_m = re.search(
        r"(?:金額|金额|HKD|USD|\$|港幣|港币)?\s*"
        r"([0-9]+(?:\.[0-9]+)?)\s*(?:蚊|元|HKD|USD|港幣|港币)?",
        t,
        re.I,
    )
    name_m = re.search(
        r"(?:客戶|客户|公司|給|给|俾)\s*([A-Za-z0-9\u4e00-\u9fff]{1,40})",
        t,
    )
    note_m = re.search(r"(?:項目|项目|說明|说明|為|为)\s*(.+)$", t)
    currency = "HKD"
    if re.search(r"USD|美元", t, re.I):
        currency = "USD"
    return {
        "client": (name_m.group(1) if name_m else "客戶").strip(),
        "email": (email_m.group(1) if email_m else "").strip(),
        "amount": (amount_m.group(1) if amount_m else "").strip(),
        "currency": currency,
        "note": (note_m.group(1).strip() if note_m else "服務費")[:80],
    }


def upsert_client(client: str, email: str = "", note: str = "") -> str:
    ensure_crm()
    stamp = datetime.now().strftime("%Y-%m-%d")
    line = f"| {client} | {email or '-'} | {note or '-'} | {stamp} |\n"
    body = CRM_FILE.read_text(encoding="utf-8")
    if f"| {client} |" in body:
        return f"客戶 {client} 已喺表度。"
    CRM_FILE.write_text(body.rstrip() + "\n" + line, encoding="utf-8")
    try:
        from .brain_vault import upsert_person

        upsert_person(client, note=f"客戶；{email}; {note}")
    except Exception:
        pass
    return f"已加入客戶 {client}。"


def make_invoice(info: dict) -> Path:
    ensure_crm()
    inv_id = datetime.now().strftime("INV-%Y%m%d-%H%M")
    tpl = (CRM_DIR / "invoice_template.md").read_text(encoding="utf-8")
    body = (
        tpl.replace("{{invoice_id}}", inv_id)
        .replace("{{client}}", info.get("client") or "")
        .replace("{{email}}", info.get("email") or "")
        .replace("{{amount}}", info.get("amount") or "0")
        .replace("{{currency}}", info.get("currency") or "HKD")
        .replace("{{date}}", datetime.now().strftime("%Y-%m-%d"))
        .replace("{{note}}", info.get("note") or "")
    )
    path = INVOICE_DIR / f"{inv_id}.md"
    path.write_text(body, encoding="utf-8")
    meta = {
        "id": inv_id,
        "path": str(path),
        **info,
    }
    (INVOICE_DIR / f"{inv_id}.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def _gmail_draft(to: str, subject: str, body: str) -> str:
    """建立 Gmail draft；要 compose scope。失敗就開 mailto。"""
    try:
        from .google_brief import AuthNeeded, _client_config
        from .heartbeat import STATE_DIR
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        import base64

        scopes = [
            "https://www.googleapis.com/auth/gmail.compose",
        ]
        token_file = STATE_DIR / "google_oauth_token_compose.json"
        creds = None
        if token_file.exists():
            creds = Credentials.from_authorized_user_file(str(token_file), scopes)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                cfg = _client_config()
                if not cfg:
                    raise AuthNeeded("未設定 Google OAuth client。")
                flow = InstalledAppFlow.from_client_config(cfg, scopes)
                creds = flow.run_local_server(port=0)
            token_file.write_text(creds.to_json(), encoding="utf-8")

        msg = MIMEText(body, _charset="utf-8")
        if to:
            msg["To"] = to
        msg["Subject"] = subject
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        draft = (
            service.users()
            .drafts()
            .create(userId="me", body={"message": {"raw": raw}})
            .execute()
        )
        did = draft.get("id", "")
        return f"已建 Gmail draft（唔會自動 Send），編號 {did[:8]}。"
    except Exception as exc:
        print(f"[crm] gmail draft：{exc}")
        # mailto fallback（仍唔 auto send）
        from urllib.parse import quote
        from .actions import open_url

        url = f"mailto:{to or ''}?subject={quote(subject)}&body={quote(body[:800])}"
        open_url(url)
        return "Gmail draft API 未就緒，已打開郵件草稿視窗畀你手動寄（我唔會自動 Send）。"


def try_crm(text: str):
    from .tools import ToolResult

    t = (text or "").strip()
    if not wants_crm(t):
        return None
    ensure_crm()
    info = _parse_client(t)

    if re.search(r"新客戶|新客户|加客戶|加客户|記客戶|记客户", t):
        spoken = upsert_client(info["client"], info["email"], info["note"])
        return ToolResult(spoken)

    if re.search(r"客戶表|客户表|\bcrm\b|列出客戶", t, re.I):
        return ToolResult(f"客戶表喺 {CRM_FILE}。")

    # 發票
    if not info.get("amount"):
        return ToolResult(
            "開發票要有客戶名同金額。例如：開發票給 Acme 金額 5000 電郵 a@b.com。",
            followup=True,
        )
    if info["client"] in {"客戶", "客户"}:
        return ToolResult("講吓客戶名。", followup=True)

    upsert_client(info["client"], info["email"], info["note"])
    path = make_invoice(info)
    body = path.read_text(encoding="utf-8")
    subject = f"Invoice {path.stem} — {info['client']}"
    draft_msg = _gmail_draft(info.get("email") or "", subject, body)
    return ToolResult(
        f"已整好發票 {path.name}，金額 {info['amount']} {info['currency']}。"
        f"{draft_msg}"
    )
