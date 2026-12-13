"""End-to-end GUI test: runs the scripted user journey in a real window.

The tour (tools/capture.py) opens every screen, drives the controls and
asserts on the results (narration starts, favourites save, pausing and speed
work, 3D views stay in sync with the simulation, lab sliders change the right
scenario, reset restores day 0...). It needs an OpenGL display; on Linux CI it
runs under xvfb-run. Skipped automatically when no display is available.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _command():
    script = [sys.executable, str(ROOT / "tools" / "capture.py"), "tour"]
    if os.environ.get("DISPLAY") or sys.platform in ("win32", "darwin"):
        return script
    if shutil.which("xvfb-run"):
        return ["xvfb-run", "-a", "-s", "-screen 0 1600x900x24"] + script
    return None


@pytest.mark.slow
def test_full_user_journey(tmp_path):
    cmd = _command()
    if cmd is None:
        pytest.skip("no display available for the GUI test")
    env = dict(os.environ, ALSOFT_DRIVERS="null", ECO_EXPLORE_SETTINGS="none")
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    out = proc.stdout + proc.stderr
    assert "ERRORS: none" in out, out[-3000:]
    assert proc.returncode == 0
