#!/usr/bin/env python3
"""Pillow text/overlay renderer for the auto-edit vlog pipeline.

Subtitle PNG: 1920x1080 RGBA, bottom-anchored, rounded box, white text.
Card PNG: full-frame title / chapter card from a still + blur.
"""
import os, re
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1920, 1080
FONT_CANDIDATES = (
    os.environ.get("AUTO_EDIT_FONT", ""),
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
F_W3, F_W6 = 0, 2


def font(size, weight=F_W6):
    for cand in FONT_CANDIDATES:
        if cand and os.path.exists(cand):
            try:
                return ImageFont.truetype(cand, size, index=weight)
            except OSError:
                try:
                    return ImageFont.truetype(cand, size)
                except OSError:
                    continue
    return ImageFont.load_default()


def wrap(text, fnt, max_w):
    """Greedy wrap for CJK/Latin mixed text."""
    lines, cur = [], ""
    for ch in text:
        test = cur + ch
        if fnt.getlength(test) > max_w and cur:
            # avoid starting a line with punctuation
            if ch in "，。！？、；：）】”’,.!?;:)":
                cur = test
                lines.append(cur)
                cur = ""
                continue
            lines.append(cur)
            cur = ch
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines


def subtitle_png(text, out, size=50, max_w=1400, bottom=84, max_lines=2):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fnt = font(size, F_W6)
    lines = wrap(text, fnt, max_w)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    lh = int(size * 1.34)
    pad_x, pad_y = 26, 14
    text_w = max(fnt.getlength(l) for l in lines)
    box_w = min(int(text_w) + pad_x * 2, W - 80)
    box_h = lh * len(lines) + pad_y * 2
    x0 = (W - box_w) // 2
    y1 = H - bottom
    y0 = y1 - box_h
    d.rounded_rectangle([x0, y0, x0 + box_w, y1], radius=14, fill=(0, 0, 0, 132))
    y = y0 + pad_y
    for l in lines:
        lw = fnt.getlength(l)
        d.text(((W - lw) / 2, y), l, font=fnt, fill=(255, 255, 255, 245))
        y += lh
    img.save(out)
    return out


def huazi_png(text, out, accent=(255, 196, 64), tilt=-4, cx=480, cy=200,
              size=92, color="white"):
    """Variety-show emphasis text: heavy outline, drop shadow, accent rule, tilt.

    cx/cy = center anchor on the 1920x1080 frame (default upper-left, face-safe).
    color = "white" | "accent" for the glyph fill.
    """
    fnt = font(size, F_W6)
    tw = int(fnt.getlength(text))
    stroke = 13
    pad = stroke + 18
    cw, ch = tw + pad * 2, int(size * 1.32) + pad * 2
    layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    tx, ty = pad, pad - int(size * 0.12)
    fill = accent if color == "accent" else (255, 255, 255)
    # drop shadow
    d.text((tx + 7, ty + 9), text, font=fnt, fill=(0, 0, 0, 170),
           stroke_width=stroke, stroke_fill=(0, 0, 0, 170))
    # outlined glyph
    d.text((tx, ty), text, font=fnt, fill=fill + (255,),
           stroke_width=stroke, stroke_fill=(22, 22, 28, 255))
    # accent underline rule
    ry = ty + int(size * 1.18)
    rw = int(tw * 0.92)
    d.rounded_rectangle([(tx + (tw - rw) // 2, ry), (tx + (tw + rw) // 2, ry + 11)],
                        radius=5, fill=accent + (235,))
    if abs(tilt) > 0.1:
        layer = layer.rotate(tilt, resample=Image.BICUBIC, expand=True)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.paste(layer, (int(cx - layer.width / 2), int(cy - layer.height / 2)), layer)
    img.save(out)
    return out


def card_png(main, out, sub=None, kicker=None, bg=None, accent=(255, 196, 64)):
    """Full-screen card. bg = still image path (blurred) or None -> gradient."""
    if bg and os.path.exists(bg):
        base = Image.open(bg).convert("RGB")
        # cover-fit
        s = max(W / base.width, H / base.height)
        base = base.resize((int(base.width * s) + 1, int(base.height * s) + 1), Image.LANCZOS)
        left = (base.width - W) // 2
        top = (base.height - H) // 2
        base = base.crop((left, top, left + W, top + H))
        base = base.filter(ImageFilter.GaussianBlur(18))
        overlay = Image.new("RGB", (W, H), (8, 10, 14))
        base = Image.blend(base, overlay, 0.62)
    else:
        base = Image.new("RGB", (W, H), (10, 12, 16))
    d = ImageDraw.Draw(base)
    f_main = font(120, F_W6)
    f_sub = font(44, F_W3)
    f_kick = font(34, F_W3)
    mw = f_main.getlength(main)
    my = H / 2 - 40
    d.text(((W - mw) / 2, my), main, font=f_main, fill=(255, 255, 255))
    # accent rule
    rule_w = 120
    d.rectangle([(W - rule_w) / 2, my - 46, (W + rule_w) / 2, my - 41], fill=accent)
    if sub:
        sw = f_sub.getlength(sub)
        d.text(((W - sw) / 2, my + 150), sub, font=f_sub, fill=(226, 230, 238))
    if kicker:
        kw = f_kick.getlength(kicker)
        d.text(((W - kw) / 2, my - 130), kicker, font=f_kick, fill=accent)
    base.save(out, quality=95)
    return out


if __name__ == "__main__":
    os.makedirs("/tmp/ovtest", exist_ok=True)
    subtitle_png("Deterministic Pillow overlay rendering for auto-edit pipelines.", "/tmp/ovtest/sub.png")
    card_png("Episode 01", "/tmp/ovtest/title.png", sub="Auto-Edit OpenFilm Demo", kicker="INTRO")
    card_png("Chapter 01", "/tmp/ovtest/card.png", sub="Opening Sequence", kicker="01")
    print("ok", os.listdir("/tmp/ovtest"))
