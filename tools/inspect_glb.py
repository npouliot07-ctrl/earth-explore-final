"""Verify that a GLB/GLTF model is usable by EARTH EXPLORE before installing it.

Checks that Panda3D (with panda3d-gltf) can load the file and reports geometry
size, vertex/triangle counts, textures, animations and the scale the app will
apply. Use it on any model exported from Higgsfield or downloaded from an asset
library:

    python tools/inspect_glb.py path/to/model.glb [--install species_id]

``--install`` copies the model to assets/models/<species_id>.glb, where the
creature builder picks it up instead of the procedural model.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def inspect(path: Path) -> dict:
    from panda3d.core import Filename, GeomNode, loadPrcFileData
    loadPrcFileData("", "window-type none\naudio-library-name null\n")
    from direct.showbase.ShowBase import ShowBase
    import builtins
    base = getattr(builtins, "base", None) or ShowBase()
    try:
        import gltf  # noqa: F401  (panda3d-gltf registers the .glb loader)
    except ImportError:
        raise SystemExit("panda3d-gltf is not installed: pip install panda3d-gltf")
    model = base.loader.loadModel(Filename.fromOsSpecific(str(path)), noCache=True)
    bounds = model.getTightBounds()
    verts = tris = 0
    textures = set()
    for gnp in model.findAllMatches("**/+GeomNode"):
        node: GeomNode = gnp.node()
        for i in range(node.getNumGeoms()):
            g = node.getGeom(i)
            verts += g.getVertexData().getNumRows()
            for p in range(g.getNumPrimitives()):
                tris += g.getPrimitive(p).decompose().getNumPrimitives()
    for tex in model.findAllTextures():
        textures.add(f"{tex.getName()} {tex.getXSize()}x{tex.getYSize()}")
    from direct.actor.Actor import Actor
    anims = []
    try:
        actor = Actor(Filename.fromOsSpecific(str(path)).getFullpath())
        anims = list(actor.getAnimNames())
        actor.cleanup()
    except Exception:
        pass
    size = (bounds[1] - bounds[0]) if bounds else None
    return {
        "vertices": verts, "triangles": tris, "textures": sorted(textures), "animations": anims,
        "size": tuple(round(v, 3) for v in size) if size is not None else None,
        "app_scale": round(1.6 / max(size.x, size.y, size.z), 4) if size is not None else None,
        "min_z": round(bounds[0].z, 3) if bounds else None,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    ap.add_argument("--install", metavar="SPECIES_ID")
    args = ap.parse_args(argv)
    if not args.path.exists():
        print(f"not found: {args.path}")
        return 2
    info = inspect(args.path)
    for k, v in info.items():
        print(f"{k:11s}: {v}")
    problems = []
    if info["vertices"] == 0:
        problems.append("no geometry found")
    if info["triangles"] > 60000:
        problems.append("very dense mesh (>60k triangles) - decimate before use (Blender: Decimate modifier)")
    if not info["textures"]:
        problems.append("no textures - the model will render with vertex/material colours only")
    for p in problems:
        print("WARNING:", p)
    if args.install and info["vertices"]:
        dest = ROOT / "assets" / "models" / f"{args.install}.glb"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(args.path, dest)
        print(f"installed -> {dest.relative_to(ROOT)}")
    return 0 if info["vertices"] else 1


if __name__ == "__main__":
    sys.exit(main())
