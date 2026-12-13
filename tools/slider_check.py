"""Drag every slider with the real (X server) mouse and check that its value and setting change.

    xvfb-run -a -s "-screen 0 2000x1200x24" python tools/slider_check.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("ECO_EXPLORE_POST", "off")
import ui_audit as U  # noqa: E402
from eco_explore.app import configure_panda  # noqa: E402


def main() -> int:
    configure_panda(1280, 800, vsync=False, msaa=0)
    from panda3d.core import loadPrcFileData
    loadPrcFileData("sl", "win-origin 0 0\n")
    from eco_explore.app import EcoExploreApp
    from direct.gui.DirectSlider import DirectSlider
    app = EcoExploreApp(start_screen="globe")
    mouse = U.XMouse()
    results, queue = [], []

    def sliders():
        items, _ = U.collect(app)
        out = []
        for it in items:
            g = it["gui"]
            if isinstance(g, DirectSlider) and it["interactive"]:
                out.append(g)
        return out

    def drag(state):
        """Queue a real press-move-release on each slider's thumb, one event per frame."""
        from Xlib import X
        ss = sliders()
        print(f"[{state}] {len(ss)} sliders", flush=True)
        plan = []
        for g in ss:
            node = g.thumb.node()
            if not node.hasFrame():
                plan.append((lambda: (print("  FAIL slider thumb has no clickable frame"), results.append(False)), 0.0))
                continue
            ctx = {}

            def start(g=g, ctx=ctx):
                f = g.thumb.node().getFrame()
                r = U._rect(app, g.thumb, f[0], f[1], f[2], f[3])
                ctx["cx"], ctx["cy"] = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
                ctx["before"] = g.guiItem.getValue()
                lo, hi = g["range"]
                ctx["dx"] = 90 if (ctx["before"] - lo) < (hi - lo) / 2 else -90
                mouse.move(ctx["cx"], ctx["cy"])

            def press():
                mouse.xtest.fake_input(mouse.d, X.ButtonPress, 1)
                mouse.d.sync()

            def release():
                mouse.xtest.fake_input(mouse.d, X.ButtonRelease, 1)
                mouse.d.sync()

            def measure(g=g, ctx=ctx):
                after = g.guiItem.getValue()
                ok = abs(after - ctx["before"]) > 1e-3 and (after - ctx["before"]) * ctx["dx"] > 0
                results.append(ok)
                print(f"  {'ok  ' if ok else 'FAIL'} slider {ctx['before']:.3f} -> {after:.3f}", flush=True)

            plan += [(start, 0.15), (press, 0.1)]
            for k in range(1, 11):
                plan.append(((lambda k=k, ctx=ctx: mouse.move(ctx["cx"] + ctx["dx"] * k / 10, ctx["cy"])), 0.04))
            plan += [(release, 0.15), (measure, 0.0)]
        steps[0:0] = plan

    def settings_values():
        return {k: app.settings[k] for k in ("master_volume", "ambient_volume", "music_volume", "narration_volume", "sfx_volume")}

    snap = {}
    steps = [(lambda: U._env(app), 3.0), (lambda: app.show_screen("lab", instant=True, eco_id="amazon"), 2.0),
             (lambda: app.screen.compare_toggle.set(True, notify=True), 1.0),
             (lambda: snap.update(water=app.screen.lab.b.sim.conditions.water, temp=app.screen.lab.b.sim.conditions.temperature), 0.1),
             (lambda: drag("lab"), 0.5),
             (lambda: results.append(app.screen.lab.b.sim.conditions.water != snap["water"]
                                     or app.screen.lab.b.sim.conditions.temperature != snap["temp"]), 0.1),
             (lambda: print("  lab scenario B conditions changed:", results[-1], flush=True), 0.1),
             (lambda: app.show_screen("globe", instant=True), 1.5), (lambda: app.toggle_settings(), 1.0),
             (lambda: snap.update(s=settings_values()), 0.1), (lambda: drag("settings"), 0.5),
             (lambda: results.append(settings_values() != snap["s"]), 0.1),
             (lambda: print("  settings volumes changed:", snap["s"], "->", settings_values(), flush=True), 0.1)]
    st = {"w": 0}

    def tick(task):
        if st["w"] > 0:
            st["w"] -= globalClock.getDt()  # noqa: F821
            return task.cont
        if not steps:
            print("SLIDERS OK" if all(results) else "SLIDER PROBLEMS", flush=True)
            app.userExit()
            return task.done
        f, w = steps.pop(0)
        f()
        st["w"] = w
        return task.cont

    app.taskMgr.add(tick, "sl", sort=100)
    try:
        app.run()
    except SystemExit:
        pass
    return 0


if __name__ == "__main__":
    main()
