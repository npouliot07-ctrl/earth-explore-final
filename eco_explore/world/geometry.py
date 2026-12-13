"""Procedural mesh construction.

``MeshBuilder`` accumulates triangles (positions, normals, vertex colours and
UVs) from simple primitives - spheres, ellipsoids, cylinders, cones, boxes,
quads - each placed with an optional transform. The result is a single Panda3D
``GeomNode``, which keeps draw calls low when many primitives are combined.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
from panda3d.core import (
    Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat, GeomVertexWriter,
    LMatrix4f, LVector3f, LPoint3f, NodePath,
)

Color = Sequence[float]


def hpr_matrix(h: float = 0.0, p: float = 0.0, r: float = 0.0, scale=(1, 1, 1), pos=(0, 0, 0)) -> LMatrix4f:
    """Build a transform matrix from heading/pitch/roll (degrees), scale and position."""
    np_ = NodePath("tmp")
    np_.setHpr(h, p, r)
    np_.setScale(*scale)
    np_.setPos(*pos)
    return LMatrix4f(np_.getMat())


class MeshBuilder:
    def __init__(self, name: str = "mesh") -> None:
        self.name = name
        self.pos: list[tuple[float, float, float]] = []
        self.nrm: list[tuple[float, float, float]] = []
        self.col: list[tuple[float, float, float, float]] = []
        self.uv: list[tuple[float, float]] = []
        self.tris: list[tuple[int, int, int]] = []

    # ------------------------------------------------------------- low level
    def _add_vertex(self, p, n, c, uv, mat: LMatrix4f | None):
        if mat is not None:
            pp = mat.xformPoint(LPoint3f(*p))
            nn = mat.xformVec(LVector3f(*n))
            nn.normalize()
            p, n = (pp.x, pp.y, pp.z), (nn.x, nn.y, nn.z)
        self.pos.append(p)
        self.nrm.append(n)
        self.col.append(tuple(c) if len(c) == 4 else (c[0], c[1], c[2], 1.0))
        self.uv.append(uv)
        return len(self.pos) - 1

    def add_grid(self, rows: int, cols: int, fn, color_fn, mat=None, flip=False) -> None:
        """Generic parametric surface: fn(u, v) -> (pos, normal)."""
        base = len(self.pos)
        for i in range(rows + 1):
            v = i / rows
            for j in range(cols + 1):
                u = j / cols
                p, n = fn(u, v)
                self._add_vertex(p, n, color_fn(u, v, p), (u, v), mat)
        stride = cols + 1
        for i in range(rows):
            for j in range(cols):
                a = base + i * stride + j
                b, c, d = a + 1, a + stride, a + stride + 1
                # Counter-clockwise when seen from outside (u = around, v = up).
                if flip:
                    self.tris += [(a, c, b), (b, c, d)]
                else:
                    self.tris += [(a, b, c), (b, d, c)]

    # ------------------------------------------------------------- primitives
    def ellipsoid(self, radii=(1, 1, 1), color: Color = (1, 1, 1), mat=None, rows=8, cols=12,
                  color_fn=None, noise: float = 0.0, seed: int = 0, inward: bool = False) -> None:
        rx, ry, rz = radii
        rng = np.random.default_rng(seed)
        bumps = rng.uniform(-noise, noise, size=(rows + 1, cols + 1)) if noise else None
        if bumps is not None:
            bumps[:, -1] = bumps[:, 0]
            bumps[0, :] = bumps[0, 0]
            bumps[-1, :] = bumps[-1, 0]

        def fn(u, v):
            theta = u * math.tau
            phi = v * math.pi
            sx, sy, sz = math.sin(phi) * math.cos(theta), math.sin(phi) * math.sin(theta), -math.cos(phi)
            k = 1.0
            if bumps is not None:
                k += bumps[int(round(v * rows)), int(round(u * cols))]
            p = (sx * rx * k, sy * ry * k, sz * rz * k)
            n = (sx / max(rx, 1e-6), sy / max(ry, 1e-6), sz / max(rz, 1e-6))
            ln = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) or 1
            n = (n[0] / ln, n[1] / ln, n[2] / ln)
            if inward:
                n = (-n[0], -n[1], -n[2])
            return p, n

        cf = color_fn or (lambda u, v, p: color)
        self.add_grid(rows, cols, fn, cf, mat, flip=inward)

    def sphere(self, r=1.0, **kw) -> None:
        self.ellipsoid((r, r, r), **kw)

    def cylinder(self, r0=1.0, r1=1.0, height=1.0, color: Color = (1, 1, 1), mat=None, cols=8,
                 rows=1, color_fn=None, caps=True, bend=(0.0, 0.0)) -> None:
        """Tapered cylinder along +Z from 0 to height. ``bend`` curves the top (x, y)."""
        bx, by = bend

        def fn(u, v):
            theta = u * math.tau
            r = r0 + (r1 - r0) * v
            off = (bx * v * v, by * v * v)
            p = (math.cos(theta) * r + off[0], math.sin(theta) * r + off[1], v * height)
            n = (math.cos(theta), math.sin(theta), (r0 - r1) / max(height, 1e-6))
            return p, n

        cf = color_fn or (lambda u, v, p: color)
        self.add_grid(rows, cols, fn, cf, mat)
        if caps and r1 > 0.001:
            self._disc((bx, by, height), r1, (0, 0, 1), color, mat, cols)

    def cone(self, r=1.0, height=1.0, color: Color = (1, 1, 1), mat=None, cols=8, color_fn=None) -> None:
        self.cylinder(r, 0.0, height, color, mat, cols, color_fn=color_fn, caps=False)

    def _disc(self, center, r, normal, color, mat, cols=8) -> None:
        c = self._add_vertex(center, normal, color, (0.5, 0.5), mat)
        ring = []
        for j in range(cols):
            t = j / cols * math.tau
            ring.append(self._add_vertex((center[0] + math.cos(t) * r, center[1] + math.sin(t) * r, center[2]),
                                         normal, color, (0.5 + 0.5 * math.cos(t), 0.5 + 0.5 * math.sin(t)), mat))
        for j in range(cols):
            self.tris.append((c, ring[j], ring[(j + 1) % cols]))

    def box(self, size=(1, 1, 1), color: Color = (1, 1, 1), mat=None, center=(0, 0, 0)) -> None:
        sx, sy, sz = (s / 2 for s in size)
        cx, cy, cz = center
        faces = [
            ((1, 0, 0), [(sx, -sy, -sz), (sx, sy, -sz), (sx, sy, sz), (sx, -sy, sz)]),
            ((-1, 0, 0), [(-sx, sy, -sz), (-sx, -sy, -sz), (-sx, -sy, sz), (-sx, sy, sz)]),
            ((0, 1, 0), [(sx, sy, -sz), (-sx, sy, -sz), (-sx, sy, sz), (sx, sy, sz)]),
            ((0, -1, 0), [(-sx, -sy, -sz), (sx, -sy, -sz), (sx, -sy, sz), (-sx, -sy, sz)]),
            ((0, 0, 1), [(-sx, -sy, sz), (sx, -sy, sz), (sx, sy, sz), (-sx, sy, sz)]),
            ((0, 0, -1), [(-sx, sy, -sz), (sx, sy, -sz), (sx, -sy, -sz), (-sx, -sy, -sz)]),
        ]
        for n, quad in faces:
            idx = [self._add_vertex((p[0] + cx, p[1] + cy, p[2] + cz), n, color, (k % 2, k // 2), mat)
                   for k, p in enumerate(quad)]
            self.tris += [(idx[0], idx[1], idx[2]), (idx[0], idx[2], idx[3])]

    def quad(self, corners, color: Color = (1, 1, 1), mat=None, double_sided=True, colors=None) -> None:
        """Arbitrary quad from four corners (counter-clockwise)."""
        a, b, c = (np.array(x, dtype=float) for x in corners[:3])
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n) or 1.0
        n = tuple(n / ln)
        uvs = [(0, 0), (1, 0), (1, 1), (0, 1)]
        cols = colors or [color] * 4
        idx = [self._add_vertex(tuple(p), n, cols[k], uvs[k], mat) for k, p in enumerate(corners)]
        self.tris += [(idx[0], idx[1], idx[2]), (idx[0], idx[2], idx[3])]
        if double_sided:
            nb = (-n[0], -n[1], -n[2])
            idx2 = [self._add_vertex(tuple(p), nb, cols[k], uvs[k], mat) for k, p in enumerate(corners)]
            self.tris += [(idx2[0], idx2[2], idx2[1]), (idx2[0], idx2[3], idx2[2])]

    def triangle(self, a, b, c, color: Color = (1, 1, 1), mat=None, double_sided=True, colors=None) -> None:
        pa, pb, pc = (np.array(x, dtype=float) for x in (a, b, c))
        n = np.cross(pb - pa, pc - pa)
        n = tuple(n / (np.linalg.norm(n) or 1.0))
        cols = colors or [color] * 3
        i = [self._add_vertex(tuple(p), n, cols[k], (k * 0.5, k % 2), mat) for k, p in enumerate((a, b, c))]
        self.tris.append(tuple(i))
        if double_sided:
            nb = (-n[0], -n[1], -n[2])
            j = [self._add_vertex(tuple(p), nb, cols[k], (k * 0.5, k % 2), mat) for k, p in enumerate((a, b, c))]
            self.tris.append((j[0], j[2], j[1]))

    def extend(self, other: "MeshBuilder", mat: LMatrix4f | None = None) -> None:
        base = len(self.pos)
        if mat is None:
            self.pos += other.pos
            self.nrm += other.nrm
        else:
            for p, n in zip(other.pos, other.nrm):
                pp = mat.xformPoint(LPoint3f(*p))
                nn = mat.xformVec(LVector3f(*n))
                nn.normalize()
                self.pos.append((pp.x, pp.y, pp.z))
                self.nrm.append((nn.x, nn.y, nn.z))
        self.col += other.col
        self.uv += other.uv
        self.tris += [(a + base, b + base, c + base) for a, b, c in other.tris]

    # ----------------------------------------------------------------- output
    def is_empty(self) -> bool:
        return not self.tris

    def build(self) -> GeomNode:
        if not self.pos:
            return GeomNode(self.name)
        np_ = fast_mesh(self.name, np.asarray(self.pos, np.float32), np.asarray(self.nrm, np.float32),
                        np.asarray(self.col, np.float32), np.asarray(self.uv, np.float32),
                        np.asarray(self.tris, np.uint32))
        return np_.node()

    def node_path(self) -> NodePath:
        return NodePath(self.build())


def fast_mesh(name: str, positions: np.ndarray, normals: np.ndarray, colors: np.ndarray,
              uvs: np.ndarray, triangles: np.ndarray) -> NodePath:
    """Build a mesh directly from NumPy arrays (used for large terrain/globe meshes)."""
    from panda3d.core import GeomVertexArrayFormat, InternalName
    n = len(positions)
    fmt_arr = GeomVertexArrayFormat()
    fmt_arr.addColumn(InternalName.getVertex(), 3, Geom.NTFloat32, Geom.CPoint)
    fmt_arr.addColumn(InternalName.getNormal(), 3, Geom.NTFloat32, Geom.CNormal)
    fmt_arr.addColumn(InternalName.getColor(), 4, Geom.NTFloat32, Geom.CColor)
    fmt_arr.addColumn(InternalName.getTexcoord(), 2, Geom.NTFloat32, Geom.CTexcoord)
    fmt = GeomVertexFormat.registerFormat(GeomVertexFormat(fmt_arr))
    vdata = GeomVertexData(name, fmt, Geom.UHStatic)
    vdata.uncleanSetNumRows(n)
    data = np.concatenate([positions, normals, colors, uvs], axis=1).astype(np.float32)
    handle = vdata.modifyArray(0).modifyHandle()
    handle.copyDataFrom(memoryview(data.tobytes()))
    prim = GeomTriangles(Geom.UHStatic)
    prim.setIndexType(Geom.NTUint32)
    idx = triangles.astype(np.uint32).ravel()
    iarr = prim.modifyVertices()
    iarr.uncleanSetNumRows(len(idx))
    iarr.modifyHandle().copyDataFrom(memoryview(idx.tobytes()))
    geom = Geom(vdata)
    geom.addPrimitive(prim)
    node = GeomNode(name)
    node.addGeom(geom)
    return NodePath(node)


def uv_sphere_arrays(radius: float, rows: int, cols: int):
    """Arrays for a UV sphere with equirectangular texture coordinates.

    Longitude 0 maps to u = 0.5 (standard equirectangular Earth textures).
    """
    v = np.linspace(0, 1, rows + 1)
    u = np.linspace(0, 1, cols + 1)
    uu, vv = np.meshgrid(u, v)
    lon = (uu - 0.5) * 2 * np.pi
    lat = (vv - 0.5) * np.pi
    x = np.cos(lat) * np.cos(lon)
    y = np.cos(lat) * np.sin(lon)
    z = np.sin(lat)
    pos = np.stack([x, y, z], -1).reshape(-1, 3) * radius
    nrm = pos / radius
    uvs = np.stack([uu, vv], -1).reshape(-1, 2)
    cols_arr = np.ones((len(pos), 4))
    tris = []
    stride = cols + 1
    for i in range(rows):
        for j in range(cols):
            a = i * stride + j
            tris.append((a, a + 1, a + stride))
            tris.append((a + 1, a + stride + 1, a + stride))
    return pos, nrm, cols_arr, uvs, np.array(tris)


def latlon_to_xyz(lat: float, lon: float, radius: float = 1.0) -> tuple[float, float, float]:
    la, lo = math.radians(lat), math.radians(lon)
    return (radius * math.cos(la) * math.cos(lo), radius * math.cos(la) * math.sin(lo), radius * math.sin(la))
