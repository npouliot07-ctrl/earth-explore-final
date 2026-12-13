"""Render preview images and species portraits from the app's own 3D scenes.

These are the *fallback* images used by the globe markers, information panels
and the introduction screen when the Higgsfield photography has not been
downloaded (see tools/fetch_higgsfield_assets.py), and the species portraits
used throughout the UI.

    xvfb-run -s "-screen 0 1600x900x24" python tools/render_previews.py     (Linux, headless)
    python tools/render_previews.py                                        (desktop)
    python tools/render_previews.py --portraits                            (species portraits only)

Portraits are taken of the model the app really draws: the Higgsfield 3D animal when
``assets/models/<id>.glb`` is installed (the procedural model only as a fallback), lit by a
key, fill and rim light, with the ecosystem's colours in the background.
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"   # never read or write the user's settings

from capture import run  # noqa: E402

PREVIEWS = ROOT / "assets" / "images" / "previews"
SPECIES = ROOT / "assets" / "images" / "species"

SHOTS = {
    # eco id: (camera target, yaw, pitch, distance)
    "amazon": ((0, 0, 2), 150, 6, 13),
    "savannah": ((0, 0, 1), 140, 9, 46),
    "arctic": ((0, 10, 1), 20, 8, 40),
    "coral_reef": ((0, 0, 1), 60, 8, 24),
}


def frame_subject(im, size: int, pad: float = 0.1):
    """Square crop around the animal (everything that differs from the plain background), with a margin,
    so the round portrait icons show the animal large and centred."""
    import numpy as np
    from PIL import Image
    a = np.asarray(im, float)
    bg = np.median(np.concatenate([a[:8].reshape(-1, 3), a[-8:].reshape(-1, 3)]), 0)
    mask = np.abs(a - bg).max(2) > 18
    ys, xs = np.nonzero(mask)
    if len(xs) < 50:
        side = min(im.size)
        cx, cy = im.size[0] / 2, im.size[1] / 2
    else:
        x0, x1, y0, y1 = np.percentile(xs, 0.05), np.percentile(xs, 99.95), np.percentile(ys, 0.05), np.percentile(ys, 99.95)
        # The icons are round: the whole box must fit inside the circle, not only the square.
        side = max(max(x1 - x0, y1 - y0) * (1 + 2 * pad), float(np.hypot(x1 - x0, y1 - y0)) * 1.03)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    side = min(side, min(im.size))
    cx = min(max(cx, side / 2), im.size[0] - side / 2)
    cy = min(max(cy, side / 2), im.size[1] - side / 2)
    box = tuple(int(round(v)) for v in (cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2))
    return im.crop(box).resize((size, size), Image.LANCZOS)


def steps(portraits_only: bool = False):
    out = []

    def make_env(eco_id):
        def f(app, shot):
            app.settings["guided_mode"] = False
            app.show_screen("environment", instant=True, eco_id=eco_id)
            scr = app.screen
            app.sim.step(3)
            scr.paused = True
            target, yaw, pitch, dist = SHOTS[eco_id]
            scr.cam.goal.update(yaw=yaw, pitch=pitch, dist=dist, target=list(target))
            scr.cam.yaw, scr.cam.pitch, scr.cam.dist = yaw, pitch, dist
            scr.cam.target = list(target)
            app.aspect2d.hide()
            return 2.5
        return f

    def save_preview(eco_id):
        def f(app, shot):
            from PIL import Image
            PREVIEWS.mkdir(parents=True, exist_ok=True)
            tmp = PREVIEWS / f"_{eco_id}.png"
            app.graphicsEngine.renderFrame()
            app.screenshot(str(tmp), defaultFilename=False)
            Image.open(tmp).convert("RGB").save(PREVIEWS / f"{eco_id}.jpg", quality=90)
            tmp.unlink()
            print("preview", eco_id, flush=True)
            return 0.1
        return f

    def portraits(eco_id):
        def f(app, shot):
            from PIL import Image
            from panda3d.core import AmbientLight, DirectionalLight, Vec4
            from eco_explore.world.creatures import CreatureModel
            SPECIES.mkdir(parents=True, exist_ok=True)
            scr = app.screen
            eco = app.eco_by_id[eco_id]
            scr.scene.hide()
            studio = app.render.attachNewNode("studio")
            sun = DirectionalLight("key")
            sun.setColor(Vec4(1.25, 1.18, 1.08, 1))
            sun_np = studio.attachNewNode(sun)
            sun_np.setHpr(35, -30, 0)
            fill = DirectionalLight("fill-light")
            fill.setColor(Vec4(0.35, 0.4, 0.48, 1))
            fill_np = studio.attachNewNode(fill)
            fill_np.setHpr(-120, -15, 0)
            rim = DirectionalLight("rim")
            rim.setColor(Vec4(0.5, 0.5, 0.55, 1))
            rim_np = studio.attachNewNode(rim)
            rim_np.setHpr(200, -10, 0)
            amb = AmbientLight("ambient")
            amb.setColor(Vec4(0.42, 0.43, 0.46, 1))
            amb_np = studio.attachNewNode(amb)
            for l in (sun_np, fill_np, rim_np, amb_np):
                studio.setLight(l)
            studio.setShaderAuto()
            fc = eco.visual.get("fog_color", (0.3, 0.3, 0.3))
            app.setBackgroundColor(fc[0] * 0.55, fc[1] * 0.55, fc[2] * 0.55, 1)
            lens = app.camLens
            for s in eco.species:
                model = CreatureModel(s, eco_id)
                model.root.reparentTo(studio)
                model.root.setScale(1.0)
                b = model.root.getTightBounds()
                center = (b[0] + b[1]) * 0.5
                size = max((b[1] - b[0]).length(), 0.5)
                d = size * 1.7
                app.camera.setPos(center.x + d * 0.75, center.y + d * 0.95, center.z + d * 0.3)
                app.camera.lookAt(center.x, center.y + size * 0.15, center.z)
                lens.setFov(40)
                app.graphicsEngine.renderFrame()
                app.graphicsEngine.renderFrame()
                tmp = SPECIES / "_tmp.png"
                app.screenshot(str(tmp), defaultFilename=False)
                im = frame_subject(Image.open(tmp).convert("RGB"), 384)
                im.save(SPECIES / f"{eco_id}_{s.id}.png")
                tmp.unlink()
                model.root.removeNode()
                print("portrait", eco_id, s.id, "Higgsfield model" if model.glb else "PROCEDURAL fallback", flush=True)
            studio.removeNode()
            scr.scene.show()
            app.aspect2d.show()
            return 0.1
        return f

    for eco_id in SHOTS:
        out += [make_env(eco_id)] + ([] if portraits_only else [save_preview(eco_id)]) + [portraits(eco_id)]
    return out


if __name__ == "__main__":
    errs = run(steps("--portraits" in sys.argv), size=(1600, 900))
    print("ERRORS:", errs or "none")
    sys.exit(1 if errs else 0)
