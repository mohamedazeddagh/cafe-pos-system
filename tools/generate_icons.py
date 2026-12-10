"""Generate Café POS PWA / desktop icons (emerald squircle + coffee cup).

Run:  python tools/generate_icons.py
Outputs PNGs + .ico into app/static/icons/. Requires Pillow (dev only,
not a runtime dependency of the backend).
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "app" / "static" / "icons"
EMERALD_TOP = (22, 82, 62)      # #16523E
EMERALD_BOTTOM = (15, 61, 46)   # #0F3D2E
GOLD = (200, 138, 59)           # #C88A3B
CREAM = (248, 247, 244)         # #F8F7F4
SS = 4  # supersampling factor


def _gradient(size):
    img = Image.new("RGB", (size, size), EMERALD_BOTTOM)
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = y / max(size - 1, 1)
        d.line([(0, y), (size, y)], fill=tuple(
            round(a + (b - a) * t) for a, b in zip(EMERALD_TOP, EMERALD_BOTTOM)))
    return img


def _draw_cup(d, size, scale=1.0):
    """White line coffee cup centred, occupying ~scale of the canvas."""
    cx = size / 2
    w = size * 0.46 * scale          # cup width
    top = size * (0.5 - 0.16 * scale)
    bottom = size * (0.5 + 0.20 * scale)
    lw = max(2, round(size * 0.045 * scale))
    # steam (smooth S-curves)
    import math
    for dx in (-0.11, 0.0, 0.11):
        x = cx + dx * size * scale
        pts = [(x + math.sin(i / 11 * math.pi * 1.6) * size * 0.018 * scale,
                top - size * (0.05 + 0.11 * i / 11) * scale) for i in range(12)]
        d.line(pts, fill=GOLD, width=max(2, round(lw * 0.62)), joint="curve")
    # cup body (trapezoid with rounded bottom via pieslice-ish polygon)
    inset = w * 0.10
    d.polygon([(cx - w / 2, top), (cx + w / 2, top),
               (cx + w / 2 - inset, bottom), (cx - w / 2 + inset, bottom)],
              outline=CREAM, width=lw)
    d.line([(cx - w / 2, top), (cx + w / 2, top)], fill=CREAM, width=lw)
    # handle
    hw = w * 0.30
    d.arc([cx + w / 2 - lw, top + (bottom - top) * 0.12,
           cx + w / 2 + hw, top + (bottom - top) * 0.72],
          start=-75, end=75, fill=CREAM, width=lw)
    # saucer
    sy = bottom + size * 0.07 * scale
    d.line([(cx - w * 0.62, sy), (cx + w * 0.62, sy)], fill=GOLD, width=lw)


def make(size, maskable=False):
    big = size * SS
    base = _gradient(big)
    if maskable:
        img = base.convert("RGBA")  # full bleed; art inside safe zone
        d = ImageDraw.Draw(img)
        _draw_cup(d, big, scale=0.78)
    else:
        img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        mask = Image.new("L", (big, big), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [0, 0, big - 1, big - 1], radius=big * 0.22, fill=255)
        img.paste(base, (0, 0), mask)
        d = ImageDraw.Draw(img)
        _draw_cup(d, big, scale=1.0)
    return img.resize((size, size), Image.LANCZOS)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size, maskable in [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("icon-maskable-192.png", 192, True),
        ("icon-maskable-512.png", 512, True),
        ("apple-touch-icon.png", 180, True),
    ]:
        make(size, maskable).save(OUT / name)
        print("wrote", OUT / name)
    ico = make(256)
    ico.save(OUT / "cafe-pos.ico",
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                    (128, 128), (256, 256)])
    print("wrote", OUT / "cafe-pos.ico")


if __name__ == "__main__":
    main()
