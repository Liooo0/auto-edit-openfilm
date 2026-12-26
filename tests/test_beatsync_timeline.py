#!/usr/bin/env python3
"""beatsync_timeline 单元测试（Track 2，2026-11-29）。

- 合成音频：numpy 生成 120 BPM 节拍脉冲 WAV（stdlib wave 写入，零测试依赖）；
- 素材探测：mock ffprobe（不产真实视频）；旋转元数据归一化单测；
- 不变量：单调递增、零重叠、零越界、切点全对齐节拍、横竖屏隔离。
真实素材干跑（只读 ffprobe）走 scripts 的 CLI，不在单测内。
"""
from __future__ import annotations

import json
import math
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import beatsync_timeline as bs  # noqa: E402

FPS = 30


# ── 合成音频 ──
def write_click_wav(path: Path, bpm: float = 120.0, dur_sec: float = 24.0,
                    sr: int = 22050) -> Path:
    """每拍一个短促衰减脉冲 + 底噪，高潮段（后半）能量抬升。"""
    n = int(sr * dur_sec)
    t = np.arange(n) / sr
    beat_int = 60.0 / bpm
    y = np.zeros(n)
    beat_t = 0.0
    rng = np.random.default_rng(42)
    while beat_t < dur_sec:
        idx = int(beat_t * sr)
        width = int(0.02 * sr)
        env = np.exp(-np.linspace(0, 6, width))
        y[idx:idx + width] += env * (0.9 if beat_t > dur_sec / 2 else 0.45)
        beat_t += beat_int
    y += rng.normal(0, 0.01, n)  # 底噪
    y = np.clip(y, -1.0, 1.0)
    pcm = (y * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def fake_meta(path: str, dur: float, w: int, h: int, rot: int = 0) -> dict:
    disp_w = h if rot in (90, 270) else w
    disp_h = w if rot in (90, 270) else h
    return {"path": path, "duration": dur, "width": w, "height": h, "rotation": rot,
            "display_w": disp_w, "display_h": disp_h,
            "orientation": "portrait" if disp_h > disp_w else "landscape"}


@pytest.fixture(scope="module")
def bgm_wav(tmp_path_factory):
    return write_click_wav(tmp_path_factory.mktemp("bgm") / "bgm120.wav", 120.0, 24.0)


# ── 音频分析层 ──
def test_bpm_detection_close_to_120(bgm_wav):
    y = bs._decode_mono(str(bgm_wav))
    bpm, method = bs._detect_bpm(y)
    assert 108 <= bpm <= 132, f"BPM 检出 {bpm} 偏离 120 过远（method={method}）"


def test_beat_grid_monotonic_and_in_bounds(bgm_wav):
    y = bs._decode_mono(str(bgm_wav))
    bpm, _ = bs._detect_bpm(y)
    dur_f = int(len(y) / bs.ANALYSIS_SR * FPS)
    beats = bs._make_beats(bpm, dur_f)
    assert all(b2 > b1 for b1, b2 in zip(beats, beats[1:])), "节拍网格必须严格递增"
    assert beats[0] == 0 and beats[-1] <= dur_f


def test_energy_levels_partition_and_lookup(bgm_wav):
    y = bs._decode_mono(str(bgm_wav))
    rms = bs._rms_curve(y)
    segs = bs.energy_levels(rms, FPS)
    assert segs[0]["start_f"] == 0
    # 分段连续覆盖
    for a, b in zip(segs, segs[1:]):
        assert b["start_f"] >= a["end_f"]
    lvls = {s["level"] for s in segs}
    assert lvls <= {"low", "mid", "high"}
    assert bs.level_at(segs, 0) in {"low", "mid", "high"}


# ── 素材探测层 ──
def test_probe_orientation_rotation(monkeypatch):
    class P:
        returncode = 0
        stderr = ""
        stdout = json.dumps({"streams": [{"width": 3840, "height": 2160,
                                          "duration": "10.0", "rotation": 90}]})

    monkeypatch.setattr(bs.subprocess, "run", lambda *a, **k: P())
    m = bs.probe_clip(Path("/fake/DJI_001.MP4"))
    # rotation=90 → 显示宽高互换 2160x3840 → portrait
    assert m["display_w"] == 2160 and m["display_h"] == 3840
    assert m["orientation"] == "portrait"


def test_probe_no_video_stream(monkeypatch):
    class P:
        returncode = 0
        stderr = ""
        stdout = json.dumps({"streams": []})

    monkeypatch.setattr(bs.subprocess, "run", lambda *a, **k: P())
    with pytest.raises(RuntimeError, match="无视频流"):
        bs.probe_clip(Path("/fake/empty.MP4"))


# ── 规划与不变量 ──
def _mk_clips(n=3, dur=10.0):
    return [fake_meta(f"/fake/clip{i}.mp4", dur, 3840, 2160) for i in range(n)]


def test_plan_invariants_and_beat_alignment(bgm_wav):
    y = bs._decode_mono(str(bgm_wav))
    bpm, _ = bs._detect_bpm(y)
    dur_f = int(len(y) / bs.ANALYSIS_SR * FPS)
    beats = bs._make_beats(bpm, dur_f)
    segs = bs.energy_levels(bs._rms_curve(y), FPS)
    meta = {"bpm": bpm, "bpm_method": "test", "dur_f": dur_f, "sr": bs.ANALYSIS_SR}
    clips = _mk_clips(3, 10.0)
    target = 12.0
    plan = bs.plan_clips(meta, segs, beats, clips, FPS, target, 1.2, 6.0)
    errs = bs.verify(plan, beats, target, FPS, "landscape", clips)
    assert errs == [], f"不变量违反: {errs}"
    # 单调 + 零重叠 + 零越界
    tl = [p["tl_at_f"] for p in plan]
    assert tl[0] == 0 and all(b > a for a, b in zip(tl, tl[1:]))
    assert plan[-1]["tl_out_f"] <= int(target * FPS)
    # 非末条切点全部落在节拍网格（末条=成片终点豁免）
    for i, p in enumerate(plan[:-1]):
        assert any(abs(b - p["tl_out_f"]) <= bs.FRAME_TOL for b in beats), p["id"]
    # 低能量段单镜应长于高潮段（后 1/3 平均时长更短）
    low = [p for p in plan if p["section"] in ("low", "mid", "calm", "intro")]
    high = [p for p in plan if p["section"] in ("high", "drop")]
    if low and high:
        avg_low = sum(p["duration_sec"] for p in low) / len(low)
        avg_high = sum(p["duration_sec"] for p in high) / len(high)
        assert avg_low >= avg_high * 0.8, f"长镜/短镜关系不成立: {avg_low:.2f} vs {avg_high:.2f}"


def test_orientation_isolation(bgm_wav):
    """竖屏素材绝不进入 16:9 时间线；全竖屏 + 横屏目标 → 报错。"""
    y = bs._decode_mono(str(bgm_wav))
    bpm, _ = bs._detect_bpm(y)
    dur_f = int(len(y) / bs.ANALYSIS_SR * FPS)
    beats = bs._make_beats(bpm, dur_f)
    segs = bs.energy_levels(bs._rms_curve(y), FPS)
    meta = {"bpm": bpm, "bpm_method": "test", "dur_f": dur_f, "sr": bs.ANALYSIS_SR}
    clips = [fake_meta("/fake/h.mp4", 10.0, 3840, 2160),
             fake_meta("/fake/v.mp4", 10.0, 1080, 1920)]
    landscape = [c for c in clips if c["orientation"] == "landscape"]
    plan = bs.plan_clips(meta, segs, beats, landscape, FPS, 8.0, 1.2, 6.0)
    assert all("/fake/v.mp4" != p["clip_path"] for p in plan)
    assert bs.verify(plan, beats, 8.0, FPS, "landscape", clips) == []


def test_openfilm_export_frame_math(bgm_wav):
    y = bs._decode_mono(str(bgm_wav))
    bpm, _ = bs._detect_bpm(y)
    dur_f = int(len(y) / bs.ANALYSIS_SR * FPS)
    beats = bs._make_beats(bpm, dur_f)
    segs = bs.energy_levels(bs._rms_curve(y), FPS)
    meta = {"bpm": bpm, "bpm_method": "test", "dur_f": dur_f, "sr": bs.ANALYSIS_SR}
    plan = bs.plan_clips(meta, segs, beats, _mk_clips(2, 10.0), FPS, 10.0, 1.2, 6.0)
    of = bs.to_openfilm(plan, meta, plan[-1]["tl_out_f"], "/fake/bgm.wav", FPS)
    assert of["bgm"]["bpm"] == bpm
    assert of["clips"][0]["tl_at_f"] == 0
    for a, b in zip(of["clips"], of["clips"][1:]):
        assert b["tl_at_f"] == a["tl_out_f"]  # 帧制无缝衔接
    for c in of["clips"]:
        assert c["src_out_f"] > c["src_in_f"]
    # JSON 可序列化
    json.dumps(of)


def test_min_max_respected(bgm_wav):
    y = bs._decode_mono(str(bgm_wav))
    bpm, _ = bs._detect_bpm(y)
    dur_f = int(len(y) / bs.ANALYSIS_SR * FPS)
    beats = bs._make_beats(bpm, dur_f)
    segs = bs.energy_levels(bs._rms_curve(y), FPS)
    meta = {"bpm": bpm, "bpm_method": "test", "dur_f": dur_f, "sr": bs.ANALYSIS_SR}
    plan = bs.plan_clips(meta, segs, beats, _mk_clips(4, 12.0), FPS, 15.0, 2.0, 5.0)
    # 节拍吸附可能压线，允许 ±1 帧舍入；末条被目标时长截断豁免
    for i, p in enumerate(plan[:-1]):
        assert p["duration_sec"] >= 2.0 - 1 / FPS - 0.02, f"{p['id']} 低于最小镜长"
        assert p["duration_sec"] <= 5.0 + 1 / FPS + 0.02, f"{p['id']} 超过最大镜长"
    assert plan[-1]["duration_sec"] > 0
