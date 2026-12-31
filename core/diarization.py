"""輕量本地講話人識別（Speaker Diarization）模組。

特色：
- 零額外大型 AI 模型下載（不依賴 pyannote / PyTorch / HuggingFace Token）
- 使用 FFmpeg 萃取 16kHz 單聲道 PCM，並透過 NumPy 萃取每段語音的頻譜能量、音色與基頻特徵向量
- 支援指定講話人人數（2~8 人）或自動偵測（依輪廓係數 Silhouette Score 選擇最佳群數）
- 依說話首次出現順序重新編號為「講者 1」、「講者 2」、...
"""
from __future__ import annotations

from typing import List, Optional

import numpy as np

from core.audio_utils import extract_pcm_bytes
from core.models import TranscriptSegment

SAMPLE_RATE = 16000


def parse_speaker_count_option(option: str) -> int:
    """將 UI 下拉選單（如「自動偵測」、「2 人」）轉為整數（0 代表自動）。"""
    text = (option or "").strip()
    if "自動" in text or not text:
        return 0
    digits = "".join(ch for ch in text if ch.isdigit())
    try:
        val = int(digits)
        return max(1, min(val, 10))
    except ValueError:
        return 0


def _extract_segment_feature(samples: np.ndarray, sr: int = SAMPLE_RATE) -> Optional[np.ndarray]:
    """從單一語音片段萃取出 36 維 L2 正規化聲學特徵向量（對音量不敏感，偏重音色與音高）。"""
    if samples.size < int(sr * 0.15):
        return None

    x = samples.astype(np.float32) / 32768.0
    x = x - np.mean(x)
    peak = np.max(np.abs(x))
    if peak < 1e-4:
        return None
    x = x / peak

    # 分幀計算 STFT 功率頻譜（25ms 視窗、10ms 步進）
    win_len = 400
    hop_len = 160
    if x.size < win_len:
        x = np.pad(x, (0, win_len - x.size))

    n_frames = 1 + (x.size - win_len) // hop_len
    window = np.hanning(win_len).astype(np.float32)
    idx = np.arange(win_len)[None, :] + (np.arange(n_frames)[:, None] * hop_len)
    frames = x[idx] * window

    # 濾掉過靜音的幀，只保留有聲段以提升音色區辨力
    frame_energy = np.mean(frames * frames, axis=1)
    energy_thresh = max(np.percentile(frame_energy, 30), 1e-5)
    active = frames[frame_energy >= energy_thresh]
    if active.shape[0] < 3:
        active = frames

    n_fft = 512
    spec = np.abs(np.fft.rfft(active, n=n_fft, axis=1)) ** 2  # (F, 257)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)

    # 1. 對數頻帶能量（16 個對數頻帶，涵蓋 80Hz ~ 7200Hz）
    band_edges = np.geomspace(80.0, 7200.0, 17)
    band_feats = []
    for b in range(16):
        mask = (freqs >= band_edges[b]) & (freqs < band_edges[b + 1])
        if np.any(mask):
            band_energy = np.mean(spec[:, mask], axis=1)
        else:
            band_energy = np.zeros(spec.shape[0], dtype=np.float32)
        band_feats.append(np.log1p(band_energy * 100.0))
    band_mat = np.stack(band_feats, axis=1)  # (F, 16)
    band_mean = np.mean(band_mat, axis=0)
    band_std = np.std(band_mat, axis=0)

    # 2. 頻譜質心、頻寬、平坦度與過零率
    spec_sum = np.sum(spec, axis=1) + 1e-8
    centroid = np.sum(spec * freqs[None, :], axis=1) / spec_sum
    bandwidth = np.sqrt(np.sum(spec * ((freqs[None, :] - centroid[:, None]) ** 2), axis=1) / spec_sum)
    geo_mean = np.exp(np.mean(np.log(spec + 1e-8), axis=1))
    arith_mean = np.mean(spec, axis=1) + 1e-8
    flatness = geo_mean / arith_mean
    zcr = np.mean(np.abs(np.diff(np.signbit(active), axis=1)), axis=1)

    extra = np.array(
        [
            float(np.mean(centroid)) / 4000.0,
            float(np.std(centroid)) / 2000.0,
            float(np.mean(bandwidth)) / 3000.0,
            float(np.mean(flatness)),
        ],
        dtype=np.float32,
    )
    # 含 ZCR 與整體音色特徵（16 + 16 + 4 = 36 維；補上 ZCR 至第 4 項或加權）
    vec = np.concatenate([band_mean, band_std * 0.6, extra]).astype(np.float32)
    vec[-1] = float(np.mean(zcr)) * 5.0
    norm = np.linalg.norm(vec)
    if norm < 1e-8:
        return None
    return vec / norm


def _cosine_distance_matrix(X: np.ndarray) -> np.ndarray:
    sim = np.clip(X @ X.T, -1.0, 1.0)
    return 1.0 - sim


def _kmeans_cosine(X: np.ndarray, k: int, max_iter: int = 40) -> np.ndarray:
    n = X.shape[0]
    k = max(1, min(k, n))
    if k == 1:
        return np.zeros(n, dtype=np.int32)

    # 確定性 K-Means++ 初始化（確保每次結果穩定）
    centroids = np.empty((k, X.shape[1]), dtype=np.float32)
    centroids[0] = X[0]
    for c in range(1, k):
        sims = X @ centroids[:c].T
        dists = 1.0 - np.max(sims, axis=1)
        next_idx = int(np.argmax(dists))
        centroids[c] = X[next_idx]

    labels = np.zeros(n, dtype=np.int32)
    for _ in range(max_iter):
        sims = X @ centroids.T
        new_labels = np.argmax(sims, axis=1).astype(np.int32)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for c in range(k):
            members = X[labels == c]
            if members.shape[0] > 0:
                mean_vec = np.mean(members, axis=0)
                norm = np.linalg.norm(mean_vec)
                centroids[c] = mean_vec / norm if norm > 1e-8 else members[0]

    return labels


def _silhouette_score(dist_mat: np.ndarray, labels: np.ndarray) -> float:
    n = dist_mat.shape[0]
    unique = np.unique(labels)
    if unique.size < 2 or unique.size >= n:
        return -1.0
    scores = []
    for i in range(n):
        same = labels == labels[i]
        same_count = int(np.sum(same)) - 1
        if same_count <= 0:
            continue
        a = float(np.sum(dist_mat[i, same])) / same_count
        b = float("inf")
        for c in unique:
            if c == labels[i]:
                continue
            other = labels == c
            if np.any(other):
                b = min(b, float(np.mean(dist_mat[i, other])))
        denom = max(a, b)
        scores.append((b - a) / denom if denom > 1e-8 else 0.0)
    return float(np.mean(scores)) if scores else -1.0


def _relabel_by_appearance(labels: np.ndarray) -> List[int]:
    mapping: dict[int, int] = {}
    out: List[int] = []
    next_id = 1
    for lbl in labels.tolist():
        if lbl not in mapping:
            mapping[lbl] = next_id
            next_id += 1
        out.append(mapping[lbl])
    return out


def assign_speakers(
    media_path: str,
    segments: List[TranscriptSegment],
    num_speakers: int = 0,
    overwrite_existing: bool = False,
) -> List[TranscriptSegment]:
    """對每個字幕片段執行本地聲學講話人識別與編號。

    Args:
        media_path: 原始音檔或影片路徑。
        segments: 已轉錄的字幕片段清單。
        num_speakers: 講話人人數（0 代表自動偵測 1~4 人）。
        overwrite_existing: 若片段已有講者標籤是否覆寫。
    """
    if not segments:
        return segments

    if not overwrite_existing and any(seg.speaker for seg in segments):
        return segments

    if len(segments) == 1:
        segments[0].speaker = "講者 1"
        return segments

    pcm_bytes = extract_pcm_bytes(media_path)
    if not pcm_bytes:
        return segments

    audio = np.frombuffer(pcm_bytes, dtype=np.int16)
    valid_indices: List[int] = []
    features: List[np.ndarray] = []

    for idx, seg in enumerate(segments):
        s_i = max(0, int(seg.start * SAMPLE_RATE))
        e_i = min(audio.size, int(max(seg.end, seg.start + 0.2) * SAMPLE_RATE))
        if e_i <= s_i:
            continue
        feat = _extract_segment_feature(audio[s_i:e_i], sr=SAMPLE_RATE)
        if feat is not None:
            valid_indices.append(idx)
            features.append(feat)

    if len(features) < 2:
        for seg in segments:
            if not seg.speaker:
                seg.speaker = "講者 1"
        return segments

    X = np.stack(features, axis=0)
    # 中心化後再次 L2 正規化，大幅提升不同講者音色差異的區分度
    X_centered = X - np.mean(X, axis=0, keepdims=True)
    norms = np.linalg.norm(X_centered, axis=1, keepdims=True)
    valid_norm = np.where(norms > 1e-6, norms, 1.0)
    X_norm = (X_centered / valid_norm).astype(np.float32)

    if num_speakers >= 1:
        best_k = min(num_speakers, X_norm.shape[0])
        best_labels = _kmeans_cosine(X_norm, best_k)
    else:
        # 自動偵測：比較 k=2..min(5, n-1) 的輪廓係數；若整體差異極小則視為單一講者
        dist_mat = _cosine_distance_matrix(X_norm)
        max_k = min(5, X_norm.shape[0] - 1)
        if max_k < 2:
            best_labels = np.zeros(X_norm.shape[0], dtype=np.int32)
        else:
            best_score = -1.0
            best_labels = np.zeros(X_norm.shape[0], dtype=np.int32)
            for k in range(2, max_k + 1):
                cand = _kmeans_cosine(X_norm, k)
                score = _silhouette_score(dist_mat, cand)
                if score > best_score:
                    best_score = score
                    best_labels = cand
            # 若輪廓係數太低，代表聲學特徵高度一致（同一位講者）
            if best_score < 0.14:
                best_labels = np.zeros(X_norm.shape[0], dtype=np.int32)

    ordered = _relabel_by_appearance(best_labels)
    assigned_map = {seg_idx: f"講者 {spk_id}" for seg_idx, spk_id in zip(valid_indices, ordered)}

    last_speaker = "講者 1"
    for idx, seg in enumerate(segments):
        spk = assigned_map.get(idx, last_speaker)
        seg.speaker = spk
        last_speaker = spk

    return segments
