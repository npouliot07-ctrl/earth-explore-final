"""Screen 2 - Cinematic ecosystem introduction with documentary narration."""

from __future__ import annotations

from direct.gui.DirectGui import DGG, DirectFrame
from panda3d.core import TransparencyAttrib

from ..ui import textures as tx
from ..ui import theme
from ..ui import widgets as w
from .base import Screen


class IntroScreen(Screen):
    name = "intro"
    uses_3d = False

    def __init__(self, app) -> None:
        super().__init__(app)
        self.eco = None
        self.chapter = 0
        self.content = None
        self._auto_task = None

    @property
    def music(self):
        return self.eco.audio.get("music") if self.eco else None

    @property
    def ambient(self):
        return self.eco.audio.get("ambient") if self.eco else None

    # ---------------------------------------------------------- lifecycle
    def enter(self, eco_id: str | None = None, **kwargs) -> None:
        self.eco = self.app.eco_by_id.get(eco_id) or self.app.current_eco
        self.app.current_eco = self.eco
        self.app.set_accent(self.eco.visual.get("accent", theme.ACCENT))
        super().enter()
        self.scene.hide()
        self.app.set_backdrop(self.app.preview_image(self.eco.id), ken_burns=0.08)
        self._build()
        self.events.accept("arrow_right", self.next_chapter)
        self.events.accept("arrow_left", self.prev_chapter)
        self.show_chapter(0, speak=self.app.settings.get("guided_mode", True))

    def exit(self) -> None:
        super().exit()
        self.app.taskMgr.remove("intro-advance")
        self.events.ignoreAll()
        w.destroy_children(self.ui)

    def on_resize(self) -> None:
        self._build()
        self.show_chapter(self.chapter)

    # -------------------------------------------------------------- layout
    def _build(self) -> None:
        w.destroy_children(self.ui)
        a = self.app.getAspectRatio()
        eco = self.eco
        acc = self.app.accent
        # Cinematic grading. Every layer reaches past the window edges (M = margin), so whatever the
        # window's shape no strip of un-darkened photo shows at the sides.
        M = 3.0
        dark = (0.01, 0.015, 0.02)
        fade_tex = tx.horizontal_fade(512, 8, dark, 0.92, 0.0, 1.3)
        DirectFrame(parent=self.ui, frameSize=(-a - M, -a + 0.002, -1 - M, 1 + M), frameColor=(*dark, 0.92),
                    state=DGG.DISABLED).setTransparency(TransparencyAttrib.MAlpha)
        DirectFrame(parent=self.ui, frameSize=(-a, a * 0.3, -1 - M, 1 + M), frameTexture=fade_tex,
                    frameColor=(1, 1, 1, 1), state=DGG.DISABLED).setTransparency(TransparencyAttrib.MAlpha)
        bottom = tx.vertical_gradient(8, 256, (0, 0, 0), dark, 0.0, 0.85)
        DirectFrame(parent=self.ui, frameSize=(-a - M, a + M, -1, -0.35), frameTexture=bottom,
                    frameColor=(1, 1, 1, 1), state=DGG.DISABLED).setTransparency(TransparencyAttrib.MAlpha)
        DirectFrame(parent=self.ui, frameSize=(-a - M, a + M, -1 - M, -0.999), frameColor=(*dark, 0.85),
                    state=DGG.DISABLED).setTransparency(TransparencyAttrib.MAlpha)
        top = tx.vertical_gradient(8, 128, dark, (0, 0, 0), 0.55, 0.0)
        DirectFrame(parent=self.ui, frameSize=(-a - M, a + M, 0.62, 1.0), frameTexture=top,
                    frameColor=(1, 1, 1, 1), state=DGG.DISABLED).setTransparency(TransparencyAttrib.MAlpha)
        vig = DirectFrame(parent=self.ui, frameSize=(-a, a, -1, 1), frameTexture=tx.vignette(), frameColor=(1, 1, 1, 1),
                          state=DGG.DISABLED)
        vig.setTransparency(TransparencyAttrib.MAlpha)

        left = self.ui.attachNewNode("intro-left")
        left.setPos(-a + 0.16, 0, 0)
        self.left = left
        col_w = min(1.3, a * 0.95)                       # width of the text column
        self.col_w = col_w
        w.text(left, f"{eco.region.upper()}   ·   {abs(eco.lat):.1f}°{'S' if eco.lat < 0 else 'N'}  "
                     f"{abs(eco.lon):.1f}°{'W' if eco.lon < 0 else 'E'}",
               (0, 0.62), theme.EYEBROW, theme.TEXT_DIM, "medium", shadow=True)
        w.text(left, eco.name, (0, 0.47), theme.H1 * 1.15, theme.TEXT, "light", shadow=True)
        w.text(left, eco.description, (0, 0.38), theme.BODY * 0.95, theme.TEXT_DIM, "regular",
               wrap=min(1.15, col_w) / (theme.BODY * 0.95), shadow=True)

        # Chapter tabs: a thin progress line over each label, sized to the label (no boxes).
        self.segments = []
        ts = theme.EYEBROW * 0.9
        labels = [f"{i + 1:02d}  {ch['title'].upper()}" for i, ch in enumerate(eco.chapters)]
        widths = [w.text_width(t, ts, "medium") for t in labels]
        gap = max(0.03, min(0.07, (col_w - sum(widths)) / max(1, len(labels) - 1)))
        x = 0.0
        for i, (label_text, lw) in enumerate(zip(labels, widths)):
            b = w.Button(left, "", self.show_chapter, (x + lw / 2, 0.165), lw + 0.03, 0.085, "clear",
                         extra_args=[i, True], radius=0.014)
            track = w.Bar(left, (x, 0.2), lw, 0.0, acc, 0.004)
            label = w.text(left, label_text, (x, 0.145), ts, theme.TEXT_FAINT, "medium", shadow=True)
            track.bg.wrtReparentTo(b)
            label.wrtReparentTo(b)
            self.segments.append((track, label))
            x += lw + gap

        # Narration controls + navigation.
        y = -0.62
        self.prev_btn = w.IconButton(left, "back", self.prev_chapter, (0.0425, y), 0.085, tooltip="Previous chapter")
        self.play_btn = w.IconButton(left, "play", self.toggle_narration, (0.1525, y), 0.085, tooltip="Play / pause narration")
        self.next_btn = w.IconButton(left, "next", self.next_chapter, (0.2625, y), 0.085, tooltip="Next chapter")
        w.IconButton(left, "replay", self.replay, (0.3725, y), 0.085, tooltip="Replay this chapter")
        self.enter_btn = w.Button(left, "Enter environment", self.enter_environment, (0.76, y), 0.6, 0.1,
                                  w.accent_style(acc), icon="headset")
        # Top bar, right: in line with the help and settings buttons.
        w.Button(self.ui, "Skip intro", self.enter_environment, (a - 0.42, 0.9), 0.3, 0.075, "glass",
                 icon="forward", text_scale=theme.SMALL * 0.9)
        w.Button(self.ui, "Globe", lambda: self.app.show_screen("globe", loading="Returning to the globe",
                                                                select=self.eco.id),
                 (a - 0.72, 0.9), 0.24, 0.075, "glass", icon="globe", text_scale=theme.SMALL * 0.9)
        self.mode_hint = w.text(left, "", (0, -0.73), theme.SMALL * 0.85, theme.TEXT_FAINT, "regular", shadow=True)
        self.content_root = left.attachNewNode("chapter")

    # ------------------------------------------------------------ chapters
    def show_chapter(self, i: int, speak: bool = False) -> None:
        eco = self.eco
        i = max(0, min(len(eco.chapters) - 1, i))
        self.chapter = i
        self.app.taskMgr.remove("intro-advance")
        w.destroy_children(self.content_root)
        ch = eco.chapters[i]
        root = self.content_root.attachNewNode("c")
        w.text(root, f"CHAPTER {i + 1:02d}", (0, 0.03), theme.EYEBROW, self.app.accent, "semibold", shadow=True)
        w.text(root, ch["title"], (0, -0.06), theme.H2 * 1.1, theme.TEXT, "light", shadow=True)
        w.text(root, ch["body"], (0, -0.14), theme.BODY, theme.TEXT, "regular", wrap=1.05 / theme.BODY, shadow=True)
        self._chapter_extra(root, ch["title"].lower())
        w.slide_in(root, -0.04, 0.5)
        for k, (bar, label) in enumerate(self.segments):
            bar.set(1.0 if k < i else 0.0)
            label["fg"] = theme.TEXT if k == i else theme.TEXT_FAINT
        self.prev_btn.set_enabled(i > 0)
        self.next_btn.set_enabled(i < len(eco.chapters) - 1)
        guided = self.app.settings.get("guided_mode", True)
        self.mode_hint.setText("Guided mode · chapters advance with the narration" if guided
                               else "Free mode · use the arrows or press → to continue")
        if speak and ch.get("narration"):
            self.app.narrator.say(ch["narration"])
        self._sync_play_icon()

    def _chapter_extra(self, root, kind: str) -> None:
        eco = self.eco
        ref = eco.reference
        y = -0.36
        if kind == "climate":
            x = 0.0
            for label, value in [("AVERAGE", ref.get("avg_temperature", "")), ("RAINFALL", ref.get("rainfall", "")),
                                 ("CLIMATE", ref.get("climate", ""))]:
                x += self._chip(root, label, value, (x, y), 0.3) + 0.025
        elif kind == "biodiversity":
            x = self._chip(root, ref.get("key_species_label", "").upper(), ref.get("key_species_figure", ""), (0, y), 0.38) + 0.08
            for s in eco.species:
                img = tx.circular_image(self.app.species_image(eco.id, s), w.px(0.09), (1, 1, 1, 0.4), 1)
                w.image(root, tx.pil_to_texture(img, "sp"), 0.09, 0.09, (x, y - 0.005))
                x += 0.1
        elif kind == "food web":
            levels = eco.trophic_levels()
            names = ["PRODUCERS", "PRIMARY CONSUMERS", "PREDATORS", "APEX"]
            yy = y + 0.04
            for li, group in enumerate(levels):
                if not group:
                    continue
                w.text(root, names[min(li, 3)], (0, yy - 0.006), theme.EYEBROW * 0.8, theme.TEXT_FAINT, "medium")
                x = 0.34
                for name in group:
                    cw = len(name) * theme.SMALL * 0.55 + 0.07
                    chip = w.panel(root, cw, 0.052, (x + cw / 2, yy), radius=0.026, fill=(1, 1, 1, 0.08),
                                   border=(1, 1, 1, 0.12), highlight=0)
                    w.text(chip, name, (0, -0.009), theme.SMALL * 0.85, theme.TEXT, "regular", "center")
                    x += cw + 0.02
                yy -= 0.068
        elif kind == "relationships":
            yy = y + 0.04
            for s in eco.species:
                if s.diet:
                    prey = ", ".join(eco.species_by_id(p).name for p in s.diet)
                    w.text(root, f"{s.name}", (0, yy), theme.SMALL, self.app.accent, "semibold", shadow=True)
                    w.text(root, f"hunts  {prey}", (0.32, yy), theme.SMALL, theme.TEXT, "regular", shadow=True)
                    yy -= 0.06
        elif kind == "location":
            x = self._chip(root, "COORDINATES", f"{eco.lat:.1f}°, {eco.lon:.1f}°", (0, y), 0.3) + 0.025
            self._chip(root, "EXTENT", ref.get("area", ""), (x, y), 0.4)

    def _chip(self, root, label, value, pos, width):
        """A small fact card. It widens to fit short values on one line and grows taller for long ones."""
        vs = theme.SMALL
        width = max(width, min(0.62, w.text_width(value, vs) + 0.06), w.text_width(label, theme.EYEBROW * 0.8, "medium") + 0.06)
        probe = w.text(root, value, (0, 0), vs, theme.TEXT, "regular", wrap=(width - 0.05) / vs)
        rows = max(1, probe.textNode.getNumRows())
        probe.destroy()
        h = 0.095 + rows * vs * 1.15
        top = pos[1] + 0.06
        p = w.panel(root, width, h, (pos[0] + width / 2, top - h / 2), radius=0.022, fill=theme.SURFACE,
                    border=(1, 1, 1, 0.12), highlight=0)
        w.text(p, label, (-width / 2 + 0.025, h / 2 - 0.04), theme.EYEBROW * 0.8, theme.TEXT_DIM, "medium")
        w.text(p, value, (-width / 2 + 0.025, h / 2 - 0.095), vs, theme.TEXT, "regular", wrap=(width - 0.05) / vs)
        return width

    # -------------------------------------------------------------- actions
    def next_chapter(self) -> None:
        if self.chapter < len(self.eco.chapters) - 1:
            self.show_chapter(self.chapter + 1, speak=self.app.settings.get("guided_mode", True)
                              or self.app.narrator.speaking)

    def prev_chapter(self) -> None:
        if self.chapter > 0:
            self.show_chapter(self.chapter - 1, speak=self.app.narrator.speaking)

    def toggle_narration(self) -> None:
        n = self.app.narrator
        if n.speaking:
            n.toggle_pause()
        else:
            n.say(self.eco.chapters[self.chapter]["narration"], force=True)
        self._sync_play_icon()

    def replay(self) -> None:
        self.app.narrator.say(self.eco.chapters[self.chapter]["narration"], force=True)
        self._sync_play_icon()

    def _sync_play_icon(self) -> None:
        n = self.app.narrator
        if self.play_btn is None or self.play_btn.isEmpty():
            return
        self.play_btn.set_icon("pause" if (n.speaking and not n.paused) else "play")

    def enter_environment(self) -> None:
        self.app.narrator.stop()
        self.app.show_screen("environment", loading=f"Building the {self.eco.name}", eco_id=self.eco.id)

    def on_narration(self, event: str, line) -> None:
        self._sync_play_icon()
        if event != "end" or line is None or not self.active:
            return
        if line.id != self.eco.chapters[self.chapter].get("narration"):
            return
        if self.app.settings.get("guided_mode", True):
            if self.chapter < len(self.eco.chapters) - 1:
                self.app.later(1.2, lambda: self.show_chapter(self.chapter + 1, speak=True),
                                               "intro-advance")
            else:
                self.app.toast("Introduction complete - enter the environment when you're ready", 3.5)

    def update(self, dt: float) -> None:
        n = self.app.narrator
        if n.current is not None and n.current.id == self.eco.chapters[self.chapter].get("narration"):
            self.segments[self.chapter][0].set(n.progress())

    # --------------------------------------------------------------- input
    def on_key(self, key: str) -> bool:
        if key in ("arrow_right", "d"):
            self.next_chapter()
            return True
        if key in ("\r", "\n"):
            self.enter_environment()
            return True
        if key == " ":
            self.toggle_narration()
            return True
        return False

    def on_escape(self) -> bool:
        self.enter_environment()
        return True

    def help_lines(self):
        return [("→  /  click arrows", "Next chapter"), ("Space", "Play / pause narration"),
                ("Enter / Esc", "Skip to the 3D environment")]
