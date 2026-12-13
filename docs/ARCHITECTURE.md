# Architecture

```
main.py                         entry point: command-line options, Panda3D configuration
eco_explore/
├── app.py                      EcoExploreApp: window, services, HUD, screen manager, transitions
├── config.py                   paths, settings load/save
├── data/registry.py            loads ecosystem JSON -> Ecosystem objects (validation, error tolerance)
├── simulation/                 pure Python - no 3D dependency, fully unit-tested
│   ├── species.py              Species parameters (from JSON)
│   ├── environment.py          Conditions, ProducerProfile, World (logistic resource grid, bleaching)
│   ├── layout.py               water layouts shared by the simulation and the terrain builder
│   ├── spatial.py              SpatialHash for neighbour queries
│   ├── organism.py             Organism + behaviour state machine
│   ├── engine.py               Simulation: stepping, predation, reproduction, immigration, events
│   ├── stats.py                StatsRecorder, Shannon index, evenness
│   └── scenario.py             ScenarioLab: A/B controlled experiments, time-budgeted advancing
├── world/                      3D content (Panda3D)
│   ├── geometry.py             MeshBuilder + NumPy fast mesh path
│   ├── globe.py                Earth sphere, GLSL day/night shader, orbit ring, anchors
│   ├── terrain.py              fractal heightfield, water carving, vertex colouring
│   ├── vegetation.py           procedural plants/corals/rocks + NumPy instancing
│   ├── biome.py                assembles sky, light, shadows, fog, water, plants, particles, light shafts
│   ├── particles.py            rain, snow, fireflies, dust, bubbles, plankton
│   ├── creatures.py            procedural animated animals (+ GLB override)
│   └── camera.py               smooth orbit / follow / cinematic camera
├── screens/
│   ├── base.py                 Screen lifecycle + per-screen event listeners
│   ├── globe_screen.py         Screen 1 - global exploration
│   ├── intro_screen.py         Screen 2 - narrated introduction
│   ├── environment_screen.py   Screen 3 - immersive 3D environment
│   └── lab_screen.py           Screen 4 - simulation laboratory
├── ui/                         theme.py (tokens), textures.py (Pillow-drawn glass, icons, pins), widgets.py
├── audio/                      audio_manager.py (3 layers, crossfade, ducking), narrator.py (voice lines, queue, timing)
└── analytics/charts.py         matplotlib charts rendered into a live texture
assets/
├── data/ecosystems/*.json      one file per ecosystem: facts, visuals, audio, narration, species parameters
├── audio/ ambient/ music/ sfx/ narration/
├── images/ previews/ species/ higgsfield/
├── textures/ fonts/ models/
└── higgsfield_manifest.json
tools/                          generate_audio, render_previews, capture (automated tour), record_demo,
                                fetch_higgsfield_assets, inspect_glb
tests/                          simulation, data/assets/charts, end-to-end GUI journey
```

## Data flow

```mermaid
flowchart LR
    JSON[ecosystem JSON] --> REG[registry]
    REG --> GLOBE[Globe screen]
    REG --> INTRO[Intro screen]
    REG --> SIM[Simulation]
    REG --> BIOME[Biome builder]
    SIM -->|organisms each frame| VIEWS[CreatureViews]
    BIOME --> VIEWS
    SIM --> HUD[live population HUD]
    SIM -->|scenario A| LAB[ScenarioLab]
    LAB -->|scenario B, same seed| SIMB[Simulation B]
    LAB --> CHARTS[matplotlib -> texture]
    NARR[Narrator] -->|chapter events| INTRO[intro screen]
    NARR -->|duck| AUDIO[ambient + music]
```

## Key design decisions

* **Panda3D directly (not Ursina).** Ursina is a wrapper over Panda3D; using
  the engine directly gives control over custom GLSL (globe), display regions
  (backdrop layer), shadows, off-screen rendering for automated tests, and
  GeomVertexData updates from NumPy (particles, instanced plants).
* **Simulation separated from rendering.** The 3D screen only *reads* the
  simulation each frame (creating a view for each newborn, removing views of
  the dead). The same `Simulation` object is scenario A in the lab, so
  experiments run in the lab are visible when you return to the 3D world.
* **Data-driven ecosystems.** Everything specific to an ecosystem lives in its
  JSON file; adding a fifth ecosystem needs no code (proven by
  `test_new_ecosystem_needs_no_code`).
* **Procedural everything, with overrides.** Procedural models, textures,
  audio and UI graphics guarantee the app is complete and licence-clean; GLB
  models, Higgsfield photos and narration files replace them when present.
* **Graceful degradation.** Broken ecosystem files are skipped with a message;
  missing images fall back to rendered previews; missing narration runs on
  reading-pace timers; if the high-quality 3D build fails it retries in low quality;
  if a screen fails to open the app returns to the globe; exceptions inside a
  frame are logged and the update loop resumes.
