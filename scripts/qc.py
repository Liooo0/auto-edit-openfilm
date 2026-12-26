#!/usr/bin/env python3
"""QC for rendered episode: duration, resolution, loudness, black frames, silent gaps."""
import json, subprocess, sys, re


def sh(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed with exit code {p.returncode}")
    return p.stdout + p.stderr


def qc(path, planned=None):
    info = {}
    out = sh(["ffprobe", "-v", "error", "-show_entries",
              "format=duration,size,bit_rate:stream=index,codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
              "-of", "json", path])
    data = json.loads(out)
    fmt = data["format"]
    vs = [s for s in data["streams"] if s["codec_type"] == "video"][0]
    aus = [s for s in data["streams"] if s["codec_type"] == "audio"]
    info["duration"] = round(float(fmt["duration"]), 2)
    info["size_mb"] = round(int(fmt["size"]) / 1048576, 1)
    info["video"] = f'{vs["codec_name"]} {vs["width"]}x{vs["height"]} {vs["r_frame_rate"]}'
    info["audio"] = (f'{aus[0]["codec_name"]} {aus[0]["sample_rate"]}Hz {aus[0]["channels"]}ch'
                     if aus else "NONE")
    if planned:
        info["planned_duration"] = planned
        info["duration_delta"] = round(info["duration"] - planned, 2)

    log = sh(["ffmpeg", "-hide_banner", "-nostdin", "-i", path,
              "-vf", "blackdetect=d=0.4:pic_th=0.98", "-an", "-f", "null", "-"])
    blacks = re.findall(r"black_start:([\d.]+) black_end:([\d.]+) black_duration:([\d.]+)", log)
    info["black_frames"] = [{"start": float(a), "dur": float(c)} for a, b, c in blacks]

    log2 = sh(["ffmpeg", "-hide_banner", "-nostdin", "-i", path,
               "-af", "silencedetect=noise=-40dB:d=2.5", "-vn", "-f", "null", "-"])
    sil = re.findall(r"silence_start: ([\d.]+)", log2)
    info["silence_over_2p5s"] = [round(float(s), 1) for s in sil]

    log3 = sh(["ffmpeg", "-hide_banner", "-nostdin", "-i", path,
               "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", log3, re.S)
    if m:
        try:
            ln = json.loads(m.group(0))
            info["loudness"] = {"I": ln.get("input_i"), "TP": ln.get("input_tp"),
                                "LRA": ln.get("input_lra"), "thresh": ln.get("input_thresh")}
        except Exception:
            pass
    return info


if __name__ == "__main__":
    planned = None
    if len(sys.argv) > 2:
        planned = float(sys.argv[2])
    print(json.dumps(qc(sys.argv[1], planned), ensure_ascii=False, indent=2))
