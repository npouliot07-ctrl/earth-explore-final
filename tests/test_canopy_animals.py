"""Tree-dwelling animals stand on real branches: perch detection and placement."""

from __future__ import annotations

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eco_explore.world import trees  # noqa: E402


def _wood(*tubes):
    m = trees.Mesh(defer_tubes=True)
    for pts, radii in tubes:
        trees.tube(m, pts, radii)
    return m


def test_only_sturdy_level_branches_are_perches():
    level = ([(0, 0, 15), (4, 0, 15.5)], [0.2, 0.15])          # thick, nearly horizontal limb
    trunk = ([(0, 0, 0), (0, 0, 15)], [0.4, 0.3])                # vertical: not a perch
    twig = ([(0, 0, 15), (0, 3, 15)], [0.03, 0.02])              # too thin to hold a monkey
    p = trees.branch_perches(_wood(level, trunk, twig), min_height=0.0, min_radius=0.1)
    assert len(p) > 3
    assert np.all(np.abs(p[:, 1]) < 1e-6)                        # all on the level limb
    # Each point is on top of the bark: centre height + radius.
    expected_top = 15 + 0.5 * p[:, 0] / 4 + p[:, 3]
    assert np.allclose(p[:, 2], expected_top, atol=1e-6)


def test_forest_reports_branch_perches_above_each_trees_base():
    rng = np.random.default_rng(1)
    bases = [2.0, -1.0, 0.5, 3.0, -0.5, 1.0]
    places = [(i * 40.0, 0.0, z, 1.0) for i, z in enumerate(bases)]
    perches: list = []
    trees.build_forest("canopy_tree", places, rng, perches=perches)
    p = np.concatenate(perches)
    with_perches = 0
    for (x, y, z, _) in places:
        near = p[np.hypot(p[:, 0] - x, p[:, 1] - y) < 15]
        if len(near):
            with_perches += 1
            assert near[:, 2].min() > z + 6.0          # branches only: never the forest floor
    assert with_perches >= 4


class _Biome:
    def __init__(self, perches):
        from scipy.spatial import cKDTree
        self.perches = np.asarray(perches, float)
        self.perch_index = cKDTree(self.perches[:, :2])

    def ground_height(self, x, y):
        return 0.0


def _view(biome):
    from eco_explore.world import creatures
    v = creatures.CreatureView.__new__(creatures.CreatureView)
    v.org_id, v.biome, v.zone = 5, biome, "canopy"
    v.perch, v.vis_pos, v.leap = None, None, None
    v.prev, v.speed_vis, v.heading_vis = (0.0, 0.0), 0.0, 0.0
    from panda3d.core import NodePath
    v.np = NodePath("monkey")
    return v


def _org(x, y):
    return SimpleNamespace(x=x, y=y, age=50.0, species=SimpleNamespace(maturity_age=10.0), heading=0.0,
                           state="Wandering")


def test_monkey_stands_on_branch_and_leaps_in_a_bounded_arc():
    # Two trees 8 m apart, each with a short level branch at different heights.
    perches = [(x, 0.0, 14.0 + 0.2, 0.2) for x in np.linspace(-1, 1, 5)] + \
              [(x, 0.0, 18.0 + 0.2, 0.2) for x in np.linspace(7, 9, 5)]
    v = _view(_Biome(perches))
    v._place_on_branches(_org(0.0, 0.0), 0.0, first=True)
    assert abs(v.np.getZ() - 14.2) < 1e-6                      # feet exactly on top of the bark
    zs = []
    for _ in range(120):                                        # the simulated monkey moves to the other tree
        v._place_on_branches(_org(8.0, 0.0), 1 / 30, first=False)
        zs.append(v.np.getZ())
    assert abs(v.np.getZ() - 18.2) < 1e-6 and v.leap is None    # landed on the other branch
    assert max(zs) < 18.2 + 2.0 + 1e-6                         # the arc is a short hop, not a flight
    assert max(abs(a - b) for a, b in zip(zs, zs[1:])) < 1.0   # no vertical teleport between frames


def test_without_a_forest_tree_dwellers_stand_on_the_ground():
    from eco_explore.world import creatures
    v = creatures.CreatureView.__new__(creatures.CreatureView)
    v.zone, v.alt_offset, v.phase = "canopy", 0.5, 0.0
    v.biome = SimpleNamespace(ground_height=lambda x, y: 1.25)
    assert v._altitude(3.0, 4.0, 10.0) == 1.25
