"""Visual design tokens: palette, typography and spacing.

Monochrome by design: near-black and neutral grey surfaces, white text, and white as the only
"accent" (primary buttons and selected states are solid white with black text). Colour appears only
where it carries data - the species colours that tie the population list to the lab charts - and in
the 3D world itself.

Design rule: every interface surface (button, panel, menu, popup, card, control track) is SOLID.
Depth comes from a few surface levels, hairline borders and contrast - never from transparency, blur
or glass sheen. :func:`solid` turns any (r, g, b, a) colour into the opaque colour it shows over the
dark background, so older call sites keep their shade but nothing behind can show through.
"""

from __future__ import annotations

from ..config import FONTS

# Colours are (r, g, b, a) in 0..1.
BG = (0.031, 0.031, 0.031, 1.0)               # near-black app background
# Solid neutral surface levels (lowest to highest).
SURFACE_INSET = (0.055, 0.055, 0.055, 1.0)    # wells and cards inside a panel
SURFACE = (0.078, 0.078, 0.078, 1.0)          # panels, menus, popups
SURFACE_RAISED = (0.122, 0.122, 0.122, 1.0)   # secondary buttons, control tracks
SURFACE_HOVER = (0.170, 0.170, 0.170, 1.0)    # hover / pressed
WHITE = (0.955, 0.955, 0.955, 1.0)            # primary buttons, selected states, active tracks
WHITE_HOVER = (0.840, 0.840, 0.840, 1.0)
INK = (0.040, 0.040, 0.040, 1.0)              # text and icons on white
BORDER = (1.0, 1.0, 1.0, 0.10)                # hairline grey, drawn over a solid surface
BORDER_STRONG = (1.0, 1.0, 1.0, 0.18)
# Older names, now solid neutral.
GLASS = SURFACE
GLASS_STRONG = SURFACE
MODAL = (0.068, 0.068, 0.068, 1.0)            # settings / help
GLASS_BORDER = BORDER
GLASS_HILITE = (1.0, 1.0, 1.0, 0.0)
TEXT = (0.950, 0.950, 0.950, 1.0)             # primary text
TEXT_DIM = (0.660, 0.660, 0.660, 1.0)         # secondary text
TEXT_FAINT = (0.460, 0.460, 0.460, 1.0)       # captions, hints
ACCENT = WHITE                                # the only accent
# States are told apart by words and weight, not hue.
POSITIVE = TEXT
WARNING = (0.780, 0.780, 0.780, 1.0)
DANGER = (1.0, 1.0, 1.0, 1.0)


def luminance(c) -> float:
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

# Typography scale (aspect2d units; 1.0 = half the window height).
H1 = 0.105
H2 = 0.062
H3 = 0.044
BODY = 0.034
SMALL = 0.027
EYEBROW = 0.024
MIN_TEXT = 0.023        # legibility floor: ~11 px at a 956-pixel-high window (13-inch MacBook Air)

FONT_FILES = {
    "light": "InterDisplay-Light.otf",
    "display": "InterDisplay-Regular.otf",
    "regular": "Inter-Regular.otf",
    "medium": "Inter-Medium.otf",
    "semibold": "Inter-SemiBold.otf",
    "thin": "Inter-Light.otf",
}

_fonts: dict = {}


def font(kind: str = "regular"):
    """Load (once) and return a Panda3D font; falls back to the default font."""
    if kind in _fonts:
        return _fonts[kind]
    from panda3d.core import Filename
    import builtins
    loader = getattr(builtins, "loader", None)
    path = FONTS / FONT_FILES.get(kind, FONT_FILES["regular"])
    fnt = None
    if loader is not None and path.exists():
        try:
            fnt = loader.loadFont(Filename.fromOsSpecific(str(path)).getFullpath())
            fnt.setPixelsPerUnit(72)
            # Glyphs are drawn ~5x smaller than they are rasterised, so the font pages are mip-mapped; at
            # the smaller mip levels a 2-pixel gap let neighbouring glyphs bleed in (a faint "|" after
            # some letters, e.g. "ENVIRONMENT|"). A wider gap keeps every level clean.
            fnt.setTextureMargin(10)
            fnt.setPageSize(2048, 2048)
        except Exception as exc:  # pragma: no cover - font loading is environment dependent
            print(f"[eco-explore] font {path.name} failed to load: {exc}")
            fnt = None
    if fnt is None and loader is not None:
        from panda3d.core import TextNode
        fnt = TextNode.getDefaultFont()
    _fonts[kind] = fnt
    return fnt


def with_alpha(color, alpha):
    return (color[0], color[1], color[2], alpha)


def solid(c, over=None):
    """The opaque colour ``c`` shows when laid over ``over`` (default: light tints over a panel, dark
    fills over the app background)."""
    if len(c) < 4 or c[3] >= 0.999:
        return (c[0], c[1], c[2], 1.0)
    if over is None:
        over = SURFACE if (c[0] + c[1] + c[2]) / 3 > 0.5 else BG
    a = c[3]
    return tuple(c[i] * a + over[i] * (1 - a) for i in range(3)) + (1.0,)


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(len(a)))
