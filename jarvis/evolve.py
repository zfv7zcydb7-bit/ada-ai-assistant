"""Jarvis 自主進化：定時收集痛點 → 分支 → Grok 改碼 → smoke → 採用／回滾。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import config
from .heartbeat import STATE_DIR, ensure_state_dir
from .reminders import Reminder

EVOLVE_RE = re.compile(
    r"("
    r"自主進化|自我進化|自動進化|自升級|口述進化|語音進化|熱載進化|"
    r"(開始|暫停|停止|取消).{0,6}(自主|自我|自動)?進化|"
    r"(上次|最近).{0,6}進化|"
    r"(?:幫我|帮我|請|请)?.{0,8}進化|"
    r"進化結果|evolve"
    r")",
    re.I,
)

BACKLOG = [
    "優化粵語語音回覆清晰度：工具結果避免內部指令口吻，用一句人話。",
    "減少誤喚醒：過濾極短／標點 ASR，唔好印一堆無意義候選。",
    "工具路由：規則類指令（例如夜間自動回覆）唔好誤判成搵聯絡人。",
    "會議提醒文案更短：來源＋時間＋標題，方便朗讀。",
    "開場白同待命提示保持極短，唔好重複自我介紹。",
]


@dataclass
class EvolveResult:
    ok: bool
    spoken: str
    branch: str = ""
    summary: str = ""
    log_path: str = ""


def evolve_dir() -> Path:
    d = Path(str(getattr(config, "EVOLVE_DIR", config.MEMORY_DIR / "evolve")))
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_path() -> Path:
    return evolve_dir() / "log.md"


def pause_path() -> Path:
    return evolve_dir() / "paused"


def lock_path() -> Path:
    return ensure_state_dir() / "evolve.lock"


def last_run_path() -> Path:
    return evolve_dir() / "last_run.json"


def wants_evolve(text: str) -> bool:
    return bool(EVOLVE_RE.search(text or ""))


def is_paused() -> bool:
    return pause_path().exists()


def set_paused(paused: bool) -> None:
    p = pause_path()
    if paused:
        p.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    elif p.exists():
        p.unlink()


def last_result_spoken() -> str:
    data = _read_last()
    if not data:
        return "未有進化紀錄。可以同我講「開始自主進化」。"
    ok = data.get("ok")
    when = data.get("ts") or "未知時間"
    spoken = data.get("spoken") or data.get("summary") or ""
    status = "成功" if ok else "失敗已回滾"
    return f"上次進化（{when}）{status}。{spoken}".strip()


def _read_last() -> dict:
    p = last_run_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_last(result: EvolveResult) -> None:
    payload = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ok": result.ok,
        "branch": result.branch,
        "summary": result.summary,
        "spoken": result.spoken,
        "log_path": result.log_path,
    }
    last_run_path().write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _append_log(result, payload["ts"])


def _append_log(result: EvolveResult, ts: str) -> None:
    lp = log_path()
    line = (
        f"## {ts}\n"
        f"- 結果：{'成功' if result.ok else '失敗／回滾'}\n"
        f"- 分支：{result.branch or '-'}\n"
        f"- 摘要：{result.summary or result.spoken}\n\n"
    )
    prev = lp.read_text(encoding="utf-8") if lp.exists() else "# Jarvis 自主進化日誌\n\n"
    lp.write_text(prev + line, encoding="utf-8")


def collect_signals() -> dict:
    crash = config.BASE_DIR / "jarvis_crash.log"
    crash_tail = ""
    if crash.exists():
        try:
            crash_tail = crash.read_text(encoding="utf-8", errors="replace")[-2500:]
        except OSError:
            pass
    mem = ""
    mem_file = Path(str(config.MEMORY_DIR)) / "memory.md"
    if mem_file.exists():
        try:
            mem = mem_file.read_text(encoding="utf-8", errors="replace")[:2000]
        except OSError:
            pass
    grok_log = ""
    gl = STATE_DIR / "grok_cli.log"
    if gl.exists():
        try:
            grok_log = gl.read_text(encoding="utf-8", errors="replace")[-1500:]
        except OSError:
            pass
    last = _read_last()
    return {
        "crash_tail": crash_tail,
        "memory": mem,
        "grok_log": grok_log,
        "last_evolve": last,
        "backlog": BACKLOG,
    }


def _extract_user_focus(text: str) -> str | None:
    """從用戶口語抽出想改進嘅重點（去掉觸發詞）。"""
    t = (text or "").strip()
    if not t:
        return None
    cleaned = EVOLVE_RE.sub(" ", t)
    cleaned = re.sub(
        r"("
        r"可不可以|你可以|請你|請|请|麻烦|麻煩|幫我|帮我|"
        r"升級|改进|改進|一下|下下|熱載|热载|唔使重啟|不用重启|"
        r"加個?功能|加一個功能|實現|实现|改一下"
        r")",
        " ",
        cleaned,
    )
    cleaned = " ".join(cleaned.split())
    if len(cleaned) < 6:
        return None
    return cleaned[:400]


def hot_reload_modules() -> tuple[bool, str]:
    """重新載入 jarvis 子模組（跳過持有硬體／主循環嘅模組）。"""
    import importlib
    import sys

    skip = {
        "jarvis.main",
        "jarvis.ears",
        "jarvis.wake",
        "jarvis.mouth",
        "jarvis.orb",
        "jarvis.graph_ui",
        "jarvis.cuda_dlls",
    }
    names = sorted(
        n
        for n in list(sys.modules)
        if n == "jarvis" or (n.startswith("jarvis.") and n not in skip)
    )
    # 葉模組先：深度愈深愈先 reload
    names.sort(key=lambda n: n.count("."), reverse=True)
    ok: list[str] = []
    failed: list[str] = []
    for name in names:
        mod = sys.modules.get(name)
        if mod is None:
            continue
        try:
            importlib.reload(mod)
            ok.append(name)
        except Exception as exc:
            failed.append(f"{name}:{exc}")
            print(f"[evolve] hot-reload {name} 失敗：{exc}")
    if failed and not ok:
        return False, "熱載失敗：" + failed[0][:80]
    msg = f"已熱載 {len(ok)} 個模組"
    if failed:
        msg += f"，{len(failed)} 個跳過失敗"
    print(f"[evolve] {msg}")
    return True, msg


def build_brief(signals: dict | None = None, *, focus: str | None = None) -> str:
    signals = signals or collect_signals()
    last = signals.get("last_evolve") or {}
    # 輪流揀 backlog，避免每次同一樣；用戶有講重點就優先
    if focus and focus.strip():
        chosen = focus.strip()
    else:
        idx = int(datetime.now().timestamp() // 3600) % len(BACKLOG)
        chosen = BACKLOG[idx]
        if last.get("summary") and chosen in str(last.get("summary")):
            chosen = BACKLOG[(idx + 1) % len(BACKLOG)]

    parts = [
        "Jarvis 自主進化任務（只做下面呢一個改進）：",
        chosen,
        "",
        "範圍：只改 jarvis/、scripts/、.cursor/。不要 commit push，不要改 .env。",
        "完成後用一兩句粵語講你改咗咩。",
    ]
    if signals.get("crash_tail"):
        parts.extend(["", "近期 crash 日誌片段（參考）：", signals["crash_tail"][:800]])
    if signals.get("memory"):
        parts.extend(["", "用戶冷記憶（參考，唔好寫入密鑰）：", str(signals["memory"])[:600]])
    return "\n".join(parts)


def _git(args: list[str], *, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(config.BASE_DIR), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def ensure_git_repo() -> bool:
    """Jarvis 目錄未有 .git 就初始化本機倉庫（唔連 remote）。"""
    git_dir = config.BASE_DIR / ".git"
    if git_dir.exists():
        return True
    try:
        _git(["init", "-b", "main"])
        # 避免沿用到 C:/ 嘅 dubious ownership 問題：標呢個目錄安全
        _git(["config", "core.autocrlf", "true"])
        _git(["add", "-A"])
        _git(["status", "--short"])
        commit = _git(
            [
                "-c",
                "user.email=jarvis@local",
                "-c",
                "user.name=Jarvis Evolve",
                "commit",
                "-m",
                "chore: initial Jarvis snapshot for autonomous evolve",
                "--allow-empty",
            ]
        )
        if commit.returncode != 0 and "nothing to commit" not in (commit.stdout + commit.stderr):
            # 可能冇 staged；再試 empty
            _git(
                [
                    "-c",
                    "user.email=jarvis@local",
                    "-c",
                    "user.name=Jarvis Evolve",
                    "commit",
                    "--allow-empty",
                    "-m",
                    "chore: initial Jarvis snapshot for autonomous evolve",
                ]
            )
        print("[evolve] 已初始化本機 git 倉庫")
        return True
    except Exception as exc:
        print(f"[evolve] git init 失敗：{exc}")
        return False


def _current_branch() -> str:
    r = _git(["rev-parse", "--abbrev-ref", "HEAD"])
    return (r.stdout or "").strip() or "main"


def _rev_parse(ref: str = "HEAD") -> str:
    r = _git(["rev-parse", ref])
    return (r.stdout or "").strip()


def _acquire_lock() -> bool:
    path = lock_path()
    try:
        if path.exists():
            age = time.time() - path.stat().st_mtime
            if age < 3600:
                return False
            path.unlink(missing_ok=True)
        path.write_text(str(os.getpid()), encoding="utf-8")
        return True
    except OSError:
        return False


def _release_lock() -> None:
    try:
        lock_path().unlink(missing_ok=True)
    except OSError:
        pass


def smoke_test() -> tuple[bool, str]:
    py = sys.executable
    modules = [
        "jarvis.config",
        "jarvis.tools",
        "jarvis.evolve",
        "jarvis.main",
        "jarvis.grok_cli",
        "jarvis.cursor_bridge",
    ]
    # py_compile 檔案
    files = [
        config.BASE_DIR / "jarvis" / "evolve.py",
        config.BASE_DIR / "jarvis" / "main.py",
        config.BASE_DIR / "jarvis" / "tools.py",
        config.BASE_DIR / "jarvis" / "grok_cli.py",
        config.BASE_DIR / "jarvis" / "cursor_bridge.py",
    ]
    existing = [str(p) for p in files if p.exists()]
    if existing:
        r = subprocess.run(
            [py, "-m", "py_compile", *existing],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(config.BASE_DIR),
        )
        if r.returncode != 0:
            return False, (r.stderr or r.stdout or "py_compile 失敗")[-500:]
    r2 = subprocess.run(
        [py, "-c", "import jarvis; import jarvis.evolve; import jarvis.tools"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(config.BASE_DIR),
        env={**os.environ, "PYTHONPATH": str(config.BASE_DIR)},
    )
    if r2.returncode != 0:
        return False, (r2.stderr or r2.stdout or "import 失敗")[-500:]
    _ = modules
    return True, "smoke ok"


def run_evolution(
    *,
    open_cursor: bool | None = None,
    restart: bool | None = None,
    focus: str | None = None,
    hot_reload: bool | None = None,
) -> EvolveResult:
    """跑一輪自主進化。"""
    if not getattr(config, "EVOLVE_ENABLED", True):
        return EvolveResult(False, "自主進化已關閉（JARVIS_EVOLVE=0）。")
    if is_paused():
        return EvolveResult(False, "自主進化已暫停。同我講「開始自主進化」就恢復。")
    if not _acquire_lock():
        return EvolveResult(False, "已有一輪進化喺度跑，稍後再試。")

    open_cursor = getattr(config, "EVOLVE_OPEN_CURSOR", True) if open_cursor is None else open_cursor
    restart = getattr(config, "EVOLVE_RESTART", False) if restart is None else restart
    hot_reload = (
        getattr(config, "EVOLVE_HOT_RELOAD", True) if hot_reload is None else hot_reload
    )
    branch = ""
    base_ref = ""
    base_branch = "main"

    try:
        if not ensure_git_repo():
            return EvolveResult(False, "未能準備 git 倉庫，進化取消。")

        signals = collect_signals()
        brief = build_brief(signals, focus=focus)
        base_branch = _current_branch()
        base_ref = _rev_parse("HEAD")
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        branch = f"evolve/{stamp}"

        # dirty worktree：先 stash 唔阻進化（只限 Jarvis）
        dirty = _git(["status", "--porcelain"])
        stashed = False
        if (dirty.stdout or "").strip():
            _git(["stash", "push", "-u", "-m", f"jarvis-evolve-autosave-{stamp}"])
            stashed = True

        created = _git(["checkout", "-b", branch])
        if created.returncode != 0:
            # 可能已喺 branch；試切
            _git(["checkout", branch])

        from .cursor_bridge import handoff_evolution

        if open_cursor:
            try:
                handoff_evolution(brief, status="開始")
            except Exception as exc:
                print(f"[evolve] cursor handoff：{exc}")

        from .brain_switch import current_provider

        provider = current_provider()
        if provider in {"cursor", "cursorcli", "cursor-cli"}:
            from .cursor_cli import ask_evolve
            evolve_label = "Cursor"
        elif provider in {"copilot", "copilotcli"}:
            from .copilot_cli import ask_evolve
            evolve_label = "Copilot"
        else:
            from .grok_cli import ask_evolve
            evolve_label = "Grok"

        print(f"[evolve] 開始 {branch}（{evolve_label}）")
        summary = ""
        try:
            summary = ask_evolve(brief)
        except Exception as exc:
            summary = f"{evolve_label} 進化失敗：{exc}"
            print(f"[evolve] {summary}")
            _git(["reset", "--hard", base_ref])
            _git(["checkout", base_branch])
            _git(["branch", "-D", branch])
            if stashed:
                _git(["stash", "pop"])
            result = EvolveResult(False, "呢輪進化失敗已回滾。", branch=branch, summary=summary)
            if open_cursor:
                try:
                    handoff_evolution(brief + f"\n\n## 結果\n失敗：{summary}", status="失敗")
                except Exception:
                    pass
            _write_last(result)
            return result

        # commit 改動
        _git(["add", "jarvis", "scripts", ".cursor"])
        commit = _git(
            [
                "-c",
                "user.email=jarvis@local",
                "-c",
                "user.name=Jarvis Evolve",
                "commit",
                "-m",
                f"evolve: {stamp} autonomous improvement",
            ]
        )
        changed = commit.returncode == 0

        ok, smoke_msg = smoke_test()
        if not ok:
            print(f"[evolve] smoke 失敗：{smoke_msg}")
            _git(["reset", "--hard", base_ref])
            _git(["checkout", base_branch])
            _git(["branch", "-D", branch])
            if stashed:
                _git(["stash", "pop"])
            result = EvolveResult(
                False,
                "呢輪進化測試唔過，已自動回滾。",
                branch=branch,
                summary=f"{summary}\nSMOKE:{smoke_msg}",
            )
            if open_cursor:
                try:
                    handoff_evolution(brief + f"\n\n## 結果\n回滾。{smoke_msg}", status="回滾")
                except Exception:
                    pass
            _write_last(result)
            return result

        # 採用：merge 返原分支
        _git(["checkout", base_branch])
        if changed:
            merge = _git(["merge", "--ff-only", branch])
            if merge.returncode != 0:
                _git(["merge", "--no-ff", branch, "-m", f"evolve: adopt {stamp}"])
        if stashed:
            _git(["stash", "pop"])

        spoken = summary.strip() or "完成一小步自主進化。"
        # 只留一句粵語
        spoken = re.split(r"(?<=[。！？!?])", spoken)[0].strip() or spoken[:80]
        if not spoken.endswith(("。", "！", "？")):
            spoken += "。"
        result = EvolveResult(True, f"完成自主進化：{spoken}", branch=branch, summary=summary)
        if open_cursor:
            try:
                handoff_evolution(brief + f"\n\n## 結果\n成功。\n{summary}", status="成功")
            except Exception:
                pass
        _write_last(result)

        if changed and hot_reload and not restart:
            ok_hot, hot_msg = hot_reload_modules()
            if ok_hot:
                result = EvolveResult(
                    True,
                    result.spoken.rstrip("。") + "。已熱載，唔使重啟。",
                    branch=branch,
                    summary=result.summary,
                    log_path=result.log_path,
                )
                _write_last(result)
            else:
                result = EvolveResult(
                    True,
                    result.spoken.rstrip("。") + f"。熱載未完全成功：{hot_msg}。可以講重開 Ada。",
                    branch=branch,
                    summary=result.summary,
                    log_path=result.log_path,
                )
                _write_last(result)
        elif restart and changed:
            _schedule_restart()
        return result
    except Exception as exc:
        print(f"[evolve] {exc}")
        try:
            if base_ref:
                _git(["reset", "--hard", base_ref])
            if base_branch:
                _git(["checkout", base_branch])
            if branch:
                _git(["branch", "-D", branch])
        except Exception:
            pass
        result = EvolveResult(False, "呢輪進化出錯已盡量回滾。", branch=branch, summary=str(exc))
        _write_last(result)
        return result
    finally:
        _release_lock()


def _schedule_restart() -> None:
    script = config.BASE_DIR / "scripts" / "start_jarvis.ps1"
    if not script.exists():
        return
    try:
        subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Restart",
            ],
            cwd=str(config.BASE_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print("[evolve] 已安排重啟 Jarvis")
    except Exception as exc:
        print(f"[evolve] 重啟失敗：{exc}")


_START_EVOLVE_RE = re.compile(
    r"("
    r"(開始|恢復|啟動|开啟|开启).{0,10}(自主|自我|自動)?進化|"
    r"(自主|自我|自動|口述|語音|热载|熱載)?進化\s*(一下|下)|"
    r"可不可以.{0,16}(自主|自我|自動)?進化|"
    r"(?:幫我|帮我).{0,20}進化|"
    r"進化[:：].{4,}|"
    r"(升級|改進|改进).{0,8}(一下|下)|"
    r"\bevolve\b"
    r")",
    re.I,
)
_LAST_EVOLVE_RE = re.compile(
    r"("
    r"(上次|最近).{0,10}(進化|evolve)|"
    r"進化\s*(結果|紀錄|記錄|日志|日誌)|"
    r"(進化|evolve)\s*(結果|status)"
    r")",
    re.I,
)


def try_evolve(text: str):
    """語音／文字本機指令。"""
    from .tools import ToolResult

    t = text or ""
    if not wants_evolve(t):
        return None
    if re.search(r"(暫停|停止|取消)", t) and re.search(r"進化|evolve", t, re.I):
        set_paused(True)
        return ToolResult("好，已暫停自主進化。想再開就講「開始自主進化」。")
    # 「上次進化結果」要夠具體；唔好因為「Gmail 結果」誤中
    if _LAST_EVOLVE_RE.search(t):
        return ToolResult(last_result_spoken())
    if _START_EVOLVE_RE.search(t):
        set_paused(False)
        focus = _extract_user_focus(t)
        want_hot = bool(
            re.search(r"熱載|热载|唔使重啟|不用重启|唔好重啟|不要重启", t, re.I)
        ) or getattr(config, "EVOLVE_HOT_RELOAD", True)

        def _bg(user_focus: str | None = focus, do_hot: bool = want_hot):
            result = run_evolution(
                focus=user_focus,
                restart=False if do_hot else None,
                hot_reload=do_hot,
            )
            print(f"[evolve] {result.spoken}")

        threading.Thread(target=_bg, name="jarvis-evolve-once", daemon=True).start()
        if focus:
            return ToolResult(
                "好，跟你講嘅重點進化，改完會熱載，唔使重啟。完成後可以問「上次進化結果」。"
            )
        return ToolResult(
            "好，開始自主進化，改完會熱載。完成後可以問「上次進化結果」。"
        )
    # 淨講自主進化 → 狀態
    paused = "已暫停" if is_paused() else "開啟緊"
    enabled = "允許" if getattr(config, "EVOLVE_ENABLED", True) else "環境關閉"
    return ToolResult(f"自主進化而家{paused}（設定{enabled}）。可以講開始、暫停，或者問上次進化結果。")


class EvolveWatcher:
    """背景等到指定鐘點跑進化。"""

    def __init__(self, out=None) -> None:
        self._out = out
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = time.monotonic()

    def start(self) -> None:
        if not getattr(config, "EVOLVE_ENABLED", True):
            print("[evolve] 已停用（JARVIS_EVOLVE=0）")
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-evolve", daemon=True)
        self._thread.start()
        print(
            f"[evolve] 排程：每日 {getattr(config, 'EVOLVE_HOUR', 3):02d}:"
            f"{getattr(config, 'EVOLVE_MINUTE', 30):02d}（開機後 "
            f"{getattr(config, 'EVOLVE_BOOT_DELAY_S', 900):.0f}s 先准跑）"
        )

    def stop(self) -> None:
        self._stop.set()

    def _due(self) -> bool:
        try:
            from .automations import is_enabled

            if not is_enabled("evolve"):
                return False
        except Exception:
            pass
        if is_paused():
            return False
        if time.monotonic() - self._started < float(getattr(config, "EVOLVE_BOOT_DELAY_S", 900)):
            return False
        last = _read_last()
        interval_h = float(getattr(config, "EVOLVE_INTERVAL_H", 24))
        if last.get("ts"):
            try:
                prev = datetime.strptime(last["ts"], "%Y-%m-%d %H:%M:%S")
                if (datetime.now() - prev).total_seconds() < interval_h * 3600:
                    return False
            except ValueError:
                pass
        now = datetime.now()
        hour = int(getattr(config, "EVOLVE_HOUR", 3))
        minute = int(getattr(config, "EVOLVE_MINUTE", 30))
        # 到達鐘點後 10 分鐘窗口
        if now.hour != hour:
            return False
        return minute <= now.minute < minute + 10

    def _loop(self) -> None:
        self._stop.wait(60.0)
        while not self._stop.is_set():
            try:
                if self._due() and _acquire_lock():
                    # 立即釋放，交俾 run_evolution 自己攞鎖
                    _release_lock()
                    result = run_evolution()
                    print(f"[evolve] {result.spoken}")
                    if self._out is not None and result.spoken:
                        try:
                            if self._out.qsize() < 4:
                                self._out.put(Reminder(spoken=result.spoken, kind="evolve"))
                        except Exception:
                            pass
                    # 避免同一窗口重跑
                    self._stop.wait(700.0)
            except Exception as exc:
                print(f"[evolve] watcher：{exc}")
            self._stop.wait(60.0)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--status" in args:
        print(last_result_spoken())
        return 0
    if "--pause" in args:
        set_paused(True)
        print("paused")
        return 0
    if "--resume" in args:
        set_paused(False)
        print("resumed")
        return 0
    result = run_evolution(open_cursor="--no-cursor" not in args)
    print(result.spoken)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
