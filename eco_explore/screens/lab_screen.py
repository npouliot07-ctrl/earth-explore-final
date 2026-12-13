"""Screen 4 - Ecosystem Simulation Laboratory.

Scenario A is the same live simulation shown in the 3D environment. Scenario B
is an optional control/comparison run from the same random seed, so any
difference between the two is caused by the conditions the user changed.
"""

from __future__ import annotations

import numpy as np
from direct.gui.DirectGui import DirectFrame
from panda3d.core import Texture, TransparencyAttrib

from ..analytics import explain
from ..analytics.charts import LabCharts, hex_to_rgb, species_color
from ..simulation import ScenarioLab, Simulation
from ..simulation.stats import shannon_index
from ..ui import textures as tx
from ..ui import theme
from ..ui import widgets as w
from .base import Screen

DAYS_PER_SECOND = 0.5
FRAME_BUDGET = 0.03          # seconds of simulation work per frame (keeps the UI smooth)
CHART_INTERVAL = 0.45        # seconds between chart redraws


class LabScreen(Screen):
    name = "lab"
    uses_3d = False

    @property
    def music(self):
        # Keep the ecosystem's track playing: going 3D world -> Lab -> 3D world never restarts the music.
        return self.eco.audio.get("music") if getattr(self, "eco", None) else None

    def __init__(self, app) -> None:
        super().__init__(app)
        self.eco = None
        self.lab: ScenarioLab | None = None
        self.running = True
        self.speed = 4.0
        self.active_tab = 0
        self.pending_days = 0.0
        self.charts: LabCharts | None = None
        self.chart_tex: Texture | None = None
        self._chart_timer = 0.0
        self._dirty = True
        self._narrated: set = set()

    @property
    def ambient(self):
        return self.eco.audio.get("ambient") if self.eco else None

    # ---------------------------------------------------------- lifecycle
    def enter(self, eco_id: str | None = None, **kwargs) -> None:
        eco = self.app.eco_by_id.get(eco_id) or self.app.current_eco
        self.eco = eco
        self.app.current_eco = eco
        self.app.set_accent(eco.visual.get("accent", theme.ACCENT))
        if self.app.sim is None or getattr(self.app.sim, "eco_id", None) != eco.id:
            self.app.sim = Simulation.from_ecosystem(eco, seed=7)
            self.app.sim.eco_id = eco.id
        if self.lab is None or self.lab.a.sim is not self.app.sim:
            self.lab = ScenarioLab(self.app.sim, eco)
            self.active_tab = 0
        super().enter()
        self.scene.hide()
        self.app.set_backdrop(None)
        self.app.setBackgroundColor(0.035, 0.04, 0.045, 1)
        self._build()
        self._dirty = True
        if self.app.settings.get("guided_mode", True):
            lines = []
            if "lab_intro" not in self._narrated:
                lines.append("lab_intro")
            lid = eco.narration.get("lab", {}).get("id")
            if lid and lid not in self._narrated:
                lines.append(lid)
            for i, lid in enumerate(lines):
                self._narrated.add(lid)
                self.app.narrator.say(lid, interrupt=(i == 0))

    def exit(self) -> None:
        super().exit()
        w.destroy_children(self.ui)
        if self.charts is not None:
            self.charts.close()
            self.charts = None

    def on_resize(self) -> None:
        if self.charts is not None:
            self.charts.close()
        self._build()
        self._dirty = True

    # -------------------------------------------------------------- layout
    def _build(self) -> None:
        w.destroy_children(self.ui)
        a = self.app.getAspectRatio()
        acc = self.app.accent
        eco = self.eco
        # --- left control panel
        cw, ch = 0.80, 1.74
        cx = -a + 0.08 + cw / 2
        cp = w.panel(self.ui, cw, ch, (cx, -0.02), radius=0.035, fill=theme.SURFACE)
        self.control_panel = cp
        L = -cw / 2 + 0.05
        T = ch / 2
        W = cw - 0.1
        w.text(cp, "SIMULATION LAB", (L, T - 0.08), theme.EYEBROW, theme.TEXT_DIM, "medium")
        w.text(cp, eco.name, (L, T - 0.16), theme.H3 * 1.1, theme.TEXT, "regular")
        badge = w.panel(cp, 0.3, 0.05, (cw / 2 - 0.2, T - 0.075), radius=0.025, fill=(acc[0], acc[1], acc[2], 0.16),
                        border=(acc[0], acc[1], acc[2], 0.4), highlight=0)
        w.text(badge, "MODEL OUTPUT", (0, -0.008), theme.EYEBROW * 0.8, acc, "semibold", "center")

        # Scenario tabs + compare toggle.
        y = T - 0.26
        self.tabs = w.Segmented(cp, ["Scenario A", "Scenario B"], (L + 0.215, y), self._select_tab, 0.21, 0.065,
                                self.active_tab, acc)
        self.compare_toggle = w.Toggle(cp, "Compare", (L + 0.47, y), self.lab.compare, self._set_compare, W - 0.47, acc)
        self.tab_note = w.text(cp, "", (L, y - 0.07), theme.SMALL * 0.82, theme.TEXT_FAINT, "regular",
                               wrap=W / (theme.SMALL * 0.82))

        # Condition sliders.
        lo, hi = eco.temperature_range
        y -= 0.2
        self.s_temp = w.Slider(cp, "Temperature", (L, y), W, (lo, hi), 0, self._on_temp,
                               lambda v: f"{v:.1f} °C", acc)
        y -= 0.12
        self.s_water = w.Slider(cp, "Water availability", (L, y), W, (0, 2), 1, self._on_water,
                                lambda v: f"{v * 100:.0f}%", acc)
        y -= 0.12
        self.s_food = w.Slider(cp, "Food availability", (L, y), W, (0, 2), 1, self._on_food,
                               lambda v: f"{v * 100:.0f}%", acc)
        y -= 0.12
        self.s_pop = w.Slider(cp, "Initial population (on reset)", (L, y), W, (0.25, 3), 1, None,
                              lambda v: f"{v * 100:.0f}%", acc)
        y -= 0.12
        self.s_speed = w.Slider(cp, "Simulation speed", (L, y), W, (1, 20), self.speed, self._on_speed,
                                lambda v: f"{v:.0f}x  ·  {v * DAYS_PER_SECOND:.1f} days/s", acc)

        # Actions.
        y -= 0.13
        top = max((s for s in eco.species if s.diet), key=lambda s: len(s.diet))
        self.pred_btn = w.Button(cp, f"+3 {top.name}", self._add_predators, (L + W * 0.25, y), W * 0.48, 0.07,
                                 "glass", icon="plus", uppercase=False, text_scale=theme.SMALL * 0.85)
        self.immig = w.Toggle(cp, "Immigration", (L + W * 0.53, y), True, self._set_immigration, W * 0.47, acc)
        y -= 0.1
        self.run_btn = w.Button(cp, "Pause", self.toggle_run, (L + W * 0.16, y), W * 0.31, 0.075, w.accent_style(acc),
                                icon="pause", uppercase=False, text_scale=theme.SMALL * 0.9)
        w.Button(cp, "+30 days", self._advance, (L + W * 0.5, y), W * 0.31, 0.075, "glass", icon="forward",
                 uppercase=False, text_scale=theme.SMALL * 0.9)
        w.Button(cp, "Reset", self.reset, (L + W * 0.84, y), W * 0.31, 0.075, "glass", icon="reset",
                 uppercase=False, text_scale=theme.SMALL * 0.9)
        y -= 0.1
        w.Button(cp, "3D environment", self._back_env, (L + W * 0.25, y), W * 0.48, 0.07, "ghost", icon="eye",
                 uppercase=False, text_scale=theme.SMALL * 0.85)
        w.Button(cp, "Globe", self._back_globe, (L + W * 0.75, y), W * 0.48, 0.07, "ghost", icon="globe",
                 uppercase=False, text_scale=theme.SMALL * 0.85)
        y -= 0.1
        w.text(cp, "SUGGESTED EXPERIMENT", (L, y), theme.EYEBROW * 0.85, theme.TEXT_DIM, "medium")
        w.text(cp, eco.narration.get("lab", {}).get("text", ""), (L, y - 0.045), theme.SMALL * 0.82, theme.TEXT,
               "regular", wrap=W / (theme.SMALL * 0.82))
        self.status = w.text(cp, "", (L, -T + 0.05), theme.SMALL * 0.82, theme.TEXT_FAINT, "regular")

        # --- chart panel
        gx0 = -a + 0.08 + cw + 0.04
        gw = a - 0.08 - gx0
        gh = 1.12
        gp = w.panel(self.ui, gw, gh, (gx0 + gw / 2, 0.85 - gh / 2), radius=0.035, fill=theme.SURFACE)
        self.chart_w, self.chart_h = gw - 0.04, gh - 0.04
        self.chart_px = (w.px(self.chart_w), w.px(self.chart_h))
        self.charts = LabCharts(*self.chart_px)
        self.chart_tex = Texture("lab-charts")
        self.chart_tex.setup2dTexture(self.chart_px[0], self.chart_px[1], Texture.TUnsignedByte, Texture.FRgba8)
        # Clamp: with the default repeat wrap, filtering blended the bottom axis labels into the top edge.
        self.chart_tex.setWrapU(Texture.WMClamp)
        self.chart_tex.setWrapV(Texture.WMClamp)
        self.chart_frame = DirectFrame(parent=gp, frameSize=(-self.chart_w / 2, self.chart_w / 2, -self.chart_h / 2,
                                                             self.chart_h / 2), frameTexture=self.chart_tex,
                                       frameColor=(1, 1, 1, 1))
        self.chart_frame.setPythonTag("ui_data", True)      # chart image: colour encodes species

        # --- metrics row
        my = 0.85 - gh - 0.04
        mh = 0.85 + my - 0.08 - 0.85
        mh = my - (-0.89)
        mw = gw
        mp = w.panel(self.ui, mw, mh, (gx0 + mw / 2, my - mh / 2), radius=0.035, fill=theme.SURFACE)
        self.metrics_panel = mp
        self.metric_texts = {}
        ML = -mw / 2 + 0.05
        MT = mh / 2
        cols = [("DAY", "day"), ("POPULATION", "pop"), ("BIRTHS", "births"), ("DEATHS", "deaths"),
                ("BIODIVERSITY H′", "h"), ("PLANT FOOD", "food"), ("STATE", "state")]
        colw = (mw - 0.36 - 0.1) / len(cols)
        w.text(mp, "A", (ML, MT - 0.11), theme.SMALL, theme.TEXT, "semibold")
        w.text(mp, "B", (ML, MT - 0.19), theme.SMALL, theme.TEXT_FAINT, "semibold")
        for i, (label, key) in enumerate(cols):
            x = ML + 0.06 + i * colw
            w.text(mp, label, (x, MT - 0.05), theme.EYEBROW * 0.8, theme.TEXT_DIM, "medium", fit=colw - 0.012)
            self.metric_texts[("A", key)] = w.text(mp, "-", (x, MT - 0.11), theme.SMALL, theme.TEXT, "regular")
            self.metric_texts[("B", key)] = w.text(mp, "-", (x, MT - 0.19), theme.SMALL, theme.TEXT_DIM, "regular")
        # What changed recently, and why - read from the model's own records (eco_explore/analytics/explain.py).
        wy = MT - 0.27
        w.text(mp, "WHAT CHANGED IN THE LAST 10 SIMULATED DAYS", (ML, wy), theme.EYEBROW * 0.8, theme.TEXT_DIM, "medium",
               fit=mw - 0.36 - 0.14)
        self.explain_w = mw - 0.36 - 0.14
        self._explain_top = wy - 0.055
        self._explain_floor = -mh / 2 + 0.03
        self.explain_texts = []
        for k in range(4):
            self.explain_texts.append(w.text(mp, "", (ML, wy - 0.055 - k * 0.048), theme.SMALL * 0.88, theme.TEXT,
                                             "regular", wrap=self.explain_w / max(theme.SMALL * 0.88, theme.MIN_TEXT)))
        # Real-world reference box (clearly separated from model output).
        rx = mw / 2 - 0.36 / 2 - 0.03
        rb = w.panel(mp, 0.36, mh - 0.06, (rx, 0), radius=0.022, fill=(1, 1, 1, 0.04), border=(1, 1, 1, 0.1),
                     highlight=0)
        ref = eco.reference
        w.text(rb, "REAL-WORLD REFERENCE", (-0.16, (mh - 0.06) / 2 - 0.045), theme.EYEBROW * 0.75, theme.TEXT_DIM, "medium")
        w.text(rb, f"{ref.get('avg_temperature', '')}\n{ref.get('area', '')}", (-0.16, (mh - 0.06) / 2 - 0.09),
               theme.EYEBROW * 0.85, theme.TEXT, "regular", wrap=0.32 / (theme.EYEBROW * 0.85))
        note, ns = "Published figures - not simulated", theme.EYEBROW * 0.7
        extra = 0.0 if w.text_width(note, ns) <= 0.32 else max(ns, theme.MIN_TEXT) * 1.2   # wraps: lift line 1
        w.text(rb, note, (-0.16, -(mh - 0.06) / 2 + 0.025 + extra), ns, theme.TEXT_FAINT, "regular", fit=0.32)
        self._sync_sliders()
        self._update_run_button()

    # ----------------------------------------------------------- scenarios
    def _current(self) -> Simulation:
        if self.active_tab == 1 and self.lab.b is not None and self.lab.compare:
            return self.lab.b.sim
        return self.lab.a.sim

    def _select_tab(self, i: int) -> None:
        if i == 1 and not self.lab.compare:
            self.tabs.select(0)
            self.app.toast("Turn on Compare to create Scenario B")
            return
        self.active_tab = i
        self._sync_sliders()

    def _set_compare(self, on: bool) -> None:
        if on:
            self.lab.a.sim.reset()
            self.lab.enable_compare(self.lab.a.sim.initial_conditions.copy())
            self.lab.b.sim.immigration = self.lab.a.sim.immigration
            self.active_tab = 1
            self.tabs.select(1)
            self.app.toast("Both scenarios restarted from day 0 with the same seed - now change Scenario B")
        else:
            self.lab.disable_compare()
            self.active_tab = 0
            self.tabs.select(0)
        self._sync_sliders()
        self._dirty = True

    def _sync_sliders(self) -> None:
        sim = self._current()
        c = sim.conditions
        self.s_temp.set(c.temperature)
        self.s_water.set(c.water)
        self.s_food.set(c.food)
        self.s_pop.set(sim.population_scale)
        label = "A" if sim is self.lab.a.sim else "B"
        self.tab_note.setText(f"Sliders control Scenario {label}. Scenario A is the live 3D world."
                              if self.lab.compare else "Scenario A is the live simulation shown in the 3D world.")

    def _on_temp(self, v):
        self._current().set_conditions(temperature=v)

    def _on_water(self, v):
        self._current().set_conditions(water=v)

    def _on_food(self, v):
        self._current().set_conditions(food=v)

    def _on_speed(self, v):
        self.speed = max(1.0, v)

    def _add_predators(self) -> None:
        result = self._current().introduce_predators(3)
        if result:
            sid, n = result
            self.app.toast(f"Introduced {n} {self.eco.species_by_id(sid).name} into Scenario "
                           f"{'A' if self._current() is self.lab.a.sim else 'B'}" if n else
                           "Predator population is already at its maximum")
        self._dirty = True

    def _set_immigration(self, on: bool) -> None:
        for sc in self.lab.scenarios():
            sc.sim.immigration = on
        self.app.toast("Recolonisation from neighbouring areas " + ("enabled" if on else "disabled"))

    def toggle_run(self) -> None:
        self.running = not self.running
        self._update_run_button()

    def _update_run_button(self) -> None:
        self.run_btn["text"] = "Pause" if self.running else "Run"
        self.run_btn.set_icon("pause" if self.running else "play", "Pause" if self.running else "Run",
                              theme.SMALL * 0.9)

    def _advance(self) -> None:
        self.pending_days += 30
        self.app.toast("Advancing 30 days…", 1.2)

    def reset(self) -> None:
        """Back to the initial state: day 0, the starting populations and empty charts. Scenario A (the
        live 3D world) also returns to the ecosystem's normal conditions; Scenario B keeps the conditions
        you gave it, so the comparison can be run again from the start."""
        scale = self.s_pop.value
        for sc in self.lab.scenarios():
            cond = self.eco.default_conditions() if sc is self.lab.a else sc.sim.conditions.copy()
            if sc.sim is self._current():
                sc.sim.reset(cond, population_scale=scale)
            else:
                sc.sim.reset(cond)
        self.pending_days = 0
        self._sync_sliders()
        self._dirty = True
        self._chart_timer = 0.0
        self.app.toast("Back to day 0: starting populations" + (" and normal conditions" if not self.lab.compare else
                       " - Scenario A at normal conditions, Scenario B keeps its settings"))

    def _back_env(self) -> None:
        self.app.show_screen("environment", loading="Returning to the 3D environment", eco_id=self.eco.id)

    def _back_globe(self) -> None:
        self.app.show_screen("globe", loading="Returning to the globe", select=self.eco.id)

    # --------------------------------------------------------------- input
    def on_key(self, key: str) -> bool:
        if key == " ":
            self.toggle_run()
            return True
        if key == "r":
            self.reset()
            return True
        return False

    def on_escape(self) -> bool:
        self._back_env()
        return True

    def help_lines(self):
        return [("Sliders", "Change the conditions of the selected scenario"),
                ("Compare", "Run a second scenario from the same seed"), ("Space", "Run / pause"),
                ("R", "Reset the experiment")]

    # -------------------------------------------------------------- update
    def update(self, dt: float) -> None:
        if self.lab is None:
            return
        simulated = 0.0
        if self.pending_days > 0:
            done = self.lab.advance(self.pending_days, budget_seconds=FRAME_BUDGET * 2)
            self.pending_days -= done
            simulated += done
        elif self.running:
            simulated = self.lab.advance(dt * DAYS_PER_SECOND * self.speed, budget_seconds=FRAME_BUDGET)
        if simulated:
            self._dirty = True
        self._chart_timer -= dt
        if self._dirty and self._chart_timer <= 0:
            self._redraw()
            self._chart_timer = CHART_INTERVAL
            self._dirty = False
        target = dt * DAYS_PER_SECOND * self.speed
        if self.pending_days > 0:
            self.status.setText(f"Advancing… {self.pending_days:.0f} days remaining")
        elif self.running and simulated < target * 0.8 and target > 0:
            self.status.setText("Running at maximum speed this computer allows")
        else:
            self.status.setText("Running" if self.running else "Paused")

    def _redraw(self) -> None:
        scen = [(sc.label, sc.sim) for sc in self.lab.scenarios()]
        img = self.charts.render(scen, self.eco.species)
        arr = np.ascontiguousarray(img[::-1, :, [2, 1, 0, 3]])
        self.chart_tex.setRamImage(arr.tobytes())
        for label in ("A", "B"):
            sc = self.lab.a if label == "A" else (self.lab.b if self.lab.compare else None)
            if sc is None:
                for key in ("day", "pop", "births", "deaths", "h", "food", "state"):
                    self.metric_texts[(label, key)].setText("–")
                continue
            sim = sc.sim
            counts = sim.population_counts()
            vals = {
                "day": f"{sim.day:.0f}", "pop": f"{sum(counts.values())}", "births": f"{sim.stats.total_births}",
                "deaths": f"{sim.stats.total_deaths}", "h": f"{shannon_index(counts):.2f}",
                "food": f"{sim.world.food_index() * 100:.0f}%", "state": sim.health_label()[0],
            }
            tr = explain.trend(sim)
            if tr:
                vals["pop"] += f"  {'▲' if tr > 0 else '▼'}{abs(tr)}"
            for key, v in vals.items():
                self.metric_texts[(label, key)].setText(v)
        cur = self._current()
        lines = explain.summary(cur, self.eco.species)
        if self.lab.compare:
            lines[0] = f"Scenario {'A' if cur is self.lab.a.sim else 'B'} - " + lines[0]
        # Lines wrap on narrow windows: stack them by their real height and drop any that would leave the panel.
        sc = max(theme.SMALL * 0.88, theme.MIN_TEXT)
        z = self._explain_top
        for t, line in zip(self.explain_texts, lines + [""] * 4):
            n = max(1, -(-int(w.text_width(line, sc) * 1000) // int(self.explain_w * 1000))) if line else 1
            fits = z - (n - 1) * sc * 1.2 > self._explain_floor
            t.setText(line if fits else "")
            t.setPos(t.getPos()[0], z)
            z -= n * sc * 1.2 + 0.012
