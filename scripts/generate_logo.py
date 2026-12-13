"""Generate Daemon's app/tray icon (flat modern mark, no gradients).

Re-run after tweaking: py scripts/generate_logo.py
Outputs assets/daemon.png (1024) and assets/daemon.ico (16..256).
"""
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
TILE = "#2C3E6B"      # BODY_DARK
BODY = "#5B8DEF"      # BODY_BLUE (brand accent)
HORN = "#F5C542"      # ACCENT_YELLOW
EYE = "#FFFFFF"
PUPIL = "#1A1A2E"

OUT = Path(__file__).resolve().parent.parent / "assets"


def rounded(draw, box, radius, **kw):
    draw.rounded_rectangle(box, radius=radius, **kw)


def main() -> None:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Squircle tile (flat navy, full-bleed-ish with transparent corners)
    rounded(d, [28, 28, SIZE - 28, SIZE - 28], 230, fill=TILE)

    # Horns (small triangles peeking above the body)
    cx, top = SIZE // 2, 250
    for side in (-1, 1):
        hx = cx + side * 150
        d.polygon(
            [(hx - 62, top + 130), (hx + 62, top + 130), (hx + side * 96, top - 40)],
            fill=HORN,
        )

    # Body: tall rounded rect like the pet (40x50 ratio)
    bw, bh = 430, 540
    body = [cx - bw // 2, top, cx + bw // 2, top + bh]
    rounded(d, body, 150, fill=BODY)

    # Eyes: white circles, pupils glancing up-right
    for side in (-1, 1):
        ex, ey, r = cx + side * 105, top + 215, 62
        d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=EYE)
        pr = 30
        d.ellipse([ex - pr + 14, ey - pr - 12, ex + pr + 14, ey + pr - 12], fill=PUPIL)

    OUT.mkdir(exist_ok=True)
    img.save(OUT / "daemon.png")
    img.save(
        OUT / "daemon.ico",
        format="ICO",
        sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("wrote", OUT / "daemon.png", "and", OUT / "daemon.ico")


if __name__ == "__main__":
    main()
