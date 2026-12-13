"""Procedural shape builders for environment assets (Blender Python).

Every builder returns a dense *high* object in metres, Z-up, ground at z = 0, centred on the origin.
``build.py`` turns it into a light, baked game asset.
"""

from __future__ import annotations

import math
import random

import bpy
import bmesh
import numpy as np
from mathutils import Euler, Matrix, Vector

from . import core


def _box(size, loc=(0, 0, 0), rot=(0, 0, 0), bevel=0.0, name="box"):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Euler(rot).to_matrix(), verts=bm.verts)
    bmesh.ops.translate(bm, vec=Vector(loc), verts=bm.verts)
    o = core.mesh_from_bmesh(bm, name)
    if bevel > 0:
        m = o.modifiers.new("bev", "BEVEL")
        m.width = bevel
        m.segments = 3
        m.limit_method = "NONE"
        core.apply_modifiers(o)
    return o


def _ico(radius, loc=(0, 0, 0), scale=(1, 1, 1), subdiv=4, name="ico"):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=radius)
    bmesh.ops.scale(bm, vec=Vector(scale), verts=bm.verts)
    bmesh.ops.translate(bm, vec=Vector(loc), verts=bm.verts)
    return core.mesh_from_bmesh(bm, name)


def _displace(obj, tex_type: str, size: float, strength: float, mid: float = 0.5, seed: int = 0, **tex_props):
    """Displace with a Blender procedural texture in the object's local space (fast, C-side)."""
    tex = bpy.data.textures.new(f"d{seed}_{tex_type}", tex_type)
    tex.noise_scale = size
    for k, v in tex_props.items():
        setattr(tex, k, v)
    m = obj.modifiers.new("disp", "DISPLACE")
    m.texture = tex
    m.texture_coords = "OBJECT" if False else "LOCAL"
    m.strength = strength
    m.mid_level = mid
    # Offset the texture per seed by moving the mesh, displacing, and moving it back.
    off = Vector((seed * 7.31, seed * 3.17, seed * 5.53))
    core.set_verts(obj, core.verts(obj) + np.array(off))
    core.apply_modifiers(obj)
    core.set_verts(obj, core.verts(obj) - np.array(off))


def _subdivide(obj, levels: int = 2) -> None:
    m = obj.modifiers.new("sub", "SUBSURF")
    m.levels = levels
    m.render_levels = levels
    core.apply_modifiers(obj)


def _flatten_bottom(obj, z0: float = 0.0) -> None:
    V = core.verts(obj)
    V[:, 2] = np.maximum(V[:, 2], z0)
    core.set_verts(obj, V)


# ------------------------------------------------------------------------------------------ rocks
def granite_tor(seed: int, height: float = 4.0, width: float = 3.5, tiers: int = 4, voxel: float = 0.045):
    """A weathered granite tor: a stack of rounded, joint-bounded blocks (as on the Canadian Shield or in
    Svalbard's frost-shattered outcrops), with sheeting joints, a broad base and a slumped apron."""
    rnd = random.Random(seed)
    parts = []
    z = -0.4
    w, d = width, width * rnd.uniform(0.6, 0.85)
    for k in range(tiers):
        th = height / tiers * rnd.uniform(0.75, 1.25)
        cols = 1 if k >= tiers - 1 else rnd.choice([1, 2, 2, 3])
        for c in range(cols):
            bw = w / cols * rnd.uniform(0.85, 1.05)
            bx = (c - (cols - 1) / 2) * w / cols + rnd.uniform(-0.12, 0.12) * w
            by = rnd.uniform(-0.1, 0.1) * d
            rot = (rnd.uniform(-0.06, 0.06), rnd.uniform(-0.07, 0.07), rnd.uniform(-0.25, 0.25))
            parts.append(_box((bw, d * rnd.uniform(0.85, 1.05), th), (bx, by, z + th / 2), rot,
                              bevel=min(bw, th) * 0.16, name=f"blk{k}{c}"))
        z += th * 0.86
        w *= rnd.uniform(0.6, 0.85)
        d *= rnd.uniform(0.65, 0.9)
    # Frost-shattered talus apron around the base.
    for i in range(rnd.randint(5, 9)):
        a = rnd.uniform(0, 2 * math.pi)
        r = width * rnd.uniform(0.45, 0.75)
        s = rnd.uniform(0.25, 0.6)
        parts.append(_box((s * 1.3, s, s * 0.7), (math.cos(a) * r, math.sin(a) * r, s * 0.15),
                          (rnd.uniform(-0.4, 0.4), rnd.uniform(-0.4, 0.4), rnd.uniform(0, 3)), bevel=s * 0.25,
                          name=f"talus{i}"))
    obj = core.join(parts, f"tor{seed}")
    core.voxel_remesh(obj, voxel * 2.5)             # fuse the blocks where they touch
    _subdivide(obj, 1)
    _displace(obj, "CLOUDS", 1.6, 0.45, seed=seed, noise_depth=2)
    core.voxel_remesh(obj, voxel)
    _displace(obj, "CLOUDS", 0.6, 0.14, seed=seed + 3, noise_depth=3)
    _displace(obj, "VORONOI", 0.35, 0.05, seed=seed + 1, distance_metric="DISTANCE")
    _displace(obj, "CLOUDS", 0.12, 0.025, seed=seed + 2, noise_depth=2)
    _flatten_bottom(obj, -0.4)
    core.ground_to_zero(obj, sink=0.0)
    V = core.verts(obj)
    V[:, 2] -= 0.4
    core.set_verts(obj, V)                         # 0.4 m buried below the ground plane
    return obj


def boulder(seed: int, size: float = 1.6, flat: float = 0.7, voxel: float = 0.025):
    """A rounded glacial erratic: a lumpy, slightly flattened ellipsoid with a couple of fractured faces."""
    rnd = random.Random(seed)
    o = _ico(size / 2, scale=(1.0, rnd.uniform(0.7, 0.95), flat * rnd.uniform(0.85, 1.1)), subdiv=5)
    _displace(o, "CLOUDS", 0.7, size * 0.28, seed=seed, noise_depth=2)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    for _ in range(rnd.randint(4, 7)):              # fracture planes: flat, slightly rounded facets
        n = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-0.3, 0.9))).normalized()
        cut = size * rnd.uniform(0.24, 0.36)
        for v in bm.verts:
            d = v.co.dot(n)
            if d > cut:
                v.co -= n * (d - cut) * 0.97
    bm.to_mesh(o.data)
    bm.free()
    core.voxel_remesh(o, voxel)
    _displace(o, "VORONOI", 0.3, size * 0.03, seed=seed + 1)
    _displace(o, "CLOUDS", 0.08, size * 0.012, seed=seed + 2, noise_depth=2)
    core.ground_to_zero(o)
    V = core.verts(o)
    V[:, 2] -= size * flat * 0.18                  # part-buried
    core.set_verts(o, V)
    return o


def scree(seed: int, radius: float = 1.4, count: int = 26, voxel: float = 0.012):
    """A patch of frost-shattered angular stones and pebbles."""
    rnd = random.Random(seed)
    parts = []
    for i in range(count):
        a, r = rnd.uniform(0, 2 * math.pi), radius * math.sqrt(rnd.random())
        s = rnd.uniform(0.05, 0.22) * (1.4 if rnd.random() < 0.15 else 1.0)
        parts.append(_box((s * rnd.uniform(0.8, 1.6), s * rnd.uniform(0.7, 1.2), s * rnd.uniform(0.35, 0.7)),
                          (math.cos(a) * r, math.sin(a) * r, s * 0.12),
                          (rnd.uniform(-0.4, 0.4), rnd.uniform(-0.4, 0.4), rnd.uniform(0, 3.1)),
                          bevel=s * 0.12, name=f"st{i}"))
    o = core.join(parts, f"scree{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.06, 0.012, seed=seed, noise_depth=2)
    core.ground_to_zero(o, sink=0.03)
    return o


# -------------------------------------------------------------------------------------------- ice
def pressure_ridge(seed: int, length: float = 9.0, height: float = 1.9, voxel: float = 0.04):
    """Sea-ice pressure ridge: a jumbled line of tilted, broken ice slabs pushed up where floes collided."""
    rnd = random.Random(seed)
    parts = []
    n = int(length / 0.75)
    for i in range(n):
        x = -length / 2 + (i + rnd.uniform(-0.3, 0.3)) * length / n
        env = math.sin(math.pi * (i + 0.5) / n) ** 0.6
        for _ in range(rnd.randint(1, 2)):
            w, th = rnd.uniform(0.7, 1.4), rnd.uniform(0.18, 0.35)
            hgt = height * env * rnd.uniform(0.55, 1.1)
            tilt = rnd.uniform(0.5, 1.25) * rnd.choice([-1, 1])
            parts.append(_box((w, hgt * 1.6, th), (x, rnd.uniform(-0.35, 0.35), hgt * 0.35),
                              (tilt, rnd.uniform(-0.3, 0.3), rnd.uniform(-0.35, 0.35)), bevel=th * 0.25,
                              name=f"slab{i}"))
    # Rubble field of small blocks either side.
    for i in range(int(length * 2.2)):
        s = rnd.uniform(0.18, 0.45)
        parts.append(_box((s * 1.3, s, s * 0.7), (rnd.uniform(-length / 2, length / 2), rnd.uniform(-1.4, 1.4), s * 0.1),
                          (rnd.uniform(-0.5, 0.5), rnd.uniform(-0.5, 0.5), rnd.uniform(0, 3)), bevel=s * 0.15,
                          name=f"rub{i}"))
    o = core.join(parts, f"ridge{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.5, 0.06, seed=seed, noise_depth=2)
    _flatten_bottom(o, 0.0)
    core.ground_to_zero(o, sink=0.25)
    return o


def ice_block(seed: int, size: float = 1.3, voxel: float = 0.025):
    rnd = random.Random(seed)
    o = _box((size, size * rnd.uniform(0.6, 0.9), size * rnd.uniform(0.45, 0.7)), (0, 0, 0),
             (rnd.uniform(-0.2, 0.2), rnd.uniform(-0.2, 0.2), 0), bevel=size * 0.08)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    for _ in range(3):
        n = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-0.3, 0.8))).normalized()
        cut = size * rnd.uniform(0.25, 0.4)
        for v in bm.verts:
            d = v.co.dot(n)
            if d > cut:
                v.co -= n * (d - cut)
    bm.to_mesh(o.data)
    bm.free()
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.25, size * 0.04, seed=seed, noise_depth=2)
    core.ground_to_zero(o, sink=size * 0.15)
    return o


def _flat_uv(obj, uv) -> None:
    layer = obj.data.uv_layers.new(name="UVMap")
    for d in layer.data:
        d.uv = uv


# --------------------------------------------------------------------------------------- tundra
def cushion_mat(seed: int, width: float = 1.3, height: float = 0.22, voxel: float = 0.018):
    """Low cushion/mat of dwarf shrubs (crowberry, dwarf birch, bearberry, moss campion): a lumpy dome made of
    many small rounded clumps; the leafy surface detail is carried by the baked normal map."""
    rnd = random.Random(seed)
    parts = []
    for i in range(rnd.randint(16, 24)):           # many overlapping lumps, lower towards the rim
        a, r = rnd.uniform(0, 2 * math.pi), width * 0.4 * math.sqrt(rnd.random())
        s = rnd.uniform(0.22, 0.4) * width
        h = height * rnd.uniform(0.6, 1.0) * (1 - 0.6 * r / width)
        parts.append(_ico(s / 2, (math.cos(a) * r, math.sin(a) * r, 0), (1, rnd.uniform(0.8, 1.0), 2 * h / s),
                          subdiv=3, name=f"c{i}"))
    o = core.join(parts, f"mat{seed}")
    core.voxel_remesh(o, voxel * 3)                 # fuse the lumps into one continuous mat
    _displace(o, "CLOUDS", 0.4, 0.04, seed=seed + 5, noise_depth=2)
    core.voxel_remesh(o, voxel)
    _displace(o, "VORONOI", 0.035, 0.02, seed=seed, distance_metric="DISTANCE")
    _displace(o, "CLOUDS", 0.15, 0.03, seed=seed + 1, noise_depth=2)
    _flatten_bottom(o, -0.02)
    core.ground_to_zero(o, sink=0.04)
    return o


def tussock(seed: int, height: float = 0.55, blades: int = 140, heads: int = 14):
    """Cotton-grass (Eriophorum) tussock: a dense fountain of thin blades from a raised base, with a few
    stems carrying white cottony seed heads. Built light (no high/low split): ~2-3k triangles."""
    rnd = random.Random(seed)
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new("UVMap")

    def blade(x, y, ang, lean, length, width, segs=4):
        cos_a, sin_a = math.cos(ang), math.sin(ang)
        prev = None
        for s in range(segs + 1):
            t = s / segs
            r = lean * length * t * t
            z = length * (t - 0.35 * lean * t * t)
            w = width * (1 - t) ** 0.8
            cx, cy = x + cos_a * r, y + sin_a * r
            px, py = -sin_a * w / 2, cos_a * w / 2
            a = bm.verts.new((cx - px, cy - py, z))
            b = bm.verts.new((cx + px, cy + py, z))
            if prev:
                f = bm.faces.new((prev[0], prev[1], b, a))
                for loop, (u, v) in zip(f.loops, ((0, t - 1 / segs), (1, t - 1 / segs), (1, t), (0, t))):
                    loop[uv].uv = (u * 0.5, v)          # blades use the left half of the texture
            prev = (a, b)

    for i in range(blades):
        a, r = rnd.uniform(0, 2 * math.pi), 0.09 * math.sqrt(rnd.random())
        blade(math.cos(a) * r, math.sin(a) * r, a + rnd.uniform(-0.4, 0.4), rnd.uniform(0.25, 0.95),
              height * rnd.uniform(0.55, 1.05), rnd.uniform(0.008, 0.014))
    me = bpy.data.meshes.new("tussock")
    bm.to_mesh(me)
    bm.free()
    o = core.link(bpy.data.objects.new(f"tussock{seed}", me))
    parts = [o]
    for i in range(heads):                          # stems + cotton heads (right half of the texture)
        a = rnd.uniform(0, 2 * math.pi)
        lean = rnd.uniform(0.05, 0.22)
        hgt = height * rnd.uniform(0.95, 1.35)
        top = (math.cos(a) * lean * hgt, math.sin(a) * lean * hgt, hgt)
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=False, segments=4, radius1=0.004, radius2=0.003, depth=hgt)
        bmesh.ops.translate(bm, vec=Vector((0, 0, hgt / 2)), verts=bm.verts)
        for v in bm.verts:
            k = v.co.z / hgt
            v.co.x += top[0] * k
            v.co.y += top[1] * k
        st = core.mesh_from_bmesh(bm, f"stem{i}")
        head = _ico(rnd.uniform(0.022, 0.032), top, (1, 1, 1.25), subdiv=1, name=f"head{i}")
        _displace(head, "CLOUDS", 0.01, 0.012, seed=seed + i, noise_depth=1)
        _flat_uv(st, (0.75, 0.25))                  # stem: right half, lower band (olive-brown)
        _flat_uv(head, (0.75, 0.8))                 # cotton head: right half, upper band (white)
        parts += [st, head]
    o = core.join(parts, f"tussock{seed}")
    return o




# ------------------------------------------------------------------------------------------ reef
def brain_coral(seed: int, size: float = 1.4, height: float = 0.75, voxel: float = 0.012):
    """Brain coral head: a broad dome covered in meandering ridges and valleys (MARBLE bands, distorted)."""
    rnd = random.Random(seed)
    o = _ico(size / 2, scale=(1.0, rnd.uniform(0.8, 0.95), 2 * height / size), subdiv=6)
    _displace(o, "CLOUDS", 0.6, size * 0.12, seed=seed, noise_depth=2)
    _flatten_bottom(o, -size * 0.05)
    core.voxel_remesh(o, voxel)
    # Meandering valleys: the zero-set of a (domain-warped) noise field is a maze of winding lines.
    from mathutils import noise as mn
    V, N = core.verts(o), core.normals(o)
    off = Vector((seed * 1.7, seed * 2.3, seed * 0.9))
    freq = 9.0 / size
    d = np.empty(len(V))
    for i, p in enumerate(V):
        q = Vector(p) * freq + off
        q += mn.noise_vector(q * 0.35) * 0.9
        n = mn.noise(q)
        d[i] = math.exp(-(n / 0.16) ** 2)
    core.set_verts(o, V - N * (d * size * 0.03)[:, None])
    _displace(o, "CLOUDS", 0.02, size * 0.004, seed=seed + 2, noise_depth=1)
    core.ground_to_zero(o, sink=0.05)
    return o


def boulder_coral(seed: int, size: float = 1.8, height: float = 1.0, voxel: float = 0.015):
    """Massive boulder coral (Porites): a lumpy hemisphere made of fused lobes with a knobbly skin."""
    rnd = random.Random(seed)
    parts = [_ico(size / 2, scale=(1, 0.9, 2 * height / size), subdiv=4, name="core")]
    for i in range(rnd.randint(5, 9)):
        a = rnd.uniform(0, 2 * math.pi)
        r = size * rnd.uniform(0.15, 0.38)
        s = size * rnd.uniform(0.25, 0.45)
        parts.append(_ico(s / 2, (math.cos(a) * r, math.sin(a) * r, height * rnd.uniform(0.2, 0.6)),
                          (1, 1, rnd.uniform(0.8, 1.2)), subdiv=3, name=f"lobe{i}"))
    o = core.join(parts, f"porites{seed}")
    core.voxel_remesh(o, voxel * 3)
    _displace(o, "CLOUDS", 0.5, size * 0.06, seed=seed, noise_depth=2)
    core.voxel_remesh(o, voxel)
    _displace(o, "VORONOI", 0.05 * size, size * 0.018, seed=seed + 1, distance_metric="DISTANCE")
    _flatten_bottom(o, 0.0)
    core.ground_to_zero(o, sink=0.08)
    return o


def bommie(seed: int, size: float = 4.0, height: float = 2.4, voxel: float = 0.04):
    """Reef bommie: an irregular mound of dead-coral limestone with ledges, holes and overhangs."""
    rnd = random.Random(seed)
    parts = []
    for i in range(rnd.randint(7, 11)):
        a, r = rnd.uniform(0, 2 * math.pi), size * 0.32 * math.sqrt(rnd.random())
        s = size * rnd.uniform(0.25, 0.5)
        z = height * rnd.uniform(0.0, 0.7) * (1 - r / size)
        parts.append(_ico(s / 2, (math.cos(a) * r, math.sin(a) * r, z), (1, rnd.uniform(0.7, 1.0), rnd.uniform(0.5, 0.9)),
                          subdiv=3, name=f"m{i}"))
    o = core.join(parts, f"bommie{seed}")
    core.voxel_remesh(o, voxel * 2.5)
    _displace(o, "CLOUDS", 1.2, size * 0.1, seed=seed, noise_depth=2)
    core.voxel_remesh(o, voxel)
    _displace(o, "VORONOI", 0.3, size * 0.03, seed=seed + 1, distance_metric="DISTANCE")
    _displace(o, "CLOUDS", 0.08, size * 0.008, seed=seed + 2, noise_depth=2)
    _flatten_bottom(o, -0.3)
    core.ground_to_zero(o, sink=0.3)
    return o


def table_coral(seed: int, radius: float = 0.9, voxel: float = 0.012):
    """Tabletop Acropora: a short thick stalk under 1-3 broad, slightly dished plates with scalloped,
    lobed rims and a rough top of fused branchlets."""
    rnd = random.Random(seed)
    parts = []
    stalk_h = radius * rnd.uniform(0.35, 0.5)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=radius * 0.16, radius2=radius * 0.1, depth=stalk_h)
    bmesh.ops.translate(bm, vec=Vector((0, 0, stalk_h / 2)), verts=bm.verts)
    parts.append(core.mesh_from_bmesh(bm, "stalk"))
    plates = rnd.randint(1, 3)
    for k in range(plates):
        R = radius * (1.0 if k == 0 else rnd.uniform(0.45, 0.7))
        cx = 0 if k == 0 else rnd.uniform(-0.45, 0.45) * radius
        cy = 0 if k == 0 else rnd.uniform(-0.45, 0.45) * radius
        cz = stalk_h + (0 if k == 0 else rnd.uniform(-0.12, 0.08) * radius)
        bm = bmesh.new()
        segs, rings = 72, 10
        lobes = rnd.randint(5, 9)
        ph = rnd.uniform(0, 6.28)
        grid = []
        for i in range(rings + 1):
            row = []
            t = i / rings
            for j in range(segs):
                a = j / segs * 2 * math.pi
                rr = R * t * (1 + 0.1 * math.sin(lobes * a + ph) + 0.05 * math.sin(2.7 * lobes * a)) if i else 0.0
                z = cz + 0.18 * R * t * t + 0.02 * R * math.sin(5 * a) * t      # dished, wavy rim
                row.append(bm.verts.new((cx + rr * math.cos(a), cy + rr * math.sin(a), z)))
                if i == 0:
                    break
            grid.append(row)
        for j in range(segs):
            bm.faces.new((grid[0][0], grid[1][j], grid[1][(j + 1) % segs]))
        for i in range(1, rings):
            for j in range(segs):
                bm.faces.new((grid[i][j], grid[i + 1][j], grid[i + 1][(j + 1) % segs], grid[i][(j + 1) % segs]))
        o = core.mesh_from_bmesh(bm, f"plate{k}")
        m = o.modifiers.new("solid", "SOLIDIFY")
        m.thickness = R * 0.07
        m.offset = -1
        core.apply_modifiers(o)
        parts.append(o)
    o = core.join(parts, f"table{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "VORONOI", 0.025, 0.012, seed=seed, distance_metric="DISTANCE")    # fused branchlets
    _displace(o, "CLOUDS", 0.25, 0.02, seed=seed + 1, noise_depth=2)
    core.ground_to_zero(o, sink=0.03)
    return o


def leather_coral(seed: int, size: float = 0.8, voxel: float = 0.01):
    """Leather coral (Sarcophyton): a smooth stalk under a broad cap whose rim folds in deep waves."""
    rnd = random.Random(seed)
    h = size * rnd.uniform(0.35, 0.5)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=size * 0.2, radius2=size * 0.17, depth=h)
    bmesh.ops.translate(bm, vec=Vector((0, 0, h / 2)), verts=bm.verts)
    stalk = core.mesh_from_bmesh(bm, "stalk")
    bm = bmesh.new()
    segs, rings = 96, 12
    folds = rnd.randint(6, 9)
    grid = [[bm.verts.new((0, 0, h + size * 0.04))]]
    for i in range(1, rings + 1):
        t = i / rings
        row = []
        for j in range(segs):
            a = j / segs * 2 * math.pi
            r = size / 2 * t
            z = h + size * 0.04 * (1 - t) + size * 0.12 * t ** 2.5 * math.sin(folds * a + rnd.uniform(-0.05, 0.05))
            row.append(bm.verts.new((r * math.cos(a), r * math.sin(a), z)))
        grid.append(row)
    for j in range(segs):
        bm.faces.new((grid[0][0], grid[1][j], grid[1][(j + 1) % segs]))
    for i in range(1, rings):
        for j in range(segs):
            bm.faces.new((grid[i][j], grid[i + 1][j], grid[i + 1][(j + 1) % segs], grid[i][(j + 1) % segs]))
    cap = core.mesh_from_bmesh(bm, "cap")
    m = cap.modifiers.new("solid", "SOLIDIFY")
    m.thickness = size * 0.05
    m.offset = -1
    core.apply_modifiers(cap)
    o = core.join([stalk, cap], f"leather{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.2, size * 0.02, seed=seed, noise_depth=2)
    core.ground_to_zero(o, sink=0.02)
    return o


def seagrass(seed: int, height: float = 0.45, blades: int = 90, radius: float = 0.22):
    """Turtle-grass clump (Thalassia): flat, strap-like blades with rounded tips from a spreading rhizome."""
    rnd = random.Random(seed)
    bm = bmesh.new()
    uv = bm.loops.layers.uv.new("UVMap")
    for i in range(blades):
        a, r = rnd.uniform(0, 2 * math.pi), radius * math.sqrt(rnd.random())
        x, y = math.cos(a) * r, math.sin(a) * r
        ang = rnd.uniform(0, 2 * math.pi)
        lean = rnd.uniform(0.05, 0.35)
        L = height * rnd.uniform(0.5, 1.15)
        w = rnd.uniform(0.008, 0.013)
        cos_a, sin_a = math.cos(ang), math.sin(ang)
        twist = rnd.uniform(0, math.pi)
        prev, segs = None, 5
        for s in range(segs + 1):
            t = s / segs
            rr = lean * L * t * t
            cx, cy, z = x + math.cos(twist) * rr, y + math.sin(twist) * rr, L * t * (1 - 0.25 * lean * t)
            ww = w * (1 if t < 0.85 else (1 - t) / 0.15 * 0.9 + 0.1)
            px, py = -sin_a * ww / 2, cos_a * ww / 2
            va, vb = bm.verts.new((cx - px, cy - py, z)), bm.verts.new((cx + px, cy + py, z))
            if prev:
                f = bm.faces.new((prev[0], prev[1], vb, va))
                for loop, (u, v) in zip(f.loops, ((0, t - 1 / segs), (1, t - 1 / segs), (1, t), (0, t))):
                    loop[uv].uv = (u, v)
            prev = (va, vb)
    me = bpy.data.meshes.new("seagrass")
    bm.to_mesh(me)
    bm.free()
    return core.link(bpy.data.objects.new(f"seagrass{seed}", me))


# ----------------------------------------------------------------------------------------- savannah
def _corestone(seed, size, loc, squash=0.8):
    """One rounded granite corestone with a few flattish joint faces."""
    rnd = random.Random(seed)
    o = _ico(size / 2, loc, (1, rnd.uniform(0.75, 1.0), squash), subdiv=4, name=f"core{seed}")
    bm = bmesh.new()
    bm.from_mesh(o.data)
    c = Vector(loc)
    for _ in range(rnd.randint(2, 4)):
        n = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-0.5, 0.8))).normalized()
        cut = size * rnd.uniform(0.3, 0.42)
        for v in bm.verts:
            d = (v.co - c).dot(n)
            if d > cut:
                v.co -= n * (d - cut) * 0.85
    bm.to_mesh(o.data)
    bm.free()
    return o


def kopje(seed: int, width: float = 6.0, height: float = 3.2, voxel: float = 0.035):
    """Kopje: a pile of huge rounded granite corestones weathered out of the plain, resting on one another
    with dark crevices between, and smaller rocks at the foot."""
    rnd = random.Random(seed)
    parts, placed = [], []
    tries = 0
    while len(placed) < 9 and tries < 400:
        tries += 1
        s = width * rnd.uniform(0.2, 0.38)
        a, r = rnd.uniform(0, 2 * math.pi), width * 0.36 * math.sqrt(rnd.random())
        x, y = math.cos(a) * r, math.sin(a) * r
        z = s * 0.3
        for (px, py, pz, ps) in placed:                       # stack on whatever is underneath
            d = math.hypot(x - px, y - py)
            if d < (s + ps) * 0.42:
                z = max(z, pz + ps * 0.38 + s * 0.3)
        if z > height:
            continue
        if any(math.dist((x, y, z), (px, py, pz)) < (s + ps) * 0.36 for (px, py, pz, ps) in placed):
            continue
        placed.append((x, y, z, s))
        parts.append(_corestone(seed * 31 + len(placed), s, (x, y, z), rnd.uniform(0.7, 0.9)))
    for i in range(rnd.randint(6, 10)):                     # rocks at the foot
        a = rnd.uniform(0, 2 * math.pi)
        r = width * rnd.uniform(0.45, 0.65)
        s = rnd.uniform(0.25, 0.7)
        parts.append(_corestone(seed * 97 + i, s, (math.cos(a) * r, math.sin(a) * r, s * 0.2), 0.7))
    o = core.join(parts, f"kopje{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.6, 0.06, seed=seed, noise_depth=2)
    _displace(o, "CLOUDS", 0.15, 0.025, seed=seed + 1, noise_depth=3)
    _flatten_bottom(o, -0.3)
    core.ground_to_zero(o, sink=0.3)
    return o


def termite_mound(seed: int, height: float = 3.0, base: float = 1.6, voxel: float = 0.03):
    """Cathedral termite mound (Macrotermes): a buttressed, fluted clay spire with secondary turrets."""
    rnd = random.Random(seed)
    parts = []

    def spire(x, y, h, r, lean):
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=r, radius2=r * 0.12, depth=h)
        bmesh.ops.translate(bm, vec=Vector((0, 0, h / 2)), verts=bm.verts)
        for v in bm.verts:
            k = max(v.co.z, 0) / h
            v.co.x += x + lean[0] * k * k * h
            v.co.y += y + lean[1] * k * k * h
        return core.mesh_from_bmesh(bm, "spire")

    parts.append(spire(0, 0, height, base * 0.5, (rnd.uniform(-0.08, 0.08), rnd.uniform(-0.08, 0.08))))
    for i in range(rnd.randint(2, 4)):
        a = rnd.uniform(0, 2 * math.pi)
        r = base * rnd.uniform(0.2, 0.4)
        parts.append(spire(math.cos(a) * r, math.sin(a) * r, height * rnd.uniform(0.35, 0.7), base * rnd.uniform(0.22, 0.32),
                           (math.cos(a) * 0.12, math.sin(a) * 0.12)))
    parts.append(_ico(base * 0.7, (0, 0, 0), (1, rnd.uniform(0.8, 1), 0.35), subdiv=3, name="skirt"))   # spreading base
    o = core.join(parts, f"mound{seed}")
    core.voxel_remesh(o, voxel * 2)
    # Vertical flutes and runnels: stretched noise (squash z so features run up and down).
    V = core.verts(o)
    V[:, 2] *= 0.25
    core.set_verts(o, V)
    _displace(o, "CLOUDS", 0.12, 0.09, seed=seed, noise_depth=2)
    V = core.verts(o)
    V[:, 2] *= 4.0
    core.set_verts(o, V)
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.05, 0.015, seed=seed + 1, noise_depth=2)
    _flatten_bottom(o, -0.15)
    core.ground_to_zero(o, sink=0.15)
    return o


# -------------------------------------------------------------------------------- overhaul assets
def _tube(points, radii, segs=10, name="tube"):
    """A tapered tube through ``points`` (list of 3-vectors) with a radius at each point."""
    bm = bmesh.new()
    rings = []
    for i, (p, r) in enumerate(zip(points, radii)):
        p = Vector(p)
        d = (Vector(points[min(i + 1, len(points) - 1)]) - Vector(points[max(i - 1, 0)])).normalized()
        a = d.cross(Vector((0, 0, 1)) if abs(d.z) < 0.95 else Vector((1, 0, 0))).normalized()
        b = d.cross(a)
        rings.append([bm.verts.new(p + (a * math.cos(t) + b * math.sin(t)) * r)
                      for t in (2 * math.pi * k / segs for k in range(segs))])
    for r0, r1 in zip(rings, rings[1:]):
        for k in range(segs):
            bm.faces.new((r0[k], r0[(k + 1) % segs], r1[(k + 1) % segs], r1[k]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    return core.mesh_from_bmesh(bm, name)


def buttress_tree(seed: int, height: float = 20.0, radius: float = 0.75, roots: int = 6, voxel: float = 0.05):
    """A rainforest giant (kapok / fig): a tall straight trunk rising out of great plank buttress roots
    that fan out several metres and snake away across the ground, plus the stubs of the first limbs."""
    rnd = random.Random(seed)
    parts = []
    lean = (rnd.uniform(-0.02, 0.02), rnd.uniform(-0.02, 0.02))
    pts = [(lean[0] * z * z / height, lean[1] * z * z / height, z) for z in np.linspace(-0.5, height, 14)]
    rad = [radius * (1.0 + 0.5 * math.exp(-max(z, 0) / 1.5)) * (1 - 0.4 * max(z, 0) / height) for z in np.linspace(-0.5, height, 14)]
    parts.append(_tube(pts, rad, 14, "trunk"))
    for k in range(roots):                                # buttresses: thin triangular planks
        a = 2 * math.pi * k / roots + rnd.uniform(-0.3, 0.3)
        reach = radius * rnd.uniform(3.2, 5.5)
        top = rnd.uniform(3.0, 5.5)
        ca, sa = math.cos(a), math.sin(a)
        bm = bmesh.new()
        n = 9
        ridge, ground = [], []
        for i in range(n + 1):
            t = i / n
            r = radius * 0.6 + reach * t
            z = top * (1 - t) ** 1.8                       # concave sweep down from the trunk
            wig = math.sin(t * 5 + k) * 0.12 * t
            x, y = ca * r - sa * wig, sa * r + ca * wig
            ridge.append((x, y, z + 0.12))
            ground.append((x, y, -0.5))
        vr = [bm.verts.new(p) for p in ridge]
        vg = [bm.verts.new(p) for p in ground]
        for i in range(n):
            bm.faces.new((vr[i], vr[i + 1], vg[i + 1], vg[i]))
        plank = core.mesh_from_bmesh(bm, f"plank{k}")
        m = plank.modifiers.new("solid", "SOLIDIFY")       # a closed slab, thick enough to survive remeshing
        m.thickness = 0.3
        m.offset = 0.0
        core.apply_modifiers(plank)
        parts.append(plank)
        # The root carries on across the ground as a snaking surface root.
        px, py, ang = ca * (radius * 0.6 + reach), sa * (radius * 0.6 + reach), a
        rp, rr = [], []
        for i in range(8):
            rp.append((px, py, 0.06 - i * 0.03))
            rr.append(0.22 * (1 - i / 9))
            ang += rnd.uniform(-0.5, 0.5)
            px, py = px + math.cos(ang) * 0.55, py + math.sin(ang) * 0.55
        parts.append(_tube(rp, rr, 8, f"root{k}"))
    for k in range(3):                                    # first limbs, high up
        a = rnd.uniform(0, 2 * math.pi)
        z0 = height * rnd.uniform(0.7, 0.9)
        L = rnd.uniform(3.0, 5.0)
        lp = [(math.cos(a) * L * t, math.sin(a) * L * t, z0 + L * 0.6 * t) for t in np.linspace(0, 1, 5)]
        parts.append(_tube(lp, [radius * 0.4 * (1 - 0.6 * t) for t in np.linspace(0, 1, 5)], 8, f"limb{k}"))
    o = core.join(parts, f"buttress{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.5, 0.05, seed=seed, noise_depth=2)
    _flatten_bottom(o, -0.5)
    V = core.verts(o)
    c = V[V[:, 2] < 1.0][:, :2].mean(0)
    V[:, 0] -= c[0]
    V[:, 1] -= c[1]
    core.set_verts(o, V)                                   # base stays 0.5 m below the ground
    return o


def fallen_log(seed: int, length: float = 5.0, radius: float = 0.35, branches: int = 3, voxel: float = 0.02):
    """A fallen trunk or big branch lying on the ground, slightly bent, with broken branch stubs."""
    rnd = random.Random(seed)
    pts, rad = [], []
    for i in range(9):
        t = i / 8
        pts.append(((t - 0.5) * length, math.sin(t * 2.2 + seed) * length * 0.05, radius * (1 - 0.3 * t) * 0.85))
        rad.append(radius * (1 - 0.45 * t))
    parts = [_tube(pts, rad, 12, "log")]
    for k in range(branches):
        t = rnd.uniform(0.3, 0.95)
        base = Vector(pts[int(t * 8)])
        a = rnd.uniform(-1.2, 1.2) + rnd.choice([0, math.pi])
        L = length * rnd.uniform(0.2, 0.45)
        d = Vector((math.cos(a) * 0.5, math.sin(a), rnd.uniform(0.15, 0.7))).normalized()
        bp = [tuple(base + d * L * u + Vector((0, 0, -0.25 * L * u * u))) for u in np.linspace(0, 1, 5)]
        parts.append(_tube(bp, [radius * 0.4 * (1 - 0.7 * u) for u in np.linspace(0, 1, 5)], 8, f"br{k}"))
    o = core.join(parts, f"log{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.25, radius * 0.12, seed=seed, noise_depth=2)
    core.ground_to_zero(o, sink=radius * 0.2)
    return o


def iceberg(seed: int, width: float = 9.0, height: float = 6.0, voxel: float = 0.07):
    """An iceberg calved from a glacier: tall faceted blocks with one sloping side, a wave-cut notch at the
    waterline and a broad submerged foot (the asset is seated on the sea bed, a couple of metres down)."""
    rnd = random.Random(seed)
    parts = []
    for k in range(rnd.randint(3, 5)):
        w = width * rnd.uniform(0.35, 0.6)
        hgt = height * rnd.uniform(0.5, 1.0)
        parts.append(_box((w, w * rnd.uniform(0.6, 0.9), hgt + 3), (rnd.uniform(-0.25, 0.25) * width,
                          rnd.uniform(-0.2, 0.2) * width, (hgt + 3) / 2 - 3),
                          (rnd.uniform(-0.25, 0.25), rnd.uniform(-0.25, 0.25), rnd.uniform(0, 3)), bevel=w * 0.06,
                          name=f"blk{k}"))
    parts.append(_ico(width * 0.55, (0, 0, -2.2), (1, 0.8, 0.35), subdiv=4, name="foot"))
    o = core.join(parts, f"berg{seed}")
    bm = bmesh.new()
    bm.from_mesh(o.data)
    for _ in range(7):                                    # calving faces
        n = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(0.0, 0.9))).normalized()
        cut = width * rnd.uniform(0.3, 0.45)
        for v in bm.verts:
            d = v.co.dot(n)
            if d > cut:
                v.co -= n * (d - cut)
    bm.to_mesh(o.data)
    bm.free()
    core.voxel_remesh(o, voxel)
    V, N = core.verts(o), core.normals(o)
    notch = np.exp(-((V[:, 2] - 0.15) / 0.35) ** 2) * 0.35          # wave-cut notch at the waterline (z = 0)
    core.set_verts(o, V - N * notch[:, None] * np.clip(1 - np.abs(N[:, 2]), 0, 1)[:, None])
    _displace(o, "CLOUDS", 1.2, 0.25, seed=seed, noise_depth=2)
    _displace(o, "VORONOI", 0.5, 0.06, seed=seed + 1, distance_metric="DISTANCE")
    V = core.verts(o)
    V[:, 2] = np.maximum(V[:, 2], -2.6)
    core.set_verts(o, V)
    return o                                              # z = 0 is the waterline


def reef_spur(seed: int, length: float = 9.0, height: float = 3.2, voxel: float = 0.05):
    """A reef spur: a long buttress of coral limestone built up in overhanging ledges (old plate corals),
    with caves and notches along its flanks - the framework living corals grow on."""
    rnd = random.Random(seed)
    parts = []
    n = int(length / 1.1)
    for i in range(n):
        t = i / max(1, n - 1)
        x = (t - 0.5) * length
        env = math.sin(math.pi * (0.1 + 0.8 * t)) ** 0.7
        z = 0.0
        w = length * 0.3 * env * rnd.uniform(0.8, 1.2)
        for layer in range(rnd.randint(2, 4)):            # stacked ledges, each overhanging the one below
            th = height * env * rnd.uniform(0.2, 0.34)
            lw = w * rnd.uniform(0.75, 1.25)
            parts.append(_ico(1.0, (x + rnd.uniform(-0.3, 0.3), rnd.uniform(-0.4, 0.4), z + th * 0.5),
                              (lw * 0.75, lw * rnd.uniform(0.55, 0.8), th * 0.62), subdiv=3, name=f"l{i}{layer}"))
            z += th * 0.8
            w *= rnd.uniform(0.75, 1.1)
    o = core.join(parts, f"spur{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "VORONOI", 0.9, 0.3, seed=seed, distance_metric="DISTANCE")      # caves and pockets
    _displace(o, "CLOUDS", 0.3, 0.06, seed=seed + 1, noise_depth=3)
    _flatten_bottom(o, -0.3)
    core.ground_to_zero(o, sink=0.3)
    return o


# ------------------------------------------------------------------- licence-free stand-ins (scans)
def stump(seed: int, radius: float = 0.4, height: float = 0.9, voxel: float = 0.02):
    """A rotting tree stump: a short, flaring trunk with a broken, splintered top and roots spreading into
    the ground."""
    rnd = random.Random(seed)
    parts = []
    zs = np.linspace(-0.2, height, 8)
    parts.append(_tube([(0, 0, z) for z in zs], [radius * (1 + 0.6 * math.exp(-max(z, 0) / 0.25)) for z in zs],
                       14, "trunk"))
    for k in range(rnd.randint(4, 6)):
        a = 2 * math.pi * k / 5 + rnd.uniform(-0.4, 0.4)
        L = radius * rnd.uniform(2.0, 3.5)
        pts = [(math.cos(a) * (radius * 0.6 + L * t), math.sin(a) * (radius * 0.6 + L * t), 0.25 * (1 - t) ** 1.5 - 0.05)
               for t in np.linspace(0, 1, 6)]
        parts.append(_tube(pts, [radius * 0.32 * (1 - 0.8 * t) for t in np.linspace(0, 1, 6)], 8, f"r{k}"))
    o = core.join(parts, f"stump{seed}")
    bm = bmesh.new()
    bm.from_mesh(o.data)
    for v in bm.verts:                                   # broken, jagged top
        if v.co.z > height * 0.6:
            a = math.atan2(v.co.y, v.co.x)
            v.co.z = min(v.co.z, height * (0.78 + 0.22 * abs(math.sin(a * 3 + seed))) + rnd.uniform(-0.04, 0.04))
    bm.to_mesh(o.data)
    bm.free()
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.15, 0.03, seed=seed, noise_depth=2)
    core.ground_to_zero(o, sink=0.15)
    return o


def root_patch(seed: int, size: float = 2.4, voxel: float = 0.025):
    """A patch of forest floor crossed by surface roots: a low hummock with several roots snaking over it."""
    rnd = random.Random(seed)
    parts = [_ico(size / 2, (0, 0, -size * 0.2), (1, rnd.uniform(0.6, 0.9), 0.3), subdiv=3, name="mound")]
    for k in range(rnd.randint(4, 7)):
        a, x, y = rnd.uniform(0, 2 * math.pi), rnd.uniform(-0.3, 0.3) * size, rnd.uniform(-0.3, 0.3) * size
        pts = []
        for i in range(8):
            pts.append((x, y, 0.04 + 0.03 * math.sin(i)))
            a += rnd.uniform(-0.45, 0.45)
            x, y = x + math.cos(a) * size * 0.11, y + math.sin(a) * size * 0.11
        parts.append(_tube(pts, [rnd.uniform(0.05, 0.1) * (1 - 0.6 * i / 7) for i in range(8)], 7, f"root{k}"))
    o = core.join(parts, f"roots{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "CLOUDS", 0.2, 0.03, seed=seed, noise_depth=2)
    _flatten_bottom(o, -0.08)
    core.ground_to_zero(o, sink=0.08)
    return o


def starfish(seed: int, radius: float = 0.16, voxel: float = 0.004):
    """A sea star: five tapering, slightly curled arms with a bumpy upper surface."""
    rnd = random.Random(seed)
    parts = [_ico(radius * 0.32, (0, 0, radius * 0.05), (1, 1, 0.45), subdiv=3, name="disc")]
    for k in range(5):
        a = 2 * math.pi * k / 5 + rnd.uniform(-0.12, 0.12)
        curl = rnd.uniform(-0.25, 0.25)
        pts, rr = [], []
        for t in np.linspace(0, 1, 7):
            b = a + curl * t * t
            pts.append((math.cos(b) * radius * t, math.sin(b) * radius * t, radius * 0.06 * (1 - t) + radius * 0.02 * t * t))
            rr.append(radius * 0.17 * (1 - 0.8 * t))
        arm = _tube(pts, rr, 8, f"arm{k}")
        V = core.verts(arm)
        V[:, 2] = np.maximum(V[:, 2], 0.0) * 0.55       # flattened underside
        core.set_verts(arm, V)
        parts.append(arm)
    o = core.join(parts, f"star{seed}")
    core.voxel_remesh(o, voxel)
    _displace(o, "VORONOI", 0.012, radius * 0.03, seed=seed, distance_metric="DISTANCE")
    core.ground_to_zero(o, sink=0.004)
    return o
