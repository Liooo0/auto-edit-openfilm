#!/usr/bin/env python3
"""Deterministic assembler for the auto-edit VLOG mode.

Plan JSON -> per-segment mp4 -> concat -> music mix -> out/.

Segment types:
  card : {"type":"card","main":"Episode 01","sub":"2026 Demo","kicker":"INTRO","bg":"still.jpg","dur":2.6}
  clip : {"type":"clip","src":"clip_001.mp4","in":12.0,"out":40.0,"punch":1.15,
          "subs":[{"t":0.4,"d":3.2,"text":"..."}], "asr":true}

Usage: python3 render_vlog.py plan.json [--only N] [--skip-concat] [--skip-music]
"""
import argparse, json, os, subprocess, sys, hashlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import overlay  # noqa: E402

W, H, FPS = 1920, 1080, 30


def run(cmd, quiet=True):
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        sys.stderr.write(" ".join(cmd)[:2000] + "\n")
        sys.stderr.write(p.stderr.decode("utf-8", "ignore")[-3000:] + "\n")
        raise SystemExit("ffmpeg failed: " + " ".join(cmd)[:200])


def load_asr(path):
    if not os.path.exists(path):
        return []
    return json.load(open(path, encoding="utf-8"))["segments"]


def split_cue(text, dur, max_len=20):
    """Split a long ASR segment into <=max_len char cues, time-proportional."""
    text = text.strip()
    if len(text) <= max_len:
        return [(0.0, dur, text)]
    # split on punctuation first
    import re
    parts = [p for p in re.split(r"(?<=[，。！？、；：,.!?;:])", text) if p.strip()]
    if len(parts) <= 1:
        n = (len(text) + max_len - 1) // max_len
        size = (len(text) + n - 1) // n
        parts = [text[i:i + size] for i in range(0, len(text), size)]
    out, t = [], 0.0
    total = sum(len(p) for p in parts) or 1
    for p in parts:
        d = dur * len(p) / total
        out.append((t, d, p.strip()))
        t += d
    # merge tiny trailing pieces
    merged = []
    for s, d, p in out:
        if merged and d < 0.5:
            ps, pd, pp = merged[-1]
            merged[-1] = (ps, pd + d, pp + p)
        else:
            merged.append((s, d, p))
    return merged


def build_subs(clip, seg_plan, asr_segments, workdir, tag):
    """Return list of (png_path, t0, t1) for a clip."""
    subs = []
    if seg_plan.get("asr") and asr_segments:
        t_in, t_out = clip["in"], clip["out"]
        for s in asr_segments:
            if s["end"] <= t_in or s["start"] >= t_out:
                continue
            a = max(s["start"], t_in) - t_in
            b = min(s["end"], t_out) - t_in
            if b - a < 0.4:
                continue
            for (cs, cd, text) in split_cue(s["text"], b - a):
                subs.append({"t": round(a + cs, 2), "d": round(cd, 2), "text": text})
    for s in seg_plan.get("subs", []):
        subs.append(s)
    out = []
    for i, s in enumerate(subs):
        p = os.path.join(workdir, f"sub_{tag}_{i:03d}.png")
        overlay.subtitle_png(s["text"], p)
        out.append((p, float(s["t"]), float(s["t"]) + float(s["d"])))
    return out


def build_huazi(clip, workdir, tag, accent):
    """Return list of (png_path, t0, t1) for variety-show emphasis text."""
    out = []
    for i, h in enumerate(clip.get("huazi", [])):
        p = os.path.join(workdir, f"huazi_{tag}_{i:02d}.png")
        overlay.huazi_png(h["text"], p, accent=accent, tilt=h.get("tilt", -4),
                          cx=h.get("cx", 480), cy=h.get("cy", 200),
                          size=h.get("size", 92), color=h.get("color", "white"))
        out.append((p, float(h["t"]), float(h["t"]) + float(h["d"])))
    return out


def render_clip(clip, subs, src_root, out_path, grade=True):
    src = os.path.join(src_root, clip["src"]) if not os.path.isabs(clip["src"]) else clip["src"]
    dur = float(clip["out"]) - float(clip["in"])
    vf = []
    if clip.get("punch") and float(clip["punch"]) > 1.001:
        p = float(clip["punch"])
        vf.append(f"crop=iw/{p}:ih/{p}:(iw-iw/{p})/2:(ih-ih/{p})/2")
    vf.append(f"scale={W}:{H}:force_original_aspect_ratio=decrease")
    vf.append(f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black")
    if grade:
        vf.append("eq=contrast=1.05:saturation=1.04:brightness=0.005")
        vf.append("colorbalance=rs=0.012:bs=-0.012")
    vf.append(f"fps={FPS},setsar=1,format=yuv420p")

    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y",
           "-ss", f"{clip['in']:.3f}", "-t", f"{dur:.3f}", "-i", src]
    for p, _, _ in subs:
        cmd += ["-i", p]
    fc = [f"[0:v]" + ",".join(vf) + "[v0]"]
    cur = "v0"
    for i, (_, t0, t1) in enumerate(subs, start=1):
        fc.append(f"[{cur}][{i}:v]overlay=0:0:enable='between(t,{t0:.2f},{t1:.2f})'[v{i}]")
        cur = f"v{i}"
    fc.append(f"[0:a]aresample=48000,aformat=channel_layouts=stereo,"
              f"afade=t=in:st=0:d=0.04,afade=t=out:st={max(dur-0.06,0):.2f}:d=0.06[aout]")
    cmd += ["-filter_complex", ";".join(fc), "-map", f"[{cur}]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-profile:v", "high", "-level", "4.1", "-g", "60", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", out_path]
    run(cmd)


def render_card(clip, out_path):
    dur = float(clip.get("dur", 2.4))
    png = clip["_png"]
    fade = 0.35
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loop", "1", "-t", f"{dur:.3f}", "-i", png,
           "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    fc = (f"[0:v]scale={W}:{H},fps={FPS},format=yuv420p,"
          f"fade=t=in:st=0:d={fade},fade=t=out:st={dur-fade:.2f}:d={fade}[v]")
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-profile:v", "high", "-level", "4.1", "-g", "60", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", out_path]
    run(cmd)


def concat(parts, out_path, workdir):
    lst = os.path.join(workdir, "concat.txt")
    with open(lst, "w") as f:
        for p in parts:
            f.write("file '%s'\n" % p.replace("'", "'\\''"))
    run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-f", "concat", "-safe", "0",
         "-i", lst, "-c", "copy", "-movflags", "+faststart", out_path])
    return out_path


def mix_music(base, music, out, gain=0.14, duck=True, sfx=None):
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv=p=0", base], capture_output=True, text=True)
    dur = float(probe.stdout.strip())
    sfx = sfx or []
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-i", base]
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
    for cue in sfx:
        cmd += ["-i", cue["_file"]]
    fc = []
    if music:
        if duck:
            fc.append(f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={gain},"
                      f"atrim=0:{dur:.3f},asetpts=N/SR/TB[m];"
                      f"[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[d1][d2];"
                      f"[m][d2]sidechaincompress=threshold=0.035:ratio=6:attack=25:release=450:makeup=1[duck]")
            labels = ["d1", "duck"]
        else:
            fc.append(f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={gain},"
                      f"atrim=0:{dur:.3f}[m];"
                      f"[0:a]aresample=48000,aformat=channel_layouts=stereo[d1]")
            labels = ["d1", "m"]
    else:
        fc.append("[0:a]aresample=48000,aformat=channel_layouts=stereo[d1]")
        labels = ["d1"]
    for j, cue in enumerate(sfx):
        ii = (2 if music else 1) + j
        ms = int(float(cue["t"]) * 1000)
        g = float(cue.get("gain", 0.5))
        fc.append(f"[{ii}:a]aresample=48000,aformat=channel_layouts=stereo,"
                  f"volume={g},adelay={ms}|{ms}[s{j}]")
        labels.append(f"s{j}")
    n = len(labels)
    fc.append("[" + "][".join(labels) + f"]amix=inputs={n}:duration=first:"
              f"dropout_transition=0:normalize=0[mix];"
              f"[mix]loudnorm=I=-16:TP=-1.5:LRA=11:print_format=summary[a]")
    cmd += ["-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", out]
    run(cmd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--only", type=int, default=None)
    ap.add_argument("--skip-concat", action="store_true")
    ap.add_argument("--skip-music", action="store_true")
    a = ap.parse_args()

    plan = json.load(open(a.plan, encoding="utf-8"))
    ep = plan["episode"]
    src_root = plan["src_root"]
    work = plan["work_dir"]
    out_dir = plan["out_dir"]
    seg_dir = os.path.join(work, "segments")
    ov_dir = os.path.join(work, "overlays")
    os.makedirs(seg_dir, exist_ok=True)
    os.makedirs(ov_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    asr_cache = {}
    parts = []
    total = 0.0
    for idx, clip in enumerate(plan["segments"]):
        tag = f"{idx:02d}"
        out_path = os.path.join(seg_dir, f"seg_{tag}.mp4")
        if clip["type"] == "card":
            png = os.path.join(ov_dir, f"card_{tag}.png")
            overlay.card_png(clip["main"], png, sub=clip.get("sub"),
                             kicker=clip.get("kicker"), bg=clip.get("bg"),
                             accent=tuple(plan.get("accent", [255, 196, 64])))
            clip["_png"] = png
            if a.only is None or a.only == idx:
                render_card(clip, out_path)
            total += float(clip.get("dur", 2.4))
        else:
            key = clip["src"]
            if key not in asr_cache:
                ap_path = os.path.join(plan["asr_dir"], os.path.splitext(os.path.basename(key))[0] + ".json")
                asr_cache[key] = load_asr(ap_path)
            subs = build_subs(clip, clip, asr_cache[key], ov_dir, tag) if clip.get("asr") else build_subs(clip, clip, [], ov_dir, tag)
            subs += build_huazi(clip, ov_dir, tag, tuple(plan.get("accent", [255, 196, 64])))
            if a.only is None or a.only == idx:
                render_clip(clip, subs, src_root, out_path, grade=plan.get("grade", True))
            total += float(clip["out"]) - float(clip["in"])
        parts.append(out_path)
        print(f"[seg] {tag} {clip['type']} -> {os.path.basename(out_path)}", flush=True)

    print(f"[plan] segments={len(parts)} planned_duration={total:.1f}s", flush=True)
    if a.skip_concat or a.only is not None:
        return

    base = os.path.join(work, "base.mp4")
    concat(parts, base, work)
    print("[concat] ->", base, flush=True)

    final = os.path.join(out_dir, "final.mp4")
    music = plan.get("music")
    music_file = music["file"] if music and os.path.exists(music["file"]) else None
    sfx = []
    sfx_manifest = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "assets", "sfx", "manifest.json")
    if plan.get("sfx") and os.path.exists(sfx_manifest):
        manifest = json.load(open(sfx_manifest, encoding="utf-8"))
        for cue in plan["sfx"]:
            entry = manifest.get(cue["id"])
            if entry:
                sfx.append({**cue, "_file": entry["file"]})
    if (music_file or sfx) and not a.skip_music:
        mix_music(base, music_file, final, gain=(music or {}).get("gain", 0.14),
                  duck=(music or {}).get("duck", True), sfx=sfx)
        print(f"[mix] music={bool(music_file)} sfx={len(sfx)} ->", final, flush=True)
    else:
        import shutil
        shutil.copy(base, final)
        print("[mix] skipped ->", final, flush=True)


if __name__ == "__main__":
    main()
