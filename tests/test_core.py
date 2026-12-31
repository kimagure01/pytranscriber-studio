"""核心功能單元測試：時間格式、區間樣式、講話人識別、字幕匯出、Cookie 轉換與 Chrome Gemini 文字解析。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from core.chrome_gemini import parse_chrome_gemini_transcript
from core.diarization import _extract_segment_feature, _kmeans_cosine, parse_speaker_count_option
from core.downloader import convert_raw_cookie_to_netscape, is_youtube_url
from core.models import TranscriptSegment, TranscriptionResult
from core.subtitle_exporter import export_subtitles, render_lrc, render_srt, render_txt, render_vtt
from core.timestamp_formatter import (
    extract_speaker_prefix,
    format_speaker_text,
    format_time_range,
    format_timestamp,
    parse_timestamped_text,
    resolve_template,
)


class TestTimestampFormatter(unittest.TestCase):
    def test_standard_and_hh_mm_nn(self) -> None:
        self.assertEqual(format_timestamp(3923.45, "HH:MM:SS"), "01:05:23")
        self.assertEqual(format_timestamp(3923.45, "HH:MM:NN"), "01:05:23")
        self.assertEqual(format_timestamp(3923.45, "HH:MM:SS.NN"), "01:05:23.45")
        self.assertEqual(format_timestamp(3923.45, "HH:MM:SS,mmm"), "01:05:23,450")
        self.assertEqual(format_timestamp(3923.5, "HH:MM:SS:ff", fps=30), "01:05:23:15")
        self.assertEqual(format_timestamp(3923.5, "HH:MM:SS:ff", fps=24), "01:05:23:12")
        self.assertEqual(format_timestamp(3923.0, "H:MM:SS"), "1:05:23")
        self.assertEqual(format_timestamp(3923.0, "H時M分S秒"), "1時5分23秒")
        self.assertEqual(format_timestamp(65.2, "MM:SS.cc"), "01:05.20")
        self.assertEqual(resolve_template("HH:MM:NN（時:分:秒）"), "HH:MM:NN")

    def test_time_range_styles(self) -> None:
        self.assertEqual(format_time_range(5.0, 12.0, "HH:MM:SS", "[開始 - 結束]"), "[00:00:05 - 00:00:12]")
        self.assertEqual(format_time_range(5.0, 12.0, "HH:MM:SS", "開始 --> 結束"), "00:00:05 --> 00:00:12")
        self.assertEqual(format_time_range(5.0, 12.0, "HH:MM:SS", "[開始]"), "[00:00:05]")
        self.assertEqual(format_time_range(5.0, 12.0, "HH:MM:SS", "僅開始時間"), "00:00:05")

    def test_parse_timestamped_text_with_speakers(self) -> None:
        sample = """
        [00:00:05] [講者 1] 大家好，歡迎收看今天的影片。
        [00:00:12] 講者 2：我們來測試時間軸與講話人解析。
        00:00:20 - 00:00:25 這是一段無講者區間文字。
        """
        segs = parse_timestamped_text(sample)
        self.assertEqual(len(segs), 3)
        self.assertEqual(segs[0].speaker, "講者 1")
        self.assertEqual(segs[0].text, "大家好，歡迎收看今天的影片。")
        self.assertEqual(segs[1].speaker, "講者 2")
        self.assertEqual(segs[2].speaker, "")
        self.assertEqual(segs[2].start, 20.0)
        self.assertEqual(segs[2].end, 25.0)

    def test_speaker_prefix_and_format(self) -> None:
        spk, rest = extract_speaker_prefix("Speaker 1: Hello world")
        self.assertEqual(spk, "Speaker 1")
        self.assertEqual(rest, "Hello world")
        self.assertEqual(format_speaker_text("你好", "講者 1", "{speaker}：{text}"), "講者 1：你好")


class TestDiarization(unittest.TestCase):
    def test_parse_speaker_count_option(self) -> None:
        self.assertEqual(parse_speaker_count_option("自動偵測"), 0)
        self.assertEqual(parse_speaker_count_option("2 人"), 2)
        self.assertEqual(parse_speaker_count_option("5 人"), 5)

    def test_acoustic_feature_separates_pitches(self) -> None:
        sr = 16000
        t = np.linspace(0, 1.0, sr, endpoint=False)
        # 模擬低音講者（150Hz + 諧波）與高音講者（420Hz + 諧波）
        low = (0.6 * np.sin(2 * np.pi * 150 * t) + 0.3 * np.sin(2 * np.pi * 300 * t)) * 20000
        high = (0.6 * np.sin(2 * np.pi * 420 * t) + 0.3 * np.sin(2 * np.pi * 840 * t)) * 20000
        f1 = _extract_segment_feature(low.astype(np.int16), sr=sr)
        f2 = _extract_segment_feature((low * 0.8).astype(np.int16), sr=sr)
        f3 = _extract_segment_feature(high.astype(np.int16), sr=sr)
        f4 = _extract_segment_feature((high * 0.7).astype(np.int16), sr=sr)
        self.assertIsNotNone(f1)
        self.assertIsNotNone(f3)
        X = np.stack([f1, f2, f3, f4], axis=0)
        X = X - np.mean(X, axis=0, keepdims=True)
        X = X / np.linalg.norm(X, axis=1, keepdims=True)
        labels = _kmeans_cosine(X, 2)
        self.assertEqual(labels[0], labels[1])
        self.assertEqual(labels[2], labels[3])
        self.assertNotEqual(labels[0], labels[2])


class TestSubtitleExporter(unittest.TestCase):
    def setUp(self) -> None:
        self.segments = [
            TranscriptSegment(start=0.0, end=2.5, text="第一句測試", speaker="講者 1"),
            TranscriptSegment(start=2.5, end=6.0, text="第二句測試", speaker="講者 2"),
        ]
        self.result = TranscriptionResult(
            segments=self.segments,
            engine="Whisper",
            language="繁體中文（台灣）",
            source_title="demo_video",
            duration_seconds=6.0,
        )

    def test_render_formats_with_speakers(self) -> None:
        srt = render_srt(self.segments, speaker_label_format="[{speaker}] {text}")
        self.assertIn("[講者 1] 第一句測試", srt)
        vtt = render_vtt(self.segments, speaker_label_format="{speaker}：{text}")
        self.assertIn("講者 2：第二句測試", vtt)
        txt = render_txt(
            self.segments,
            include_timestamps=True,
            timestamp_template="HH:MM:NN",
            range_style="開始 --> 結束",
            speaker_label_format="{speaker}：{text}",
        )
        self.assertIn("00:00:00 --> 00:00:02 講者 1：第一句測試", txt)
        lrc = render_lrc(self.segments, speaker_label_format="[{speaker}] {text}")
        self.assertIn("[00:02.50][講者 2] 第二句測試", lrc)

    def test_export_multiple_files_and_str_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = export_subtitles(
                self.result,
                output_dir=tmp,
                base_name="my:test?video",
                formats=["str", "txt", "vtt", "lrc", "ass", "json", "md"],
                timestamp_template="HH:MM:NN",
                range_style="[開始 - 結束]",
                fps=30.0,
                speaker_label_format="[{speaker}] {text}",
            )
            exts = {Path(p).suffix for p in paths}
            self.assertEqual(exts, {".srt", ".txt", ".vtt", ".lrc", ".ass", ".json", ".md"})
            json_data = json.loads((Path(tmp) / "my_test_video.json").read_text(encoding="utf-8"))
            self.assertEqual(json_data["segments"][0]["speaker"], "講者 1")


class TestDownloaderAndChromeHelpers(unittest.TestCase):
    def test_youtube_url_detection(self) -> None:
        self.assertTrue(is_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(is_youtube_url("https://youtu.be/dQw4w9WgXcQ"))
        self.assertFalse(is_youtube_url("https://example.com/video.mp4"))

    def test_cookie_header_conversion(self) -> None:
        raw = "Cookie: SAPISID=abc123; SID=xyz789"
        netscape = convert_raw_cookie_to_netscape(raw)
        self.assertIn("# Netscape HTTP Cookie File", netscape)
        self.assertIn("SAPISID\tabc123", netscape)
        self.assertIn("SID\txyz789", netscape)

    def test_cookie_json_conversion(self) -> None:
        raw = json.dumps([
            {"domain": ".youtube.com", "name": "LOGIN_INFO", "value": "val123", "secure": True}
        ])
        netscape = convert_raw_cookie_to_netscape(raw)
        self.assertIn("LOGIN_INFO\tval123", netscape)

    def test_chrome_gemini_parse(self) -> None:
        segs = parse_chrome_gemini_transcript("[00:01:10] [講者 1] 歡迎來到 Chrome Go Live\n[00:01:15] 這是第二句")
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0].start, 70.0)
        self.assertEqual(segs[0].speaker, "講者 1")


if __name__ == "__main__":
    unittest.main()
