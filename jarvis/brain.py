"""大腦：hybrid = 日常 Ollama，需要搜尋／深度推理時升級 Grok（xAI）。"""

from __future__ import annotations

import re
import time

from . import config
from .cursor_bridge import is_cursor_request
from .grok_bridge import is_grok_request
from .tools import is_local_task

# 明確要求上網／搜尋（唔好用「今日／而家／現在」單獨觸發，否則「而家幾點」都會問 xAI）
SEARCH_RE = re.compile(
    r"("
    r"搜尋|搜索|查一下|查下|上網|网上|網上|"
    r"瀏覽網|浏览网|"
    r"最新新聞|今日新聞|今天新聞|而家新聞|现在新闻|"
    r"新聞|新闻|"
    r"今日天氣|今天天气|而家天氣|天气點|天氣點|天氣|天气|"
    r"股價|股价|匯率|汇率|"
    r"\bgoogle\b|\bbing\b|look\s*up|latest\s+news|\bnews\b|\bweather\b|\bstock\b|"
    r"用網絡|用网络|联网|連網"
    r")",
    re.I,
)

# 深度推理／複雜問題（唔一定要搜尋）
REASON_RE = re.compile(
    r"("
    r"深入|詳細分析|仔细分析|複雜|复杂|推理|推演|對比|对比|評估|评估|"
    r"用\s*grok|ask\s*grok|幫我諗深|帮我想深|認真諗|认真想|"
    r"完整\s*grok|深度思考|好好諗|好好想|同\s*cli\s*一樣|跟\s*cli\s*一樣|"
    r"用完整大腦|全力思考|"
    r"why\s+exactly|step\s+by\s+step|deep\s+dive|reason\s+through"
    r")",
    re.I,
)

# 跳過本機捷徑，全程交俾 Grok Build CLI（對齊終端文字輸入深度）
FULL_BRAIN_RE = re.compile(
    r"("
    r"完整\s*grok|用完整\s*grok|深度思考|好好諗|好好想|"
    r"同\s*(?:grok\s*)?cli\s*一樣|跟\s*(?:grok\s*)?cli\s*一樣|"
    r"用完整大腦|全力思考|full\s*brain|think\s*hard"
    r")",
    re.I,
)

FORCE_LOCAL_RE = re.compile(
    r"("
    r"用本地答|本地答|只用本地|用本地|"
    r"唔使上網|唔使上雲|不要联网|不要上網|"
    r"offline|local\s*only|"
    r"唔用\s*x\s*ai|不用\s*x\s*ai|唔使\s*x\s*ai|不要\s*x\s*ai|"
    r"唔用\s*grok|不用\s*grok"
    r")",
    re.I,
)
# 句子入面明確要求 xAI／Grok → 直接上雲（當已授權）
FORCE_CLOUD_RE = re.compile(
    r"("
    r"用\s*x\s*ai|用\s*xai|叫\s*x\s*ai|叫\s*xai|"
    r"用\s*grok|ask\s*grok|上雲|上云|cloud\s*mode|"
    r"升級\s*(去)?(xai|grok|雲端)|升上\s*(xai|grok)"
    r")",
    re.I,
)

# 本地回覆承認做唔到／要上網 → 可再問一次要唔要 xAI
INCAPABLE_RE = re.compile(
    r"("
    r"做唔到|做不到|無法完成|冇辦法|办不到|辦不到|"
    r"需要上網|要上網|需要联网|需要連網|需要網絡|需要网络|"
    r"我冇.*搜尋|無法搜尋|无法搜索|查唔到最新|無最新資料|没有最新|"
    r"連唔到網|连不到网|唔能夠上網|不能上网|"
    r"超出.*能力|能力範圍|本地.*做唔到|本地.*无法|"
    r"建議用\s*(xai|grok|雲端)|建议用\s*(xai|grok)|"
    r"don'?t have access|unable to (search|browse)|cannot (search|access)|"
    r"no (internet|web) access|I can'?t (search|look up)"
    r")",
    re.I,
)

CITE_RE = re.compile(r"\[\[\d+\]\]\([^)]+\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
MD_NOISE_RE = re.compile(r"[#*_`>]{1,}|^\s*[-•]\s*", re.M)
SPECIAL_TOKEN_RE = re.compile(r"<\|[^>]*\|?>?")
WIN_PATH_RE = re.compile(r"(?:[A-Za-z]:[/\\]|\\\\)[^\s|<>\"']+")
SENTENCE_END_RE = re.compile(r"(?<=[。！？!?\n])")  # 唔用英文句號，避免 J.A.R.V.I.S. 被拆爆


def route(user_text: str) -> tuple[str, bool]:
    """返回 (backend, need_search)。backend = ollama | grok。"""
    if FORCE_LOCAL_RE.search(user_text):
        return "ollama", False
    if is_local_task(user_text) or is_cursor_request(user_text) or is_grok_request(user_text):
        return "ollama", False
    if FORCE_CLOUD_RE.search(user_text):
        return "grok", bool(SEARCH_RE.search(user_text))
    need_search = bool(SEARCH_RE.search(user_text))
    need_reason = bool(REASON_RE.search(user_text))
    if need_search or need_reason:
        return "grok", need_search
    return "ollama", False


def wants_xai(user_text: str) -> bool:
    """用戶句子已明確要求用 xAI／Grok。"""
    return bool(FORCE_CLOUD_RE.search(user_text or "")) and not bool(
        FORCE_LOCAL_RE.search(user_text or "")
    )


def looks_incapable(reply: str) -> bool:
    """本地回覆是否承認做唔到／要上網。"""
    return bool(INCAPABLE_RE.search(reply or ""))


# 要開工具／讀檔／即時狀態 → 唔走 ask 快答
NEED_AGENT_RE = re.compile(
    r"("
    r"搵檔|搵信|找檔|找信|\.pdf|\.docx|桌面檔|"
    r"改碼|改檔|修\s*bug|重構|進化|安裝\s*skill|裝入|"
    r"whatsapp|whats\s*app|outlook|gmail|打電話|phone\s*link|"
    r"天氣|股價|股价|匯率|\bgpu\b|風扇|進程|未讀|"
    r"幾多度|几多度|幾度|温度|溫度|"
    r"螢幕|畫面|截圖|screenshot|rimworld|wimworld|"
    r"norton|批准技能|"
    r"打開|開啟|開\s*(chrome|edge|gmail|calendar)|"
    r"commit|push|pull\s*request|"
    r"記住|入\s*memory|冷記憶|"
    r"\breal\b|係咪真|是不是真|假新聞|標題黨|"
    r"幫我改|幫我加|幫我修|寫碼|寫\s*code|debug|"
    r"成交|平倉|持倉|市場台|日内波|日內波|報價台"
    r")",
    re.I,
)
SIMPLE_CHAT_MAX = 280


def looks_simple_chat(text: str) -> bool:
    """知識／閒聊／解釋：Cursor --mode ask，唔開 agent 工具。"""
    t = (text or "").strip()
    if not t or len(t) > SIMPLE_CHAT_MAX:
        return False
    if FULL_BRAIN_RE.search(t) or FORCE_CLOUD_RE.search(t) or FORCE_LOCAL_RE.search(t):
        return False
    if SEARCH_RE.search(t) or REASON_RE.search(t) or NEED_AGENT_RE.search(t):
        return False
    if re.search(r"https?://|[A-Za-z]:[\\/]", t):
        return False
    if is_local_task(t) or is_cursor_request(t) or is_grok_request(t):
        return False
    return True


ASK_FOLLOWUP_RE = re.compile(
    r"("
    r"\?|？|"
    r"邊個|邊度|邊樣|幾時|幾多|點樣|乜嘢|咩嘢|"
    r"哪[个個裏里]|什么|什麼|怎么|怎麼|"
    r"講清楚|再講|補充|具体|具體|話我知|告诉我|告訴我|"
    r"你想|你要.*(邊|哪|乜|什么|什麼)|"
    r"可唔可以講|可不可以讲"
    r")",
    re.I,
)


def wants_followup(raw_reply: str) -> bool:
    """回覆是否在等用戶補充資料。"""
    raw = raw_reply or ""
    if config.WAIT_USER_TAG in raw:
        return True
    # 剝走標記後仍係問句／要補充
    cleaned = for_speech(raw)
    if not cleaned:
        return False
    if cleaned.endswith(("?", "？")):
        return True
    return bool(ASK_FOLLOWUP_RE.search(cleaned)) and len(cleaned) < 80


def for_speech(text: str) -> str:
    """清走 markdown／引用／模型特殊 token，方便朗讀。"""
    text = (text or "").replace(config.WAIT_USER_TAG, "")
    # 唔好朗讀 Grok CLI JSON
    stripped = text.lstrip()
    if stripped.startswith("{") and ("stopReason" in text or '"text"' in text[:80]):
        return ""
    text = SPECIAL_TOKEN_RE.sub("", text)
    text = CITE_RE.sub("", text)
    text = MD_LINK_RE.sub(r"\1", text)
    text = re.sub(r"^\s*\|.*\|\s*$", "", text, flags=re.M)
    held: list[str] = []

    def _hold_path(match: re.Match) -> str:
        held.append(_speech_filename(match))
        return f"\x00P{len(held) - 1}\x00"

    text = WIN_PATH_RE.sub(_hold_path, text)
    text = MD_NOISE_RE.sub("", text)
    text = text.replace("|", " ")
    for i, name in enumerate(held):
        text = text.replace(f"\x00P{i}\x00", name)
    return re.sub(r"\s+", " ", text).strip()


def _speech_filename(match: re.Match) -> str:
    raw = match.group(0).rstrip(".,;:)\\/")
    name = raw.replace("\\", "/").rstrip("/").split("/")[-1]
    return name or "檔案"


def split_sentences(buffer: str) -> tuple[list[str], str]:
    """從 buffer 抽出完整句子，回傳 (sentences, remainder)。"""
    parts = SENTENCE_END_RE.split(buffer)
    if len(parts) <= 1:
        # 冇句號但已經好長 → 喺逗號切開，避免等太耐先開口
        if len(buffer) >= 36 and any(c in buffer for c in "，,、"):
            for sep in ("，", ",", "、"):
                if sep in buffer:
                    i = buffer.rfind(sep)
                    if i >= 12:
                        return [buffer[: i + 1].strip()], buffer[i + 1 :]
        return [], buffer
    *done, rest = parts
    sentences = [p.strip() for p in done if p and p.strip()]
    return sentences, rest


PROCESS_TALK_RE = re.compile(
    r"("
    r"我(而家)?(上網|睇吓|睇下|搜吓|查吓|搵吓|改緊|寫緊|喺本機|檢查|再查|再睇|再搜)|"
    r"我上網搵|"
    r"我睇吓檔|"
    r"我搜吓程式|"
    r"我喺本機做|"
    r"先睇冷記憶|"
    r"而家去網絡|"
    r"網絡全盤搜|"
    r"再對一次"
    r")",
)
RESULT_KEEP_RE = re.compile(r"(已經打開|已打開|完成|失敗|記住|記低咗|結果)")


def is_process_talk(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return True
    if RESULT_KEEP_RE.search(s):
        return False
    if PROCESS_TALK_RE.search(s) and len(s) < 160:
        return True
    return False


def _tool_phase(tool_name: str) -> str:
    name = (tool_name or "").lower()
    if any(k in name for k in ("web_search", "search_tool", "web_fetch", "grep")):
        return "search"
    if any(k in name for k in ("read_file", "list_dir")):
        return "search"
    if any(k in name for k in ("run_terminal", "bash", "write", "search_replace", "edit")):
        return "exec"
    return "think"


def _tool_status_speech(tool_name: str) -> str:
    phase = _tool_phase(tool_name)
    return {
        "search": "正在搜索資源中。",
        "exec": "正在執行用戶指令。",
        "think": "正在思考中。",
    }.get(phase, "正在思考中。")


class Brain:
    def __init__(self, provider: str | None = None, model: str | None = None):
        from .memory import MEMORY_FILE, ensure_dir, system_with_memory
        from .brain_switch import apply_saved, current_provider

        apply_saved()
        self.mode = (provider or current_provider() or config.BRAIN_PROVIDER).lower()
        self.history: list[dict] = [{"role": "system", "content": system_with_memory()}]
        self._ollama = None
        self._ollama_model = model if self.mode == "ollama" else None
        self._grok = None
        self._grok_model = model if self.mode in {"grok", "openrouter"} else None
        self.last_raw_reply = ""  # 保留連結／引用，畀彈窗用
        self.last_used_search = False

        if self.mode in {"ollama", "hybrid"}:
            self._init_ollama(self._ollama_model)
        if self.mode in {"grok", "hybrid"}:
            try:
                self._init_grok(self._grok_model)
            except Exception as exc:
                if self.mode == "grok":
                    raise
                print(f"[brain] Grok API 未就緒（hybrid 會喺需要時再試）：{exc}")
        if self.mode == "openrouter":
            try:
                self._init_openrouter(self._grok_model)
            except Exception as exc:
                print(f"[brain] OpenRouter 未就緒：{exc}")

        label = {
            "grokcli": f"Grok Build CLI（{getattr(config, 'GROK_CLI_MODEL', config.GROK_MODEL)}）",
            "copilot": f"Copilot CLI（{getattr(config, 'COPILOT_CLI_MODEL', 'auto')}）",
            "copilotcli": f"Copilot CLI（{getattr(config, 'COPILOT_CLI_MODEL', 'auto')}）",
            "cursor": f"Cursor CLI（{getattr(config, 'CURSOR_CLI_MODEL', '') or 'default'}）",
            "cursorcli": f"Cursor CLI（{getattr(config, 'CURSOR_CLI_MODEL', '') or 'default'}）",
            "hybrid": f"hybrid（日常 {self._ollama_model}，升級 {config.GROK_MODEL}）",
            "ollama": f"Ollama（{self._ollama_model}）",
            "grok": f"Grok API（{self._grok_model}）",
            "openrouter": f"OpenRouter（{getattr(config, 'BRAIN_MODELS', {}).get('openrouter', 'x-ai/grok-4')}）",
        }.get(self.mode, self.mode)
        print(f"[brain] {label}")
        try:
            ensure_dir()
            print(f"[memory] 冷記憶：{MEMORY_FILE}")
            from .brain_vault import BRAIN_DIR, ensure_brain

            ensure_brain()
            print(f"[memory] 第二大腦：{BRAIN_DIR}")
        except Exception as exc:
            print(f"[memory] 未能準備 {MEMORY_FILE}：{exc}")

    def sync_mode(self) -> None:
        """換腦後同步 self.mode。"""
        from .brain_switch import current_provider

        new = current_provider()
        if new == self.mode:
            return
        self.mode = new
        if new in {"ollama", "hybrid"} and self._ollama is None:
            self._init_ollama(None)
        if new in {"grok", "hybrid"} and self._grok is None:
            try:
                self._init_grok(None)
            except Exception as exc:
                print(f"[brain] sync grok：{exc}")
        if new == "openrouter":
            try:
                self._init_openrouter(None)
            except Exception as exc:
                print(f"[brain] sync openrouter：{exc}")
        print(f"[brain] 已切換至 {new}")

    @property
    def provider(self) -> str:
        return self.mode

    @property
    def model(self) -> str:
        if self.mode in {"grokcli", "grok-cli", "cli"}:
            return getattr(config, "GROK_CLI_MODEL", config.GROK_MODEL)
        if self.mode in {"copilot", "copilotcli", "ghcopilot"}:
            return getattr(config, "COPILOT_CLI_MODEL", "auto")
        if self.mode in {"cursor", "cursorcli", "cursor-cli", "cursoragent"}:
            return getattr(config, "CURSOR_CLI_MODEL", "") or "default"
        if self.mode == "hybrid":
            return f"{self._ollama_model}+{config.GROK_MODEL}"
        if self.mode == "grok":
            return self._grok_model or config.GROK_MODEL
        if self.mode == "openrouter":
            return (config.BRAIN_MODELS or {}).get("openrouter", "x-ai/grok-4")
        return self._ollama_model or config.OLLAMA_MODEL

    # ---- Grok / xAI ----
    def _init_grok(self, model: str | None) -> None:
        from openai import OpenAI

        if not config.XAI_API_KEY:
            raise RuntimeError("未設定 XAI_API_KEY（hybrid 升級／純 Grok 模式需要）")
        self._grok_model = model or config.GROK_MODEL
        self._grok = OpenAI(api_key=config.XAI_API_KEY, base_url=config.XAI_BASE_URL)

    def _init_openrouter(self, model: str | None) -> None:
        from openai import OpenAI

        key = (config.OPENROUTER_API_KEY or "").strip()
        if not key:
            raise RuntimeError("未設定 OPENROUTER_API_KEY")
        self._grok_model = model or (config.BRAIN_MODELS or {}).get(
            "openrouter", "x-ai/grok-4"
        )
        self._grok = OpenAI(
            api_key=key,
            base_url="https://openrouter.ai/api/v1",
            default_headers={
                "HTTP-Referer": "https://github.com/jarvis-local",
                "X-Title": "Ada AI Assistant",
            },
        )

    def _ensure_grok(self) -> None:
        if self._grok is None:
            self._init_grok(None)

    def _think_grok(self, user_text: str, *, search: bool) -> str:
        self._ensure_grok()
        ask = user_text
        if search:
            ask = (
                user_text
                + "\n\n請用簡短口語回答，並在文末用 markdown 列出 2 至 5 個來源連結，"
                "格式：[標題](https://...)。"
            )
        self.history.append({"role": "user", "content": ask})
        # Responses API：內建 web_search，伺服器端自動搜再答
        if search:
            tools = [{"type": "web_search"}]
            if config.GROK_X_SEARCH:
                tools.append({"type": "x_search"})
            resp = self._grok.responses.create(
                model=self._grok_model,
                input=self.history,
                tools=tools,
                temperature=0.6,
                extra_body={"reasoning_effort": config.GROK_REASONING_SEARCH},
            )
            reply = (getattr(resp, "output_text", None) or "").strip()
            if not reply:
                reply = _extract_responses_text(resp)
        else:
            resp = self._grok.chat.completions.create(
                model=self._grok_model,
                messages=self.history,
                temperature=0.6,
                extra_body={"reasoning_effort": config.GROK_REASONING},
            )
            reply = (resp.choices[0].message.content or "").strip()

        raw = SPECIAL_TOKEN_RE.sub("", reply).strip()
        self.last_raw_reply = raw
        self.last_used_search = bool(search)
        clean = for_speech(raw)
        self.history.append({"role": "assistant", "content": clean})
        self._trim()
        return clean

    # ---- Ollama ----
    def _init_ollama(self, model: str | None) -> None:
        import ollama

        host = config.OLLAMA_HOST
        for wildcard in ("0.0.0.0", "[::]", "::"):
            if wildcard in host:
                host = host.replace(wildcard, "127.0.0.1")
        self._ollama_model = model or config.OLLAMA_MODEL
        self._ollama = ollama.Client(host=host)
        try:
            self._ollama.show(self._ollama_model)
        except Exception:
            print(f"[brain] 未有 {self._ollama_model}，嘗試 pull…")
            self._ollama.pull(self._ollama_model)
        # 預熱：把權重載入 GPU／記憶體，避免第一句特別慢
        try:
            print("[brain] 預熱本地模型…")
            self._ollama.chat(
                model=self._ollama_model,
                messages=[{"role": "user", "content": "hi"}],
                think=False,
                keep_alive=config.OLLAMA_KEEP_ALIVE,
                options={"temperature": 0, "num_predict": 1},
            )
        except TypeError:
            self._ollama.chat(
                model=self._ollama_model,
                messages=[{"role": "user", "content": "hi"}],
                options={"temperature": 0, "num_predict": 1},
            )
        except Exception as exc:
            print(f"[brain] 預熱略過：{exc}")

    def _ollama_options(self) -> dict:
        return {
            "temperature": 0.6,
            "num_predict": config.OLLAMA_NUM_PREDICT,
        }

    def _think_ollama(self, user_text: str) -> str:
        return "".join(self._stream_ollama(user_text))

    def _stream_ollama(self, user_text: str):
        """串流產出完整句子（generator）。"""
        self.history.append({"role": "user", "content": user_text})
        kwargs = dict(
            model=self._ollama_model,
            messages=self.history,
            stream=True,
            keep_alive=config.OLLAMA_KEEP_ALIVE,
            options=self._ollama_options(),
        )
        try:
            stream = self._ollama.chat(**kwargs, think=config.OLLAMA_THINK)
        except TypeError:
            stream = self._ollama.chat(**kwargs)

        buf = ""
        raw_full = ""
        full = []
        self.last_used_search = False
        for chunk in stream:
            msg = chunk.get("message") if isinstance(chunk, dict) else getattr(chunk, "message", None)
            if msg is None:
                continue
            # 只取最終答案 content；thinking 唔好朗讀（尤其 gpt-oss）
            piece = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", None)
            if not piece:
                continue
            raw_full += piece
            buf += piece
            sentences, buf = split_sentences(buf)
            for s in sentences:
                s = for_speech(s)
                if s:
                    full.append(s)
                    yield s
        tail = for_speech(buf)
        if tail:
            full.append(tail)
            yield tail
        raw_full = self._absorb_reply(raw_full)
        self.last_raw_reply = SPECIAL_TOKEN_RE.sub("", raw_full).strip()
        reply = for_speech("".join(full))
        if not reply:
            reply = "對唔住，我一時之間諗唔到點答。"
        self.history.append({"role": "assistant", "content": reply})
        self._trim()

    def _stream_grok(self, user_text: str, *, search: bool):
        """Grok：搜尋唔好串流（要等工具）；普通對話可串流。"""
        if search:
            yield self._think_grok(user_text, search=True)
            return

        self._ensure_grok()
        self.history.append({"role": "user", "content": user_text})
        stream = self._grok.chat.completions.create(
            model=self._grok_model,
            messages=self.history,
            temperature=0.6,
            stream=True,
            extra_body={"reasoning_effort": config.GROK_REASONING},
        )
        buf = ""
        raw_full = ""
        full = []
        self.last_used_search = False
        for event in stream:
            delta = event.choices[0].delta.content or ""
            if not delta:
                continue
            raw_full += delta
            buf += delta
            sentences, buf = split_sentences(buf)
            for s in sentences:
                s = for_speech(s)
                if s:
                    full.append(s)
                    yield s
        tail = for_speech(buf)
        if tail:
            full.append(tail)
            yield tail
        raw_full = self._absorb_reply(raw_full)
        self.last_raw_reply = SPECIAL_TOKEN_RE.sub("", raw_full).strip()
        reply = for_speech("".join(full)) or "……"
        self.history.append({"role": "assistant", "content": reply})
        self._trim()

    # ---- 共用 ----
    def _trim(self) -> None:
        keep = 1 + 2 * config.MAX_HISTORY_TURNS
        if len(self.history) > keep:
            self.history = [self.history[0]] + self.history[-(keep - 1) :]

    def refresh_memory(self) -> None:
        from .memory import system_with_memory

        prompt = system_with_memory()
        if self.history and self.history[0].get("role") == "system":
            self.history[0]["content"] = prompt
        else:
            self.history.insert(0, {"role": "system", "content": prompt})

    def _absorb_reply(self, raw_full: str) -> str:
        from .memory import absorb_tags

        raw, saved = absorb_tags(raw_full)
        if saved:
            print(f"[memory] 模型寫入 {len(saved)} 條冷記憶")
            self.refresh_memory()
        return raw

    def think(self, user_text: str, force_local: bool = False) -> str:
        return "".join(self.think_stream(user_text, force_local=force_local))

    def think_stream(self, user_text: str, force_local: bool = False):
        """串流句子。grokcli 模式全程走 Grok Build CLI。"""
        self.sync_mode()
        if self.mode in {"grokcli", "grok-cli", "cli"}:
            simple = looks_simple_chat(user_text)
            effort = "low" if simple else "high"
            try:
                from .cookie import is_strong_hit

                if not simple and is_strong_hit(user_text):
                    effort = "medium"
            except Exception:
                pass
            lane = "fast" if simple else "verify"
            if simple and not getattr(config, "GROK_CLI_FAST_SIMPLE", True):
                lane = None
            if (not simple) and not getattr(config, "GROK_CLI_VERIFY_COMPLEX", True):
                lane = None
            yield from self._stream_grok_cli(user_text, reasoning=effort, lane=lane)
            return
        if self.mode in {"copilot", "copilotcli", "ghcopilot"}:
            yield from self._stream_copilot_cli(user_text)
            return
        if self.mode in {"cursor", "cursorcli", "cursor-cli", "cursoragent"}:
            ask_mode = None
            if getattr(config, "CURSOR_CLI_ASK_SIMPLE", True) and looks_simple_chat(user_text):
                ask_mode = "ask"
            yield from self._stream_cursor_cli(user_text, mode=ask_mode)
            return
        if force_local or self.mode == "ollama":
            yield from self._stream_ollama(user_text)
            return
        if self.mode in {"grok", "openrouter"}:
            _, need_search = route(user_text)
            yield from self._stream_grok(user_text, search=need_search and self.mode == "grok")
            return

        backend, need_search = route(user_text)
        if backend == "ollama":
            yield from self._stream_ollama(user_text)
            return

        print(f"[brain] ↑ 升級 Grok（search={need_search}）")
        try:
            yield from self._stream_grok(user_text, search=need_search)
        except Exception as exc:
            print(f"[brain] Grok 失敗，退回本地：{exc}")
            if self.history and self.history[-1].get("role") == "user":
                self.history.pop()
            yield from self._stream_ollama(user_text)

    def _stream_copilot_cli(self, user_text: str, *, reasoning: str | None = None):
        from .copilot_cli import ask_stream

        yield from self._stream_agent_cli(
            user_text, ask_stream=ask_stream, label="Copilot CLI", reasoning=reasoning
        )

    def _stream_cursor_cli(
        self, user_text: str, *, reasoning: str | None = None, mode: str | None = None
    ):
        from .cursor_cli import ask_stream

        extra = {"mode": mode} if mode else {}
        yield from self._stream_agent_cli(
            user_text, ask_stream=ask_stream, label="Cursor CLI", reasoning=reasoning, **extra
        )

    def _stream_grok_cli(
        self, user_text: str, *, reasoning: str | None = None, lane: str | None = None
    ):
        from .grok_cli import ask_stream

        extra = {"lane": lane} if lane else {}
        yield from self._stream_agent_cli(
            user_text, ask_stream=ask_stream, label="Grok Build", reasoning=reasoning, **extra
        )

    def _stream_agent_cli(
        self, user_text: str, *, ask_stream, label: str, reasoning: str | None = None, **extra
    ):
        self.history.append({"role": "user", "content": user_text})
        raw_full = ""
        buf = ""
        spoken: list[str] = []
        answers: list[str] = []
        started = time.monotonic()
        said_think = False
        phase = ""
        search_said = False
        search_ok = False
        exec_said = False
        last_hud = 0.0

        def _hud(body: str, *, done: bool = False) -> None:
            nonlocal last_hud
            now = time.monotonic()
            if not done and now - last_hud < 0.28:
                return
            last_hud = now
            try:
                from .graph_bridge import push_stream

                push_stream(user=user_text, body=body, done=done)
            except Exception:
                pass

        def _speak(s: str):
            s = for_speech(s)
            if not s:
                return
            spoken.append(s)
            return s

        _hud("正在思考中…", done=False)
        try:
            for kind, data in ask_stream(
                user_text,
                history=self.history[:-1],
                reasoning=reasoning,
                **extra,
            ):
                if (
                    not said_think
                    and time.monotonic() - started >= 2.5
                    and not answers
                ):
                    said_think = True
                    s = _speak("正在思考中。")
                    if s:
                        yield s
                if kind == "text":
                    raw_full += data
                    buf += data
                    _hud(raw_full, done=False)
                    sentences, buf = split_sentences(buf)
                    for s0 in sentences:
                        s = for_speech(s0)
                        if not s:
                            continue
                        if is_process_talk(s):
                            continue
                        answers.append(s)
                    continue
                if kind != "tool":
                    continue
                sentences, buf = split_sentences(buf)
                for s0 in sentences:
                    s = for_speech(s0)
                    if s and not is_process_talk(s):
                        answers.append(s)
                tail = for_speech(buf)
                buf = ""
                if tail and not is_process_talk(tail):
                    answers.append(tail)
                tool_name = data.split("|", 1)[0] if data else ""
                new_phase = _tool_phase(tool_name)
                if not said_think:
                    said_think = True
                    s = _speak("正在思考中。")
                    if s:
                        yield s
                if new_phase == "search" and not search_said:
                    search_said = True
                    s = _speak("正在搜索資源中。")
                    if s:
                        yield s
                elif phase == "search" and new_phase != "search" and not search_ok:
                    search_ok = True
                    s = _speak("搜索成功。")
                    if s:
                        yield s
                if new_phase == "exec" and not exec_said:
                    exec_said = True
                    s = _speak("正在執行用戶指令。")
                    if s:
                        yield s
                phase = new_phase or phase
        except Exception as exc:
            print(f"[brain] {label} 失敗：{exc}")
            msg = str(exc)
            if "卡住" in msg or "逾時" in msg:
                raw = "呢輪好似卡住，已停低。你可以叫我繼續。"
            elif "certificate" in msg.lower() or "UNABLE_TO_VERIFY" in msg or "use-system-ca" in msg:
                raw = "Cursor CLI 連唔上（憑證問題），我而家用系統憑證再試；如果仲係，講換腦 grokcli。"
            elif "未登入" in msg:
                raw = "Cursor CLI 未登入。請喺終端行一次 cursor-agent login。"
            elif "冇口語" in msg or "聽寫太亂" in msg:
                raw = "大腦呢輪冇交出答案。唔係聽唔到你講咩，請再問一次。"
            else:
                raw = f"{label} 而家用唔到，稍後再試。"
            if not spoken and not answers:
                yield raw
            elif "卡住" in msg or "逾時" in msg:
                yield raw
            raw_full = raw_full or raw
        tail = for_speech(buf)
        if tail and not is_process_talk(tail):
            answers.append(tail)
        if search_said and not search_ok:
            s = _speak("搜索成功。")
            if s:
                yield s
        for s in answers:
            spoken.append(s)
            yield s
        if said_think or phase:
            blob = "".join(answers)
            if "完成" not in blob:
                s = _speak("完成。")
                if s:
                    yield s
        from .memory import absorb_tags

        raw, saved = absorb_tags(raw_full)
        if saved:
            print(f"[memory] {label} 寫入 {len(saved)} 條冷記憶")
            self.refresh_memory()
        self.last_raw_reply = SPECIAL_TOKEN_RE.sub("", raw).strip() or " ".join(answers) or " ".join(spoken)
        self.last_used_search = bool(
            re.search(r"https?://|來源|参考|參考", self.last_raw_reply, re.I)
        )
        clean = for_speech(self.last_raw_reply) or " ".join(answers) or " ".join(spoken) or "對唔住，我一時答唔出。"
        _hud(self.last_raw_reply or clean, done=True)
        if not spoken and not answers:
            yield clean
        self.history.append({"role": "assistant", "content": clean})
        self._trim()
        try:
            from .cookie import remember_from_trace

            remember_from_trace(user_text, self.last_raw_reply or clean)
        except Exception:
            pass


def _extract_responses_text(resp) -> str:
    chunks: list[str] = []
    for item in getattr(resp, "output", None) or []:
        for part in getattr(item, "content", None) or []:
            text = getattr(part, "text", None)
            if text:
                chunks.append(text)
    return "\n".join(chunks).strip()
