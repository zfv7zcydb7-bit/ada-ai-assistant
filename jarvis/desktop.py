"""桌面電腦操控：短時逐幀睇畫面，再控制滑鼠／鍵盤。要明確准許。"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import config

ALLOW_RE = re.compile(
    r"准許(?:操作)?(?:屏幕|螢幕|桌面)|准許控制(?:滑鼠|鼠标|鼠標)|允许(?:操作)?(?:屏幕|桌面)|"
    r"准許操控桌面",
    re.I,
)
REVOKE_RE = re.compile(
    r"取消(?:操作)?(?:屏幕|螢幕|桌面)|取消控制(?:滑鼠|鼠标|鼠標)|唔准(?:操作)?屏幕|"
    r"停止操作屏幕|停(?:止)?操控桌面",
    re.I,
)
CONTROL_RE = re.compile(
    r"("
    r"操作屏幕|操控桌面|控制(?:滑鼠|鼠标|鼠標)|用(?:滑鼠|鼠标|鼠標)|"
    r"幫我(?:撳|點擊|点击|click)|帮我(?:点|点击)|"
    r"喺(?:螢幕|屏幕|畫面).{0,16}(?:撳|點擊|点击|click)|"
    r"computer\s*use|desktop\s*control"
    r")",
    re.I,
)
WATCH_RE = re.compile(
    r"("
    r"串流.{0,12}(?:螢幕|屏幕|畫面|画面)|"
    r"(?:持續|一直|實時|实时)(?:睇|看).{0,8}(?:螢幕|屏幕|畫面|画面)|"
    r"live\s*screen|stream(?:ing)?\s*(?:the\s+)?screen|"
    r"邊做邊睇(?:螢幕|屏幕|畫面)"
    r")",
    re.I,
)
GAME_RE = re.compile(
    r"("
    r"(?:幫我|帮我)?(?:打機|打遊戲|打游戏|玩遊戲|玩游戏)|"
    r"遊戲協助|游戏协助|game\s*assist|play\s*(?:the\s+)?game|"
    r"自動打機|自动打机|代打|代玩"
    r")",
    re.I,
)
STOP_GAME_RE = re.compile(
    r"("
    r"停(?:止)?打機|停止打遊戲|停止打游戏|唔好再打|不要再打|"
    r"停(?:止)?遊戲協助|stop\s*game"
    r")",
    re.I,
)

ALLOW_FILE = Path(str(config.MEMORY_DIR)) / "desktop_allow.json"
ABORT_FILE = Path(str(config.MEMORY_DIR)) / "desktop_abort"
_game_thread = None
_game_lock = __import__("threading").Lock()
SKIP_TITLE = (
    "password",
    "1password",
    "bitwarden",
    "lastpass",
    "keepass",
    "credential",
    "sign in",
    "signin",
    "登入",
    "登录",
    "密碼",
    "密码",
    "銀行",
    "银行",
    "hsbc",
    "hang seng",
    "paypal",
    "alipay",
    "user account control",
)

_DPI_READY = False


@dataclass
class Frame:
    path: Path
    left: int
    top: int
    width: int
    height: int
    win: str


def wants_desktop(text: str) -> bool:
    if not getattr(config, "DESKTOP_ENABLED", True):
        return False
    t = text or ""
    return bool(
        ALLOW_RE.search(t)
        or REVOKE_RE.search(t)
        or CONTROL_RE.search(t)
        or WATCH_RE.search(t)
        or GAME_RE.search(t)
        or STOP_GAME_RE.search(t)
    )


def _allowed() -> bool:
    if not ALLOW_FILE.exists():
        return False
    try:
        data = json.loads(ALLOW_FILE.read_text(encoding="utf-8"))
        return bool(data.get("allow"))
    except Exception:
        return False


def _set_allow(val: bool) -> None:
    ALLOW_FILE.parent.mkdir(parents=True, exist_ok=True)
    ALLOW_FILE.write_text(
        json.dumps({"allow": val}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _aborting() -> bool:
    return ABORT_FILE.exists()


def _clear_abort() -> None:
    try:
        ABORT_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def _request_abort() -> None:
    try:
        ABORT_FILE.parent.mkdir(parents=True, exist_ok=True)
        ABORT_FILE.write_text("1", encoding="utf-8")
    except Exception:
        pass


def _dpi_aware() -> None:
    global _DPI_READY
    if _DPI_READY:
        return
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
    _DPI_READY = True


def _shot_dir() -> Path:
    d = Path(str(config.MEMORY_DIR)) / "screens" / "desktop"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _foreground() -> str:
    try:
        from .browse_watch import foreground_window

        return foreground_window() or ""
    except Exception:
        return ""


def _sensitive(win: str) -> bool:
    low = (win or "").lower()
    return any(s in low for s in SKIP_TITLE)


def _draw_grid(img):
    from PIL import ImageDraw

    im = img.convert("RGB")
    w, h = im.size
    draw = ImageDraw.Draw(im)
    for i in range(1, 10):
        x = int(w * i / 10)
        y = int(h * i / 10)
        draw.line([(x, 0), (x, h)], fill=(40, 180, 220), width=1)
        draw.line([(0, y), (w, y)], fill=(40, 180, 220), width=1)
        label = f"{i / 10:.1f}"
        draw.text((x + 3, 3), label, fill=(220, 60, 60))
        draw.text((3, y + 3), label, fill=(220, 60, 60))
    return im


def capture_frame() -> Frame:
    _dpi_aware()
    from PIL import Image

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = _shot_dir() / f"desk-{stamp}.png"
    win = _foreground()
    errors: list[str] = []

    try:
        import mss

        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            left, top = int(mon.get("left", 0)), int(mon.get("top", 0))
            width, height = int(mon.get("width") or raw.size[0]), int(mon.get("height") or raw.size[1])
            img.thumbnail((1280, 720))
            _draw_grid(img).save(path, "PNG")
            return Frame(path, left, top, width, height, win)
    except Exception as exc:
        errors.append(f"mss:{exc}")

    try:
        from PIL import ImageGrab

        img = ImageGrab.grab()
        width, height = img.size
        img.thumbnail((1280, 720))
        _draw_grid(img).save(path, "PNG")
        return Frame(path, 0, 0, width, height, win)
    except Exception as extra:
        errors.append(f"PIL:{extra}")
        raise RuntimeError("截圖失敗：" + "；".join(errors[:2])) from extra


def _user32():
    import ctypes

    return ctypes.windll.user32


def _click(frame: Frame, nx: float, ny: float, *, double: bool = False, right: bool = False) -> None:
    _dpi_aware()
    nx = min(1.0, max(0.0, float(nx)))
    ny = min(1.0, max(0.0, float(ny)))
    x = int(frame.left + nx * frame.width)
    y = int(frame.top + ny * frame.height)
    user32 = _user32()
    user32.SetCursorPos(x, y)
    time.sleep(0.05)
    down, up = (0x0008, 0x0010) if right else (0x0002, 0x0004)
    times = 2 if double else 1
    for _ in range(times):
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.04)
        user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.08)
    print(f"[desktop] {'right ' if right else ''}{'double ' if double else ''}click {nx:.2f},{ny:.2f} → {x},{y}")


def _scroll(dy: float) -> None:
    notches = int(round(float(dy)))
    if notches == 0 and dy:
        notches = 1 if dy > 0 else -1
    notches = max(-8, min(8, notches))
    _user32().mouse_event(0x0800, 0, 0, notches * 120, 0)
    print(f"[desktop] scroll {notches}")


def _tap_vk(vk: int) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    KEYEVENTF_KEYUP = 0x0002

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _I(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _I)]

    down = INPUT(type=1, ki=KEYBDINPUT(vk, 0, 0, 0, None))
    up = INPUT(type=1, ki=KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, None))
    user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
    time.sleep(0.03)
    user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))


def _type_text(text: str) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_KEYUP = 0x0002

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _I(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _I)]

    for ch in (text or "")[:400]:
        code = ord(ch)
        down = INPUT(type=1, ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, None))
        up = INPUT(type=1, ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None))
        user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
        user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))
        time.sleep(0.012)
    print(f"[desktop] type {len(text or '')} chars")


_VK = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "play": 0xB3,
    "pause": 0xB3,
    "w": 0x57,
    "a": 0x41,
    "s": 0x53,
    "d": 0x44,
    "q": 0x51,
    "e": 0x45,
    "r": 0x52,
    "f": 0x46,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "1": 0x31,
    "2": 0x32,
    "3": 0x33,
    "4": 0x34,
}


def _key_event(vk: int, *, up: bool = False) -> None:
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    KEYEVENTF_KEYUP = 0x0002

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _I(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _I)]

    flags = KEYEVENTF_KEYUP if up else 0
    inp = INPUT(type=1, ki=KEYBDINPUT(vk, 0, flags, 0, None))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _press_key(name: str) -> None:
    vk = _VK.get((name or "").strip().lower())
    if vk is None and len(name or "") == 1:
        vk = _VK.get(name.lower())
    if vk is None:
        raise ValueError(f"唔識嘅掣：{name}")
    _tap_vk(vk)
    print(f"[desktop] key {name}")


def _hold_key(name: str, ms: int = 200) -> None:
    vk = _VK.get((name or "").strip().lower())
    if vk is None:
        raise ValueError(f"唔識嘅掣：{name}")
    _key_event(vk, up=False)
    time.sleep(max(0.05, min(1.5, ms / 1000)))
    _key_event(vk, up=True)
    print(f"[desktop] hold {name} {ms}ms")


def _extract_json(text: str) -> dict | None:
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?", "", raw.strip(), flags=re.I)
    raw = re.sub(r"```$", "", raw.strip())
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start : end + 1])
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _decide_xai(frame: Frame, task: str, history: str, *, game: bool = False) -> dict | None:
    key = (config.XAI_API_KEY or "").strip()
    if not key or key.startswith("xai-your-"):
        return None
    try:
        import base64
        import urllib.request

        b64 = base64.b64encode(frame.path.read_bytes()).decode("ascii")
        payload = {
            "model": getattr(config, "GROK_MODEL", "grok-4.6"),
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": _action_prompt(task, frame, history, game=game),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{b64}"},
                        },
                    ],
                }
            ],
            "max_tokens": 120 if game else 160,
        }
        req = urllib.request.Request(
            f"{config.XAI_BASE_URL.rstrip('/')}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=35 if game else 45) as resp:
            data = json.loads(resp.read().decode())
        text = (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
        return _extract_json(text)
    except Exception as exc:
        print(f"[desktop] xAI：{exc}")
        return None


def _action_prompt(task: str, frame: Frame, history: str, *, game: bool = False) -> str:
    base = (
        "你係桌面操作規劃器。圖有 0.1 格線，x 向右、y 向下，座標 0 到 1。\n"
        f"任務：{(task or '')[:240]}\n"
        f"前景視窗：{frame.win or '未知'}\n"
        f"已做：{history or '無'}\n"
        "只輸出一行 JSON，不要 markdown。擇一：\n"
        '{"action":"click","x":0.42,"y":0.61,"speak":"一句粵語"}\n'
        '{"action":"double","x":0.5,"y":0.5,"speak":""}\n'
        '{"action":"right","x":0.5,"y":0.5,"speak":""}\n'
        '{"action":"type","text":"要打嘅字","speak":""}\n'
        '{"action":"key","key":"space|enter|tab|esc|w|a|s|d|shift|up|down|left|right","speak":""}\n'
        '{"action":"hold","key":"w","ms":300,"speak":""}\n'
        '{"action":"scroll","dy":-3,"speak":""}\n'
        '{"action":"wait","ms":400,"speak":""}\n'
        '{"action":"done","speak":"完成一句粵語"}\n'
        '{"action":"need_user","speak":"問用戶一句"}\n'
        '{"action":"fail","speak":"做唔到原因"}\n'
    )
    if game:
        return (
            base
            + "而家係打機協助：優先用 key／hold／click 推進遊戲，唔好 need_user 除非真係卡關。"
            "唔好撳密碼欄、銀行、登入頁。每步只做一個動作，要快。"
        )
    return (
        base
        + "唔好撳密碼欄、銀行、登入頁。睇唔準就 need_user。scroll 嘅 dy 正數向上、負數向下，-3 到 3。"
    )


def _decide_grok(frame: Frame, task: str, history: str, *, game: bool = False) -> dict | None:
    try:
        from .grok_cli import ask
    except Exception:
        return None
    prompt = (
        _action_prompt(task, frame, history, game=game)
        + f"\n請用 Read 打開截圖：{frame.path}\n"
        "不要改檔、不要執行 bash、不要自己撳滑鼠。只 Read 然後輸出 JSON。"
    )
    try:
        text = ask(
            prompt,
            timeout=50 if game else 70,
            rules="你係 Ada 桌面規劃器。只讀截圖，只輸出一行 JSON。不要改檔。不要自稱 Jarvis。",
        )
        return _extract_json(text)
    except Exception as extra:
        print(f"[desktop] grok：{extra}")
        return None


def _decide(frame: Frame, task: str, history: str, *, game: bool = False) -> dict:
    data = _decide_xai(frame, task, history, game=game) or _decide_grok(
        frame, task, history, game=game
    )
    if not data:
        return {"action": "fail", "speak": "畫面分析暫時用唔到，操作停咗。"}
    return data


def _apply(action: dict, frame: Frame) -> str:
    kind = str(action.get("action") or "").strip().lower()
    if kind in {"click", "tap", "left"}:
        _click(frame, action.get("x", 0.5), action.get("y", 0.5))
        return "click"
    if kind in {"double", "dblclick"}:
        _click(frame, action.get("x", 0.5), action.get("y", 0.5), double=True)
        return "double"
    if kind in {"right", "context"}:
        _click(frame, action.get("x", 0.5), action.get("y", 0.5), right=True)
        return "right"
    if kind == "type":
        _type_text(str(action.get("text") or ""))
        return "type"
    if kind in {"key", "hotkey"}:
        _press_key(str(action.get("key") or "enter"))
        return "key"
    if kind == "hold":
        _hold_key(str(action.get("key") or "w"), int(action.get("ms") or 250))
        return "hold"
    if kind == "scroll":
        _scroll(float(action.get("dy") or 0))
        return "scroll"
    if kind == "wait":
        ms = int(action.get("ms") or 400)
        time.sleep(max(0.1, min(2.0, ms / 1000)))
        return "wait"
    return kind


_VALID_ACTIONS = {
    "click",
    "tap",
    "left",
    "double",
    "dblclick",
    "right",
    "context",
    "type",
    "key",
    "hotkey",
    "hold",
    "scroll",
    "wait",
}


def _run_control(task: str) -> str:
    _clear_abort()
    max_steps = int(getattr(config, "DESKTOP_MAX_STEPS", 6) or 6)
    max_steps = max(1, min(12, max_steps))
    history: list[str] = []
    last_speak = "已開始睇畫面操作。"

    for step in range(1, max_steps + 1):
        if _aborting():
            return "已停屏幕操作。"
        frame = capture_frame()
        if _sensitive(frame.win):
            return f"前景係「{frame.win}」，呢類登入／密碼視窗我唔會撳。"
        action = _decide(frame, task, " → ".join(history[-6:]))
        kind = str(action.get("action") or "").strip().lower()
        speak = str(action.get("speak") or "").strip()
        if speak:
            last_speak = speak
        print(f"[desktop] step {step}/{max_steps} {kind}")

        if kind in {"done", "finish"}:
            return speak or "畫面任務做完。"
        if kind in {"fail", "error"}:
            return speak or "呢步我唔敢亂撳。"
        if kind in {"need_user", "ask"}:
            return (speak or "要你睇一眼先。") + " <|wait_user|>"
        if kind not in _VALID_ACTIONS:
            return speak or "模型冇畀到可執行嘅動作。"

        try:
            did = _apply(action, frame)
        except Exception as extra:
            return f"滑鼠操作失敗：{extra}"
        detail = did
        if did == "click":
            detail = f"click {action.get('x')},{action.get('y')}"
        history.append(detail)
        time.sleep(0.35)

    return last_speak.rstrip("。") + f"。已做 {max_steps} 步就停，怕亂撳。再講可以繼續。"


def _game_loop(task: str) -> None:
    max_steps = int(getattr(config, "DESKTOP_GAME_STEPS", 40) or 40)
    max_steps = max(8, min(80, max_steps))
    timeout_s = float(getattr(config, "DESKTOP_GAME_TIMEOUT_S", 180) or 180)
    timeout_s = max(30.0, min(600.0, timeout_s))
    started = time.monotonic()
    history: list[str] = []
    print(f"[desktop] game start steps={max_steps} timeout={timeout_s}s")

    for step in range(1, max_steps + 1):
        if _aborting():
            print("[desktop] game aborted")
            return
        if time.monotonic() - started > timeout_s:
            print("[desktop] game timeout")
            return
        try:
            frame = capture_frame()
        except Exception as exc:
            print(f"[desktop] game capture：{exc}")
            return
        if _sensitive(frame.win):
            print(f"[desktop] game skip sensitive：{frame.win}")
            return
        action = _decide(frame, task, " → ".join(history[-8:]), game=True)
        kind = str(action.get("action") or "").strip().lower()
        print(f"[desktop] game {step}/{max_steps} {kind}")
        if kind in {"done", "finish", "fail", "error"}:
            return
        if kind in {"need_user", "ask"}:
            # 打機唔停低問，當 wait
            time.sleep(0.4)
            continue
        if kind not in _VALID_ACTIONS:
            time.sleep(0.3)
            continue
        try:
            did = _apply(action, frame)
        except Exception as exc:
            print(f"[desktop] game apply：{exc}")
            return
        history.append(did)
        time.sleep(0.15)
    print("[desktop] game steps exhausted")


def _start_game(task: str) -> str:
    global _game_thread
    import threading

    with _game_lock:
        if _game_thread and _game_thread.is_alive():
            return "已經喺度幫你打機。想停就講「停打機」。"
        _clear_abort()
        _game_thread = threading.Thread(
            target=_game_loop, args=(task,), name="ada-game", daemon=True
        )
        _game_thread.start()
    return (
        "好，開始打機協助：我會邊截畫面邊控制滑鼠鍵盤。"
        "適合慢節奏／回合制；射擊快反遊戲會跟唔切。"
        "想停就講「停打機」。"
    )


def _run_watch(task: str) -> str:
    _clear_abort()
    frames = int(getattr(config, "DESKTOP_WATCH_FRAMES", 4) or 4)
    gap = float(getattr(config, "DESKTOP_WATCH_GAP_S", 2.5) or 2.5)
    frames = max(2, min(6, frames))
    gap = max(1.0, min(5.0, gap))
    paths: list[Path] = []
    win0 = ""

    for i in range(frames):
        if _aborting():
            return "已停畫面串流。"
        frame = capture_frame()
        if _sensitive(frame.win):
            return f"前景係「{frame.win}」，呢類視窗我唔會持續截圖。"
        paths.append(frame.path)
        win0 = frame.win
        if i < frames - 1:
            time.sleep(gap)

    first, last = paths[0], paths[-1]
    prompt = (
        f"用戶想串流睇畫面：{(task or '')[:200]}\n"
        f"前景視窗：{win0 or '未知'}\n"
        f"第一幀：{first}\n最後一幀：{last}\n"
        "請 Read 兩張圖，用兩至四句香港粵語講而家畫面同期間有冇明顯變化。"
        "唔好改檔，唔好 markdown。"
    )
    desc = None
    key = (config.XAI_API_KEY or "").strip()
    if key and not key.startswith("xai-your-"):
        try:
            import base64
            import urllib.request

            def _b64(p: Path) -> str:
                return base64.b64encode(p.read_bytes()).decode("ascii")

            payload = {
                "model": getattr(config, "GROK_MODEL", "grok-4.6"),
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{_b64(first)}"},
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{_b64(last)}"},
                            },
                        ],
                    }
                ],
                "max_tokens": 220,
            }
            req = urllib.request.Request(
                f"{config.XAI_BASE_URL.rstrip('/')}/chat/completions",
                data=json.dumps(payload).encode(),
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            desc = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
        except Exception as extra:
            print(f"[desktop] watch xAI：{extra}")
    if not desc:
        try:
            from .grok_cli import ask

            desc = ask(
                prompt,
                timeout=80,
                rules="你係 Ada 螢幕串流分析。只讀兩張截圖，用粵語短句答。不要改檔。",
            )
        except Exception as extra:
            print(f"[desktop] watch grok：{extra}")
    if desc:
        return desc.strip()
    return f"已連續截咗 {frames} 幀。前景係「{win0 or '未知'}」，但畫面對比暫時用唔到。"


def try_desktop(text: str):
    from .tools import ToolResult

    t = (text or "").strip()
    if not wants_desktop(t):
        return None
    if not getattr(config, "DESKTOP_ENABLED", True):
        return ToolResult("屏幕操作已關閉。")

    if STOP_GAME_RE.search(t):
        _request_abort()
        return ToolResult("已停打機協助。")

    if REVOKE_RE.search(t):
        _set_allow(False)
        _request_abort()
        return ToolResult("已取消屏幕操作准許，滑鼠亦停。")

    rest = ALLOW_RE.sub("", t).strip(" ，,。！!")
    granted = False
    if ALLOW_RE.search(t):
        _set_allow(True)
        granted = True
        if not (
            CONTROL_RE.search(rest)
            or WATCH_RE.search(rest)
            or GAME_RE.search(rest)
        ):
            return ToolResult(
                "好，已准許屏幕操作。之後可以講串流睇畫面、用滑鼠幫你撳，或者幫我打機。"
            )

    if not _allowed():
        return ToolResult(
            "持續睇畫面、控制滑鼠同打機，要你先講一句「准許操作屏幕」。只想睇一眼可以講睇下屏幕。",
            followup=True,
        )

    try:
        from .graph_bridge import request_focus

        request_focus("桌面", meta="desktop")
    except Exception:
        pass

    try:
        if GAME_RE.search(rest or t):
            return ToolResult(_start_game(t))
        if CONTROL_RE.search(rest or t):
            spoken = _run_control(t)
        elif WATCH_RE.search(rest or t):
            spoken = _run_watch(t)
        elif granted:
            return ToolResult(
                "已准許。想串流睇就講串流睇畫面；想我撳就講用滑鼠幫我；打機講幫我打機。"
            )
        else:
            spoken = _run_control(t)
        follow = config.WAIT_USER_TAG in spoken
        spoken = spoken.replace(config.WAIT_USER_TAG, "").strip()
        return ToolResult(spoken, followup=follow)
    except Exception as extra:
        try:
            from .chat_log import route_fail

            route_fail(t, "desktop_fail", detail=str(extra))
        except Exception:
            pass
        return ToolResult(f"屏幕操作失敗：{extra}")
