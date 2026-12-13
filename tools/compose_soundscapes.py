"""Synthesise EARTH EXPLORE's four environmental soundscapes (the "ambience" layer).

Everything is generated from scratch with NumPy/SciPy - no recordings - so the files are original and
licence-free. Each soundscape is a 90 s seamless loop at 44.1 kHz stereo:

* continuous beds (wind, insects, water) are made *circularly* (shaped in the frequency domain, slow
  modulations with a whole number of cycles per loop), so they have no seam at all;
* animal calls are placed at a position (pan) and a distance (quieter, duller and more reverberant
  further away), and anything ringing past the end of the loop is wrapped back to its start.

What is in each one (chosen from what the references contain, not added indiscriminately):

* amazon   - dense birdsong (a piha-like whistle, tinamou tremolo, wren trills, an accelerating antbird,
             distant parrots), cicada waves, crickets, tree frogs, canopy drips, humid air
* savannah - wind through grass, crickets and a distant cicada, doves, hornbill, lark, a far-off lion
             roaring sequence and one distant elephant trumpet
* arctic   - layered wind with gusts and blowing snow, distant sea-ice booms and creaks, one wolf howl,
             a raven
* reef     - underwater rumble and surge, distant snapping shrimp, parrotfish crunching coral, fish
             grunts and pops, a few bubble streams, distant humpback whale song

    python tools/compose_soundscapes.py [amazon savannah arctic reef]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compose_music import reverb, write_ogg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "audio" / "ambient"
SR = 44100
LOOP = 90.0
N = int(LOOP * SR)
TAIL = int(8 * SR)
rng = np.random.default_rng(1854)


# ------------------------------------------------------------------- circular (seamless) beds
def _resp(f, lo=None, hi=None, order=2):
    h = np.ones_like(f)
    if lo:
        h /= np.sqrt(1 + (lo / np.maximum(f, 1e-3)) ** (2 * order))
    if hi:
        h /= np.sqrt(1 + (f / hi) ** (2 * order))
    return h


def noise(lo=None, hi=None, order=2, colour=0.0, n=N):
    """Periodic filtered noise (period = the loop). colour: 0 white, 1 pink, 2 brown."""
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec *= _resp(f, lo, hi, order) / np.maximum(f, 20) ** (colour / 2)
    x = np.fft.irfft(spec, n)
    return x / (x.std() + 1e-12)


def lfo(cycles: float, phase=None, n=N):
    """Smooth periodic modulation in [-1, 1] with whole numbers of cycles per loop (so it loops)."""
    t = np.arange(n) / n
    ph = rng.uniform(0, 2 * np.pi) if phase is None else phase
    c = max(1, round(cycles))
    v = 0.6 * np.sin(2 * np.pi * c * t + ph) + 0.3 * np.sin(2 * np.pi * (2 * c + 1) * t + 1.7 * ph) \
        + 0.4 * np.sin(2 * np.pi * max(1, c // 2) * t + 0.3 * ph)
    return v / 1.3


def st(l, r=None):
    return np.stack([l, l if r is None else r], 1)


# ------------------------------------------------------------------------- event placement
class Scape:
    """Sound sources grouped by kind; each group is mixed to a measured level (see ``render``)."""

    def __init__(self):
        self.beds: dict[str, np.ndarray] = {}
        self.events: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    def bed(self, group, x):
        if group not in self.beds:
            self.beds[group] = np.zeros((N, 2), np.float32)
        self.beds[group] += x if x.ndim == 2 else st(x)

    def place(self, group, snd, t, pan=0.0, dist=1.0, room=0.3):
        """A mono call at time t (s), pan -1..1, distance (1 = close): further = quieter, duller, wetter."""
        if group not in self.events:
            self.events[group] = (np.zeros((N + TAIL, 2), np.float32), np.zeros((N + TAIL, 2), np.float32))
        near, far = self.events[group]
        if snd.ndim == 2:
            snd = snd.mean(1)
        g = 1.0 / max(1.0, dist)
        lp = max(900.0, 16000.0 / (1 + 0.12 * (dist - 1)))
        if lp < 15000:
            snd = signal.lfilter(*signal.butter(2, lp / (SR / 2)), snd)
        i = int(t * SR) % N
        snd = snd[: N + TAIL - i]
        lg, rg = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        dry = 1.0 / (1 + 0.15 * dist)
        for buf, amt in ((near, dry), (far, 1 - dry * (1 - room))):
            buf[i:i + len(snd), 0] += snd * g * lg * amt
            buf[i:i + len(snd), 1] += snd * g * rg * amt

    def render(self, levels: dict, t60=1.2, predelay=0.02, damp=5000, wet=0.5, lowpass=None):
        """``levels``: each group's loudness while it sounds, in dB relative to the others."""
        import pyloudnorm as pyln
        meter = pyln.Meter(SR)

        def trim(group, x):
            loud = meter.integrated_loudness(x.astype(np.float64))
            if not np.isfinite(loud):
                return 1.0
            return 10 ** ((-20.0 + levels[group] - loud) / 20)

        bed = np.zeros((N, 2))
        for k, x in self.beds.items():
            bed += x * trim(k, x)
        near = np.zeros((N + TAIL, 2))
        far = np.zeros((N + TAIL, 2))
        for k, (a, b) in self.events.items():
            g = trim(k, a + b)
            near += a * g
            far += b * g
        ev = near + reverb(far, t60, predelay, damp) * wet
        if lowpass:
            ev = signal.lfilter(*signal.butter(2, lowpass / (SR / 2)), ev, axis=0)
        out = bed + ev[:N]
        out[:TAIL] += ev[N:]
        return out


def times(count, jitter=0.35, start=None):
    """``count`` event times spread over the loop (regular-ish, never bunched up)."""
    base = (np.arange(count) + rng.uniform(0, 1)) * LOOP / count
    return np.sort((base + rng.uniform(-jitter, jitter, count) * LOOP / count) % LOOP)


# ----------------------------------------------------------------------------------- voices
def tone(f, amp, harm=(1.0,), noise_amt=0.0, bw=0.15):
    """A whistle/voice following a per-sample frequency contour ``f`` and amplitude contour ``amp``."""
    ph = 2 * np.pi * np.cumsum(f) / SR
    s = sum(a * np.sin(ph * (k + 1)) for k, a in enumerate(harm))
    if noise_amt:
        nz = rng.standard_normal(len(f))
        s = s + noise_amt * nz * (np.abs(np.sin(ph)) ** 2)
    return s * amp


def seg(d):
    return np.linspace(0, 1, max(2, int(d * SR)))


def env(n, a=0.1, r=0.3, shape=1.0):
    u = np.linspace(0, 1, n)
    e = np.minimum(1, u / max(a, 1e-3)) * np.minimum(1, (1 - u) / max(r, 1e-3))
    return np.clip(e, 0, 1) ** shape


def syllable(d, f0, f1, curve=1.0, vib=0.0, vib_hz=40, harm=(1.0, 0.12), a=0.15, r=0.35):
    u = seg(d)
    f = f0 + (f1 - f0) * u ** curve
    if vib:
        f = f * (1 + vib * np.sin(2 * np.pi * vib_hz * u * d))
    return tone(f, env(len(u), a, r), harm)


def gap(d):
    return np.zeros(int(d * SR))


def cat(*parts):
    return np.concatenate(parts)


# ---- rainforest
def piha():
    """Loud ringing whistle of the Amazon canopy: two up-slurs, then a soaring 'whee-oo'."""
    return cat(syllable(0.22, 1300, 2500, 0.7), gap(0.18), syllable(0.22, 1350, 2550, 0.7), gap(0.22),
               syllable(0.28, 1500, 4300, 1.6, a=0.3, r=0.05), syllable(0.32, 4300, 2100, 0.6, a=0.02, r=0.5)) * 0.9


def tinamou():
    out = []
    f = rng.uniform(1250, 1500)
    for _ in range(rng.integers(3, 6)):
        out += [syllable(0.5, f, f * 0.95, vib=0.02, vib_hz=7, harm=(1.0, 0.04), a=0.3, r=0.4), gap(0.45)]
        f *= 0.95
    return cat(*out) * 0.7


def wren():
    out, f = [], rng.uniform(2500, 3500)
    for _ in range(rng.integers(10, 18)):
        d = rng.uniform(0.04, 0.09)
        f0 = f * rng.uniform(0.75, 1.35)
        out += [syllable(d, f0, f0 * rng.uniform(0.6, 1.6), rng.uniform(0.5, 2)), gap(rng.uniform(0.01, 0.04))]
    return cat(*out) * 0.55


def antbird():
    """Accelerating, descending series of 'pew' notes."""
    out, gapd, f = [], 0.22, 2600.0
    for _ in range(rng.integers(9, 14)):
        out += [syllable(0.06, f * 1.05, f * 0.9), gap(gapd)]
        gapd *= 0.84
        f *= 0.965
    return cat(*out) * 0.6


def parrot():
    """Harsh distant squawk (pairs fly over together)."""
    d = rng.uniform(0.25, 0.4)
    u = seg(d)
    f0 = rng.uniform(700, 1000) * (1 + 0.25 * np.sin(np.pi * u))
    s = tone(f0, env(len(u), 0.08, 0.3), harm=(1, .8, .6, .5, .35, .25), noise_amt=0.5)
    return signal.lfilter(*signal.butter(2, [600 / (SR / 2), 5000 / (SR / 2)], "band"), s) * 0.5


def cicada_wave(seconds, freq, pulse):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    s = signal.lfilter(*signal.butter(3, [freq * 0.85 / (SR / 2), freq * 1.18 / (SR / 2)], "band"),
                       rng.standard_normal(n))
    am = 0.55 + 0.45 * np.sin(2 * np.pi * pulse * t)
    swell = np.sin(np.pi * np.linspace(0, 1, n)) ** 1.5
    return s * am * swell * 0.25


def cricket(seconds, f=4500, rate=1.6, pulses=3, pr=32):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    cycle = (t * rate) % 1.0
    gate = (cycle < pulses / pr) * (np.sin(2 * np.pi * pr * t) > 0.3)
    gate = signal.lfilter([1 / 40] * 40, [1], gate.astype(float))
    return np.sin(2 * np.pi * f * t) * gate * 0.3


def tree_frog():
    return cat(*[cat(syllable(0.035, 2500, 3300, harm=(1, .2)), gap(rng.uniform(0.15, 0.3)))
                 for _ in range(rng.integers(2, 6))]) * 0.5


def drip():
    d = 0.08
    t = np.arange(int(d * SR)) / SR
    f = rng.uniform(900, 2200)
    return np.sin(2 * np.pi * f * t * (1 + 3 * t)) * np.exp(-t * 60) * 0.5


# ---- savannah
def dove():
    """'ku-KOOO-ku' coo, repeated."""
    f = rng.uniform(480, 560)
    phrase = lambda: cat(syllable(0.16, f * 0.95, f, a=0.3, r=0.4, harm=(1, .08)), gap(0.06),
                         syllable(0.42, f * 1.12, f * 1.02, a=0.2, r=0.5, harm=(1, .1)), gap(0.08),
                         syllable(0.18, f * 0.98, f * 0.92, a=0.3, r=0.5, harm=(1, .08)))
    return cat(*[cat(phrase(), gap(0.55)) for _ in range(rng.integers(3, 5))]) * 0.8


def hornbill():
    out, g = [], 0.42
    for _ in range(rng.integers(8, 13)):
        u = seg(0.07)
        out += [tone(np.full(len(u), 1150.0), env(len(u), 0.05, 0.5), harm=(1, .5, .3), noise_amt=0.2), gap(g)]
        g = max(0.11, g * 0.85)
    return cat(*out) * 0.45


def lark():
    return cat(*[cat(syllable(rng.uniform(0.03, 0.06), *(rng.uniform(3000, 6000, 2))), gap(0.015))
                 for _ in range(rng.integers(20, 35))]) * 0.3


def _growl(d, f0, f1, peak=0.5, rough=0.35):
    """Big-cat vocal: a pulse train through low formants, with roughness."""
    u = seg(d)
    contour = f0 + (f1 - f0) * u + (f0 * 0.35) * np.sin(np.pi * np.clip(u / peak, 0, 1)) * (u < peak)
    contour *= 1 + rough * 0.05 * rng.standard_normal(len(u)).cumsum() / np.sqrt(len(u))
    ph = np.cumsum(contour) / SR
    pulses = (np.diff(np.floor(ph), prepend=0) > 0).astype(float)
    src = signal.lfilter([1], [1, -0.9], pulses) + rough * 0.3 * rng.standard_normal(len(u))
    s = sum(signal.lfilter(*signal.butter(2, [lo / (SR / 2), hi / (SR / 2)], "band"), src) * g
            for lo, hi, g in [(180, 420, 1.0), (550, 1000, 0.7), (1300, 2200, 0.25)])
    return s * env(len(u), 0.12, 0.45, 1.3)


def lion_sequence():
    """A lion's roaring bout: two long roars, then a run of grunts that slows and fades."""
    out = [_growl(1.6, 140, 95, peak=0.4), gap(0.6), _growl(1.8, 150, 90, peak=0.35), gap(0.8)]
    g, a = 0.75, 0.9
    for _ in range(9):
        out += [_growl(0.32, 120, 90, peak=0.3) * a, gap(g)]
        g *= 1.08
        a *= 0.85
    return cat(*out) * 1.2


def elephant():
    u = seg(1.3)
    f = 430 * (1 + 0.25 * np.minimum(1, u * 4)) * (1 + 0.01 * np.sin(2 * np.pi * 6 * u * 1.3))
    s = tone(f, env(len(u), 0.15, 0.35), harm=(1, .9, .8, .6, .5, .4, .3, .2), noise_amt=0.6)
    return signal.lfilter(*signal.butter(2, [500 / (SR / 2), 4000 / (SR / 2)], "band"), s) * 0.6


# ---- arctic
def ice_boom():
    """Sea ice shifting far away: a crack, a thump and a long rolling rumble."""
    n = int(4.0 * SR)
    t = np.arange(n) / SR
    crack = signal.lfilter(*signal.butter(2, [300 / (SR / 2), 3000 / (SR / 2)], "band"), rng.standard_normal(n)) \
        * np.exp(-t * 18)
    thump = np.sin(2 * np.pi * 55 * t * (1 - 0.2 * t)) * np.exp(-t * 4)
    rumble = signal.lfilter(*signal.butter(2, 180 / (SR / 2)), rng.standard_normal(n)) * np.exp(-t * 1.1) * 3
    return (crack * 0.6 + thump + rumble * 0.5) * 0.8


def ice_creak():
    d = rng.uniform(0.5, 1.3)
    t = np.arange(int(d * SR)) / SR
    rate = rng.uniform(25, 60) * (1 + 0.5 * t / d)
    pulses = (np.diff(np.floor(np.cumsum(rate) / SR), prepend=0) > 0).astype(float)
    res = rng.uniform(180, 420)
    s = signal.lfilter([1], [1, -1.85 * np.cos(2 * np.pi * res / SR), 0.93], pulses)
    return s * env(len(t), 0.1, 0.4) * 0.15


def wolf():
    d = rng.uniform(3.0, 4.0)
    u = seg(d)
    f = (380 + 300 * np.sin(np.pi * np.clip(u * 1.25, 0, 1)) ** 0.6) * (1 + 0.01 * np.sin(2 * np.pi * 5 * u * d))
    return tone(f, env(len(u), 0.25, 0.4), harm=(1, .25, .08)) * 0.5


def raven():
    return cat(*[cat(signal.lfilter(*signal.butter(2, [400 / (SR / 2), 2500 / (SR / 2)], "band"),
                                    tone(np.full(int(0.28 * SR), 520.0) * (1 - 0.1 * seg(0.28)), env(int(0.28 * SR), .1, .4),
                                         harm=(1, .7, .5, .4), noise_amt=0.8)), gap(0.35)) for _ in range(2)]) * 0.5


# ---- reef
def parrotfish():
    """A parrotfish biting coral: a few dry crunches."""
    out = []
    for _ in range(rng.integers(2, 5)):
        n = int(0.05 * SR)
        s = signal.lfilter(*signal.butter(2, [1500 / (SR / 2), 7000 / (SR / 2)], "band"), rng.standard_normal(n))
        out += [s * np.exp(-np.linspace(0, 6, n)) * 0.5, gap(rng.uniform(0.25, 0.6))]
    return cat(*out)


def fish_grunt():
    d = rng.uniform(0.15, 0.35)
    t = np.arange(int(d * SR)) / SR
    pulses = (np.sin(2 * np.pi * rng.uniform(60, 120) * t) > 0.95).astype(float)
    s = signal.lfilter(*signal.butter(2, [80 / (SR / 2), 600 / (SR / 2)], "band"), pulses)
    return s * env(len(t), 0.1, 0.3) * 1.5


def damsel_pops():
    return cat(*[cat(signal.lfilter(*signal.butter(2, [300 / (SR / 2), 1500 / (SR / 2)], "band"),
                                    np.r_[1.0, np.zeros(int(0.02 * SR))]) * 3, gap(rng.uniform(0.05, 0.12)))
                 for _ in range(rng.integers(4, 9))])


def bubbles():
    out = []
    for _ in range(rng.integers(5, 14)):
        d = rng.uniform(0.04, 0.12)
        t = np.arange(int(d * SR)) / SR
        f0 = rng.uniform(400, 1200)
        out += [np.sin(2 * np.pi * np.cumsum(f0 * (1 + 3 * t / d)) / SR) * np.exp(-t * 30) * 0.5,
                gap(rng.uniform(0.02, 0.15))]
    return cat(*out)


def whale():
    """Humpback song units, heard from far away through the water."""
    out = []
    for kind in rng.permutation(["moan", "rise", "fall", "moan"]):
        d = rng.uniform(1.5, 3.0)
        u = seg(d)
        f = {"moan": 180 + 30 * np.sin(np.pi * u), "rise": 220 + 260 * u ** 1.5, "fall": 520 - 300 * u}[kind]
        out += [tone(f, env(len(u), 0.25, 0.35), harm=(1, .5, .3, .15)), gap(rng.uniform(0.8, 1.6))]
    return cat(*out) * 0.5


# ========================================================================== the soundscapes
def stereo_crickets(s, group, count, lo, hi, gain):
    for k in range(count):
        c = cricket(LOOP, rng.uniform(lo, hi), rng.uniform(1.2, 2.6), rng.integers(2, 5), rng.uniform(25, 40))
        p = rng.uniform(0, np.pi / 2)
        s.bed(group, st(c * np.cos(p), c * np.sin(p)) / (1 + k * 0.35))


def amazon():
    s = Scape()
    air = noise(80, 2500, colour=1) * (0.7 + 0.3 * lfo(3))
    s.bed("air", st(air, np.roll(air, 30000)))
    hum = sum(noise(f * 0.9, f * 1.1, order=3) * (0.6 + 0.4 * lfo(c)) for f, c in [(5200, 4), (6400, 7)])
    s.bed("insect_hum", st(hum, np.roll(hum, 12345)))                  # the never-ending insect background
    for f, pulse, period in [(5600, 140, 4), (6800, 190, 3), (4800, 110, 3)]:   # cicada choruses come in waves
        for t0 in times(period, 0.3):
            s.place("cicadas", cicada_wave(rng.uniform(10, 18), f, pulse), t0, rng.uniform(-0.8, 0.8),
                    dist=rng.uniform(3, 6))
    stereo_crickets(s, "crickets", 6, 4200, 5200, 1.0)
    for t0 in times(7, 0.25):
        s.place("piha", piha(), t0, -0.35, dist=3.5)
    for t0 in times(3):
        s.place("tinamou", tinamou(), t0, 0.6, dist=5)
    for t0 in times(10, 0.45):
        s.place("wren", wren(), t0, rng.uniform(-0.7, 0.7), dist=rng.uniform(1.5, 3))
    for t0 in times(4):
        s.place("antbird", antbird(), t0, rng.uniform(-0.5, 0.8), dist=2.5)
    for t0 in times(3):                                                         # parrots fly over in pairs
        for k in range(rng.integers(3, 6)):
            s.place("parrots", parrot(), t0 + k * rng.uniform(0.3, 0.7), -0.9 + k * 0.35, dist=6)
            s.place("parrots", parrot(), t0 + k * rng.uniform(0.3, 0.7) + 0.15, -0.8 + k * 0.35, dist=6.5)
    for t0 in times(14):
        s.place("frogs", tree_frog(), t0, rng.uniform(-0.9, 0.9), dist=rng.uniform(2, 5))
    for t0 in times(60, 0.5):
        s.place("drips", drip(), t0, rng.uniform(-0.9, 0.9), dist=rng.uniform(1, 3))
    return s.render({"air": -20, "insect_hum": -15, "cicadas": -10, "crickets": -14, "piha": -6, "tinamou": -10,
                     "wren": -8, "antbird": -9, "parrots": -11, "frogs": -13, "drips": -19},
                    t60=1.6, predelay=0.02, damp=4500, wet=0.6)


def savannah():
    s = Scape()
    gust = 0.55 + 0.45 * (0.5 + 0.5 * lfo(5))
    s.bed("wind", st(noise(350, 3800, colour=1) * gust * (0.8 + 0.2 * lfo(11)),
                     noise(350, 3800, colour=1) * gust * (0.8 + 0.2 * lfo(11))))
    s.bed("rumble", noise(None, 220, colour=2) * (0.6 + 0.4 * lfo(3)))
    stereo_crickets(s, "crickets", 5, 3600, 4600, 1.0)
    for t0 in times(2, 0.2):
        s.place("cicada", cicada_wave(rng.uniform(10, 14), 4200, 160), t0, rng.uniform(-0.6, 0.6), dist=7)
    for t0 in times(5):
        s.place("doves", dove(), t0, rng.choice([-0.5, 0.45]), dist=rng.uniform(2, 3.5))
    for t0 in times(2):
        s.place("hornbill", hornbill(), t0, rng.uniform(-0.8, 0.8), dist=4)
    for t0 in times(3):
        s.place("lark", lark(), t0, rng.uniform(-0.6, 0.6), dist=3)
    s.place("lion", lion_sequence(), 22.0, -0.35, dist=6, room=0.6)
    s.place("elephant", elephant(), 66.0, 0.55, dist=8, room=0.6)
    return s.render({"wind": -9, "rumble": -17, "crickets": -14, "cicada": -15, "doves": -8, "hornbill": -10,
                     "lark": -13, "lion": -6, "elephant": -9},
                    t60=0.9, predelay=0.05, damp=3500, wet=0.45)


def arctic():
    s = Scape()
    gusts = 0.35 + 0.65 * (0.5 + 0.5 * lfo(6)) ** 1.5
    for name, lo, hi, c in [("wind_low", 70, 300, 2), ("wind_mid", 250, 700, 1), ("wind_high", 500, 1500, 1)]:
        s.bed(name, st(*(noise(lo, hi, order=3, colour=c) * gusts * (0.75 + 0.25 * lfo(9)) for _ in range(2))))
    for centre, cyc in [(520, 4), (760, 7)]:                         # the wind whistling over ridges
        w = noise(centre * 0.93, centre * 1.07, order=4) * (0.5 + 0.5 * lfo(cyc)) ** 3 * gusts
        s.bed("whistle", st(w, np.roll(w, 20000)))
    snow = noise(4000, 12000) * gusts ** 2
    s.bed("snow", st(snow, np.roll(snow, 7000)))
    for t0 in (14.0, 58.0):
        s.place("ice_boom", ice_boom(), t0, rng.uniform(-0.7, 0.7), dist=6, room=0.7)
    for t0 in times(6):
        s.place("creaks", ice_creak(), t0, rng.uniform(-0.8, 0.8), dist=2.5)
    s.place("wolf", wolf(), 36.0, 0.6, dist=8, room=0.7)
    s.place("raven", raven(), 77.0, -0.5, dist=5)
    return s.render({"wind_low": -5, "wind_mid": -8, "wind_high": -12, "whistle": -15, "snow": -17,
                     "ice_boom": -6, "creaks": -14, "wolf": -9, "raven": -11},
                    t60=1.8, predelay=0.08, damp=3000, wet=0.5)


def reef():
    """Underwater: a slow surge and rumble, softly moving water, sparse and distant snapping shrimp,
    fish grunts, parrotfish, bubbles and a far-off whale - all heard through water, so the whole mix is
    muffled above ~4 kHz.

    December 2026: the first version had a dense, full-band shrimp crackle (120 snaps a second per
    channel, each channel on its own, 2-9 kHz) that sounded like radio static; snaps are now rare,
    soft, filtered and spread across the stereo field like a reef heard from a distance."""
    s = Scape()
    surge = 0.55 + 0.45 * np.sin(2 * np.pi * 10 * np.arange(N) / N) ** 2      # 10 surges per loop (~9 s)
    s.bed("rumble", st(noise(None, 220, colour=2) * surge, noise(None, 220, colour=2) * surge))
    swell = 0.6 + 0.4 * np.sin(2 * np.pi * 10 * np.arange(N) / N + 0.8) ** 2
    s.bed("water", st(noise(120, 700, colour=1) * swell * (0.8 + 0.2 * lfo(4)),
                      noise(120, 700, colour=1) * swell * (0.8 + 0.2 * lfo(4))))
    # Snapping shrimp, far away: a few dozen soft ticks a second, never a hiss.
    f = np.fft.rfftfreq(N, 1 / SR)
    shrimp = np.zeros((N, 2))
    idx = rng.integers(0, N, int(LOOP * 35))
    amp = rng.uniform(0.1, 1, len(idx)) ** 4
    pan = rng.uniform(0.15, 0.85, len(idx))
    snap = np.hanning(200) * rng.standard_normal(200)        # 4.5 ms: a soft tick, not a click
    for ch, g in ((0, np.sqrt(1 - pan)), (1, np.sqrt(pan))):
        k = np.zeros(N)
        np.add.at(k, idx, amp * g)
        c = np.fft.irfft(np.fft.rfft(k) * np.fft.rfft(snap, N) * _resp(f, 800, 2500, order=3), N)   # circular: loops
        shrimp[:, ch] = c * (0.75 + 0.25 * lfo(2))
    s.bed("shrimp", shrimp)
    for t0 in times(6):
        s.place("parrotfish", parrotfish(), t0, rng.uniform(-0.7, 0.7), dist=rng.uniform(1.5, 3))
    for t0 in times(8):
        s.place("grunts", fish_grunt(), t0, rng.uniform(-0.6, 0.6), dist=rng.uniform(1.5, 3))
    for t0 in times(6):
        s.place("pops", damsel_pops(), t0, rng.uniform(-0.8, 0.8), dist=2)
    for t0 in times(5):
        s.place("bubbles", bubbles(), t0, rng.uniform(-0.6, 0.6), dist=1.5)
    s.place("whale", whale(), 30.0, -0.3, dist=8, room=0.9)
    out = s.render({"rumble": -5, "water": -11, "shrimp": -24, "parrotfish": -12, "grunts": -9, "pops": -13,
                    "bubbles": -11, "whale": -7},
                   t60=2.5, predelay=0.03, damp=2200, wet=0.7, lowpass=5000)
    # Heard through water: everything (beds too) loses its top end. Filtering the loop three times over
    # and keeping the middle copy keeps the filter's start-up out of the loop seam.
    b, a = signal.butter(4, 4000 / (SR / 2))
    out = signal.lfilter(b, a, np.concatenate([out, out, out]), axis=0)[N:2 * N]
    return out


SCAPES = {"amazon": amazon, "savannah": savannah, "arctic": arctic, "reef": reef}


def limit(x, thr=0.7, release=0.25):
    """Smooth peak limiter: a rare loud event (a close whale or pop) is turned down on its own instead of
    the whole loop being scaled down to make room for it. The gain drops at once to what the peak needs
    (held over 10 ms), recovers over ``release`` seconds and is smoothed over 5 ms so it never clicks.
    Run over the loop twice so the gain is continuous across the seam."""
    from scipy.ndimage import minimum_filter1d
    env = np.abs(x).max(1)
    need = minimum_filter1d(np.minimum(1.0, thr / np.maximum(env, 1e-9)), size=int(0.01 * SR), mode="wrap")
    k = np.exp(-1.0 / (release * SR))
    g = np.empty(len(need))
    cur = 1.0
    for rep in range(2):
        for i in range(len(need)):
            cur = min(need[i], 1.0 - (1.0 - cur) * k)
            g[i] = cur
    w = 221
    g = np.convolve(np.concatenate([g[-(w // 2):], g, g[:w // 2]]), np.ones(w) / w, "valid")
    return x * g[:, None]


def main() -> int:
    import pyloudnorm as pyln
    want = set(sys.argv[1:]) or set(SCAPES)
    for name, fn in SCAPES.items():
        if name not in want:
            continue
        x = fn()
        x *= 10 ** ((-20.0 - pyln.Meter(SR).integrated_loudness(x)) / 20)
        x = limit(x, 0.7)
        peak = np.abs(x).max()
        if peak > 0.9:
            x *= 0.9 / peak
        write_ogg(OUT / f"{name}.ogg", x)
        print(f"wrote assets/audio/ambient/{name}.ogg ({LOOP:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
