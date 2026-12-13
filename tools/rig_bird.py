"""Automatic skeleton + procedural flight animation for a bird model (Blender).

    blender -b --python tools/rig_bird.py -- in.glb out.glb --head -y [--span 1.0] [--report report.json]

Made for the generated scarlet macaw, which is modelled in a gliding pose with
its wings spread. Works the same way as ``rig_quadruped.py``:

1. **Anatomy from the mesh.** The head direction is given (``--head``); the
   wingspan runs across it. The body is the narrow part of the silhouette;
   each wing is followed outwards and sampled at shoulder, elbow, wrist and
   tip stations, with the bone placed a quarter of the way back from the
   leading edge (where a real wing's bones are).
2. **Skeleton.** root -> pelvis -> chest -> neck -> head, two tail bones
   and, per wing, humerus (``upperarm``), ``forearm`` and ``hand``.
3. **Skin.** Heat weighting is unreliable on paper-thin feathers, so weights
   come from distance to each bone (inverse 4th power, best three bones),
   with wing bones limited to their own side and body bones kept out of the
   outer wing.
4. **Motion.** ``flap``: the shoulder raises and lowers the whole wing while
   forearm and hand follow a little later (the wave travels to the tip), and
   on the upstroke the wing folds back at elbow and wrist, as birds do to cut
   drag; the body bobs against the wings and the head stays steady. ``glide``:
   wings held out with small trimming movements, tail steering, head looking
   around. Both loop seamlessly and are in place; the app moves the bird.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

FPS = 30


def args():
    argv = sys.argv[sys.argv.index("--") + 1:]
    out = {"in": argv[0], "out": argv[1], "head": "-y", "span": None, "report": None}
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


def anatomy(obj, head: str, span: float | None) -> dict:
    V = verts(obj)
    ax = 0 if head[-1] == "x" else 1
    sign = -1.0 if head[0] == "-" else 1.0
    fwd = np.zeros(3); fwd[ax] = sign
    side = np.zeros(3); side[1 - ax] = 1.0
    lo, hi = V.min(0), V.max(0)
    c = (lo + hi) / 2
    s_full = hi[1 - ax] - lo[1 - ax]
    k = 1.0 if not span else span / s_full
    # Centre the bird on its body and scale to the requested wingspan (metres).
    obj.data.transform(Matrix.Scale(k, 4) @
                       Matrix.Translation(Vector((-c[0], -c[1], -c[2]))))
    obj.data.update()
    V = verts(obj)
    f, s, z = V @ fwd, V @ side, V[:, 2]
    span_m = s.max() - s.min()
    nose_f, tail_f = f.max(), f.min()
    Lt = nose_f - tail_f
    # Body half-width: the silhouette in front of the wings (neck and head) is body only.
    bins = np.linspace(tail_f, nose_f, 41)
    ext = []
    for a, b in zip(bins[:-1], bins[1:]):
        m = (f >= a) & (f < b)
        ext.append(np.abs(s[m]).max() if m.any() else 0.0)
    ext = np.array(ext)
    winged = np.flatnonzero(ext > 0.3 * span_m / 2)
    wing_front = bins[winged.max() + 1]
    front = (bins[:-1] > wing_front) & (bins[:-1] < nose_f - 0.04 * Lt)
    r0 = float(np.median(ext[:-1][front[:-1]])) * 1.25 if front[:-1].any() else 0.06 * span_m

    def centre(ff, half=0.02 * Lt, width=None):
        m = (np.abs(f - ff) < half) & (np.abs(s) < (width or r0))
        if not m.any():
            m = np.abs(f - ff) < half * 3
        return np.array([ff, 0.0, (z[m].min() + z[m].max()) / 2])

    pts = {
        "beak": centre(nose_f - 0.03 * Lt), "head": centre(nose_f - 0.10 * Lt),
        "shoulder": centre(wing_front - 0.04 * Lt), "mid": centre(wing_front - 0.15 * Lt),
        "vent": centre(nose_f - 0.43 * Lt), "tail_mid": centre(nose_f - 0.70 * Lt, width=0.2 * span_m),
        "tail_tip": centre(tail_f + 0.02 * Lt, width=0.2 * span_m),
    }
    wings = {}
    for sfx, sg in (("L", 1.0), ("R", -1.0)):
        side_m = sg * s > 0
        R = (sg * s[side_m]).max()
        stations = [r0, r0 + 0.27 * (R - r0), r0 + 0.55 * (R - r0), R * 0.97]
        line = []
        for st in stations:
            m = side_m & (np.abs(sg * s - st) < 0.02 * span_m)
            fmin, fmax = f[m].min(), f[m].max()
            fb = fmax - 0.22 * (fmax - fmin) if st < R * 0.9 else fmax - 0.5 * (fmax - fmin)
            near = m & (np.abs(f - fb) < 0.08 * (fmax - fmin) + 0.01)
            line.append(np.array([fb, sg * st, np.median(z[near]) if near.any() else z[m].mean()]))
        wings[sfx] = {"sign": sg, "line": line, "R": R}
    return {"fwd": fwd, "side": side, "span": span_m, "Lt": Lt, "r0": r0, "pts": pts, "wings": wings,
            "H": z.max() - z.min(), "scale": k}


def W(a, p):
    return Vector(a["fwd"] * p[0] + a["side"] * p[1] + np.array([0, 0, p[2]]))


def build_armature(a):
    arm = bpy.data.objects.new("Armature", bpy.data.armatures.new("Armature"))
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    P = a["pts"]

    def bone(name, h, t, parent=None, deform=True, connect=False):
        b = eb.new(name)
        b.head, b.tail = W(a, h), W(a, t)
        if parent:
            b.parent = eb[parent]
            b.use_connect = connect
        b.use_deform = deform
        return b
    up = np.array([0, 0, 0.05 * a["Lt"]])
    bone("root", P["mid"] - up * 2, P["mid"] - up, deform=False)
    bone("pelvis", P["vent"], P["mid"], "root")
    bone("chest", P["mid"], P["shoulder"], "pelvis", connect=True)
    bone("neck", P["shoulder"], P["head"], "chest", connect=True)
    bone("head", P["head"], P["beak"], "neck", connect=True)
    bone("tail1", P["vent"], P["tail_mid"], "pelvis")
    bone("tail2", P["tail_mid"], P["tail_tip"], "tail1", connect=True)
    for sfx, w in a["wings"].items():
        l = w["line"]
        bone(f"upperarm.{sfx}", l[0], l[1], "chest")
        bone(f"forearm.{sfx}", l[1], l[2], f"upperarm.{sfx}", connect=True)
        bone(f"hand.{sfx}", l[2], l[3], f"forearm.{sfx}", connect=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm


def seg_dist(P, a, b):
    ab = b - a
    t = np.clip(((P - a) @ ab) / max(ab @ ab, 1e-12), 0, 1)
    return np.linalg.norm(P - (a + t[:, None] * ab), axis=1)


def skin(obj, arm, a) -> dict:
    V = verts(obj)
    s = V @ a["side"]
    r0 = a["r0"]
    bones = [b for b in arm.data.bones if b.use_deform]
    D = np.empty((len(V), len(bones)))
    for j, b in enumerate(bones):
        d = seg_dist(V, np.array(b.head_local), np.array(b.tail_local))
        if "." in b.name:                                   # wing bone: own side only
            sg = 1.0 if b.name.endswith(".L") else -1.0
            d[sg * s < 0.55 * r0] = np.inf
        else:                                               # body bone: not the outer wing
            d[np.abs(s) > 1.8 * r0] = np.inf
        D[:, j] = d
    w = 1.0 / (D + 0.004) ** 4
    top = np.argsort(-w, axis=1)[:, :3]
    groups = [obj.vertex_groups.new(name=b.name) for b in bones]
    rows = np.arange(len(V))[:, None]
    tw = w[rows, top]
    tw /= tw.sum(1, keepdims=True)
    for j in range(len(bones)):
        for kk in range(3):
            sel = np.flatnonzero((top[:, kk] == j) & (tw[:, kk] > 0.01))
            for i in sel:
                groups[j].add([int(i)], float(tw[i, kk]), "REPLACE")
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    obj.parent = arm
    return {"method": "distance", "weighted_fraction": 1.0}


def animate(arm, a) -> dict:
    pb = arm.pose.bones
    fwd, up = Vector(a["fwd"]), Vector((0, 0, 1))
    for p in pb:
        p.rotation_mode = "QUATERNION"

    def local(bname, axis):
        return (arm.data.bones[bname].matrix_local.to_3x3().inverted() @ axis).normalized()

    def axes(sfx):
        span = Vector(a["side"]) * a["wings"][sfx]["sign"]
        lift = fwd if fwd.cross(span).z > 0 else -fwd           # +angle raises this wing
        back = up if up.cross(span).dot(-fwd) > 0 else -up      # +angle sweeps it backwards
        return lift, back

    def rot(bname, *pairs):
        q = Quaternion()
        for axis, ang in pairs:
            q = q @ Quaternion(local(bname, axis), ang)
        return q

    def key(bname, fr, q=None, loc=None):
        p = pb[bname]
        if q is not None:
            p.rotation_quaternion = q
            p.keyframe_insert("rotation_quaternion", frame=fr)
        if loc is not None:
            p.location = loc
            p.keyframe_insert("location", frame=fr)

    def reset():
        for p in pb:
            p.location = (0, 0, 0)
            p.rotation_quaternion = (1, 0, 0, 0)

    R = math.radians
    amp = R(40)

    def flap(t, fr):
        reset()
        w = 2 * math.pi * t
        for sfx in a["wings"]:
            lift, back = axes(sfx)
            fold = max(0.0, -math.sin(w))                      # upstroke (second half): fold the wing
            key(f"upperarm.{sfx}", fr, rot(f"upperarm.{sfx}", (lift, R(8) + amp * math.cos(w)),
                                           (back, R(6) * fold)))
            key(f"forearm.{sfx}", fr, rot(f"forearm.{sfx}", (lift, 0.30 * amp * math.cos(w - 0.7)),
                                          (back, -R(16) * fold)))
            key(f"hand.{sfx}", fr, rot(f"hand.{sfx}", (lift, 0.45 * amp * math.cos(w - 1.2)),
                                       (back, R(30) * fold)))
        bob = -0.035 * a["Lt"] * math.cos(w - 0.3)              # body drops as the wings rise
        key("pelvis", fr, q=rot("pelvis", (Vector(a["side"]), R(3) * math.sin(w))),
            loc=local("pelvis", up) * bob)
        key("neck", fr, q=rot("neck", (Vector(a["side"]), -R(3) * math.sin(w))))
        key("head", fr, q=rot("head", (Vector(a["side"]), -R(2) * math.sin(w - 0.4))))
        key("tail1", fr, q=rot("tail1", (Vector(a["side"]), R(5) * math.sin(w + 0.8))))
        key("tail2", fr, q=rot("tail2", (Vector(a["side"]), R(4) * math.sin(w + 1.4))))

    def glide(t, fr):
        reset()
        w = 2 * math.pi * t
        for sfx in a["wings"]:
            lift, back = axes(sfx)
            sg = a["wings"][sfx]["sign"]
            key(f"upperarm.{sfx}", fr, rot(f"upperarm.{sfx}", (lift, R(4) + R(3) * math.sin(w + sg * 0.6))))
            key(f"forearm.{sfx}", fr, rot(f"forearm.{sfx}", (lift, R(2) * math.sin(w * 2 + 0.5))))
            key(f"hand.{sfx}", fr, rot(f"hand.{sfx}", (lift, R(4) * math.sin(w * 2 + 1.0)),
                                       (back, R(4) * (0.5 + 0.5 * math.sin(w + sg)))))
        key("pelvis", fr, q=rot("pelvis", (Vector(a["side"]), R(1.5) * math.sin(w))),
            loc=local("pelvis", up) * (0.008 * a["Lt"] * math.sin(w)))
        key("neck", fr, q=rot("neck", (up, R(10) * math.sin(w))))
        key("head", fr, q=rot("head", (up, R(12) * math.sin(w - 0.6)), (Vector(a["side"]), R(4) * math.sin(w * 2))))
        key("tail1", fr, q=rot("tail1", (up, R(5) * math.sin(w + 1.0))))
        key("tail2", fr, q=rot("tail2", (up, R(4) * math.sin(w + 1.6)), (Vector(a["side"]), R(3) * math.sin(w * 2))))

    out = {}
    for name, secs, fn in (("flap", 0.5, flap), ("glide", 3.0, glide)):
        frames = int(round(secs * FPS))
        act = bpy.data.actions.new(name)
        arm.animation_data_create()
        arm.animation_data.action = act
        for fr in range(frames + 1):
            fn(fr / frames, fr)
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
    a = anatomy(obj, o["head"], float(o["span"]) if o.get("span") else None)
    arm = build_armature(a)
    sk = skin(obj, arm, a)
    anims = animate(arm, a)
    bpy.context.scene.render.fps = FPS
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.export_scene.gltf(filepath=o["out"], export_format="GLB", export_animations=True,
                              export_animation_mode="NLA_TRACKS", export_force_sampling=True,
                              export_def_bones=True, export_skins=True, export_yup=True,
                              export_image_format="JPEG", export_apply=False)
    rep = {"source": o["in"], "output": o["out"], "scale_applied": a["scale"],
           "wingspan_m": round(a["span"], 3), "length_m": round(a["Lt"], 3), "body_half_width_m": round(a["r0"], 3),
           "wing_stations": {k: [[round(float(x), 3) for x in p] for p in w["line"]] for k, w in a["wings"].items()},
           "bones": len([b for b in arm.data.bones if b.use_deform]), "skin": sk, "animations": anims}
    print("RIG_REPORT " + json.dumps(rep))
    if o.get("report"):
        Path(o["report"]).write_text(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
