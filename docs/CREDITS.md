# Credits, licences and sources

## Third-party assets

| Asset | Source | Licence |
|---|---|---|
| Earth day texture (Blue Marble), night lights (Earth at Night / Black Marble), water mask | NASA Earth Observatory imagery, as packaged in the `three-globe` npm package | NASA imagery is public domain; package MIT |
| Inter typeface | The Inter Project Authors (rsms.me/inter) | SIL Open Font License 1.1 (`assets/fonts/LICENSE-Inter.txt`) |
| Ecosystem photographs (`assets/images/higgsfield/`) | Generated for this project with Higgsfield (GPT Image 2.6) | Generated content, owned by the project author under Higgsfield's terms |
| 3D animal models, all 24 species (`assets/models/`, fetched by `tools/fetch_higgsfield_assets.py`) | Generated for this project with Higgsfield: GPT Image 2.6 reference images, then Hunyuan3D v3 image-to-3D; optimised and rigged with the project's own Blender scripts | Generated content, owned by the project author under Higgsfield's terms |
| Narration (`assets/audio/narration/`) | Generated for this project with Higgsfield (Seed Audio 1.0) | Generated content, owned by the project author under Higgsfield's terms |
| Environment pack `eco_free_assets_v3` (`assets/env/free_*`, fetched by `tools/fetch_higgsfield_assets.py`): fern, philodendron, prayer plant, ground cover, dracaena, dry grass and seaweed textures; savannah soil and coral sand; two icebergs, a coral bommie, a coral colony and a sunken boat | Generated for this project with Higgsfield: GPT Image 2.6 photographs (cut out and made seamless by the project's scripts) and Hunyuan3D v3 image-to-3D models; built into game assets by `tools/free_pack/build_free_pack.py` | Generated content, owned by the project author under Higgsfield's terms |
| Soundtracks and field recordings (`eco_audio_v3`), globe soundtrack (`assets/audio/music/orbit.ogg`, in the environment pack) | Generated for this project with Higgsfield: ElevenLabs Music v2.5 and Mirelo text-to-audio; looped and level-matched by the project's scripts | Generated content, owned by the project author under Higgsfield's terms |
| Photoscanned plants, rocks, corals and grounds (`assets/scans/`, development machine only) | Quixel Megascans via Fab | Fab Standard License - **not redistributed**: the folder is git-ignored and excluded from the release zip; every downloaded copy uses the generated stand-ins above instead |
| Instrument samples used to perform the four ecosystem soundtracks (`assets/audio/music/plains, forest, ice, deep`) | FluidR3_GM by Frank Wen, per-note recordings from the midi-js-soundfonts project (github.com/gleitz/midi-js-soundfonts) | Creative Commons Attribution 3.0 (credit given here; samples not redistributed) |

## Original to this project

* The four ecosystem soundtracks: original compositions (`tools/compose_music.py`), performed with the samples above.
* All four synthesised soundscapes (`tools/compose_soundscapes.py`) and the interface sounds (`tools/generate_audio.py`): synthesised, no recordings.
* All 3D models: terrain, plants, corals, rocks, animals (procedural Python).
* Generated environment assets in `assets/env/` (tors, fallen branches, stumps, surface roots, reef rocks, sea stars, boulders, scree, ice, tundra plants, ground surfaces): sculpted, textured and baked from code by `tools/envgen` with Blender (`bpy`, GPL tool; its output is ours) and numpy.
* All UI graphics: glass panels, icons, pins, gradients (drawn with Pillow).
* Rendered previews and species portraits (`tools/render_previews.py`).

## Python libraries

Panda3D (BSD), panda3d-gltf (BSD), NumPy (BSD), SciPy (BSD), Matplotlib (PSF-based), Pillow (HPND), pytest (MIT).

## Sources for real-world reference data

Facts shown as *real-world reference* (never as simulation output) are cited in full, in MLA 9 format, in **[BIBLIOGRAPHY.md](BIBLIOGRAPHY.md)**. That page also has a table matching every fact in the app to its source(s). Conservation statuses follow the IUCN Red List as of December 2026.
