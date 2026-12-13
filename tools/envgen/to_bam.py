"""Convert the glTF LODs of generated environment assets into Panda3D ``.bam`` files.

    python tools/envgen/to_bam.py assets/env/arctic_tor_a [more folders...]

Blender writes ``lodN.glb`` (the portable deliverable). The app loads ``lodN.bam``: the same mesh with
plant variants too; the UV set renamed to Panda's default, per-vertex tangents for the normal map, materials stripped
(textures come from ``asset.json``), and flattened - loading it is ~10x faster than parsing glTF.
``asset.json`` is updated to point at the .bam files; the .glb files stay alongside.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))


def main(folders) -> int:
    from panda3d.core import Filename, MaterialAttrib, NodePath, TextureAttrib, loadPrcFileData
    loadPrcFileData("envgen", "window-type none\naudio-library-name null\n")
    from direct.showbase.ShowBase import ShowBase
    import gltf  # noqa: F401
    from import_glb_prop import _rename_uv
    from megascans_import import add_tangents
    base = ShowBase()
    for folder in (Path(f).resolve() for f in folders):
        info = json.loads((folder / "asset.json").read_text())
        all_lods = list(info.get("lods", [])) + [l for v in info.get("variants", []) for l in v["lods"]]
        for lod in all_lods:
            glb = folder / lod.get("glb", lod["file"])
            if glb.suffix != ".glb":
                continue
            m = base.loader.loadModel(Filename.fromOsSpecific(str(glb)), noCache=True)
            root = NodePath("env")
            m.reparentTo(root)
            root.flattenStrong()
            for gnp in root.findAllMatches("**/+GeomNode"):
                gn = gnp.node()
                for i in range(gn.getNumGeoms()):
                    gn.setGeomState(i, gn.getGeomState(i).removeAttrib(TextureAttrib).removeAttrib(MaterialAttrib))
                    _rename_uv(gn.modifyGeom(i))
            add_tangents(root)
            root.clearModelNodes()
            root.flattenStrong()
            bam = glb.with_suffix(".bam")
            root.writeBamFile(Filename.fromOsSpecific(str(bam)))
            lod["glb"] = glb.name
            lod["file"] = bam.name
        (folder / "asset.json").write_text(json.dumps(info, indent=2) + "\n")
        print("bam:", folder.name, flush=True)
    base.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
