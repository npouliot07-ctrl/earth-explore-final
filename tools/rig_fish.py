"""Automatic skeleton + procedural swimming for fish, sharks and sea turtles (Blender).

    blender -b --python tools/rig_fish.py -- in.glb out.glb --head -y [--mode fish|shark|turtle] [--report r.json]

Made for the generated reef species (Hunyuan3D meshes), the same way as ``rig_quadruped.py``:

* **fish / shark** - a chain of six spine bones runs along the body from the snout to the tail fin
  (``spine0`` .. ``spine5``). Each vertex is weighted to the two nearest bones *along the body axis*
  (smooth piecewise-linear blend), so the body bends as one surface and the fins follow. The ``swim``
  clip is a travelling wave of side-to-side bending whose amplitude grows towards the tail, as in real
  fish (carangiform swimming); sharks use a slower, wider wave. ``cruise`` is the same wave, gentler.
* **turtle** - a body bone plus one bone per flipper. Flipper vertices are those outside the shell's
  half-width, split front/back and left/right; weights fade in from the shell edge so the skin
  stretches. ``swim`` beats the front flippers like wings (down-and-back power stroke) while the
  hind flippers steer; ``cruise`` is a slow glide with small strokes.

Clips loop seamlessly and are in place (the app moves the animal).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion, Vector

FPS = 30


def args():
    argv = sys.argv[sys.argv.index("--") + 1:]
    out = {"in": argv[0], "out": argv[1], "head": "-y", "mode": "fish", "report": None}
    i = 2
    while i < len(argv):
        out[argv[i].lstrip("-")] = argv[i + 1]
        i += 2
    return out


def import_mesh(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    for o in bpy.context.scene.objects:
        o.select_set(o in meshes)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    for o in list(bpy.context.scene.objects):
        if o is not obj:
            bpy.data.objects.remove(o, do_unlink=True)
    return obj


def verts(obj):
    a = np.empty(len(obj.data.vertices) * 3)
    obj.data.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def frame(V, head):
    ax = 0 if head[-1] == "x" else 1
    fwd = np.zeros(3)
    fwd[ax] = -1.0 if head[0] == "-" else 1.0
    side = np.zeros(3)
    side[1 - ax] = 1.0
    return fwd, side


def W(fwd, side, c, p):
    return Vector(c + fwd * p[0] + side * p[1] + np.array([0, 0, p[2]]))


def build(obj, mode, head):
    V = verts(obj)
    fwd, side = frame(V, head)
    c = (V.min(0) + V.max(0)) / 2
    f, s, z = (V - c) @ fwd, (V - c) @ side, V[:, 2] - c[2]
    nose, tail = f.max(), f.min()
    L = nose - tail
    arm = bpy.data.objects.new("Armature", bpy.data.armatures.new("Armature"))
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    info = {"length_m": float(L), "mode": mode}

    def bone(name, h, t, parent=None, connect=False):
        b = eb.new(name)
        b.head, b.tail = W(fwd, side, c, h), W(fwd, side, c, t)
        if parent:
            b.parent = eb[parent]
            b.use_connect = connect
        return b

    if mode in ("fish", "shark"):
        # Spine follows the body's vertical centre at each station (fish are deeper than wide).
        n = 6
        stations = np.linspace(nose, tail, n + 1)

        def mid_z(q):
            m = np.abs(f - q) < 0.04 * L
            return float((z[m].min() + z[m].max()) / 2) if m.any() else 0.0
        pts = [np.array([q, 0.0, mid_z(q)]) for q in stations]
        bone("root", pts[0] + [0, 0, -0.2 * L], pts[0] + [0, 0, -0.1 * L])
        eb["root"].use_deform = False
        for k in range(n):
            bone(f"spine{k}", pts[k], pts[k + 1], "root" if k == 0 else f"spine{k - 1}", connect=k > 0)
        info["stations"] = [round(float(q), 3) for q in stations]
    else:
        # Shell half-width from the mid-body cross-section (the flippers attach in front of and behind it).
        half = float(np.percentile(np.abs(s[np.abs(f) < 0.08 * L]), 99))     # shell half-width
        bone("root", [0, 0, -0.3 * L], [0, 0, -0.2 * L])
        eb["root"].use_deform = False
        bone("body", [-0.3 * L, 0, 0], [0.3 * L, 0, 0], "root")
        bone("head", [0.3 * L, 0, 0], [nose, 0, 0], "body")
        for sfx, sg in (("L", 1.0), ("R", -1.0)):
            for part, sel in (("front", f > 0), ("hind", f <= 0)):
                m = sel & (sg * s > half * (1.0 if part == "front" else 0.8))   # hind flippers are short
                if not m.any():
                    continue
                tip_i = np.argmax(np.where(m, sg * s, -1e9))
                root_f = float(np.median(f[m & (sg * s < half * 1.3)])) if (m & (sg * s < half * 1.3)).any() else 0.0
                bone(f"{part}.{sfx}", [root_f, sg * half, 0.0], [f[tip_i], s[tip_i], z[tip_i]], "body")
        info["shell_half_width_m"] = float(half)
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm, fwd, side, c, info


def skin(obj, arm, fwd, side, c, mode):
    V = verts(obj)
    f, s = (V - c) @ fwd, (V - c) @ side
    bones = [b for b in arm.data.bones if b.use_deform]
    Wt = np.zeros((len(V), len(bones)))
    if mode in ("fish", "shark"):
        mids = np.array([((np.array(b.head_local) + np.array(b.tail_local)) / 2 - c) @ fwd for b in bones])
        order = np.argsort(-mids)                          # nose first
        mids_sorted = mids[order]
        for i, ff in enumerate(f):                         # linear blend between the two nearest stations
            j = np.searchsorted(-mids_sorted, -ff)
            if j <= 0:
                Wt[i, order[0]] = 1
            elif j >= len(order):
                Wt[i, order[-1]] = 1
            else:
                a, b = mids_sorted[j - 1], mids_sorted[j]
                t = (a - ff) / max(a - b, 1e-9)
                Wt[i, order[j - 1]] = 1 - t
                Wt[i, order[j]] = t
    else:
        names = [b.name for b in bones]
        body = names.index("body")
        headi = names.index("head")
        Lb = f.max() - f.min()
        shell = float(np.percentile(np.abs(s[np.abs(f) < 0.08 * Lb]), 99))
        L = f.max() - f.min()
        for i in range(len(V)):
            Wt[i, body] = 1.0
            if f[i] > 0.3 * L and abs(s[i]) < shell:
                k = min(1.0, (f[i] - 0.3 * L) / (0.1 * L))
                Wt[i, headi], Wt[i, body] = k, 1 - k
            sg = "L" if s[i] > 0 else "R"
            part = "front" if f[i] > 0 else "hind"
            nm = f"{part}.{sg}"
            if nm in names and abs(s[i]) > shell * 0.85:
                k = min(1.0, (abs(s[i]) - shell * 0.85) / (shell * 0.35))
                Wt[i, :] *= 1 - k
                Wt[i, names.index(nm)] = k
    groups = [obj.vertex_groups.new(name=b.name) for b in bones]
    for j, g in enumerate(groups):
        for i in np.flatnonzero(Wt[:, j] > 1e-3):
            g.add([int(i)], float(Wt[i, j]), "REPLACE")
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    obj.parent = arm


def animate(arm, mode, fwd, side) -> dict:
    pb = arm.pose.bones
    up = Vector((0, 0, 1))
    for p in pb:
        p.rotation_mode = "QUATERNION"

    def local(bname, axis):
        return (arm.data.bones[bname].matrix_local.to_3x3().inverted() @ Vector(axis)).normalized()

    def key(bname, fr, axis, ang):
        p = pb[bname]
        p.rotation_quaternion = Quaternion(local(bname, axis), ang)
        p.keyframe_insert("rotation_quaternion", frame=fr)

    R = math.radians
    out = {}
    if mode in ("fish", "shark"):
        spines = sorted([b.name for b in arm.data.bones if b.name.startswith("spine")])
        slow = mode == "shark"
        clips = (("swim", 1.4 if slow else 0.7, 1.0), ("cruise", 2.2 if slow else 1.2, 0.5))

        def pose(t, fr, amp):
            w = 2 * math.pi * t
            for k, n in enumerate(spines):
                u = k / (len(spines) - 1)
                # Each joint bends by a wave that travels to the tail and grows along the body.
                a = amp * R(2 + 13 * u ** 1.6) * (0.8 if slow else 1.0)
                key(n, fr, up, a * math.sin(w - 1.1 * k))
    else:
        clips = (("swim", 2.4, 1.0), ("cruise", 4.0, 0.4))
        fl = [n for n in ("front.L", "front.R", "hind.L", "hind.R") if n in pb]

        def pose(t, fr, amp):
            w = 2 * math.pi * t
            for n in fl:
                sg = 1 if n.endswith(".L") else -1
                if n.startswith("front"):
                    beat = R(38) * amp * math.sin(w)                       # wing-like stroke
                    q = Quaternion(local(n, fwd), sg * beat) @ Quaternion(local(n, up), sg * R(18) * amp *
                                                                         math.cos(w))
                else:
                    q = Quaternion(local(n, up), sg * R(14) * amp * math.sin(w + 1.2))
                pb[n].rotation_quaternion = q
                pb[n].keyframe_insert("rotation_quaternion", frame=fr)
            key("head", fr, up, R(4) * math.sin(w * 0.5))
            key("body", fr, fwd, R(2) * amp * math.sin(w))
    for name, secs, amp in clips:
        frames = int(round(secs * FPS))
        act = bpy.data.actions.new(name)
        arm.animation_data_create()
        arm.animation_data.action = act
        for fr in range(frames + 1):
            pose(fr / frames, fr, amp)
        for fc in act.fcurves:
            fc.modifiers.new("CYCLES")
        tr = arm.animation_data.nla_tracks.new()
        tr.name = name
        tr.strips.new(name, 1, act)
        arm.animation_data.action = None
        out[name] = {"frames": frames + 1, "seconds": secs}
    return out


def main():
    o = args()
    obj = import_mesh(o["in"])
    arm, fwd, side, c, info = build(obj, o["mode"], o["head"])
    skin(obj, arm, fwd, side, c, o["mode"])
    anims = animate(arm, o["mode"], fwd, side)
    bpy.context.scene.render.fps = FPS
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.export_scene.gltf(filepath=o["out"], export_format="GLB", export_animations=True,
                              export_animation_mode="NLA_TRACKS", export_force_sampling=True,
                              export_def_bones=True, export_skins=True, export_yup=True,
                              export_image_format="JPEG", export_apply=False)
    rep = {"source": o["in"], "output": o["out"], **info,
           "bones": len([b for b in arm.data.bones if b.use_deform]), "animations": anims}
    print("RIG_REPORT " + json.dumps(rep))
    if o.get("report"):
        Path(o["report"]).write_text(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
