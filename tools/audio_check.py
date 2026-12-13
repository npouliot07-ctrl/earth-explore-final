"""End-to-end audio check with real playback (OpenAL; a silent output device is fine).

    python tools/audio_check.py           (needs ffmpeg to make the test clips)

Generates short MP3/OGG test clips, then drives the real Narrator and AudioSystem through the
situations that used to go wrong. Prints one line per check and "AUDIO OK" / "AUDIO PROBLEMS".
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")

from panda3d.core import AudioSound, loadPrcFileData  # noqa: E402

loadPrcFileData("audio-check", "window-type none\naudio-library-name p3openal_audio\n")

from direct.showbase.ShowBase import ShowBase  # noqa: E402

from eco_explore import config  # noqa: E402
from eco_explore.audio import audio_manager as am  # noqa: E402
from eco_explore.audio import narrator as nm  # noqa: E402

PROBLEMS: list[str] = []


def check(cond: bool, what: str) -> None:
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        PROBLEMS.append(what)


def make_clips(tmp: Path) -> None:
    def tone(path: Path, seconds: float, freq: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"sine=frequency={freq}:duration={seconds}", "-ac", "1", str(path)], check=True)
    tone(tmp / "narration" / "line_a.mp3", 3.0, 440)
    tone(tmp / "narration" / "line_b.mp3", 2.0, 550)
    tone(tmp / "narration" / "line_c.mp3", 1.5, 660)
    # Like the real voice files: 44.1 kHz stereo and long enough that Panda3D *streams* it.
    path = tmp / "narration" / "line_long.mp3"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=8",
                    "-ac", "2", "-ar", "44100", str(path)], check=True)
    for key in ("amazon", "savannah", "arctic", "reef"):
        tone(tmp / "ambient" / f"{key}.ogg", 4.0, 220)
    for key, f in (("orbit", 262), ("forest", 294), ("plains", 330), ("ice", 349), ("deep", 392)):
        tone(tmp / "music" / f"{key}.ogg", 3.0, f)


def run(base, seconds: float, hitch: float = 0.0) -> None:
    """Advance the app in real time; optionally freeze once (a heavy frame) for ``hitch`` seconds."""
    end = time.time() + seconds
    did_hitch = False
    while time.time() < end:
        if hitch and not did_hitch and time.time() > end - seconds + 0.5:
            time.sleep(hitch)
            did_hitch = True
        base.taskMgr.step()
        time.sleep(0.01)


def main() -> int:
    if not shutil.which("ffmpeg"):
        print("ffmpeg not found - cannot make test clips")
        return 2
    tmp = Path(tempfile.mkdtemp())
    make_clips(tmp)
    nm.AUDIO = tmp
    am.AUDIO = tmp
    base = ShowBase()
    settings = dict(config.DEFAULT_SETTINGS)
    audio = am.AudioSystem(base, settings)
    if not audio.available:
        print("no audio device - skipped")
        return 0
    n = nm.Narrator(base, audio, settings)
    for k in ("line_a", "line_b", "line_c", "line_long"):
        n.register(k, f"Test sentence {k} with a few words in it.")
    events: list[tuple[str, str]] = []
    n.listeners.append(lambda e, line: events.append((e, line.id if line else None)))

    print("narration")
    n.say("line_a")
    run(base, 0.6)
    check(n.sound is not None and n.sound.status() == AudioSound.PLAYING, "voice clip plays")
    run(base, 1.6)
    check(n.current is not None and n.current.id == "line_a", "line still running at 2.2 s of a 3 s clip")
    run(base, 1.5)
    check(n.current is None and ("end", "line_a") in events, "line ends after the clip finishes")

    events.clear()
    n.say("line_long")                         # streamed clip: needs the manager serviced every frame
    run(base, 7.0)
    check(n.current is not None and n.sound.status() == AudioSound.PLAYING and n.sound.getTime() > 6.0,
          "streamed 8 s line is still playing (and advancing) at 7 s")
    run(base, 2.0)
    check(n.current is None and ("end", "line_long") in events, "streamed line ends when the clip ends")

    events.clear()
    n.say("line_a")
    run(base, 1.0)
    n.pause()
    t_paused = getattr(n, "_paused_at", 0.0)
    run(base, 1.5)
    check(n.current is not None and n.sound.status() != AudioSound.PLAYING, "pause silences the voice and keeps the line")
    n.resume()
    run(base, 0.3)
    check(n.sound.status() == AudioSound.PLAYING and n.sound.getTime() >= t_paused, "resume continues where it stopped")
    run(base, 2.6)
    check(n.current is None, "paused line finishes after resuming")

    events.clear()
    n.say("line_a")
    run(base, 2.0, hitch=2.0)                 # a 2-second freeze (scene build) in the middle
    check(n.current is not None, "a 2 s freeze does not cut the sentence")
    run(base, 2.5)

    n.say("line_a")
    run(base, 0.5)
    first = n.sound
    n.say("line_b")
    run(base, 0.3)
    check(first.status() != AudioSound.PLAYING and n.sound.status() == AudioSound.PLAYING,
          "interrupting stops the old voice: never two at once")
    n.say("line_c", interrupt=False)
    check(n.current.id == "line_b" and [q.id for q in n.queue] == ["line_c"], "queued line waits its turn")
    run(base, 2.6)
    check(n.current is not None and n.current.id == "line_c", "queued line plays after the current one")
    run(base, 2.0)

    n.say("line_a")
    run(base, 0.3)
    n.stop()
    run(base, 0.2)
    check(n.current is None and (n.sound is None), "stop (leaving a screen) silences narration")

    print("volume")
    audio.set_muted(True)
    check(audio.narration_mgr.getVolume() == 0.0, "mute silences narration")
    check(settings["master_volume"] > 0, "mute does not overwrite the saved volume")
    audio.set_muted(False)
    exp = settings["master_volume"] * settings["narration_volume"]
    check(abs(audio.narration_mgr.getVolume() - exp) < 1e-3, "unmute restores the user's volume")
    settings["narration_enabled"] = False
    audio.apply_settings()
    check(not n.say("line_a"), "narration switched off: lines are not started")
    settings["narration_enabled"] = True
    audio.apply_settings()

    print("ambient")
    audio.play_ambient("amazon", fade=0.5)
    run(base, 0.8)
    amazon = audio.ambient.current
    check(amazon is not None and amazon.status() == AudioSound.PLAYING, "ambient loop plays")
    check(abs(audio.ambient.gain - am.GAINS.get("ambient", {}).get("amazon", {}).get("gain", 1.0)) < 1e-6,
          "loudness gain applied")
    audio.play_ambient("amazon", fade=0.5)
    check(audio.ambient.current is amazon, "re-entering the same ecosystem does not start a second loop")
    audio.play_ambient("savannah", fade=0.5)
    run(base, 0.9)
    check(amazon.status() != AudioSound.PLAYING and audio.ambient.current.status() == AudioSound.PLAYING,
          "switching ecosystems cross-fades and stops the old loop")
    sav = audio.ambient.current
    audio.play_ambient(None, fade=0.4)
    run(base, 0.8)
    check(sav.status() != AudioSound.PLAYING and audio.ambient.current is None, "leaving stops the ambient loop")
    n.say("line_b")
    run(base, 1.0)
    check(audio._duck < 0.6, "background ducks while the narrator speaks")
    run(base, 2.5)
    check(audio._duck > 0.9, "background returns after the line")

    print("music")
    playing = lambda: [s for s in (audio.music.current,) if s is not None and s.status() == AudioSound.PLAYING]
    audio.play_music("orbit", fade=0.4)                   # globe
    run(base, 0.7)
    orbit = audio.music.current
    check(orbit is not None and orbit.status() == AudioSound.PLAYING, "globe music plays")
    audio.play_music("forest", fade=0.4)                  # intro of the Amazon
    run(base, 0.8)
    forest = audio.music.current
    check(orbit.status() != AudioSound.PLAYING and forest.status() == AudioSound.PLAYING,
          "changing screens cross-fades: the old track stops, never two at once")
    t_before = forest.getTime()
    audio.play_music("forest", fade=0.4)                  # intro -> 3D environment, same ecosystem
    audio.play_music("forest", fade=0.4)                  # environment -> lab (lab keeps the track)
    run(base, 0.5)
    check(audio.music.current is forest and forest.status() == AudioSound.PLAYING and forest.getTime() != t_before,
          "same track across environment and lab: keeps playing, no restart")
    run(base, 3.0)
    check(forest.status() == AudioSound.PLAYING, "music loops instead of stopping")
    n.say("line_b")
    run(base, 1.2)
    check(audio.music.duck < 0.45 and audio.ambient.duck > audio.music.duck,
          "music ducks further than the ambience under narration")
    run(base, 2.5)
    audio.set_muted(True)
    check(forest.getVolume() == 0.0, "mute silences music")
    audio.set_muted(False)
    check(forest.getVolume() > 0.0, "unmute brings music back")
    settings["music_enabled"] = False
    audio.apply_settings()
    check(forest.getVolume() == 0.0, "music switch in Settings silences it")
    settings["music_enabled"] = True
    audio.apply_settings()
    settings["music_volume"] = 0.5
    audio.apply_settings()
    v_half = forest.getVolume()
    settings["music_volume"] = 0.25
    audio.apply_settings()
    check(abs(forest.getVolume() - v_half / 2) < 1e-3, "music volume slider scales the track")
    audio.play_music(None, fade=0.3)
    run(base, 0.6)
    check(forest.status() != AudioSound.PLAYING and audio.music.current is None, "music stops when asked")

    print("cross-fades")
    audio.play_music("orbit", fade=0.2)
    run(base, 0.5)
    orbit = audio.music.current
    g_orbit = audio.music.gain
    full = orbit.getVolume() / g_orbit                  # layer volume, without the file's loudness gain
    audio.play_music("forest", fade=1.0)
    run(base, 0.5)
    forest = audio.music.current
    g_forest = audio.music.gain
    both = [x for x in (orbit, forest) if x.status() == AudioSound.PLAYING]
    power = (orbit.getVolume() / g_orbit) ** 2 + (forest.getVolume() / g_forest) ** 2
    check(len(both) == 2, "music really cross-fades (old and new overlap during the fade)")
    check(abs(power / full ** 2 - 1) < 0.12, f"equal-power fade: loudness constant mid-fade ({power / full ** 2:.2f})")
    run(base, 0.9)
    check(orbit.status() != AudioSound.PLAYING and len(audio.music.voices) == 1, "old track gone after the fade")

    print("rapid switching")
    seen = set()
    peak_voices = 0
    dup = False
    for key in ("plains", "ice", "deep", "plains", "forest", "ice", "plains"):
        audio.play_music(key, fade=1.0)
        for _ in range(4):
            base.taskMgr.step()
            time.sleep(0.02)
            peak_voices = max(peak_voices, len(audio.music.playing()))
            seen.update(id(v.sound) for v in audio.music.voices)
            keys_now = [v.key for v in audio.music.voices]
            dup |= len(keys_now) != len(set(keys_now))
    plains_obj = audio.music.current
    run(base, 1.5)
    check(peak_voices <= 3, f"never more than 3 tracks sounding while switching quickly (max {peak_voices})")
    check(len(audio.music.playing()) == 1 and audio.music.current_key == "plains", "settles on the last choice only")
    check(not dup, "the same track is never loaded twice at the same time (a track still fading out is reused)")
    check(audio.music.current is plains_obj and plains_obj.status() == AudioSound.PLAYING, "no restart on settle")

    print("frozen frame during a fade")
    audio.play_music("deep", fade=2.0)
    run(base, 0.3)
    deep = audio.music.current
    before = deep.getVolume()
    time.sleep(1.5)                                   # e.g. a heavy world-building step
    base.taskMgr.step()
    after = deep.getVolume()
    check(after - before < 0.12 * full * audio.music.gain + 1e-6, f"no volume jump after a 1.5 s freeze ({before:.3f} -> {after:.3f})")
    run(base, 2.5)

    print("controls")
    for key, layer in (("ambient", audio.ambient), ("music", audio.music)):
        if layer.current is None:
            (audio.play_ambient if key == "ambient" else audio.play_music)("savannah" if key == "ambient" else "ice", 0.2)
            run(base, 0.5)
        snd = layer.current
        settings[f"{key}_enabled"] = False
        audio.apply_settings()
        check(snd.getVolume() == 0.0, f"{key} switch in Settings silences it")
        settings[f"{key}_enabled"] = True
        settings[f"{key}_volume"] = 0.6
        audio.apply_settings()
        v1 = snd.getVolume()
        settings[f"{key}_volume"] = 0.3
        audio.apply_settings()
        check(v1 > 0 and abs(snd.getVolume() - v1 / 2) < 1e-3, f"{key} slider scales it")
    settings["sfx_volume"] = 0.5
    audio.apply_settings()
    check(abs(audio.sfx_mgr.getVolume() - settings["master_volume"] * 0.5) < 1e-3, "sound-effects slider sets UI sounds")
    settings["sfx_enabled"] = False
    audio.apply_settings()
    check(audio.sfx_mgr.getVolume() == 0.0, "sound-effects switch silences UI sounds")
    settings["sfx_enabled"] = True
    settings["narration_volume"] = 0.4
    audio.apply_settings()
    check(abs(audio.narration_mgr.getVolume() - settings["master_volume"] * 0.4) < 1e-3, "narration slider")
    audio.set_muted(True)
    check(all(v == 0 for v in (audio.sfx_mgr.getVolume(), audio.narration_mgr.getVolume(),
                               *(s.getVolume() for s in audio.music.playing() + audio.ambient.playing()))),
          "mute (M) silences every layer")
    audio.set_muted(False)
    settings.update({k: config.DEFAULT_SETTINGS[k] for k in config.DEFAULT_SETTINGS if k.endswith(("_volume", "_enabled"))})
    audio.apply_settings()

    print("restart keeps the settings")
    saved = Path(tempfile.mkdtemp()) / "settings.json"
    old_file, config.SETTINGS_FILE = config.SETTINGS_FILE, saved
    env = os.environ.pop("ECO_EXPLORE_SETTINGS", None)
    mine = dict(settings, music_volume=0.12, sfx_enabled=False, ambient_volume=0.55)
    config.save_settings(mine)
    again = config.load_settings()
    check(again["music_volume"] == 0.12 and again["sfx_enabled"] is False and again["ambient_volume"] == 0.55,
          "volumes and switches survive closing and reopening the app")
    config.SETTINGS_FILE = old_file
    if env is not None:
        os.environ["ECO_EXPLORE_SETTINGS"] = env

    print("the real soundtracks and soundscapes, all four ecosystems")
    import json
    am.AUDIO = ROOT / "assets" / "audio"
    audio.play_music(None, 0.2)
    audio.play_ambient(None, 0.2)
    run(base, 0.5)
    order = ["amazon", "savannah", "arctic", "coral_reef"]
    keys = {e: json.loads((config.ECOSYSTEM_DIR / f"{e}.json").read_text())["audio"] for e in order}
    check(len({k["music"] for k in keys.values()}) == 4 and len({k["ambient"] for k in keys.values()}) == 4,
          "each ecosystem has its own soundtrack and its own soundscape")
    loads = {"music": set(), "ambient": set()}
    for rnd in range(2):
        for eco in order:
            audio.play_music(keys[eco]["music"], 3.0)
            audio.play_ambient(keys[eco]["ambient"], 2.5)
            for layer, ch in (("music", audio.music), ("ambient", audio.ambient)):
                loads[layer].update(id(v.sound) for v in ch.voices)
            run(base, 3.4 if rnd == 0 else 0.6)        # second round: leave before the fade even ends
            if rnd == 0:
                m, a = audio.music.current, audio.ambient.current
                check(m is not None and m.status() == AudioSound.PLAYING and audio.music.current_key == keys[eco]["music"]
                      and a is not None and a.status() == AudioSound.PLAYING
                      and audio.ambient.current_key == keys[eco]["ambient"], f"{eco}: its soundtrack and soundscape play")
                check(len(audio.music.playing()) == 1 and len(audio.ambient.playing()) == 1,
                      f"{eco}: nothing from the previous ecosystem still playing")
                check(m.getLoop() and a.getLoop() and m.length() >= 60 and a.length() >= 60, f"{eco}: both set to loop")
    run(base, 3.5)
    check(len(audio.music.playing()) == 1 and len(audio.ambient.playing()) == 1,
          "after quick back-and-forth trips: exactly one soundtrack and one soundscape")
    check(len(loads["music"]) <= 8 and len(loads["ambient"]) <= 8,
          f"tracks are not reloaded on every visit beyond need ({len(loads['music'])} music loads)")
    audio.play_music("orbit", 3.0)
    audio.play_ambient(None, 2.5)
    run(base, 3.5)
    check(audio.ambient.playing() == [] and audio.music.current_key == "orbit" and len(audio.music.playing()) == 1,
          "back to the globe: ecosystem sounds fade out, globe music only")

    print("AUDIO OK" if not PROBLEMS else f"AUDIO PROBLEMS: {PROBLEMS}")
    base.destroy()
    return 0 if not PROBLEMS else 1


if __name__ == "__main__":
    sys.exit(main())
