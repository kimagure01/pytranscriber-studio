"""資料結構與常用語言常數定義。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class TranscriptSegment:
    """單一轉錄字幕片段。"""

    start: float  # 開始時間（秒）
    end: float  # 結束時間（秒）
    text: str  # 辨識文字內容
    speaker: str = ""  # 講話人標籤（例如：講者 1、講者 2、主持人）

    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass
class TranscriptionResult:
    """完整轉錄結果。"""

    segments: List[TranscriptSegment] = field(default_factory=list)
    engine: str = ""
    language: str = ""
    source_path: str = ""
    source_title: str = ""
    duration_seconds: float = 0.0
    output_files: List[str] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        lines: List[str] = []
        for seg in self.segments:
            t = seg.text.strip()
            if not t:
                continue
            if seg.speaker:
                lines.append(f"[{seg.speaker}] {t}")
            else:
                lines.append(t)
        return "\n".join(lines)


# 常用語言對照表：(顯示名稱, Whisper/ISO 代碼, Google SR 代碼)
LANGUAGES: List[Dict[str, str]] = [
    {"label": "繁體中文（台灣）", "whisper": "zh", "google": "zh-TW", "gemini": "繁體中文（台灣）"},
    {"label": "簡體中文（中國）", "whisper": "zh", "google": "zh-CN", "gemini": "簡體中文"},
    {"label": "英語（美國）", "whisper": "en", "google": "en-US", "gemini": "English (US)"},
    {"label": "英語（英國）", "whisper": "en", "google": "en-GB", "gemini": "English (UK)"},
    {"label": "日語", "whisper": "ja", "google": "ja-JP", "gemini": "日本語"},
    {"label": "韓語", "whisper": "ko", "google": "ko-KR", "gemini": "한국어"},
    {"label": "粵語（香港）", "whisper": "yue", "google": "yue-Hant-HK", "gemini": "粵語（繁體中文）"},
    {"label": "法語", "whisper": "fr", "google": "fr-FR", "gemini": "Français"},
    {"label": "德語", "whisper": "de", "google": "de-DE", "gemini": "Deutsch"},
    {"label": "西班牙語", "whisper": "es", "google": "es-ES", "gemini": "Español"},
    {"label": "葡萄牙語", "whisper": "pt", "google": "pt-BR", "gemini": "Português"},
    {"label": "自動偵測（Whisper/Gemini）", "whisper": "auto", "google": "zh-TW", "gemini": "自動偵測原語言"},
]

LANGUAGE_LABELS = [item["label"] for item in LANGUAGES]


def get_language_info(label: str) -> Dict[str, str]:
    for item in LANGUAGES:
        if item["label"] == label:
            return item
    return LANGUAGES[0]


WHISPER_MODELS = [
    "tiny",
    "base",
    "small",
    "medium",
    "large-v3",
    "large-v3-turbo",
]

GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
    "gemini-2.5-flash-native-audio-preview-09-2025",
    "gemini-2.0-flash-live-001",
]

EXPORT_FORMATS = [
    ("SRT", "srt", "標準 SubRip 字幕 (.srt)"),
    ("TXT", "txt", "純文字 / 含時間軸文字 (.txt)"),
    ("VTT", "vtt", "WebVTT 網頁字幕 (.vtt)"),
    ("LRC", "lrc", "同步歌詞字幕 (.lrc)"),
    ("ASS", "ass", "進階特效字幕 (.ass)"),
    ("JSON", "json", "結構化 JSON 資料 (.json)"),
    ("MD", "md", "Markdown 逐字稿 (.md)"),
]

ENGINE_OPTIONS = [
    "Whisper (本地 faster-whisper)",
    "Google Speech Recognition (免費)",
    "Google Gemini API (標準多模態)",
    "Google Gemini Live API (即時串流)",
]

COOKIE_MODES = [
    "不使用 Cookie",
    "選擇 cookies.txt 檔案",
    "直接貼上 Cookie 文字",
    "從瀏覽器讀取 (Chrome)",
    "從瀏覽器讀取 (Edge)",
    "從瀏覽器讀取 (Firefox)",
]

SPEAKER_COUNT_OPTIONS = [
    "自動偵測",
    "2 人",
    "3 人",
    "4 人",
    "5 人",
    "6 人",
    "7 人",
    "8 人",
]

SPEAKER_FORMAT_OPTIONS = [
    "[{speaker}] {text}",
    "{speaker}：{text}",
    "{speaker}: {text}",
    "({speaker}) {text}",
]

TIMESTAMP_RANGE_STYLES = [
    "[開始 - 結束]",
    "開始 - 結束",
    "開始 --> 結束",
    "[開始]",
    "開始~結束",
    "僅開始時間",
]

FPS_OPTIONS = ["24", "25", "29.97", "30", "60"]
