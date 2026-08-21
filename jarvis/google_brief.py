"""本機讀 Gmail／Google 行事曆，整段粵語摘要。唔經 Grok MCP。"""

from __future__ import annotations

import json
import os
import re
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .heartbeat import STATE_DIR, ensure_state_dir


def _hk_tz():
    try:
        return ZoneInfo("Asia/Hong_Kong")
    except Exception:
        return timezone(timedelta(hours=8))


HK = _hk_tz()
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
]
CLIENT_FILE = STATE_DIR / "google_oauth_client.json"
TOKEN_FILE = STATE_DIR / "google_oauth_token.json"
ACCOUNT_FILE = STATE_DIR / "google_account.json"
GCP_PROJECT = "artful-memento-371407"
CREATE_CLIENT_URL = (
    f"https://console.cloud.google.com/auth/clients/create?project={GCP_PROJECT}"
)
TEST_USERS_URL = (
    f"https://console.cloud.google.com/auth/audience?project={GCP_PROJECT}"
)

PROMO_FROM = re.compile(
    r"(newsletter|promo|marketing|jobsdb|trip\.com|linkedin|klook|"
    r"transunion|theiet|polymarket|noreply@x\.ai|e\.jobsdb)",
    re.I,
)
SECURITY_FROM = re.compile(r"(accounts\.google\.com|no-reply@accounts\.google)", re.I)

BRIEF_RE = re.compile(
    r"("
    r"有[d啲]?\s*咩行程|今日(有)?(咩)?(行程|會議|安排)|"
    r"(行程|會議).*(今日|而家|今晚|早上|朝)|"
    r"(gmail|郵件|電郵|电邮|信箱|邮箱|outlook).*(留意|未讀|未读|摘要|報告|报告)|"
    r"(要留意).*(信|mail|郵件|电邮|gmail|outlook)|"
    r"朝早報告|每日報告|今日報告|briefing|"
    r"報告.*(行程|gmail|郵件|电邮|outlook)|"
    r"有冇(未讀|未读)?(信|郵件|电邮|會議|会议)|"
    r"(未讀|未读).*(信|郵件|gmail)|"
    r"今日要留意"
    r")",
    re.I,
)


def wants_brief(text: str) -> bool:
    return bool(BRIEF_RE.search(text or ""))


def try_brief(text: str) -> str:
    t = text or ""
    want_cal = bool(re.search(r"(行程|會議|会议|calendar|agenda|安排)", t, re.I))
    want_mail = bool(re.search(r"(gmail|郵件|電郵|电邮|信箱|邮箱|未讀|未读|inbox)", t, re.I))
    if wants_brief(t) and not want_cal and not want_mail:
        want_cal = want_mail = True
    if not want_cal and not want_mail:
        want_cal = want_mail = True
    return build_brief(calendar=want_cal, gmail=want_mail)


class AuthNeeded(RuntimeError):
    pass


def _client_config() -> dict | None:
    cid = os.environ.get("JARVIS_GOOGLE_CLIENT_ID", "").strip()
    secret = os.environ.get("JARVIS_GOOGLE_CLIENT_SECRET", "").strip()
    if cid:
        cfg = {
            "installed": {
                "client_id": cid,
                "client_secret": secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://localhost"],
            }
        }
        return cfg
    if CLIENT_FILE.exists():
        try:
            data = json.loads(CLIENT_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        if "installed" in data or "web" in data:
            return data
        if data.get("client_id"):
            return {
                "installed": {
                    "client_id": data["client_id"],
                    "client_secret": data.get("client_secret") or "",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["http://localhost"],
                }
            }
    return None


def _creds():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    cfg = _client_config()
    if not cfg:
        raise AuthNeeded(
            "Google 未授權，我而家讀唔到行程同電郵。"
            "請喺電腦跑一次 python -m jarvis.main --google-login。"
        )
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        # refresh 都要有時限，避免卡死語音主線
        import socket

        old = socket.getdefaulttimeout()
        try:
            socket.setdefaulttimeout(15)
            creds.refresh(Request())
            _save_token(creds)
        finally:
            socket.setdefaulttimeout(old)
    if creds and creds.valid:
        return creds
    raise AuthNeeded(
        "Google 未授權，我而家讀唔到行程同電郵。"
        "請喺電腦跑一次 python -m jarvis.main --google-login。"
    )


def _google_http(*, timeout: int = 12):
    """帶 timeout 嘅 HTTP，避免 Calendar／Gmail 卡住語音主線。"""
    from google_auth_httplib2 import AuthorizedHttp
    from googleapiclient.http import build_http

    http = build_http()
    http.timeout = timeout
    return AuthorizedHttp(_creds(), http=http)


def _calendar_service():
    from googleapiclient.discovery import build

    return build("calendar", "v3", http=_google_http(timeout=12), cache_discovery=False)


def _selected_calendar_ids(service) -> list[tuple[str, str]]:
    """(id, summary)。連 primary 以外已勾選嘅日曆。"""
    out: list[tuple[str, str]] = []
    try:
        listed = service.calendarList().list(maxResults=40).execute()
    except Exception as exc:
        print(f"[google-brief] calendarList：{exc}")
        return [("primary", "Google")]
    for item in listed.get("items") or []:
        if item.get("selected") is False:
            continue
        cid = str(item.get("id") or "").strip()
        if not cid:
            continue
        # 公眾假期日曆通常全日，語音行程略過
        summary = str(item.get("summary") or cid)
        if "holiday" in cid.lower() or "節慶" in summary or "假日" in summary:
            continue
        out.append((cid, summary))
    if not out:
        out.append(("primary", "Google"))
    return out


def _save_token(creds) -> None:
    ensure_state_dir()
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    threading.Thread(target=_refresh_account_cache, daemon=True).start()


def _save_client(client_id: str, client_secret: str) -> None:
    ensure_state_dir()
    payload = {
        "installed": {
            "client_id": client_id.strip(),
            "client_secret": (client_secret or "").strip(),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    CLIENT_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


_login_lock = threading.Lock()
_login_busy = False
_login_note = ""


def _read_account_cache() -> str:
    if not ACCOUNT_FILE.exists():
        return ""
    try:
        data = json.loads(ACCOUNT_FILE.read_text(encoding="utf-8"))
        return str(data.get("email") or "").strip()
    except Exception:
        return ""


def _write_account_cache(email: str) -> None:
    ensure_state_dir()
    ACCOUNT_FILE.write_text(
        json.dumps({"email": (email or "").strip()}, ensure_ascii=False),
        encoding="utf-8",
    )


def _refresh_account_cache() -> None:
    try:
        from googleapiclient.discovery import build

        mail = build("gmail", "v1", http=_google_http(timeout=8), cache_discovery=False)
        email = str(mail.users().getProfile(userId="me").execute().get("emailAddress") or "")
        if email:
            _write_account_cache(email)
    except Exception as exc:
        print(f"[google] 帳戶快取：{exc}")


def account_status() -> dict:
    """HUD 用：唔打 Gmail API，只睇 token／快取。"""
    cfg = _client_config() is not None
    email = _read_account_cache()
    linked = False
    if TOKEN_FILE.exists():
        try:
            from google.oauth2.credentials import Credentials

            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
            linked = bool(creds and (creds.valid or creds.refresh_token))
        except Exception:
            linked = True
    with _login_lock:
        busy = _login_busy
        note = _login_note
    return {
        "has_client": cfg,
        "connected": bool(linked),
        "email": email,
        "busy": busy,
        "note": note,
    }


def disconnect_google() -> str:
    for p in (TOKEN_FILE, ACCOUNT_FILE):
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass
    return "已解除 Google 授權。要再讀 Gmail／行事曆，撳 Connect。"


def run_browser_login(*, reauth: bool = False) -> None:
    """開瀏覽器完成 OAuth（會阻塞到用戶完成或取消）。"""
    from google_auth_oauthlib.flow import InstalledAppFlow

    cfg = _client_config()
    if not cfg:
        raise AuthNeeded(
            "未有 Google OAuth client。請喺 .env 設 JARVIS_GOOGLE_CLIENT_ID／SECRET，"
            "或跑 python -m jarvis.main --google-login。"
        )
    if reauth and TOKEN_FILE.exists():
        try:
            TOKEN_FILE.unlink()
        except OSError:
            pass
    flow = InstalledAppFlow.from_client_config(cfg, SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", open_browser=True)
    _save_token(creds)


def start_browser_login(*, reauth: bool = False) -> str:
    """非阻塞：背景開瀏覽器授權。"""
    global _login_busy, _login_note
    if not _client_config():
        webbrowser.open(CREATE_CLIENT_URL)
        return (
            "未有 Google OAuth client。已開 Cloud Console。"
            "設好 Desktop app 之後喺 .env 填 JARVIS_GOOGLE_CLIENT_ID，再撳 Connect。"
        )
    with _login_lock:
        if _login_busy:
            return _login_note or "授權進行中，請喺瀏覽器完成登入。"
        _login_busy = True
        _login_note = "已開瀏覽器，請登入 Google 並允許 Gmail／行事曆。"

    def _run() -> None:
        global _login_busy, _login_note
        try:
            print("[google] HUD 授權：開瀏覽器…")
            run_browser_login(reauth=reauth)
            _login_note = "Google 已連線。"
            print("[google] HUD 授權完成")
        except Exception as exc:
            _login_note = f"授權失敗：{exc}"
            print(f"[google] HUD 授權失敗：{exc}")
        finally:
            with _login_lock:
                _login_busy = False

    threading.Thread(target=_run, name="google-oauth", daemon=True).start()
    return _login_note


def login_cli() -> int:
    """互動授權：存 client，開瀏覽器登入 Google。"""
    cfg = _client_config()
    if not cfg:
        print("未有 OAuth client。請喺 Google Cloud 建立「桌面應用程式」client。")
        print("1. 開：", CREATE_CLIENT_URL)
        print("2. 類型揀 Desktop app，名稱 Jarvis")
        print("3. 把 Client ID（同 Secret）貼返呢度")
        webbrowser.open(CREATE_CLIENT_URL)
        cid = input("Client ID: ").strip()
        if not cid:
            print("冇 Client ID，取消。")
            return 2
        secret = input("Client Secret（可留空）: ").strip()
        _save_client(cid, secret)
        cfg = _client_config()
    assert cfg is not None
    print()
    print("如果瀏覽器出現 403 access_denied／「未完成 Google 驗證」：")
    print("  呢個 app 而家係 Testing，一定要加你自己做測試使用者。")
    print("  開：", TEST_USERS_URL)
    print("  喺 Test users 加 hongsui1101@gmail.com，儲存，然後再跑一次呢條指令。")
    print()
    print("開瀏覽器登入 Google，請允許 Gmail 同 Calendar 唯讀…")
    try:
        run_browser_login(reauth=True)
    except Exception as exc:
        print(f"授權失敗：{exc}")
        return 1
    print("已授權。試讀摘要：")
    print(build_brief(calendar=True, gmail=True))
    return 0


def _hhmm_spoken(dt: datetime) -> str:
    h, m = dt.hour, dt.minute
    if m == 0:
        return f"{h}點"
    return f"{h}點{m:02d}分"


def list_upcoming_meetings(*, hours: float = 18) -> list[dict]:
    """未來幾小時嘅定時會議（唔包全日活動）。"""
    now = datetime.now(HK)
    end = now + timedelta(hours=hours)
    service = _calendar_service()
    out: list[dict] = []
    for cid, cal_name in _selected_calendar_ids(service):
        try:
            result = (
                service.events()
                .list(
                    calendarId=cid,
                    timeMin=now.isoformat(),
                    timeMax=end.isoformat(),
                    timeZone="Asia/Hong_Kong",
                    singleEvents=True,
                    orderBy="startTime",
                    maxResults=20,
                )
                .execute()
            )
        except Exception as exc:
            print(f"[google-brief] events {cal_name}：{exc}")
            continue
        for ev in result.get("items") or []:
            start_info = ev.get("start") or {}
            if start_info.get("date") and not start_info.get("dateTime"):
                continue
            raw = start_info.get("dateTime")
            if not raw:
                continue
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(HK)
            eid = str(ev.get("id") or raw)
            title = (ev.get("summary") or "會議").strip()
            loc = (ev.get("location") or "").strip()
            desc = (ev.get("description") or "").strip()
            desc = re.sub(r"<[^>]+>", " ", desc)
            desc = re.sub(r"\s+", " ", desc).strip()[:120]
            out.append(
                {
                    "uid": f"g:{cid}:{eid}",
                    "title": title,
                    "start": dt,
                    "source": "google",
                    "calendar": cal_name,
                    "location": loc,
                    "description": desc,
                }
            )
    return out


def _header(headers: list[dict], name: str) -> str:
    key = name.lower()
    for h in headers or []:
        if str(h.get("name") or "").lower() == key:
            return str(h.get("value") or "").strip()
    return ""


def _short_subject(subject: str, n: int = 28) -> str:
    t = " ".join((subject or "冇主旨").split())
    t = re.sub(r"[\U00010000-\U0010ffff]", "", t)  # 表情／罕見符號
    t = re.sub(r"[\u2600-\u27bf\u2300-\u23ff]", "", t)  # 雜項符號
    t = re.sub(r"[【】「」『』《》〈〉\[\]{}<>|\\/_*=~`^]", " ", t)
    t = re.sub(r"^(re|fw|fwd|回复|回覆|转发|轉發)\s*[:：]\s*", "", t, flags=re.I)
    t = re.sub(r"^\[[^\]]+\]\s*", "", t)
    t = re.sub(r"#\d{4,}", "", t)
    t = re.sub(r"\b[0-9a-f]{8,}(-[0-9a-f]{4,})+\b", "", t, flags=re.I)
    t = re.sub(r"\b\d{6,}\b", "", t)  # 長訂單號唔好朗讀
    t = re.sub(r"\s{2,}", " ", t).strip(" -—:：,，.。")
    if not t:
        t = "冇主旨"
    if len(t) <= n:
        return t
    return t[:n].rstrip(" -—:：,，") + "等等"


def _spoken_count(n: int) -> str:
    """未讀數量改口語，避免朗讀怪數字。"""
    if n <= 0:
        return "冇"
    if n == 1:
        return "一"
    if n <= 10:
        return str(n)
    if n < 20:
        return "十幾"
    if n < 50:
        return "幾十"
    if n < 100:
        return "近一百"
    if n < 200:
        return "過百"
    return "好多"


def _from_name(sender: str) -> str:
    s = (sender or "").strip()
    m = re.match(r'"?([^"<]+)"?\s*<', s)
    if m:
        name = m.group(1).strip()
    elif "@" in s:
        name = s.split("@", 1)[0]
    else:
        name = s or "未知寄件人"
    name = re.sub(r"[【】\[\]<>|_]", " ", name)
    name = re.sub(r"\s{2,}", " ", name).strip()
    return name or "未知寄件人"


def _gmail_lines(service) -> str:
    unread = (
        service.users()
        .messages()
        .list(userId="me", q="is:unread in:inbox", maxResults=1)
        .execute()
    )
    estimate = int(unread.get("resultSizeEstimate") or 0)
    watch_q = (
        "is:unread in:inbox (is:important OR from:accounts.google.com "
        "OR -category:promotions -category:social -category:forums)"
    )
    listed = (
        service.users()
        .messages()
        .list(userId="me", q=watch_q, maxResults=10)
        .execute()
    )
    msgs = listed.get("messages") or []
    notables: list[str] = []
    security_n = 0
    for meta in msgs:
        mid = meta.get("id")
        if not mid:
            continue
        full = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=mid,
                format="metadata",
                metadataHeaders=["From", "Subject"],
            )
            .execute()
        )
        headers = ((full.get("payload") or {}).get("headers")) or []
        sender = _header(headers, "From")
        subject = _header(headers, "Subject") or "冇主旨"
        if SECURITY_FROM.search(sender):
            security_n += 1
            continue
        if PROMO_FROM.search(sender) and "IMPORTANT" not in (full.get("labelIds") or []):
            continue
        who = _from_name(sender)
        notables.append(f"{who}，{_short_subject(subject)}")
        if len(notables) >= 3:
            break

    parts: list[str] = []
    if estimate <= 0:
        parts.append("Gmail 而家冇未讀信。")
    else:
        parts.append(f"Gmail 大約有{_spoken_count(estimate)}封未讀。")
    if security_n:
        parts.append("另外有 Google 保安快訊，關於帳戶登入權限，建議你抽空睇一眼。")
    if notables:
        parts.append("真正值得留意：" + "；".join(notables) + "。")
    elif estimate > 0 and not security_n:
        parts.append("暫時未見到急件，廣告同訂閱信可以遲啲再清。")
    return "".join(parts)


def _calendar_lines(service, now: datetime) -> str:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    bits: list[str] = []
    for cid, cal_name in _selected_calendar_ids(service):
        try:
            result = (
                service.events()
                .list(
                    calendarId=cid,
                    timeMin=start.isoformat(),
                    timeMax=end.isoformat(),
                    timeZone="Asia/Hong_Kong",
                    singleEvents=True,
                    orderBy="startTime",
                    maxResults=8,
                )
                .execute()
            )
        except Exception as exc:
            print(f"[google-brief] today {cal_name}：{exc}")
            continue
        for ev in result.get("items") or []:
            summary = _short_subject(ev.get("summary") or "冇標題", 36)
            start_info = ev.get("start") or {}
            if start_info.get("date") and not start_info.get("dateTime"):
                bits.append(f"全日，{summary}")
                continue
            raw = start_info.get("dateTime")
            if not raw:
                bits.append(summary)
                continue
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(HK)
            bits.append(f"{_hhmm_spoken(dt)}，{summary}")
    if not bits:
        return "Google 行事曆已連上，今日冇會議。"
    if len(bits) == 1:
        return f"今日 Google 行程：{bits[0]}。"
    return "今日 Google 行程：" + "；".join(bits[:6]) + "。"


def build_brief(*, calendar: bool = True, gmail: bool = True) -> str:
    from googleapiclient.discovery import build

    now = datetime.now(HK)
    chunks: list[str] = []
    http = _google_http(timeout=12)
    if calendar:
        cal = build("calendar", "v3", http=http, cache_discovery=False)
        chunks.append(_calendar_lines(cal, now))
    if gmail:
        mail = build("gmail", "v1", http=http, cache_discovery=False)
        chunks.append(_gmail_lines(mail))
    return "".join(chunks) or "冇嘢要報告。"


def main(argv: list[str] | None = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    if "--login" in args:
        return login_cli()
    print(build_brief(calendar=True, gmail=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
