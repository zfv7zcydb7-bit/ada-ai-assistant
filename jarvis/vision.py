"""螢幕理解：截圖後用多模態／Grok 描述畫面。"""

from __future__ import annotations

import base64
import re
import subprocess
from datetime import datetime
from pathlib import Path

from . import config

VISION_RE = re.compile(
    r"("
    r"螢幕|屏幕|畫面|画面|"
    r"睇下?(?:我)?(?:個)?(?:螢幕|屏幕|畫面)|"
    r"而家(?:螢幕|屏幕|畫面|睇|看)|"
    r"睇(?:唔)?到(?:我)?(?:而家|現在)?(?:睇|看)|"
    r"看(?:不)?到(?:我)?(?:现在|而家)?(?:看|睇)|"
    r"視頻|视頻|影片|youtube|"
    r"screen\s*(?:share|shot|look)|what.?s on (?:my )?screen|"
    r"截圖|截图|see my screen|look at (?:my )?screen"
    r")",
    re.I,
)
PLAY_RE = re.compile(r"(播放|播片|\bplay\b|pause|暫停|暂停)|(?:^|，|,|。).{0,6}播(?:一?下|嗎|吗|唔)", re.I)


def wants_vision(text: str) -> bool:
    return bool(VISION_RE.search(text or "")) and bool(
        getattr(config, "VISION_ENABLED", True)
    )


def _shot_dir() -> Path:
    d = Path(str(config.MEMORY_DIR)) / "screens"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_resized(img, path: Path) -> Path:
    img = img.convert("RGB")
    img.thumbnail((1280, 720))
    img.save(path, "PNG")
    return path


def capture_screen() -> Path:
    path = _shot_dir() / f"screen-{datetime.now().strftime('%Y%m%d-%H%M%S')}.png"
    errors: list[str] = []

    try:
        import mss
        from PIL import Image

        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            return _save_resized(img, path)
    except Exception as exc:
        errors.append(f"mss:{exc}")

    try:
        from PIL import ImageGrab

        img = ImageGrab.grab()
        return _save_resized(img, path)
    except Exception as exc:
        errors.append(f"PIL:{exc}")

    try:
        return _capture_powershell(path)
    except Exception as exc:
        errors.append(f"ps:{exc}")

    raise RuntimeError("截圖失敗：" + "；".join(errors[:3]))


def _capture_powershell(path: Path) -> Path:
    dest = str(path).replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
        f"$bmp.Save('{dest}'); "
        "$g.Dispose(); $bmp.Dispose();"
    )
    r = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-STA",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if r.returncode != 0 or not path.exists() or path.stat().st_size < 80:
        raise RuntimeError((r.stderr or r.stdout or "powershell 截圖失敗")[:200])
    try:
        from PIL import Image

        img = Image.open(path)
        _save_resized(img, path)
    except Exception:
        pass
    return path


def _describe_xai(path: Path, user_text: str) -> str | None:
    key = (config.XAI_API_KEY or "").strip()
    if not key or key.startswith("xai-your-"):
        return None
    try:
        import json
        import urllib.request

        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        payload = {
            "model": getattr(config, "GROK_MODEL", "grok-4.6"),
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "用兩至四句香港粵語口語講而家螢幕見到咩，"
                                "包括應用、標題、可見文字或影片內容。"
                                f"用戶問：{(user_text or '')[:120]}。"
                                "唔好 markdown。"
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{b64}"},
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
        return (
            data.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
    except Exception as exc:
        print(f"[vision] xAI：{exc}")
        return None


def _describe_grok(path: Path, user_text: str, win: str) -> str | None:
    try:
        from .grok_cli import ask
    except Exception:
        return None
    prompt = (
        f"用戶問：{(user_text or '').strip()[:200]}\n"
        f"前景視窗標題：{win or '未知'}\n"
        f"請用 Read 工具打開呢張截圖檔，仔細睇畫面：{path}\n"
        "用兩至四句香港粵語講畫面入面見到咩（應用、標題、可見文字、影片內容）。"
        "唔好改檔、唔好打開瀏覽器、唔好朗讀完整路徑。"
    )
    try:
        text = ask(
            prompt,
            timeout=90,
            rules="你係 Ada 螢幕分析。只讀截圖，用粵語短句答。不要改檔。不要自稱 Jarvis。",
        )
        return (text or "").strip() or None
    except Exception as exc:
        print(f"[vision] grok：{exc}")
        return None


def _media_play_pause() -> None:
    try:
        import ctypes

        vk = 0xB3  # VK_MEDIA_PLAY_PAUSE
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
    except Exception as exc:
        print(f"[vision] play：{exc}")


def describe_screen(user_text: str = "") -> str:
    try:
        from .browse_watch import foreground_window

        win = foreground_window()
    except Exception:
        win = ""
    try:
        path = capture_screen()
    except Exception as extra:
        if win:
            return f"截圖失敗，只睇到視窗標題：{win}。{extra}"
        return str(extra)

    desc = _describe_xai(path, user_text) or _describe_grok(path, user_text, win)
    if desc:
        return desc
    if win:
        return f"已截圖。而家前景係「{win}」，但畫面內容分析暫時用唔到。"
    return f"已截圖存到 {path.name}，但畫面內容分析暫時用唔到。"


def try_vision(text: str):
    from .tools import ToolResult

    if not wants_vision(text):
        return None
    if not getattr(config, "VISION_ENABLED", True):
        return ToolResult("螢幕協助已關閉。")
    try:
        spoken = describe_screen(text)
        if PLAY_RE.search(text or ""):
            _media_play_pause()
            spoken = spoken.rstrip("。") + "。已幫你撳系統播放／暫停掣。"
        try:
            from .graph_bridge import request_focus

            request_focus("螢幕", meta="vision")
        except Exception:
            pass
        return ToolResult(spoken)
    except Exception as exc:
        try:
            from .chat_log import route_fail

            route_fail(text, "vision_fail", detail=str(exc))
        except Exception:
            pass
        return ToolResult(f"睇螢幕失敗：{exc}")
