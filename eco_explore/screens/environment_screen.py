"""Screen 3 - Immersive 3D environment driven by the live simulation."""

from __future__ import annotations

import os

import math

from direct.gui.DirectGui import DGG
from panda3d.core import Point2, Point3

from ..analytics.charts import hex_to_rgb, species_color
from ..simulation import Simulation
from ..ui import textures as tx
from ..ui import theme
from ..ui import widgets as w
from ..world.biome import Biome
from ..world.camera import OrbitCamera
from ..world.creatures import CreatureView
from .base import Screen

DAYS_PER_SECOND = 0.5          # simulated days per real second at 1x speed
SPEEDS = [1, 2, 4, 8]
EVENT_COLORS = {"predation": theme.TEXT, "birth": theme.TEXT_DIM, "starvation": theme.TEXT_DIM,
                "dehydration": theme.TEXT_DIM, "info": theme.TEXT_DIM}      # monochrome: the words say what happened


class EnvironmentScreen(Screen):
    name = "environment"

    def __init__(self, app) -> None:
        super().__init__(app)
        self.eco = None
        self.biome = None
        self.views: dict[int, CreatureView] = {}
        self.cam: OrbitCamera | None = None
        self.paused = False
        self.speed_idx = 0
        self.selected_id: int | None = None
        self.info = None
        self._mouse_down = None
        self._drag = False
        self._keys = set()
        self._event_seen = 0
        self._feed_items = []
        self.sel_ring = None
        self.t = 0.0
        self._hint_shown = False
        for k in ("w", "a", "s", "d", "q", "e", "arrow_up", "arrow_down", "arrow_left", "arrow_right"):
            self.events.accept(k, self._key, [k, True])
            self.events.accept(f"{k}-up", self._key, [k, False])

    @property
    def music(self):
        return self.eco.audio.get("music") if self.eco else None

    @property
    def ambient(self):
        return self.eco.audio.get("ambient") if self.eco else None

    # ---------------------------------------------------------- lifecycle
    def enter(self, eco_id: str | None = None, **kwargs) -> None:
        eco = self.app.eco_by_id.get(eco_id) if eco_id else self.app.current_eco
        if eco is None:
            eco = self.app.ecosystems[0]
        rebuild = self.eco is None or eco.id != self.eco.id or self.biome is None
        self.eco = eco
        self.app.current_eco = eco
        self.app.set_accent(eco.visual.get("accent", theme.ACCENT))
        self.app.set_backdrop(None)
        self.loading = False
        if rebuild:
            self._teardown_world()
            quality = "low" if self.app.lite else "high"
            asynchronous = getattr(self.app, "async_loading", False)
            try:
                self.biome = Biome(self.app, eco, self.scene, quality, defer=asynchronous)
            except Exception as exc:
                print(f"[eco-explore] high-quality build failed ({exc}); retrying in low quality")
                self.biome = Biome(self.app, eco, self.scene, "low")
                asynchronous = False
            if asynchronous:
                # Build a little every frame behind the loading screen; finish when the world is complete.
                self.loading = True
                self.load_progress = (0.0, self.biome.next_step_label() or "Preparing")
                self.scene.hide()
                self.app.taskMgr.add(self._load_task, "env-load", sort=-10)
                return
        self._complete_enter(rebuild)

    def _load_task(self, task):
        """One slice of world building per frame (about 40 ms), keeping the loading screen alive."""
        import time as _time
        if self.biome is None or not self.loading:
            return task.done
        try:
            t0 = _time.perf_counter()
            while not self.biome.build_done and _time.perf_counter() - t0 < 0.04:
                step = self.biome.build_step()
                if step is not None:
                    done, total, label = step
                    self.load_progress = (0.85 * done / max(1, total), label)
            if not self.biome.build_done:
                return task.cont
            stage = getattr(self, "_load_stage", 0)
            if stage == 0:
                self.load_progress = (0.88, "Bringing in the animals")
                self._load_stage = 1
                return task.cont
            if stage == 1:
                self._complete_enter(True)
                self._sync_views(0.0)                 # load every animal model now, not on the first frames
                self.load_progress = (0.95, "Preparing textures")
                self._load_stage = 2
                return task.cont
            # The world is complete: show it behind the cover. The app renders a few frames before fading in,
            # so whatever is on screen (textures, shaders) is uploaded while still hidden. (prepareScene()
            # would upload the *whole* world at once, including parts far off-screen - a large memory spike.)
            self.scene.show()
            self.load_progress = (1.0, "Ready")
            self.loading = False
            self._load_stage = 0
            return task.done
        except Exception:
            import traceback
            traceback.print_exc()
            self.loading = False
            self._load_stage = 0
            self.scene.show()
            raise

    def _complete_enter(self, rebuild: bool) -> None:
        eco = self.eco
        if rebuild:
            if self.app.sim is None or getattr(self.app.sim, "eco_id", None) != eco.id:
                self.app.sim = Simulation.from_ecosystem(eco, seed=7)
                self.app.sim.eco_id = eco.id
            b = self.biome
            floor = (b.ground_height if b.underwater else
                     (lambda x, y, b=b: max(b.ground_height(x, y), b.terrain.water_level + 0.3)))
            self.cam = OrbitCamera(self.app.camera, floor, eco.world_size / 2,
                                   self.biome.underwater)
            cam_cfg = eco.visual.get("camera", {})
            self.cam.goal.update(pitch=float(cam_cfg.get("pitch", 20)), dist=float(cam_cfg.get("dist", 34)))
            self.cam.pitch, self.cam.dist = self.cam.goal["pitch"], self.cam.goal["dist"]
            self._build_hud()
        super().enter()
        lens = self.app.camLens
        lens.setFov(62)
        lens.setNearFar(0.3, 900)
        self._start_post()
        self.paused = False
        self._update_pause_button()
        self._narration_pending = True

    def on_revealed(self) -> None:
        """Called by the app once the transition has finished and the world is on screen."""
        if not getattr(self, "_narration_pending", False):
            return
        self._narration_pending = False
        eco = self.eco
        if self.app.settings.get("guided_mode", True):
            self.app.later(1.0, lambda: self.app.narrator.say(eco.narration["environment"]["id"]),
                                           "env-narration")
            if not self._hint_shown:
                self._hint_shown = True
                self.app.later(2.0, lambda: self.app.toast(
                    "Click any animal to follow it and learn about its species", 4.0), "env-hint")

    def _start_post(self) -> None:
        """Cinematic post-processing (AO, bloom, sun shafts, grade) for ecosystems that define it."""
        self._stop_post()
        b = self.biome
        if b is None or self.app.lite or os.environ.get("ECO_EXPLORE_POST", "").lower() == "off":
            return
        from ..world import render_pipeline as rp
        if rp.ACTIVE != "natural":
            return
        cfg = (b.cinematic or {}).get("post") if self.app.settings.get("cinematic_effects", True) else None
        scale = self._render_scale()
        if not cfg and scale <= 1.0:
            return                     # nothing to do: the window's own anti-aliasing is used
        from ..world import envlight
        from ..world.post import CinematicPost
        try:
            sun = envlight.sun_direction(b.vis.get("sun_hpr", (30, -45, 0)))
            self.post = CinematicPost(self.app, cfg, sun, msaa=0 if scale > 1.0 else 4, scale=scale)
        except Exception as exc:     # never let optional effects break the screen
            print(f"[eco-explore] cinematic effects unavailable ({exc})")
            self.post = None
        self._fps_watch = [0.0, 0]

    def _render_scale(self) -> float:
        """3D supersampling factor from the "3D sharpness" setting (macOS: Panda3D 1.10 draws at 1x
        on Retina screens, so rendering above window size and filtering down is how edges get crisp)."""
        if getattr(self, "_scale_override", None) is not None:
            return self._scale_override
        return {"standard": 1.0, "sharp": 1.5, "ultra": 2.0}.get(
            self.app.settings.get("render_quality", "sharp"), 1.5)

    def _watch_frame_rate(self, dt: float) -> None:
        """Dynamic resolution: if supersampling makes the frame rate drop, fall back to 1x."""
        post = getattr(self, "post", None)
        if post is None or post.scale <= 1.0 or dt <= 0:
            return
        acc = self._fps_watch
        acc[0] += dt
        acc[1] += 1
        if acc[0] < 4.0:
            return
        fps = acc[1] / acc[0]
        self._fps_watch = [0.0, 0]
        if fps < 38.0:
            self._scale_override = 1.0
            self._start_post()
            self.app.toast("3D sharpness lowered to keep the animation smooth")

    def _stop_post(self) -> None:
        if getattr(self, "post", None) is not None:
            self.post.destroy()
        self.post = None

    def exit(self) -> None:
        self.app.taskMgr.remove("env-load")
        if getattr(self, "loading", False):          # left mid-build: drop the half-built world
            self.loading = False
            self._load_stage = 0
            self._teardown_world()
            self.scene.show()
        self._stop_post()
        super().exit()
        self.app.taskMgr.remove("env-narration")
        self.app.taskMgr.remove("env-hint")
        self.app.setBackgroundColor(*theme.BG)
        self._keys.clear()

    def _teardown_world(self) -> None:
        for v in self.views.values():
            v.destroy()
        self.views.clear()
        self.selected_id = None
        if self.biome is not None:
            self.biome.destroy()
            self.biome = None
        w.destroy_children(self.ui)
        self.info = None

    # ---------------------------------------------------------------- HUD
    def _build_hud(self) -> None:
        a = self.app.getAspectRatio()
        acc = self.app.accent
        eco = self.eco
        # Edge shading so the logo, title, corner buttons, event feed and control bar stay legible over a
        # bright sky or sunlit ground: a soft dark band along the top and bottom of the whole window
        # (reaching past its edges, whatever its shape). Drawn first, behind every control.
        from direct.gui.DirectGui import DGG, DirectFrame
        from panda3d.core import TransparencyAttrib
        M = 3.0
        layers = (((-a - M, a + M, 0.42, 1.0), tx.vertical_gradient(8, 256, (0, 0, 0), (0, 0, 0), 0.62, 0.0), None),
                  ((-a - M, a + M, 1.0, 1.0 + M), None, (0, 0, 0, 0.62)),
                  ((-a - M, a + M, -1.0, -0.3), tx.vertical_gradient(8, 256, (0, 0, 0), (0, 0, 0), 0.0, 0.6), None),
                  ((-a - M, a + M, -1.0 - M, -1.0), None, (0, 0, 0, 0.6)),
                  # Left side: behind the title, population panel and event feed.
                  ((-a, -a + 1.3, -1.0 - M, 1.0 + M), tx.horizontal_fade(256, 8, (0, 0, 0), 0.45, 0.0, 1.2), None),
                  ((-a - M, -a, -1.0 - M, 1.0 + M), None, (0, 0, 0, 0.45)))
        for frame, tex, colour in layers:
            f = DirectFrame(parent=self.ui, frameSize=frame, frameTexture=tex, frameColor=colour or (1, 1, 1, 1),
                            state=DGG.DISABLED)
            f.setTransparency(TransparencyAttrib.MAlpha)

        # Title block (top-left, below logo).
        self.title_root = self.ui.attachNewNode("title")
        self.title_root.setPos(-a + 0.1, 0, 0.74)
        w.text(self.title_root, eco.region.upper(), (0, 0.02), theme.EYEBROW, theme.TEXT_DIM, "medium", shadow=True)
        w.text(self.title_root, eco.name, (0, -0.06), theme.H2, theme.TEXT, "light", shadow=True)
        self.day_text = w.text(self.title_root, "", (0, -0.12), theme.SMALL, theme.TEXT_DIM, "regular", shadow=True)

        # Population panel (left).
        ph = 0.16 + len(eco.species) * 0.075
        self.pop_panel = w.panel(self.ui, 0.62, ph, (-a + 0.1, 0.5), radius=0.03, fill=theme.SURFACE,
                                 anchor="topleft")
        w.text(self.pop_panel, "LIVE POPULATION", (0.04, -0.06), theme.EYEBROW, theme.TEXT_DIM, "medium")
        w.text(self.pop_panel, "SIMULATED", (0.58, -0.06), theme.EYEBROW * 0.85, acc, "semibold", "right")
        self.pop_rows = {}
        y = -0.13
        for idx, s in enumerate(eco.species):
            chart_col = hex_to_rgb(species_color(idx))
            dot = w.image(self.pop_panel, tx.circle(24, chart_col + (1,)), 0.018, 0.018, (0.05, y + 0.008))
            name = w.Button(self.pop_panel, s.name, self._cycle_species, (0.24, y + 0.008), 0.36, 0.06, "ghost",
                            extra_args=[s.id], uppercase=False, text_scale=theme.SMALL * 0.95, align="left",
                            font="regular")
            count = w.text(self.pop_panel, "0", (0.58, y), theme.SMALL, theme.TEXT, "semibold", "right")
            bar = w.Bar(self.pop_panel, (0.08, y - 0.03), 0.5, 0.0, chart_col, 0.005)
            self.pop_rows[s.id] = (count, bar)
            y -= 0.075
        self.state_text = w.text(self.pop_panel, "", (0.04, -ph + 0.04), theme.EYEBROW, theme.TEXT_DIM, "medium")

        # Event feed (bottom-left).
        self.feed_root = self.ui.attachNewNode("feed")
        self.feed_root.setPos(-a + 0.1, 0, -0.55)

        # Control bar (bottom centre).
        bar_w = 1.34
        cb = w.panel(self.ui, bar_w, 0.12, (0, -0.88), radius=0.06, fill=theme.SURFACE)
        self.control_bar = cb
        x = -bar_w / 2 + 0.08
        w.IconButton(cb, "globe", self._back_to_globe, (x, 0), 0.085, tooltip="Back to globe")
        x += 0.11
        self.pause_btn = w.IconButton(cb, "pause", self.toggle_pause, (x, 0), 0.085)
        x += 0.25
        self.speed_ctl = w.Segmented(cb, [f"{s}x" for s in SPEEDS], (x, 0), self._set_speed, 0.085, 0.07, self.speed_idx, acc)
        x += 0.28
        w.Button(cb, "+10 days", self._advance, (x, 0), 0.2, 0.08, "glass", uppercase=False, text_scale=theme.SMALL)
        x += 0.24
        self.cine_btn = w.IconButton(cb, "eye", self._toggle_cinematic, (x, 0), 0.085)
        x += 0.1
        w.IconButton(cb, "replay", self._replay_narration, (x, 0), 0.085)
        x = bar_w / 2 - 0.14
        w.Button(cb, "Lab", self._open_lab, (x, 0), 0.2, 0.08, w.accent_style(acc), icon="lab", text_scale=theme.SMALL)

        # Selection ring (3D).
        from panda3d.core import CardMaker, TransparencyAttrib
        cm = CardMaker("sel-ring")
        cm.setFrame(-1.2, 1.2, -1.2, 1.2)
        self.sel_ring = self.scene.attachNewNode(cm.generate())
        self.sel_ring.setP(-90)
        self.sel_ring.setTexture(tx.ring(128, 3, (acc[0], acc[1], acc[2], 1), glow=0.6))
        self.sel_ring.setTransparency(TransparencyAttrib.MAlpha)
        self.sel_ring.setLightOff()
        self.sel_ring.setShaderOff()
        self.sel_ring.setDepthWrite(False)
        self.sel_ring.setBin("fixed", 20)
        self.sel_ring.hide()

    def on_resize(self) -> None:
        selected = self.selected_id
        ring = self.sel_ring
        w.destroy_children(self.ui)
        self.info = None
        self._feed_items = []
        if ring is not None:
            ring.removeNode()
        self._build_hud()
        self._update_pause_button()
        if selected is not None:
            self.select(selected)

    # ------------------------------------------------------------ controls
    def toggle_pause(self) -> None:
        self.paused = not self.paused
        self._update_pause_button()
        self.app.toast("Simulation paused" if self.paused else "Simulation running", 1.4)

    def _update_pause_button(self) -> None:
        if hasattr(self, "pause_btn"):
            self.pause_btn.set_icon("play" if self.paused else "pause")

    def _set_speed(self, i: int) -> None:
        self.speed_idx = i

    def _advance(self) -> None:
        """Fast-forward ten simulated days (in small steps so views stay in sync)."""
        self.app.sim.step(10)
        self.app.toast("Advanced 10 days", 1.4)

    def _water_spots(self) -> list[tuple[float, float, float]]:
        """Centres and rough radii of the open-water areas inside the explorable area."""
        if getattr(self, "_spots", None) is not None and self._spots[0] == self.eco.id:
            return self._spots[1]
        t = self.biome.terrain
        half = self.eco.world_size / 2
        cells = [(x, y) for x in range(int(-half), int(half), 2) for y in range(int(-half), int(half), 2)
                 if t.height_at(x, y) < t.water_level - 0.3]
        spots: list[list] = []
        for (x, y) in cells:                       # tiny clustering: join cells within 12 m
            for sp in spots:
                if (x - sp[0] / sp[2]) ** 2 + (y - sp[1] / sp[2]) ** 2 < 144:
                    sp[0] += x; sp[1] += y; sp[2] += 1
                    break
            else:
                spots.append([x, y, 1])
        out = [(sx / n, sy / n, max(4.0, (n * 4 / 3.1416) ** 0.5)) for sx, sy, n in spots if n >= 4]
        out.sort(key=lambda s: s[0] ** 2 + s[1] ** 2)
        self._spots = (self.eco.id, out)
        return out

    def eye_level_view(self) -> None:
        """Low, eye-level shot across a waterhole towards the low sun (key V); cycles through spots."""
        if self.biome is None or self.cam is None:
            return
        self._eye_idx = getattr(self, "_eye_idx", -1) + 1
        if self.biome.underwater:
            self._eye_level_underwater()
            return
        spots = self._water_spots()
        if spots:
            x, y, r = spots[self._eye_idx % len(spots)]
        else:
            x, y, r = 0.0, 0.0, 6.0
        h = float(self.eco.visual.get("sun_hpr", (30, -45, 0))[0])
        # Camera opposite the sun's light direction (looking towards the sun) but turned 30 degrees for side light.
        yaw = (math.degrees(math.atan2(-math.sin(math.radians(h)), -math.cos(math.radians(h)))) + 180 + 30) % 360
        self.cam.cinematic = False
        self.cam.follow = None
        z = max(self.biome.terrain.water_level, self.biome.ground_height(x, y)) + 1.3
        self.cam.focus(x, y, z, dist=r + 7)
        self.cam.goal.update(pitch=6.0, yaw=yaw)

    def _eye_level_underwater(self) -> None:
        """Diver's-eye view: hover 1.6 m above the seabed beside a reef feature, looking along the reef."""
        scans = getattr(self.biome, "scans", None)
        feats = []
        if scans is not None:
            feats = [p for p in scans.placed.get("rocks", []) if p[0] ** 2 + p[1] ** 2 < 30 ** 2][:60]
        rng = __import__("random").Random(self._eye_idx * 7 + 3)
        if feats:
            x, y, _ = feats[rng.randrange(len(feats))]
        else:
            a = self._eye_idx * 1.9
            x, y = math.cos(a) * 12, math.sin(a) * 12
        yaw = (self._eye_idx * 97 + 20) % 360
        self.cam.cinematic = False
        self.cam.follow = None
        z = self.biome.ground_height(x, y) + 1.6
        self.cam.focus(x, y, z, dist=7.0)
        self.cam.goal.update(pitch=8.0, yaw=yaw)

    def _toggle_cinematic(self) -> None:
        self.cam.cinematic = not self.cam.cinematic
        self.app.toast("Cinematic orbit on" if self.cam.cinematic else "Cinematic orbit off", 1.4)

    def _replay_narration(self) -> None:
        n = self.app.narrator
        if n.speaking or n.last_line:
            n.replay()
        else:
            n.say(self.eco.narration["environment"]["id"], force=True)

    def _open_lab(self) -> None:
        self.app.show_screen("lab", loading="Opening the simulation laboratory", eco_id=self.eco.id)

    def _back_to_globe(self) -> None:
        self.app.show_screen("globe", loading="Returning to the globe", select=self.eco.id)

    def _cycle_species(self, species_id: str) -> None:
        """Clicking a species name selects the nearest living member of it."""
        sim = self.app.sim
        members = [o for o in sim.organisms if o.alive and o.species.id == species_id]
        if not members:
            self.app.toast(f"No {self.eco.species_by_id(species_id).name} alive right now", 2.0)
            return
        cx, cy, _ = self.cam.target
        members.sort(key=lambda o: (o.x - cx) ** 2 + (o.y - cy) ** 2)
        idx = 0
        if self.selected_id is not None:
            ids = [o.id for o in members]
            if self.selected_id in ids:
                idx = (ids.index(self.selected_id) + 1) % len(ids)
        self.select(members[idx].id)

    # ----------------------------------------------------------- selection
    def select(self, org_id: int | None) -> None:
        self.selected_id = org_id
        if self.info is not None:
            self.info.destroy()
            self.info = None
        self.narrate_btn = None
        if org_id is None:
            cur = self.app.narrator.current
            if cur is not None and "_sp_" in cur.id:
                self.app.narrator.stop()                 # closing the animal's card ends its narration
            self.cam.follow = None
            self.sel_ring.hide()
            return
        org = self.app.sim.organism_by_id(org_id)
        if org is None:
            return
        self._build_info(org)
        view = self.views.get(org_id)
        if view is not None:
            self.cam.follow = lambda v=view: (tuple(v.np.getPos()) if not v.np.isEmpty() else None)
            self.cam.goal["dist"] = max(9.0, min(self.cam.goal["dist"], 20.0) * view.model.species.scale)
            if view.zone == "canopy":
                # Tree-dwellers: come in close and look up at them from just below the crown, where there
                # are branches and sky behind them rather than a wall of leaves in front.
                self.cam.goal["dist"] = 6.0
                self.cam.goal["pitch"] = -12.0
            elif self.cam.goal["pitch"] < 5.0:
                self.cam.goal["pitch"] = 18.0
        self.app.audio.play_sfx("select", 0.4)
        cur = self.app.narrator.current
        new_line = self.eco.narration["species"].get(org.species.id)
        if cur is not None and "_sp_" in cur.id and (new_line is None or cur.id != new_line["id"]):
            self.app.narrator.stop()                     # the previous animal's line never talks over this one
        if self.app.settings.get("guided_mode", True):
            line = self.eco.narration["species"].get(org.species.id)
            if line:
                n = self.app.narrator
                cur = n.current
                if cur is None or "_sp_" in cur.id:     # nothing playing, or another animal's line
                    n.say(line["id"])
                else:                                   # let the current sentence finish first
                    n.queue = [q for q in n.queue if "_sp_" not in q.id]
                    n.say(line["id"], interrupt=False)

    def _build_info(self, org) -> None:
        a = self.app.getAspectRatio()
        sp = org.species
        acc = self.app.accent
        pw, ph = 0.86, 1.18
        p = w.panel(self.ui, pw, ph, (a - pw / 2 - 0.08, 0.12), radius=0.035, fill=theme.SURFACE)
        self.info = p
        L = -pw / 2 + 0.05
        T = ph / 2
        w.IconButton(p, "close", lambda: self.select(None), (pw / 2 - 0.06, T - 0.06), 0.055)
        img = tx.circular_image(self.app.species_image(self.eco.id, sp), w.px(0.16), (1, 1, 1, 0.4), 1)
        w.image(p, tx.pil_to_texture(img, "sp"), 0.16, 0.16, (L + 0.08, T - 0.13))
        w.text(p, sp.role.upper(), (L + 0.19, T - 0.09), theme.EYEBROW, acc, "semibold")
        w.text(p, sp.name, (L + 0.19, T - 0.15), theme.H3, theme.TEXT, "regular", wrap=0.52 / theme.H3)
        w.text(p, sp.scientific_name, (L + 0.19, T - 0.2), theme.SMALL * 0.9, theme.TEXT_DIM, "thin")
        info = sp.info
        y = T - 0.3
        rows = [("Status (IUCN)", info.get("status", "-")), ("Diet", info.get("diet", "-")),
                ("Size", info.get("size", "-"))]
        for label, value in rows:
            w.text(p, label.upper(), (L, y), theme.EYEBROW * 0.85, theme.TEXT_FAINT, "medium")
            w.text(p, value, (L + 0.26, y), theme.SMALL * 0.9, theme.TEXT, "regular", wrap=0.5 / (theme.SMALL * 0.9))
            y -= 0.065
        w.text(p, info.get("fact", ""), (L, y - 0.01), theme.SMALL * 0.9, theme.TEXT_DIM, "regular",
               wrap=(pw - 0.1) / (theme.SMALL * 0.9))
        y -= 0.13
        # Live individual state (simulation).
        sep = w.panel(p, pw - 0.1, 0.002, (0, y + 0.02), radius=0.001, fill=(1, 1, 1, 0.1), border=None, highlight=0)
        w.text(p, f"THIS INDIVIDUAL  ·  #{org.id}", (L, y - 0.03), theme.EYEBROW, theme.TEXT_DIM, "medium")
        self.info_state = w.text(p, "", (L, y - 0.095), theme.H3 * 0.8, theme.TEXT, "regular")
        w.text(p, "ENERGY", (L, y - 0.16), theme.EYEBROW * 0.85, theme.TEXT_FAINT, "medium")
        self.info_energy = w.Bar(p, (L + 0.2, y - 0.152), pw - 0.32, org.energy_fraction, acc, 0.01)
        self.info_details = w.text(p, "", (L, y - 0.22), theme.SMALL * 0.88, theme.TEXT_DIM, "regular")
        by = -T + 0.07
        w.Button(p, "Follow", self._follow_selected, (L + 0.17, by), 0.32, 0.075, "glass", icon="follow",
                 text_scale=theme.SMALL * 0.9)
        self.narrate_btn = w.Button(p, "Narrate", self._narrate_species, (L + 0.52, by), 0.32, 0.075, "glass",
                                    icon="speaker", text_scale=theme.SMALL * 0.9, extra_args=[sp.id])
        self._narrate_species_id = sp.id
        self._sync_narrate_button()
        w.slide_in(p, 0.05, 0.35)

    def _follow_selected(self) -> None:
        view = self.views.get(self.selected_id)
        if view is not None:
            self.cam.follow = lambda v=view: (tuple(v.np.getPos()) if not v.np.isEmpty() else None)

    def _clear_view_to_selected(self) -> None:
        """Following a monkey or a bird in the canopy put the camera inside the leaves: all you saw was
        foliage. While a tree or sky animal is followed, plants dissolve out to just short of it (the
        same screen-door dissolve that stops leaves blocking the lens), so the animal stays in view."""
        scans = getattr(self.biome, "scans", None)
        if scans is None or getattr(scans, "root", None) is None or scans.root.isEmpty():
            return
        fade = 2.0
        view = self.views.get(self.selected_id) if self.selected_id is not None else None
        if view is not None and self.cam.follow is not None and view.zone in ("canopy", "air") \
                and not view.np.isEmpty():
            cam = self.cam.camera.getPos(self.app.render)
            d = (view.np.getPos(self.app.render) - cam).length()
            fade = max(2.0, min(14.0, d * 0.95))
        if abs(fade - getattr(self, "_near_fade", 2.0)) > 0.05:
            self._near_fade = fade
            scans.root.setShaderInput("near_fade", fade)

    def _narrate_species(self, species_id: str) -> None:
        """The Narrate button is a play / stop control for the selected animal's own line."""
        line = self.eco.narration["species"].get(species_id)
        if not line:
            return
        n = self.app.narrator
        if n.current is not None and n.current.id == line["id"]:
            n.stop()                                     # pressed while this animal's line plays: stop it
        else:
            n.stop()                                     # never two voices: end whatever was playing
            n.say(line["id"], force=True)
        self._sync_narrate_button()

    def _species_line_playing(self) -> bool:
        sid = getattr(self, "_narrate_species_id", None)
        line = self.eco.narration["species"].get(sid) if (sid and self.eco) else None
        cur = self.app.narrator.current
        return bool(line and cur is not None and cur.id == line["id"])

    def _sync_narrate_button(self) -> None:
        """Show whether the selected animal's narration is playing: accent-coloured "Stop" while it is."""
        btn = getattr(self, "narrate_btn", None)
        if btn is None or self.info is None or btn.isEmpty():
            return
        playing = self._species_line_playing()
        if playing == getattr(btn, "_playing", None):
            return
        btn._playing = playing
        btn["text"] = "Stop" if playing else "Narrate"
        if playing:
            a = self.app.accent
            btn.restyle((a[0], a[1], a[2], 0.95), (a[0], a[1], a[2], 1.0), (1, 1, 1, 0.0))
        else:
            btn.restyle(*w.STYLES["glass"])

    def _update_info(self) -> None:
        if self.info is None or self.selected_id is None:
            return
        self._sync_narrate_button()
        org = self.app.sim.organism_by_id(self.selected_id)
        if org is None or not org.alive:
            self.info_state.setText("No longer alive")
            self.info_state["fg"] = theme.DANGER
            self.info_details.setText("This individual has died. Select another animal.")
            self.sel_ring.hide()
            self.cam.follow = None
            return
        self.info_state.setText(org.state)
        self.info_energy.set(org.energy_fraction, theme.POSITIVE if org.energy_fraction > 0.4 else theme.WARNING)
        stage = "Adult" if org.is_adult else "Juvenile"
        self.info_details.setText(
            f"{stage} · age {org.age:.0f} days · generation {org.generation}\n"
            f"Offspring {org.offspring}" + (f" · prey caught {org.kills}" if org.species.diet else ""))

    # --------------------------------------------------------------- input
    def _key(self, key: str, down: bool) -> None:
        if not self.active:
            return
        if down:
            self._keys.add(key)
        else:
            self._keys.discard(key)

    def on_key(self, key: str) -> bool:
        if key == " ":
            self.toggle_pause()
            return True
        if key == "f" and self.selected_id is not None:
            self._follow_selected()
            return True
        if key == "l":
            self._open_lab()
            return True
        if key == "c":
            self._toggle_cinematic()
            return True
        if key == "v":
            self.eye_level_view()
            return True
        if key in ("1", "2", "3", "4"):
            self.speed_ctl.select(int(key) - 1, notify=True)
            return True
        return False

    def on_escape(self) -> bool:
        if self.selected_id is not None:
            self.select(None)
        else:
            self._back_to_globe()
        return True

    def on_mouse_down(self, button: int) -> None:
        self._mouse_down = (button, self.app.mouse_pos())
        self._last_mouse = self.app.mouse_pos()
        self._drag = False

    def on_mouse_up(self, button: int) -> None:
        if self._mouse_down and self._mouse_down[0] == 1 and not self._drag:
            self._pick()
        self._mouse_down = None

    def on_wheel(self, direction: int) -> None:
        self.cam.zoom(0.88 if direction > 0 else 1.14)

    def help_lines(self):
        return [("Drag", "Orbit the camera"), ("Scroll", "Zoom"), ("W A S D / arrows", "Move around"),
                ("Q / E", "Rotate"), ("Click animal", "Select & follow"), ("Space", "Pause / resume simulation"),
                ("1 – 4", "Simulation speed"), ("C", "Cinematic orbit"), ("L", "Open the Simulation Lab")]

    def _pick(self) -> None:
        m = self.app.mouse_pos()
        if m is None:
            return
        a = self.app.getAspectRatio()
        best, best_d = None, 0.08
        lens = self.app.camLens
        for oid, view in self.views.items():
            p3 = view.np.getPos(self.app.cam)
            if p3.y <= 0:
                continue
            p2 = Point2()
            if not lens.project(p3 + Point3(0, 0, view.model.height * 0.5), p2):
                continue
            d = math.hypot((p2.x - m[0]) * a, p2.y - m[1])
            size_bonus = 0.03 * view.model.species.scale * 20 / max(5.0, p3.y)
            if d < best_d + size_bonus and (best is None or d < best_d):
                best, best_d = oid, d
        self.select(best)

    # -------------------------------------------------------------- update
    def update(self, dt: float) -> None:
        if self.biome is None or getattr(self, "loading", False):
            return
        self.t += dt
        sim = self.app.sim
        if not self.paused:
            sim.step(dt * DAYS_PER_SECOND * SPEEDS[self.speed_idx])
        # Camera input.
        if self._mouse_down is not None:
            m = self.app.mouse_pos()
            if m and self._last_mouse:
                dx, dy = m[0] - self._last_mouse[0], m[1] - self._last_mouse[1]
                if abs(dx) + abs(dy) > 0.002 or self._drag:
                    if not self._drag and self._mouse_down[1] and \
                            math.hypot(m[0] - self._mouse_down[1][0], m[1] - self._mouse_down[1][1]) > 0.01:
                        self._drag = True
                    if self._drag:
                        self.cam.rotate(-dx * 140, -dy * 70)
            self._last_mouse = m
        fwd = (("w" in self._keys or "arrow_up" in self._keys) - ("s" in self._keys or "arrow_down" in self._keys))
        right = (("d" in self._keys or "arrow_right" in self._keys) - ("a" in self._keys or "arrow_left" in self._keys))
        if fwd or right:
            self.cam.pan(fwd * dt, right * dt)
        if "q" in self._keys:
            self.cam.rotate(-60 * dt, 0)
        if "e" in self._keys:
            self.cam.rotate(60 * dt, 0)
        self.cam.update(dt)
        self._clear_view_to_selected()
        self.biome.update(dt, self.cam.position())
        if getattr(self, "post", None) is not None:
            self.post.update()
            self._watch_frame_rate(globalClock.getDt())  # noqa: F821 - real frame time
        self._sync_views(dt)
        self._update_hud()
        self._update_info()

    def _sync_views(self, dt: float) -> None:
        sim = self.app.sim
        alive_ids = set()
        for org in sim.organisms:
            if not org.alive:
                continue
            alive_ids.add(org.id)
            view = self.views.get(org.id)
            if view is None:
                view = CreatureView(self.scene, org, self.eco.id, self.biome)
                self.views[org.id] = view
            view.place(org, dt, t=self.t)
            view.animate(dt, org, not self.paused)
        for oid in list(self.views):
            if oid not in alive_ids:
                self.views.pop(oid).destroy()
        if self.selected_id is not None and self.selected_id in self.views:
            v = self.views[self.selected_id]
            p = v.np.getPos()
            self.sel_ring.show()
            g = self.biome.ground_height(p.x, p.y)
            self.sel_ring.setPos(p.x, p.y, (g + 0.08) if v.zone == "land" else p.z - 0.2)
            self.sel_ring.setScale(max(0.8, v.model.species.scale * 1.3))
        else:
            self.sel_ring.hide()

    def _update_hud(self) -> None:
        sim = self.app.sim
        counts = sim.population_counts()
        for sid, (count, bar) in self.pop_rows.items():
            c = counts.get(sid, 0)
            count.setText(str(c))
            bar.set(c / max(1, sim.species[sid].max_population))
        state, _ = sim.health_label()
        self.state_text.setText(f"STATE  ·  {state.upper()}")
        status = "PAUSED" if self.paused else f"{SPEEDS[self.speed_idx]}x"
        self.day_text.setText(f"Day {sim.day:.0f}   ·   {sim.conditions.temperature:.0f}°C   ·   {status}")
        # Event feed: show the newest few events.
        events = list(sim.events)
        if events and (not self._feed_items or events[-1] is not self._feed_items[-1][0]):
            for item in self._feed_items:
                w.destroy_node(item[1])
            self._feed_items = []
            for i, ev in enumerate(events[-4:]):
                np_ = self.feed_root.attachNewNode("ev")
                y = -i * 0.055
                dot = w.image(np_, tx.circle(16, EVENT_COLORS.get(ev.kind, theme.ACCENT)), 0.012, 0.012, (0, y + 0.008))
                w.text(np_, f"Day {ev.day:.0f}  ·  {ev.text}", (0.025, y), theme.SMALL * 0.88, theme.TEXT, "regular",
                       shadow=True)
                np_.setAlphaScale(0.45 + 0.55 * (i + 1) / min(4, len(events)))
                self._feed_items.append((ev, np_))
