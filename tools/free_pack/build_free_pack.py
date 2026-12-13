"""Build the licence-free stand-ins for the Quixel scans from Higgsfield-generated sources.

Run where the sources are (it was run in the Higgsfield sandbox; needs numpy, Pillow, trimesh, meshoptimizer):

    python tools/free_pack/build_free_pack.py <textures dir> <models dir> assets/env

Sources (all generated for EARTH EXPLORE through Higgsfield, December 2026):
  textures/  gpt-image-2 photographs of single plants on a plain background, cut out to alpha
             (fern, philodendron, dracaena, calathea, groundcover, grass_a/b/c, sargassum, algae)
             and two seamless ground tiles (savannah_soil, reef_sand)
  models/    Hunyuan3D v3 image-to-3D meshes (iceberg_a, iceberg_tab, bommie, wreck, coral_colony)

Output: assets/env/free_*/ folders in the app's asset format (asset.json + lodN.glb + maps). The plant
meshes are built here from bent cards; the 3D models are grounded, sized in metres and decimated.
``tools/fetch_higgsfield_assets.py`` downloads the finished pack and converts the .glb files to .bam.
Coordinates: the app is Z-up; glTF is Y-up, so points are written as (x, z, -y).
"""
from __future__ import annotations

import json
import math
import random
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

SRC = ("Generated for EARTH EXPLORE with Higgsfield ({what}); built by tools/free_pack/build_free_pack.py"
       " - original, licence-free")


# ------------------------------------------------------------------------------------------ glTF out
def write_glb(path: Path, pos, nrm, uv, idx) -> None:
    """Minimal glTF 2.0 binary: one mesh, POSITION / NORMAL / TEXCOORD_0, uint32 indices (Z-up input)."""
    pos = np.asarray(pos, np.float32)
    P = np.stack([pos[:, 0], pos[:, 2], -pos[:, 1]], 1).astype(np.float32)
    n = np.asarray(nrm, np.float32)
    N = np.stack([n[:, 0], n[:, 2], -n[:, 1]], 1).astype(np.float32)
    T = np.asarray(uv, np.float32)
    I = np.asarray(idx, np.uint32).ravel()
    blobs, views, acc, off = [], [], [], 0
    for arr, typ, target, mm in ((P, "VEC3", 34962, True), (N, "VEC3", 34962, False), (T, "VEC2", 34962, False),
                                 (I, "SCALAR", 34963, False)):
        b = arr.tobytes()
        b += b"\0" * (-len(b) % 4)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(arr.tobytes()), "target": target})
        a = {"bufferView": len(views) - 1, "componentType": 5125 if arr.dtype == np.uint32 else 5126,
             "count": int(len(arr)), "type": typ}
        if mm:
            a["min"], a["max"] = arr.min(0).tolist(), arr.max(0).tolist()
        acc.append(a)
        blobs.append(b)
        off += len(b)
    gl = {"asset": {"version": "2.0", "generator": "eco-explore free_pack"}, "scene": 0,
          "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": path.stem}],
          "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3}]}],
          "accessors": acc, "bufferViews": views, "buffers": [{"byteLength": off}]}
    js = json.dumps(gl, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    bin_ = b"".join(blobs)
    out = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(bin_))
    out += struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(bin_), 0x004E4942) + bin_
    path.write_bytes(out)


class Mesh:
    def __init__(self):
        self.p, self.n, self.t, self.i = [], [], [], []

    def quad_strip(self, left, right, uvl, uvr, normals):
        """Rows of (left, right) points -> triangles, with a uv per point."""
        base = len(self.p)
        for k in range(len(left)):
            self.p += [left[k], right[k]]
            self.t += [uvl[k], uvr[k]]
            self.n += [normals[k], normals[k]]
        for k in range(len(left) - 1):
            a = base + 2 * k
            self.i += [(a, a + 1, a + 3), (a, a + 3, a + 2)]

    def tris(self):
        return len(self.i)

    def size(self):
        P = np.array(self.p)
        return (P.max(0) - P.min(0)).round(3).tolist()

    def save(self, path):
        write_glb(path, self.p, self.n, self.t, self.i)


def _unit(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v) + 1e-9)


def leaf(m: Mesh, base, az, tilt0, tilt1, L, W, uv, segs=3, roll=0.0, droop=0.0, up_bias=0.55):
    """One bent card: starts at ``base`` heading out along azimuth ``az``; its angle from vertical goes from
    tilt0 at the base to tilt1 at the tip (degrees). ``uv`` = (u0, u1, v_base, v_tip) in glTF convention.
    Normals lean towards +Z so the leaves light like a canopy instead of dark-backed sheets."""
    u0, u1, vb, vt = uv
    out = np.array([math.cos(az), math.sin(az), 0.0])
    side = np.array([-math.sin(az), math.cos(az), 0.0])
    side = _unit(side * math.cos(roll) + np.array([0, 0, 1.0]) * math.sin(roll) * 0.3)
    pts, p = [np.asarray(base, float)], np.asarray(base, float)
    for s in range(segs):
        f = (s + 0.5) / segs
        t = math.radians(tilt0 + (tilt1 - tilt0) * f + droop * f * f)
        d = out * math.sin(t) + np.array([0, 0, 1.0]) * math.cos(t)
        p = p + d * (L / segs)
        pts.append(p)
    left, right, uvl, uvr, nn = [], [], [], [], []
    for k, q in enumerate(pts):
        f = k / segs
        w = W * 0.5
        left.append((q - side * w).tolist())
        right.append((q + side * w).tolist())
        v = vb + (vt - vb) * f
        uvl.append((u0, v))
        uvr.append((u1, v))
        tang = _unit(pts[min(k + 1, segs)] - pts[max(k - 1, 0)])
        fn = _unit(np.cross(side, tang))
        if fn[2] < 0:
            fn = -fn
        nn.append(_unit(fn * (1 - up_bias) + np.array([0, 0, 1.0]) * up_bias).tolist())
    m.quad_strip(left, right, uvl, uvr, nn)


def tube(m: Mesh, path, radii, sides, uvx):
    """Bark tube along points ``path``; u spans uvx=(u0, u1), v runs along the length (repeats every 1.2 m)."""
    base = len(m.p)
    path = [np.asarray(q, float) for q in path]
    vacc = 0.0
    for k, q in enumerate(path):
        tang = _unit(path[min(k + 1, len(path) - 1)] - path[max(k - 1, 0)])
        a = _unit(np.cross(tang, [0.31, 0.17, 0.93]))
        b = np.cross(tang, a)
        if k:
            vacc += float(np.linalg.norm(path[k] - path[k - 1])) / 1.2
        for s in range(sides + 1):
            ang = 2 * math.pi * s / sides
            d = a * math.cos(ang) + b * math.sin(ang)
            m.p.append((q + d * radii[k]).tolist())
            m.n.append(d.tolist())
            m.t.append((uvx[0] + (uvx[1] - uvx[0]) * s / sides, -vacc))
    row = sides + 1
    for k in range(len(path) - 1):
        for s in range(sides):
            a = base + k * row + s
            m.i += [(a, a + row, a + 1), (a + 1, a + row, a + row + 1)]


def bbox_u(img: Image.Image):
    a = np.asarray(img.getchannel("A")) > 20
    xs = np.where(a.any(0))[0]
    w = a.shape[1]
    return max(xs[0] - 4, 0) / w, min(xs[-1] + 5, w) / w


def aspect(img, u0, u1):
    a = np.asarray(img.getchannel("A")) > 20
    ys = np.where(a.any(1))[0]
    return (u1 - u0) * img.width / max(ys[-1] - ys[0], 1), ys[0] / img.height, (ys[-1] + 1) / img.height


def orm_const(path, ao=255, rough=0.85, metal=0.0, size=16):
    Image.new("RGB", (size, size), (ao, int(rough * 255), int(metal * 255))).save(path, quality=95)


def grade(img: Image.Image, mul=(1.0, 1.0, 1.0), sat=1.0, toward=None, k=0.0) -> Image.Image:
    """Colour-grade a photograph to sit in the app's lighting: saturation, a pull towards a target colour,
    then a per-channel multiplier. Alpha is kept."""
    a = np.asarray(img.convert("RGBA"), float) / 255.0
    rgb = a[..., :3]
    lum = (rgb @ np.array([0.299, 0.587, 0.114]))[..., None]
    rgb = lum + (rgb - lum) * sat
    if toward is not None:
        rgb = rgb * (1 - k) + np.array(toward, float) / 255.0 * k
    rgb = np.clip(rgb * np.array(mul), 0, 1)
    out = np.concatenate([rgb, a[..., 3:]], -1)
    return Image.fromarray((out * 255).astype(np.uint8), "RGBA" if img.mode == "RGBA" else "RGBA").convert(img.mode)


def orm_gradient(path, ao_base=0.55, rough=0.8, size=256):
    """ORM map for leaf cards: ambient occlusion darkens the inner (stem) end of each leaf, which sits at
    the bottom of the texture."""
    v = np.linspace(0.0, 1.0, size)[:, None] * np.ones((1, size))
    ao = 1.0 - (1.0 - ao_base) * np.clip((v - 0.35) / 0.65, 0, 1) ** 1.5
    orm = np.stack([ao, np.full_like(ao, rough), np.zeros_like(ao)], -1)
    Image.fromarray((orm * 255).astype(np.uint8)).save(path, quality=92)


def save_asset(folder: Path, info: dict):
    (folder / "asset.json").write_text(json.dumps(info, indent=2))


# ------------------------------------------------------------------------------------------ plants
def plant_asset(out, tex, aid, name, recipe, variants="ABC", lods=3, what="gpt-image-2 leaf photograph", img=None,
                look=None):
    folder = out / aid
    folder.mkdir(parents=True, exist_ok=True)
    img = img or Image.open(tex).convert("RGBA")
    if look:
        img = grade(img, **look)
    img.save(folder / "base.png")
    orm_gradient(folder / "orm.jpg")
    vs = []
    for k, var in enumerate(variants[:3]):
        lod_list = []
        for lod in range(lods):
            m = Mesh()
            recipe(m, random.Random(1000 + 17 * k), lod, img)
            f = f"var{var}_lod{lod}.glb"
            m.save(folder / f)
            lod_list.append({"file": f, "glb": f, "triangles": m.tris(), "size_m": m.size()})
        vs.append({"variant": var, "lods": lod_list})
    save_asset(folder, {"id": aid, "name": name, "type": "3dplant", "foliage": True, "source": SRC.format(what=what),
                        "maps": {"base": "base.png", "orm": "orm.jpg"}, "variants": vs})


def rosette(n, L, tilt, droop, segs, roll=0.25, spread=0.04, lift=0.0, Wk=1.0, up_bias=0.4):
    """A plant of ``n`` leaves radiating from the centre; LOD 1 and 2 keep half and then three leaves."""
    def make(m, rnd, lod, img):
        u0, u1 = bbox_u(img)
        asp, vt, vb = aspect(img, u0, u1)
        count = [n, max(4, n // 2), 3][lod]
        sg = [segs, max(1, segs - 1), 1][lod]
        for j in range(count):
            az = 2 * math.pi * j / count + rnd.uniform(-0.3, 0.3)
            Lj = L * rnd.uniform(0.75, 1.15) * (1.0 if lod == 0 else 1.08)
            t0 = rnd.uniform(*tilt)
            b = (math.cos(az) * spread, math.sin(az) * spread, lift * rnd.uniform(0.5, 1.2))
            leaf(m, b, az, t0, t0 + droop * rnd.uniform(0.6, 1.2), Lj, Lj * asp * Wk * (1.15 if lod == 2 else 1.0),
                 (u0, u1, vb, vt), sg, roll=rnd.uniform(-roll, roll), up_bias=up_bias)
    return make


def grass_clump(cells, ncards):
    """A tussock of crossed cards, each showing one whole cell of a 4x1 grass atlas."""
    def make(m, rnd, lod, img):
        k = [ncards, max(2, ncards - 1), 2][lod]
        for j in range(k):
            c = cells[(j + rnd.randrange(len(cells))) % len(cells)]
            az = math.pi * j / k + rnd.uniform(-0.2, 0.2)
            h = rnd.uniform(0.6, 0.85)
            u0, u1 = c / 4 + 0.004, (c + 1) / 4 - 0.004
            leaf(m, (0, 0, -0.02), az, rnd.uniform(-8, 8), rnd.uniform(-10, 10), h, h, (u0, u1, 0.995, 0.005), 1,
                 up_bias=0.7)
    return make


def dragon_tree(m, rnd, lod, img):
    """Dracaena: a slim, slightly leaning trunk that forks into 3-4 branches, each ending in a rosette of
    strap leaves. Atlas: leaves in u 0..0.75 (5 columns), bark in u 0.75..1."""
    sides = [7, 5, 4][lod]
    H = rnd.uniform(2.4, 3.1)
    lean = (rnd.uniform(-0.25, 0.25), rnd.uniform(-0.25, 0.25))
    trunk = [(lean[0] * (z / H) ** 2, lean[1] * (z / H) ** 2, z) for z in np.linspace(-0.1, H, [6, 4, 3][lod])]
    tube(m, trunk, [0.1 - 0.035 * (k / (len(trunk) - 1)) for k in range(len(trunk))], sides, (0.76, 0.99))
    tips = []
    nb = rnd.choice([3, 3, 4])
    for b in range(nb):
        az = 2 * math.pi * b / nb + rnd.uniform(-0.4, 0.4)
        z0 = H * rnd.uniform(0.62, 0.8)
        p0 = np.array([lean[0] * (z0 / H) ** 2, lean[1] * (z0 / H) ** 2, z0])
        L = rnd.uniform(0.6, 1.0)
        p1 = p0 + np.array([math.cos(az) * L * 0.55, math.sin(az) * L * 0.55, L * 0.5])
        p2 = p1 + np.array([math.cos(az) * L * 0.25, math.sin(az) * L * 0.25, L * 0.55])
        tube(m, [p0, p1, p2], [0.055, 0.045, 0.035], max(3, sides - 2), (0.76, 0.99))
        tips.append(p2)
    tips.append(np.array(trunk[-1]))
    col_w = 0.75 / 5
    nl = [17, 10, 6][lod]
    sg = [2, 1, 1][lod]
    for tip in tips:
        for j in range(nl):
            az = 2 * math.pi * j / nl + rnd.uniform(-0.25, 0.25)
            ring = j % 3
            c = rnd.randrange(5)
            u0, u1 = c * col_w + 0.012, (c + 1) * col_w - 0.012
            t0 = [8, 35, 60][ring] + rnd.uniform(-8, 8)
            L = rnd.uniform(0.8, 1.15)
            leaf(m, tip, az, t0, t0 + 50, L, 0.13 * (1.3 if lod else 1.0), (u0, u1, 0.99, 0.01), sg, up_bias=0.5)


def bark_strip(w, h, seed=3):
    rng = np.random.default_rng(seed)
    n = rng.normal(0, 1, (h // 8, w // 2))
    n = np.asarray(Image.fromarray(((n - n.min()) / (np.ptp(n)) * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC),
                   float) / 255
    stripes = 0.5 + 0.5 * np.sin(np.linspace(0, 40 * np.pi, h))[:, None] * 0.35
    v = 0.55 * n + 0.45 * stripes
    col = np.stack([0.36 + 0.16 * v, 0.31 + 0.12 * v, 0.24 + 0.08 * v], -1)
    rgba = np.concatenate([np.clip(col * 255, 0, 255), np.full((h, w, 1), 255.0)], -1).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def atlas(out, aid, name, cells_imgs, grid, cell_px, what, look=None):
    folder = out / aid
    folder.mkdir(parents=True, exist_ok=True)
    cols, rows = grid
    A = Image.new("RGBA", (cols * cell_px, rows * cell_px), (0, 0, 0, 0))
    for k, im in enumerate(cells_imgs):
        A.paste(im.resize((cell_px, cell_px), Image.LANCZOS), ((k % cols) * cell_px, (k // cols) * cell_px))
    if look:
        A = grade(A, **look)
    A.save(folder / "base.png")
    orm_const(folder / "orm.jpg", 255, 0.8)
    save_asset(folder, {"id": aid, "name": name, "type": "atlas", "source": SRC.format(what=what),
                        "maps": {"base": "base.png", "orm": "orm.jpg"}, "grid": list(grid), "lods": []})


# ------------------------------------------------------------------------------------------ ground
def surface(out, src, aid, name, tile_m, strength, rough, look=None):
    """A seamless ground photograph plus a normal map and AO/roughness map derived from its brightness."""
    folder = out / aid
    folder.mkdir(parents=True, exist_ok=True)
    im = Image.open(src).convert("RGB")
    if look:
        im = grade(im, **look)
    im.save(folder / "base.jpg", quality=92)
    lum = np.asarray(im.convert("L"), float) / 255.0

    def wblur(a, r):                                   # blur that wraps around, so the maps stay seamless
        t = np.tile(a, (3, 3))
        b = np.asarray(Image.fromarray((t * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(r)), float) / 255
        h, w = a.shape
        return b[h:2 * h, w:2 * w]
    h = wblur(lum, 1.2) - wblur(lum, 24) * 0.6
    gx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * strength
    gy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * strength
    nrm = np.stack([-gx, gy, np.ones_like(h)], -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    Image.fromarray(((nrm * 0.5 + 0.5) * 255).astype(np.uint8)).save(folder / "normal.jpg", quality=92)
    ao = np.clip(1.0 - 2.2 * np.clip(wblur(lum, 6) - lum, 0, 1), 0.45, 1.0)
    orm = np.stack([ao, np.full_like(ao, rough), np.zeros_like(ao)], -1)
    Image.fromarray((orm * 255).astype(np.uint8)).save(folder / "orm.jpg", quality=92)
    save_asset(folder, {"id": aid, "name": name, "type": "surface",
                        "source": SRC.format(what="gpt-image-2 seamless ground photograph"),
                        "maps": {"base": "base.jpg", "normal": "normal.jpg", "orm": "orm.jpg"}, "tile_m": tile_m,
                        "lods": []})


# ------------------------------------------------------------------------------------------ 3D models
def model_asset(out, glb, aid, name, size, along, tris, tex_px, rough, sink=0.0):
    """Hunyuan mesh -> grounded, sized (``along`` = 'h' largest horizontal side, 'z' height), decimated LODs."""
    import meshoptimizer as mo
    import trimesh
    folder = out / aid
    folder.mkdir(parents=True, exist_ok=True)
    mesh = trimesh.load(glb, force="mesh", process=False)
    V = np.asarray(mesh.vertices, np.float64)
    V = np.stack([V[:, 0], -V[:, 2], V[:, 1]], 1)               # glTF Y-up -> Z-up
    UV = np.asarray(mesh.visual.uv, np.float32).copy()
    UV[:, 1] = 1.0 - UV[:, 1]                                     # trimesh flips v on load; back to glTF
    F = np.asarray(mesh.faces, np.uint32)
    lo, hi = V.min(0), V.max(0)
    ext = hi - lo
    k = size / (max(ext[0], ext[1]) if along == "h" else ext[2])
    V = (V - np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + sink * ext[2]])) * k
    tex = mesh.visual.material.baseColorTexture.convert("RGB")
    tex.resize((tex_px, tex_px), Image.LANCZOS).save(folder / "base.jpg", quality=90)
    orm_const(folder / "orm.jpg", 255, rough)
    lods = []
    for li, target in enumerate(tris):
        idx = F.ravel().copy()
        if target * 3 < len(idx):
            dst = np.zeros_like(idx)
            n = mo.simplify(dst, idx, V.astype(np.float32), target_index_count=target * 3,
                            target_error=0.05 if li == 0 else 0.3)
            idx = dst[:n]
        used = np.unique(idx)
        remap = np.full(len(V), -1, np.int64)
        remap[used] = np.arange(len(used))
        P, T, I = V[used], UV[used], remap[idx].reshape(-1, 3)
        key = np.round(P / 1e-4).astype(np.int64)                 # smooth normals welded across UV seams
        _, inv = np.unique(key, axis=0, return_inverse=True)
        inv = inv.ravel()
        fn = np.cross(P[I[:, 1]] - P[I[:, 0]], P[I[:, 2]] - P[I[:, 0]])
        acc = np.zeros((inv.max() + 1, 3))
        for c in range(3):
            np.add.at(acc, inv[I[:, c]], fn)
        N = acc[inv]
        N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
        f = f"lod{li}.glb"
        write_glb(folder / f, P, N, T, I)
        lods.append({"file": f, "glb": f, "triangles": int(len(I)), "size_m": (P.max(0) - P.min(0)).round(3).tolist()})
    save_asset(folder, {"id": aid, "name": name, "type": "3d", "source": SRC.format(what="Hunyuan3D v3 image-to-3D"),
                        "maps": {"base": "base.jpg", "orm": "orm.jpg"}, "lods": lods})
    return lods


def main(tex: Path, models: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    T = lambda n: tex / f"{n}.png"  # noqa: E731
    plant_asset(out, T("fern"), "free_fern", "Fern", rosette(13, 1.05, (22, 50), 40, 3, spread=0.03),
                look={"mul": (0.5, 0.62, 0.4), "sat": 1.15})
    plant_asset(out, T("philodendron"), "free_philodendron", "Philodendron",
                rosette(11, 0.55, (40, 66), 18, 2, spread=0.06, lift=0.02))
    plant_asset(out, T("calathea"), "free_calathea", "Prayer plant", rosette(7, 0.42, (12, 38), 22, 2, spread=0.03))
    plant_asset(out, T("groundcover"), "free_groundcover", "Creeping ground cover",
                rosette(11, 0.3, (55, 78), 15, 2, spread=0.04), look={"mul": (0.78, 0.84, 0.72)})
    leaves = Image.open(T("dracaena")).convert("RGBA")
    u0, u1 = bbox_u(leaves)
    leaves = leaves.crop((int(u0 * leaves.width), 0, int(u1 * leaves.width), leaves.height)).resize((768, 1024), Image.LANCZOS)
    at = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    at.paste(leaves, (0, 0))
    at.paste(bark_strip(256, 1024), (768, 0))
    plant_asset(out, None, "free_dragon_tree", "Dragon tree (Dracaena)", dragon_tree, variants="AB", img=at)
    grass = [Image.open(T(n)).convert("RGBA") for n in ("grass_a", "grass_b", "grass_c")]
    cells = grass + [grass[1].transpose(Image.FLIP_LEFT_RIGHT)]
    atlas(out, "free_grass_cards", "Dry savannah grass", cells, (4, 1), 512, "gpt-image-2 grass photographs")
    at = Image.open(out / "free_grass_cards" / "base.png")
    plant_asset(out, None, "free_grass_clump", "Dry grass tussock", grass_clump([0, 1, 2, 3], 4), img=at,
                what="gpt-image-2 grass photographs")
    atlas(out, "free_seaweed_cards", "Seaweed", [Image.open(T("sargassum")).convert("RGBA"),
                                                  Image.open(T("algae")).convert("RGBA")], (2, 1), 512,
          "gpt-image-2 seaweed photographs", look={"mul": (0.78, 0.8, 0.7)})
    surface(out, T("savannah_soil"), "free_savannah_soil", "Dry savannah soil", 3.0, 9.0, 0.92,
            look={"sat": 0.5, "toward": (190, 165, 125), "k": 0.3, "mul": (1.04, 1.04, 1.04)})
    surface(out, T("reef_sand"), "free_reef_sand", "Coral sand", 2.5, 7.0, 0.85)
    M = lambda n: models / f"{n}.glb"  # noqa: E731
    model_asset(out, M("iceberg_a"), "free_iceberg_a", "Iceberg", 11.0, "h", (9000, 2400), 2048, 0.35)
    model_asset(out, M("iceberg_tab"), "free_iceberg_tabular", "Tabular iceberg", 24.0, "h", (9000, 2400), 2048, 0.35)
    model_asset(out, M("bommie"), "free_reef_bommie", "Coral bommie", 5.0, "h", (10000, 2600), 2048, 0.8)
    model_asset(out, M("wreck"), "free_reef_wreck", "Sunken boat wreck", 13.0, "h", (16000, 4000), 2048, 0.75)
    model_asset(out, M("coral_colony"), "free_reef_coral_colony", "Coral colony", 1.4, "h", (5000, 1400), 1024, 0.7)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
