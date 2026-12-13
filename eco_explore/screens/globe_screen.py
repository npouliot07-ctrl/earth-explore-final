"""Screen 1 - Global exploration: an interactive Earth with ecosystem markers."""

from __future__ import annotations

import math

from direct.gui.DirectGui import DGG, DirectButton, DirectFrame
from panda3d.core import Point2, Point3, TransparencyAttrib

from ..simulation import Simulation
from ..ui import textures as tx
from ..ui import theme
from ..ui import widgets as w
from ..world.globe import Globe
from .base import Screen

PANEL_W = 0.98
PANEL_H = 1.66


class GlobeScreen(Screen):
    name = "globe"
    music = "orbit"
    ambient = None

    def __init__(self, app) -> None:
        super().__init__(app)
        self.globe = Globe(app, self.scene, high_detail=not app.lite)
        self.cam_dist = 5.6
        self.cam_dist_target = 5.6
        self.globe_x = 0.0
        self.globe_x_target = 0.0
        self.selected = None
        self.hovered = None
        self.dragging = False
        self._last_mouse = None
        self._welcomed = False
        self.panel = None
        self.markers: dict[str, DirectButton] = {}
        self.labels: dict = {}
        self._state_cache: dict = {}
        self._build_left()
        self._build_markers()
        self._build_footer()

    # --------------------------------------------------------------- layout
    def _build_left(self) -> None:
        a = self.app.getAspectRatio()
        self.left = self.ui.attachNewNode("left")
        self.left.setPos(-a + 0.14, 0, 0)
        w.text(self.left, "LIVE ECOSYSTEMS", (0, 0.44), theme.EYEBROW, theme.TEXT_DIM, "medium")
        w.text(self.left, "Explore Ecosystems", (0, 0.32), theme.H1 * 0.9, theme.TEXT, "light")
        w.text(self.left, "Across the Planet", (0, 0.215), theme.H1 * 0.9, theme.TEXT, "light")
        w.text(self.left, "Rotate the globe to discover living systems,\nthen step inside and run them yourself.",
               (0, 0.13), theme.SMALL, theme.TEXT_DIM, "regular")
        # Ecosystem list (keyboard/mouse alternative to clicking markers).
        y = -0.02
        w.text(self.left, "DESTINATIONS", (0, y), theme.EYEBROW, theme.TEXT_FAINT, "medium")
        self.list_buttons = []
        for i, eco in enumerate(self.app.ecosystems):
            y -= 0.075
            b = w.Button(self.left, f"{i + 1}   {eco.name}", self.select, (0.2, y), 0.4, 0.062, "ghost",
                         extra_args=[eco.id], uppercase=False, text_scale=theme.SMALL, align="left", font="regular")
            self.list_buttons.append(b)

    def _build_footer(self) -> None:
        a = self.app.getAspectRatio()
        self.footer = self.ui.attachNewNode("footer")
        mx = -a + 0.30                                   # left edge in line with the column above
        self.mode = w.Segmented(self.footer, ["Guided", "Free"], (mx, -0.9), self._set_mode, 0.16, 0.062,
                                0 if self.app.settings.get("guided_mode", True) else 1)
        # Hint text: left-aligned after the switch, shortened when the window is too narrow for it all.
        x0 = mx + 0.16 + 0.07
        room = (a - 0.08) - x0
        if getattr(self, "panel", None) is not None:
            room -= 0.0
        for hint in ("Drag to rotate   ·   Scroll to zoom   ·   Select a marker to learn more",
                     "Drag to rotate  ·  Scroll to zoom  ·  Select a marker",
                     "Drag to rotate  ·  Scroll to zoom", ""):
            self.hint = w.text(self.footer, hint, (x0, -0.91), theme.SMALL, theme.TEXT_FAINT, "regular", "left")
            if self.hint.textNode.getWidth() * theme.SMALL <= room:
                break
            self.hint.destroy()

    def _set_mode(self, i: int) -> None:
        self.app.settings["guided_mode"] = (i == 0)
        self.app.toast("Guided exploration: narration plays automatically" if i == 0
                       else "Free exploration: narration only when you ask")

    def _build_markers(self) -> None:
        for eco in self.app.ecosystems:
            self.globe.add_anchor(eco.id, eco.lat, eco.lon)
            self._make_marker(eco, selected=False)

    def _make_marker(self, eco, selected: bool) -> None:
        if eco.id in self.markers:
            self.markers[eco.id].destroy()
        tex = tx.marker_pin(self.app.preview_image(eco.id), 96, theme.WHITE, selected)
        size = 0.15 if selected else 0.12
        h = size * 2.05 / 1.5
        btn = DirectButton(parent=self.ui, frameSize=(-size / 2, size / 2, -h * 0.14, h * 0.86), frameTexture=tex,
                           frameColor=(1, 1, 1, 1), relief=DGG.FLAT, command=self.select, extraArgs=[eco.id],
                           clickSound=self.app.audio.sfx.get("select"), rolloverSound=None)
        btn.setTransparency(TransparencyAttrib.MAlpha)
        btn.setPythonTag("ui_data", True)        # a photo of the place in a white ring: picture content
        btn.bind(DGG.ENTER, lambda e, k=eco.id: self._hover(k, True))
        btn.bind(DGG.EXIT, lambda e, k=eco.id: self._hover(k, False))
        self.markers[eco.id] = btn
        if eco.id not in self.labels:
            label_w = max(0.28, len(eco.name) * theme.SMALL * 0.56 + 0.08)
            lab = w.panel(self.ui, label_w, 0.058, (0, 0), radius=0.029, fill=theme.SURFACE)
            w.text(lab, eco.name, (0, -0.009), theme.SMALL * 0.95, theme.TEXT, "medium", "center")
            lab["state"] = DGG.DISABLED
            lab.hide()
            self.labels[eco.id] = lab

    def _hover(self, key: str, on: bool) -> None:
        self.hovered = key if on else (None if self.hovered == key else self.hovered)

    # ---------------------------------------------------------- lifecycle
    def enter(self, **kwargs) -> None:
        super().enter(**kwargs)
        self.app.set_accent(theme.ACCENT)
        self.app.set_backdrop(tx.space_backdrop(1600, 900))
        lens = self.app.camLens
        lens.setFov(46)
        lens.setNearFar(0.1, 100)
        self.app.camera.setPos(0, -self.cam_dist, 0)
        self.app.camera.lookAt(0, 0, 0)
        if kwargs.get("select"):
            self.select(kwargs["select"])
        if self.app.settings.get("guided_mode", True) and not self._welcomed:
            self._welcomed = True
            self.app.later(1.2, self._welcome, "welcome")

    def _welcome(self) -> None:
        """The spoken welcome waits until the opening 'wear headphones' card has gone."""
        if self.app.splash is not None:
            self.app.later(0.4, self._welcome, "welcome")
            return
        self.app.narrator.say("globe_welcome")

    def exit(self) -> None:
        super().exit()
        self.app.taskMgr.remove("welcome")

    def on_resize(self) -> None:
        a = self.app.getAspectRatio()
        self.left.setPos(-a + 0.14, 0, 0)
        self.mode.destroy()
        w.destroy_node(self.footer)
        self._build_footer()
        if self.selected:
            self._build_panel(self.app.eco_by_id[self.selected])

    # ----------------------------------------------------------- selection
    def select(self, eco_id: str) -> None:
        eco = self.app.eco_by_id[eco_id]
        prev = self.selected
        self.selected = eco_id
        self.app.current_eco = eco
        self.app.set_accent(eco.visual.get("accent", theme.ACCENT))
        self.globe.face(eco.lat, eco.lon)
        self.globe_x_target = -0.32
        self.cam_dist_target = min(self.cam_dist_target, 5.2)
        if prev and prev != eco_id:
            self._make_marker(self.app.eco_by_id[prev], False)
        self._make_marker(eco, True)
        self._build_panel(eco)
        for i, b in enumerate(self.list_buttons):
            b.setColorScale(1, 1, 1, 1 if self.app.ecosystems[i].id == eco_id else 0.6)

    def deselect(self) -> None:
        if self.selected:
            self._make_marker(self.app.eco_by_id[self.selected], False)
        self.selected = None
        self.globe_x_target = 0.0
        self.app.set_accent(theme.ACCENT)
        if self.panel is not None:
            w.fade_out(self.panel, 0.2, then=self._destroy_panel)
        for b in self.list_buttons:
            b.setColorScale(1, 1, 1, 1)

    def _destroy_panel(self) -> None:
        if self.panel is not None:
            self.panel.destroy()
            self.panel = None

    def _reset_view(self) -> None:
        self.deselect()
        self.globe.reset_view()
        self.cam_dist_target = 5.6

    def _system_state(self, eco) -> tuple[str, str]:
        """Run the model briefly at default conditions to describe its state."""
        if eco.id not in self._state_cache:
            try:
                sim = Simulation.from_ecosystem(eco, seed=3)
                sim.step(30)
                self._state_cache[eco.id] = sim.health_label()
            except Exception as exc:
                print(f"[eco-explore] preview simulation failed: {exc}")
                self._state_cache[eco.id] = ("Unknown", "The model could not be previewed.")
        return self._state_cache[eco.id]

    def _build_panel(self, eco) -> None:
        self._destroy_panel()
        a = self.app.getAspectRatio()
        acc = self.app.accent
        p = w.panel(self.ui, PANEL_W, PANEL_H, (a - PANEL_W / 2 - 0.08, -0.02), radius=0.04,
                    fill=theme.SURFACE)
        self.panel = p
        L = -PANEL_W / 2 + 0.06
        T = PANEL_H / 2
        ref = eco.reference
        w.IconButton(p, "close", self.deselect, (PANEL_W / 2 - 0.065, T - 0.065), 0.06)
        # Header: text left, photo right.
        w.text(p, eco.region.upper(), (L, T - 0.1), theme.EYEBROW, theme.TEXT_DIM, "medium")
        w.text(p, eco.name, (L, T - 0.185), theme.H2 * 0.92, theme.TEXT, "regular", wrap=0.5 / (theme.H2 * 0.92))
        name_lines = 2 if len(eco.name) > 15 else 1
        w.text(p, eco.tagline, (L, T - 0.2 - name_lines * 0.065), theme.SMALL * 0.92, theme.TEXT_DIM, "regular",
               wrap=0.47 / (theme.SMALL * 0.92))
        img_w, img_h = 0.36, 0.30
        photo = tx.rounded_image(self.app.preview_image(eco.id), w.px(img_w), w.px(img_h), w.px(0.022))
        w.image(p, photo, img_w, img_h, (PANEL_W / 2 - 0.06 - img_w / 2, T - 0.13 - img_h / 2 - 0.02))

        # Stat tiles: three in a row across the panel. Every line is fitted to its tile (set smaller or
        # wrapped, never cut off), and the row is as tall as its fullest tile.
        y = T - 0.6
        inner = PANEL_W - 0.12
        widths = [0.2, (inner - 0.2 - 0.04) * 0.46]
        widths.append(inner - widths[0] - widths[1] - 0.04)
        tiles = [("BIODIVERSITY", f"{ref.get('biodiversity_score', '-')}", "/10", "editorial index", theme.H3),
                 ("CLIMATE", ref.get("avg_temperature", "-"), "", ref.get("climate", ""), theme.H3),
                 ("WATER", ref.get("rainfall", "-"), "", ref.get("area", ""), theme.SMALL)]
        sub_s = theme.EYEBROW * 0.78
        line = max(sub_s, theme.MIN_TEXT) * 1.2

        def lines(txt, width):
            return max(1, -(-int(w.text_width(txt, sub_s) * 1000) // int(width * 1000))) if txt else 0
        sub_lines = max(min(2, lines(t[3], tw - 0.04)) for t, tw in zip(tiles, widths))
        tile_h = 0.125 + sub_lines * line
        top = y + 0.075                                   # tiles hang from the same top edge as before
        x = L
        for (label, value, unit, sub, vs), tw in zip(tiles, widths):
            t = w.panel(p, tw, tile_h, (x + tw / 2, top - tile_h / 2), radius=0.022, fill=(1, 1, 1, 0.045),
                        border=(1, 1, 1, 0.07), highlight=0)
            lx, room = -tw / 2 + 0.02, tw - 0.04
            w.text(t, label, (lx, tile_h / 2 - 0.04), theme.EYEBROW * 0.85, theme.TEXT_DIM, "medium", fit=room)
            unit_w = w.text_width(unit, theme.SMALL * 0.8) + 0.01 if unit else 0.0
            v_s = w.fit_scale(value, vs, room - unit_w)
            w.text(t, value, (lx, tile_h / 2 - 0.095), v_s, theme.TEXT, "regular", fit=room - unit_w)
            if unit:
                w.text(t, unit, (lx + w.text_width(value, v_s) + 0.01, tile_h / 2 - 0.095), theme.SMALL * 0.8,
                       theme.TEXT_DIM, "regular")
            if sub:
                w.text(t, sub, (lx, tile_h / 2 - 0.095 - 0.045), sub_s, theme.TEXT_FAINT, "regular",
                       wrap=room / max(sub_s, theme.MIN_TEXT))
            x += tw + 0.02
        y = top - tile_h + 0.075              # the meters keep their spacing below the tiles

        # Meters.
        y -= 0.16
        for label, (value, word) in ref.get("meters", {}).items():
            w.text(p, label, (L + 0.0, y - 0.009), theme.SMALL * 0.9, theme.TEXT_DIM, "regular")
            w.DotMeter(p, (L + 0.32, y), int(value), 7, acc)
            w.text(p, word, (PANEL_W / 2 - 0.06, y - 0.009), theme.SMALL * 0.9, theme.TEXT_DIM, "regular", "right")
            y -= 0.055

        # Key species.
        y -= 0.06
        box_h = 0.23
        box = w.panel(p, PANEL_W - 0.12, box_h, (0, y - box_h / 2 + 0.05), radius=0.025, fill=(1, 1, 1, 0.04),
                      border=(1, 1, 1, 0.08), highlight=0)
        bx = -(PANEL_W - 0.12) / 2 + 0.035
        w.text(box, "KEY SPECIES", (bx, box_h / 2 - 0.045), theme.EYEBROW * 0.9, theme.TEXT_DIM, "medium")
        w.text(box, ref.get("key_species_figure", ""), (bx, -0.025), theme.H3 * 1.05, theme.TEXT, "regular")
        w.text(box, ref.get("key_species_label", ""), (bx, -0.075), theme.EYEBROW * 0.85, theme.TEXT_FAINT, "regular")
        sx = 0.0
        for s in eco.species[:5]:
            img = tx.circular_image(self.app.species_image(eco.id, s), w.px(0.075), (1, 1, 1, 0.35), 1)
            icon = w.image(box, tx.pil_to_texture(img, "sp"), 0.075, 0.075, (sx, -0.005))
            sx += 0.085

        # System state (computed by the model).
        y -= box_h + 0.035
        state, desc = self._system_state(eco)
        w.text(p, "SYSTEM STATE", (L, y), theme.EYEBROW * 0.9, theme.TEXT_DIM, "medium")
        color = theme.POSITIVE if state == "Balanced" else theme.WARNING
        w.text(p, state, (PANEL_W / 2 - 0.06, y), theme.EYEBROW, color, "semibold", "right")
        w.text(p, desc + "  (model, default conditions)", (L, y - 0.045), theme.EYEBROW * 0.88, theme.TEXT_FAINT,
               "regular", wrap=(PANEL_W - 0.12) / (theme.EYEBROW * 0.88))

        facts = ref.get("facts", [])
        if facts:
            fy = y - 0.115
            w.text(p, "DID YOU KNOW", (L, fy), theme.EYEBROW * 0.9, theme.TEXT_DIM, "medium")
            w.text(p, facts[0], (L, fy - 0.045), theme.SMALL * 0.88, theme.TEXT, "regular",
                   wrap=(PANEL_W - 0.12) / (theme.SMALL * 0.88))

        # Actions.
        by = -T + 0.095
        w.Button(p, "Enter simulation", self.enter_simulation, (-0.06, by), PANEL_W - 0.25, 0.1,
                 w.accent_style(acc), icon="headset", text_scale=theme.SMALL)
        fav = eco.id in self.app.settings.get("favorites", [])
        self.fav_btn = w.IconButton(p, "bookmark_filled" if fav else "bookmark", self._toggle_favorite,
                                    (PANEL_W / 2 - 0.1, by), 0.1)
        w.slide_in(p, 0.06, 0.45)

    def _toggle_favorite(self) -> None:
        favs = self.app.settings.setdefault("favorites", [])
        eco_id = self.selected
        if eco_id in favs:
            favs.remove(eco_id)
            self.app.toast("Removed from saved ecosystems")
        else:
            favs.append(eco_id)
            self.app.toast("Saved - it will appear marked in your destinations")
        self.fav_btn.set_icon("bookmark_filled" if eco_id in favs else "bookmark")
        self._refresh_list_labels()

    def _refresh_list_labels(self) -> None:
        favs = self.app.settings.get("favorites", [])
        for i, eco in enumerate(self.app.ecosystems):
            mark = "  ★" if eco.id in favs else ""
            self.list_buttons[i]["text"] = f"{i + 1}   {eco.name}{mark}"

    def enter_simulation(self) -> None:
        if not self.selected:
            return
        eco = self.app.eco_by_id[self.selected]
        self.app.show_screen("intro", loading=f"Travelling to the {eco.name}", eco_id=eco.id)

    # --------------------------------------------------------------- input
    def on_mouse_down(self, button: int) -> None:
        if button in (1, 3):
            self.dragging = True
            self._last_mouse = self.app.mouse_pos()
            self._drag_dist = 0.0

    def on_mouse_up(self, button: int) -> None:
        self.dragging = False

    def on_wheel(self, direction: int) -> None:
        self.cam_dist_target = max(2.6, min(8.0, self.cam_dist_target - direction * 0.35))

    def on_key(self, key: str) -> bool:
        if key in "1234567" and key != "" and int(key) <= len(self.app.ecosystems):
            self.select(self.app.ecosystems[int(key) - 1].id)
            return True
        if key in ("\r", "\n") and self.selected:
            self.enter_simulation()
            return True
        return False

    def on_escape(self) -> bool:
        if self.selected:
            self.deselect()
            return True
        return False

    def help_lines(self):
        return [("Drag", "Rotate the globe"), ("Scroll", "Zoom in and out"), ("Click marker", "Open ecosystem"),
                ("1 – 4", "Jump to an ecosystem"), ("Enter", "Enter the selected simulation")]

    # -------------------------------------------------------------- update
    def update(self, dt: float) -> None:
        if self.dragging:
            m = self.app.mouse_pos()
            if m is not None and self._last_mouse is not None:
                dx, dy = m[0] - self._last_mouse[0], m[1] - self._last_mouse[1]
                if dx or dy:
                    self.globe.drag(dx, dy)
            self._last_mouse = m
        self.globe.update(dt)
        self.cam_dist += (self.cam_dist_target - self.cam_dist) * min(1.0, dt * 5)
        self.globe_x += (self.globe_x_target - self.globe_x) * min(1.0, dt * 3.5)
        self.globe.root.setX(self.globe_x)
        self.app.camera.setPos(0, -self.cam_dist, 0)
        self._update_markers()

    def _update_markers(self) -> None:
        cam = self.app.cam
        lens = self.app.camLens
        a = self.app.getAspectRatio()
        center = self.globe.root.getPos(cam)
        for eco_id, btn in self.markers.items():
            anchor = self.globe.anchors[eco_id]
            p3 = anchor.getPos(cam)
            normal = (p3 - center)
            normal.normalize()
            to_cam = -Point3(p3)
            to_cam.normalize()
            facing = normal.dot(to_cam)
            p2 = Point2()
            visible = facing > 0.12 and lens.project(p3, p2)
            label = self.labels[eco_id]
            if not visible:
                btn.hide()
                label.hide()
                continue
            btn.show()
            alpha = max(0.0, min(1.0, (facing - 0.12) / 0.25))
            btn.setColorScale(1, 1, 1, alpha)
            btn.setPos(p2.x * a, 0, p2.y)
            depth_scale = 0.85 + 0.25 * facing
            btn.setScale(depth_scale)
            show_label = eco_id == self.selected or eco_id == self.hovered
            if show_label:
                label.show()
                label.setPos(p2.x * a, 0, p2.y - 0.055)
                label.setColorScale(1, 1, 1, alpha)
            else:
                label.hide()
