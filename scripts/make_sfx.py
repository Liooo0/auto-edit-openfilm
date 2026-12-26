#!/usr/bin/env python3
"""Procedural CC0 SFX generator for the auto-edit pipeline.

Synthesizes whoosh / ding / pop / click / boing / sparkle / buzzer into assets/sfx/ + manifest.json.
Self-generated => license-clean (released CC0, see assets/credits.md).

Usage: python3 make_sfx.py [--out DIR]
"""
import argparse, json, os
import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

SR = 48000


def env_exp(n, decay):
    t = np.arange(n) / SR
    return np.exp(-t / decay)


def fade_edges(x, ms=8):
    n = int(SR * ms / 1000)
    x[:n] *= np.linspace(0, 1, n)
    x[-n:] *= np.linspace(1, 0, n)
    return x


def whoosh(dur=0.55):
    n = int(SR * dur)
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(n)
    t = np.arange(n) / SR
    # bandpass center sweeps up then down
    fc = 400 + 2600 * np.sin(np.pi * t / dur) ** 2
    out = np.zeros(n)
    block = 512
    for i in range(0, n - block, block):
        f = float(np.clip(fc[i], 200, 6000))
        sos = butter(2, [max(f * 0.6, 100), min(f * 1.6, SR / 2 - 100)],
                     btype="band", fs=SR, output="sos")
        out[i:i + block] = sosfilt(sos, noise[i:i + block])
    amp = np.sin(np.pi * t / dur) ** 1.5
    return fade_edges(out * amp * 0.9)


def ding(dur=0.9):
    n = int(SR * dur)
    t = np.arange(n) / SR
    x = (np.sin(2 * np.pi * 880 * t) * 0.6
         + np.sin(2 * np.pi * 1320 * t) * 0.3
         + np.sin(2 * np.pi * 1760 * t) * 0.18)
    x *= env_exp(n, 0.22)
    # slight attack click
    x[:64] *= np.linspace(0.2, 1, 64)
    return fade_edges(x * 0.8)


def pop(dur=0.14):
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 420 * np.exp(-t / 0.045) + 120
    phase = 2 * np.pi * np.cumsum(f) / SR
    x = np.sin(phase) * env_exp(n, 0.05)
    return fade_edges(x * 0.9, ms=3)


def click(dur=0.07):
    n = int(SR * dur)
    rng = np.random.default_rng(11)
    x = rng.standard_normal(n)
    sos = butter(3, [1800, 5500], btype="band", fs=SR, output="sos")
    x = sosfilt(sos, x) * env_exp(n, 0.015)
    return fade_edges(x * 0.85, ms=2)


def boing(dur=0.5):
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 260 + 160 * np.exp(-t / 0.16) * np.sin(2 * np.pi * 8.5 * t)
    phase = 2 * np.pi * np.cumsum(f) / SR
    x = np.sin(phase) * env_exp(n, 0.16)
    x[:96] *= np.linspace(0, 1, 96)
    return fade_edges(x * 0.85, ms=4)


def sparkle(dur=0.7):
    n = int(SR * dur)
    t = np.arange(n) / SR
    x = np.zeros(n)
    for k, fc in enumerate((1046.5, 1318.5, 1568.0, 2093.0, 2637.0)):
        start = int(k * 0.055 * SR)
        m = n - start
        tt = np.arange(m) / SR
        x[start:] += np.sin(2 * np.pi * fc * tt) * np.exp(-tt / 0.16) * 0.35
    return fade_edges(x, ms=4)


def buzzer(dur=0.32):
    n = int(SR * dur)
    t = np.arange(n) / SR
    x = np.sign(np.sin(2 * np.pi * 110 * t)) * 0.45 + np.sin(2 * np.pi * 220 * t) * 0.3
    sos = butter(2, 1400, btype="low", fs=SR, output="sos")
    x = sosfilt(sos, x)
    x *= np.minimum(t / 0.008, 1) * env_exp(n, 0.22)
    return fade_edges(x * 0.8, ms=4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "sfx"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    gens = {"whoosh": whoosh, "ding": ding, "pop": pop, "click": click,
            "boing": boing, "sparkle": sparkle, "buzzer": buzzer}
    manifest = {}
    for name, fn in gens.items():
        x = fn()
        peak = np.max(np.abs(x))
        x = x / peak * 0.9
        path = os.path.join(a.out, name + ".wav")
        wavfile.write(path, SR, (x * 32767).astype(np.int16))
        manifest[name] = {"file": path, "dur": round(len(x) / SR, 3),
                          "origin": "procedural (make_sfx.py)", "license": "CC0"}
        print(f"[sfx] {name} {len(x)/SR:.3f}s -> {path}")
    with open(os.path.join(a.out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print("[sfx] manifest.json written")


if __name__ == "__main__":
    main()