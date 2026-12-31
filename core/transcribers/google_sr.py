"""Google Speech Recognition 免費轉錄引擎（參考 pyTranscriber / autosub 架構）。"""
from __future__ import annotations

import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional

from core.audio_utils import (
    AudioChunk,
    build_speech_segments,
    detect_silence_ranges,
    extract_wav_16k_mono,
    get_media_duration,
    slice_wav_chunks,
)
from core.models import TranscriptSegment
from core.transcribers.base import CancelCheck, ProgressCallback, check_cancelled


def _recognize_chunk(
    chunk: AudioChunk,
    language_code: str,
    max_retries: int = 2,
) -> Optional[TranscriptSegment]:
    import speech_recognition as sr

    recognizer = sr.Recognizer()
    with sr.AudioFile(chunk.path) as source:
        audio_data = recognizer.record(source)

    for attempt in range(max_retries + 1):
        try:
            text = recognizer.recognize_google(audio_data, language=language_code)
            text = (text or "").strip()
            if text:
                return TranscriptSegment(start=chunk.start, end=chunk.end, text=text)
            return None
        except sr.UnknownValueError:
            return None
        except sr.RequestError:
            if attempt < max_retries:
                time.sleep(0.8 * (attempt + 1))
                continue
            raise
    return None


def transcribe_google_sr(
    media_path: str,
    language_code: str = "zh-TW",
    max_chunk_seconds: int = 30,
    silence_db: int = -35,
    min_silence: float = 0.6,
    max_workers: int = 4,
    progress_callback: Optional[ProgressCallback] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> List[TranscriptSegment]:
    """使用 Google Speech Recognition API 免費轉錄音檔/影片。"""
    temp_dir = tempfile.mkdtemp(prefix="pyt_gsr_")
    try:
        if progress_callback:
            progress_callback(0.03, "Google SR：正在轉換為 16kHz 單聲道音訊...")
        check_cancelled(cancel_check)

        wav_path = str(Path(temp_dir) / "full_audio.wav")
        extract_wav_16k_mono(media_path, wav_path)
        duration = get_media_duration(wav_path)
        if duration <= 0:
            raise RuntimeError("無法讀取音訊長度，請確認檔案格式是否正確。")

        if progress_callback:
            progress_callback(0.10, "Google SR：正在進行靜音偵測與智能切片...")
        check_cancelled(cancel_check)

        silences = detect_silence_ranges(
            wav_path,
            noise_db=silence_db,
            min_silence_duration=min_silence,
        )
        speech_ranges = build_speech_segments(
            total_duration=duration,
            silence_ranges=silences,
            max_chunk_seconds=float(max_chunk_seconds),
        )
        if not speech_ranges:
            return []

        chunks = slice_wav_chunks(
            wav_path,
            speech_ranges,
            temp_dir=str(Path(temp_dir) / "chunks"),
        )
        if not chunks:
            return []

        total = len(chunks)
        if progress_callback:
            progress_callback(0.18, f"Google SR：共切出 {total} 段語音，開始辨識...")

        results: List[TranscriptSegment] = []
        done = 0
        with ThreadPoolExecutor(max_workers=max(1, min(max_workers, 6))) as executor:
            future_map = {
                executor.submit(_recognize_chunk, chunk, language_code): chunk
                for chunk in chunks
            }
            for future in as_completed(future_map):
                check_cancelled(cancel_check)
                done += 1
                try:
                    seg = future.result()
                    if seg:
                        results.append(seg)
                except Exception as exc:
                    if progress_callback:
                        progress_callback(
                            0.18 + 0.80 * (done / total),
                            f"Google SR：第 {done}/{total} 段辨識略過（{exc}）",
                        )
                    continue

                if progress_callback:
                    ratio = 0.18 + 0.80 * (done / total)
                    progress_callback(ratio, f"Google SR：已完成 {done}/{total} 段語音辨識...")

        results.sort(key=lambda s: s.start)
        return results
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
