"""Side-view plant atlases for the grass-card system (drawn with Pillow, no Blender needed).

    python tools/envgen/cards.py [amazon_floor_plants ...]

Each atlas is a grid of separate small plants seen from the side, on a transparent background, used by
``ScanDressing._cards`` with ``"grid": [cols, rows]``: every card of a clump shows one whole cell.
Plants are drawn at 2x and filtered down, so edges are anti-aliased and the alpha cut-out stays clean.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "env"
CELL = 512                     # drawing resolution of one cell (saved at half)


def _rgb(c, k=1.0):
    return tuple(int(max(0, min(255, v * k))) for v in c)


def _leaf(d, base, angle, length, width, colour, rng, veins=True, droop=0.0, tip=1.0):
    """A leaf blade from ``base`` along ``angle`` (radians, 0 = right, pi/2 = up), drooping as it goes."""
    pts_l, pts_r, mid = [], [], []
    for i in range(21):
        t = i / 20
        a = angle - droop * t * t
        x = base[0] + math.cos(angle) * length * t + math.cos(a) * 0 - droop * 0
        bend = droop * length * 0.35 * t * t
        cx = base[0] + math.cos(angle) * length * t
        cy = base[1] - math.sin(angle) * length * t + bend
        w = width * math.sin(math.pi * min(1.0, t ** 0.8)) ** 0.9 * (1 - (1 - tip) * t)
        nx, ny = -math.sin(angle), -math.cos(angle)
        pts_l.append((cx + nx * w / 2, cy + ny * w / 2))
        pts_r.append((cx - nx * w / 2, cy - ny * w / 2))
        mid.append((cx, cy))
    d.polygon(pts_l + pts_r[::-1], fill=_rgb(colour))
    hi = _rgb(colour, 1.25)
    d.polygon(pts_l + mid[::-1], fill=hi)                 # one half catches more light
    if veins:
        d.line(mid, fill=_rgb(colour, 1.45), width=3)
        for i in range(3, 19, 3):
            p = mid[i]
            for side in (pts_l, pts_r):
                q = side[min(20, i + 2)]
                d.line([p, ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)], fill=_rgb(colour, 1.35), width=2)


def _stem(d, a, b, colour, w=5):
    d.line([a, b], fill=_rgb(colour), width=w)


GREENS = [(38, 78, 22), (52, 96, 30), (30, 66, 26), (70, 110, 36), (44, 88, 40), (60, 84, 24)]


def plant(kind: str, rng) -> Image.Image:
    img = Image.new("RGBA", (CELL, CELL), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    g = GREENS[int(rng.integers(0, len(GREENS)))]
    ground = (CELL // 2, CELL - 6)
    if kind == "seedling":                                     # stem with alternate oval leaves
        top = (CELL // 2 + rng.integers(-30, 30), 120)
        _stem(d, ground, top, (60, 70, 30), 6)
        for i in range(6):
            t = 0.3 + 0.7 * i / 5
            p = (ground[0] + (top[0] - ground[0]) * t, ground[1] + (top[1] - ground[1]) * t)
            side = 1 if i % 2 else -1
            _leaf(d, p, math.pi / 2 - side * rng.uniform(0.6, 1.1), rng.uniform(90, 140), rng.uniform(46, 64),
                  _rgb(g, rng.uniform(0.85, 1.15)), rng, droop=0.5)
    elif kind == "paddle":                                     # Calathea / Heliconia-like paddle leaves
        for i in range(int(rng.integers(3, 6))):
            a = math.pi / 2 + rng.uniform(-0.6, 0.6)
            L = rng.uniform(160, 260)
            tip = (ground[0] + math.cos(a) * L * 0.55, ground[1] - math.sin(a) * L * 0.55)
            _stem(d, ground, tip, (70, 90, 36), 5)
            _leaf(d, tip, a + rng.uniform(-0.3, 0.3), rng.uniform(150, 210), rng.uniform(70, 100),
                  _rgb(g, rng.uniform(0.8, 1.1)), rng, droop=0.4)
    elif kind == "fern":                                       # arching fronds with pinnae
        for i in range(int(rng.integers(5, 8))):
            a = math.pi / 2 + rng.uniform(-1.0, 1.0)
            L = rng.uniform(220, 330)
            pts = []
            for k in range(30):
                t = k / 29
                pts.append((ground[0] + math.cos(a) * L * t, ground[1] - math.sin(a) * L * t + L * 0.6 * t * t * abs(math.cos(a))))
            d.line(pts, fill=_rgb((50, 70, 30)), width=4)
            for k in range(3, 29, 2):
                p, q = pts[k], pts[k + 1]
                dx, dy = q[0] - p[0], q[1] - p[1]
                n = math.hypot(dx, dy) or 1
                s = (1 - k / 30) * 46 + 8
                for side in (-1, 1):
                    e = (p[0] - dy / n * s * side + dx / n * s * 0.4, p[1] + dx / n * s * side + dy / n * s * 0.4)
                    d.polygon([p, e, q], fill=_rgb(g, rng.uniform(0.9, 1.2)))
    elif kind == "strap":                                      # bromeliad / sedge-like arching straps
        for i in range(int(rng.integers(8, 14))):
            a = math.pi / 2 + rng.uniform(-1.1, 1.1)
            _leaf(d, ground, a, rng.uniform(180, 300), rng.uniform(16, 26), _rgb(g, rng.uniform(0.8, 1.2)), rng,
                  veins=False, droop=abs(a - math.pi / 2) * 1.6, tip=0.2)
    elif kind == "palm":                                       # palm seedling: two split fronds
        top = (ground[0] + rng.integers(-20, 20), 220)
        _stem(d, ground, top, (70, 80, 40), 6)
        for side in (-1, 1):
            for k in range(7):
                a = math.pi / 2 - side * (0.25 + k * 0.16)
                _leaf(d, top, a, rng.uniform(140, 200), 18, _rgb(g, rng.uniform(0.85, 1.15)), rng, veins=False,
                      droop=0.6 + k * 0.08, tip=0.3)
    elif kind == "heart":                                      # Philodendron / Peperomia seedling
        for i in range(int(rng.integers(4, 7))):
            a = math.pi / 2 + rng.uniform(-0.9, 0.9)
            L = rng.uniform(80, 180)
            tip = (ground[0] + math.cos(a) * L, ground[1] - math.sin(a) * L)
            _stem(d, ground, tip, (60, 90, 40), 4)
            _leaf(d, tip, a + rng.uniform(-0.5, 0.5) - 0.4, rng.uniform(90, 130), rng.uniform(70, 95),
                  _rgb(g, rng.uniform(0.85, 1.2)), rng, droop=0.9)
    elif kind == "spray":                                      # Selaginella spike-moss sprays, low and lacy
        for i in range(int(rng.integers(10, 16))):
            a = math.pi / 2 + rng.uniform(-1.3, 1.3)
            L = rng.uniform(80, 170)
            p0 = (ground[0] + rng.integers(-60, 60), ground[1])
            for k in range(14):
                t = k / 13
                p = (p0[0] + math.cos(a) * L * t, p0[1] - math.sin(a) * L * t * 0.7)
                r = (1 - t) * 14 + 4
                d.ellipse([p[0] - r, p[1] - r * 0.6, p[0] + r, p[1] + r * 0.6], fill=_rgb(g, 0.9 + 0.4 * t))
    else:                                                      # sedge tuft
        for i in range(30):
            a = math.pi / 2 + rng.uniform(-0.8, 0.8)
            _leaf(d, (ground[0] + rng.integers(-20, 20), ground[1]), a, rng.uniform(150, 300), 9,
                  _rgb(g, rng.uniform(0.85, 1.25)), rng, veins=False, droop=abs(a - math.pi / 2) * 1.2, tip=0.1)
    return img


def atlas(asset_id: str, name: str, kinds, cols: int, rows: int, seed: int) -> None:
    rng = np.random.default_rng(seed)
    big = Image.new("RGBA", (CELL * cols, CELL * rows), (0, 0, 0, 0))
    for i, k in enumerate(kinds):
        big.paste(plant(k, rng), ((i % cols) * CELL, (rows - 1 - i // cols) * CELL))
    # Bleed colour into transparent pixels so mip-mapping never pulls in a dark fringe.
    rgb = big.convert("RGB")
    a = np.asarray(big)[..., 3]
    fill = rgb.filter(ImageFilter.MaxFilter(9))
    out = Image.composite(rgb, fill, Image.fromarray(a).point(lambda v: 255 if v > 8 else 0))
    out.putalpha(Image.fromarray(a))
    out = out.resize((CELL * cols // 2, CELL * rows // 2), Image.LANCZOS)
    folder = OUT / asset_id
    folder.mkdir(parents=True, exist_ok=True)
    out.save(folder / "base.png")
    w, h = out.size
    Image.new("RGB", (h, h), (255, 200, 0)).save(folder / "orm.jpg")    # flat roughness (unused by cards)
    info = {"id": asset_id, "name": name, "type": "atlas",
            "source": "Generated for EARTH EXPLORE by tools/envgen/cards.py (procedural) - original, licence-free",
            "maps": {"base": "base.png", "orm": "orm.jpg"}, "grid": [cols, rows], "lods": []}
    (folder / "asset.json").write_text(json.dumps(info, indent=2) + "\n")
    print("atlas:", asset_id)


ATLASES = {
    "amazon_floor_plants": lambda: atlas("amazon_floor_plants", "Rainforest floor seedlings and herbs",
                                         ["seedling", "paddle", "fern", "strap", "palm", "heart", "spray", "sedge"],
                                         4, 2, 31),
}

if __name__ == "__main__":
    for k in sys.argv[1:] or list(ATLASES):
        ATLASES[k]()
