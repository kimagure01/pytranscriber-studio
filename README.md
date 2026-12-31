# PyTranscriber Studio

參考 **pyTranscriber** 設計理念製作的多引擎語音與 YouTube 影片轉文字桌面工具（繁體中文介面）。

## 功能特色

1. **雙基礎引擎 + Google Gemini 支援**：
   - **Whisper (`faster-whisper`)**：支援 `tiny`、`base`、`small`、`medium`、`large-v3`、`large-v3-turbo`，自動偵測 NVIDIA GPU (`cuda`) 加速，失敗自動退回 CPU `int8`。
   - **Google Speech Recognition**：免費免 API Key，搭配 FFmpeg 靜音偵測智能切片與重試機制。
   - **Google Gemini API (標準多模態)**：使用官方 `google-genai` SDK，支援長音檔上傳與時間軸逐字稿生成。
   - **Google Gemini Live API (即時串流)**：透過 `client.aio.live.connect` 以 WebSocket 即時串流 16kHz PCM 音訊並收集轉錄文字。
2. **講話人識別（Speaker Diarization）**：
   - 支援「自動偵測」或手動指定 **2～8 位講者**。
   - Whisper / Google SR 使用內建輕量本地聲學特徵分群（FFmpeg + NumPy），無需下載額外大型模型或 HuggingFace Token。
   - Gemini API / Live / Chrome Ask Gemini 會自動在提示詞要求標註講者並解析匯出。
   - 可自訂講者標籤格式（`[{speaker}] {text}`、`{speaker}：{text}`、`{speaker}: {text}`、`({speaker}) {text}`）。
3. **完整時間格式設定（含 `HH:MM:NN`）**：
   - 支援 `HH:MM:SS`、`HH:MM:NN（時:分:秒）`、`[HH:MM:SS]`、`HH:MM:SS,mmm`、`HH:MM:SS.mmm`、`HH:MM:SS.NN（百分秒）`、`HH:MM:SS:ff（影格時間碼）`、`H:MM:SS`、`H時M分S秒`、`MM分SS秒`、`MM:SS`、`MM:SS.cc` 與**自訂模板**。
   - 支援多種時間區間顯示樣式（`[開始 - 結束]`、`開始 - 結束`、`開始 --> 結束`、`[開始]`、`開始~結束`、`僅開始時間`）與 FPS 影格率設定（24 / 25 / 29.97 / 30 / 60）。
   - 介面提供即時完整範例預覽。
4. **多種常見字幕格式匯出**：
   - 支援 `.srt`、`.txt`（可選是否含時間軸）、`.vtt`、`.lrc`、`.ass`、`.json`、`.md`。
5. **最新版 Chrome「Ask Gemini → Go Live」輔助串接**：
   - **說明**：Chrome 內建的「Ask Gemini」與「Go Live」目前屬於瀏覽器 UI 專屬功能，官方尚未開放外部程式自動控制或擷取回覆文字的 API。
   - 本程式提供完整輔助流程：自動偵測本機 Chrome 版本、一鍵開啟 YouTube 網址或本機 HTML5 音訊/影片播放頁、一鍵複製轉錄提示詞，以及將 Gemini 回覆文字貼回程式後自動解析時間軸／講者並匯出 SRT/TXT/VTT 等字幕檔。
6. **YouTube 影片轉檔 + 會員 Cookie 支援**：
   - 透過 `yt-dlp` 下載公開或會員影片（可選「僅音訊」或「完整影片 MP4」，並可選擇是否保留影音檔）。
   - 支援三種 Cookie 方式：
     1. 選擇 `cookies.txt`（Netscape 格式，最穩定）
     2. 直接貼上 Cookie 文字（支援 Netscape、JSON 或 `SAPISID=...; SID=...`）
     3. 從本機瀏覽器讀取（Chrome / Edge / Firefox）

## 啟動方式

雙擊 [run.cmd](run.cmd) 或 [run.bat](run.bat)（皆為純 ASCII 並會自動偵測已安裝相依套件的 Python 直譯器），或在終端機執行：

```powershell
python app.py
```

## 相依套件安裝

```powershell
python -m pip install -r requirements.txt
```

需要系統已安裝 **FFmpeg**（`ffmpeg` 與 `ffprobe` 需在 PATH 中）。

## 測試

```powershell
python -m unittest discover -s tests -v
```
