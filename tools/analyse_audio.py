"""Objective checks for music and ambience loops (what can be verified without ears).

    python tools/analyse_audio.py                    # every music + ambient loop -> table
    python tools/analyse_audio.py --png out.png      # also a spectrogram sheet

Per file: integrated loudness (LUFS), sample peak, loudness range over time (3 s windows), the largest
jump between consecutive 400 ms windows (sudden spikes), the loop seam (level and waveform jump between
the last and first samples compared with ordinary neighbouring samples), clicks (isolated sample jumps),
DC offset, spectral centroid (brightness), share of energy below 250 Hz, and onset rate (pulse).
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent
AUDIO = ROOT / "assets" / "audio"
SR = 44100


def load(path: Path) -> np.ndarray:
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True).stdout
    return np.frombuffer(pcm, np.float32).reshape(-1, 2).astype(np.float64)


def short_term(x: np.ndarray, win: float, hop: float) -> np.ndarray:
    import pyloudnorm as pyln
    meter = pyln.Meter(SR, block_size=win)
    w, h = int(win * SR), int(hop * SR)
    k = meter._filters  # K-weighting, as in BS.1770
    y = x.copy()
    for f in k.values():
        y = f.apply_filter(y)
    p = np.array([np.mean(y[i:i + w] ** 2, axis=0).sum() for i in range(0, len(y) - w, h)])
    return -0.691 + 10 * np.log10(p + 1e-12)


def analyse(path: Path) -> dict:
    import pyloudnorm as pyln
    x = load(path)
    mono = x.mean(1)
    lufs = pyln.Meter(SR).integrated_loudness(x)
    st = short_term(x, 3.0, 1.0)
    mom = short_term(x, 0.4, 0.1)
    # Loop seam: wrap the file and look at the join exactly like a repeat would play it.
    wrapped = np.concatenate([x[-SR:], x[:SR]])
    d = np.abs(np.diff(wrapped, axis=0)).max(1)
    seam_jump = d[SR - 2:SR + 1].max()
    typical = np.percentile(np.abs(np.diff(x, axis=0)).max(1), 99.9)
    seam_mom = short_term(wrapped, 0.4, 0.1)
    seam_level = np.abs(np.diff(seam_mom)).max()
    # Clicks: sample jumps far above the local high-frequency level.
    hp = signal.lfilter(*signal.butter(2, 8000 / (SR / 2), "high"), mono)
    a = np.abs(hp)
    before = signal.lfilter([1 / 441] * 441, [1], a) + 1e-5            # 10 ms before each sample
    after = np.convolve(a, np.ones(220) / 220)[219:][:len(a)]            # the 5 ms that follow
    after = np.concatenate([after[1:], [0]])
    # A click is an isolated spike: far above what came before AND not followed by a sustained sound
    # (an instrument onset keeps ringing; a digital click does not).
    clicks = int(np.sum((a > 25 * np.roll(before, 1)) & (after < 0.08 * a)))
    f, _, S = signal.spectrogram(mono, SR, nperseg=4096, noverlap=2048)
    pw = S.mean(1)
    centroid = float((f * pw).sum() / pw.sum())
    low = float(pw[f < 250].sum() / pw.sum())
    onset_env = np.maximum(0, np.diff(mom))
    onsets = int(np.sum((onset_env > 1.5)))
    return {"file": f"{path.parent.name}/{path.name}", "sec": len(x) / SR, "lufs": lufs, "peak": np.abs(x).max(),
            "lra": np.percentile(st, 95) - np.percentile(st, 10), "max_jump_db": np.abs(np.diff(mom)).max(),
            "spike_db": float(mom.max() - np.percentile(mom, 95)),
            "seam_x": seam_jump / typical, "seam_db": seam_level, "clicks": clicks, "dc": np.abs(x.mean(0)).max(),
            "centroid": centroid, "low": low, "onsets_min": onsets / (len(x) / SR / 60)}


def sheet(paths: list[Path], out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(len(paths), 1, figsize=(14, 2.3 * len(paths)), facecolor="white")
    for ax, p in zip(np.atleast_1d(axes), paths):
        x = load(p).mean(1)
        ax.specgram(x, NFFT=2048, Fs=SR, noverlap=1024, cmap="magma", vmin=-130, vmax=-40, scale="dB")
        ax.set_ylim(20, 12000)
        ax.set_yscale("symlog", linthresh=500)
        ax.set_ylabel("Hz")
        ax.set_title(f"{p.parent.name}/{p.name}", fontsize=10, loc="left")
    axes[-1].set_xlabel("seconds")
    fig.tight_layout()
    fig.savefig(out, dpi=80)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--png")
    a = ap.parse_args()
    paths = [Path(f) for f in a.files] or sorted((AUDIO / "music").glob("*.ogg")) + sorted((AUDIO / "ambient").glob("*.ogg"))
    print(f"{'file':24} {'sec':>6} {'LUFS':>6} {'peak':>5} {'LRA':>5} {'jump':>5} {'seam×':>6} {'seamdB':>6} "
          f"{'clicks':>6} {'centroid':>8} {'<250Hz':>6} {'onset/min':>9}")
    for p in paths:
        r = analyse(p)
        print(f"{r['file']:24} {r['sec']:6.1f} {r['lufs']:6.1f} {r['peak']:5.2f} {r['lra']:5.1f} {r['max_jump_db']:5.1f} "
              f"{r['seam_x']:6.2f} {r['seam_db']:6.2f} {r['clicks']:6d} {r['centroid']:8.0f} {r['low']:6.2f} "
              f"{r['onsets_min']:9.0f}")
    if a.png:
        sheet(paths, Path(a.png))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
