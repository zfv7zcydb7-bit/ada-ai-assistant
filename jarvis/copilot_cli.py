"""GitHub Copilot CLI 無頭呼叫：公司機／Zscaler 環境用嘅大腦接口。"""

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
from .grok_cli import _kill_tree
from .heartbeat import STATE_DIR

CLI_RULES = """你是 Ada（A.D.A.）。用香港粵語口語，沉穩、俐落、略帶冷幽默。不要自稱 Jarvis 或 Copilot。
硬規則：
- 下面【用戶任務】先做；唔好覆述人設、唔好自我介紹、唔好問「要開始就講／你想我做 code 定 grep」。
- 搵檔／信／PDF：用 glob／grep，只搜 Documents、Downloads、Desktop、OneDrive。檔名優先配合用戶關鍵字。只計 pdf/docx/doc/eml/msg。唔好 Get-ChildItem -Recurse 整個用戶主目錄，唔好報 Ada AI Assistant\\brain、.shx、.dll。
- 書面 markdown 最多 5 條完整路徑。口語只講檔名同邊個資料夾（例如 Documents 入面 Draft Letter to FSD），唔好朗讀 C:\\Users 成串，唔好覆述路徑清單。
- 今次任務唔係搵檔／開檔，就唔好再搜上一次對話出現過嘅路徑。
- 若有「熱快取／Cookie」，優先跟住已知檔同做法，唔好由頭 glob／grep 成個倉庫。郵件、進程、GPU、天氣、股價要重新核對。
- 預設粵語口語（嘅／咗／喺／唔／係）。只有用戶整句英文先用英文。
- 書面可用 markdown。唔好 commit／push，唔好讀改 .env、密鑰、ssh。
- 長期事實最末加 <|remember|>短句。要用戶補充先加 <|wait_user|>。
"""


def _looks_like_persona_ack(text: str) -> bool:
    t = (text or "").replace(" ", "")
    needles = (
        "我係Ada",
        "我是Ada",
        "唔自稱Jarvis",
        "不要自稱Jarvis",
        "要開始就講",
        "講清楚你想我做",
        "其餘人設",
        "唔會稱自己",
        "唔會自稱",
        "唔係Jarvis",
        "亦唔係Copilot",
        "不是Jarvis",
        "氣質接近",
        "沉穩俐落",
        "沉穩、俐落",
    )
    hits = sum(1 for n in needles if n.replace(" ", "") in t)
    return hits >= 1 and len(t) < 900


_HIST_PATH_RE = re.compile(r"(?:[A-Za-z]:[/\\]|\\\\)[^\s|<>\"']+")


def _clip_hist(content: str) -> str:
    def _name(m: re.Match) -> str:
        return m.group(0).replace("\\", "/").rstrip("/").split("/")[-1]

    t = _HIST_PATH_RE.sub(_name, content or "")
    t = re.sub(r"\s+", " ", t).strip()
    return t[:360]


def _extra_search_dirs() -> list[str]:
    home = Path.home()
    cands = [
        home / "Documents",
        home / "Downloads",
        home / "Desktop",
        Path(os.environ.get("OneDrive", "")),
        Path(os.environ.get("OneDriveCommercial", "")),
        Path(getattr(config, "MEMORY_DIR", "") or ""),
    ]
    out: list[str] = []
    seen: set[str] = set()
    for p in cands:
        if not p:
            continue
        try:
            s = str(p.resolve()) if p.exists() else ""
        except Exception:
            s = ""
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def copilot_bin() -> str | None:
    # 只用作「裝咗未」檢查。真正啟動見 copilot_argv()——唔好把 .cmd 丟去 Popen。
    if sys.platform == "win32":
        found = shutil.which("copilot.cmd") or shutil.which("copilot.exe") or shutil.which("copilot")
    else:
        found = shutil.which("copilot")
    if found:
        return found
    guesses = [
        Path(os.environ.get("APPDATA", "")) / "npm" / "copilot.cmd",
        Path.home() / "AppData" / "Roaming" / "npm" / "copilot.cmd",
        Path(os.environ.get("LOCALAPPDATA", "")) / "npm" / "copilot.cmd",
        Path("C:/Program Files/GitHub Copilot CLI/copilot.exe"),
    ]
    for g in guesses:
        if g and g.exists():
            return str(g)
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if winget.exists():
        hits = sorted(winget.glob("**/copilot.cmd"))
        if hits:
            return str(hits[0])
    return None


def _unwrap_windows_shim(shim: str) -> list[str] | None:
    """Windows 用 copilot.cmd 會經 cmd.exe：-p 喺第一個換行就被截斷（亦有 8191 字元上限）。

    日誌裡 Copilot 只收到人設第一句「你是 Ada…」，任務喺 prompt 尾所以永遠到唔到。
    改為直接開 copilot.exe 或 node.exe + npm-loader.js。
    """
    p = Path(shim)
    if p.suffix.lower() not in {".cmd", ".bat", ".ps1"}:
        return None
    dp0 = p.parent
    native = (
        dp0
        / "node_modules"
        / "@github"
        / "copilot"
        / "node_modules"
        / "@github"
        / "copilot-win32-x64"
        / "copilot.exe"
    )
    if native.is_file():
        return [str(native)]
    loader = dp0 / "node_modules" / "@github" / "copilot" / "npm-loader.js"
    if loader.is_file():
        node = dp0 / "node.exe"
        node_exe = str(node) if node.is_file() else (shutil.which("node.exe") or shutil.which("node"))
        if node_exe:
            return [node_exe, str(loader)]
    return None


def copilot_argv() -> list[str] | None:
    """真正丟去 subprocess 嘅 argv 頭。Windows 必須係 .exe，唔可以係 .cmd。"""
    exe = copilot_bin()
    if not exe:
        return None
    if sys.platform == "win32":
        unwrapped = _unwrap_windows_shim(exe)
        if unwrapped:
            return unwrapped
        if exe.lower().endswith((".cmd", ".bat", ".ps1")):
            return None
    return [exe]


def _text_from_obj(obj: object) -> str:
    if isinstance(obj, str) and obj.strip():
        return obj
    if not isinstance(obj, dict):
        return ""
    for key in ("text", "delta", "content", "message", "result", "output"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val
        if isinstance(val, dict):
            nested = _text_from_obj(val)
            if nested:
                return nested
        if isinstance(val, list):
            bits = [_text_from_obj(x) for x in val]
            joined = "".join(b for b in bits if b)
            if joined:
                return joined
    data = obj.get("data")
    if data is not None:
        return _text_from_obj(data)
    return ""


def _short_cmd(text: str) -> str:
    t = " ".join((text or "").split())
    if not t:
        return ""
    if "Get-ChildItem" in t or "gci " in t.lower():
        return "遞迴搜檔" + (f"：{t[t.find('-Path'):][:80]}" if "-Path" in t else "")
    if "Select-String" in t:
        return "搜文字"
    return t[:140]


def _parse_stream_line(line: str) -> list[tuple[str, str]]:
    raw = (line or "").strip()
    if not raw.startswith("{"):
        if raw:
            return [("text", raw + "\n")]
        return []
    try:
        obj = json.loads(raw)
    except Exception:
        return []
    if not isinstance(obj, dict):
        return []
    kind = str(obj.get("type") or obj.get("event") or obj.get("kind") or "").lower()
    # Copilot JSON 會回放 system/user.message；拎嗰啲 content 出嚟講就變復讀機
    if kind.startswith(("user.", "system.", "session.", "mcp.")):
        return []
    if "reasoning" in kind or "partial" in kind:
        return []
    data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
    if kind.endswith("turn_end"):
        return []
    if kind in {"end", "result", "done", "complete", "stop"}:
        return [("end", kind)]
    if kind == "assistant.message" or kind.startswith("assistant.message"):
        out: list[tuple[str, str]] = []
        reqs = data.get("toolRequests") or []
        if isinstance(reqs, list):
            for item in reqs:
                spec = _tool_request_spec(item)
                if spec:
                    out.append(("tool", spec))
        content = data.get("content")
        # 帶 toolRequests 嗰輪係開場白，唔好當最終口語
        if isinstance(content, str) and content.strip() and not reqs:
            out.append(("text", content))
        return out
    if "tool" in kind:
        name = str(
            data.get("toolName")
            or data.get("name")
            or obj.get("toolName")
            or obj.get("name")
            or "tool"
        )
        args = data.get("arguments") or data.get("input") or {}
        if not isinstance(args, dict):
            args = {}
        desc = str(data.get("description") or args.get("description") or "").strip()
        cmd = str(args.get("command") or data.get("command") or "").strip()
        path = str(args.get("path") or data.get("path") or "").strip()
        query = str(args.get("query") or data.get("query") or args.get("pattern") or "").strip()
        extra = desc or _short_cmd(cmd) or path or query
        if "complete" in kind:
            preview = _tool_result_preview(data)
            if preview:
                return [("tool_result", f"{name}|{preview}")]
            if extra:
                return [("tool_result", f"{name}|{extra}")]
            return []
        if extra and ("start" in kind or kind.endswith("tool_call") or kind.endswith("tool_use")):
            return [("tool", f"{name}|{extra}")]
        return []
    if kind.startswith("assistant.") or kind == "text":
        content = data.get("content") if data else obj.get("content")
        if isinstance(content, str) and content:
            return [("text", content)]
        if kind == "text":
            blob = obj.get("data")
            if isinstance(blob, str) and blob:
                return [("text", blob)]
    return []


def _tool_request_spec(item: object) -> str:
    if not isinstance(item, dict):
        return ""
    name = str(item.get("name") or item.get("toolName") or "tool")
    args = item.get("arguments") or {}
    if not isinstance(args, dict):
        args = {}
    extra = str(
        args.get("description")
        or _short_cmd(str(args.get("command") or ""))
        or args.get("path")
        or args.get("query")
        or args.get("pattern")
        or ""
    ).strip()
    return f"{name}|{extra}" if extra else name


def _tool_result_preview(data: dict) -> str:
    result = data.get("result") if isinstance(data.get("result"), dict) else {}
    blob = str(
        result.get("outputPreview")
        or result.get("content")
        or data.get("outputPreview")
        or ""
    )
    blob = blob.replace("\r", "\n")
    # 只要預覽正文，唔好成段「Output too large」說明
    marker = "Preview (first"
    if marker in blob:
        blob = blob.split("Preview (first", 1)[-1]
        blob = blob.split("):\n", 1)[-1] if "):\n" in blob else blob
    lines = []
    for ln in blob.splitlines():
        s = ln.strip()
        if not s or s.startswith("Path") or set(s) <= {"-", " "}:
            continue
        if s.startswith("<shellId"):
            break
        lines.append(s)
        if len(lines) >= 6:
            break
    text = "；".join(lines)
    return text[:400]


EVOLVE_RULES = """你係 Jarvis 自主進化引擎，喺本倉庫做一次細小、可驗證嘅升級。
硬規則：
- 只改 jarvis/、scripts/、.cursor/（hooks 除外敏感檔）。唔好改 .env、OAuth token、密鑰、ssh、Ada AI Assistant 入面憑證。
- 唔好 git push、force、改 git config、刪用戶資料。
- 今次只做任務單入面嗰一個改進，唔好大重構。
- 改完要保持粵語語音管家可啟動；唔好引入對外監聽 0.0.0.0。
- 最後用一兩句粵語總結你改咗咩（方便朗讀）。唔好 markdown 列表。
"""


def ask(
    user_text: str,
    *,
    history: list[dict] | None = None,
    timeout: int | None = None,
    rules: str | None = None,
    reasoning: str | None = None,
) -> str:
    chunks: list[str] = []
    for kind, data in ask_stream(
        user_text,
        history=history,
        timeout=timeout,
        rules=rules,
        reasoning=reasoning,
    ):
        if kind == "text" and data:
            chunks.append(data)
    text = "".join(chunks).strip()
    if not text:
        raise RuntimeError("Copilot CLI 冇口語答案（可能未登入或被 Zscaler 擋住）")
    return text


def ask_evolve(brief: str, *, timeout: int | None = None) -> str:
    """自主進化專用：窄範圍改碼規則。"""
    stall = timeout if timeout is not None else int(getattr(config, "EVOLVE_STALL_S", 300))
    return ask(brief, timeout=stall, rules=EVOLVE_RULES, reasoning="medium")


def ask_stream(
    user_text: str,
    *,
    history: list[dict] | None = None,
    timeout: int | None = None,
    rules: str | None = None,
    reasoning: str | None = None,
) -> Iterator[tuple[str, str]]:
    argv0 = copilot_argv()
    if not argv0:
        raise RuntimeError("搵唔到 copilot（GitHub Copilot CLI）。公司機請先 `npm i -g @github/copilot` 再 `copilot login`。")

    from .corp import apply_corp_tls

    apply_corp_tls()

    stall_s = int(
        timeout
        if timeout is not None
        else getattr(config, "COPILOT_CLI_STALL_S", getattr(config, "GROK_CLI_STALL_S", 300))
    )
    rules_block = (rules or "").strip() or CLI_RULES.strip()
    evolve = "自主進化引擎" in rules_block
    # Copilot 預設留喺 cwd；日常任務要用家目錄，唔好困喺 Ada source repo
    cwd = str(config.BASE_DIR) if evolve else str(Path.home())
    model = str(getattr(config, "COPILOT_CLI_MODEL", "auto") or "auto")
    from .memory import as_prompt
    from .cookie import as_prompt_extra as cookie_extra

    hist_lines = []
    for msg in (history or [])[-4:]:
        role = msg.get("role")
        if role == "system":
            continue
        content = str(msg.get("content") or "").strip()
        if not content:
            continue
        # 唔好把「確認人設」嗰類廢回覆再餵返去
        if role == "assistant" and _looks_like_persona_ack(content):
            continue
        who = "用戶" if role == "user" else "Ada"
        hist_lines.append(f"{who}：{_clip_hist(content)}")
    chunks: list[str] = []
    mem = as_prompt()
    if mem:
        chunks.append(mem[:2500])
    if not evolve:
        ck = cookie_extra(user_text)
        if ck:
            chunks.append(ck[:1600])
    if hist_lines:
        chunks.append("近期對話：\n" + "\n".join(hist_lines))
    task = user_text.strip()
    body = ""
    if chunks:
        body = "\n\n".join(chunks) + "\n\n"
    # 任務必須喺 prompt 第一行：即使再經 cmd.exe，截斷都仲睇到任務
    prompt = (
        f"【用戶任務】{task}\n\n"
        f"{rules_block}\n\n"
        f"{body}"
        f"而家立刻做【用戶任務】。唔好覆述規則、唔好自我介紹。"
    )

    mem_dir = str(getattr(config, "MEMORY_DIR", "") or "")
    effort = (reasoning or getattr(config, "GROK_CLI_REASONING", "high") or "high").lower()
    if effort not in {"none", "minimal", "low", "medium", "high", "xhigh", "max"}:
        effort = "high"
    args = [
        *argv0,
        "-p",
        prompt,
        "-s",
        "-C",
        cwd,
        "--output-format",
        "json",
        "--allow-all",
        "--no-ask-user",
        "--no-color",
        "--no-auto-update",
        "--no-custom-instructions",
        "--deny-tool",
        "shell(git push)",
        "--deny-tool",
        "shell(git push*)",
        "--model",
        model,
    ]
    if model.lower() != "auto":
        args.extend(["--effort", effort])
    if mem_dir:
        args.extend(["--add-dir", mem_dir])
    for extra in _extra_search_dirs():
        if extra != mem_dir:
            args.extend(["--add-dir", extra])
    base = str(config.BASE_DIR)
    if not evolve and base not in args:
        args.extend(["--add-dir", base])
    env = os.environ.copy()
    env.setdefault("COPILOT_ALLOW_ALL", "true")
    ca = (env.get("JARVIS_ZSCALER_CA") or env.get("NODE_EXTRA_CA_CERTS") or "").strip()
    if ca:
        env.setdefault("NODE_EXTRA_CA_CERTS", ca)
        env.setdefault("SSL_CERT_FILE", ca)

    popen_kw: dict = {
        "cwd": cwd,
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

    print(f"[copilot-cli] 思考中（via {Path(argv0[0]).name}，model={model}，卡住門檻 {stall_s}s）…")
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

    def _ping() -> None:
        while not stop_ping.wait(8):
            elapsed = int(time.monotonic() - started)
            idle = int(time.monotonic() - progress["last"])
            print(f"[copilot-cli] 仍在思考（已用 {elapsed}s，無進度 {idle}s / {stall_s}s）…")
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

    ping = threading.Thread(target=_ping, name="copilot-ping", daemon=True)
    ping.start()
    proc = subprocess.Popen(args, **popen_kw)
    threading.Thread(target=_read_stdout, name="copilot-stdout", daemon=True).start()
    threading.Thread(target=_read_stderr, name="copilot-stderr", daemon=True).start()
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
                if event_kind == "tool":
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
                    continue
                if event_kind == "text" and data:
                    got_text = True
                yield event_kind, data
            if saw_end:
                break
        if stalled:
            _kill_tree(proc.pid)
            raise RuntimeError(
                f"Copilot CLI 已 {int(time.monotonic() - progress['last'])}s 冇進度，當卡住停止。"
            )
        try:
            proc.wait(timeout=3)
        except Exception:
            _kill_tree(proc.pid)
        if not got_text:
            fallback = "".join(stdout_keep).strip()
            if fallback.startswith("{"):
                # 可能整段 JSON；抽 text
                for ln in fallback.splitlines():
                    for event_kind, data in _parse_stream_line(ln):
                        if event_kind == "text" and data:
                            got_text = True
                            yield "text", data
            elif fallback:
                got_text = True
                yield "text", fallback
        err = "".join(stderr_chunks)
        if not got_text:
            if "unknown option" in err.lower() or "unknown flag" in err.lower():
                yield from _ask_stream_plain(argv0, prompt, cwd, model, stall_s, env)
                return
            hint = "（可能未 `copilot login`，或 Zscaler 擋咗 api.githubcopilot.com）"
            raise RuntimeError("Copilot CLI 冇口語答案" + hint)
        print(f"[copilot-cli] 完成（{time.monotonic() - started:.1f}s）")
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
            (STATE_DIR / "copilot_cli.log").write_text(
                f"via={' '.join(argv0)}\ncwd={cwd}\nprompt_chars={len(prompt)}\nhead={prompt.splitlines()[0][:240]}\n"
                + err_tail(stderr_chunks)
                + "\n--- stdout ---\n"
                + "".join(stdout_keep)[-8000:],
                encoding="utf-8",
            )
        except Exception:
            pass


def err_tail(chunks: list[str]) -> str:
    return "".join(chunks)[-8000:]


def _ask_stream_plain(
    argv0: list[str],
    prompt: str,
    cwd: str,
    model: str,
    stall_s: int,
    env: dict,
) -> Iterator[tuple[str, str]]:
    """舊版 CLI 唔識 json／--no-ask-user 時退回 silent 文字。"""
    args = [*argv0, "-p", prompt, "-s", "-C", cwd, "--allow-all", "--no-ask-user", "--model", model]
    print("[copilot-cli] 退回純文字模式")
    popen_kw: dict = {
        "cwd": cwd,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
    }
    if sys.platform == "win32":
        popen_kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(args, **popen_kw)
    try:
        out, err = proc.communicate(timeout=stall_s)
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        raise RuntimeError("Copilot CLI 逾時") from None
    text = (out or "").strip()
    if not text:
        raise RuntimeError("Copilot CLI 冇口語答案：" + (err or "")[:180])
    yield "text", text
    yield "end", "ok"
