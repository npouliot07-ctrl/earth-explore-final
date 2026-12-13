"""Line up generated environment assets and photograph them with the app's own renderer and loader.

    xvfb-run -s "-screen 0 1280x720x24" python tools/envgen/preview.py arctic [--eco arctic] [--out FILE]

Loads each asset through ``scan_assets.load_scan`` (the code path the environments use), lights it with
the ecosystem's sun, ambient and sky settings and the realistic shader, and saves one image - so
orientation, scale, maps and normal maps are checked exactly as the app will show them.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("ALSOFT_DRIVERS", "null")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("assets", nargs="+", help="asset ids or a set name from build.py")
    ap.add_argument("--eco", default="arctic")
    ap.add_argument("--out", default=None)
    ap.add_argument("--size", default="1600x900")
    a = ap.parse_args()
    ids = []
    for x in a.assets:
        if (ROOT / "assets" / "env" / x).exists():
            ids.append(x)
        else:
            ids += sorted(p.name for p in (ROOT / "assets" / "env").glob(f"{x}_*"))
    w, h = (int(v) for v in a.size.split("x"))
    from panda3d.core import (AmbientLight, CardMaker, DirectionalLight, Vec4, loadPrcFileData)
    loadPrcFileData("pv", f"win-size {w} {h}\nframebuffer-multisample 1\nmultisamples 4\nsync-video false\n"
                          "audio-library-name null\n")
    from direct.showbase.ShowBase import ShowBase
    base = ShowBase()
    from eco_explore.world import render_pipeline as rp, scan_assets
    vis = json.loads((ROOT / "assets" / "data" / "ecosystems" / f"{a.eco}.json").read_text())["visual"]
    sky = vis.get("sky_horizon", (0.7, 0.75, 0.8))
    base.setBackgroundColor(*sky, 1)
    scene = base.render.attachNewNode("scene")
    sun = DirectionalLight("sun")
    c, k = vis.get("sun_color", (1, 1, 1)), float(vis.get("sun_strength", 1.0))
    sun.setColor(Vec4(c[0] * k, c[1] * k, c[2] * k, 1))
    sun_np = scene.attachNewNode(sun)
    sun_np.setHpr(-35, -38, 0)
    amb = AmbientLight("amb")
    am = vis.get("ambient", (0.4, 0.4, 0.45))
    amb.setColor(Vec4(*am, 1))
    scene.setLight(sun_np)
    scene.setLight(scene.attachNewNode(amb))
    lit = rp.NaturalLighting(scene, vis, "medium", False)
    lit.apply()
    cm = CardMaker("ground")
    cm.setFrame(-80, 80, -80, 80)
    g = scene.attachNewNode(cm.generate())
    g.setP(-90)
    gcol = (vis.get("ground") or [[0.5, 0.5, 0.5]])[0]
    g.setColor(*gcol, 1)
    # Lay the assets out in a row, spaced by their footprint, biggest at the back.
    infos = [(i, scan_assets._asset(i)) for i in ids]
    infos = [p for p in infos if p[1]["lods"]]          # surfaces have no mesh
    infos.sort(key=lambda p: -max(p[1]["lods"][0]["size_m"]))
    cols = max(1, math.ceil(math.sqrt(len(infos) * 1.8)))
    x = y = 0.0
    row_depth = 0.0
    xs = []
    for n, (aid, info) in enumerate(infos):
        sx, sy, sz = info["lods"][0]["size_m"]
        if n and n % cols == 0:
            y -= row_depth + 0.8
            x, row_depth = 0.0, 0.0
        m = scan_assets.load_scan(aid).copyTo(scene)
        m.setPos(x + sx / 2, y - sy / 2, 0)
        m.setH(20)
        xs.append(x + sx)
        x += sx + 0.8
        row_depth = max(row_depth, sy)
    width = max(xs)
    depth = -y + row_depth
    scene.setX(-width / 2)
    scene.setY(depth / 2)
    g.setPos(width / 2, -depth / 2, 0)
    tall = max(i[1]["lods"][0]["size_m"][2] for i in infos)
    d = max(width, depth, tall * 2.2) * 0.95 + 3
    base.disableMouse()
    base.camLens.setFov(45)
    base.camera.setPos(0, -d * 0.95, d * 0.55)
    base.camera.lookAt(0, 0, tall * 0.4)
    out = Path(a.out or ROOT / "docs" / "env_audit" / f"assets_{'_'.join(a.assets)}.jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        base.graphicsEngine.renderFrame()
    base.screenshot(str(out), defaultFilename=False)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
