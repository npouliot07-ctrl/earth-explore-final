"""Guided narration starts each line exactly once (globe welcome, then the environment's line).

    xvfb-run python tools/narration_check.py [eco]

Regression check for a bug that made the narrator silent on a real machine: the welcome and
environment lines were started from delayed tasks whose return value (True) told Panda3D to run the
task again, so the line restarted every frame. Prints NARRATION OK or the counts that went wrong.
"""

from __future__ import annotations

import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ.setdefault("ECO_EXPLORE_SETTINGS", "none")
os.environ.setdefault("ECO_EXPLORE_LOG", "none")


def main() -> int:
    eco = sys.argv[1] if len(sys.argv) > 1 else "savannah"
    from eco_explore.app import EcoExploreApp, configure_panda
    configure_panda(960, 540, False, vsync=False, msaa=0)
    app = EcoExploreApp(start_screen="globe")
    app.settings["guided_mode"] = True
    starts = Counter()
    app.narrator.listeners.append(lambda e, line: e == "start" and starts.update([line.id]))
    env_line = app.eco_by_id[eco].narration["environment"]["id"]
    st = {"t0": time.time(), "phase": "globe", "loaded": None}

    def tick(task):
        t = time.time() - st["t0"]
        if st["phase"] == "globe" and t > 4.0:
            st["phase"] = "env"
            app.show_screen("environment", instant=True, eco_id=eco)
        elif st["phase"] == "env":
            if st["loaded"] is None and getattr(app.screen, "biome", None) is not None:
                st["loaded"] = time.time()
            if st["loaded"] is not None and time.time() - st["loaded"] > 5.0:
                app.userExit()
        if t > 400:
            app.userExit()
        return task.cont

    app.taskMgr.add(tick, "narration-check")
    try:
        app.run()
    except SystemExit:
        pass
    ok = starts["globe_welcome"] == 1 and starts[env_line] == 1
    print(f"starts: globe_welcome={starts['globe_welcome']} {env_line}={starts[env_line]}")
    print("NARRATION OK" if ok else "NARRATION FAILED: a line was started more than once (or never)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
