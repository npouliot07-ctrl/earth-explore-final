"""Interactive 3D Earth for the global exploration screen.

Textures: NASA Blue Marble (day) and Black Marble / Earth at Night (city
lights) - public domain imagery, redistributed via the MIT-licensed
``three-globe`` package. A GLSL shader blends day and night across a soft
terminator, adds ocean glints using a water mask and an atmospheric rim.
"""

from __future__ import annotations

import math

from panda3d.core import (
    ColorBlendAttrib, Filename, LineSegs, NodePath, SamplerState, Shader, TransparencyAttrib, Vec3,
)

from ..config import TEXTURES
from ..ui import textures as tx
from .geometry import fast_mesh, latlon_to_xyz, uv_sphere_arrays

VERT = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelViewMatrix;
uniform mat3 p3d_NormalMatrix;
attribute vec4 p3d_Vertex;
attribute vec3 p3d_Normal;
attribute vec2 p3d_MultiTexCoord0;
varying vec3 v_normal;
varying vec3 v_pos;
varying vec2 v_uv;
void main() {
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
    v_pos = (p3d_ModelViewMatrix * p3d_Vertex).xyz;
    v_normal = normalize(p3d_NormalMatrix * p3d_Normal);
    v_uv = p3d_MultiTexCoord0;
}
"""

FRAG = """
#version 120
uniform sampler2D day_tex;
uniform sampler2D night_tex;
uniform sampler2D water_tex;
uniform vec3 light_dir;      // view space, pointing towards the light
uniform float exposure;
uniform vec3 rim_color;
varying vec3 v_normal;
varying vec3 v_pos;
varying vec2 v_uv;
void main() {
    vec3 N = normalize(v_normal);
    vec3 L = normalize(light_dir);
    vec3 V = normalize(-v_pos);
    float ndl = dot(N, L);
    float day = smoothstep(-0.18, 0.38, ndl);

    vec3 dayc = texture2D(day_tex, v_uv).rgb;
    float lum = dot(dayc, vec3(0.299, 0.587, 0.114));
    dayc = mix(vec3(lum), dayc, 0.78);                // gently desaturated, documentary grade
    dayc *= vec3(0.92, 0.97, 1.0);

    vec3 nightc = texture2D(night_tex, v_uv).rgb;
    nightc = pow(nightc, vec3(1.6)) * vec3(1.0, 0.78, 0.48) * 2.4;

    float water = texture2D(water_tex, v_uv).r;
    vec3 col = dayc * (0.03 + 0.78 * max(ndl, 0.0)) * day;
    col += dayc * 0.075;                                 // faint earthshine on the night side
    col += nightc * (1.0 - day) * (1.0 - water * 0.9);

    vec3 H = normalize(L + V);
    float spec = pow(max(dot(N, H), 0.0), 28.0) * water * day;
    col += spec * vec3(1.0, 0.92, 0.78) * 0.16;

    float fres = pow(1.0 - max(dot(N, V), 0.0), 2.6);
    col += rim_color * fres * (0.18 + 0.85 * day);
    gl_FragColor = vec4(col * exposure, 1.0);
}
"""


class Globe:
    RADIUS = 1.0

    def __init__(self, base, parent: NodePath, high_detail: bool = True) -> None:
        self.base = base
        self.root = parent.attachNewNode("globe-root")
        self.tilt = self.root.attachNewNode("globe-tilt")
        self.spin = self.tilt.attachNewNode("globe-spin")

        rows, cols = (96, 192) if high_detail else (64, 128)
        pos, nrm, col, uv, tris = uv_sphere_arrays(self.RADIUS, rows, cols)
        self.sphere = fast_mesh("earth", pos, nrm, col, uv, tris)
        self.sphere.reparentTo(self.spin)

        suffix = "" if high_detail else "-2k"
        day = self._tex(f"earth-blue-marble{suffix}.jpg")
        night = self._tex(f"earth-night{suffix}.jpg")
        water = self._tex("earth-water.png")
        try:
            shader = Shader.make(Shader.SL_GLSL, VERT, FRAG)
            self.sphere.setShader(shader)
            self.sphere.setShaderInput("day_tex", day)
            self.sphere.setShaderInput("night_tex", night)
            self.sphere.setShaderInput("water_tex", water)
            self.sphere.setShaderInput("light_dir", Vec3(-0.80, 0.10, 0.50))
            self.sphere.setShaderInput("exposure", 1.0)
            self.sphere.setShaderInput("rim_color", Vec3(0.30, 0.52, 0.85))
        except Exception as exc:  # pragma: no cover - fallback for very old GPUs
            print(f"[eco-explore] globe shader unavailable ({exc}); using plain texture")
            self.sphere.setTexture(day)

        # Soft halo behind the globe (billboarded glow card).
        halo_tex = tx.soft_dot(256, (0.35, 0.55, 0.9), power=2.6)
        from panda3d.core import CardMaker
        cm = CardMaker("halo")
        cm.setFrame(-1.75, 1.75, -1.75, 1.75)
        self.halo = self.root.attachNewNode(cm.generate())
        self.halo.setTexture(halo_tex)
        self.halo.setBillboardPointEye()
        self.halo.setTransparency(TransparencyAttrib.MAlpha)
        self.halo.setAttrib(ColorBlendAttrib.make(ColorBlendAttrib.MAdd, ColorBlendAttrib.OIncomingAlpha, ColorBlendAttrib.OOne))
        self.halo.setDepthWrite(False)
        self.halo.setBin("background", 5)
        self.halo.setColorScale(1, 1, 1, 0.22)
        self.halo.setLightOff()

        self._build_orbit()
        self.anchors: dict[str, NodePath] = {}

        # Interaction state.
        self.heading = -150.0       # start looking at the Americas/Atlantic
        self.pitch = 12.0
        self.vel_h = 0.0
        self.vel_p = 0.0
        self.auto_rotate = True
        self.target: tuple[float, float] | None = None
        self.apply()

    def _tex(self, name: str):
        t = self.base.loader.loadTexture(Filename.fromOsSpecific(str(TEXTURES / name)))
        t.setMinfilter(SamplerState.FT_linear_mipmap_linear)
        t.setAnisotropicDegree(4)
        return t

    def _build_orbit(self) -> None:
        """Thin tilted orbit ring with a travelling light (as in the reference)."""
        ls = LineSegs("orbit")
        ls.setThickness(1.6)
        n = 180
        for i in range(n + 1):
            a = i / n * math.tau
            fade = 0.12 + 0.55 * (0.5 + 0.5 * math.cos(a - 0.9)) ** 2
            ls.setColor(0.75, 0.85, 1.0, fade)
            p = (math.cos(a) * 1.24, math.sin(a) * 1.24, 0)
            (ls.moveTo if i == 0 else ls.drawTo)(*p)
        self.orbit = self.root.attachNewNode(ls.create())
        self.orbit.setTransparency(TransparencyAttrib.MAlpha)
        self.orbit.setP(-79)
        self.orbit.setR(-8)
        self.orbit.setLightOff()
        from panda3d.core import CardMaker
        cm = CardMaker("orbit-dot")
        cm.setFrame(-0.05, 0.05, -0.05, 0.05)
        self.orbit_dot = self.orbit.attachNewNode(cm.generate())
        self.orbit_dot.setTexture(tx.soft_dot(64, (0.8, 0.9, 1.0), 1.6))
        self.orbit_dot.setBillboardPointEye()
        self.orbit_dot.setTransparency(TransparencyAttrib.MAlpha)
        self.orbit_dot.setAttrib(ColorBlendAttrib.make(ColorBlendAttrib.MAdd, ColorBlendAttrib.OIncomingAlpha, ColorBlendAttrib.OOne))
        self.orbit_dot.setDepthWrite(False)
        self._orbit_t = 0.0

    # -------------------------------------------------------------- anchors
    def add_anchor(self, key: str, lat: float, lon: float) -> NodePath:
        np_ = self.spin.attachNewNode(f"anchor-{key}")
        np_.setPos(*latlon_to_xyz(lat, lon, self.RADIUS * 1.005))
        self.anchors[key] = np_
        return np_

    def face(self, lat: float, lon: float) -> None:
        """Smoothly rotate so that (lat, lon) faces the camera."""
        self.auto_rotate = False
        self.target = (-90.0 - lon, max(-50.0, min(50.0, lat)))

    def reset_view(self) -> None:
        self.target = None
        self.auto_rotate = True

    # --------------------------------------------------------------- update
    def drag(self, dx: float, dy: float) -> None:
        self.target = None
        self.auto_rotate = False
        self.vel_h = dx * 120.0
        self.vel_p = -dy * 80.0
        self.heading += dx * 120.0 * 0.016
        self.pitch = max(-60.0, min(60.0, self.pitch - dy * 80.0 * 0.016))

    def update(self, dt: float) -> None:
        if self.target is not None:
            th, tp = self.target
            diff = (th - self.heading + 180) % 360 - 180
            k = min(1.0, dt * 3.2)
            self.heading += diff * k
            self.pitch += (tp - self.pitch) * k
            self.vel_h = self.vel_p = 0.0
        else:
            # Inertia after dragging, then a slow idle spin.
            self.heading += self.vel_h * dt
            self.pitch = max(-60.0, min(60.0, self.pitch + self.vel_p * dt))
            damp = math.exp(-dt * 3.0)
            self.vel_h *= damp
            self.vel_p *= damp
            if self.auto_rotate and abs(self.vel_h) < 2:
                self.heading += 3.0 * dt
                self.pitch += (12.0 - self.pitch) * min(1.0, dt * 0.5)
        self._orbit_t += dt * 0.12
        a = self._orbit_t % math.tau
        self.orbit_dot.setPos(math.cos(a) * 1.24, math.sin(a) * 1.24, 0)
        self.apply()

    def apply(self) -> None:
        self.spin.setH(self.heading)
        self.tilt.setP(self.pitch)

    def destroy(self) -> None:
        self.root.removeNode()
