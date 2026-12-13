"""Cinematic look: environment light (spherical harmonics), AgX, post-processing configuration."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eco_explore.world import envlight, post  # noqa: E402
from eco_explore.world import render_pipeline as rp  # noqa: E402


def _amazon():
    return json.loads((ROOT / "assets/data/ecosystems/amazon.json").read_text())["visual"]


def test_uniform_environment_gives_unit_irradiance():
    _, d = envlight.build_environment(_amazon())
    sh = envlight.project_sh(np.ones(d.shape), d)
    for n in [(0, 0, 1), (0, 0, -1), (1, 0, 0), (0.6, 0, 0.8)]:
        assert np.allclose(envlight.eval_sh(sh, n), 1.0, atol=0.02)


def test_rainforest_light_comes_from_above_and_is_green():
    sh = envlight.environment_sh(_amazon())
    up, down = envlight.eval_sh(sh, (0, 0, 1)), envlight.eval_sh(sh, (0, 0, -1))
    assert up.sum() > 2 * down.sum()
    assert up[1] > up[0] and up[1] > up[2]       # canopy light is green


def test_sun_direction_matches_the_sky_sprite_convention():
    d = envlight.sun_direction((35, -30, 0))
    assert math.isclose(np.linalg.norm(d), 1.0, rel_tol=1e-6)
    assert math.isclose(d[2], math.sin(math.radians(30)), rel_tol=1e-6)   # 30 degrees above the horizon


def test_all_shaders_target_glsl_120():
    for src in list(post.ALL_FRAGS.values()) + [post.VERT, rp.FRAG]:
        assert src.lstrip().startswith("#version 120")
    for name in ("sh_coef[9]", "ibl_strength", "tone_mode", "aerial", "cam_pos"):
        assert name in rp.FRAG


def test_amazon_cinematic_config_is_complete():
    cin = _amazon()["cinematic"]
    assert cin["tone_mapping"] == "agx"
    assert set(cin["post"]) <= set(post.DEFAULTS)                         # no misspelt keys
    assert {"count", "length", "strength"} <= set(cin["shafts"])
