"""字幕與逐字稿多格式匯出模組。

支援格式：.srt, .txt, .vtt, .lrc, .ass, .json, .md
支援講話人標籤格式化、時間格式模板、FPS 與時間區間樣式設定。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, List

from core.models import TranscriptSegment, TranscriptionResult
from core.timestamp_formatter import (
    format_ass_time,
    format_lrc_time,
    format_speaker_text,
    format_srt_time,
    format_time_range,
    format_timestamp,
    format_vtt_time,
)


def sanitize_filename(name: str, max_len: int = 120) -> str:
    """移除 Windows 不允許的檔名字元。"""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().rstrip(".")
    if not cleaned:
        cleaned = "transcript"
    return cleaned[:max_len]


def render_srt(
    segments: List[TranscriptSegment],
    speaker_label_format: str = "[{speaker}] {text}",
) -> str:
    blocks: List[str] = []
    for idx, seg in enumerate(segments, start=1):
        text = format_speaker_text(seg.text, seg.speaker, speaker_label_format)
        if not text:
            continue
        start_s = format_srt_time(seg.start)
        end_s = format_srt_time(max(seg.end, seg.start + 0.1))
        blocks.append(f"{idx}\n{start_s} --> {end_s}\n{text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def render_vtt(
    segments: List[TranscriptSegment],
    speaker_label_format: str = "[{speaker}] {text}",
) -> str:
    blocks: List[str] = ["WEBVTT"]
    for idx, seg in enumerate(segments, start=1):
        text = format_speaker_text(seg.text, seg.speaker, speaker_label_format)
        if not text:
            continue
        start_s = format_vtt_time(seg.start)
        end_s = format_vtt_time(max(seg.end, seg.start + 0.1))
        blocks.append(f"{idx}\n{start_s} --> {end_s}\n{text}")
    return "\n\n".join(blocks) + "\n"


def render_txt(
    segments: List[TranscriptSegment],
    include_timestamps: bool = True,
    timestamp_template: str = "HH:MM:SS",
    range_style: str = "[開始 - 結束]",
    fps: float = 30.0,
    speaker_label_format: str = "[{speaker}] {text}",
) -> str:
    lines: List[str] = []
    for seg in segments:
        text = format_speaker_text(seg.text, seg.speaker, speaker_label_format)
        if not text:
            continue
        if include_timestamps:
            ts_label = format_time_range(
                seg.start,
                max(seg.end, seg.start),
                template=timestamp_template,
                range_style=range_style,
                fps=fps,
            )
            lines.append(f"{ts_label} {text}")
        else:
            lines.append(text)
    return "\n".join(lines) + ("\n" if lines else "")


def render_lrc(
    segments: List[TranscriptSegment],
    speaker_label_format: str = "[{speaker}] {text}",
) -> str:
    lines: List[str] = []
    for seg in segments:
        text = format_speaker_text(seg.text, seg.speaker, speaker_label_format).replace("\n", " ")
        if not text:
            continue
        ts = format_lrc_time(seg.start)
        lines.append(f"[{ts}]{text}")
    return "\n".join(lines) + ("\n" if lines else "")


def render_ass(
    segments: List[TranscriptSegment],
    title: str = "Transcript",
    speaker_label_format: str = "[{speaker}] {text}",
) -> str:
    header = f"""[Script Info]
Title: {title}
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft JhengHei,52,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,40,40,48,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: List[str] = []
    for seg in segments:
        text = format_speaker_text(seg.text, seg.speaker, speaker_label_format).replace("\n", r"\N")
        if not text:
            continue
        start_s = format_ass_time(seg.start)
        end_s = format_ass_time(max(seg.end, seg.start + 0.1))
        name = seg.speaker.strip() if seg.speaker else ""
        events.append(f"Dialogue: 0,{start_s},{end_s},Default,{name},0,0,0,,{text}")
    return header + "\n".join(events) + ("\n" if events else "")


def render_json(
    result: TranscriptionResult,
    timestamp_template: str = "HH:MM:SS",
    fps: float = 30.0,
) -> str:
    payload = {
        "title": result.source_title,
        "source_path": result.source_path,
        "engine": result.engine,
        "language": result.language,
        "duration_seconds": round(result.duration_seconds, 3),
        "timestamp_format": timestamp_template,
        "fps": fps,
        "segments": [
            {
                "index": idx,
                "start": round(seg.start, 3),
                "end": round(seg.end, 3),
                "start_formatted": format_timestamp(seg.start, timestamp_template, fps=fps),
                "end_formatted": format_timestamp(seg.end, timestamp_template, fps=fps),
                "speaker": seg.speaker.strip() if seg.speaker else "",
                "text": seg.text.strip(),
            }
            for idx, seg in enumerate(result.segments, start=1)
            if seg.text.strip()
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def render_markdown(
    result: TranscriptionResult,
    include_timestamps: bool = True,
    timestamp_template: str = "HH:MM:SS",
    range_style: str = "[開始 - 結束]",
    fps: float = 30.0,
    speaker_label_format: str = "[{speaker}] {text}",
) -> str:
    lines: List[str] = [
        f"# {result.source_title or '語音轉文字逐字稿'}",
        "",
        f"- **引擎**：{result.engine}",
        f"- **語言**：{result.language}",
        f"- **時間軸格式**：`{timestamp_template}`",
        "",
        "## 逐字稿內容",
        "",
    ]
    for seg in result.segments:
        text = format_speaker_text(seg.text, seg.speaker, speaker_label_format)
        if not text:
            continue
        if include_timestamps:
            ts_label = format_time_range(
                seg.start,
                max(seg.end, seg.start),
                template=timestamp_template,
                range_style=range_style,
                fps=fps,
            )
            lines.append(f"- `{ts_label}` {text}")
        else:
            lines.append(f"- {text}")
    return "\n".join(lines) + "\n"


def export_subtitles(
    result: TranscriptionResult,
    output_dir: str | Path,
    base_name: str,
    formats: Iterable[str],
    timestamp_template: str = "HH:MM:SS",
    txt_include_timestamps: bool = True,
    range_style: str = "[開始 - 結束]",
    fps: float = 30.0,
    speaker_label_format: str = "[{speaker}] {text}",
) -> List[str]:
    """依據指定格式匯出多個字幕檔，回傳已建立的檔案路徑清單。"""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_base = sanitize_filename(base_name)

    written: List[str] = []
    for fmt in formats:
        ext = fmt.lower().lstrip(".")
        if ext == "str":
            ext = "srt"
        content = ""
        if ext == "srt":
            content = render_srt(result.segments, speaker_label_format=speaker_label_format)
        elif ext == "vtt":
            content = render_vtt(result.segments, speaker_label_format=speaker_label_format)
        elif ext == "txt":
            content = render_txt(
                result.segments,
                include_timestamps=txt_include_timestamps,
                timestamp_template=timestamp_template,
                range_style=range_style,
                fps=fps,
                speaker_label_format=speaker_label_format,
            )
        elif ext == "lrc":
            content = render_lrc(result.segments, speaker_label_format=speaker_label_format)
        elif ext == "ass":
            content = render_ass(
                result.segments,
                title=result.source_title or safe_base,
                speaker_label_format=speaker_label_format,
            )
        elif ext == "json":
            content = render_json(result, timestamp_template=timestamp_template, fps=fps)
        elif ext == "md":
            content = render_markdown(
                result,
                include_timestamps=txt_include_timestamps,
                timestamp_template=timestamp_template,
                range_style=range_style,
                fps=fps,
                speaker_label_format=speaker_label_format,
            )
        else:
            continue

        out_path = out_dir / f"{safe_base}.{ext}"
        out_path.write_text(content, encoding="utf-8-sig" if ext in {"srt", "txt"} else "utf-8")
        written.append(str(out_path))

    result.output_files = written
    return written
