#!/usr/bin/env python3
"""Build chapters.txt + report.md from a rendered plan."""
import json, math, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qc import qc


def dur(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", p], capture_output=True, text=True).stdout.strip()
    return float(out)


def fmt(t):
    h = int(t // 3600); m = int((t % 3600) // 60); s = int(t % 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def planned_duration(segments):
    total = 0.0
    for seg in segments:
        if seg["type"] == "card":
            duration = float(seg.get("dur", 2.4))
        elif seg["type"] == "clip":
            start, end = float(seg["in"]), float(seg["out"])
            if not math.isfinite(start) or not math.isfinite(end) or start < 0:
                raise ValueError("Invalid clip bounds")
            duration = end - start
        else:
            raise ValueError("Unknown segment type")
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid segment duration")
        total += duration
    if not math.isfinite(total) or total <= 0:
        raise ValueError("Invalid planned duration")
    return total


def main(plan_path):
    with open(plan_path, encoding="utf-8") as handle:
        plan = json.load(handle)
    planned = planned_duration(plan["segments"])
    seg_dir = os.path.join(plan["work_dir"], "segments")
    final = os.path.join(plan["out_dir"], "final.mp4")
    t = 0.0
    chapters = []
    lines = []
    for i, seg in enumerate(plan["segments"]):
        p = os.path.join(seg_dir, f"seg_{i:02d}.mp4")
        if not os.path.exists(p):
            raise FileNotFoundError("Missing rendered segment: " + p)
        d = dur(p)
        if not math.isfinite(d) or d <= 0:
            raise ValueError("Invalid rendered segment duration")
        if seg["type"] == "card":
            label = "片头" if seg.get("kicker") in ("INTRO", "OPENING") else ("片尾" if seg.get("kicker") == "END" else seg["main"])
            if label not in ("片头", "片尾"):
                chapters.append((t, label))
        t += d
    total = dur(final) if os.path.exists(final) else t

    out = []
    out.append("B站章节（复制到简介，或用 B 站「章节」功能粘贴）：\n")
    for ts, label in chapters:
        out.append(f"{fmt(ts)} {label}")
    out.append(f"\n成片时长：{fmt(total)}    片段数：{len(plan['segments'])}")
    ch_path = os.path.join(plan["out_dir"], "chapters.txt")
    with open(ch_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out) + "\n")
    with open(ch_path, encoding="utf-8") as handle:
        print(handle.read())

    if os.path.exists(final):
        info = qc(final, planned)
        print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
