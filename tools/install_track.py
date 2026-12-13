"""Install an outside track (e.g. an AI-generated or licensed piece) as an ecosystem's soundtrack or
soundscape: finds a good loop point, makes the loop seamless, matches the loudness, encodes and
updates the playback gains.

    python tools/install_track.py ~/Downloads/rainforest.mp3 --eco amazon
    python tools/install_track.py ~/Downloads/reef-water.wav --eco coral_reef --layer ambient
    python tools/install_track.py track.mp3 --key forest --length 90      # loop at most 90 s

How the loop is made: the start is taken after any fade-in, the end is searched in the last part of
the track (before any fade-out) for the moment that sounds most like the start (spectral match), and
the few seconds after that end are cross-faded into the start. The last sample of the loop then flows
into the first exactly as the music continued, so there is no click and no gap when it repeats.
The previous file is kept in assets/audio/<layer>/_previous/ so you can go back.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from compose_music import SR, write_ogg  # noqa: E402

TARGET = {"music": -16.0, "ambient": -20.0}


def decode(path: Path) -> np.ndarray:
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(pcm, np.float32).reshape(-1, 2).astype(np.float64)


def frames(x: np.ndarray, hop: int, win: int) -> np.ndarray:
    """Log band energies per frame (a compact 'what does it sound like here')."""
    mono = x.mean(1)
    edges = np.geomspace(60, 12000, 25)
    f = np.fft.rfftfreq(win, 1 / SR)
    bands = [(f >= lo) & (f < hi) for lo, hi in zip(edges, edges[1:])]
    out = []
    w = np.hanning(win)
    for i in range(0, len(mono) - win, hop):
        p = np.abs(np.fft.rfft(mono[i:i + win] * w)) ** 2
        out.append([np.log10(p[b].sum() + 1e-10) for b in bands])
    return np.array(out)


def make_loop(x: np.ndarray, xfade: float, max_len: float | None) -> tuple[np.ndarray, float, float]:
    hop, win = int(0.05 * SR), 4096
    rms = np.sqrt(np.convolve(x.mean(1) ** 2, np.ones(hop) / hop, "same")[::hop] + 1e-12)
    level = 20 * np.log10(rms)
    loud = np.median(level[level > level.max() - 40])
    body = np.where(level > loud - 3)[0]
    start = body[0] * hop if len(body) else 0                      # after the fade-in (within 3 dB of normal)
    tail = np.where(level > loud - 6)[0]
    fade_out_at = tail[-1] * hop if len(tail) else len(x)          # before the fade-out
    xf = int(xfade * SR)
    hi = min(fade_out_at, len(x) - xf - 1)
    if max_len:
        hi = min(hi, start + int(max_len * SR))
    lo = start + int(0.6 * (hi - start))
    if hi - lo < SR:
        raise SystemExit("track too short to loop after trimming its fade-in/out")
    F = frames(x, hop, win)
    ref = F[start // hop: start // hop + int(3 * SR / hop)].mean(0)        # the first 3 s of the loop
    best, best_e = 1e9, hi
    for e in range(lo, hi, hop):
        seg = F[e // hop: e // hop + int(3 * SR / hop)]                     # the 3 s after the cut
        if len(seg) == 0:
            continue
        d = np.mean((seg.mean(0) - ref) ** 2)
        if d < best:
            best, best_e = d, e
    end = best_e
    loop = x[start:end].copy()
    ramp = np.sin(np.linspace(0, np.pi / 2, xf))[:, None]
    loop[:xf] = x[start:start + xf] * ramp + x[end:end + xf] * ramp[::-1]
    return loop, start / SR, end / SR


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("source", type=Path)
    ap.add_argument("--eco", help="ecosystem id (amazon, savannah, arctic, coral_reef)")
    ap.add_argument("--key", help="file key instead of --eco (e.g. forest)")
    ap.add_argument("--layer", choices=["music", "ambient"], default="music")
    ap.add_argument("--xfade", type=float, default=4.0, help="cross-fade seconds at the loop point")
    ap.add_argument("--length", type=float, help="longest loop to keep, in seconds")
    a = ap.parse_args()
    key = a.key
    if a.eco:
        eco = json.loads((ROOT / "assets" / "data" / "ecosystems" / f"{a.eco}.json").read_text())
        key = eco["audio"][a.layer]
    if not key:
        ap.error("give --eco or --key")
    x = decode(a.source)
    loop, s, e = make_loop(x, a.xfade, a.length)
    import pyloudnorm as pyln
    loop *= 10 ** ((TARGET[a.layer] - pyln.Meter(SR).integrated_loudness(loop)) / 20)
    peak = np.abs(loop).max()
    if peak > 0.95:
        loop *= 0.95 / peak
    out = ROOT / "assets" / "audio" / a.layer / f"{key}.ogg"
    if out.exists():
        keep = out.parent / "_previous"
        keep.mkdir(exist_ok=True)
        shutil.copy(out, keep / out.name)
    write_ogg(out, loop)
    print(f"{a.source.name}: loop {s:.1f}-{e:.1f} s ({len(loop) / SR:.1f} s) -> {out.relative_to(ROOT)}")
    subprocess.run([sys.executable, str(ROOT / "tools" / "measure_loudness.py")], check=True)
    subprocess.run([sys.executable, str(ROOT / "tools" / "analyse_audio.py"), str(out)], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
