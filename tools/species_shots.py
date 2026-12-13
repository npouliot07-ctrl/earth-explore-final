"""Photograph every species of one ecosystem up close, through the app's own follow camera.

    xvfb-run -s "-screen 0 1600x900x24" python tools/species_shots.py savannah [--out DIR]

For each species, one individual is selected (as a click would), the camera follows it for a few
seconds, and a screenshot is saved as ``<eco>_<species>.png``. The console reports whether each
species used its generated 3D model (and whether rigged/animated) or the procedural fallback.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"
os.environ.setdefault("ECO_EXPLORE_LOG", "none")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("eco")
    ap.add_argument("--out", default=str(ROOT / "docs" / "species_audit"))
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--wait", type=float, default=3.0)
    ap.add_argument("--only", default="", help="comma-separated species ids")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from eco_explore.app import configure_panda
    w, h = (int(v) for v in a.size.split("x"))
    configure_panda(w, h, False, vsync=False, msaa=0)
    from eco_explore.app import EcoExploreApp
    app = EcoExploreApp(start_screen="globe")
    app.show_screen("environment", instant=True, eco_id=a.eco)
    st = {"phase": "load", "t": 0.0, "queue": None, "cur": None}

    def tick(task):
        from direct.showbase.ShowBaseGlobal import globalClock
        st["t"] += min(globalClock.getDt(), 0.1)
        scr = app.screen
        if st["phase"] == "load":
            if getattr(scr, "biome", None) is not None and not getattr(app, "_tr", {}).get("phase") and st["t"] > 4:
                st["queue"] = list(dict.fromkeys(o.species.id for o in app.sim.organisms))
                if a.only:
                    st["queue"] = [q for q in st["queue"] if q in a.only.split(",")]
                st["phase"], st["t"] = "next", 0.0
            return task.cont
        if st["phase"] == "next":
            if not st["queue"]:
                app.userExit()
                return task.done
            sid = st["queue"].pop(0)
            alive = [o for o in app.sim.organisms if o.species.id == sid and o.alive]
            if not alive:
                print(f"{sid:24s} none alive")
                return task.cont
            o = max(alive, key=lambda o: o.energy)            # a healthy one, likely to stay alive
            st["cur"] = o
            scr.select(o.id)
            st["phase"], st["t"] = "wait", 0.0
            return task.cont
        if st["phase"] == "wait" and st["t"] > a.wait:
            o = st["cur"]
            view = scr.views.get(o.id)
            kind = "missing view"
            if view is not None:
                model = getattr(view, "model", view)
                glb = getattr(model, "glb", False)
                anim = getattr(model, "anim", None)
                kind = ("generated model" + (", rigged" if anim else ", static")) if glb else "PROCEDURAL fallback"
            name = f"{a.eco}_{o.species.id}.png"
            app.screenshot(str(out / name), defaultFilename=False)
            print(f"{o.species.id:24s} {kind}", flush=True)
            st["phase"] = "next"
        return task.cont

    app.taskMgr.add(tick, "species-shots")
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
