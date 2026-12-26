#!/usr/bin/env python3
"""Generate 1920x1080 video cover images from still frames."""
import argparse
import os
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
FONT_CANDIDATES = (
    os.environ.get("AUTO_EDIT_FONT", ""),
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def load_font(size, idx=2):
    for cand in FONT_CANDIDATES:
        if cand and os.path.exists(cand):
            try:
                return ImageFont.truetype(cand, size, index=idx)
            except OSError:
                try:
                    return ImageFont.truetype(cand, size)
                except OSError:
                    continue
    return ImageFont.load_default()


def cover(still, out, title, sub=None, accent=(255, 196, 64), vignette=True):
    im = Image.open(still).convert("RGB")
    s = max(W / im.width, H / im.height)
    im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.Resampling.LANCZOS)
    l = (im.width - W) // 2
    t = (im.height - H) // 2
    im = im.crop((l, t, l + W, t + H))
    im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=3))
    d = ImageDraw.Draw(im, "RGBA")
    if vignette:
        for i in range(420):
            a = int(150 * (i / 420) ** 1.4)
            d.rectangle([0, H - 420 + i, W, H - 419 + i], fill=(0, 0, 0, a))
    ft = load_font(150)
    fs = load_font(46, 0)
    x, y = 96, H - 330
    d.rectangle([x, y - 26, x + 110, y - 18], fill=accent)
    d.text((x + 6, y), title, font=ft, fill=(255, 255, 255))
    if sub:
        d.text((x + 8, y + 190), sub, font=fs, fill=(232, 236, 244))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    im.save(out, quality=92)
    return out


def main():
    ap = argparse.ArgumentParser(description="Render a 1920x1080 video cover from a still frame.")
    ap.add_argument("--still", required=True, help="Source still image path")
    ap.add_argument("--out", required=True, help="Output JPEG path")
    ap.add_argument("--title", required=True, help="Main cover title")
    ap.add_argument("--sub", default=None, help="Optional subtitle")
    args = ap.parse_args()
    print(cover(args.still, args.out, args.title, args.sub))


if __name__ == "__main__":
    main()
