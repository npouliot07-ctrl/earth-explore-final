"""Give every Quixel scan in assets/data/scan_dressing.json a licence-free stand-in.

    python tools/free_pack/map_free.py          # writes "free" / "free_opts" into the dressing (idempotent)

Quixel/Fab scans may not be redistributed (assets/scans is git-ignored), so a downloaded or cloned copy
of the app places these generated assets instead (see scan_assets._resolve). The stand-in is sized to
match the scan it replaces: its scale range is multiplied by (scan size / stand-in size), measured on the
largest side, unless the table gives a scale of its own.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DRESSING = ROOT / "assets" / "data" / "scan_dressing.json"

# scan id -> stand-in id, or a list of stand-ins per occurrence of the scan in that world, or
# (stand-in id, extra options). Stand-ins starting with "free_" come from the Higgsfield pack
# (tools/free_pack/build_free_pack.py); the others are made in Blender by tools/envgen/build.py.
MAP = {
    # savannah
    "dry_soil_ground_vl0heh2g": "free_savannah_soil",
    "shrubland_african_rock_boulder_sandstone_medium_02_yethben": "savannah_boulder",
    "sandstone_boulder_vmjjfei": "savannah_boulder",
    "dry_grass_tbbqejqr": "free_grass_clump",
    "dry_grass_ombmz2": ("free_grass_cards", {"grid": [4, 1], "count_k": 1.4, "width_k": 1.3}),
    # amazon
    "forest_terrain_tletcalfa": ("amazon_root_patch", {"count_k": 0.6}),
    "nordic_forest_ground_patch_root_tkwqbbofa": "amazon_root_patch",
    "forest_rocky_ground_wc2hbd0": "amazon_mossy_boulder_a",
    "broken_tree_branches_qdhxa": "amazon_branch_b",
    "mossy_tree_branch_qdups": "amazon_branch_a",
    "mossy_tree_stump_qdyf7": "amazon_stump",
    "fallen_pine_tree_rfgxx": "amazon_mossy_log",
    "lady_fern_wdvlditia": "free_fern",
    "xanadu_siroz": "free_philodendron",
    "ground_cover_sfcnq": "free_groundcover",
    "dragon_tree_wfypejzha": "free_dragon_tree",
    "broom_creeper_xfqicgrqx": "free_calathea",
    # coral reef
    "coral_beach_sand_tgzleibcw": "free_reef_sand",
    "nordic_coastal_cliff_ulejebpfa": "free_reef_bommie",
    "thai_beach_rocks_ueukcjega": "reef_rock_a",
    "thai_beach_corals_pack_ufzkbcjfa": ["reef_brain_coral_a", "reef_boulder_coral_a"],
    "coast_african_coral_set_02_yltqbfv": "reef_table_coral_a",
    "thai_beach_coral_ufglea3ga": ("free_reef_coral_colony", {"count_k": 0.5}),
    "thai_beach_coral_ufigdb1ga": "reef_leather_coral",
    "coral_stone_wfcnbfdr": "reef_rock_b",
    "coral_stone_wfbmej3r": "reef_rock_b",
    "starfish_ue2jfgyjw": "reef_starfish",
    "scone_barge_wreck": ("free_reef_wreck", {"scale": [1.25, 1.25]}),
    "seaweed_rdchrha2": ("free_seaweed_cards", {"grid": [2, 1]}),
    "seaweed_rejizna2": ("free_seaweed_cards", {"grid": [2, 1]}),
}
# Generated assets that are themselves swapped for better ones when the Higgsfield pack is installed.
UPGRADE = {
    "arctic_iceberg_a": ("free_iceberg_a", {}),
    "arctic_iceberg_b": ("free_iceberg_tabular", {"scale_k": 1.6}),
}


def _size(asset_id: str) -> float | None:
    for base in ("env", "scans"):
        p = ROOT / "assets" / base / asset_id / "asset.json"
        if p.exists():
            a = json.loads(p.read_text())
            lods = a["variants"][0]["lods"] if "variants" in a else a.get("lods", [])
            return max(lods[0]["size_m"]) if lods else None
    return None


def main() -> int:
    d = json.loads(DRESSING.read_text())
    n = 0
    for eco, cfg in d.items():
        if not isinstance(cfg, dict):
            continue
        seen: dict[str, int] = {}
        for key, val in cfg.items():
            items = [val] if key == "ground" else (val if isinstance(val, list) else [])
            for it in items:
                if not isinstance(it, dict) or "id" not in it:
                    continue
                sid = it.get("_scan", it["id"])
                if sid in UPGRADE:
                    fid, extra = UPGRADE[sid]
                    it["_scan"] = sid                     # remember the original for re-runs
                    it["id"], it["free"] = fid, sid
                    orig = it.get("free_opts", {}).get(sid, {}).get("scale") or it.get("scale", [1, 1])
                    it["free_opts"] = {sid: {"scale": orig}}
                    k = extra.get("scale_k", 1.0) * (_size(sid) or 1) / (_size(fid) or _size(sid) or 1)
                    it["scale"] = [round(s * k, 3) for s in it["free_opts"][sid]["scale"]]
                    n += 1
                    continue
                if sid not in MAP:
                    continue
                m = MAP[sid]
                if isinstance(m, list):
                    m = m[min(seen.get(sid, 0), len(m) - 1)]
                seen[sid] = seen.get(sid, 0) + 1
                fid, extra = (m, {}) if isinstance(m, str) else m
                opts = {k: v for k, v in extra.items() if k not in ("count_k", "width_k")}
                if "count_k" in extra and "count" in it:
                    opts["count"] = int(it["count"] * extra["count_k"])
                if "width_k" in extra and "width" in it:
                    opts["width"] = round(it["width"] * extra["width_k"], 3)
                if "scale" in it and "scale" not in opts:
                    a, b = _size(sid), _size(fid)
                    if a and b:
                        opts["scale"] = [round(s * a / b, 3) for s in it["scale"]]
                it["free"] = fid
                it["free_opts"] = opts
                n += 1
    DRESSING.write_text(json.dumps(d, indent=2) + "\n")
    print(f"{n} dressing items have a licence-free stand-in")
    return 0


if __name__ == "__main__":
    sys.exit(main())
