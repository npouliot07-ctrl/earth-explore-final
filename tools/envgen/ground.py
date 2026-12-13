"""Seamlessly tiling ground surfaces, synthesised in numpy (no Blender needed).

    python tools/envgen/ground.py [arctic_tundra_ground ...]

Every layer is built from *periodic* noise (random spectra shaped and inverse-FFT'd, and cell noise on a
wrapped grid), so the textures tile with no seams. Each surface writes base colour, a normal map
derived from its height field, and ORM (roughness in G) to ``assets/env/<id>/`` with an asset.json of
type "surface" - usable as ``"ground"`` in ``scan_dressing.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "env"
N = 1024


def spectral(rng, n=N, beta=2.0, lo=2.0, hi=None) -> np.ndarray:
    """Periodic fractal noise in [0, 1]: power spectrum ~ 1/f^beta between frequencies lo..hi."""
    f = np.fft.fftfreq(n) * n
    fx, fy = np.meshgrid(f, f)
    r = np.hypot(fx, fy)
    amp = np.where(r >= lo, 1.0 / np.maximum(r, 1e-6) ** (beta / 2), 0.0)
    if hi:
        amp *= np.exp(-(r / hi) ** 2)
    ph = rng.normal(size=(n, n)) + 1j * rng.normal(size=(n, n))
    z = np.real(np.fft.ifft2(amp * ph))
    z -= z.min()
    return z / max(z.max(), 1e-9)


def cells(rng, count: int, n=N):
    """Wrapped Worley noise: (distance to nearest point, distance to edge, cell id), periodic."""
    pts = rng.uniform(0, n, (count, 2))
    ys, xs = np.mgrid[0:n, 0:n].astype(np.float32)
    d1 = np.full((n, n), 1e9, np.float32)
    d2 = np.full((n, n), 1e9, np.float32)
    idx = np.zeros((n, n), np.int32)
    for k, (px, py) in enumerate(pts):
        dx = np.abs(xs - px)
        dx = np.minimum(dx, n - dx)
        dy = np.abs(ys - py)
        dy = np.minimum(dy, n - dy)
        d = np.sqrt(dx * dx + dy * dy)
        closer = d < d1
        d2 = np.where(closer, d1, np.minimum(d2, d))
        idx = np.where(closer, k, idx)
        d1 = np.where(closer, d, d1)
    return d1, d2 - d1, idx


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def normal_from_height(h, strength) -> np.ndarray:
    gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5 * strength
    gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5 * strength
    n = np.stack([-gx, gy, np.ones_like(h)], -1)      # image rows run down: flip y for OpenGL (+Y up)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n * 0.5 + 0.5


def write(asset_id, name, base, height, rough, strength, tile_m):
    folder = OUT / asset_id
    folder.mkdir(parents=True, exist_ok=True)
    Image.fromarray((np.clip(base, 0, 1) ** (1 / 2.2) * 255 + 0.5).astype(np.uint8)).save(folder / "base.jpg", quality=90)
    Image.fromarray((normal_from_height(height, strength) * 255 + 0.5).astype(np.uint8)).save(folder / "normal.jpg", quality=92)
    orm = np.stack([np.ones_like(rough), rough, np.zeros_like(rough)], -1)
    Image.fromarray((orm * 255 + 0.5).astype(np.uint8)).save(folder / "orm.jpg", quality=90)
    info = {"id": asset_id, "name": name, "type": "surface",
            "source": "Generated for EARTH EXPLORE by tools/envgen/ground.py (procedural) - original, licence-free",
            "maps": {"base": "base.jpg", "normal": "normal.jpg", "orm": "orm.jpg"}, "tile_m": tile_m, "lods": []}
    (folder / "asset.json").write_text(json.dumps(info, indent=2) + "\n")
    print("ground:", asset_id)


def lerp(a, b, t):
    return a + (np.asarray(b) - a) * t[..., None]


def arctic_tundra_ground(seed=7):
    """Arctic tundra in late summer: moss and crowberry carpet, pale reindeer lichen, frost-sorted gravel
    and stones, wet dark hollows and lingering snow (in linear colour)."""
    rng = np.random.default_rng(seed)
    macro = spectral(rng, beta=2.4, lo=1, hi=40)
    mid = spectral(rng, beta=1.6, lo=6, hi=200)
    fine = spectral(rng, beta=1.0, lo=40)
    d1, edge, idx = cells(rng, 90)                     # stones
    stone_h = np.clip(1 - d1 / 30, 0, 1) ** 0.35
    stone_id = rng.uniform(0, 1, 90)[idx]
    stone_on = (stone_id < 0.45) & (stone_h > 0.05)
    gravel_d, _, gidx = cells(rng, 3000)
    gravel = np.clip(1 - gravel_d / 8, 0, 1) ** 0.45
    gtone = rng.uniform(0, 1, 3000)[gidx]
    # Height field: hummocky moss, gravel, stones.
    hummock = smooth(0.3, 0.8, macro * 0.7 + mid * 0.3)
    height = hummock * 0.5 + mid * 0.25 + fine * 0.1
    gravel_zone = smooth(0.32, 0.18, hummock)           # gravel/stones collect in the low frost-sorted cracks
    height = height + gravel * 0.12 * gravel_zone + np.where(stone_on, stone_h * 0.5, 0) * gravel_zone
    # Colours (linear).
    moss = lerp(np.array([0.045, 0.055, 0.020]), [0.13, 0.13, 0.045], mid)
    crow = np.array([0.03, 0.04, 0.018])
    col = lerp(moss, crow, smooth(0.55, 0.75, fine) * 0.6)
    lichen = smooth(0.58, 0.66, mid * 0.75 + macro * 0.25) * smooth(0.3, 0.5, fine)
    col = lerp(col, np.array([0.42, 0.42, 0.33]), lichen * 0.85)     # Cladonia (reindeer lichen)
    autumn = smooth(0.62, 0.8, spectral(rng, beta=2.0, lo=3, hi=60))
    col = lerp(col, np.array([0.20, 0.05, 0.02]), autumn * 0.6 * (1 - lichen))
    grav_col = lerp(np.array([0.05, 0.048, 0.045]), [0.16, 0.15, 0.14], gravel * (0.5 + 0.5 * gtone))
    col = lerp(col, grav_col, gravel_zone * 0.85)
    stone_col = lerp(np.array([0.09, 0.09, 0.09]), [0.22, 0.21, 0.20], np.clip(stone_id * 2.2, 0, 1))
    stone_col = stone_col * (0.75 + 0.25 * stone_h)[..., None]
    col = np.where((stone_on & (gravel_zone > 0.3) & (stone_h > 0.08))[..., None], stone_col, col)
    wet = smooth(0.18, 0.05, macro)
    col = col * (1 - 0.45 * wet)[..., None]
    snow = smooth(0.12, 0.04, macro + 0.08 * fine)
    col = lerp(col, np.array([0.80, 0.84, 0.90]), snow)
    height = height * (1 - snow) + snow * 0.25
    rough = np.clip(0.92 - 0.45 * wet - 0.25 * snow + 0.05 * fine, 0.3, 1)
    # Contact shadow in creases.
    ao = 1 - np.clip((np.roll(height, 3, 0) + np.roll(height, -3, 0) + np.roll(height, 3, 1) + np.roll(height, -3, 1)) / 4
                     - height, 0, 0.1) * 5
    col = col * ao[..., None]
    write("arctic_tundra_ground", "Arctic tundra ground", col, height, rough, 6.0, 3.2)


def _stamp_leaf(col, hgt, rng, cx, cy, length, width, angle, colour, n=N):
    """Draw one fallen leaf (pointed ellipse, midrib, slight curl) into wrapped colour/height buffers."""
    r = int(length / 2) + 2
    ys, xs = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
    ca, sa = np.cos(angle), np.sin(angle)
    u = (xs * ca + ys * sa) / (length / 2)            # along the leaf, -1..1
    v = (-xs * sa + ys * ca) / (width / 2)
    half = np.clip(1 - u * u, 0, 1) ** 0.75 * (1 - 0.25 * u)  # pointed tip, rounder base
    inside = np.abs(v) < half
    if not inside.any():
        return
    curl = 0.6 + 0.4 * (v / np.maximum(half, 1e-3)) ** 2  # edges curl up
    h_leaf = 0.55 + 0.25 * curl + rng.uniform(0, 0.25)
    shade = 1.0 - 0.35 * np.exp(-(v / 0.07) ** 2) * (np.abs(u) < 0.95)   # midrib
    shade = shade * (1 - 0.12 * np.abs(np.sin(u * 9 + v * 4)) * (np.abs(v) > 0.15))  # side veins
    rim = np.clip((half - np.abs(v)) / 0.25, 0, 1)
    tone = colour[None, None, :] * (shade * (0.75 + 0.25 * rim))[..., None]
    rows = (np.arange(-r, r + 1) + int(cy)) % n
    cols = (np.arange(-r, r + 1) + int(cx)) % n
    sub_h = hgt[np.ix_(rows, cols)]
    sub_c = col[np.ix_(rows, cols)]
    new_h = np.where(inside, h_leaf + sub_h * 0.15, sub_h)
    on_top = inside & (new_h >= sub_h - 0.05)
    sub_c[on_top] = tone[on_top]
    sub_h[on_top] = new_h[on_top]
    col[np.ix_(rows, cols)] = sub_c
    hgt[np.ix_(rows, cols)] = sub_h


def amazon_leaf_litter(seed=11):
    """Rainforest floor: dark humus covered by layers of fallen leaves (browns, ochres, reddish and a few
    fresh green or yellow ones), twigs and seeds, with damp darker hollows (linear colour)."""
    rng = np.random.default_rng(seed)
    macro = spectral(rng, beta=2.2, lo=1, hi=30)
    fine = spectral(rng, beta=1.0, lo=30)
    col = np.zeros((N, N, 3))
    col[:] = np.array([0.035, 0.025, 0.016])
    col *= (0.7 + 0.6 * fine)[..., None]
    hgt = fine * 0.15
    palette = np.array([[0.20, 0.10, 0.04], [0.28, 0.15, 0.06], [0.14, 0.07, 0.03], [0.32, 0.20, 0.08],
                        [0.22, 0.08, 0.04], [0.40, 0.28, 0.10], [0.10, 0.06, 0.03], [0.16, 0.18, 0.05]])
    weights = np.array([0.2, 0.2, 0.18, 0.12, 0.1, 0.06, 0.1, 0.04])
    for i in range(2600):
        cx, cy = rng.uniform(0, N, 2)
        if macro[int(cy) % N, int(cx) % N] < 0.25 and rng.random() < 0.6:
            continue                                     # damp hollows have fewer leaves
        L = rng.uniform(26, 70) * (1.6 if rng.random() < 0.08 else 1.0)
        c = palette[rng.choice(len(palette), p=weights)] * rng.uniform(0.75, 1.2)
        _stamp_leaf(col, hgt, rng, cx, cy, L, L * rng.uniform(0.3, 0.55), rng.uniform(0, np.pi), c)
    for i in range(90):                                  # twigs
        x0, y0 = rng.uniform(0, N, 2)
        a, L = rng.uniform(0, np.pi), rng.uniform(40, 160)
        for t in np.linspace(0, 1, int(L)):
            x, y = int(x0 + np.cos(a) * L * t) % N, int(y0 + np.sin(a) * L * t) % N
            rr = 2
            col[(y - rr) % N:(y - rr) % N + 2 * rr, (x - rr) % N:(x - rr) % N + 2 * rr] = np.array([0.07, 0.045, 0.025])
            hgt[(y - rr) % N:(y - rr) % N + 2 * rr, (x - rr) % N:(x - rr) % N + 2 * rr] = 1.0
    wet = smooth(0.3, 0.1, macro)
    col = col * (1 - 0.4 * wet)[..., None]
    rough = np.clip(0.85 - 0.4 * wet - 0.1 * (hgt > 0.5), 0.3, 1)
    ao = 1 - np.clip((np.roll(hgt, 4, 0) + np.roll(hgt, -4, 0) + np.roll(hgt, 4, 1) + np.roll(hgt, -4, 1)) / 4
                     - hgt, 0, 0.3) * 2.0
    col = col * ao[..., None]
    write("amazon_leaf_litter", "Rainforest leaf litter", col, hgt, rough, 5.0, 2.2)


SURFACES = {"arctic_tundra_ground": arctic_tundra_ground, "amazon_leaf_litter": amazon_leaf_litter}

if __name__ == "__main__":
    for k in sys.argv[1:] or list(SURFACES):
        SURFACES[k]()
