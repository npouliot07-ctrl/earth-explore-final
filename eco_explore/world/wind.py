"""Wind and water-current sway for vegetation.

Every swaying vertex gets a ``sway`` weight (an extra vertex column): 0 where the plant is anchored,
rising towards its tips. The shared GLSL shader (``render_pipeline``) bends vertices downwind by
``wind.x * sway`` with gusts that roll across the landscape and a little flutter, so grass ripples,
ferns nod, crowns rock and kelp leans with the current. Meshes without the column don't move, so
terrain, rocks and animals are untouched, and the cost is a few instructions per vertex.

Two ways to compute the weight:

* :func:`sway_from_terrain` - for meshes that are merged in world space (procedural vegetation,
  generated forests): the weight comes from each vertex's height above the *actual terrain* below it.
* :func:`sway_from_local` - for templates that are copied many times (scanned plants, grass card
  clumps): the weight comes from the vertex's height in the template, so all copies share one array.

Settings per ecosystem live in ``visual.wind`` of the ecosystem JSON::

    "wind": {"strength": 0.12, "speed": 1.6, "turbulence": 0.35, "dir_deg": 40}

``strength`` is roughly how far (metres) a fully flexible tip moves; underwater it reads as current.
"""

from __future__ import annotations

import math

import numpy as np
from panda3d.core import (Geom, GeomNode, GeomVertexArrayFormat, GeomVertexFormat, InternalName, NodePath, Vec2,
                          Vec4)

SWAY = InternalName.make("sway")

# Per vegetation kind: (height over which the weight rises to 1, flexibility, curve exponent).
PROFILES = {
    "grass": (0.9, 1.0, 1.6), "card": (0.9, 1.0, 1.6), "fern": (1.2, 0.75, 1.4), "plant": (1.0, 0.7, 1.4),
    "bush": (2.0, 0.35, 1.5), "shrub": (0.8, 0.4, 1.5), "palm": (9.0, 0.9, 2.0), "tree": (26.0, 1.4, 1.8),
    "understory": (8.0, 0.7, 1.8), "kelp": (4.0, 1.3, 1.2), "seagrass": (0.8, 1.1, 1.3), "soft_coral": (1.0, 0.35, 1.4),
    "fan": (1.5, 0.25, 1.5),
}


def _vertex_xyz(vdata):
    """(N, 3) float32 view-copy of a GeomVertexData's vertex column."""
    fmt = vdata.getFormat()
    ai = fmt.getArrayWith(InternalName.getVertex())
    col = fmt.getColumn(InternalName.getVertex())
    arr_fmt = fmt.getArray(ai)
    stride = arr_fmt.getStride()
    raw = np.frombuffer(bytes(memoryview(vdata.getArray(ai).getHandle().getData())), np.uint8)
    rows = raw.reshape(-1, stride)
    width = col.getComponentBytes()
    dtype = np.float32 if width == 4 else np.float64
    start = col.getStart()
    xyz = rows[:, start:start + 3 * width].copy().view(dtype).reshape(-1, 3)
    return xyz.astype(np.float32)


def _write_sway(geom: Geom, weights: np.ndarray) -> None:
    vdata = geom.modifyVertexData()
    fmt = vdata.getFormat()
    if not fmt.hasColumn(SWAY):
        new = GeomVertexFormat(fmt)
        arr = GeomVertexArrayFormat()
        arr.addColumn(SWAY, 1, Geom.NT_float32, Geom.C_other)
        new.addArray(arr)
        vdata.setFormat(GeomVertexFormat.registerFormat(new))
        fmt = vdata.getFormat()
    ai = fmt.getArrayWith(SWAY)
    mv = memoryview(vdata.modifyArray(ai)).cast("B").cast("f")
    mv[:] = np.asarray(weights, np.float32).reshape(-1)


def _weights(h, profile: str, stiffness: float):
    H, flex, power = PROFILES.get(profile, PROFILES["plant"])
    return flex * stiffness * np.clip(h / H, 0.0, 1.0) ** power


def sway_from_terrain(node: NodePath, terrain, profile: str = "plant", stiffness: float = 1.0,
                      reference: NodePath | None = None) -> int:
    """Weights from each vertex's height above the terrain (for world-space merged meshes).
    Returns the number of vertices weighted."""
    n = 0
    for gnp in node.findAllMatches("**/+GeomNode"):
        mat = gnp.getMat(reference) if reference is not None else gnp.getNetTransform().getMat()
        M = np.array([[mat.getCell(r, c) for c in range(4)] for r in range(4)], np.float32)
        gn: GeomNode = gnp.node()
        for gi in range(gn.getNumGeoms()):
            geom = gn.modifyGeom(gi)
            xyz = _vertex_xyz(geom.getVertexData())
            world = np.c_[xyz, np.ones(len(xyz), np.float32)] @ M        # Panda: row vectors
            ground = terrain.heights_at(world[:, 0], world[:, 1])
            _write_sway(geom, _weights(world[:, 2] - ground, profile, stiffness))
            n += len(xyz)
    return n


def sway_from_local(node: NodePath, profile: str = "plant", stiffness: float = 1.0, height: float | None = None) -> int:
    """Weights from the height in the template's own space (base at its lowest point).
    With ``height`` the rise is measured against that (e.g. the plant's own height), so every copy -
    at any scale - bends the same way. Safe to call twice (tagged)."""
    if node.getPythonTag("sway_done"):
        return 0
    zmin, zmax = 1e9, -1e9
    geoms = []
    for gnp in node.findAllMatches("**/+GeomNode"):
        gn = gnp.node()
        for gi in range(gn.getNumGeoms()):
            geom = gn.modifyGeom(gi)
            xyz = _vertex_xyz(geom.getVertexData())
            geoms.append((geom, xyz))
            if len(xyz):
                zmin, zmax = min(zmin, float(xyz[:, 2].min())), max(zmax, float(xyz[:, 2].max()))
    n = 0
    for geom, xyz in geoms:
        h = xyz[:, 2] - zmin
        if height is None:
            H, flex, power = PROFILES.get(profile, PROFILES["plant"])
            w = flex * stiffness * np.clip(h / max(zmax - zmin, 1e-3), 0.0, 1.0) ** power
        else:
            w = _weights(h * (PROFILES.get(profile, PROFILES["plant"])[0] / max(height, 1e-3)), profile, stiffness)
        _write_sway(geom, w)
        n += len(xyz)
    node.setPythonTag("sway_done", True)
    return n


class Wind:
    """Drives the shader's wind uniforms for one environment."""

    def __init__(self, root: NodePath, cfg: dict | None) -> None:
        cfg = cfg or {}
        self.root = root
        self.strength = float(cfg.get("strength", 0.0))
        self.speed = float(cfg.get("speed", 1.5))
        self.turbulence = float(cfg.get("turbulence", 0.3))
        a = math.radians(float(cfg.get("dir_deg", 35.0)))
        self.dir = Vec2(math.cos(a), math.sin(a))
        root.setShaderInput("wind_dir", self.dir)
        self.update(0.0)

    @property
    def enabled(self) -> bool:
        return self.strength > 0

    def update(self, t: float) -> None:
        self.root.setShaderInput("wind", Vec4(self.strength, self.speed, t % 3600.0, self.turbulence))
