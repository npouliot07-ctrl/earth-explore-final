"""Make a generated soundtrack sit well as a looping background: seamless loop, even level, no startles.

    python tools/process_music.py in.ogg out.ogg [--loop-xfade 6] [--lufs -16]

1. **Gentle levelling.** Sparse plucked music (marimba, harp, celesta) drops to near-silence between
   notes, so every note started 15-28 dB above the moment before it. A slow, zero-phase upward
   leveller lifts the quiet stretches (at most +9 dB, half of the gap to the track's typical level) and
   never pushes loud passages up, so notes still have their attack but no longer leap out of silence.
2. **Seamless loop.** The last ``loop-xfade`` seconds are cross-faded (equal power) into the first ones
   and removed from the end, so the loop point has neither a click nor a step in loudness; the loop is
   then rotated to start at its steadiest moment, never on a note's attack. A track that was faded in
   and out (the globe theme) gets its fades cut away first.
3. Loudness set to ``--lufs`` (integrated, EBU R128) with peaks kept below -1 dBFS.

Needs ffmpeg, numpy, scipy and pyloudnorm.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

SR = 44100


def load(path) -> np.ndarray:
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(pcm, np.float32).reshape(-1, 2).astype(np.float64)


def save(path, x) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
                    "-c:a", "libvorbis", "-q:a", "6", str(path)], input=x.astype(np.float32).tobytes(), check=True)


def trim_fades(x, floor_db=-40.0) -> np.ndarray:
    """Cut a fade-in / fade-out to near silence at either end (0.1 s RMS below ``floor_db`` of the peak RMS)."""
    hop = SR // 10
    rms = np.sqrt(np.array([np.mean(x[i:i + hop] ** 2) for i in range(0, len(x) - hop, hop)]) + 1e-12)
    db = 20 * np.log10(rms / rms.max())
    loud = np.flatnonzero(db > floor_db + 22)            # well inside the music
    a, b = loud[0] * hop, (loud[-1] + 1) * hop
    return x[a:b]


def level(x, max_boost_db=9.0, amount=0.5, smooth_s=1.2) -> np.ndarray:
    hop = SR // 20
    k = np.array([np.mean(x[i:i + 2 * hop] ** 2) for i in range(0, len(x), hop)])
    db = 10 * np.log10(k + 1e-12)
    # Envelope: the louder side of a 0.8 s window, so a note's own decay does not count as "quiet".
    env = ndimage.maximum_filter1d(db, size=16, mode="wrap")
    ref = np.percentile(env, 60)
    boost = np.clip((ref - env) * amount, 0.0, max_boost_db)
    boost = ndimage.gaussian_filter1d(boost, smooth_s * 20, mode="wrap")     # zero-phase: no pumping lag
    g = 10 ** (np.interp(np.arange(len(x)), np.arange(len(boost)) * hop, boost) / 20)
    return x * g[:, None]


def loop(x, xfade_s=6.0) -> np.ndarray:
    n = int(xfade_s * SR)
    t = np.linspace(0, np.pi / 2, n)[:, None]
    head, tail = x[:n], x[-n:]
    out = x[n:].copy()
    out[-n:] = tail * np.cos(t) + head * np.sin(t)       # the end now flows into what follows x[n]
    return out


def calm_start(x) -> int:
    """Sample index where the music is steadiest (smallest loudness change within +-1.5 s), so the loop
    point never sits on a note's attack."""
    hop = SR // 10
    k = np.array([np.mean(x[i:i + 4 * hop] ** 2) for i in range(0, len(x), hop)])
    db = 10 * np.log10(k + 1e-12)
    step = np.abs(np.diff(np.concatenate([db, db[:1]])))
    worst = ndimage.maximum_filter1d(step, size=31, mode="wrap")
    loud = db > np.percentile(db, 40)                    # and not in a near-silent gap
    i = int(np.argmin(np.where(loud, worst, np.inf)))
    return i * hop


def main(argv=None) -> int:
    import pyloudnorm as pyln
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--loop-xfade", type=float, default=6.0)
    ap.add_argument("--lufs", type=float, default=-16.0)
    ap.add_argument("--trim-fades", action="store_true")
    a = ap.parse_args(argv)
    x = load(a.src)
    if a.trim_fades:
        x = trim_fades(x)
    x = level(x)
    x = loop(x, a.loop_xfade)
    x = np.roll(x, -calm_start(x), axis=0)              # a seamless loop stays seamless when rotated
    x *= 10 ** ((a.lufs - pyln.Meter(SR).integrated_loudness(x)) / 20)
    peak = np.abs(x).max()
    if peak > 0.89:
        # Soft-knee only on the rare peaks above -1 dBFS.
        over = np.abs(x) > 0.8
        x[over] = np.sign(x[over]) * (0.8 + 0.09 * np.tanh((np.abs(x[over]) - 0.8) / 0.09))
    save(a.dst, x)
    print(f"{Path(a.dst).name}: {len(x) / SR:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
