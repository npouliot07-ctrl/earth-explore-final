"""Live analytics charts for the Simulation Lab (matplotlib -> Panda3D texture).

Design rules (from the project's data-visualisation guidelines):
* species colours follow a validated, colour-blind-safe categorical palette in a
  fixed order - a species keeps its colour in every chart;
* one y-axis per chart (no dual axes); scenario B is distinguished by line
  style (dashed) as well as by the legend, never by colour alone;
* thin 2px lines, recessive grid, text in neutral inks.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
import numpy as np  # noqa: E402

from ..config import FONTS  # noqa: E402

# Validated dark-surface categorical palette (fixed slot order).
SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
# Neutral chart chrome (matches the monochrome interface). Colour is kept only where it identifies a
# species, so the population chart and the population list share the same key.
SURFACE = "#141414"
TEXT = "#f2f2f2"
TEXT_DIM = "#a8a8a8"
GRID = "#2b2b2b"
INK_1 = "#f2f2f2"      # first series of a single-measure chart
INK_2 = "#8c8c8c"      # second series

_font_ready = False


def _setup_fonts() -> None:
    global _font_ready
    if _font_ready:
        return
    for f in ("Inter-Regular.otf", "Inter-Medium.otf"):
        p = FONTS / f
        if p.exists():
            try:
                font_manager.fontManager.addfont(str(p))
            except Exception:
                pass
    names = {f.name for f in font_manager.fontManager.ttflist}
    family = "Inter" if "Inter" in names else "DejaVu Sans"
    plt.rcParams.update({
        "font.family": family, "font.size": 9, "text.color": TEXT, "axes.labelcolor": TEXT_DIM,
        "xtick.color": TEXT_DIM, "ytick.color": TEXT_DIM, "axes.edgecolor": GRID, "axes.facecolor": SURFACE,
        "figure.facecolor": SURFACE, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
        "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": 10, "axes.titleweight": "medium",
        "axes.titlelocation": "left", "axes.titlepad": 8, "legend.frameon": False, "legend.fontsize": 8,
        "lines.linewidth": 2.0, "lines.solid_capstyle": "round",
    })
    _font_ready = True


def species_color(index: int) -> str:
    return SERIES[index % len(SERIES)]


def hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


class LabCharts:
    """Renders the five lab charts into one RGBA image."""

    def __init__(self, width_px: int, height_px: int, dpi: int = 110) -> None:
        _setup_fonts()
        self.w, self.h = width_px, height_px
        self.dpi = dpi
        self.fig = plt.figure(figsize=(width_px / dpi, height_px / dpi), dpi=dpi)
        self.canvas = FigureCanvasAgg(self.fig)
        gs = self.fig.add_gridspec(2, 3, height_ratios=[1.2, 1], hspace=0.78, wspace=0.28,
                                   left=0.055, right=0.985, top=0.94, bottom=0.105)
        self.ax_pop = self.fig.add_subplot(gs[0, :2])
        self.ax_ratio = self.fig.add_subplot(gs[0, 2])
        self.ax_bd = self.fig.add_subplot(gs[1, 0])
        self.ax_food = self.fig.add_subplot(gs[1, 1])
        self.ax_div = self.fig.add_subplot(gs[1, 2])

    @staticmethod
    def _smooth(values, k: int = 5):
        v = np.asarray(values, float)
        if len(v) < k:
            return v
        kernel = np.ones(k) / k
        pad = np.pad(v, (k // 2, k - 1 - k // 2), mode="edge")
        return np.convolve(pad, kernel, mode="valid")

    def render(self, scenarios: list, species: list) -> np.ndarray:
        """scenarios: list of (label, Simulation). Returns an HxWx4 uint8 array."""
        for ax in (self.ax_pop, self.ax_ratio, self.ax_bd, self.ax_food, self.ax_div):
            ax.cla()
        styles = ["-", (0, (4, 3))]
        empty = all(len(sim.stats.samples) < 2 for _, sim in scenarios)

        # 1. Populations.
        ax = self.ax_pop
        ax.set_title("Population by species")
        for si, (label, sim) in enumerate(scenarios):
            days = sim.stats.days()
            for i, sp in enumerate(species):
                _, ys = sim.stats.series(sp.id)
                name = sp.name if si == 0 else None
                ax.plot(days, ys, color=species_color(i), linestyle=styles[si], label=name,
                        alpha=1.0 if si == 0 else 0.85, linewidth=2.0 if si == 0 else 1.6)
        ax.set_ylabel("individuals")
        ax.set_ylim(bottom=0)
        handles, labels = ax.get_legend_handles_labels()
        if len(scenarios) > 1:
            from matplotlib.lines import Line2D
            handles += [Line2D([], [], color=TEXT_DIM, linestyle="-"), Line2D([], [], color=TEXT_DIM, linestyle=styles[1])]
            labels += ["Scenario A", "Scenario B"]
        ax.legend(handles, labels, ncol=4, loc="upper left", bbox_to_anchor=(0, -0.13),
                  fontsize=7.5, handlelength=1.8, columnspacing=1.4)

        # 2. Predator : prey ratio.
        ax = self.ax_ratio
        ax.set_title("Predators per 100 prey")
        pred_ids = [s.id for s in species if s.diet]
        prey_ids = [s.id for s in species if not s.diet]
        for si, (label, sim) in enumerate(scenarios):
            days = sim.stats.days()
            ratio = []
            for smp in sim.stats.samples:
                pr = sum(smp.populations.get(p, 0) for p in prey_ids)
                pd = sum(smp.populations.get(p, 0) for p in pred_ids)
                ratio.append(100 * pd / pr if pr else 0.0)
            ax.plot(days, ratio, color=INK_1, linestyle=styles[si], label=f"Scenario {label}")
        ax.set_ylim(bottom=0)
        if len(scenarios) > 1:
            ax.legend(loc="upper right")

        # 3. Births & deaths (per day, smoothed).
        ax = self.ax_bd
        ax.set_title("Births & deaths per day")
        for si, (label, sim) in enumerate(scenarios):
            days = sim.stats.days()
            births = [sum(s.births.values()) for s in sim.stats.samples]
            deaths = [sum(s.deaths.values()) for s in sim.stats.samples]
            ax.plot(days, self._smooth(births), color=INK_1, linestyle=styles[si],
                    label="Births" if si == 0 else None)
            ax.plot(days, self._smooth(deaths), color=INK_2, linestyle=styles[si],
                    label="Deaths" if si == 0 else None)
        ax.set_ylim(bottom=0)
        ax.legend(loc="upper right")

        # 4. Food availability & producer health (both % of normal -> one axis).
        ax = self.ax_food
        ax.set_title("Food & producer health (% of normal)")
        for si, (label, sim) in enumerate(scenarios):
            days = sim.stats.days()
            ax.plot(days, [100 * s.food_index for s in sim.stats.samples], color=INK_1, linestyle=styles[si],
                    label="Plant food" if si == 0 else None)
            ax.plot(days, [100 * s.producer_health for s in sim.stats.samples], color=INK_2,
                    linestyle=styles[si], label="Producer health" if si == 0 else None)
        ax.set_ylim(0, 110)
        ax.legend(loc="lower left")

        # 5. Biodiversity.
        ax = self.ax_div
        ax.set_title("Biodiversity (Shannon H′)")
        for si, (label, sim) in enumerate(scenarios):
            ax.plot(sim.stats.days(), [s.shannon for s in sim.stats.samples], color=INK_1,
                    linestyle=styles[si], label=f"Scenario {label}")
        ax.set_ylim(0, max(2.0, np.log(max(2, len(species))) * 1.05))
        if len(scenarios) > 1:
            ax.legend(loc="lower left")

        for ax in (self.ax_pop, self.ax_ratio, self.ax_bd, self.ax_food, self.ax_div):
            if ax is not self.ax_pop:
                ax.set_xlabel("simulated day", fontsize=7.5)
            ax.tick_params(labelsize=7.5, length=0)
            ax.margins(x=0.01)
            if empty:
                ax.text(0.5, 0.5, "Run the simulation to collect data", transform=ax.transAxes, ha="center",
                        va="center", color=TEXT_DIM, fontsize=8)
        self.canvas.draw()
        buf = np.asarray(self.canvas.buffer_rgba())
        return buf.copy()

    def close(self) -> None:
        plt.close(self.fig)
