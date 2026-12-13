"""Image-based environment light ("HDRI lighting") for the natural renderer.

Blender renders look natural largely because every surface is lit by the *whole* environment: blue
sky from above, sunlit leaves glowing green from the canopy, warm light bounced off the ground. This
module builds such an environment procedurally from an ecosystem's ``visual.cinematic.environment``
settings (a small linear-light equirectangular map), then projects it onto order-2 spherical
harmonics - nine colours the shader turns back into smooth, direction-dependent light (the standard
irradiance trick from Ramamoorthi & Hanrahan, 2001). The sun disk is left out: the sun is drawn as
the direct light, with shadows.

World convention: Z up; azimuth measured like Panda3D headings.
"""

from __future__ import annotations

import math

import numpy as np

# Real SH basis constants, bands 0..2.
_C = (0.282095, 0.488603, 1.092548, 0.315392, 0.546274)
# Cosine-lobe convolution per band (irradiance), divided by pi so a Lambert surface of albedo a
# reflects a * E (matches how the shader treats the sun: colour * albedo * cos).
_A = (1.0, 2.0 / 3.0, 0.25)


def _lin(c) -> np.ndarray:
    return np.power(np.clip(np.asarray(c, np.float64), 0.0, None), 2.2)


def sun_direction(hpr) -> np.ndarray:
    """Unit vector pointing *towards* the sun for a DirectionalLight with this HPR."""
    h, p = math.radians(hpr[0]), math.radians(hpr[1])
    fwd = np.array([-math.sin(h) * math.cos(p), math.cos(h) * math.cos(p), math.sin(p)])
    return -fwd / np.linalg.norm(fwd)


def _value_noise(u: np.ndarray, v: np.ndarray, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.zeros_like(u)
    amp, total = 1.0, 0.0
    for octave in range(4):
        f = 2 ** octave
        g = rng.random((8 * f + 1, 8 * f + 1))
        x, y = u * 8 * f, v * 8 * f
        x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
        tx, ty = x - x0, y - y0
        tx, ty = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)
        x0 %= 8 * f
        y0 = np.clip(y0, 0, 8 * f - 1)
        a, b = g[y0, x0], g[y0, x0 + 1]
        c, d = g[y0 + 1, x0], g[y0 + 1, x0 + 1]
        out += amp * ((a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty)
        total += amp
        amp *= 0.5
    return out / total


def build_environment(vis: dict, w: int = 128, h: int = 64) -> tuple[np.ndarray, np.ndarray]:
    """Return (radiance[h, w, 3] linear, directions[h, w, 3]) for the ecosystem's environment."""
    env_cfg = (vis.get("cinematic") or {}).get("environment", {})
    v = (np.arange(h) + 0.5) / h                      # 0 = zenith, 1 = nadir
    u = (np.arange(w) + 0.5) / w
    U, V = np.meshgrid(u, v)
    theta, phi = V * math.pi, U * 2 * math.pi
    d = np.stack([np.sin(theta) * np.cos(phi), np.sin(theta) * np.sin(phi), np.cos(theta)], -1)
    elev = d[..., 2]

    sun_dir = sun_direction(vis.get("sun_hpr", (30, -45, 0)))
    sun_col = _lin(vis.get("sun_color", (1, 0.95, 0.85))) * float(vis.get("sun_strength", 1.0))
    mu = np.clip(d @ sun_dir, -1, 1)
    sun_up = max(sun_dir[2], 0.05)

    # Sky: horizon -> zenith gradient, brighter around the sun (Mie glow).
    top = _lin(vis.get("sky_top", (0.3, 0.45, 0.65)))
    hor = _lin(vis.get("sky_horizon", (0.8, 0.85, 0.9)))
    t = np.clip(elev, 0, 1)[..., None] ** 0.6
    sky = (hor * (1 - t) + top * t) * float(env_cfg.get("sky", 1.0))
    sky = sky + sun_col * (0.25 * np.clip(mu, 0, 1) ** 8)[..., None] * float(env_cfg.get("glow", 1.0))

    # Ground: albedo lit by sun + sky (what a camera would see looking down).
    pal = vis.get("ground") or [(0.45, 0.4, 0.33)]
    if pal and not isinstance(pal[0], (list, tuple)):
        pal = [pal]
    albedo = _lin(np.mean(np.asarray(pal, float), 0))
    ground_lum = albedo * (sun_col * sun_up * float(env_cfg.get("ground_sun", 0.6)) + 0.5 * top)
    rad = np.where((elev < 0)[..., None], ground_lum[None, None, :] * np.ones_like(sky), sky)

    # Canopy: a band of leaves between two elevations, with gaps showing sky. Leaves are translucent,
    # so the ones between camera and sun glow yellow-green; the rest are dim green.
    canopy = env_cfg.get("canopy")
    if canopy:
        lo, hi = (math.radians(a) for a in canopy.get("elevation", [5, 80]))
        el_ang = np.arcsin(np.clip(elev, -1, 1))
        band = np.clip((el_ang - lo) / 0.15, 0, 1) * np.clip((hi - el_ang) / 0.25, 0, 1)
        holes = _value_noise(U, V, int(canopy.get("seed", 3)))
        cover = float(canopy.get("cover", 0.7))
        leaf_mask = band * np.clip((holes - (1 - cover)) * 6 + 0.5, 0, 1)
        leaf = _lin(canopy.get("color", (0.18, 0.32, 0.08)))
        trans = _lin(canopy.get("translucent", (0.45, 0.62, 0.12)))
        lit = sun_col * (0.12 + 0.88 * np.clip(mu, 0, 1) ** 3)[..., None]
        leaf_rad = leaf[None, None, :] * 0.5 * top + trans[None, None, :] * lit * float(canopy.get("glow", 0.35))
        rad = rad * (1 - leaf_mask[..., None]) + leaf_rad * leaf_mask[..., None]
    return rad.astype(np.float64), d


def project_sh(rad: np.ndarray, d: np.ndarray) -> np.ndarray:
    """Project radiance onto 9 SH coefficients, pre-convolved for diffuse irradiance (shape 9x3)."""
    h, w = rad.shape[:2]
    theta = (np.arange(h) + 0.5) / h * math.pi
    d_omega = (2 * math.pi / w) * (math.pi / h) * np.sin(theta)[:, None]   # solid angle per texel
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    basis = [
        np.full_like(x, _C[0]),
        _C[1] * y, _C[1] * z, _C[1] * x,
        _C[2] * x * y, _C[2] * y * z, _C[3] * (3 * z * z - 1), _C[2] * x * z, _C[4] * (x * x - y * y),
    ]
    band = [0, 1, 1, 1, 2, 2, 2, 2, 2]
    out = np.zeros((9, 3))
    for i, b in enumerate(basis):
        coef = (rad * (b * d_omega)[..., None]).sum((0, 1))
        # Fold the basis constant into the coefficient so the shader evaluates plain polynomials.
        k = [_C[0], _C[1], _C[1], _C[1], _C[2], _C[2], _C[3], _C[2], _C[4]][i]
        out[i] = coef * _A[band[i]] * k
    return out


def eval_sh(coef: np.ndarray, n) -> np.ndarray:
    """CPU version of the shader's ``sh_irradiance`` (used by tests)."""
    x, y, z = n
    poly = np.array([1, y, z, x, x * y, y * z, 3 * z * z - 1, x * z, x * x - y * y])
    return np.maximum(poly @ coef, 0)


def environment_sh(vis: dict) -> np.ndarray:
    rad, d = build_environment(vis)
    return project_sh(rad, d)
