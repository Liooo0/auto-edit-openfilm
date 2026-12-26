#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lightweight standalone BGM audio analysis (numpy + stdlib wave / ffmpeg fallback).

Provides the exact analysis interface consumed by beatsync_timeline.py:
- ANALYSIS_SR (22050 Hz mono)
- _decode_mono(path) -> float32 ndarray in [-1, 1]
- _detect_bpm(y) -> (bpm: float, method: str)
- _make_beats(bpm, dur_f, fps=30) -> list[int]
- _rms_curve(y, fps=30, win_sec=0.5) -> list[{"t_f": int, "db": float}]
"""
from __future__ import annotations

import math
import subprocess
import wave
from typing import Any

import numpy as np

ANALYSIS_SR = 22050


def _decode_mono(path: str, sr: int = ANALYSIS_SR) -> np.ndarray:
    """Decode audio file to mono float32 at ANALYSIS_SR.

    Reads uncompressed PCM WAV directly with stdlib wave (zero external binary needed);
    falls back to ffmpeg for mp3/m4a/flac/etc.
    """
    if str(path).lower().endswith(".wav"):
        try:
            with wave.open(str(path), "rb") as w:
                nch = w.getnchannels()
                sw = w.getsampwidth()
                rate = w.getframerate()
                raw = w.readframes(w.getnframes())
            if sw == 2:
                y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if nch > 1:
                    y = y.reshape(-1, nch).mean(axis=1)
                if rate != sr and y.size > 0:
                    new_len = int(round(len(y) * sr / rate))
                    x_old = np.linspace(0.0, 1.0, len(y), endpoint=False)
                    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
                    y = np.interp(x_new, x_old, y).astype(np.float32)
                return y
        except wave.Error:
            pass

    cmd = [
        "ffmpeg", "-hide_banner", "-nostdin", "-v", "error",
        "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg audio decode failed: " + proc.stderr.decode("utf-8", "ignore")[:300])
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def _detect_bpm(y: np.ndarray, sr: int = ANALYSIS_SR, min_bpm: float = 65.0, max_bpm: float = 190.0) -> tuple[float, str]:
    """Detect tempo using onset-envelope autocorrelation."""
    if y.size < sr:
        return 120.0, "default-short"
    hop = 512
    n_frames = len(y) // hop
    frames = y[: n_frames * hop].reshape(n_frames, hop)
    energy = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    onset = np.maximum(0.0, np.diff(energy, prepend=energy[0]))
    onset = onset - float(np.mean(onset))
    if float(np.std(onset)) < 1e-8:
        return 120.0, "default-flat"

    env_sr = sr / hop
    ac = np.correlate(onset, onset, mode="full")[len(onset) - 1:]
    min_lag = max(1, int(round(env_sr * 60.0 / max_bpm)))
    max_lag = min(len(ac) - 1, int(round(env_sr * 60.0 / min_bpm)))
    if max_lag <= min_lag:
        return 120.0, "default-range"

    segment = ac[min_lag:max_lag + 1]
    best_lag = min_lag + int(np.argmax(segment))
    bpm = 60.0 * env_sr / best_lag
    # Prefer musical 80-160 BPM octave when harmonic ambiguity occurs
    while bpm < 80.0:
        bpm *= 2.0
    while bpm > 165.0:
        bpm /= 2.0
    return round(float(bpm), 2), "onset-autocorr"


def _make_beats(bpm: float, dur_f: int, fps: int = 30) -> list[int]:
    """Generate a strictly increasing beat frame grid within [0, dur_f]."""
    step = (60.0 / max(bpm, 1.0)) * fps
    beats: list[int] = [0]
    k = 1
    while True:
        f = int(round(k * step))
        if f > dur_f:
            break
        if f > beats[-1]:
            beats.append(f)
        k += 1
    return beats


def _rms_curve(y: np.ndarray, fps: int = 30, win_sec: float = 0.5, sr: int = ANALYSIS_SR) -> list[dict[str, Any]]:
    """Compute windowed RMS loudness curve in dBFS indexed by timeline frame."""
    win = max(1, int(round(win_sec * sr)))
    if y.size == 0:
        return [{"t_f": 0, "db": -60.0}]
    out: list[dict[str, Any]] = []
    for start in range(0, len(y), win):
        chunk = y[start:start + win]
        rms = float(np.sqrt(np.mean(chunk * chunk) + 1e-12))
        db = max(-60.0, 20.0 * math.log10(rms))
        t_f = int(round((start / sr) * fps))
        out.append({"t_f": t_f, "db": round(db, 2)})
    return out
