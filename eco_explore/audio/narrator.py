"""Documentary narrator: plays the documentary narration lines (audio only - no on-screen subtitles).

If a line's audio file is present (``assets/audio/narration/<id>.ogg``, or the
original ``.mp3``) it is played; otherwise the line runs silently on a
reading-pace timer, so every narration feature (pause, replay, skip,
auto-advance) still works before the voice files have been downloaded.

OGG is preferred: Panda3D decodes Vorbis itself (the music and ambience use it),
while MP3 needs its FFmpeg plugin, which is not reliable on every macOS install.
Each line is decoded fully into memory (no streaming) and the narrator checks
that playback really started; if a format fails it tries the other one, and every
step is written to ``logs/eco_explore.log``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

from panda3d.core import AudioManager, AudioSound, Filename

from ..config import AUDIO, ASSETS, log

FORMATS = (".ogg", ".mp3")

WORDS_PER_SECOND = 2.4     # calm documentary pace for lines without a voice file


@dataclass
class Line:
    id: str
    text: str


def _dt() -> float:
    """Frame time, capped so one long frame (scene build, window drag) can't skip ahead."""
    from panda3d.core import ClockObject
    return min(ClockObject.getGlobalClock().getDt(), 0.1)


class Narrator:
    def __init__(self, base, audio, settings: dict) -> None:
        self.base = base
        self.audio = audio
        self.settings = settings
        self.current: Line | None = None
        self.sound = None
        self.elapsed = 0.0
        self.duration = 0.0
        self.paused = False
        self.on_finished: Callable[[Line], None] | None = None
        self.listeners: list[Callable[[str, Line | None], None]] = []
        self.last_line: Line | None = None
        self.queue: list[Line] = []
        self.lines: dict[str, Line] = {}
        self.failed_formats: set[str] = set()     # formats that would not play on this machine
        self._warned = False
        self._load_global()
        folder = AUDIO / "narration"
        counts = {ext: len(list(folder.glob(f"*{ext}"))) if folder.exists() else 0 for ext in FORMATS}
        log(f"narration: voice files {counts}, enabled={self.enabled}, "
            f"volume {settings.get('narration_volume')} x master {settings.get('master_volume')}")
        base.taskMgr.add(self._update, "narrator", sort=40)

    def _load_global(self) -> None:
        path = ASSETS / "data" / "narration_global.json"
        try:
            for item in json.loads(path.read_text(encoding="utf-8")).values():
                self.register(item["id"], item["text"])
        except (OSError, ValueError, KeyError) as exc:
            print(f"[eco-explore] global narration unavailable: {exc}")

    def register(self, line_id: str, text: str) -> Line:
        line = Line(line_id, text)
        self.lines[line_id] = line
        return line

    def register_ecosystem(self, eco) -> None:
        n = eco.narration
        for item in n.get("intro", []):
            self.register(item["id"], item["text"])
        for key in ("environment", "lab"):
            if key in n:
                self.register(n[key]["id"], n[key]["text"])
        for item in n.get("species", {}).values():
            self.register(item["id"], item["text"])

    def voice_paths(self, line_id: str) -> list:
        """Voice files for a line, preferred format first, skipping formats that failed here."""
        out = []
        for ext in FORMATS:
            p = AUDIO / "narration" / f"{line_id}{ext}"
            if p.exists() and ext not in self.failed_formats:
                out.append(p)
        return out

    def has_voice(self, line_id: str) -> bool:
        return any((AUDIO / "narration" / f"{line_id}{ext}").exists() for ext in FORMATS)

    def voice_count(self) -> tuple[int, int]:
        return sum(1 for k in self.lines if self.has_voice(k)), len(self.lines)

    # -------------------------------------------------------------- control
    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("narration_enabled", True))

    @property
    def speaking(self) -> bool:
        return self.current is not None

    def say(self, line_id: str, interrupt: bool = True, force: bool = False) -> bool:
        """Start a line. Returns False if narration is disabled or the id is unknown."""
        line = self.lines.get(line_id)
        if line is None:
            return False
        if not self.enabled and not force:
            return False
        if self.current is not None and not interrupt:
            self.queue.append(line)
            return True
        if self.current is line and self.sound is not None and self.elapsed < 0.3:
            return True                  # asked again within the same moment: don't restart the voice
        self._stop_sound()
        self.current = line
        self.last_line = line
        self.elapsed = 0.0
        self._tail = 0.0
        self.paused = False
        words = len(line.text.split())
        self.duration = max(2.5, words / WORDS_PER_SECOND + 0.8)
        self._candidates = self.voice_paths(line_id) if self.audio.available else []
        self._start_next_voice()
        self.audio.set_ducked(True)
        self._emit("start", line)
        return True

    def _load(self, path):
        """Decode a whole voice file into memory (no streaming: nothing to keep fed, nothing to stall)."""
        fn = Filename.fromOsSpecific(str(path))
        mgr = self.audio.narration_mgr
        try:
            snd = mgr.getSound(fn, False, AudioManager.SM_sample)
        except Exception as exc:                       # noqa: BLE001 - audio back-ends vary
            log(f"narration: {path.name}: load error {exc}")
            snd = None
        if snd is None or type(snd).__name__.startswith("Null") or snd.length() <= 0:
            snd = self.base.loader.loadSound(mgr, fn)   # default (may stream)
        return snd

    def _start_next_voice(self) -> None:
        """Play the first candidate file that loads; the update loop then checks it is really playing."""
        while self._candidates:
            path = self._candidates.pop(0)
            snd = self._load(path)
            kind = type(snd).__name__ if snd is not None else "None"
            length = snd.length() if snd is not None else 0.0
            if snd is None or kind.startswith("Null") or length <= 0:
                log(f"narration: {path.name} could not be decoded ({kind}, length {length:.2f}s)")
                self.failed_formats.add(path.suffix)
                continue
            self.sound = snd
            self._voice_path = path
            self.duration = length + 0.4
            self.elapsed = 0.0
            snd.setVolume(1.0)
            snd.play()
            log(f"narration: {path.name} playing ({length:.1f}s, {kind}, volume {self.audio.narration_mgr.getVolume():.2f})")
            return
        if self.has_voice(self.current.id) and not self._warned:
            self._warned = True
            log("narration: no voice file would play - lines run silently on their timers")
            try:
                self.base.toast("The narration voice couldn't play on this computer. "
                                "Details in logs/eco_explore.log", 6.0)
            except Exception:                          # noqa: BLE001
                pass

    def _check_playing(self) -> None:
        """Half a second in, a real voice must be playing and advancing; otherwise try the next format."""
        snd = self.sound
        if snd is None or getattr(self, "_checked", None) is snd:
            return
        self._checked = snd
        if snd.status() == AudioSound.PLAYING or snd.getTime() > 0.05:
            return
        path = getattr(self, "_voice_path", None)
        log(f"narration: {path.name if path else '?'} loaded but is not playing (status {snd.status()})")
        if path is not None:
            self.failed_formats.add(path.suffix)
        snd.stop()
        self.sound = None
        self._start_next_voice()

    def pause(self) -> None:
        if self.current is None or self.paused:
            return
        self.paused = True
        if self.sound is not None:
            self._paused_at = self.sound.getTime()
            self.sound.stop()
        self.audio.set_ducked(False)
        self._emit("pause", self.current)

    def resume(self) -> None:
        if self.current is None or not self.paused:
            return
        self.paused = False
        if self.sound is not None:
            self.sound.setTime(getattr(self, "_paused_at", 0.0))
            self.sound.play()
        self.audio.set_ducked(True)
        self._emit("resume", self.current)

    def toggle_pause(self) -> None:
        if self.paused:
            self.resume()
        else:
            self.pause()

    def replay(self) -> None:
        line = self.current or self.last_line
        if line is not None:
            self.say(line.id, force=True)

    def stop(self, clear_queue: bool = True) -> None:
        if clear_queue:
            self.queue.clear()
        if self.current is not None:
            line = self.current
            self._stop_sound()
            self.current = None
            self.audio.set_ducked(False)
            self._emit("stop", line)

    def _stop_sound(self) -> None:
        if self.sound is not None:
            self.sound.stop()
            self.sound = None

    def progress(self) -> float:
        if self.current is None or self.duration <= 0:
            return 0.0
        return min(1.0, self.elapsed / self.duration)

    def _emit(self, event: str, line: Line | None) -> None:
        for fn in list(self.listeners):
            try:
                fn(event, line)
            except Exception as exc:  # never let a UI listener break narration
                print(f"[eco-explore] narration listener error: {exc}")

    def _finished(self) -> bool:
        """Has the current line finished?

        With a voice clip, the line ends when the audio really stops playing (frame-time sums
        overshoot after a long frame - e.g. while a 3D scene is built - and cut sentences short).
        The timer is only a safety net (twice the clip length). Subtitle-only lines use the timer.
        """
        if self.sound is not None:
            from panda3d.core import AudioSound
            if self.elapsed < 0.5:                     # let playback start
                return False
            if self.sound.status() == AudioSound.PLAYING:
                return self.elapsed > self.duration * 2 + 3
            self._tail = getattr(self, "_tail", 0.0) + _dt()
            return self._tail >= 0.4                   # short pause after the last word
        return self.elapsed >= self.duration

    def _update(self, task):
        if self.current is not None and not self.paused:
            # Cap the step: one long frame (scene build, window drag) must not skip ahead.
            self.elapsed += _dt()
            if self.sound is not None and 0.5 <= self.elapsed:
                self._check_playing()
            if self._finished():
                line = self.current
                self._stop_sound()
                self.current = None
                self.audio.set_ducked(False)
                self._emit("end", line)
                if self.on_finished:
                    self.on_finished(line)
                if self.queue:
                    nxt = self.queue.pop(0)
                    self.say(nxt.id)
        return task.cont
