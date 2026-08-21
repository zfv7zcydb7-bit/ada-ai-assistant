"""喚醒短語、確認答覆、ASR 文字清理。"""

from __future__ import annotations

import re
import unicodedata

# 餵 / 喂 + Ada（兼相容舊喚醒 Jarvis／賈維斯）
WAKE_RE = re.compile(
    r"("
    r"喂\s*[，,.]?\s*(ada|愛達|艾達|艾达|阿達|阿达|jarvis|javis|賈維斯|贾维斯)|"
    r"(hey\s+)?(ada|愛達|艾達|艾达|jarvis|javis)|"
    r"愛達|艾達|艾达|賈維斯|贾维斯"
    r")",
    re.I,
)

# 成句淨係喚醒
WAKE_ONLY_RE = re.compile(
    r"^[\s,，.。!！?？]*(喂\s*[，,.]?\s*)?(hey\s+)?"
    r"(ada|愛達|艾達|艾达|阿達|阿达|jarvis|javis|賈維斯|贾维斯)"
    r"[\s,，.。!！?？]*$",
    re.I,
)

# 喚醒後跟指令：抽出指令部分
WAKE_PREFIX_RE = re.compile(
    r"^[\s,，.。!！?？]*(喂\s*[，,.]?\s*)?(hey\s+)?"
    r"(ada|愛達|艾達|艾达|阿達|阿达|jarvis|javis|賈維斯|贾维斯)"
    r"[\s,，.。!！?？]*",
    re.I,
)

YES_RE = re.compile(
    r"("
    r"^(係|系|是|好|要|得|對|对|嗯|啱|可以|確認|确认|繼續|继续|搜|查|上網|上网|"
    r"打開|打开|開|开|"
    r"ok|okay|yes|yeah|yep|yup|sure|confirm|go)([\s的喇啦啊哇呀喔哦嗯!.。!！?？]*)$"
    r"|"
    r"^(係|系|是|好|要|對|对|嗯)\s*(呀|啊|喔|哦|喇|啦|的)?\s*(確認|确认|繼續|继续|搜|查|上網|上网)?$"
    r")",
    re.I,
)
NO_RE = re.compile(
    r"^(唔好|唔使|唔係|唔系|唔是|不要|別|别|取消|算啦?|no|nope|cancel|本地|"
    r"錯|错|唔啱)([\s的喇啦啊哇呀!.。!！?？]*)$",
    re.I,
)

FILLER_RE = re.compile(
    r"^([.。…・·,，!！?？\s]|对|對|嗯|啊|哦|係|是|好|喂|欸|ye+a*h+|yep|yes|ok|okay|uh|um|嗯嗯|は)+$",
    re.I,
)

# SenseVoice 常把英文專有名詞拆開
_EN_GLUE = [
    (r"\byou\s*tube\b", "YouTube"),
    (r"\bwhats?\s*app\b", "WhatsApp"),
    (r"\bg\s*mail\b", "Gmail"),
    (r"\bgoogle\s*mail\b", "Gmail"),
    (r"\bpower\s*point\b", "PowerPoint"),
    (r"\bface\s*book\b", "Facebook"),
    (r"\binsta\s*gram\b", "Instagram"),
    (r"\blinked\s*in\b", "LinkedIn"),
    (r"\bblue\s*tooth\b", "Bluetooth"),
    (r"\bwi[\s\-]*fi\b", "WiFi"),
    (r"\bchat\s*gpt\b", "ChatGPT"),
    (r"\bopen\s*ai\b", "OpenAI"),
    (r"\bx\s*ai\b", "xAI"),
    (r"\bgrok\s*build\b", "Grok Build"),
    (r"\bvs\s*code\b", "VS Code"),
    (r"\bexcel\b", "Excel"),
    (r"入搏\s*memory", "入我 memory"),
    (r"入博\s*memory", "入我 memory"),
    (r"(?<![A-Za-z])loaded\s*estimation(?![A-Za-z])", "load estimation"),
    (r"\bweb\s*fit\b", "Revit"),
    (r"\bwebfit\b", "Revit"),
    (r"\brevit\b", "Revit"),
    (r"\bmep\b", "MEP"),
    (r"\bclp\b", "CLP"),
    (r"\bone\s*drive\b", "OneDrive"),
    (r"\boutlook\b", "Outlook"),
    (r"\bzoom\s*meeting\b", "Zoom meeting"),
    (r"\bgmail\s*check\b", "Gmail Check"),
    (r"\bnorton\b", "Norton"),
]

# 港式口語音譯／普通話字 → 粵語或英文專名
_HK_REPL = [
    ("加维斯", "賈維斯"),
    ("加維斯", "賈維斯"),
    ("佳维斯", "賈維斯"),
    ("佳維斯", "賈維斯"),
    ("家维斯", "賈維斯"),
    ("家維斯", "賈維斯"),
    ("查维斯", "賈維斯"),
    ("查維斯", "賈維斯"),
    ("贾维斯", "賈維斯"),
    ("賈维斯", "賈維斯"),
    ("javis", "jarvis"),
    ("Jarvice", "Jarvis"),
    ("愛達", "Ada"),
    ("艾達", "Ada"),
    ("艾达", "Ada"),
    ("阿達", "Ada"),
    ("阿达", "Ada"),
    ("内存", "內存"),
    ("记忆体", "記憶體"),
    ("几点", "幾點"),
    ("几多点", "幾多點"),
    ("几多點", "幾多點"),
    ("电邮", "電郵"),
    ("邮箱", "信箱"),
    ("打开", "打開"),
    ("诺顿", "Norton"),
    ("諾頓", "Norton"),
    ("技能清单", "技能清單"),
    ("鼠标", "滑鼠"),
    ("鼠標", "滑鼠"),
    ("港斌", "港燈"),
    ("港滨", "港燈"),
    ("抗收藏", "承建商"),
    ("滑圖", "睇圖"),
    ("Documentary", "documentation"),
    ("documentary", "documentation"),
    ("Webfit", "Revit"),
    ("webfit", "Revit"),
    ("帮我", "幫我"),
    ("帮你", "幫你"),
    ("开启", "開啟"),
    ("现在", "而家"),
    ("什麼", "乜嘢"),
    ("什么", "乜嘢"),
    ("怎么样", "點樣"),
    ("怎麼樣", "點樣"),
    ("为什么", "點解"),
    ("為什麼", "點解"),
    ("这个", "呢個"),
    ("這個", "呢個"),
    ("那个", "嗰個"),
    ("那個", "嗰個"),
    ("可以吗", "可唔可以"),
    ("可以嗎", "可唔可以"),
    ("谢谢", "多謝"),
    ("謝謝", "多謝"),
    ("对不起", "對唔住"),
    ("對不起", "對唔住"),
    ("没有", "冇"),
    ("不是", "唔係"),
    ("不要", "唔好"),
    ("不用", "唔使"),
    ("看一下", "睇下"),
    ("看一看", "睇下"),
    ("看看", "睇下"),
    ("看下", "睇下"),
    ("告诉我", "話我知"),
    ("告訴我", "話我知"),
    ("是不是", "係唔係"),
    ("对不对", "啱唔啱"),
    ("對不對", "啱唔啱"),
    ("在哪里", "喺邊"),
    ("在哪裡", "喺邊"),
    ("在哪儿", "喺邊"),
    ("我的", "我嘅"),
    ("你的", "你嘅"),
    ("他的", "佢嘅"),
    ("她的", "佢嘅"),
    ("谷歌", "Google"),
    ("油管", "YouTube"),
    ("臉書", "Facebook"),
    ("脸书", "Facebook"),
    ("面书", "Facebook"),
    ("快勞", "file"),
    ("快劳", "file"),
    ("伊媚兒", "email"),
    ("伊媚儿", "email"),
    ("我個 van", "我個 RAM"),
    ("我个 van", "我個 RAM"),
    ("我個van", "我個 RAM"),
]

_YUE_PARTICLE_RE = re.compile(r"[嘅咗喺唔係冇俾睇嘢咩嚟嗰呢㗎喇囉噃啱咁啲]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _glue_english(t: str) -> str:
    for pat, rep in _EN_GLUE:
        t = re.sub(pat, rep, t, flags=re.I)
    return t


def normalize_asr(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace("Ｊ", "J").replace("ｊ", "j")
    t = _glue_english(t)
    for a, b in _HK_REPL:
        t = t.replace(a, b)
    t = re.sub(r"([我你佢他她它])既", r"\1嘅", t)
    t = re.sub(r"\bjavis\b", "jarvis", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()


def hk_mix_score(text: str) -> float:
    """港式粵語＋英語夾雜愈似，分愈高。"""
    t = (text or "").strip()
    if not t:
        return -100.0
    cjk = len(_CJK_RE.findall(t))
    latin = len(re.findall(r"[A-Za-z]", t))
    score = len(t) * 0.35 + cjk * 1.8 + latin * 0.55
    if _YUE_PARTICLE_RE.search(t):
        score += 12
        score += min(16, len(_YUE_PARTICLE_RE.findall(t)) * 3)
    mandarin_hits = len(re.findall(r"[的了吗]", t))
    yue_hits = len(_YUE_PARTICLE_RE.findall(t))
    if mandarin_hits >= 2 and yue_hits == 0:
        score -= 22
    if cjk >= 1 and latin >= 2:
        score += 16
    if re.search(r"[ぁ-んァ-ン]", t):
        score -= 20
    if len(t) <= 1:
        score -= 20
    return score


def merge_hk_transcripts(yue: str, others: list[str]) -> str:
    """以粵語稿為底，必要時改用中英夾雜更完整嗰條。"""
    base = normalize_asr(yue or "")
    alts = [normalize_asr(x) for x in others if x and x.strip()]
    pool = [base] + alts if base else alts
    if not pool:
        return ""
    return max(pool, key=hk_mix_score)


def is_wake_text(text: str) -> bool:
    t = normalize_asr(text)
    return bool(WAKE_RE.search(t))


def is_wake_only(text: str) -> bool:
    return bool(WAKE_ONLY_RE.match(normalize_asr(text)))


def strip_wake_prefix(text: str) -> str:
    t = normalize_asr(text)
    return WAKE_PREFIX_RE.sub("", t).strip()


def is_filler(text: str) -> bool:
    t = normalize_asr(text)
    return (not t) or bool(FILLER_RE.match(t)) or len(t) <= 1


def is_yes(text: str) -> bool:
    t = normalize_asr(text)
    if not t or is_no(t):
        return False
    if YES_RE.match(t):
        return True
    # 短答／誤聽：整句好短又含肯定詞
    if len(t) <= 8 and re.search(r"(係|系|是|好|要|對|对|嗯|yes|yeah|ok|啱)", t, re.I):
        if re.search(r"(唔|不|别|別|no)", t, re.I):
            return False
        return True
    return False


def is_no(text: str) -> bool:
    t = normalize_asr(text)
    return bool(NO_RE.match(t)) or bool(
        re.match(r"^[\s,，]*(唔|不|别|別|no)\b", t, re.I) and len(t) <= 10
    )


def looks_uncertain(text: str) -> bool:
    """識別結果太短／太怪，值得再確認。"""
    t = normalize_asr(text)
    if len(t) < 2:
        return True
    if is_filler(t):
        return True
    # 大量拉丁亂碼夾粵語短句——但港式夾兩個英文字以上唔算怪
    cjk = len(re.findall(r"[\u4e00-\u9fff]", t))
    latin = len(re.findall(r"[A-Za-z]", t))
    if cjk >= 1 and latin >= 2:
        return False
    if cjk == 0 and len(t) <= 4:
        return True
    return False
