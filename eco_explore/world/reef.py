"""Procedural reef-building corals and reef plants for the coral reef.

The photoscans (Megascans) supply the rock and the massive coral heads; this
module grows the delicate, colourful structures that scans do not capture,
using the same mesh tools as the trees (``trees.py``):

* **table coral** (tabletop *Acropora*): a short stalk carrying 2-4 broad,
  irregular, slightly dished plates - the layered "tables" of a healthy reef;
* **staghorn coral**: bushes of forking, tapering branches;
* **finger coral**: dense mounds of short upright fingers;
* **anemone**: a column with a crown of wavy tentacles (clownfish homes);
* **sea fan** (gorgonian): a flat, finely branching fan facing the current;
* **seaweed vine**: tall swaying strands with paired round leaves.

All corals share one porous coral texture (light, so a group tint colours it);
colours come from ``tint`` in ``assets/data/scan_dressing.json``, where each
coral group is a separate entry.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from panda3d.core import SamplerState, Texture

from ..ui import textures as tx
from .trees import LEAF_ATLAS_CELLS, Mesh, _bezier, leaf_cards, tube

UP = np.array([0.0, 0.0, 1.0])


# ------------------------------------------------------------------ geometry helpers
def plate(mesh: Mesh, center, radius: float, thickness: float, rng, tilt=(0.0, 0.0), dish: float = 0.08,
          segs: int = 28, tile: float = 1.4) -> None:
    """An irregular, slightly dished coral plate (top, rim and underside), with planar UVs."""
    c = np.asarray(center, float)
    ang = np.linspace(0, 2 * math.pi, segs, endpoint=False)
    wob = 1 + 0.18 * np.sin(ang * rng.integers(3, 6) + rng.uniform(0, 6)) + rng.uniform(-0.08, 0.08, segs)
    wob = np.convolve(np.r_[wob[-2:], wob, wob[:2]], np.ones(5) / 5, "valid")      # smooth the lobes
    tx_, ty_ = tilt
    rings = (0.0, 0.5, 1.0)
    P, N, T, U, I = [], [], [], [], []

    def lift(x, y, r):
        return dish * radius * r * r + tx_ * x + ty_ * y               # rim curls up a little

    def add(p, n, t, u):
        P.append(p); N.append(n / np.linalg.norm(n)); T.append([*t, 1.0]); U.append(u)

    # Top surface: centre fan + two rings.
    for side, sgn in (("top", 1.0), ("bottom", -1.0)):
        base = len(P)
        add(c + UP * (lift(0, 0, 0) + (0 if sgn > 0 else -thickness)), UP * sgn, (1, 0, 0), (c[0] / tile, c[1] / tile))
        for r in rings[1:]:
            for k, a in enumerate(ang):
                x, y = math.cos(a) * radius * r * wob[k], math.sin(a) * radius * r * wob[k]
                z = lift(x, y, r) - (0 if sgn > 0 else thickness * (1 - 0.6 * r))
                p = c + np.array([x, y, z])
                n = np.array([-2 * dish * x / radius - tx_, -2 * dish * y / radius - ty_, 1.0]) * sgn
                add(p, n, (1, 0, 0), (p[0] / tile, p[1] / tile))
        for k in range(segs):
            k2 = (k + 1) % segs
            a0, a1 = base + 1 + k, base + 1 + k2
            b0, b1 = base + 1 + segs + k, base + 1 + segs + k2
            tri = [base, a0, a1, a0, b0, b1, a0, b1, a1]
            if sgn < 0:
                tri = [tri[0], tri[2], tri[1], tri[3], tri[5], tri[4], tri[6], tri[8], tri[7]]
            I += tri
    # Rim: its own vertices with outward normals (sharing the top/bottom normals shades it as a dark line).
    top_o = 1 + segs
    bot_o = (1 + 2 * segs) + 1 + segs
    rim = len(P)
    for k in range(segs):
        out = np.array([math.cos(ang[k]), math.sin(ang[k]), 0.0])
        for src in (top_o + k, bot_o + k):
            add(P[src], out, (-out[1], out[0], 0), (ang[k] * radius / tile, 0.0 if src < bot_o else 0.15))
    for k in range(segs):
        k2 = (k + 1) % segs
        t0, b0, t1, b1 = rim + 2 * k, rim + 2 * k + 1, rim + 2 * k2, rim + 2 * k2 + 1
        I += [t0, b0, b1, t0, b1, t1]
    mesh.add(np.array(P), np.array(N), np.array(T), np.array(U), np.array(I))


# ------------------------------------------------------------------ species
def table_coral(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    o = np.asarray(origin, float)
    h = rng.uniform(0.35, 0.9) * scale
    tube(wood, _bezier(o, o + UP * h * 0.5, o + UP * h, 4), np.linspace(0.22, 0.12, 4) * scale, sides=9,
         bark_tile=0.6)
    tiers = int(rng.integers(2, 5))
    for k in range(tiers):
        R = rng.uniform(0.7, 1.6) * scale * (1.0 - 0.18 * k)
        off = np.array([rng.normal(0, 0.25), rng.normal(0, 0.25), 0]) * scale * k
        z = h + k * rng.uniform(0.18, 0.35) * scale
        plate(wood, o + off + UP * z, R, rng.uniform(0.06, 0.11) * scale, rng,
              tilt=(rng.normal(0, 0.05), rng.normal(0, 0.05)), dish=rng.uniform(0.04, 0.12))
        if k:                                          # a short stem joining each tier to the one below
            tube(wood, [o + off * 0.5 + UP * (z - 0.3 * scale), o + off + UP * z], [0.1 * scale, 0.08 * scale],
                 sides=6, bark_tile=0.6)


def _branches(rng, wood: Mesh, start, direction, length: float, radius: float, depth: int, spread: float) -> None:
    d = np.asarray(direction, float)
    d /= np.linalg.norm(d)
    end = start + d * length
    bend = (d + UP * 0.6) / np.linalg.norm(d + UP * 0.6)
    pts = _bezier(start, start + d * length * 0.5 + bend * length * 0.15, end, 4)
    tube(wood, pts, np.linspace(radius, radius * 0.7, 4), sides=6, bark_tile=0.5)
    if depth <= 0:
        return
    for _ in range(int(rng.integers(2, 4))):
        nd = d + rng.normal(0, spread, 3) + UP * 0.45
        _branches(rng, wood, end, nd, length * rng.uniform(0.6, 0.85), radius * 0.72, depth - 1, spread)


def staghorn(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    o = np.asarray(origin, float)
    for _ in range(int(rng.integers(4, 8))):
        a = rng.uniform(0, 2 * math.pi)
        d = np.array([math.cos(a), math.sin(a), rng.uniform(0.6, 1.4)])
        _branches(rng, wood, o + np.array([rng.normal(0, 0.1), rng.normal(0, 0.1), 0]) * scale, d,
                  rng.uniform(0.18, 0.3) * scale, 0.045 * scale, 2, 0.45)


def finger_coral(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    o = np.asarray(origin, float)
    R = rng.uniform(0.3, 0.6) * scale
    for _ in range(int(rng.integers(18, 34) * (R / 0.45) ** 2)):
        a, r = rng.uniform(0, 2 * math.pi), R * math.sqrt(rng.random())
        base = o + np.array([math.cos(a) * r, math.sin(a) * r, (R - r) * 0.25])
        L = rng.uniform(0.12, 0.3) * scale * (1.2 - 0.5 * r / R)
        lean = np.array([math.cos(a), math.sin(a), 0]) * r / R * 0.35
        tip = base + (UP + lean + rng.normal(0, 0.1, 3)) * L
        tube(wood, [base, (base + tip) / 2, tip], np.array([0.05, 0.045, 0.035]) * scale, sides=6, bark_tile=0.4)


def anemone(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    o = np.asarray(origin, float)
    R = rng.uniform(0.14, 0.26) * scale
    tube(wood, [o, o + UP * 0.08 * scale], [R, R * 0.9], sides=10, bark_tile=0.4)
    top = o + UP * 0.08 * scale
    n = int(rng.integers(55, 85))
    for _ in range(n):
        a, r = rng.uniform(0, 2 * math.pi), R * math.sqrt(rng.uniform(0.15, 1.0))
        base = top + np.array([math.cos(a) * r, math.sin(a) * r, 0])
        out = np.array([math.cos(a), math.sin(a), 0])
        L = rng.uniform(0.12, 0.26) * scale
        sway = rng.normal(0, 0.12, 3)
        pts = [base + (UP * (k / 4) + out * (k / 4) ** 1.5 * 0.6 + sway * math.sin(k)) * L for k in range(5)]
        tube(wood, pts, np.linspace(0.016, 0.009, 5) * scale, sides=4, bark_tile=0.3)


def _fan(rng, wood: Mesh, start, direction, side, length: float, radius: float, depth: int) -> None:
    d = direction / np.linalg.norm(direction)
    end = start + d * length
    tube(wood, [start, (start + end) / 2 + side * length * 0.05, end], [radius, radius * 0.85, radius * 0.7],
         sides=3, bark_tile=0.3)
    if depth <= 0:
        return
    for s in (-1, 1):
        nd = d + side * s * rng.uniform(0.35, 0.7) + UP * 0.15
        _fan(rng, wood, end, nd, side, length * rng.uniform(0.62, 0.8), radius * 0.75, depth - 1)


def sea_fan(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    o = np.asarray(origin, float)
    a = rng.uniform(0, 2 * math.pi)
    side = np.array([math.cos(a), math.sin(a), 0.0])           # the fan lies in this vertical plane
    for k in range(int(rng.integers(2, 4))):
        d = UP + side * rng.uniform(-0.5, 0.5)
        _fan(rng, wood, o + side * rng.normal(0, 0.05), d, side, rng.uniform(0.25, 0.4) * scale, 0.025 * scale, 4)


def seaweed_vine(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """A tall, gently curving strand with pairs of small round leaves (reference: stylised reef)."""
    o = np.asarray(origin, float)
    H = rng.uniform(1.2, 3.5) * scale
    sway = np.array([rng.normal(0, 0.3), rng.normal(0, 0.3), 0]) * H
    n = 9
    pts = [o + UP * H * t + sway * t * t + np.array([math.sin(t * 6 + rng.uniform(0, 6)) * 0.08, 0, 0])
           for t in np.linspace(0, 1, n)]
    tube(wood, pts, np.linspace(0.012, 0.006, n) * scale + 0.002, sides=3, bark_tile=0.3)
    m = int(H / 0.14)
    ts = np.linspace(0.08, 1.0, m)
    idx = np.clip((ts * (n - 1)).astype(int), 0, n - 2)
    frac = ts * (n - 1) - idx
    P = np.array(pts)
    centers = P[idx] * (1 - frac[:, None]) + P[idx + 1] * frac[:, None]
    for sgn in (-1, 1):
        ang = np.arange(m) * 1.7 + (0 if sgn > 0 else math.pi)
        off = np.stack([np.cos(ang), np.sin(ang), np.full(m, 0.3)], 1) * 0.05 * scale
        leaf_cards(leaves, centers + off, rng.uniform(0.06, 0.11, m) * scale, off + np.array([0, 0, 0.02]),
                   rng.uniform(0, 2 * math.pi, m), rng.integers(0, LEAF_ATLAS_CELLS ** 2, m), curl=-0.15)


SPECIES = {"table_coral": table_coral, "staghorn": staghorn, "finger_coral": finger_coral, "anemone": anemone,
           "sea_fan": sea_fan, "seaweed_vine": seaweed_vine}

#: Surface texture style per species (see coral_texture).
SURFACE = {"table_coral": "porous", "staghorn": "porous", "finger_coral": "porous", "anemone": "smooth",
           "sea_fan": "smooth", "seaweed_vine": "stem"}


# ------------------------------------------------------------------ textures
def coral_texture(style: str = "porous", size: int = 512, seed: int = 21) -> tuple[Texture, Texture]:
    """Tileable, light coral skeleton (colour + normal map). ``porous``: dense polyp cups; ``smooth``: soft
    tissue with faint banding; ``stem``: plain green stem. Group tints colour it in the scene."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(float)
    height = np.zeros((size, size))
    if style == "porous":
        n = 1100
        cx, cy = rng.uniform(0, size, n), rng.uniform(0, size, n)
        r = rng.uniform(5.0, 10.0, n)
        for x0, y0, r0 in zip(cx, cy, r):              # each polyp: a raised rim around a pit
            x1, x2 = int(x0 - r0 * 1.6), int(x0 + r0 * 1.6) + 1
            y1, y2 = int(y0 - r0 * 1.6), int(y0 + r0 * 1.6) + 1
            ys = np.arange(y1, y2) % size
            xs = np.arange(x1, x2) % size
            dy = (np.arange(y1, y2) - y0)[:, None]
            dx = (np.arange(x1, x2) - x0)[None, :]
            d = np.sqrt(dx * dx + dy * dy) / r0
            bump = np.exp(-((d - 1.0) ** 2) * 6) - 0.7 * np.exp(-(d ** 2) * 3)
            height[np.ix_(ys, xs)] += bump
        col = np.array([214, 202, 190], float)
    elif style == "smooth":
        height = np.sin(yy / size * 2 * math.pi * 6) * 0.3 + rng.normal(0, 0.05, (size, size))
        col = np.array([240, 232, 224], float)
    else:
        height = np.sin(xx / size * 2 * math.pi * 3) * 0.2
        col = np.array([70, 120, 52], float)
    height = np.asarray(Image.fromarray(((height - height.min()) / (np.ptp(height) + 1e-9) * 255).astype(np.uint8))
                        .filter(ImageFilter.GaussianBlur(0.8)), float) / 255
    shade = (0.5 + 0.65 * height) if style == "porous" else (0.72 + 0.4 * height)
    rgb = np.clip(col[None, None, :] * shade[..., None], 0, 255).astype(np.uint8)
    base = tx.pil_to_texture(Image.fromarray(rgb, "RGB"), f"coral-{style}", mipmap=True)
    base.setFormat(Texture.F_srgb_alpha)
    gx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 3.0
    gy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 3.0
    nrm = np.stack([-gx, -gy, np.ones_like(gx)], -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    ntex = tx.pil_to_texture(Image.fromarray(((nrm * 0.5 + 0.5) * 255).astype(np.uint8), "RGB"), f"coral-n-{style}",
                             mipmap=True)
    for t in (base, ntex):
        t.setWrapU(SamplerState.WM_repeat)
        t.setWrapV(SamplerState.WM_repeat)
    return base, ntex


def round_leaf_atlas(size: int = 512, seed: int = 3) -> Texture:
    """2x2 atlas of small round sea-plant leaves (one leaf per cell)."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGBA", (size, size), (60, 120, 50, 0))
    d = ImageDraw.Draw(img)
    cell = size // LEAF_ATLAS_CELLS
    for cy in range(LEAF_ATLAS_CELLS):
        for cx in range(LEAF_ATLAS_CELLS):
            ox, oy = cx * cell, cy * cell
            g = (int(rng.uniform(70, 110)), int(rng.uniform(150, 200)), int(rng.uniform(70, 100)))
            m = cell * 0.12
            d.ellipse((ox + m, oy + m * 1.4, ox + cell - m, oy + cell - m * 0.6), fill=g + (255,))
            d.line(((ox + cell / 2, oy + m * 1.6), (ox + cell / 2, oy + cell - m)),
                   fill=(min(255, g[0] + 50), min(255, g[1] + 40), g[2] + 30, 255), width=3)
    t = tx.pil_to_texture(img.filter(ImageFilter.SMOOTH), "round-leaf", mipmap=True)
    t.setFormat(Texture.F_srgb_alpha)
    t.setWrapU(SamplerState.WM_clamp)
    t.setWrapV(SamplerState.WM_clamp)
    return t


LEAF_TEXTURES = {"seaweed_vine": round_leaf_atlas}
