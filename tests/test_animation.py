"""Speed-based clip selection for rigged animals (no window needed)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eco_explore.world.animated import AnimatedAnimal  # noqa: E402


def _fox() -> AnimatedAnimal:
    a = AnimatedAnimal.__new__(AnimatedAnimal)          # skip loading a model
    a.clips = ["walk", "trot", "idle"]
    a.speeds = {"walk": 0.43, "trot": 1.82}
    a.forced = None
    return a


def test_standing_still_is_idle():
    assert _fox().targets(0.0) == {"walk": 0.0, "trot": 0.0, "idle": 1.0}


def test_walk_and_trot_ranges_and_blends():
    f = _fox()
    assert f.targets(0.43)["walk"] == 1.0
    mid = f.targets(1.6)
    assert 0 < mid["trot"] < 1 and abs(mid["walk"] + mid["trot"] - 1) < 1e-9
    assert f.targets(3.0)["trot"] == 1.0


def test_weights_always_sum_to_one():
    f = _fox()
    for v in [0, 0.01, 0.05, 0.1, 0.2, 0.43, 0.9, 1.2, 1.6, 2.5]:
        assert abs(sum(f.targets(v).values()) - 1.0) < 1e-9


def test_forced_clip_overrides_speed():
    f = _fox()
    f.forced = "trot"
    assert f.targets(0.0)["trot"] == 1.0


def _monkey() -> AnimatedAnimal:
    a = AnimatedAnimal.__new__(AnimatedAnimal)
    a.clips = ["walk", "run", "idle"]
    a.speeds = {"walk": 0.29, "run": 1.17}
    a.forced = None
    return a


def test_primate_uses_run_as_its_fast_gait():
    m = _monkey()
    assert m.fast == "run" and not m.bird
    assert m.targets(0.29)["walk"] == 1.0
    assert m.targets(2.0)["run"] == 1.0
    for v in [0, 0.05, 0.3, 0.7, 1.0, 2.0]:
        assert abs(sum(m.targets(v).values()) - 1.0) < 1e-9


def _bird() -> AnimatedAnimal:
    import random
    a = AnimatedAnimal.__new__(AnimatedAnimal)
    a.clips = ["flap", "glide"]
    a.speeds = {}
    a.forced = None
    a.rng = random.Random(1)
    a.flapping, a.bout = True, 2.0
    return a


def test_bird_alternates_flapping_and_gliding():
    b = _bird()
    assert b.bird and b.fast is None
    seen = set()
    for _ in range(200):                       # 20 s of flight in 0.1 s steps
        w = b.bird_targets(1.0, 0.1)
        assert sum(w.values()) == 1.0
        seen.add(max(w, key=w.get))
    assert seen == {"flap", "glide"}


def test_bird_glides_when_not_moving():
    b = _bird()
    assert b.bird_targets(0.0, 0.1)["glide"] == 1.0
