"""Outlook（新版 Store／經典 COM）：狀態、打開、行程、新信處理。"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from .google_brief import HK, _hhmm_spoken

_tls = threading.local()

OL_NEW_AUMID = "Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows"
OL_CLASSIC_AUMID = "Microsoft.Office.OUTLOOK.EXE.15"
OUTLOOK_RE = re.compile(r"(outlook|outlook\s*電郵|outlook\s*邮件|outlook\s*信箱)", re.I)

_classic_cache: tuple[float, bool] | None = None
_CLASSIC_TTL_S = 90.0
# Outlook 忙（模態對話、RPC_E_CALL_REJECTED 0x80010001）時短暫退避
_RPC_REJECTED = -2147418111  # 0x80010001
_busy_until = 0.0
_BUSY_BACKOFF_S = 300.0


def wants_outlook(text: str) -> bool:
    return bool(OUTLOOK_RE.search(text or ""))


def _result(spoken: str, **kwargs):
    from .tools import ToolResult

    return ToolResult(spoken, **kwargs)


def connection_info() -> dict:
    """HUD 連線狀態：盡量用快取，避免狂打 Outlook COM。"""
    store = _store_installed()
    paused = outlook_com_paused()
    classic = False
    if _classic_cache is not None:
        classic = bool(_classic_cache[1])
    elif not paused:
        classic = _classic_connected()
    return {
        "classic": classic,
        "store": store,
        "paused": paused,
        "connected": bool(classic or store),
        "exe": str(_classic_exe() or ""),
    }


def status_spoken() -> str:
    store = _store_installed()
    classic = _classic_connected()
    if classic and store:
        return "經典 Outlook 已接上，行程同新信提醒可以用。新版 Outlook 都有裝。"
    if classic:
        return "經典 Outlook 已接上，可以讀行程同提醒新信。"
    if store:
        return (
            "Outlook 有裝新版，但經典介面未連上。"
            "請打開「Outlook (classic)」並完成登入，之後同我講「Outlook 有冇連」。"
        )
    return "未偵測到 Outlook。請先安裝 Microsoft Outlook。"


def _store_installed() -> bool:
    olk = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Olk"
    if olk.is_dir():
        return True
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages",
        )
        i = 0
        while True:
            try:
                name = winreg.EnumKey(key, i)
            except OSError:
                break
            if name.startswith("Microsoft.OutlookForWindows"):
                return True
            i += 1
    except Exception:
        pass
    return False


def _classic_exe() -> Path | None:
    for p in (
        Path(r"C:\Program Files\Microsoft Office\root\Office16\OUTLOOK.EXE"),
        Path(r"C:\Program Files (x86)\Microsoft Office\root\Office16\OUTLOOK.EXE"),
    ):
        if p.exists():
            return p
    return None


def _com_hresult(exc: BaseException) -> int | None:
    hr = getattr(exc, "hresult", None)
    if isinstance(hr, int):
        return hr
    args = getattr(exc, "args", None)
    if args and isinstance(args[0], int):
        return args[0]
    return None


def _install_message_filter() -> None:
    """Outlook 忙時 COM 會 RPC_E_CALL_REJECTED（0x80010001），faulthandler 當 fatal。
    IMessageFilter 叫 COM 遲啲再試，背景輪詢就唔好再 dump crash log。"""
    if getattr(_tls, "msg_filter", False):
        return
    import pythoncom
    import win32com.server.util

    iid = getattr(pythoncom, "IID_IMessageFilter", None)
    if iid is None:
        return

    class _OleMessageFilter:
        _com_interfaces_ = [iid]
        _public_methods_ = ["HandleInComingCall", "RetryRejectedCall", "MessagePending"]

        def HandleInComingCall(self, dwCallType, hTaskCaller, dwTickCount, lpInterfaceInfo):
            return 0  # SERVERCALL_ISHANDLED

        def RetryRejectedCall(self, hTaskCallee, dwTickCount, dwRejectType):
            # 2 = SERVERCALL_RETRYLATER；回傳毫秒，-1 = 取消
            if dwRejectType == 2 and dwTickCount < 8000:
                return 250
            return -1

        def MessagePending(self, hTaskCallee, dwTickCount, dwPendingType):
            return 2  # PENDINGMSG_WAITDEFPROCESS

    try:
        wrapped = win32com.server.util.wrap(_OleMessageFilter(), iid)
        pythoncom.CoRegisterMessageFilter(wrapped)
        _tls.msg_filter = True
    except Exception as exc:
        print(f"[outlook] message filter：{exc}")


def _ensure_com() -> None:
    """每條線程只 CoInitialize 一次；唔好成日 Uninitialize，否則 Outlook STA 會拒呼叫。"""
    if getattr(_tls, "com_ok", False):
        _install_message_filter()
        return
    import pythoncom

    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    except Exception:
        try:
            pythoncom.CoInitialize()
        except Exception:
            pass
    _tls.com_ok = True
    _install_message_filter()


def _is_busy(exc: BaseException) -> bool:
    hr = _com_hresult(exc)
    blob = str(exc).lower()
    return hr == _RPC_REJECTED or "80010001" in blob or "call was rejected" in blob


def _mark_busy() -> None:
    global _busy_until
    _busy_until = time.monotonic() + _BUSY_BACKOFF_S
    _set_classic_cache(False, ttl=_BUSY_BACKOFF_S)


def outlook_com_paused() -> bool:
    """背景輪詢用：Outlook 剛拒過 COM 就唔好再打，避免 faulthandler 刷 crash log。"""
    return time.monotonic() < _busy_until


def _outlook_application(*, create: bool = False):
    """接上已開嘅 Outlook。背景輪詢唔好 Dispatch（會 0x80010001 寫入 crash log）。"""
    import win32com.client

    if outlook_com_paused() and not create:
        raise RuntimeError("Outlook COM 忙線，稍後再試")
    _ensure_com()
    last: BaseException | None = None
    tries = 1 if not create else 3
    for attempt in range(tries):
        try:
            return win32com.client.GetActiveObject("Outlook.Application")
        except Exception as exc:
            last = exc
            if _is_busy(exc):
                _mark_busy()
                raise
            if create:
                try:
                    return win32com.client.Dispatch("Outlook.Application")
                except Exception as exc2:
                    last = exc2
                    if _is_busy(exc2):
                        _mark_busy()
                        raise
                    if attempt + 1 < tries:
                        time.sleep(0.4 * (attempt + 1))
                        continue
                    raise
            raise
    if last:
        raise last
    raise RuntimeError("Outlook COM 未能連上")


def _mapi_namespace(app):
    """GetNamespace 喺 Outlook 忙線時都會 0x80010001；重試幾次，失敗就交返上層。"""
    try:
        ns = app.GetNamespace("MAPI")
        try:
            ns.Logon("", "", False, False)
        except Exception:
            pass
        return ns
    except Exception as exc:
        if _is_busy(exc):
            _mark_busy()
        raise


def _classic_connected(*, force: bool = False) -> bool:
    global _classic_cache
    now = time.monotonic()
    if not force and _classic_cache and now - _classic_cache[0] < _CLASSIC_TTL_S:
        return _classic_cache[1]
    if outlook_com_paused():
        return False
    ok = False
    ttl = _CLASSIC_TTL_S
    try:
        _ensure_com()
        app = _outlook_application(create=False)
        ns = _mapi_namespace(app)
        _ = ns.CurrentUser.Name
        ok = True
    except Exception as exc:
        print(f"[outlook] classic：{exc}")
        ok = False
        if _is_busy(exc) or "忙線" in str(exc):
            ttl = _BUSY_BACKOFF_S
    _set_classic_cache(ok, ttl=ttl)
    return ok


def _set_classic_cache(ok: bool, *, ttl: float | None = None) -> None:
    global _classic_cache
    hold = float(ttl if ttl is not None else _CLASSIC_TTL_S)
    # 用「假裝較遲寫入」令有效期 = hold
    _classic_cache = (time.monotonic() - _CLASSIC_TTL_S + hold, ok)


def open_outlook(*, classic: bool = True):
    """預設開經典 Outlook。"""
    if classic:
        exe = _classic_exe()
        if exe:
            try:
                subprocess.Popen([str(exe)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return _result("已經打開經典 Outlook。")
            except Exception as exc:
                print(f"[outlook] {exc}")
        try:
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{OL_CLASSIC_AUMID}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return _result("已經打開經典 Outlook。")
        except Exception as exc:
            print(f"[outlook] {exc}")
    try:
        subprocess.Popen(
            ["explorer.exe", f"shell:AppsFolder\\{OL_NEW_AUMID}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return _result("已經打開 Outlook。")
    except Exception as exc:
        print(f"[outlook] {exc}")
    return _result("打唔開 Outlook，請手動開。")


def list_outlook_meetings(*, hours: float = 18) -> list[dict]:
    # 唔好先 _classic_connected() 再 GetNamespace：Outlook 忙時會 dump 兩次 0x80010001。
    if outlook_com_paused():
        return []
    now_m = time.monotonic()
    if (
        _classic_cache
        and now_m - _classic_cache[0] < _CLASSIC_TTL_S
        and not _classic_cache[1]
    ):
        return []
    try:
        import pythoncom  # noqa: F401
    except ImportError:
        return []

    _ensure_com()
    try:
        app = _outlook_application(create=False)
        ns = _mapi_namespace(app)
        folder = ns.GetDefaultFolder(9)
        items = folder.Items
        items.Sort("[Start]")
        items.IncludeRecurrences = True
        now = datetime.now(HK)
        end = now + timedelta(hours=hours)
        restriction = (
            "[Start] >= '"
            + now.strftime("%m/%d/%Y %I:%M %p")
            + "' AND [Start] < '"
            + end.strftime("%m/%d/%Y %I:%M %p")
            + "'"
        )
        try:
            filtered = items.Restrict(restriction)
        except Exception:
            filtered = items
        out: list[dict] = []
        for ev in filtered:
            try:
                start = ev.Start
                if hasattr(start, "tzinfo") and start.tzinfo:
                    dt = start.astimezone(HK)
                else:
                    dt = datetime(
                        start.year,
                        start.month,
                        start.day,
                        start.hour,
                        start.minute,
                        start.second,
                        tzinfo=HK,
                    )
                if dt < now - timedelta(minutes=2) or dt > end:
                    continue
                if bool(getattr(ev, "AllDayEvent", False)):
                    continue
                eid = str(getattr(ev, "EntryID", "") or dt.isoformat())
                title = str(getattr(ev, "Subject", "") or "會議").strip()
                loc = str(getattr(ev, "Location", "") or "").strip()
                desc = str(getattr(ev, "Body", "") or "").strip()
                desc = re.sub(r"\s+", " ", desc)[:120]
                out.append(
                    {
                        "uid": f"o:{eid}",
                        "title": title,
                        "start": dt,
                        "source": "outlook",
                        "location": loc,
                        "description": desc,
                    }
                )
            except Exception:
                continue
            if len(out) >= 20:
                break
        return out
    except Exception as exc:
        print(f"[outlook] calendar：{exc}")
        if _is_busy(exc) or "忙線" in str(exc):
            _mark_busy()
        return []


def today_outlook_spoken() -> str:
    if not _classic_connected(force=True):
        return "Outlook 行程暫時讀唔到，請確認經典 Outlook 已開同已登入。"
    events = list_outlook_meetings(hours=24)
    today = datetime.now(HK).date()
    day = [e for e in events if e["start"].date() == today]
    if not day:
        return "Outlook 今日冇會議。"
    bits = [f"{_hhmm_spoken(e['start'])}，{e['title']}" for e in day[:5]]
    if len(bits) == 1:
        return f"Outlook 今日行程：{bits[0]}。"
    return "Outlook 今日行程：" + "；".join(bits) + "。"


def handle_mail_yes(payload: dict) -> str:
    title = payload.get("title") or "呢封信"
    body = payload.get("body") or ""
    open_outlook(classic=True)
    if body:
        return f"好，摘要係：{title}。內容大概：{body}。已經幫你打開經典 Outlook。"
    return f"好，主旨係{title}。已經幫你打開經典 Outlook。"


def try_outlook(text: str):
    t = text or ""
    if not wants_outlook(t):
        return None
    if re.search(r"(連|接|狀態|状态|status|有冇連)", t):
        _classic_connected(force=True)
        return _result(status_spoken())
    if re.search(r"(行程|會議|日历|日曆|agenda)", t):
        return _result(today_outlook_spoken())
    if re.search(r"(打開|开启|開啟|開)", t):
        classic = not bool(re.search(r"新版|new\s*outlook", t, re.I))
        return open_outlook(classic=classic)
    return _result(status_spoken())
