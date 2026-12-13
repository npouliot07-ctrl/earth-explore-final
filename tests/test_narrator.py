"""Narration timing: lines end when the voice clip really ends, not on a frame-time sum."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from panda3d.core import AudioSound  # noqa: E402

from eco_explore.audio import narrator as nmod  # noqa: E402


class FakeSound:
    def __init__(self):
        self.playing = True

    def status(self):
        return AudioSound.PLAYING if self.playing else AudioSound.READY

    def stop(self):
        self.playing = False


class FakeAudio:
    def set_ducked(self, on):
        pass


def _narrator(monkeypatch, dt):
    n = nmod.Narrator.__new__(nmod.Narrator)
    n.current = type("L", (), {"id": "amazon_env"})()
    n.paused, n.elapsed, n.duration, n._tail = False, 0.0, 6.0, 0.0
    n.sound, n.audio, n.queue, n.listeners, n.on_finished = FakeSound(), FakeAudio(), [], [], None
    monkeypatch.setattr(nmod, "_dt", lambda: min(dt[0], 0.1))
    return n


class _Task:
    cont = 1


def test_long_frame_does_not_cut_a_playing_line(monkeypatch):
    dt = [15.0]                                   # one 15-second frame (a scene being built)
    n = _narrator(monkeypatch, dt)
    for _ in range(80):                           # 8 s of capped time; the clip is still playing
        n._update(_Task)
    assert n.current is not None


def test_line_ends_shortly_after_the_audio_stops(monkeypatch):
    dt = [1 / 60]
    n = _narrator(monkeypatch, dt)
    for _ in range(120):
        n._update(_Task)
    assert n.current is not None
    n.sound.playing = False                       # clip finished
    for _ in range(40):                           # ~0.67 s later the line is over
        n._update(_Task)
    assert n.current is None


def test_stuck_audio_is_still_ended_by_the_safety_timer(monkeypatch):
    dt = [0.1]
    n = _narrator(monkeypatch, dt)
    for _ in range(200):                          # 20 s > 2 * 6 + 3
        n._update(_Task)
    assert n.current is None
