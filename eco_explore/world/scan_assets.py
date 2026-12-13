"""Optional photoscanned dressing (Quixel Megascans) for the 3D ecosystems.

``assets/data/scan_dressing.json`` says, per ecosystem, which converted scans
(``assets/scans/<id>/``, made by ``tools/megascans_import.py``) to place:
a ground surface, scattered rocks, distant hero rock formations and grass
clumps. Scans that are not on disk are skipped, and if none are present the
ecosystem keeps its procedural plants and rocks - so the project still runs
from a fresh clone, where the (licensed) scans are not included.

Scans need the realistic renderer; with ``--classic-renderer`` they are not used.
"""

from __future__ import annotations

import json
import math

import numpy as np
from panda3d.core import (Vec4, Filename, LODNode, Material, NodePath, SamplerState, Texture, TextureStage)

from ..config import ASSETS
from . import render_pipeline as rp
from .wind import sway_from_local, sway_from_terrain

SCANS = ASSETS / "scans"          # imported photoscans (not redistributed; see docs/ASSET_PIPELINE.md)
ENV = ASSETS / "env"              # procedural assets made by tools/envgen (committed, licence-free)
DRESSING = ASSETS / "data" / "scan_dressing.json"

_cache: dict[str, NodePath] = {}

#: How generated tree species move (profile in world/wind.py); corals are rigid, soft ones sway.
TREE_SWAY = {"canopy_tree": "tree", "emergent_tree": "tree", "understory_tree": "understory", "palm": "palm",
             "banana": "understory", "acacia": "tree", "baobab": None, "bush": "bush", "sea_fan": "fan",
             "seaweed_vine": "kelp", "anemone": "soft_coral"}


def folder_of(scan_id: str):
    """Where an asset lives: a generated environment asset (assets/env) or an imported scan (assets/scans)."""
    env = ENV / scan_id
    if (env / "asset.json").exists():
        return env
    return SCANS / scan_id


def _asset(scan_id: str) -> dict | None:
    f = folder_of(scan_id) / "asset.json"
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def free_only() -> bool:
    """True when the licence-free stand-ins must be used even if the Quixel scans are installed
    (``ECO_EXPLORE_FREE=1``): shows exactly what a downloaded copy of the app looks like."""
    import os
    return os.environ.get("ECO_EXPLORE_FREE", "") not in ("", "0")


def _licence_free(asset_id: str) -> bool:
    return (ENV / asset_id / "asset.json").exists()


def _resolve(it: dict | None) -> dict | None:
    """The item to place: its first available asset, Quixel scans only when they are installed.

    ``"free"`` names the stand-in (an asset generated for this project, in assets/env) - one id or a list
    tried in order - and ``"free_opts"`` overrides settings for it (count, scale...); ``free_opts`` may also
    be keyed by stand-in id. Quixel scans may not be redistributed, so every copy of the app that is
    downloaded or cloned uses the stand-ins; ``ECO_EXPLORE_FREE=1`` shows that look on a machine with scans.
    An item whose own id is a generated asset is used in either case."""
    if not it:
        return None
    main = it["id"]
    if _asset(main) and (_licence_free(main) or not free_only()):
        return it
    free = it.get("free") or []
    opts = it.get("free_opts", {})
    for fid in [free] if isinstance(free, str) else free:
        if _licence_free(fid) and _asset(fid):
            out = {k: v for k, v in it.items() if k not in ("free", "free_opts")}
            out["id"] = fid
            out.update(opts.get(fid, {}) if fid in opts else {k: v for k, v in opts.items() if not _licence_free(k)})
            return out
    return None


def plan(eco_id: str) -> dict | None:
    """The dressing for this ecosystem, limited to scans that are actually installed (None if nothing)."""
    import os
    if rp.ACTIVE != "natural" or not DRESSING.exists() or os.environ.get("ECO_EXPLORE_SCANS") == "0":
        return None
    try:
        cfg = json.loads(DRESSING.read_text(encoding="utf-8")).get(eco_id)
    except (OSError, json.JSONDecodeError):
        return None
    if not cfg:
        return None
    out = {"replaces": set()}
    for key in ("patches", "near_fade"):
        if key in cfg:
            out[key] = cfg[key]
    ground = _resolve(cfg.get("ground"))
    if ground:
        out["ground"] = ground
    if cfg.get("trees"):
        out["trees"] = cfg["trees"]
        for it in cfg["trees"]:
            out["replaces"].update(it.get("replaces", []))
    for key in ("rocks", "heroes", "plants", "cards"):
        items = [r for r in (_resolve(it) for it in cfg.get(key, [])) if r]
        if items:
            out[key] = items
            for it in items:
                out["replaces"].update(it.get("replaces", []))
    return out if len(set(out) - {"replaces", "patches", "near_fade"}) else None


def _tex(path, srgb: bool) -> Texture:
    from builtins import base  # noqa: A004 - Panda3D's global ShowBase
    t = base.loader.loadTexture(Filename.fromOsSpecific(str(path)))
    if srgb:
        t.setFormat(Texture.F_srgb_alpha if t.getNumComponents() == 4 else Texture.F_srgb)
    t.setMinfilter(SamplerState.FT_linear_mipmap_linear)
    t.setAnisotropicDegree(4)
    return t


def apply_maps(node: NodePath, folder, maps: dict, plant: bool = False) -> None:
    """Put a scan's base colour / normal / roughness maps and material on ``node``."""
    if maps.get("base"):
        node.setTexture(TextureStage.getDefault(), _tex(folder / maps["base"], True), 1)
    if maps.get("normal"):
        ts = TextureStage("normal")
        ts.setMode(TextureStage.MNormal)
        node.setTexture(ts, _tex(folder / maps["normal"], False), 1)
        node.setShaderInput("normal_strength", 1.0)
    if maps.get("orm"):
        ts = TextureStage("orm")
        ts.setMode(TextureStage.MSelector)
        node.setTexture(ts, _tex(folder / maps["orm"], False), 1)
    mat = Material(f"scan-{folder.name}")
    mat.setBaseColor((1, 1, 1, 1))
    mat.setRoughness(1.0)
    mat.setMetallic(0.0)
    node.setMaterial(mat, 1)
    node.setShaderInput("srgb_decode", 0.0)
    node.setShaderInput("wrap", 0.35 if plant else 0.08)
    if plant:
        node.setShaderInput("vcol_mix", 0.0)      # Megascans plants keep wind/AO data in vertex colours
        node.setShaderInput("foliage", 0.7)
        node.setShaderInput("alpha_cutoff", 0.45)
        node.setTwoSided(True)


def load_scan(scan_id: str, lod: int = 0, variant: str | None = None) -> NodePath | None:
    """A textured copy-able scan model (cached)."""
    key = f"{scan_id}:{variant}:{lod}"
    if key in _cache:
        return _cache[key]
    info = _asset(scan_id)
    if info is None:
        return None
    from builtins import base  # noqa: A004
    folder = folder_of(scan_id)
    if info["type"] == "3dplant":
        var = next((v for v in info["variants"] if v["variant"] == variant), info["variants"][0])
        lods = var["lods"]
        f = lods[min(lod, len(lods) - 1)]["file"]
        maps = info["billboard_maps"] if lod >= 2 and info.get("billboard_maps") else info["maps"]
    else:
        f = info["lods"][0]["file"]
        maps = info["maps"]
    m = base.loader.loadModel(Filename.fromOsSpecific(str(folder / f)), noCache=True)
    holder = NodePath(f"scan-{scan_id}")
    m.reparentTo(holder)
    apply_maps(holder, folder, maps, plant=info["type"] == "3dplant" or bool(info.get("foliage")))
    _cache[key] = holder
    return holder


def _merged(template: NodePath, placements, name: str, tilt: float = 0.0, rng=None, flatten: bool = True) -> NodePath:
    """Copies of ``template`` at (x, y, z, heading, scale), flattened into as few draw calls as possible."""
    group = NodePath(name)
    for (x, y, z, h, s) in placements:
        c = template.copyTo(group)
        c.setPosHprScale(x, y, z, h, rng.uniform(-tilt, tilt) if rng is not None else 0,
                         rng.uniform(-tilt, tilt) if rng is not None else 0, s, s, s)
    if flatten:
        group.flattenStrong()
    return group


class ScanDressing:
    """Places the planned scans into a Biome. Created by Biome when :func:`plan` returns something."""

    TREE_LABELS = {"canopy_tree": "Growing the canopy", "emergent_tree": "Raising the emergent giants",
                   "understory_tree": "Growing the understory trees", "palm": "Growing palms",
                   "banana": "Growing wild bananas"}

    def __init__(self, biome, cfg: dict, defer: bool = False) -> None:
        """Dress the terrain with scanned assets. With ``defer`` the work is only planned: run it with
        :meth:`run_step` (one labelled piece per call) so a loading screen can show progress."""
        self.perches: list = []           # (N, 4) arrays of branch tops animals can stand on
        self.biome = biome
        self.cfg = cfg
        self.root = biome.root.attachNewNode("scans")
        self.root.setShaderInput("near_fade", float(cfg.get("near_fade", 2.0)))   # plants dissolve at the lens
        self.rng = np.random.default_rng(1234)
        self.wind_on = bool(getattr(biome, "wind", None) and biome.wind.enabled)
        self.stats = {"rocks": 0, "heroes": 0, "plant_clumps": 0, "grass_cards": 0, "trees": 0}
        self.placed: dict[str, list] = {"rocks": [], "heroes": [], "plants": [], "cards": [], "trees": []}
        t = biome.terrain
        self.keep_clear: list[tuple[float, float, float]] = []      # (x, y, radius) around hero props
        self.patches = None
        plan = [("Placing landmarks", (lambda it=it: self._heroes(it, t))) for it in cfg.get("heroes", [])]
        plan.append(("Mapping plant patches", lambda: setattr(self, "patches", self._make_patches(cfg.get("patches"), t))))
        if "ground" in cfg:
            plan.append(("Laying the ground cover", lambda: self._ground(cfg["ground"])))
        plan += [("Placing rocks", (lambda it=it: self._rocks(it, t))) for it in cfg.get("rocks", [])]
        plan += [("Planting the undergrowth", (lambda it=it: self._plants(it, t))) for it in cfg.get("plants", [])]
        plan += [("Spreading grasses and ferns", (lambda it=it: self._cards(it, t))) for it in cfg.get("cards", [])]
        plan += [(self.TREE_LABELS.get(it.get("species"), "Growing trees"), (lambda it=it: self._trees(it, t)))
                 for it in cfg.get("trees", [])]
        self.plan = plan
        if not defer:
            for _, fn in plan:
                fn()

    def _ground(self, g: dict) -> None:
        info = _asset(g["id"])
        ground = self.biome.ground
        apply_maps(ground, folder_of(g["id"]), info["maps"])
        # Terrain UVs are world metres / 8; repeat the scan every ``tile_m`` metres.
        k = 8.0 / float(g.get("tile_m", 2.5))
        for ts in ground.findAllTextureStages():
            ground.setTexScale(ts, k, k)
        ground.setShaderInput("vcol_mix", float(g.get("vertex_colour_mix", 0.45)))
        ground.setShaderInput("detail_macro", float(g.get("macro_scale", 0.11)))
        ground.setShaderInput("wrap", 0.0)
        if g.get("tint"):
            ground.setColorScale(*g["tint"], 1)
        if g.get("snow_cover"):                  # snow drifts (terrain vertex alpha) laid over the texture
            c = g["snow_cover"]
            ground.setShaderInput("snow_cover", Vec4(c[0], c[1], c[2], 1.0))

    def _make_patches(self, pc, t) -> list:
        """Reef patches (or any clumped habitat): shared centres + radii that items can cluster on or avoid."""
        if not pc:
            return []
        land = not self.biome.underwater
        near = int(pc.get("near", 0))                  # a few patches always in view of the opening camera
        centres = t.random_points(near, self.rng, land=land, inner=float(pc.get("near_inner", 16)),
                                  avoid_center=float(pc.get("avoid_center", 6)))
        centres += t.random_points(int(pc.get("count", 12)) - near, self.rng, land=land,
                                   inner=float(pc.get("inner", 45)), avoid_center=float(pc.get("avoid_center", 6)))
        r0, r1 = pc.get("radius", [5, 10])
        out = []
        for (x, y) in centres:
            r = float(self.rng.uniform(r0, r1))
            if all((x - cx) ** 2 + (y - cy) ** 2 > (r + cr) ** 2 for (cx, cy, cr) in self.keep_clear):
                out.append((x, y, r))
        return out

    def _points(self, t, n, inner, avoid=0.0, min_r=0.0, where=None):
        if where in ("on_patches", "off_patches") and self.patches:
            return self._patch_points(t, n, inner, avoid, where)
        pts = t.random_points(n * 3 if min_r else n, self.rng, land=not self.biome.underwater, inner=inner,
                              avoid_center=avoid)
        if min_r:
            pts = [p for p in pts if math.hypot(*p) >= min_r][:n]
        return pts

    def _patch_points(self, t, n, inner, avoid, where):
        P = np.array(self.patches)
        out, tries = [], 0
        w = P[:, 2] ** 2 / (P[:, 2] ** 2).sum()
        while len(out) < n and tries < n * 40:
            tries += 1
            if where == "on_patches":                  # dense in the middle of a patch, thinning to its edge
                k = int(self.rng.choice(len(P), p=w))
                r = P[k, 2] * min(1.0, abs(self.rng.normal(0, 0.5)))
                a = self.rng.uniform(0, 2 * math.pi)
                x, y = P[k, 0] + math.cos(a) * r, P[k, 1] + math.sin(a) * r
            else:
                x, y = self.rng.uniform(-inner, inner, 2)
                if (((P[:, 0] - x) ** 2 + (P[:, 1] - y) ** 2) < (P[:, 2] * 0.85) ** 2).any():
                    continue
            if abs(x) > t.half - 3 or abs(y) > t.half - 3 or x * x + y * y < avoid * avoid:
                continue
            if any((x - cx) ** 2 + (y - cy) ** 2 < cr * cr for (cx, cy, cr) in self.keep_clear):
                continue
            out.append((float(x), float(y)))
        return out

    def _rocks(self, it: dict, t) -> None:
        """Static props scattered over the ground: rocks, and also low plants (``sway`` makes them move)."""
        tpl = load_scan(it["id"])
        if self.wind_on and it.get("sway"):
            sway_from_local(tpl, it["sway"], float(it.get("sway_stiffness", 1.0)))
        info = _asset(it["id"])
        h = info["lods"][0]["size_m"][2]
        lo, hi = it.get("scale", [0.7, 1.4])
        if it.get("near_water"):
            pts = self._near_water(t, int(it.get("count", 50)))
        else:
            pts = self._points(t, int(it.get("count", 20)), it.get("inner", t.half - 10), it.get("avoid_center", 0.0),
                              where=it.get("where"))
        pl = []
        for (x, y) in pts:
            s = self.rng.uniform(lo, hi)
            z = t.height_at(x, y) - h * s * float(it.get("embed", 0.25))
            pl.append((x, y, z, self.rng.uniform(0, 360), s))
        self.placed["rocks"] += [p[:3] for p in pl]
        node = _merged(tpl, pl, f"rocks-{it['id']}", tilt=8, rng=self.rng)
        node.reparentTo(self.root)
        if it.get("tint"):
            node.setColorScale(*it["tint"], 1)
        self.stats["rocks"] += len(pl)

    def _near_water(self, t, n: int):
        """Points on the dry/wet margin around water (pebbles, mud edges)."""
        out, tries = [], 0
        lvl = t.water_level
        while len(out) < n and tries < n * 400:
            tries += 1
            x, y = self.rng.uniform(-t.half + 5, t.half - 5, 2)
            h = t.height_at(x, y)
            if lvl - 0.05 < h < lvl + 0.9:
                out.append((x, y))
        return out

    def _trees(self, it: dict, t) -> None:
        from . import trees
        lo, hi = it.get("scale", [0.9, 1.2])
        pts = self._points(t, int(it.get("count", 20)), it.get("inner", t.half - 8), it.get("avoid_center", 14.0),
                          where=it.get("where"))
        pl = [(x, y, t.height_at(x, y) - float(it.get("sink", 0.15)), self.rng.uniform(lo, hi)) for (x, y) in pts
              if self.biome.underwater or t.height_at(x, y) > t.water_level + 0.6]
        forest = trees.build_forest(it["species"], pl, self.rng, perches=self.perches)
        forest.reparentTo(self.root)
        prof = it.get("sway", TREE_SWAY.get(it["species"]))
        if self.wind_on and prof:
            sway_from_terrain(forest, t, prof, float(it.get("sway_stiffness", 1.0)), reference=self.biome.root)
        if it.get("tint"):                         # e.g. a group of pink corals
            forest.setColorScale(*it["tint"], 1)
        self.placed["trees"] += [p[:3] for p in pl]
        self.stats["trees"] += len(pl)

    def _heroes(self, it: dict, t) -> None:
        tpl = load_scan(it["id"])
        info = _asset(it["id"])
        h = info["lods"][0]["size_m"][2]
        lo, hi = it.get("scale", [0.8, 1.2])
        r0, r1 = it.get("ring", [80, 130])
        pl = []
        for k in range(int(it.get("count", 3))):
            a = math.radians(it.get("start_deg", 20) + k * (360.0 / max(1, it.get("count", 3))) + self.rng.uniform(-1, 1) * float(it.get("jitter_deg", 25)))
            r = self.rng.uniform(r0, r1)
            x, y = math.cos(a) * r, math.sin(a) * r
            s = self.rng.uniform(lo, hi)
            hd = self.rng.uniform(0, 360)
            if it.get("bury_footprint"):
                # Seat on the lowest seabed point under the footprint: a scanned ground slab stays buried.
                sx, sy = (np.array(info["lods"][0]["size_m"][:2]) * s / 2)
                ch, sh = math.cos(math.radians(hd)), math.sin(math.radians(hd))
                zs = [t.height_at(x + u * sx * ch - v * sy * sh, y + u * sx * sh + v * sy * ch)
                      for u in (-1, 0, 1) for v in (-1, 0, 1)]
                z = min(zs) - float(it.get("sink", 0.3))
            elif it.get("float"):                      # icebergs: the model's z = 0 is its waterline
                z = t.water_level
            else:
                z = t.height_at(x, y) - float(it.get("sink", h * s * 0.1))
            pl.append((x, y, z, hd, s))
            self.keep_clear.append((x, y, max(info["lods"][0]["size_m"][:2]) * s * 0.55))
        self.placed["heroes"] += [p[:3] for p in pl]
        node = _merged(tpl, pl, f"heroes-{it['id']}")
        node.reparentTo(self.root)
        self.stats["heroes"] += len(pl)

    def _plants(self, it: dict, t) -> None:
        info = _asset(it["id"])
        variants = [v["variant"] for v in info["variants"]]
        n_lods = min(len(v["lods"]) for v in info["variants"])
        lo, hi = it.get("scale", [0.8, 1.3])
        cell = float(it.get("cell_m", 14.0))
        near, mid = it.get("lod_m", [14.0, 40.0])
        pts = self._points(t, int(it.get("count", 600)), it.get("inner", t.half - 6), it.get("avoid_center", 0.0),
                          where=it.get("where"))
        cells: dict[tuple[int, int], list] = {}
        for (x, y) in pts:
            cells.setdefault((int(math.floor(x / cell)), int(math.floor(y / cell))), []).append(
                (x, y, t.height_at(x, y) - 0.03, self.rng.uniform(0, 360), self.rng.uniform(lo, hi),
                 variants[int(self.rng.integers(0, len(variants)))]))
        self.placed["plants"] += [p[:3] for c in cells.values() for p in c]
        for (cx, cy), items in cells.items():
            center = ((cx + 0.5) * cell, (cy + 0.5) * cell)
            lod = LODNode(f"grass-{cx}-{cy}")
            lnp = self.root.attachNewNode(lod)
            lnp.setPos(center[0], center[1], t.height_at(*center))
            switches = [(near, 0.0), (mid, near), (2000.0, mid)][:n_lods]
            for level, (far, nr) in enumerate(switches):
                group = NodePath(f"lvl{level}")
                for var in variants:
                    sel = [(x - center[0], y - center[1], z - lnp.getZ(), hh, s) for (x, y, z, hh, s, v) in items if v == var]
                    if sel:
                        tpl = load_scan(it["id"], level, var)
                        if self.wind_on and it.get("sway", "plant"):
                            sway_from_local(tpl, it.get("sway", "plant"), float(it.get("sway_stiffness", 1.0)))
                        _merged(tpl, sel, "g", rng=None, flatten=False).reparentTo(group)
                group.flattenStrong()
                group.reparentTo(lnp)
                lod.addSwitch(far, nr)
            self.stats["plant_clumps"] += len(items)

    def _cards(self, it: dict, t) -> None:
        """Dense grass from a side-view atlas: clumps of 3 crossed, alpha-cut cards (6 triangles each)."""
        info = _asset(it["id"])
        folder = folder_of(it["id"])
        templates = [_card_clump(self.rng, float(it.get("width", 0.9)), it.get("grid")) for _ in range(6)]
        if self.wind_on and it.get("sway", "card"):
            for tpl in templates:
                sway_from_local(tpl, it.get("sway", "card"), float(it.get("sway_stiffness", 1.0)))
        h0, h1 = it.get("height", [0.45, 0.9])
        cell = float(it.get("cell_m", 12.0))
        far = float(it.get("draw_m", 70.0))
        pts = self._points(t, int(it.get("count", 20000)), it.get("inner", 72.0), it.get("avoid_center", 0.0),
                          where=it.get("where"))
        margin = float(it.get("bare_water_margin", 0.3))     # trampled, bare mud around waterholes
        if not self.biome.underwater:
            pts = [(x, y) for (x, y) in pts if t.height_at(x, y) > t.water_level + margin]
        cells: dict[tuple[int, int], list] = {}
        for (x, y) in pts:
            cells.setdefault((int(math.floor(x / cell)), int(math.floor(y / cell))), []).append((x, y))
        for (cx, cy), items in cells.items():
            center = ((cx + 0.5) * cell, (cy + 0.5) * cell)
            cz = t.height_at(*center)
            group = NodePath("cards")
            for (x, y) in items:
                c = templates[int(self.rng.integers(0, len(templates)))].copyTo(group)
                hh = self.rng.uniform(h0, h1)
                c.setPos(x - center[0], y - center[1], t.height_at(x, y) - cz - 0.04)
                c.setH(self.rng.uniform(0, 360))
                c.setScale(self.rng.uniform(0.8, 1.2), self.rng.uniform(0.8, 1.2), hh)
                k = self.rng.uniform(0.78, 1.08)
                g = self.rng.random()                       # some clumps greener / greyer, most golden
                tr, tg, tb = it.get("tint", (1.0, 1.0, 1.0))  # e.g. green-tinted grass in the rainforest
                c.setColorScale(tr * k * (0.86 + 0.1 * (1 - g)), tg * k * (0.86 + 0.06 * g),
                                tb * k * (0.74 + 0.12 * g), 1)
            group.flattenStrong()
            lod = LODNode(f"cards-{cx}-{cy}")
            lnp = self.root.attachNewNode(lod)
            lnp.setPos(center[0], center[1], cz)
            group.reparentTo(lnp)
            lod.addSwitch(far, 0.0)
            apply_maps(lnp, folder, {"base": info["maps"].get("base")}, plant=True)
            lnp.setShaderInput("wrap", 0.5)
            lnp.setShaderInput("foliage", 0.85)
            if it.get("tint"):
                lnp.setShaderInput("vcol_mix", 1.0)     # the per-clump tint lives in the vertex colours
            from .water_reflect import no_reflection
            no_reflection(lnp)            # dense grass is too costly to draw twice
            self.stats["grass_cards"] += len(items)
        self.placed["cards"] += [(x, y, 0.0) for c in cells.values() for (x, y) in c]


def _card_clump(rng, width: float, grid=None) -> NodePath:
    """Three vertical quads at 60 degrees, each showing a random slice of the grass strip (height 1, scaled later).

    Normals point mostly up so the cards light like a soft grass canopy instead of flat, dark-backed sheets.
    """
    from panda3d.core import Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat, GeomVertexWriter
    vdata = GeomVertexData("card", GeomVertexFormat.getV3n3t2(), Geom.UH_static)
    vw, nw, tw = (GeomVertexWriter(vdata, c) for c in ("vertex", "normal", "texcoord"))
    tris = GeomTriangles(Geom.UH_static)
    for k in range(3):
        a = math.radians(k * 60 + rng.uniform(-12, 12))
        dx, dy = math.cos(a) * width / 2, math.sin(a) * width / 2
        if grid:                                  # atlas of separate plants: one whole cell per card
            cols, rows = grid
            cx, cy = int(rng.integers(0, cols)), int(rng.integers(0, rows))
            u0, u1 = (cx + 0.04) / cols, (cx + 0.96) / cols
            v0, v1 = cy / rows, (cy + 0.98) / rows
        else:
            u0 = rng.uniform(0.0, 0.55)
            u1 = u0 + rng.uniform(0.3, 0.45)
            v0, v1 = 0.0, 1.0
        nx, ny = -math.sin(a) * 0.35, math.cos(a) * 0.35
        base = k * 4
        for (px, py, pz, u, v) in ((-dx, -dy, 0, u0, v0), (dx, dy, 0, u1, v0), (dx, dy, 1, u1, v1), (-dx, -dy, 1, u0, v1)):
            vw.addData3(px, py, pz)
            nw.addData3(nx, ny, 0.94)
            tw.addData2(u, v)
        tris.addVertices(base, base + 1, base + 2)
        tris.addVertices(base, base + 2, base + 3)
    geom = Geom(vdata)
    geom.addPrimitive(tris)
    gn = GeomNode("card-clump")
    gn.addGeom(geom)
    return NodePath(gn)
