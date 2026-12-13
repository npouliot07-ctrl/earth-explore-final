"""Check the opening 'wear headphones' card: it appears, holds the spoken welcome until it has gone,
closes by itself, and any key or click skips it early. Prints SPLASH OK on success.

    xvfb-run -a python tools/splash_check.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"

FPS = 30


def main() -> int:
    from eco_explore.app import configure_panda
    configure_panda(1280, 720, vsync=False, msaa=0)
    from panda3d.core import ClockObject
    from eco_explore.app import EcoExploreApp

    clock = ClockObject.getGlobalClock()
    clock.setMode(ClockObject.MNonRealTime)
    clock.setFrameRate(FPS)
    problems = []

    def run(seconds):
        for _ in range(int(seconds * FPS)):
            app.taskMgr.step()

    app = EcoExploreApp(start_screen="globe", splash=True)
    run(0.2)
    if app.splash is None:
        problems.append("the card did not appear")
    run(3.0)
    if app.splash is None:
        problems.append("the card closed too early")
    if app.narrator.current is not None:
        problems.append(f"narration started under the card: {app.narrator.current.id}")
    app._mouse(1, True)                         # a click must skip the card, not reach the globe
    run(1.2)
    if app.splash is not None:
        problems.append("a click did not dismiss the card")
    run(2.0)
    if app.narrator.current is None or app.narrator.current.id != "globe_welcome":
        problems.append("the spoken welcome did not start after the card")

    # Without a click it closes on its own, and a key skips it too.
    app2_ok = True
    app._show_splash()
    run(app.SPLASH_HOLD + 2.4)
    if app.splash is not None:
        problems.append("the card did not close by itself")
        app2_ok = False
    if app2_ok:
        app._show_splash()
        run(0.5)
        app._keystroke("space")
        run(1.2)
        if app.splash is not None:
            problems.append("a key press did not dismiss the card")

    for p in problems:
        print("PROBLEM:", p)
    print("SPLASH OK" if not problems else "SPLASH FAILED")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
