"""Real playback check of narration and ambient audio (runs tools/audio_check.py in its own process)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_narration_and_ambient_playback():
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed to make test clips")
    env = dict(os.environ, ALSOFT_DRIVERS=os.environ.get("ALSOFT_DRIVERS", "null"))
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "audio_check.py")], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=240)
    out = proc.stdout
    if "no audio device" in out:
        pytest.skip("no audio device")
    assert "AUDIO OK" in out, out[-3000:]
