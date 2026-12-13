"""Core of the environment asset generator (Blender Python, ``bpy``).

Pipeline for every asset (see ``build.py``):

1. **Sculpt** a dense, high-detail mesh procedurally (blocks, noise displacement, voxel remeshing).
2. **Shade** it with a procedural node material (``materials.py``) - layered noise, strata, cracks,
   lichen, snow that settles on upward faces - evaluated in object space, so no UVs are needed yet.
3. **Retopologise** a light game mesh from it (decimate) and unwrap that.
4. **Bake** the high-detail look onto the game mesh: base colour (with ambient occlusion multiplied
   in), tangent-space normals carrying the sculpted detail, and roughness.
5. **Export** ``lod0.glb`` (+ lighter ``lod1.glb``), ``base.jpg``, ``normal.jpg``, ``orm.jpg`` and an
   ``asset.json`` in the same layout as the scanned assets, so the app places it like any scan.

Everything is seeded: the same recipe and seed always give the same asset.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector, noise

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "env"


# ----------------------------------------------------------------------------------------- scene
def reset() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 8
    sc.render.bake.margin = 6


def link(obj):
    bpy.context.scene.collection.objects.link(obj)
    return obj


def select_only(obj):
    for o in bpy.context.scene.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def mesh_from_bmesh(bm, name: str):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return link(bpy.data.objects.new(name, me))


def apply_modifiers(obj) -> None:
    select_only(obj)
    for m in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)


def join(objs, name: str):
    for o in bpy.context.scene.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    o.name = name
    return o


def voxel_remesh(obj, voxel: float, smooth: bool = True) -> None:
    m = obj.modifiers.new("remesh", "REMESH")
    m.mode = "VOXEL"
    m.voxel_size = voxel
    m.use_smooth_shade = smooth
    apply_modifiers(obj)


def verts(obj) -> np.ndarray:
    a = np.empty(len(obj.data.vertices) * 3)
    obj.data.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def set_verts(obj, V: np.ndarray) -> None:
    obj.data.vertices.foreach_set("co", np.asarray(V, np.float64).reshape(-1))
    obj.data.update()


def normals(obj) -> np.ndarray:
    obj.data.update()
    a = np.empty(len(obj.data.vertices) * 3)
    obj.data.vertices.foreach_get("normal", a)
    return a.reshape(-1, 3)


def fbm3(P: np.ndarray, scale: float, octaves: int = 4, seed: float = 0.0, gain: float = 0.5,
         kind: str = "perlin") -> np.ndarray:
    """Fractal noise at points (N, 3) using Blender's noise (deterministic for a seed offset)."""
    out = np.zeros(len(P))
    amp, freq = 1.0, scale
    off = Vector((seed * 17.31, seed * 3.7, seed * 11.13))
    basis = {"perlin": "PERLIN_ORIGINAL", "voronoi": "VORONOI_F1", "cell": "CELLNOISE"}[kind]
    for _ in range(octaves):
        out += amp * np.array([noise.noise(Vector(p) * freq + off, noise_basis=basis) for p in P])
        amp *= gain
        freq *= 2.03
    return out


def ridged(P: np.ndarray, scale: float, octaves: int = 5, seed: float = 0.0) -> np.ndarray:
    out = np.zeros(len(P))
    amp, freq = 1.0, scale
    off = Vector((seed * 5.1, seed * 9.7, seed * 2.3))
    for _ in range(octaves):
        n = np.array([noise.noise(Vector(p) * freq + off) for p in P])
        out += amp * (1 - np.abs(n)) ** 2
        amp *= 0.5
        freq *= 2.1
    return out


def displace_along_normals(obj, amount: np.ndarray) -> None:
    V, N = verts(obj), normals(obj)
    set_verts(obj, V + N * amount[:, None])


def ground_to_zero(obj, sink: float = 0.0) -> None:
    """Translate so the lowest point is at z = -sink, centred in x/y."""
    V = verts(obj)
    c = (V.min(0) + V.max(0)) / 2
    V[:, 0] -= c[0]
    V[:, 1] -= c[1]
    V[:, 2] -= V[:, 2].min() + sink
    set_verts(obj, V)


def decimate_copy(obj, target_tris: int, name: str):
    select_only(obj)
    bpy.ops.object.duplicate()
    low = bpy.context.view_layer.objects.active
    low.name = name
    tris = sum(len(p.vertices) - 2 for p in low.data.polygons)
    if tris > target_tris:
        m = low.modifiers.new("dec", "DECIMATE")
        m.ratio = max(0.001, target_tris / tris)
        m.use_collapse_triangulate = True
        apply_modifiers(low)
    for p in low.data.polygons:
        p.use_smooth = True
    return low


def unwrap(obj, margin: float = 0.006) -> None:
    select_only(obj)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=margin, area_weight=0.6)
    bpy.ops.object.mode_set(mode="OBJECT")


def triangle_count(obj) -> int:
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


# ------------------------------------------------------------------------------------------ bake
def _bake_target(low, size: int, name: str, colour: bool):
    img = bpy.data.images.new(name, size, size, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    if not low.data.materials:
        low.data.materials.append(bpy.data.materials.new("bake_target"))
    for mat in low.data.materials:
        mat.use_nodes = True
        nt = mat.node_tree
        node = nt.nodes.get("BAKE_IMG") or nt.nodes.new("ShaderNodeTexImage")
        node.name = "BAKE_IMG"
        node.image = img
        nt.nodes.active = node
    return img


def _pixels(img) -> np.ndarray:
    a = np.empty(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(img.size[1], img.size[0], 4)


def bake_maps(high, low, size: int = 1024, ao: float = 0.6, cage: float = 0.06) -> dict:
    """Bake colour/normal/roughness (+AO) from ``high`` onto ``low``'s UVs. Returns numpy images."""
    sc = bpy.context.scene
    bake = sc.render.bake
    bake.use_selected_to_active = True
    bake.cage_extrusion = cage
    bake.max_ray_distance = cage * 3
    for o in sc.objects:
        o.select_set(False)
    high.select_set(True)
    low.select_set(True)
    bpy.context.view_layer.objects.active = low
    out = {}
    img = _bake_target(low, size, "base", True)
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"})
    out["base"] = _pixels(img)[..., :3].copy()
    img = _bake_target(low, size, "rough", False)
    bpy.ops.object.bake(type="ROUGHNESS")
    out["rough"] = _pixels(img)[..., 0].copy()
    img = _bake_target(low, size, "normal", False)
    bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT")
    out["normal"] = _pixels(img)[..., :3].copy()
    if ao > 0:
        sc.cycles.samples = 16
        img = _bake_target(low, size, "ao", False)
        bpy.ops.object.bake(type="AO")
        a = _pixels(img)[..., 0]
        out["base"] = out["base"] * (1 - ao + ao * a[..., None])
        sc.cycles.samples = 8
    return out


def bake_self(obj, size: int = 1024, ao: float = 0.5) -> dict:
    """Bake an object's own material onto its own UVs (for meshes that are already light)."""
    sc = bpy.context.scene
    sc.render.bake.use_selected_to_active = False
    select_only(obj)
    out = {}
    img = _bake_target(obj, size, "base", True)
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"})
    out["base"] = _pixels(img)[..., :3].copy()
    img = _bake_target(obj, size, "rough", False)
    bpy.ops.object.bake(type="ROUGHNESS")
    out["rough"] = _pixels(img)[..., 0].copy()
    out["normal"] = None
    if ao > 0:
        sc.cycles.samples = 16
        img = _bake_target(obj, size, "ao", False)
        bpy.ops.object.bake(type="AO")
        a = _pixels(img)[..., 0]
        out["base"] = out["base"] * (1 - ao + ao * a[..., None])
        sc.cycles.samples = 8
    return out


# ---------------------------------------------------------------------------------------- export
def _save_jpg(arr: np.ndarray, path: Path, quality: int = 88) -> None:
    """Pixels as Blender gives them: byte images read back in their own colour space (sRGB for base)."""
    from PIL import Image
    a = np.clip(arr, 0, 1)
    img = Image.fromarray((np.flipud(a) * 255 + 0.5).astype(np.uint8))
    img.save(path, quality=quality)


def _strip_materials_for_export(obj) -> None:
    obj.data.materials.clear()


def export_asset(asset_id: str, name: str, low, maps: dict, kind: str = "3d", lod1_ratio: float = 0.35,
                 extra: dict | None = None, alpha: np.ndarray | None = None, source: str | None = None) -> dict:
    """Write ``assets/env/<id>/`` in the scan layout. Returns the asset.json content."""
    folder = OUT / asset_id
    folder.mkdir(parents=True, exist_ok=True)
    for f in folder.glob("*"):
        f.unlink()
    # Textures. Base colour: Blender's baked sRGB images come back as linear floats.
    if alpha is not None:
        from PIL import Image
        a = np.clip(maps["base"], 0, 1)
        rgba = np.concatenate([a, np.clip(alpha, 0, 1)[..., None]], -1)
        Image.fromarray((np.flipud(rgba) * 255 + 0.5).astype(np.uint8), "RGBA").save(folder / "base.png")
        base_name = "base.png"
    else:
        _save_jpg(maps["base"], folder / "base.jpg")
        base_name = "base.jpg"
    out_maps = {"base": base_name}
    if maps.get("normal") is not None:
        _save_jpg(maps["normal"], folder / "normal.jpg")
        out_maps["normal"] = "normal.jpg"
    orm = np.stack([np.ones_like(maps["rough"]), maps["rough"], np.zeros_like(maps["rough"])], -1)
    _save_jpg(orm, folder / "orm.jpg")
    out_maps["orm"] = "orm.jpg"
    # Meshes.
    lods = []
    _strip_materials_for_export(low)
    for i, ratio in enumerate((1.0, lod1_ratio)):
        obj = low
        if i == 1:
            obj = decimate_copy(low, max(60, int(triangle_count(low) * ratio)), f"{asset_id}_lod1")
            _strip_materials_for_export(obj)
        select_only(obj)
        f = folder / f"lod{i}.glb"
        bpy.ops.export_scene.gltf(filepath=str(f), export_format="GLB", use_selection=True, export_apply=True,
                                  export_materials="NONE", export_yup=True, export_texcoords=True,
                                  export_normals=True)
        V = verts(obj)
        size = (V.max(0) - V.min(0)).round(3).tolist() if len(V) else [0, 0, 0]
        lods.append({"file": f.name, "triangles": triangle_count(obj), "size_m": size})
    info = {"id": asset_id, "name": name, "type": kind,
            "source": source or "Generated for EARTH EXPLORE by tools/envgen (procedural, Blender) - original, licence-free",
            "maps": out_maps, "lods": lods}
    if extra:
        info.update(extra)
    (folder / "asset.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


class Timer:
    def __init__(self, label):
        self.label, self.t0 = label, time.time()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        print(f"  {self.label}: {time.time() - self.t0:.1f} s", flush=True)


def add_sprigs(obj, count: int, length: float, width: float, seed: int, up_min: float = 0.2) -> None:
    """Scatter small leafy sprigs (two-triangle cards) over a baked mesh to break up its silhouette.
    Each sprig takes the texture colour of the surface it grows from (its UVs point at that spot)."""
    import random
    rnd = random.Random(seed)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    uv = bm.loops.layers.uv.active
    faces = [f for f in bm.faces if f.normal.z > up_min]
    weights = [f.calc_area() * (0.3 + f.normal.z) for f in faces]
    picks = rnd.choices(faces, weights, k=count)
    for f in picks:
        loops = list(f.loops)[:3]
        a, b = rnd.random(), rnd.random()
        if a + b > 1:
            a, b = 1 - a, 1 - b
        w = (1 - a - b, a, b)
        p = sum((l.vert.co * wi for l, wi in zip(loops, w)), Vector())
        t = sum((l[uv].uv * wi for l, wi in zip(loops, w)), Vector((0, 0)))
        n = f.normal
        side = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), 0))
        if side.length < 1e-3:
            side = Vector((1, 0, 0))
        side.normalize()
        L = length * rnd.uniform(0.6, 1.2)
        tip_dir = (n * rnd.uniform(0.5, 0.9) + side * rnd.uniform(0.4, 0.9)).normalized()
        across = tip_dir.cross(n)
        if across.length < 1e-4:
            across = Vector((0, 1, 0))
        across.normalize()
        W = width * rnd.uniform(0.7, 1.3)
        base = p - tip_dir * L * 0.15
        vs = [bm.verts.new(base - across * W * 0.2), bm.verts.new(base + across * W * 0.2),
              bm.verts.new(base + tip_dir * L * 0.55 + across * W * 0.5),
              bm.verts.new(base + tip_dir * L),
              bm.verts.new(base + tip_dir * L * 0.55 - across * W * 0.5)]
        face = bm.faces.new(vs)
        face.smooth = True
        for l in face.loops:
            l[uv].uv = t
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
