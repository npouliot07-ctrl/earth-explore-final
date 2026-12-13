"""Procedurally drawn UI textures (glass panels, pins, rings, gradients...).

Textures are rendered with Pillow at the exact pixel size they will occupy on
screen (x2 for sharpness) and cached, so rounded corners never stretch.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from panda3d.core import SamplerState, Texture

SUPERSAMPLE = 2


def pil_to_texture(img: Image.Image, name: str = "ui", mipmap: bool = False) -> Texture:
    img = img.convert("RGBA")
    w, h = img.size
    arr = np.asarray(img, dtype=np.uint8)[::-1]          # Panda's origin is bottom-left
    arr = arr[:, :, [2, 1, 0, 3]]                        # RGBA -> BGRA
    tex = Texture(name)
    tex.setup2dTexture(w, h, Texture.TUnsignedByte, Texture.FRgba8)
    tex.setRamImage(np.ascontiguousarray(arr).tobytes())
    tex.setWrapU(SamplerState.WM_clamp)
    tex.setWrapV(SamplerState.WM_clamp)
    if mipmap:
        tex.setMinfilter(SamplerState.FT_linear_mipmap_linear)
    else:
        tex.setMinfilter(SamplerState.FT_linear)
    tex.setMagfilter(SamplerState.FT_linear)
    return tex


def _rgba(c, a=None):
    r, g, b = (int(round(255 * max(0, min(1, x)))) for x in c[:3])
    alpha = c[3] if (a is None and len(c) > 3) else (a if a is not None else 1.0)
    return (r, g, b, int(round(255 * max(0, min(1, alpha)))))


@lru_cache(maxsize=256)
def glass_panel(w_px: int, h_px: int, radius_px: int, fill=(0.075, 0.085, 0.095, 0.62),
                border=(1, 1, 1, 0.10), highlight: float = 0.07, gradient: float = 0.06,
                translucent: bool = False) -> Texture:
    """Rounded SOLID rectangle with a hairline border (the name is historical).

    Any translucent ``fill`` is flattened to the opaque colour it shows over the dark interface
    (see :func:`theme.solid`), and the old glass sheen (``highlight``/``gradient``) is ignored."""
    from . import theme
    fill = tuple(fill) if translucent else theme.solid(tuple(fill))
    highlight, gradient = 0.0, 0.0
    s = SUPERSAMPLE
    W, H, R = max(4, w_px * s), max(4, h_px * s), max(1, radius_px * s)
    base = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # Vertical gradient fill (slightly lighter at the top).
    grad = np.zeros((H, W, 4), dtype=np.float32)
    t = np.linspace(0, 1, H)[:, None]
    for i in range(3):
        grad[:, :, i] = fill[i] + gradient * (1 - t)
    grad[:, :, 3] = fill[3]
    fill_img = Image.fromarray((np.clip(grad, 0, 1) * 255).astype(np.uint8), "RGBA")
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), R, fill=255)
    base.paste(fill_img, (0, 0), mask)
    draw = ImageDraw.Draw(base)
    # Top inner highlight.
    if highlight > 0:
        hl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(hl).rounded_rectangle((s, s, W - 1 - s, H - 1 - s), R, outline=_rgba((1, 1, 1), highlight), width=s)
        hl_mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(hl_mask).rectangle((0, 0, W, int(H * 0.5)), fill=255)
        hl_mask = hl_mask.filter(ImageFilter.GaussianBlur(H * 0.15))
        base.alpha_composite(Image.composite(hl, Image.new("RGBA", (W, H)), hl_mask))
    if border and border[3] > 0:
        draw.rounded_rectangle((0, 0, W - 1, H - 1), R, outline=_rgba(border), width=max(1, s))
    return pil_to_texture(base, f"glass_{w_px}x{h_px}")


@lru_cache(maxsize=64)
def pill(w_px: int, h_px: int, fill=(1, 1, 1, 0.12), border=(1, 1, 1, 0.16)) -> Texture:
    return glass_panel(w_px, h_px, h_px // 2, fill, border, 0.0, 0.0)


@lru_cache(maxsize=64)
def circle(size_px: int, fill=(1, 1, 1, 1), border=None, border_px: int = 2, glow: float = 0.0) -> Texture:
    s = SUPERSAMPLE
    S = size_px * s
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pad = int(S * glow * 0.5)
    if glow > 0:
        g = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((pad, pad, S - pad, S - pad), fill=_rgba(fill, 0.6))
        img.alpha_composite(g.filter(ImageFilter.GaussianBlur(pad * 0.6)))
    d = ImageDraw.Draw(img)
    d.ellipse((pad, pad, S - 1 - pad, S - 1 - pad), fill=_rgba(fill),
              outline=_rgba(border) if border else None, width=border_px * s)
    return pil_to_texture(img, f"circle_{size_px}")


@lru_cache(maxsize=32)
def ring(size_px: int, width_px: int = 2, color=(1, 1, 1, 0.9), glow: float = 0.0) -> Texture:
    s = SUPERSAMPLE
    S = size_px * s
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pad = int(S * 0.12) if glow else s
    if glow:
        g = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((pad, pad, S - pad, S - pad), outline=_rgba(color, glow), width=width_px * s * 3)
        img.alpha_composite(g.filter(ImageFilter.GaussianBlur(pad * 0.5)))
    ImageDraw.Draw(img).ellipse((pad, pad, S - 1 - pad, S - 1 - pad), outline=_rgba(color), width=width_px * s)
    return pil_to_texture(img, f"ring_{size_px}")


def _cover(img: Image.Image, w: int, h: int, focus=(0.5, 0.5)) -> Image.Image:
    return ImageOps.fit(img, (w, h), Image.LANCZOS, centering=focus)


def rounded_image(path: str | Path | Image.Image, w_px: int, h_px: int, radius_px: int,
                  border=(1, 1, 1, 0.14), darken: float = 0.0) -> Texture:
    s = SUPERSAMPLE
    W, H, R = w_px * s, h_px * s, radius_px * s
    src = path if isinstance(path, Image.Image) else Image.open(path)
    img = _cover(src.convert("RGBA"), W, H)
    if darken:
        img = Image.blend(img, Image.new("RGBA", (W, H), (0, 0, 0, 255)), darken)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), R, fill=255)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    if border:
        ImageDraw.Draw(out).rounded_rectangle((0, 0, W - 1, H - 1), R, outline=_rgba(border), width=s)
    return pil_to_texture(out, "rounded_image")


def circular_image(src: Image.Image, size_px: int, ring_color=(1, 1, 1, 0.85), ring_px: int = 2,
                   bg=(0.1, 0.1, 0.1, 1)) -> Image.Image:
    s = SUPERSAMPLE
    S = size_px * s
    img = _cover(src.convert("RGBA"), S, S)
    canvas = Image.new("RGBA", (S, S), _rgba(bg))
    canvas.alpha_composite(img)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, S - 1, S - 1), fill=255)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(canvas, (0, 0), mask)
    if ring_color:
        ImageDraw.Draw(out).ellipse((0, 0, S - 1, S - 1), outline=_rgba(ring_color), width=ring_px * s)
    return out


def marker_pin(src: Image.Image, size_px: int = 96, accent=(1, 1, 1, 1), selected: bool = False) -> Texture:
    """Map pin like the reference: circular photo, glass ring, tapering tail and glowing tip."""
    s = SUPERSAMPLE
    W = int(size_px * 1.5) * s
    Hc = size_px * s                  # circle diameter
    H = int(size_px * 2.05) * s
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cx = W // 2
    top = int(size_px * 0.18 * s)
    # Soft glow behind the circle.
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gpad = int(Hc * 0.12)
    gd.ellipse((cx - Hc // 2 - gpad, top - gpad, cx + Hc // 2 + gpad, top + Hc + gpad),
               fill=_rgba(accent, 0.55 if selected else 0.25))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(gpad)))
    # Tail.
    d = ImageDraw.Draw(img)
    tail_top = top + int(Hc * 0.86)
    tip_y = int(H * 0.86)
    d.polygon([(cx - int(Hc * 0.16), tail_top), (cx + int(Hc * 0.16), tail_top), (cx, tip_y)],
              fill=_rgba((0.92, 0.94, 0.96), 0.85))
    # Glowing tip.
    tip = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    r = int(Hc * 0.07)
    ImageDraw.Draw(tip).ellipse((cx - r * 3, tip_y - r * 3, cx + r * 3, tip_y + r * 3), fill=_rgba(accent, 0.7))
    img.alpha_composite(tip.filter(ImageFilter.GaussianBlur(r * 1.5)))
    ImageDraw.Draw(img).ellipse((cx - r, tip_y - r, cx + r, tip_y + r), fill=_rgba((1, 1, 1), 1))
    # Glass ring + photo.
    ring_w = int(Hc * 0.07)
    d.ellipse((cx - Hc // 2, top, cx + Hc // 2, top + Hc), fill=_rgba((0.85, 0.88, 0.9), 0.55))
    photo = circular_image(src, (Hc - 2 * ring_w) // s, ring_color=(1, 1, 1, 0.5), ring_px=1)
    img.alpha_composite(photo, (cx - photo.width // 2, top + ring_w))
    if selected:
        ImageDraw.Draw(img).ellipse((cx - Hc // 2, top, cx + Hc // 2, top + Hc), outline=_rgba(accent, 1), width=2 * s)
    return pil_to_texture(img, "pin", mipmap=True)


def vertical_gradient(w: int, h: int, top, bottom, alpha_top=1.0, alpha_bottom=1.0) -> Texture:
    t = np.linspace(0, 1, h)[:, None, None]
    top_c = np.array(list(top[:3]) + [alpha_top])
    bot_c = np.array(list(bottom[:3]) + [alpha_bottom])
    arr = top_c * (1 - t) + bot_c * t
    arr = np.repeat(arr, w, axis=1)
    return pil_to_texture(Image.fromarray((arr * 255).astype(np.uint8), "RGBA"), "vgrad")


def horizontal_fade(w: int, h: int, color=(0, 0, 0), alpha_left=0.9, alpha_right=0.0, power=1.4) -> Texture:
    t = np.linspace(0, 1, w)[None, :] ** power
    a = alpha_left * (1 - t) + alpha_right * t
    arr = np.zeros((h, w, 4))
    arr[:, :, :3] = color
    arr[:, :, 3] = a
    return pil_to_texture(Image.fromarray((arr * 255).astype(np.uint8), "RGBA"), "hfade")


def vignette(w: int = 512, h: int = 288, strength: float = 0.75) -> Texture:
    y, x = np.mgrid[0:h, 0:w]
    dx = (x / w - 0.5) * 2
    dy = (y / h - 0.5) * 2
    d = np.sqrt(dx ** 2 * 0.8 + dy ** 2)
    a = np.clip((d - 0.55) / 0.9, 0, 1) ** 1.6 * strength
    arr = np.zeros((h, w, 4))
    arr[:, :, 3] = a
    return pil_to_texture(Image.fromarray((arr * 255).astype(np.uint8), "RGBA"), "vignette")


def space_backdrop(w: int = 1920, h: int = 1080, seed: int = 4) -> Image.Image:
    """Dark studio backdrop with a soft cool glow and a sparse star field."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w * 0.52, h * 0.5
    d = np.sqrt(((x - cx) / w) ** 2 * 1.4 + ((y - cy) / h) ** 2)
    base = np.array([0.020, 0.024, 0.030])
    glow = np.array([0.075, 0.095, 0.115])
    img = base[None, None, :] + glow[None, None, :] * np.exp(-(d ** 2) / 0.09)[:, :, None]
    # Warm light leaking from the upper left (like the reference's window light).
    d2 = np.sqrt(((x - w * 0.08) / w) ** 2 + ((y - h * 0.05) / h) ** 2)
    img += np.array([0.06, 0.05, 0.035])[None, None, :] * np.exp(-(d2 ** 2) / 0.05)[:, :, None]
    # Stars.
    n = int(w * h / 2600)
    sx = rng.integers(0, w, n)
    sy = rng.integers(0, h, n)
    br = rng.uniform(0.15, 0.6, n) ** 2
    for X, Y, B in zip(sx, sy, br):
        img[Y, X] += B
    img += rng.normal(0, 0.004, img.shape)  # subtle grain to avoid banding
    out = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8), "RGB")
    return out.filter(ImageFilter.GaussianBlur(0.6))


def placeholder_preview(accent, w: int = 960, h: int = 540, label: str = "") -> Image.Image:
    """Abstract gradient used if no preview image exists yet."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    a = np.array(accent[:3])
    img = 0.05 + 0.35 * a[None, None, :] * (1 - y[:, :, None] / h) * (0.6 + 0.4 * np.sin(x / w * 3.1)[:, :, None])
    return Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8), "RGB")


def soft_dot(size_px: int = 64, color=(1, 1, 1), power: float = 2.0) -> Texture:
    y, x = np.mgrid[0:size_px, 0:size_px].astype(np.float32)
    d = np.sqrt((x - size_px / 2 + 0.5) ** 2 + (y - size_px / 2 + 0.5) ** 2) / (size_px / 2)
    a = np.clip(1 - d, 0, 1) ** power
    arr = np.zeros((size_px, size_px, 4))
    arr[:, :, :3] = color
    arr[:, :, 3] = a
    return pil_to_texture(Image.fromarray((arr * 255).astype(np.uint8), "RGBA"), "softdot", mipmap=True)


def icon(name: str, size_px: int = 48, color=(1, 1, 1, 0.9)) -> Texture:
    """Tiny vector icon set drawn with Pillow (no icon font dependency)."""
    s = 4
    S = size_px * s
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = _rgba(color)
    w = max(2, int(S * 0.07))
    m = S * 0.2
    if name == "play":
        d.polygon([(S * 0.32, S * 0.22), (S * 0.32, S * 0.78), (S * 0.8, S * 0.5)], fill=c)
    elif name == "pause":
        d.rectangle((S * 0.28, S * 0.22, S * 0.42, S * 0.78), fill=c)
        d.rectangle((S * 0.58, S * 0.22, S * 0.72, S * 0.78), fill=c)
    elif name == "replay":
        d.arc((m, m, S - m, S - m), 40, 330, fill=c, width=w)
        d.polygon([(S * 0.72, S * 0.18), (S * 0.86, S * 0.42), (S * 0.6, S * 0.4)], fill=c)
    elif name == "close":
        d.line((m * 1.4, m * 1.4, S - m * 1.4, S - m * 1.4), fill=c, width=w)
        d.line((S - m * 1.4, m * 1.4, m * 1.4, S - m * 1.4), fill=c, width=w)
    elif name == "back":
        d.line((S * 0.62, S * 0.2, S * 0.32, S * 0.5), fill=c, width=w)
        d.line((S * 0.32, S * 0.5, S * 0.62, S * 0.8), fill=c, width=w)
    elif name == "next":
        d.line((S * 0.38, S * 0.2, S * 0.68, S * 0.5), fill=c, width=w)
        d.line((S * 0.68, S * 0.5, S * 0.38, S * 0.8), fill=c, width=w)
    elif name == "globe":
        d.ellipse((m, m, S - m, S - m), outline=c, width=w)
        d.ellipse((S * 0.36, m, S * 0.64, S - m), outline=c, width=w)
        d.line((m, S / 2, S - m, S / 2), fill=c, width=w)
    elif name == "settings":
        d.ellipse((S * 0.3, S * 0.3, S * 0.7, S * 0.7), outline=c, width=w)
        for k in range(8):
            a = k * math.pi / 4
            d.line((S / 2 + math.cos(a) * S * 0.28, S / 2 + math.sin(a) * S * 0.28,
                    S / 2 + math.cos(a) * S * 0.4, S / 2 + math.sin(a) * S * 0.4), fill=c, width=w)
    elif name == "help":
        d.ellipse((m, m, S - m, S - m), outline=c, width=w)
        d.arc((S * 0.36, S * 0.28, S * 0.64, S * 0.52), 180, 80, fill=c, width=w)
        d.line((S * 0.5, S * 0.52, S * 0.5, S * 0.6), fill=c, width=w)
        d.ellipse((S * 0.46, S * 0.66, S * 0.54, S * 0.74), fill=c)
    elif name == "bookmark":
        d.polygon([(S * 0.3, m), (S * 0.7, m), (S * 0.7, S - m), (S * 0.5, S * 0.64), (S * 0.3, S - m)], outline=c, width=w)
    elif name == "bookmark_filled":
        d.polygon([(S * 0.3, m), (S * 0.7, m), (S * 0.7, S - m), (S * 0.5, S * 0.64), (S * 0.3, S - m)], fill=c)
    elif name == "speaker":
        d.polygon([(S * 0.2, S * 0.4), (S * 0.34, S * 0.4), (S * 0.52, S * 0.24), (S * 0.52, S * 0.76),
                   (S * 0.34, S * 0.6), (S * 0.2, S * 0.6)], fill=c)
        d.arc((S * 0.42, S * 0.3, S * 0.72, S * 0.7), -50, 50, fill=c, width=w)
        d.arc((S * 0.42, S * 0.18, S * 0.86, S * 0.82), -50, 50, fill=c, width=w)
    elif name == "lab":
        d.line((S * 0.4, m, S * 0.4, S * 0.45), fill=c, width=w)
        d.line((S * 0.6, m, S * 0.6, S * 0.45), fill=c, width=w)
        d.line((S * 0.34, m, S * 0.66, m), fill=c, width=w)
        d.polygon([(S * 0.4, S * 0.45), (S * 0.6, S * 0.45), (S * 0.82, S - m), (S * 0.18, S - m)], outline=c, width=w)
    elif name == "eye":
        d.ellipse((m * 0.8, S * 0.3, S - m * 0.8, S * 0.7), outline=c, width=w)
        d.ellipse((S * 0.4, S * 0.4, S * 0.6, S * 0.6), fill=c)
    elif name == "headset":
        d.rounded_rectangle((S * 0.14, S * 0.32, S * 0.86, S * 0.68), radius=S * 0.12, outline=c, width=w)
        d.ellipse((S * 0.25, S * 0.42, S * 0.42, S * 0.58), outline=c, width=w)
        d.ellipse((S * 0.58, S * 0.42, S * 0.75, S * 0.58), outline=c, width=w)
    elif name == "plus":
        d.line((S / 2, m, S / 2, S - m), fill=c, width=w)
        d.line((m, S / 2, S - m, S / 2), fill=c, width=w)
    elif name == "reset":
        d.arc((m, m, S - m, S - m), -60, 250, fill=c, width=w)
        d.polygon([(S * 0.12, S * 0.32), (S * 0.36, S * 0.3), (S * 0.22, S * 0.08)], fill=c)
    elif name == "forward":
        d.polygon([(S * 0.16, S * 0.25), (S * 0.16, S * 0.75), (S * 0.5, S * 0.5)], fill=c)
        d.polygon([(S * 0.5, S * 0.25), (S * 0.5, S * 0.75), (S * 0.84, S * 0.5)], fill=c)
    elif name == "pin":
        d.ellipse((S * 0.28, S * 0.14, S * 0.72, S * 0.58), outline=c, width=w)
        d.line((S * 0.5, S * 0.58, S * 0.5, S * 0.86), fill=c, width=w)
    elif name == "follow":
        d.ellipse((m, m, S - m, S - m), outline=c, width=w)
        d.line((S / 2, 0, S / 2, m * 1.5), fill=c, width=w)
        d.line((S / 2, S - m * 1.5, S / 2, S), fill=c, width=w)
        d.line((0, S / 2, m * 1.5, S / 2), fill=c, width=w)
        d.line((S - m * 1.5, S / 2, S, S / 2), fill=c, width=w)
    img = img.resize((size_px * 2, size_px * 2), Image.LANCZOS)
    return pil_to_texture(img, f"icon_{name}", mipmap=True)


def checkerboard(cell_px: int = 2, dark=(0.064, 0.064, 0.068), light=(0.094, 0.094, 0.098)) -> Texture:
    """A 2x2 checker tile (nearest filtering, repeat wrap) - tiled across the window by texture scale."""
    a, b = _rgba(dark, 1.0), _rgba(light, 1.0)
    img = Image.new("RGBA", (2, 2))
    img.putpixel((0, 0), a), img.putpixel((1, 1), a), img.putpixel((1, 0), b), img.putpixel((0, 1), b)
    tex = pil_to_texture(img, "checker")
    tex.setWrapU(SamplerState.WM_repeat)
    tex.setWrapV(SamplerState.WM_repeat)
    tex.setMinfilter(SamplerState.FT_nearest)
    tex.setMagfilter(SamplerState.FT_nearest)
    return tex


def headphones_icon(size_px: int = 360) -> Image.Image:
    """White over-ear headphones, drawn at 4x and downsampled for clean edges. Returns RGBA (square)."""
    S = 4
    n = size_px * S
    img = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(img)
    cx, cy = n * 0.5, n * 0.56            # centre of the headband circle
    r = n * 0.40                          # headband radius

    def arc(radius, a0, a1, width):
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        d.arc(box, a0, a1, fill=255, width=int(width))
        for ang in (a0, a1):              # round caps
            t = math.radians(ang)
            rr = radius - width / 2
            px, py = cx + rr * math.cos(t), cy + rr * math.sin(t)
            d.ellipse((px - width / 2, py - width / 2, px + width / 2, py + width / 2), fill=255)

    arc(r, 184, 356, n * 0.028)                     # thin slider band, down to the cups
    arc(r + n * 0.022, 222, 318, n * 0.062)         # padded top of the headband
    # Ear cups: a large cushion with a smaller pad on the outside.
    cup_w, cup_h = n * 0.135, n * 0.36
    pad_w, pad_h = n * 0.10, n * 0.27
    top = cy - n * 0.02
    for side in (-1, 1):
        x_in = cx + side * (r - n * 0.075)          # inner edge of the cup sits under the band
        x0, x1 = sorted((x_in, x_in + side * cup_w))
        d.rounded_rectangle((x0, top, x1, top + cup_h), radius=cup_w * 0.48, fill=255)
        px0, px1 = sorted((x_in + side * cup_w * 0.62, x_in + side * (cup_w * 0.62 + pad_w)))
        d.rounded_rectangle((px0, top + (cup_h - pad_h) / 2, px1, top + (cup_h + pad_h) / 2),
                            radius=pad_w * 0.48, fill=255)
    # A dark seam separates cup from pad, like the reference silhouette.
    for side in (-1, 1):
        x_in = cx + side * (r - n * 0.075)
        xs = x_in + side * cup_w * 0.97
        d.line((xs, top + cup_h * 0.18, xs, top + cup_h * 0.82), fill=0, width=int(n * 0.012))
    mask = img.resize((size_px, size_px), Image.LANCZOS)
    out = Image.new("RGBA", (size_px, size_px), (255, 255, 255, 0))
    out.putalpha(mask)
    return out


def tracked_text(lines, font_path, size_px: int, tracking: float = 0.14, line_gap: float = 0.42,
                 color=(255, 255, 255, 255)) -> Image.Image:
    """Centred, letter-spaced (tracked) capital text - Panda's text nodes cannot track letters."""
    from PIL import ImageFont
    font = ImageFont.truetype(str(font_path), size_px)
    S = 2
    bigf = ImageFont.truetype(str(font_path), size_px * S)
    track = tracking * size_px * S

    def width(line):
        return sum(bigf.getlength(ch) for ch in line) + track * (len(line) - 1)

    asc, desc = bigf.getmetrics()
    line_h = asc + desc
    gap = line_gap * size_px * S
    W = int(max(width(l) for l in lines) + 8 * S)
    H = int(line_h * len(lines) + gap * (len(lines) - 1) + 8 * S)
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    y = 4 * S
    for line in lines:
        x = (W - width(line)) / 2
        for ch in line:
            d.text((x, y), ch, font=bigf, fill=color)
            x += bigf.getlength(ch) + track
        y += line_h + gap
    del font
    return img.resize((W // S, H // S), Image.LANCZOS)
