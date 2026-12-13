"""Fish, shark and turtle rigs blend from the gentle cruise into the full swim as they speed up."""

from eco_explore.world.animated import AnimatedAnimal


def _swimmer(clips=("swim", "cruise")):
    a = AnimatedAnimal.__new__(AnimatedAnimal)          # no model file needed for the blending logic
    a.clips = list(clips)
    a.speeds = {"swim": 0.8}
    a.forced = None
    return a


def test_swim_and_cruise_blend_with_speed():
    a = _swimmer()
    assert a.swimmer and not a.bird
    still, half, fast = a.swim_targets(0.0), a.swim_targets(0.4), a.swim_targets(3.0)
    assert still == {"swim": 0.0, "cruise": 1.0}
    assert abs(half["swim"] - 0.5) < 1e-9 and abs(half["cruise"] - 0.5) < 1e-9
    assert fast == {"swim": 1.0, "cruise": 0.0}
    assert all(abs(sum(w.values()) - 1.0) < 1e-9 for w in (still, half, fast))


def test_forced_clip_and_swim_only_rig():
    a = _swimmer()
    a.forced = "cruise"
    assert a.swim_targets(5.0) == {"swim": 0.0, "cruise": 1.0}
    b = _swimmer(("swim",))
    assert b.swim_targets(0.0) == {"swim": 1.0}
