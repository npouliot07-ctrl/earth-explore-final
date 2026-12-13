"""Self-check for the realistic renderer on this machine's GPU.

Opens a small window, compiles the shaders, loads synthetic GLBs (a cut-out
leaf card and a textured ball with LODs), renders a frame and checks the
result. Prints "RENDERER OK" on success.

    python tools/check_renderer.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("ALSOFT_DRIVERS", "null")

from panda3d.core import (AmbientLight, DirectionalLight, Filename, PNMImage, Vec4,  # noqa: E402
                          loadPrcFileData)

loadPrcFileData("check", "win-size 320 240\naudio-library-name null\ntextures-power-2 none\n")

from direct.showbase.ShowBase import ShowBase  # noqa: E402

import make_test_glbs  # noqa: E402
from eco_explore.world import render_pipeline as rp  # noqa: E402
from eco_explore.world.glb_material import adapt_glb_for_app  # noqa: E402
from eco_explore.world.lod import build_lod  # noqa: E402


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    make_test_glbs.main([str(tmp)])
    base = ShowBase()
    mode = rp.choose(base.win)
    problems = []
    if mode != "natural":
        problems.append(f"realistic renderer unavailable: {rp.FALLBACK_REASON}")
    import gltf  # noqa: F401
    scene = base.render.attachNewNode("scene")
    sun = DirectionalLight("sun")
    sun.setColor(Vec4(1.2, 1.1, 1.0, 1))
    sun_np = scene.attachNewNode(sun)
    sun_np.setHpr(30, -45, 0)
    amb = AmbientLight("amb")
    amb.setColor(Vec4(0.45, 0.45, 0.5, 1))
    amb_np = scene.attachNewNode(amb)
    scene.setLight(sun_np)
    scene.setLight(amb_np)
    if mode == "natural":
        rp.setup_shadow_caster(sun, 512)
        rp.NaturalLighting(scene, {"fog_density": 0.0}, "high", False).apply()

    leaf = base.loader.loadModel(Filename.fromOsSpecific(str(tmp / "leaf_card.glb")), noCache=True)
    adapt_glb_for_app(leaf)
    leaf.reparentTo(scene)
    leaf.setPos(-0.6, 4, -0.5)
    hi = base.loader.loadModel(Filename.fromOsSpecific(str(tmp / "textured_ball.glb")), noCache=True)
    lo = base.loader.loadModel(Filename.fromOsSpecific(str(tmp / "textured_ball_lod.glb")), noCache=True)
    for m in (hi, lo):
        adapt_glb_for_app(m)
    lod_np = build_lod([hi, lo], 1.0, "ball")
    lod_np.reparentTo(scene)
    lod_np.setPos(0.7, 4, -0.5)

    if mode == "natural":
        if leaf.getPythonTag("eco_render")["alpha_cutoff"] < 0.4:
            problems.append("leaf card did not get alpha cut-out")
        if any(m.getMetallic() > 0.01 for m in hi.findAllMaterials()):
            problems.append("generated-model metallic default was not reset")
        if not hi.getPythonTag("eco_render")["normal_map"]:
            problems.append("normal map not enabled")
    if lod_np.node().getNumSwitches() != 2:
        problems.append("LOD node should have 2 levels")

    effects = "off (classic renderer)"
    post = None
    if mode == "natural":
        # Cinematic extras: environment light + AgX colour in the main shader, then the post stack.
        from panda3d.core import LVecBase3f, PTA_LVecBase3f
        from eco_explore.world import envlight
        from eco_explore.world.post import CinematicPost
        vis = {"sun_hpr": (30, -35, 0), "cinematic": {"environment": {"canopy": {}}}}
        scene.setShaderInput("sh_coef", PTA_LVecBase3f([LVecBase3f(*map(float, c))
                                                        for c in envlight.environment_sh(vis)]))
        scene.setShaderInput("ibl_strength", 1.0)
        scene.setShaderInput("tone_mode", 1.0)
        try:
            post = CinematicPost(base, {}, envlight.sun_direction(vis["sun_hpr"]))
            effects = "OK"
        except Exception as exc:
            effects = f"unavailable ({exc}) - the app runs without them"

    for _ in range(4):
        if post is not None:
            post.update()
        base.graphicsEngine.renderFrame()
    img = PNMImage()
    base.win.getScreenshot(img)
    w, h = img.getXSize(), img.getYSize()
    lum = [img.getBright(x, y) for x in range(0, w, 8) for y in range(0, h, 8)]
    if max(lum) - min(lum) < 0.05:
        problems.append("rendered frame is blank")
    out = tmp / "check.png"
    img.write(Filename.fromOsSpecific(str(out)))
    print(f"renderer: {mode}; frame saved to {out}")
    print(f"cinematic effects: {effects}")
    for p in problems:
        print("PROBLEM:", p)
    print("RENDERER OK" if not problems else "RENDERER PROBLEMS")
    if post is not None:
        post.destroy()
    base.destroy()
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
