"""Lightweight atmospheric particles updated with NumPy every frame.

Particles live in a box that follows the camera, so a few hundred of them are
enough to fill the view. Points are drawn as textured sprites; rain is drawn as
short streaks.
"""

from __future__ import annotations

import numpy as np
from panda3d.core import (
    ColorBlendAttrib, Geom, GeomLines, GeomPoints, GeomNode, GeomVertexData, GeomVertexFormat, NodePath,
    TexGenAttrib, TextureStage, TransparencyAttrib,
)

from ..ui import textures as tx

PRESETS = {
    #            box (x, y, z)     velocity          jitter  size   colour                   additive
    "rain":      ((30, 30, 22), (0.6, 0.3, -26.0), 1.0, 0.0, (0.75, 0.82, 0.85, 0.35), False),
    "snow":      ((34, 34, 18), (1.2, 0.6, -1.6), 0.9, 0.12, (1.0, 1.0, 1.0, 0.85), False),
    "fireflies": ((30, 30, 6), (0.0, 0.0, 0.0), 0.8, 0.22, (0.95, 0.95, 0.55, 0.9), True),
    "dust":      ((30, 30, 10), (0.4, 0.2, 0.05), 0.25, 0.08, (1.0, 0.92, 0.75, 0.5), True),
    "bubbles":   ((24, 24, 16), (0.0, 0.0, 2.2), 0.4, 0.14, (0.85, 0.95, 1.0, 0.55), True),
    "plankton":  ((26, 26, 14), (0.25, 0.1, 0.05), 0.2, 0.06, (0.85, 0.95, 1.0, 0.45), True),
}


class ParticleField:
    def __init__(self, parent: NodePath, kind: str, count: int, seed: int = 0) -> None:
        box, vel, jitter, size, color, additive = PRESETS[kind]
        self.kind = kind
        self.box = np.array(box, np.float32)
        self.vel = np.array(vel, np.float32)
        self.jitter = jitter
        self.rng = np.random.default_rng(seed)
        self.n = count
        self.pos = (self.rng.random((count, 3)).astype(np.float32) - 0.5) * self.box
        self.phase = self.rng.random(count).astype(np.float32) * 6.28
        self.streak = kind == "rain"
        self.t = 0.0
        self.center = np.zeros(3, np.float32)

        fmt = GeomVertexFormat.getV3()
        self.vdata = GeomVertexData(kind, fmt, Geom.UHDynamic)
        rows = count * (2 if self.streak else 1)
        self.vdata.uncleanSetNumRows(rows)
        prim = GeomLines(Geom.UHStatic) if self.streak else GeomPoints(Geom.UHStatic)
        if self.streak:
            for i in range(count):
                prim.addVertices(2 * i, 2 * i + 1)
        else:
            prim.addConsecutiveVertices(0, count)
        geom = Geom(self.vdata)
        geom.addPrimitive(prim)
        node = GeomNode(f"particles-{kind}")
        node.addGeom(geom)
        self.np = parent.attachNewNode(node)
        self.np.setLightOff()
        self.np.setShaderOff()
        from .render_pipeline import no_shadow
        from .water_reflect import no_reflection
        no_shadow(self.np)
        no_reflection(self.np)
        self.np.setTransparency(TransparencyAttrib.MAlpha)
        self.np.setDepthWrite(False)
        self.np.setBin("fixed", 10)
        self.np.setColor(*color)
        self.np.setFogOff() if kind in ("fireflies",) else None
        if additive:
            self.np.setAttrib(ColorBlendAttrib.make(ColorBlendAttrib.MAdd, ColorBlendAttrib.OIncomingAlpha,
                                                    ColorBlendAttrib.OOne))
        if self.streak:
            self.np.setRenderModeThickness(1.4)
        else:
            self.np.setRenderModeThickness(size)
            self.np.setRenderModePerspective(True)
            self.np.setTexGen(TextureStage.getDefault(), TexGenAttrib.MPointSprite)
            self.np.setTexture(tx.soft_dot(64, (1, 1, 1), 1.8 if kind != "snow" else 1.2))
        self._write()

    def _write(self) -> None:
        p = self.pos + self.center
        if self.streak:
            tail = p - self.vel * 0.035
            data = np.empty((self.n * 2, 3), np.float32)
            data[0::2] = p
            data[1::2] = tail
        else:
            data = p.astype(np.float32)
        handle = self.vdata.modifyArray(0).modifyHandle()
        handle.copyDataFrom(memoryview(np.ascontiguousarray(data).tobytes()))

    def update(self, dt: float, center) -> None:
        self.t += dt
        c = np.array([center[0], center[1], center[2]], np.float32)
        # Shift the local box with the camera (wrap-around keeps density constant).
        self.pos -= (c - self.center)
        self.center = c
        drift = self.vel * dt
        if self.jitter:
            wob = np.stack([np.sin(self.t * 0.9 + self.phase), np.cos(self.t * 0.7 + self.phase * 1.3),
                            np.sin(self.t * 1.1 + self.phase * 0.7) * 0.5], 1).astype(np.float32)
            drift = drift + wob * self.jitter * dt
        self.pos += drift
        half = self.box / 2
        self.pos = (self.pos + half) % self.box - half
        if self.kind == "fireflies":
            a = 0.35 + 0.65 * (0.5 + 0.5 * np.sin(self.t * 2.0))
            self.np.setAlphaScale(a)
        self._write()
