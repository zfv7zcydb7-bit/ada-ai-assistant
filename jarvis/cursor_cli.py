"""Cursor Agent CLI 無頭呼叫：Ada 大腦（唔好同 PATH 上 Grok 嘅 agent.exe 搞混）。"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from . import config
from .copilot_cli import _clip_hist, _extra_search_dirs, _looks_like_persona_ack
from .grok_cli import _kill_tree
from .heartbeat import STATE_DIR

CLI_RULES = """你是 Ada（A.D.A.）。用香港粵語口語，沉穩、俐落、略帶冷幽默。
硬規則：
- 下面【用戶任務】先做。唔好覆述人設或規則。唔好講「唔自稱 Jarvis／Copilot」、唔好問「要開始就講」。
- 用戶問底層／模型：只答一句「Cursor CLI」加模型名。唔好提 Jarvis、人設、規則。
- 搜檔／改檔過程保持安靜，唔好用口語報「先睇冷記憶／而家去網絡路徑／再對一次」。最後先講結果。
- 搵檔／信／PDF：只搜 Documents、Downloads、Desktop、OneDrive 同已知專案路徑。口語只講檔名同資料夾，書面最多 5 條完整路徑。
- 預設粵語口語。唔好 commit／push，唔好讀改 .env、密鑰、ssh。
- 若有「熱快取／Cookie」，優先跟住已知檔同做法，唔好由頭 glob／grep 成個倉庫。郵件、進程、GPU、天氣、股價要重新核對；靜態路徑可直接用。
- 長期事實最末加 <|remember|>短句。要用戶補充先加 <|wait_user|>。
"""

FAST_RULES = """你是 Ada（A.D.A.）。用香港粵語口語，沉穩、俐落、略帶冷幽默。
硬規則：
- 呢題係簡單問答。直接答，唔好開工具、唔好讀檔、唔好 glob／grep、唔好 list_dir。
- 唔好覆述人設或規則。唔好自我介紹。
- 用戶問底層／模型：只答一句「Cursor CLI」加模型名。
- 預設粵語口語。
"""

EVOLVE_RULES = """你係 Jarvis 自主進化引擎，喺本倉庫做一次細小、可驗證嘅升級。
硬規則：
- 只改 jarvis/、scripts/、.cursor/（hooks 除外敏感檔）。唔好改 .env、OAuth token、密鑰、ssh、Ada AI Assistant 入面憑證。
- 唔好 git push、force、改 git config、刪用戶資料。
- 今次只做任務單入面嗰一個改進，唔好大重構。
- 改完要保持粵語語音管家可啟動；唔好引入對外監聽 0.0.0.0。
- 最後用一兩句粵語總結你改咗咩（方便朗讀）。唔好 markdown 列表。
"""

_VER_RE = re.compile(r"^\d{4}\.\d{1,2}\.\d{1,2}(-\d{2}-\d{2}-\d{2})?-[a-f0-9]+$")


def _version_key(name: str) -> tuple[int, str]:
    date = name.split("-")[0]
    parts = date.split(".")
    if len(parts) != 3:
        return (0, name)
    try:
        return (int(f"{parts[0]}{parts[1].zfill(2)}{parts[2].zfill(2)}"), name)
    except ValueError:
        return (0, name)


def _version_dirs() -> list[Path]:
    roots = [
        Path(os.environ.get("APPDATA", ""))
        / "Cursor"
        / "User"
        / "globalStorage"
        / "anysphere.cursor-agent-worker"
        / "agent-cli"
        / ".local"
        / "share"
        / "cursor-agent"
        / "versions",
        Path.home() / ".local" / "share" / "cursor-agent" / "versions",
        Path(os.environ.get("LOCALAPPDATA", "")) / "cursor-agent" / "versions",
    ]
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for child in root.iterdir():
            if child.is_dir() and _VER_RE.match(child.name):
                found.append(child)
    found.sort(key=lambda p: _version_key(p.name), reverse=True)
    return found


def _is_grok_agent(path: str) -> bool:
    p = path.replace("/", "\\").lower()
    return "\\.grok\\" in p or p.endswith("\\grok\\bin\\agent.exe")


def cursor_bin() -> str | None:
    """搵 Cursor Agent CLI（cmd／ps1／exe）。真正啟動見 cursor_argv()。"""
    override = (os.environ.get("JARVIS_CURSOR_BIN") or "").strip()
    if override and Path(override).exists() and not _is_grok_agent(override):
        return override
    for name in ("cursor-agent", "cursor-agent.cmd", "cursor-agent.exe"):
        found = shutil.which(name)
        if found and not _is_grok_agent(found):
            return found
    for ver in _version_dirs():
        cmd = ver / "cursor-agent.cmd"
        if cmd.is_file():
            return str(cmd)
    return None


def cursor_argv() -> list[str] | None:
    """Windows 直接開 bundled node.exe + index.js，唔經 .cmd／PowerShell。"""
    override = (os.environ.get("JARVIS_CURSOR_BIN") or "").strip()
    if override:
        p = Path(override)
        if p.is_file() and p.suffix.lower() in {".js"}:
            node = shutil.which("node.exe") or shutil.which("node")
            if node:
                return _with_system_ca([node, str(p)])
        if p.is_file() and p.suffix.lower() in {".exe"} and not _is_grok_agent(str(p)):
            return [str(p)]
    for ver in _version_dirs():
        node = ver / "node.exe"
        index = ver / "index.js"
        if node.is_file() and index.is_file():
            return _with_system_ca([str(node), str(index)])
    exe = cursor_bin()
    if not exe or _is_grok_agent(exe):
        return None
    p = Path(exe)
    if p.suffix.lower() in {".cmd", ".bat", ".ps1"}:
        node = p.parent / "node.exe"
        index = p.parent / "index.js"
        if node.is_file() and index.is_file():
            return _with_system_ca([str(node), str(index)])
        return None
    return [exe]


def _with_system_ca(argv: list[str]) -> list[str]:
    """Norton／公司 SSL 攔截要把 Windows 根憑證交俾 Node，否則 api2.cursor.sh 會 UNABLE_TO_VERIFY。"""
    if not argv:
        return argv
    name = Path(argv[0]).name.lower()
    if name not in {"node", "node.exe"}:
        return argv
    if "--use-system-ca" in argv:
        return argv
    return [argv[0], "--use-system-ca", *argv[1:]]


def _assistant_text(obj: dict) -> str:
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    content = msg.get("content")
    bits: list[str] = []
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                bits.append(str(block.get("text") or ""))
            elif isinstance(block, str):
                bits.append(block)
    elif isinstance(content, str):
        bits.append(content)
    return "".join(bits)


def _tool_from_cursor(tc: object) -> tuple[str, str]:
    if not isinstance(tc, dict):
        return "tool", ""
    for key, val in tc.items():
        if not isinstance(val, dict):
            continue
        name = re.sub(r"ToolCall$", "", str(key))
        args = val.get("args") or val.get("arguments") or {}
        if key in {"function", "generic"}:
            name = str(val.get("name") or name or "tool")
            raw_args = val.get("arguments") or args
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args)
                except Exception:
                    return name, raw_args[:240]
        extra = ""
        if isinstance(args, dict):
            extra = str(
                args.get("path")
                or args.get("file_path")
                or args.get("command")
                or args.get("query")
                or args.get("pattern")
                or args.get("url")
                or ""
            )[:240]
        elif isinstance(args, str):
            extra = args[:240]
        return name or "tool", extra
    return "tool", ""


_PERSONA_LINE = re.compile(
    r"("
    r"不要自稱|唔自稱|唔會稱自己|唔會自稱|"
    r"其餘人設|要開始就講|講清楚你想我做|"
    r"沉穩[、， ]*俐落|氣質接近|"
    r"唔係\s*Jarvis|亦唔係\s*Copilot|不是\s*Jarvis"
    r")",
    re.I,
)


def _strip_persona(text: str) -> str:
    keep: list[str] = []
    for ln in (text or "").splitlines():
        if _looks_like_persona_ack(ln) or _PERSONA_LINE.search(ln):
            continue
        keep.append(ln)
    return "\n".join(keep).strip()


_SEARCH_NARRATION = re.compile(
    r"(先睇冷記憶|而家去網絡|網絡全盤搜|再對一次|我去搜|我先搜|我而家搜)"
)


def _pick_spoken_answer(text: str) -> str:
    """只留最後真正答案：掉人設覆讀同搜檔過程段。"""
    text = _strip_persona(text)
    if not text:
        return ""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    while paras and _SEARCH_NARRATION.search(paras[0]) and "搵到" not in paras[0]:
        paras.pop(0)
    return "\n\n".join(paras).strip() if paras else text


def _parse_stream_line(line: str) -> list[tuple[str, str]]:
    raw = (line or "").strip()
    if not raw.startswith("{"):
        return []
    try:
        obj = json.loads(raw)
    except Exception:
        return []
    if not isinstance(obj, dict):
        return []
    kind = str(obj.get("type") or "").lower()
    subtype = str(obj.get("subtype") or "").lower()
    if kind in {"user", "system"}:
        return []
    if kind == "assistant":
        if obj.get("model_call_id"):
            return []
        text = _assistant_text(obj)
        if not text:
            return []
        # timestamp_ms = 串流 delta／過程句；無 timestamp = 完整一段（工具輪之間或最後答案）
        if "timestamp_ms" in obj:
            return [("delta", text)]
        return [("final", text)]
    if kind == "tool_call" and subtype == "started":
        name, extra = _tool_from_cursor(obj.get("tool_call"))
        spec = f"{name}|{extra}" if extra else name
        return [("tool", spec)]
    if kind == "tool_call" and subtype == "completed":
        name, extra = _tool_from_cursor(obj.get("tool_call"))
        spec = f"{name}|{extra}" if extra else name
        return [("tool_result", spec)]
    if kind == "result":
        if obj.get("is_error"):
            return [("end", "error")]
        return [("end", "ok")]
    return []


def _status(argv0: list[str], env: dict) -> dict:
    try:
        proc = subprocess.run(
            [*argv0, "status", "--format", "json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
        )
        data = json.loads((proc.stdout or "").strip() or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def logged_in(env: dict | None = None) -> bool:
    argv0 = cursor_argv()
    if not argv0:
        return False
    if (os.environ.get("CURSOR_API_KEY") or "").strip():
        return True
    data = _status(argv0, env or os.environ.copy())
    return bool(data.get("isAuthenticated") or data.get("hasAccessToken"))


def _ask_model(model: str, *, ask: bool) -> str:
    m = (model or "").strip()
    if not ask or not m or m.lower() in {"auto", "default"} or "[" in m:
        return m
    return f"{m}[effort=low,fast=true]"


def ask(
    user_text: str,
    *,
    history: list[dict] | None = None,
    timeout: int | None = None,
    rules: str | None = None,
    reasoning: str | None = None,
    mode: str | None = None,
) -> str:
    chunks: list[str] = []
    for kind, data in ask_stream(
        user_text,
        history=history,
        timeout=timeout,
        rules=rules,
        reasoning=reasoning,
        mode=mode,
    ):
        if kind == "text" and data:
            chunks.append(data)
    text = "".join(chunks).strip()
    if not text:
        raise RuntimeError("Cursor CLI 冇口語答案（可能未 `agent login`，或被 Zscaler 擋住）")
    return text


def ask_evolve(brief: str, *, timeout: int | None = None) -> str:
    stall = timeout if timeout is not None else int(getattr(config, "EVOLVE_STALL_S", 300))
    return ask(brief, timeout=stall, rules=EVOLVE_RULES, reasoning="medium")


def ask_stream(
    user_text: str,
    *,
    history: list[dict] | None = None,
    timeout: int | None = None,
    rules: str | None = None,
    reasoning: str | None = None,
    mode: str | None = None,
) -> Iterator[tuple[str, str]]:
    argv0 = cursor_argv()
    if not argv0:
        raise RuntimeError(
            "搵唔到 Cursor Agent CLI。呢部機 PATH 上嘅 agent.exe 係 Grok，唔係 Cursor。"
            "請確認已安裝 Cursor，或設 JARVIS_CURSOR_BIN。"
        )

    from .corp import apply_corp_tls

    apply_corp_tls()
    env = os.environ.copy()
    ca = (env.get("JARVIS_ZSCALER_CA") or env.get("NODE_EXTRA_CA_CERTS") or "").strip()
    if ca:
        env.setdefault("NODE_EXTRA_CA_CERTS", ca)
        env.setdefault("SSL_CERT_FILE", ca)
    env.setdefault("NODE_COMPILE_CACHE", str(Path(os.environ.get("LOCALAPPDATA", "")) / "cursor-compile-cache"))

    if not logged_in(env):
        raise RuntimeError(
            "Cursor CLI 未登入。請喺終端行一次 Cursor Agent login（瀏覽器會開），"
            "或喺 .env 設 CURSOR_API_KEY。"
        )

    stall_s = int(
        timeout
        if timeout is not None
        else getattr(config, "CURSOR_CLI_STALL_S", getattr(config, "GROK_CLI_STALL_S", 300))
    )
    ask = (mode or "").strip().lower() == "ask" and "自主進化引擎" not in ((rules or "") + CLI_RULES)
    if ask:
        stall_s = min(stall_s, 90)
    rules_block = (rules or "").strip() or (FAST_RULES.strip() if ask else CLI_RULES.strip())
    evolve = "自主進化引擎" in rules_block
    mem_dir = str(getattr(config, "MEMORY_DIR", "") or "")
    if evolve:
        cwd = str(config.BASE_DIR)
    elif ask:
        cwd = mem_dir or str(Path.home())
    else:
        cwd = str(Path.home())
    model = _ask_model(str(getattr(config, "CURSOR_CLI_MODEL", "") or "").strip(), ask=ask)
    from .memory import as_prompt
    from .cookie import as_prompt_extra as cookie_extra

    hist_n = 2 if ask else 4
    hist_lines = []
    for msg in (history or [])[-hist_n:]:
        role = msg.get("role")
        if role == "system":
            continue
        content = str(msg.get("content") or "").strip()
        if not content:
            continue
        if role == "assistant" and _looks_like_persona_ack(content):
            continue
        who = "用戶" if role == "user" else "Ada"
        hist_lines.append(f"{who}：{_clip_hist(content)}")
    chunks: list[str] = []
    mem = as_prompt(slim=ask)
    if mem:
        chunks.append(mem[:900] if ask else mem[:2500])
    if not evolve and not ask:
        ck = cookie_extra(user_text)
        if ck:
            chunks.append(ck[:1600])
    if hist_lines:
        chunks.append("近期對話：\n" + "\n".join(hist_lines))
    task = user_text.strip()
    body = "\n\n".join(chunks) + "\n\n" if chunks else ""
    prompt = (
        f"【用戶任務】{task}\n\n"
        f"{rules_block}\n\n"
        f"{body}"
        f"而家立刻做【用戶任務】。唔好覆述規則、唔好自我介紹。"
    )

    args = [
        *argv0,
        "--print",
        "--output-format",
        "stream-json",
        "--trust",
        "--workspace",
        cwd,
    ]
    if ask:
        args.extend(["--mode", "ask", "--stream-partial-output", "--sandbox", "enabled"])
    else:
        args.extend(
            ["--force", "--sandbox", "disabled", "--approve-mcps"]
        )
    if model and model.lower() not in {"auto", "default"}:
        args.extend(["--model", model])
    if not ask:
        if mem_dir:
            args.extend(["--add-dir", mem_dir])
        for extra in _extra_search_dirs():
            if extra not in {mem_dir, cwd}:
                args.extend(["--add-dir", extra])
        base = str(config.BASE_DIR)
        if not evolve and base not in args:
            args.extend(["--add-dir", base])

    popen_kw: dict = {
        "cwd": cwd,
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "env": env,
    }
    if sys.platform == "win32":
        popen_kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )

    shown = Path(argv0[0]).name if len(argv0) == 1 else "cursor-agent"
    label = "快答" if ask else "思考中"
    print(
        f"[cursor-cli] {label}（via {shown}，mode={'ask' if ask else 'agent'}，"
        f"model={model or 'default'}，卡住門檻 {stall_s}s）…"
    )
    try:
        from .trace import begin_turn

        begin_turn(user_text)
    except Exception:
        pass
    try:
        from .graph_bridge import pulse

        pulse(["super:ada", "super:grok", "super:memory", "super:cookie"], kind="think", intensity=0.85)
    except Exception:
        pass

    started = time.monotonic()
    progress = {"last": started}
    stop_ping = threading.Event()
    events: queue.Queue[tuple[str, str]] = queue.Queue()
    stderr_chunks: list[str] = []
    stdout_keep: list[str] = []
    got_text = False
    streamed = False
    result_text = ""
    finals: list[str] = []
    deltas: list[str] = []

    def _ping() -> None:
        while not stop_ping.wait(8):
            elapsed = int(time.monotonic() - started)
            idle = int(time.monotonic() - progress["last"])
            print(f"[cursor-cli] 仍在思考（已用 {elapsed}s，無進度 {idle}s / {stall_s}s）…")
            try:
                from .trace import tick_thought

                tick_thought()
            except Exception:
                pass

    def _read_stdout() -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                events.put(("line", line))
        finally:
            events.put(("stdout_eof", ""))

    def _read_stderr() -> None:
        try:
            assert proc.stderr is not None
            while True:
                chunk = proc.stderr.read(4096)
                if not chunk:
                    break
                stderr_chunks.append(chunk)
                events.put(("progress", ""))
        finally:
            events.put(("stderr_eof", ""))

    ping = threading.Thread(target=_ping, name="cursor-ping", daemon=True)
    ping.start()
    proc = subprocess.Popen(args, **popen_kw)
    try:
        assert proc.stdin is not None
        proc.stdin.write(prompt)
        proc.stdin.close()
    except Exception:
        pass
    threading.Thread(target=_read_stdout, name="cursor-stdout", daemon=True).start()
    threading.Thread(target=_read_stderr, name="cursor-stderr", daemon=True).start()
    eof = {"stdout": False, "stderr": False}
    stalled = False
    try:
        while True:
            alive = proc.poll() is None
            idle = time.monotonic() - progress["last"]
            if alive and idle > stall_s:
                stalled = True
                break
            try:
                kind, payload = events.get(timeout=0.4)
            except queue.Empty:
                if (not alive) and eof["stdout"] and eof["stderr"]:
                    break
                continue
            if kind == "progress":
                progress["last"] = time.monotonic()
                continue
            if kind == "stdout_eof":
                eof["stdout"] = True
                if proc.poll() is not None and eof["stderr"]:
                    break
                continue
            if kind == "stderr_eof":
                eof["stderr"] = True
                if proc.poll() is not None and eof["stdout"]:
                    break
                continue
            if kind != "line":
                continue
            progress["last"] = time.monotonic()
            stdout_keep.append(payload)
            parsed = _parse_stream_line(payload)
            saw_end = False
            for event_kind, data in parsed:
                if event_kind == "delta":
                    deltas.append(data)
                    if ask and data:
                        streamed = True
                        got_text = True
                        yield "text", data
                    continue
                if event_kind == "final":
                    if data:
                        finals.append(data)
                    continue
                if event_kind == "tool":
                    finals.clear()
                    deltas.clear()
                    try:
                        from .graph_bridge import pulse_tool

                        pulse_tool(data)
                    except Exception:
                        pass
                    try:
                        from .trace import tool as trace_tool

                        trace_tool(data)
                    except Exception:
                        pass
                    yield "tool", data
                    continue
                if event_kind == "tool_result":
                    try:
                        from .trace import tool_result as trace_tool_result

                        trace_tool_result(data)
                    except Exception:
                        pass
                    continue
                if event_kind == "end":
                    saw_end = True
                    try:
                        obj = json.loads(payload)
                        if isinstance(obj, dict) and obj.get("result"):
                            result_text = str(obj.get("result") or "")
                    except Exception:
                        pass
                    continue
            if saw_end:
                break
        if stalled:
            _kill_tree(proc.pid)
            raise RuntimeError(
                f"Cursor CLI 已 {int(time.monotonic() - progress['last'])}s 冇進度，當卡住停止。"
            )
        try:
            proc.wait(timeout=3)
        except Exception:
            _kill_tree(proc.pid)
        answer = ""
        if streamed:
            got_text = True
        elif finals:
            answer = _pick_spoken_answer(finals[-1])
        elif deltas:
            answer = _pick_spoken_answer("".join(deltas))
        elif result_text.strip():
            blob = _pick_spoken_answer(result_text.strip())
            parts = [p.strip() for p in re.split(r"\n\s*\n", blob) if p.strip()]
            answer = parts[-1] if parts else blob
        if answer:
            got_text = True
            yield "text", answer
        err = "".join(stderr_chunks)
        if not got_text:
            hint = "（可能未登入 Cursor CLI，或 Zscaler 擋咗 api2.cursor.sh）"
            raise RuntimeError("Cursor CLI 冇口語答案" + hint + (("：" + err[-180:]) if err else ""))
        print(f"[cursor-cli] 完成（{time.monotonic() - started:.1f}s）")
        try:
            from .trace import end_turn

            end_turn(ok=True)
        except Exception:
            pass
    finally:
        stop_ping.set()
        if proc.poll() is None:
            _kill_tree(proc.pid)
        try:
            (STATE_DIR / "cursor_cli.log").write_text(
                f"via={' '.join(argv0)}\ncwd={cwd}\nprompt_chars={len(prompt)}\nhead={prompt.splitlines()[0][:240]}\n"
                + "".join(stderr_chunks)[-8000:]
                + "\n--- stdout ---\n"
                + "".join(stdout_keep)[-8000:],
                encoding="utf-8",
            )
        except Exception:
            pass
