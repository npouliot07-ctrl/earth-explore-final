"""Procedural plant/coral builders and the scan-dressing config (no window needed)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eco_explore.world import rainforest, reef, trees  # noqa: E402


def test_batched_tubes_match_single_tubes():
    rng = np.random.default_rng(1)
    one, batch = trees.Mesh(), trees.Mesh(defer_tubes=True)
    for _ in range(8):
        pts = np.cumsum(rng.normal(0, 1, (5, 3)), 0)
        r = rng.uniform(0.02, 0.4, 5)
        trees.tube(one, pts, r, sides=6, bark_tile=0.7)
        trees.tube(batch, pts, r, sides=6, bark_tile=0.7)
    batch.flush_tubes()
    for k in "PNTU":
        assert np.allclose(np.concatenate(getattr(one, k)), np.concatenate(getattr(batch, k)))
    assert (np.concatenate(one.I) == np.concatenate(batch.I)).all()


def test_batched_leaf_cards_match_single_cards():
    rng = np.random.default_rng(2)
    c, n = rng.normal(0, 1, (6, 3)), rng.normal(0, 1, (6, 3))
    s, y, cell = rng.uniform(1, 2, 6), rng.uniform(0, 6, 6), rng.integers(0, 4, 6)
    one, batch = trees.Mesh(), trees.Mesh()
    for i in range(6):
        trees.leaf_card(one, c[i], s[i], n[i], y[i], int(cell[i]), curl=-0.2)
    trees.leaf_cards(batch, c, s, n, y, cell, curl=-0.2)
    for k in "PNTU":
        assert np.allclose(np.concatenate(getattr(one, k)), np.concatenate(getattr(batch, k)))


@pytest.mark.parametrize("species", sorted(set(reef.SPECIES) | set(rainforest.SPECIES)))
def test_every_species_grows_valid_geometry(species):
    grow = reef.SPECIES.get(species) or rainforest.SPECIES[species]
    wood, leaves = trees.Mesh(defer_tubes=True), trees.Mesh()
    grow(np.random.default_rng(3), wood, leaves, origin=(0, 0, 0), scale=1.0)
    wood.flush_tubes()
    assert wood.n > 0
    for m in (wood, leaves):
        if m.n:
            P, I = np.concatenate(m.P), np.concatenate(m.I)
            assert np.isfinite(P).all() and I.max() < m.n and I.min() >= 0
            assert np.allclose(np.linalg.norm(np.concatenate(m.N), axis=1), 1, atol=1e-3)


def test_dressing_config_uses_known_species_and_options():
    cfg = json.loads((ROOT / "assets" / "data" / "scan_dressing.json").read_text(encoding="utf-8"))
    known = set(trees.SPECIES) | set(rainforest.SPECIES) | set(reef.SPECIES)
    for eco, d in cfg.items():
        if eco.startswith("_"):
            continue
        for it in d.get("trees", []):
            assert it["species"] in known, (eco, it["species"])
        for key in ("rocks", "plants", "cards", "trees"):
            for it in d.get(key, []):
                assert it.get("where") in (None, "on_patches", "off_patches")
                if it.get("where"):
                    assert d.get("patches"), f"{eco}: 'where' needs a 'patches' section"
