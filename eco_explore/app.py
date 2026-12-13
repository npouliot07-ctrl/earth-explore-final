"""EARTH EXPLORE application shell.

Owns the window, the shared services (ecosystem registry, audio, narrator,
settings), the global HUD (logo, settings, help, toasts) and the
screen manager with cinematic fade transitions.
"""

from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

from panda3d.core import (
    AntialiasAttrib, Camera, CardMaker, Filename, NodePath, OrthographicLens, TextNode,
    TextureStage, TransparencyAttrib, WindowProperties, loadPrcFileData,
)

from . import config
from .config import APP_TITLE, IMAGES, load_settings, save_settings


def configure_panda(width: int = 1600, height: int = 900, fullscreen: bool = False, offscreen: bool = False,
                    vsync: bool = True, msaa: int = 4) -> None:
    prc = f"""
window-title {APP_TITLE}
win-size {width} {height}
fullscreen {'#t' if fullscreen else '#f'}
framebuffer-multisample {1 if msaa else 0}
multisamples {msaa}
sync-video {'#t' if vsync else '#f'}
textures-power-2 none
texture-anisotropic-degree {2 if not msaa else 8}
text-minfilter linear_mipmap_linear
text-magfilter linear
audio-library-name p3openal_audio
notify-level-glxdisplay error
notify-level-device error
default-directnotify-level warning
"""
    if offscreen:
        prc += "window-type offscreen\n"
    loadPrcFileData("eco-explore", prc)


from direct.showbase.ShowBase import ShowBase  # noqa: E402  (must follow PRC configuration)
from direct.gui.DirectGui import DGG, DirectFrame  # noqa: E402
from direct.interval.IntervalGlobal import Func, LerpFunc, Sequence, Wait  # noqa: E402

from .audio.audio_manager import AudioSystem  # noqa: E402
from .audio.narrator import Narrator  # noqa: E402
from .data.registry import load_ecosystems  # noqa: E402
from .ui import textures as tx  # noqa: E402
from .ui import theme  # noqa: E402
from .ui import widgets as w  # noqa: E402


class EcoExploreApp(ShowBase):
    def __init__(self, start_screen: str = "globe", lite: bool = False, classic_renderer: bool = False,
                 splash: bool = False) -> None:
        ShowBase.__init__(self)
        self.lite = lite
        self._fit_window_to_screen()
        from .world import render_pipeline
        self.renderer = render_pipeline.choose(self.win, force_classic=classic_renderer)
        from .world import lod
        lod.LOD_SCALE = 0.6 if lite else 1.0
        self.disableMouse()
        self.setBackgroundColor(*theme.BG)
        self.render.setAntialias(AntialiasAttrib.MAuto)
        self.settings = load_settings()
        # Older versions implemented "mute" by saving master volume 0, which then kept the app silent on
        # every later launch. Mute is temporary now; undo a stuck 0 once and say so.
        self._volume_restored = False
        if float(self.settings.get("master_volume", 0.9)) < 0.05:
            self.settings["master_volume"] = 0.9
            self._volume_restored = True
        self.ecosystems = load_ecosystems()
        if not self.ecosystems:
            raise SystemExit("No ecosystem definitions found in assets/data/ecosystems")
        self.eco_by_id = {e.id: e for e in self.ecosystems}
        self.current_eco = self.ecosystems[0]
        self.accent = theme.ACCENT

        self.audio = AudioSystem(self, self.settings)
        # Buttons are silent by design: no hover or click sounds. Sound is kept for the two moments that
        # mean something - choosing a place or an animal ("select") and travelling between screens.
        self.narrator = Narrator(self, self.audio, self.settings)
        for eco in self.ecosystems:
            self.narrator.register_ecosystem(eco)

        self._setup_backdrop()
        self.screen_ui = self.aspect2d.attachNewNode("screens")
        self.hud = self.aspect2d.attachNewNode("hud")
        self.overlay = self.aspect2d.attachNewNode("overlay")
        self._build_hud()
        if self._volume_restored:
            self.later(2.5, lambda: self.toast("Master volume was 0% - restored to 90%  ·  M mutes"),
                                       "volume-restored")
        self._build_fade()

        self.screens: dict = {}
        self.screen = None
        self.transitioning = False
        self.async_loading = False      # set only while a screen is entered behind the loading cover
        self.sim = None                 # live Simulation shared by environment & lab
        self._mouse_last = None
        self._image_cache: dict = {}
        self.splash = None              # the "wear headphones" card, while it is on screen

        self.accept("wheel_up", self._wheel, [1])
        self.accept("wheel_down", self._wheel, [-1])
        for b in (1, 2, 3):
            self.accept(f"mouse{b}", self._mouse, [b, True])
            self.accept(f"mouse{b}-up", self._mouse, [b, False])
        self.accept("escape", self._escape)
        self.accept("f1", self.toggle_help)
        self.accept("window-event", self._window_event)
        self.buttonThrowers[0].node().setKeystrokeEvent("keystroke")
        self.accept("keystroke", self._keystroke)
        self.taskMgr.add(self._update, "app-update")

        self.show_screen(start_screen, instant=True)
        if splash:
            self._show_splash()

    # ------------------------------------------------------------ backdrop
    def _fit_window_to_screen(self) -> None:
        """Shrink the window if it is bigger than the display (e.g. 1600x900 on a 1470x956 MacBook Air):
        an oversized window gets clipped or squeezed by the OS and the layout ends up off-screen."""
        try:
            from panda3d.core import WindowProperties
            props = self.win.getProperties()
            if props.getFullscreen():
                return
            dw, dh = self.pipe.getDisplayWidth(), self.pipe.getDisplayHeight()
            ww, wh = props.getXSize(), props.getYSize()
            if dw <= 0 or dh <= 0 or ww <= 0 or wh <= 0:
                return
            max_w, max_h = int(dw * 0.94), int((dh - 80) * 0.94)      # leave room for menu bar / dock
            if ww <= max_w and wh <= max_h:
                return
            k = min(max_w / ww, max_h / wh)
            wp = WindowProperties()
            wp.setSize(int(ww * k), int(wh * k))
            wp.setOrigin(max(0, (dw - int(ww * k)) // 2), max(30, (dh - int(wh * k)) // 2))
            self.win.requestProperties(wp)
            print(f"[eco-explore] window {ww}x{wh} is larger than the screen; using {int(ww * k)}x{int(wh * k)}")
        except Exception:
            pass

    def _setup_backdrop(self) -> None:
        """A 2D layer drawn *behind* the 3D scene (studio backdrop, photos)."""
        self.bg_root = NodePath("backdrop")
        cam = Camera("backdrop-cam")
        lens = OrthographicLens()
        lens.setFilmSize(2, 2)
        lens.setNearFar(-10, 10)
        cam.setLens(lens)
        cam_np = self.bg_root.attachNewNode(cam)
        dr = self.win.makeDisplayRegion()
        dr.setSort(-20)
        dr.setCamera(cam_np)
        self.bg_region = dr
        cm = CardMaker("backdrop-card")
        cm.setFrame(-1, 1, -1, 1)
        self.bg_card = self.bg_root.attachNewNode(cm.generate())
        self.bg_card.setPos(0, 5, 0)
        self.bg_card.setDepthWrite(False)
        self.bg_card.setDepthTest(False)
        self.bg_card.setLightOff()
        self.bg_image = None
        self._ken_burns = 0.0
        self._ken_t = 0.0

    def set_backdrop(self, image, ken_burns: float = 0.0) -> None:
        """Set a PIL image (cover-fitted) as the backdrop, or None to hide."""
        if image is None:
            self.bg_card.hide()
            return
        tex = tx.pil_to_texture(image.convert("RGB"), "backdrop", mipmap=True)
        self.bg_card.setTexture(tex, 1)
        self.bg_image = image
        self._ken_burns = ken_burns
        self._ken_t = 0.0
        self._fit_backdrop()
        self.bg_card.show()

    def _fit_backdrop(self, zoom: float = 1.0) -> None:
        if self.bg_image is None:
            return
        win_aspect = self.getAspectRatio()
        img_aspect = self.bg_image.width / self.bg_image.height
        sx, sy = 1.0, 1.0
        if win_aspect > img_aspect:
            sy = img_aspect / win_aspect
        else:
            sx = win_aspect / img_aspect
        sx /= zoom
        sy /= zoom
        self.bg_card.setTexScale(self.bg_card.findTextureStage("*") or self._default_stage(), sx, sy)
        self.bg_card.setTexOffset(self.bg_card.findTextureStage("*") or self._default_stage(), (1 - sx) / 2, (1 - sy) / 2)

    @staticmethod
    def _default_stage():
        from panda3d.core import TextureStage
        return TextureStage.getDefault()

    # ------------------------------------------------------------------ HUD
    def _build_hud(self) -> None:
        tl = self.a2dTopLeft
        self.logo_root = tl.attachNewNode("logo")
        self.logo_root.reparentTo(self.hud)
        self.logo_root.setPos(self.a2dTopLeft.getPos())
        logo_icon = w.image(self.logo_root, tx.icon("globe", 40, (0.9, 0.92, 0.95, 0.9)), 0.05, 0.05, (0.1, -0.085))
        self.logo_text = w.text(self.logo_root, "E A R T H   E X P L O R E", (0.145, -0.095), 0.03, theme.TEXT, "medium")

        self.hud_right = self.hud.attachNewNode("hud-right")
        self.settings_btn = w.IconButton(self.hud_right, "settings", self.toggle_settings, (0, 0), 0.075)
        self.help_btn = w.IconButton(self.hud_right, "help", self.toggle_help, (-0.095, 0), 0.075)

        # Narration plays as audio only: there are no on-screen subtitles (removed December 2026).
        self.narrator.listeners.append(self._on_narration)

        # Toast (centre top).
        self.toast_root = self.aspect2d.attachNewNode("toast")
        self.toast_root.setPos(0, 0, 0.935)     # top strip, between the logo and the corner buttons
        self._toast_seq = None

        self.settings_panel = None
        self.help_panel = None
        self._layout_hud()

    def _layout_hud(self) -> None:
        a = self.getAspectRatio()
        self.logo_root.setPos(-a, 0, 1)
        self.hud_right.setPos(a - 0.1, 0, 0.9)

    def later(self, delay: float, fn, name: str) -> None:
        """Run ``fn()`` once after ``delay`` seconds.

        Use this instead of ``taskMgr.doMethodLater(delay, lambda t: fn(), ...)``: a task's return
        value decides whether it runs again, and Panda3D reads ``True`` (what ``narrator.say`` returns)
        as "continue", so a delayed ``say`` restarted its line every frame and the narrator was never
        heard. This wrapper always finishes the task."""
        from direct.task import Task as _Task

        def _once(task):
            fn()
            return _Task.done
        self.taskMgr.remove(name)
        self.taskMgr.doMethodLater(delay, _once, name)

    def _window_event(self, window) -> None:
        # Accepting "window-event" here *replaces* ShowBase's own handler, which is what rescales the 2D
        # layer (aspect2d) and the 3D lens when the window changes shape. Without it, a window that macOS
        # resized (to fit the screen, maximise, full screen) kept the old proportions: overlays stopped
        # short of the window edges and the 3D view was stretched.
        ShowBase.windowEvent(self, window)
        if window is not None and window != self.win:
            return
        aspect = round(self.getAspectRatio(), 3)
        if aspect == getattr(self, "_last_aspect", None):
            return
        self._last_aspect = aspect
        self._layout_hud()
        self._fit_backdrop()
        if self.screen is not None and self.screen.active:
            try:
                self.screen.on_resize()
            except Exception:
                traceback.print_exc()

    # --------------------------------------------------------- narration
    def _on_narration(self, event: str, line) -> None:
        # Only the screen that is showing reacts (a screen being left has already torn its widgets down).
        if self.screen is not None and getattr(self.screen, "active", False) and hasattr(self.screen, "on_narration"):
            self.screen.on_narration(event, line)

    # --------------------------------------------------------------- toast
    def toast(self, message: str, seconds: float = 2.6) -> None:
        w.destroy_children(self.toast_root)
        width = max(0.4, len(message) * theme.SMALL * 0.56 + 0.12)
        p = w.panel(self.toast_root, width, 0.075, (0, 0), radius=0.0375, fill=theme.SURFACE)
        p["state"] = DGG.DISABLED              # notifications never swallow clicks
        w.text(p, message, (0, -0.01), theme.SMALL, theme.TEXT, "medium", "center")
        if self._toast_seq:
            self._toast_seq.finish()
        w.fade_in(self.toast_root, 0.25)
        self._toast_seq = Sequence(Wait(seconds), Func(lambda: w.fade_out(self.toast_root, 0.4)))
        self._toast_seq.start()

    # ------------------------------------------------------------ settings
    def toggle_settings(self) -> None:
        if self.settings_panel is not None:
            w.destroy_node(self.settings_panel)
            self.settings_panel = None
            # Keep the choices even if the app is later closed abruptly (not only on a clean exit).
            save_settings({k: v for k, v in self.settings.items() if not k.startswith("_")})
            return
        if self.help_panel is not None:
            self.toggle_help()
        root = self.overlay.attachNewNode("settings")
        self.settings_panel = root
        shade = DirectFrame(parent=root, frameSize=(-3, 3, -1, 1), frameColor=(0, 0, 0, 0.55), state=DGG.NORMAL)
        shade.setPythonTag("ui_scrim", True)       # dims the screen behind a modal; not a surface
        shade.bind(DGG.B1PRESS, lambda e: self.toggle_settings())
        pw, ph = 0.96, 1.72
        p = w.panel(root, pw, ph, (0, 0), radius=0.04, fill=theme.MODAL)
        x0 = -pw / 2 + 0.07
        w.text(p, "AUDIO, NARRATION & DISPLAY", (x0, ph / 2 - 0.1), theme.EYEBROW, theme.TEXT_DIM, "medium")
        w.text(p, "Settings", (x0, ph / 2 - 0.19), theme.H2, theme.TEXT, "light")
        w.IconButton(p, "close", self.toggle_settings, (pw / 2 - 0.08, ph / 2 - 0.08), 0.065)
        s = self.settings
        sw = pw - 0.14
        y = ph / 2 - 0.32

        def setter(key):
            def f(v):
                s[key] = round(v, 2)
                self.audio.apply_settings()
            return f
        pct = lambda v: f"{v * 100:.0f}%"
        self._settings_widgets = []
        for label, key in (("Master volume", "master_volume"), ("Environment sounds", "ambient_volume"),
                           ("Music", "music_volume"), ("Narration", "narration_volume"),
                           ("Sound effects", "sfx_volume")):
            self._settings_widgets.append(w.Slider(p, label, (x0, y), sw, (0, 1), s[key], setter(key), pct, self.accent))
            y -= 0.13

        def toggler(key, after=None):
            def f(v):
                s[key] = v
                self.audio.apply_settings()
                if key == "narration_enabled" and not v:
                    self.narrator.stop()
                if after:
                    after(v)
            return f
        y -= 0.02
        w.text(p, "3D sharpness", (x0, y - 0.012), theme.SMALL, theme.TEXT, "regular")
        modes = ["standard", "sharp", "ultra"]

        def set_quality(i):
            s["render_quality"] = modes[i]
            scr = self.screen
            if scr is not None and scr.name == "environment" and hasattr(scr, "_start_post"):
                scr._scale_override = None
                scr._start_post()
        cur = modes.index(s.get("render_quality", "sharp")) if s.get("render_quality") in modes else 1
        self._settings_widgets.append(w.Segmented(p, ["Standard", "Sharp", "Ultra"], (x0 + sw - 0.21, y),
                                                  set_quality, 0.14, 0.055, cur, self.accent))
        y -= 0.09
        for label, key in (("Environment sounds", "ambient_enabled"), ("Background music", "music_enabled"),
                           ("Narration", "narration_enabled"), ("Sound effects", "sfx_enabled"),
                           ("Guided exploration", "guided_mode")):
            self._settings_widgets.append(w.Toggle(p, label, (x0, y), s[key], toggler(key), sw, self.accent))
            y -= 0.08
        voiced, total = self.narrator.voice_count()
        note = (f"Narration voice: {voiced}/{total} lines installed." if voiced else
                "Narration voice files not installed.\nRun tools/fetch_higgsfield_assets.py to add the voice.")
        w.text(p, note, (x0, -ph / 2 + 0.11), theme.SMALL * 0.9, theme.TEXT_FAINT, "regular", wrap=sw / (theme.SMALL * 0.9))
        w.fade_in(root, 0.2)

    def toggle_help(self) -> None:
        if self.help_panel is not None:
            w.destroy_node(self.help_panel)
            self.help_panel = None
            return
        if self.settings_panel is not None:
            self.toggle_settings()
        root = self.overlay.attachNewNode("help")
        self.help_panel = root
        shade = DirectFrame(parent=root, frameSize=(-3, 3, -1, 1), frameColor=(0, 0, 0, 0.55), state=DGG.NORMAL)
        shade.setPythonTag("ui_scrim", True)       # dims the screen behind a modal; not a surface
        shade.bind(DGG.B1PRESS, lambda e: self.toggle_help())
        lines = (self.screen.help_lines() if self.screen else []) + [
            ("F1", "Show / hide this help"), ("Esc", "Back / close panel"), ("N", "Pause or resume narration"),
            ("M", "Mute / unmute all audio")]
        pw, ph = 1.1, 0.34 + len(lines) * 0.072
        p = w.panel(root, pw, ph, (0, 0), radius=0.04, fill=theme.MODAL)
        x0 = -pw / 2 + 0.07
        w.text(p, "CONTROLS", (x0, ph / 2 - 0.1), theme.EYEBROW, theme.TEXT_DIM, "medium")
        w.text(p, "How to explore", (x0, ph / 2 - 0.19), theme.H2, theme.TEXT, "light")
        w.IconButton(p, "close", self.toggle_help, (pw / 2 - 0.08, ph / 2 - 0.08), 0.065)
        y = ph / 2 - 0.3
        for key, desc in lines:
            w.text(p, key, (x0, y), theme.SMALL, self.accent, "semibold")
            w.text(p, desc, (x0 + 0.3, y), theme.SMALL, theme.TEXT, "regular")
            y -= 0.072
        w.fade_in(root, 0.2)

    # ------------------------------------------------------------ screens
    def _get_screen(self, name: str):
        if name not in self.screens:
            import importlib
            module, cls_name = {
                "globe": ("globe_screen", "GlobeScreen"), "intro": ("intro_screen", "IntroScreen"),
                "environment": ("environment_screen", "EnvironmentScreen"), "lab": ("lab_screen", "LabScreen"),
                "benchmark": ("benchmark_screen", "BenchmarkScreen"),
            }[name]
            cls = getattr(importlib.import_module(f".screens.{module}", __package__), cls_name)
            self.screens[name] = cls(self)
        return self.screens[name]

    def set_accent(self, accent=None) -> None:
        """The interface is monochrome: every screen uses the same white accent, whatever the ecosystem."""
        self.accent = theme.ACCENT

    def show_screen(self, name: str, instant: bool = False, loading: str | None = None, **kwargs) -> None:
        """Switch screens: fade to black, swap, show a loading screen while the new screen builds (if it
        builds asynchronously), then fade in once it is ready.

        Driven frame by frame by :meth:`_transition_task` with *capped* frame times, so a slow frame (a
        texture upload, a shader compile) can never skip the fade or cut straight to the new screen."""
        if self.transitioning:
            return
        if instant:
            self.async_loading = False
            self._swap(name, kwargs)
            self._revealed()
            return
        self.transitioning = True
        self.audio.play_sfx("whoosh", 0.35)
        self._fade_label.setText(loading or "")
        self._loading_ui.hide()
        self.fade.setColorScale(1, 1, 1, 0)
        self.fade.show()
        self._tr = {"phase": "fade_in", "t": 0.0, "name": name, "kwargs": kwargs, "frames": 0}
        self.taskMgr.add(self._transition_task, "screen-transition", sort=-20)

    def _transition_task(self, task):
        tr = self._tr
        dt = min(globalClock.getDt(), 1 / 30)       # capped: every phase is seen at its full length
        tr["t"] += dt
        phase = tr["phase"]
        if phase == "fade_in":
            a = min(1.0, tr["t"] / 0.32)
            self.fade.setColorScale(1, 1, 1, a * a)
            if a >= 1.0:
                tr.update(phase="swap", t=0.0)
        elif phase == "swap":
            self.async_loading = True
            try:
                self._swap(tr["name"], tr["kwargs"])
            except Exception:
                traceback.print_exc()
                self.toast("Something went wrong opening that view - returning to the globe.")
                if tr["name"] != "globe":
                    self.async_loading = False
                    self._swap("globe", {})
            self.async_loading = False
            if getattr(self.screen, "loading", False):
                self._show_loading_ui()
                tr.update(phase="loading", t=0.0)
            else:
                tr.update(phase="settle", t=0.0, frames=0)
        elif phase == "loading":
            scr = self.screen
            frac, label = getattr(scr, "load_progress", (0.0, ""))
            self._update_loading_ui(frac, label)
            if not getattr(scr, "loading", False):
                self._update_loading_ui(1.0, "Ready")      # the bar completes before the world appears
                tr.update(phase="settle", t=0.0, frames=0)
        elif phase == "settle":
            # A few frames behind the cover so first-frame work (texture uploads, shader compiles, layout)
            # never shows; ends early once frames come at a normal pace.
            tr["frames"] += 1
            if tr["frames"] >= 6 or (tr["frames"] >= 3 and globalClock.getDt() < 0.05):
                tr.update(phase="clear_loading" if not self._loading_ui.isHidden() else "fade_out", t=0.0)
        elif phase == "clear_loading":
            # The loading text leaves first, so it never sits on top of the new screen's panels.
            a = max(0.0, 1.0 - tr["t"] / 0.2)
            self._loading_ui.setColorScale(1, 1, 1, a)
            if a <= 0.0:
                self._loading_ui.hide()
                tr.update(phase="fade_out", t=0.0)
        elif phase == "fade_out":
            a = max(0.0, 1.0 - tr["t"] / 0.45)
            self.fade.setColorScale(1, 1, 1, a * (2 - a))
            if a <= 0.0:
                self.fade.hide()
                self._loading_ui.hide()
                self.transitioning = False
                self._revealed()
                return task.done
        return task.cont

    def _revealed(self) -> None:
        if self.screen is not None and hasattr(self.screen, "on_revealed"):
            self.screen.on_revealed()

    # ------------------------------------------------------------ opening card
    SPLASH_HOLD = 3.4        # seconds the card stays up before it fades by itself

    def _show_splash(self) -> None:
        """Opening card: 'Wear headphones for a better experience'. The globe and its music are already
        running underneath, so the sound fades in while the card is read. Any key or click skips it."""
        from .ui import textures as tx
        root = self.overlay.attachNewNode("splash")
        root.setBin("gui-popup", 200)
        root.setTransparency(TransparencyAttrib.MAlpha)
        # Checkerboard backdrop: cells about 1/18 of the window height, tiled by texture scale.
        cm = CardMaker("splash-bg")
        cm.setFrame(-4, 4, -1.2, 1.2)
        bg = root.attachNewNode(cm.generate())
        bg.setTexture(tx.checkerboard())
        cell = 2 / 18
        bg.setTexScale(TextureStage.getDefault(), 8 / (2 * cell), 2.4 / (2 * cell))
        vign = DirectFrame(parent=root, frameSize=(-4, 4, -1.2, 1.2), frameColor=(1, 1, 1, 1),
                           frameTexture=tx.vignette(strength=0.55), state=DGG.DISABLED)
        vign.setTransparency(TransparencyAttrib.MAlpha)
        content = root.attachNewNode("splash-content")
        icon = tx.headphones_icon(420)
        s_icon = 0.40                                       # half-size of the icon card, in screen units
        DirectFrame(parent=content, frameSize=(-s_icon, s_icon, -s_icon, s_icon), pos=(0, 0, 0.22),
                    frameColor=(1, 1, 1, 1), frameTexture=tx.pil_to_texture(icon, "splash-icon", mipmap=True),
                    state=DGG.DISABLED).setTransparency(TransparencyAttrib.MAlpha)
        words = tx.tracked_text(["WEAR HEADPHONES", "FOR A BETTER EXPERIENCE"],
                                config.FONTS / "Inter-SemiBold.otf", 64)
        hw = 0.075 * words.width / 64 / 2 * 1.0         # 64 px type -> 0.075 units cap-to-cap scale
        hh = hw * words.height / words.width
        DirectFrame(parent=content, frameSize=(-hw, hw, -hh, hh), pos=(0, 0, -0.36), frameColor=(1, 1, 1, 1),
                    frameTexture=tx.pil_to_texture(words, "splash-words", mipmap=True),
                    state=DGG.DISABLED).setTransparency(TransparencyAttrib.MAlpha)
        self._splash_hint = w.text(root, "Click or press any key to continue", (0, -0.86), theme.SMALL,
                                   theme.TEXT_DIM, "regular", "center")
        content.setColorScale(1, 1, 1, 0)
        self._splash_hint.setColorScale(1, 1, 1, 0)
        self.splash = {"root": root, "content": content, "t": 0.0, "closing": None}
        self.taskMgr.add(self._splash_task, "splash", sort=-25)

    def _dismiss_splash(self) -> None:
        if self.splash is not None and self.splash["closing"] is None:
            self.splash["closing"] = self.splash["t"]

    def _splash_task(self, task):
        sp = self.splash
        if sp is None:
            return task.done
        dt = min(globalClock.getDt(), 1 / 30)  # noqa: F821 - Panda3D builtin
        sp["t"] += dt
        t = sp["t"]
        a = min(1.0, max(0.0, (t - 0.25) / 0.9))
        ease = a * a * (3 - 2 * a)
        sp["content"].setColorScale(1, 1, 1, ease)
        sp["content"].setZ(-0.03 * (1 - ease))           # a slight rise as it appears
        self._splash_hint.setColorScale(1, 1, 1, min(1.0, max(0.0, (t - 1.4) / 0.8)) * 0.8)
        if sp["closing"] is None and t >= self.SPLASH_HOLD + 1.15:
            sp["closing"] = t
        if sp["closing"] is not None:
            # The words and icon leave first, then the dark card dissolves to reveal the globe - so the
            # white artwork never sits half-transparent over the Earth.
            k = min(1.0, (t - sp["closing"]) / 0.95)
            c = min(1.0, k / 0.35)
            sp["content"].setColorScale(1, 1, 1, ease * (1 - c * c * (3 - 2 * c)))
            self._splash_hint.setColorScale(1, 1, 1, 0.8 * (1 - c))
            r = min(1.0, max(0.0, (k - 0.25) / 0.75))
            sp["root"].setColorScale(1, 1, 1, 1 - r * r * (3 - 2 * r))
            if k >= 1.0:
                sp["root"].removeNode()
                self.splash = None
                return task.done
        return task.cont

    # ------------------------------------------------------------ loading screen
    def _build_loading_ui(self) -> None:
        """Loading screen shown on the black cover while an environment builds: name, progress, step."""
        ui = self.fade.attachNewNode("loading-ui")
        ui.setTransparency(TransparencyAttrib.MAlpha)
        self._loading_ui = ui
        # Full-window photo of the place being built, darkened (set in _show_loading_ui).
        self._ld_photo = DirectFrame(parent=ui, frameSize=(-1, 1, -1, 1), frameColor=(1, 1, 1, 1), state=DGG.DISABLED)
        self._ld_photo.hide()
        self._ld_shade = DirectFrame(parent=ui, frameSize=(-4, 4, -1.2, 1.2), frameColor=(0.01, 0.012, 0.015, 0.55),
                                     state=DGG.DISABLED)
        self._ld_shade.setTransparency(TransparencyAttrib.MAlpha)
        self._ld_eyebrow = w.text(ui, "LOADING ENVIRONMENT", (-0.6, 0.12), theme.EYEBROW, theme.TEXT_FAINT, "medium")
        self._ld_title = w.text(ui, "", (-0.6, 0.0), theme.H1, theme.TEXT, "light")
        self._ld_bar = w.Bar(ui, (-0.6, -0.09), 1.2, 0.0, theme.TEXT, 0.006)
        self._ld_step = w.text(ui, "", (-0.6, -0.16), theme.SMALL, theme.TEXT_DIM, "regular")
        self._ld_pct = w.text(ui, "", (0.6, -0.16), theme.SMALL, theme.TEXT_DIM, "medium", "right")
        self._ld_tip = w.text(ui, "", (-0.6, -0.30), theme.SMALL, theme.TEXT_FAINT, "regular",
                              wrap=1.2 / theme.SMALL)
        ui.hide()

    def _show_loading_ui(self) -> None:
        eco = getattr(self.screen, "eco", None)
        self._fade_label.setText("")
        self._ld_photo.hide()
        if eco is not None:
            try:
                img = self.preview_image(eco.id)
                if img is not None:
                    a = self.getAspectRatio()
                    self._ld_photo["frameSize"] = (-a, a, -1, 1)
                    self._ld_photo["frameTexture"] = tx.pil_to_texture(img.convert("RGB"), "loading-photo", mipmap=True)
                    ia = img.width / img.height                 # cover-fit: crop, never stretch
                    sx, sy = (a / ia, 1.0) if ia > a else (1.0, ia / a)
                    st = TextureStage.getDefault()
                    self._ld_photo.setTexScale(st, sx, sy)
                    self._ld_photo.setTexOffset(st, (1 - sx) / 2, (1 - sy) / 2)
                    self._ld_photo.setColorScale(0.42, 0.42, 0.42, 1)
                    self._ld_photo.show()
            except Exception:                              # noqa: BLE001 - the photo is decoration
                traceback.print_exc()
        self._ld_title.setText(eco.name if eco is not None else "")
        self._ld_tip.setText("Tip: click any animal to follow it and hear about its species.  "
                             "Press F1 at any time for the controls.")
        self._update_loading_ui(0.0, "")
        self._loading_ui.setColorScale(1, 1, 1, 1)
        self._loading_ui.show()

    def _update_loading_ui(self, frac: float, label: str) -> None:
        shown = getattr(self, "_ld_shown", 0.0)
        shown = max(shown if frac >= shown else 0.0, frac)
        self._ld_shown = shown
        self._ld_bar.set(shown, theme.TEXT)
        self._ld_step.setText(label)
        self._ld_pct.setText(f"{int(round(shown * 100))}%")

    def _swap(self, name: str, kwargs: dict) -> None:
        self._ld_shown = 0.0
        if self.screen is not None:
            self.screen.exit()
        self.narrator.stop()
        if self.settings_panel is not None:
            self.toggle_settings()
        if self.help_panel is not None:
            self.toggle_help()
        screen = self._get_screen(name)
        self.screen = screen
        screen.enter(**kwargs)
        self.audio.play_music(screen.music)
        self.audio.play_ambient(screen.ambient)

    def _build_fade(self) -> None:
        self.fade = DirectFrame(parent=self.overlay, frameSize=(-4, 4, -1.2, 1.2), frameColor=(0.01, 0.012, 0.015, 1),
                                state=DGG.NORMAL)
        self.fade.setBin("gui-popup", 100)
        # Without alpha blending the colour-scale fade does nothing: the cover would stay opaque black and
        # then vanish in one frame (a hard cut instead of a fade).
        self.fade.setTransparency(TransparencyAttrib.MAlpha)
        self._fade_label = w.text(self.fade, "", (0, -0.01), theme.SMALL, theme.TEXT_DIM, "medium", "center")
        self._build_loading_ui()
        self.fade.hide()

    # ------------------------------------------------------------- assets
    def preview_image(self, eco_id: str):
        """Best available preview image for an ecosystem (PIL Image)."""
        from PIL import Image
        if eco_id in self._image_cache:
            return self._image_cache[eco_id]
        candidates = [IMAGES / "higgsfield" / f"{eco_id}.png", IMAGES / "higgsfield" / f"{eco_id}.jpg",
                      IMAGES / "previews" / f"{eco_id}.jpg", IMAGES / "previews" / f"{eco_id}.png"]
        img = None
        for c in candidates:
            if c.exists():
                try:
                    img = Image.open(c).convert("RGB")
                    break
                except OSError:
                    continue
        if img is None:
            eco = self.eco_by_id.get(eco_id)
            img = tx.placeholder_preview(eco.visual.get("accent", (0.5, 0.6, 0.7)) if eco else (0.5, 0.6, 0.7))
        self._image_cache[eco_id] = img
        return img

    def species_image(self, eco_id: str, species):
        from PIL import Image, ImageDraw
        key = f"{eco_id}/{species.id}"
        if key in self._image_cache:
            return self._image_cache[key]
        path = IMAGES / "species" / f"{eco_id}_{species.id}.png"
        img = None
        if path.exists():
            try:
                img = Image.open(path).convert("RGBA")
            except OSError:
                img = None
        if img is None:
            img = Image.new("RGBA", (128, 128), tuple(int(c * 255) for c in species.color) + (255,))
            ImageDraw.Draw(img).text((50, 52), species.name[:1], fill=(255, 255, 255, 230))
        self._image_cache[key] = img
        return img

    # -------------------------------------------------------------- input
    def _over_gui(self) -> bool:
        """True if the mouse is over an interactive GUI element."""
        return bool(self.mouseWatcherNode.isOverRegion())

    def _mouse(self, button: int, down: bool) -> None:
        if self.splash is not None:
            if down:
                self._dismiss_splash()
            return
        if self.screen is None or self.transitioning or self.settings_panel or self.help_panel:
            return
        if down:
            if button == 1 and self._over_gui():
                return
            self.screen.on_mouse_down(button)
        else:
            self.screen.on_mouse_up(button)

    def _wheel(self, direction: int) -> None:
        if self.splash is not None:
            return
        if self.screen is not None and not self.transitioning and not self.settings_panel:
            self.screen.on_wheel(direction)

    def _escape(self) -> None:
        if self.splash is not None:
            self._dismiss_splash()
        elif self.help_panel is not None:
            self.toggle_help()
        elif self.settings_panel is not None:
            self.toggle_settings()
        elif self.screen is not None:
            self.screen.on_escape()

    def _keystroke(self, key: str) -> None:
        if self.splash is not None:
            self._dismiss_splash()
            return
        if self.screen is None or self.transitioning:
            return
        k = key.lower()
        if self.screen.on_key(k):
            return
        if k == "n":
            self.narrator.toggle_pause()
        elif k == "m":
            # A temporary switch: the saved volume is untouched, so the app never starts silent next time.
            self.audio.set_muted(not self.audio.muted)
            self.toast("Audio muted  ·  press M to unmute" if self.audio.muted else "Audio on")

    def mouse_pos(self):
        if self.mouseWatcherNode.hasMouse():
            m = self.mouseWatcherNode.getMouse()
            return m.getX(), m.getY()
        return None

    # ------------------------------------------------------------- update
    def _update(self, task):
        dt = min(0.05, globalClock.getDt())  # noqa: F821
        if self._ken_burns and self.bg_card is not None and not self.bg_card.isHidden():
            self._ken_t += dt
            self._fit_backdrop(1.0 + self._ken_burns * min(1.0, self._ken_t / 40.0))
        if self.screen is not None:
            try:
                self.screen.update(dt)
            except Exception:
                traceback.print_exc()
                self.toast("An error occurred - see console for details.")
                self.taskMgr.remove("app-update")
                self.taskMgr.doMethodLater(0.5, self._resume_updates, "resume-updates")
        return task.cont

    def _resume_updates(self, task):
        self.taskMgr.add(self._update, "app-update")
        return task.done

    def userExit(self) -> None:
        settings = {k: v for k, v in self.settings.items() if not k.startswith("_")}
        save_settings(settings)
        super().userExit()
