"""Studio inspection of a GLB animal: 8 camera angles + wireframe + texture sheet.

Renders with physically based shading (panda3d-simplepbr: base colour, normal
and metallic-roughness maps) under neutral three-point light, so the asset is
judged on its own before being judged inside the app.

    python tools/benchmark_inspect.py model.glb out_dir/ [--height 1.0] [--heading 0]

Writes out_dir/<name>_views.jpg (contact sheet), <name>_wire.jpg, <name>_texture.jpg
and <name>_report.json.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

VIEWS = [  # name, yaw (deg, 180 = facing camera), pitch, distance factor, target height fraction, forward offset
    ("three_quarter", 145, 12, 2.6, 0.5, 0.0), ("front", 180, 5, 2.4, 0.5, 0.0),
    ("left", -90, 4, 2.6, 0.5, 0.0), ("right", 90, 4, 2.6, 0.5, 0.0),
    ("back", 0, 8, 2.4, 0.5, 0.0), ("face", 165, 6, 0.85, 0.78, 0.34),
    ("legs_feet", 120, 2, 1.2, 0.18, 0.0), ("top", 150, 70, 2.6, 0.3, 0.0),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--height", type=float, default=1.0, help="real height in metres (for the report)")
    ap.add_argument("--heading", type=float, default=0.0, help="rotation so the animal faces +Y")
    ap.add_argument("--size", default="960x720")
    ap.add_argument("--face", default=None,
                    help="face camera override 'yaw,x,y' (head position as fractions of length) for turned heads")
    args = ap.parse_args(argv)
    args.glb = args.glb.resolve()
    args.out = args.out.resolve()
    W, H = (int(v) for v in args.size.split("x"))
    args.out.mkdir(parents=True, exist_ok=True)
    name = args.glb.stem

    from panda3d.core import (AmbientLight, CardMaker, DirectionalLight, Filename, PNMImage, Vec4,
                              loadPrcFileData)
    loadPrcFileData("", f"win-size {W} {H}\naudio-library-name null\n"
                        "textures-power-2 none\nsync-video #f\n")
    from direct.showbase.ShowBase import ShowBase
    import gltf  # noqa: F401
    import simplepbr

    base = ShowBase()
    base.disableMouse()
    base.setBackgroundColor(0.30, 0.31, 0.32, 1)
    # Shadow maps + multisampled framebuffers crash Mesa's software renderer
    # (llvmpipe), so studio renders use PBR without them; the in-app renders
    # use the application's own shadowed pipeline.
    pipeline = simplepbr.init(use_normal_maps=True, enable_shadows=False, use_occlusion_maps=True,
                              msaa_samples=0, exposure=0.6)
    t0 = time.perf_counter()
    model = base.loader.loadModel(Filename.fromOsSpecific(str(args.glb)), noCache=True)
    load_s = time.perf_counter() - t0
    pivot = base.render.attachNewNode("pivot")
    model.reparentTo(pivot)
    pivot.setH(args.heading)
    b = pivot.getTightBounds(base.render)
    size = b[1] - b[0]
    s = 1.0 / max(size.z, 1e-6)                   # normalise to 1 unit tall for framing
    pivot.setScale(s)
    b = pivot.getTightBounds(base.render)
    c = (b[0] + b[1]) * 0.5
    pivot.setPos(-c.x, -c.y, -b[0].z)
    b = pivot.getTightBounds(base.render)
    L = (b[1] - b[0]).y
    Wd = (b[1] - b[0]).x

    # Studio: floor, key (with shadows), fill and rim lights.
    cm = CardMaker("floor")
    cm.setFrame(-6, 6, -6, 6)
    floor = base.render.attachNewNode(cm.generate())
    floor.setP(-90)
    floor.setColor(0.42, 0.42, 0.41, 1)
    key = DirectionalLight("key")
    key.setColor(Vec4(3.2, 3.05, 2.9, 1))
    key_np = base.render.attachNewNode(key)
    key_np.setHpr(150, -48, 0)
    fill = DirectionalLight("fill")
    fill.setColor(Vec4(0.9, 0.95, 1.05, 1))
    fill_np = base.render.attachNewNode(fill)
    fill_np.setHpr(-40, -20, 0)
    rim = DirectionalLight("rim")
    rim.setColor(Vec4(1.2, 1.2, 1.25, 1))
    rim_np = base.render.attachNewNode(rim)
    rim_np.setHpr(10, -15, 0)
    amb = AmbientLight("amb")
    amb.setColor(Vec4(0.25, 0.25, 0.27, 1))
    amb_np = base.render.attachNewNode(amb)
    for n in (key_np, fill_np, rim_np, amb_np):
        base.render.setLight(n)
    base.camLens.setFov(40)
    base.camLens.setNearFar(0.01, 50)

    def shoot(view, path):
        _, yaw, pitch, dist, th, tf = view
        reach = max(1.0, L * 0.75)
        d = dist * reach
        if isinstance(tf, tuple):
            tx, ty, tz = tf[0] * L, tf[1] * L, th
        else:
            tx, ty, tz = 0, tf * L, th
        y, p = math.radians(yaw), math.radians(pitch)
        base.camera.setPos(tx + math.sin(y) * math.cos(p) * d, ty - math.cos(y) * math.cos(p) * d,
                           tz + math.sin(p) * d)
        base.camera.lookAt(tx, ty, tz)
        for _ in range(3):
            base.taskMgr.step()
        base.screenshot(str(path), defaultFilename=False)

    views = list(VIEWS)
    if args.face:
        fy, fx, fyy = (float(v) for v in args.face.split(","))
        views[5] = ("face", fy, 6, 0.85, 0.78, (fx, fyy))
    shots = []
    for v in views:
        p = args.out / f"{name}_{v[0]}.png"
        shoot(v, p)
        shots.append(p)

    # Wireframe pass (3/4 and left) to judge topology.
    model.setRenderModeWireframe()
    model.setRenderModeThickness(1)
    wire = [args.out / f"{name}_wire_34.png", args.out / f"{name}_wire_left.png"]
    shoot(VIEWS[0], wire[0])
    shoot(VIEWS[2], wire[1])
    model.clearRenderMode()

    # Contact sheets.
    from PIL import Image, ImageDraw
    tw, th_ = 480, 360
    sheet = Image.new("RGB", (tw * 4, th_ * 2), (30, 30, 30))
    for i, p in enumerate(shots):
        im = Image.open(p).convert("RGB").resize((tw, th_), Image.LANCZOS)
        ImageDraw.Draw(im).text((10, 10), views[i][0], fill=(255, 255, 255))
        sheet.paste(im, ((i % 4) * tw, (i // 4) * th_))
    sheet.save(args.out / f"{name}_views.jpg", quality=88)
    ws = Image.new("RGB", (tw * 2, th_), (30, 30, 30))
    for i, p in enumerate(wire):
        ws.paste(Image.open(p).convert("RGB").resize((tw, th_), Image.LANCZOS), (i * tw, 0))
    ws.save(args.out / f"{name}_wire.jpg", quality=88)

    # Texture sheet + geometry report.
    texs = []
    for t in model.findAllTextures():
        img = PNMImage()
        if t.store(img):
            tmp = args.out / f"_{len(texs)}.png"
            img.write(Filename.fromOsSpecific(str(tmp)))
            texs.append((t.getName(), t.getXSize(), t.getYSize(), tmp))
    if texs:
        ts = Image.new("RGB", (360 * len(texs), 380), (30, 30, 30))
        for i, (n, w_, h_, tmp) in enumerate(texs):
            ts.paste(Image.open(tmp).convert("RGB").resize((360, 360), Image.LANCZOS), (i * 360, 20))
            ImageDraw.Draw(ts).text((i * 360 + 6, 4), f"{n[-28:]} {w_}x{h_}", fill=(255, 255, 255))
            tmp.unlink()
        ts.save(args.out / f"{name}_texture.jpg", quality=88)
    verts = tris = 0
    for gnp in model.findAllMatches("**/+GeomNode"):
        gn = gnp.node()
        for i in range(gn.getNumGeoms()):
            g = gn.getGeom(i)
            verts += g.getVertexData().getNumRows()
            for k in range(g.getNumPrimitives()):
                tris += g.getPrimitive(k).decompose().getNumPrimitives()
    report = {
        "file": args.glb.name, "file_mb": round(args.glb.stat().st_size / 1e6, 2), "load_seconds": round(load_s, 2),
        "triangles": tris, "vertices": verts,
        "textures": [f"{n} {w_}x{h_}" for n, w_, h_, _ in texs],
        "proportions_length_to_height": round(L, 3), "width_to_height": round(Wd, 3),
        "real_height_m": args.height, "implied_length_m": round(L * args.height, 2),
    }
    (args.out / f"{name}_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
