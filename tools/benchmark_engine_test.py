"""Render benchmark GLBs with EARTH EXPLORE's exact engine lighting setup.

Reproduces the Biome builder's renderer configuration - Panda3D auto-shader
(``setShaderAuto``), directional sun with a 2048 shadow map, ambient light and
exponential fog - using the values from an ecosystem JSON file. It checks that
the GLB materials render correctly in the *application's* shading pipeline (not
just in a PBR viewer) and measures frame time for growing numbers of animals.

    python tools/benchmark_engine_test.py eco.json out_dir model.glb:height:heading [...]
"""

from __future__ import annotations

import json
import math
import statistics
import sys
import time
from pathlib import Path


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    eco = json.loads(Path(argv[0]).read_text())
    out = Path(argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    specs = []
    for a in argv[2:]:
        path, h, hd = a.split(":")
        specs.append((Path(path).resolve(), float(h), float(hd)))
    vis = eco["visual"]

    from panda3d.core import (AmbientLight, CardMaker, DirectionalLight, Filename, Fog, Vec4, loadPrcFileData)
    loadPrcFileData("", "win-size 1280 720\naudio-library-name null\ntextures-power-2 none\nsync-video #f\n")
    from direct.showbase.ShowBase import ShowBase
    import gltf  # noqa: F401
    base = ShowBase()
    base.disableMouse()
    world = base.render.attachNewNode("world")

    # --- identical to eco_explore/world/biome.py: lights, shadows, fog -------------
    sun = DirectionalLight("sun")
    c, k = vis.get("sun_color", (1, 1, 1)), float(vis.get("sun_strength", 1.0))
    sun.setColor(Vec4(c[0] * k, c[1] * k, c[2] * k, 1))
    sun.setShadowCaster(True, 2048, 2048)
    sun.getLens().setFilmSize(40, 40)          # app uses 170 m for its 170 m world; scaled to this stage
    sun.getLens().setNearFar(-60, 60)
    sun_np = world.attachNewNode(sun)
    sun_np.setHpr(*vis.get("sun_hpr", (30, -45, 0)))
    amb = AmbientLight("ambient")
    a = vis.get("ambient", (0.4, 0.4, 0.45))
    amb.setColor(Vec4(a[0], a[1], a[2], 1))
    amb_np = world.attachNewNode(amb)
    world.setLight(sun_np)
    world.setLight(amb_np)
    world.setShaderAuto()
    fog = Fog("fog")
    fog.setMode(Fog.MExponential)
    fog.setColor(*vis.get("fog_color", (0.7, 0.75, 0.8)))
    fog.setExpDensity(float(vis.get("fog_density", 0.01)))
    world.attachNewNode(fog)
    world.setFog(fog)
    fc = vis.get("fog_color", (0.7, 0.75, 0.8))
    base.setBackgroundColor(fc[0], fc[1], fc[2], 1)
    cm = CardMaker("ground")
    cm.setFrame(-80, 80, -80, 80)
    ground = world.attachNewNode(cm.generate())
    ground.setP(-90)
    g = vis.get("ground", [[0.4, 0.4, 0.3]] * 3)[1]
    ground.setColor(g[0], g[1], g[2], 1)
    base.camLens.setFov(50)
    base.camLens.setNearFar(0.05, 400)

    # --- load + normalise like eco_explore/benchmark/models.py --------------------
    models = []
    for path, height, heading in specs:
        t0 = time.perf_counter()
        raw = base.loader.loadModel(Filename.fromOsSpecific(str(path)), noCache=True)
        load_s = time.perf_counter() - t0
        root = world.attachNewNode(path.stem)
        pivot = root.attachNewNode("orient")
        raw.reparentTo(pivot)
        pivot.setH(heading)
        b = pivot.getTightBounds(root)
        s = height / max((b[1] - b[0]).z, 1e-6)
        pivot.setScale(s)
        b = pivot.getTightBounds(root)
        cen = (b[0] + b[1]) * 0.5
        pivot.setPos(-cen.x, -cen.y, -b[0].z)
        models.append((path.stem, root, height, round(load_s, 2), (b[1] - b[0])))

    def render(name, cam, target, frames=3):
        base.camera.setPos(*cam)
        base.camera.lookAt(*target)
        for _ in range(frames):
            base.graphicsEngine.renderFrame()
        base.screenshot(str(out / f"{name}.png"), defaultFilename=False)

    # Lineup at true scale.
    x = -2.4
    for name, root, h, _, size in models:
        root.setPos(x, 0, 0)
        x += max(size.y, 1.0) * 0.5 + 1.8
    render("engine_lineup", (5.5, 6.5, 1.7), (0.3, 0, 0.6))
    for name, root, h, _, size in models:
        p = root.getPos()
        d = max(h, size.y) * 1.9
        render(f"engine_{name}_34", (p.x + d * 0.62, p.y + d * 0.78, h * 0.75), (p.x, p.y, h * 0.45))
        render(f"engine_{name}_side", (p.x - d * 1.05, p.y, h * 0.5), (p.x, p.y, h * 0.45))

    # Frame-time test: instances in a ring (all models), auto-shader + shadow map.
    perf = []
    insts = []
    for count in (1, 5, 10, 20):
        for n in insts:
            n.removeNode()
        insts = []
        kk = 0
        for name, root, h, _, size in models:
            for i in range(count):
                ang, r = kk * 2.399, 4 + 1.4 * math.sqrt(kk)
                n = world.attachNewNode("inst")
                root.instanceTo(n)
                n.setPos(math.cos(ang) * r - root.getX(), math.sin(ang) * r - root.getY(), 0)
                n.setH(kk * 41)
                insts.append(n)
                kk += 1
        base.camera.setPos(18, 18, 9)
        base.camera.lookAt(0, 0, 0.5)
        for _ in range(3):
            base.graphicsEngine.renderFrame()
        times = []
        for _ in range(20):
            t = time.perf_counter()
            base.graphicsEngine.renderFrame()
            times.append(time.perf_counter() - t)
        perf.append({"animals": len(insts), "median_ms": round(statistics.median(times) * 1000, 1)})
        if count == 10:
            base.screenshot(str(out / "engine_herd.png"), defaultFilename=False)
    report = {"environment": eco["id"], "models": [{"name": n, "load_s": l} for n, _, _, l, _ in models],
              "frame_time": perf}
    (out / "engine_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
