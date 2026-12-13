"""The four ecosystem soundtracks and soundscapes: distinct, long, level-matched and seamless."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
AUDIO = ROOT / "assets" / "audio"
sys.path.insert(0, str(ROOT / "tools"))

ECOS = ["amazon", "savannah", "arctic", "coral_reef"]


def _audio_keys():
    return {e: json.loads((ROOT / "assets" / "data" / "ecosystems" / f"{e}.json").read_text())["audio"] for e in ECOS}


def test_each_ecosystem_has_its_own_soundtrack_and_soundscape():
    keys = _audio_keys()
    assert len({k["music"] for k in keys.values()}) == 4
    assert len({k["ambient"] for k in keys.values()}) == 4
    gains = json.loads((AUDIO / "loudness.json").read_text())
    for k in keys.values():
        assert k["music"] in gains["music"] and k["ambient"] in gains["ambient"], "run tools/measure_loudness.py"
        # Level-matched: every soundtrack plays at -18 LUFS, every soundscape at -22 LUFS (within 0.5 LU).
        m, a = gains["music"][k["music"]], gains["ambient"][k["ambient"]]
        assert abs(m["lufs"] + 20 * np.log10(m["gain"]) + 18) < 0.5
        assert abs(a["lufs"] + 20 * np.log10(a["gain"]) + 22) < 0.5


@pytest.mark.parametrize("layer", ["music", "ambient"])
def test_loops_are_long_seamless_and_click_free(layer):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed")
    pytest.importorskip("pyloudnorm")
    import analyse_audio
    for eco, k in _audio_keys().items():
        r = analyse_audio.analyse(AUDIO / layer / f"{k[layer]}.ogg")
        assert r["sec"] >= 60, (eco, r["sec"])
        assert r["seam_x"] < 1.0, (eco, "waveform jump at the loop point", r["seam_x"])
        assert r["seam_db"] < 3.0, (eco, "loudness jump at the loop point", r["seam_db"])
        if layer == "ambient":
            assert r["max_jump_db"] < 6.0, (eco, "sudden volume spike", r["max_jump_db"])
        else:
            # Sparse plucked music rises from near-silence at every note (that is an attack, not a fault);
            # what must never happen is a moment far louder than the track's normal loud level.
            assert r["spike_db"] < 4.0, (eco, "a moment much louder than the rest", r["spike_db"])
        assert r["peak"] < 0.99, (eco, "clipping")
        if not (layer == "ambient" and eco == "coral_reef"):    # snapping shrimp ARE clicks, by nature
            assert r["clicks"] <= 5, (eco, r["clicks"])


def test_soundscape_beds_are_periodic():
    import compose_soundscapes as cs
    n = 4000
    x = cs.noise(200, 2000, n=n)
    # Circular construction: the spectrum of the loop has no seam energy (start continues from end).
    assert abs(x[0] - (2 * x[-1] - x[-2])) < 6 * np.std(np.diff(x))
    v = cs.lfo(3, n=n)
    assert abs(v[0] - (2 * v[-1] - v[-2])) < 1e-2


def test_install_track_makes_a_continuous_loop():
    import install_track
    sr = install_track.SR
    t = np.arange(int(sr * 40)) / sr
    tone = 0.3 * np.sin(2 * np.pi * 220 * t) * (1 + 0.2 * np.sin(2 * np.pi * 0.25 * t))
    x = np.stack([tone, tone], 1)
    x[: sr * 2] *= np.linspace(0, 1, sr * 2)[:, None]            # a fade-in, like most downloaded tracks
    loop, start, end = install_track.make_loop(x, 2.0, None)
    assert start >= 1.0 and end > start + 10
    jump = np.abs(loop[0] - loop[-1]).max()
    assert jump < 3 * np.abs(np.diff(loop, axis=0)).max()          # end flows into start like any sample


def test_reef_ambience_has_no_static():
    """The reef bed used to carry a dense 2-16 kHz shrimp crackle that sounded like radio static. Under
    water the top end is muffled: the 4-16 kHz band must sit far below the body of the sound, the loop
    must join smoothly, and the spliced field recording is not used."""
    import numpy as np
    import soundfile as sf
    from scipy import signal
    from eco_explore.audio import audio_manager
    d, sr = sf.read(AUDIO / "ambient" / "reef.ogg")
    f, p = signal.welch(d.mean(1), sr, nperseg=4096)
    low = 10 * np.log10(p[(f >= 20) & (f < 1000)].mean())
    high = 10 * np.log10(p[(f >= 4000) & (f < 16000)].mean())
    assert low - high > 35, (low, high)
    assert np.abs(d[-1] - d[0]).max() < 0.05                       # loop seam
    assert np.abs(d).max() < 0.95                                  # no clipping
    assert "reef" in audio_manager.NO_FIELD_LAYER
