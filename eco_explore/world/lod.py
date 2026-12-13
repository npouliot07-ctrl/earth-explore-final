"""Level-of-detail switching for detailed (GLB) models.

A 60,000-triangle animal is only worth drawing when it is close to the
camera; further away a 20k or 5k version looks identical on screen and costs
a fraction of the time. Distances scale with the animal's real height, so a
fox switches sooner than a bear.
"""

from __future__ import annotations

from panda3d.core import LODNode, NodePath

#: Extra multiplier for every switch distance (lite mode lowers detail sooner).
LOD_SCALE = 1.0


def switch_distances(height_m: float, levels: int) -> list[tuple[float, float]]:
    """(far, near) pairs in metres for each level, most detailed first."""
    near_full = max(10.0, height_m * 10.0)       # full detail: close-ups and the selected animal
    mid = max(40.0, height_m * 40.0)             # mid detail: the rest of the herd in view
    edges = [0.0, near_full, mid, 2000.0]
    if levels == 1:
        return [(2000.0, 0.0)]
    if levels == 2:
        return [(near_full, 0.0), (2000.0, near_full)]
    out = [(edges[1], edges[0]), (edges[2], edges[1])]
    out += [(2000.0, edges[2])] * (levels - 2)
    return out[:levels]


def build_lod(levels: list[NodePath], height_m: float, name: str = "lod") -> NodePath:
    """Wrap already-oriented copies of a model (most detailed first) in one LODNode."""
    node = LODNode(name)
    np_ = NodePath(node)
    for lvl, (far, near) in zip(levels, switch_distances(height_m, len(levels))):
        lvl.reparentTo(np_)
        node.addSwitch(far * LOD_SCALE, near * LOD_SCALE)
    return np_
