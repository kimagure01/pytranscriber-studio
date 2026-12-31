"""PyTranscriber Studio — 參考 pyTranscriber 製作的多引擎語音／YouTube 轉文字桌面工具。"""
from __future__ import annotations

import os
import shutil
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Dict, List, Optional

import customtkinter as ctk

from core.chrome_gemini import (
    build_gemini_live_prompt,
    create_local_media_player_page,
    find_chrome_executable,
    get_chrome_version,
    launch_chrome_with_target,
    parse_chrome_gemini_transcript,
)
from core.config import AppConfig, load_config, save_config
from core.diarization import assign_speakers, parse_speaker_count_option
from core.downloader import download_youtube_media, is_youtube_url
from core.models import (
    COOKIE_MODES,
    ENGINE_OPTIONS,
    EXPORT_FORMATS,
    FPS_OPTIONS,
    GEMINI_MODELS,
    LANGUAGE_LABELS,
    SPEAKER_COUNT_OPTIONS,
    SPEAKER_FORMAT_OPTIONS,
    TIMESTAMP_RANGE_STYLES,
    WHISPER_MODELS,
    TranscriptionResult,
    get_language_info,
)
from core.subtitle_exporter import export_subtitles
from core.timestamp_formatter import (
    TIMESTAMP_PRESETS,
    format_speaker_text,
    format_time_range,
    resolve_template,
)
from core.transcribers.gemini_live import transcribe_gemini_api, transcribe_gemini_live
from core.transcribers.google_sr import transcribe_google_sr
from core.transcribers.whisper_engine import transcribe_whisper

ctk.set_default_color_theme("blue")


class PyTranscriberApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        self.cfg: AppConfig = load_config()
        ctk.set_appearance_mode(self.cfg.appearance_mode or "Dark")

        self.title("PyTranscriber Studio — 多引擎語音／YouTube 轉文字工具")
        self.geometry("1160x820")
        self.minsize(980, 680)

        self.selected_files: List[str] = []
        self.is_running: bool = False
        self.cancel_event = threading.Event()
        self.format_vars: Dict[str, ctk.BooleanVar] = {}
        self.last_result: Optional[TranscriptionResult] = None

        self._build_header()
        self._build_tabs()
        self._sync_ui_from_config()
        self._update_timestamp_preview()
        self._refresh_chrome_info()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI 建置
    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, corner_radius=0, height=62)
        header.pack(fill="x", padx=0, pady=0)
        header.pack_propagate(False)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left", padx=20, pady=8)

        ctk.CTkLabel(
            title_box,
            text="PyTranscriber Studio",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=21, weight="bold"),
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="支援 Google SR / Whisper / Gemini Live / Chrome Ask Gemini / YouTube 會員影片 Cookie",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=12),
            text_color=("gray35", "gray70"),
        ).pack(anchor="w")

        btn_box = ctk.CTkFrame(header, fg_color="transparent")
        btn_box.pack(side="right", padx=18)

        ctk.CTkButton(
            btn_box,
            text="開啟輸出資料夾",
            width=130,
            height=32,
            command=self._open_output_dir,
        ).pack(side="left", padx=6)

        self.theme_switch = ctk.CTkSwitch(
            btn_box,
            text="深色模式",
            command=self._toggle_theme,
        )
        if (self.cfg.appearance_mode or "Dark") == "Dark":
            self.theme_switch.select()
        self.theme_switch.pack(side="left", padx=8)

    def _build_tabs(self) -> None:
        self.tabview = ctk.CTkTabview(self, corner_radius=12)
        self.tabview.pack(fill="both", expand=True, padx=16, pady=(10, 14))

        self.tab_main = self.tabview.add("語音 / YouTube 轉文字")
        self.tab_yt = self.tabview.add("YouTube 與 Cookie 設定")
        self.tab_gemini = self.tabview.add("Gemini API 與 Live 設定")
        self.tab_chrome = self.tabview.add("Chrome Ask Gemini / Go Live")

        self._build_main_tab()
        self._build_youtube_tab()
        self._build_gemini_tab()
        self._build_chrome_tab()

    def _build_main_tab(self) -> None:
        parent = self.tab_main
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(3, weight=1)

        # 1. 來源區
        src_card = ctk.CTkFrame(parent, corner_radius=10)
        src_card.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 6))
        src_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            src_card,
            text="① 選擇影音來源（本機檔案或 YouTube 網址）",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=14, weight="bold"),
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=14, pady=(10, 6))

        ctk.CTkButton(
            src_card,
            text="選擇音檔 / 影片",
            width=140,
            command=self._pick_files,
        ).grid(row=1, column=0, padx=(14, 8), pady=6, sticky="w")

        self.files_summary_var = tk.StringVar(value="尚未選擇本機檔案（支援 mp3 / wav / m4a / flac / ogg / mp4 / mkv / webm 等）")
        ctk.CTkLabel(
            src_card,
            textvariable=self.files_summary_var,
            anchor="w",
            text_color=("gray30", "gray75"),
        ).grid(row=1, column=1, columnspan=2, sticky="ew", padx=6)

        ctk.CTkButton(
            src_card,
            text="清空清單",
            width=84,
            fg_color="transparent",
            border_width=1,
            command=self._clear_files,
        ).grid(row=1, column=3, padx=(6, 14), pady=6)

        ctk.CTkLabel(src_card, text="YouTube 網址：").grid(row=2, column=0, padx=(14, 8), pady=(4, 12), sticky="w")
        self.yt_url_entry = ctk.CTkEntry(
            src_card,
            placeholder_text="貼上 YouTube 影片或會員影片網址，例如 https://www.youtube.com/watch?v=...",
        )
        self.yt_url_entry.grid(row=2, column=1, columnspan=2, sticky="ew", padx=6, pady=(4, 12))

        ctk.CTkButton(
            src_card,
            text="清空網址",
            width=84,
            fg_color="transparent",
            border_width=1,
            command=lambda: self.yt_url_entry.delete(0, "end"),
        ).grid(row=2, column=3, padx=(6, 14), pady=(4, 12))

        # 2. 參數設定區
        cfg_card = ctk.CTkFrame(parent, corner_radius=10)
        cfg_card.grid(row=1, column=0, sticky="ew", padx=10, pady=6)
        cfg_card.grid_columnconfigure((1, 3), weight=1)

        ctk.CTkLabel(
            cfg_card,
            text="② 轉錄引擎、時間格式、講話人識別與字幕格式",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=14, weight="bold"),
        ).grid(row=0, column=0, columnspan=4, sticky="w", padx=14, pady=(10, 6))

        ctk.CTkLabel(cfg_card, text="辨識引擎：").grid(row=1, column=0, padx=(14, 6), pady=4, sticky="w")
        self.engine_menu = ctk.CTkOptionMenu(
            cfg_card,
            values=ENGINE_OPTIONS,
            command=self._on_engine_change,
        )
        self.engine_menu.grid(row=1, column=1, sticky="ew", padx=6, pady=4)

        ctk.CTkLabel(cfg_card, text="辨識語言：").grid(row=1, column=2, padx=(14, 6), pady=4, sticky="w")
        self.lang_menu = ctk.CTkOptionMenu(cfg_card, values=LANGUAGE_LABELS)
        self.lang_menu.grid(row=1, column=3, sticky="ew", padx=(6, 14), pady=4)

        ctk.CTkLabel(cfg_card, text="Whisper 模型：").grid(row=2, column=0, padx=(14, 6), pady=4, sticky="w")
        self.whisper_model_menu = ctk.CTkOptionMenu(cfg_card, values=WHISPER_MODELS)
        self.whisper_model_menu.grid(row=2, column=1, sticky="ew", padx=6, pady=4)

        ctk.CTkLabel(cfg_card, text="運算裝置：").grid(row=2, column=2, padx=(14, 6), pady=4, sticky="w")
        self.whisper_device_menu = ctk.CTkOptionMenu(cfg_card, values=["auto", "cuda", "cpu"])
        self.whisper_device_menu.grid(row=2, column=3, sticky="ew", padx=(6, 14), pady=4)

        # 時間格式設定
        ctk.CTkLabel(cfg_card, text="時間格式：").grid(row=3, column=0, padx=(14, 6), pady=4, sticky="w")
        ts_labels = [label for label, _ in TIMESTAMP_PRESETS] + ["自訂格式"]
        self.ts_preset_menu = ctk.CTkOptionMenu(
            cfg_card,
            values=ts_labels,
            command=lambda _: self._update_timestamp_preview(),
        )
        self.ts_preset_menu.grid(row=3, column=1, sticky="ew", padx=6, pady=4)

        ctk.CTkLabel(cfg_card, text="自訂模板：").grid(row=3, column=2, padx=(14, 6), pady=4, sticky="w")
        self.ts_custom_entry = ctk.CTkEntry(
            cfg_card,
            placeholder_text="如 HH:MM:NN、H時M分S秒、[HH:MM:SS.mmm]",
        )
        self.ts_custom_entry.grid(row=3, column=3, sticky="ew", padx=(6, 14), pady=4)
        self.ts_custom_entry.bind("<KeyRelease>", lambda _: self._update_timestamp_preview())

        ctk.CTkLabel(cfg_card, text="區間樣式：").grid(row=4, column=0, padx=(14, 6), pady=4, sticky="w")
        self.ts_range_menu = ctk.CTkOptionMenu(
            cfg_card,
            values=TIMESTAMP_RANGE_STYLES,
            command=lambda _: self._update_timestamp_preview(),
        )
        self.ts_range_menu.grid(row=4, column=1, sticky="ew", padx=6, pady=4)

        ctk.CTkLabel(cfg_card, text="影格率 (FPS)：").grid(row=4, column=2, padx=(14, 6), pady=4, sticky="w")
        self.ts_fps_menu = ctk.CTkOptionMenu(
            cfg_card,
            values=FPS_OPTIONS,
            command=lambda _: self._update_timestamp_preview(),
        )
        self.ts_fps_menu.grid(row=4, column=3, sticky="ew", padx=(6, 14), pady=4)

        # 講話人識別設定
        ctk.CTkLabel(cfg_card, text="講話人識別：").grid(row=5, column=0, padx=(14, 6), pady=4, sticky="w")
        spk_row = ctk.CTkFrame(cfg_card, fg_color="transparent")
        spk_row.grid(row=5, column=1, columnspan=3, sticky="ew", padx=4, pady=4)

        self.speaker_enable_var = ctk.BooleanVar(value=self.cfg.enable_speaker_diarization)
        ctk.CTkCheckBox(
            spk_row,
            text="啟用識別講話人（Speaker Diarization）",
            variable=self.speaker_enable_var,
            command=self._update_timestamp_preview,
        ).pack(side="left", padx=(2, 12))

        ctk.CTkLabel(spk_row, text="人數：").pack(side="left", padx=(4, 4))
        self.speaker_count_menu = ctk.CTkOptionMenu(
            spk_row,
            values=SPEAKER_COUNT_OPTIONS,
            width=110,
        )
        self.speaker_count_menu.pack(side="left", padx=(0, 12))

        ctk.CTkLabel(spk_row, text="標籤格式：").pack(side="left", padx=(4, 4))
        self.speaker_format_menu = ctk.CTkOptionMenu(
            spk_row,
            values=SPEAKER_FORMAT_OPTIONS,
            width=170,
            command=lambda _: self._update_timestamp_preview(),
        )
        self.speaker_format_menu.pack(side="left", padx=(0, 4))

        self.ts_preview_var = tk.StringVar(value="輸出預覽：[01:05:23 - 01:05:28] 你好，這是時間格式範例。")
        ctk.CTkLabel(
            cfg_card,
            textvariable=self.ts_preview_var,
            text_color=("#0284c7", "#38bdf8"),
            font=ctk.CTkFont(family="Consolas", size=12),
        ).grid(row=6, column=0, columnspan=4, sticky="w", padx=14, pady=(2, 4))

        # 字幕格式核取方塊
        ctk.CTkLabel(cfg_card, text="字幕格式：").grid(row=7, column=0, padx=(14, 6), pady=4, sticky="w")
        fmt_frame = ctk.CTkFrame(cfg_card, fg_color="transparent")
        fmt_frame.grid(row=7, column=1, columnspan=3, sticky="w", padx=4, pady=4)

        for label, ext, _desc in EXPORT_FORMATS:
            var = ctk.BooleanVar(value=(ext in self.cfg.selected_formats))
            self.format_vars[ext] = var
            cb = ctk.CTkCheckBox(fmt_frame, text=label, variable=var, width=64)
            cb.pack(side="left", padx=(2, 10))

        self.txt_ts_var = ctk.BooleanVar(value=self.cfg.txt_include_timestamps)
        ctk.CTkCheckBox(
            fmt_frame,
            text="TXT / MD 包含時間軸",
            variable=self.txt_ts_var,
            command=self._update_timestamp_preview,
        ).pack(side="left", padx=(10, 4))

        # 輸出資料夾
        ctk.CTkLabel(cfg_card, text="輸出資料夾：").grid(row=8, column=0, padx=(14, 6), pady=(4, 12), sticky="w")
        self.output_dir_entry = ctk.CTkEntry(cfg_card)
        self.output_dir_entry.grid(row=8, column=1, columnspan=2, sticky="ew", padx=6, pady=(4, 12))
        ctk.CTkButton(
            cfg_card,
            text="瀏覽...",
            width=84,
            command=self._pick_output_dir,
        ).grid(row=8, column=3, padx=(6, 14), pady=(4, 12), sticky="e")

        # 3. 進度與操作按鈕
        action_bar = ctk.CTkFrame(parent, corner_radius=10)
        action_bar.grid(row=2, column=0, sticky="ew", padx=10, pady=6)
        action_bar.grid_columnconfigure(2, weight=1)

        self.start_btn = ctk.CTkButton(
            action_bar,
            text="▶ 開始轉錄",
            width=150,
            height=40,
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=15, weight="bold"),
            command=self._start_transcription,
        )
        self.start_btn.grid(row=0, column=0, padx=(14, 8), pady=10)

        self.stop_btn = ctk.CTkButton(
            action_bar,
            text="■ 停止",
            width=96,
            height=40,
            fg_color="#dc2626",
            hover_color="#b91c1c",
            state="disabled",
            command=self._stop_transcription,
        )
        self.stop_btn.grid(row=0, column=1, padx=4, pady=10)

        prog_box = ctk.CTkFrame(action_bar, fg_color="transparent")
        prog_box.grid(row=0, column=2, sticky="ew", padx=14, pady=8)
        prog_box.grid_columnconfigure(0, weight=1)

        self.status_var = tk.StringVar(value="就緒：請選擇音檔/影片或貼上 YouTube 網址")
        ctk.CTkLabel(
            prog_box,
            textvariable=self.status_var,
            anchor="w",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=12),
        ).grid(row=0, column=0, sticky="ew")

        self.progress_bar = ctk.CTkProgressBar(prog_box, height=12)
        self.progress_bar.set(0)
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(4, 0))

        # 4. 預覽與日誌分欄
        bottom = ctk.CTkFrame(parent, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="nsew", padx=10, pady=(4, 8))
        bottom.grid_columnconfigure((0, 1), weight=1)
        bottom.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            bottom,
            text="字幕內容預覽",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=13, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=4, pady=(0, 2))
        ctk.CTkLabel(
            bottom,
            text="執行日誌",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=13, weight="bold"),
        ).grid(row=0, column=1, sticky="w", padx=8, pady=(0, 2))

        self.preview_box = ctk.CTkTextbox(bottom, font=ctk.CTkFont(family="Consolas", size=12))
        self.preview_box.grid(row=1, column=0, sticky="nsew", padx=(0, 6))

        self.log_box = ctk.CTkTextbox(bottom, font=ctk.CTkFont(family="Consolas", size=12))
        self.log_box.grid(row=1, column=1, sticky="nsew", padx=(6, 0))

    def _build_youtube_tab(self) -> None:
        parent = self.tab_yt
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(2, weight=1)

        dl_card = ctk.CTkFrame(parent, corner_radius=10)
        dl_card.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        dl_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            dl_card,
            text="YouTube 下載選項",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=15, weight="bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(12, 6))

        ctk.CTkLabel(dl_card, text="下載內容：").grid(row=1, column=0, padx=14, pady=6, sticky="w")
        self.yt_mode_menu = ctk.CTkOptionMenu(
            dl_card,
            values=["僅音訊 (較快)", "完整影片 (MP4)"],
        )
        self.yt_mode_menu.grid(row=1, column=1, padx=10, pady=6, sticky="w")

        self.yt_keep_media_var = ctk.BooleanVar(value=self.cfg.yt_keep_media)
        ctk.CTkCheckBox(
            dl_card,
            text="保留下載的 MP3 / MP4 檔案到輸出資料夾（不勾選則轉錄完自動清除暫存檔）",
            variable=self.yt_keep_media_var,
        ).grid(row=2, column=0, columnspan=2, padx=14, pady=(4, 12), sticky="w")

        cookie_card = ctk.CTkFrame(parent, corner_radius=10)
        cookie_card.grid(row=1, column=0, sticky="ew", padx=12, pady=6)
        cookie_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            cookie_card,
            text="會員影片 Cookie 設定（支援 cookies.txt / 直接貼上 / 瀏覽器自動讀取）",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=15, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=14, pady=(12, 6))

        ctk.CTkLabel(cookie_card, text="Cookie 來源：").grid(row=1, column=0, padx=14, pady=6, sticky="w")
        self.cookie_mode_menu = ctk.CTkOptionMenu(cookie_card, values=COOKIE_MODES)
        self.cookie_mode_menu.grid(row=1, column=1, columnspan=2, padx=10, pady=6, sticky="ew")

        ctk.CTkLabel(cookie_card, text="cookies.txt 路徑：").grid(row=2, column=0, padx=14, pady=6, sticky="w")
        self.cookie_file_entry = ctk.CTkEntry(
            cookie_card,
            placeholder_text="選擇透過擴充功能匯出的 Netscape 格式 cookies.txt",
        )
        self.cookie_file_entry.grid(row=2, column=1, padx=10, pady=6, sticky="ew")
        ctk.CTkButton(
            cookie_card,
            text="瀏覽...",
            width=90,
            command=self._pick_cookie_file,
        ).grid(row=2, column=2, padx=(0, 14), pady=6)

        paste_card = ctk.CTkFrame(parent, corner_radius=10)
        paste_card.grid(row=2, column=0, sticky="nsew", padx=12, pady=(6, 10))
        paste_card.grid_columnconfigure(0, weight=1)
        paste_card.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            paste_card,
            text="直接貼上 Cookie 文字（選擇「直接貼上 Cookie 文字」模式時使用；支援 Netscape、JSON、或 SAPISID=...; SID=...）",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=13, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))

        self.cookie_raw_box = ctk.CTkTextbox(paste_card, font=ctk.CTkFont(family="Consolas", size=12))
        self.cookie_raw_box.grid(row=1, column=0, sticky="nsew", padx=14, pady=6)

        tips = (
            "提示：下載 YouTube 頻道會員／私人影片時，推薦在 Chrome 安裝「Get cookies.txt LOCALLY」匯出 cookies.txt，\n"
            "或直接貼上 Cookie 內容；若選擇「從瀏覽器讀取」，部分新版 Chrome 可能會因安全加密鎖定資料庫，此時改用 cookies.txt 最穩定。"
        )
        tip_bar = ctk.CTkFrame(paste_card, fg_color="transparent")
        tip_bar.grid(row=2, column=0, sticky="ew", padx=14, pady=(4, 12))
        tip_bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(tip_bar, text=tips, justify="left", text_color=("gray35", "gray72")).grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkButton(tip_bar, text="儲存設定", width=110, command=self._save_current_config_with_toast).grid(
            row=0, column=1, padx=(10, 0)
        )

    def _build_gemini_tab(self) -> None:
        parent = self.tab_gemini
        parent.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(parent, corner_radius=10)
        card.grid(row=0, column=0, sticky="ew", padx=12, pady=12)
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="Google Gemini API 與 Gemini Live API 設定",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=15, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=14, pady=(14, 8))

        ctk.CTkLabel(card, text="Gemini API Key：").grid(row=1, column=0, padx=14, pady=8, sticky="w")
        self.gemini_key_entry = ctk.CTkEntry(card, show="*", placeholder_text="貼上從 Google AI Studio 取得的 API Key")
        self.gemini_key_entry.grid(row=1, column=1, padx=8, pady=8, sticky="ew")

        self.show_key_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            card,
            text="顯示",
            width=64,
            variable=self.show_key_var,
            command=lambda: self.gemini_key_entry.configure(show="" if self.show_key_var.get() else "*"),
        ).grid(row=1, column=2, padx=(0, 14), pady=8)

        ctk.CTkLabel(card, text="標準 API 模型：").grid(row=2, column=0, padx=14, pady=8, sticky="w")
        self.gemini_model_combo = ctk.CTkComboBox(card, values=GEMINI_MODELS[:3])
        self.gemini_model_combo.grid(row=2, column=1, columnspan=2, padx=(8, 14), pady=8, sticky="ew")

        ctk.CTkLabel(card, text="Gemini Live 模型：").grid(row=3, column=0, padx=14, pady=8, sticky="w")
        self.gemini_live_model_combo = ctk.CTkComboBox(card, values=GEMINI_MODELS[3:] + GEMINI_MODELS[:3])
        self.gemini_live_model_combo.grid(row=3, column=1, columnspan=2, padx=(8, 14), pady=8, sticky="ew")

        ctk.CTkLabel(card, text="補充提示詞（選填）：").grid(row=4, column=0, padx=14, pady=8, sticky="nw")
        self.gemini_extra_box = ctk.CTkTextbox(card, height=110, font=ctk.CTkFont(family="Microsoft JhengHei UI", size=12))
        self.gemini_extra_box.grid(row=4, column=1, columnspan=2, padx=(8, 14), pady=8, sticky="ew")

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=5, column=0, columnspan=3, sticky="w", padx=14, pady=(6, 14))

        ctk.CTkButton(btn_row, text="儲存 API 設定", width=130, command=self._save_current_config_with_toast).pack(
            side="left", padx=(0, 10)
        )
        ctk.CTkButton(
            btn_row,
            text="測試 API Key 連線",
            width=150,
            fg_color="#0284c7",
            command=self._test_gemini_api,
        ).pack(side="left", padx=6)

        self.gemini_test_var = tk.StringVar(value="")
        ctk.CTkLabel(btn_row, textvariable=self.gemini_test_var).pack(side="left", padx=12)

        info_card = ctk.CTkFrame(parent, corner_radius=10)
        info_card.grid(row=1, column=0, sticky="ew", padx=12, pady=6)
        ctk.CTkLabel(
            info_card,
            text=(
                "使用說明：\n"
                "• 「Google Gemini API (標準多模態)」：適合長音檔／影片精準逐字稿與時間軸輸出，穩定度最高。\n"
                "• 「Google Gemini Live API (即時串流)」：透過官方 google-genai SDK 的 WebSocket 即時串流 16kHz PCM 音訊。\n"
                "• API Key 會儲存於本機 config.json，請妥善保管勿上傳至公開倉庫。"
            ),
            justify="left",
            text_color=("gray30", "gray75"),
        ).pack(anchor="w", padx=14, pady=12)

    def _build_chrome_tab(self) -> None:
        parent = self.tab_chrome
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(2, weight=1)

        # Chrome 狀態與啟動區
        top_card = ctk.CTkFrame(parent, corner_radius=10)
        top_card.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        top_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            top_card,
            text="最新版 Chrome「Ask Gemini」→「Go Live」輔助串接",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=15, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=14, pady=(12, 4))

        ctk.CTkLabel(
            top_card,
            text=(
                "說明：Chrome 內建的「Ask Gemini → Go Live」屬於瀏覽器專屬 UI 功能，目前沒有官方公開的 API 可讓外部程式自動取回文字。\n"
                "本分頁提供一鍵開啟目標影片／本機音訊播放頁、複製提示詞，以及將 Gemini 回覆直接解析為 SRT / TXT / VTT 等字幕檔的完整流程。"
            ),
            justify="left",
            text_color=("#92400e", "#fcd34d"),
        ).grid(row=1, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 8))

        ctk.CTkLabel(top_card, text="Chrome 路徑：").grid(row=2, column=0, padx=14, pady=5, sticky="w")
        self.chrome_path_entry = ctk.CTkEntry(top_card)
        self.chrome_path_entry.grid(row=2, column=1, padx=8, pady=5, sticky="ew")
        ctk.CTkButton(top_card, text="瀏覽...", width=84, command=self._pick_chrome_path).grid(
            row=2, column=2, padx=(0, 14), pady=5
        )

        self.chrome_ver_var = tk.StringVar(value="Chrome 版本偵測中...")
        ctk.CTkLabel(top_card, textvariable=self.chrome_ver_var, text_color=("gray35", "gray72")).grid(
            row=3, column=1, sticky="w", padx=8, pady=(0, 4)
        )

        launch_row = ctk.CTkFrame(top_card, fg_color="transparent")
        launch_row.grid(row=4, column=0, columnspan=3, sticky="w", padx=14, pady=(6, 12))

        ctk.CTkButton(
            launch_row,
            text="以 Chrome 開啟 YouTube 網址",
            width=210,
            command=self._launch_chrome_youtube,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            launch_row,
            text="建立本機播放頁並以 Chrome 開啟",
            width=230,
            command=self._launch_chrome_local_media,
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            launch_row,
            text="一鍵複製轉錄提示詞",
            width=170,
            fg_color="#059669",
            hover_color="#047857",
            command=self._copy_chrome_prompt,
        ).pack(side="left", padx=6)

        # 提示詞區
        prompt_card = ctk.CTkFrame(parent, corner_radius=10)
        prompt_card.grid(row=1, column=0, sticky="ew", padx=12, pady=6)
        prompt_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            prompt_card,
            text="推薦給 Chrome Ask Gemini / Go Live 的轉錄提示詞（會自動套用你選的語言與時間軸格式）：",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=13, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 4))

        self.chrome_prompt_box = ctk.CTkTextbox(prompt_card, height=96, font=ctk.CTkFont(family="Microsoft JhengHei UI", size=12))
        self.chrome_prompt_box.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))

        # 貼上回應轉字幕區
        import_card = ctk.CTkFrame(parent, corner_radius=10)
        import_card.grid(row=2, column=0, sticky="nsew", padx=12, pady=(6, 10))
        import_card.grid_columnconfigure(0, weight=1)
        import_card.grid_rowconfigure(1, weight=1)

        header_row = ctk.CTkFrame(import_card, fg_color="transparent")
        header_row.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 4))
        header_row.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header_row,
            text="貼上 Chrome Ask Gemini 回覆文字（支援 [HH:MM:SS]、HH:MM:NN、SRT、VTT 或純文字），一鍵轉存字幕：",
            font=ctk.CTkFont(family="Microsoft JhengHei UI", size=13, weight="bold"),
        ).grid(row=0, column=0, sticky="w")

        self.chrome_export_name_entry = ctk.CTkEntry(header_row, width=180, placeholder_text="輸出檔名（選填）")
        self.chrome_export_name_entry.grid(row=0, column=1, padx=8)

        ctk.CTkButton(
            header_row,
            text="解析並匯出字幕",
            width=140,
            command=self._export_from_chrome_paste,
        ).grid(row=0, column=2)

        self.chrome_import_box = ctk.CTkTextbox(import_card, font=ctk.CTkFont(family="Consolas", size=12))
        self.chrome_import_box.grid(row=1, column=0, sticky="nsew", padx=14, pady=(4, 12))

    # ------------------------------------------------------------------ 設定同步
    def _sync_ui_from_config(self) -> None:
        self.engine_menu.set(self.cfg.engine if self.cfg.engine in ENGINE_OPTIONS else ENGINE_OPTIONS[0])
        self.lang_menu.set(self.cfg.language if self.cfg.language in LANGUAGE_LABELS else LANGUAGE_LABELS[0])
        self.whisper_model_menu.set(
            self.cfg.whisper_model if self.cfg.whisper_model in WHISPER_MODELS else "small"
        )
        self.whisper_device_menu.set(
            self.cfg.whisper_device if self.cfg.whisper_device in {"auto", "cuda", "cpu"} else "auto"
        )

        ts_labels = [label for label, _ in TIMESTAMP_PRESETS] + ["自訂格式"]
        self.ts_preset_menu.set(self.cfg.timestamp_preset if self.cfg.timestamp_preset in ts_labels else "HH:MM:SS")
        self.ts_custom_entry.delete(0, "end")
        self.ts_custom_entry.insert(0, self.cfg.custom_timestamp_format or "HH:MM:SS")
        self.ts_range_menu.set(
            self.cfg.timestamp_range_style
            if self.cfg.timestamp_range_style in TIMESTAMP_RANGE_STYLES
            else TIMESTAMP_RANGE_STYLES[0]
        )
        self.ts_fps_menu.set(self.cfg.timestamp_fps if self.cfg.timestamp_fps in FPS_OPTIONS else "30")

        self.speaker_enable_var.set(bool(self.cfg.enable_speaker_diarization))
        self.speaker_count_menu.set(
            self.cfg.speaker_count_option
            if self.cfg.speaker_count_option in SPEAKER_COUNT_OPTIONS
            else SPEAKER_COUNT_OPTIONS[0]
        )
        self.speaker_format_menu.set(
            self.cfg.speaker_label_format
            if self.cfg.speaker_label_format in SPEAKER_FORMAT_OPTIONS
            else SPEAKER_FORMAT_OPTIONS[0]
        )

        self.output_dir_entry.delete(0, "end")
        self.output_dir_entry.insert(0, self.cfg.output_dir)

        self.yt_mode_menu.set(self.cfg.yt_download_mode or "僅音訊 (較快)")
        self.yt_keep_media_var.set(bool(self.cfg.yt_keep_media))
        self.cookie_mode_menu.set(
            self.cfg.cookie_mode if self.cfg.cookie_mode in COOKIE_MODES else COOKIE_MODES[0]
        )
        self.cookie_file_entry.delete(0, "end")
        self.cookie_file_entry.insert(0, self.cfg.cookie_file_path)
        self.cookie_raw_box.delete("1.0", "end")
        self.cookie_raw_box.insert("1.0", self.cfg.cookie_raw_text)

        self.gemini_key_entry.delete(0, "end")
        self.gemini_key_entry.insert(0, self.cfg.gemini_api_key)
        self.gemini_model_combo.set(self.cfg.gemini_model or "gemini-2.5-flash")
        self.gemini_live_model_combo.set(
            self.cfg.gemini_live_model or "gemini-2.5-flash-native-audio-preview-09-2025"
        )
        self.gemini_extra_box.delete("1.0", "end")
        self.gemini_extra_box.insert("1.0", self.cfg.gemini_prompt_extra)

        self.chrome_path_entry.delete(0, "end")
        self.chrome_path_entry.insert(0, self.cfg.chrome_path or find_chrome_executable() or "")
        self._refresh_chrome_prompt()

    def _collect_config_from_ui(self) -> AppConfig:
        self.cfg.engine = self.engine_menu.get()
        self.cfg.language = self.lang_menu.get()
        self.cfg.whisper_model = self.whisper_model_menu.get()
        self.cfg.whisper_device = self.whisper_device_menu.get()
        self.cfg.timestamp_preset = self.ts_preset_menu.get()
        self.cfg.custom_timestamp_format = self.ts_custom_entry.get().strip() or "HH:MM:SS"
        self.cfg.timestamp_range_style = self.ts_range_menu.get()
        self.cfg.timestamp_fps = self.ts_fps_menu.get()
        self.cfg.txt_include_timestamps = bool(self.txt_ts_var.get())
        self.cfg.enable_speaker_diarization = bool(self.speaker_enable_var.get())
        self.cfg.speaker_count_option = self.speaker_count_menu.get()
        self.cfg.speaker_label_format = self.speaker_format_menu.get()
        self.cfg.selected_formats = [ext for ext, var in self.format_vars.items() if var.get()]
        self.cfg.output_dir = self.output_dir_entry.get().strip() or str(Path.cwd() / "output")

        self.cfg.yt_download_mode = self.yt_mode_menu.get()
        self.cfg.yt_keep_media = bool(self.yt_keep_media_var.get())
        self.cfg.cookie_mode = self.cookie_mode_menu.get()
        self.cfg.cookie_file_path = self.cookie_file_entry.get().strip()
        self.cfg.cookie_raw_text = self.cookie_raw_box.get("1.0", "end").strip()

        self.cfg.gemini_api_key = self.gemini_key_entry.get().strip()
        self.cfg.gemini_model = self.gemini_model_combo.get().strip()
        self.cfg.gemini_live_model = self.gemini_live_model_combo.get().strip()
        self.cfg.gemini_prompt_extra = self.gemini_extra_box.get("1.0", "end").strip()

        self.cfg.chrome_path = self.chrome_path_entry.get().strip()
        self.cfg.appearance_mode = "Dark" if self.theme_switch.get() else "Light"
        return self.cfg

    def _save_current_config_with_toast(self) -> None:
        save_config(self._collect_config_from_ui())
        self._log("已儲存設定至 config.json")
        messagebox.showinfo("已儲存", "設定已成功儲存。")

    def _get_active_timestamp_template(self) -> str:
        return resolve_template(self.ts_preset_menu.get(), self.ts_custom_entry.get())

    def _get_active_fps(self) -> float:
        try:
            return float(self.ts_fps_menu.get())
        except Exception:
            return 30.0

    def _update_timestamp_preview(self) -> None:
        tmpl = self._get_active_timestamp_template()
        range_style = self.ts_range_menu.get() if hasattr(self, "ts_range_menu") else "[開始 - 結束]"
        fps = self._get_active_fps() if hasattr(self, "ts_fps_menu") else 30.0
        sample_text = "你好，這是時間格式與講話人範例。"
        if hasattr(self, "speaker_enable_var") and self.speaker_enable_var.get():
            sample_text = format_speaker_text(sample_text, "講者 1", self.speaker_format_menu.get())
        if hasattr(self, "txt_ts_var") and not self.txt_ts_var.get():
            self.ts_preview_var.set(f"輸出預覽（不含時間軸）：{sample_text}")
        else:
            ts_str = format_time_range(3923.45, 3928.80, template=tmpl, range_style=range_style, fps=fps)
            self.ts_preview_var.set(f"輸出預覽（模板 {tmpl} / {fps:g}fps）：{ts_str} {sample_text}")
        self._refresh_chrome_prompt()

    def _on_engine_change(self, choice: str) -> None:
        self._log(f"已切換辨識引擎：{choice}")

    def _toggle_theme(self) -> None:
        mode = "Dark" if self.theme_switch.get() else "Light"
        ctk.set_appearance_mode(mode)
        self.cfg.appearance_mode = mode
        save_config(self.cfg)

    # ------------------------------------------------------------------ 檔案/目錄操作
    def _pick_files(self) -> None:
        files = filedialog.askopenfilenames(
            title="選擇音檔或影片檔",
            filetypes=[
                ("音訊與影片檔案", "*.mp3 *.wav *.m4a *.flac *.ogg *.aac *.wma *.mp4 *.mkv *.webm *.mov *.avi"),
                ("所有檔案", "*.*"),
            ],
        )
        if files:
            self.selected_files = list(files)
            if len(files) == 1:
                self.files_summary_var.set(files[0])
            else:
                self.files_summary_var.set(f"已選擇 {len(files)} 個檔案：{Path(files[0]).name} ...")
            self._log(f"已加入 {len(files)} 個本機檔案。")

    def _clear_files(self) -> None:
        self.selected_files = []
        self.files_summary_var.set("尚未選擇本機檔案")

    def _pick_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="選擇字幕輸出資料夾")
        if folder:
            self.output_dir_entry.delete(0, "end")
            self.output_dir_entry.insert(0, folder)

    def _open_output_dir(self) -> None:
        out_dir = Path(self.output_dir_entry.get().strip() or self.cfg.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(out_dir))
        except Exception as exc:
            messagebox.showerror("開啟失敗", str(exc))

    def _pick_cookie_file(self) -> None:
        path = filedialog.askopenfilename(
            title="選擇 cookies.txt 檔案",
            filetypes=[("Cookie 文字檔", "*.txt"), ("所有檔案", "*.*")],
        )
        if path:
            self.cookie_file_entry.delete(0, "end")
            self.cookie_file_entry.insert(0, path)
            self.cookie_mode_menu.set("選擇 cookies.txt 檔案")
            self._log(f"已設定 Cookie 檔案：{path}")

    def _pick_chrome_path(self) -> None:
        path = filedialog.askopenfilename(
            title="選擇 chrome.exe",
            filetypes=[("執行檔", "*.exe"), ("所有檔案", "*.*")],
        )
        if path:
            self.chrome_path_entry.delete(0, "end")
            self.chrome_path_entry.insert(0, path)
            self._refresh_chrome_info()

    # ------------------------------------------------------------------ Chrome 輔助
    def _refresh_chrome_info(self) -> None:
        exe = find_chrome_executable(self.chrome_path_entry.get())
        if exe:
            ver = get_chrome_version(exe)
            self.chrome_ver_var.set(f"已偵測 Chrome 版本：{ver}")
        else:
            self.chrome_ver_var.set("未偵測到 Chrome，請手動瀏覽指定 chrome.exe")

    def _refresh_chrome_prompt(self) -> None:
        if not hasattr(self, "chrome_prompt_box"):
            return
        enable_spk = bool(self.speaker_enable_var.get()) if hasattr(self, "speaker_enable_var") else False
        prompt = build_gemini_live_prompt(
            self.lang_menu.get(),
            self._get_active_timestamp_template(),
            enable_speakers=enable_spk,
        )
        self.chrome_prompt_box.delete("1.0", "end")
        self.chrome_prompt_box.insert("1.0", prompt)

    def _copy_chrome_prompt(self) -> None:
        text = self.chrome_prompt_box.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(text)
        self._log("已複製 Chrome Ask Gemini / Go Live 轉錄提示詞。")
        messagebox.showinfo("已複製", "轉錄提示詞已複製到剪貼簿！")

    def _launch_chrome_youtube(self) -> None:
        url = self.yt_url_entry.get().strip()
        if not url:
            messagebox.showwarning("缺少網址", "請先在「語音 / YouTube 轉文字」分頁輸入 YouTube 網址。")
            return
        try:
            launch_chrome_with_target(url, self.chrome_path_entry.get())
            self._log(f"已使用 Chrome 開啟：{url}")
        except Exception as exc:
            messagebox.showerror("啟動 Chrome 失敗", str(exc))

    def _launch_chrome_local_media(self) -> None:
        if not self.selected_files:
            messagebox.showwarning("尚未選擇檔案", "請先在「語音 / YouTube 轉文字」分頁選擇本機音檔或影片。")
            return
        try:
            prompt = self.chrome_prompt_box.get("1.0", "end").strip()
            html_path = create_local_media_player_page(self.selected_files[0], prompt)
            launch_chrome_with_target(html_path, self.chrome_path_entry.get())
            self._log(f"已開啟本機 Chrome 播放輔助頁：{html_path}")
        except Exception as exc:
            messagebox.showerror("啟動失敗", str(exc))

    def _export_from_chrome_paste(self) -> None:
        raw_text = self.chrome_import_box.get("1.0", "end").strip()
        if not raw_text:
            messagebox.showwarning("內容為空", "請先貼上從 Chrome Ask Gemini 複製的文字。")
            return
        cfg = self._collect_config_from_ui()
        if not cfg.selected_formats:
            messagebox.showwarning("未選擇格式", "請先在主分頁勾選至少一種字幕輸出格式（如 SRT、TXT）。")
            return
        segments = parse_chrome_gemini_transcript(raw_text)
        if not segments:
            messagebox.showwarning("解析失敗", "無法從貼上的文字中解析出有效字幕內容。")
            return
        base_name = self.chrome_export_name_entry.get().strip() or f"chrome_gemini_{datetime.now():%Y%m%d_%H%M%S}"
        result = TranscriptionResult(
            segments=segments,
            engine="Chrome Ask Gemini / Go Live (匯入解析)",
            language=cfg.language,
            source_path="Chrome Ask Gemini",
            source_title=base_name,
            duration_seconds=segments[-1].end if segments else 0.0,
        )
        tmpl = self._get_active_timestamp_template()
        written = export_subtitles(
            result=result,
            output_dir=cfg.output_dir,
            base_name=base_name,
            formats=cfg.selected_formats,
            timestamp_template=tmpl,
            txt_include_timestamps=cfg.txt_include_timestamps,
            range_style=cfg.timestamp_range_style,
            fps=float(cfg.timestamp_fps or 30),
            speaker_label_format=cfg.speaker_label_format,
        )
        self._show_preview(result, tmpl, cfg.timestamp_range_style, float(cfg.timestamp_fps or 30), cfg.speaker_label_format)
        self._log(f"Chrome Gemini 匯入完成，共 {len(segments)} 段，已輸出：{', '.join(written)}")
        messagebox.showinfo("匯出完成", "已成功匯出：\n" + "\n".join(written))

    # ------------------------------------------------------------------ 測試 Gemini API
    def _test_gemini_api(self) -> None:
        cfg = self._collect_config_from_ui()
        if not cfg.gemini_api_key:
            messagebox.showwarning("缺少 API Key", "請先輸入 Google Gemini API Key。")
            return
        self.gemini_test_var.set("測試連線中...")

        def _worker() -> None:
            try:
                from google import genai

                client = genai.Client(api_key=cfg.gemini_api_key)
                resp = client.models.generate_content(
                    model=cfg.gemini_model or "gemini-2.5-flash",
                    contents="請只回覆「OK」兩個字。",
                )
                txt = (getattr(resp, "text", "") or "").strip()
                self.after(0, lambda: self.gemini_test_var.set(f"連線成功（回覆：{txt[:20]}）"))
                self.after(0, lambda: self._log("Gemini API Key 測試成功！"))
            except Exception as exc:
                self.after(0, lambda: self.gemini_test_var.set(f"連線失敗：{exc}"))
                self.after(0, lambda: self._log(f"Gemini API Key 測試失敗：{exc}"))

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------ 主轉錄流程
    def _start_transcription(self) -> None:
        if self.is_running:
            return

        cfg = self._collect_config_from_ui()
        save_config(cfg)

        yt_url = self.yt_url_entry.get().strip()
        if not self.selected_files and not yt_url:
            messagebox.showwarning("缺少來源", "請先選擇本機音檔／影片，或貼上 YouTube 網址。")
            return
        if not cfg.selected_formats:
            messagebox.showwarning("缺少字幕格式", "請至少勾選一種輸出格式（如 SRT、TXT）。")
            return
        if "Gemini" in cfg.engine and not cfg.gemini_api_key:
            messagebox.showwarning("缺少 API Key", "您選擇了 Gemini 引擎，請先至「Gemini API 與 Live 設定」分頁輸入 API Key。")
            self.tabview.set("Gemini API 與 Live 設定")
            return
        if yt_url and not is_youtube_url(yt_url):
            if not messagebox.askyesno("網址確認", "輸入的網址似乎不是標準 YouTube 網址，仍要嘗試以 yt-dlp 下載嗎？"):
                return

        self.is_running = True
        self.cancel_event.clear()
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress_bar.set(0)

        tmpl = self._get_active_timestamp_template()
        files_copy = list(self.selected_files)

        threading.Thread(
            target=self._run_job_queue,
            args=(files_copy, yt_url, cfg, tmpl),
            daemon=True,
        ).start()

    def _stop_transcription(self) -> None:
        self.cancel_event.set()
        self._log("正在請求停止目前工作...")
        self.status_var.set("正在停止...")

    def _run_job_queue(self, local_files: List[str], yt_url: str, cfg: AppConfig, tmpl: str) -> None:
        jobs: List[tuple[str, str]] = [("file", p) for p in local_files]
        if yt_url:
            jobs.append(("yt", yt_url))

        total_jobs = len(jobs)
        completed_files: List[str] = []
        lang_info = get_language_info(cfg.language)

        try:
            for idx, (kind, target) in enumerate(jobs, start=1):
                if self.cancel_event.is_set():
                    raise RuntimeError("使用者已取消轉錄工作。")

                prefix = f"[{idx}/{total_jobs}] "
                temp_media_to_remove: Optional[str] = None
                source_title = ""

                if kind == "yt":
                    self._ui_progress(0.02, f"{prefix}準備下載 YouTube 影片...")
                    self._ui_log(f"{prefix}開始下載 YouTube：{target}（Cookie 模式：{cfg.cookie_mode}）")
                    dl = download_youtube_media(
                        url=target,
                        output_dir=cfg.output_dir,
                        download_mode=cfg.yt_download_mode,
                        keep_media=cfg.yt_keep_media,
                        cookie_mode=cfg.cookie_mode,
                        cookie_file_path=cfg.cookie_file_path,
                        cookie_raw_text=cfg.cookie_raw_text,
                        progress_callback=lambda r, m: self._ui_progress(r * 0.3, f"{prefix}{m}"),
                        cancel_check=self.cancel_event.is_set,
                    )
                    media_path = dl.media_path
                    source_title = dl.title
                    if dl.is_temp:
                        temp_media_to_remove = dl.media_path
                    self._ui_log(f"{prefix}下載完成：{source_title}")
                else:
                    media_path = target
                    source_title = Path(target).stem
                    self._ui_log(f"{prefix}開始處理本機檔案：{Path(target).name}")

                base_offset = 0.3 if kind == "yt" else 0.0
                scale = 0.7 if kind == "yt" else 1.0

                def _cb(ratio: float, msg: str) -> None:
                    self._ui_progress(base_offset + ratio * scale, f"{prefix}{msg}")

                try:
                    if cfg.engine.startswith("Whisper"):
                        segments = transcribe_whisper(
                            media_path=media_path,
                            model_size=cfg.whisper_model,
                            language=lang_info["whisper"],
                            device=cfg.whisper_device,
                            compute_type=cfg.whisper_compute_type,
                            progress_callback=_cb,
                            cancel_check=self.cancel_event.is_set,
                        )
                    elif cfg.engine.startswith("Google Speech"):
                        segments = transcribe_google_sr(
                            media_path=media_path,
                            language_code=lang_info["google"],
                            max_chunk_seconds=cfg.google_chunk_seconds,
                            silence_db=cfg.google_silence_db,
                            min_silence=cfg.google_min_silence,
                            progress_callback=_cb,
                            cancel_check=self.cancel_event.is_set,
                        )
                    elif "Live API" in cfg.engine:
                        segments = transcribe_gemini_live(
                            media_path=media_path,
                            api_key=cfg.gemini_api_key,
                            model_name=cfg.gemini_live_model,
                            language_label=lang_info["gemini"],
                            timestamp_template=tmpl,
                            extra_prompt=cfg.gemini_prompt_extra,
                            enable_speakers=cfg.enable_speaker_diarization,
                            progress_callback=_cb,
                            cancel_check=self.cancel_event.is_set,
                        )
                    else:
                        segments = transcribe_gemini_api(
                            media_path=media_path,
                            api_key=cfg.gemini_api_key,
                            model_name=cfg.gemini_model,
                            language_label=lang_info["gemini"],
                            timestamp_template=tmpl,
                            extra_prompt=cfg.gemini_prompt_extra,
                            enable_speakers=cfg.enable_speaker_diarization,
                            progress_callback=_cb,
                            cancel_check=self.cancel_event.is_set,
                        )

                    # 若啟用講話人識別且尚未有講者標籤（如 Whisper / Google SR），執行本地聲學講者分群
                    if cfg.enable_speaker_diarization and segments and not any(s.speaker for s in segments):
                        self._ui_progress(base_offset + 0.94 * scale, f"{prefix}正在識別講話人（Speaker Diarization）...")
                        spk_count = parse_speaker_count_option(cfg.speaker_count_option)
                        segments = assign_speakers(
                            media_path=media_path,
                            segments=segments,
                            num_speakers=spk_count,
                        )
                        uniq_speakers = len({s.speaker for s in segments if s.speaker})
                        self._ui_log(f"{prefix}講話人識別完成，共辨識出 {uniq_speakers} 位講者。")
                finally:
                    if temp_media_to_remove:
                        parent_tmp = Path(temp_media_to_remove).parent
                        if parent_tmp.name.startswith("pyt_yt_"):
                            shutil.rmtree(parent_tmp, ignore_errors=True)

                result = TranscriptionResult(
                    segments=segments,
                    engine=cfg.engine,
                    language=cfg.language,
                    source_path=target,
                    source_title=source_title,
                    duration_seconds=segments[-1].end if segments else 0.0,
                )
                fps_val = float(cfg.timestamp_fps or 30)
                written = export_subtitles(
                    result=result,
                    output_dir=cfg.output_dir,
                    base_name=source_title,
                    formats=cfg.selected_formats,
                    timestamp_template=tmpl,
                    txt_include_timestamps=cfg.txt_include_timestamps,
                    range_style=cfg.timestamp_range_style,
                    fps=fps_val,
                    speaker_label_format=cfg.speaker_label_format,
                )
                completed_files.extend(written)
                self.last_result = result
                self.after(
                    0,
                    lambda r=result, t=tmpl, rs=cfg.timestamp_range_style, f=fps_val, sf=cfg.speaker_label_format: self._show_preview(
                        r, t, rs, f, sf
                    ),
                )
                self._ui_log(f"{prefix}轉錄完成（共 {len(segments)} 段），輸出：{', '.join(Path(p).name for p in written)}")

            self._ui_progress(1.0, f"全部完成！共產生 {len(completed_files)} 個檔案。")
            self.after(
                0,
                lambda: messagebox.showinfo(
                    "轉錄完成",
                    f"已完成 {total_jobs} 項工作，輸出檔案：\n" + "\n".join(completed_files[:10]),
                ),
            )
        except Exception as exc:
            err_msg = str(exc)
            self._ui_log(f"錯誤：{err_msg}")
            self._ui_progress(0.0, f"已中止：{err_msg}")
            if "取消" not in err_msg:
                self.after(0, lambda m=err_msg: messagebox.showerror("轉錄失敗", m))
        finally:
            self.after(0, self._reset_running_state)

    def _reset_running_state(self) -> None:
        self.is_running = False
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")

    def _ui_progress(self, value: float, text: str) -> None:
        v = max(0.0, min(1.0, float(value)))
        self.after(0, lambda: (self.progress_bar.set(v), self.status_var.set(text)))

    def _ui_log(self, msg: str) -> None:
        self.after(0, lambda: self._log(msg))

    def _log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.insert("end", f"[{ts}] {msg}\n")
        self.log_box.see("end")

    def _show_preview(
        self,
        result: TranscriptionResult,
        tmpl: str,
        range_style: str = "[開始 - 結束]",
        fps: float = 30.0,
        speaker_label_format: str = "[{speaker}] {text}",
    ) -> None:
        self.preview_box.delete("1.0", "end")
        if not result.segments:
            self.preview_box.insert("1.0", "（沒有辨識出任何語音文字）")
            return
        lines: List[str] = []
        for s in result.segments:
            text = format_speaker_text(s.text, s.speaker, speaker_label_format)
            if not text:
                continue
            ts_label = format_time_range(s.start, max(s.end, s.start), template=tmpl, range_style=range_style, fps=fps)
            lines.append(f"{ts_label} {text}")
        self.preview_box.insert("1.0", "\n".join(lines))

    def _on_close(self) -> None:
        save_config(self._collect_config_from_ui())
        self.destroy()


def main() -> None:
    app = PyTranscriberApp()
    app.mainloop()


if __name__ == "__main__":
    main()
