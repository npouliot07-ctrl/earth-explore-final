"""Four-layer audio: ambient soundscapes, music, narration and UI sound effects.

Each layer has its own Panda3D ``AudioManager`` so its volume can be set
independently. Switching tracks cross-fades; narration "ducks" the other two
layers so the voice is always intelligible.
"""

from __future__ import annotations

import math

from pathlib import Path

from panda3d.core import AudioManager, AudioSound, Filename

from ..config import AUDIO

DUCK_LEVEL = 0.45     # ambient multiplier while the narrator speaks
MUSIC_DUCK = 0.30     # music ducks further: its pads share the voice's frequency range


def _load_gains() -> dict:
    """Per-file loudness gains (tools/measure_loudness.py) so every soundscape plays at the same level."""
    import json
    try:
        return json.loads((AUDIO / "loudness.json").read_text())
    except (OSError, ValueError):
        return {}


GAINS = _load_gains()


#: Worlds whose generated field recording is not used. The reef take was a broadband hiss spliced from
#: several takes (abrupt changes at 8.7 s and 16 s) that players heard as static; the reef's own
#: soundscape (tools/compose_soundscapes.py) now carries the underwater ambience alone.
NO_FIELD_LAYER = {"reef"}
#: Level of the field-recording layer relative to the soundscape it sits under.
FIELD_LEVEL = 0.8


class _Voice:
    """One playing loop of a channel and its fade state."""

    __slots__ = ("key", "sound", "gain", "level", "target", "rate")

    def __init__(self, key, sound, gain):
        self.key, self.sound, self.gain = key, sound, gain
        self.level = 0.0       # 0..1 fade position
        self.target = 1.0
        self.rate = 1.0        # level change per second


class Channel:
    """One looping layer (ambient or music).

    Only one track is ever *wanted*; changing track cross-fades (equal power, so the total loudness stays
    constant through the fade). Fades are advanced by ``update(dt)`` every frame with a capped step, so a
    long frame (a world being built) can never make the volume jump. A track that is still fading out and
    is asked for again is faded back in from where it is - never loaded a second time or restarted.
    """

    MAX_STEP = 1 / 20          # seconds of fade per frame at most (no jumps after a hitch)

    def __init__(self, base, name: str, manager: AudioManager) -> None:
        self.base = base
        self.name = name
        self.manager = manager
        self.voices: list[_Voice] = []
        self.current_key: str | None = None
        self.volume = 1.0       # user volume for the layer
        self.enabled = True
        self.duck = 1.0

    # Compatibility helpers used by tools and tests.
    @property
    def current(self) -> AudioSound | None:
        v = self._voice(self.current_key)
        return v.sound if v is not None else None

    @property
    def gain(self) -> float:
        v = self._voice(self.current_key)
        return v.gain if v is not None else 1.0

    def _voice(self, key):
        for v in self.voices:
            if v.key == key:
                return v
        return None

    def playing(self) -> list[AudioSound]:
        return [v.sound for v in self.voices if v.sound.status() == AudioSound.PLAYING]

    def _apply(self, v: _Voice) -> None:
        # Equal-power curve: the amplitudes are sin and cos of the same angle during a cross-fade, so the
        # combined power of the two (unrelated) tracks stays constant - no dip and no bump in loudness.
        curve = math.sin(v.level * math.pi / 2)
        vol = self.volume * self.duck * v.gain * curve if self.enabled else 0.0
        v.sound.setVolume(max(0.0, min(1.0, vol)))

    def play(self, path: Path | None, key: str, fade: float = 2.0) -> None:
        if key == self.current_key:
            return
        rate = 1.0 / max(0.01, fade)
        self.current_key = key
        outgoing = [v for v in self.voices if v.key != key]
        for v in outgoing:                          # everything else fades out...
            v.target, v.rate = 0.0, max(v.rate if v.target == 0.0 else 0.0, rate)
        for v in sorted(outgoing, key=lambda v: v.level)[:-1]:
            v.rate = max(v.rate, 1 / 0.15)          # ...and if several are, the quieter ones go quickly
        v = self._voice(key)
        if v is None and path is not None and path.exists():
            snd = self.base.loader.loadSound(self.manager, Filename.fromOsSpecific(str(path)))
            if snd is not None:
                snd.setLoop(True)
                snd.setVolume(0.0)
                snd.play()
                v = _Voice(key, snd, float(GAINS.get(self.name, {}).get(key, {}).get("gain", 1.0)))
                self.voices.append(v)
        if v is not None:
            v.target, v.rate = 1.0, rate
            self._apply(v)

    def update(self, dt: float) -> None:
        dt = max(0.0, min(dt, self.MAX_STEP))
        for v in list(self.voices):
            if v.level != v.target:
                step = v.rate * dt
                v.level = min(v.target, v.level + step) if v.target > v.level else max(v.target, v.level - step)
            self._apply(v)
            if v.target == 0.0 and v.level <= 0.0:
                v.sound.stop()
                self.voices.remove(v)

    def stop(self, fade: float = 1.0) -> None:
        self.play(None, "__silence__", fade)

    def stop_now(self) -> None:
        for v in self.voices:
            v.sound.stop()
        self.voices.clear()
        self.current_key = None

    def set_volume(self, v: float) -> None:
        self.volume = max(0.0, min(1.0, v))
        for voice in self.voices:
            self._apply(voice)

    def set_enabled(self, on: bool) -> None:
        self.enabled = on
        for voice in self.voices:
            self._apply(voice)

    def set_duck(self, d: float) -> None:
        self.duck = d
        for voice in self.voices:
            self._apply(voice)


class AudioSystem:
    def __init__(self, base, settings: dict) -> None:
        self.base = base
        self.settings = settings
        self.available = True
        self.muted = False
        try:
            self.ambient_mgr = AudioManager.createAudioManager()
            self.narration_mgr = AudioManager.createAudioManager()
            self.music_mgr = base.musicManager
            self.sfx_mgr = base.sfxManagerList[0]
            self.available = bool(self.music_mgr and self.music_mgr.isValid())
            # ShowBase limits its music manager to ONE sound, which turns every cross-fade into a hard cut
            # (starting the new track evicts the old one at full volume). Allow the outgoing track to finish
            # its fade; Channel.play keeps at most one track fading out at a time.
            if self.available:
                self.music_mgr.setConcurrentSoundLimit(3)
                self.ambient_mgr.setConcurrentSoundLimit(6)      # soundscape + field layer, each cross-fading
        except Exception as exc:  # pragma: no cover - depends on audio hardware
            print(f"[eco-explore] audio unavailable: {exc}")
            self.available = False
        try:
            import platform
            from panda3d.core import ConfigVariableString, PandaSystem
            from ..config import log
            log(f"start: {platform.platform()}, Python {platform.python_version()}, Panda3D {PandaSystem.getVersionString()}")
            log(f"audio: {ConfigVariableString('audio-library-name').getValue()}, "
                f"{type(self.music_mgr).__name__ if self.available else 'none'}, available={self.available}")
        except Exception:                                   # noqa: BLE001 - logging must never break start-up
            pass
        self.ambient = Channel(base, "ambient", self.ambient_mgr)
        # Optional second ambience layer: a quiet natural field recording under each world's soundscape
        # (assets/audio/ambient/<world>_field.ogg). It follows the same fades, ducking and volume control.
        self.field = Channel(base, "field", self.ambient_mgr)
        self.music = Channel(base, "music", self.music_mgr)
        self._duck_target = 1.0
        self._duck = 1.0
        self.sfx: dict[str, AudioSound] = {}
        for name in ("whoosh", "select"):
            p = AUDIO / "sfx" / f"{name}.ogg"
            if p.exists():
                self.sfx[name] = base.loader.loadSfx(Filename.fromOsSpecific(str(p)))
        self.apply_settings()
        base.taskMgr.add(self._update, "audio-duck", sort=50)

    # ------------------------------------------------------------- settings
    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)
        self.apply_settings()

    def apply_settings(self) -> None:
        s = self.settings
        master = 0.0 if self.muted else float(s["master_volume"])
        self.ambient.set_volume(master * float(s["ambient_volume"]))
        self.ambient.set_enabled(bool(s["ambient_enabled"]))
        self.field.set_volume(master * float(s["ambient_volume"]))
        self.field.set_enabled(bool(s["ambient_enabled"]))
        self.music.set_volume(master * float(s["music_volume"]))
        self.music.set_enabled(bool(s["music_enabled"]))
        nv = master * float(s["narration_volume"]) if s["narration_enabled"] else 0.0
        fx = master * float(s.get("sfx_volume", 0.7)) if s.get("sfx_enabled", True) else 0.0
        if self.available:
            self.narration_mgr.setVolume(nv)
            self.sfx_mgr.setVolume(fx)

    # ---------------------------------------------------------------- layers
    def play_ambient(self, key: str | None, fade: float = 2.5) -> None:
        if key is None:
            self.ambient.stop(fade)
            self.field.stop(fade)
            return
        self.ambient.play(AUDIO / "ambient" / f"{key}.ogg", key, fade)
        layer = AUDIO / "ambient" / f"{key}_field.ogg"
        if layer.exists() and key not in NO_FIELD_LAYER:
            self.field.play(layer, f"{key}_field", fade)
        else:
            self.field.stop(fade)

    def play_music(self, key: str | None, fade: float = 3.0) -> None:
        if key is None:
            self.music.stop(fade)
            return
        self.music.play(AUDIO / "music" / f"{key}.ogg", key, fade)

    def play_sfx(self, name: str, volume: float = 1.0) -> None:
        snd = self.sfx.get(name)
        if snd is not None:
            snd.setVolume(volume)
            snd.play()

    def set_ducked(self, ducked: bool) -> None:
        self._duck_target = DUCK_LEVEL if ducked else 1.0

    def _update(self, task):
        # ShowBase only services its own music/sfx managers. Our extra managers must be updated every frame
        # too: update() refills the buffers of *streamed* sounds (every narration line and ambient loop is
        # long enough to be streamed), restarts stalled audio, refreshes playback time and detects the end
        # of a sound. Without it a voice line stops after its first buffers and is never marked finished.
        if self.available:
            self.narration_mgr.update()
            self.ambient_mgr.update()
        # Smoothly approach the duck target (about 0.4 s time constant). The step is capped, so a long
        # frame (e.g. while a world is being built) can never make a layer jump in volume.
        dt = min(globalClock.getDt(), 1 / 20)  # noqa: F821 - Panda3D builtin
        self._duck += (self._duck_target - self._duck) * min(1.0, dt * 2.5)
        self.ambient.set_duck(self._duck)
        # Same smooth curve, scaled so music goes from 1.0 down to MUSIC_DUCK when the ambient reaches DUCK_LEVEL.
        k = (1.0 - self._duck) / (1.0 - DUCK_LEVEL)
        self.music.set_duck(1.0 - k * (1.0 - MUSIC_DUCK))
        self.field.set_duck(self._duck * FIELD_LEVEL)
        self.ambient.update(dt)
        self.field.update(dt)
        self.music.update(dt)
        return task.cont
