"""Ada 知識圖譜 HUD：http://127.0.0.1:4719"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config

WEB_DIR = Path(__file__).resolve().parent / "web"
HTML_FILE = WEB_DIR / "graph.html"


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        if "/api/" in (args[0] if args else ""):
            return

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict | list) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path in {"/", "/index.html", "/graph"}:
            html = HTML_FILE.read_bytes() if HTML_FILE.exists() else b"<p>graph.html missing</p>"
            self._send(200, html, "text/html; charset=utf-8")
            return
        if path == "/api/graph":
            from .graph_model import build_graph

            self._json(200, build_graph())
            return
        if path == "/api/status":
            from .graph_model import status_payload

            self._json(200, status_payload())
            return
        if path == "/api/focus":
            from .graph_bridge import poll_focus

            self._json(200, poll_focus() or {})
            return
        if path == "/api/traffic":
            from .graph_bridge import poll_traffic

            since = 0
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            self._json(200, poll_traffic(since=since))
            return
        if path == "/api/chat":
            from .chat_log import recent

            limit = 80
            try:
                limit = int((qs.get("limit") or ["80"])[0])
            except ValueError:
                limit = 80
            self._json(200, {"items": recent(limit=limit)})
            return
        if path == "/api/memory":
            from .memory import snapshot

            self._json(200, snapshot())
            return
        if path == "/api/cookies":
            from .cookie import snapshot as cookie_snapshot

            self._json(200, cookie_snapshot())
            return
        if path == "/api/connections":
            from .connections import snapshot as conn_snapshot

            self._json(200, conn_snapshot())
            return
        if path == "/api/brief":
            from .graph_bridge import poll_brief

            self._json(200, poll_brief() or {})
            return
        if path == "/api/automations":
            from .automations import snapshot as auto_snapshot

            self._json(200, auto_snapshot())
            return
        if path == "/api/trace":
            from .trace import snapshot as trace_snapshot

            since = 0
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            self._json(200, trace_snapshot(since=since))
            return
        if path == "/api/stream":
            from .graph_bridge import poll_stream

            self._json(200, poll_stream() or {})
            return
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        data = self._read_json()
        if path == "/api/ask":
            q = str(data.get("q") or "").strip()
            if q:
                try:
                    from .graph_bridge import enqueue_text

                    enqueue_text(q)
                except Exception as exc:
                    print(f"[graph] ask：{exc}")
            self._json(200, {"ok": True})
            return
        if path == "/api/mute":
            from .voice_prefs import is_muted, set_muted

            if "mute" in data:
                set_muted(bool(data.get("mute")))
            self._json(200, {"ok": True, "mute": is_muted()})
            return
        if path == "/api/memory":
            self._json(200, _mutate_memory(data))
            return
        if path == "/api/connections":
            from .connections import act as conn_act

            sid = str(data.get("id") or data.get("service") or "")
            op = str(data.get("action") or "")
            self._json(200, conn_act(sid, op))
            return
        if path == "/api/automations":
            from .automations import act as auto_act

            op = str(data.get("action") or "")
            jid = str(data.get("id") or data.get("skill_id") or "")
            self._json(200, auto_act(op, jid, data))
            return
        if path == "/api/cookies":
            from .cookie import forget as cookie_forget, snapshot as cookie_snapshot

            q = str(data.get("id") or data.get("q") or data.get("text") or "")
            action = str(data.get("action") or "delete").strip().lower()
            msg = cookie_forget("全部" if action == "clear" else q)
            self._json(200, {"ok": True, "message": msg, **cookie_snapshot()})
            return
        self._send(404, b"not found", "text/plain")


def _mutate_memory(data: dict) -> dict:
    from .memory import add_path, forget, remember, remove_path, snapshot

    action = str(data.get("action") or "").strip().lower()
    msg = ""
    ok = True
    try:
        if action in {"add", "add_fact"}:
            msg = remember(str(data.get("fact") or data.get("text") or ""))
        elif action in {"delete", "del_fact", "forget"}:
            msg = forget(str(data.get("fact") or data.get("text") or data.get("q") or ""))
        elif action in {"add_path"}:
            msg = add_path(str(data.get("path") or data.get("text") or ""), note=str(data.get("note") or ""))
        elif action in {"delete_path", "del_path"}:
            msg = remove_path(str(data.get("path") or data.get("text") or data.get("q") or ""))
        else:
            ok = False
            msg = "唔知呢個記憶動作。"
    except Exception as exc:
        ok = False
        msg = str(exc)
    snap = snapshot()
    snap["ok"] = ok
    snap["message"] = msg
    return snap


class GraphServer:
    def __init__(self) -> None:
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{int(getattr(config, 'GRAPH_PORT', 4719))}"

    def start(self) -> None:
        if not getattr(config, "GRAPH_ENABLED", True):
            return
        if self._thread and self._thread.is_alive():
            return
        port = int(getattr(config, "GRAPH_PORT", 4719))
        try:
            self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        except OSError as exc:
            print(f"[graph] 埠 {port} 開唔到：{exc}")
            return
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="ada-graph", daemon=True)
        self._thread.start()
        print(f"[graph] 知識圖譜 HUD：{self.url}")
        if getattr(config, "GRAPH_OPEN", True):
            threading.Timer(1.2, self._open).start()

    def _open(self) -> None:
        try:
            import webbrowser

            webbrowser.open(self.url)
        except Exception as exc:
            print(f"[graph] 開瀏覽器：{exc}")

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
