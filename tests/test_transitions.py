"""Animated transition into an environment: loading screen with progress, clean fade, no errors."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.slow
def test_environment_loading_transition():
    script = [sys.executable, str(ROOT / "tools" / "transition_check.py"), "arctic", "savannah"]
    if not (os.environ.get("DISPLAY") or sys.platform in ("win32", "darwin")):
        if not shutil.which("xvfb-run"):
            pytest.skip("no display available for the GUI test")
        script = ["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24"] + script
    env = dict(os.environ, ALSOFT_DRIVERS="null", ECO_EXPLORE_SETTINGS="none")
    proc = subprocess.run(script, cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    out = proc.stdout + proc.stderr
    assert "TRANSITIONS OK" in out, out[-3000:]


@pytest.mark.slow
def test_guided_narration_starts_each_line_once():
    script = [sys.executable, str(ROOT / "tools" / "narration_check.py"), "savannah"]
    if not (os.environ.get("DISPLAY") or sys.platform in ("win32", "darwin")):
        if not shutil.which("xvfb-run"):
            pytest.skip("no display available for the GUI test")
        script = ["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24"] + script
    env = dict(os.environ, ALSOFT_DRIVERS="null", ECO_EXPLORE_SETTINGS="none", ECO_EXPLORE_LOG="none")
    proc = subprocess.run(script, cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    out = proc.stdout + proc.stderr
    assert "NARRATION OK" in out, out[-3000:]


@pytest.mark.slow
def test_every_animal_narrate_button():
    """All 24 species: the Narrate button plays that animal's own line, shows it, and never overlaps."""
    if len(list((ROOT / "assets" / "audio" / "narration").glob("*_sp_*.ogg"))) < 24:
        pytest.skip("voice files not downloaded (python tools/fetch_higgsfield_assets.py)")
    script = [sys.executable, str(ROOT / "tools" / "species_narration_check.py")]
    if not (os.environ.get("DISPLAY") or sys.platform in ("win32", "darwin")):
        if not shutil.which("xvfb-run"):
            pytest.skip("no display available for the GUI test")
        script = ["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24"] + script
    env = dict(os.environ, ALSOFT_DRIVERS="null", ECO_EXPLORE_SETTINGS="none", ECO_EXPLORE_LOG="none")
    proc = subprocess.run(script, cwd=ROOT, env=env, capture_output=True, text=True, timeout=1500)
    out = proc.stdout + proc.stderr
    assert "SPECIES NARRATION OK" in out, out[-3000:]


def test_buttons_are_silent():
    """No hover or click sounds anywhere: the two files are gone and no widget asks for them."""
    assert not (ROOT / "assets" / "audio" / "sfx" / "click.ogg").exists()
    assert not (ROOT / "assets" / "audio" / "sfx" / "hover.ogg").exists()
    for f in (ROOT / "eco_explore").rglob("*.py"):
        src = f.read_text()
        assert 'sfx.get("hover")' not in src and 'sfx.get("click")' not in src, f.name


@pytest.mark.slow
def test_lab_changes_over_time():
    """The Lab really progresses: day, populations, charts and the 'what changed' summary move; pause
    freezes it, resume restarts it, a drought lowers plant food and reset returns to day 0."""
    script = [sys.executable, str(ROOT / "tools" / "lab_check.py"), "savannah", "--seconds", "18"]
    if not (os.environ.get("DISPLAY") or sys.platform in ("win32", "darwin")):
        if not shutil.which("xvfb-run"):
            pytest.skip("no display available for the GUI test")
        script = ["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24"] + script
    env = dict(os.environ, ALSOFT_DRIVERS="null", ECO_EXPLORE_SETTINGS="none", ECO_EXPLORE_LOG="none")
    proc = subprocess.run(script, cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
    out = proc.stdout + proc.stderr
    assert "LAB OK" in out, out[-3000:]


def test_no_subtitles():
    """Narration is audio only: no subtitle layer, setting or caption code remains."""
    src = (ROOT / "eco_explore" / "app.py").read_text()
    assert "sub_root" not in src and "_show_subtitle" not in src and '"subtitles"' not in src
    assert '"subtitles"' not in (ROOT / "eco_explore" / "config.py").read_text()


def test_opening_headphones_card():
    """The 'wear headphones' card opens the app, delays the spoken welcome, and can be skipped."""
    script = [sys.executable, str(ROOT / "tools" / "splash_check.py")]
    if not (os.environ.get("DISPLAY") or sys.platform in ("win32", "darwin")):
        if not shutil.which("xvfb-run"):
            pytest.skip("no display available for the GUI test")
        script = ["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24"] + script
    env = dict(os.environ, ALSOFT_DRIVERS="null", ECO_EXPLORE_SETTINGS="none", ECO_EXPLORE_LOG="none")
    proc = subprocess.run(script, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    out = proc.stdout + proc.stderr
    assert "SPLASH OK" in out, out[-3000:]
