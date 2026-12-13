"""Realistic ("natural") lighting for the 3D ecosystems.

The classic look used Panda3D's auto-shader: colours were lit in display
(sRGB) space with a single flat ambient term. That is fine for the
procedural flat-coloured models but makes scanned or AI-generated models
(GLB files with photo textures) look wrong - far too dark, plasticky or
metallic.

This module replaces it, for the 3D world only, with one compact
physically based shader:

* linear-light maths: textures and vertex colours are converted from sRGB,
  lights are added up, then the result is tone-mapped (Khronos PBR Neutral,
  which keeps authored colours) and converted back to sRGB;
* sun: soft "wrap" diffuse (reads well on fur), GGX specular, 4-tap filtered
  shadow map;
* sky: hemisphere ambient (sky colour from above, ground bounce from below)
  plus a small sky reflection on glossy surfaces;
* foliage: alpha cut-out (``alpha_cutoff``) and correct lighting of both
  sides of two-sided leaves;
* material maps from glTF: base colour, metallic/roughness and normal maps;
* fog is applied after tone mapping so distant objects melt exactly into the
  sky/background colour;
* underwater caustics projected in world space.

GLSL 1.20 is used so it runs on macOS's default OpenGL context, Windows and
Linux. If the shader cannot be compiled the app falls back to the classic
auto-shader (:data:`ACTIVE` becomes ``"classic"``), and ``--classic-renderer``
forces the old look for comparison.
"""

from __future__ import annotations

import math

from panda3d.core import (
    LVecBase3f, Material, NodePath, PTA_LVecBase3f, Shader, ShaderAttrib, Texture, Vec2, Vec3, Vec4,
)

#: "natural" (this shader) or "classic" (Panda3D auto-shader). Decided at start-up.
ACTIVE = "natural"
#: Reason for falling back to the classic renderer, if that happened.
FALLBACK_REASON: str | None = None

VERT = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelViewMatrix;
uniform mat4 p3d_ModelMatrix;
uniform mat3 p3d_NormalMatrix;
uniform mat4 p3d_TextureMatrix;
uniform struct p3d_LightSourceParameters {
    vec4 position;
    vec4 diffuse;
    sampler2DShadow shadowMap;
    mat4 shadowViewMatrix;
} p3d_LightSource[1];
#ifdef SKINNING
uniform mat4 p3d_TransformTable[100];
attribute vec4 transform_weight;
attribute vec4 transform_index;
#endif

attribute vec4 p3d_Vertex;
attribute vec3 p3d_Normal;
attribute vec4 p3d_Color;
attribute vec4 p3d_Tangent;
attribute vec2 p3d_MultiTexCoord0;
attribute float sway;              // 0 = anchored .. 1+ = free tip (world/wind.py); 0 when absent
uniform vec4 wind;                 // x = tip travel (m), y = speed, z = time (s), w = flutter
uniform vec2 wind_dir;             // horizontal direction the wind (or current) blows towards

varying vec3 v_view_pos;
varying vec3 v_world_pos;
varying vec3 v_normal;
varying vec3 v_world_normal;
varying vec4 v_tangent;
varying vec4 v_color;
varying vec2 v_uv;
varying vec4 v_shadow;

void main() {
#ifdef SKINNING
    mat4 skin = p3d_TransformTable[int(transform_index.x)] * transform_weight.x
              + p3d_TransformTable[int(transform_index.y)] * transform_weight.y
              + p3d_TransformTable[int(transform_index.z)] * transform_weight.z
              + p3d_TransformTable[int(transform_index.w)] * transform_weight.w;
    vec4 pos = skin * p3d_Vertex;
    vec3 nrm = mat3(skin) * p3d_Normal;
    vec3 tan = mat3(skin) * p3d_Tangent.xyz;
#else
    vec4 pos = p3d_Vertex;
    vec3 nrm = p3d_Normal;
    vec3 tan = p3d_Tangent.xyz;
#endif
#ifndef SKINNING
    if (sway > 0.001 && wind.x > 0.0) {
        // Gusts roll across the landscape (slow, large-scale), each plant leans and recovers with its own
        // phase, and tips flutter sideways a little. Offsets are in world metres (vegetation meshes are
        // merged in world space, or are unrotated copies of upright templates).
        vec3 wp = (p3d_ModelMatrix * pos).xyz;
        float ph = dot(wp.xy, vec2(0.21, 0.17));
        float t = wind.z * wind.y;
        float gust = 0.55 + 0.45 * sin(wind.z * 0.37 + wp.x * 0.019 - wp.y * 0.013);
        float lean = gust * (0.55 + 0.45 * sin(t + ph));
        float flutter = wind.w * sin(t * 2.9 + ph * 3.1 + wp.z * 1.7);
        vec2 off = (wind_dir * lean + vec2(-wind_dir.y, wind_dir.x) * flutter * 0.5) * (wind.x * sway);
        pos.xy += off;
        pos.z -= 0.35 * dot(off, off) / max(wind.x * sway + 0.3, 0.3);   // bend, don't stretch
    }
#endif
    vec4 view = p3d_ModelViewMatrix * pos;
    v_view_pos = view.xyz;
    v_world_pos = (p3d_ModelMatrix * pos).xyz;
    v_normal = normalize(p3d_NormalMatrix * nrm);
    v_world_normal = normalize(mat3(p3d_ModelMatrix) * nrm);
    if (dot(tan, tan) < 1e-6) tan = vec3(1.0, 0.0, 0.0);   // planar-UV meshes (terrain): u follows +X
    v_tangent = vec4(normalize(p3d_NormalMatrix * tan), p3d_Tangent.w < 0.0 ? -1.0 : 1.0);
    v_color = p3d_Color;
    v_uv = (p3d_TextureMatrix * vec4(p3d_MultiTexCoord0, 0.0, 1.0)).xy;
    v_shadow = p3d_LightSource[0].shadowViewMatrix * view;
    gl_ClipVertex = view;    // lets the water-reflection camera clip away everything below the waterline
    gl_Position = p3d_ModelViewProjectionMatrix * pos;
}
"""

FRAG = """
#version 120
uniform struct p3d_MaterialParameters {
    vec4 baseColor;
    float roughness;
    float metallic;
} p3d_Material;
uniform struct p3d_LightSourceParameters {
    vec4 position;
    vec4 diffuse;
    sampler2DShadow shadowMap;
    mat4 shadowViewMatrix;
} p3d_LightSource[1];
uniform struct p3d_LightModelParameters {
    vec4 ambient;
} p3d_LightModel;
uniform vec4 p3d_ColorScale;
uniform sampler2D p3d_TextureModulate;
uniform sampler2D p3d_TextureSelector;
uniform sampler2D p3d_TextureNormal;

uniform vec3 sky_tint;          // hemisphere ambient: light arriving from above (relative)
uniform vec3 ground_tint;       // ... and bounced from the ground below
uniform vec3 sky_reflect;       // linear sky colour seen in glossy reflections
uniform vec4 fog_params;        // rgb = fog colour (display sRGB), a = exponential density
uniform float exposure;
uniform float saturation;       // 1 = as lit; < 1 calmer, more photographic colour
uniform float srgb_decode;      // 1 = vertex colours / textures are plain sRGB values (procedural art)
uniform float wrap;             // soft diffuse wrap (fur, leaves)
uniform float foliage;          // 0..1: thin foliage (grass, leaves) - light passes through and glows against the sun
uniform float alpha_cutoff;     // > 0 = cut-out transparency (leaves, grass cards)
uniform float normal_strength;  // 0 = ignore normal map
uniform float vcol_mix;         // how much vertex colour tints the texture (1 = fully, 0 = ignore)
uniform float detail_macro;     // > 0: second, larger-scale lookup of the base texture to hide tiling
uniform float near_fade;        // > 0: dissolve within this many metres of the camera (foliage the camera flies through)
uniform vec4 snow_cover;        // rgb = snow albedo (linear), a = on: terrain keeps (1 - snow) in vertex alpha
uniform vec4 shadow_params;     // x = enabled, y = depth bias, z = filter radius (shadow-map uv), w = strength
uniform sampler2D caustics_tex;
uniform vec4 caustics_params;   // xy = offset, z = world scale, w = strength
uniform vec3 sh_coef[9];        // environment light (sky, canopy, ground) as order-2 spherical harmonics
uniform float ibl_strength;     // > 0: light from sh_coef replaces the simple sky/ground hemisphere
uniform float tone_mode;        // 0 = Khronos neutral, 1 = AgX (Blender's default view transform)
uniform vec4 aerial;            // x = sun in-scatter, y = fog height falloff (m), z = fog base height, w = AgX punch
uniform vec3 aerial_sun;        // colour of fog lit by the sun (display sRGB)
uniform vec3 cam_pos;           // camera position, world space

varying vec3 v_view_pos;
varying vec3 v_world_pos;
varying vec3 v_normal;
varying vec3 v_world_normal;
varying vec4 v_tangent;
varying vec4 v_color;
varying vec2 v_uv;
varying vec4 v_shadow;

const float PI = 3.14159265;

vec3 to_linear(vec3 c) { return pow(max(c, vec3(0.0)), vec3(2.2)); }

// Khronos PBR Neutral tone mapper: keeps authored base colours, rolls off highlights.
vec3 tonemap(vec3 color) {
    const float start = 0.76;
    const float desat = 0.15;
    float x = min(color.r, min(color.g, color.b));
    float offset = x < 0.08 ? x - 6.25 * x * x : 0.04;
    color -= offset;
    float peak = max(color.r, max(color.g, color.b));
    if (peak < start) return color;
    float d = 1.0 - start;
    float new_peak = 1.0 - d * d / (peak + d - start);
    color *= new_peak / peak;
    float g = 1.0 - 1.0 / (desat * (peak - new_peak) + 1.0);
    return mix(color, vec3(new_peak), g);
}

// AgX (Troy Sobotka) - polynomial fit by Benjamin Wrensch. Input: linear Rec.709, output: linear.
vec3 agx(vec3 c) {
    const mat3 m_in = mat3(0.842479062253094, 0.0423282422610123, 0.0423756549057051,
                           0.0784335999999992, 0.878468636469772, 0.0784336,
                           0.0792237451477643, 0.0791661274605434, 0.879142973793104);
    const mat3 m_out = mat3(1.19687900512017, -0.0528968517574562, -0.0529716355144438,
                            -0.0980208811401368, 1.15190312990417, -0.0980434501171241,
                            -0.0990297440797205, -0.0989611768448433, 1.15107367264116);
    c = m_in * max(c, vec3(1e-10));
    c = clamp((log2(c) + 12.47393) / 16.5, 0.0, 1.0);
    vec3 x2 = c * c, x4 = x2 * x2;
    c = 15.5 * x4 * x2 - 40.14 * x4 * c + 31.96 * x4 - 6.868 * x2 * c + 0.4298 * x2 + 0.1191 * c - 0.00232;
    // "Punchy" look: a little more contrast and saturation, like Blender's AgX Punchy.
    float luma = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = mix(vec3(luma), c, 1.0 + 0.4 * aerial.w);
    c = pow(max(c, vec3(0.0)), vec3(1.0 + 0.35 * aerial.w));
    c = m_out * c;
    return pow(max(c, vec3(0.0)), vec3(2.2));
}

vec3 sh_irradiance(vec3 n) {
    return max(sh_coef[0]
        + sh_coef[1] * n.y + sh_coef[2] * n.z + sh_coef[3] * n.x
        + sh_coef[4] * (n.x * n.y) + sh_coef[5] * (n.y * n.z) + sh_coef[6] * (3.0 * n.z * n.z - 1.0)
        + sh_coef[7] * (n.x * n.z) + sh_coef[8] * (n.x * n.x - n.y * n.y), vec3(0.0));
}

float sun_shadow() {
    if (shadow_params.x < 0.5) return 1.0;
    vec3 c = v_shadow.xyz / v_shadow.w;
    c.z -= shadow_params.y;
    float r = shadow_params.z;
    float s = shadow2D(p3d_LightSource[0].shadowMap, c + vec3(-r, -r, 0.0)).r
            + shadow2D(p3d_LightSource[0].shadowMap, c + vec3( r, -r, 0.0)).r
            + shadow2D(p3d_LightSource[0].shadowMap, c + vec3(-r,  r, 0.0)).r
            + shadow2D(p3d_LightSource[0].shadowMap, c + vec3( r,  r, 0.0)).r;
    return mix(1.0, s * 0.25, shadow_params.w);
}

void main() {
    vec4 tex = texture2D(p3d_TextureModulate, v_uv);
    vec4 vcol = v_color;
    vec3 tint = p3d_ColorScale.rgb;
    if (srgb_decode > 0.5) {
        tex.rgb = to_linear(tex.rgb);
        vcol.rgb = to_linear(vcol.rgb);
        tint = to_linear(tint);
    }
    vcol = mix(vec4(1.0), vcol, vcol_mix);
    if (detail_macro > 0.0) {
        vec3 macro = texture2D(p3d_TextureModulate, v_uv * detail_macro).rgb;
        if (srgb_decode > 0.5) macro = to_linear(macro);
        float lm = dot(macro, vec3(0.2126, 0.7152, 0.0722));
        tex.rgb *= mix(1.0, clamp(lm / 0.18, 0.55, 1.6), 0.6);   // 0.18 = mid-grey albedo
    }
    vec4 base = p3d_Material.baseColor * vcol * tex;
    base.rgb *= tint;
    base.a *= p3d_ColorScale.a;
    float snow_k = 0.0;
    if (snow_cover.a > 0.0) {
        // Snow lies on top of the ground texture: it fills the texture's dark hollows first and thins
        // out over the light, raised lichen and stones, so drift edges look natural rather than blurred.
        float lum = dot(tex.rgb, vec3(0.2126, 0.7152, 0.0722));
        float s = 1.0 - v_color.a;
        snow_k = smoothstep(0.3, 0.7, s + (0.12 - lum) * 2.5 * snow_cover.a);
        base.rgb = mix(base.rgb, snow_cover.rgb * (0.94 + 0.5 * lum), snow_k);
        base.a = 1.0;
    }
    if (base.a < alpha_cutoff) discard;
    if (near_fade > 0.0) {
        // Screen-door dissolve close to the lens, so leaves and trunks never fill the view.
        // A narrow band (most of a nearby leaf is either kept or gone) and white-noise dither: the
        // old wide band with interleaved-gradient noise showed as a dotted lattice across the view.
        float k = smoothstep(0.5 * near_fade, 0.85 * near_fade, length(v_view_pos));
        float ign = fract(sin(dot(floor(gl_FragCoord.xy), vec2(12.9898, 78.233))) * 43758.5453);
        if (ign > k) discard;
    }

    vec4 mr = texture2D(p3d_TextureSelector, v_uv);
    float metallic = clamp(p3d_Material.metallic * mr.b, 0.0, 1.0);
    float rough = clamp(p3d_Material.roughness * mr.g, 0.06, 1.0);
    rough = mix(rough, 0.62, snow_k);

    vec3 n = normalize(v_normal);
    vec3 wn = normalize(v_world_normal);
    if (!gl_FrontFacing) { n = -n; wn = -wn; }
    if (normal_strength > 0.0) {
        vec3 nm = texture2D(p3d_TextureNormal, v_uv).rgb * 2.0 - 1.0;
        nm.xy *= normal_strength * (1.0 - 0.75 * snow_k);
        vec3 t = normalize(v_tangent.xyz - n * dot(n, v_tangent.xyz));
        vec3 b = cross(n, t) * (v_tangent.w < 0.0 ? -1.0 : 1.0);
        n = normalize(mat3(t, b, n) * nm);
    }
    vec3 v = normalize(-v_view_pos);
    vec3 l = normalize(p3d_LightSource[0].position.xyz);
    vec3 h = normalize(l + v);
    float ndl_raw = dot(n, l);
    float ndl = max(ndl_raw, 0.0);
    float ndv = max(dot(n, v), 1e-3);
    float ndh = max(dot(n, h), 0.0);
    float vdh = max(dot(v, h), 0.0);

    vec3 diffuse_col = base.rgb * (1.0 - metallic);
    vec3 f0 = mix(vec3(0.04), base.rgb, metallic);

    // Sun.
    vec3 sun = to_linear(p3d_LightSource[0].diffuse.rgb);
    float shadow = sun_shadow();
    float wrapped = clamp((ndl_raw + wrap) / (1.0 + wrap), 0.0, 1.0);
    float a2 = rough * rough * rough * rough;
    float dd = ndh * ndh * (a2 - 1.0) + 1.0;
    float D = a2 / (PI * dd * dd);
    float k = (rough + 1.0) * (rough + 1.0) / 8.0;
    float G = (ndl / (ndl * (1.0 - k) + k)) * (ndv / (ndv * (1.0 - k) + k));
    vec3 F = f0 + (1.0 - f0) * pow(1.0 - vdh, 5.0);
    vec3 spec = D * G * F / max(4.0 * ndl * ndv, 1e-3);
    if (foliage > 0.0) {
        // Thin blades and leaves are lit from both sides, and glow when the camera looks towards the sun.
        wrapped = mix(wrapped, 0.5 + 0.5 * wrapped, foliage);
        float back = pow(max(-dot(v, l), 0.0), 3.0);
        wrapped += foliage * 0.5 * back;
    }
    vec3 color = sun * shadow * (diffuse_col * wrapped + spec * ndl);

    // Sky / ground ambient and a soft sky reflection.
    vec3 fr = f0 + (max(vec3(1.0 - rough), f0) - f0) * pow(1.0 - ndv, 5.0);
    if (ibl_strength > 0.0) {
        // Image-based light: the whole environment (sky, sunlit canopy, ground) lights the surface.
        vec3 irr = sh_irradiance(wn) * ibl_strength;
        if (foliage > 0.0) irr = mix(irr, 0.5 * (irr + sh_irradiance(-wn) * ibl_strength), 0.5 * foliage);
        color += diffuse_col * irr;
        vec3 wv = normalize(v_world_pos - cam_pos);
        vec3 r = reflect(wv, wn);
        color += sh_irradiance(r) * ibl_strength * fr * (1.0 - 0.7 * rough);
    } else {
        vec3 amb = to_linear(p3d_LightModel.ambient.rgb);
        vec3 hemi = mix(ground_tint, sky_tint, clamp(wn.z * 0.5 + 0.5, 0.0, 1.0));
        color += diffuse_col * amb * hemi;
    }
    color += sky_reflect * fr * (1.0 - rough) * (1.0 - rough) * 0.6;

    // Underwater caustics.
    if (caustics_params.w > 0.0) {
        // Two layers of the (curved) cell pattern at different scales drifting apart, slightly warped:
        // the shifting light network seen on real shallow seabeds.
        vec2 q = v_world_pos.xy * caustics_params.z;
        q += 0.06 * sin(q.yx * 5.3 + caustics_params.y * 40.0);
        vec3 c1 = texture2D(caustics_tex, q + caustics_params.xy).rgb;
        vec3 c2 = texture2D(caustics_tex, q * 1.37 + vec2(-caustics_params.y * 1.3, caustics_params.x * 0.7) + 0.31).rgb;
        vec3 c = c1 * 0.75 + c2 * 0.35;
        color += to_linear(c) * caustics_params.w * clamp(wn.z, 0.0, 1.0);
    }

    color = tone_mode > 0.5 ? agx(color * exposure) : tonemap(color * exposure);
    color = mix(vec3(dot(color, vec3(0.2126, 0.7152, 0.0722))), color, saturation);
    color = pow(max(color, vec3(0.0)), vec3(1.0 / 2.2));

    // Fog in display space so the horizon matches the sky exactly.
    if (fog_params.a > 0.0) {
        float dist = length(v_view_pos);
        float dens = fog_params.a;
        if (aerial.y > 0.0) {
            // Height fog: thick in the hollows, thinner higher up. The density is averaged along the
            // whole line of sight (camera height -> surface height), not read at the surface only:
            // otherwise a distant mountain, whose surface is high, got almost no haze while the low
            // plain at its foot was fogged white, and the ranges looked cut off from the land.
            float hc = cam_pos.z - aerial.z;
            float hf = v_world_pos.z - aerial.z;
            float H = aerial.y;
            float avg = abs(hf - hc) < 0.05 ? exp(-hf / H)
                                            : H * (exp(-hc / H) - exp(-hf / H)) / (hf - hc);
            dens *= clamp(avg, 0.25, 2.5);
        }
        float f = clamp(exp(-dist * dens), 0.0, 1.0);
        vec3 fogc = fog_params.rgb;
        if (aerial.x > 0.0) {
            // Aerial perspective: haze glows where it is lit from behind, towards the sun.
            float mu = max(dot(normalize(v_view_pos), l), 0.0);
            fogc = mix(fogc, aerial_sun, aerial.x * pow(mu, 6.0));
        }
        color = mix(fogc, color, f);
    }
    gl_FragColor = vec4(color, base.a);
}
"""

SHADOW_VERT = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_TextureMatrix;
uniform mat4 p3d_ModelMatrix;
#ifdef SKINNING
uniform mat4 p3d_TransformTable[100];
attribute vec4 transform_weight;
attribute vec4 transform_index;
#endif
attribute vec4 p3d_Vertex;
attribute vec2 p3d_MultiTexCoord0;
attribute float sway;
uniform vec4 wind;
uniform vec2 wind_dir;
varying vec2 v_uv;
void main() {
#ifdef SKINNING
    mat4 skin = p3d_TransformTable[int(transform_index.x)] * transform_weight.x
              + p3d_TransformTable[int(transform_index.y)] * transform_weight.y
              + p3d_TransformTable[int(transform_index.z)] * transform_weight.z
              + p3d_TransformTable[int(transform_index.w)] * transform_weight.w;
    vec4 pos = skin * p3d_Vertex;
#else
    vec4 pos = p3d_Vertex;
#endif
#ifndef SKINNING
    if (sway > 0.001 && wind.x > 0.0) {      // same sway as the main shader, so shadows move with the plants
        vec3 wp = (p3d_ModelMatrix * pos).xyz;
        float ph = dot(wp.xy, vec2(0.21, 0.17));
        float t = wind.z * wind.y;
        float gust = 0.55 + 0.45 * sin(wind.z * 0.37 + wp.x * 0.019 - wp.y * 0.013);
        float lean = gust * (0.55 + 0.45 * sin(t + ph));
        float flutter = wind.w * sin(t * 2.9 + ph * 3.1 + wp.z * 1.7);
        vec2 off = (wind_dir * lean + vec2(-wind_dir.y, wind_dir.x) * flutter * 0.5) * (wind.x * sway);
        pos.xy += off;
        pos.z -= 0.35 * dot(off, off) / max(wind.x * sway + 0.3, 0.3);
    }
#endif
    v_uv = (p3d_TextureMatrix * vec4(p3d_MultiTexCoord0, 0.0, 1.0)).xy;
    gl_Position = p3d_ModelViewProjectionMatrix * pos;
}
"""

SHADOW_FRAG = """
#version 120
uniform sampler2D p3d_TextureModulate;
varying vec2 v_uv;
void main() {
    // Opaque textures (alpha 1) never discard; leaf cards cut out their transparent parts.
    if (texture2D(p3d_TextureModulate, v_uv).a < 0.5) discard;
    gl_FragColor = vec4(1.0);
}
"""

#: Camera bit used by the sun's shadow camera; hide() things with it to stop them casting shadows.
SHADOW_CAMERA_BIT = 3

_SHADERS: dict[bool, Shader] = {}
_SHADOW_SHADERS: dict[bool, Shader] = {}


def shadow_shader(skinning: bool = False) -> Shader:
    if skinning not in _SHADOW_SHADERS:
        defines = "#define SKINNING\n" if skinning else ""
        vert = SHADOW_VERT.replace("#version 120\n", "#version 120\n" + defines, 1)
        _SHADOW_SHADERS[skinning] = Shader.make(Shader.SL_GLSL, vert, SHADOW_FRAG)
    return _SHADOW_SHADERS[skinning]


def setup_shadow_caster(sun_node, size: int = 2048) -> None:
    """Make a DirectionalLight cast shadows using the cheap depth-only shader."""
    from panda3d.core import BitMask32, CullFaceAttrib
    sun_node.setShadowCaster(True, size, size)
    sun_node.setCameraMask(BitMask32.bit(SHADOW_CAMERA_BIT))
    state = sun_node.getInitialState()
    from panda3d.core import ShaderInput
    attrib = ShaderAttrib.make(shadow_shader(False))
    # The shadow camera renders from its own initial state: give the wind uniforms still-air defaults
    # (the environment's own values, set on the scene, override them as the scene is traversed).
    attrib = attrib.setShaderInput(ShaderInput("wind", Vec4(0, 0, 0, 0)))
    attrib = attrib.setShaderInput(ShaderInput("wind_dir", Vec2(1, 0)))
    state = state.addAttrib(attrib, 1)
    state = state.removeAttrib(CullFaceAttrib)
    sun_node.setInitialState(state)


def no_shadow(node: NodePath) -> None:
    """Exclude a node (sky, water, particles, effects) from the shadow map."""
    from panda3d.core import BitMask32
    node.hide(BitMask32.bit(SHADOW_CAMERA_BIT))


def shader(skinning: bool = False) -> Shader:
    if skinning not in _SHADERS:
        defines = "#define SKINNING\n" if skinning else ""
        vert = VERT.replace("#version 120\n", "#version 120\n" + defines, 1)
        _SHADERS[skinning] = Shader.make(Shader.SL_GLSL, vert, FRAG)
    return _SHADERS[skinning]


def _black_texture() -> Texture:
    t = Texture("no-caustics")
    t.setup2dTexture(1, 1, Texture.T_unsigned_byte, Texture.F_rgb)
    t.setRamImage(b"\x00\x00\x00")
    return t


def default_material() -> Material:
    """Matte, non-metallic default for every model that has no material of its own."""
    m = Material("eco-natural-default")
    m.setBaseColor((1, 1, 1, 1))
    m.setRoughness(0.82)
    m.setMetallic(0.0)
    return m


def verify(win) -> str | None:
    """Compile the shader on the real GPU. Returns an error message, or None if it works."""
    try:
        # macOS (Cocoa) opens the window asynchronously: the GL context and its capability flags
        # only exist after the first frame has been drawn. Asking earlier reports "no shaders".
        engine = win.getEngine()
        gsg = win.getGsg()
        for _ in range(4):
            if gsg is not None and gsg.getSupportsGlsl():
                break
            engine.renderFrame()
            gsg = win.getGsg()
        if gsg is None:
            return "no graphics context"
        # Only GLSL matters: "basic shaders" means NVIDIA Cg, which Panda3D isn't built with on
        # Apple Silicon - requiring it wrongly rejected every M-series Mac.
        if not gsg.getSupportsGlsl():
            info = f"{gsg.getDriverRenderer()} / OpenGL {gsg.getDriverVersion()}".strip()
            return f"GPU/driver has no GLSL shader support ({info})"
        for sh in (shader(False), shader(True), shadow_shader(False)):
            sh.prepareNow(gsg.getPreparedObjects(), gsg)
            if sh.getErrorFlag():
                return "shader failed to compile on this GPU"
    except Exception as exc:  # pragma: no cover - driver specific
        return f"shader check failed: {exc}"
    return None


def choose(win, force_classic: bool = False) -> str:
    """Pick the renderer once at start-up (call after the window exists)."""
    global ACTIVE, FALLBACK_REASON
    import os
    if os.environ.get("ECO_EXPLORE_RENDERER", "").lower() == "classic":
        force_classic = True
    if force_classic:
        ACTIVE, FALLBACK_REASON = "classic", "requested with --classic-renderer"
        return ACTIVE
    err = verify(win)
    if err:
        ACTIVE, FALLBACK_REASON = "classic", err
        print(f"[eco-explore] realistic lighting unavailable ({err}); using classic renderer")
    else:
        ACTIVE, FALLBACK_REASON = "natural", None
    return ACTIVE


def _rel_tint(c, ref) -> Vec3:
    """Colour of ``c`` relative to the ambient colour ``ref`` (both sRGB), as a linear multiplier."""
    lin = [max(1e-4, x) ** 2.2 for x in c]
    lum_c = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    # Hue of c at unit brightness (ambient strength itself comes from the ambient light), half-saturated so
    # a deep blue sky does not turn white fur blue.
    return Vec3(*(0.5 + 0.5 * x / max(lum_c, 1e-4) for x in lin))


class NaturalLighting:
    """Applies the realistic shader and its parameters to one ecosystem's scene graph."""

    def __init__(self, scene: NodePath, vis: dict, quality: str, underwater: bool) -> None:
        self.scene = scene
        self.vis = vis
        self.quality = quality
        self.underwater = underwater
        self._black = _black_texture()

    def apply(self) -> None:
        s = self.scene
        s.setShader(shader(False))
        s.setMaterial(default_material())
        top = self.vis.get("sky_top", (0.3, 0.45, 0.65))
        hor = self.vis.get("sky_horizon", (0.8, 0.85, 0.9))
        pal = self.vis.get("ground") or [(0.45, 0.4, 0.33)]
        if pal and not isinstance(pal[0], (list, tuple)):
            pal = [pal]
        ground = tuple(sum(c[i] for c in pal) / len(pal) for i in range(3))
        amb = self.vis.get("ambient", (0.4, 0.4, 0.45))
        sky_t = _rel_tint(top, amb) * float(self.vis.get("sky_light", 1.15))
        ground_t = _rel_tint(ground, amb) * float(self.vis.get("ground_bounce", 0.55))
        s.setShaderInput("sky_tint", sky_t)
        s.setShaderInput("ground_tint", ground_t)
        hl = [max(1e-4, x) ** 2.2 for x in hor]
        s.setShaderInput("sky_reflect", Vec3(*hl) * 0.6)
        fc = self.vis.get("fog_color", (0.7, 0.75, 0.8))
        s.setShaderInput("fog_params", Vec4(fc[0], fc[1], fc[2], float(self.vis.get("fog_density", 0.01))))
        s.setShaderInput("exposure", float(self.vis.get("exposure", 1.0)))
        s.setShaderInput("saturation", float(self.vis.get("saturation", 1.0)))
        s.setShaderInput("srgb_decode", 1.0)
        s.setShaderInput("wrap", 0.25)
        s.setShaderInput("foliage", 0.0)
        s.setShaderInput("alpha_cutoff", 0.0)
        s.setShaderInput("normal_strength", 0.0)
        s.setShaderInput("vcol_mix", 1.0)
        s.setShaderInput("detail_macro", 0.0)
        s.setShaderInput("near_fade", 0.0)
        s.setShaderInput("snow_cover", Vec4(0, 0, 0, 0))
        shadows = self.quality == "high"
        s.setShaderInput("shadow_params", Vec4(1.0 if shadows else 0.0, 0.0015, 1.0 / 2048, 0.85))
        s.setShaderInput("caustics_tex", self._black)
        s.setShaderInput("caustics_params", Vec4(0, 0, 0, 0))
        s.setShaderInput("sh_coef", PTA_LVecBase3f([LVecBase3f(0, 0, 0)] * 9))
        s.setShaderInput("ibl_strength", 0.0)
        s.setShaderInput("tone_mode", 0.0)
        s.setShaderInput("aerial", Vec4(0, 0, 0, 0))
        s.setShaderInput("aerial_sun", Vec3(1, 1, 1))
        s.setShaderInput("cam_pos", Vec3(0, 0, 0))
        s.setShaderInput("wind", Vec4(0, 0, 0, 0))            # still air until an environment sets it
        s.setShaderInput("wind_dir", Vec2(1, 0))

    def set_caustics(self, node: NodePath, tex: Texture, scale: float, strength: float = 5.5) -> None:
        node.setShaderInput("caustics_tex", tex)
        node.setShaderInput("caustics_params", Vec4(0, 0, scale, strength))

    @staticmethod
    def animate_caustics(node: NodePath, t: float, scale: float, strength: float = 5.5) -> None:
        node.setShaderInput("caustics_params",
                            Vec4(math.sin(t * 0.15) * 0.4, t * 0.02, scale, strength))

    def clear(self) -> None:
        self.scene.clearShader()
        self.scene.clearMaterial()
        for name in ("sky_tint", "ground_tint", "sky_reflect", "fog_params", "exposure", "srgb_decode", "wrap",
                     "alpha_cutoff", "normal_strength", "shadow_params", "caustics_tex", "caustics_params",
                     "vcol_mix", "detail_macro", "snow_cover", "saturation", "foliage", "near_fade", "sh_coef", "ibl_strength",
                     "tone_mode", "aerial", "aerial_sun", "cam_pos", "wind", "wind_dir"):
            self.scene.clearShaderInput(name)


def mark_photo_asset(model: NodePath, organic: bool = True) -> dict:
    """Configure a loaded glTF/GLB (scanned or generated) model for the natural renderer.

    Its textures are already flagged sRGB by the glTF loader, so no extra decode
    is needed; normal maps are enabled; fully metallic defaults (glTF assumes
    metallic = 1 when a file omits it, which generated models often do) are
    reset for natural materials; cut-out leaves (glTF ``alphaMode: MASK``) get
    alpha testing inside the shader, because shaders ignore Panda3D's
    fixed-function alpha test. Returns (and stores as the ``eco_render`` Python
    tag) what was changed.
    """
    from panda3d.core import AlphaTestAttrib, RenderAttrib, TextureStage, TransparencyAttrib
    model.setShaderInput("srgb_decode", 0.0)
    has_normal = any(ts.getMode() == TextureStage.MNormal for ts in model.findAllTextureStages())
    model.setShaderInput("normal_strength", 1.0 if has_normal else 0.0)
    metal_reset = 0
    if organic:
        for mat in model.findAllMaterials():
            if mat.getMetallic() > 0.0:
                metal_reset += 1
            mat.setMetallic(0.0)
            if mat.hasRoughness() and mat.getRoughness() < 0.35:
                mat.setRoughness(0.6)
    model.setShaderInput("wrap", 0.3 if organic else 0.1)
    cutoff = 0.0
    for gnp in model.findAllMatches("**/+GeomNode"):
        gn = gnp.node()
        states = [gnp.getState()] + [gn.getGeomState(i) for i in range(gn.getNumGeoms())]
        for st in states:
            at = st.getAttrib(AlphaTestAttrib)
            if at is not None and at.getMode() not in (RenderAttrib.M_none, RenderAttrib.M_always):
                cutoff = max(cutoff, at.getReferenceAlpha() or 0.5)
            ta = st.getAttrib(TransparencyAttrib)
            if ta is not None and ta.getMode() in (TransparencyAttrib.M_binary, TransparencyAttrib.M_multisample):
                cutoff = max(cutoff, 0.5)
    if cutoff > 0.0:
        model.setShaderInput("alpha_cutoff", cutoff)
        model.setTwoSided(True)
    info = {"normal_map": has_normal, "alpha_cutoff": cutoff, "metallic_reset": metal_reset, "organic": organic}
    model.setPythonTag("eco_render", info)
    return info


__all__ = ["ACTIVE", "NaturalLighting", "choose", "default_material", "mark_photo_asset", "no_shadow",
           "setup_shadow_caster", "shader", "shadow_shader", "verify"]
