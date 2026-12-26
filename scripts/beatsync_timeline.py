#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""beatsync_timeline.py — BGM 节拍/能量踩点延时摄影剪辑引擎（Track 2，2026-11-29）。

分工：音频分析层使用同目录轻量 bgm_analysis.py（numpy + wave/ffmpeg），本模块负责
镜头匹配与踩点规划 + 双格式导出。零重依赖：numpy + ffmpeg/ffprobe。

产物（--out-dir）：
  timeline.json           标准时间线（秒制）：bgm_meta/beats/clips[
                           clip_path/in_sec/out_sec/timeline_start/timeline_end/
                           beat_aligned/energy_level] + verify 块
  openfilm_timeline.json  OpenFilm 兼容格式（帧制，可衔接 beatsync-openfilm 链路）：
                           bgm{src,bpm,in_f,out_f,fade_out_f} +
                           clips[{id,src,name,src_in_f,src_out_f,tl_at_f,tl_out_f,speed,section,beats}]

踩点规则（任务书 2.1）：
- 低能量段（intro/calm）配长镜；高潮段（build/drop）自动缩短单镜并严格对齐强拍切换；
- 支持 --target-sec / --min-sec / --max-sec；
- 横竖屏严格隔离（ffprobe width/height/rotation），禁止拉伸混排。

不变量（verify，违反即退出码 1）：
  1) timeline_start 严格递增且首条为 0；2) 零重叠零越界；3) 切点全部落在节拍网格上
  （容差 0.5 帧）；4) 成片总时长 ≤ 目标时长；5) 全部素材同向（与 --aspect 一致）。
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

# ── 独立内置音频分析层（不依赖外部目录） ──
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bgm_analysis import (  # noqa: E402
    ANALYSIS_SR,
    _decode_mono,
    _detect_bpm,
    _make_beats,
    _rms_curve,
)

FPS_DEFAULT = 30
FRAME_TOL = 0.5  # 节拍吸附容差（帧）


# ── ffprobe（只读探测素材） ──
def probe_clip(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,duration,rotation",
        "-show_entries", "format=duration", "-of", "json", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {path}\n{proc.stderr.strip()[:200]}")
    data = json.loads(proc.stdout)
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError(f"无视频流: {path}")
    st = streams[0]
    dur = float(st.get("duration") or data.get("format", {}).get("duration") or 0)
    w, h = int(st["width"]), int(st["height"])
    rot = int(float(st.get("rotation") or 0)) % 360
    # 播放方向：考虑 rotation 元数据（90/270 时宽高互换）
    disp_w, disp_h = (h, w) if rot in (90, 270) else (w, h)
    orientation = "portrait" if disp_h > disp_w else "landscape"
    return {
        "path": str(path), "duration": dur, "width": w, "height": h,
        "rotation": rot, "display_w": disp_w, "display_h": disp_h,
        "orientation": orientation,
    }


# ── 能量分段 ──
def energy_levels(rms: list[dict[str, Any]], fps: int = FPS_DEFAULT) -> list[dict[str, Any]]:
    """RMS dB 曲线 → 三段能量标签（low/mid/high），按分位数切分。"""
    dbs = np.array([r["db"] for r in rms], dtype=float)
    if dbs.size == 0:
        return [{"start_f": 0, "end_f": 0, "level": "mid"}]
    q33, q66 = np.quantile(dbs, [0.33, 0.66])
    levels = ["low" if d <= q33 else ("mid" if d <= q66 else "high") for d in dbs]
    segs: list[dict[str, Any]] = []
    for i, lv in enumerate(levels):
        if segs and segs[-1]["level"] == lv:
            segs[-1]["end_f"] = rms[i]["t_f"]
        else:
            segs.append({"start_f": rms[i]["t_f"], "end_f": rms[i]["t_f"], "level": lv})
    return segs


def level_at(segs: list[dict[str, Any]], frame: int) -> str:
    for s in segs:
        if s["start_f"] <= frame <= s["end_f"]:
            return s["level"]
    return segs[-1]["level"] if segs else "mid"


# ── 规划 ──
def plan_clips(
    meta: dict[str, Any],
    segs: list[dict[str, Any]],
    beats_f: list[int],
    clips: list[dict[str, Any]],
    fps: int,
    target_sec: float,
    min_sec: float,
    max_sec: float,
) -> list[dict[str, Any]]:
    """把素材切成分镜并对齐节拍。低能量长镜、高潮短镜，切点吸附节拍。"""
    total_target_f = int(round(target_sec * fps))
    beat_set = sorted(b for b in beats_f if 0 <= b <= total_target_f)
    if not beat_set:
        beat_set = [0]
    beat_sec = 60.0 / max(meta["bpm"], 1.0)

    # 每个能量档位的目标单镜时长（秒）：low→max 侧、mid→中间、high→min 侧
    span = max(max_sec - min_sec, 0.5)
    target_for = {
        "low": min_sec + span * 0.9,
        "mid": min_sec + span * 0.5,
        "high": min_sec + span * 0.15,
    }
    # 高潮段最短不低于 1 拍
    for lv in ("high",):
        target_for[lv] = max(target_for[lv], beat_sec * 0.5)

    plan: list[dict[str, Any]] = []
    tl_f = 0
    idx = 0
    used = {c["path"]: 0.0 for c in clips}
    while tl_f < total_target_f and idx < 5000:
        lv = level_at(segs, tl_f)
        want_sec = target_for[lv]
        # 目标切点吸附最近节拍（≥1 帧）
        want_f = int(round(want_sec * fps))
        goal = tl_f + max(1, want_f)
        cut_f = min(beat_set, key=lambda b: (abs(b - goal), b))
        if cut_f <= tl_f:
            cut_f = min([b for b in beat_set if b > tl_f] or [tl_f + want_f])
        dur_f = cut_f - tl_f
        is_last = tl_f + dur_f >= total_target_f
        dur_f = max(dur_f, int(round(min_sec * fps)))
        dur_f = min(dur_f, int(round(max_sec * fps)), total_target_f - tl_f)
        if dur_f < 1:
            break
        cut_f = tl_f + dur_f
        # 末条允许被目标时长截断（切点=成片终点，非镜间切换；与 ai-cut 契约规则4同精神）
        if is_last and cut_f < total_target_f:
            cut_f = min([b for b in beat_set if b >= cut_f] or [total_target_f])
            cut_f = min(cut_f, total_target_f)
            dur_f = cut_f - tl_f

        # 轮转取素材，消耗各自时间线偏移，单素材读穿后回卷（保留余量防越界）
        c = clips[idx % len(clips)]
        src_len_f = int(c["duration"] * fps)
        keep_margin = fps  # 每条素材留 1s 余量防 ffprobe 时长误差
        src_in = int(used[c["path"]] * fps)
        if src_in + dur_f > src_len_f - keep_margin:
            src_in = 0
            used[c["path"]] = 0.0
        if src_in + dur_f > src_len_f - keep_margin and src_len_f - keep_margin < dur_f:
            # 素材太短装不下这条：截短到素材上限
            dur_f = max(1, src_len_f - keep_margin - src_in)
            cut_f = tl_f + dur_f
        used[c["path"]] = (src_in + dur_f) / fps

        beat_aligned = any(abs(b - cut_f) <= FRAME_TOL for b in beat_set)
        plan.append({
            "id": "c%04d" % (len(plan) + 1),
            "clip_path": c["path"],
            "src_in_f": src_in, "src_out_f": src_in + dur_f,
            "tl_at_f": tl_f, "tl_out_f": cut_f,
            "section": lv,
            "beat_aligned": beat_aligned,
            "energy_level": lv,
            "src_in_sec": round(src_in / fps, 3),
            "src_out_sec": round((src_in + dur_f) / fps, 3),
            "timeline_start": round(tl_f / fps, 3),
            "timeline_end": round(cut_f / fps, 3),
            "duration_sec": round(dur_f / fps, 3),
        })
        tl_f = cut_f
        idx += 1
    return plan


# ── 校验 ──
def verify(plan: list[dict[str, Any]], beats_f: list[int], target_sec: float,
           fps: int, orientation: str, clips_meta: list[dict[str, Any]]) -> list[str]:
    errs: list[str] = []
    if not plan:
        return ["空时间线"]
    tl = [p["tl_at_f"] for p in plan]
    if tl[0] != 0:
        errs.append("首条 timeline_start ≠ 0")
    for a, b in zip(tl, tl[1:]):
        if b <= a:
            errs.append(f"时间戳非严格递增: {a} → {b}")
    for i, p in enumerate(plan):
        if p["tl_out_f"] <= p["tl_at_f"]:
            errs.append(f"{p['id']} 零/负时长")
        if p["src_in_f"] < 0 or p["src_out_f"] <= p["src_in_f"]:
            errs.append(f"{p['id']} 素材区间非法")
        is_last = i == len(plan) - 1
        # 末条切点=成片终点，允许不对齐节拍（ai-cut 契约规则4同精神）
        if not is_last and not p["beat_aligned"]:
            errs.append(f"{p['id']} 切点未对齐节拍（容差 {FRAME_TOL} 帧）")
        if p["timeline_end"] > target_sec + FRAME_TOL / fps:
            errs.append(f"{p['id']} 越界目标时长")
    total = plan[-1]["tl_out_f"]
    if total > int(round(target_sec * fps)):
        errs.append("总时长超目标")
    for p in plan:
        meta = next((m for m in clips_meta if m["path"] == p["clip_path"]), None)
        if meta and meta["orientation"] != orientation:
            errs.append(f"{p['id']} 混入异向素材（{meta['orientation']} ≠ {orientation}）")
        if meta and p["src_out_f"] > int(meta["duration"] * fps) + 1:
            errs.append(f"{p['id']} 素材出点越界")
    return errs


# ── 导出 ──
def to_openfilm(plan: list[dict[str, Any]], meta: dict[str, Any], out_f: int,
                bgm_src: str, fps: int) -> dict[str, Any]:
    fade_out_f = min(int(round(1.5 * fps)), out_f)
    clips = [{
        "id": p["id"], "src": p["clip_path"], "name": Path(p["clip_path"]).name,
        "src_in_f": p["src_in_f"], "src_out_f": p["src_out_f"],
        "tl_at_f": p["tl_at_f"], "tl_out_f": p["tl_out_f"], "speed": 1.0,
        "section": p["section"], "beats": [],
    } for p in plan]
    return {
        "version": 1,
        "project": {"fps": fps, "aspect": "16:9", "w": 1920, "h": 1080},
        "bgm": {"src": bgm_src, "bpm": meta["bpm"], "in_f": 0, "out_f": out_f,
                "fade_out_f": fade_out_f, "sections": []},
        "clips": clips,
        "packaging": {},
        "render": {"v_codec": "h264", "crf": 18, "preset": "medium",
                   "pix_fmt": "yuv420p", "audio_codec": "aac", "abitrate": "192k"},
    }


# ── 主流程 ──
def run(bgm: Path, clips_dir: Path, out_dir: Path, target_sec: float = 45.0,
        min_sec: float = 1.2, max_sec: float = 6.0, fps: int = FPS_DEFAULT,
        aspect: str = "16:9") -> dict[str, Any]:
    y = _decode_mono(str(bgm))
    bpm, method = _detect_bpm(y)
    dur_f = int(round(len(y) / ANALYSIS_SR * fps))
    beats_f = _make_beats(bpm, dur_f)
    rms = _rms_curve(y)
    segs = energy_levels(rms, fps)
    meta = {"bpm": bpm, "bpm_method": method, "dur_f": dur_f, "sr": ANALYSIS_SR}

    exts = {".mp4", ".mov", ".m4v", ".webm"}
    # is_file() 会跟随符号链接（openfilm-ep1/assets 的 DJI 素材即软链，只读探测）
    paths = sorted(p for p in clips_dir.iterdir()
                   if p.suffix.lower() in exts and p.is_file())
    if not paths:
        raise RuntimeError(f"素材目录无视频文件: {clips_dir}")
    clips_meta = [probe_clip(p) for p in paths]
    orientation = "portrait" if aspect == "9:16" else "landscape"
    clips = [c for c in clips_meta if c["orientation"] == orientation]
    dropped = [c["path"] for c in clips_meta if c["orientation"] != orientation]
    if not clips:
        raise RuntimeError(f"没有 {orientation} 方向素材（共 {len(clips_meta)} 条全被过滤）")

    plan = plan_clips(meta, segs, beats_f, clips, fps, target_sec, min_sec, max_sec)
    errs = verify(plan, beats_f, target_sec, fps, orientation, clips_meta)
    out_f = min(dur_f, plan[-1]["tl_out_f"] if plan else dur_f)

    timeline = {
        "version": 1,
        "bgm_meta": {"src": str(bgm), "bpm": bpm, "bpm_method": method,
                     "duration_sec": round(dur_f / fps, 3), "fps": fps},
        "beats": [round(b / fps, 4) for b in beats_f if b <= out_f],
        "clips": plan,
        "verify": {"ok": not errs, "errors": errs,
                   "total_sec": round((plan[-1]["tl_out_f"] if plan else 0) / fps, 3),
                   "target_sec": target_sec},
        "assets": {"scanned": len(clips_meta), "used": len(clips),
                   "dropped_wrong_orientation": dropped},
    }
    openfilm = to_openfilm(plan, meta, out_f, str(bgm), fps)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "timeline.json").write_text(
        json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "openfilm_timeline.json").write_text(
        json.dumps(openfilm, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"timeline": timeline, "openfilm": openfilm, "errors": errs,
            "out_dir": str(out_dir)}


def main() -> int:
    ap = argparse.ArgumentParser(description="BGM 节拍踩点延时剪辑引擎")
    ap.add_argument("--bgm", required=True, type=Path)
    ap.add_argument("--clips-dir", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--target-sec", type=float, default=45.0)
    ap.add_argument("--min-sec", type=float, default=1.2)
    ap.add_argument("--max-sec", type=float, default=6.0)
    ap.add_argument("--fps", type=int, default=FPS_DEFAULT)
    ap.add_argument("--aspect", default="16:9", choices=["16:9", "9:16"])
    args = ap.parse_args()
    try:
        res = run(args.bgm, args.clips_dir, args.out_dir, args.target_sec,
                  args.min_sec, args.max_sec, args.fps, args.aspect)
    except (RuntimeError, FileNotFoundError) as exc:
        print(f"[beatsync] 失败: {exc}", file=sys.stderr)
        return 2
    tl = res["timeline"]
    print(f"[beatsync] BPM={tl['bgm_meta']['bpm']}({tl['bgm_meta']['bpm_method']}) "
          f"clips={len(tl['clips'])} total={tl['verify']['total_sec']}s "
          f"beat_aligned={sum(1 for c in tl['clips'] if c['beat_aligned'])}/{len(tl['clips'])} "
          f"verify_ok={tl['verify']['ok']}")
    if res["errors"]:
        for e in res["errors"]:
            print("  ✗", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
