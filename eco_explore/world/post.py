"""Cinematic post-processing: ambient occlusion, bloom, sun shafts and a colour grade.

What makes a Blender (Eevee) render look "finished" beyond the materials themselves is the camera
treatment applied to the whole frame. This stack reproduces the parts that matter most for nature
scenes, in GLSL 1.20 so it runs on every machine the natural renderer runs on (including macOS's
OpenGL 2.1 context):

* **ambient occlusion** - soft contact shadow where leaves overlap, trunks meet the ground (from the
  depth buffer, half resolution);
* **bloom** - bright sky and sunlit leaves bleed light softly (quarter resolution, separable blur);
* **sun shafts** - light streaming through gaps in the canopy, a radial blur of the visible sky
  towards the sun's position on screen;
* **grade** - gentle filmic contrast, cool shadows / warm highlights, vignette.

The scene is rendered into a texture once; everything else works on small screen-sized quads, so the
cost does not grow with the number of trees or animals. Settings come from
``visual.cinematic.post`` in an ecosystem's JSON; any failure turns the stack off and the app keeps
running with the plain image.
"""

from __future__ import annotations

import math

from panda3d.core import FrameBufferProperties, Shader, Texture, Vec3, Vec4

VERT = """#version 120
attribute vec4 p3d_Vertex;
attribute vec2 p3d_MultiTexCoord0;
uniform mat4 p3d_ModelViewProjectionMatrix;
varying vec2 uv;
void main() {
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
    uv = p3d_MultiTexCoord0;
}
"""

# Half-resolution ambient occlusion from depth only (no normal buffer needed).
AO_FRAG = """#version 120
uniform sampler2D depth_tex;
uniform vec4 ao_params;     // x = radius (m), y = near, z = far, w = projection scale (px per m at 1 m)
uniform vec2 texel;         // 1 / full-resolution size
varying vec2 uv;

float lin(float d) { return ao_params.y * ao_params.z / (ao_params.z - d * (ao_params.z - ao_params.y)); }

void main() {
    float d0 = texture2D(depth_tex, uv).r;
    if (d0 >= 0.99999) { gl_FragColor = vec4(1.0); return; }
    float z0 = lin(d0);
    float r_px = clamp(ao_params.x * ao_params.w / z0, 3.0, 90.0);
    float ign = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
    float occ = 0.0;
    const int N = 12;
    for (int i = 0; i < N; i++) {
        float t = (float(i) + 0.5) / float(N);
        float a = (float(i) * 2.39996 + ign * 6.2832);
        vec2 o = vec2(cos(a), sin(a)) * r_px * sqrt(t) * texel;
        float z = lin(texture2D(depth_tex, uv + o).r);
        float dz = z0 - z;                                   // > 0: sample is in front of us
        float range = smoothstep(0.0, 1.0, ao_params.x * 2.0 / max(abs(dz), 1e-3));
        occ += step(0.02 * z0 + 0.05, dz) * range;
    }
    float ao = 1.0 - occ / float(N);
    gl_FragColor = vec4(vec3(ao), 1.0);
}
"""

# Half-res depth-aware 4x4 blur: removes the AO sampling noise without bleeding across edges.
AO_BLUR_FRAG = """#version 120
uniform sampler2D ao_tex;
uniform sampler2D depth_tex;
uniform vec2 ao_texel;       // 1 / half-resolution size
uniform vec2 near_far;
varying vec2 uv;
float lin(float d) { return near_far.x * near_far.y / (near_far.y - d * (near_far.y - near_far.x)); }
void main() {
    float z0 = lin(texture2D(depth_tex, uv).r);
    float sum = 0.0, wsum = 0.0;
    for (int y = -2; y < 2; y++) {
        for (int x = -2; x < 2; x++) {
            vec2 p = uv + (vec2(float(x), float(y)) + 0.5) * ao_texel;
            float z = lin(texture2D(depth_tex, p).r);
            float w = 1.0 / (1.0 + abs(z - z0) * 8.0 / z0 * 10.0);
            sum += texture2D(ao_tex, p).r * w;
            wsum += w;
        }
    }
    gl_FragColor = vec4(vec3(sum / wsum), 1.0);
}
"""

# Quarter-res: bloom source (rgb) and visible sky brightness for the sun shafts (a).
BRIGHT_FRAG = """#version 120
uniform sampler2D color_tex;
uniform sampler2D depth_tex;
uniform vec4 bright_params;  // x = threshold, y = knee
uniform vec2 texel;
varying vec2 uv;
void main() {
    vec3 c = vec3(0.0);
    float sky = 0.0;
    for (int i = 0; i < 4; i++) {
        vec2 o = vec2(i == 1 || i == 3 ? 1.0 : -1.0, i >= 2 ? 1.0 : -1.0) * texel;
        vec3 s = texture2D(color_tex, uv + o).rgb;
        c += s;
        float d = texture2D(depth_tex, uv + o).r;
        sky += d >= 0.99999 ? dot(s, vec3(0.3, 0.5, 0.2)) : 0.0;
    }
    c *= 0.25;
    float l = max(c.r, max(c.g, c.b));
    float k = clamp((l - bright_params.x + bright_params.y) / (2.0 * bright_params.y), 0.0, 1.0);
    k = l > bright_params.x + bright_params.y ? 1.0 : k * k;
    gl_FragColor = vec4(c * k, sky * 0.25);
}
"""

BLUR_FRAG = """#version 120
uniform sampler2D src;
uniform vec2 dir;            // texel step along the blur direction
varying vec2 uv;
void main() {
    vec4 c = texture2D(src, uv) * 0.2270270270;
    c += (texture2D(src, uv + dir * 1.3846153846) + texture2D(src, uv - dir * 1.3846153846)) * 0.3162162162;
    c += (texture2D(src, uv + dir * 3.2307692308) + texture2D(src, uv - dir * 3.2307692308)) * 0.0702702703;
    gl_FragColor = c;
}
"""

RAYS_FRAG = """#version 120
uniform sampler2D bright_tex;
uniform vec4 sun_screen;     // xy = sun uv, z = visibility (0 when behind camera), w = length
varying vec2 uv;
void main() {
    if (sun_screen.z <= 0.0) { gl_FragColor = vec4(0.0); return; }
    const int N = 40;
    vec2 delta = (uv - sun_screen.xy) * sun_screen.w / float(N);
    float ign = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
    vec2 p = uv - delta * ign;
    float illum = 1.0, sum = 0.0;
    for (int i = 0; i < N; i++) {
        p -= delta;
        sum += texture2D(bright_tex, clamp(p, 0.001, 0.999)).a * illum;
        illum *= 0.955;
    }
    float r = sum / float(N) * sun_screen.z;
    gl_FragColor = vec4(vec3(r), 1.0);
}
"""

FINAL_FRAG = """#version 120
uniform sampler2D color_tex;
uniform sampler2D depth_tex;
uniform sampler2D ao_tex;
uniform sampler2D bloom_tex;
uniform sampler2D rays_tex;
uniform vec4 mix_params;     // x = AO strength, y = bloom strength, z = shaft strength, w = AO fade distance
uniform vec4 grade;          // x = contrast, y = saturation, z = split-tone strength, w = vignette
uniform vec3 ray_color;
uniform vec3 shadow_tint;
uniform vec3 highlight_tint;
uniform vec2 near_far;
uniform vec2 ao_texel;
uniform vec3 resolve;        // xy = quarter output pixel (uv), z = 1 when the scene is supersampled
varying vec2 uv;

void main() {
    vec3 c;
    if (resolve.z > 0.5) {
        // Scene rendered above window resolution: average 4 bilinear taps per output pixel (box filter).
        c = 0.25 * (texture2D(color_tex, uv + vec2(-resolve.x, -resolve.y)).rgb
                  + texture2D(color_tex, uv + vec2( resolve.x, -resolve.y)).rgb
                  + texture2D(color_tex, uv + vec2(-resolve.x,  resolve.y)).rgb
                  + texture2D(color_tex, uv + vec2( resolve.x,  resolve.y)).rgb);
    } else {
        c = texture2D(color_tex, uv).rgb;
    }
    float d = texture2D(depth_tex, uv).r;
    float z = near_far.x * near_far.y / (near_far.y - d * (near_far.y - near_far.x));

    // Ambient occlusion (small blur hides the half-res sampling pattern), fading with distance.
    float ao = texture2D(ao_tex, uv).r * 0.4
             + (texture2D(ao_tex, uv + vec2(ao_texel.x, 0.0)).r + texture2D(ao_tex, uv - vec2(ao_texel.x, 0.0)).r
              + texture2D(ao_tex, uv + vec2(0.0, ao_texel.y)).r + texture2D(ao_tex, uv - vec2(0.0, ao_texel.y)).r) * 0.15;
    float fade = 1.0 - smoothstep(mix_params.w * 0.5, mix_params.w, z);
    c *= mix(1.0, ao, mix_params.x * fade);

    // Bloom and sun shafts, added with a screen blend so nothing clips harshly.
    vec3 glow = texture2D(bloom_tex, uv).rgb * mix_params.y
              + texture2D(rays_tex, uv).r * mix_params.z * ray_color;
    c = 1.0 - (1.0 - c) * (1.0 - clamp(glow, 0.0, 1.0));

    // Grade: soft S-curve, saturation, cool shadows / warm highlights.
    vec3 s = c * c * (3.0 - 2.0 * c);
    c = mix(c, s, grade.x);
    float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = mix(vec3(l), c, grade.y);
    c *= mix(shadow_tint, highlight_tint, smoothstep(0.1, 0.8, l)) * grade.z + vec3(1.0 - grade.z);

    // Vignette.
    vec2 q = uv - 0.5;
    c *= 1.0 - grade.w * smoothstep(0.25, 0.85, dot(q, q) * 2.2);
    gl_FragColor = vec4(clamp(c, 0.0, 1.0), 1.0);
}
"""

#: Effects off: the stack then only does the supersampled resolve (used for "Sharp" 3D everywhere).
NEUTRAL = {"ao": 0.0, "bloom": 0.0, "shafts": 0.0, "contrast": 0.0, "saturation": 1.0, "split_tone": 0.0,
           "vignette": 0.0}

DEFAULTS = {
    "ao": 0.55, "ao_radius": 0.9, "ao_distance": 70.0,
    "bloom": 0.45, "bloom_threshold": 0.72, "bloom_knee": 0.2,
    "shafts": 0.55, "shaft_length": 0.85, "shaft_color": [1.0, 0.92, 0.72],
    "contrast": 0.25, "saturation": 1.05, "split_tone": 0.08,
    "shadow_tint": [0.92, 1.0, 1.1], "highlight_tint": [1.08, 1.0, 0.9], "vignette": 0.35,
}


def _solid(v: float) -> Texture:
    t = Texture("post-solid")
    t.setup2dTexture(1, 1, Texture.T_unsigned_byte, Texture.F_rgba8)
    b = int(round(v * 255))
    t.setRamImage(bytes([b, b, b, 255]))
    return t


def _sh(frag: str) -> Shader:
    return Shader.make(Shader.SL_GLSL, VERT, frag)


ALL_FRAGS = {"ao": AO_FRAG, "ao_blur": AO_BLUR_FRAG, "bright": BRIGHT_FRAG, "blur": BLUR_FRAG,
             "rays": RAYS_FRAG, "final": FINAL_FRAG}


def verify(win) -> str | None:
    """Compile every post shader on the real GPU. Returns an error message, or None if all work."""
    gsg = win.getGsg()
    if gsg is None or not gsg.getSupportsGlsl():
        return "no GLSL support"
    if not gsg.getSupportsDepthTexture():
        return "no depth-texture support"
    for name, frag in ALL_FRAGS.items():
        sh = _sh(frag)
        sh.prepareNow(gsg.getPreparedObjects(), gsg)
        if sh.getErrorFlag():
            return f"post shader '{name}' failed to compile"
    return None


class CinematicPost:
    """Owns the FilterManager chain for one camera. Call :meth:`update` each frame."""

    def __init__(self, base, cfg: dict | None, sun_dir, msaa: int = 4, scale: float = 1.0) -> None:
        from direct.filter.FilterManager import FilterManager
        err = verify(base.win)
        if err:
            raise RuntimeError(err)
        self.base = base
        self.cfg = {**DEFAULTS, **(cfg if cfg is not None else NEUTRAL)}
        self.sun_dir = Vec3(*sun_dir)
        self.scale = max(1.0, float(scale))

        class _Manager(FilterManager):
            # The scene buffer (the only one at full size) is rendered at ``scale`` x the window.
            def getScaledSize(mgr, mul, div, align):
                x, y = FilterManager.getScaledSize(mgr, mul, div, align)
                if mul == 1 and div == 1 and self.scale > 1.0:
                    return int(x * self.scale), int(y * self.scale)
                return x, y

        self.manager = _Manager(base.win, base.cam)
        self.color = Texture("post-color")
        self.depth = Texture("post-depth")
        fbp = FrameBufferProperties()
        fbp.setRgbColor(True)
        fbp.setRgbaBits(8, 8, 8, 8)
        fbp.setDepthBits(24)
        if msaa:
            fbp.setMultisamples(msaa)
        self.final = self.manager.renderSceneInto(colortex=self.color, depthtex=self.depth, fbprops=fbp)
        if self.final is None and msaa:               # driver refused a multisampled target
            fbp.setMultisamples(0)
            self.final = self.manager.renderSceneInto(colortex=self.color, depthtex=self.depth, fbprops=fbp)
        if self.final is None:
            raise RuntimeError("could not create the post-processing buffer")

        c = self.cfg
        self.use_ao = c["ao"] > 0
        self.use_bloom = c["bloom"] > 0 or c["shafts"] > 0
        self.use_rays = c["shafts"] > 0
        white, black = _solid(1.0), _solid(0.0)
        self.ao_quad = self.ao_blur_quad = self.bright_quad = self.rays_quad = None
        self.blur_quads = []
        self.ao_blurred, self.bloom, self.rays = white, black, black
        if self.use_ao:
            self._build_ao()
        if self.use_bloom:
            self._build_bloom()
        self._build_final()
        self._size = None
        self.update()

    def _build_ao(self) -> None:
        self.ao_tex = Texture("post-ao")
        self.ao_quad = self.manager.renderQuadInto("post-ao", div=2, colortex=self.ao_tex)
        self.ao_quad.setShader(_sh(AO_FRAG))
        self.ao_quad.setShaderInput("depth_tex", self.depth)
        self.ao_blurred = Texture("post-ao-blur")
        self.ao_blur_quad = self.manager.renderQuadInto("post-ao-blur", div=2, colortex=self.ao_blurred)
        self.ao_blur_quad.setShader(_sh(AO_BLUR_FRAG))
        self.ao_blur_quad.setShaderInput("ao_tex", self.ao_tex)
        self.ao_blur_quad.setShaderInput("depth_tex", self.depth)

    def _build_bloom(self) -> None:
        c = self.cfg
        self.bright = Texture("post-bright")
        q = self.manager.renderQuadInto("post-bright", div=4, colortex=self.bright)
        q.setShader(_sh(BRIGHT_FRAG))
        q.setShaderInput("color_tex", self.color)
        q.setShaderInput("depth_tex", self.depth)
        q.setShaderInput("bright_params", Vec4(c["bloom_threshold"], c["bloom_knee"], 0, 0))
        self.bright_quad = q

        self.blur_quads = []
        src = self.bright
        for k, name in enumerate(("post-blur-h", "post-blur-v", "post-blur-h2", "post-blur-v2")):
            dst = Texture(name)
            q = self.manager.renderQuadInto(name, div=4, colortex=dst)
            q.setShader(_sh(BLUR_FRAG))
            q.setShaderInput("src", src)
            q.setShaderInput("dir", (1.0, 0.0) if k % 2 == 0 else (0.0, 1.0))  # scaled in _resize
            self.blur_quads.append(q)
            src = dst
        self.bloom = src
        if self.use_rays:
            self.rays = Texture("post-rays")
            self.rays_quad = self.manager.renderQuadInto("post-rays", div=4, colortex=self.rays)
            self.rays_quad.setShader(_sh(RAYS_FRAG))
            self.rays_quad.setShaderInput("bright_tex", self.bright)
            self.rays_quad.setShaderInput("sun_screen", Vec4(0.5, 0.5, 0, c["shaft_length"]))

    def _build_final(self) -> None:
        c = self.cfg
        f = self.final
        f.setShader(_sh(FINAL_FRAG))
        f.setShaderInput("color_tex", self.color)
        f.setShaderInput("depth_tex", self.depth)
        f.setShaderInput("ao_tex", self.ao_blurred)
        f.setShaderInput("bloom_tex", self.bloom)
        f.setShaderInput("rays_tex", self.rays)
        f.setShaderInput("mix_params", Vec4(c["ao"], c["bloom"], c["shafts"], c["ao_distance"]))
        f.setShaderInput("grade", Vec4(c["contrast"], c["saturation"], c["split_tone"], c["vignette"]))
        f.setShaderInput("ray_color", Vec3(*c["shaft_color"]))
        f.setShaderInput("shadow_tint", Vec3(*c["shadow_tint"]))
        f.setShaderInput("highlight_tint", Vec3(*c["highlight_tint"]))

    def _resize(self, w: int, h: int) -> None:
        lens = self.base.camLens
        near, far = lens.getNear(), lens.getFar()
        fov_y = math.radians(lens.getFov()[1])
        proj_scale = (h * 0.5) / math.tan(fov_y * 0.5)            # pixels per metre at 1 m distance
        if self.ao_quad is not None:
            self.ao_quad.setShaderInput("ao_params", Vec4(self.cfg["ao_radius"], near, far, proj_scale))
            self.ao_quad.setShaderInput("texel", (1.0 / w, 1.0 / h))
            self.ao_blur_quad.setShaderInput("near_far", (near, far))
            self.ao_blur_quad.setShaderInput("ao_texel", (2.0 / w, 2.0 / h))
        if self.bright_quad is not None:
            self.bright_quad.setShaderInput("texel", (1.0 / w, 1.0 / h))
        bw, bh = max(1, w // 4), max(1, h // 4)
        for k, q in enumerate(self.blur_quads):
            spread = 1.0 if k < 2 else 2.0
            q.setShaderInput("dir", (spread / bw, 0.0) if k % 2 == 0 else (0.0, spread / bh))
        self.final.setShaderInput("near_far", (near, far))
        self.final.setShaderInput("resolve", Vec3(0.25 / w, 0.25 / h, 1.0 if self.scale > 1.0 else 0.0))
        self.final.setShaderInput("ao_texel", (2.0 / w, 2.0 / h))
        self._size = (w, h)

    def update(self) -> None:
        win = self.base.win
        w, h = win.getXSize(), win.getYSize()
        if self._size != (w, h):
            self._resize(w, h)
        # Sun position on screen for the shafts.
        cam = self.base.cam
        render = self.base.render
        cam_pos = cam.getPos(render)
        p = cam.getRelativePoint(render, cam_pos + self.sun_dir * 1000.0)
        mat = self.base.camLens.getProjectionMat()
        v = mat.xform(Vec4(p[0], p[1], p[2], 1.0))
        vis = 0.0
        sx = sy = 0.5
        if v[3] > 1e-4 and p[1] > 0:
            sx, sy = v[0] / v[3] * 0.5 + 0.5, v[1] / v[3] * 0.5 + 0.5
            # Fade out as the sun leaves the screen (shafts still stream in from just outside it).
            off = max(abs(sx - 0.5), abs(sy - 0.5)) - 0.5
            vis = max(0.0, 1.0 - off / 0.6)
        if self.rays_quad is not None:
            self.rays_quad.setShaderInput("sun_screen", Vec4(sx, sy, vis, self.cfg["shaft_length"]))

    def destroy(self) -> None:
        if self.manager is not None:
            self.manager.cleanup()
            self.manager = None
