"""The Yoraito Labs mark (lockups v2), drawn with Pillow for the tray icon and the app icon files.

The mark is a ring, an inner arc and a check, at the lockup's own coordinates (a 100 x 100 box). The icon is the dark
lockup's version: a gold ring and a paper check on an ink tile. Small sizes get thicker strokes so the ring stays visible.
"""
from __future__ import annotations

INK = (0x10, 0x19, 0x2E, 255)
PAPER = (0xFA, 0xF8, 0xF3, 255)
GOLD = (0xD9, 0xA4, 0x41, 255)
INK_HEX, PAPER_HEX, GOLD_HEX = "#10192E", "#FAF8F3", "#D9A441"
MUTED_HEX = "#5A6274"  # secondary text on a light ground (5.8:1 on paper)


def draw_mark(size: int = 1024, ring=GOLD, check=PAPER, tile=INK, ring_w: float = 2.1, check_w: float = 4.2):
    """The icon at `size` px. Widths are in the lockup's units (1/100 of the icon)."""
    from PIL import Image, ImageDraw

    u = size / 100
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def dot(x: float, y: float, w: float, colour) -> None:  # a round line cap
        r = w * u / 2
        d.ellipse((x * u - r, y * u - r, x * u + r, y * u + r), fill=colour)

    if tile is not None:
        d.rounded_rectangle((0, 0, size - 1, size - 1), radius=18.75 * u, fill=tile)
    r = 38.5 + ring_w / 2  # PIL strokes inward from the box, so the box is grown by half the width
    d.ellipse(((50 - r) * u, (50 - r) * u, (50 + r) * u, (50 + r) * u), outline=ring, width=round(ring_w * u))
    r = 31.8 + ring_w / 2
    d.arc(((50 - r) * u, (50 - r) * u, (50 + r) * u, (50 + r) * u), start=270, end=360, fill=ring, width=round(ring_w * u))
    dot(50, 18.2, ring_w, ring)
    dot(81.8, 50, ring_w, ring)
    points = [(33.5 * u, 50.3 * u), (45.3 * u, 62 * u), (70.4 * u, 36.9 * u)]
    d.line(points, fill=check, width=round(check_w * u), joint="curve")
    for x, y in ((33.5, 50.3), (45.3, 62), (70.4, 36.9)):
        dot(x, y, check_w, check)
    return img


def icon_at(px: int, ring=GOLD):
    """The app icon at `px` pixels: drawn large and scaled down, with thicker strokes at 32 px and under."""
    from PIL import Image

    small = px <= 32
    return draw_mark(1024, ring=ring, ring_w=5.5 if small else 2.1, check_w=9 if small else 4.2).resize((px, px), Image.LANCZOS)
