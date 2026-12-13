"""Realistic procedural savannah trees: umbrella-thorn acacias and baobabs.

Each tree is grown from simple botanical rules: a trunk that splits into
curving limbs and twigs (tapered tubes with tiling bark texture), topped by
a canopy of alpha-cut leaf-cluster cards that cast dappled shadows. The bark
uses a scanned Megascans texture when one is installed and a generated one
otherwise; the leaf clusters are drawn procedurally. All trees of a species
are merged into two meshes (wood + leaves), so a forest costs two draw calls.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from panda3d.core import (
    Geom, GeomNode, GeomTriangles, GeomVertexArrayFormat, GeomVertexData, GeomVertexFormat, InternalName,
    Material, NodePath, SamplerState, Texture, TextureStage,
)

from ..ui import textures as tx

LEAF_ATLAS_CELLS = 2      # 2x2 different clusters in one texture


# ------------------------------------------------------------------ geometry
class Mesh:
    def __init__(self, defer_tubes: bool = False) -> None:
        self.P, self.N, self.T, self.U, self.I = [], [], [], [], []
        self.n = 0
        self.defer_tubes = defer_tubes      # queue tube() calls and build them in one vectorised pass
        self.pending: dict = {}

    def flush_tubes(self) -> None:
        """Build all queued tubes, grouped by (points, sides, tile, u_scale) so each group is one numpy pass."""
        for (n, sides, tile, u_scale), items in self.pending.items():
            P = np.array([it[0] for it in items], float)                  # (K, n, 3)
            R = np.array([it[1] for it in items], float)                  # (K, n)
            _tubes(self, P, R, sides, tile, u_scale)
        self.pending = {}

    def add(self, P, N, T, U, I) -> None:
        self.P.append(P); self.N.append(N); self.T.append(T); self.U.append(U)
        self.I.append(I + self.n)
        self.n += len(P)

    def node(self, name: str) -> NodePath:
        P = np.concatenate(self.P).astype(np.float32)
        N = np.concatenate(self.N).astype(np.float32)
        T = np.concatenate(self.T).astype(np.float32)
        U = np.concatenate(self.U).astype(np.float32)
        I = np.concatenate(self.I).astype(np.uint32).reshape(-1)
        arr = GeomVertexArrayFormat()
        arr.addColumn(InternalName.getVertex(), 3, Geom.NT_float32, Geom.C_point)
        arr.addColumn(InternalName.getNormal(), 3, Geom.NT_float32, Geom.C_normal)
        arr.addColumn(InternalName.getTangent(), 4, Geom.NT_float32, Geom.C_vector)
        arr.addColumn(InternalName.getTexcoord(), 2, Geom.NT_float32, Geom.C_texcoord)
        fmt = GeomVertexFormat.registerFormat(GeomVertexFormat(arr))
        vdata = GeomVertexData(name, fmt, Geom.UH_static)
        vdata.uncleanSetNumRows(len(P))
        data = np.concatenate([P, N, T, U], 1).astype(np.float32)
        memoryview(vdata.modifyArray(0)).cast("B").cast("f")[:] = data.reshape(-1)
        prim = GeomTriangles(Geom.UH_static)
        prim.setIndexType(Geom.NT_uint32)
        prim.modifyVertices().uncleanSetNumRows(len(I))
        memoryview(prim.modifyVertices()).cast("B").cast("I")[:] = I
        geom = Geom(vdata)
        geom.addPrimitive(prim)
        gn = GeomNode(name)
        gn.addGeom(geom)
        return NodePath(gn)


def _frame(d):
    d = d / max(np.linalg.norm(d), 1e-9)
    up = np.array([0, 0, 1.0]) if abs(d[2]) < 0.95 else np.array([1.0, 0, 0])
    a = np.cross(up, d); a /= np.linalg.norm(a)
    b = np.cross(d, a)
    return a, b


def _tubes(mesh: Mesh, P, R, sides: int, bark_tile: float, u_scale: float) -> None:
    """Vectorised :func:`tube` for K polylines of the same length (P: K x n x 3, R: K x n)."""
    K, n, _ = P.shape
    d = P[:, np.minimum(np.arange(n) + 1, n - 1)] - P[:, np.maximum(np.arange(n) - 1, 0)]
    d = d / np.maximum(np.linalg.norm(d, axis=2, keepdims=True), 1e-9)
    up = np.where(np.abs(d[..., 2:3]) < 0.95, np.array([0, 0, 1.0]), np.array([1.0, 0, 0]))
    a = np.cross(up, d)
    a /= np.linalg.norm(a, axis=2, keepdims=True)
    b = np.cross(d, a)
    seg = np.linalg.norm(np.diff(P, axis=1), axis=2)
    vlen = np.concatenate([np.zeros((K, 1)), np.cumsum(seg, axis=1)], 1)            # (K, n)
    circ = 2 * math.pi * np.maximum(R, 0.05)
    reps = np.maximum(1.0, np.round(circ / bark_tile))                               # (K, n)
    ks = np.arange(sides + 1)
    t = ks / sides * 2 * math.pi                                                     # (s1,)
    ct, st = np.cos(t)[None, None, :, None], np.sin(t)[None, None, :, None]
    nrm = a[:, :, None, :] * ct + b[:, :, None, :] * st                              # (K, n, s1, 3)
    pos = P[:, :, None, :] + nrm * R[:, :, None, None]
    tan = -a[:, :, None, :] * st + b[:, :, None, :] * ct
    u = (ks / sides)[None, None, :] * reps[:, :, None] * u_scale
    v = np.broadcast_to((vlen / bark_tile)[:, :, None], u.shape)
    s1 = sides + 1
    i = np.arange(n - 1)[:, None] * s1 + np.arange(sides)[None, :]
    quad = np.stack([i, i + 1, i + 1 + s1, i, i + 1 + s1, i + s1], -1).reshape(-1)   # one tube's indices
    per = n * s1
    I = (np.arange(K)[:, None] * per + quad[None, :]).reshape(-1)
    mesh.add(pos.reshape(-1, 3), nrm.reshape(-1, 3),
             np.concatenate([tan.reshape(-1, 3), np.ones((K * per, 1))], 1),
             np.stack([u.reshape(-1), v.reshape(-1)], 1), I)


def tube(mesh: Mesh, pts, radii, sides: int = 8, bark_tile: float = 1.6, u_scale: float = 1.0) -> None:
    """Tapered tube along a polyline, with bark UVs (u around, v along) and tangents."""
    if mesh.defer_tubes:
        pts = np.asarray([np.asarray(p, float) for p in pts])
        key = (len(pts), sides, bark_tile, u_scale)
        mesh.pending.setdefault(key, []).append((pts, np.asarray(radii, float)))
        return
    pts = [np.asarray(p, float) for p in pts]
    rings, ringn, ringt, uvs = [], [], [], []
    vlen = 0.0
    for i, p in enumerate(pts):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)])
        a, b = _frame(d)
        if i:
            vlen += np.linalg.norm(p - pts[i - 1])
        circ = 2 * math.pi * max(radii[i], 0.05)
        for k in range(sides + 1):
            t = k / sides * 2 * math.pi
            nrm = a * math.cos(t) + b * math.sin(t)
            rings.append(p + nrm * radii[i])
            ringn.append(nrm)
            tan = -a * math.sin(t) + b * math.cos(t)
            ringt.append([*tan, 1.0])
            uvs.append((k / sides * max(1.0, round(circ / bark_tile)) * u_scale, vlen / bark_tile))
    idx = []
    s1 = sides + 1
    for i in range(len(pts) - 1):
        for k in range(sides):
            a0, a1 = i * s1 + k, i * s1 + k + 1
            b0, b1 = a0 + s1, a1 + s1
            idx += [a0, a1, b1, a0, b1, b0]
    mesh.add(np.array(rings), np.array(ringn), np.array(ringt), np.array(uvs), np.array(idx))


def leaf_card(mesh: Mesh, center, size: float, normal, yaw: float, cell: int, curl: float = 0.0) -> None:
    """One leaf-cluster card. Normals lean upward so canopies light like soft foliage, not flat sheets."""
    c = np.asarray(center, float)
    n = np.asarray(normal, float)
    n /= np.linalg.norm(n)
    a, b = _frame(n)
    ca, sa = math.cos(yaw), math.sin(yaw)
    a, b = a * ca + b * sa, -a * sa + b * ca
    h = size / 2
    cx, cy = cell % LEAF_ATLAS_CELLS, cell // LEAF_ATLAS_CELLS
    s = 1.0 / LEAF_ATLAS_CELLS
    corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    P, N, T, U = [], [], [], []
    soft = n * 0.55 + np.array([0, 0, 0.75])
    for (i, j) in corners:
        p = c + a * i * h + b * j * h + n * curl * (i * i + j * j) * 0.25 * size
        P.append(p)
        rad = (p - c)
        rad = rad / max(np.linalg.norm(rad), 1e-6)
        nn = soft + rad * 0.35
        N.append(nn / np.linalg.norm(nn))
        T.append([*a, 1.0])
        U.append(((cx + (i + 1) / 2) * s, (cy + (j + 1) / 2) * s))
    mesh.add(np.array(P), np.array(N), np.array(T), np.array(U), np.array([0, 1, 2, 0, 2, 3]))


def leaf_cards(mesh: Mesh, centers, sizes, normals, yaws, cells, curl: float = 0.0) -> None:
    """Many leaf-cluster cards at once (same result as calling :func:`leaf_card` per card, ~50x faster)."""
    c = np.asarray(centers, float).reshape(-1, 3)
    if not len(c):
        return
    n = np.asarray(normals, float).reshape(-1, 3)
    n = n / np.linalg.norm(n, axis=1, keepdims=True)
    size = np.asarray(sizes, float).reshape(-1, 1)
    up = np.where(np.abs(n[:, 2:3]) < 0.95, np.array([[0, 0, 1.0]]), np.array([[1.0, 0, 0]]))
    a = np.cross(up, n)
    a /= np.linalg.norm(a, axis=1, keepdims=True)
    b = np.cross(n, a)
    ya = np.asarray(yaws, float).reshape(-1, 1)
    a, b = a * np.cos(ya) + b * np.sin(ya), -a * np.sin(ya) + b * np.cos(ya)
    h = size / 2
    cells = np.asarray(cells, int)
    cx, cy = cells % LEAF_ATLAS_CELLS, cells // LEAF_ATLAS_CELLS
    s = 1.0 / LEAF_ATLAS_CELLS
    soft = n * 0.55 + np.array([0, 0, 0.75])
    P, N, U = [], [], []
    for (i, j) in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        p = c + a * i * h + b * j * h + n * curl * 0.5 * size
        rad = p - c
        rad /= np.maximum(np.linalg.norm(rad, axis=1, keepdims=True), 1e-6)
        nn = soft + rad * 0.35
        P.append(p)
        N.append(nn / np.linalg.norm(nn, axis=1, keepdims=True))
        U.append(np.stack([(cx + (i + 1) / 2) * s, (cy + (j + 1) / 2) * s], 1))
    k = len(c)
    P = np.stack(P, 1).reshape(-1, 3)                    # card-major: 4 corners per card
    N = np.stack(N, 1).reshape(-1, 3)
    U = np.stack(U, 1).reshape(-1, 2)
    T = np.repeat(np.concatenate([a, np.ones((k, 1))], 1), 4, axis=0)
    I = (np.arange(k)[:, None] * 4 + np.array([0, 1, 2, 0, 2, 3])[None, :]).reshape(-1)
    mesh.add(P, N, T, U, I)


def _bezier(p0, p1, p2, n):
    t = np.linspace(0, 1, n)[:, None]
    return (1 - t) ** 2 * p0 + 2 * (1 - t) * t * p1 + t ** 2 * p2


# ------------------------------------------------------------------ species
def acacia(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Umbrella thorn acacia (Vachellia tortilis): short trunk, spreading limbs, flat wide crown."""
    o = np.asarray(origin, float)
    H = rng.uniform(5.0, 8.0) * scale
    Rc = rng.uniform(3.6, 6.0) * scale
    split = rng.uniform(1.1, 2.4) * scale
    lean = np.array([rng.uniform(-0.6, 0.6), rng.uniform(-0.6, 0.6), 0])
    r0 = rng.uniform(0.17, 0.28) * scale
    top = o + np.array([0, 0, split]) + lean * 0.5
    tube(wood, _bezier(o, o + np.array([0, 0, split * 0.5]) + lean * 0.1, top, 6),
         np.linspace(r0 * 1.25, r0, 6))
    crown = o + lean + np.array([0, 0, H])
    limbs = int(rng.integers(3, 6))
    tips = []
    for k in range(limbs):
        ang = k / limbs * 2 * math.pi + rng.uniform(-0.4, 0.4)
        reach = rng.uniform(0.35, 0.8) * Rc
        end = crown + np.array([math.cos(ang) * reach, math.sin(ang) * reach, -rng.uniform(0.3, 0.9) * scale])
        ctrl = top + (end - top) * 0.45 + np.array([0, 0, rng.uniform(0.6, 1.6) * scale])
        pts = _bezier(top, ctrl, end, 7)
        tube(wood, pts, np.linspace(r0 * 0.72, 0.05 * scale, 7), sides=7)
        tips.append(end)
        for _ in range(int(rng.integers(2, 4))):         # twigs fanning out under the crown
            base = pts[int(rng.integers(3, 6))]
            a2 = ang + rng.uniform(-1.0, 1.0)
            r2 = rng.uniform(0.25, 0.6) * Rc
            tip = crown + np.array([math.cos(a2) * r2 + rng.uniform(-0.5, 0.5), math.sin(a2) * r2,
                                    -rng.uniform(0.2, 0.7) * scale])
            tube(wood, _bezier(base, (base + tip) / 2 + np.array([0, 0, 0.5 * scale]), tip, 4),
                 np.linspace(0.06 * scale, 0.02 * scale, 4), sides=5)
            tips.append(tip)
    # Crown: a flat, slightly domed mat of leaf clusters, densest over the limb tips.
    cards = int(rng.integers(260, 360) * (Rc / 5.0) ** 1.7)
    for _ in range(cards):
        if rng.random() < 0.55:
            t = tips[int(rng.integers(0, len(tips)))]
            p = t + np.array([rng.normal(0, 0.9), rng.normal(0, 0.9), rng.uniform(0.0, 0.6)]) * scale
        else:
            a = rng.uniform(0, 2 * math.pi)
            r = Rc * math.sqrt(rng.random())
            p = crown + np.array([math.cos(a) * r, math.sin(a) * r, 0])
        d = math.hypot(p[0] - crown[0], p[1] - crown[1]) / Rc
        p[2] = crown[2] - 0.35 * scale * d * d + rng.uniform(-0.35, 0.3) * scale
        tilt = rng.uniform(0, 0.45) + (0.6 if d > 0.85 else 0.0)
        out = np.array([p[0] - crown[0], p[1] - crown[1], 0])
        out = out / max(np.linalg.norm(out), 1e-6)
        nrm = np.array([0, 0, 1.0]) * (1 - tilt) + out * tilt
        leaf_card(leaves, p, rng.uniform(1.3, 2.4) * scale, nrm, rng.uniform(0, 2 * math.pi),
                  int(rng.integers(0, LEAF_ATLAS_CELLS ** 2)), curl=-0.25)


def baobab(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Baobab: a massive columnar trunk with a small flat crown of stubby branches."""
    o = np.asarray(origin, float)
    H = rng.uniform(10.0, 15.0) * scale
    rb = rng.uniform(1.0, 1.5) * scale
    zs = np.linspace(0, H, 9)
    prof = rb * (1.12 - 0.28 * (zs / H) + 0.10 * np.sin(zs / H * math.pi) - 0.05 * (zs / H) ** 4)
    prof[0] *= 1.25                                       # root flare
    pts = [o + np.array([math.sin(z * 0.15) * 0.08 * scale, 0, z]) for z in zs]
    tube(wood, pts, prof, sides=14, bark_tile=2.6, u_scale=1.0)
    top = pts[-1]
    for k in range(int(rng.integers(6, 10))):
        ang = k / 8 * 2 * math.pi + rng.uniform(-0.3, 0.3)
        out = np.array([math.cos(ang), math.sin(ang), 0])
        length = rng.uniform(2.0, 4.2) * scale
        end = top + out * length * 0.9 + np.array([0, 0, length * rng.uniform(0.35, 0.7)])
        base = top + out * prof[-1] * 0.5
        bp = _bezier(base, base + out * length * 0.4 + np.array([0, 0, length * 0.15]), end, 5)
        tube(wood, bp, np.linspace(prof[-1] * 0.38, 0.07 * scale, 5), sides=8)
        for _ in range(int(rng.integers(2, 4))):
            a2 = ang + rng.uniform(-0.8, 0.8)
            tip = end + np.array([math.cos(a2), math.sin(a2), rng.uniform(0.2, 0.8)]) * rng.uniform(0.8, 1.6) * scale
            tube(wood, _bezier(end, (end + tip) / 2 + np.array([0, 0, 0.3 * scale]), tip, 3),
                 np.linspace(0.07 * scale, 0.025 * scale, 3), sides=5)
            for _ in range(int(rng.integers(2, 4))):
                p = tip + np.array([rng.normal(0, 0.5), rng.normal(0, 0.5), rng.uniform(-0.2, 0.4)]) * scale
                leaf_card(leaves, p, rng.uniform(0.9, 1.5) * scale, np.array([rng.normal(0, 0.3), rng.normal(0, 0.3), 1]),
                          rng.uniform(0, 2 * math.pi), int(rng.integers(0, LEAF_ATLAS_CELLS ** 2)), curl=-0.2)


def bush(rng, wood: Mesh, leaves: Mesh, origin=(0, 0, 0), scale: float = 1.0) -> None:
    """Savannah shrub: a few woody stems inside a loose dome of leaf clusters."""
    o = np.asarray(origin, float)
    R = rng.uniform(0.8, 1.6) * scale
    Hh = R * rng.uniform(0.8, 1.2)
    for _ in range(int(rng.integers(3, 6))):
        a = rng.uniform(0, 2 * math.pi)
        tip = o + np.array([math.cos(a) * R * 0.6, math.sin(a) * R * 0.6, Hh * 0.8])
        tube(wood, _bezier(o, (o + tip) / 2 + np.array([0, 0, 0.2]), tip, 3), np.linspace(0.05, 0.015, 3) * scale + 0.01,
             sides=5)
    for _ in range(int(rng.integers(40, 70) * (R / 1.2) ** 2)):
        u = rng.normal(0, 1, 3)
        u[2] = abs(u[2])
        u /= np.linalg.norm(u)
        p = o + np.array([u[0] * R, u[1] * R, Hh * 0.45 + u[2] * Hh * 0.6]) * rng.uniform(0.55, 1.0)
        leaf_card(leaves, p, rng.uniform(0.6, 1.1) * scale, u + np.array([0, 0, 0.6]), rng.uniform(0, 2 * math.pi),
                  int(rng.integers(0, LEAF_ATLAS_CELLS ** 2)), curl=-0.2)


SPECIES = {"acacia": acacia, "baobab": baobab, "bush": bush}


# ------------------------------------------------------------------ textures
def leaf_atlas(size: int = 1024, seed: int = 4, base=(74, 92, 48)) -> Texture:
    """2x2 atlas of fine-leaved foliage clusters (many tiny leaflets with gaps), RGBA."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGBA", (size, size), (base[0], base[1], base[2], 0))
    d = ImageDraw.Draw(img)
    cell = size // LEAF_ATLAS_CELLS
    for cy in range(LEAF_ATLAS_CELLS):
        for cx in range(LEAF_ATLAS_CELLS):
            ox, oy = cx * cell, cy * cell
            blobs = [(rng.uniform(0.3, 0.7) * cell, rng.uniform(0.3, 0.7) * cell, rng.uniform(0.12, 0.22) * cell)
                     for _ in range(int(rng.integers(5, 9)))]
            for _ in range(7600):
                bx, by, br = blobs[int(rng.integers(0, len(blobs)))]
                r = br * math.sqrt(rng.random()) * 1.25
                a = rng.uniform(0, 2 * math.pi)
                x, y = bx + math.cos(a) * r, by + math.sin(a) * r
                if not (6 < x < cell - 6 and 6 < y < cell - 6):
                    continue
                shade = rng.uniform(0.62, 1.22) * (1.08 - 0.25 * (r / (br * 1.25)))
                col = tuple(int(min(255, c * shade * rng.uniform(0.9, 1.1))) for c in base)
                w, h = rng.uniform(1.6, 3.6), rng.uniform(1.0, 2.0)
                d.ellipse((ox + x - w, oy + y - h, ox + x + w, oy + y + h), fill=col + (255,))
            for (bx, by, br) in blobs:                   # a few twigs through each blob
                for _ in range(3):
                    a = rng.uniform(0, 2 * math.pi)
                    d.line((ox + bx, oy + by, ox + bx + math.cos(a) * br, oy + by + math.sin(a) * br),
                           fill=(70, 55, 40, 255), width=2)
    t = tx.pil_to_texture(img.filter(ImageFilter.SMOOTH), "leaf-atlas", mipmap=True)
    t.setFormat(Texture.F_srgb_alpha)
    t.setWrapU(SamplerState.WM_clamp)
    t.setWrapV(SamplerState.WM_clamp)
    return t


BARK_STYLES = {
    # base colour (sRGB 0-255), contrast, fissure strength, stretch (x, y frequency)[, lichen colour, lichen cover]
    "acacia": ((72, 60, 50), 0.55, 0.85, (4.0, 0.5)),
    "baobab": ((124, 104, 94), 0.26, 0.25, (1.2, 0.35)),
    "bush": ((90, 78, 66), 0.5, 0.6, (4.0, 0.5)),
    # Rainforest: smooth pale-grey trunks blotched with green lichen and moss (rainforest.py species).
    "rainforest": ((112, 108, 96), 0.3, 0.25, (1.5, 0.6), (92, 112, 64), 0.45),
    "rainforest_young": ((96, 88, 74), 0.35, 0.3, (2.0, 0.6), (88, 108, 60), 0.3),
    "palm": ((104, 92, 76), 0.45, 0.2, (0.25, 5.0)),           # leaf-scar rings round the trunk
    "banana": ((88, 104, 56), 0.35, 0.1, (6.0, 0.25), (120, 100, 60), 0.35),   # green, fibrous, browning
}


def generated_bark(style: str = "acacia", size: int = 512, seed: int = 2) -> tuple[Texture, Texture]:
    """Tileable bark (colour + normal map): vertical fissures for acacias, smooth folds for baobabs."""
    from .terrain import fbm
    cached = _bark_cache_load(style, size, seed)
    if cached is not None:
        return cached
    spec = BARK_STYLES.get(style, BARK_STYLES["acacia"])
    col, contrast, fiss, (fx, fy) = spec[:4]
    lichen = spec[4:6] if len(spec) > 4 else None
    xs, ys = np.meshgrid(np.arange(size, dtype=float), np.arange(size, dtype=float))
    # Tileable noise: sample fbm on a torus-ish wrap by blending shifted copies.
    def tile_fbm(scale, octaves, sd):
        a = fbm(xs * fx, ys * fy, scale, octaves, sd)
        b = fbm((xs - size) * fx, ys * fy, scale, octaves, sd)
        c = fbm(xs * fx, (ys - size) * fy, scale, octaves, sd)
        d = fbm((xs - size) * fx, (ys - size) * fy, scale, octaves, sd)
        wx, wy = xs / size, ys / size
        return (a * (1 - wx) + b * wx) * (1 - wy) + (c * (1 - wx) + d * wx) * wy
    h = tile_fbm(1 / 48, 5, seed) * 0.5 + 0.5
    cracks = np.clip(1 - np.abs(tile_fbm(1 / 22, 3, seed + 5)) * 6, 0, 1) ** 2
    height = np.clip(h - cracks * fiss * 0.6, 0, 1)
    shade = 1 + (height - 0.5) * 2 * contrast
    rgb = np.array(col, float)[None, None, :] * shade[..., None]
    if lichen:
        # Soft-edged patches of lichen / moss, brighter and greener than the bark.
        lc, cover = lichen
        m = tile_fbm(1 / 40, 4, seed + 11) * 0.5 + 0.5
        m = np.clip((m - (1 - cover)) * 5, 0, 1)[..., None]
        speck = (tile_fbm(1 / 6, 2, seed + 17) * 0.15 + 1.0)[..., None]
        rgb = rgb * (1 - m) + np.array(lc, float)[None, None, :] * speck * m
    rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    _bark_cache_save(style, size, seed, rgb, height)
    return _bark_textures(style, rgb, height)


def _bark_cache_file(style: str, size: int, seed: int):
    from pathlib import Path
    import hashlib
    key = hashlib.md5(repr(BARK_STYLES.get(style)).encode()).hexdigest()[:8]   # style edits invalidate it
    return Path.home() / ".cache" / "eco_explore" / f"bark-{style}-{size}-{seed}-{key}.npz"


def _bark_cache_load(style: str, size: int, seed: int):
    f = _bark_cache_file(style, size, seed)
    try:
        with np.load(f) as z:
            return _bark_textures(style, z["rgb"], z["height"])
    except (OSError, KeyError, ValueError):
        return None


def _bark_cache_save(style: str, size: int, seed: int, rgb, height) -> None:
    f = _bark_cache_file(style, size, seed)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(f, rgb=rgb, height=height.astype(np.float32))
    except OSError:
        pass                                   # read-only home: just regenerate next time


def _bark_textures(style: str, rgb, height) -> tuple[Texture, Texture]:
    base = tx.pil_to_texture(Image.fromarray(rgb, "RGB"), f"bark-{style}", mipmap=True)
    base.setFormat(Texture.F_srgb_alpha)       # 4 channels in RAM (pil_to_texture), so the alpha variant
    gx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 4.0
    gy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 4.0
    n = np.stack([-gx, -gy, np.ones_like(gx)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    nrm = tx.pil_to_texture(Image.fromarray(((n * 0.5 + 0.5) * 255).astype(np.uint8), "RGB"), f"bark-n-{style}",
                            mipmap=True)
    for t in (base, nrm):
        t.setWrapU(SamplerState.WM_repeat)
        t.setWrapV(SamplerState.WM_repeat)
    return base, nrm


# ------------------------------------------------------------------ forest
_TEX_CACHE: dict = {}


def _cached(fn, *args):
    """Generated textures are made once per session (several species share them)."""
    key = (fn.__name__, args)
    if key not in _TEX_CACHE:
        _TEX_CACHE[key] = fn(*args)
    return _TEX_CACHE[key]


#: Which branches animals can stand on, per tree species: height above the tree's base and limb radius (m).
PERCH_RULES = {
    "canopy_tree": {"min_height": 6.0, "min_radius": 0.08},
    "emergent_tree": {"min_height": 8.0, "min_radius": 0.08},
    "understory_tree": {"min_height": 3.0, "min_radius": 0.06},
}


def branch_perches(wood: "Mesh", min_height: float = 6.0, min_radius: float = 0.1, max_slope: float = 1.0,
                   step: float = 0.45) -> np.ndarray:
    """Points on top of the branches an animal could stand on, from the queued wood tubes.

    A segment qualifies when it is high above the tree's base, thick enough (radius) and not steeper than
    ``max_slope`` (rise / run, 1.0 = 45 degrees) - so trunks and hanging lianas are excluded. Each point is
    the top of the bark (centre + radius), i.e. where feet touch. Returns an (N, 4) array: x, y, z, radius.
    """
    out = []
    for items in wood.pending.values():
        for pts, radii in items:
            base_z = float(np.min(pts[:, 2]))
            for i in range(len(pts) - 1):
                a, b = pts[i], pts[i + 1]
                ra, rb = float(radii[i]), float(radii[i + 1])
                if min(ra, rb) < min_radius:
                    continue
                d = b - a
                run = math.hypot(d[0], d[1])
                if run < 1e-6 or abs(d[2]) / run > max_slope:
                    continue
                n = max(1, int(math.hypot(run, d[2]) / step))
                for k in range(n + 1):
                    t = k / n
                    p = a + d * t
                    r = ra + (rb - ra) * t
                    if p[2] - base_z < min_height and p[2] < min_height:
                        continue
                    out.append((p[0], p[1], p[2] + r, r))
    return np.array(out, float).reshape(-1, 4)


def build_forest(species: str, placements, rng, leaf_tex: Texture | None = None, tint=(1, 1, 1),
                 perches: list | None = None) -> NodePath:
    """Grow one tree per (x, y, z, scale) placement and merge them into a wood mesh and a leaf mesh.

    If ``perches`` is a list, the branch points animals can stand on are appended to it."""
    from . import rainforest, reef
    wood, leaves = Mesh(defer_tubes=True), Mesh()
    grow = SPECIES.get(species) or rainforest.SPECIES.get(species) or reef.SPECIES[species]
    rule = PERCH_RULES.get(species)
    for (x, y, z, s) in placements:
        before = {k: len(v) for k, v in wood.pending.items()} if (perches is not None and rule) else None
        grow(rng, wood, leaves, origin=(x, y, z), scale=s)
        if before is not None:
            # This tree's new tubes only, so height is measured above *its* base, not the forest floor.
            tmp = Mesh(defer_tubes=True)
            tmp.pending = {k: v[before.get(k, 0):] for k, v in wood.pending.items()}
            p = branch_perches(tmp, min_height=0.0, min_radius=rule["min_radius"])
            if len(p):
                perches.append(p[p[:, 2] > z + rule["min_height"]])
    wood.flush_tubes()
    root = NodePath(f"forest-{species}")
    w = wood.node(f"{species}-wood")
    w.reparentTo(root)
    if species in reef.SPECIES:                     # corals: porous coral skeleton instead of bark
        base_t, nrm_t = _cached(reef.coral_texture, reef.SURFACE.get(species, "porous"))
    else:
        base_t, nrm_t = _cached(generated_bark, rainforest.BARK.get(species, species))
    w.setTexture(base_t, 1)
    ts = TextureStage("bark-normal")
    ts.setMode(TextureStage.MNormal)
    w.setTexture(ts, nrm_t, 1)
    mat = Material("bark")
    mat.setBaseColor((1, 1, 1, 1))
    mat.setRoughness(0.92)
    mat.setMetallic(0.0)
    w.setMaterial(mat, 1)
    w.setShaderInput("srgb_decode", 0.0)
    w.setShaderInput("normal_strength", 1.0)
    w.setColorScale(tint[0], tint[1], tint[2], 1)
    w.setShaderInput("wrap", 0.15)
    if leaves.n:
        lv = leaves.node(f"{species}-leaves")
        lv.reparentTo(root)
        maker = rainforest.LEAF_TEXTURES.get(species) or reef.LEAF_TEXTURES.get(species, leaf_atlas)
        lv.setTexture(leaf_tex or _cached(maker), 1)
        mat = Material("leaves")
        mat.setBaseColor((1, 1, 1, 1))
        mat.setRoughness(0.7)
        mat.setMetallic(0.0)
        lv.setMaterial(mat, 1)
        lv.setTwoSided(True)
        lv.setShaderInput("srgb_decode", 0.0)
        lv.setShaderInput("alpha_cutoff", 0.5)
        lv.setShaderInput("wrap", 0.55)
        lv.setShaderInput("normal_strength", 0.0)
        lv.setShaderInput("vcol_mix", 0.0)
        lv.setShaderInput("foliage", 0.45)
    return root
