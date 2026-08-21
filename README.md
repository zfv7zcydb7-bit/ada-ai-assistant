# J.A.R.V.I.S. — 三語 AI 管家（Phase 1：PC 核心）

支援 **英文、普通話、廣東話** 嘅語音助手。講「Hey Jarvis」喚醒，用任何一種語言問嘢，佢會用同一種語言答你。

**大腦預設：Grok 4.6（xAI API）**；可一鍵切回本地 Ollama。

## 架構

```
咪高峰 → openWakeWord（喚醒詞，離線）
       → SenseVoice（ASR，離線，自動分辨粵/普/英）
       → Grok 4.6（xAI API）← 預設
         或 Ollama 本地模型 ← JARVIS_PROVIDER=ollama
       → edge-tts（粵 / 普 / 英男聲）
       → 喇叭
```

## 快速開始

```powershell
cd "C:\Users\user\AI Agentic\Jarvis"

# 1. 依賴（已裝過可跳過）
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 設定 xAI API Key（必需）
#    去 https://console.x.ai/team/default/api-keys 建立金鑰
$env:XAI_API_KEY = "xai-你的金鑰"

# 3. 啟動
.\.venv\Scripts\python.exe -m jarvis.main
```

首次語音模式會自動下載喚醒詞（約 5MB）同 SenseVoice（約 280MB）到 `models/`。

## 用法

| 模式 | 命令 | 說明 |
|---|---|---|
| 語音 | `python -m jarvis.main` | 講「Hey Jarvis」喚醒 |
| 文字 | `python -m jarvis.main --text` | 打字測試 |
| 靜音 | `python -m jarvis.main --mute` | 語音對話但不朗讀 |
| 切返 Ollama | `$env:JARVIS_PROVIDER="ollama"; python -m jarvis.main` | 離線大腦 |

## 設定

| 環境變數 / 設定 | 預設 | 說明 |
|---|---|---|
| `XAI_API_KEY` | （必需） | [console.x.ai](https://console.x.ai/team/default/api-keys) |
| `JARVIS_PROVIDER` | `grok` | `grok` 或 `ollama` |
| `JARVIS_MODEL` | `grok-4.6` | Grok 模型名（注意係點號 `4.6`） |
| `JARVIS_REASONING` | `low` | `low` / `medium` / `high`；語音建議 `low` 減延遲 |
| `OLLAMA_MODEL` | `qwen3-vl:8b` | 切 Ollama 時用 |
| `WAKE_THRESHOLD` | `0.5` | 喚醒靈敏度 |
| `SILENCE_RMS` | `400` | 環境噪音閾值 |

詳見 `jarvis/config.py`。

## 疑難排解

- **未設定 XAI_API_KEY**：程式會直接報錯並提示申請連結。
- **Grok 回覆慢**：語音已預設 `reasoning=low`；仍慢可試 `$env:JARVIS_MODEL="grok-4.6"` 保持、或暫時 `$env:JARVIS_PROVIDER="ollama"`。
- **公司網絡 SSL**：已內置 `pip-system-certs`。
- **Ollama 連唔上**：`OLLAMA_HOST=0.0.0.0` 時客戶端會自動改用 `127.0.0.1`。
- **中文喚醒詞**：內建係英文 "Hey Jarvis"；可用 [openWakeWord](https://openwakeword.com/) 自訓粵語/中文喚醒。

## 路線圖

- [x] Phase 1 — PC 核心（喚醒 → 三語識別 → **Grok** / Ollama → 三語朗讀）
- [ ] Phase 2 — 桌面 HUD：開機動畫 + 講嘢反應爐特效
- [ ] Phase 3 — iPhone 聯動
- [ ] Phase 4 — 小愛音箱 Pro（LX06）刷 Open-XiaoAI
