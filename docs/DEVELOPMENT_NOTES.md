# Development notes

Technical problems met while building Earth Explore and how each was solved, plus ideas for future work. The author's own reflections (Lessons learned, Opportunities, Wins) are in the [README](../README.md#lessons-learned).

## Technical milestones
* A complete four-screen experience: globe, narrated introduction, living 3D world, laboratory. Every visible control has a real function, verified with real mouse clicks by the UI audit.
* A genuine agent-based model whose dynamics (predator-prey cycles, lemming booms, bleaching collapse, drought die-offs) **emerge** rather than being scripted, tuned to stay dynamic and persistent across random seeds.
* Controlled A/B experiments from the same random seed, with the live 3D world as Scenario A.
* Four visually distinct biomes and 24 animated species built entirely in code, plus a custom GLSL globe.
* Five soundtracks, a field-recording layer and four synthesised soundscapes, with a mixer that has equal-power cross-fades, ducking and loudness normalisation; a narrator verified for every one of the 24 animals.
* A downloadable copy that looks like the demo: every licence-restricted photoscan has a generated stand-in, packaged with one command (`tools/make_release.py`).
* Data-driven architecture: a new ecosystem is a JSON file, proven by a test.
* A validated colour-blind-safe chart palette; one axis per chart; model output always labelled.

## Technical lessons
* **Ecology is hard to stabilise.** The first model went extinct in 100 days. Each fix taught a real ecological idea: feeding hysteresis (animals never stored enough energy to breed), density-dependent breeding (prey booms), pursuit steering and patrol behaviour (predators starved beside their prey), partner search for sparse species, a Type III functional response (predators wiped out prey), and finally a recolonisation *rescue effect*. Testing across many seeds mattered more than any single run.
* **Profile before optimising.** One property recomputed millions of times made up 65% of runtime; caching it and keeping population counters gave a 3x speed-up with identical results (determinism made that easy to prove).
* **Look at the output.** A reversed triangle winding made every model render inside-out (lit from behind). The code ran fine; only screenshots revealed it, which is why the test tour saves screenshots.
* **GUI toolkits have asynchronous corners.** DirectGUI sliders report changes a frame later, which the journey test caught as a real bug.
* **Tests must never share state with users.** A tool run saved settings that silently changed later runs; tools and tests now use isolated settings.
* **External services fail in unexpected ways.** The asset CDN was unreachable from the build environment, so the app was designed to degrade gracefully and the download became one documented command.

* **Calling a function is not clicking a button.** The journey test called every screen's methods and passed, yet every icon-only button (close, settings, help, pause...) had no clickable area: a DirectGUI subclass must call `initialiseoptions` for its own class. Only an audit that asks "would a click here reach this button?" found it, together with the narration captions and decorative images that silently swallowed clicks.
* **A window the OS resizes must rescale the 2D layer.** The app listened for window changes itself, which silently replaced Panda3D's own handler, so when macOS shrank or reshaped the window the interface kept the old proportions: the dark shading stopped short of the window edges and the 3D view was stretched. The handler now calls Panda3D's first.
* **MP3 is not a safe voice format on every Mac.** Panda3D decodes MP3 through an FFmpeg plugin, OGG Vorbis by itself (the music always played; the narrator did not). Voice lines are now OGG, fully decoded into memory, and the narrator checks that each line is really playing, falls back to the other format if not, and logs every step to `logs/eco_explore.log`.
* **Audio streams need servicing.** Every narration line (44.1 kHz stereo, 7-19 s) is large enough that Panda3D *streams* it, and a stream only advances when its audio manager is updated each frame. ShowBase updates its own managers but not extra ones, so the narrator stopped mid-sentence and then stayed silent. A test that plays a real streamed clip reproduces it in seconds.
* **Measure, don't guess.** Loudness measurement showed the Amazon ambience 8.6 dB louder than the Arctic's; playback gains now even them out. Counting registered widgets showed every closed panel leaking its widgets.

* **A default can hide a bug for months.** Panda3D lets its music manager play only one sound, so every music "cross-fade" had always been a hard cut: the new track evicted the old one at full volume. Tests passed because the check was "never two tracks at once". The new check measures the fade itself: both tracks overlap and the combined loudness stays constant.
* **When you can't listen, measure.** The soundtracks were balanced by measured loudness per instrument group, not by ear. The first mix had the savannah's kalimba 12 dB under its strings. Spectrograms then showed the rainforest insects were inaudible and the lion was too far away to hear.
* **A frozen frame is not a loading screen.** Building a world in one call froze the app for 10+ seconds, and the first frame afterwards was so long that the fade-out was skipped entirely. Worse, the fade cover had no alpha blending, so every "fade" in the app had always been a hard cut. Recording the transition frame by frame showed both at once.

* **A function that returns True runs forever.** The narrator was silent on the Mac because delayed lines were scheduled with a lambda that returned the result of `say()`; Panda3D's task manager treats a true return value as "run again", so each line restarted every frame (the log showed 1,445 restarts). Delays now go through a run-once helper, and a test counts how often each line starts.
* **A missing surface can look like fog.** Beyond the map the worlds showed a pale band under the mountains, which looked like haze over a floating plateau. Turning the fog off, darkening the colours and making the surface matte changed nothing - because the ground was not there at all: the distant-land mesh was wound clockwise, back-face culling removed every gentle slope, and the sky's pale lower half showed through. Fixing one index order (and continuing the land from the terrain's own border) joined the plains to the ranges.
* **Licences shape architecture.** Photoscans made the first worlds look real, but could not be shared, so the version a grader downloads would have been bare. Giving every scan a generated stand-in, chosen at load time, solved it and cut the rainforest's memory use almost in half - plants built from a few textured cards cost far less than scanned geometry.
* **Network limits are a design input.** The generation service's file host was unreachable from the build environment, so generated files were processed and packed on the service's own machine and installed with one checksummed download.

## Technical ideas for future work
* Seasons and a day/night cycle (wet/dry season migration on the savannah, polar night in the Arctic).
* Separate canopy and ground food resources; individual trees that can be eaten and regrow.
* Genetics: heritable traits (speed, heat tolerance) so populations can adapt to the conditions set in the lab.
* Save, load and export experiments (CSV) and a guided "challenge" mode (e.g. *keep the reef alive at +2 °C*).
* More ecosystems (temperate forest, mangroves, deep sea): just new JSON files and plant builders.
