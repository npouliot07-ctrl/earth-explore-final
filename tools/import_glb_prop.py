"""Convert a large photoscanned GLB prop (e.g. a Fab shipwreck) into an EARTH EXPLORE scan asset.

    python tools/import_glb_prop.py model.glb --id scone_barge_wreck [--up +y] [--tex 4096] [--name "..."]

Writes ``assets/scans/<id>/`` (``asset.json``, ``lod0.bam``, ``base.jpg``) in the
same layout as ``megascans_import.py``, so the prop can be placed from
``assets/data/scan_dressing.json`` like any scanned rock ("rocks"/"heroes").
The model is turned so ``--up`` points up, its ground (the densest band of
vertices near the bottom - photoscans usually include a slab of the ground
they were captured on) is moved to z = 0, and its texture is resized.
Loading the .bam afterwards takes ~1 s instead of re-parsing the glTF.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _rename_uv(geom) -> None:
    """panda3d-gltf names the first UV set ``texcoord.0``; scan materials use the default ``texcoord``."""
    from panda3d.core import GeomVertexArrayFormat, GeomVertexData, GeomVertexFormat, InternalName
    vd = geom.getVertexData()
    fmt = vd.getFormat()
    if not fmt.hasColumn(InternalName.make("texcoord.0")) or fmt.hasColumn(InternalName.getTexcoord()):
        return
    new_fmt = GeomVertexFormat()
    for ai in range(fmt.getNumArrays()):
        src = fmt.getArray(ai)
        arr = GeomVertexArrayFormat()
        arr.setStride(src.getStride())
        for ci in range(src.getNumColumns()):
            c = src.getColumn(ci)
            name = InternalName.getTexcoord() if c.getName().getName() == "texcoord.0" else c.getName()
            arr.addColumn(name, c.getNumComponents(), c.getNumericType(), c.getContents(), c.getStart())
        new_fmt.addArray(arr)
    new_vd = GeomVertexData(vd.getName(), GeomVertexFormat.registerFormat(new_fmt), vd.getUsageHint())
    new_vd.uncleanSetNumRows(vd.getNumRows())
    for ai in range(fmt.getNumArrays()):
        new_vd.modifyArray(ai).modifyHandle().copyDataFrom(vd.getArray(ai).getHandle())
    geom.setVertexData(new_vd)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("glb", type=Path)
    ap.add_argument("--id", required=True)
    ap.add_argument("--name", default=None)
    ap.add_argument("--up", default="+z", help="model axis that points up, after glTF's own Y-up conversion")
    ap.add_argument("--tex", type=int, default=4096)
    ap.add_argument("--out", type=Path, default=ROOT / "assets" / "scans")
    a = ap.parse_args(argv)
    from panda3d.core import (Filename, GeomVertexReader, MaterialAttrib, NodePath, PNMImage, TextureAttrib,
                              loadPrcFileData)
    loadPrcFileData("prop", "window-type none\naudio-library-name null\n")
    from direct.showbase.ShowBase import ShowBase
    import gltf  # noqa: F401
    base = ShowBase()
    m = base.loader.loadModel(Filename.fromOsSpecific(str(a.glb)), noCache=True)
    root = NodePath("prop")
    m.reparentTo(root)
    turn = {"+z": (0, 0), "-z": (0, 180), "+y": (90, 0), "-y": (-90, 0), "+x": (0, -90), "-x": (0, 90)}[a.up]
    m.setP(turn[0])
    m.setR(turn[1])
    out = a.out / a.id
    out.mkdir(parents=True, exist_ok=True)
    texs = list(m.findAllTextures())
    maps = {}
    if texs:
        img = PNMImage()
        texs[0].store(img)
        tmp = out / "_full.png"
        img.write(Filename.fromOsSpecific(str(tmp)))
        pil = Image.open(tmp).convert("RGB")
        if max(pil.size) > a.tex:
            pil = pil.resize((a.tex, a.tex), Image.LANCZOS)
        pil.save(out / "base.jpg", quality=90)
        tmp.unlink()
        maps["base"] = "base.jpg"
    root.flattenStrong()
    # Ground level: the densest band of vertex heights in the lowest third.
    zs = []
    for gnp in root.findAllMatches("**/+GeomNode"):
        for g in gnp.node().getGeoms():
            r = GeomVertexReader(g.getVertexData(), "vertex")
            while not r.isAtEnd():
                zs.append(r.getData3()[2])
    zs = np.array(zs)
    lo, hi = zs.min(), zs.max()
    h, e = np.histogram(zs[zs < lo + (hi - lo) / 3], bins=20)
    ground = float(e[np.argmax(h) + 1])
    b = root.getTightBounds()
    c = (b[0] + b[1]) * 0.5
    root.setPos(-c.x, -c.y, -ground)
    root.flattenStrong()
    for gnp in root.findAllMatches("**/+GeomNode"):       # textures come from asset.json, like other scans
        gn = gnp.node()
        for i in range(gn.getNumGeoms()):
            gn.setGeomState(i, gn.getGeomState(i).removeAttrib(TextureAttrib).removeAttrib(MaterialAttrib))
            _rename_uv(gn.modifyGeom(i))
    root.clearModelNodes()
    root.writeBamFile(Filename.fromOsSpecific(str(out / "lod0.bam")))
    b = root.getTightBounds()
    size = b[1] - b[0]
    tris = sum(g.getPrimitive(p).decompose().getNumPrimitives() for gnp in root.findAllMatches("**/+GeomNode")
               for g in gnp.node().getGeoms() for p in range(g.getNumPrimitives()))
    info = {"id": a.id, "name": a.name or a.id.replace("_", " ").title(), "type": "3d",
            "source": f"{a.glb.name} (Fab; see its licence)", "ground_z": 0.0, "maps": maps,
            "lods": [{"file": "lod0.bam", "triangles": int(tris),
                      "size_m": [round(size.x, 3), round(size.y, 3), round(size.z, 3)]}]}
    (out / "asset.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    idx_f = a.out / "index.json"
    idx = json.loads(idx_f.read_text(encoding="utf-8")) if idx_f.exists() else []
    idx = [e for e in idx if e["id"] != a.id] + [{"id": a.id, "type": "3d", "name": info["name"]}]
    idx_f.write_text(json.dumps(idx, indent=2), encoding="utf-8")
    print(f"ok {a.id}: {tris} triangles, {size.x:.1f} x {size.y:.1f} x {size.z:.1f} m, ground at z=0")
    base.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
