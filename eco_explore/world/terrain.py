"""Heightfield terrain generated from fractal value noise (NumPy).

The terrain extends beyond the simulated area so the world never visibly ends;
river beds, waterholes and coastlines are carved using the same water layout
functions the simulation uses.
"""

from __future__ import annotations

import numpy as np

from ..simulation.layout import water_depth_hint
from .geometry import fast_mesh


def value_noise(x: np.ndarray, y: np.ndarray, freq: float, seed: int) -> np.ndarray:
    """Smooth 2D value noise in [-1, 1]."""
    rng = np.random.default_rng(seed)
    size = 256
    lattice = rng.uniform(-1, 1, (size, size))
    fx, fy = x * freq, y * freq
    x0, y0 = np.floor(fx).astype(int), np.floor(fy).astype(int)
    tx, ty = fx - x0, fy - y0
    tx = tx * tx * (3 - 2 * tx)
    ty = ty * ty * (3 - 2 * ty)
    x0 %= size
    y0 %= size
    x1, y1 = (x0 + 1) % size, (y0 + 1) % size
    a = lattice[x0, y0] * (1 - tx) + lattice[x1, y0] * tx
    b = lattice[x0, y1] * (1 - tx) + lattice[x1, y1] * tx
    return a * (1 - ty) + b * ty


def fbm(x, y, freq: float, octaves: int = 5, seed: int = 0, gain: float = 0.5) -> np.ndarray:
    total = np.zeros_like(x, dtype=float)
    amp, f, norm = 1.0, freq, 0.0
    for o in range(octaves):
        total += amp * value_noise(x, y, f, seed + o * 31)
        norm += amp
        amp *= gain
        f *= 2.03
    return total / norm


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


class Terrain:
    def __init__(self, eco, resolution: int = 150, margin: float = 70.0, seed: int = 11) -> None:
        vis = eco.visual
        self.eco = eco
        self.half = eco.world_size / 2 + margin
        self.res = resolution
        self.water_level = float(vis.get("water_level", -0.6))
        self.underwater = bool(vis.get("underwater", False))
        n = resolution + 1
        lin = np.linspace(-self.half, self.half, n)
        self.xs, self.ys = np.meshgrid(lin, lin, indexing="xy")      # shape (n, n), [row=y, col=x]
        H = float(vis.get("terrain_height", 3.0))
        sc = float(vis.get("terrain_scale", 0.03))
        base = fbm(self.xs + 500, self.ys + 500, sc, 5, seed)
        detail = fbm(self.xs, self.ys, sc * 4, 3, seed + 7)
        h = base * H + detail * H * 0.18

        # Raise the far margin into gentle hills/dunes to frame the view.
        dist = np.maximum(np.abs(self.xs), np.abs(self.ys))
        edge = smoothstep(eco.world_size / 2, self.half, dist)
        h += edge * H * (1.6 + 0.8 * fbm(self.xs, self.ys, sc * 2, 3, seed + 3))

        spec = eco.water
        depth_hint = None
        if spec and spec.get("type") != "all":
            depth_hint = np.vectorize(lambda x, y: water_depth_hint(spec, x, y))(self.xs, self.ys)

        # Large-scale relief: long rolling rises and shallow valleys (hundreds of metres across), so the
        # land has real elevation and a skyline instead of one flat plain. It fades out towards water, so
        # shores, rivers and waterholes stay where the simulation expects them.
        relief = float(vis.get("relief", 0.0))
        if relief:
            rs = float(vis.get("relief_scale", 0.007))
            big = fbm(self.xs + 900, self.ys - 400, rs, 3, seed + 17)
            ridge = 1.0 - np.abs(fbm(self.xs - 300, self.ys + 700, rs * 1.7, 3, seed + 23)) * 2.0
            shape = big * 0.75 + np.clip(ridge, 0, 1) ** 2 * float(vis.get("relief_ridges", 0.35))
            shape = shape - shape.min() * 0.35                       # mostly rises, a few dips
            near = 1.0 if depth_hint is None else smoothstep(1.0, float(vis.get("relief_shore", 26.0)), -depth_hint)
            h += shape * relief * near

        # Carve water.
        if spec and spec.get("type") != "all" and not vis.get("underwater", False):
            # The layout (sea, river, waterholes) is the only water - it is also what the simulation knows.
            # Lift dry hollows above the shore band (smooth max) so low ground elsewhere is neither a stray
            # puddle (dark pools animals walked straight through) nor left bare of plants as "shore".
            floor = self.water_level + 0.45
            h = 0.5 * (h + floor + np.sqrt((h - floor) ** 2 + 0.3 ** 2))
        if spec and spec.get("type") != "all":
            d = depth_hint
            t = smoothstep(-4.0, 1.5, d)
            bed = self.water_level - 1.4 - np.clip(d, 0, 4) * 0.25
            h = h * (1 - t) + bed * t
            self.water_mask = t
        else:
            self.water_mask = np.zeros_like(h)
        if self.underwater:
            # Reef: gentle sandy basin with coral mounds.
            mounds = np.clip(fbm(self.xs, self.ys, 0.06, 3, seed + 9), 0, None) * H * 0.9
            h = h * 0.5 + mounds - 1.0
            # Reef framework: broad terraces that step up from sandy channels (spur and groove), so the
            # reef has layers and depth instead of one level seabed.
            terr = float(vis.get("reef_terraces", 0.0))
            if terr:
                f = fbm(self.xs + 200, self.ys + 100, 0.014, 3, seed + 41) * 0.5 + 0.5
                steps = smoothstep(0.50, 0.56, f) + smoothstep(0.62, 0.67, f) * 0.8 + smoothstep(0.72, 0.76, f) * 0.6
                h = h + steps * terr
        self.h = h
        self.seed = seed

    # ---------------------------------------------------------------- query
    def height_at(self, x: float, y: float) -> float:
        fx = (x + self.half) / (2 * self.half) * self.res
        fy = (y + self.half) / (2 * self.half) * self.res
        fx = min(max(fx, 0), self.res - 1e-6)
        fy = min(max(fy, 0), self.res - 1e-6)
        i, j = int(fx), int(fy)
        tx, ty = fx - i, fy - j
        h = self.h
        a = h[j, i] * (1 - tx) + h[j, i + 1] * tx
        b = h[j + 1, i] * (1 - tx) + h[j + 1, i + 1] * tx
        return float(a * (1 - ty) + b * ty)

    def heights_at(self, xs, ys):
        """Vectorised :meth:`height_at` for arrays of positions (bilinear, clamped to the map)."""
        xs = np.asarray(xs, np.float64)
        ys = np.asarray(ys, np.float64)
        fx = np.clip((xs + self.half) / (2 * self.half) * self.res, 0, self.res - 1e-6)
        fy = np.clip((ys + self.half) / (2 * self.half) * self.res, 0, self.res - 1e-6)
        i, j = fx.astype(int), fy.astype(int)
        tx, ty = fx - i, fy - j
        h = self.h
        a = h[j, i] * (1 - tx) + h[j, i + 1] * tx
        b = h[j + 1, i] * (1 - tx) + h[j + 1, i + 1] * tx
        return a * (1 - ty) + b * ty

    def is_wet(self, x: float, y: float) -> bool:
        return self.height_at(x, y) < self.water_level + 0.15 and not self.underwater

    # ---------------------------------------------------------------- build
    def build(self):
        vis = self.eco.visual
        h = self.h
        n = self.res + 1
        # Normals from central differences.
        step = 2 * self.half / self.res
        gy, gx = np.gradient(h, step)
        nrm = np.stack([-gx, -gy, np.ones_like(h)], -1)
        nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
        slope = 1 - nrm[..., 2]

        g = [np.array(c, float) for c in vis.get("ground", [[0.3, 0.3, 0.2]] * 3)]
        lo, mid, hi = (g + g * 3)[:3]
        hn = (h - h.min()) / max(1e-6, (h.max() - h.min()))
        var = fbm(self.xs, self.ys, 0.09, 3, self.seed + 5) * 0.5 + 0.5
        col = lo[None, None, :] * (1 - var[..., None]) + mid[None, None, :] * var[..., None]
        col = col * (1 - hn[..., None] * 0.6) + hi[None, None, :] * hn[..., None] * 0.6
        col *= (1 - np.clip(slope * 2.2, 0, 0.5))[..., None]                   # darker on slopes
        snow = float(vis.get("snow", 0.0))
        snow_amt = np.zeros_like(h)
        if snow:
            snow_amt = smoothstep(1 - snow - 0.1, 1 - snow + 0.15, var * 0.6 + hn * 0.6) * (1 - np.clip(slope * 4, 0, 1))
            col = col * (1 - snow_amt[..., None]) + np.array([0.90, 0.93, 0.96])[None, None, :] * snow_amt[..., None]
        if not self.underwater:
            wet = smoothstep(self.water_level + 1.2, self.water_level - 0.2, h)
            col = col * (1 - wet[..., None] * 0.45)
        col = np.clip(col, 0, 1)

        pos = np.stack([self.xs, self.ys, h], -1).reshape(-1, 3)
        # Alpha keeps (1 - snow cover): the realistic shader can lay snow over a ground texture with it.
        colors = np.concatenate([col.reshape(-1, 3), (1.0 - snow_amt).reshape(-1, 1)], 1)
        uvs = np.stack([self.xs / 8.0, self.ys / 8.0], -1).reshape(-1, 2)
        idx = np.arange(n * n).reshape(n, n)
        a = idx[:-1, :-1].ravel()
        b = idx[:-1, 1:].ravel()
        c = idx[1:, :-1].ravel()
        d = idx[1:, 1:].ravel()
        tris = np.concatenate([np.stack([a, b, d], 1), np.stack([a, d, c], 1)])
        return fast_mesh("terrain", pos, nrm.reshape(-1, 3), colors, uvs, tris)

    def random_points(self, count: int, rng: np.random.Generator, land: bool = True, inner: float | None = None,
                      avoid_center: float = 0.0):
        """Random (x, y) positions on land (or anywhere if land=False)."""
        out = []
        lim = inner if inner is not None else self.half - 4
        tries = 0
        while len(out) < count and tries < count * 30:
            tries += 1
            x, y = rng.uniform(-lim, lim, 2)
            if avoid_center and x * x + y * y < avoid_center ** 2:
                continue
            if land and not self.underwater and self.height_at(x, y) < self.water_level + 0.35:
                continue
            out.append((float(x), float(y)))
        return out
