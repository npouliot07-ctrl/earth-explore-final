"""Skeletal animation for rigged animal models (GLB with a skin and gait clips).

Rigged files come from ``tools/rig_quadruped.py`` and contain in-place clips
(``idle``, ``walk``, ``trot``) plus, in the rig report, each gait's natural
ground speed. :class:`AnimatedAnimal` picks and cross-fades the clip from the
animal's current speed and scales playback so feet stay planted:

    playback rate = actual speed / clip ground speed

so a fox ambling at 0.3 m/s plays its 0.43 m/s walk at 70 % speed, and above
the walk/trot crossover it blends into the trot. Primates (``tools/rig_quadruped.py
--profile primate``) have a ``run`` instead of a ``trot``.

Birds (``tools/rig_bird.py``) have ``flap`` and ``glide``: they alternate
bouts of flapping and gliding, as large parrots do, cross-fading between the
two; a bird that is not moving (simulation paused) glides.

Fish, sharks and turtles (``tools/rig_fish.py``) have ``swim`` and ``cruise``:
the full swimming wave while moving, easing into the gentle cruise as they slow
down, and the wave speeds up a little with speed.
"""

from __future__ import annotations

import random
from pathlib import Path

from direct.actor.Actor import Actor
from panda3d.core import Filename, NodePath

from .glb_material import adapt_glb_for_app


class AnimatedAnimal:
    BLEND_SPEED = 4.0          # how fast clip weights follow their targets (per second)

    def __init__(self, path: Path, speeds: dict | None = None) -> None:
        try:
            import gltf  # noqa: F401 - registers the .glb loader
        except ImportError:
            pass
        self.actor = Actor(Filename.fromOsSpecific(str(path)).getFullpath())
        adapt_glb_for_app(self.actor)
        self.clips = list(self.actor.getAnimNames())
        self.speeds = {k: float(v) for k, v in (speeds or {}).items()}
        self.speeds.setdefault("walk", 0.5)
        if self.fast:
            self.speeds.setdefault(self.fast, 1.6)
        rest = "idle" if "idle" in self.clips else ("glide" if "glide" in self.clips else
                                                    ("cruise" if "cruise" in self.clips else self.clips[0]))
        self.weights = {c: (1.0 if c == rest else 0.0) for c in self.clips}
        self.rng = random.Random(id(self))
        self.flapping = self.rng.random() < 0.5        # birds: current bout and time left in it
        self.bout = self.rng.uniform(0.5, 3.0)
        self.actor.enableBlend()
        for c in self.clips:
            self.actor.loop(c)
            self.actor.setControlEffect(c, self.weights[c])
        self.forced: str | None = None

    @property
    def node(self) -> NodePath:
        return self.actor

    @property
    def fast(self) -> str | None:
        """The faster gait clip: ``trot`` (fox) or ``run`` (monkey)."""
        return "trot" if "trot" in self.clips else ("run" if "run" in self.clips else None)

    @property
    def bird(self) -> bool:
        return "flap" in self.clips

    @property
    def swimmer(self) -> bool:
        return "swim" in self.clips

    def swim_targets(self, speed: float) -> dict[str, float]:
        """Swim/cruise weights: full swimming wave at speed, the gentle cruise when nearly still."""
        w = {c: 0.0 for c in self.clips}
        if self.forced in w:
            w[self.forced] = 1.0
            return w
        k = max(0.0, min(1.0, speed / max(1e-3, self.speeds.get("swim", 0.6))))
        w["swim"] = k
        if "cruise" in w:
            w["cruise"] = 1.0 - k
        else:
            w["swim"] = 1.0
        return w

    def bird_targets(self, speed: float, dt: float = 0.0) -> dict[str, float]:
        """Flap/glide weights: alternating bouts while flying, gliding when still."""
        w = {c: 0.0 for c in self.clips}
        self.bout -= dt
        if self.bout <= 0:
            self.flapping = not self.flapping
            self.bout = self.rng.uniform(1.5, 3.5) if self.flapping else self.rng.uniform(1.5, 3.0)
        key = "flap" if (self.flapping and speed > 0.05) else ("glide" if "glide" in w else "flap")
        if self.forced in w:
            key = self.forced
        w[key] = 1.0
        return w

    def targets(self, speed: float) -> dict[str, float]:
        """Clip weights for a ground speed (m/s): idle -> walk -> trot (or run)."""
        w = {c: 0.0 for c in self.clips}
        if self.forced in w:
            w[self.forced] = 1.0
            return w
        fast = self.fast
        vw, vt = self.speeds["walk"], self.speeds.get(fast, 1.6) if fast else 1e9
        if speed < 0.05 * vw or "walk" not in w:
            w["idle" if "idle" in w else self.clips[0]] = 1.0
        elif speed < 0.4 * vw and "idle" in w:
            k = (speed - 0.05 * vw) / (0.35 * vw)
            w["idle"], w["walk"] = 1 - k, k
        elif fast is None or speed <= (vw + vt) / 2:
            w["walk"] = 1.0
        else:
            k = min(1.0, (speed - (vw + vt) / 2) / max(1e-3, (vt - vw) / 2))
            w["walk"], w[fast] = 1 - k, k
        return w

    def update(self, dt: float, speed: float) -> None:
        if self.swimmer:
            tgt = self.swim_targets(speed)
            if self.forced is None:
                self.actor.setPlayRate(0.8 + 0.5 * min(1.0, speed / max(1e-3, self.speeds.get("swim", 0.6))), "swim")
        else:
            tgt = self.bird_targets(speed, dt) if self.bird else self.targets(speed)
        k = min(1.0, dt * (2.5 if self.bird else self.BLEND_SPEED))
        gaits = ("walk", "trot", "run")
        for c in self.clips:
            self.weights[c] += (tgt[c] - self.weights[c]) * k
            self.actor.setControlEffect(c, self.weights[c])
            if c in gaits and speed > 1e-3 and self.forced is None:
                self.actor.setPlayRate(max(0.25, min(2.5, speed / self.speeds.get(c, 1.0))), c)
            elif c in gaits:
                self.actor.setPlayRate(1.0, c)

    def force(self, clip: str | None) -> None:
        """Play one clip at normal speed regardless of movement (benchmark viewer)."""
        self.forced = clip

    def destroy(self) -> None:
        self.actor.cleanup()
        self.actor.removeNode()
