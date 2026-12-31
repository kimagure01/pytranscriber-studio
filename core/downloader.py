"""YouTube 影音下載與 Cookie 管理模組（使用 yt-dlp）。

支援：
- 選擇 Netscape cookies.txt 檔案
- 直接貼上 Cookie（支援 Netscape 格式、HTTP Cookie header 如 `SAPISID=...; SID=...`、或 JSON 格式）
- 直接從本機瀏覽器讀取（Chrome / Edge / Firefox）
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from core.subtitle_exporter import sanitize_filename


@dataclass
class DownloadResult:
    media_path: str
    title: str
    duration: float
    uploader: str = ""
    webpage_url: str = ""
    is_temp: bool = False


def is_youtube_url(text: str) -> bool:
    t = text.strip().lower()
    return (
        t.startswith("http://")
        or t.startswith("https://")
    ) and any(domain in t for domain in ("youtube.com", "youtu.be", "youtube-nocookie.com"))


def convert_raw_cookie_to_netscape(raw_text: str, default_domain: str = ".youtube.com") -> str:
    """將使用者貼上的 Cookie 文字轉為 yt-dlp 支援的 Netscape cookies.txt 格式。"""
    text = raw_text.strip()
    if not text:
        raise ValueError("Cookie 內容為空。")

    # 1. 已經是 Netscape cookies.txt 格式（含 tab 分隔 7 欄位）
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if any(ln.startswith("# Netscape HTTP Cookie File") for ln in lines) or any(
        len(ln.split("\t")) >= 7 for ln in lines if not ln.startswith("#")
    ):
        if not text.startswith("# Netscape HTTP Cookie File"):
            return "# Netscape HTTP Cookie File\n" + text + "\n"
        return text + "\n"

    # 2. JSON 格式（如 EditThisCookie / Cookie-Editor 匯出）
    if text.startswith("[") or text.startswith("{"):
        try:
            data = json.loads(text)
            if isinstance(data, dict) and "cookies" in data:
                data = data["cookies"]
            if isinstance(data, list):
                out_lines = ["# Netscape HTTP Cookie File"]
                default_exp = int(time.time()) + 86400 * 365
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    domain = str(item.get("domain", default_domain))
                    include_sub = "TRUE" if domain.startswith(".") else "FALSE"
                    path = str(item.get("path", "/"))
                    secure = "TRUE" if item.get("secure", True) else "FALSE"
                    exp = item.get("expirationDate", item.get("expires", default_exp))
                    try:
                        exp_int = int(float(exp)) if exp else default_exp
                    except (TypeError, ValueError):
                        exp_int = default_exp
                    name = str(item.get("name", "")).strip()
                    value = str(item.get("value", "")).strip()
                    if name:
                        out_lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{exp_int}\t{name}\t{value}")
                if len(out_lines) > 1:
                    return "\n".join(out_lines) + "\n"
        except json.JSONDecodeError:
            pass

    # 3. 瀏覽器開發者工具複製的 Cookie Header 字串（key=value; key2=value2）
    if text.lower().startswith("cookie:"):
        text = text[7:].strip()

    out_lines = ["# Netscape HTTP Cookie File"]
    expiry = int(time.time()) + 86400 * 365
    for part in text.replace("\n", ";").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if name:
            out_lines.append(f"{default_domain}\tTRUE\t/\tTRUE\t{expiry}\t{name}\t{value}")

    if len(out_lines) <= 1:
        raise ValueError("無法解析貼上的 Cookie 格式，請確認為 cookies.txt、JSON 或 name=value; 格式。")
    return "\n".join(out_lines) + "\n"


def prepare_cookie_file(
    cookie_mode: str,
    cookie_file_path: str = "",
    cookie_raw_text: str = "",
) -> tuple[Optional[str], Optional[tuple[str]], Optional[str]]:
    """準備 yt-dlp Cookie 設定。

    回傳：(cookiefile_path, cookiesfrombrowser_tuple, temp_file_to_cleanup)
    """
    if cookie_mode == "不使用 Cookie":
        return None, None, None

    if cookie_mode == "選擇 cookies.txt 檔案":
        if not cookie_file_path or not Path(cookie_file_path).exists():
            raise FileNotFoundError("指定的 cookies.txt 檔案不存在，請重新選擇。")
        return cookie_file_path, None, None

    if cookie_mode == "直接貼上 Cookie 文字":
        netscape_text = convert_raw_cookie_to_netscape(cookie_raw_text)
        fd, temp_path = tempfile.mkstemp(prefix="yt_cookies_", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(netscape_text)
        return temp_path, None, temp_path

    browser_map = {
        "從瀏覽器讀取 (Chrome)": ("chrome",),
        "從瀏覽器讀取 (Edge)": ("edge",),
        "從瀏覽器讀取 (Firefox)": ("firefox",),
    }
    if cookie_mode in browser_map:
        return None, browser_map[cookie_mode], None

    return None, None, None


def download_youtube_media(
    url: str,
    output_dir: str,
    download_mode: str = "僅音訊 (較快)",
    keep_media: bool = False,
    cookie_mode: str = "不使用 Cookie",
    cookie_file_path: str = "",
    cookie_raw_text: str = "",
    progress_callback: Optional[Callable[[float, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> DownloadResult:
    """使用 yt-dlp 下載 YouTube 影片或音訊（支援會員 Cookie）。"""
    import yt_dlp

    target_dir = Path(output_dir) if keep_media else Path(tempfile.mkdtemp(prefix="pyt_yt_"))
    target_dir.mkdir(parents=True, exist_ok=True)

    cookiefile, cookiesfrombrowser, temp_cookie_path = prepare_cookie_file(
        cookie_mode=cookie_mode,
        cookie_file_path=cookie_file_path,
        cookie_raw_text=cookie_raw_text,
    )

    def _hook(d: dict) -> None:
        if cancel_check and cancel_check():
            raise RuntimeError("使用者已取消下載。")
        if not progress_callback:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            ratio = (downloaded / total) if total > 0 else 0.0
            speed = d.get("_speed_str", "").strip()
            eta = d.get("_eta_str", "").strip()
            progress_callback(min(0.99, ratio), f"下載中 {ratio*100:.1f}%  {speed}  ETA {eta}")
        elif status == "finished":
            progress_callback(1.0, "下載完成，正在處理檔案...")

    ydl_opts: dict = {
        "outtmpl": str(target_dir / "%(title).100s [%(id)s].%(ext)s"),
        "progress_hooks": [_hook],
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "fragment_retries": 3,
        "remote_components": ["ejs:github"],
    }

    if "僅音訊" in download_mode:
        ydl_opts["format"] = "bestaudio/best"
        ydl_opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]
    else:
        ydl_opts["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
        ydl_opts["merge_output_format"] = "mp4"

    if cookiefile:
        ydl_opts["cookiefile"] = cookiefile
    if cookiesfrombrowser:
        ydl_opts["cookiesfrombrowser"] = cookiesfrombrowser

    try:
        if progress_callback:
            progress_callback(0.02, "正在解析 YouTube 影片資訊...")

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get("title") or "YouTube 影片"
            duration = float(info.get("duration") or 0.0)
            uploader = info.get("uploader") or ""
            webpage_url = info.get("webpage_url") or url

            # 尋找最終輸出的媒體檔
            expected = Path(ydl.prepare_filename(info))
            if "僅音訊" in download_mode:
                candidate = expected.with_suffix(".mp3")
                if candidate.exists():
                    media_path = str(candidate)
                else:
                    media_path = _find_latest_file(target_dir, expected.stem)
            else:
                candidate = expected.with_suffix(".mp4")
                if candidate.exists():
                    media_path = str(candidate)
                elif expected.exists():
                    media_path = str(expected)
                else:
                    media_path = _find_latest_file(target_dir, expected.stem)

        if not media_path or not Path(media_path).exists():
            raise RuntimeError("下載完成但找不到輸出媒體檔案。")

        return DownloadResult(
            media_path=media_path,
            title=sanitize_filename(title, max_len=120),
            duration=duration,
            uploader=uploader,
            webpage_url=webpage_url,
            is_temp=not keep_media,
        )
    finally:
        if temp_cookie_path and Path(temp_cookie_path).exists():
            try:
                Path(temp_cookie_path).unlink()
            except OSError:
                pass


def _find_latest_file(folder: Path, stem_hint: str) -> str:
    files = [p for p in folder.iterdir() if p.is_file()]
    if not files:
        return ""
    matching = [p for p in files if stem_hint[:20] in p.name]
    pool = matching or files
    pool.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return str(pool[0])
