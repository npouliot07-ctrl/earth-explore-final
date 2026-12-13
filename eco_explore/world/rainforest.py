"""Procedural tropical rainforest plants: canopy and emergent trees, understory
trees, palms and banana plants, with hanging lianas.

Built with the same tools as the savannah trees (``trees.py``): tapered bark
tubes for wood and alpha-cut cards/ribbons for foliage, merged per species
into one wood mesh and one leaf mesh. The structure follows the layers of a
real rainforest:

* **emergent** giants (28-38 m) poking above the canopy;
* **canopy** trees (16-24 m) with buttress roots, a high domed crown and
  lianas hanging from their limbs;
* **understory** trees (5-10 m) filling the mid-layer;
* **palms** with arching pinnate fronds and **banana** plants with huge,
  wind-torn paddle leaves and a few dead ones hanging down the stem.

Foliage textures are drawn here (no image files needed): a broadleaf cluster
atlas, a pinnate palm frond and a banana leaf (green half + dead half).
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from panda3d.core import SamplerState, Texture

from ..ui import textures as tx
from .trees import LEAF_ATLAS_CELLS, Mesh, _bezier, leaf_card, leaf_cards, tube

UP = np.array([0.0, 0.0, 1.0])


# ------------------------------------------------------------------ geometry helpers
def leaf_strip(mesh: Mesh, base, direction, length: float, width: float, droop: float,
               u0: float = 0.0, u1: float = 1.0, segs: int = 7, fold: float = 0.12, shape: str = "oblong",
               roll: float = 0.0) -> None:
    """A curved, slightly V-folded leaf ribbon (palm frond or banana blade).

    The blade starts at ``base`` heading along ``direction`` and bends down under
    gravity (``droop`` = drop at the tip as a fraction of the length). UVs run
    u0..u1 across the blade and 0..1 from base to tip.
    """
    d = np.asarray(direction, float)
    d /= np.linalg.norm(d)
    side = np.cross(UP, d)
    if np.linalg.norm(side) < 1e-6:
        side = np.array([1.0, 0, 0])
    side /= np.linalg.norm(side)
    side = side * math.cos(roll) + np.cross(d, side) * math.sin(roll)
    b = np.asarray(base, float)
    P, N, T, U, I = [], [], [], [], []
    ts = np.linspace(0, 1, segs + 1)
    for i, t in enumerate(ts):
        c = b + d * length * t - UP * droop * length * t * t
        if i < segs:
            tang = (d * length - UP * 2 * droop * length * t)
        tang = tang / np.linalg.norm(tang)
        if shape == "oblong":                     # banana: long and even, rounded ends
            w = width * min(1.0, 3.2 * t * (1 - t) + 0.12) ** 0.45
        else:                                     # frond: widest a third of the way out
            w = width * math.sin(math.pi * min(1.0, t ** 0.8)) ** 0.7
        w = max(w, 0.01)
        nrm = np.cross(tang, side)
        if nrm[2] < 0:
            nrm = -nrm
        lift = nrm * fold * w                    # edges sit lower than the midrib: a shallow V
        for k, s in enumerate((-1.0, 0.0, 1.0)):
            P.append(c + side * s * w - (lift if s else 0))
            nn = nrm + side * s * 0.35 + UP * 0.5
            N.append(nn / np.linalg.norm(nn))
            T.append([*side, 1.0])
            U.append((u0 + (s + 1) / 2 * (u1 - u0), t))
        if i < segs:
            r = i * 3
            for a in (0, 1):
                p0, p1, p2, p3 = r + a, r + a + 1, r + a + 4, r + a + 3
                I += [p0, p1, p2, p0, p2, p3]
    mesh.add(np.array(P), np.array(N), np.array(T), np.array(U), np.array(I))


def _crown_cards(rng, leaves: Mesh, center, radius: float, height: float, count: int, size, scale: float) -> None:
    """A domed crown of broadleaf cluster cards (densest on the outside, as real crowns are)."""
    c = np.asarray(center, float)
    u = rng.normal(0, 1, (count, 3))
    u[:, 2] = np.abs(u[:, 2]) * 0.55 + 0.05
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    r = rng.uniform(0.55, 1.0, (count, 1)) ** 0.5
    p = c + u * np.array([radius, radius, height]) * r
    p[:, 2] += rng.uniform(-0.4, 0.3, count) * height
    leaf_cards(leaves, p, rng.uniform(size[0], size[1], count) * scale, u + np.array([0, 0, 0.5]),
               rng.uniform(0, 2 * math.pi, count), rng.integers(0, LEAF_ATLAS_CELLS ** 2, count), curl=-0.22)


def _liana(rng, wood: Mesh, leaves: Mesh, top, length: float, scale: float, leafy: bool = True) -> None:
    """A woody vine hanging from a limb: a thin, gently swaying cord with a few leaf clusters."""
    top = np.asarray(top, float)
    n = 7
    sway = np.array([rng.normal(0, 0.35), rng.normal(0, 0.35), 0]) * scale
    pts = [top + sway * math.sin(i / (n - 1) * math.pi) * 0.8 - UP * length * i / (n - 1) for i in range(n)]
    tube(wood, pts, np.linspace(0.035, 0.018, n) * scale + 0.006, sides=4, bark_tile=1.0)
    if leafy:
        for i in range(1, n):
            if rng.random() < 0.55:
                p = pts[i] + np.array([rng.normal(0, 0.15), rng.normal(0, 0.15), 0])
                leaf_card(leaves, p, rng.uniform(0.45, 0.8) * scale,
                          np.array([rng.normal(0, 1), rng.normal(0, 1), 0.3]), rng.uniform(0, 2 * math.pi),
                          int(rng.integers(0, LEAF_ATLAS_CELLS ** 2)), curl=-0.1)


def _buttresses(rng, wood: Mesh, o, r0: float, scale: float) -> None:
    """Plank buttresses / stilt roots flaring from the trunk base."""
    for k in range(int(rng.integers(3, 6))):
        a = k / 5 * 2 * math.pi + rng.uniform(-0.4, 0.4)
        out = np.array([math.cos(a), math.sin(a), 0])
        h = rng.uniform(1.2, 2.6) * scale
        reach = rng.uniform(1.0, 2.2) * scale
        start = o + out * r0 * 0.6 + UP * h
        end = o + out * (r0 + reach) - UP * 0.15
        ctrl = o + out * (r0 + reach * 0.35) + UP * h * 0.25
        tube(wood, _bezier(start, ctrl, end, 6), np.linspace(r0 * 0.45, 0.06 * scale, 6), sides=6)


# ------------------------------------------------------------------ species
def canopy_tree(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Canopy tree: tall, nearly straight trunk, limbs only near the top, domed crown, lianas."""
    o = np.asarray(origin, float)
    H = rng.uniform(16.0, 24.0) * scale
    r0 = rng.uniform(0.28, 0.5) * scale
    lean = np.array([rng.normal(0, 0.8), rng.normal(0, 0.8), 0]) * scale
    top = o + UP * H * 0.78 + lean
    trunk = _bezier(o, o + UP * H * 0.4 + lean * 0.2, top, 9)
    tube(wood, trunk, np.linspace(r0 * 1.15, r0 * 0.55, 9), sides=10, bark_tile=2.2)
    _buttresses(rng, wood, o, r0, scale)
    crown_c = o + lean * 1.1 + UP * H * 0.92
    R = rng.uniform(5.0, 8.5) * scale
    tips = []
    for k in range(int(rng.integers(4, 7))):
        a = k / 5 * 2 * math.pi + rng.uniform(-0.5, 0.5)
        out = np.array([math.cos(a), math.sin(a), 0])
        end = crown_c + out * R * rng.uniform(0.45, 0.85) + UP * rng.uniform(-0.5, 1.5) * scale
        base = trunk[int(rng.integers(6, 9))]
        pts = _bezier(base, base + out * R * 0.25 + UP * H * 0.12, end, 6)
        tube(wood, pts, np.linspace(r0 * 0.45, 0.06 * scale, 6), sides=6, bark_tile=2.2)
        tips.append(end)
        if rng.random() < 0.8:                          # lianas hang from the limbs
            hang_from = pts[int(rng.integers(2, 6))]
            length = (hang_from[2] - o[2]) * rng.uniform(0.45, 0.95)
            _liana(rng, wood, leaves, hang_from, length, scale, leafy=rng.random() < 0.7)
    for t in tips:
        _crown_cards(rng, leaves, t, R * 0.6, R * 0.38, int(rng.integers(55, 80)), (1.6, 2.8), scale)
    _crown_cards(rng, leaves, crown_c + UP * 0.8 * scale, R * 0.8, R * 0.4, int(rng.integers(50, 80)), (1.6, 2.6), scale)
    # A few epiphyte / sucker clusters lower on the trunk, as on real rainforest trees.
    for _ in range(int(rng.integers(1, 4))):
        p = trunk[int(rng.integers(3, 7))] + np.array([rng.normal(0, r0), rng.normal(0, r0), 0])
        _crown_cards(rng, leaves, p, 0.7 * scale, 0.5 * scale, 8, (0.6, 1.0), scale)


def emergent_tree(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Emergent: a giant (28-38 m) with a broad, flat-topped crown above the canopy."""
    canopy_tree(rng, wood, leaves, origin, scale * rng.uniform(1.45, 1.7))


def understory_tree(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Understory tree: slender, often leaning, leafy from mid-height (reference: young forest trees)."""
    o = np.asarray(origin, float)
    H = rng.uniform(5.0, 10.0) * scale
    r0 = rng.uniform(0.07, 0.16) * scale
    lean = np.array([rng.normal(0, 0.6), rng.normal(0, 0.6), 0]) * scale
    trunk = _bezier(o, o + UP * H * 0.5 + lean * 0.3, o + UP * H + lean, 7)
    tube(wood, trunk, np.linspace(r0, r0 * 0.4, 7), sides=7, bark_tile=1.4)
    for k in range(int(rng.integers(3, 6))):
        base = trunk[int(rng.integers(3, 7))]
        a = rng.uniform(0, 2 * math.pi)
        tip = base + np.array([math.cos(a), math.sin(a), 0]) * rng.uniform(0.8, 2.0) * scale + UP * rng.uniform(0.3, 1.2) * scale
        tube(wood, _bezier(base, (base + tip) / 2 + UP * 0.3 * scale, tip, 4), np.linspace(r0 * 0.4, 0.02, 4), sides=5)
        _crown_cards(rng, leaves, tip, 1.1 * scale, 0.7 * scale, int(rng.integers(10, 18)), (0.8, 1.4), scale)
    _crown_cards(rng, leaves, trunk[-1], 1.5 * scale, 1.0 * scale, int(rng.integers(14, 24)), (0.9, 1.5), scale)


def palm(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Palm: slender ringed trunk, a crown of arching pinnate fronds."""
    o = np.asarray(origin, float)
    H = rng.uniform(4.0, 12.0) * scale
    r0 = rng.uniform(0.11, 0.17) * scale
    bend = np.array([rng.normal(0, 1), rng.normal(0, 1), 0])
    bend = bend / max(np.linalg.norm(bend), 1e-6) * H * rng.uniform(0.04, 0.16)
    trunk = _bezier(o, o + UP * H * 0.5 + bend * 0.2, o + UP * H + bend, 8)
    tube(wood, trunk, np.linspace(r0 * 1.1, r0 * 0.8, 8), sides=8, bark_tile=0.9)
    top = trunk[-1]
    n = int(rng.integers(10, 16))
    for k in range(n):
        a = k / n * 2 * math.pi + rng.uniform(-0.2, 0.2)
        elev = rng.uniform(-0.15, 0.85)
        d = np.array([math.cos(a), math.sin(a), elev])
        L = rng.uniform(2.4, 3.8) * scale
        leaf_strip(leaves, top, d, L, rng.uniform(0.75, 1.0) * scale, droop=rng.uniform(0.35, 0.75),
                   segs=8, fold=0.25, shape="frond")


def banana(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Banana (Musa): a green pseudostem with 7-11 huge paddle leaves and 1-3 dead ones hanging."""
    o = np.asarray(origin, float)
    H = rng.uniform(2.2, 4.0) * scale
    r0 = rng.uniform(0.12, 0.18) * scale
    lean = np.array([rng.normal(0, 0.2), rng.normal(0, 0.2), 0]) * scale
    stem = _bezier(o, o + UP * H * 0.5, o + UP * H + lean, 6)
    tube(wood, stem, np.linspace(r0 * 1.15, r0 * 0.7, 6), sides=8, bark_tile=1.2)
    top = stem[-1]
    n = int(rng.integers(7, 12))
    for k in range(n):
        a = k * 2.4 + rng.uniform(-0.3, 0.3)            # spiral phyllotaxis
        young = k / n
        elev = 1.4 - young * 1.6 + rng.uniform(-0.15, 0.15)
        d = np.array([math.cos(a), math.sin(a), elev])
        L = rng.uniform(1.6, 2.6) * scale
        leaf_strip(leaves, top + UP * rng.uniform(-0.2, 0.2) * scale, d, L, rng.uniform(0.3, 0.45) * scale,
                   droop=rng.uniform(0.15, 0.4) + young * 0.25, u0=0.0, u1=0.5, segs=8, fold=0.08,
                   roll=rng.uniform(-0.25, 0.25))
    for _ in range(int(rng.integers(1, 4))):            # dead leaves hanging down the stem
        a = rng.uniform(0, 2 * math.pi)
        d = np.array([math.cos(a) * 0.35, math.sin(a) * 0.35, -1.0])
        leaf_strip(leaves, top - UP * rng.uniform(0.1, 0.5) * scale, d, rng.uniform(1.2, 1.9) * scale,
                   rng.uniform(0.2, 0.3) * scale, droop=0.05, u0=0.5, u1=1.0, segs=5, fold=0.2)


SPECIES = {"canopy_tree": canopy_tree, "emergent_tree": emergent_tree, "understory_tree": understory_tree,
           "palm": palm, "banana": banana}


# ------------------------------------------------------------------ textures
def _leaf_polygon(cx, cy, length, width, angle, n=14):
    """Outline of an ovate, pointed tropical leaf."""
    pts = []
    for i in range(n + 1):
        t = i / n
        w = width * math.sin(math.pi * t) ** 0.8 * (1.0 - 0.25 * t)
        pts.append((t * length, w))
    pts += [(t * length, -w) for (t, w) in [(p[0] / length, p[1]) for p in reversed(pts)]]
    ca, sa = math.cos(angle), math.sin(angle)
    return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for (x, y) in pts]


def broadleaf_atlas(size: int = 1024, seed: int = 11) -> Texture:
    """2x2 atlas of tropical broadleaf clusters: glossy ovate leaves with midribs on twigs."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGBA", (size, size), (40, 70, 28, 0))
    d = ImageDraw.Draw(img)
    cell = size // LEAF_ATLAS_CELLS
    greens = [(46, 86, 30), (62, 104, 34), (82, 120, 40), (38, 72, 30), (96, 132, 46)]
    for cy in range(LEAF_ATLAS_CELLS):
        for cx in range(LEAF_ATLAS_CELLS):
            ox, oy = cx * cell, cy * cell
            hub = (ox + cell * 0.5, oy + cell * 0.5)
            twigs = int(rng.integers(6, 9))
            for t in range(twigs):
                a = t / twigs * 2 * math.pi + rng.uniform(-0.3, 0.3)
                tl = cell * rng.uniform(0.24, 0.36)
                end = (hub[0] + math.cos(a) * tl, hub[1] + math.sin(a) * tl)
                d.line((hub, end), fill=(70, 60, 40, 255), width=3)
                for j in range(int(rng.integers(8, 13))):
                    f = rng.uniform(0.15, 1.0)
                    base = (hub[0] + math.cos(a) * tl * f, hub[1] + math.sin(a) * tl * f)
                    la = a + rng.choice([-1, 1]) * rng.uniform(0.4, 1.1)
                    L = cell * rng.uniform(0.14, 0.24)
                    poly = _leaf_polygon(base[0], base[1], L, L * rng.uniform(0.22, 0.32), la)
                    if any(not (ox + 3 < x < ox + cell - 3 and oy + 3 < y < oy + cell - 3) for x, y in poly):
                        continue
                    g = greens[int(rng.integers(0, len(greens)))]
                    k = rng.uniform(0.8, 1.15)
                    d.polygon(poly, fill=(int(g[0] * k), int(g[1] * k), int(g[2] * k), 255))
                    tip = (base[0] + math.cos(la) * L * 0.92, base[1] + math.sin(la) * L * 0.92)
                    d.line((base, tip), fill=(min(255, int(g[0] * 1.5)), min(255, int(g[1] * 1.35)),
                                              int(g[2] * 1.2), 255), width=2)
    img = img.filter(ImageFilter.SMOOTH)
    t = tx.pil_to_texture(img, "broadleaf-atlas", mipmap=True)
    t.setFormat(Texture.F_srgb_alpha)
    t.setWrapU(SamplerState.WM_clamp)
    t.setWrapV(SamplerState.WM_clamp)
    return t


def frond_texture(w: int = 256, h: int = 1024, seed: int = 5) -> Texture:
    """Pinnate palm frond: a rachis down the middle with narrow leaflets angled toward the tip."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGBA", (w, h), (50, 80, 30, 0))
    d = ImageDraw.Draw(img)
    cx = w / 2
    for i in range(90):
        v = 0.04 + i / 90 * 0.94                       # along the frond (0 = base at the top of the image)
        y = v * h
        span = (w / 2 - 4) * math.sin(math.pi * min(1.0, v ** 0.8)) ** 0.7
        for side in (-1, 1):
            L = span * rng.uniform(0.85, 1.0)
            ang = math.radians(rng.uniform(28, 40))
            ex, ey = cx + side * L * math.cos(ang), y + L * math.sin(ang) * 0.9
            g = (int(rng.uniform(44, 70)), int(rng.uniform(84, 116)), int(rng.uniform(28, 42)))
            d.polygon([(cx, y - 4), (ex - side * 3, ey - 4), (ex, ey), (cx, y + 13)], fill=g + (255,))
            d.line(((cx, y + 2), (ex, ey)), fill=(min(255, g[0] + 30), min(255, g[1] + 30), g[2] + 10, 255), width=1)
    d.line(((cx, 0), (cx, h)), fill=(96, 110, 52, 255), width=5)
    img = img.filter(ImageFilter.SMOOTH)
    t = tx.pil_to_texture(img, "palm-frond", mipmap=True)
    t.setFormat(Texture.F_srgb_alpha)
    t.setWrapU(SamplerState.WM_clamp)
    t.setWrapV(SamplerState.WM_clamp)
    return t


def banana_texture(w: int = 512, h: int = 1024, seed: int = 8) -> Texture:
    """Banana leaf: left half a living blade, right half a dead brown one. Both have a pale midrib,
    fine diagonal veins and the characteristic wind tears running from the edge toward the midrib."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    half = w // 2
    for part, (col, vein) in enumerate((((72, 124, 40), (120, 160, 70)), ((122, 92, 52), (150, 118, 74)))):
        ox = part * half
        lay = Image.new("RGBA", (half, h), col + (255,))
        d = ImageDraw.Draw(lay)
        mid = half / 2
        for y in range(0, h, 9):                       # parallel lateral veins
            for s in (-1, 1):
                d.line(((mid, y), (mid + s * mid, y + 26)), fill=vein + (255,), width=1)
        d.rectangle((mid - 5, 0, mid + 5, h), fill=(170, 186, 120, 255) if part == 0 else (176, 146, 96, 255))
        arr = np.array(lay).astype(float)
        yy = np.arange(h)[:, None] / h
        xx = np.abs(np.arange(half)[None, :] - mid) / mid
        shade = 0.85 + 0.25 * np.sin(yy * 9 + rng.uniform(0, 6)) * 0.3 + 0.12 * (1 - xx)
        arr[..., :3] *= shade[..., None]
        if part == 1:                                  # dead leaves are blotchy
            blot = Image.fromarray((rng.uniform(0.7, 1.15, (h // 48 + 2, half // 48 + 2)) * 200).astype(np.uint8), "L")
            blot = np.asarray(blot.resize((half, h), Image.BICUBIC), float) / 200
            arr[..., :3] *= blot[..., None]
        # Wind tears: transparent slits from the edge to near the midrib.
        alpha = np.full((h, half), 255.0)
        n_tears = 18 if part == 0 else 30
        for _ in range(n_tears):
            y0 = rng.uniform(0.08, 0.95) * h
            s = rng.choice([-1, 1])
            depth = rng.uniform(0.5, 0.95) * mid
            slope = rng.uniform(0.15, 0.45)
            xs = np.arange(half)
            dist_edge = mid - np.abs(xs - mid)
            on = (np.sign(xs - mid) == s) & (dist_edge < depth)
            yl = y0 - (depth - dist_edge) * slope
            for x in np.flatnonzero(on):
                gap = 2 + (depth - dist_edge[x]) / depth * rng.uniform(5, 11)   # wider at the edge
                a, b = int(yl[x] - gap / 2), int(yl[x] + gap / 2) + 1
                alpha[max(0, a):max(0, b), x] = 0
        alpha[:, :2] = 0
        alpha[:, -2:] = 0
        arr[..., 3] = alpha
        img.paste(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA"), (ox, 0))
    t = tx.pil_to_texture(img, "banana-leaf", mipmap=True)
    t.setFormat(Texture.F_srgb_alpha)
    t.setWrapU(SamplerState.WM_clamp)
    t.setWrapV(SamplerState.WM_clamp)
    return t


#: Leaf texture used for each species' leaf mesh.
LEAF_TEXTURES = {"canopy_tree": broadleaf_atlas, "emergent_tree": broadleaf_atlas,
                 "understory_tree": broadleaf_atlas, "palm": frond_texture, "banana": banana_texture}

#: Bark style for each species (see trees.BARK_STYLES).
BARK = {"canopy_tree": "rainforest", "emergent_tree": "rainforest", "understory_tree": "rainforest_young",
        "palm": "palm", "banana": "banana"}
