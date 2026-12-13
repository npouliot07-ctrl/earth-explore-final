# Earth Explore - technical documentation

The full technical write-up (rendering, simulation, audio, testing, project structure). The short project README is [../README.md](../README.md).

**An interactive 3D ecosystem exploration simulator, written in Python.**
Spin a photoreal Earth, choose an ecosystem, watch a narrated documentary-style introduction, then step inside a living 3D world where every animal is an individual in a real agent-based simulation. Change the climate in the Simulation Lab and watch the consequences unfold in live charts, including side-by-side A/B experiments.

*Queen's University - Computer Science individual project.*

![Globe](screenshots/41_tour_selected.png)

| Narrated introduction | Living 3D environment |
|---|---|
| ![Intro](screenshots/42_tour_intro.png) | ![Environment](screenshots/44_tour_species.png) |
| **Simulation Lab (A/B experiment)** | **Coral reef** |
| ![Lab](screenshots/45_tour_lab.png) | ![Reef](screenshots/13_env_coral_reef.png) |

---

## Contents
1. [Quick start: how to use the app](#quick-start-how-to-use-the-app)
2. [What it does](#what-it-does)
3. [Installation](#installation)
4. [Running it](#running-it)
5. [Controls](#controls)
6. [How it works](#how-it-works)
7. [Project structure](#project-structure)
8. [Testing](#testing)
9. [Credits](#credits)

---

## Quick start: how to use the app

A first visit takes about 5 minutes. Put on headphones: the narration and sound are a large part of the experience.

1. **Start it.** Run `python main.py` (Mac: `python3 main.py`). A "wear headphones" card appears; click or press any key to skip it.
2. **Explore the globe.** Drag to spin the Earth and scroll to zoom. The narrator welcomes you (switch **Guided / Free** at the bottom left to turn the automatic narration on or off).
3. **Choose a place.** Click one of the four photo markers on the globe, or a name in the **Destinations** list (keys **1-4**). A panel opens with real-world facts, the key species and the model's current state.
4. **Watch the introduction.** Click **Enter simulation**. Five short narrated chapters explain the location, climate, biodiversity, food web and relationships. Use the arrows to move between chapters, or **Skip intro**.
5. **Walk around the living world.** Click **Enter environment**. Drag to look around, scroll to zoom, **W A S D** to move. Every animal is part of the simulation: click one to follow it and see what it is doing, its energy and its species facts (**Narrate** reads them aloud). **Space** pauses, **1-4** change speed.
6. **Experiment in the Lab.** Click **Lab** (or press **L**). Change the temperature, water and food with the sliders, add predators, then press **Run** and watch the charts: populations, births and deaths, food and biodiversity. The **"what changed"** summary explains the result in plain words. Turn on **Compare** to run a second scenario side by side, and **Reset** to start again from day 0.
7. **Go somewhere else.** Click **Globe** to return to the Earth and pick another ecosystem.

Press **F1** (or the **?** button) at any time for the controls of the current screen, **Esc** to go back, **M** to mute, and the ⚙ button for volume settings. The full list is under [Controls](#controls).

---

## What it does

**Four ecosystems:** Amazon Rainforest, African Savannah (Serengeti), Arctic Tundra (Nunavut, Canada) and the Coral Reef (Great Barrier Reef). Each has its own species, climate, terrain, plants, lighting, particles, soundscape, music and narration.

| Screen | What you can do |
|---|---|
| **1 · Global exploration** | Rotate (with inertia) and zoom a 3D Earth rendered with a custom day/night GLSL shader (NASA imagery, city lights, ocean glints, atmosphere). Photo markers show where each ecosystem is; selecting one opens a panel with reference data, a model-computed *system state*, key species and a "did you know" fact. Save favourites. Switch between **Guided** (auto narration) and **Free** exploration. |
| **2 · Introduction** | A cinematic full-screen preview with five narrated chapters (Location, Climate, Biodiversity, Food web, Relationships) and an auto-generated food-web diagram. Pause, replay, previous/next and **Skip intro**. In Guided mode chapters advance with the narration. |
| **3 · 3D environment** | Walk, orbit and zoom around a procedurally generated world: terrain carved by rivers, waterholes or coastline; forests, acacias, grass, tundra shrubs or corals; rain, fireflies, dust, snow, bubbles, light shafts and caustics; real-time shadows. Every animal is driven by the simulation: it wanders, forages, grazes, flees, hunts, mates and dies. Click any animal to follow it and see its live state (behaviour, energy, age, generation, offspring, kills) plus species facts. Pause, change speed (1-8x), fast-forward 10 days, cinematic orbit. |
| **4 · Simulation Lab** | Change temperature, water and food availability, initial population and speed; introduce predators; toggle immigration; run, pause, advance 30 days, reset. Turn on **Compare** to run Scenario B from the same random seed with different conditions. Five live charts: populations, predator : prey ratio, births & deaths, food & producer health, Shannon biodiversity, plus a metrics table with population trends and a plain-language **"what changed in the last 10 days"** summary (who grew or declined, why animals died, how plant food moved) read straight from the model's records. Reset returns to day 0, the starting populations and normal conditions. Model output is clearly labelled and separated from published real-world figures. |

**Audio** has four independent layers: environmental soundscapes, music, narration and sound effects (buttons are silent; effects mark travelling between screens and choosing a place or animal). Each has its own volume and on/off switch (⚙ Settings). Every ecosystem has **its own original soundtrack and its own soundscape**, for example kalimba and hand drums with a distant lion on the savannah, or drones and glassy bells with wind and cracking sea ice in the Arctic. Changing place cross-fades both, and music and ambience *duck* while the narrator speaks. Details, sources and licences: [docs/AUDIO.md](AUDIO.md).

---

## Installation

Requires **Python 3.10 or newer** (developed on 3.13) and a GPU with OpenGL 2.1+ (any integrated GPU from the last decade is fine).

```bash
git clone <this repository>
cd earth-explore
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

**Optional:** the repository and the release zip already contain every generated asset. If any are missing (for example after a partial download), this restores the narration voice, photographs, 3D animals, soundtracks and environment pack generated with Higgsfield:

```bash
python tools/fetch_higgsfield_assets.py
```

(The 22 newer animal models, the soundtracks and the environment pack come as checksummed zip packs; the script downloads, verifies and unpacks them.)

Without this step the app is still complete: images fall back to previews rendered from its own 3D scenes, narration is skipped (chapters still advance on their own), every animal uses its procedural model and the worlds are dressed with the Blender-generated assets only. See [docs/ASSET_PIPELINE.md](ASSET_PIPELINE.md).

To build the release zip yourself: `python tools/make_release.py` (it refuses to package if anything is missing, and never includes the photoscans).

## Running it

```bash
python main.py                  # 1600x900 window
python main.py --fullscreen
python main.py --size 1280x720
python main.py --lite           # lower detail (no shadows/MSAA) for older laptops
python main.py --no-splash      # skip the opening "wear headphones" card (any key or click also skips it)
python main.py --classic-renderer   # the original flat-shaded look (for comparison)
python main.py --benchmark      # the 3D animal benchmark viewer (fox, deer, bear; M = animation, K = walk around)
python tools/check_renderer.py  # check the realistic renderer works on this GPU
```

## Controls

| Where | Input | Action |
|---|---|---|
| Everywhere | **F1** / ? button | help overlay |
| | **Esc** | back / close panel |
| | **N** | pause / resume narration |
| | **M** | mute / unmute |
| | ⚙ button | audio & narration settings |
| Globe | drag · scroll | rotate · zoom |
| | click marker, **1-4** | open an ecosystem; **Enter** to enter the simulation |
| Introduction | **→ / ←**, **Space** | next / previous chapter, play/pause narration |
| 3D environment | drag · scroll | orbit · zoom |
| | **W A S D** / arrows, **Q / E** | move, rotate |
| | click an animal | select and follow; click a species name in the population panel to cycle through its members |
| | **Space**, **1-4**, **C**, **V**, **L** | pause, speed, cinematic orbit, eye-level waterhole view (press again for the next one), open the Lab |
| Lab | **Space**, **R** | run/pause, reset |

---

## How it works

### Technology
* **Python 3** throughout; **Panda3D** for rendering, audio (OpenAL) and GUI; **NumPy** for geometry, terrain, particles and instancing; **Matplotlib** for analytics (rendered into a live GPU texture); **Pillow** for the procedurally drawn interface; **SciPy** for audio synthesis.
* Panda3D was used directly rather than through Ursina for custom GLSL shaders, multiple display regions, shadows, off-screen rendering (for automated tests and video capture) and fast NumPy-to-GPU buffer updates.

### Realistic rendering
The 3D ecosystems use a compact physically based shader of our own ([eco_explore/world/render_pipeline.py](../eco_explore/world/render_pipeline.py)): lighting is done in linear colour space and tone-mapped (Khronos PBR Neutral), the sun has soft "wrap" lighting for fur and filtered shadows, the sky gives hemisphere ambient light, glTF material maps (colour, normal, metallic-roughness) are supported, leaves can be cut-out cards lit on both sides, and fog is blended after tone mapping so the horizon always matches the sky. It is GLSL 1.20, so it runs on macOS's default OpenGL as well as Windows and Linux, and the app falls back to the classic look automatically if a GPU cannot compile it. Detailed GLB models switch between three levels of detail (60k → 20k → 5k triangles) with distance.

The **Amazon** is built in layers like a real rainforest: emergent giants and canopy trees with buttress roots and hanging lianas, a mid-layer of understory trees, palms and banana plants (all grown procedurally in [eco_explore/world/rainforest.py](../eco_explore/world/rainforest.py) with drawn leaf, frond and bark textures), and a floor of ferns, philodendrons, prayer plants, ground cover, dracaenas, fallen branches, stumps and surface roots over a generated leaf-litter ground with seedlings, herbs and ferns. Distance haze, dappled canopy shadows and a near-camera dissolve (so foliage never fills the screen when the camera passes through it) complete the look.

**Cinematic look (Amazon).** On top of that shader the Amazon uses the techniques that make Blender (Eevee) renders look finished: image-based environment light (sky, sunlit canopy and ground projected onto spherical harmonics, [eco_explore/world/envlight.py](../eco_explore/world/envlight.py)), Blender's AgX colour transform, height fog that glows towards the sun, and a post-processing stack ([eco_explore/world/post.py](../eco_explore/world/post.py)): ambient occlusion, bloom, sun shafts and a colour grade. Any effect the GPU cannot compile switches itself off.

**Tree-dwellers on real branches.** Howler monkeys live in the canopy, so they are drawn standing on the actual branches of the generated trees: every limb that is high, thick enough to hold a monkey and no steeper than 45 degrees becomes a perch (the top of its bark), a monkey walks along branches and leaps between crowns in a short arc, and its walk animation follows how it really moves.

**Monochrome, solid interface.** One design system for every screen ([eco_explore/ui/theme.py](../eco_explore/ui/theme.py)): near-black background, solid dark-grey surfaces, white text, hairline grey borders; primary buttons and selected states are solid white with black text (text and icons flip automatically on light fills). No glass, transparency or accent colours - colour appears only where it carries data (the species colours shared by the population list and the population chart) and in the 3D world. The UI audit checks every surface for opacity and colour on every screen.

**Loading an environment.** The 3D world is built in labelled steps (terrain, sky, water, each layer of scanned plants and rocks, trees, branches, atmosphere, animals), a few each frame, behind a loading screen with a progress bar - so the app never freezes, and the world fades in only once it is complete and its first frames have rendered.

**Sharpness on Retina Macs.** Panda3D 1.10 always renders at 1x on macOS and lets the system stretch the image on high-DPI screens. The 3D scene is therefore *supersampled*: it is rendered at 1.5x (Settings → 3D sharpness: Standard 1x / Sharp 1.5x / Ultra 2x) and filtered down, which removes jagged foliage edges and broken thin lines. If the frame rate stays under 38 FPS the app drops back to 1x by itself. Textures use 8x anisotropic filtering and text is mip-mapped.

**One look for everyone (licence-free assets).** The worlds were first dressed with Quixel photoscans, whose licence forbids sharing them. Every scan now has a generated stand-in (`free` in `assets/data/scan_dressing.json`, chosen in `scan_assets._resolve`): plants built from cards with Higgsfield-photographed leaves and grass, seamless soil and sand, icebergs, a reef bommie, coral colonies and a boat wreck made with Hunyuan3D, and branches, stumps, roots, reef rocks and sea stars sculpted in Blender. A copy without `assets/scans/` uses them automatically; `ECO_EXPLORE_FREE=1 python main.py` shows that look on a machine that has the scans. The stand-ins are also far lighter: the rainforest needs about 3 GB of memory instead of 5.6 GB.

**A world that continues past the map.** Around the playable terrain one continuous mesh carries the land on: it starts from the exact height of the terrain's border, settles into rolling plains (or stays under the sea where the border is shore), then rises into the distant ranges; under the reef the seabed rolls on and slopes away into the blue. Height fog is averaged along each line of sight, so plains and mountains fade together with distance.

**Wind and currents.** Grass, shrubs, palms and tree crowns lean and flutter in gusting wind, and kelp, sea fans and soft corals sway in the current ([eco_explore/world/wind.py](../eco_explore/world/wind.py)): each plant vertex carries a sway weight (more at the tips, none at the roots), and the vertex shader moves it, so shadows move too. Each world sets its own strength, speed, flutter and direction in `visual.wind`.

The **Arctic** is late-season tundra: patchy snow laid over a moss, lichen and gravel ground, granite tors with snow on every ledge, glacial boulders and scree, sea ice and a pressure ridge on the shore, cotton-grass in the damp hollows, crowberry, dwarf birch, bearberry and moss campion mats, and a hazy ring of snow mountains. All of it is generated by [tools/envgen](../tools/envgen) with Blender (`bpy`): rocks and ice are sculpted at high detail, then baked onto light game meshes (colour, normal and roughness maps). The audit, inventory and plan for every world are in [docs/ENVIRONMENT_ASSETS.md](ENVIRONMENT_ASSETS.md).

The **coral reef** grows in patches, as real reefs do: generated limestone bommies, brain corals with meandering valleys, massive *Porites* boulder corals and tabletop *Acropora* (from [tools/envgen](../tools/envgen)), leather corals and turtle-grass that sway in the current, reef mounds of rock, bommies and coral colonies, with procedural staghorn and finger corals, anemones and sea fans from [eco_explore/world/reef.py](../eco_explore/world/reef.py) clustered on them, and sea grass on the sand between. Seaweed and sea stars, a half-buried boat wreck, warm shallow-water light and a two-layer moving caustic net on sand and corals complete it. Press **V** for a diver's-eye view.

### The simulation (computational core)
An **individual-based model**. Every animal has energy, age and a position, and runs a priority state machine (flee → hunt → graze → forage → mate → wander). Plants are a grid of biomass with **logistic regrowth** scaled by temperature tolerance curves, water and food availability. Coral producers **bleach** above 29.5 °C. Predation uses speed ratios, prey defence and a **Type III functional response**; reproduction depends on energy, temperature comfort and crowding; locally extinct species can **recolonise** only if conditions allow. A **spatial hash** keeps neighbour queries near O(n). Full details, equations and simplifications: **[docs/SIMULATION.md](SIMULATION.md)**.

The concepts the project demonstrates include functions, conditionals, loops, lists, dictionaries, dataclasses, classes and inheritance (`Screen` subclasses), algorithms (spatial hashing, logistic growth, state machines, value-noise terrain, Shannon index), event handling (mouse, keyboard, GUI callbacks, narration events), file I/O (JSON data, settings) and data visualisation.

### Simulated vs. real
Everything in the population panel, lab charts and metrics is **model output** and is labelled as such. Published figures (temperature, rainfall, area, species counts, IUCN status) appear only in information panels and the lab's *Real-world reference* box, with sources in [docs/CREDITS.md](CREDITS.md).

### Assets
* **Higgsfield** generated the four cinematic photographs (GPT Image 2.6), 54 lines of documentary narration (Seed Audio 1.0, a calm male voice), the five soundtracks (ElevenLabs Music v2.5), the field-recording ambience layer (Mirelo) and the environment pack (leaf, grass, soil and sand photographs; icebergs, reef and wreck models with Hunyuan3D v3). [docs/ASSET_PIPELINE.md](ASSET_PIPELINE.md) documents the workflow, including the one manual download step and how to verify and install Higgsfield/GLB 3D models (`tools/inspect_glb.py`).
* **Realistic species models: all 24 animals.** Every species in the four ecosystems is a Higgsfield 3D model. Each starts as a clean reference photo (GPT Image 2.6), becomes a textured mesh with Hunyuan3D v3 image-to-3D, and gets two lower-detail versions for distance. The models replace the procedural versions when `assets/models/<id>.glb` exists; `assets/models/models.json` sets each one's facing, size, whether it stands, flies or swims, and its rig. **All are rigged and animated:**
  * `tools/rig_quadruped.py` gives the 14 four-legged animals a 27-bone skeleton with a walk, a trot and an idle. The howler has the primate profile, with a 7-bone prehensile tail.
  * `tools/rig_bird.py` gives the macaw, harpy eagle and snowy owl their flap and glide.
  * `tools/rig_fish.py` gives the fish and shark a six-bone spine that swims with a travelling wave, and the sea turtle four flippers with a wing-like stroke.
  * Texture seams are welded before skinning and the weights smoothed, so skin stretches over the joints instead of tearing.
  * Image-to-3D keeps the three-quarter angle of its reference photo, so `tools/optimise_glb.py --straighten` first turns each body onto its axis; otherwise four of the animals would have walked diagonally.
  * Animated models are drawn near the camera and the static low-detail model further away.
* **Procedural, original assets:** the 24 procedural animal models (the fallback when the Higgsfield models are not installed), trees, palms, corals, terrain, sky, particles, the synthesised soundscapes (`tools/compose_soundscapes.py`), the first four soundtracks (original compositions in `tools/compose_music.py`, performed with the CC BY 3.0 FluidR3_GM instrument samples; still used without the audio pack), the interface sounds, and all interface graphics.
* **Generated environment assets** (`assets/env/`): rocks, tors, ice, tundra plants, buttress trees, logs, branches, stumps, roots, reef rocks, corals and ground surfaces made from code by `tools/envgen` (Blender + numpy), plus the Higgsfield environment pack (`assets/env/free_*`). Original and free to redistribute, unlike the photoscans in `assets/scans/` (used on the development machine only, never shared).

More: [docs/ARCHITECTURE.md](ARCHITECTURE.md).

---

## Project structure

```
main.py                 entry point
eco_explore/            application package
  app.py                window, services, HUD, screen manager
  simulation/           ecosystem model (pure Python, no 3D dependency)
  world/                globe, terrain, vegetation, creatures, particles, camera
  screens/              globe, intro, environment, lab
  ui/ audio/ analytics/ data/
assets/                 ecosystem JSON, audio, images, textures, fonts, models
tools/                  asset generation, previews, automated tour, demo recorder, asset fetch/inspect
tests/                  pytest suite
docs/                   architecture, simulation model, asset pipeline, credits, screenshots, demo
```

## Testing

```bash
pytest                      # 170 tests, including the GUI journey, loading transitions and real audio (~10 minutes)
pytest -m "not slow"        # model, data and chart tests only (~10 s)
python tools/ui_audit.py layout 1470x956     # layout + click-reachability audit of every screen
python tools/ui_audit.py clicks 1470x956     # real mouse clicks on every button (Linux/X11, python-xlib)
python tools/audio_check.py                  # narration, music, ambience, controls and all four ecosystems' real tracks
python tools/analyse_audio.py                # loudness, loop seams, clicks and spikes of every music/ambient loop
python tools/transition_check.py amazon coral_reef savannah arctic   # loading screen + fade, frame by frame
python tools/check_renderer.py               # realistic renderer + cinematic effects on this GPU
```

* **UI audit:** for every screen and overlay, at several window sizes, checks text over buttons, overlapping buttons, text over text, anything off-screen, button labels spilling out, text below 11 px, and whether a click at the centre of each button actually reaches it. The click mode moves the real mouse and records whether each button's action ran.
* **Audio check:** plays generated clips through OpenAL, including a streamed 44.1 kHz stereo line like the real voice files: lines play to the end (also across a 2-second freeze), pause/resume continues where it stopped, interruptions never overlap two voices, queued lines play in order, mute is temporary, ambient loops cross-fade and stop when leaving. It also checks:
  * that cross-fades really overlap at constant loudness
  * that quick switching never loads a track twice
  * that a frozen frame cannot cause a volume jump
  * that every slider and switch works, including the sound-effects layer
  * that settings survive a restart
  * that all four ecosystems play their own real soundtrack and soundscape, including quick back-and-forth trips

* **Simulation (28 tests):** determinism, reset, step-size independence, spatial hash vs brute force, land/water movement constraints, births/deaths/predation, *food availability lowers herbivore numbers*, *heat harms Arctic species*, *drought causes dehydration deaths*, *coral bleaching above threshold*, *added predators increase predation*, population caps, immigration toggle, A/B scenario equality and divergence, time-budgeted advancing, and edge cases (clamped inputs, zero/negative steps, total collapse with no food or water, unknown species, a 200-day persistence guard for every ecosystem).
* **Data & assets (8 tests):** broken ecosystem files are skipped, **a new ecosystem needs no code**, all audio/textures/previews/portraits exist, Higgsfield manifest matches narration ids, charts render real data in the right colours.
* **End-to-end GUI (1 test):** `tools/capture.py tour` opens a real window (under `xvfb-run` on headless Linux) and walks the whole journey with assertions: globe → select → favourites → intro (narration starts, chapter navigation, pause/resume) → 3D environment (one 3D view per living organism, pause, speed, +10 days, select an animal, resize the window) → Lab (compare creates Scenario B, sliders change the right scenario, predators added, advance, reset to day 0) → back to 3D → globe → settings → help. Screenshots of every step go to `docs/screenshots/`.

**Performance (measured):** the per-frame Python work in the 3D environments (simulation step, syncing ~70 animated animals, particles, HUD) takes **1-3 ms** (median 1.1-1.8 ms, p95 under 3 ms), well inside a 60 FPS budget of 16.7 ms, so the frame rate is bound by the GPU. The development machine had **no GPU** (2-core VM, Mesa software rendering with shadows and 4x MSAA at 1600x900) and still ran the 3D environments at 6-10 FPS and the globe at 17 FPS; frame rates on hardware GPUs were not measured during development. Use `--lite` on older laptops. The lab caps its per-frame simulation work (30 ms) and reports when it is running at the computer's maximum speed.

---

## Use of AI (details)

* **Generated media.** Images, 3D models, voice, music and field recordings were generated with Higgsfield (models listed under [Assets](#assets) and in [docs/CREDITS.md](docs/CREDITS.md)). Every generated file was checked in the app itself: models were straightened, decimated, rigged and photographed through the game camera (`tools/species_shots.py`, `tools/env_shots.py`), audio was looped and loudness-matched by measurement (`tools/analyse_audio.py`).
* **AI coding assistant.** Claude (Anthropic) was used as a pair programmer for parts of the code, tools, tests and documentation. Design decisions, testing on real hardware and review of the results were done by the author; all code is covered by the [test suite](#testing).
* **Earth textures:** NASA Blue Marble and Earth at Night (public domain).

## Credits
See [docs/CREDITS.md](CREDITS.md) for assets and licences, and **[docs/BIBLIOGRAPHY.md](BIBLIOGRAPHY.md)** for the MLA-format Works Cited behind every climate and animal fact in the app. NASA imagery (public domain), Inter typeface (OFL), Higgsfield-generated photographs and narration; everything else is original to this project.
