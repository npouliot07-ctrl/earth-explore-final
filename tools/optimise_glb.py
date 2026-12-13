"""Shrink a generated GLB for the app (run inside Blender, headless).

    blender -b -P tools/optimise_glb.py -- in.glb out_stem [--tex 2048] [--lods 20000,5000] [--straighten -y]

Writes ``out_stem.glb`` (full mesh, textures resized to --tex and stored as
JPEG), plus ``out_stem_lod1.glb`` / ``out_stem_lod2.glb`` decimated to the
given face counts. Used for the Higgsfield (Hunyuan3D) species models.

``--straighten -y`` turns a model whose body lies at an angle (image-to-3D keeps the
three-quarter view of its reference photo) so that its body axis - the main axis of its
footprint - runs along Y, with the end that was on the ``-y`` side (the head) at -Y.
"""
import math
import sys

import bpy
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
src, stem = argv[0], argv[1]
tex = 2048
lods = [20000, 5000]
if "--tex" in argv:
    tex = int(argv[argv.index("--tex") + 1])
if "--lods" in argv:
    lods = [int(x) for x in argv[argv.index("--lods") + 1].split(",")]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if "--straighten" in argv:
    hint = argv[argv.index("--straighten") + 1]
    V = np.concatenate([np.array([o.matrix_world @ v.co for v in o.data.vertices]) for o in meshes])
    xy = V[:, :2] - V[:, :2].mean(0)
    w, vec = np.linalg.eigh(xy.T @ xy)
    u = vec[:, np.argmax(w)]                                  # body axis in the ground plane
    target = {"-y": (0, -1), "+y": (0, 1), "-x": (-1, 0), "+x": (1, 0)}[hint]
    if u @ np.array(target) < 0:
        u = -u                                                # the end that was on the hint side
    ang = math.atan2(target[1], target[0]) - math.atan2(u[1], u[0])
    rot = Matrix.Rotation(ang, 4, "Z")
    for o in bpy.context.scene.objects:
        if o.parent is None:                                  # turn whole hierarchies, children follow
            o.matrix_world = rot @ o.matrix_world
    bpy.context.view_layer.update()
    print("straightened by", round(math.degrees(ang), 1), "degrees")
for img in bpy.data.images:
    if img.size[0] > tex or img.size[1] > tex:
        img.scale(min(tex, img.size[0]), min(tex, img.size[1]))


def faces():
    return sum(len(o.data.polygons) for o in meshes)


def export(path):
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_image_format="JPEG",
                              export_jpeg_quality=88, export_apply=True)


full = faces()
export(stem + ".glb")
print("full", full)
for k, target in enumerate(lods, 1):
    for o in meshes:
        for m in list(o.modifiers):
            o.modifiers.remove(m)
        mod = o.modifiers.new("dec", "DECIMATE")
        mod.ratio = min(1.0, target / max(full, 1))
    export(f"{stem}_lod{k}.glb")
    print(f"lod{k}", target)
