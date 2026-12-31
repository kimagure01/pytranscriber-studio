"""FFmpeg / FFprobe 音訊處理與靜音偵測切片工具。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass
class AudioChunk:
    path: str
    start: float
    end: float


def _no_window_kwargs() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise RuntimeError("找不到 ffmpeg，請確認已安裝 FFmpeg 並加入系統 PATH。")


def find_ffprobe() -> str:
    found = shutil.which("ffprobe")
    if found:
        return found
    raise RuntimeError("找不到 ffprobe，請確認已安裝 FFmpeg 並加入系統 PATH。")


def get_media_duration(media_path: str) -> float:
    """使用 ffprobe 取得媒體總長度（秒）。"""
    ffprobe = find_ffprobe()
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        media_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, **_no_window_kwargs())
    if res.returncode != 0:
        return 0.0
    try:
        return max(0.0, float(res.stdout.strip()))
    except ValueError:
        return 0.0


def extract_wav_16k_mono(input_path: str, output_wav: Optional[str] = None) -> str:
    """將任意音訊或影片轉換為 16kHz 單聲道 16-bit PCM WAV。"""
    ffmpeg = find_ffmpeg()
    if output_wav is None:
        fd, output_wav = tempfile.mkstemp(prefix="pyt_audio_", suffix=".wav")
        os.close(fd)
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        input_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-sample_fmt",
        "s16",
        output_wav,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, **_no_window_kwargs())
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg 轉檔失敗：{res.stderr[-500:]}")
    return output_wav


def detect_silence_ranges(
    wav_path: str,
    noise_db: int = -35,
    min_silence_duration: float = 0.6,
) -> List[Tuple[float, float]]:
    """偵測音訊中的靜音區間 [(start, end), ...]。"""
    ffmpeg = find_ffmpeg()
    cmd = [
        ffmpeg,
        "-i",
        wav_path,
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence_duration}",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        check=False,
        **_no_window_kwargs(),
    )
    output = res.stderr or ""
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", output)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", output)]
    ranges: List[Tuple[float, float]] = []
    for idx, s in enumerate(starts):
        e = ends[idx] if idx < len(ends) else s + min_silence_duration
        ranges.append((s, e))
    return ranges


def build_speech_segments(
    total_duration: float,
    silence_ranges: List[Tuple[float, float]],
    max_chunk_seconds: float = 30.0,
    min_chunk_seconds: float = 1.2,
    padding: float = 0.15,
) -> List[Tuple[float, float]]:
    """依據靜音區間切出合理的語音片段，並限制每段最大長度。"""
    if total_duration <= 0:
        return []

    raw_segments: List[Tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silence_ranges:
        if s_start - cursor >= 0.4:
            raw_segments.append((max(0.0, cursor - padding), min(total_duration, s_start + padding)))
        cursor = max(cursor, s_end)
    if total_duration - cursor >= 0.4:
        raw_segments.append((max(0.0, cursor - padding), total_duration))

    if not raw_segments:
        raw_segments = [(0.0, total_duration)]

    # 合併過短片段 & 拆分過長片段
    merged: List[Tuple[float, float]] = []
    for start, end in raw_segments:
        if merged and (start - merged[-1][1] < 0.35) and (end - merged[-1][0] <= max_chunk_seconds):
            merged[-1] = (merged[-1][0], end)
        elif merged and (merged[-1][1] - merged[-1][0] < min_chunk_seconds) and (end - merged[-1][0] <= max_chunk_seconds):
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))

    final_segments: List[Tuple[float, float]] = []
    for start, end in merged:
        length = end - start
        if length <= max_chunk_seconds:
            final_segments.append((start, end))
        else:
            cur = start
            while cur < end:
                nxt = min(end, cur + max_chunk_seconds)
                if nxt - cur >= 0.5:
                    final_segments.append((cur, nxt))
                cur = nxt

    return final_segments


def slice_wav_chunks(
    wav_path: str,
    segments: List[Tuple[float, float]],
    temp_dir: Optional[str] = None,
) -> List[AudioChunk]:
    """將 WAV 檔案依照時間區間切割為多個小 WAV。"""
    ffmpeg = find_ffmpeg()
    if temp_dir is None:
        temp_dir = tempfile.mkdtemp(prefix="pyt_chunks_")
    Path(temp_dir).mkdir(parents=True, exist_ok=True)

    chunks: List[AudioChunk] = []
    for idx, (start, end) in enumerate(segments):
        duration = max(0.1, end - start)
        chunk_path = str(Path(temp_dir) / f"chunk_{idx:05d}.wav")
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            wav_path,
            "-ac",
            "1",
            "-ar",
            "16000",
            "-sample_fmt",
            "s16",
            chunk_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, **_no_window_kwargs())
        if res.returncode == 0 and Path(chunk_path).exists():
            chunks.append(AudioChunk(path=chunk_path, start=start, end=end))
    return chunks


def extract_pcm_bytes(input_path: str, start: float = 0.0, duration: Optional[float] = None) -> bytes:
    """輸出 16kHz 單聲道 16-bit signed LE PCM 原始位元組（供 Gemini Live API 串流）。"""
    ffmpeg = find_ffmpeg()
    cmd = [ffmpeg, "-y"]
    if start > 0:
        cmd.extend(["-ss", f"{start:.3f}"])
    if duration is not None:
        cmd.extend(["-t", f"{duration:.3f}"])
    cmd.extend([
        "-i",
        input_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "s16le",
        "pipe:1",
    ])
    res = subprocess.run(cmd, capture_output=True, check=False, **_no_window_kwargs())
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg 轉 PCM 失敗：{res.stderr.decode('utf-8', errors='ignore')[-500:]}")
    return res.stdout
