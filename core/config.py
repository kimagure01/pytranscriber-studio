"""應用程式設定管理（儲存於 config.json）。"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


@dataclass
class AppConfig:
    output_dir: str = str(Path(__file__).resolve().parent.parent / "output")
    engine: str = "Whisper (本地 faster-whisper)"
    language: str = "繁體中文（台灣）"
    whisper_model: str = "small"
    whisper_device: str = "auto"  # auto / cuda / cpu
    whisper_compute_type: str = "auto"  # auto / float16 / int8 / int8_float16
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_live_model: str = "gemini-2.5-flash-native-audio-preview-09-2025"
    gemini_prompt_extra: str = ""
    # 時間格式設定
    timestamp_preset: str = "HH:MM:SS"
    custom_timestamp_format: str = "HH:MM:SS"
    timestamp_range_style: str = "[開始 - 結束]"
    timestamp_fps: str = "30"
    txt_include_timestamps: bool = True
    selected_formats: List[str] = field(default_factory=lambda: ["srt", "txt"])
    # 講話人識別設定
    enable_speaker_diarization: bool = False
    speaker_count_option: str = "自動偵測"
    speaker_label_format: str = "[{speaker}] {text}"
    # Google SR 與 YouTube 設定
    google_chunk_seconds: int = 30
    google_silence_db: int = -35
    google_min_silence: float = 0.6
    cookie_mode: str = "不使用 Cookie"
    cookie_file_path: str = ""
    cookie_raw_text: str = ""
    yt_keep_media: bool = False
    yt_download_mode: str = "僅音訊 (較快)"
    chrome_path: str = ""
    appearance_mode: str = "Dark"


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> AppConfig:
    if not path.exists():
        cfg = AppConfig()
        os.makedirs(cfg.output_dir, exist_ok=True)
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cfg = AppConfig()
        for key, value in data.items():
            if hasattr(cfg, key):
                setattr(cfg, key, value)
        if not cfg.output_dir:
            cfg.output_dir = str(Path(__file__).resolve().parent.parent / "output")
        return cfg
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig, path: Path = DEFAULT_CONFIG_PATH) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass
