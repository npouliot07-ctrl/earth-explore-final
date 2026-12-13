"""Build EARTH EXPLORE's procedural environment assets with Blender (``bpy``).

    python tools/envgen/build.py                 # everything
    python tools/envgen/build.py arctic          # one biome's set
    python tools/envgen/build.py arctic_tor_a    # one asset
    python tools/envgen/build.py --list

Output: ``assets/env/<id>/`` with ``lod0.glb``/``lod1.glb`` (portable glTF), ``lod0.bam``/``lod1.bam`` (what
the app loads), ``base``/``normal``/``orm`` maps and ``asset.json`` - the same layout as the scanned
assets, so ``assets/data/scan_dressing.json`` places them like any scan. All assets are original, made
from code, and free to redistribute with the project.

Requires the ``bpy`` module (``pip install bpy`` - Blender as a Python module) and Panda3D.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import numpy as np  # noqa: E402

from envgen import core, materials as M, shapes as S  # noqa: E402


# ----------------------------------------------------------------------------------- recipes
def baked(asset_id, name, make_high, make_mat, tris, tex=1024, ao=0.6, cage=None, extra=None, sprigs=None):
    """High-detail sculpt -> decimated game mesh -> baked maps."""
    def run():
        core.reset()
        with core.Timer("sculpt"):
            high = make_high()
            print(f"  high: {core.triangle_count(high)} tris", flush=True)
        high.data.materials.append(make_mat())
        size = np.ptp(core.verts(high), 0)
        with core.Timer("retopo+uv"):
            low = core.decimate_copy(high, tris, asset_id)
            core.unwrap(low)
        with core.Timer("bake"):
            maps = core.bake_maps(high, low, tex, ao=ao, cage=cage or float(max(size)) * 0.02)
        if sprigs:                                       # (count, length m, width m)
            core.add_sprigs(low, *sprigs, seed=len(asset_id))
        return core.export_asset(asset_id, name, low, maps, extra=extra)
    return run


def tussock_asset(asset_id, name, seed, height):
    def run():
        core.reset()
        o = S.tussock(seed, height=height)
        size = 256
        v = np.linspace(0, 1, size)[:, None]
        rng = np.random.default_rng(seed)
        streak = rng.normal(0, 1, (1, size // 2)).repeat(size, 0) * 0.05
        # Left half: blades - dead straw at the base, green in the middle, bleached/tan tips (late summer).
        stops = np.array([[0.20, 0.16, 0.09], [0.32, 0.36, 0.13], [0.46, 0.50, 0.18], [0.70, 0.62, 0.40]])
        t = np.clip(v * 3, 0, 2.999)
        i = t.astype(int)
        f = t - i
        blade = stops[i[:, 0]] * (1 - f) + stops[i[:, 0] + 1] * f
        left = np.clip(blade[:, None, :] * (1 + streak[..., None]), 0, 1).repeat(1, 1)
        right = np.zeros((size, size // 2, 3))
        right[: size // 2] = (0.30, 0.28, 0.14)              # stems
        right[size // 2:] = (0.93, 0.93, 0.90)               # cotton
        img = np.concatenate([left, right], 1)              # rows: v=0 at the bottom (Blender order)
        maps = {"base": img, "rough": np.full((size, size), 0.75), "normal": None}
        return core.export_asset(asset_id, name, o, maps, lod1_ratio=0.4, extra={"foliage": True})
    return run


ARCTIC = {
    # Granite tors: the landmark outcrops, snow lying on every ledge.
    "arctic_tor_a": baked("arctic_tor_a", "Snow-capped granite tor", lambda: S.granite_tor(11, 4.6, 4.2, 4),
                          lambda: M.granite("granite_snow_a", snow=0.55, lichen=1.0), 5000),
    "arctic_tor_b": baked("arctic_tor_b", "Low granite outcrop", lambda: S.granite_tor(23, 2.6, 5.0, 3),
                          lambda: M.granite("granite_snow_b", snow=0.65, lichen=1.2), 4200),
    "arctic_tor_c": baked("arctic_tor_c", "Tall granite stack", lambda: S.granite_tor(37, 6.0, 3.2, 5),
                          lambda: M.granite("granite_snow_c", snow=0.45, lichen=0.8, tint=(0.95, 0.97, 1.03)), 5200),
    # Glacial erratics scattered across the tundra.
    "arctic_boulder_a": baked("arctic_boulder_a", "Glacial erratic boulder", lambda: S.boulder(41, 1.8, 0.7),
                              lambda: M.granite("boulder_a", snow=0.35, lichen=1.4, scale=0.6), 1600),
    "arctic_boulder_b": baked("arctic_boulder_b", "Lichen-covered boulder", lambda: S.boulder(53, 1.3, 0.55),
                              lambda: M.granite("boulder_b", snow=0.2, lichen=1.8, scale=0.5, tint=(1.05, 1.0, 0.95)), 1400),
    "arctic_boulder_c": baked("arctic_boulder_c", "Split boulder", lambda: S.boulder(67, 2.2, 0.8),
                              lambda: M.granite("boulder_c", snow=0.5, lichen=1.0, scale=0.7), 1800),
    "arctic_scree": baked("arctic_scree", "Frost-shattered scree", lambda: S.scree(71),
                          lambda: M.granite("scree", snow=0.0, lichen=0.6, scale=0.3), 2600, tex=1024),
    # Sea ice.
    "arctic_ice_ridge": baked("arctic_ice_ridge", "Sea-ice pressure ridge", lambda: S.pressure_ridge(83),
                              lambda: M.ice("ridge_ice", snow=0.55), 5000),
    "arctic_ice_block": baked("arctic_ice_block", "Ice block", lambda: S.ice_block(97),
                              lambda: M.ice("block_ice", snow=0.4, scale=0.6), 900, tex=512),
    # Tundra plants.
    "arctic_mat_crowberry": baked("arctic_mat_crowberry", "Crowberry mat", lambda: S.cushion_mat(101, 1.4, 0.2),
                                  lambda: M.tundra_mat("crowberry", "crowberry"), 900, tex=512, ao=0.7,
                                  extra={"foliage": True}, sprigs=(260, 0.07, 0.03)),
    "arctic_mat_birch": baked("arctic_mat_birch", "Dwarf birch (autumn)", lambda: S.cushion_mat(113, 1.6, 0.3),
                              lambda: M.tundra_mat("dwarf_birch", "dwarf_birch"), 900, tex=512, ao=0.7,
                              extra={"foliage": True}, sprigs=(240, 0.1, 0.05)),
    "arctic_mat_campion": baked("arctic_mat_campion", "Moss campion cushion", lambda: S.cushion_mat(127, 0.7, 0.12),
                                lambda: M.tundra_mat("moss_campion", "moss_campion", scale=0.6), 600, tex=512,
                                ao=0.7, extra={"foliage": True}, sprigs=(90, 0.04, 0.02)),
    "arctic_mat_bearberry": baked("arctic_mat_bearberry", "Bearberry mat", lambda: S.cushion_mat(131, 1.8, 0.14),
                                  lambda: M.tundra_mat("bearberry", "bearberry"), 900, tex=512, ao=0.7,
                                  extra={"foliage": True}, sprigs=(280, 0.08, 0.045)),
    "arctic_cottongrass": tussock_asset("arctic_cottongrass", "Cotton-grass tussock", 139, 0.5),
}

def seagrass_asset(asset_id, name, seed, height):
    def run():
        core.reset()
        o = S.seagrass(seed, height=height)
        size = 256
        v = np.linspace(0, 1, size)[:, None]
        u = np.linspace(0, 1, size)[None, :]
        stops = np.array([[0.50, 0.50, 0.36], [0.16, 0.34, 0.12], [0.24, 0.42, 0.16], [0.40, 0.38, 0.20]])
        t = np.clip(v * 3, 0, 2.999)
        i = t.astype(int)[:, 0]
        f = t - t.astype(int)
        col = stops[i] * (1 - f) + stops[i + 1] * f                 # pale base, green blade, epiphyte-brown tip
        vein = 1 - 0.18 * np.exp(-((u - 0.5) / 0.08) ** 2)          # midrib
        rng = np.random.default_rng(seed)
        spots = (rng.random((size, size)) > 0.985) * (v > 0.55) * 0.35  # encrusting specks near the tips
        img = np.clip(col[:, None, :] * vein[..., None] * (1 - spots[..., None]) + spots[..., None] * 0.8, 0, 1)
        img = np.broadcast_to(img, (size, size, 3)).copy()
        maps = {"base": img, "rough": np.full((size, size), 0.5), "normal": None}
        return core.export_asset(asset_id, name, o, maps, lod1_ratio=0.5, extra={"foliage": True})
    return run


REEF = {
    # Massive corals: the heads and mounds a reef is built from.
    "reef_brain_coral_a": baked("reef_brain_coral_a", "Brain coral", lambda: S.brain_coral(201, 1.4, 0.7),
                                lambda: M.coral("brain_a", "brain"), 2400, ao=0.85),
    "reef_brain_coral_b": baked("reef_brain_coral_b", "Grooved brain coral", lambda: S.brain_coral(211, 1.0, 0.6),
                                lambda: M.coral("brain_b", "brain", palette=[(0.18, 0.11, 0.05), (0.36, 0.26, 0.12),
                                                                            (0.54, 0.44, 0.26)]), 2000, ao=0.85),
    "reef_boulder_coral_a": baked("reef_boulder_coral_a", "Boulder coral (Porites)", lambda: S.boulder_coral(223, 1.9, 1.1),
                                  lambda: M.coral("porites_a", "porites"), 2400, ao=0.7),
    "reef_boulder_coral_b": baked("reef_boulder_coral_b", "Purple boulder coral", lambda: S.boulder_coral(233, 1.5, 0.8),
                                  lambda: M.coral("porites_b", "porites", palette=[(0.14, 0.05, 0.12), (0.28, 0.12, 0.26),
                                                                                (0.44, 0.26, 0.40)]), 2200, ao=0.7),
    "reef_bommie_a": baked("reef_bommie_a", "Reef bommie", lambda: S.bommie(241, 4.2, 2.4),
                           lambda: M.seabed_rock("bommie_a"), 5000),
    "reef_bommie_b": baked("reef_bommie_b", "Low reef mound", lambda: S.bommie(251, 5.0, 1.6),
                           lambda: M.seabed_rock("bommie_b"), 5000),
    # Plates, soft corals and seagrass.
    "reef_table_coral_a": baked("reef_table_coral_a", "Table coral (Acropora)", lambda: S.table_coral(263, 0.95),
                                lambda: M.coral("acropora_a", "acropora", scale=0.6), 2800, ao=0.7),
    "reef_table_coral_b": baked("reef_table_coral_b", "Tiered table coral", lambda: S.table_coral(271, 0.75),
                                lambda: M.coral("acropora_b", "acropora", scale=0.6), 2800, ao=0.7),
    "reef_leather_coral": baked("reef_leather_coral", "Leather coral (Sarcophyton)", lambda: S.leather_coral(281, 0.8),
                                lambda: M.coral("leather", "leather", scale=0.6), 1800, tex=512, ao=0.6),
    "reef_seagrass": seagrass_asset("reef_seagrass", "Turtle-grass clump", 291, 0.45),
}

SAVANNAH = {
    "savannah_kopje_a": baked("savannah_kopje_a", "Granite kopje", lambda: S.kopje(301, 7.0, 3.6),
                              lambda: M.warm_rock("kopje_a", "granite", scale=1.4, dust=0.5, lichen=0.6), 5500),
    "savannah_kopje_b": baked("savannah_kopje_b", "Low kopje", lambda: S.kopje(313, 8.5, 2.4),
                              lambda: M.warm_rock("kopje_b", "granite", scale=1.4, dust=0.6, lichen=0.4), 5500),
    "savannah_boulder": baked("savannah_boulder", "Weathered granite boulder", lambda: S.boulder(321, 2.0, 0.75),
                              lambda: M.warm_rock("boulder_s", "granite", scale=0.6, dust=0.5, lichen=0.6), 1600),
    "savannah_termite_mound_a": baked("savannah_termite_mound_a", "Cathedral termite mound",
                                      lambda: S.termite_mound(331, 3.2, 1.7), lambda: M.termite("termite_a", scale=0.8),
                                      3000, ao=0.7),
    "savannah_termite_mound_b": baked("savannah_termite_mound_b", "Small termite mound",
                                      lambda: S.termite_mound(343, 1.6, 1.3), lambda: M.termite("termite_b", scale=0.6),
                                      2200, ao=0.7),
}

# Second pass ("four worlds" overhaul): landmarks and layering for each world.
OVERHAUL = {
    "amazon_buttress_tree_a": baked("amazon_buttress_tree_a", "Buttress-rooted rainforest giant",
                                    lambda: S.buttress_tree(401, 21.0, 1.05, 6), lambda: M.bark("bark_a", "rainforest", 0.7),
                                    6000, tex=2048, ao=0.75),
    "amazon_buttress_tree_b": baked("amazon_buttress_tree_b", "Buttress-rooted fig",
                                    lambda: S.buttress_tree(409, 17.0, 0.85, 5), lambda: M.bark("bark_b", "rainforest", 0.85),
                                    5500, tex=2048, ao=0.75),
    "amazon_mossy_log": baked("amazon_mossy_log", "Mossy fallen trunk", lambda: S.fallen_log(419, 6.5, 0.42, 3),
                              lambda: M.bark("log", "log", 0.8), 2400, ao=0.7),
    "amazon_mossy_boulder_a": baked("amazon_mossy_boulder_a", "Mossy boulder", lambda: S.boulder(421, 2.2, 0.75),
                                    lambda: M.mossy_rock("moss_a", scale=0.7, moss=0.5), 1800),
    "amazon_mossy_boulder_b": baked("amazon_mossy_boulder_b", "Mossy rock", lambda: S.boulder(431, 1.3, 0.6),
                                    lambda: M.mossy_rock("moss_b", scale=0.5, moss=0.4), 1400),
    "savannah_deadwood_a": baked("savannah_deadwood_a", "Fallen acacia limb", lambda: S.fallen_log(433, 4.2, 0.2, 4),
                                 lambda: M.bark("dead_a", "dead", 0.0, scale=0.6), 1800, ao=0.6),
    "savannah_deadwood_b": baked("savannah_deadwood_b", "Sun-bleached log", lambda: S.fallen_log(439, 3.0, 0.3, 2),
                                 lambda: M.bark("dead_b", "dead", 0.0, scale=0.6), 1600, ao=0.6),
    "arctic_iceberg_a": baked("arctic_iceberg_a", "Iceberg", lambda: S.iceberg(443, 10.0, 7.0),
                              lambda: M.berg_ice("berg_a", scale=2.0, snow=0.45), 5500, ao=0.5),
    "arctic_iceberg_b": baked("arctic_iceberg_b", "Tabular iceberg", lambda: S.iceberg(449, 11.5, 3.6),
                              lambda: M.berg_ice("berg_b", scale=2.0, snow=0.7), 5000, ao=0.5),
    "reef_spur_a": baked("reef_spur_a", "Reef spur", lambda: S.reef_spur(457, 10.0, 3.6),
                         lambda: M.seabed_rock("spur_a", scale=1.4), 6000, tex=2048),
    "reef_spur_b": baked("reef_spur_b", "Reef ledge", lambda: S.reef_spur(461, 7.0, 2.6),
                         lambda: M.seabed_rock("spur_b", scale=1.2), 5000),
}

# Licence-free stand-ins for the Quixel scans (used whenever a scan is not installed, i.e. in every
# downloaded or cloned copy of the app). Geometry and materials from code; see also photo_assets.py.
FREE = {
    "amazon_branch_a": baked("amazon_branch_a", "Mossy fallen branch", lambda: S.fallen_log(501, 2.6, 0.09, 4),
                             lambda: M.bark("branch_a", "log", 0.75, scale=0.4), 900, tex=512, ao=0.6),
    "amazon_branch_b": baked("amazon_branch_b", "Broken dead branch", lambda: S.fallen_log(509, 1.8, 0.07, 3),
                             lambda: M.bark("branch_b", "rainforest", 0.3, scale=0.4), 700, tex=512, ao=0.6),
    "amazon_stump": baked("amazon_stump", "Rotting stump", lambda: S.stump(517, 0.42, 0.95),
                          lambda: M.bark("stump", "log", 0.85, scale=0.5), 1400, tex=1024, ao=0.75),
    "amazon_root_patch": baked("amazon_root_patch", "Surface roots", lambda: S.root_patch(523, 2.6),
                               lambda: M.bark("roots", "rainforest", 0.55, scale=0.5), 1400, tex=1024, ao=0.75),
    "reef_rock_a": baked("reef_rock_a", "Reef rock", lambda: S.boulder(531, 1.2, 0.6),
                         lambda: M.seabed_rock("reef_rock_a", scale=0.5), 1200, tex=1024),
    "reef_rock_b": baked("reef_rock_b", "Coral rubble stone", lambda: S.boulder(541, 0.6, 0.5),
                         lambda: M.seabed_rock("reef_rock_b", scale=0.3), 700, tex=512),
    "reef_starfish": baked("reef_starfish", "Sea star", lambda: S.starfish(551, 0.16),
                           lambda: M.starfish_skin("star"), 600, tex=512, ao=0.5),
}

SETS = {"arctic": ARCTIC, "reef": REEF, "savannah": SAVANNAH, "overhaul": OVERHAUL, "free": FREE}
ALL = {k: v for s in SETS.values() for k, v in s.items()}


def main(argv) -> int:
    if "--list" in argv:
        for s, items in SETS.items():
            print(s + ":", " ".join(items))
        return 0
    want = []
    for a in argv or list(SETS):
        want += list(SETS[a]) if a in SETS else [a]
    built = []
    for asset_id in want:
        t0 = time.time()
        print(f"{asset_id}:", flush=True)
        info = ALL[asset_id]()
        print(f"  -> {info['lods'][0]['triangles']} tris, {info['lods'][0]['size_m']} m  ({time.time() - t0:.0f} s)",
              flush=True)
        built.append(str(core.OUT / asset_id))
    # Convert to .bam with Panda3D in a separate process (bpy and Panda3D are kept apart).
    subprocess.run([sys.executable, str(HERE / "to_bam.py"), *built], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
