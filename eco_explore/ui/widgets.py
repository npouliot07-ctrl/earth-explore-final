"""Reusable glass UI widgets built on DirectGUI.

Every widget is created through these helpers so the whole application shares
one visual language (glass panels, Inter typography, restrained hover states).
"""

from __future__ import annotations

from typing import Callable, Sequence

from direct.gui.DirectGui import DGG, DirectButton, DirectFrame, DirectSlider, OnscreenText
from direct.interval.IntervalGlobal import LerpColorScaleInterval, LerpFunc, Sequence as Seq, Func
from panda3d.core import TextNode, TransparencyAttrib

from . import textures as tx
from . import theme

def px(units: float) -> int:
    """aspect2d units -> physical pixels for the current window."""
    import builtins
    base = builtins.base
    h = base.win.getYSize() if base.win else 900
    return max(2, int(round(units * h / 2)))


ALIGN = {"left": TextNode.ALeft, "center": TextNode.ACenter, "right": TextNode.ARight}


def destroy_node(np_) -> None:
    """Remove a node *and* release the DirectGUI widgets under it.

    DirectGUI keeps every widget in a global registry until ``destroy()`` is called, so removing a panel
    with ``removeNode()`` alone leaks all its buttons, sliders and frames (and their textures)."""
    if np_ is None or np_.isEmpty():
        return
    from direct.gui.DirectGuiBase import DirectGuiWidget
    registry = DirectGuiWidget.guiDict
    for item in [np_] + list(np_.findAllMatches("**/+PGItem")):
        gui = registry.get(item.getName().rsplit("-", 1)[-1])
        if gui is not None:
            try:
                gui.destroy()
            except Exception:
                pass
    if not np_.isEmpty():
        np_.removeNode()


def destroy_children(np_) -> None:
    for child in np_.getChildren():
        destroy_node(child)


def text(parent, value: str, pos=(0, 0), scale=theme.BODY, color=theme.TEXT, font="regular",
         align="left", wrap: float | None = None, shadow: bool = False, fit: float | None = None) -> OnscreenText:
    """``wrap`` is a line width in ems; ``fit`` is a box width in aspect2d units the text must stay inside:
    a single line that is too wide is set smaller (never below the legibility floor), and only then
    wrapped onto more lines - it never runs past the box."""
    if fit is not None and wrap is None:
        scale = fit_scale(value, scale, fit, font)
        if text_width(value, scale, font) > fit:
            wrap = fit / scale
    elif fit is not None and wrap is not None:
        wrap = min(wrap, fit / max(scale, theme.MIN_TEXT))
    if scale < theme.MIN_TEXT:
        # Never smaller than the legibility floor; keep the wrapped width the caller asked for.
        if wrap:
            wrap = wrap * scale / theme.MIN_TEXT
        scale = theme.MIN_TEXT
    t = OnscreenText(text=value, parent=parent, pos=pos, scale=scale, fg=color, font=theme.font(font),
                     align=ALIGN[align], wordwrap=wrap, mayChange=True,
                     shadow=(0, 0, 0, 0.45) if shadow else None)
    t.setTransparency(TransparencyAttrib.MAlpha)
    return t


def fit_scale(value: str, scale: float, width: float, font="regular") -> float:
    """The text scale at which one line of ``value`` fits ``width`` (never above ``scale``, never below the
    legibility floor)."""
    need = text_width(value, scale, font)
    return scale if need <= width else max(theme.MIN_TEXT, scale * width / need)


def text_width(value: str, scale=theme.BODY, font="regular") -> float:
    """Width of a single line of text in aspect2d units (for laying out tabs, chips and buttons)."""
    from panda3d.core import TextNode as _TN
    tn = _TN("measure")
    tn.setFont(theme.font(font))
    return tn.calcWidth(value) * max(scale, theme.MIN_TEXT)


def panel(parent, w: float, h: float, pos=(0, 0), radius: float = 0.03, fill=theme.GLASS,
          border=theme.GLASS_BORDER, anchor="center", highlight=0.07, gradient=0.05) -> DirectFrame:
    """Glass panel. ``anchor`` decides what ``pos`` refers to (centre or top-left)."""
    tex = tx.glass_panel(px(w), px(h), px(radius), tuple(fill), tuple(border) if border else None,
                         highlight, gradient)
    if anchor == "topleft":
        frame = (0, w, -h, 0)
    elif anchor == "topright":
        frame = (-w, 0, -h, 0)
    else:
        frame = (-w / 2, w / 2, -h / 2, h / 2)
    f = DirectFrame(parent=parent, frameSize=frame, frameTexture=tex, frameColor=(1, 1, 1, 1),
                    pos=(pos[0], 0, pos[1]), state=DGG.NORMAL)
    f.setTransparency(TransparencyAttrib.MAlpha)
    return f


def image(parent, tex, w: float, h: float, pos=(0, 0)) -> DirectFrame:
    # Pictures are decoration: DISABLED so a click on them reaches the button or panel underneath
    # (an active frame would silently swallow it).
    f = DirectFrame(parent=parent, frameSize=(-w / 2, w / 2, -h / 2, h / 2), frameTexture=tex,
                    frameColor=(1, 1, 1, 1), pos=(pos[0], 0, pos[1]), state=DGG.DISABLED)
    f.setTransparency(TransparencyAttrib.MAlpha)
    return f


def _over(base, colour, t):
    """Opaque blend of ``colour`` into a surface colour (solid tinted fills)."""
    return tuple(base[i] * (1 - t) + colour[i] * t for i in range(3)) + (1.0,)


_NONE = (1, 1, 1, 0.0)
STYLES = {
    #            fill                   hover                  border
    # Secondary: solid dark grey, white text.
    "glass":   (theme.SURFACE_RAISED, theme.SURFACE_HOVER, theme.BORDER_STRONG),
    # Primary: solid white, black text.
    "primary": (theme.WHITE,          theme.WHITE_HOVER,   _NONE),
    "solid":   (theme.WHITE,          theme.WHITE_HOVER,   _NONE),
    # Rows inside panels: the panel's own surface, lifting to grey on hover.
    "ghost":   (theme.SURFACE,        theme.SURFACE_HOVER, _NONE),
    # Invisible until hovered: for tabs and links that sit directly on a photo.
    "clear":   ((0.0, 0.0, 0.0, 0.0),  (1.0, 1.0, 1.0, 0.07), _NONE),
    "segment": (theme.SURFACE_RAISED, theme.SURFACE_HOVER, _NONE),
    # Destructive actions are told apart by their label and a stronger outline, not by colour.
    "danger":  (theme.SURFACE_RAISED, theme.SURFACE_HOVER, (1, 1, 1, 0.34)),
}


def accent_style(accent=None) -> tuple:
    """Selected / primary state: solid white with black text (monochrome - any accent is ignored)."""
    return STYLES["primary"]


def _ink_for(fill) -> tuple:
    """Black text and icons on light fills, white on dark ones."""
    return theme.INK if theme.luminance(fill) > 0.55 else theme.TEXT


class Button(DirectButton):
    """Glass pill/rounded button with optional icon."""

    def __init__(self, parent, label: str, command: Callable | None = None, pos=(0, 0), w: float = 0.36,
                 h: float = 0.085, style="glass", icon: str | None = None, text_scale=theme.SMALL,
                 font="medium", radius: float | None = None, extra_args: Sequence = (), uppercase=True,
                 text_color=None, align="center", tooltip: str | None = None):
        if isinstance(style, str):
            fill, hover, border = STYLES[style]
        else:
            fill, hover, border = style
        r = h / 2 if radius is None else radius
        clear = fill[3] == 0.0              # "clear" style: only a faint wash on hover, over photos
        P = lambda c: tx.glass_panel(px(w), px(h), px(r), c, border if border[3] > 0 else None, 0.0, 0.02,
                                     translucent=clear)
        disabled = (fill[0], fill[1], fill[2], fill[3] * 0.4)            # flattened to a dimmed solid
        pressed = (tuple(min(1.0, c + 0.05) for c in hover[:3]) + (1.0,)) if not clear else hover
        label_text = label.upper() if uppercase else label
        text_scale = max(text_scale, theme.MIN_TEXT)
        icon_size = h * 0.42
        if label_text:          # the label (and its icon) always stays inside the button
            text_scale = fit_scale(label_text, text_scale, w - h * 0.8 - (icon_size * 1.4 if icon else 0), font)
        self._font = font
        fg = text_color or _ink_for(fill)
        self._fixed_fg = text_color is not None
        tx_off = 0.0
        if icon and label_text:
            tx_off = icon_size * 0.55
        text_x = tx_off if align == "center" else (-w / 2 + h * 0.45 + (icon_size * 1.4 if icon else 0))
        super().__init__(parent=parent, text=label_text, text_font=theme.font(font), text_scale=text_scale,
                         text_fg=fg, text_pos=(text_x, -text_scale * 0.35),
                         text_align=TextNode.ACenter if align == "center" else TextNode.ALeft,
                         frameSize=(-w / 2, w / 2, -h / 2, h / 2),
                         frameTexture=(P(fill), P(pressed), P(hover), P(disabled)),
                         frameColor=(1, 1, 1, 1), relief=DGG.FLAT, pos=(pos[0], 0, pos[1]),
                         command=self._clicked, extraArgs=[],
                         clickSound=None, rolloverSound=None, pressEffect=1)
        self.initialiseoptions(Button)
        self.setTransparency(TransparencyAttrib.MAlpha)
        self._cb = command
        self._args = list(extra_args)
        self.icon_np = None
        self.w, self.h = w, h
        self._fill = fill
        if icon:
            self.set_icon(icon, label_text, text_scale, align)
        self.tooltip = tooltip

    def restyle(self, fill, hover, border) -> None:
        """Change the surface (e.g. selected / unselected) and keep text and icon legible on it."""
        w, h = self.w, self.h
        P = lambda c: tx.glass_panel(px(w), px(h), px(h / 2), c, border if border[3] > 0 else None, 0, 0)
        self["frameTexture"] = (P(fill), P(hover), P(hover), P(fill))
        self._fill = fill
        if not self._fixed_fg:
            self["text_fg"] = _ink_for(fill)
        self._tint_icon()

    def _tint_icon(self) -> None:
        if self.icon_np is not None:
            ink = _ink_for(self._fill)
            self.icon_np.setColorScale(ink[0], ink[1], ink[2], 1)

    def set_icon(self, name: str, label_text: str = "", text_scale=theme.SMALL, align="center"):
        if self.icon_np is not None:
            self.icon_np.destroy()
        size = self.h * 0.42
        if not label_text:
            x = 0.0
        elif align == "center":
            est = text_width(label_text, text_scale, getattr(self, "_font", "medium"))
            x = -est / 2 - size * 0.35
        else:
            x = -self.w / 2 + self.h * 0.45 + size * 0.5
        self.icon_np = DirectFrame(parent=self, frameSize=(-size / 2, size / 2, -size / 2, size / 2),
                                   frameTexture=tx.icon(name, px(size) + 4), frameColor=(1, 1, 1, 1),
                                   pos=(x, 0, 0), state=DGG.DISABLED)
        self.icon_np.setTransparency(TransparencyAttrib.MAlpha)
        self._tint_icon()

    def _clicked(self):
        if self._cb:
            self._cb(*self._args)

    def set_label(self, value: str):
        self["text"] = value

    def set_enabled(self, enabled: bool):
        self["state"] = DGG.NORMAL if enabled else DGG.DISABLED
        self.setColorScale(1, 1, 1, 1 if enabled else 0.45)


class IconButton(Button):
    def __init__(self, parent, icon: str, command=None, pos=(0, 0), size: float = 0.085, style="glass",
                 extra_args=(), tooltip=None):
        super().__init__(parent, "", command, pos, size, size, style, icon=icon, extra_args=extra_args,
                         tooltip=tooltip)
        # DirectGUI only finishes setting a widget up (frame, click region...) in the initialiseoptions call
        # of the *most derived* class. Without this the button is drawn but has no clickable area.
        self.initialiseoptions(IconButton)
        self.icon_name = icon


class Slider:
    """Labelled slider with a value read-out."""

    def __init__(self, parent, label: str, pos, width: float, rng: tuple[float, float], value: float,
                 command: Callable[[float], None], fmt: Callable[[float], str] = lambda v: f"{v:.0f}",
                 accent=theme.ACCENT, step: float | None = None):
        self.fmt = fmt
        self.command = command
        self.step = step
        x, y = pos
        self.label = text(parent, label.upper(), (x, y + 0.03), theme.EYEBROW, theme.TEXT_DIM, "medium")
        self.value_text = text(parent, fmt(value), (x + width, y + 0.03), theme.SMALL, theme.TEXT, "semibold", "right")
        track_h = 0.012
        track = tx.pill(px(width), max(2, px(track_h)), (1, 1, 1, 0.14), (1, 1, 1, 0.0))
        thumb = tx.circle(px(0.034), theme.WHITE, border=theme.INK, border_px=2)
        self.slider = DirectSlider(parent=parent, range=rng, value=value, pageSize=(rng[1] - rng[0]) / 20,
                                   pos=(x + width / 2, 0, y - 0.012), frameSize=(-width / 2, width / 2, -0.02, 0.02),
                                   frameTexture=track, frameColor=(1, 1, 1, 1),
                                   thumb_frameTexture=thumb, thumb_frameColor=(1, 1, 1, 1),
                                   thumb_frameSize=(-0.017, 0.017, -0.017, 0.017), thumb_relief=DGG.FLAT,
                                   command=self._changed)
        self.slider.setTransparency(TransparencyAttrib.MAlpha)
        self.slider.thumb.setTransparency(TransparencyAttrib.MAlpha)
        self.slider["frameSize"] = (-width / 2, width / 2, -track_h / 2, track_h / 2)
        self._last = float(value)

    @property
    def value(self) -> float:
        v = float(self.slider["value"])
        if self.step:
            v = round(v / self.step) * self.step
        return v

    def set(self, v: float, notify: bool = False) -> None:
        """Set the value programmatically.

        DirectSlider reports changes asynchronously (on the next frame), so the
        last value is remembered: the deferred callback then sees no change and
        does not re-apply it. With ``notify`` the command runs immediately.
        """
        self._last = float(v)
        self.slider["value"] = v
        self.value_text.setText(self.fmt(v))
        if notify and self.command:
            self.command(self.value)

    def _changed(self):
        v = self.value
        self.value_text.setText(self.fmt(v))
        if abs(v - getattr(self, "_last", float("nan"))) < 1e-9:
            return
        self._last = v
        if self.command:
            self.command(v)

    def destroy(self):
        self.slider.destroy()
        self.label.destroy()
        self.value_text.destroy()


class Toggle:
    """Pill switch with a label."""

    def __init__(self, parent, label: str, pos, value: bool, command: Callable[[bool], None], width=0.62,
                 accent=theme.ACCENT):
        self.value = bool(value)
        self.command = command
        self.accent = accent
        x, y = pos
        self.w, self.h = 0.075, 0.04
        scale = theme.SMALL
        self.label = text(parent, label, (x, y - 0.012), scale, theme.TEXT, "regular")
        room = width - self.w - 0.025
        lw = self.label.textNode.getWidth() * scale
        if lw > room:
            # Shrink a little to fit; if it still does not fit, push the switch right rather than overlap.
            scale = max(theme.SMALL * 0.85, scale * room / lw)
            self.label.setScale(scale)
            width = max(width, self.label.textNode.getWidth() * scale + self.w + 0.025)
        # On: white track, black knob. Off: grey track, grey knob.
        self.on_tex = tx.pill(px(self.w), px(self.h), theme.WHITE, (1, 1, 1, 0.0))
        self.off_tex = tx.pill(px(self.w), px(self.h), theme.SURFACE_HOVER, theme.BORDER_STRONG)
        self.knob_tex = tx.circle(px(self.h * 0.78), (0.97, 0.97, 0.97, 1))
        self.button = DirectButton(parent=parent, frameSize=(-self.w / 2, self.w / 2, -self.h / 2, self.h / 2),
                                   frameTexture=self.on_tex if self.value else self.off_tex, frameColor=(1, 1, 1, 1),
                                   relief=DGG.FLAT, pos=(x + width - self.w / 2, 0, y), command=self.toggle,
                                   clickSound=None, rolloverSound=None)
        self.button.setTransparency(TransparencyAttrib.MAlpha)
        k = self.h * 0.39
        self.knob = DirectFrame(parent=self.button, frameSize=(-k, k, -k, k), frameTexture=self.knob_tex,
                                frameColor=(1, 1, 1, 1), state=DGG.DISABLED)
        self.knob.setTransparency(TransparencyAttrib.MAlpha)
        self._place_knob()

    def _place_knob(self):
        off = self.w / 2 - self.h / 2
        self.knob.setX(off if self.value else -off)
        self.button["frameTexture"] = self.on_tex if self.value else self.off_tex
        k = theme.INK if self.value else theme.TEXT_DIM
        self.knob.setColorScale(k[0], k[1], k[2], 1)

    def toggle(self):
        self.set(not self.value, notify=True)

    def set(self, value: bool, notify=False):
        self.value = bool(value)
        self._place_knob()
        if notify and self.command:
            self.command(self.value)

    def destroy(self):
        self.button.destroy()
        self.label.destroy()


class Segmented:
    """Segmented control (e.g. 1x / 2x / 4x)."""

    def __init__(self, parent, options: Sequence[str], pos, command: Callable[[int], None], seg_w=0.11,
                 h=0.07, selected=0, accent=theme.ACCENT):
        self.command = command
        self.buttons: list[Button] = []
        total = seg_w * len(options)
        self.bg = panel(parent, total + 0.012, h + 0.012, pos, radius=(h + 0.012) / 2, fill=theme.SURFACE_RAISED,
                        border=theme.BORDER, highlight=0)
        x0 = pos[0] - total / 2 + seg_w / 2
        self.sel_style = accent_style(accent)
        for i, opt in enumerate(options):
            b = Button(parent, opt, self._pick, (x0 + i * seg_w, pos[1]), seg_w - 0.006, h, "segment",
                       extra_args=[i], uppercase=False, text_scale=theme.SMALL)
            self.buttons.append(b)
        self.selected = -1
        self.select(selected, notify=False)

    def _pick(self, i):
        self.select(i, notify=True)

    def select(self, i, notify=False):
        if i == self.selected:
            return
        self.selected = i
        for k, b in enumerate(self.buttons):
            b.setColorScale(1, 1, 1, 1)
            fill, hover, border = self.sel_style if k == i else STYLES["segment"]
            b.restyle(fill, hover, border)
        if notify and self.command:
            self.command(i)

    def destroy(self):
        for b in self.buttons:
            b.destroy()
        self.bg.destroy()


class DotMeter:
    def __init__(self, parent, pos, value: int, total: int = 7, accent=theme.ACCENT, gap=0.026):
        self.dots = []
        on = tx.circle(24, theme.WHITE, glow=0.0)
        off = tx.circle(24, theme.SURFACE_HOVER)
        for i in range(total):
            d = DirectFrame(parent=parent, frameSize=(-0.008, 0.008, -0.008, 0.008), frameTexture=on if i < value else off,
                            frameColor=(1, 1, 1, 1), pos=(pos[0] + i * gap, 0, pos[1]))
            d.setTransparency(TransparencyAttrib.MAlpha)
            self.dots.append(d)


class Bar:
    """Thin horizontal progress bar (energy etc.)."""

    def __init__(self, parent, pos, width: float, value: float = 0.5, color=theme.ACCENT, height: float = 0.012):
        self.width = width
        self.bg = DirectFrame(parent=parent, frameSize=(0, width, -height / 2, height / 2),
                              frameTexture=tx.pill(px(width), max(2, px(height)), (1, 1, 1, 0.12), (1, 1, 1, 0)),
                              frameColor=(1, 1, 1, 1), pos=(pos[0], 0, pos[1]), state=DGG.DISABLED)
        self.bg.setTransparency(TransparencyAttrib.MAlpha)
        self.fg = DirectFrame(parent=self.bg, frameSize=(0, width, -height / 2, height / 2),
                              frameColor=(color[0], color[1], color[2], 1.0), state=DGG.DISABLED)
        self.fg.setTransparency(TransparencyAttrib.MAlpha)
        self.set(value)

    def set(self, value: float, color=None):
        v = max(0.001, min(1.0, value))
        self.fg.setSx(v)
        if color:
            self.fg["frameColor"] = (color[0], color[1], color[2], 0.9)


# --------------------------------------------------------------- animation
def fade_in(np_, duration=0.35, delay=0.0):
    np_.setColorScale(1, 1, 1, 0)
    np_.show()
    seq = Seq()
    if delay:
        from direct.interval.IntervalGlobal import Wait
        seq.append(Wait(delay))
    seq.append(LerpColorScaleInterval(np_, duration, (1, 1, 1, 1), (1, 1, 1, 0), blendType="easeOut"))
    seq.start()
    return seq


def fade_out(np_, duration=0.25, then: Callable | None = None, hide=True):
    seq = Seq(LerpColorScaleInterval(np_, duration, (1, 1, 1, 0), blendType="easeIn"))
    if hide:
        seq.append(Func(np_.hide))
    if then:
        seq.append(Func(then))
    seq.start()
    return seq


def slide_in(np_, dx=0.08, duration=0.45, delay=0.0):
    x = np_.getX()
    np_.setX(x + dx)
    fade_in(np_, duration, delay)

    def upd(t):
        np_.setX(x + dx * (1 - t))
    from direct.interval.IntervalGlobal import Wait
    s = Seq(Wait(delay), LerpFunc(upd, duration=duration, fromData=0, toData=1, blendType="easeOut"))
    s.start()
    return s
