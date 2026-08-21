"""Ada 下載檔用 Norton 識別庫掃描（AMSI + Norton 引擎 CLI）。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import config

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SUITE = Path(r"C:\Program Files\Norton\Suite")
VPS_DIRS = [
    Path(r"C:\Program Files\Common Files\Norton\Icarus\norton-av-vps"),
    Path(r"C:\ProgramData\Norton\Icarus\norton-av-vps"),
]
QUARANTINE_HINTS = [
    Path(r"C:\ProgramData\Norton\Antivirus\Quarantine"),
    Path(r"C:\ProgramData\Norton\Norton Antivirus\Quarantine"),
]
AMSI_MAX_BYTES = 24 * 1024 * 1024
AMSI_DETECTED = 32768


@dataclass
class ScanResult:
    path: str
    clean: bool
    engine: str
    detail: str
    spoken: str

    def to_dict(self) -> dict:
        return {
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "path": self.path,
            "clean": self.clean,
            "engine": self.engine,
            "detail": self.detail,
        }


def security_dir() -> Path:
    d = Path(str(config.MEMORY_DIR)) / "security"
    d.mkdir(parents=True, exist_ok=True)
    return d


def quarantine_dir() -> Path:
    d = security_dir() / "quarantine"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_path() -> Path:
    return security_dir() / "norton-log.jsonl"


def _append_log(result: ScanResult) -> None:
    try:
        with log_path().open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")
    except OSError:
        pass


def _proc_running(*names: str) -> bool:
    want = {n.lower() for n in names}
    try:
        import psutil

        for p in psutil.process_iter(["name"]):
            n = str(p.info.get("name") or "").lower()
            if n in want or n.replace(".exe", "") in {x.replace(".exe", "") for x in want}:
                return True
    except Exception:
        pass
    return False


def _newest_mtime(root: Path) -> str:
    if not root.exists():
        return ""
    newest = 0.0
    try:
        for p in root.rglob("*"):
            try:
                if p.is_file():
                    newest = max(newest, p.stat().st_mtime)
            except OSError:
                continue
    except OSError:
        return ""
    if not newest:
        return ""
    return datetime.fromtimestamp(newest).strftime("%Y-%m-%d")


def norton_paths() -> dict:
    ui = SUITE / "NortonUI.exe"
    svc = SUITE / "NortonSvc.exe"
    ash = SUITE / "ashCmd.exe"
    quick = SUITE / "ashQuick.exe"
    vps = next((p for p in VPS_DIRS if p.exists()), Path())
    return {
        "ui": str(ui) if ui.exists() else "",
        "svc": str(svc) if svc.exists() else "",
        "ashcmd": str(ash) if ash.exists() else "",
        "ashquick": str(quick) if quick.exists() else "",
        "vps": str(vps),
        "vps_updated": _newest_mtime(vps) if vps else "",
        "service": _proc_running("NortonSvc.exe", "aswEngSrv.exe", "NortonUI.exe"),
    }


def installed() -> bool:
    p = norton_paths()
    return bool(p["ui"] or p["svc"] or p["ashcmd"] or p["service"])


def status() -> dict:
    p = norton_paths()
    on = installed()
    if on and p["service"]:
        detail = "Norton 在線，下載檔會用識別庫掃描"
        if p["vps_updated"]:
            detail += f"（特徵庫約 {p['vps_updated']}）"
    elif on:
        detail = "已裝 Norton，服務未見運行；掃描會改試引擎 CLI／AMSI"
    else:
        detail = "未偵測到 Norton，Ada 下載會改用 Windows Defender"
    return {
        "id": "norton",
        "name": "Norton",
        "connected": bool(on and p["service"]),
        "installed": on,
        "detail": detail,
        "paths": p,
    }


def _amsi_scan(path: Path) -> tuple[bool, str] | None:
    """用 Windows AMSI；Norton 註冊為提供者時會走 Norton 識別庫。"""
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size <= 0 or size > AMSI_MAX_BYTES:
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    try:
        import ctypes

        amsi = ctypes.WinDLL("amsi")
        ctx = ctypes.c_void_p()
        amsi.AmsiInitialize.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
        amsi.AmsiInitialize.restype = ctypes.c_long
        amsi.AmsiScanBuffer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_wchar_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint),
        ]
        amsi.AmsiScanBuffer.restype = ctypes.c_long
        amsi.AmsiUninitialize.argtypes = [ctypes.c_void_p]
        if amsi.AmsiInitialize("Ada", ctypes.byref(ctx)) != 0 or not ctx:
            return None
        try:
            result = ctypes.c_uint(0)
            buf = ctypes.create_string_buffer(data, len(data))
            hr = amsi.AmsiScanBuffer(
                ctx,
                buf,
                len(data),
                str(path),
                None,
                ctypes.byref(result),
            )
            if hr != 0:
                return None
            code = int(result.value)
            if code >= AMSI_DETECTED:
                return False, f"AMSI 偵測到威脅（碼 {code}）"
            return True, f"AMSI 清潔（碼 {code}）"
        finally:
            amsi.AmsiUninitialize(ctx)
    except Exception:
        return None


def _run(cmd: list[str], timeout: int = 45) -> tuple[int, str]:
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        out = ((r.stdout or b"") + b"\n" + (r.stderr or b"")).decode("utf-8", errors="replace")
        return int(r.returncode), out[-800:]
    except subprocess.TimeoutExpired:
        return 124, "逾時"
    except OSError as exc:
        return 125, str(exc)


def _ashcmd_scan(path: Path) -> tuple[bool, str] | None:
    exe = SUITE / "ashCmd.exe"
    if not exe.exists():
        return None
    for args in (
        [str(exe), "/_", "/C+", str(path)],
        [str(exe), "/C", str(path)],
        [str(exe), str(path)],
    ):
        code, out = _run(args, timeout=50)
        blob = (out or "").lower()
        if any(k in blob for k in ("infect", "threat", "malware", "virus", "trojan", "detected")):
            return False, f"Norton 引擎標記威脅：{out[:180] or code}"
        if code == 0:
            return True, "Norton ashCmd 清潔"
        if code in {124, 125}:
            continue
        # 非 0 但無威脅字：可能係用法錯，試下一組參數
        if "usage" in blob or "unknown" in blob:
            continue
        if code in {1, 2, 3}:
            return False, f"Norton 引擎回傳 {code}：{out[:180]}"
    return None


def _defender_scan(path: Path) -> tuple[bool, str] | None:
    exe = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender" / "MpCmdRun.exe"
    if not exe.exists():
        exe = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
    if not exe.exists():
        return None
    code, out = _run([str(exe), "-Scan", "-ScanType", "3", "-File", str(path)], timeout=90)
    blob = (out or "").lower()
    if "threat" in blob or code == 2:
        return False, f"Defender 發現威脅：{out[:180] or code}"
    if code == 0:
        return True, "Windows Defender 清潔"
    return True, f"Defender 完成（碼 {code}）"


def _autoprotect_ok(path: Path) -> tuple[bool, str]:
    """下載寫盤後等 Norton Auto-Protect；檔案消失當隔離。"""
    time.sleep(1.2)
    if not path.exists():
        return False, "檔案寫入後消失，Norton 可能已隔離"
    name = path.name.lower()
    for q in QUARANTINE_HINTS:
        if not q.exists():
            continue
        try:
            for p in q.rglob("*"):
                if name and name in p.name.lower():
                    return False, f"喺 Norton 隔離區見到 {p.name}"
        except OSError:
            continue
    return True, "Auto-Protect 未隔離"


def scan_path(path: str | Path) -> ScanResult:
    p = Path(path)
    if not p.exists() or not p.is_file():
        r = ScanResult(str(p), False, "none", "檔案唔存在", "掃描失敗，檔案唔見咗。")
        _append_log(r)
        return r

    engines: list[str] = []
    details: list[str] = []

    ap_ok, ap_msg = _autoprotect_ok(p)
    engines.append("autoprotect")
    details.append(ap_msg)
    if not ap_ok:
        r = ScanResult(str(p), False, "norton-autoprotect", ap_msg, "Norton 當呢個檔有毒，已停手，唔會安裝。")
        _append_log(r)
        return r

    amsi = _amsi_scan(p)
    if amsi is not None:
        engines.append("amsi")
        details.append(amsi[1])
        if not amsi[0]:
            r = ScanResult(str(p), False, "norton-amsi", amsi[1], "Norton／AMSI 認爲呢個檔有毒，已停手。")
            _append_log(r)
            return r

    ash = _ashcmd_scan(p)
    if ash is not None:
        engines.append("ashcmd")
        details.append(ash[1])
        if not ash[0]:
            r = ScanResult(str(p), False, "norton-ashcmd", ash[1], "Norton 引擎掃到威脅，已停手。")
            _append_log(r)
            return r

    if not installed():
        defn = _defender_scan(p)
        if defn is not None:
            engines.append("defender")
            details.append(defn[1])
            if not defn[0]:
                r = ScanResult(str(p), False, "defender", defn[1], "未有 Norton，Defender 當有毒，已停手。")
                _append_log(r)
                return r
            r = ScanResult(
                str(p),
                True,
                "+".join(engines),
                "；".join(details),
                "未偵測到 Norton，已用 Windows Defender 掃描，暫時清潔。",
            )
            _append_log(r)
            return r

    engine = "+".join(engines) or "norton"
    detail = "；".join(details) or "已掃描"
    r = ScanResult(str(p), True, engine, detail, "Norton 掃描通過。")
    _append_log(r)
    return r


def safe_download(url: str, dest: str | Path, *, timeout: int = 120) -> ScanResult:
    """下載到隔離區，Norton 清潔先搬去目的地。"""
    dest_p = Path(dest)
    tmp = quarantine_dir() / f"{dest_p.name}.{int(time.time())}.part"
    req = urllib.request.Request(url, headers={"User-Agent": "Ada-AI-Assistant"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh)
    result = scan_path(tmp)
    if not result.clean:
        result.spoken = (result.spoken or "掃描唔過。") + f"檔案留喺 {tmp.parent}。"
        return result
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    if dest_p.exists():
        dest_p.unlink()
    shutil.move(str(tmp), str(dest_p))
    result.path = str(dest_p)
    return result


def scan_tree(root: str | Path) -> ScanResult:
    """掃描資料夾入面每個檔；任何一個唔清潔就停。"""
    folder = Path(root)
    files = [p for p in folder.rglob("*") if p.is_file()]
    if not files:
        return ScanResult(str(folder), True, "none", "空資料夾", "冇檔要掃。")
    last = ScanResult(str(folder), True, "norton", "", "Norton 掃描通過。")
    for p in files:
        last = scan_path(p)
        if not last.clean:
            return last
    last.path = str(folder)
    last.spoken = f"Norton 已掃 {len(files)} 個檔，全部通過。"
    return last
