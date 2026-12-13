"""Compose and render EARTH EXPLORE's four ecosystem soundtracks.

Each piece is an original composition written here as code (chords, patterns, melodies), played on
recorded instrument samples and mixed to a seamless loop:

* savannah  -> music/plains.ogg  kalimba, marimba, hand drums and a wooden flute over warm strings
* amazon    -> music/forest.ogg  woody marimba ostinato, log drums and a pan flute over a humid pad
* arctic    -> music/ice.ogg     slow bowed drones, choir and sparse glass-like bells, no pulse
* coral reef-> music/deep.ogg    electric piano, harp arpeggios and vibraphone in a slow, floating mix

Instrument samples: FluidR3_GM (Frank Wen), as pre-rendered per-note files by the midi-js-soundfonts
project (github.com/gleitz/midi-js-soundfonts), licensed Creative Commons Attribution 3.0. Only the
notes a piece uses are downloaded, into ~/.cache/eco-explore/FluidR3_GM (override with
ECO_SAMPLE_CACHE). The rendered .ogg files are what ships; the samples are not redistributed.

    python tools/compose_music.py                 # all four
    python tools/compose_music.py arctic reef     # some

Loops are rendered "wrapped": everything that rings past the end of the loop (reverb tails, held
chords) is mixed back into the start, so the file repeats with no seam at all.
"""

from __future__ import annotations

import os
import subprocess
import sys
import urllib.request
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "audio" / "music"
SR = 44100
TAIL = 14.0                                   # seconds rendered past the loop end, then wrapped
CACHE = Path(os.environ.get("ECO_SAMPLE_CACHE", Path.home() / ".cache" / "eco-explore" / "FluidR3_GM"))
URL = "https://raw.githubusercontent.com/gleitz/midi-js-soundfonts/gh-pages/FluidR3_GM/{inst}-mp3/{note}.mp3"
NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
SUSTAINED = {"string_ensemble_1", "string_ensemble_2", "choir_aahs", "voice_oohs", "pad_2_warm", "pad_5_bowed",
             "pad_7_halo", "pad_1_new_age", "pad_8_sweep", "cello", "contrabass", "flute", "pan_flute",
             "shakuhachi", "ocarina", "french_horn", "fretless_bass", "tremolo_strings"}


def midi(name: str) -> int:
    """'D4' -> 62, 'Bb2' -> 46, 'F#5' -> 78."""
    i = 1 + (len(name) > 2 and name[1] in "b#")
    pc = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[name[0]]
    pc += {"b": -1, "#": 1}.get(name[1], 0) if i == 2 else 0
    return pc + 12 * (int(name[i:]) + 1)


def notes(s: str) -> list[int]:
    return [midi(n) for n in s.split()]


# ------------------------------------------------------------------------------------------- sampler
_raw: dict = {}


def _load(inst: str, m: int):
    key = (inst, m)
    if key in _raw:
        return _raw[key]
    name = NAMES[m % 12] + str(m // 12 - 1)
    path = CACHE / inst / f"{name}.mp3"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            urllib.request.urlretrieve(URL.format(inst=inst, note=name), path)
        except OSError:
            _raw[key] = None
            return None
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True).stdout
    x = np.frombuffer(pcm, np.float32).reshape(-1, 2).astype(np.float64)
    x = x if len(x) and np.abs(x).max() > 1e-3 else None          # out-of-range notes are silent files
    if x is not None:
        x = x[int(0.0 * SR):]
        x /= 0.12                                                  # FluidR3 notes peak around 0.1
    _raw[key] = x
    return x


def sample(inst: str, m: int) -> np.ndarray:
    """The recorded note, or the nearest recorded one re-pitched (within an octave)."""
    for d in [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 7, -7, 12, -12]:
        x = _load(inst, m + d)
        if x is not None:
            if d == 0:
                return x
            r = Fraction(2 ** (d / 12)).limit_denominator(400)      # play slower/faster to shift pitch
            return signal.resample_poly(x, r.numerator, r.denominator, axis=0)
    raise ValueError(f"no sample for {inst} {m}")


def _extend(x: np.ndarray, length: int) -> np.ndarray:
    """Lengthen a sustained note by cross-fading copies of its steady middle (0.8-2.9 s)."""
    a, b, xf = int(0.8 * SR), int(2.9 * SR), int(0.6 * SR)
    if len(x) < b + 10:
        return np.pad(x, ((0, max(0, length - len(x))), (0, 0)))
    seg = x[a:b]
    out = np.zeros((length + len(seg), 2))
    out[:b] = x[:b]
    pos = b - xf
    up = np.sin(np.linspace(0, np.pi / 2, xf))[:, None]
    while pos < length:
        out[pos:pos + xf] *= up[::-1]
        out[pos:pos + xf] += seg[:xf] * up
        out[pos + xf:pos + len(seg)] = seg[xf:]
        pos += len(seg) - xf
    return out[:length]


def note(inst, m, dur, vel=0.7, attack=0.004, release=None, tone=1.0):
    """Render one note: ``dur`` seconds held, then released. ``tone`` < 1 darkens it (soft playing)."""
    sustained = inst in SUSTAINED
    release = release if release is not None else (0.9 if sustained else 1.6)
    x = sample(inst, m)
    n = int((dur + release) * SR)
    if sustained and n > len(x) - int(0.1 * SR):
        x = _extend(x, n)
    x = x[:n].copy()
    n = len(x)
    env = np.ones(n)
    a = min(n, max(1, int(attack * SR)))
    env[:a] = np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    h = int(dur * SR)
    if h < n:
        env[h:] *= np.exp(-np.arange(n - h) / (release * SR / 5.0))
    env[-min(n, 256):] *= np.linspace(1, 0, min(n, 256))
    x *= env[:, None]
    cutoff = 900 + 15000 * (tone * vel) ** 1.5                     # softer = darker, like a real instrument
    if cutoff < 16000:
        x = signal.lfilter(*signal.butter(1, cutoff / (SR / 2)), x, axis=0)
    return x * vel ** 1.4


# ---------------------------------------------------------------------------------- synthetic hits
rng = np.random.default_rng(7)


def hand_drum(kind="bass"):
    """Hand drum (djembe-like): pitched body + skin slap."""
    d = 0.6 if kind == "bass" else 0.35
    t = np.arange(int(d * SR)) / SR
    f0 = {"bass": 78, "tone": 190, "slap": 320}[kind]
    f = f0 * (1 + 0.6 * np.exp(-t * 40))
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * (9 if kind == "bass" else 16))
    slap = signal.lfilter(*signal.butter(2, [600 / (SR / 2), 5000 / (SR / 2)], "band"), rng.standard_normal(len(t)))
    slap *= np.exp(-t * (60 if kind != "slap" else 35)) * (0.15 if kind == "bass" else 0.5 if kind == "tone" else 0.9)
    s = body + slap
    return np.stack([s, s], 1) * 0.9


def log_drum(f0=180):
    t = np.arange(int(0.5 * SR)) / SR
    f = f0 * (1 + 0.08 * np.exp(-t * 30))
    s = (np.sin(2 * np.pi * np.cumsum(f) / SR) + 0.35 * np.sin(2 * np.pi * 2.76 * np.cumsum(f) / SR) * np.exp(-t * 30))
    s *= np.exp(-t * 14)
    return np.stack([s, s], 1) * 0.8


def shaker(length=0.09):
    n = int(length * SR)
    s = signal.lfilter(*signal.butter(2, [3500 / (SR / 2), 12000 / (SR / 2)], "band"), rng.standard_normal(n))
    env = np.minimum(1, np.arange(n) / (0.012 * SR)) * np.exp(-np.arange(n) / (0.03 * SR))
    s *= env
    return np.stack([s, np.roll(s, 30)], 1) * 0.5


def rainstick(seconds=2.5):
    n = int(seconds * SR)
    grains = (rng.random(n) < 0.004).astype(float) * rng.uniform(0.2, 1, n)
    bead = np.hanning(int(0.003 * SR)) * rng.standard_normal(int(0.003 * SR))   # each bead: a tiny soft tick
    grains = np.convolve(grains, bead)[:n]
    s = signal.lfilter(*signal.butter(2, [2500 / (SR / 2), 9000 / (SR / 2)], "band"), grains)
    s *= np.sin(np.linspace(0, np.pi, n)) ** 0.7
    return np.stack([s, np.roll(s, 90)], 1) * 2.0


# ----------------------------------------------------------------------------------------- mixing
class Mix:
    def __init__(self, seconds: float):
        self.loop = int(seconds * SR)
        self.n = self.loop + int(TAIL * SR)
        self.buses: dict[str, np.ndarray] = {}
        self.sends: dict[str, float] = {}

    def bus(self, name: str, send: float | None = None) -> np.ndarray:
        if name not in self.buses:
            self.buses[name] = np.zeros((self.n, 2))
            self.sends[name] = 0.3
        if send is not None:
            self.sends[name] = send
        return self.buses[name]

    def add(self, bus: str, x: np.ndarray, t: float, pan: float = 0.0, gain: float = 1.0, humanise=0.008):
        b = self.bus(bus)
        t = max(0.0, t + (rng.normal(0, humanise) if humanise else 0.0))
        i = int(t * SR) % self.loop
        x = x[: self.n - i]
        lg, rg = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        b[i:i + len(x), 0] += x[:, 0] * lg * gain * 1.414
        b[i:i + len(x), 1] += x[:, 1] * rg * gain * 1.414

    def play(self, bus, inst, m, t, dur, vel=0.7, pan=0.0, **kw):
        self.add(bus, note(inst, m, dur, vel, **kw), t, pan, humanise=0.006 if inst not in SUSTAINED else 0.0)

    def render(self, levels: dict, t60=3.0, predelay=0.03, damp=6000, width=1.0, lowpass=None, wet=1.0):
        """``levels``: loudness of each part while it plays, in dB relative to the others (mixing by numbers)."""
        import pyloudnorm as pyln
        meter = pyln.Meter(SR)
        for k, b in self.buses.items():
            loud = meter.integrated_loudness(b[:self.loop])     # gated: measured where the part is playing
            if np.isfinite(loud):
                b *= 10 ** ((-20.0 + levels.get(k, -6.0) - loud) / 20)
        dry = sum(self.buses.values())
        send = sum(b * self.sends[k] for k, b in self.buses.items())
        wet_sig = reverb(send, t60, predelay, damp) * wet
        out = dry + wet_sig
        if lowpass:
            out = signal.lfilter(*signal.butter(2, lowpass / (SR / 2)), out, axis=0)
        mid, side = (out[:, 0] + out[:, 1]) / 2, (out[:, 0] - out[:, 1]) / 2 * width
        out = np.stack([mid + side, mid - side], 1)
        loop = out[:self.loop].copy()
        tail = out[self.loop:]
        loop[:len(tail)] += tail                                     # wrap: the end flows into the start
        return loop


def reverb(x: np.ndarray, t60: float, predelay: float, damp: float) -> np.ndarray:
    """Convolution reverb with a generated stereo hall impulse: high bands die away faster than lows."""
    n = int((t60 * 1.1) * SR)
    t = np.arange(n) / SR
    ir = np.zeros((n, 2))
    for lo, hi, scale in [(40, 400, 1.0), (400, 2000, 0.85), (2000, damp, 0.55), (damp, 16000, 0.25)]:
        for ch in range(2):
            band = signal.lfilter(*signal.butter(2, [lo / (SR / 2), min(hi, 20000) / (SR / 2)], "band"),
                                  rng.standard_normal(n))
            ir[:, ch] += band * np.exp(-6.9 * t / (t60 * scale))
    ir *= np.minimum(1, t / 0.08)[:, None]                          # soft onset (diffuse build-up)
    ir = np.pad(ir, ((int(predelay * SR), 0), (0, 0)))
    ir /= np.sqrt((ir ** 2).sum(0, keepdims=True))
    out = np.stack([signal.oaconvolve(x[:, c], ir[:, c])[:len(x)] for c in range(2)], 1)
    return out * 0.9


def master(x: np.ndarray, lufs: float = -16.0) -> np.ndarray:
    import pyloudnorm as pyln
    loud = pyln.Meter(SR).integrated_loudness(x)
    x = x * 10 ** ((lufs - loud) / 20)
    peak = np.abs(x).max()
    if peak > 0.89:                                                 # gentle soft-knee limiting of rare peaks
        k = 0.89
        over = np.abs(x) > k * 0.8
        x[over] = np.sign(x[over]) * (k * 0.8 + (k * 0.2) * np.tanh((np.abs(x[over]) - k * 0.8) / (k * 0.2)))
    return x


# ================================================================================= the four pieces
def chord_track(mx, bus, inst, chords, t0, bar, bars_each, vel, attack, release, pan_spread=0.5, tone=0.7,
                start_bar=0, end_bar=None, vel_curve=None):
    for i, voicing in enumerate(chords):
        b = start_bar + i * bars_each
        if end_bar is not None and b >= end_bar:
            break
        for j, m in enumerate(voicing):
            pan = (j / max(1, len(voicing) - 1) - 0.5) * 2 * pan_spread
            v = vel * (vel_curve(b) if vel_curve else 1.0)
            if v > 0.02:
                mx.play(bus, inst, m, t0 + b * bar, bars_each * bar, v, pan, attack=attack, release=release,
                        tone=tone)


def savannah() -> np.ndarray:
    """Golden plains: D major pentatonic, 12/8 lilt at 80 bpm, 40 bars = 120 s."""
    bar = 3.0
    p = bar / 12                                                    # triplet-eighth pulse
    mx = Mix(40 * bar)
    prog = [notes("D3 A3 E4 F#4"), notes("D3 G3 B3 E4"), notes("B2 F#3 A3 D4"), notes("A2 E3 A3 D4")]
    roots = notes("D2 G2 B1 A1")
    kal = [notes("D5 F#5 A5 E5 B5"), notes("D5 G5 B5 E5 A5"), notes("B4 D5 F#5 A5 E5"), notes("A4 D5 E5 A5 B5")]
    # Strings and choir: always there, swelling in the middle.
    swell = lambda b: 0.75 + 0.25 * np.sin(np.pi * b / 40)
    chords = [prog[(i // 2) % 4] for i in range(20)]
    chord_track(mx, "pad", "string_ensemble_2", chords, 0, bar, 2, 0.42, 1.6, 2.5, vel_curve=swell)
    chord_track(mx, "pad", "choir_aahs", [[c[1], c[3]] for c in chords], 0, bar, 2, 0.30, 2.5, 3.0,
                vel_curve=lambda b: 0.0 if b < 24 or b >= 32 else 1.0)
    mx.bus("pad", 0.45)
    # Kalimba: interlocking 3-against-2 pattern; a melody line cycles 5 notes over 8 hits so it shifts each bar.
    hits = [0, 2, 3, 5, 6, 8, 9, 11]
    k = 0
    for b in range(40):
        c = (b // 2) % 4
        dyn = 0.55 if b < 8 or b >= 32 else 0.68
        for h in hits:
            m = kal[c][k % 5]
            k += 1
            acc = 1.0 if h in (0, 6) else 0.8
            mx.play("kalimba", "kalimba", m, b * bar + h * p, p * 2, dyn * acc, pan=-0.35 + 0.25 * (h % 3 == 0))
        if 16 <= b < 32:                                            # answering high voice
            for h in (4, 10):
                mx.play("kalimba", "kalimba", kal[c][(b + h) % 5] + 12, b * bar + h * p, p, 0.42, pan=0.45)
    mx.bus("kalimba", 0.35)
    # Marimba bass ostinato and hand drums from bar 8.
    for b in range(8, 36):
        r = roots[(b // 2) % 4] + 12
        for h, mm, v in [(0, r, 0.62), (5, r + 7, 0.45), (8, r + 12, 0.5)]:
            mx.play("marimba", "marimba", mm, b * bar + h * p, p * 3, v * (0.6 if b >= 32 else 1), pan=0.15)
        fade = 0.55 if b < 10 or b >= 32 else 1.0
        for h, kind, v in [(0, "bass", 0.75), (3, "tone", 0.35), (6, "bass", 0.5), (7, "tone", 0.45), (9, "slap", 0.3),
                           (10, "tone", 0.35)]:
            mx.add("drums", hand_drum(kind) * v * fade * 0.5, b * bar + h * p, pan=0.25 if kind != "bass" else 0.0)
        for h in range(12):
            mx.add("shaker", shaker() * (0.5 if h % 3 == 0 else 0.28) * fade * 0.5, b * bar + h * p, pan=-0.5)
    mx.bus("drums", 0.18)
    mx.bus("shaker", 0.15)
    # Wooden flute: a call (bars 16-23) and an answer (24-31).
    phrase = [(16, 0, "A5", 9), (16, 9, "B5", 3), (17, 0, "A5", 3), (17, 3, "F#5", 6), (17, 9, "E5", 3), (18, 0, "D5", 18),
              (20, 0, "F#5", 6), (20, 6, "A5", 6), (21, 0, "E5", 12), (22, 0, "D5", 6), (22, 6, "B4", 6), (23, 0, "A4", 12),
              (24, 0, "D6", 9), (24, 9, "B5", 3), (25, 0, "A5", 12), (26, 0, "F#5", 6), (26, 6, "E5", 6), (27, 0, "F#5", 12),
              (28, 0, "A5", 6), (28, 6, "B5", 6), (29, 0, "A5", 6), (29, 6, "F#5", 6), (30, 0, "E5", 6), (30, 6, "D5", 6),
              (31, 0, "D5", 12)]
    for b, h, n, d in phrase:
        mx.play("flute", "flute", midi(n), b * bar + h * p, d * p * 0.95, 0.5, pan=0.1, attack=0.08, release=0.9)
    mx.bus("flute", 0.5)
    # Bass: soft contrabass roots under everything.
    for b in range(0, 40, 2):
        mx.play("pad", "contrabass", roots[(b // 2) % 4], b * bar, 2 * bar, 0.42, attack=0.6, release=1.5)
    return mx.render({"kalimba": -3, "pad": -6, "marimba": -8, "drums": -9, "shaker": -17, "flute": -4},
                     t60=2.6, predelay=0.03, damp=6500, width=1.1)


def amazon() -> np.ndarray:
    """Canopy: E minor / dorian, 64 bpm with a 16th-note marimba ostinato, 32 bars = 120 s."""
    bar = 3.75
    s = bar / 16
    mx = Mix(32 * bar)
    prog = [notes("E3 B3 D4 F#4 G4"), notes("C3 G3 B3 E4"), notes("G2 D3 B3 E4 A4"), notes("F#2 D3 A3 E4")]
    roots = notes("E2 C2 G1 F#1")
    chords = [prog[(i // 2) % 4] for i in range(16)]
    chord_track(mx, "pad", "pad_2_warm", chords, 0, bar, 2, 0.45, 2.0, 3.0)
    chord_track(mx, "pad", "string_ensemble_2", [c[1:] for c in chords], 0, bar, 2, 0.3, 3.0, 3.0,
                vel_curve=lambda b: 0.0 if b < 8 else 1.0)
    mx.bus("pad", 0.5)
    arps = [notes("E4 G4 B4 D5 F#5 B4"), notes("E4 G4 B4 C5 E5 G4"), notes("D4 G4 A4 B4 D5 E5"), notes("D4 F#4 A4 C#5 E5 A4")]
    pattern = [0, 3, 6, 8, 10, 13]
    for b in range(32):
        c = (b // 2) % 4
        dyn = 0.5 if b < 4 else 0.62 if b < 28 else 0.48
        for k, st in enumerate(pattern):
            mx.play("marimba", "marimba", arps[c][(k + b) % 6], b * bar + st * s, s * 2, dyn * (1 if st in (0, 8) else .8),
                    pan=-0.3 + 0.12 * k)
        if b >= 8 and b % 2:                                          # ghost notes, like water dripping
            for st in (5, 15):
                mx.play("marimba", "marimba", arps[c][(b + st) % 6] + 12, b * bar + st * s, s, 0.3, pan=0.55)
    mx.bus("marimba", 0.35)
    for b in range(8, 30):
        fade = 0.6 if b < 10 or b >= 28 else 1.0
        for st, f, v in [(0, 150, 0.8), (6, 220, 0.45), (10, 180, 0.6), (13, 220, 0.35)]:
            mx.add("drums", log_drum(f) * v * fade * 0.45, b * bar + st * s, pan=0.2 if f > 160 else -0.1)
        if b % 4 == 3:
            mx.add("drums", rainstick(2.8) * 0.25 * fade, b * bar + 8 * s, pan=-0.6)
        for st in range(0, 16, 2):
            mx.add("shaker", shaker(0.07) * (0.4 if st % 4 == 2 else 0.22) * fade * 0.5, b * bar + st * s, pan=0.5)
    mx.bus("drums", 0.25)
    mx.bus("shaker", 0.15)
    for b in range(4, 32, 2):
        mx.play("bass", "fretless_bass", roots[(b // 2) % 4] + 12, b * bar, 2 * bar * 0.9, 0.55, attack=0.05, release=1.0)
    mx.bus("bass", 0.15)
    # Pan flute: breathy long tones over the canopy.
    phrase = [(12, 0, "B4", 6), (12, 6, "D5", 4), (12, 10, "E5", 22), (14, 0, "G5", 8), (14, 8, "F#5", 8), (15, 0, "E5", 16),
              (16, 0, "D5", 8), (16, 8, "E5", 8), (17, 0, "B4", 24), (18, 8, "A4", 8), (19, 0, "B4", 16),
              (20, 0, "E5", 6), (20, 6, "G5", 4), (20, 10, "A5", 22), (22, 0, "B5", 8), (22, 8, "A5", 8), (23, 0, "G5", 8),
              (23, 8, "F#5", 8), (24, 0, "E5", 32), (26, 0, "D5", 8), (26, 8, "E5", 8), (27, 0, "G5", 8), (27, 8, "F#5", 8),
              (28, 0, "E5", 28)]
    for b, st, n, d in phrase:
        mx.play("flute", "pan_flute", midi(n), b * bar + st * s, d * s * 0.95, 0.5, pan=-0.1, attack=0.12, release=1.2)
    mx.bus("flute", 0.55)
    return mx.render({"marimba": -3, "pad": -6, "bass": -10, "drums": -8, "shaker": -17, "flute": -4},
                     t60=3.2, predelay=0.04, damp=5500, width=1.15)


def arctic() -> np.ndarray:
    """Cold and vast: D minor drones and choir, glass bells; no pulse. 8 chords x 16 s = 128 s."""
    seg = 16.0
    mx = Mix(8 * seg)
    prog = [notes("D3 A3 E4 F4"), notes("Bb2 F3 C4 D4"), notes("G2 D3 Bb3 A4"), notes("A2 E3 A3 D4"),
            notes("D3 A3 C4 F4"), notes("Bb2 F3 A3 D4"), notes("C3 G3 C4 D4"), notes("A2 E3 A3 E4")]
    for i, ch in enumerate(prog):
        t = i * seg
        for j, m in enumerate(ch):
            pan = (j / 3 - 0.5) * 1.2
            mx.play("strings", "string_ensemble_2", m, t, seg + 2, 0.42, pan, attack=5.0, release=7.0, tone=0.55)
            mx.play("choir", "choir_aahs", m + 12 if j == 3 else m, t + 1.0, seg + 1, 0.30, -pan, attack=6.0,
                    release=7.0, tone=0.5)
        mx.play("glass", "pad_5_bowed", ch[-1] + 12, t + 3, seg - 2, 0.28, 0.3, attack=5.0, release=7.0, tone=0.6)
    # Deep drone: open fifth that never stops (two overlapping layers so it is seamless).
    for t in np.arange(0, 8 * seg, 32.0):
        for m, v in ((midi("D2"), 0.45), (midi("A2"), 0.3)):
            mx.play("drone", "cello", m, t, 34, v, 0.0, attack=6.0, release=8.0, tone=0.45)
        mx.play("drone", "contrabass", midi("D1"), t, 34, 0.5, 0.0, attack=8.0, release=8.0, tone=0.4)
    # Ice: sparse bells from D minor add9, each followed by a soft echo.
    scale = notes("D5 E5 F5 A5 C6 D6 E6 F6 A6")
    t = 2.0
    while t < 8 * seg - 1:
        inst = rng.choice(["celesta", "glockenspiel", "music_box"], p=[0.5, 0.25, 0.25])
        m = int(rng.choice(scale))
        pan = float(rng.uniform(-0.8, 0.8))
        v = float(rng.uniform(0.25, 0.42))
        mx.play("ice", inst, m, t, 1.5, v, pan, release=3.0)
        mx.play("ice", inst, m, t + 0.62, 1.0, v * 0.35, -pan, release=3.0)
        t += float(rng.uniform(2.5, 7.0))
    # A few low piano notes, very far away.
    for t, n in [(8.0, "D2"), (40.0, "A1"), (72.0, "D2"), (104.0, "F2")]:
        mx.play("piano", "acoustic_grand_piano", midi(n), t, 6.0, 0.35, -0.2, release=4.0, tone=0.5)
    mx.bus("strings", 0.5)
    mx.bus("choir", 0.6)
    mx.bus("glass", 0.6)
    mx.bus("drone", 0.3)
    mx.bus("ice", 0.85)
    mx.bus("piano", 0.8)
    return mx.render({"strings": -3, "choir": -7, "glass": -9, "drone": -6, "ice": -8, "piano": -11},
                     t60=6.5, predelay=0.06, damp=4500, width=1.25, lowpass=9000)


def reef() -> np.ndarray:
    """Blue drift: F lydian, 64 bpm, electric piano + harp + vibraphone, 32 bars = 120 s, softly filtered."""
    bar = 3.75
    e = bar / 8
    mx = Mix(32 * bar)
    prog = [notes("F3 C4 E4 G4 A4"), notes("F3 B3 D4 G4"), notes("E3 B3 D4 G4"), notes("A2 G3 B3 C4 E4")]
    roots = notes("F2 G2 E2 A1")
    for b in range(32):
        ch = prog[(b // 2) % 4]
        for beat in ((0.0, 0.5), (5.0, 0.36)) if b % 2 == 0 else ((3.0, 0.4), (6.0, 0.3)):
            for j, m in enumerate(ch):
                mx.play("ep", "electric_piano_1", m, b * bar + beat[0] * e + j * 0.028, e * 3, beat[1],
                        pan=-0.25 + 0.12 * j, release=2.0, tone=0.65)
    mx.bus("ep", 0.4)
    chords = [prog[(i // 2) % 4] for i in range(16)]
    chord_track(mx, "pad", "pad_7_halo", chords, 0, bar, 2, 0.38, 2.5, 3.0, tone=0.55)
    chord_track(mx, "pad", "voice_oohs", [c[-2:] for c in chords], 0, bar, 2, 0.28, 3.0, 3.0, tone=0.5,
                vel_curve=lambda b: 0.0 if b < 8 or b >= 28 else 1.0)
    mx.bus("pad", 0.55)
    for b in range(0, 32, 2):                                       # rising harp arpeggio every two bars
        ch = prog[(b // 2) % 4]
        line = sorted({m + 12 * o for o in (0, 1, 2) for m in ch[1:] if m + 12 * o <= midi("C7")})[:9]
        for k, m in enumerate(line):
            mx.play("harp", "orchestral_harp", m, b * bar + 4 * e + k * e / 2, 2.0, 0.42 - 0.02 * k, pan=0.5 - 0.1 * k,
                    release=2.5)
    mx.bus("harp", 0.5)
    for b in range(0, 32, 2):
        mx.play("bass", "fretless_bass", roots[(b // 2) % 4] + 12, b * bar, bar * 1.9, 0.5, attack=0.08, release=1.2,
                tone=0.6)
    mx.bus("bass", 0.15)
    phrase = [(8, 0, "C6", 4), (8, 4, "A5", 4), (9, 0, "G5", 8), (10, 0, "B5", 3), (10, 3, "A5", 3), (10, 6, "G5", 2),
              (11, 0, "E5", 8), (12, 0, "D5", 4), (12, 4, "E5", 4), (13, 0, "G5", 8), (14, 0, "A5", 6), (15, 0, "E5", 8),
              (16, 0, "C6", 4), (16, 4, "D6", 4), (17, 0, "E6", 8), (18, 0, "D6", 3), (18, 3, "B5", 3), (18, 6, "G5", 2),
              (19, 0, "A5", 8), (20, 0, "G5", 4), (20, 4, "E5", 4), (21, 0, "D5", 8), (22, 0, "E5", 6), (23, 0, "C5", 8)]
    for b, st, n, d in phrase:
        mx.play("vib", "vibraphone", midi(n), b * bar + st * e, d * e, 0.45, pan=0.2, release=2.5)
    mx.bus("vib", 0.6)
    return mx.render({"ep": -4, "pad": -7, "harp": -6, "bass": -10, "vib": -5},
                     t60=4.5, predelay=0.05, damp=4000, width=1.3, lowpass=6500)


PIECES = {"savannah": ("plains", savannah), "amazon": ("forest", amazon), "arctic": ("ice", arctic),
          "reef": ("deep", reef)}


def write_ogg(path: Path, x: np.ndarray) -> None:
    import soundfile as sf
    wav = path.with_suffix(".wav")
    sf.write(wav, np.clip(x, -1, 1).astype(np.float32), SR, subtype="PCM_16")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "libvorbis", "-q:a", "5", str(path)],
                   check=True)
    wav.unlink()


def main() -> int:
    want = set(sys.argv[1:]) or set(PIECES)
    for eco, (key, fn) in PIECES.items():
        if eco in want or key in want:
            x = master(fn())
            write_ogg(OUT / f"{key}.ogg", x)
            print(f"wrote assets/audio/music/{key}.ogg  ({len(x) / SR:.1f} s, {eco})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
