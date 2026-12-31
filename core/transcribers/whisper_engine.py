"""faster-whisper 本地轉錄引擎（支援 CUDA GPU 加速與自動 CPU 退回）。"""
from __future__ import annotations

from typing import List, Optional

from core.audio_utils import get_media_duration
from core.models import TranscriptSegment
from core.transcribers.base import CancelCheck, ProgressCallback, check_cancelled


def _detect_device_and_compute(device: str, compute_type: str) -> tuple[str, str]:
    dev = (device or "auto").lower()
    ctype = (compute_type or "auto").lower()

    if dev == "auto":
        try:
            import ctranslate2

            if ctranslate2.get_cuda_device_count() > 0:
                dev = "cuda"
            else:
                dev = "cpu"
        except Exception:
            dev = "cpu"

    if ctype == "auto":
        ctype = "float16" if dev == "cuda" else "int8"

    return dev, ctype


def transcribe_whisper(
    media_path: str,
    model_size: str = "small",
    language: Optional[str] = "zh",
    device: str = "auto",
    compute_type: str = "auto",
    progress_callback: Optional[ProgressCallback] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> List[TranscriptSegment]:
    """使用 faster-whisper 執行高品質本地語音轉文字。"""
    from faster_whisper import WhisperModel

    dev, ctype = _detect_device_and_compute(device, compute_type)
    if progress_callback:
        progress_callback(0.05, f"Whisper：正在載入模型「{model_size}」（{dev}/{ctype}）...")
    check_cancelled(cancel_check)

    try:
        model = WhisperModel(model_size, device=dev, compute_type=ctype)
    except Exception as first_err:
        if dev == "cuda":
            if progress_callback:
                progress_callback(0.06, f"Whisper CUDA 初始化失敗，改用 CPU int8 模式（{first_err}）...")
            dev, ctype = "cpu", "int8"
            model = WhisperModel(model_size, device=dev, compute_type=ctype)
        else:
            raise

    total_duration = get_media_duration(media_path)
    lang_arg = None if (not language or language == "auto") else language

    if progress_callback:
        progress_callback(0.12, f"Whisper：開始轉錄（語言：{lang_arg or '自動偵測'}）...")
    check_cancelled(cancel_check)

    segments_gen, info = model.transcribe(
        media_path,
        language=lang_arg,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        beam_size=5,
    )

    if total_duration <= 0:
        total_duration = float(getattr(info, "duration", 0.0) or 0.0)

    results: List[TranscriptSegment] = []
    for seg in segments_gen:
        check_cancelled(cancel_check)
        text = (seg.text or "").strip()
        if text:
            results.append(TranscriptSegment(start=float(seg.start), end=float(seg.end), text=text))
        if progress_callback:
            if total_duration > 0:
                ratio = 0.12 + 0.86 * min(1.0, float(seg.end) / total_duration)
            else:
                ratio = 0.5
            progress_callback(ratio, f"Whisper：已轉錄至 {seg.end:.1f} 秒（共 {len(results)} 段）")

    return results
