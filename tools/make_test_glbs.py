"""Write small synthetic GLB files that exercise the realistic renderer.

* ``leaf_card.glb`` - two crossed quads with an RGBA leaf texture,
  ``alphaMode: MASK`` and ``doubleSided`` (how scanned plants and grass are
  usually made).
* ``textured_ball.glb`` - a UV sphere with base-colour, normal and
  metallic-roughness maps and *no* ``metallicFactor`` (glTF then means fully
  metallic - exactly what the Hunyuan3D animals do).

Used by the tests and handy for checking a new GPU/driver:

    python tools/make_test_glbs.py /tmp/glbs
"""

from __future__ import annotations

import io
import json
import math
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _write_glb(path: Path, gltf: dict, blobs: list[bytes]) -> None:
    """Pack buffer views (in order) + JSON into a binary glTF."""
    bin_data = b""
    views = []
    for blob in blobs:
        while len(bin_data) % 4:
            bin_data += b"\x00"
        views.append({"buffer": 0, "byteOffset": len(bin_data), "byteLength": len(blob)})
        bin_data += blob
    while len(bin_data) % 4:
        bin_data += b"\x00"
    for i, v in enumerate(gltf.pop("_view_targets", [])):
        if v:
            views[i]["target"] = v
    gltf["bufferViews"] = views
    gltf["buffers"] = [{"byteLength": len(bin_data)}]
    js = json.dumps(gltf, separators=(",", ":")).encode()
    while len(js) % 4:
        js += b" "
    total = 12 + 8 + len(js) + 8 + len(bin_data)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total))
        fh.write(struct.pack("<I4s", len(js), b"JSON") + js)
        fh.write(struct.pack("<I4s", len(bin_data), b"BIN\x00") + bin_data)


def _accessor(view: int, arr: np.ndarray, kind: str, comp: int, minmax: bool = False) -> dict:
    a = {"bufferView": view, "componentType": comp, "count": int(arr.shape[0]), "type": kind}
    if minmax:
        a["min"] = arr.min(0).tolist()
        a["max"] = arr.max(0).tolist()
    return a


def leaf_texture(size: int = 256) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((size * 0.18, size * 0.05, size * 0.82, size * 0.95), fill=(70, 130, 45, 255))
    d.line((size / 2, size * 0.08, size / 2, size * 0.95), fill=(150, 190, 90, 255), width=4)
    return img


def make_leaf_card(path: Path) -> None:
    pos, nrm, uv, idx = [], [], [], []
    for k, ang in enumerate((0.0, math.pi / 2)):
        c, s = math.cos(ang), math.sin(ang)
        base = len(pos)
        for (u, v) in ((0, 0), (1, 0), (1, 1), (0, 1)):
            x = (u - 0.5) * 0.6
            pos.append((x * c, x * s, v * 1.0))     # glTF is Y-up: put height in Y
            nrm.append((-s, c, 0.0))
            uv.append((u, 1 - v))
        idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    P = np.array([(p[0], p[2], -p[1]) for p in pos], np.float32)
    N = np.array([(n[0], n[2], -n[1]) for n in nrm], np.float32)
    U = np.array(uv, np.float32)
    I = np.array(idx, np.uint16)
    tex = _png(leaf_texture())
    gltf = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "leaf_card"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                                    "indices": 3, "material": 0}]}],
        "materials": [{"name": "leaf", "alphaMode": "MASK", "alphaCutoff": 0.5, "doubleSided": True,
                       "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0,
                                                "roughnessFactor": 0.8}}],
        "textures": [{"source": 0}], "images": [{"bufferView": 4, "mimeType": "image/png"}],
        "accessors": [_accessor(0, P, "VEC3", 5126, True), _accessor(1, N, "VEC3", 5126),
                      _accessor(2, U, "VEC2", 5126), _accessor(3, I.reshape(-1, 1), "SCALAR", 5123)],
        "_view_targets": [34962, 34962, 34962, 34963, None],
    }
    gltf["accessors"][3]["count"] = int(I.size)
    _write_glb(path, gltf, [P.tobytes(), N.tobytes(), U.tobytes(), I.tobytes(), tex])


def make_textured_ball(path: Path, rows: int = 24, cols: int = 32) -> None:
    pos, nrm, tan, uv = [], [], [], []
    for r in range(rows + 1):
        v = r / rows
        th = v * math.pi
        for c in range(cols + 1):
            u = c / cols
            ph = u * 2 * math.pi
            x, y, z = math.sin(th) * math.cos(ph), math.cos(th), math.sin(th) * math.sin(ph)
            pos.append((x * 0.5, y * 0.5 + 0.5, z * 0.5))
            nrm.append((x, y, z))
            tan.append((-math.sin(ph), 0.0, math.cos(ph), 1.0))
            uv.append((u, v))
    idx = []
    for r in range(rows):
        for c in range(cols):
            a = r * (cols + 1) + c
            b = a + cols + 1
            idx += [a, b, a + 1, a + 1, b, b + 1]
    P, N, T = (np.array(x, np.float32) for x in (pos, nrm, tan))
    U = np.array(uv, np.float32)
    I = np.array(idx, np.uint16)
    size = 128
    yy, xx = np.mgrid[0:size, 0:size]
    checker = ((xx // 16 + yy // 16) % 2).astype(np.float32)
    base = np.stack([150 + 60 * checker, 105 + 40 * checker, 70 + 20 * checker, np.full_like(checker, 255)], -1)
    bump = np.sin(xx / size * 2 * math.pi * 8)
    nmap = np.stack([128 + 60 * np.cos(xx / size * 2 * math.pi * 8), np.full_like(bump, 128),
                     np.full_like(bump, 230)], -1)
    mr = np.stack([np.full_like(bump, 255), np.full_like(bump, 200), np.full_like(bump, 0)], -1)  # rough, not metal
    imgs = [_png(Image.fromarray(a.astype(np.uint8), m)) for a, m in ((base, "RGBA"), (nmap, "RGB"), (mr, "RGB"))]
    gltf = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "ball"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TANGENT": 2, "TEXCOORD_0": 3},
                                    "indices": 4, "material": 0}]}],
        # No metallicFactor: glTF default 1.0 (what generated models ship with).
        "materials": [{"name": "fur", "normalTexture": {"index": 1},
                       "pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                "metallicRoughnessTexture": {"index": 2}}}],
        "textures": [{"source": 0}, {"source": 1}, {"source": 2}],
        "images": [{"bufferView": 5, "mimeType": "image/png"}, {"bufferView": 6, "mimeType": "image/png"},
                   {"bufferView": 7, "mimeType": "image/png"}],
        "accessors": [_accessor(0, P, "VEC3", 5126, True), _accessor(1, N, "VEC3", 5126),
                      _accessor(2, T, "VEC4", 5126), _accessor(3, U, "VEC2", 5126),
                      {"bufferView": 4, "componentType": 5123, "count": int(I.size), "type": "SCALAR"}],
        "_view_targets": [34962, 34962, 34962, 34962, 34963, None, None, None],
    }
    _write_glb(path, gltf, [P.tobytes(), N.tobytes(), T.tobytes(), U.tobytes(), I.tobytes(), *imgs])


def make_skinned_bar(path: Path, segments: int = 8) -> None:
    """A two-bone skinned box (like a leg) with 'bend' and 'idle' animations - tests animated models."""
    pos, nrm, joints, weights, idx = [], [], [], [], []
    for i in range(segments + 1):
        y = i / segments                                   # glTF Y-up: the bar stands 1 m tall
        w1 = min(1.0, max(0.0, (y - 0.35) / 0.3))
        for (x, z, nx, nz) in ((-0.05, -0.05, -1, 0), (0.05, -0.05, 0, -1), (0.05, 0.05, 1, 0), (-0.05, 0.05, 0, 1)):
            pos.append((x, y, z))
            nrm.append((nx, 0, nz))
            joints.append((0, 1, 0, 0))
            weights.append((1 - w1, w1, 0, 0))
    for i in range(segments):
        for k in range(4):
            a, b = i * 4 + k, i * 4 + (k + 1) % 4
            idx += [a, b, b + 4, a, b + 4, a + 4]
    P, N, Wt = (np.array(x, np.float32) for x in (pos, nrm, weights))
    J = np.array(joints, np.uint8)
    I = np.array(idx, np.uint16)
    ibm = np.array([np.eye(4), np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, -0.5, 0, 1]])], np.float32)
    times = np.array([0.0, 0.5, 1.0], np.float32)
    s45 = math.sin(math.radians(22.5))
    c45 = math.cos(math.radians(22.5))
    rots = np.array([[0, 0, 0, 1], [s45, 0, 0, c45], [0, 0, 0, 1]], np.float32)       # bend 45 degrees and back
    still = np.array([[0, 0, 0, 1], [0, 0, 0, 1], [0, 0, 0, 1]], np.float32)
    gltf = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 1]}],
        "nodes": [{"name": "bar", "mesh": 0, "skin": 0},
                  {"name": "bone0", "children": [2]},
                  {"name": "bone1", "translation": [0, 0.5, 0]}],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": 5, "skeleton": 1}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "JOINTS_0": 2, "WEIGHTS_0": 3},
                                    "indices": 4, "material": 0}]}],
        "materials": [{"name": "m", "pbrMetallicRoughness": {"baseColorFactor": [0.7, 0.5, 0.3, 1],
                                                             "metallicFactor": 0.0}}],
        "animations": [
            {"name": "bend", "samplers": [{"input": 6, "output": 7, "interpolation": "LINEAR"}],
             "channels": [{"sampler": 0, "target": {"node": 2, "path": "rotation"}}]},
            {"name": "idle", "samplers": [{"input": 6, "output": 8, "interpolation": "LINEAR"}],
             "channels": [{"sampler": 0, "target": {"node": 2, "path": "rotation"}}]}],
        "accessors": [_accessor(0, P, "VEC3", 5126, True), _accessor(1, N, "VEC3", 5126),
                      {"bufferView": 2, "componentType": 5121, "count": len(J), "type": "VEC4"},
                      _accessor(3, Wt, "VEC4", 5126),
                      {"bufferView": 4, "componentType": 5123, "count": int(I.size), "type": "SCALAR"},
                      {"bufferView": 5, "componentType": 5126, "count": 2, "type": "MAT4"},
                      {"bufferView": 6, "componentType": 5126, "count": 3, "type": "SCALAR",
                       "min": [0.0], "max": [1.0]},
                      {"bufferView": 7, "componentType": 5126, "count": 3, "type": "VEC4"},
                      {"bufferView": 8, "componentType": 5126, "count": 3, "type": "VEC4"}],
        "_view_targets": [34962, 34962, 34962, 34962, 34963, None, None, None, None],
    }
    blobs = [P.tobytes(), N.tobytes(), J.tobytes(), Wt.tobytes(), I.tobytes(),
             ibm.reshape(2, 16).tobytes(), times.tobytes(), rots.tobytes(), still.tobytes()]
    _write_glb(path, gltf, blobs)


def main(argv=None) -> int:
    out = Path((argv or sys.argv[1:] or ["."])[0])
    out.mkdir(parents=True, exist_ok=True)
    make_leaf_card(out / "leaf_card.glb")
    make_textured_ball(out / "textured_ball.glb")
    make_textured_ball(out / "textured_ball_lod.glb", rows=8, cols=10)
    make_skinned_bar(out / "skinned_bar.glb")
    print("wrote leaf_card.glb, textured_ball.glb and textured_ball_lod.glb to", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
