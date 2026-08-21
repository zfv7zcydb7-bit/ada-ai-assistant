#!/usr/bin/env python3
"""Cursor sessionStart: Jarvis health check → inject context if unhealthy."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
if not PYTHON.exists():
    PYTHON = Path(sys.executable)


def main() -> int:
    # Consume stdin (sessionStart payload); ignore content for now
    try:
        sys.stdin.read()
    except Exception:
        pass

    cmd = [str(PYTHON), "-m", "jarvis.health"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except Exception as exc:
        out = {
            "additional_context": f"[Jarvis health] checker failed: {exc}",
        }
        print(json.dumps(out))
        return 0

    line = (proc.stdout or "").strip().splitlines()
    raw = line[-1] if line else "{}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"status": "error", "healthy": False, "raw": raw}

    if data.get("healthy"):
        # Quiet when healthy — no extra context noise
        print("{}")
        return 0

    reasons = ", ".join(data.get("reasons") or []) or "unknown"
    hint = data.get("restart_hint") or "scripts/start_jarvis.ps1 -Restart"
    msg = (
        f"[Jarvis health] UNHEALTHY ({reasons}). "
        f"Port ok={data.get('port_ok')} heartbeat ok={data.get('heartbeat_ok')}. "
        f"To restart: powershell -File \"{hint}\""
    )
    print(json.dumps({"additional_context": msg, "agent_message": msg}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
