"""Synthesise EARTH EXPLORE's original soundscapes, music beds and UI sounds.

Everything is generated from scratch with NumPy/SciPy (noise, oscillators and
filters), so the project ships with audio that is 100% original and licence-free.

    python tools/generate_audio.py            # writes assets/audio/**.ogg

Requires: numpy, scipy, and an ``ffmpeg`` binary on PATH for OGG encoding
(falls back to WAV if ffmpeg is missing).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "audio"
SR = 32000
rng = np.random.default_rng(2026)


# ----------------------------------------------------------------- building blocks
def t_axis(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * SR)) / SR


def white(n: int) -> np.ndarray:
    return rng.standard_normal(n)


def pink(n: int) -> np.ndarray:
    """Approximate pink noise via spectral shaping."""
    spec = np.fft.rfft(white(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    f[0] = 1
    spec /= np.sqrt(f)
    out = np.fft.irfft(spec, n)
    return out / (np.abs(out).max() + 1e-9)


def brown(n: int) -> np.ndarray:
    out = np.cumsum(white(n))
    out = signal.filtfilt(*signal.butter(1, 20 / (SR / 2), "high"), out)
    return out / (np.abs(out).max() + 1e-9)


def bandpass(x, lo, hi, order=2):
    b, a = signal.butter(order, [lo / (SR / 2), hi / (SR / 2)], "band")
    return signal.lfilter(b, a, x)


def lowpass(x, hz, order=2):
    b, a = signal.butter(order, hz / (SR / 2), "low")
    return signal.lfilter(b, a, x)


def highpass(x, hz, order=2):
    b, a = signal.butter(order, hz / (SR / 2), "high")
    return signal.lfilter(b, a, x)


def slow_lfo(n: int, rate: float, depth: float = 1.0, seed_phase: float | None = None) -> np.ndarray:
    """Smooth random modulation (sum of slow sines), values roughly in [-1, 1]."""
    t = np.arange(n) / SR
    phase = rng.uniform(0, 6.28) if seed_phase is None else seed_phase
    v = (np.sin(2 * np.pi * rate * t + phase) * 0.6
         + np.sin(2 * np.pi * rate * 2.37 * t + phase * 1.7) * 0.3
         + np.sin(2 * np.pi * rate * 0.41 * t + phase * 0.3) * 0.4)
    return depth * v / 1.3


def envelope(n: int, attack: float, release: float) -> np.ndarray:
    a = max(1, int(attack * SR))
    r = max(1, int(release * SR))
    env = np.ones(n)
    env[:a] = np.linspace(0, 1, a) if a < n else np.linspace(0, 1, n)[:a]
    if r < n:
        env[-r:] *= np.linspace(1, 0, r) ** 2
    return env


def place(buf: np.ndarray, snd: np.ndarray, start: int, pan: float = 0.0, gain: float = 1.0) -> None:
    """Mix a mono sound into a stereo buffer (wrapping around for loops)."""
    n = len(snd)
    idx = (np.arange(n) + start) % buf.shape[0]
    left = np.sqrt(0.5 * (1 - pan))
    right = np.sqrt(0.5 * (1 + pan))
    np.add.at(buf[:, 0], idx, snd * gain * left)
    np.add.at(buf[:, 1], idx, snd * gain * right)


def stereo(mono_l, mono_r=None):
    if mono_r is None:
        mono_r = np.roll(mono_l, int(0.013 * SR))
    return np.stack([mono_l, mono_r], axis=1)


def reverb(x: np.ndarray, decay: float = 0.5, mix: float = 0.25) -> np.ndarray:
    """Cheap stereo reverb: a handful of decaying, filtered delay taps."""
    out = x.copy()
    for i, ms in enumerate([37, 53, 71, 97, 131, 173, 227, 293]):
        d = int(ms * SR / 1000)
        g = decay ** (i + 1)
        tap = np.roll(x, d, axis=0) * g
        tap[:, i % 2] *= 0.8
        out += lowpass(tap, 5000) * mix
    return out


def seamless(x: np.ndarray, fade: float = 2.0) -> np.ndarray:
    """Make a buffer loop seamlessly by cross-fading its tail into its head."""
    f = int(fade * SR)
    head, tail = x[:f].copy(), x[-f:].copy()
    ramp = np.linspace(0, 1, f)[:, None]
    x = x[:-f].copy()
    x[:f] = head * ramp + tail * (1 - ramp)
    return x


def normalise(x: np.ndarray, peak: float = 0.85) -> np.ndarray:
    m = np.abs(x).max()
    return x * (peak / m) if m > 0 else x


# ------------------------------------------------------------------- creatures
def chirp(dur, f0, f1, harm=(1.0, 0.3), vib=0.0, vib_rate=30.0):
    t = t_axis(dur)
    f = np.linspace(f0, f1, len(t)) * (1 + vib * np.sin(2 * np.pi * vib_rate * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    s = sum(a * np.sin(ph * (k + 1)) for k, a in enumerate(harm))
    return s * np.sin(np.pi * np.linspace(0, 1, len(t))) ** 1.5


def songbird():
    """A short phrase of 3-7 notes with random contour."""
    notes = []
    base = rng.uniform(2200, 4200)
    for _ in range(rng.integers(3, 8)):
        d = rng.uniform(0.05, 0.16)
        f0 = base * rng.uniform(0.8, 1.25)
        notes.append(chirp(d, f0, f0 * rng.uniform(0.7, 1.4), vib=rng.uniform(0, 0.04)))
        notes.append(np.zeros(int(rng.uniform(0.02, 0.09) * SR)))
    return np.concatenate(notes)


def whistle_call():
    """Slow, descending tinamou-like whistle (rainforest dusk)."""
    out = []
    f = rng.uniform(1300, 1700)
    for _ in range(rng.integers(2, 5)):
        out.append(chirp(0.45, f, f * 0.94, harm=(1.0, 0.05)) * 0.8)
        out.append(np.zeros(int(0.35 * SR)))
        f *= 0.93
    return np.concatenate(out)


def squawk(dur=0.35, f=900):
    t = t_axis(dur)
    carrier = signal.sawtooth(2 * np.pi * f * (1 - 0.2 * t / dur) * t)
    noise = bandpass(white(len(t)), 600, 3500)
    s = bandpass(carrier * 0.6 + noise * 0.4, 500, 4000)
    return s * envelope(len(t), 0.02, 0.12) * 0.5


def cicada(seconds, freq=5200, pulse=45):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    s = bandpass(white(n), freq * 0.85, freq * 1.15, order=3)
    am = 0.5 + 0.5 * np.sin(2 * np.pi * pulse * t)
    swell = 0.5 + 0.5 * np.sin(2 * np.pi * t / seconds * 2 + 1)
    return s * am * swell


def crickets(seconds, freq=4400):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t)
    gate = (np.sin(2 * np.pi * 28 * t) > 0.2) * (np.sin(2 * np.pi * 1.3 * t) > -0.2)
    return lowpass(tone * gate, 6000) * 0.5


def howl():
    """Distant wolf howl: a slow rise and fall with vibrato."""
    dur = rng.uniform(2.5, 3.8)
    t = t_axis(dur)
    contour = 420 + 260 * np.sin(np.pi * np.clip(t / dur * 1.2, 0, 1)) ** 0.7
    f = contour * (1 + 0.012 * np.sin(2 * np.pi * 5.5 * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    s = np.sin(ph) + 0.25 * np.sin(2 * ph) + 0.08 * np.sin(3 * ph)
    return lowpass(s * envelope(len(t), 0.5, 1.2), 1800) * 0.4


def roar():
    """Very distant lion grunting roar (low, rumbly, mostly felt)."""
    dur = 1.8
    t = t_axis(dur)
    f = 110 * (1 - 0.35 * t / dur)
    ph = 2 * np.pi * np.cumsum(f) / SR
    s = signal.sawtooth(ph) * 0.6 + bandpass(white(len(t)), 80, 500) * 0.6
    return lowpass(s * envelope(len(t), 0.15, 0.9), 400) * 0.6


def droplet():
    d = 0.06
    t = t_axis(d)
    f = rng.uniform(1800, 4200)
    return np.sin(2 * np.pi * f * t * (1 + 2 * t)) * np.exp(-t * 90)


def bubble():
    d = rng.uniform(0.05, 0.16)
    t = t_axis(d)
    f0 = rng.uniform(350, 1100)
    f = f0 * (1 + 3.5 * t / d)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 28) * 0.6


def snap():
    """Snapping shrimp: the signature crackle of a living reef."""
    n = int(0.004 * SR)
    return highpass(white(n), 2000) * np.exp(-np.linspace(0, 8, n))


def ice_creak():
    dur = rng.uniform(0.4, 1.2)
    t = t_axis(dur)
    pulses = (np.sin(2 * np.pi * rng.uniform(25, 60) * t) > 0.92).astype(float)
    s = signal.lfilter([1], [1, -1.6 * np.cos(2 * np.pi * rng.uniform(150, 400) / SR), 0.8], pulses)
    return lowpass(s, 1500) * envelope(len(t), 0.05, 0.3) * 0.3


# ---------------------------------------------------------------- soundscapes
def scatter(buf, maker, count, gain=(0.3, 0.8), pan=(-0.9, 0.9), lp=None):
    for _ in range(count):
        snd = maker()
        if lp:
            snd = lowpass(snd, lp)
        place(buf, snd, int(rng.uniform(0, buf.shape[0])), rng.uniform(*pan), rng.uniform(*gain))


def amazon(seconds=48):
    n = int(seconds * SR)
    buf = np.zeros((n, 2))
    # Rain on leaves: highpassed noise with a slow intensity swell.
    rain = highpass(pink(n), 900) * (0.55 + 0.25 * slow_lfo(n, 0.03))
    buf += stereo(rain * 0.22, np.roll(rain, 4000) * 0.22)
    scatter(buf, droplet, 900, gain=(0.02, 0.09))
    # River: low bubbling band.
    river = bandpass(brown(n), 120, 900) * (0.8 + 0.2 * slow_lfo(n, 0.11))
    buf += stereo(river * 0.25)
    # Insects.
    buf += stereo(cicada(seconds, 5600) * 0.035, cicada(seconds, 6100) * 0.03)
    buf += stereo(crickets(seconds, 4300) * 0.03)
    # Wind in the canopy.
    wind = bandpass(pink(n), 200, 1400) * (0.5 + 0.5 * slow_lfo(n, 0.05))
    buf += stereo(wind * 0.08)
    # Birds.
    scatter(buf, songbird, 22, gain=(0.04, 0.14), lp=7000)
    scatter(buf, whistle_call, 4, gain=(0.05, 0.10))
    scatter(buf, lambda: squawk(rng.uniform(0.25, 0.45), rng.uniform(700, 1100)), 6, gain=(0.03, 0.08))
    return buf


def savannah(seconds=48):
    n = int(seconds * SR)
    buf = np.zeros((n, 2))
    gust = 0.7 + 0.3 * slow_lfo(n, 0.07)
    grass = bandpass(pink(n), 400, 3800) * gust
    buf += stereo(grass * 0.16, np.roll(grass, 9000) * 0.16)
    low = lowpass(brown(n), 250) * (0.6 + 0.4 * slow_lfo(n, 0.04))
    buf += stereo(low * 0.18)
    buf += stereo(crickets(seconds, 3900) * 0.025)
    scatter(buf, songbird, 12, gain=(0.03, 0.09), lp=6000)
    scatter(buf, lambda: chirp(0.18, 1400, 900, harm=(1, .4, .2)), 10, gain=(0.03, 0.06))  # hornbill-ish
    scatter(buf, roar, 2, gain=(0.18, 0.25), pan=(-0.6, 0.6))
    return buf


def arctic(seconds=48):
    n = int(seconds * SR)
    buf = np.zeros((n, 2))
    # Howling wind: resonant bands sweeping slowly.
    for lo, hi, g in [(250, 700, 0.25), (500, 1400, 0.16), (80, 300, 0.25)]:
        sweep = 1 + 0.35 * slow_lfo(n, 0.06)
        w = bandpass(pink(n), lo, hi, order=3) * (0.4 + 0.6 * (0.5 + 0.5 * slow_lfo(n, 0.09)))
        buf += stereo(w * g * sweep, np.roll(w, 15000) * g)
    # Blowing snow hiss.
    hiss = highpass(white(n), 4000) * (0.3 + 0.7 * (0.5 + 0.5 * slow_lfo(n, 0.12)))
    buf += stereo(hiss * 0.02)
    scatter(buf, ice_creak, 10, gain=(0.15, 0.35))
    scatter(buf, howl, 2, gain=(0.08, 0.12), pan=(-0.7, 0.7))
    return buf


def reef(seconds=48):
    n = int(seconds * SR)
    buf = np.zeros((n, 2))
    # Muffled ocean rumble and surge.
    surge = lowpass(brown(n), 300) * (0.6 + 0.4 * np.sin(2 * np.pi * t_axis(seconds) / 8.0))
    buf += stereo(surge * 0.35, np.roll(surge, 6000) * 0.35)
    body = lowpass(pink(n), 900) * 0.12
    buf += stereo(body)
    scatter(buf, snap, 2600, gain=(0.03, 0.16))          # snapping shrimp
    scatter(buf, bubble, 140, gain=(0.05, 0.2))
    # Occasional fish grunts.
    scatter(buf, lambda: lowpass(signal.sawtooth(2 * np.pi * 95 * t_axis(0.22)) * envelope(int(0.22 * SR), .02, .1), 500),
            8, gain=(0.05, 0.1))
    return buf


# ---------------------------------------------------------------------- music
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}


def freq(name: str, octave: int) -> float:
    return 440.0 * 2 ** ((NOTE[name] - 9) / 12 + (octave - 4))


def pad_voice(f, dur, bright=0.35):
    t = t_axis(dur)
    s = np.zeros_like(t)
    for detune in (-0.25, 0.0, 0.27):
        ff = f * 2 ** (detune / 12 / 4)
        ph = 2 * np.pi * ff * t + rng.uniform(0, 6.28)
        s += np.sin(ph) + bright * 0.4 * np.sin(2 * ph) + bright * 0.15 * np.sin(3 * ph)
    return s / 3


def bell(f, dur=4.0):
    t = t_axis(dur)
    s = sum(a * np.sin(2 * np.pi * f * r * t) * np.exp(-t * d)
            for a, r, d in [(1, 1, 1.2), (0.4, 2.76, 2.0), (0.2, 5.4, 3.5), (0.1, 8.9, 5)])
    return s * envelope(len(t), 0.005, 1.0)


def music(chords, seconds=64, bpm_chord=8.0, bells=None, bright=0.3, low_cut=60, lp_hz=2600):
    n = int(seconds * SR)
    buf = np.zeros((n, 2))
    pos = 0
    i = 0
    while pos < n:
        chord = chords[i % len(chords)]
        dur = bpm_chord
        seg = np.zeros(int(dur * SR) + int(4 * SR))
        for name, octv in chord:
            v = pad_voice(freq(name, octv), len(seg) / SR, bright)
            seg += v * envelope(len(seg), 2.5, 4.0) * 0.18
        place(buf, seg, pos, pan=rng.uniform(-0.2, 0.2))
        pos += int(dur * SR)
        i += 1
    if bells:
        for _ in range(int(seconds / 3.5)):
            name, octv = bells[rng.integers(0, len(bells))]
            place(buf, bell(freq(name, octv)) * 0.05, int(rng.uniform(0, n)), rng.uniform(-0.7, 0.7))
    buf = highpass(lowpass(buf.T, lp_hz).T.T, low_cut).T if False else buf
    buf[:, 0] = highpass(lowpass(buf[:, 0], lp_hz), low_cut)
    buf[:, 1] = highpass(lowpass(buf[:, 1], lp_hz), low_cut)
    # Gentle breathing movement.
    buf *= (0.85 + 0.15 * slow_lfo(n, 0.05))[:, None]
    return reverb(buf, 0.55, 0.35)


TRACKS = {
    # Globe: suspended, spacious (C lydian colours).
    "orbit": dict(chords=[[("C", 3), ("G", 3), ("D", 4), ("E", 4)], [("A", 2), ("E", 3), ("B", 3), ("C", 4)],
                          [("F", 2), ("C", 3), ("G", 3), ("A", 3)], [("G", 2), ("D", 3), ("A", 3), ("B", 3)]],
                  bells=[("E", 5), ("G", 5), ("B", 5), ("D", 6)], bright=0.25),
    # Amazon: warm D dorian.
    "forest": dict(chords=[[("D", 3), ("A", 3), ("C", 4), ("F", 4)], [("G", 2), ("D", 3), ("B", 3), ("E", 4)],
                           [("C", 3), ("G", 3), ("D", 4), ("E", 4)], [("A", 2), ("E", 3), ("C", 4), ("G", 4)]],
                   bells=[("A", 5), ("D", 5), ("F", 5)], bright=0.35),
    # Savannah: open fifths, golden A major.
    "plains": dict(chords=[[("A", 2), ("E", 3), ("C#", 4), ("E", 4)], [("F#", 2), ("C#", 3), ("A", 3), ("E", 4)],
                           [("D", 2), ("A", 2), ("F#", 3), ("A", 3)], [("E", 2), ("B", 2), ("G#", 3), ("B", 3)]],
                   bells=[("E", 5), ("A", 5), ("C#", 6)], bright=0.4, lp_hz=3200),
    # Arctic: sparse, cold E minor with high bells.
    "ice": dict(chords=[[("E", 2), ("B", 2), ("G", 3), ("B", 3)], [("C", 2), ("G", 2), ("E", 3), ("B", 3)],
                        [("A", 1), ("E", 2), ("C", 3), ("B", 3)], [("B", 1), ("F#", 2), ("D", 3), ("A", 3)]],
                bells=[("B", 5), ("E", 6), ("F#", 6)], bright=0.15, bpm_chord=10.0),
    # Reef: deep, slow F lydian.
    "deep": dict(chords=[[("F", 2), ("C", 3), ("A", 3), ("B", 3)], [("D", 2), ("A", 2), ("F", 3), ("E", 4)],
                         [("A#", 1), ("F", 2), ("D", 3), ("A", 3)], [("C", 2), ("G", 2), ("E", 3), ("G", 3)]],
                 bells=[("C", 6), ("E", 6), ("A", 5)], bright=0.2, bpm_chord=10.0, lp_hz=1800),
}


# -------------------------------------------------------------------- UI sfx
def ui_click():
    t = t_axis(0.09)
    s = np.sin(2 * np.pi * 1800 * t) * np.exp(-t * 70) * 0.5 + bandpass(white(len(t)), 2000, 6000) * np.exp(-t * 200) * 0.2
    return stereo(s)


def ui_hover():
    t = t_axis(0.07)
    return stereo(np.sin(2 * np.pi * 2600 * t) * np.exp(-t * 90) * 0.18)


def ui_whoosh():
    n = int(1.4 * SR)
    t = np.arange(n) / SR
    noise = pink(n)
    out = np.zeros(n)
    centers = 300 + 3200 * np.sin(np.pi * t / 1.4) ** 2
    for k in range(0, n, 1024):
        seg = noise[k:k + 1024]
        c = centers[min(k + 512, n - 1)]
        out[k:k + 1024] = bandpass(seg, max(80, c * 0.6), min(SR / 2 - 100, c * 1.4))[:len(seg)]
    out = lowpass(out, 5000) * np.sin(np.pi * t / 1.4) ** 2
    return reverb(stereo(out * 0.6), 0.5, 0.3)


def ui_select():
    s = bell(freq("E", 5), 1.6) * 0.35 + bell(freq("B", 5), 1.6) * 0.2
    return reverb(stereo(s), 0.5, 0.3)


# --------------------------------------------------------------------- output
def write(path: Path, data: np.ndarray, loop: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if loop:
        data = seamless(data)
    data = normalise(data, 0.8)
    pcm = (np.clip(data, -1, 1) * 32767).astype(np.int16)
    wav_path = path.with_suffix(".wav")
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path), "-c:a", "libvorbis",
                        "-q:a", "4", str(path.with_suffix(".ogg"))], check=True)
        wav_path.unlink()
        print("wrote", path.with_suffix(".ogg").relative_to(ROOT))
    else:
        print("wrote", wav_path.relative_to(ROOT), "(ffmpeg not found - kept WAV)")


def main() -> int:
    only = set(sys.argv[1:])

    def want(name):
        return not only or name in only

    for name, fn in [("amazon", amazon), ("savannah", savannah), ("arctic", arctic), ("reef", reef)]:
        if want(name):
            write(OUT / "ambient" / f"{name}.ogg", fn(), loop=True)
    for name, spec in TRACKS.items():
        if want(name):
            write(OUT / "music" / f"{name}.ogg", music(**spec), loop=True)
    if want("ui"):
        write(OUT / "sfx" / "whoosh.ogg", ui_whoosh())
        write(OUT / "sfx" / "select.ogg", ui_select())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
