"""Photograph each 3D environment from fixed viewpoints, with the interface hidden.

Used to audit and compare environment art before/after a change:

    xvfb-run -s "-screen 0 1280x720x24" python tools/env_shots.py [eco ...] [--out DIR] [--tag before]

For every ecosystem it waits until the world has finished loading and settled, then takes:

* ``wide``   - establishing shot from high up (composition, landmarks, horizon)
* ``mid``    - the default exploring view (what a visitor sees first)
* ``ground`` - low, close to the ground (ground textures, small plants, clutter)
* ``look``   - eye-level view towards the horizon (silhouettes, density, atmosphere)

Shots land in ``DIR/<tag>_<eco>_<view>.jpg`` plus a contact sheet ``DIR/<tag>_sheet.jpg``.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"

VIEWS = {  # yaw, pitch, dist, target height offset
    "wide": (35.0, 32.0, 70.0, 2.0),
    "mid": (None, None, None, None),
    "ground": (120.0, 6.0, 9.0, 1.2),
    "look": (220.0, 2.5, 16.0, 1.8),
    "horizon": (300.0, 7.0, 60.0, 9.0),      # raised, looking out over the edge of the map to the ranges
}
ECOS = ["amazon", "savannah", "arctic", "coral_reef"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ecos", nargs="*", default=ECOS)
    ap.add_argument("--out", default=str(ROOT / "docs" / "env_audit"))
    ap.add_argument("--tag", default="now")
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--views", default="", help="comma-separated subset of " + ", ".join(VIEWS))
    a = ap.parse_args()
    views = [v for v in a.views.split(",") if v] or list(VIEWS)
    w, h = (int(v) for v in a.size.split("x"))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from eco_explore.app import configure_panda
    configure_panda(w, h, vsync=False, msaa=4)
    from eco_explore.app import EcoExploreApp
    app = EcoExploreApp(start_screen="globe")
    queue = list(a.ecos)
    st = {"eco": None, "phase": "start", "t": 0.0, "views": [], "taken": []}

    def shot(name):
        app.graphicsEngine.renderFrame()
        app.graphicsEngine.renderFrame()
        p = out / f"{a.tag}_{st['eco']}_{name}.png"
        app.screenshot(str(p), defaultFilename=False)
        try:                                            # keep the audit folder small: JPEG, not PNG
            from PIL import Image
            jpg = p.with_suffix(".jpg")
            Image.open(p).convert("RGB").save(jpg, quality=88)
            p.unlink()
            p = jpg
        except Exception:                               # noqa: BLE001 - keep the PNG
            pass
        st["taken"].append(p)
        try:                                            # resident memory, to spot growth from world to world
            rss = next(int(l.split()[1]) for l in open("/proc/self/status") if l.startswith("VmRSS")) / 1e6
            print(f"shot {p.name}  (memory {rss:.2f} GB)", flush=True)
        except (OSError, StopIteration):
            pass
        print("shot", p.name, flush=True)

    def tick(task):
        dt = min(globalClock.getDt(), 0.1)  # noqa: F821
        st["t"] += dt
        scr = app.screen
        if st["phase"] == "start":
            if not queue:
                app.userExit()
                return task.done
            st["eco"] = queue.pop(0)
            app.show_screen("intro", instant=True, eco_id=st["eco"])
            app.screen.enter_environment()
            st.update(phase="loading", t=0.0)
        elif st["phase"] == "loading":
            if not app.transitioning and getattr(scr, "cam", None) is not None and st["t"] > 1.0:
                app.aspect2d.hide()
                if hasattr(scr, "set_paused"):
                    pass
                st.update(phase="views", t=0.0, views=list(views))
        elif st["phase"] == "views":
            if st["t"] < 0.15:
                return task.cont
            if not st["views"]:
                app.aspect2d.show()
                app.show_screen("globe", instant=True)
                st.update(phase="start", t=0.0)
                return task.cont
            view = st["views"][0]
            cam = scr.cam
            yaw, pitch, dist, tz = VIEWS[view]
            if st.get("set") != view:
                if yaw is not None:
                    gz = scr.biome.ground_height(0.0, 0.0)
                    cam.goal.update(yaw=yaw, pitch=pitch, dist=dist, target=[0.0, 0.0, gz + tz])
                    cam.yaw, cam.pitch, cam.dist = yaw, pitch, dist
                    cam.target = [0.0, 0.0, gz + tz]
                st["set"] = view
                st["t"] = 0.0
                return task.cont
            if st["t"] > 2.5:                 # let LODs, fades and shadows settle
                shot(view)
                st["views"].pop(0)
                st["set"] = None
                st["t"] = 0.0
        return task.cont

    app.taskMgr.add(tick, "env-shots", sort=50)
    t0 = time.time()
    try:
        app.run()
    except SystemExit:
        pass
    print(f"done in {time.time() - t0:.0f} s", flush=True)
    try:
        from PIL import Image
        ims = [Image.open(p).convert("RGB") for p in st["taken"]]
        if ims:
            tw, th = 480, 270
            cols = len(VIEWS)
            rows = (len(ims) + cols - 1) // cols
            sheet = Image.new("RGB", (cols * tw, rows * th), (10, 10, 10))
            for i, im in enumerate(ims):
                sheet.paste(im.resize((tw, th)), ((i % cols) * tw, (i // cols) * th))
            sheet.save(out / f"{a.tag}_sheet.jpg", quality=85)
    except Exception as exc:  # pragma: no cover
        print("sheet failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
