# Environment assets: audit, inventory and production plan

This is the working record for the environmental 3D asset production pass: what each world already
had, what was wrong with it, what was missing, and what has been built. Screenshots referenced here
are in `docs/env_audit/` (`before_*` = the audit baseline, `after_*` = after each batch), taken with
`tools/env_shots.py` from four fixed viewpoints per world (wide, mid, ground, look).

## How assets are made

| Kind | How | Where |
|---|---|---|
| Rocks, outcrops, ice, low plants, mats | `tools/envgen/build.py` — Blender (`bpy`) sculpts a dense mesh from primitives, voxel remeshing and noise; a procedural node material is baked onto a decimated, unwrapped game mesh (base colour × AO, tangent-space normal, roughness) | `assets/env/<id>/` |
| Tiling ground surfaces | `tools/envgen/ground.py` — periodic (FFT) noise and wrapped cell noise in numpy, so textures tile seamlessly; normal map from the height field | `assets/env/<id>/` |
| Trees, palms, corals, grass cards | Existing procedural systems (`eco_explore/world/trees.py`, `vegetation.py`) | generated at load |
| Distant mountains | `Biome._horizon` with `"style": "mountains"`: ridged noise, massifs, lit normals, snow above a snow line and on gentle slopes | generated at load |
| Wind and currents | `eco_explore/world/wind.py` + the vertex shader: per-vertex `sway` weight, gusting lean + flutter; shadows follow | runtime |
| Placement | `assets/data/scan_dressing.json` — scattering, clustering on/off habitat patches, landmarks on rings, near-water margins; every placed set is merged (instanced copies flattened) into few draw calls | runtime |

Every generated asset folder holds `lod0.glb`/`lod1.glb` (portable glTF 2.0), `lod0.bam`/`lod1.bam`
(what the app loads: tangents added, materials stripped, ~10x faster to load), `base`/`normal`/`orm`
maps and `asset.json` (size in metres, triangle counts, source). Z is up, 1 unit = 1 m, the ground
contact is at z = 0 (outcrops are modelled 0.4 m deeper so they sit in the ground on slopes).
Assets are original and made from code, so unlike `assets/scans/` (Quixel/Fab, not redistributable)
they are committed with the project.

Checks for each asset: built and previewed in the app's own renderer and loader
(`tools/envgen/preview.py`, output `docs/env_audit/assets_*.jpg`), then placed and photographed in its
world (`tools/env_shots.py`), plus the automated test `tests/test_env_assets.py` (files present,
sizes sane, triangle budgets, maps load, every dressing id resolves).

### Rebuilding the assets

The built assets are committed, so the app never needs Blender. To change or rebuild them:

```bash
python -m venv .venv-blender && source .venv-blender/bin/activate   # keep Blender apart from the app's venv
pip install bpy panda3d panda3d-gltf pillow numpy                   # bpy = Blender 5.1 as a Python module
python tools/envgen/build.py arctic          # or one id, e.g. arctic_tor_a; --list shows them all
python tools/envgen/ground.py                # tiling ground surfaces (numpy only)
python tools/envgen/preview.py arctic        # photograph the set with the app's renderer
python tools/env_shots.py arctic --tag after # photograph the world from the four audit viewpoints
```

A separate venv is recommended because `bpy` pins an older NumPy than the app's other dependencies.
Baking takes about a minute per rock on a laptop CPU.

## Audit (before this pass)

### Arctic — weakest world, highest priority
* **Usable:** sky and fog colours, falling snow, ice floes on the water, terrain shape with snow.
* **Needs improvement:** `tundra_shrub` and `lichen` were flat-shaded orange/green blobs; procedural rocks
  were purple-grey blobs; flat untextured ground; no cinematic lighting block (dull, grey look); empty
  horizon.
* **Missing:** rock outcrops/tors, glacial boulders, scree, ice formations and pressure ridges, distant
  snowy mountains, dwarf shrubs and mats (crowberry, dwarf birch, bearberry, moss campion), cotton-grass,
  a tundra ground surface.

### Amazon
* **Usable:** scanned ferns, xanadu, ground cover, dragon tree, branches, stumps, fallen pine; procedural
  canopy/emergent/understory trees, palms, wild bananas; river reflections.
* **Needs improvement:** canopy too sparse and bright (thin trunks, small crowns, no closed canopy); bare
  dirt floor without leaf litter; dry yellow savannah grass cards used as ground cover; a dotted grey
  lattice artefact in the sky in the eye-level view.
* **Missing:** buttress-rooted giants, a closed canopy, leaf litter, fungi, lianas, fallen logs, wet
  surfaces.

### Savannah
* **Usable:** scanned grass, rocks and soil; procedural acacias and baobabs.
* **Needs improvement:** perfectly circular waterholes; dark rectangular gaps in the grass (cells
  without cards); flat terrain.
* **Missing:** termite mounds, kopjes (granite outcrops), dry riverbed, acacia variety, fallen branches.

### Coral reef
* **Usable:** water colour, light rays, caustics, the wreck, scanned coral and stones.
* **Needs improvement:** corals are thin, uniform branching shapes (reads as a plant meadow); table coral
  is a flat pink disc; cartoon green bead-chain `seaweed_vine` dominates close views.
* **Missing:** massive brain and boulder corals, bommies and reef walls, seagrass beds, soft corals.

### Everything
* **Missing:** motion. Nothing moved in the wind or the current.

## Plan, ranked by visual impact and biome identity

1. **Wind and currents for all worlds** — done (batch 1).
2. **Arctic set** — done (batch 2): see the table below.
3. **Reef** — done (batch 3).
4. **Amazon** — done (batch 4); buttress-rooted giants were added in pass 2 (procedural); still open: fungi.
5. **Savannah** — done (batch 5); still open: acacia variety, fallen branches, a dry riverbed.

## Batch 2 — Arctic

Before / after: `docs/env_audit/before_arctic_*.jpg` and `after_arctic_*.jpg`; the asset line-up is
`docs/env_audit/assets_arctic.jpg`. The world went from a white plain with coloured blobs to patchy
late-season snow over moss-and-lichen tundra, granite tors on the skyline, boulders, scree, shoreline
ice, cotton-grass in the hollows, shrub mats, and a hazy ring of snow mountains. The terrain's snow is
now laid *over* the ground texture by the shader (`snow_cover`), filling the texture's hollows first so
drift edges look natural.

| Asset | What | Triangles (LOD0) | Placement |
|---|---|---|---|
| `arctic_tor_a/b/c` | Snow-capped granite tors (stacked, fused joint blocks, talus apron; snow on every ledge, orange and map lichen) | ≤ 5,200 | landmark rings 24–112 m |
| `arctic_boulder_a/b/c` | Glacial erratics with fracture facets, lichen, light snow | ≤ 1,800 | scattered |
| `arctic_scree` | Frost-shattered stones and pebbles | 2,600 | off the damp hollows |
| `arctic_ice_block`, `arctic_ice_ridge` | Ice blocks and a sea-ice pressure ridge (tilted slabs + rubble), blue internal fractures, snow dusting | 900 / 5,000 | on the shoreline |
| `arctic_mat_crowberry/birch/bearberry/campion` | Low tundra shrub mats; leaf texture, berries / autumn red / pink flowers | ≤ 900 | scattered, slight sway |
| `arctic_cottongrass` | Cotton-grass tussocks with white seed heads | ~1,500 | clustered in damp hollows, sways |
| `arctic_tundra_ground` | Tiling moss / lichen / gravel / stone / snow ground surface | — | whole terrain, 3.2 m tile |
| mountains + light | Snowy mountain ring, AgX cinematic light, sun glow, colder grade | — | `arctic.json` |

Replaced: procedural `rocks`, `tundra_shrub` and `lichen`.

## Batch 3 — Coral reef

Before / after: `docs/env_audit/before_coral_reef_*.jpg` and `after_coral_reef_*.jpg`; line-up
`docs/env_audit/assets_reef.jpg`. The reef had been a meadow of thin branching corals on sand; it now
has the massive framework real reefs are built on, with the branching corals thinned out between.

| Asset | What | Triangles (LOD0) | Placement |
|---|---|---|---|
| `reef_bommie_a/b` | Dead-coral limestone mounds 3–5 m: pores, ledges, pink coralline crusts, turf algae, sponges | 5,000 | on reef patches |
| `reef_brain_coral_a/b` | Brain coral heads with meandering valleys (zero-set of a domain-warped noise field) | 2,000–2,400 | on patches |
| `reef_boulder_coral_a/b` | Massive *Porites* mounds of fused lobes, knobbly skin; mustard and purple | 2,200–2,400 | on patches |
| `reef_table_coral_a/b` | Tabletop *Acropora*: stalk, 1–3 dished plates with lobed rims (replaces the flat pink disc) | 2,800 | on patches, tinted |
| `reef_leather_coral` | *Sarcophyton*: stalk and folded cap; sways in the current | 1,800 | on patches |
| `reef_seagrass` | Turtle-grass clumps with epiphyte-browned tips; sways | 900 | on the sand between patches |

Removed: the bead-chain `seaweed_vine` (420) and the procedural table corals. Staghorn and finger
corals cut by about 65% and 50%.

## Batch 4 — Amazon

| Change | What |
|---|---|
| `amazon_leaf_litter` | Tiling rainforest floor (`ground.py`): 2,600 fallen leaves stamped in layers (browns, ochres, reds, a few fresh green/yellow), midribs and veins, twigs, damp darker hollows; replaces the bare dirt scan |
| `amazon_floor_plants` | Side-view card atlas (`cards.py`): seedlings, paddle-leaved herbs, ferns, strap leaves, palm seedlings, heart-leaved creepers, spike-moss, sedges; replaces the dry yellow savannah grass that had been tinted green |
| Canopy | 175 canopy trees (was 130) at 1.0–1.3 scale, 14 emergent giants (was 9): a more closed canopy |
| Sky "lattice" (bug) | Not the sky: the near-camera dissolve on leaves within 2 m used interleaved-gradient noise over a wide band, which showed as a dotted lattice when a large frond crossed the view. The dissolve band is now narrow and uses white noise (`render_pipeline.py`) |

## Batch 5 — Savannah

| Change | What | Triangles |
|---|---|---|
| `savannah_kopje_a/b` | Kopjes: piles of rounded granite corestones with joint faces and dark crevices, iron staining, dust, lichen | 5,500 |
| `savannah_boulder` | Weathered granite boulder | 1,600 |
| `savannah_termite_mound_a/b` | Cathedral termite mounds: fluted clay spires with turrets and a spreading skirt | 2,200–3,000 |
| Waterholes | `"wobble"` in the pools layout gives each waterhole a lobed, kidney/bean outline; the simulation uses the same shape (`simulation/layout.py`) | — |
| Grass gaps (bug) | The dark "rectangles" were low ground between the shore height band and water level: no water, but treated as shore, so no grass. With pools as the only water, dry hollows are now lifted above that band with a smooth max (`terrain.py`); this also removed stray puddles | — |

## Pass 2 — four-world visual overhaul

Baseline for this pass: `docs/env_audit/pass1_*.jpg`; result: `pass2_*.jpg` (same four viewpoints).
The aim was depth, atmosphere and composition: every world now has real elevation, a distant skyline,
and landmarks to walk towards.

**Shared systems**

| System | What changed | Where |
|---|---|---|
| Large-scale relief | Long rolling rises and shallow valleys added to the terrain (`visual.relief`, `relief_scale`, `relief_ridges`); the relief fades out towards water (`relief_shore`) so shores, rivers and waterholes stay exactly where the simulation expects them | `world/terrain.py` |
| Skylines | The mountain ring now serves every land world: `rugged` blends alpine crests (Arctic) into old, rounded ranges (Savannah) or forested hills (Amazon); aerial haze fades far ridges | `Biome._horizon` |
| Landmark placement | Landmarks can be seated at a fixed depth (`sink`) or float at the waterline (`float`, icebergs), with controllable angular spread (`jitter_deg`) | `world/scan_assets.py` |
| Memory | Leaving a world now releases it: asset templates, generated textures, unused models/textures, and every node the finished world still referenced. Before this, each visited world stayed in memory and touring all four could run out | `world/biome.py` (`release_world_memory`) |

**New assets** (`python tools/envgen/build.py overhaul`)

| Asset | What | Triangles | Used in |
|---|---|---|---|
| `amazon_buttress_tree_a/b` | Rainforest giants (17–21 m trunks) with plank buttress roots that fan out and snake across the ground; furrowed bark, lichen, moss creeping up from the floor | 5,500–6,000 | Amazon landmarks |
| `amazon_mossy_log`, `amazon_mossy_boulder_a/b` | Rotting fallen trunk under moss; mossy, wet rocks | 1,400–2,400 | Amazon floor |
| `savannah_deadwood_a/b` | Sun-bleached fallen acacia limbs and logs | 1,600–1,800 | Savannah, bare-earth patches |
| `arctic_iceberg_a/b` | Icebergs with calving faces, blue bands, melt runnels and a wave-cut notch at the waterline | 5,000–5,500 | Arctic sea |
| `reef_spur_a/b` | Reef spurs built up in overhanging ledges with caves: the framework the corals grow on | 5,000–6,000 | Reef landmarks |

**Per world**

* **Savannah:** rolling plains (4.5 m relief), an old eroded mountain range on a hazy horizon, bare-earth
  clearings with scattered stones and dead wood, more variation in grass height, warm filmic grading
  (AgX tone mapping, sun glow in the haze, soft bloom).
* **Rainforest:** ten buttress-rooted giants as landmarks, mossy logs and boulders, gentle relief away
  from the river, forested hills closing the horizon.
* **Arctic:** 7 m of relief rising inland from the coast (snow-capped rises above the tundra), icebergs
  offshore, softer distant mountains; the stray inland ponds are gone.
* **Coral reef:** spur-and-groove terraces that step the reef up from sandy channels, ten reef spurs,
  clearer water with a longer visibility gradient, more suspended plankton.

## External generation (Higgsfield) — reserved for

None were needed in the end: the buttress-rooted trunk and the termite mounds were both built procedurally. The brain coral turned out to be easy to
make procedurally, so it was not generated. Rocks,
grass, ground and ice are never generated externally.

## Licence-free stand-ins for the photoscans (December 2026)

The Quixel/Fab scans in `assets/scans/` may not be redistributed, so a cloned or downloaded copy would
have shown plainer worlds than the demo. Every dressing item that uses a scan now names a stand-in
(`"free"` and `"free_opts"` in `assets/data/scan_dressing.json`, written by `tools/free_pack/map_free.py`,
which sizes each stand-in to the scan it replaces). `scan_assets._resolve` uses the scan when it is
installed and the stand-in otherwise; `ECO_EXPLORE_FREE=1` forces the stand-ins for testing.

| World | Scans replaced | Stand-ins |
|---|---|---|
| Savannah | dry soil, sandstone boulders, grass tussocks and grass cards | `free_savannah_soil`, `savannah_boulder`, `free_grass_clump`, `free_grass_cards` |
| Amazon | ferns, xanadu, ground cover, dragon tree, broom creeper, forest-floor patches, roots, rocky ground, branches, stump, fallen tree | `free_fern`, `free_philodendron`, `free_groundcover`, `free_dragon_tree`, `free_calathea`, `amazon_root_patch`, `amazon_mossy_boulder_a`, `amazon_branch_a/b`, `amazon_stump`, `amazon_mossy_log` |
| Coral reef | coral sand, coastal cliff, beach rocks, coral packs and sets, coral stones, starfish, barge wreck, seaweed and grass cards | `free_reef_sand`, `free_reef_bommie`, `reef_rock_a/b`, `reef_brain_coral_a`, `reef_boulder_coral_a`, `reef_table_coral_a`, `free_reef_coral_colony`, `reef_leather_coral`, `reef_starfish`, `free_reef_wreck`, `free_seaweed_cards`, `free_grass_cards` |
| Arctic | (no scans) | the Blender icebergs are upgraded to `free_iceberg_a` and `free_iceberg_tabular` when the pack is installed |

* `free_*` assets come from the Higgsfield environment pack (12 GPT Image photographs cut out to alpha
  or made seamless, five Hunyuan3D v3 models), built by `tools/free_pack/build_free_pack.py`: plants are
  rosettes of bent, textured cards (30-400 triangles instead of 1,000-3,000 for a scan), models are
  grounded, sized in metres and decimated to two LODs with UV-preserving simplification.
* The other stand-ins (branches, stump, roots, reef rocks, sea star) are the `free` set of `tools/envgen/build.py`.
* Memory: the rainforest drops from about 5.6 GB with scans to about 3 GB with the stand-ins.
