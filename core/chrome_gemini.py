"""最新版 Chrome「Ask Gemini → Go Live」輔助串接模組。

說明：
Google Chrome 內建的「Ask Gemini」與「Go Live」目前屬於瀏覽器 UI 專屬功能，
官方尚未提供可供本機程式直接上傳音檔或自動擷取回覆文字的公開 API。

本模組提供最順暢的輔助串接工作流：
1. 自動偵測本機最新版 Chrome 執行檔
2. 若選擇本機音檔/影片，自動建立本機 HTML5 播放頁面並以 Chrome 開啟（方便搭配 Ask Gemini → Go Live）
3. 若選擇 YouTube 網址，直接以 Chrome 開啟該影片分頁
4. 提供最佳化的轉錄提示詞，可一鍵複製並貼給 Gemini
5. 將從 Gemini 複製回來的逐字稿自動解析時間軸（支援 HH:MM:SS / HH:MM:NN / SRT / 純文字），直接匯出為 SRT/TXT/VTT/LRC/ASS/JSON/MD
"""
from __future__ import annotations

import html
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional

from core.models import TranscriptSegment
from core.timestamp_formatter import parse_timestamped_text


def find_chrome_executable(custom_path: str = "") -> Optional[str]:
    """尋找本機 Google Chrome 執行檔路徑。"""
    candidates = [
        custom_path.strip(),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        shutil.which("chrome") or "",
        shutil.which("google-chrome") or "",
    ]
    for path in candidates:
        if path and Path(path).exists():
            return path
    return None


def get_chrome_version(chrome_path: str) -> str:
    """在 Windows 上讀取 Chrome 執行檔版本號。"""
    if not chrome_path or os.name != "nt":
        return "未知版本"
    try:
        ps_cmd = f"(Get-Item '{chrome_path}').VersionInfo.ProductVersion"
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        ver = res.stdout.strip()
        return ver or "未知版本"
    except Exception:
        return "未知版本"


def build_gemini_live_prompt(
    language_label: str,
    timestamp_template: str = "HH:MM:SS",
    enable_speakers: bool = False,
) -> str:
    """產生適合貼給 Chrome Ask Gemini / Go Live 的轉錄提示詞。"""
    if enable_speakers:
        speaker_line = (
            f"\n2. 請辨識不同講話人並標註講者（例如 [講者 1]、[講者 2]）。"
            f"\n3. 忠實轉錄原話，不要省略重點，也不要自行改寫或總結。"
            f"\n4. 保持適當標點符號與斷句，方便直接轉成 SRT 字幕。"
            f"\n5. 範例格式：[{timestamp_template}] [講者 1] 這裡是辨識出的句子。"
        )
    else:
        speaker_line = (
            f"\n2. 忠實轉錄原話，不要省略重點，也不要自行改寫或總結。"
            f"\n3. 保持適當標點符號與斷句，方便直接轉成 SRT 字幕。"
            f"\n4. 範例格式：[{timestamp_template}] 這裡是辨識出的句子。"
        )
    return (
        f"請將接下來的音訊／影片內容完整轉錄為「{language_label}」逐字稿。\n"
        f"要求：\n"
        f"1. 每段文字開頭都附上時間軸，格式為 [{timestamp_template}]。{speaker_line}"
    )


def create_local_media_player_page(media_path: str, prompt_text: str) -> str:
    """建立本機 HTML 播放輔助頁面，供 Chrome Ask Gemini → Go Live 分享分頁或同步聆聽。"""
    p = Path(media_path).resolve()
    file_url = p.as_uri()
    is_video = p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".avi"}
    media_tag = (
        f'<video id="player" controls src="{html.escape(file_url)}"></video>'
        if is_video
        else f'<audio id="player" controls src="{html.escape(file_url)}"></audio>'
    )

    page_html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Chrome Ask Gemini / Go Live 轉錄助手 - {html.escape(p.name)}</title>
<style>
  :root {{
    color-scheme: dark;
    --bg: #0f172a;
    --card: #1e293b;
    --accent: #38bdf8;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --border: #334155;
  }}
  body {{
    font-family: "Microsoft JhengHei", system-ui, sans-serif;
    background: var(--bg);
    color: var(--text);
    max-width: 900px;
    margin: 32px auto;
    padding: 0 20px;
    line-height: 1.6;
  }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 24px;
    margin-bottom: 20px;
  }}
  h1 {{ margin-top: 0; font-size: 22px; color: var(--accent); }}
  video, audio {{ width: 100%; border-radius: 10px; margin-top: 12px; }}
  textarea {{
    width: 100%;
    height: 140px;
    background: #0b1120;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px;
    font-size: 14px;
    box-sizing: border-box;
  }}
  button {{
    margin-top: 10px;
    background: var(--accent);
    color: #082f49;
    border: none;
    border-radius: 8px;
    padding: 10px 18px;
    font-weight: bold;
    cursor: pointer;
  }}
  button:hover {{ opacity: 0.9; }}
  .steps {{ color: var(--muted); font-size: 14px; }}
  .steps li {{ margin-bottom: 6px; }}
  .badge {{
    display: inline-block;
    background: #0369a1;
    color: #e0f2fe;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 12px;
    margin-bottom: 8px;
  }}
</style>
</head>
<body>
  <div class="card">
    <span class="badge">Chrome Ask Gemini → Go Live 輔助頁</span>
    <h1>{html.escape(p.name)}</h1>
    {media_tag}
    <p class="steps">檔案路徑：{html.escape(str(p))}</p>
  </div>

  <div class="card">
    <h3>操作步驟</h3>
    <ol class="steps">
      <li>點擊 Chrome 右上角的 <strong>「Ask Gemini」</strong> 按鈕。</li>
      <li>在 Gemini 側邊欄點擊 <strong>「Go Live」</strong>（麥克風即時對話圖示）。</li>
      <li>若要讓 Gemini 聽到本分頁音訊，請使用系統立體聲混音／虛擬麥克風（如 VB-Cable），或直接播放讓麥克風收音。</li>
      <li>複製下方提示詞貼給 Gemini，結束後將回覆文字貼回桌面程式的「Chrome Gemini 匯入」分頁即可轉成 SRT / TXT / VTT。</li>
    </ol>
    <textarea id="prompt" readonly>{html.escape(prompt_text)}</textarea>
    <button onclick="copyPrompt()">一鍵複製轉錄提示詞</button>
    <span id="msg" style="margin-left:12px;color:#4ade80;"></span>
  </div>

<script>
  function copyPrompt() {{
    const el = document.getElementById('prompt');
    el.select();
    navigator.clipboard.writeText(el.value).then(() => {{
      document.getElementById('msg').textContent = '已複製！';
      setTimeout(() => document.getElementById('msg').textContent = '', 2000);
    }});
  }}
</script>
</body>
</html>
"""
    fd, html_path = tempfile.mkstemp(prefix="chrome_gemini_helper_", suffix=".html")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(page_html)
    return html_path


def launch_chrome_with_target(target_url_or_file: str, chrome_path: str = "") -> str:
    """使用最新版 Chrome 開啟目標網址或本機 HTML 輔助頁。"""
    exe = find_chrome_executable(chrome_path)
    if not exe:
        raise FileNotFoundError("找不到 Google Chrome 執行檔，請確認已安裝最新版 Chrome 或在設定中指定路徑。")

    target = target_url_or_file.strip()
    if not (target.startswith("http://") or target.startswith("https://") or target.startswith("file://")):
        target = Path(target).resolve().as_uri()

    subprocess.Popen([exe, "--new-window", target], close_fds=True)
    return exe


def parse_chrome_gemini_transcript(raw_text: str) -> List[TranscriptSegment]:
    """解析使用者從 Chrome Ask Gemini 貼回的逐字稿文字。"""
    return parse_timestamped_text(raw_text, default_duration=4.0)
