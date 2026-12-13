"""Procedural plants, corals, rocks and ice.

Each plant type has a builder that produces one randomised variant as a
``MeshBuilder``. A handful of variants per type are generated, then hundreds of
instances are scattered and merged into a single mesh with NumPy (one draw call
per type), which keeps even dense rainforest fast.
"""

from __future__ import annotations

import math

import numpy as np

from .geometry import MeshBuilder, fast_mesh, hpr_matrix


def _jit(c, rng, amt=0.08):
    return tuple(max(0.0, min(1.0, v * (1 + rng.uniform(-amt, amt)))) for v in c[:3]) + (1.0,)


# ------------------------------------------------------------------ builders
def rainforest_tree(rng) -> MeshBuilder:
    m = MeshBuilder("rf_tree")
    h = rng.uniform(11, 17)
    bark = _jit((0.30, 0.25, 0.19), rng)
    m.cylinder(rng.uniform(0.35, 0.55), 0.22, h, bark, cols=7, rows=3,
               bend=(rng.uniform(-1, 1), rng.uniform(-1, 1)))
    # Buttress roots.
    for k in range(4):
        a = k * 90 + rng.uniform(-20, 20)
        m.box((0.12, 1.4, 1.6), bark, hpr_matrix(a, 0, 0, pos=(0, 0, 0.6)), center=(0, 0.55, 0))
    greens = [(0.13, 0.27, 0.10), (0.17, 0.33, 0.12), (0.10, 0.22, 0.09), (0.20, 0.30, 0.10)]
    for k in range(rng.integers(5, 9)):
        r = rng.uniform(2.0, 3.4)
        ang = rng.uniform(0, math.tau)
        d = rng.uniform(0.5, 2.6)
        pos = (math.cos(ang) * d, math.sin(ang) * d, h - rng.uniform(0.5, 2.6))
        col = _jit(greens[rng.integers(0, len(greens))], rng, 0.15)
        m.ellipsoid((r, r, r * 0.55), col, hpr_matrix(rng.uniform(0, 360), pos=pos), rows=5, cols=8,
                    noise=0.18, seed=int(rng.integers(1 << 30)))
    return m


def emergent_tree(rng) -> MeshBuilder:
    m = MeshBuilder("emergent")
    h = rng.uniform(22, 28)
    bark = _jit((0.40, 0.36, 0.30), rng)
    m.cylinder(0.8, 0.35, h, bark, cols=8, rows=4)
    for k in range(6):
        a = k * 60 + rng.uniform(-15, 15)
        m.box((0.18, 2.4, 2.6), bark, hpr_matrix(a, 0, 0, pos=(0, 0, 1.0)), center=(0, 1.0, 0))
    for k in range(7):
        ang = rng.uniform(0, math.tau)
        d = rng.uniform(1.5, 4.5)
        pos = (math.cos(ang) * d, math.sin(ang) * d, h - rng.uniform(-0.5, 1.5))
        r = rng.uniform(2.6, 4.2)
        m.ellipsoid((r, r, r * 0.45), _jit((0.18, 0.31, 0.13), rng, 0.15), hpr_matrix(pos=pos), rows=5, cols=8,
                    noise=0.2, seed=int(rng.integers(1 << 30)))
    return m


def palm(rng) -> MeshBuilder:
    m = MeshBuilder("palm")
    h = rng.uniform(6, 10)
    lean = (rng.uniform(-1.6, 1.6), rng.uniform(-1.6, 1.6))
    m.cylinder(0.22, 0.16, h, _jit((0.42, 0.36, 0.26), rng), cols=6, rows=4, bend=lean)
    top = (lean[0], lean[1], h)
    for k in range(rng.integers(9, 13)):
        a = k / 11 * 360 + rng.uniform(-10, 10)
        length = rng.uniform(3.0, 4.2)
        droop = rng.uniform(20, 45)
        col = _jit((0.16, 0.34, 0.12), rng, 0.15)
        mat = hpr_matrix(a, -droop, 0, pos=top)
        # A frond: a long tapered blade made of two quads (bent).
        w = 0.55
        p0, p1, p2 = (0, 0, 0), (0, length * 0.55, 0.25), (0, length, -0.4)
        m.quad([(-0.05, 0, 0), (0.05, 0, 0), (w, p1[1], p1[2]), (-w, p1[1], p1[2])], col, mat)
        m.quad([(-w, p1[1], p1[2]), (w, p1[1], p1[2]), (0.05, p2[1], p2[2]), (-0.05, p2[1], p2[2])], col, mat)
    return m


def fern(rng) -> MeshBuilder:
    m = MeshBuilder("fern")
    n = rng.integers(6, 10)
    for k in range(n):
        a = k / n * 360 + rng.uniform(-15, 15)
        L = rng.uniform(0.9, 1.6)
        col = _jit((0.20, 0.42, 0.15), rng, 0.2)
        mat = hpr_matrix(a, rng.uniform(25, 50), 0)
        m.quad([(-0.04, 0, 0), (0.04, 0, 0), (0.22, L * 0.6, 0.0), (-0.22, L * 0.6, 0.0)], col, mat)
        m.triangle((-0.22, L * 0.6, 0), (0.22, L * 0.6, 0), (0, L, -0.25), col, mat)
    return m


def bush(rng) -> MeshBuilder:
    m = MeshBuilder("bush")
    for k in range(rng.integers(2, 5)):
        r = rng.uniform(0.5, 1.1)
        pos = (rng.uniform(-0.6, 0.6), rng.uniform(-0.6, 0.6), r * 0.6)
        m.ellipsoid((r, r, r * 0.8), _jit((0.15, 0.30, 0.11), rng, 0.2), hpr_matrix(pos=pos), rows=4, cols=7,
                    noise=0.2, seed=int(rng.integers(1 << 30)))
    return m


def acacia(rng) -> MeshBuilder:
    m = MeshBuilder("acacia")
    h = rng.uniform(4.5, 7)
    bark = _jit((0.30, 0.24, 0.18), rng)
    m.cylinder(0.28, 0.18, h * 0.6, bark, cols=6, rows=2, bend=(rng.uniform(-0.6, 0.6), 0))
    for k in range(3):
        a = k * 120 + rng.uniform(-20, 20)
        m.cylinder(0.14, 0.08, h * 0.55, bark, hpr_matrix(a, 40, 0, pos=(0, 0, h * 0.5)), cols=5)
    # Flat umbrella canopy: several squashed ellipsoids.
    for k in range(rng.integers(4, 7)):
        ang = rng.uniform(0, math.tau)
        d = rng.uniform(0, 2.6)
        r = rng.uniform(1.8, 2.8)
        pos = (math.cos(ang) * d, math.sin(ang) * d, h + rng.uniform(-0.2, 0.4))
        m.ellipsoid((r, r, 0.45), _jit((0.33, 0.40, 0.17), rng, 0.15), hpr_matrix(pos=pos), rows=4, cols=9,
                    noise=0.12, seed=int(rng.integers(1 << 30)))
    return m


def grass(rng, dry=True) -> MeshBuilder:
    m = MeshBuilder("grass")
    base = (0.72, 0.60, 0.32) if dry else (0.35, 0.45, 0.18)
    for k in range(rng.integers(7, 12)):
        a = rng.uniform(0, 360)
        hgt = rng.uniform(0.5, 1.2)
        lean = rng.uniform(5, 30)
        col = _jit(base, rng, 0.18)
        tip = _jit((base[0] * 1.15, base[1] * 1.12, base[2] * 1.1), rng, 0.1)
        mat = hpr_matrix(a, 0, lean, pos=(rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 0))
        m.triangle((-0.05, 0, 0), (0.05, 0, 0), (0, 0, hgt), col, mat, colors=[col, col, tip])
    return m


def dry_bush(rng) -> MeshBuilder:
    m = MeshBuilder("dry_bush")
    for k in range(rng.integers(2, 4)):
        r = rng.uniform(0.4, 0.9)
        pos = (rng.uniform(-0.5, 0.5), rng.uniform(-0.5, 0.5), r * 0.5)
        m.ellipsoid((r, r, r * 0.7), _jit((0.36, 0.38, 0.20), rng, 0.2), hpr_matrix(pos=pos), rows=4, cols=6,
                    noise=0.25, seed=int(rng.integers(1 << 30)))
    return m


def tundra_shrub(rng) -> MeshBuilder:
    m = MeshBuilder("tundra_shrub")
    cols = [(0.42, 0.34, 0.20), (0.50, 0.28, 0.18), (0.36, 0.40, 0.24)]
    for k in range(rng.integers(2, 5)):
        r = rng.uniform(0.25, 0.55)
        pos = (rng.uniform(-0.4, 0.4), rng.uniform(-0.4, 0.4), r * 0.3)
        m.ellipsoid((r, r, r * 0.5), _jit(cols[rng.integers(0, 3)], rng, 0.15), hpr_matrix(pos=pos), rows=3, cols=6,
                    noise=0.25, seed=int(rng.integers(1 << 30)))
    return m


def lichen(rng) -> MeshBuilder:
    m = MeshBuilder("lichen")
    cols = [(0.62, 0.64, 0.48), (0.70, 0.55, 0.30), (0.48, 0.52, 0.42)]
    for k in range(rng.integers(2, 5)):
        r = rng.uniform(0.2, 0.5)
        m.ellipsoid((r, r, 0.06), _jit(cols[rng.integers(0, 3)], rng, 0.1),
                    hpr_matrix(pos=(rng.uniform(-0.5, 0.5), rng.uniform(-0.5, 0.5), 0.02)), rows=2, cols=7)
    return m


def branch_coral(rng) -> MeshBuilder:
    m = MeshBuilder("branch_coral")
    palette = [(0.85, 0.40, 0.30), (0.95, 0.55, 0.35), (0.65, 0.35, 0.60), (0.95, 0.75, 0.45), (0.30, 0.65, 0.65)]
    col = _jit(palette[rng.integers(0, len(palette))], rng, 0.1)

    def branch(pos, h, p, depth):
        length = rng.uniform(0.7, 1.3) * (0.75 ** depth) * 1.6
        mat = hpr_matrix(h, p, 0, pos=pos)
        m.cylinder(0.11 * 0.8 ** depth, 0.07 * 0.8 ** depth, length, col, mat, cols=5)
        if depth < 3:
            from panda3d.core import LPoint3f
            tip = mat.xformPoint(LPoint3f(0, 0, length))
            for _ in range(rng.integers(2, 4)):
                branch((tip.x, tip.y, tip.z), h + rng.uniform(-90, 90), p + rng.uniform(-35, 35), depth + 1)
    for _ in range(rng.integers(2, 4)):
        branch((rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 0), rng.uniform(0, 360), rng.uniform(-20, 20), 0)
    return m


def brain_coral(rng) -> MeshBuilder:
    m = MeshBuilder("brain_coral")
    base = [(0.80, 0.30, 0.28), (0.75, 0.70, 0.45), (0.55, 0.60, 0.35), (0.85, 0.55, 0.50)][rng.integers(0, 4)]
    r = rng.uniform(0.8, 1.6)
    freq = rng.uniform(10, 16)

    def cf(u, v, p):
        k = 0.82 + 0.18 * math.sin(u * freq * math.tau / 3 + math.sin(v * 9) * 2)
        return (base[0] * k, base[1] * k, base[2] * k, 1)
    m.ellipsoid((r, r, r * 0.7), base, hpr_matrix(pos=(0, 0, r * 0.15)), rows=10, cols=18, color_fn=cf, noise=0.04,
                seed=int(rng.integers(1 << 30)))
    return m


def fan_coral(rng) -> MeshBuilder:
    m = MeshBuilder("fan_coral")
    col = _jit([(0.70, 0.25, 0.45), (0.85, 0.45, 0.25), (0.75, 0.65, 0.30)][rng.integers(0, 3)], rng)
    r = rng.uniform(0.9, 1.6)
    n = 12
    for k in range(n):
        a0 = math.pi * (0.1 + 0.8 * k / n)
        a1 = math.pi * (0.1 + 0.8 * (k + 1) / n)
        m.triangle((0, 0, 0.2), (math.cos(a0) * r, 0, 0.2 + math.sin(a0) * r * 1.3),
                   (math.cos(a1) * r, 0, 0.2 + math.sin(a1) * r * 1.3), col)
    m.cylinder(0.05, 0.05, 0.3, col)
    return m


def table_coral(rng) -> MeshBuilder:
    m = MeshBuilder("table_coral")
    col = _jit((0.62, 0.58, 0.42), rng, 0.15)
    h = rng.uniform(0.6, 1.2)
    m.cylinder(0.18, 0.12, h, col, cols=6)
    r = rng.uniform(1.2, 2.2)
    m.ellipsoid((r, r * 0.9, 0.16), col, hpr_matrix(pos=(0, 0, h)), rows=3, cols=14, noise=0.08,
                seed=int(rng.integers(1 << 30)))
    return m


def kelp(rng) -> MeshBuilder:
    m = MeshBuilder("kelp")
    h = rng.uniform(4, 9)
    col = _jit((0.30, 0.45, 0.18), rng, 0.15)
    segs = 6
    for k in range(segs):
        z0, z1 = h * k / segs, h * (k + 1) / segs
        x0 = math.sin(k * 0.9) * 0.35
        x1 = math.sin((k + 1) * 0.9) * 0.35
        w = 0.25 * (1 - k / segs * 0.4)
        m.quad([(x0 - w, 0, z0), (x0 + w, 0, z0), (x1 + w * 0.9, 0, z1), (x1 - w * 0.9, 0, z1)], col)
    return m


def rock(rng, color=(0.45, 0.44, 0.42)) -> MeshBuilder:
    m = MeshBuilder("rock")
    r = rng.uniform(0.6, 2.2)
    m.ellipsoid((r * rng.uniform(0.8, 1.4), r, r * rng.uniform(0.5, 0.9)), _jit(color, rng, 0.15),
                hpr_matrix(rng.uniform(0, 360), rng.uniform(-10, 10), 0, pos=(0, 0, r * 0.2)), rows=5, cols=8,
                noise=0.22, seed=int(rng.integers(1 << 30)))
    return m


def ice_floe(rng) -> MeshBuilder:
    m = MeshBuilder("ice")
    r = rng.uniform(1.5, 5)
    m.ellipsoid((r, r * rng.uniform(0.5, 1), 0.35), _jit((0.88, 0.93, 0.97), rng, 0.04), rows=3, cols=9, noise=0.2,
                seed=int(rng.integers(1 << 30)))
    return m


BUILDERS = {
    "rainforest_tree": rainforest_tree, "emergent_tree": emergent_tree, "palm": palm, "fern": fern,
    "bush": bush, "acacia": acacia, "grass": grass, "dry_bush": dry_bush, "tundra_shrub": tundra_shrub,
    "lichen": lichen, "branch_coral": branch_coral, "brain_coral": brain_coral, "fan_coral": fan_coral,
    "table_coral": table_coral, "kelp": kelp,
}

# Plant types that animals can walk "through" visually but that we keep out of
# the central clearing so the wildlife stays visible.
TALL = {"rainforest_tree", "emergent_tree", "palm", "acacia"}

#: How each procedural kind moves in the wind / current: (profile in world/wind.py, stiffness). Corals,
#: lichen and rocks are rigid.
SWAY = {"rainforest_tree": ("tree", 0.8), "emergent_tree": ("tree", 0.8), "palm": ("palm", 1.0),
        "fern": ("fern", 1.0), "bush": ("bush", 1.0), "acacia": ("tree", 0.6), "grass": ("grass", 1.0),
        "dry_bush": ("bush", 0.8), "tundra_shrub": ("shrub", 1.0), "kelp": ("kelp", 1.0), "fan_coral": ("fan", 1.0)}


# ---------------------------------------------------------------- instancing
def _arrays(m: MeshBuilder):
    return (np.asarray(m.pos, np.float32), np.asarray(m.nrm, np.float32), np.asarray(m.col, np.float32),
            np.asarray(m.uv, np.float32), np.asarray(m.tris, np.int64))


def _rot(h, p, r):
    h, p, r = np.radians([h, p, r])
    Rz = np.array([[math.cos(h), -math.sin(h), 0], [math.sin(h), math.cos(h), 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    Ry = np.array([[math.cos(r), 0, math.sin(r)], [0, 1, 0], [-math.sin(r), 0, math.cos(r)]])
    return Rz @ Rx @ Ry


def instance_mesh(name: str, variants: list[MeshBuilder], placements, rng):
    """placements: list of (x, y, z, heading, scale). Returns a merged NodePath (or None)."""
    if not placements:
        return None
    arrs = [_arrays(v) for v in variants if not v.is_empty()]
    P, N, C, U, T = [], [], [], [], []
    offset = 0
    for (x, y, z, hdg, s) in placements:
        pos, nrm, col, uv, tris = arrs[rng.integers(0, len(arrs))]
        R = _rot(hdg, rng.uniform(-3, 3), rng.uniform(-3, 3))
        P.append(pos @ R.T * s + np.array([x, y, z], np.float32))
        N.append(nrm @ R.T)
        tint = 1 + rng.uniform(-0.07, 0.07)
        c = col.copy()
        c[:, :3] = np.clip(c[:, :3] * tint, 0, 1)
        C.append(c)
        U.append(uv)
        T.append(tris + offset)
        offset += len(pos)
    return fast_mesh(name, np.concatenate(P), np.concatenate(N), np.concatenate(C), np.concatenate(U),
                     np.concatenate(T))
