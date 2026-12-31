"""Google Gemini API 與 Gemini Live API 轉錄引擎（使用官方 google-genai SDK）。

支援兩種模式：
1. 標準多模態模式（gemini-2.5-flash / gemini-2.5-pro / gemini-2.0-flash）：
   上傳音訊檔或 inline audio bytes，請 Gemini 輸出含時間軸的完整逐字稿。
2. Gemini Live API 模式（即時 WebSocket 串流）：
   透過 `client.aio.live.connect(...)` 串流 16kHz PCM 音訊並即時收集輸入/輸出轉錄文字。
"""
from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import List, Optional

from core.audio_utils import (
    extract_pcm_bytes,
    extract_wav_16k_mono,
    get_media_duration,
)
from core.models import TranscriptSegment
from core.timestamp_formatter import parse_timestamped_text
from core.transcribers.base import CancelCheck, ProgressCallback, check_cancelled


def _build_api_prompt(
    language_label: str,
    timestamp_template: str,
    extra_prompt: str = "",
    enable_speakers: bool = False,
) -> str:
    speaker_rule = (
        f"\n- 請辨識並區分不同講話人，在每句時間軸後方加上講者標籤（如 [講者 1]、[講者 2]），"
        f"格式範例：[{timestamp_template}] [講者 1] 文字內容"
        if enable_speakers
        else ""
    )
    base = (
        f"請將這段音訊完整轉錄為「{language_label}」逐字稿。\n"
        f"嚴格要求：\n"
        f"- 每一句話都要加上準確的時間軸，格式為：[{timestamp_template}] 文字內容{speaker_rule}\n"
        f"- 忠實轉錄原話，不要省略、不要摘要、不要加入額外說明或開場白。\n"
        f"- 標點符號與斷句自然清楚，適合匯出為 SRT 字幕。"
    )
    if extra_prompt.strip():
        base += f"\n補充指示：{extra_prompt.strip()}"
    return base


def transcribe_gemini_api(
    media_path: str,
    api_key: str,
    model_name: str = "gemini-2.5-flash",
    language_label: str = "繁體中文（台灣）",
    timestamp_template: str = "HH:MM:SS",
    extra_prompt: str = "",
    enable_speakers: bool = False,
    progress_callback: Optional[ProgressCallback] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> List[TranscriptSegment]:
    """使用標準 Google Gemini API 進行音訊轉錄。"""
    if not api_key.strip():
        raise ValueError("請先輸入 Google Gemini API Key。")

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key.strip())
    prompt = _build_api_prompt(
        language_label,
        timestamp_template,
        extra_prompt,
        enable_speakers=enable_speakers,
    )

    temp_dir = tempfile.mkdtemp(prefix="pyt_gemini_")
    uploaded_file = None
    try:
        if progress_callback:
            progress_callback(0.08, "Gemini API：正在準備音訊檔案...")
        check_cancelled(cancel_check)

        src = Path(media_path)
        audio_path = str(src)
        # 若為影片檔，先抽出輕量 WAV 音訊以加快上傳
        if src.suffix.lower() in {".mp4", ".mkv", ".avi", ".mov", ".webm"}:
            audio_path = str(Path(temp_dir) / "audio.wav")
            extract_wav_16k_mono(str(src), audio_path)

        file_size = Path(audio_path).stat().st_size
        if progress_callback:
            progress_callback(0.22, f"Gemini API：正在上傳音訊（{file_size / (1024*1024):.1f} MB）...")
        check_cancelled(cancel_check)

        if file_size <= 18 * 1024 * 1024:
            suffix = Path(audio_path).suffix.lower()
            mime_map = {
                ".mp3": "audio/mp3",
                ".wav": "audio/wav",
                ".m4a": "audio/mp4",
                ".flac": "audio/flac",
                ".ogg": "audio/ogg",
                ".aac": "audio/aac",
            }
            mime_type = mime_map.get(suffix, "audio/wav")
            audio_bytes = Path(audio_path).read_bytes()
            contents = [
                types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                prompt,
            ]
        else:
            uploaded_file = client.files.upload(file=audio_path)
            contents = [uploaded_file, prompt]

        if progress_callback:
            progress_callback(0.55, f"Gemini API（{model_name}）：正在辨識與生成逐字稿...")
        check_cancelled(cancel_check)

        response = client.models.generate_content(
            model=model_name,
            contents=contents,
        )
        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            raise RuntimeError("Gemini API 未回傳文字內容，請檢查模型名稱或音訊品質。")

        if progress_callback:
            progress_callback(0.92, "Gemini API：正在解析時間軸與整理字幕...")
        return parse_timestamped_text(raw_text, default_duration=4.0)
    finally:
        if uploaded_file is not None:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass
        shutil.rmtree(temp_dir, ignore_errors=True)


async def _run_gemini_live_stream(
    media_path: str,
    api_key: str,
    model_name: str,
    language_label: str,
    timestamp_template: str,
    extra_prompt: str,
    enable_speakers: bool,
    progress_callback: Optional[ProgressCallback],
    cancel_check: Optional[CancelCheck],
) -> List[TranscriptSegment]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key.strip())
    prompt = _build_api_prompt(
        language_label,
        timestamp_template,
        extra_prompt,
        enable_speakers=enable_speakers,
    )

    total_duration = get_media_duration(media_path)
    if progress_callback:
        progress_callback(0.08, "Gemini Live API：正在萃取 16kHz PCM 串流資料...")
    check_cancelled(cancel_check)

    pcm_data = extract_pcm_bytes(media_path)
    if not pcm_data:
        raise RuntimeError("音訊 PCM 資料為空，無法進行 Live 串流轉錄。")

    # 16kHz * 16bit (2 bytes) = 32000 bytes/sec
    bytes_per_sec = 32000
    chunk_size = bytes_per_sec  # 每次送 1 秒音訊
    total_bytes = len(pcm_data)

    config = types.LiveConnectConfig(
        response_modalities=["TEXT"],
        system_instruction=types.Content(parts=[types.Part.from_text(text=prompt)]),
        input_audio_transcription=types.AudioTranscriptionConfig(),
    )

    if progress_callback:
        progress_callback(0.15, f"Gemini Live API：正在連線至 {model_name}...")

    collected_model_text: List[str] = []
    collected_input_transcript: List[str] = []

    async with client.aio.live.connect(model=model_name, config=config) as session:
        async def _send_audio() -> None:
            sent = 0
            while sent < total_bytes:
                check_cancelled(cancel_check)
                part = pcm_data[sent : sent + chunk_size]
                await session.send_realtime_input(
                    audio=types.Blob(data=part, mime_type="audio/pcm;rate=16000")
                )
                sent += len(part)
                if progress_callback:
                    ratio = 0.18 + 0.57 * min(1.0, sent / total_bytes)
                    sec_done = sent / bytes_per_sec
                    progress_callback(
                        ratio,
                        f"Gemini Live：正在串流音訊 {sec_done:.1f}s / {max(total_duration, total_bytes/bytes_per_sec):.1f}s...",
                    )
                await asyncio.sleep(0.02)
            await session.send_realtime_input(audio_stream_end=True)

        async def _receive_responses() -> None:
            async for message in session.receive():
                check_cancelled(cancel_check)
                sc = getattr(message, "server_content", None)
                if not sc:
                    continue
                in_tr = getattr(sc, "input_transcription", None)
                if in_tr and getattr(in_tr, "text", None):
                    collected_input_transcript.append(in_tr.text)
                model_turn = getattr(sc, "model_turn", None)
                if model_turn and getattr(model_turn, "parts", None):
                    for part in model_turn.parts:
                        txt = getattr(part, "text", None)
                        if txt:
                            collected_model_text.append(txt)
                if getattr(sc, "turn_complete", False):
                    break

        await asyncio.gather(_send_audio(), _receive_responses())

    if progress_callback:
        progress_callback(0.92, "Gemini Live API：正在整理即時轉錄結果...")

    combined = "".join(collected_model_text).strip() or "".join(collected_input_transcript).strip()
    if not combined:
        raise RuntimeError(
            "Gemini Live API 連線成功但未收到文字轉錄。請確認模型名稱支援 Live API，或改用「Google Gemini API (標準多模態)」。"
        )
    return parse_timestamped_text(combined, default_duration=4.0)


def transcribe_gemini_live(
    media_path: str,
    api_key: str,
    model_name: str = "gemini-2.5-flash-native-audio-preview-09-2025",
    language_label: str = "繁體中文（台灣）",
    timestamp_template: str = "HH:MM:SS",
    extra_prompt: str = "",
    enable_speakers: bool = False,
    progress_callback: Optional[ProgressCallback] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> List[TranscriptSegment]:
    """使用 Google Gemini Live API 即時串流轉錄音訊（同步包裝介面）。"""
    if not api_key.strip():
        raise ValueError("請先輸入 Google Gemini API Key。")

    return asyncio.run(
        _run_gemini_live_stream(
            media_path=media_path,
            api_key=api_key,
            model_name=model_name,
            language_label=language_label,
            timestamp_template=timestamp_template,
            extra_prompt=extra_prompt,
            enable_speakers=enable_speakers,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
        )
    )
