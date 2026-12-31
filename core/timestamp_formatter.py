"""時間軸格式化與文字時間軸／講者解析模組。

支援常見時間軸格式與使用者指定的 HH:MM:NN（NN 可代表秒數、百分秒或自訂兩位數尾碼），
並支援中文時間格式（H時M分S秒、mm分ss秒）、影格時間碼（FPS）與多種時間區間樣式。
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

from core.models import TranscriptSegment

# 時間軸預設格式清單：(顯示名稱, 格式模板)
# 支援占位符：
#   HH  = 時（2 位補零）
#   H   = 時（不補零）
#   MM  = 分（2 位補零）
#   M   = 分（不補零）
#   SS  = 秒（2 位補零）
#   S   = 秒（不補零）
#   NN  = 兩位秒數 / 尾碼（預設等同 SS；若模板已含 SS/S，則 NN 視為百分秒 00-99）
#   mmm = 毫秒（3 位）
#   cc  = 百分秒（2 位）
#   ff  = 影格數（2 位，依設定之 FPS 計算）
TIMESTAMP_PRESETS: List[Tuple[str, str]] = [
    ("HH:MM:SS", "HH:MM:SS"),
    ("HH:MM:NN（時:分:秒）", "HH:MM:NN"),
    ("[HH:MM:SS]", "[HH:MM:SS]"),
    ("HH:MM:SS,mmm（SRT 標準）", "HH:MM:SS,mmm"),
    ("HH:MM:SS.mmm（VTT 標準）", "HH:MM:SS.mmm"),
    ("HH:MM:SS.NN（百分秒）", "HH:MM:SS.NN"),
    ("HH:MM:SS:ff（影格時間碼）", "HH:MM:SS:ff"),
    ("H:MM:SS（省略時首零）", "H:MM:SS"),
    ("H時M分S秒（中文格式）", "H時M分S秒"),
    ("MM分SS秒（中文分秒）", "MM分SS秒"),
    ("MM:SS", "MM:SS"),
    ("MM:SS.cc（LRC 標準）", "MM:SS.cc"),
]

PRESET_TEMPLATE_MAP: Dict[str, str] = {label: tmpl for label, tmpl in TIMESTAMP_PRESETS}


def resolve_template(preset_or_custom: str, custom_format: str = "") -> str:
    """依據預設名稱或自訂字串取得實際模板。"""
    if preset_or_custom in PRESET_TEMPLATE_MAP:
        return PRESET_TEMPLATE_MAP[preset_or_custom]
    if preset_or_custom == "自訂格式" and custom_format.strip():
        return custom_format.strip()
    return preset_or_custom.strip() or "HH:MM:SS"


def format_timestamp(seconds: float, template: str = "HH:MM:SS", fps: float = 30.0) -> str:
    """將秒數轉為指定格式的時間軸字串。"""
    total_seconds = max(0.0, float(seconds))
    total_ms = int(round(total_seconds * 1000))

    hours = total_ms // 3_600_000
    rem = total_ms % 3_600_000
    minutes = rem // 60_000
    rem %= 60_000
    secs = rem // 1000
    ms = rem % 1000
    centiseconds = ms // 10
    fps_val = max(1.0, float(fps))
    frames = int((ms / 1000.0) * fps_val)

    total_minutes = total_ms // 60_000

    out = template
    has_hh = ("HH" in out) or bool(re.search(r"(?<![A-Za-z])H(?![A-Za-z])", out))
    has_ss = ("SS" in out) or bool(re.search(r"(?<![A-Za-z])S(?![A-Za-z])", out))

    replacements = {
        "mmm": f"{ms:03d}",
        "HH": f"{hours:02d}",
        "H": f"{hours}",
        "MM": f"{minutes:02d}" if has_hh else f"{total_minutes:02d}",
        "M": f"{minutes}" if has_hh else f"{total_minutes}",
        "SS": f"{secs:02d}",
        "S": f"{secs}",
        "NN": f"{centiseconds:02d}" if has_ss else f"{secs:02d}",
        "cc": f"{centiseconds:02d}",
        "ff": f"{frames:02d}",
    }

    pattern = re.compile(r"mmm|HH|MM|SS|NN|cc|ff|H|M|S")
    return pattern.sub(lambda m: replacements[m.group(0)], out)


def format_time_range(
    start: float,
    end: float,
    template: str = "HH:MM:SS",
    range_style: str = "[開始 - 結束]",
    fps: float = 30.0,
) -> str:
    """依據模板與區間顯示樣式格式化開始／結束時間軸。"""
    ts_start = format_timestamp(start, template, fps=fps)
    ts_end = format_timestamp(max(end, start), template, fps=fps)
    bare_start = ts_start[1:-1] if (ts_start.startswith("[") and ts_start.endswith("]")) else ts_start
    bare_end = ts_end[1:-1] if (ts_end.startswith("[") and ts_end.endswith("]")) else ts_end

    if range_style == "[開始 - 結束]":
        return f"[{bare_start} - {bare_end}]"
    if range_style == "開始 - 結束":
        return f"{bare_start} - {bare_end}"
    if range_style == "開始 --> 結束":
        return f"{bare_start} --> {bare_end}"
    if range_style == "[開始]":
        return f"[{bare_start}]"
    if range_style == "開始~結束":
        return f"{bare_start}~{bare_end}"
    if range_style == "僅開始時間":
        return bare_start
    return f"[{bare_start} - {bare_end}]"


def format_srt_time(seconds: float) -> str:
    return format_timestamp(seconds, "HH:MM:SS,mmm")


def format_vtt_time(seconds: float) -> str:
    return format_timestamp(seconds, "HH:MM:SS.mmm")


def format_lrc_time(seconds: float) -> str:
    return format_timestamp(seconds, "MM:SS.cc")


def format_ass_time(seconds: float) -> str:
    total_seconds = max(0.0, float(seconds))
    total_cs = int(round(total_seconds * 100))
    hours = total_cs // 360_000
    rem = total_cs % 360_000
    minutes = rem // 6000
    rem %= 6000
    secs = rem // 100
    cs = rem % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def format_speaker_text(
    text: str,
    speaker: str = "",
    label_format: str = "[{speaker}] {text}",
) -> str:
    """若片段有講者標籤，套用指定講者格式。"""
    clean_text = text.strip()
    clean_speaker = (speaker or "").strip()
    if not clean_speaker:
        return clean_text
    try:
        return label_format.format(speaker=clean_speaker, text=clean_text)
    except Exception:
        return f"[{clean_speaker}] {clean_text}"


def extract_speaker_prefix(text: str) -> Tuple[str, str]:
    """從文字開頭偵測並分離講者標籤，例如 `[講者 1] 你好` 或 `Speaker 1: Hello`。"""
    raw = text.strip()
    # [講者 1] / (主持人) / 【來賓 A】
    m_bracket = re.match(
        r"^(?:\[|【|\()(?P<spk>(?:講者|說話者|主持人|來賓|旁白|Speaker|SPEAKER|Host|Guest)[^\]】\)]{0,16})(?:\]|】|\))\s*[:：]?\s*(?P<rest>.+)$",
        raw,
    )
    if m_bracket:
        return m_bracket.group("spk").strip(), m_bracket.group("rest").strip()

    # 講者 1：你好 / Speaker A: Hello
    m_colon = re.match(
        r"^(?P<spk>(?:講者|說話者|主持人|來賓|旁白|Speaker|SPEAKER|Host|Guest)\s*[A-Za-z0-9一二三四五六七八九十]{0,6})\s*[:：]\s*(?P<rest>.+)$",
        raw,
    )
    if m_colon:
        return m_colon.group("spk").strip(), m_colon.group("rest").strip()

    return "", raw


def _parse_time_str(ts: str) -> float:
    """將 HH:MM:SS(.mmm|,mmm) 或 MM:SS(.mmm) 轉為秒數。"""
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(parts[0])
    except ValueError:
        return 0.0


_LINE_RANGE_RE = re.compile(
    r"^\s*[\[\(]?\s*(?P<start>\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)\s*"
    r"(?:-->|->|~|—|–|-|至)\s*"
    r"(?P<end>\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)\s*[\]\)]?\s*[:：]?\s*(?P<text>.*)$"
)
_LINE_SINGLE_RE = re.compile(
    r"^\s*[\[\(]?\s*(?P<start>\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)\s*[\]\)]?\s*[-:：]?\s*(?P<text>.+)$"
)


def parse_timestamped_text(raw_text: str, default_duration: float = 4.0) -> List[TranscriptSegment]:
    """將包含時間軸（與選用講者標籤）的輸出解析為 TranscriptSegment 清單。"""
    lines = [line.rstrip() for line in raw_text.replace("\r\n", "\n").split("\n")]
    segments: List[TranscriptSegment] = []

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line or line.upper() == "WEBVTT" or re.fullmatch(r"\d+", line):
            i += 1
            continue

        m_range = _LINE_RANGE_RE.match(line)
        if m_range:
            start = _parse_time_str(m_range.group("start"))
            end = _parse_time_str(m_range.group("end"))
            text = m_range.group("text").strip()
            if not text:
                text_lines: List[str] = []
                i += 1
                while i < len(lines) and lines[i].strip() and not _LINE_RANGE_RE.match(lines[i]):
                    text_lines.append(lines[i].strip())
                    i += 1
                text = " ".join(text_lines)
            else:
                i += 1
            if text:
                spk, rest = extract_speaker_prefix(text)
                segments.append(TranscriptSegment(start=start, end=max(end, start + 0.5), text=rest, speaker=spk))
            continue

        m_single = _LINE_SINGLE_RE.match(line)
        if m_single:
            start = _parse_time_str(m_single.group("start"))
            text = m_single.group("text").strip()
            if text:
                spk, rest = extract_speaker_prefix(text)
                segments.append(TranscriptSegment(start=start, end=start + default_duration, text=rest, speaker=spk))
            i += 1
            continue

        spk, rest = extract_speaker_prefix(line)
        segments.append(
            TranscriptSegment(
                start=segments[-1].end if segments else 0.0,
                end=(segments[-1].end if segments else 0.0) + default_duration,
                text=rest,
                speaker=spk,
            )
        )
        i += 1

    for idx in range(len(segments) - 1):
        if segments[idx + 1].start > segments[idx].start:
            segments[idx].end = segments[idx + 1].start

    return segments
