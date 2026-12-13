"""Generated environment assets (assets/env, made by tools/envgen) are complete, sane and placeable."""

import json
from pathlib import Path

import pytest
from PIL import Image

from eco_explore.config import ASSETS
from eco_explore.world import scan_assets

ENV = ASSETS / "env"
FOLDERS = sorted(p for p in ENV.iterdir() if (p / "asset.json").exists()) if ENV.exists() else []
DRESSING = json.loads((ASSETS / "data" / "scan_dressing.json").read_text())

#: Triangle budget for the full-detail mesh of one placed copy, by size class.
BUDGET = {"landmark": 6000, "prop": 3000, "plant": 3000, "scanned_model": 16000}   # last: Hunyuan3D models


def _info(folder: Path) -> dict:
    return json.loads((folder / "asset.json").read_text())


def test_there_are_generated_assets():
    assert len(FOLDERS) >= 15


@pytest.mark.parametrize("folder", FOLDERS, ids=lambda p: p.name)
def test_asset_files_and_maps(folder):
    info = _info(folder)
    assert info["id"] == folder.name
    assert "licence-free" in info["source"]
    for key, name in info["maps"].items():
        img = Image.open(folder / name)
        assert all(v in (16, 256, 512, 1024, 2048) for v in img.size), (key, img.size)   # power-of-two maps (16: flat)
        if info["type"] != "atlas" and key != "base" or info["type"] in ("3d", "surface"):
            assert img.size[0] == img.size[1], (key, img.size)      # plants may use a strip atlas
    assert "base" in info["maps"] and "orm" in info["maps"]
    if info["type"] == "surface":
        assert info["tile_m"] > 0
        return
    if info["type"] == "atlas":                       # side-view plant cards: transparent background
        assert Image.open(folder / info["maps"]["base"]).mode == "RGBA"
        assert len(info["grid"]) == 2
        return
    chains = [v["lods"] for v in info["variants"]] if info["type"] == "3dplant" else [info["lods"]]
    assert all(chains), "a mesh asset needs at least one LOD"
    for lods in chains:
        _check_lods(folder, info, lods)


def _check_lods(folder, info, lods):
    prev = None
    for lod in lods:
        assert (folder / lod["file"]).suffix == ".bam" and (folder / lod["file"]).stat().st_size > 1000
        assert (folder / lod["glb"]).stat().st_size > 1000            # the portable glTF deliverable
        sx, sy, sz = lod["size_m"]
        assert 0.05 < max(sx, sy, sz) < 25.0, "metres, not centimetres"
        if prev is not None:
            assert lod["triangles"] < prev or lod["triangles"] <= 8, "each LOD is lighter"
        prev = lod["triangles"]
    size = max(lods[0]["size_m"])
    budget = BUDGET["landmark"] if size > 3 else BUDGET["plant" if info.get("foliage") else "prop"]
    if "Hunyuan3D" in info["source"]:
        budget = BUDGET["scanned_model"]
    assert lods[0]["triangles"] <= budget


def test_meshes_load_with_uvs_and_tangents():
    """The .bam files load in Panda3D, are Z-up with the base at the ground, and carry what the shader needs."""
    from panda3d.core import Filename, InternalName, Loader
    loader = Loader.getGlobalPtr()
    for folder in FOLDERS:
        info = _info(folder)
        if info["type"] in ("surface", "atlas"):
            continue
        lod0 = info["variants"][0]["lods"][0] if info["type"] == "3dplant" else info["lods"][0]
        node = loader.loadSync(Filename.fromOsSpecific(str(folder / lod0["file"])))
        from panda3d.core import NodePath
        np_ = NodePath(node)
        lo, hi = np_.getTightBounds()
        assert lo.z > (-3.0 if "iceberg" in folder.name else -0.6) and lo.z < 0.05, (folder.name, lo.z)          # sits on / slightly in the ground
        assert abs(hi.z - lo.z - lod0["size_m"][2]) < 0.05      # Z is up
        for gnp in np_.findAllMatches("**/+GeomNode"):
            for g in gnp.node().getGeoms():
                fmt = g.getVertexData().getFormat()
                assert fmt.hasColumn(InternalName.getTexcoord()), folder.name
                assert fmt.hasColumn(InternalName.getTangent()), folder.name


def test_every_dressing_id_resolves():
    for eco, cfg in DRESSING.items():
        if not isinstance(cfg, dict):
            continue
        for key in ("rocks", "heroes", "plants", "cards"):
            for it in cfg.get(key, []):
                if it["id"].startswith(("arctic_", "amazon_", "savannah_", "reef_")):
                    assert scan_assets._asset(it["id"]) is not None, (eco, it["id"])
        g = cfg.get("ground", {}).get("id", "")
        if g.startswith(("arctic_", "amazon_", "savannah_", "reef_")):
            assert scan_assets._asset(g) is not None, (eco, g)


def test_arctic_uses_generated_assets_and_replaces_blobs():
    import os
    os.environ.pop("ECO_EXPLORE_SCANS", None)
    plan = scan_assets.plan("arctic")
    assert plan is not None
    assert {"rocks", "tundra_shrub", "lichen"} <= plan["replaces"]
    assert plan["ground"]["id"] == "arctic_tundra_ground"
    assert len(plan["heroes"]) >= 3 and len(plan["rocks"]) >= 8


def test_every_scan_has_a_licence_free_stand_in():
    """Quixel scans are git-ignored: every dressing item that uses one names a generated stand-in."""
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    d = json.loads((root / "assets" / "data" / "scan_dressing.json").read_text())
    missing = []
    for eco, cfg in d.items():
        if not isinstance(cfg, dict):
            continue
        for key, val in cfg.items():
            for it in [val] if key == "ground" else (val if isinstance(val, list) else []):
                if not isinstance(it, dict) or "id" not in it:
                    continue
                if (root / "assets" / "env" / it["id"]).exists() or it["id"].startswith("free_"):
                    continue
                free = it.get("free")
                ids = [free] if isinstance(free, str) else (free or [])
                ok = [f for f in ids if f.startswith("free_") or (root / "assets" / "env" / f / "asset.json").exists()]
                if not ok:
                    missing.append(f"{eco}/{key}/{it['id']}")
    assert not missing, missing


def test_resolve_prefers_scans_then_stand_ins(monkeypatch):
    from eco_explore.world import scan_assets as sa
    have = {"scan_x", "env_y"}
    monkeypatch.setattr(sa, "_asset", lambda i: {"type": "3d"} if i in have else None)
    monkeypatch.setattr(sa, "_licence_free", lambda i: i.startswith("env_"))
    item = {"id": "scan_x", "scale": [1, 2], "free": ["env_missing", "env_y"], "free_opts": {"scale": [3, 4]}}
    monkeypatch.delenv("ECO_EXPLORE_FREE", raising=False)
    assert sa._resolve(item)["id"] == "scan_x"
    monkeypatch.setenv("ECO_EXPLORE_FREE", "1")
    r = sa._resolve(item)
    assert r["id"] == "env_y" and r["scale"] == [3, 4] and "free" not in r
    have.discard("env_y")
    assert sa._resolve(item) is None
    assert sa._resolve({"id": "env_z", "free": "scan_x"}) is None      # scans never used in free mode
