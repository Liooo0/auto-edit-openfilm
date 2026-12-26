import argparse, glob, json, os, subprocess, sys, time
import numpy as np

# make CT2 find CUDA runtime DLLs shipped by nvidia-* wheels
for _pkg in ("cublas", "cudnn", "cuda_nvrtc"):
    try:
        _mod = __import__("nvidia." + _pkg, fromlist=["x"])
        _bin = os.path.join(os.path.dirname(_mod.__file__), "bin")
        if os.path.isdir(_bin):
            os.add_dll_directory(_bin)
            os.environ["PATH"] = _bin + os.pathsep + os.environ.get("PATH", "")
            print("[dll]", _bin, flush=True)
    except Exception as _e:  # noqa: BLE001
        print("[dll] skip", _pkg, type(_e).__name__, flush=True)

ap = argparse.ArgumentParser()
ap.add_argument("--model", default="large-v3")
ap.add_argument("--in", dest="indir", default="./inbox/audio")
ap.add_argument("--out", dest="outdir", default="./work/asr")
ap.add_argument("--lang", default="zh")
a = ap.parse_args()

from faster_whisper import WhisperModel

FFMPEG = "ffmpeg"


def decode(path):
    cmd = [FFMPEG, "-nostdin", "-v", "error", "-i", path, "-vn",
           "-ac", "1", "-ar", "16000", "-f", "f32le", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg decode failed: " + p.stderr.decode("utf-8", "ignore")[:400])
    return np.frombuffer(p.stdout, dtype=np.float32)


def load():
    for dev, ct in (("cuda", "int8_float16"), ("cuda", "float16"), ("cpu", "int8")):
        try:
            m = WhisperModel(a.model, device=dev, compute_type=ct)
            print(f"[model] loaded {a.model} on {dev}/{ct}", flush=True)
            return m
        except Exception as e:
            print(f"[model] {dev}/{ct} failed: {type(e).__name__}: {e}", flush=True)
    raise SystemExit("no device")


m = load()
os.makedirs(a.outdir, exist_ok=True)
files = sorted(glob.glob(os.path.join(a.indir, "*.mp3")))
print("[files]", len(files), flush=True)

for f in files:
    base = os.path.splitext(os.path.basename(f))[0]
    out = os.path.join(a.outdir, base + ".json")
    if os.path.exists(out):
        print("[skip]", base, flush=True)
        continue
    t0 = time.time()
    audio = decode(f)
    dur = len(audio) / 16000.0
    print(f"[decode] {base} {dur:.1f}s", flush=True)
    segs, info = m.transcribe(
        audio, language=a.lang, beam_size=5, vad_filter=True,
        word_timestamps=True, condition_on_previous_text=False,
        initial_prompt="以下是普通话简体中文对话，请输出简体中文标点。",
    )
    rows = []
    for s in segs:
        rows.append({
            "start": round(s.start, 3), "end": round(s.end, 3),
            "text": s.text.strip(),
            "words": [{"w": w.word, "s": round(w.start, 3), "e": round(w.end, 3),
                       "p": round(getattr(w, "probability", 1.0), 3)} for w in (s.words or [])],
        })
        print(f"  {s.start:7.1f}-{s.end:7.1f} {s.text.strip()[:40]}", flush=True)
    data = {"file": os.path.basename(f), "language": info.language,
            "duration": round(dur, 3), "segments": rows}
    json.dump(data, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[done] {base} segs={len(rows)} in {time.time()-t0:.1f}s", flush=True)

print("ALL_DONE", flush=True)
