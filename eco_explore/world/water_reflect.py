"""Mirror-like water (waterholes, rivers) for the realistic renderer.

A second camera, mirrored below the water plane, renders the scene (without
the grass and effects, at half resolution) into a texture each frame. The
water shader samples it in screen space, distorts it with scrolling ripples,
blends it with the murky water colour by viewing angle (Fresnel) and adds the
sun's glint. Anything below the waterline is clipped from the reflection.
"""

from __future__ import annotations

import math

from panda3d.core import (
    BitMask32, ClipPlaneAttrib, NodePath, Plane, PlaneNode, Point3, RenderState, Shader, Texture, Vec2, Vec3, Vec4,
)

#: Camera bit of the reflection camera; hide() things with it to keep them out of reflections.
REFLECTION_CAMERA_BIT = 4

WATER_VERT = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelViewMatrix;
uniform mat4 p3d_ModelMatrix;
uniform mat3 p3d_NormalMatrix;
attribute vec4 p3d_Vertex;
varying vec3 v_world;
varying vec3 v_view;
varying vec3 v_up;
void main() {
    v_world = (p3d_ModelMatrix * p3d_Vertex).xyz;
    v_view = (p3d_ModelViewMatrix * p3d_Vertex).xyz;
    v_up = normalize(p3d_NormalMatrix * vec3(0.0, 0.0, 1.0));
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
}
"""

WATER_FRAG = """
#version 120
uniform struct p3d_LightSourceParameters { vec4 position; vec4 diffuse; } p3d_LightSource[1];
uniform sampler2D refl_tex;
uniform sampler2D ripple_tex;
uniform vec2 screen_size;
uniform float time;
uniform vec4 water_col;       // display sRGB colour of the water body, a = opacity
uniform vec4 fog_params;
varying vec3 v_world;
varying vec3 v_view;
varying vec3 v_up;
void main() {
    vec2 p = v_world.xy;
    float r1 = texture2D(ripple_tex, p * 0.11 + vec2(time * 0.012, time * 0.007)).r;
    float r2 = texture2D(ripple_tex, p * 0.23 - vec2(time * 0.009, -time * 0.013)).r;
    float r1x = texture2D(ripple_tex, p * 0.11 + vec2(time * 0.012 + 0.01, time * 0.007)).r;
    float r2y = texture2D(ripple_tex, p * 0.23 - vec2(time * 0.009, -time * 0.013 - 0.01)).r;
    vec2 slope = vec2(r1x - r1, r2y - r2) * 3.0;
    vec3 n = normalize(v_up + vec3(slope, 0.0) * 0.6);
    vec2 uv = gl_FragCoord.xy / screen_size;
    vec2 ruv = uv + slope * 0.025;
    vec3 refl = texture2D(refl_tex, clamp(ruv, 0.001, 0.999)).rgb;
    vec3 v = normalize(-v_view);
    float ndv = max(dot(normalize(v_up), v), 0.0);
    float fres = 0.12 + 0.88 * pow(1.0 - ndv, 3.0);
    vec3 col = mix(water_col.rgb, refl, clamp(fres, 0.0, 0.92));
    vec3 l = normalize(p3d_LightSource[0].position.xyz);
    vec3 h = normalize(l + v);
    float glint = pow(max(dot(n, h), 0.0), 220.0) * 2.5;
    col += p3d_LightSource[0].diffuse.rgb * glint;
    if (fog_params.a > 0.0) {
        float f = clamp(exp(-length(v_view) * fog_params.a), 0.0, 1.0);
        col = mix(fog_params.rgb, col, f);
    }
    gl_FragColor = vec4(col, water_col.a);
}
"""


class WaterReflection:
    def __init__(self, app, water: NodePath, level: float, color, ripple_tex: Texture, fog: Vec4,
                 scale: float = 0.5) -> None:
        self.app = app
        self.water = water
        self.level = level
        w = max(64, int(app.win.getXSize() * scale))
        h = max(64, int(app.win.getYSize() * scale))
        self.tex = Texture("water-reflection")
        self.buffer = app.win.makeTextureBuffer("water-reflection", w, h, self.tex)
        self.buffer.setSort(-20)
        self.buffer.setClearColor(Vec4(fog[0], fog[1], fog[2], 1))
        self.cam = app.makeCamera(self.buffer, lens=app.camLens)
        self.cam.node().setCameraMask(BitMask32.bit(REFLECTION_CAMERA_BIT))
        # Keep only what is above the water in the reflection.
        clip = PlaneNode("water-clip", Plane(Vec3(0, 0, 1), Point3(0, 0, level - 0.05)))
        self.clip_np = app.render.attachNewNode(clip)
        self.cam.node().setInitialState(RenderState.make(ClipPlaneAttrib.make().addOnPlane(self.clip_np)))
        water.hide(BitMask32.bit(REFLECTION_CAMERA_BIT))
        shader = Shader.make(Shader.SL_GLSL, WATER_VERT, WATER_FRAG)
        water.setShader(shader, 2)
        water.clearTexture()
        water.setShaderInput("refl_tex", self.tex)
        water.setShaderInput("ripple_tex", ripple_tex)
        water.setShaderInput("water_col", Vec4(*color))
        water.setShaderInput("fog_params", fog)
        water.setShaderInput("time", 0.0)
        water.setShaderInput("screen_size", Vec2(app.win.getXSize(), app.win.getYSize()))
        self.t = 0.0
        from panda3d.core import Mat4
        self.mirror = Mat4(1, 0, 0, 0,
                           0, 1, 0, 0,
                           0, 0, -1, 0,
                           0, 0, 2 * level, 1)

    def update(self, dt: float) -> None:
        self.t += dt
        # True mirror: reflect the main camera's transform through the water plane (z = level).
        m = self.app.camera.getMat(self.app.render) * self.mirror
        self.cam.setMat(self.app.render, m)
        self.water.setShaderInput("time", self.t)
        self.water.setShaderInput("screen_size", Vec2(self.app.win.getXSize(), self.app.win.getYSize()))

    def destroy(self) -> None:
        try:
            self.cam.removeNode()
            self.clip_np.removeNode()
            self.app.graphicsEngine.removeWindow(self.buffer)
        except Exception:
            pass


def no_reflection(node: NodePath) -> None:
    node.hide(BitMask32.bit(REFLECTION_CAMERA_BIT))


__all__ = ["WaterReflection", "no_reflection", "REFLECTION_CAMERA_BIT", "math"]
