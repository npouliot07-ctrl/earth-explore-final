"""Automated in-app benchmark capture: screenshots + performance.

Opens EARTH EXPLORE's benchmark screen (the real application: its terrain,
lighting, fog, shadows and HUD), photographs every benchmark animal from eight
angles, shoots comparisons with the current procedural style, and measures
frame times with 3, 15 and 30 GLB animals vs. the same counts of procedural
animals.

    xvfb-run -s "-screen 0 1600x900x24" python tools/benchmark_capture.py [out_dir]
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"

from capture import run  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "benchmark" / "app"
VIEW_ORDER = ["three_quarter", "front", "left", "right", "back", "face", "legs", "top"]
results = {"models": {}, "performance": []}


def steps():
    out = []

    def open_bench(app, shot):
        app.settings["guided_mode"] = False
        return 3.0

    out.append(open_bench)

    def model_steps(i):
        def sel(app, shot):
            scr = app.screen
            if i >= len(scr.loaded):
                return 0.1
            scr.select(i)
            results["models"][scr.loaded[i].info.id] = scr.loaded[i].stats
            return 0.5
        seq = [sel]
        for v in VIEW_ORDER:
            def view(app, shot, v=v):
                if i < len(app.screen.loaded):
                    app.screen.apply_view(v, instant=True)
                return 1.0

            def snap(app, shot, v=v):
                if i < len(app.screen.loaded):
                    shot(f"app_{app.screen.loaded[i].info.id}_{v}")
                return 0.1
            seq += [view, snap]
        return seq

    for i in range(3):
        out += model_steps(i)

    def compare(app, shot):
        scr = app.screen
        if not scr.compare_on:
            scr.toggle_compare()
        return 0.3

    out.append(compare)
    for i in range(3):
        def cview(app, shot, i=i):
            scr = app.screen
            if i < len(scr.loaded):
                scr.select(i)
                scr.apply_view("left", instant=True)
                lm = scr.loaded[i]
                scr.cam.goal["dist"] = scr.cam.dist = lm.info.height_m * 6.0
                scr._fixed_target = (lm.node.getX() + lm.info.height_m * 0.9, lm.node.getY(), lm.node.getZ() + lm.info.height_m * 0.45)
            return 1.0

        def csnap(app, shot, i=i):
            if i < len(app.screen.loaded):
                shot(f"app_compare_{app.screen.loaded[i].info.id}")
            return 0.1
        out += [cview, csnap]

    def lineup(app, shot):
        scr = app.screen
        scr.cam.goal.update(yaw=160, pitch=14, dist=15)
        scr.cam.yaw, scr.cam.pitch, scr.cam.dist = 160, 14, 15
        scr._fixed_target = (0.8, 0, scr.loaded[0].node.getZ() + 0.6) if scr.loaded else (0, 0, 1)
        return 1.2

    out += [lineup, lambda app, shot: shot("app_lineup")]

    def hide_compare(app, shot):
        if app.screen.compare_on:
            app.screen.toggle_compare()
        app.screen.cam.goal.update(yaw=150, pitch=24, dist=34)
        app.screen.cam.yaw, app.screen.cam.pitch, app.screen.cam.dist = 150, 24, 34
        app.screen._fixed_target = (0, 0, 1)
        return 1.0

    out.append(hide_compare)

    def measure(label, copies, procedural=False):
        def setup(app, shot):
            scr = app.screen
            if procedural:
                scr.stress_procedural(copies)
                for lm in scr.loaded:
                    lm.node.hide()
            else:
                for lm in scr.loaded:
                    lm.node.show()
                for n in scr.compare_nodes:
                    n.hide()
                scr.stress(copies)
            scr._frame_times.clear()
            return 4.0

        def record(app, shot):
            scr = app.screen
            fs = scr.frame_stats()
            n_animals = len(scr.instances) + (0 if procedural else len(scr.loaded))
            entry = {"label": label, "animals": n_animals, "scene_triangles": scr.scene_triangles(), **fs}
            results["performance"].append(entry)
            print("PERF", json.dumps(entry), flush=True)
            shot(f"app_perf_{label}")
            return 0.1
        return [setup, record]

    out += measure("glb_3", 0)
    out += measure("glb_15", 4)
    out += measure("glb_30", 9)
    out += measure("procedural_3", 1, procedural=True)
    out += measure("procedural_30", 10, procedural=True)

    def finish(app, shot):
        (OUT / "app_results.json").write_text(json.dumps(results, indent=2))
        return 0.1

    out.append(finish)
    return out


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    errs = run(steps(), size=(1600, 900), out=OUT, start_screen="benchmark")
    print("ERRORS:", errs or "none")
    sys.exit(1 if errs else 0)
