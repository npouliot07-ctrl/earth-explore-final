"""Convert Quixel Megascans downloads (Fab) into EARTH EXPLORE scan assets.

    python tools/megascans_import.py <folder with the unzipped downloads> [--out assets/scans]

Each Megascans download folder (with its ``*.json`` metadata) becomes
``assets/scans/<slug>/`` containing:

* ``asset.json`` - type (3d / 3dplant / surface), real-world size, files;
* ``lodN.bam`` - geometry in metres, Z-up, with tangents for normal mapping
  (Megascans' own LOD0/1/2 for plants; one level for rocks);
* ``base.jpg|png``, ``normal.jpg``, ``orm.jpg`` - textures reduced to the
  size the app needs (base colour + opacity for plants; roughness packed into
  the green channel the shader reads, metallic 0);
* plants also get ``bb_*`` billboard textures for their far LOD.

Licensing: Megascans are under the Fab Standard License - use them in the
project, but do not publish the raw or converted files on their own (this
folder is git-ignored). The app falls back to its own procedural plants and
rocks when ``assets/scans`` is missing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent

TEX_SIZE = {"3d": 1024, "3dplant": 2048, "surface": 1024, "hero": 2048}   # thin grass blades need 2K


def _find(folder: Path, suffix: str, prefer: str = "") -> Path | None:
    hits = sorted(p for p in folder.iterdir() if p.name.lower().endswith(suffix.lower()) and prefer in p.name)
    hits = [h for h in hits if "Billboard" not in h.name] if "Billboard" not in prefer else hits
    return hits[0] if hits else None


def _slug(folder: Path) -> str:
    s = re.sub(r"_(mid|high|low|\d+k|usd)$", "", folder.name.lower())
    return re.sub(r"[^a-z0-9_]+", "_", s)


def _resize(img: Image.Image, size: int) -> Image.Image:
    return img if max(img.size) <= size else img.resize((size, size), Image.LANCZOS)


def write_textures(folder: Path, out: Path, size: int, plant: bool, prefix: str = "", billboard: bool = False) -> dict:
    tag = "Billboard_" if billboard else ""
    base_f = _find(folder, f"{tag}BaseColor.jpg", "Billboard" if billboard else "")
    nrm_f = _find(folder, f"{tag}Normal.jpg", "Billboard" if billboard else "")
    rough_f = None if billboard else _find(folder, "Roughness.jpg")
    opac_f = _find(folder, f"{tag}Opacity.jpg", "Billboard" if billboard else "") if plant else None
    ao_f = None if billboard else _find(folder, "AO.jpg")
    maps = {}
    if base_f:
        base = _resize(Image.open(base_f).convert("RGB"), size)
        if opac_f:
            a = np.asarray(_resize(Image.open(opac_f).convert("L"), size)).astype(np.float32)
            top = np.percentile(a, 99.9)
            if 0 < top < 200:                 # some downloads store opacity in a faint 0-80 range
                a = np.clip(a * (255.0 / top), 0, 255)
            base.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
            maps["base"] = f"{prefix}base.png"
            base.save(out / maps["base"], optimize=True)
        else:
            maps["base"] = f"{prefix}base.jpg"
            base.save(out / maps["base"], quality=90)
    if nrm_f:
        maps["normal"] = f"{prefix}normal.jpg"
        _resize(Image.open(nrm_f).convert("RGB"), size).save(out / maps["normal"], quality=92)
    if rough_f:
        r = np.asarray(_resize(Image.open(rough_f).convert("L"), size))
        ao = np.asarray(_resize(Image.open(ao_f).convert("L"), size)) if ao_f else np.full_like(r, 255)
        orm = np.stack([ao, r, np.zeros_like(r)], -1)          # R = AO, G = roughness, B = metallic (0)
        maps["orm"] = f"{prefix}orm.jpg"
        Image.fromarray(orm.astype(np.uint8), "RGB").save(out / maps["orm"], quality=90)
    return maps


def add_tangents(node) -> None:
    """Per-vertex tangents from UVs (needed for normal maps; FBX via assimp has none)."""
    from panda3d.core import (Geom, GeomVertexArrayFormat, GeomVertexFormat, GeomVertexReader,
                              GeomVertexWriter, InternalName)
    for gnp in node.findAllMatches("**/+GeomNode"):
        gn = gnp.node()
        for gi in range(gn.getNumGeoms()):
            geom = gn.modifyGeom(gi)
            vdata = geom.modifyVertexData()
            fmt = vdata.getFormat()
            if fmt.hasColumn(InternalName.getTangent()) or not fmt.hasColumn(InternalName.getTexcoord()):
                continue
            n = vdata.getNumRows()
            rv, rt = (GeomVertexReader(vdata, c) for c in ("vertex", "texcoord"))
            P = np.array([tuple(rv.getData3()) for _ in range(n)], np.float64)
            U = np.array([tuple(rt.getData2()) for _ in range(n)], np.float64)
            tris = []
            for p in range(geom.getNumPrimitives()):
                prim = geom.getPrimitive(p).decompose()
                v = prim.getVertexList()
                tris.extend(v)
            T = np.array(tris, np.int64).reshape(-1, 3)
            if fmt.hasColumn(InternalName.getNormal()):
                rn = GeomVertexReader(vdata, "normal")
                N = np.array([tuple(rn.getData3()) for _ in range(n)], np.float64)
            else:
                # Some Megascans plant LODs ship without normals: area-weighted vertex normals.
                fn = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
                N = np.zeros((n, 3))
                for k in range(3):
                    np.add.at(N, T[:, k], fn)
                N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
                N[np.linalg.norm(N, axis=1) < 0.5] = (0, 0, 1)
                na = GeomVertexArrayFormat()
                na.addColumn(InternalName.getNormal(), 3, Geom.NT_float32, Geom.C_normal)
                nf = GeomVertexFormat(fmt)
                nf.addArray(na)
                vdata.setFormat(GeomVertexFormat.registerFormat(nf))
                fmt = vdata.getFormat()
                wn = GeomVertexWriter(vdata, InternalName.getNormal())
                for row in N:
                    wn.setData3(*row)
            tan = np.zeros((n, 3))
            e1, e2 = P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]
            d1, d2 = U[T[:, 1]] - U[T[:, 0]], U[T[:, 2]] - U[T[:, 0]]
            r = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
            r = np.where(np.abs(r) < 1e-12, 1e-12, r)
            t = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / r[:, None]
            for k in range(3):
                np.add.at(tan, T[:, k], t)
            tan -= N * np.sum(tan * N, 1, keepdims=True)
            ln = np.linalg.norm(tan, axis=1, keepdims=True)
            tan = np.where(ln > 1e-9, tan / np.maximum(ln, 1e-9), np.array([1.0, 0, 0]))
            arr = GeomVertexArrayFormat()
            arr.addColumn(InternalName.getTangent(), 4, Geom.NT_float32, Geom.C_vector)
            new_fmt = GeomVertexFormat(fmt)
            new_fmt.addArray(arr)
            vdata.setFormat(GeomVertexFormat.registerFormat(new_fmt))
            w = GeomVertexWriter(vdata, InternalName.getTangent())
            for row in tan:
                w.setData4(row[0], row[1], row[2], 1.0)


def convert_geometry(loader, fbx: Path, out_file: Path) -> dict:
    from panda3d.core import Filename, NodePath
    m = loader.loadModel(Filename.fromOsSpecific(str(fbx)), noCache=True)
    root = NodePath("scan")
    m.reparentTo(root)
    m.setScale(0.01)                       # Megascans FBX are in centimetres
    m.setP(90)                             # Y-up -> Z-up
    root.flattenStrong()
    b = root.getTightBounds()
    if b and b[0].z < -0.5 * (b[1].z - b[0].z):  # came out upside down
        root.setP(180)
        root.flattenStrong()
        b = root.getTightBounds()
    m2 = root
    m2.clearModelNodes()
    m2.flattenStrong()
    add_tangents(m2)
    from panda3d.core import MaterialAttrib, TextureAttrib
    for gnp in m2.findAllMatches("**/+GeomNode"):      # drop assimp's placeholder materials
        gn = gnp.node()
        for i in range(gn.getNumGeoms()):
            gn.setGeomState(i, gn.getGeomState(i).removeAttrib(MaterialAttrib).removeAttrib(TextureAttrib))
    m2.writeBamFile(Filename.fromOsSpecific(str(out_file)))
    tris = sum(g.getPrimitive(p).decompose().getNumPrimitives()
               for gnp in m2.findAllMatches("**/+GeomNode") for g in gnp.node().getGeoms()
               for p in range(g.getNumPrimitives()))
    size = b[1] - b[0]
    return {"file": out_file.name, "triangles": int(tris), "size_m": [round(size.x, 3), round(size.y, 3), round(size.z, 3)]}


def convert_folder(loader, folder: Path, out_root: Path) -> dict | None:
    meta_f = next((p for p in folder.glob("*.json") if "DynamicWind" not in p.name), None)
    if meta_f is None:
        return None
    meta = json.loads(meta_f.read_text(encoding="utf-8"))
    kind = (meta.get("type") or (meta.get("categories") or [""])[0] or "").lower()
    fbxs = sorted(folder.glob("*.fbx"))
    if kind not in ("3d", "3dplant", "surface", "atlas"):
        if not fbxs:
            print(f"skip {folder.name}: unsupported ({kind or 'unknown'} / no FBX + textures)")
            return None
        kind = "3d"
    slug = _slug(folder)
    if kind == "atlas":
        # Texture-only grass/leaf atlases: used for grass cards (see scan_assets.py "cards").
        out = out_root / slug
        out.mkdir(parents=True, exist_ok=True)
        info = {"id": slug, "name": meta.get("name") or slug, "type": "atlas",
                "source": "Quixel Megascans (Fab Standard License)", "megascans_id": meta.get("id"),
                "maps": write_textures(folder, out, 2048, plant=True)}
        (out / "asset.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        print(f"ok   {slug:55s} atlas    tex 2048px")
        return info
    out = out_root / slug
    out.mkdir(parents=True, exist_ok=True)
    name = meta.get("name") or slug.replace("_", " ").title()
    info = {"id": slug, "name": name, "type": kind, "source": "Quixel Megascans (Fab Standard License)",
            "megascans_id": meta.get("id")}
    for m in meta.get("meta", []):
        if m.get("key") in ("length", "width", "height", "scanArea"):
            info[m["key"]] = m.get("value")
    big = kind == "3d" and any(float(str(info.get(k, "0")).rstrip("m").split("x")[0] or 0) > 5
                               for k in ("length", "height"))
    size = TEX_SIZE["hero"] if big else TEX_SIZE.get(kind, 1024)
    info["maps"] = write_textures(folder, out, size, plant=(kind == "3dplant"))
    if kind == "surface":
        info["lods"] = []
    elif kind == "3dplant":
        info["billboard_maps"] = write_textures(folder, out, 512, plant=True, prefix="bb_", billboard=True)
        variants = {}
        for f in fbxs:
            mm = re.search(r"Var([A-Z])_LOD(\d)", f.name)
            if mm:
                variants.setdefault(mm.group(1), {})[int(mm.group(2))] = f
        info["variants"] = []
        for var, lods in sorted(variants.items()):
            levels = [convert_geometry(loader, lods[k], out / f"var{var}_lod{k}.bam") for k in sorted(lods)]
            info["variants"].append({"variant": var, "lods": levels})
    else:
        info["lods"] = [convert_geometry(loader, fbxs[0], out / "lod0.bam")]
    (out / "asset.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"ok   {slug:55s} {kind:8s} tex {size}px")
    return info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path, help="folder containing unzipped Megascans downloads")
    ap.add_argument("--out", type=Path, default=ROOT / "assets" / "scans")
    args = ap.parse_args(argv)
    from panda3d.core import loadPrcFileData
    loadPrcFileData("megascans", "window-type none\naudio-library-name null\nnotify-level-assimp error\n")
    from direct.showbase.ShowBase import ShowBase
    base = ShowBase()
    args.out.mkdir(parents=True, exist_ok=True)
    index = []
    for folder in sorted(p for p in args.src.iterdir() if p.is_dir()):
        try:
            info = convert_folder(base.loader, folder, args.out)
        except Exception as exc:  # keep going; report at the end
            print(f"FAIL {folder.name}: {exc}")
            info = None
        if info:
            index.append({"id": info["id"], "type": info["type"], "name": info["name"]})
    # Merge with assets imported earlier (each import run may cover only new downloads).
    idx_f = args.out / "index.json"
    old = json.loads(idx_f.read_text(encoding="utf-8")) if idx_f.exists() else []
    new_ids = {e["id"] for e in index}
    index = [e for e in old if e["id"] not in new_ids and (args.out / e["id"]).exists()] + index
    idx_f.write_text(json.dumps(index, indent=2), encoding="utf-8")
    print(f"\n{len(index)} assets written to {args.out}")
    base.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
