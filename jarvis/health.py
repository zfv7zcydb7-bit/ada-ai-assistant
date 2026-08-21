"""Jarvis 健康檢查：探埠、心跳、崩潰日誌、可選 Ollama。

Exit codes:
  0 = healthy
  1 = unhealthy
  2 = checker error

stdout: 一行 JSON。
"""

from __future__ import annotations

import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from . import config
from .heartbeat import HEARTBEAT_PATH, HEARTBEAT_STALE_S, STATE_DIR

CRASH_LOG = Path(config.BASE_DIR) / "jarvis_crash.log"
CRASH_RECENT_S = float(os.environ.get("JARVIS_CRASH_RECENT_S", "600"))
PID_PATH = STATE_DIR / "jarvis.pid"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    except SystemError:
        return False
    return True


def _read_pid_file() -> int | None:
    if not PID_PATH.exists():
        return None
    try:
        return int(PID_PATH.read_text(encoding="utf-8").strip())
    except Exception:
        return None


def _port_in_use(port: int | None = None) -> bool:
    """嘗試 bind；失敗即埠被佔（比 connect 可靠）。"""
    port = port or config.INSTANCE_PORT
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        sock.close()


def _read_heartbeat() -> dict | None:
    if not HEARTBEAT_PATH.exists():
        return None
    try:
        return json.loads(HEARTBEAT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None


def _heartbeat_fresh(hb: dict | None, stale_s: float = HEARTBEAT_STALE_S) -> bool:
    if not hb:
        return False
    try:
        age = time.time() - float(hb.get("ts", 0))
    except (TypeError, ValueError):
        return False
    return 0 <= age <= stale_s


def _recent_crash(within_s: float = CRASH_RECENT_S) -> bool:
    if not CRASH_LOG.exists():
        return False
    try:
        mtime = CRASH_LOG.stat().st_mtime
    except OSError:
        return False
    if (time.time() - mtime) > within_s:
        return False
    try:
        tail = CRASH_LOG.read_text(encoding="utf-8", errors="replace")[-8000:]
    except OSError:
        return True
    # Outlook 忙線 COM 拒絕唔當真正 crash
    if "0x80010001" in tail and "Traceback" not in tail:
        return False
    return True


def _ollama_ok(timeout: float = 1.5) -> bool | None:
    host = (config.OLLAMA_HOST or "").strip()
    if not host:
        return None
    base = host.replace("0.0.0.0", "127.0.0.1").rstrip("/")
    if not (base.startswith("http://") or base.startswith("https://")):
        base = "http://" + base
    parsed = urlparse(base)
    if not parsed.port and parsed.hostname in {"127.0.0.1", "localhost"}:
        base = f"{parsed.scheme}://{parsed.hostname}:11434"
    url = f"{base}/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def check(*, check_ollama: bool = True) -> dict:
    port_busy = _port_in_use()
    pid = _read_pid_file()
    pid_ok = bool(pid and _pid_alive(pid))
    hb = _read_heartbeat()
    hb_ok = _heartbeat_fresh(hb)
    if hb and not pid_ok:
        try:
            hb_pid = int(hb.get("pid") or 0)
        except (TypeError, ValueError):
            hb_pid = 0
        if hb_pid and _pid_alive(hb_pid):
            pid = hb_pid
            pid_ok = True
    crash_recent = _recent_crash()
    ollama = _ollama_ok() if check_ollama else None

    reasons: list[str] = []
    if not port_busy:
        reasons.append("port_free")
    if not pid_ok:
        reasons.append("pid_dead" if pid else "pid_missing")
    if not hb_ok:
        reasons.append("heartbeat_stale" if hb else "heartbeat_missing")
    if crash_recent:
        reasons.append("crash_log_recent")
    if ollama is False:
        reasons.append("ollama_unreachable")

    # healthy：埠被佔 +（心跳新鮮 或 PID 仍在）
    hard_fail = (not port_busy) or (not hb_ok and not pid_ok)
    status = "unhealthy" if hard_fail else "healthy"
    warnings = [r for r in reasons if r in {"crash_log_recent", "ollama_unreachable"}]

    return {
        "status": status,
        "healthy": not hard_fail,
        "port": config.INSTANCE_PORT,
        "port_ok": port_busy,
        "pid": pid,
        "pid_ok": pid_ok,
        "heartbeat_ok": hb_ok,
        "heartbeat": hb,
        "crash_log_recent": crash_recent,
        "ollama_ok": ollama,
        "reasons": reasons,
        "warnings": warnings,
        "state_dir": str(STATE_DIR),
        "restart_hint": str(Path(config.BASE_DIR) / "scripts" / "start_jarvis.ps1") + " -Restart",
    }


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    check_ollama = "--no-ollama" not in argv
    try:
        result = check(check_ollama=check_ollama)
    except Exception as exc:
        print(json.dumps({"status": "error", "healthy": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("healthy") else 1


if __name__ == "__main__":
    raise SystemExit(main())
