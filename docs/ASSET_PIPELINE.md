# Asset pipeline (Higgsfield, 3D models, audio)

## What was generated with Higgsfield

| Asset | Model | Status |
|---|---|---|
| 4 cinematic ecosystem photographs (16:9, 2K) | GPT Image 2.6 (medium quality) | Generated; recorded in `assets/higgsfield_manifest.json` |
| Documentary narration (all intro, environment, lab and species lines) | Seed Audio 1.0, preset voice "Arthur", speech rate −8 (calm) | Generated; recorded in the manifest |

**One manual step is required.** The development environment's network policy
blocked downloads from Higgsfield's CDN, so the files could not be placed in
the repository directly. Run this once on your own computer:

```bash
python tools/fetch_higgsfield_assets.py          # downloads into assets/images/higgsfield and assets/audio/narration
python tools/fetch_higgsfield_assets.py --check  # shows what is installed
```

The app works fully without them:

* **Images** fall back to previews rendered from the app's own 3D scenes
  (`assets/images/previews/`, produced by `tools/render_previews.py`).
* **Narration** runs silently on reading-pace timers: every narration feature
  (auto-advance, pause, replay, skip) keeps working with reading-pace timing.

Once downloaded, the app prefers the Higgsfield images (`app.preview_image`)
and plays the voice (`Narrator.say`) automatically - no code changes.

## 3D models: GLB/GLTF workflow

### How the 24 species models were made

1. **Reference image** (GPT Image 2.6, 1 credit): one animal, whole body, plain grey background.
   * Four-legged animals stand with all four legs separated, seen from the front-left three-quarter angle.
   * Birds glide with their wings spread.
   * Fish are seen exactly side-on with every fin spread.
   * The sea turtle is seen from above, flippers out.
2. **Image to 3D** (Hunyuan3D v3, PBR, 60k faces, 19 credits).
3. **Optimise**:
   ```
   blender -b -P tools/optimise_glb.py -- raw.glb <id> --tex 1024 --lods 20000,5000 --straighten -y
   ```
   * `--straighten` turns the body onto its axis, because image-to-3D keeps the photo's three-quarter angle.
   * Textures are shrunk to 1K JPEG, so 24 species stay light on memory.
   * The full model gets two lower-detail versions.
4. **Rig** the 20k-face version:
   * `tools/rig_quadruped.py --head -y` for four-legged animals
   * `tools/rig_bird.py --head -y` for birds
   * `tools/rig_fish.py --head -x --mode fish|shark|turtle` for reef animals
5. **Check**:
   * Render side and top views and clip frames in Blender.
   * Load every file in Panda3D (bounds, clip names).
   * Enter the settings in `assets/models/models.json`: heading 180 for models whose head points -Y, -90 for -X; size matched to the procedural model.
6. **Publish**: all 88 files go in one zip pack, recorded with every file's checksum under `species_model_packs` in `assets/higgsfield_manifest.json`.


The animals and plants you see are **procedural models built in Python**
(`eco_explore/world/creatures.py`, `vegetation.py`). This was a deliberate
choice: it guarantees every species exists, animates (legs, wings, fins, tails
are separate nodes driven by the simulation), loads instantly, has no
licensing risk and works on modest GPUs.

The engine also supports **drop-in GLB replacements**:

1. Generate or obtain a model (Higgsfield *Image to 3D* / `generate_3d`, or a
   CC0 library such as Poly Pizza / Quaternius).
2. Verify it:

   ```bash
   python tools/inspect_glb.py path/to/jaguar.glb
   ```

   This loads it through Panda3D + `panda3d-gltf` and reports vertices,
   triangles, textures, animations, real size and the scale the app will
   apply, with warnings for very dense meshes (>60k triangles) and missing
   textures. (Verified in development with a generated test GLB.)
3. Install it for a species: `python tools/inspect_glb.py jaguar.glb --install jaguar`
   copies it to `assets/models/jaguar.glb`. `CreatureModel` then loads it,
   normalises it to ~1.6 units long and sits it on the ground.

**Things to check on generated models** (do not assume compatibility):

* *Up axis:* glTF is Y-up; `panda3d-gltf` converts to Panda's Z-up. The model
  should face **+Y** (forward) - rotate it in Blender if it walks sideways.
* *Polygon count:* AI image-to-3D meshes are often 100k+ triangles. Decimate
  to 5-15k for animals (Blender → Decimate modifier → ratio 0.1) since dozens
  of copies are on screen.
* *Textures:* prefer embedded textures (`.glb`), PBR base colour at 1-2K.
* *Animation:* a static GLB is shown without leg animation (the procedural
  models animate). Rigged models can be added via `3d_rigging` with walk
  clips; wiring skeletal clips into `CreatureView.animate` is listed under
  future improvements.

## Audio

All environmental soundscapes, the five music beds and the UI sounds are
**synthesised from scratch** by `tools/generate_audio.py` (NumPy/SciPy noise,
oscillators and filters → OGG via ffmpeg). They are 100% original, so there is
nothing to license. Re-generate any time:

```bash
python tools/generate_audio.py            # everything
python tools/generate_audio.py amazon ui  # just some tracks
```

| Layer | Content |
|---|---|
| Amazon | rain on leaves, droplets, river, cicadas, crickets, canopy wind, songbirds, tinamou whistles, macaw squawks |
| Savannah | wind across grass, low wind, crickets, birds, hornbill calls, a distant lion |
| Arctic | howling resonant wind, blowing snow, ice creaks, distant wolf howls |
| Coral reef | muffled surge, snapping-shrimp crackle (the signature reef sound), bubbles, fish grunts |
| Music | orbit (globe), forest, plains, ice, deep - slow ambient pads with bells |

## Rendered previews

`tools/render_previews.py` builds each 3D environment off-screen, frames a
cinematic shot and saves `assets/images/previews/<eco>.jpg`, then renders a
studio portrait of every species to `assets/images/species/<eco>_<species>.png`.
Re-run it after changing an ecosystem's visuals or adding species.
