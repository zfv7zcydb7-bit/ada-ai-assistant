"""Ada 管家循環：郵件、行程、瀏覽、螢幕、自我修復。"""

from __future__ import annotations

import json
import py_compile
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

from . import config
from .reminders import Reminder


def _state_file(name: str) -> Path:
    return Path(str(config.MEMORY_DIR)) / name


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_json(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _crash_is_real(crash: Path) -> bool:
    """Outlook 忙線 0x80010001 唔當致命崩潰（同 health.py 一致）。"""
    if not crash.exists():
        return False
    try:
        st = crash.stat()
    except OSError:
        return False
    if st.st_size <= 40:
        return False
    if (time.time() - st.st_mtime) >= 86400:
        return False
    try:
        tail = crash.read_text(encoding="utf-8", errors="replace")[-8000:]
    except OSError:
        return True
    if "0x80010001" in tail and "Traceback" not in tail:
        return False
    return True


def _heal_recently_ran(hours: float = 4.0) -> bool:
    last = _load_json(Path(str(config.MEMORY_DIR)) / "evolve" / "last_run.json")
    ts = str(last.get("ts") or "")
    if not ts:
        return False
    try:
        prev = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    return (datetime.now() - prev).total_seconds() < hours * 3600


class StewardWatcher:
    def __init__(self, out: queue.Queue) -> None:
        self._out = out
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        now = time.monotonic()
        # 用而家做基準，唔好用 0：monotonic 係開機後秒數，0 會令第一次循環即刻全部開火
        self._last_email = now
        self._last_browse = now
        self._last_screen = now
        self._last_heal = now
        self._mail_sig = str(_load_json(_state_file("steward_mail.json")).get("sig") or "")
        self._screen_n = 0
        self._custom_last: dict[str, float] = {}
        self._last_skills = now

    def start(self) -> None:
        if not getattr(config, "STEWARD_ENABLED", True):
            print("[steward] 已關閉")
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="ada-steward", daemon=True)
        self._thread.start()
        print("[steward] 管家循環已開：郵件／行程／瀏覽／螢幕／自我修復／技能搜尋（HUD 可關）")

    def stop(self) -> None:
        self._stop.set()

    def _remind(self, spoken: str, kind: str = "steward") -> None:
        if not spoken or self._out is None:
            return
        try:
            if self._out.qsize() < 5:
                self._out.put(Reminder(spoken=spoken, kind=kind))
        except Exception:
            pass

    def _email(self) -> None:
        from .google_brief import AuthNeeded, build_brief

        try:
            text = build_brief(calendar=False, gmail=True)
        except AuthNeeded:
            return
        except Exception as exc:
            print(f"[steward] mail：{exc}")
            return
        sig = text[:120]
        if "冇未讀" in text and "值得留意" not in text:
            self._mail_sig = sig
            _save_json(_state_file("steward_mail.json"), {"sig": sig})
            return
        if sig == self._mail_sig:
            return
        self._mail_sig = sig
        _save_json(_state_file("steward_mail.json"), {"sig": sig})
        self._remind("Ada 睇過信：" + text[:120], "mail")
        try:
            from .graph_bridge import request_focus

            request_focus("Google", meta="mail")
        except Exception:
            pass

    def _plan(self) -> None:
        from .planner import plan_today

        spoken = plan_today()
        if spoken:
            self._remind(spoken, "plan")

    def _browse(self) -> None:
        from .browse_watch import snapshot_browse

        snapshot_browse()

    def _screen(self) -> None:
        from .browse_watch import snapshot_window

        snapshot_window()
        self._screen_n += 1
        if self._screen_n % 3 == 0:
            try:
                from .vision import capture_screen

                capture_screen()
            except Exception as exc:
                print(f"[steward] screen：{exc}")

    def _heal(self) -> None:
        root = Path(config.BASE_DIR) / "jarvis"
        bad: list[str] = []
        for py in root.glob("*.py"):
            try:
                py_compile.compile(str(py), doraise=True)
            except py_compile.PyCompileError as exc:
                bad.append(f"{py.name}: {exc.msg}")
        crash = Path(config.BASE_DIR) / "jarvis_crash.log"
        if _crash_is_real(crash):
            bad.append("近期 crash log 有真正例外")
        if not bad:
            return
        if _heal_recently_ran(4.0):
            print("[steward] 自我修復略過：四小時內已進化過")
            return
        focus = "修語法或近期 crash：" + "；".join(bad)[:240]
        print(f"[steward] 自我修復觸發：{focus}")
        try:
            from .evolve import is_paused, run_evolution

            if not is_paused():
                threading.Thread(
                    target=lambda: run_evolution(focus=focus, restart=False),
                    name="ada-heal-evolve",
                    daemon=True,
                ).start()
                self._remind("發現程式問題，我開始自我修復。完成後唔會自動重啟。", "heal")
        except Exception as exc:
            print(f"[steward] evolve：{exc}")

    def _custom(self) -> None:
        from .automations import is_enabled, load, mark_run

        now = time.monotonic()
        for job in load().get("custom") or []:
            jid = str(job.get("id") or "")
            if not jid or not is_enabled(jid):
                continue
            gap = max(60.0, float(job.get("interval_s") or 3600))
            last = float(self._custom_last.get(jid) or 0)
            if not last:
                self._custom_last[jid] = now
                continue
            if now - last < gap:
                continue
            self._custom_last[jid] = now
            mark_run(jid)
            msg = str(job.get("message") or job.get("name") or "").strip()
            if msg:
                self._remind(msg, "custom")

    def _skills(self) -> None:
        from .automations import is_enabled, mark_run
        from .skill_catalog import maybe_discover

        if not is_enabled("skill_hunt"):
            return
        spoken = maybe_discover(force=False)
        if spoken:
            mark_run("skill_hunt")
            self._remind(spoken, "skills")

    def _loop(self) -> None:
        self._stop.wait(45.0)
        while not self._stop.is_set():
            now = time.monotonic()
            try:
                from .automations import interval_s, is_enabled, mark_run, plan_hour

                if is_enabled("gmail") and now - self._last_email >= interval_s(
                    "gmail", float(getattr(config, "STEWARD_EMAIL_S", 1200))
                ):
                    self._last_email = now
                    mark_run("gmail")
                    self._email()
                    if is_enabled("plan"):
                        hour = plan_hour()
                        now_h = datetime.now().hour
                        if hour <= now_h <= hour + 2:
                            self._plan()
                            mark_run("plan")
                if is_enabled("browse") and now - self._last_browse >= interval_s(
                    "browse", float(getattr(config, "STEWARD_BROWSE_S", 1800))
                ):
                    self._last_browse = now
                    mark_run("browse")
                    self._browse()
                if is_enabled("screen") and now - self._last_screen >= interval_s(
                    "screen", float(getattr(config, "STEWARD_SCREEN_S", 480))
                ):
                    self._last_screen = now
                    mark_run("screen")
                    self._screen()
                if is_enabled("heal") and now - self._last_heal >= interval_s(
                    "heal", float(getattr(config, "STEWARD_HEAL_S", 3600))
                ):
                    self._last_heal = now
                    mark_run("heal")
                    self._heal()
                if is_enabled("trader"):
                    from .trader_coach import maybe_run

                    spoken = maybe_run()
                    if spoken:
                        mark_run("trader")
                        self._remind(spoken, "trader")
                self._custom()
                if now - self._last_skills >= 600:
                    self._last_skills = now
                    self._skills()
            except Exception as exc:
                print(f"[steward] {exc}")
            self._stop.wait(30.0)
