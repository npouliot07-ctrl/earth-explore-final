"""Tests for the realistic renderer and level-of-detail helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eco_explore.world import render_pipeline as rp  # noqa: E402
from eco_explore.world.lod import switch_distances  # noqa: E402


def test_shaders_use_panda3d_1_10_texture_names():
    # Panda3D 1.10 only binds p3d_TextureModulate / Selector / Normal; other names silently fail.
    for src in (rp.VERT, rp.FRAG, rp.SHADOW_VERT, rp.SHADOW_FRAG):
        assert "p3d_TextureBaseColor" not in src
        assert "p3d_TextureMetalRoughness" not in src
        assert src.lstrip().startswith("#version 120")   # runs on macOS's default OpenGL context


def test_hemisphere_tints_are_bright_and_neutral_enough():
    t = rp._rel_tint((0.24, 0.37, 0.55), (0.5, 0.5, 0.5))
    assert all(0.5 <= c <= 2.0 for c in t)


@pytest.mark.parametrize("height", [0.3, 0.55, 1.25, 1.6, 5.5])
def test_lod_switches_are_contiguous_and_scale_with_size(height):
    for n in (1, 2, 3):
        sw = switch_distances(height, n)
        assert len(sw) == n
        assert sw[0][1] == 0.0
        assert sw[-1][0] >= 2000.0
        for (far, near), (far2, near2) in zip(sw, sw[1:]):
            assert far == near2 and far > near
    assert switch_distances(5.5, 3)[0][0] > switch_distances(0.3, 3)[0][0]


def _command():
    script = [sys.executable, str(ROOT / "tools" / "check_renderer.py")]
    if os.environ.get("DISPLAY") or sys.platform in ("win32", "darwin"):
        return script
    if shutil.which("xvfb-run"):
        return ["xvfb-run", "-a", "-s", "-screen 0 640x480x24"] + script
    return None


def test_renderer_self_check_on_this_gpu():
    cmd = _command()
    if cmd is None:
        pytest.skip("no display available")
    env = dict(os.environ, ALSOFT_DRIVERS="null")
    env.pop("ECO_EXPLORE_RENDERER", None)
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    out = proc.stdout + proc.stderr
    assert "RENDERER OK" in out, out[-2000:]
