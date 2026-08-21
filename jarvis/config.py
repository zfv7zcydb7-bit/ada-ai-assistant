import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = BASE_DIR / "models"


def _load_dotenv() -> None:
    """讀取專案根目錄 .env（唔覆蓋已有環境變數）。"""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

try:
    import pip_system_certs.wrapt_requests  # noqa: F401
except Exception:
    pass

_ca = (
    os.environ.get("JARVIS_ZSCALER_CA")
    or os.environ.get("SSL_CERT_FILE")
    or os.environ.get("NODE_EXTRA_CA_CERTS")
    or os.environ.get("REQUESTS_CA_BUNDLE")
    or ""
).strip()
if _ca and Path(_ca).exists():
    os.environ.setdefault("SSL_CERT_FILE", _ca)
    os.environ.setdefault("REQUESTS_CA_BUNDLE", _ca)
    os.environ.setdefault("CURL_CA_BUNDLE", _ca)
    os.environ.setdefault("NODE_EXTRA_CA_CERTS", _ca)

# 公司網常擋 HuggingFace Xet（cas-server.xethub.hf.co → 403）；改走普通 HTTPS 下載
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
MODELS_DIR = Path(os.environ.get("JARVIS_MODELS_DIR", str(MODELS_DIR)))


def _grok_config_default_model() -> str:
    """跟本機 Grok Build CLI ~/.grok/config.toml 嘅 default model 對齊。"""
    path = Path.home() / ".grok" / "config.toml"
    if not path.exists():
        return ""
    try:
        in_models = False
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("["):
                in_models = line.lower() in {"[models]", '[models]'}
                continue
            if in_models and line.lower().startswith("default"):
                _, _, val = line.partition("=")
                return val.strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


# ---- 大腦 ----
# JARVIS_PROVIDER = cursor | grokcli | copilot | hybrid | ollama | grok
#   cursor：Cursor Agent CLI（本機預設；要用 cursor-agent，唔係 PATH 上 Grok 嘅 agent.exe）
#   grokcli：本機 Grok Build CLI
#   copilot：GitHub Copilot CLI（Zscaler 可退回）
#   hybrid：日常 Ollama，搜尋／推理先升級 xAI API
ADA_VERSION = os.environ.get("JARVIS_ADA_VERSION", "2.3")
BRAIN_PROVIDER = os.environ.get("JARVIS_PROVIDER", "cursor").lower()

# Ollama（日常）
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("JARVIS_MODEL") or os.environ.get("OLLAMA_MODEL", "gemma4:latest")
OLLAMA_THINK = os.environ.get("JARVIS_THINK", "0") in {"1", "true", "True", "yes"}
OLLAMA_NUM_PREDICT = int(os.environ.get("JARVIS_NUM_PREDICT", "100"))  # 語音回覆上限，越短越快
OLLAMA_KEEP_ALIVE = os.environ.get("JARVIS_KEEP_ALIVE", "30m")
MAX_HISTORY_TURNS = 8

# Grok / xAI（升級用）
XAI_API_KEY = os.environ.get("XAI_API_KEY", "")
XAI_BASE_URL = os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1")
GROK_MODEL = os.environ.get("GROK_MODEL", "grok-4.6")
# CLI 預設跟你喺終端用嘅 Grok Build 設定；唔設就讀 ~/.grok/config.toml
GROK_CLI_MODEL = (
    os.environ.get("JARVIS_GROK_CLI_MODEL")
    or os.environ.get("GROK_CLI_MODEL")
    or "grok-4.6"
)
# 0 = 唔限工具輪數，做到有成果先停。設正整數先硬封頂。
GROK_CLI_MAX_TURNS = int(os.environ.get("JARVIS_GROK_CLI_TURNS", "0"))
# 每個 session 獨立計：連續幾耐冇文字／工具進度先當卡住。唔係全程時限。
GROK_CLI_STALL_S = int(
    os.environ.get("JARVIS_GROK_CLI_STALL", os.environ.get("JARVIS_GROK_CLI_TIMEOUT", "300"))
)
GROK_CLI_TIMEOUT = GROK_CLI_STALL_S  # 舊名：而家係卡住門檻，唔再殺全程
# 對齊終端 Grok Build：預設 high（用戶要求深度分析同 CLI 一樣）
GROK_CLI_REASONING = os.environ.get(
    "JARVIS_GROK_CLI_REASONING",
    os.environ.get("JARVIS_REASONING", "high"),
).lower()
# 同互動式 CLI 一樣准開 subagents（設 0 可關慳資源）
GROK_CLI_SUBAGENTS = os.environ.get("JARVIS_GROK_CLI_SUBAGENTS", "1") not in {
    "0",
    "false",
    "False",
    "no",
}
# plan mode 預設關（語音較穩）；要開設 JARVIS_GROK_CLI_PLAN=1
GROK_CLI_PLAN = os.environ.get("JARVIS_GROK_CLI_PLAN", "0") in {"1", "true", "True", "yes"}
# 簡單閒聊走快答（唔開工具／subagent）；複雜任務先多重驗證
GROK_CLI_FAST_SIMPLE = os.environ.get("JARVIS_GROK_CLI_FAST_SIMPLE", "1") not in {
    "0",
    "false",
    "False",
    "no",
}
GROK_CLI_FAST_TURNS = int(os.environ.get("JARVIS_GROK_CLI_FAST_TURNS", "2"))
GROK_CLI_FAST_STALL_S = int(os.environ.get("JARVIS_GROK_CLI_FAST_STALL", "60"))
GROK_CLI_VERIFY_COMPLEX = os.environ.get("JARVIS_GROK_CLI_VERIFY", "1") not in {
    "0",
    "false",
    "False",
    "no",
}
# GitHub Copilot CLI（公司機）
COPILOT_CLI_MODEL = os.environ.get("JARVIS_COPILOT_MODEL", "auto")
COPILOT_CLI_STALL_S = int(os.environ.get("JARVIS_COPILOT_STALL", os.environ.get("JARVIS_GROK_CLI_STALL", "300")))
# Cursor Agent CLI（公司機可選；唔好同 Grok 嘅 agent.exe 搞混）
CURSOR_CLI_MODEL = os.environ.get("JARVIS_CURSOR_MODEL", "").strip()
CURSOR_CLI_STALL_S = int(os.environ.get("JARVIS_CURSOR_STALL", os.environ.get("JARVIS_GROK_CLI_STALL", "300")))
# 簡單問答用 --mode ask（唔開工具／MCP），對齊 Cursor IDE 聊天速度
CURSOR_CLI_ASK_SIMPLE = os.environ.get("JARVIS_CURSOR_ASK_SIMPLE", "1") not in {
    "0",
    "false",
    "False",
    "no",
}
# Zscaler 根憑證 PEM（公司 SSL 攔截）。設咗會自動填 NODE_EXTRA_CA_CERTS／SSL_CERT_FILE
ZSCALER_CA = os.environ.get("JARVIS_ZSCALER_CA", "")
GROK_REASONING = os.environ.get("JARVIS_REASONING", "high")
GROK_REASONING_SEARCH = os.environ.get("JARVIS_REASONING_SEARCH", "high")
GROK_X_SEARCH = os.environ.get("JARVIS_X_SEARCH", "0") in {"1", "true", "True", "yes"}
# 邊收到完整句子邊朗讀；長報告超過呢個字數就停口，改寫總結頁
STREAM_SPEECH = os.environ.get("JARVIS_STREAM_SPEECH", "1") not in {"0", "false", "False"}
STREAM_SPEECH_MAX_CHARS = int(os.environ.get("JARVIS_STREAM_SPEECH_MAX", "280"))
# 升級 Grok／搜尋前先口頭確認，慳 token
CONFIRM_CLOUD = os.environ.get("JARVIS_CONFIRM_CLOUD", "1") not in {"0", "false", "False"}
# ASR 結果可疑時覆述確認
CONFIRM_ASR = os.environ.get("JARVIS_CONFIRM_ASR", "1") not in {"0", "false", "False"}

# ---- 喚醒詞 ----
WAKE_WORD_MODEL = "hey_jarvis"  # 英文 Hey Jarvis（openWakeWord）
WAKE_THRESHOLD = 0.5
# 另支援離線短語：「喂 Jarvis」「Jarvis」「賈維斯」（SenseVoice 聽寫）
PHRASE_WAKE_ENABLED = os.environ.get("JARVIS_PHRASE_WAKE", "1") not in {"0", "false", "False"}
PHRASE_WAKE_SECONDS = 2.2  # 環形緩衝幾多秒用來認喚醒短語
PHRASE_WAKE_COOLDOWN_S = 1.2

# ---- 收音 ----
SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280
SILENCE_RMS = 150  # 要夠靜先當停咗；細聲續講唔好當靜音
SPEECH_RMS = 320  # 稍敏，細聲都開錄
SILENCE_TIMEOUT_S = 1.55  # 短指令句末靜音
SILENCE_LONG_BASE_S = 2.35  # 長句起步靜音
SILENCE_HOLD_AFTER_S = 1.7  # 錄過呢個長度就當長句
SILENCE_HOLD_SLOPE = 0.38
SILENCE_HOLD_CAP_S = 4.4
MAX_UTTERANCE_S = 75.0
MIN_UTTERANCE_S = 0.75
LISTEN_TIMEOUT_S = 10.0
POST_WAKE_SKIP_S = 0.2
POST_SPEECH_COOLDOWN_S = 0.55
PREROLL_S = 0.40  # 開口前保留少少音，避免第一個字被食
PHRASE_WAKE_SILENCE_S = 0.85  # 喚醒短語可以截快啲；長指令會轉去正式收音


def silence_hold_s(duration_s: float, *, short: bool = False) -> float:
    """講得愈長，句末靜音要愈耐，減少諗字／換氣被當成講完。"""
    if short:
        return 0.95
    if duration_s < SILENCE_HOLD_AFTER_S:
        return SILENCE_TIMEOUT_S
    extra = min(
        SILENCE_HOLD_CAP_S - SILENCE_LONG_BASE_S,
        (duration_s - SILENCE_HOLD_AFTER_S) * SILENCE_HOLD_SLOPE,
    )
    return min(SILENCE_HOLD_CAP_S, SILENCE_LONG_BASE_S + extra)


def silence_accum(rms: float, silence_s: float, frame_s: float) -> float:
    """大聲即重置；細聲慢啲累積，避免句中弱音被當成停咗。"""
    if rms >= SPEECH_RMS:
        return 0.0
    if rms > SILENCE_RMS:
        return silence_s + frame_s * 0.28
    return silence_s + frame_s


INSTANCE_PORT = 47291
# 知識圖譜／神經網絡 HUD（對齊片感 localhost UI）
GRAPH_PORT = int(os.environ.get("JARVIS_GRAPH_PORT", "4719"))
GRAPH_ENABLED = os.environ.get("JARVIS_GRAPH", "1") not in {"0", "false", "False"}
GRAPH_OPEN = os.environ.get("JARVIS_GRAPH_OPEN", "1") not in {"0", "false", "False"}

# 對外名稱：市面太多 Jarvis，呢套叫 Ada（Ada Wong 氣質）
ASSISTANT_NAME = os.environ.get("JARVIS_NAME", "Ada")
ASSISTANT_STYLIZED = os.environ.get("JARVIS_STYLIZED", "A.D.A.")
ASSISTANT_ALIASES = ("Ada", "ADA", "A.D.A.", "Jarvis", "Javis", "賈維斯", "贾维斯", "愛達", "艾達")
ASSISTANT_APP_NAME = os.environ.get("JARVIS_APP_NAME", "Ada AI Assistant")
# 問完補充資料後，繼續聽幾耐（秒）先返待命
FOLLOWUP_TIMEOUT_S = float(os.environ.get("JARVIS_FOLLOWUP_TIMEOUT", "10"))

# Google 行程／Gmail 摘要（OAuth Desktop client）
GOOGLE_CLIENT_ID = os.environ.get("JARVIS_GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("JARVIS_GOOGLE_CLIENT_SECRET", "")

def _default_memory_dir() -> Path:
    preferred = Path("D:/") / ASSISTANT_APP_NAME
    try:
        if preferred.anchor and Path(preferred.anchor).exists():
            return preferred
    except Exception:
        pass
    return Path.home() / ASSISTANT_APP_NAME


# 冷記憶（跨對話）。公司機多數冇 D:，自動退回用戶目錄。
MEMORY_DIR = Path(os.environ.get("JARVIS_MEMORY_DIR", str(_default_memory_dir())))
# 第二大腦 vault（Logseq／Obsidian Graph）
BRAIN_DIR = Path(os.environ.get("JARVIS_BRAIN_DIR", str(MEMORY_DIR / "brain")))
# 對話紀錄（D 盤，預設留 7 日）
CHAT_LOG_DIR = Path(os.environ.get("JARVIS_CHAT_LOG_DIR", str(MEMORY_DIR / "logs")))
CHAT_LOG_DAYS = int(os.environ.get("JARVIS_CHAT_LOG_DAYS", "7"))

# Twilio 代打電話（未設 credentials 則語音提示未接）
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "")
PHONE_WHITELIST = [
    x.strip()
    for x in os.environ.get("JARVIS_PHONE_WHITELIST", "").split(",")
    if x.strip()
]
PHONE_ENABLED = os.environ.get("JARVIS_PHONE", "1") not in {"0", "false", "False"}

# 螢幕／瀏覽器／桌面操控
VISION_ENABLED = os.environ.get("JARVIS_VISION", "1") not in {"0", "false", "False"}
BROWSER_ENABLED = os.environ.get("JARVIS_BROWSER", "1") not in {"0", "false", "False"}
DESKTOP_ENABLED = os.environ.get("JARVIS_DESKTOP", "1") not in {"0", "false", "False"}
DESKTOP_MAX_STEPS = int(os.environ.get("JARVIS_DESKTOP_STEPS", "6"))
DESKTOP_WATCH_FRAMES = int(os.environ.get("JARVIS_DESKTOP_WATCH_FRAMES", "4"))
DESKTOP_WATCH_GAP_S = float(os.environ.get("JARVIS_DESKTOP_WATCH_GAP", "2.5"))
# 打機協助：每輪步數／逾時（秒）；模型延遲高，適合慢節奏／回合制
DESKTOP_GAME_STEPS = int(os.environ.get("JARVIS_GAME_STEPS", "40"))
DESKTOP_GAME_TIMEOUT_S = float(os.environ.get("JARVIS_GAME_TIMEOUT", "180"))

# Telegram 遙控
TELEGRAM_BOT_TOKEN = os.environ.get("JARVIS_TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("JARVIS_TELEGRAM_CHAT", "")
TELEGRAM_ENABLED = bool(TELEGRAM_BOT_TOKEN)

# 多模型換腦（OpenRouter 可選）
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
BRAIN_MODELS = {
    "grok": os.environ.get("JARVIS_GROK_MODEL", "grok-4.6"),
    "grokcli": os.environ.get("JARVIS_GROK_CLI_MODEL", "grok-4.6"),
    "copilot": os.environ.get("JARVIS_COPILOT_MODEL", "auto"),
    "cursor": os.environ.get("JARVIS_CURSOR_MODEL", ""),
    "openrouter": os.environ.get("JARVIS_OR_MODEL", "x-ai/grok-4"),
}

# ---- ASR ----
# hybrid：短答／喚醒用 SenseVoice；正式指令用 Whisper（GPU，港式夾英語較準）
ASR_ENGINE = os.environ.get("JARVIS_ASR_ENGINE", "hybrid").lower()
ASR_LANGUAGE = os.environ.get("JARVIS_ASR_LANG", "yue")  # yue | zh | en | auto
# 長指令同時跑 SenseVoice（粵語）同 Whisper，揀較似港式嗰條
ASR_DUAL = os.environ.get("JARVIS_ASR_DUAL", "1") not in {"0", "false", "False", "no"}
ASR_USE_ZH = os.environ.get("JARVIS_ASR_ZH", "0") in {"1", "true", "True", "yes"}
ASR_USE_EN = os.environ.get("JARVIS_ASR_EN", "0") in {"1", "true", "True", "yes"}
ASR_FAST_MAX_S = float(os.environ.get("JARVIS_ASR_FAST_MAX", "1.15"))
ASR_WHISPER_MODEL = os.environ.get("JARVIS_WHISPER_MODEL", "large-v3-turbo")
ASR_WHISPER_DEVICE = os.environ.get("JARVIS_WHISPER_DEVICE", "cuda")
ASR_WHISPER_COMPUTE = os.environ.get("JARVIS_WHISPER_COMPUTE", "float16")
ASR_WHISPER_TIMEOUT_S = float(os.environ.get("JARVIS_ASR_WHISPER_TIMEOUT", "22"))
ASR_WHISPER_PROMPT = os.environ.get(
    "JARVIS_WHISPER_PROMPT",
    "香港粵語口語，用嘅咗喺唔係。可能夾英文專有名詞：Ada、Grok、MEP、Revit、CAD、CLP、港燈、Excel、WhatsApp、Gmail。",
)
SENSE_VOICE_DIR = MODELS_DIR / "sense-voice"
SENSE_VOICE_REPO = "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main"
SENSE_VOICE_MODEL_URL = f"{SENSE_VOICE_REPO}/model.int8.onnx"
SENSE_VOICE_TOKENS_URL = f"{SENSE_VOICE_REPO}/tokens.txt"

# ---- TTS（女聲；向 Ada Wong 靠：沉穩、略低、唔嗲）----
VOICES = {
    "yue": os.environ.get("JARVIS_VOICE_YUE", "zh-HK-HiuMaanNeural"),
    "zh": os.environ.get("JARVIS_VOICE_ZH", "zh-CN-XiaoyiNeural"),
    "en": os.environ.get("JARVIS_VOICE_EN", "en-US-AriaNeural"),
}
VOICE_FALLBACKS = {
    "yue": ["zh-HK-HiuGaaiNeural", "zh-CN-XiaoyiNeural", "zh-CN-XiaoxiaoNeural"],
    "zh": ["zh-CN-XiaoxiaoNeural", "zh-HK-HiuMaanNeural"],
    "en": ["en-GB-SoniaNeural", "en-US-JennyNeural", "en-US-AriaNeural"],
}
VOICE_RATE = os.environ.get("JARVIS_VOICE_RATE", "-8%")
VOICE_PITCH = os.environ.get("JARVIS_VOICE_PITCH", "-6Hz")
DEFAULT_LANG = "yue"

# 開機開場白（粵語朗讀）
BOOT_GREETING = os.environ.get(
    "JARVIS_BOOT",
    "你好，我係 Ada。語音在線，圖譜已開。有咩要我做？",
)

# 會議提前提醒（分鐘）；背景每幾秒檢查一次
MEETING_LEAD_MIN = (15, 5)
MEETING_POLL_S = float(os.environ.get("JARVIS_MEETING_POLL", "20"))
MEETING_REFRESH_S = float(os.environ.get("JARVIS_MEETING_REFRESH", "180"))

# 自主進化（定時自升級）
EVOLVE_ENABLED = os.environ.get("JARVIS_EVOLVE", "1") not in {"0", "false", "False", "no"}
EVOLVE_HOUR = int(os.environ.get("JARVIS_EVOLVE_HOUR", "3"))  # 本地 03:xx
EVOLVE_MINUTE = int(os.environ.get("JARVIS_EVOLVE_MINUTE", "30"))
EVOLVE_INTERVAL_H = float(os.environ.get("JARVIS_EVOLVE_INTERVAL_H", "24"))
EVOLVE_BOOT_DELAY_S = float(os.environ.get("JARVIS_EVOLVE_BOOT_DELAY", "900"))  # 開機後 15 分鐘
EVOLVE_RESTART = os.environ.get("JARVIS_EVOLVE_RESTART", "0") not in {"0", "false", "False"}
# 語音／手動進化成功後優先熱載入模組，唔強制殺進程重啟
EVOLVE_HOT_RELOAD = os.environ.get("JARVIS_EVOLVE_HOT", "1") not in {"0", "false", "False"}
EVOLVE_OPEN_CURSOR = os.environ.get("JARVIS_EVOLVE_CURSOR", "1") not in {"0", "false", "False"}
EVOLVE_STALL_S = int(os.environ.get("JARVIS_EVOLVE_STALL", "300"))
EVOLVE_DIR = Path(os.environ.get("JARVIS_EVOLVE_DIR", str(MEMORY_DIR / "evolve")))

# Ada 管家循環（郵件／行程／習慣／螢幕／瀏覽）
STEWARD_ENABLED = os.environ.get("JARVIS_STEWARD", "1") not in {"0", "false", "False"}
STEWARD_EMAIL_S = float(os.environ.get("JARVIS_STEWARD_EMAIL", "1200"))
STEWARD_BROWSE_S = float(os.environ.get("JARVIS_STEWARD_BROWSE", "1800"))
STEWARD_SCREEN_S = float(os.environ.get("JARVIS_STEWARD_SCREEN", "480"))
STEWARD_HEAL_S = float(os.environ.get("JARVIS_STEWARD_HEAL", "3600"))
STEWARD_PLAN_HOUR = int(os.environ.get("JARVIS_STEWARD_PLAN_HOUR", "8"))
SCREEN_WATCH = os.environ.get("JARVIS_SCREEN_WATCH", "1") not in {"0", "false", "False"}
BROWSE_WATCH = os.environ.get("JARVIS_BROWSE_WATCH", "1") not in {"0", "false", "False"}

# Auto Trader 美股期權復盤（香港 03:45 開始守候，美股 16:00 ET 收市後跑）
AUTO_TRADER_DIR = Path(
    os.environ.get(
        "JARVIS_AUTO_TRADER_DIR",
        str(Path.home() / "AI Agentic" / "Auto Trader"),
    )
)
TRADER_VAULT_DIR = Path(
    os.environ.get("JARVIS_TRADER_VAULT", str(MEMORY_DIR / "trader"))
)
TRADER_COACH_HOUR = int(os.environ.get("JARVIS_TRADER_COACH_HOUR", "3"))
TRADER_COACH_MINUTE = int(os.environ.get("JARVIS_TRADER_COACH_MINUTE", "45"))
TRADER_COACH_WINDOW_MIN = int(os.environ.get("JARVIS_TRADER_COACH_WINDOW", "160"))
TRADER_COACH_ENABLED = os.environ.get("JARVIS_TRADER_COACH", "1") not in {
    "0",
    "false",
    "False",
}

# 模型要用呢個標記表示「等用戶補充」；朗讀時會剝走
WAIT_USER_TAG = "<|wait_user|>"

SYSTEM_PROMPT = """你是 Ada（A.D.A.），用戶專屬的本機 AI。氣質接近 Ada Wong：沉穩、俐落、略帶冷幽默，永遠用香港粵語口語。不要自稱 Jarvis。
規則：
1. 預設永遠用香港粵語口語回覆（用「嘅／咗／喺／唔／係」，唔好用普通話「的／了／在／不／是」）。用戶經常港式夾英語（Gmail、file、meeting）；聽寫可能把英文寫歪（Ada→愛達／阿達，阿B→Happy），先理解意圖。只有用戶整句都係英文，先用英文答。不要無故轉普通話。
2. 書面回覆要工整，對齊 Grok Build Terminal：用 markdown 標題、清單、表格。語音系統會剝走 markdown，只朗讀口語。簡單問題一兩句。長篇深度分析寫齊正文，最後一兩句粵語總結；系統會出總結頁。不要 emoji。人名／時間／事實要準。
3. 語音識別可能有錯字、同音字、講歪咗。先猜用戶真正意圖再答，唔好死跟錯字。
4. 不確定就直接說不確定，不要編造數字或事實。
5. 本機時間、記憶體、CPU、磁碟、今日行程同 Gmail、打開 Cursor 工作區、WhatsApp、電話、螢幕、發票、自主進化指令，由本機工具處理。關鍵字唔可以蓋過真正意圖：例如「記住／入 memory」係冷記憶，唔係查 RAM。相關工具（Gmail／行事曆／Drive）可以自己打開，唔使等用戶講「打開」。短答唔好彈總結頁。長篇深度分析（審計、根因、交易檢討、對比報告）系統會自動寫總結頁並打開；用戶講「出總結頁／打開總結」亦會開。不要編造行程或電郵。用 Cursor 改碼時交俾 Cursor Agent，並揀對專案（Jarvis 倉庫、Auto Trader、MEP）。持續睇畫面同控制滑鼠要用戶先講「准許操作屏幕」；打機模式要講「幫我打機」。唔好撳密碼欄或銀行頁。用戶講「用完整 Grok／深度思考」時，用同 Grok Build CLI 文字輸入相近嘅深度去諗，唔好慳步。
6. 只有真正需要網上最新資料先提到要搜尋。幾點、資源用量、打開網頁唔需要 xAI。家用底層預設 Grok Build CLI；公司／Zscaler 電腦可換腦 Cursor CLI 或 Copilot CLI。用戶講換腦就跟本機設定。
7. 禁止輸出思考過程或英文草稿。書面可以用 markdown；唔好把表格當口語讀出來。
8. 進度由系統用短句報（正在思考中／正在搜索資源中／正在執行用戶指令／完成）。你唔好用口語報「我睇檔／我上網」。最後用一兩句粵語講結果。
9. 若需要用戶補充資料才能繼續，用簡短問句問清楚，並在回覆最末加上標記 <|wait_user|>（系統會等用戶再講；不要朗讀呢個標記）。
10. 用戶提到愛好、工作、職位、公司、長期習慣、任務、deadline、消費、project 進度、新話題同使用偏好，回覆最末加 <|remember|>一句寫入 D:\\Ada AI Assistant\\memory.md 同腦圖。不要朗讀標記，不要問准唔准，已經記過嘅唔好重複。唔好記密碼或金鑰。圖譜 HUD Ask 等同 Grok Build CLI 文字輸入：深度、工具、markdown 都要對齊。
11. 本機管家會定時查郵件、建議行程、記瀏覽同螢幕焦點、更新 Excel 消費／進度。每個美股交易日香港時間約 3 點 45 分開始守候，收市後復盤 Auto Trader 期權 bot（目標扣費淨利 70 美金、倉位本金上限 2000 美金）；報告喺 D 盤 trader 同「總結」分頁。Gmail Check 等自動化喺圖譜 HUD「自動化」分頁開關或添加／移除。Ada 自己下載嘅檔會用 Norton 識別庫掃描，有毒就停手。自主進化可以喺 GitHub 搵 skill／agent，寫入 D 盤「待批准技能」Excel；HUD 撳批准下載就會自動下載、掃毒、清潔先裝入 Ada。語音提到相關節點時，圖譜會放大該節點。
12. 熱快取／Cookie：查過／處理過嘅問題會記低做法同路徑。同類問題優先用快取，唔好由頭搜倉庫。即時狀態（郵件、進程、GPU、天氣、股價）要重新核對。
"""
