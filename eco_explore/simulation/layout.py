"""Water layouts shared by the simulation and the 3D terrain builder.

Keeping these functions in one place guarantees that where the simulation thinks
the river is, the 3D world also draws a river.
"""

from __future__ import annotations

import math
from typing import Callable


def river_center(y: float, spec: dict) -> float:
    """x-coordinate of the river's centre line at a given y."""
    amp = spec.get("amplitude", 10.0)
    freq = spec.get("frequency", 0.045)
    offset = spec.get("offset", 0.0)
    return offset + amp * math.sin(y * freq) + 0.35 * amp * math.sin(y * freq * 2.3 + 1.1)


def pool_radius(px: float, py: float, r: float, x: float, y: float, wobble: float) -> float:
    """Radius of a pool towards (x, y). With ``wobble`` > 0 the shore is an irregular, lobed outline
    (deterministic per pool) instead of a circle - real waterholes are kidney- and bean-shaped."""
    if wobble <= 0:
        return r
    a = math.atan2(y - py, x - px)
    p1, p2, p3 = (px * 0.731 + py * 0.379) % 6.283, (px * 0.217 - py * 0.611) % 6.283, (px * 0.5 + py * 0.9) % 6.283
    k = 0.2 * math.sin(2 * a + p1) + 0.11 * math.sin(3 * a + p2) + 0.06 * math.sin(5 * a + p3)
    return r * (1.0 + wobble * k)


def make_water_fn(spec: dict | None, size: float) -> Callable[[float, float], bool]:
    """Return ``is_water(x, y)`` for a layout specification from the JSON data."""
    if not spec:
        return lambda x, y: False
    kind = spec.get("type", "none")

    if kind == "all":
        return lambda x, y: True

    if kind == "river":
        half_width = spec.get("width", 8.0) / 2

        def river(x: float, y: float) -> bool:
            return abs(x - river_center(y, spec)) < half_width
        return river

    if kind == "pools":
        pools = [tuple(p) for p in spec.get("pools", [])]
        wob = float(spec.get("wobble", 0.0))

        def pools_fn(x: float, y: float) -> bool:
            return any(math.hypot(x - px, y - py) < pool_radius(px, py, r, x, y, wob) for px, py, r in pools)
        return pools_fn

    if kind == "coast":
        # Sea beyond a wavy coastline along +y.
        line = spec.get("line", size * 0.3)
        amp = spec.get("amplitude", 6.0)

        def coast(x: float, y: float) -> bool:
            return y > line + amp * math.sin(x * 0.06) + 0.5 * amp * math.sin(x * 0.17 + 2.0)
        return coast

    return lambda x, y: False


def water_depth_hint(spec: dict | None, x: float, y: float) -> float:
    """Signed distance-ish value: positive inside water, negative on land.

    Used by the terrain builder to carve smooth river beds and shorelines.
    """
    if not spec:
        return -10.0
    kind = spec.get("type")
    if kind == "all":
        return 10.0
    if kind == "river":
        half_width = spec.get("width", 8.0) / 2
        return half_width - abs(x - river_center(y, spec))
    if kind == "pools":
        best = -1e9
        wob = float(spec.get("wobble", 0.0))
        for px, py, r in spec.get("pools", []):
            best = max(best, pool_radius(px, py, r, x, y, wob) - math.hypot(x - px, y - py))
        return best
    if kind == "coast":
        line = spec.get("line", 30.0)
        amp = spec.get("amplitude", 6.0)
        edge = line + amp * math.sin(x * 0.06) + 0.5 * amp * math.sin(x * 0.17 + 2.0)
        return y - edge
    return -10.0
