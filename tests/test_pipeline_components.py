"""Unit tests for overlay, cover, procedural SFX, subtitle splitting, and deliverable checks."""
import os
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import cover  # noqa: E402
import deliverables  # noqa: E402
import make_sfx  # noqa: E402
import overlay  # noqa: E402
import render_vlog  # noqa: E402


def test_overlay_renders_rgba_and_card(tmp_path):
    sub = overlay.subtitle_png("Auto-Edit OpenFilm subtitle check", str(tmp_path / "sub.png"))
    with Image.open(sub) as im:
        assert im.size == (1920, 1080)
        assert im.mode == "RGBA"

    hz = overlay.huazi_png("KEY POINT", str(tmp_path / "huazi.png"))
    with Image.open(hz) as im:
        assert im.size == (1920, 1080)

    card = overlay.card_png("Chapter 01", str(tmp_path / "card.png"), sub="Demo", kicker="01")
    with Image.open(card) as im:
        assert im.size == (1920, 1080)


def test_cover_renders_from_synthetic_still(tmp_path):
    still = tmp_path / "still.jpg"
    Image.new("RGB", (1280, 720), (40, 80, 120)).save(still)
    out = cover.cover(str(still), str(tmp_path / "thumb.jpg"), "Demo Episode", "Synthetic Test")
    assert os.path.isfile(out)
    with Image.open(out) as im:
        assert im.size == (1920, 1080)


def test_procedural_sfx_generators():
    for fn in (make_sfx.whoosh, make_sfx.ding, make_sfx.pop, make_sfx.click,
               make_sfx.boing, make_sfx.sparkle, make_sfx.buzzer):
        wav = fn()
        assert len(wav) > 1000
        assert float(abs(wav).max()) > 0.01


def test_split_cue_and_planned_duration():
    cues = render_vlog.split_cue("第一句话，第二句话，第三句话很长很长需要切分成多条字幕。", 6.0, max_len=12)
    assert len(cues) >= 2
    assert abs(sum(d for _, d, _ in cues) - 6.0) < 1e-6

    segs = [
        {"type": "card", "main": "Intro", "dur": 2.5},
        {"type": "clip", "in": 10.0, "out": 22.5},
    ]
    assert deliverables.planned_duration(segs) == 15.0
    assert deliverables.fmt(75) == "01:15"
    assert deliverables.fmt(3661) == "01:01:01"
