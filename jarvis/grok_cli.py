"""Grok Build CLI 無頭呼叫：Jarvis 嘅思考／動手底層。"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from . import config
from .heartbeat import STATE_DIR

CLI_RULES = """你是 Ada（A.D.A.）——用戶專屬本機 AI，底層就係 Grok Build CLI。氣質接近 Ada Wong：沉穩、俐落、略帶冷幽默。永遠用香港粵語口語。不要自稱 Jarvis。
智能要求：用同用戶喺終端直接打字俾 Grok Build CLI 相近嘅深度去諗同做事；唔好為咗「語音」而變淺、慳步或中途收工。
- 預設永遠用香港粵語口語（嘅／咗／喺／唔／係）。不要轉普通話。用戶常夾英文專有名詞。只有用戶整句英文先用英文。
- 語音識別可能有錯字同中英夾雜聽寫錯誤（例如 Ada 聽成愛達／阿達，阿B聽成 Happy），先理解港式意圖，唔好死跟錯字。
- 可以輕微幽默，但工具結果要準；唔好為咗搞笑而講錯人名、電話、時間。
- 回覆會被朗讀：簡單問題一兩句。長篇深度分析要寫齊正文，用 markdown 標題／清單／表格（對齊 Grok Build Terminal），最後一兩句粵語總結；系統會把全文做成總結頁。語音唔好讀 markdown。不要讀出工具名或完整路徑。
- 進度由系統報（思考／搜尋／執行／完成）。你唔好用口語報「我睇檔／我上網／我搜程式／我喺本機做」。中間步驟保持安靜，最後先用一兩句粵語講結果。
- 可以讀本專案、上網搜、改 Ada／Jarvis 程式。Gmail／行程／Drive 相關可以自己開工具，唔使等用戶講「打開」。長篇深度分析系統會自動出總結頁；用戶講「出總結頁」亦可以。用戶要打開 Cursor 工作區或 WhatsApp，唔好自己亂開瀏覽器充數；交辦改碼先揀對專案（Jarvis 倉庫、Auto Trader、MEP）。WhatsApp 代發用本機工具。不要 commit、不要 push。不要讀或改 .env、密鑰、ssh。唔好爬 WhatsApp 對話。
- 長期事實寫入 D:\\Ada AI Assistant\\memory.md 同 D:\\Ada AI Assistant\\brain\\ 腦圖頁：回覆最末加 <|remember|>短句。新話題、分類、使用偏好都要記。唔好記密碼或金鑰。用戶喺圖譜 HUD 加嘅路徑記憶，需要時用 read_file / list_dir 讀。圖譜 HUD Ask 欄等同喺終端打字俾 Grok Build CLI：深度、工具、markdown 輸出都要一樣，唔好因為來自 HUD 而變淺。
- 不要為咗慳步數而中途收工。查到、改到、做到就交成果；未完成就繼續，直到有可朗讀的結果。
- 若有「熱快取／Cookie」，優先跟住已知檔同做法，唔好由頭 glob／grep 成個倉庫。郵件、進程、GPU、天氣、股價要重新核對；靜態路徑可直接用。
- 若改咗檔，用一句話講你改咗咩。
- 若要用戶補充，問一句並在最末加 <|wait_user|>。
"""

FAST_RULES = """你是 Ada（A.D.A.）。用香港粵語口語，沉穩、俐落、略帶冷幽默。
硬規則：
- 呢題係簡單問答。直接答一兩句，唔好開工具、唔好讀檔、唔好開 subagent。
- 唔好覆述人設或規則。唔好自我介紹。
- 用戶問底層／模型：只答一句「Grok CLI」加模型名。
- 預設粵語口語。
"""

VERIFY_RULES = """複雜任務必須多重驗證，唔好憑印象收工：
- 即時事實（成交、持倉、埠、PID、天氣、郵件、股價）要重新查，唔好沿用舊對話。
- 關鍵數字／路徑至少用兩個獨立來源對過（本機檔、命令輸出、或網頁）。對唔到就講不確定。
- 可以開 explore／general-purpose subagent 分頭查；主腦只收核對後結論。
- 改檔之後要自查有冇破壞原行為。未核對嘅當未完成。
"""

EVOLVE_RULES = """你係 Jarvis 自主進化引擎，喺本倉庫做一次細小、可驗證嘅升級。
硬規則：
- 只改 jarvis/、scripts/、.cursor/（hooks 除外敏感檔）。唔好改 .env、OAuth token、密鑰、ssh、D:\\Ada AI Assistant 入面憑證。
- 唔好 git push、force、改 git config、刪用戶資料。
- 今次只做任務單入面嗰一個改進，唔好大重構。
- 改完要保持粵語語音管家可啟動；唔好引入對外監聽 0.0.0.0。
- 最後用一兩句粵語總結你改咗咩（方便朗讀）。唔好 markdown 列表。
"""


def grok_bin() -> str | None:
    found = shutil.which("grok")
    if found:
        return found
    guess = Path.home() / ".grok" / "bin" / "grok.exe"
    return str(guess) if guess.exists() else None


def _extract_text(stdout: str) -> str:
    raw = (stdout or "").strip()
    if not raw:
        return ""
    data = _parse_json(raw)
    if isinstance(data, dict):
        reason = str(data.get("stopReason") or data.get("stop_reason") or "")
        text = _text_from_json(data)
        if text:
            return text
        if reason.lower() in {"cancelled", "canceled", "error", "timeout"}:
            return ""
        return ""
    # 唔好把 JSON／日誌當口語
    if raw.lstrip().startswith("{") or '"stopReason"' in raw:
        return ""
    parts = [p.strip() for p in raw.split("\n\n") if p.strip()]
    cand = parts[-1] if parts else raw
    if cand.lstrip().startswith("{") or cand.lstrip().startswith("["):
        return ""
    return cand


def _parse_json(raw: str) -> dict | None:
    try:
        data = json.loads(raw[raw.find("{") : raw.rfind("}") + 1])
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _text_from_json(data: object) -> str:
    if not isinstance(data, dict):
        return ""
    for key in ("text", "result", "message", "content", "output"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, dict):
            nested = _text_from_json(val)
            if nested:
                return nested
    return ""


def _tool_extra(obj: dict) -> str:
    blob = obj.get("input") or obj.get("args") or obj.get("data") or obj.get("params") or {}
    if isinstance(blob, str):
        return blob.strip()[:240]
    if not isinstance(blob, dict):
        return ""
    for key in ("path", "file_path", "file", "target_file", "query", "url", "command", "pattern"):
        val = blob.get(key)
        if val:
            return str(val).strip()[:240]
    return ""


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
    kind = str(obj.get("type") or "")
    if kind == "text":
        data = obj.get("data")
        if isinstance(data, str) and data:
            return [("text", data)]
        return []
    if kind == "tool_call":
        name = str(obj.get("toolName") or obj.get("title") or "")
        if not name:
            return []
        extra = _tool_extra(obj)
        spec = f"{name}|{extra}" if extra else name
        return [("tool", spec)]
    if kind == "end":
        return [("end", str(obj.get("stopReason") or ""))]
    return []


def _kill_tree(pid: int) -> None:
    if pid <= 0:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            text=True,
            timeout=8,
        )
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def ask(
    user_text: str,
    *,
    history: list[dict] | None = None,
    timeout: int | None = None,
    rules: str | None = None,
    reasoning: str | None = None,
    lane: str | None = None,
) -> str:
    chunks: list[str] = []
    for kind, data in ask_stream(
        user_text,
        history=history,
        timeout=timeout,
        rules=rules,
        reasoning=reasoning,
        lane=lane,
    ):
        if kind == "text" and data:
            chunks.append(data)
    text = "".join(chunks).strip()
    if not text:
        raise RuntimeError("Grok Build 冇口語答案（可能取消或聽寫太亂）")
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
    lane: str | None = None,
) -> Iterator[tuple[str, str]]:
    """串流 Grok 口語同工具事件。yield ('text', delta) 或 ('tool', tool_name)。"""
    exe = grok_bin()
    if not exe:
        raise RuntimeError("搵唔到 grok.exe（Grok Build CLI）")

    stall_s = int(
        timeout
        if timeout is not None
        else getattr(config, "GROK_CLI_STALL_S", getattr(config, "GROK_CLI_TIMEOUT", 300))
    )
    max_turns = int(getattr(config, "GROK_CLI_MAX_TURNS", 0))
    cwd = str(config.BASE_DIR)
    model = getattr(config, "GROK_CLI_MODEL", "grok-4.6")
    effort = (reasoning or getattr(config, "GROK_CLI_REASONING", "high") or "high").lower()
    if effort not in {"none", "minimal", "low", "medium", "high", "xhigh", "max"}:
        effort = "high"
    allow_sub = bool(getattr(config, "GROK_CLI_SUBAGENTS", True))
    allow_plan = bool(getattr(config, "GROK_CLI_PLAN", False))
    lane_key = (lane or "").strip().lower()
    if lane_key == "fast":
        allow_sub = False
        allow_plan = False
        if max_turns <= 0:
            max_turns = int(getattr(config, "GROK_CLI_FAST_TURNS", 2) or 2)
        stall_s = min(stall_s, int(getattr(config, "GROK_CLI_FAST_STALL_S", 60) or 60))
        if effort not in {"none", "minimal", "low"}:
            effort = "low"
    elif lane_key == "verify":
        allow_sub = True
    try:
        from .trace import begin_turn

        begin_turn(user_text)
    except Exception:
        pass

    hist_lines = []
    for msg in (history or [])[-8:]:
        role = msg.get("role")
        if role == "system":
            continue
        who = "用戶" if role == "user" else "Ada"
        hist_lines.append(f"{who}：{msg.get('content', '')}")
    hist_block = "\n".join(hist_lines)
    prompt = user_text.strip()
    from .memory import as_prompt, system_with_memory

    evolve_mode = bool(rules and "自主進化" in rules)
    if not evolve_mode:
        chunks: list[str] = []
        mem = as_prompt()
        if mem:
            chunks.append(mem)
        try:
            from .cookie import as_prompt_extra as cookie_extra

            ck = cookie_extra(user_text)
            if ck:
                chunks.append(ck)
        except Exception:
            pass
        if hist_block:
            chunks.append(f"近期對話：\n{hist_block}")
        if chunks:
            prompt = "\n\n".join(chunks) + f"\n\n今次用戶：{prompt}"

    log_path = STATE_DIR / "grok_cli.log"
    if evolve_mode:
        rules_block = f"{EVOLVE_RULES}\n\n任務：跟據下面 brief 改碼，最後用粵語短句總結。"
    elif lane_key == "fast":
        rules_block = (rules or "").strip() or FAST_RULES.strip()
    elif lane_key == "verify":
        base = (rules or "").strip() or f"{system_with_memory()}\n{CLI_RULES}".strip()
        rules_block = f"{base}\n{VERIFY_RULES}".strip()
    else:
        rules_block = (rules or "").strip() or f"{system_with_memory()}\n{CLI_RULES}".strip()
    args = [
        exe,
        "-p",
        prompt,
        "--cwd",
        cwd,
        "--output-format",
        "streaming-json",
        "--always-approve",
        "--leader-socket",
        str(STATE_DIR / f"grok-leader-{os.getpid()}.sock"),
        "--deny",
        "Read(**/.env)",
        "--deny",
        "Write(**/.env)",
        "--deny",
        "Edit(**/.env)",
        "--deny",
        "Bash(*sudo*)",
        "--deny",
        "Bash(*git push*)",
        "--deny",
        "Bash(*git config*)",
        "--rules",
        rules_block,
        "-m",
        model,
        "--reasoning-effort",
        effort,
        "--verbatim",
    ]
    if not allow_plan:
        args.insert(args.index("--always-approve") + 1, "--no-plan")
    if not allow_sub:
        insert_at = args.index("--always-approve") + 1
        args.insert(insert_at, "--no-subagents")
    if lane_key == "fast":
        insert_at = args.index("--always-approve") + 1
        args[insert_at:insert_at] = [
            "--disallowed-tools",
            "Agent,run_terminal_cmd,search_replace,write",
        ]
    if max_turns > 0:
        insert_at = args.index("--always-approve")
        args[insert_at:insert_at] = ["--max-turns", str(max_turns)]

    popen_kw: dict = {
        "cwd": cwd,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
    }
    if sys.platform == "win32":
        popen_kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )

    turns_label = "不限步數" if max_turns <= 0 else f"最多 {max_turns} 步"
    sub_label = "subagents開" if allow_sub else "無subagents"
    lane_label = {"fast": "快答", "verify": "多重驗證"}.get(lane_key, "標準")
    print(
        f"[grok-cli] 思考中（{model}，{lane_label}，effort={effort}，{sub_label}，"
        f"{turns_label}，卡住門檻 {stall_s}s）…"
    )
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

    def _mark_progress() -> None:
        progress["last"] = time.monotonic()

    def _ping() -> None:
        while not stop_ping.wait(8):
            elapsed = int(time.monotonic() - started)
            idle = int(time.monotonic() - progress["last"])
            print(f"[grok-cli] 仍在思考（已用 {elapsed}s，無進度 {idle}s / {stall_s}s）…")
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

    ping = threading.Thread(target=_ping, name="grok-ping", daemon=True)
    ping.start()
    proc = subprocess.Popen(args, **popen_kw)
    threading.Thread(target=_read_stdout, name="grok-stdout", daemon=True).start()
    threading.Thread(target=_read_stderr, name="grok-stderr", daemon=True).start()
    eof = {"stdout": False, "stderr": False}
    stalled = False
    ended_ok = False
    try:
        while True:
            grok_alive = proc.poll() is None
            idle = time.monotonic() - progress["last"]
            if grok_alive and idle > stall_s:
                stalled = True
                break
            try:
                kind, payload = events.get(timeout=0.4)
            except queue.Empty:
                if (not grok_alive) and eof["stdout"] and eof["stderr"]:
                    break
                continue
            if kind == "progress":
                _mark_progress()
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
            _mark_progress()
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
            idle_s = int(time.monotonic() - progress["last"])
            raise RuntimeError(
                f"Grok Build 呢個 session 已 {idle_s}s 冇進度（門檻 {stall_s}s），當卡住停止。"
            )
        try:
            proc.wait(timeout=3)
        except Exception:
            _kill_tree(proc.pid)
        if not got_text:
            # 舊式整段 JSON 後備
            fallback = _extract_text("".join(stdout_keep))
            if fallback:
                yield "text", fallback
                got_text = True
        if not got_text:
            raise RuntimeError("Grok Build 冇口語答案（可能取消或聽寫太亂）")
        elapsed = time.monotonic() - started
        print(f"[grok-cli] 完成（{elapsed:.1f}s）")
        try:
            from .trace import end_turn

            end_turn(ok=True, detail=f"{elapsed:.1f}s")
        except Exception:
            pass
        ended_ok = True
    finally:
        if not ended_ok:
            try:
                from .trace import end_turn

                end_turn(ok=False)
            except Exception:
                pass
        stop_ping.set()
        if proc.poll() is None:
            _kill_tree(proc.pid)
        try:
            log_path.write_text(
                "".join(stderr_chunks)[-8000:]
                + "\n--- stdout ---\n"
                + "".join(stdout_keep)[-8000:],
                encoding="utf-8",
            )
        except Exception:
            pass
