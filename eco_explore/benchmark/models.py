"""Loading, normalising and measuring benchmark GLB animals.

The benchmark is deliberately separate from the 24-species library: nothing
here changes ``assets/models`` or the procedural creatures.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from panda3d.core import Filename, NodePath

from ..config import ASSETS
from ..world.glb_material import adapt_glb_for_app
from ..world.lod import build_lod, switch_distances

BENCH_DIR = ASSETS / "benchmark"
MANIFEST = BENCH_DIR / "benchmark.json"


@dataclass
class BenchModelInfo:
    id: str
    name: str
    scientific_name: str
    file: Path
    height_m: float
    heading_offset: float
    tool: str
    notes: dict = field(default_factory=dict)
    compare: dict = field(default_factory=dict)
    face_view: tuple | None = None     # (yaw, x, y) for animals whose head is turned
    lod_files: list = field(default_factory=list)   # lower-detail versions, most detailed first
    animated: Path | None = None                      # rigged version with idle/walk/trot clips
    anim_speeds: dict = field(default_factory=dict)   # natural ground speed of each clip (m/s)


@dataclass
class LoadedModel:
    info: BenchModelInfo
    node: NodePath
    stats: dict
    anim: object | None = None        # AnimatedAnimal when a rigged version is installed


def load_manifest(path: Path = MANIFEST) -> tuple[dict, list[BenchModelInfo]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    models = []
    for m in data["models"]:
        models.append(BenchModelInfo(
            id=m["id"], name=m["name"], scientific_name=m.get("scientific_name", ""),
            file=BENCH_DIR / "models" / m["file"], height_m=float(m["height_m"]),
            heading_offset=float(m.get("heading_offset", 0.0)), tool=m.get("tool", ""),
            notes=m.get("notes", {}), compare=m.get("compare", {}),
            face_view=tuple(m["face_view"]) if m.get("face_view") else None,
            lod_files=[BENCH_DIR / "models" / f for f in m.get("lods", [])],
            animated=BENCH_DIR / "models" / m["animated"] if m.get("animated") else None,
            anim_speeds=m.get("anim_speeds", {})))
    return data, models


def geometry_stats(node: NodePath) -> dict:
    verts = tris = geoms = 0
    for gnp in node.findAllMatches("**/+GeomNode"):
        gn = gnp.node()
        for i in range(gn.getNumGeoms()):
            g = gn.getGeom(i)
            geoms += 1
            verts += g.getVertexData().getNumRows()
            for p in range(g.getNumPrimitives()):
                tris += g.getPrimitive(p).decompose().getNumPrimitives()
    textures = []
    tex_bytes = 0
    for t in node.findAllTextures():
        w, h = t.getXSize(), t.getYSize()
        textures.append(f"{t.getName() or 'texture'} {w}x{h}")
        tex_bytes += w * h * 4 * 4 // 3        # RGBA8 + mipmaps, uncompressed GPU estimate
    return {"vertices": verts, "triangles": tris, "draw_calls": geoms, "textures": textures,
            "texture_gpu_mb": round(tex_bytes / 1e6, 1)}


def load_glb(loader, info: BenchModelInfo) -> LoadedModel:
    """Load a GLB, stand it on the ground facing +Y and scale it to its real height (metres)."""
    try:
        import gltf  # noqa: F401  (registers the .glb loader)
    except ImportError:
        pass
    if not info.file.exists():
        raise FileNotFoundError(info.file)
    t0 = time.perf_counter()
    raw = loader.loadModel(Filename.fromOsSpecific(str(info.file)), noCache=True)
    load_s = time.perf_counter() - t0
    material_fix = adapt_glb_for_app(raw)
    root = NodePath(f"bench-{info.id}")
    pivot = root.attachNewNode("orient")
    raw.reparentTo(pivot)
    pivot.setH(info.heading_offset)
    b = pivot.getTightBounds(root)
    size = b[1] - b[0]
    scale = info.height_m / max(size.z, 1e-6)
    pivot.setScale(scale)
    b = pivot.getTightBounds(root)
    center = (b[0] + b[1]) * 0.5
    pivot.setPos(pivot.getPos() - center + (0, 0, center.z - b[0].z))
    pivot.setZ(pivot.getZ() - (pivot.getTightBounds(root)[0].z))
    b = root.getTightBounds()
    dims = b[1] - b[0]
    stats = geometry_stats(raw)
    lod_info = [{"file": info.file.name, "triangles": stats["triangles"]}]
    extra = [f for f in info.lod_files if f.exists()]
    if extra:
        levels = [pivot]
        for f in extra:
            m = loader.loadModel(Filename.fromOsSpecific(str(f)), noCache=True)
            adapt_glb_for_app(m)
            lvl = NodePath(f"orient-{f.stem}")
            m.reparentTo(lvl)
            lvl.setTransform(pivot.getTransform())
            levels.append(lvl)
            lod_info.append({"file": f.name, "triangles": geometry_stats(m)["triangles"]})
        lod_np = build_lod(levels, info.height_m, f"lod-{info.id}")
        lod_np.reparentTo(root)
        for d, (far, near) in zip(lod_info, switch_distances(info.height_m, len(levels))):
            d["from_m"], d["to_m"] = round(near, 1), round(far, 1)
    anim = None
    if info.animated is not None and info.animated.exists():
        from ..world.animated import AnimatedAnimal
        anim = AnimatedAnimal(info.animated, info.anim_speeds)
        apivot = root.attachNewNode("animated")
        anim.node.reparentTo(apivot)
        apivot.setH(info.heading_offset)
        ab = apivot.getTightBounds(root)
        k = info.height_m / max((ab[1] - ab[0]).z, 1e-6)
        apivot.setScale(k)
        ab = apivot.getTightBounds(root)
        c = (ab[0] + ab[1]) * 0.5
        apivot.setPos(apivot.getPos() - c + (0, 0, c.z - ab[0].z))
        for child in root.getChildren():          # the animated model replaces the static one
            if child != apivot:
                child.stash()
        stats["animations"] = {c: round(anim.speeds.get(c, 0.0), 2) for c in anim.clips}
    stats.update({
        "file_mb": round(info.file.stat().st_size / 1e6, 2),
        "load_seconds": round(load_s, 2),
        "scale_applied": round(scale, 4),
        "dims_m": (round(dims.x, 2), round(dims.y, 2), round(dims.z, 2)),
        "lod_levels": lod_info,
        **material_fix,
    })
    return LoadedModel(info, root, stats, anim)
