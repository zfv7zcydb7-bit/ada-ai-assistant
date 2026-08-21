"""管家自動化：HUD 開關／添加／移除，steward 每圈讀呢份清單。"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

from . import config

_lock = threading.Lock()

BUILTIN = [
    {
        "id": "gmail",
        "kind": "builtin",
        "name": "Gmail Check",
        "detail": "定時睇未讀郵件，有新信先提醒",
        "interval_s": 1200,
        "enabled": True,
        "hidden": False,
    },
    {
        "id": "plan",
        "kind": "builtin",
        "name": "每日行程建議",
        "detail": "朝早建議今日安排",
        "interval_s": 86400,
        "hour": 8,
        "enabled": True,
        "hidden": False,
    },
    {
        "id": "browse",
        "kind": "builtin",
        "name": "瀏覽記錄",
        "detail": "記你最近睇緊邊啲頁",
        "interval_s": 1800,
        "enabled": True,
        "hidden": False,
    },
    {
        "id": "screen",
        "kind": "builtin",
        "name": "螢幕焦點",
        "detail": "記而家前景視窗，偶爾截圖",
        "interval_s": 480,
        "enabled": True,
        "hidden": False,
    },
    {
        "id": "heal",
        "kind": "builtin",
        "name": "自我修復",
        "detail": "掃語法錯誤同 crash log",
        "interval_s": 3600,
        "enabled": True,
        "hidden": False,
    },
    {
        "id": "trader",
        "kind": "builtin",
        "name": "Auto Trader 復盤",
        "detail": "美股收市後期權復盤（目標不是保證）",
        "interval_s": 0,
        "enabled": True,
        "hidden": False,
    },
    {
        "id": "evolve",
        "kind": "builtin",
        "name": "自主進化",
        "detail": "定時改 Ada 自己嘅碼；下載技能仍然要你批准",
        "interval_s": 86400,
        "enabled": True,
        "hidden": False,
    },
    {
        "id": "skill_hunt",
        "kind": "builtin",
        "name": "GitHub 技能搜尋",
        "detail": "自己去 GitHub 搵 skill／agent，只寫待批准清單，唔下載",
        "interval_s": 7 * 86400,
        "enabled": True,
        "hidden": False,
    },
]


def registry_path() -> Path:
    return Path(str(config.MEMORY_DIR)) / "automations.json"


def _defaults() -> dict:
    jobs = []
    for raw in BUILTIN:
        job = dict(raw)
        if job["id"] == "gmail":
            job["interval_s"] = float(getattr(config, "STEWARD_EMAIL_S", 1200))
            job["enabled"] = bool(getattr(config, "STEWARD_ENABLED", True))
        elif job["id"] == "plan":
            job["hour"] = int(getattr(config, "STEWARD_PLAN_HOUR", 8))
        elif job["id"] == "browse":
            job["interval_s"] = float(getattr(config, "STEWARD_BROWSE_S", 1800))
            job["enabled"] = bool(getattr(config, "BROWSE_WATCH", True))
        elif job["id"] == "screen":
            job["interval_s"] = float(getattr(config, "STEWARD_SCREEN_S", 480))
            job["enabled"] = bool(getattr(config, "SCREEN_WATCH", True))
        elif job["id"] == "heal":
            job["interval_s"] = float(getattr(config, "STEWARD_HEAL_S", 3600))
        elif job["id"] == "trader":
            job["enabled"] = bool(getattr(config, "TRADER_COACH_ENABLED", True))
        elif job["id"] == "evolve":
            job["enabled"] = bool(getattr(config, "EVOLVE_ENABLED", True))
        jobs.append(job)
    return {"jobs": jobs, "custom": []}


def _normalize(data: dict) -> dict:
    by_id = {str(j.get("id")): j for j in (data.get("jobs") or []) if isinstance(j, dict)}
    jobs = []
    for spec in BUILTIN:
        cur = dict(spec)
        old = by_id.get(spec["id"]) or {}
        for key in ("enabled", "hidden", "interval_s", "hour", "last_run"):
            if key in old:
                cur[key] = old[key]
        jobs.append(cur)
    custom = []
    for item in data.get("custom") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        custom.append(
            {
                "id": str(item.get("id")),
                "kind": "custom",
                "name": str(item.get("name") or "提醒")[:40],
                "detail": str(item.get("detail") or item.get("message") or "")[:120],
                "message": str(item.get("message") or item.get("detail") or "Ada 提醒你。")[:200],
                "interval_s": max(60.0, float(item.get("interval_s") or 3600)),
                "enabled": bool(item.get("enabled", True)),
                "hidden": False,
                "last_run": item.get("last_run") or "",
            }
        )
    return {"jobs": jobs, "custom": custom}


def load() -> dict:
    path = registry_path()
    with _lock:
        if not path.exists():
            data = _defaults()
            _write_unlocked(data)
            return data
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            data = _normalize(raw if isinstance(raw, dict) else {})
        except Exception:
            data = _defaults()
        return data


def _write_unlocked(data: dict) -> None:
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def save(data: dict) -> dict:
    data = _normalize(data)
    with _lock:
        _write_unlocked(data)
    return data


def _all_jobs(data: dict | None = None) -> list[dict]:
    data = data or load()
    return list(data.get("jobs") or []) + list(data.get("custom") or [])


def get_job(job_id: str) -> dict | None:
    jid = str(job_id or "")
    for job in _all_jobs():
        if job.get("id") == jid:
            return job
    return None


def is_enabled(job_id: str) -> bool:
    job = get_job(job_id)
    if not job:
        return False
    return bool(job.get("enabled")) and not job.get("hidden")


def interval_s(job_id: str, default: float) -> float:
    job = get_job(job_id)
    if not job:
        return float(default)
    try:
        val = float(job.get("interval_s") or default)
    except (TypeError, ValueError):
        val = float(default)
    return max(30.0, val)


def plan_hour() -> int:
    job = get_job("plan")
    try:
        hour = int((job or {}).get("hour") or getattr(config, "STEWARD_PLAN_HOUR", 8))
    except (TypeError, ValueError):
        hour = 8
    return max(0, min(23, hour))


def mark_run(job_id: str) -> None:
    data = load()
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for bucket in ("jobs", "custom"):
        for job in data.get(bucket) or []:
            if job.get("id") == job_id:
                job["last_run"] = ts
                save(data)
                return


def add_custom(name: str, message: str, interval_s_val: float) -> dict:
    data = load()
    job = {
        "id": "c-" + uuid.uuid4().hex[:10],
        "kind": "custom",
        "name": (name or "提醒").strip()[:40] or "提醒",
        "detail": (message or "").strip()[:120],
        "message": (message or name or "Ada 提醒你。").strip()[:200],
        "interval_s": max(60.0, float(interval_s_val or 3600)),
        "enabled": True,
        "hidden": False,
        "last_run": "",
    }
    data.setdefault("custom", []).append(job)
    save(data)
    return job


def snapshot() -> dict:
    from .norton import status as norton_status

    data = load()
    jobs = [j for j in _all_jobs(data) if not j.get("hidden")]
    try:
        from .skill_catalog import ui_skills, workbook_path

        skills = ui_skills()
        excel = str(workbook_path())
    except Exception:
        skills = []
        excel = ""
    try:
        norton = norton_status()
    except Exception:
        norton = {"installed": False, "connected": False, "detail": "Norton 狀態讀取失敗"}
    return {
        "jobs": jobs,
        "hidden": [j for j in (data.get("jobs") or []) if j.get("hidden")],
        "norton": norton,
        "skills": skills,
        "excel": excel,
        "path": str(registry_path()),
    }


def act(action: str, job_id: str = "", payload: dict | None = None) -> dict:
    payload = payload or {}
    action = (action or "").strip().lower()
    data = load()
    msg = ""

    if action in {"toggle", "enable", "disable"}:
        target = None
        for bucket in ("jobs", "custom"):
            for job in data.get(bucket) or []:
                if job.get("id") == job_id:
                    target = job
                    break
        if not target:
            msg = "搵唔到呢項自動化。"
        else:
            if action == "enable":
                target["enabled"] = True
                target["hidden"] = False
            elif action == "disable":
                target["enabled"] = False
            else:
                target["enabled"] = not bool(target.get("enabled"))
                if target["enabled"]:
                    target["hidden"] = False
            save(data)
            state = "已開" if target["enabled"] else "已關"
            msg = f"{target.get('name')} {state}。"

    elif action in {"remove", "delete", "hide"}:
        custom = [j for j in data.get("custom") or [] if j.get("id") != job_id]
        if len(custom) != len(data.get("custom") or []):
            data["custom"] = custom
            save(data)
            msg = "已移除呢項提醒。"
        else:
            for job in data.get("jobs") or []:
                if job.get("id") == job_id:
                    job["hidden"] = True
                    job["enabled"] = False
                    save(data)
                    msg = f"已從清單移除 {job.get('name')}。之後可以再添加返嚟。"
                    break
            else:
                msg = "搵唔到要移除嘅項目。"

    elif action in {"restore", "unhide"}:
        for job in data.get("jobs") or []:
            if job.get("id") == job_id or (not job_id and job.get("hidden")):
                if job_id and job.get("id") != job_id:
                    continue
                job["hidden"] = False
                job["enabled"] = True
                save(data)
                msg = f"已加返 {job.get('name')}。"
                if job_id:
                    break
        if not msg:
            msg = "冇隱藏咗嘅內建項目。"

    elif action in {"add", "add_custom"}:
        name = str(payload.get("name") or payload.get("title") or "").strip()
        message = str(payload.get("message") or payload.get("detail") or name).strip()
        minutes = payload.get("minutes")
        seconds = payload.get("interval_s")
        try:
            interval = float(seconds) if seconds else float(minutes or 60) * 60.0
        except (TypeError, ValueError):
            interval = 3600.0
        if not name:
            msg = "請填提醒名稱。"
        else:
            job = add_custom(name, message, interval)
            msg = f"已添加「{job['name']}」，每 {max(1, int(job['interval_s'] // 60))} 分鐘提醒。"
            data = load()

    elif action in {"set_interval", "interval"}:
        try:
            minutes = float(payload.get("minutes") or 0)
            seconds = float(payload.get("interval_s") or 0)
            val = seconds if seconds else minutes * 60.0
        except (TypeError, ValueError):
            val = 0
        if val < 30:
            msg = "間隔太短。"
        else:
            for bucket in ("jobs", "custom"):
                for job in data.get(bucket) or []:
                    if job.get("id") == job_id:
                        job["interval_s"] = val
                        if payload.get("hour") not in (None, ""):
                            try:
                                job["hour"] = int(payload.get("hour"))
                            except (TypeError, ValueError):
                                pass
                        save(data)
                        msg = f"{job.get('name')} 間隔已改。"
                        break
            if not msg:
                msg = "搵唔到呢項自動化。"

    elif action in {"open_excel", "excel"}:
        from .actions import open_path
        from .skill_catalog import ensure_workbook, workbook_path

        ensure_workbook()
        open_path(workbook_path())
        msg = f"已打開 {workbook_path().name}。"

    elif action in {"discover", "hunt"}:
        from .skill_catalog import discover

        n, spoken = discover()
        msg = spoken
        data = load()

    elif action in {"approve", "reject"}:
        from .skill_catalog import decide

        ok, spoken = decide(job_id or str(payload.get("skill_id") or ""), approve=(action == "approve"))
        msg = spoken
        _ = ok

    else:
        msg = "唔支援呢個自動化動作。"

    snap = snapshot()
    snap["ok"] = True
    snap["message"] = msg
    return snap


# 語音
_TOGGLE_RE = re.compile(
    r"(?P<op>開|關|停|啟用|停用|打開|關閉|enable|disable|on|off)"
    r".{0,10}"
    r"(?P<what>gmail\s*check|gmail.{0,6}(提醒|檢查|自動|check)|"
    r"每日行程|行程建議|瀏覽記錄|螢幕焦點|自我修復|"
    r"trader|復盤|自主進化|技能搜尋|自動化)",
    re.I,
)
_ADD_RE = re.compile(
    r"(加|新增|添加).{0,6}(提醒|自動化)",
    re.I,
)
_LIST_RE = re.compile(
    r"(自動化|管家提醒|gmail\s*check).{0,6}(清單|列表|狀態)|"
    r"(有邊啲|有哪些).{0,6}(自動化|提醒)",
    re.I,
)
_JOB_ALIAS = {
    "gmail": ("gmail",),
    "plan": ("行程", "每日"),
    "browse": ("瀏覽",),
    "screen": ("螢幕", "屏幕"),
    "heal": ("修復",),
    "trader": ("trader", "復盤"),
    "evolve": ("進化",),
    "skill_hunt": ("技能搜", "技能搜尋"),
}


def wants_automations(text: str) -> bool:
    t = text or ""
    if _TOGGLE_RE.search(t) or _ADD_RE.search(t) or _LIST_RE.search(t):
        return True
    if re.search(r"(移除|刪除).{0,8}(提醒|自動化)", t):
        return True
    return False


def _parse_minutes(text: str) -> float:
    m = re.search(r"每\s*(\d+(?:\.\d+)?)\s*(秒|分鐘|分钟|分|小時|小时|鐘|小时)", text)
    if not m:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(秒|分鐘|分钟|分|小時|小时|鐘)", text)
    if not m:
        return 60.0
    n = float(m.group(1))
    unit = m.group(2)
    if "秒" in unit:
        return max(1.0, n / 60.0)
    if "時" in unit or "鐘" in unit and "分" not in unit:
        return n * 60.0
    return n


def try_automations(text: str):
    from .tools import ToolResult

    t = (text or "").strip()
    if not wants_automations(t):
        return None
    if _LIST_RE.search(t):
        on = [j["name"] for j in _all_jobs() if j.get("enabled") and not j.get("hidden")]
        return ToolResult("而家開住：" + "、".join(on[:8]) + "。可以喺圖譜「自動化」分頁開關。")
    m = _TOGGLE_RE.search(t)
    if m:
        what = (m.group("what") or "").lower()
        op = (m.group("op") or "")
        enable = op in {"開", "啟用", "打開", "enable", "on"} and op not in {"關", "停", "停用", "關閉"}
        if re.search(r"關|停|disable|off", op):
            enable = False
        if "gmail" in what:
            jid = "gmail"
        else:
            jid = ""
            for key, aliases in _JOB_ALIAS.items():
                if any(a.lower() in what for a in aliases):
                    jid = key
                    break
        if not jid:
            return ToolResult("講明要開關邊一項，例如「關閉 Gmail Check」。")
        snap = act("enable" if enable else "disable", jid)
        return ToolResult(snap.get("message") or "已更新。")
    if _ADD_RE.search(t):
        name_m = re.search(r"(提醒|自動化)[：:\s]*(.+)$", t)
        name = (name_m.group(2) if name_m else "提醒").strip()
        name = re.sub(r"每.+", "", name).strip() or "提醒"
        minutes = _parse_minutes(t)
        job = add_custom(name, name, minutes * 60.0)
        return ToolResult(
            f"已加「{job['name']}」，每 {max(1, int(job['interval_s'] // 60))} 分鐘提醒。圖譜「自動化」分頁可以關或者刪。"
        )
    rm = re.search(r"(移除|刪除).{0,4}(提醒|自動化)?\s*[「\"']?([^」\"']+)[」\"']?", t)
    if rm:
        needle = (rm.group(3) or "").strip()
        data = load()
        for job in data.get("custom") or []:
            if needle and needle in str(job.get("name") or ""):
                act("remove", job["id"])
                return ToolResult(f"已移除「{job['name']}」。")
        return ToolResult("搵唔到呢項自訂提醒。")
    return ToolResult("自動化可以喺圖譜左邊「自動化」分頁開關或者添加。")
