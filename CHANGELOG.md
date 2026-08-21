# Ada 2.3 更新日誌（家用 2026-08-21）

搬返屋企／公司機升級：覆蓋 Ada 源碼（`jarvis/`、`scripts/`、`.cursor/`、`requirements.txt`）。**唔好覆蓋 `.env`**——屋企繼續 `JARVIS_PROVIDER=grokcli`，公司機繼續 Cursor／Copilot。**冇打包記憶目錄**（`D:\Ada AI Assistant` 或公司 `%USERPROFILE%\Ada AI Assistant`）。

## 2.3 相對 2.2

- **快答／深查分線**：簡單閒聊走快答（低推理、唔開工具）；複雜任務走多源驗證，唔好沿住舊對話估答案。
- **Cursor CLI**：簡單問答用 `--mode ask`（唔開工具／MCP），對齊 IDE 閒聊速度；要全程 agent 設 `JARVIS_CURSOR_ASK_SIMPLE=0`。
- **Grok CLI**：快答 lane 禁 subagent／寫檔／終端；複雜 lane 強制核對成交、天氣、行程等事實。
- **記憶**：快答只用精簡事實，唔塞成個 vault。
- **光球對話欄**：可拖大、開 tab（對話／過程／自動化／總結／記憶／連線）；縮小掣貼近光環，唔再黐透明角落。

## 屋企對照

| 項目 | 公司機 | 家用 |
| --- | --- | --- |
| 大腦 | Cursor CLI（可退回 Copilot CLI） | Grok Build CLI |
| 啟動 | `scripts\start_ada.cmd` | `scripts\start_jarvis.ps1` |
| 記憶 | `%USERPROFILE%\Ada AI Assistant` | 家用 `D:\Ada AI Assistant`（若有） |

---

# Ada 2.2 更新日誌（公司機 2026-08-17）

搬返屋企升級：解壓後覆蓋家用 Ada 源碼（`jarvis/`、`scripts/`、`.cursor/`、`requirements.txt`）。**唔好覆蓋屋企 `.env`**——繼續 `JARVIS_PROVIDER=grokcli`。**冇打包公司專案記憶**（HKUST／NRB3／FSD 等留喺公司機）。

## 2.2 相對 2.1

- 公司機大腦改用 **Cursor CLI**（bundled `node.exe` + `index.js`）。PATH 上 `agent.exe` 係 Grok，唔好用。可退回 Copilot CLI。
- 唔再復讀人設／規則；問底層模型只答 Cursor CLI／模型名。搜檔過程句唔朗讀，只講最後結果。
- 光球：**單擊**開／關漂浮對話欄（細球唔放大）；**雙擊**放大／縮小。對話欄同 HUD 可即時靜音／停口。
- 宇宙／圖譜去重：同一工作話題合併，跟進句唔開新題。
- 新檔：`jarvis/cursor_cli.py`、`jarvis/orb_chat.py`、`scripts/start_ada.cmd`。

## 屋企對照

| 項目 | 公司機 | 家用 |
| --- | --- | --- |
| 大腦 | Cursor CLI（可退回 Copilot CLI） | Grok Build CLI |
| 啟動 | `scripts\start_ada.cmd` | `scripts\start_jarvis.ps1` |
| 記憶 | `%USERPROFILE%\Ada AI Assistant` | 家用 `D:\Ada AI Assistant`（若有） |

---

# Ada 2.1 更新日誌（公司機 2026-08-17）

搬返屋企升級：用呢份 OneDrive 快照覆蓋家用 Ada 源碼（`jarvis/`、`scripts/`、`web/`），`.env` 唔好覆蓋——屋企繼續 `JARVIS_PROVIDER=grokcli`。

## 公司機必備

- 大腦改用 GitHub Copilot CLI（Zscaler 環境 Grok 唔通）。啟動：`scripts\start_ada.cmd`（公司 PowerShell 禁 unsigned `.ps1`）。
- `.env`：`JARVIS_PROVIDER=cursor`（或 `copilot`）、Zscaler `JARVIS_ZSCALER_CA`、記憶目錄 `C:\Users\<你>\Ada AI Assistant`。
- Cursor CLI：用 Cursor 自帶 `cursor-agent`（node.exe + index.js）。**唔好用 PATH 上嘅 `agent.exe`**——呢部機嗰個係 Grok。第一次要 `cursor-agent login`（瀏覽器）或設 `CURSOR_API_KEY`。
- 喚醒／Whisper：`HF_HUB_DISABLE_XET=1`，模型放本機 `Ada AI Assistant\models`，避免 OneDrive + HuggingFace Xet 403。

## 復讀機／截斷（Copilot）

- **唔好經 `copilot.cmd`**：Windows `cmd.exe` 會喺第一個換行截斷 `-p`，Copilot 只收到人設第一句。改為直接開 `copilot.exe`。
- 用戶任務放 prompt 第一行；cwd 用家目錄，唔好困喺 Ada source。
- `auto` 模型唔好傳 `--effort high`（會直接失敗）。
- JSON 解析只抽 `assistant.message`，忽略 `user.message`／`system.message` 回放（否則會朗讀人設）。
- `assistant.turn_end` 唔等於 session 完；提早停會殺掉仲喺度搵檔嘅 Copilot。
- 口語唔好朗讀完整 `C:\Users\...` 路徑（只講檔名＋資料夾）；書面 markdown 先寫路徑。對話歷史會剝路徑，避免下一句又再搜舊檔。

## HUD／光球

- Ask 欄 placeholder 跟住當前大腦（Copilot CLI / Grok Build CLI），唔再寫死 Grok 4.6。
- 靜音（唔播讀）：光球右鍵，或 HUD 輸入欄右側「播讀／靜音」。設定存 `Ada AI Assistant\voice_prefs.json`。
- 「過程」只記有用步驟（指令說明、結果路徑預覽），唔再刷幾十行 `Status powershell`。
- **單擊光球**開／關漂浮對話欄（細球都唔會放大）；**雙擊**先放大／縮小。對話欄右上角可即時靜音／播讀（停口唔等呢句讀完）。右鍵亦有「漂浮對話欄」。

## 宇宙／圖譜

- 同一件事唔再開一堆節點：HKUST FSD／EPD letter 合併；跟進句（「可以詳細點解釋嗎」）同貼上信件唔獨立成題。
- 工作關鍵詞包括 HKUST／NRB3／迪士尼，唔再誤丟去「技術／其他」。
- 圖譜用合併後嘅話題目錄，唔再每份 md、每個 wikilink stub、每條冷記憶都散開。大腦節點顯示當前 provider（Copilot／Grok）。

## 其他

- Outlook：新版 pywin32 冇 `IID_IMessageFilter` 就跳過，唔好每輪噴錯。
- 公司彈窗「software is out of date」：WSP 管控 Copilot／Node／PowerShell，撳 OK 暫時用；已避免對成個用戶主目錄做巨型遞迴掃描。

## 屋企對照

| 項目 | 公司機 | 家用 |
| --- | --- | --- |
| 大腦 | Cursor CLI（可退回 Copilot CLI） | Grok Build CLI |
| 啟動 | `scripts\start_ada.cmd` | `scripts\start_jarvis.ps1` |
| 記憶 | `%USERPROFILE%\Ada AI Assistant` | 家用 `D:\Ada AI Assistant`（若有） |
