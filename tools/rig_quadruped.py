"""Automatic skeleton + procedural animation for four-legged animal models (Blender).

    blender -b --python tools/rig_quadruped.py -- in.glb out.glb [--height 0.55] [--report report.json]
        [--profile fox|primate] [--head +x|-x|+y|-y] [--tail_bones 4]

``--profile primate`` (howler monkey) uses plantigrade hands and feet, a
diagonal-sequence walk (the primate pattern: hind-left, fore-right,
hind-right, fore-left), a faster ``run`` instead of a trot, and a long
many-boned prehensile tail. ``--head`` names the direction the head points
when the silhouette heuristic is unreliable (a raised, curled tail).

Works on a static generated/scanned GLB (e.g. Hunyuan3D animals):

1. **Anatomy from the mesh.** Ground contacts are clustered into the four
   feet; the head end is the end with the tallest silhouette (ears/skull);
   the belly line, withers/croup heights, the tail and each leg's real
   centreline (sliced every few centimetres) are measured from the vertices.
2. **Skeleton.** A quadruped skeleton is fitted to those landmarks:
   pelvis -> spine x3 -> neck x2 -> head, tail x4, and four legs of four
   bones each (digitigrade: thigh/shin/hock/toe behind, upper arm/forearm/
   wrist/toe in front), plus non-exported IK controllers.
3. **Skin.** Blender's automatic (heat) weights; if they fail on a messy
   mesh, weights are computed on a voxel-remeshed proxy and transferred.
4. **Motion, generated not hand-keyed.** A gait generator moves the foot
   controllers through stance/swing phases (4-beat lateral-sequence walk,
   diagonal trot) with stride from leg length, plus pelvis bob/roll, spine
   counter-rotation, head nod and tail sway; idle is breathing, glancing and
   tail flicks. IK turns foot positions into joint rotations, and the glTF
   exporter samples the result into plain bone keyframes.

Animations are made "in place" (the app moves the animal); each one's
natural ground speed is written to the report so the app can match playback
speed to the simulated speed and keep the feet from sliding.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

FPS = 30

PROFILES = {
    # joint heights as fractions of the limb top: (elbow, wrist) front, (knee, hock/ankle) hind
    "fox": {"front": (0.58, 0.20), "hind": (0.62, 0.30), "toe": 0.05, "tail_bones": 4, "fast": "trot",
            "head_len": 0.22, "body_scale": False, "smooth": 2},
    "primate": {"front": (0.52, 0.11), "hind": (0.56, 0.13), "toe": 0.09, "tail_bones": 7, "fast": "run",
                "head_len": 0.30, "body_scale": True, "smooth": 4},
}


# ------------------------------------------------------------------ helpers
def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = {"in": argv[0], "out": argv[1], "height": None, "report": None, "profile": "fox", "head": None,
           "tail_bones": None}
    i = 2
    while i < len(argv):
        k = argv[i].lstrip("-")
        out[k] = argv[i + 1]
        i += 2
    return out


def import_mesh(path: str):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    for o in bpy.context.scene.objects:
        o.select_set(o in meshes)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    # Unparent and apply every transform so vertex coordinates are world coordinates.
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    for o in list(bpy.context.scene.objects):
        if o is not obj:
            bpy.data.objects.remove(o, do_unlink=True)
    # Generated meshes arrive cut into many pieces along their texture seams (duplicate
    # vertices). Weld them: skin weights are then solved on one connected surface, so the
    # two sides of a seam always move together instead of opening into cracks. UVs live on
    # face corners in Blender, so the texture layout is unaffected.
    before = len(obj.data.vertices)
    size = max(obj.dimensions)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-5 * size)
    bpy.ops.object.mode_set(mode="OBJECT")
    obj["welded_vertices"] = before - len(obj.data.vertices)
    return obj


def verts(obj) -> np.ndarray:
    me = obj.data
    a = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def normalise(obj, height: float | None) -> float:
    V = verts(obj)
    lo, hi = V.min(0), V.max(0)
    s = 1.0 if not height else height / (hi[2] - lo[2])
    c = (lo + hi) / 2
    obj.data.transform(Matrix.Translation((-c[0] * s, -c[1] * s, -lo[2] * s)) @ Matrix.Scale(s, 4))
    obj.data.update()
    return s


def components(points2d: np.ndarray, cell: float) -> list[np.ndarray]:
    """Connected components of 2D points on a grid of size ``cell`` (8-neighbour)."""
    keys = np.floor(points2d / cell).astype(int)
    cells: dict[tuple, list[int]] = {}
    for i, k in enumerate(map(tuple, keys)):
        cells.setdefault(k, []).append(i)
    seen, out = set(), []
    for start in cells:
        if start in seen:
            continue
        stack, comp = [start], []
        seen.add(start)
        while stack:
            c = stack.pop()
            comp += cells[c]
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    n = (c[0] + dx, c[1] + dy)
                    if n in cells and n not in seen:
                        seen.add(n)
                        stack.append(n)
        out.append(np.array(comp))
    return sorted(out, key=len, reverse=True)


# ------------------------------------------------------------------ anatomy
def anatomy(V: np.ndarray, prof: dict, head: str | None = None) -> dict:
    H = V[:, 2].max()
    ext = V.max(0) - V.min(0)
    ax = 0 if ext[0] >= ext[1] else 1                 # body axis = longer horizontal extent
    if head:
        ax = 0 if head[-1] == "x" else 1
    side_ax = 1 - ax
    f_all, s_all, z = V[:, ax], V[:, side_ax], V[:, 2]
    L = ext[ax]
    # Head end: the end with the taller silhouette (ears, skull) - tails hang lower.
    lo_end = z[f_all < f_all.min() + 0.2 * L].max()
    hi_end = z[f_all > f_all.max() - 0.2 * L].max()
    sign = 1.0 if hi_end >= lo_end else -1.0
    if head:
        sign = -1.0 if head[0] == "-" else 1.0
    f = f_all * sign                                   # f increases towards the head
    fwd = np.zeros(3); fwd[ax] = sign
    side = np.zeros(3); side[side_ax] = 1.0
    # Feet: ground-contact vertices grouped into 4 clusters.
    g = z < 0.05 * H
    pts = np.stack([f[g], s_all[g]], 1)
    comps = components(pts, 0.012 * L)[:4]
    if len(comps) < 4:
        raise RuntimeError(f"found {len(comps)} feet, need 4")
    feet = [pts[c].mean(0) for c in comps]
    feet.sort(key=lambda p: p[0])                      # hind first
    hind, front = sorted(feet[:2], key=lambda p: p[1]), sorted(feet[2:], key=lambda p: p[1])
    f_h, f_f = (hind[0][0] + hind[1][0]) / 2, (front[0][0] + front[1][0]) / 2
    W = ext[side_ax]
    if prof["body_scale"]:
        # A long tail makes the overall length useless as a body measure: use nose-to-hips instead.
        L = (f[z > 0.3 * H].max() - f_h) * 1.35

    def slab(fc, half, s_lim):
        m = (np.abs(f - fc) < half) & (np.abs(s_all) < s_lim)
        return z[m]
    mid = (f_h + f_f) / 2
    mz = slab(mid, 0.06 * L, 0.15 * W)
    belly, top_mid = mz.min(), mz.max()
    top_h = np.percentile(slab(f_h, 0.05 * L, 0.3 * W), 97)
    top_f = np.percentile(slab(f_f, 0.05 * L, 0.3 * W), 97)
    depth = top_mid - belly
    hip_z = top_h - 0.42 * depth
    sh_z = top_f - 0.45 * depth
    # Nose and head.
    above = z > belly
    nose_i = np.argmax(np.where(above, f, -1e9))
    nose = np.array([f[nose_i], s_all[nose_i], z[nose_i]])
    head_len = prof["head_len"] * L
    hz = slab(nose[0] - head_len * 0.55, head_len * 0.25, 0.25 * W)
    head_c = np.array([nose[0] - head_len * 0.6, 0.0, np.percentile(hz, 45) if len(hz) else top_f])
    # Tail: vertices behind the croup, followed as a chain of slice centroids.
    tail_m = (f < f_h - 0.06 * L) & (z > 0.08 * H)
    tail = []
    if tail_m.sum() > 20:
        tf = f[tail_m]
        for q in np.linspace(tf.max(), tf.min(), max(6, prof["tail_bones"] + 2)):
            m = tail_m & (np.abs(f - q) < 0.03 * L)
            if m.sum():
                tail.append(np.array([q, s_all[m].mean(), z[m].mean()]))
    # Leg centrelines below the belly (actual mesh), per foot.
    def centreline(foot, upper):
        line = []
        for zz in np.linspace(0.03 * H, upper, 9):
            m = (np.abs(z - zz) < 0.012 * H) & (np.hypot(f - foot[0], s_all - foot[1]) < 0.09 * L)
            if m.sum() > 3:
                line.append(np.array([f[m].mean(), s_all[m].mean(), zz]))
        return line
    legs = {}
    for name, foot, top in (("hind.L", hind[1], hip_z), ("hind.R", hind[0], hip_z),
                            ("front.L", front[1], sh_z), ("front.R", front[0], sh_z)):
        legs[name] = {"foot": foot, "line": centreline(foot, min(belly, top) * 0.95), "top_z": top}
    return {"H": H, "L": L, "W": W, "fwd": fwd, "side": side, "f_h": f_h, "f_f": f_f, "belly": belly,
            "top_mid": top_mid, "hip_z": hip_z, "sh_z": sh_z, "nose": nose, "head_c": head_c, "tail": tail,
            "legs": legs, "prof": prof}


def to_world(a: dict, fsz) -> Vector:
    f, s, z = fsz
    return Vector(a["fwd"] * f + a["side"] * s + np.array([0, 0, z]))


def leg_line_at(line, zz):
    if not line:
        return None
    best = min(line, key=lambda p: abs(p[2] - zz))
    return best


# ------------------------------------------------------------------ skeleton
def build_armature(a: dict):
    arm_data = bpy.data.armatures.new("Armature")
    arm = bpy.data.objects.new("Armature", arm_data)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones
    W = lambda fsz: to_world(a, fsz)                          # noqa: E731
    H, L = a["H"], a["L"]

    def bone(name, head, tail, parent=None, deform=True, connect=False):
        b = eb.new(name)
        b.head, b.tail = head, tail
        if (b.tail - b.head).length < 1e-4:
            b.tail = b.head + Vector((0, 0, 0.01 * H))
        if parent is not None:
            b.parent = eb[parent]
            b.use_connect = connect
        b.use_deform = deform
        return b

    f_h, f_f = a["f_h"], a["f_f"]
    hip = (f_h, 0.0, a["hip_z"])
    sh = (f_f, 0.0, a["sh_z"])
    bone("root", W((0, 0, 0)), W((0, 0, 0.1 * H)), deform=False)
    pts = [np.array(hip) + (np.array(sh) - np.array(hip)) * t for t in (0, 0.33, 0.66, 1.0)]
    bone("pelvis", W(pts[0] - np.array([0.06 * L, 0, 0])), W(pts[0]), "root")
    bone("spine1", W(pts[0]), W(pts[1]), "pelvis", connect=True)
    bone("spine2", W(pts[1]), W(pts[2]), "spine1", connect=True)
    bone("chest", W(pts[2]), W(pts[3]), "spine2", connect=True)
    neck_top = np.array([a["head_c"][0] - 0.08 * L, 0.0, a["head_c"][2]])
    neck_mid = (np.array(sh) + neck_top) / 2 + np.array([0, 0, 0.04 * H])
    bone("neck1", W(sh), W(neck_mid), "chest", connect=True)
    bone("neck2", W(neck_mid), W(neck_top), "neck1", connect=True)
    bone("head", W(neck_top), W(a["nose"] - np.array([0.02 * L, 0, 0])), "neck2", connect=True)
    # Tail.
    parent = "pelvis"
    if a["tail"]:
        chain = [np.array([f_h - 0.06 * L, 0, a["hip_z"] + 0.05 * H])] + a["tail"][1:]
        nb = min(a["prof"]["tail_bones"], len(chain) - 1)
        idx = np.linspace(0, len(chain) - 1, nb + 1).round().astype(int)
        chain = [chain[i] for i in idx]
        for k in range(nb):
            bone(f"tail{k + 1}", W(chain[k]), W(chain[k + 1]), parent, connect=k > 0)
            parent = f"tail{k + 1}"
    # Legs.
    for name, leg in a["legs"].items():
        front = name.startswith("front")
        sfx = name.split(".")[1]
        foot = leg["foot"]
        top = np.array([f_f if front else f_h, foot[1] * 0.55, leg["top_z"]])
        line = leg["line"]
        lz = top[2]
        # Joint heights as fractions of the limb (fox-like digitigrade proportions).
        fr1, fr2 = a["prof"]["front" if front else "hind"]
        j1z, j2z = fr1 * lz, fr2 * lz                         # elbow, wrist / knee, hock (ankle)
        def at(zz, fallback_df):
            p = leg_line_at(line, zz)
            if p is not None and abs(p[2] - zz) < 0.06 * H:
                return np.array([p[0], p[1], zz])
            return np.array([foot[0] + fallback_df, foot[1], zz])
        j1 = at(j1z, -0.04 * L if front else 0.06 * L)
        j2 = at(j2z, 0.0 if front else -0.05 * L)
        ball = np.array([foot[0] + (0.02 * L if front else 0.01 * L), foot[1], 0.035 * H])
        toe = np.array([ball[0] + a["prof"]["toe"] * L, foot[1], 0.01 * H])
        root_par = "chest" if front else "pelvis"
        n1, n2, n3, n4 = ((f"upperarm.{sfx}", f"forearm.{sfx}", f"wrist.{sfx}", f"ftoe.{sfx}") if front else
                          (f"thigh.{sfx}", f"shin.{sfx}", f"hock.{sfx}", f"htoe.{sfx}"))
        bone(n1, W(top), W(j1), root_par)
        bone(n2, W(j1), W(j2), n1, connect=True)
        bone(n3, W(j2), W(ball), n2, connect=True)
        bone(n4, W(ball), W(toe), n3, connect=True)
        # IK controller at the ball of the foot, and a pole in front of knees / behind elbows.
        c = bone(f"IK_{name}", W(ball), W(ball + np.array([0.06 * L, 0, 0])), "root", deform=False)
        pole_off = -0.25 * L if front else 0.25 * L
        bone(f"POLE_{name}", W(j1 + np.array([pole_off, 0, 0])), W(j1 + np.array([pole_off, 0, 0.03 * H])),
             "root", deform=False)
    bpy.ops.object.mode_set(mode="POSE")
    for name in a["legs"]:
        front = name.startswith("front")
        sfx = name.split(".")[1]
        chain_end = f"wrist.{sfx}" if front else f"hock.{sfx}"
        toe = f"ftoe.{sfx}" if front else f"htoe.{sfx}"
        pb = arm.pose.bones[chain_end]
        ik = pb.constraints.new("IK")
        ik.target, ik.subtarget = arm, f"IK_{name}"
        ik.pole_target, ik.pole_subtarget = arm, f"POLE_{name}"
        ik.pole_angle = math.radians(-90)
        ik.chain_count = 3
        cr = arm.pose.bones[toe].constraints.new("COPY_ROTATION")
        cr.target, cr.subtarget = arm, f"IK_{name}"
        cr.owner_space = cr.target_space = "WORLD"
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm


def fix_pole_angles(arm, a):
    """Pick each leg's IK pole angle so the rest pose is reproduced (no twist at frame 0)."""
    scene = bpy.context.scene
    for name in a["legs"]:
        front = name.startswith("front")
        sfx = name.split(".")[1]
        end = arm.pose.bones[f"wrist.{sfx}" if front else f"hock.{sfx}"]
        upper = arm.pose.bones[f"upperarm.{sfx}" if front else f"thigh.{sfx}"]
        ik = end.constraints["IK"]
        best, best_err = 0.0, 1e9
        rest = (arm.data.bones[upper.name].matrix_local.to_3x3()).col[2].copy()
        for deg in range(-180, 181, 10):
            ik.pole_angle = math.radians(deg)
            bpy.context.view_layer.update()
            cur = (upper.matrix.to_3x3()).col[2]
            err = (cur - rest).length
            if err < best_err:
                best, best_err = deg, err
        ik.pole_angle = math.radians(best)
    bpy.context.view_layer.update()


def skin(obj, arm, smooth_passes: int = 0) -> dict:
    for o in bpy.context.scene.objects:
        o.select_set(False)
    obj.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    n = len(obj.data.vertices)
    weighted = np.zeros(n, bool)
    for v in obj.data.vertices:
        if any(g.weight > 1e-4 for g in v.groups):
            weighted[v.index] = True
    frac = weighted.mean()
    method = "heat"
    if frac < 0.97:
        method = "proxy"
        # Heat weighting failed on part of the mesh: compute on a voxel-remeshed copy, then transfer.
        for v in obj.vertex_groups:
            pass
        obj.vertex_groups.clear()
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.duplicate()
        proxy = bpy.context.view_layer.objects.active
        for m in list(proxy.modifiers):
            proxy.modifiers.remove(m)
        rm = proxy.modifiers.new("remesh", "REMESH")
        rm.mode = "VOXEL"
        rm.voxel_size = max(0.004, proxy.dimensions.z / 120)
        bpy.ops.object.modifier_apply(modifier="remesh")
        proxy.select_set(True)
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        dt = obj.modifiers.new("transfer", "DATA_TRANSFER")
        dt.object = proxy
        dt.use_vert_data = True
        dt.data_types_verts = {"VGROUP_WEIGHTS"}
        dt.vert_mapping = "POLYINTERP_NEAREST"
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.datalayout_transfer(modifier="transfer")
        bpy.ops.object.modifier_move_to_index(modifier="transfer", index=0)
        bpy.ops.object.modifier_apply(modifier="transfer")
        bpy.data.objects.remove(proxy, do_unlink=True)
        weighted = np.array([any(g.weight > 1e-4 for g in v.groups) for v in obj.data.vertices])
    filled = fill_unweighted(obj, weighted)
    smoothed = 0
    if smooth_passes:
        smooth_weights(obj, smooth_passes)          # joints stretch rather than crease
        smoothed = smooth_passes
    return {"method": method, "weighted_fraction": float(weighted.mean()), "filled_from_neighbours": filled,
            "welded_vertices": int(obj.get("welded_vertices", 0)), "smooth_passes": smoothed}


def smooth_weights(obj, passes: int, limit: int = 4) -> None:
    """Laplacian smoothing of all bone weights over the mesh edges, then keep the
    ``limit`` strongest influences per vertex and normalise them."""
    me = obj.data
    n, groups = len(me.vertices), list(obj.vertex_groups)
    Wt = np.zeros((n, len(groups)))
    for v in me.vertices:
        for g in v.groups:
            Wt[v.index, g.group] = g.weight
    e = np.empty(len(me.edges) * 2, np.int64)
    me.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    deg = np.bincount(e.ravel(), minlength=n).astype(float)
    has = deg > 0
    for _ in range(passes):
        acc = np.zeros_like(Wt)
        np.add.at(acc, e[:, 0], Wt[e[:, 1]])
        np.add.at(acc, e[:, 1], Wt[e[:, 0]])
        Wt[has] = 0.5 * Wt[has] + 0.5 * acc[has] / deg[has, None]
    top = np.argsort(-Wt, axis=1)[:, :limit]
    keep = np.zeros_like(Wt, bool)
    np.put_along_axis(keep, top, True, axis=1)
    Wt = np.where(keep & (Wt > 1e-3), Wt, 0.0)
    Wt /= np.maximum(Wt.sum(1, keepdims=True), 1e-9)
    for j, g in enumerate(groups):
        g.remove(list(range(n)))
        idx = np.flatnonzero(Wt[:, j] > 0)
        for i in idx:
            g.add([int(i)], float(Wt[i, j]), "REPLACE")


def fill_unweighted(obj, weighted: np.ndarray) -> int:
    """Give vertices the heat solver missed the weights of their nearest weighted vertex (no left-behind bits)."""
    from mathutils.kdtree import KDTree
    me = obj.data
    idx = np.flatnonzero(weighted)
    if len(idx) == len(me.vertices) or not len(idx):
        return 0
    kd = KDTree(len(idx))
    for i in idx:
        kd.insert(me.vertices[int(i)].co, int(i))
    kd.balance()
    groups = {g.index: g for g in obj.vertex_groups}
    n = 0
    for v in me.vertices:
        if weighted[v.index]:
            continue
        _, src, _ = kd.find(v.co)
        for g in me.vertices[src].groups:
            groups[g.group].add([v.index], g.weight, "REPLACE")
        n += 1
    return n


# ------------------------------------------------------------------ motion
GAITS = {
    # name: cycle seconds, duty factor (stance fraction), phase per leg, stride (x leg length), lift (x leg length)
    "fox": {
        "walk": (1.05, 0.66, {"hind.L": 0.0, "front.L": 0.25, "hind.R": 0.5, "front.R": 0.75}, 0.85, 0.16),
        "trot": (0.62, 0.45, {"hind.L": 0.0, "front.R": 0.0, "hind.R": 0.5, "front.L": 0.5}, 1.45, 0.26),
    },
    # Primates walk in diagonal sequence (hind foot followed by the opposite hand); howlers are slow.
    "primate": {
        "walk": (1.25, 0.70, {"hind.L": 0.0, "front.R": 0.25, "hind.R": 0.5, "front.L": 0.75}, 0.80, 0.15),
        "run": (0.72, 0.48, {"hind.L": 0.0, "front.R": 0.18, "hind.R": 0.5, "front.L": 0.68}, 1.25, 0.24),
    },
}


def foot_path(phase: float, duty: float, stride: float, lift: float):
    """Foot offset (forward, up) at a cycle phase: linear stance backwards, arched swing forwards."""
    if phase < duty:
        t = phase / duty
        return stride * (0.5 - t), 0.0
    t = (phase - duty) / (1 - duty)
    fwd = stride * (-0.5 + (1 - math.cos(t * math.pi)) / 2)
    up = lift * math.sin(t * math.pi) ** 1.3
    return fwd, up


def key_pose_bone(pb, frame, loc=None, rot=None):
    if loc is not None:
        pb.location = loc
        pb.keyframe_insert("location", frame=frame)
    if rot is not None:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = rot
        pb.keyframe_insert("rotation_euler", frame=frame)


def make_action(arm, a, name: str, frames: int, pose_fn) -> bpy.types.Action:
    act = bpy.data.actions.new(name)
    arm.animation_data_create()
    arm.animation_data.action = act
    for fr in range(frames + 1):
        pose_fn(fr / frames, fr)
    for fc in act.fcurves:                      # seamless loop
        fc.modifiers.new("CYCLES")
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
    track = arm.animation_data.nla_tracks.new()
    track.name = name
    track.strips.new(name, 1, act)
    arm.animation_data.action = None
    return act


def bone_axes(arm, bone_name):
    """Armature-space -> bone-local converter for location offsets."""
    b = arm.data.bones[bone_name]
    return b.matrix_local.to_3x3().inverted()


def animate(arm, a) -> dict:
    H, L = a["H"], a["L"]
    leg_len = (a["hip_z"] + a["sh_z"]) / 2
    fwd = Vector(a["fwd"])
    up = Vector((0, 0, 1))
    pb = arm.pose.bones
    tails = [f"tail{k}" for k in range(1, 20) if f"tail{k}" in pb]
    primate = a["prof"]["fast"] == "run"
    gaits = GAITS["primate" if primate else "fox"]
    speeds = {}

    def reset():
        for p in pb:
            p.location = (0, 0, 0)
            p.rotation_mode = "XYZ"
            p.rotation_euler = (0, 0, 0)

    def gait_fn(gname):
        cycle, duty, phases, stride_k, lift_k = gaits[gname]
        stride, lift = stride_k * leg_len, lift_k * leg_len
        speeds[gname] = stride / (cycle * duty)        # ground speed while a foot is planted
        def fn(t, fr):
            reset()
            for leg, ph in phases.items():
                fo, upo = foot_path((t + ph) % 1.0, duty, stride, lift)
                off = fwd * fo + up * upo
                ctl = pb[f"IK_{leg}"]
                key_pose_bone(ctl, fr, loc=bone_axes(arm, ctl.name) @ off)
                key_pose_bone(ctl, fr, rot=(0, 0, 0))
                pole = pb[f"POLE_{leg}"]
                key_pose_bone(pole, fr, loc=bone_axes(arm, pole.name) @ (fwd * fo * 0.5))
            bob = -abs(math.sin(t * 2 * math.pi * 2)) * 0.025 * H + 0.012 * H
            roll = math.sin(t * 2 * math.pi) * math.radians(3 if gname == "walk" else 4)
            key_pose_bone(pb["pelvis"], fr, loc=bone_axes(arm, "pelvis") @ (up * bob), rot=(0, roll, 0))
            key_pose_bone(pb["chest"], fr, rot=(0, -roll * 0.8, math.sin(t * 2 * math.pi) * math.radians(3)))
            key_pose_bone(pb["neck1"], fr, rot=(math.sin(t * 4 * math.pi) * math.radians(4), 0, 0))
            key_pose_bone(pb["head"], fr, rot=(-math.sin(t * 4 * math.pi) * math.radians(3), 0, 0))
            for k, n in enumerate(tails):
                if primate:   # long prehensile tail: a slow travelling wave, the tip curling a little more
                    u = k / max(1, len(tails) - 1)
                    key_pose_bone(pb[n], fr, rot=(math.radians(1 + 1.5 * u) * math.sin(t * 2 * math.pi - k * 0.5), 0,
                                                  math.radians(1.5 + 2 * u) * math.sin(t * 2 * math.pi - k * 0.55)))
                else:
                    key_pose_bone(pb[n], fr, rot=(math.radians(4) * math.sin(t * 2 * math.pi * 2 - k * 0.6), 0,
                                                  math.radians(7 + 3 * k) * math.sin(t * 2 * math.pi - k * 0.7)))
        return fn, int(round(cycle * FPS))

    def idle_fn(t, fr):
        reset()
        for leg in a["legs"]:
            key_pose_bone(pb[f"IK_{leg}"], fr, loc=(0, 0, 0), rot=(0, 0, 0))
            key_pose_bone(pb[f"POLE_{leg}"], fr, loc=(0, 0, 0))
        breath = math.sin(t * 2 * math.pi * 3) * math.radians(1.2)
        key_pose_bone(pb["pelvis"], fr, loc=(0, 0, 0), rot=(0, 0, 0))
        key_pose_bone(pb["chest"], fr, rot=(breath, 0, 0))
        look = math.sin(t * 2 * math.pi) * math.radians(22) * (0.5 + 0.5 * math.sin(t * 2 * math.pi * 0.5 + 1))
        key_pose_bone(pb["neck2"], fr, rot=(math.radians(3) * math.sin(t * 2 * math.pi * 2), 0, look * 0.5))
        key_pose_bone(pb["head"], fr, rot=(0, 0, look * 0.6))
        for k, n in enumerate(tails):
            amp = (1 + 0.4 * k) if primate else (5 + 2 * k)
            key_pose_bone(pb[n], fr, rot=(0, 0, math.radians(amp) * math.sin(t * 2 * math.pi * 2 - k * 0.8)))

    acts = {}
    for gname in gaits:
        fn, frames = gait_fn(gname)
        acts[gname] = make_action(arm, a, gname, frames, fn)
    acts["idle"] = make_action(arm, a, "idle", int(4 * FPS), idle_fn)
    return {k: {"frames": len(range(int(v.frame_range[1]) + 1)), "ground_speed_mps": round(speeds.get(k, 0.0), 3)}
            for k, v in acts.items()}


# ------------------------------------------------------------------ main
def main() -> None:
    o = args()
    obj = import_mesh(o["in"])
    scale = normalise(obj, float(o["height"]) if o.get("height") else None)
    V = verts(obj)
    prof = dict(PROFILES[o["profile"]])
    if o.get("tail_bones"):
        prof["tail_bones"] = int(o["tail_bones"])
    a = anatomy(V, prof, o.get("head"))
    arm = build_armature(a)
    fix_pole_angles(arm, a)
    sk = skin(obj, arm, prof["smooth"])
    anims = animate(arm, a)
    bpy.context.scene.render.fps = FPS
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.export_scene.gltf(filepath=o["out"], export_format="GLB", export_animations=True,
                              export_animation_mode="NLA_TRACKS", export_force_sampling=True,
                              export_def_bones=True, export_skins=True, export_yup=True,
                              export_image_format="JPEG", export_apply=False)
    report = {
        "source": o["in"], "output": o["out"], "scale_applied": scale, "profile": o["profile"],
        "dimensions_m": [round(x, 3) for x in obj.dimensions],
        "anatomy": {"length_m": round(a["L"], 3), "height_m": round(a["H"], 3), "belly_m": round(a["belly"], 3),
                    "hip_m": round(a["hip_z"], 3), "shoulder_m": round(a["sh_z"], 3),
                    "tail_points": len(a["tail"]),
                    "leg_centreline_samples": {k: len(v["line"]) for k, v in a["legs"].items()}},
        "bones": len([b for b in arm.data.bones if b.use_deform]),
        "skin": sk, "animations": anims,
    }
    print("RIG_REPORT " + json.dumps(report))
    if o.get("report"):
        Path(o["report"]).write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
