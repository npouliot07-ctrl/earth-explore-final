# Audio: soundtracks, soundscapes and the mixer

Each ecosystem has two independent background layers: a **soundtrack** (music) and a **soundscape**
(natural environmental sound). Narration and interface sounds sit on top. Each of the four layers has
its own volume slider and on/off switch in ⚙ Settings, and **M** mutes everything.

## Sound-design pass (December 2026)

**Principle: silence is better than unnecessary sound.** The hierarchy is narration > soundscape >
soundtrack > interface, and each layer ducks or stays out of the way of the one above.

| Area | Before | Now |
|---|---|---|
| Buttons | Every button played a hover sound and a click sound | Silent. `click.ogg` and `hover.ogg` are deleted and no widget requests them (`tests/test_transitions.py::test_buttons_are_silent`) |
| Remaining interface sounds | `select` at 50%, `whoosh` at 60% | Two soft sounds only: a short low tone when a place or an animal is chosen (40%) and a quiet breath of air between screens (35%) |
| Animal narration button | Started the line; no sign that it was playing; a second press restarted it | A play / stop control: reads **Stop** in the world's accent colour while that animal's line plays, a second press stops it, choosing another animal or closing the card stops it, and leaving the world silences the narrator. Never two voices |
| Narrator start-up | Welcome and world lines restarted every frame on a real machine (silent) | Fixed (`app.later`), with a regression test |
| Soundscapes | One synthesised bed per world | The bed plus an optional **field-recording layer** (`assets/audio/ambient/<world>_field.ogg`) at 80% of the bed, sharing its fades, ducking, volume slider and on/off switch |
| Soundtracks | Composed from General-MIDI samples | Optional replacement: one sparse documentary underscore per world |

**Generated with Higgsfield** (downloaded by `python tools/fetch_higgsfield_assets.py`, pack `eco_audio_v3`, 15 MB):

* Soundtracks - ElevenLabs Music v2.5, instrumental, 150 s each: `plains` (felt piano, kalimba, low
  strings), `forest` (marimba, low flute, pads), `ice` (glassy strings, bowed vibraphone, drone),
  `deep` (harp, celesta, slow pads). Trimmed, cross-faded into 134 s seamless loops, set to -16 LUFS.
* Field recordings - Mirelo text-to-audio, two 30 s takes per world. Each take is level-evened with a
  slow automatic gain (so a short loop has no single loud moment that gives the repeat away), the two
  takes are cross-faded in opposite order on the left and right channels (53 s, genuinely stereo), and
  the loop is set to -26 LUFS.

The fetch script keeps the file it replaces in `_previous/` beside it. To go back to the earlier
soundtracks: `cp assets/audio/music/_previous/*.ogg assets/audio/music/`; to drop the field layer,
remove the four `*_field.ogg` files.

**Narration test for every animal:** `python tools/species_narration_check.py` (also run by pytest)
selects one individual of each of the 24 species in its own world with guided mode off, presses
Narrate, and checks that exactly that species' line starts from a real voice file and is playing, that
the button shows it, that the previous animal's line stops, and that nothing is left playing afterwards.

## Refinements (December 2026, second pass)

* **No subtitles.** Narration is audio only; the caption box, its layout code and its setting are gone.
  Without the voice files a line runs silently on a reading-pace timer, so chapters still advance.
* **Coral reef: the static is gone.** The reef bed had a dense snapping-shrimp crackle (120 snaps a
  second in each channel, each channel separate, 2-9 kHz, up to 16 kHz in the mix) that played back as
  radio static, and the generated reef field recording was a broadband hiss spliced from takes (abrupt
  changes at 8.7 s and 16 s). Now:
  * `tools/compose_soundscapes.py reef` makes the bed again: slow surge and rumble, softly moving
    water, distant and sparse shrimp ticks (35 a second across the stereo field, 4.5 ms, 0.8-2.5 kHz),
    fish grunts, parrotfish, bubbles and a far whale, the whole mix muffled above 4 kHz as under water,
    and a smooth peak limiter so a rare loud event does not push the whole loop down.
  * The reef plays no field layer (`audio_manager.NO_FIELD_LAYER`).
  * Measured: the 4-16 kHz band went from about 30 dB to over 35 dB below the body of the sound
    (`tests/test_soundtracks.py::test_reef_ambience_has_no_static`), -20 LUFS like the other worlds,
    no clipping, loop seam continuous; playback gain re-measured (`tools/measure_loudness.py`).
* **Globe soundtrack** (`music/orbit.ogg`): ElevenLabs Music v2.5, -17 LUFS.
* **Seamless soundtracks.** Checking the downloaded copy showed the generated soundtracks had loudness
  steps at their loop points (up to 4.6 dB) and the globe theme faded to silence and back every 150 s.
  `tools/process_music.py` now levels each track gently (quiet stretches lifted up to +9 dB), cross-fades
  6 s of its end into its start, rotates the loop to begin at its steadiest moment and sets the level.
  Seams are now 0.1-2 dB. The music test judges spikes (a moment more than 4 dB above the track's 95th
  percentile) instead of every note attack, which sparse plucked music has by nature. Audio pack
  `eco_audio_v3`.

## References

The project brief gave one YouTube video per ecosystem as the creative reference. The references
could **not be listened to** while this was built: only each video's title and description could be
read. Nothing below claims to match a reference by ear. What the descriptions say:

| Ecosystem | Reference (title, channel) | What it is, from its description | How that shaped the audio |
|---|---|---|---|
| Savannah | *Africa Savanna Sounds with Lions and Elephants in the Background*, Ambience for Life | 8-hour nature recording: lions, elephants, crickets, birds. **No music.** | The soundscape carries it: crickets, birds, a distant lion roaring bout and an elephant. The soundtrack stays light. |
| Rainforest | *Incredible Jungle Sounds 8K - Exotic Birds Singing in Tropical Rainforest*, Nature Soundscapes | 8-hour tropical birdsong recording. **No music.** | Birdsong-led soundscape over an insect chorus; the soundtrack stays light. |
| Arctic | *The Arctic, 1854*, Universal Ambients | The creator's own slow ambient music. | Slow, pulse-free ambient piece: drones, choir, sparse bells. |
| Coral reef | *Coral Reef: 4K Ultra HD, 3 Hours of Relaxing Underwater Oceanscapes*, Brock Leonard | Relaxing music with ocean sounds added. No tracklist, so what plays at 35:04 is unknown. | Slow, floating "relaxing" piece; an underwater soundscape. |

No audio was taken from these videos.

## Soundtracks (`assets/audio/music/`)

All four are **original compositions written for this project** as code in `tools/compose_music.py`
(chords, patterns and melodies). They are played on recorded instrument samples and mixed as seamless
loops (anything that rings past the loop end is folded back into its start).

| Ecosystem | File | Length | Character |
|---|---|---|---|
| Savannah | `plains.ogg` | 120 s | D major pentatonic in a 12/8 lilt: interlocking kalimba, marimba bass, hand drums and shaker, a wooden flute call-and-answer over warm strings and choir |
| Rainforest | `forest.ogg` | 120 s | E minor / dorian: a woody 16th-note marimba ostinato, log drums, rain-stick, fretless bass and a breathy pan flute over a humid pad |
| Arctic | `ice.ogg` | 128 s | D minor, no pulse: an endless low open-fifth drone (cello, double bass), slow string and choir chords, bowed-glass pad, sparse celesta/glockenspiel/music-box "ice" notes, distant low piano; very long reverb |
| Coral reef | `deep.ogg` | 120 s | F lydian, slow: electric-piano chords, rising harp arpeggios, a vibraphone melody, halo pad and voices, all softly filtered as if heard underwater |
| Globe | `orbit.ogg` | 62 s | unchanged (synthesised pad, `tools/generate_audio.py`) |

**Instrument samples:** FluidR3_GM by Frank Wen, as per-note recordings published by the
[midi-js-soundfonts](https://github.com/gleitz/midi-js-soundfonts) project, licensed
[Creative Commons Attribution 3.0](https://creativecommons.org/licenses/by/3.0/us/). That licence
permits any use, including commercial use and redistribution of works made with the samples, as long as
the source is credited (done here and in `docs/CREDITS.md`). The samples themselves are **not** in the
repository; `compose_music.py` downloads only the notes it needs into a local cache.

## Soundscapes (`assets/audio/ambient/`)

Fully synthesised (no recordings) by `tools/compose_soundscapes.py`, 90 s loops. Continuous beds are
generated *circularly* (so they have no seam at all). Animal calls are placed at a stereo position and a
distance: further away is quieter, duller and more reverberant. Each kind of sound is mixed to a
measured level relative to the others.

| Ecosystem | Contents |
|---|---|
| Rainforest | dense birdsong (a ringing piha-like whistle, tinamou tremolo, wren trills, an accelerating antbird, distant parrot pairs flying over), cicada choruses that swell and fade in waves, a steady insect hum, crickets, tree frogs, canopy drips, humid air |
| Savannah | gusting wind through grass, low rumble, crickets, a distant cicada, doves cooing, a hornbill, a lark, **one distant lion roaring bout** (two roars then a run of fading grunts), **one distant elephant trumpet** |
| Arctic | three layers of gusting wind, wind whistling over ridges, blowing snow, two distant sea-ice booms, ice creaks, one far-off wolf howl, a raven |
| Coral reef | underwater rumble with a slow surface surge, water body, the constant crackle of snapping shrimp, parrotfish crunching coral, fish grunts, damselfish pops, occasional bubble streams, distant humpback whale song |

The soundscapes are original and licence-free.

## Mixer (`eco_explore/audio/audio_manager.py`)

* **One track per layer is "wanted".** Changing ecosystem cross-fades music (3 s) and ambience (2.5 s)
  with an **equal-power** curve, so loudness stays constant through the fade. This happens behind the
  loading screen, so the old place fades out while the new one fades in.
* **No duplicates, no restarts.** Asking for the track already playing does nothing (intro → 3D world →
  lab keep the same soundtrack running). A track still fading out that is asked for again fades back in
  from where it is; it is never loaded twice. At most one old track is fading at a time.
* **No jumps.** Fades and ducking advance every frame with a capped step, so a slow frame (a world being
  built) can never make a layer jump in volume.
* Panda3D's music manager allows only one sound by default, which had silently turned every music
  cross-fade into a hard cut; it now allows the outgoing track to finish its fade.
* **Loudness:** files are mastered to -16 LUFS (music) / -20 LUFS (ambience), and
  `tools/measure_loudness.py` writes per-file gains so every soundtrack plays at -18 LUFS and every
  soundscape at -22 LUFS. With default volumes the narrator (about -16 LUFS) is roughly 11 dB above
  music and 9 dB above the ambience. **While the narrator speaks** the ambience ducks to 45% and music to
  30%: the ambience is then about 16 dB and the music about 21 dB below the voice.
* Settings are saved when the Settings panel closes and when the app quits.
* Desktop app: there is no browser autoplay restriction to work around.

## Replacing a soundtrack with an AI-generated or licensed track

```bash
python tools/install_track.py ~/Downloads/new-rainforest.mp3 --eco amazon            # soundtrack
python tools/install_track.py ~/Downloads/reef-water.wav --eco coral_reef --layer ambient
```

The tool skips the track's fade-in and fade-out, finds the point near the end that sounds most like
the start, cross-fades there so the loop is seamless, matches the loudness, encodes, updates the gains
and prints the loop checks. The old file is kept in `assets/audio/<layer>/_previous/`.

Prompts prepared for ElevenLabs Music (instrumental, 120 s) if credits are added:

* **Savannah:** "Warm, spacious African-inspired instrumental for a wildlife documentary about the
  savannah at golden hour. Kalimba and marimba interlocking patterns in 12/8, soft hand drums and
  shaker, a wooden flute melody, warm low strings. Gentle, hopeful, unhurried, 80 bpm, no vocals,
  leaves room for nature sounds."
* **Rainforest:** "Lush, humid rainforest instrumental: woody marimba ostinato, log drums, rain-stick,
  breathy pan flute and soft warm pads, E minor, 64 bpm, organic and mysterious but alive, no vocals,
  sparse enough to sit under birdsong."
* **Arctic:** "Slow, cold, vast dark-ambient piece for the Arctic tundra: sustained bowed strings and a
  low drone, distant choir, sparse glassy bells, very long reverb, no beat, no vocals, D minor."
* **Coral reef:** "Calm, floating underwater ambient instrumental: soft electric piano chords, harp
  arpeggios, gentle vibraphone melody, airy pads, slow 64 bpm, relaxing and dreamy, muffled as if heard
  underwater, no vocals."

Higgsfield's terms of use (section 4.4) say Higgsfield claims no ownership of generated outputs and
does not restrict their commercial use.

## Checking the audio

* `python tools/audio_check.py` plays everything through OpenAL:
  * narration
  * every volume slider and on/off switch
  * mute
  * cross-fades, including equal power
  * rapid switching
  * a frozen frame mid-fade
  * settings surviving a restart
  * the real soundtrack and soundscape of all four ecosystems, including quick back-and-forth trips
* `python tools/transition_check.py amazon arctic savannah coral_reef` also checks, frame by frame
  during real transitions:
  * that the right sounds play
  * that nothing restarts
  * that no layer's volume jumps
* `python tools/analyse_audio.py --png sheet.png` measures what can be measured without ears:
  * loudness and loudness range
  * the largest moment-to-moment jump
  * the loop seam
  * isolated clicks
  * brightness, bass share and pulse
  * a spectrogram sheet
