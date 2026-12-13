"""Environmental conditions and the plant/algae resource grid.

Producers (grass, leaves, lichen, algae...) are not simulated as individual
agents. Instead the world is divided into a grid of cells and every cell holds
an amount of plant *biomass* that regrows logistically:

    dB/dt = r * B * (1 - B / K)

* ``r`` (growth rate) is scaled by food availability, temperature suitability
  and water availability.
* ``K`` (carrying capacity of a cell) is scaled by water availability and, for
  temperature-sensitive producers such as reef-building coral, by a stress
  factor that collapses when the temperature exceeds a threshold (bleaching).

Herbivores remove biomass from the cell they stand in.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, asdict
from typing import Callable


def comfort(temperature: float, optimum: float, tolerance: float) -> float:
    """Gaussian comfort curve in [0, 1]: 1 at the optimum, falling off with distance."""
    if tolerance <= 0:
        return 1.0 if temperature == optimum else 0.0
    z = (temperature - optimum) / tolerance
    return math.exp(-0.5 * z * z)


@dataclass
class Conditions:
    """User-adjustable environmental conditions.

    ``temperature`` is absolute (deg C). ``water`` and ``food`` are multipliers
    where 1.0 means the ecosystem's normal state, 0.0 means none and 2.0 means
    double.
    """

    temperature: float = 25.0
    water: float = 1.0
    food: float = 1.0

    def clamp(self) -> "Conditions":
        self.temperature = max(-60.0, min(60.0, float(self.temperature)))
        self.water = max(0.0, min(3.0, float(self.water)))
        self.food = max(0.0, min(3.0, float(self.food)))
        return self

    def copy(self) -> "Conditions":
        return Conditions(**asdict(self))


@dataclass
class ProducerProfile:
    """How the ecosystem's producers respond to the environment."""

    name: str = "Vegetation"
    growth_rate: float = 0.35        # logistic r per day
    capacity: float = 100.0          # biomass per cell under normal conditions
    temp_optimum: float = 25.0
    temp_tolerance: float = 8.0
    # Optional hard stress threshold (deg C). Above it the carrying capacity
    # decays quickly, e.g. coral bleaching. None disables it.
    stress_above: float | None = None
    stress_rate: float = 0.6         # fraction of capacity lost per degree above threshold

    @classmethod
    def from_dict(cls, data: dict) -> "ProducerProfile":
        known = cls.__dataclass_fields__  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


class World:
    """A square world with a resource grid and a water layout."""

    def __init__(
        self,
        size: float,
        cells: int,
        producer: ProducerProfile,
        water_fn: Callable[[float, float], bool] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        if cells < 2:
            raise ValueError("the resource grid needs at least 2x2 cells")
        self.size = float(size)
        self.cells = int(cells)
        self.cell_size = self.size / self.cells
        self.producer = producer
        self._water_fn = water_fn or (lambda x, y: False)
        self.rng = rng or random.Random(0)

        # Precompute which cells are water and the per-cell fertility pattern
        # (a little spatial variety makes herds move between patches).
        self.water_cells: list[list[bool]] = []
        self.fertility: list[list[float]] = []
        for i in range(self.cells):
            wrow, frow = [], []
            for j in range(self.cells):
                cx, cy = self.cell_center(i, j)
                wrow.append(bool(self._water_fn(cx, cy)))
                frow.append(0.65 + 0.7 * self.rng.random())
            self.water_cells.append(wrow)
            self.fertility.append(frow)
        # Cached layout facts (queried every update - must be O(1)).
        self._all_water = all(all(row) for row in self.water_cells)
        self._all_land = not any(any(row) for row in self.water_cells)
        self._base = [[self._compute_base_capacity(i, j) for j in range(self.cells)]
                      for i in range(self.cells)]
        self._max_biomass = sum(sum(row) for row in self._base)

        self.biomass: list[list[float]] = [
            [self._base_capacity(i, j) * 0.8 for j in range(self.cells)] for i in range(self.cells)
        ]
        self.stress = 1.0  # 1 = healthy producers, 0 = collapsed (e.g. bleached reef)

    # ------------------------------------------------------------------ geometry
    def cell_center(self, i: int, j: int) -> tuple[float, float]:
        half = self.size / 2
        return (-half + (i + 0.5) * self.cell_size, -half + (j + 0.5) * self.cell_size)

    def cell_of(self, x: float, y: float) -> tuple[int, int]:
        half = self.size / 2
        i = int((x + half) / self.cell_size)
        j = int((y + half) / self.cell_size)
        return (min(self.cells - 1, max(0, i)), min(self.cells - 1, max(0, j)))

    def clamp_position(self, x: float, y: float) -> tuple[float, float]:
        half = self.size / 2 - 0.01
        return (max(-half, min(half, x)), max(-half, min(half, y)))

    def is_water(self, x: float, y: float) -> bool:
        i, j = self.cell_of(x, y)
        return self.water_cells[i][j]

    @property
    def all_water(self) -> bool:
        return self._all_water

    @property
    def all_land(self) -> bool:
        return self._all_land

    # --------------------------------------------------------------- producers
    def _grows_in(self, i: int, j: int) -> bool:
        """Producers grow on land cells, or on water cells in fully aquatic worlds."""
        return (not self.water_cells[i][j]) or self.all_water

    def _compute_base_capacity(self, i: int, j: int) -> float:
        if not self._grows_in(i, j):
            return 0.0
        return self.producer.capacity * self.fertility[i][j]

    def _base_capacity(self, i: int, j: int) -> float:
        return self._base[i][j]

    def growth_factor(self, cond: Conditions) -> float:
        """Combined multiplier on the regrowth rate."""
        temp = comfort(cond.temperature, self.producer.temp_optimum, self.producer.temp_tolerance)
        water = min(1.4, cond.water) ** 0.8 if cond.water > 0 else 0.0
        return cond.food * temp * water

    def capacity_factor(self, cond: Conditions) -> float:
        """Multiplier on carrying capacity (drought shrinks it, stress collapses it)."""
        water = min(1.5, 0.25 + 0.75 * cond.water)
        return max(0.0, water * self.stress)

    def update(self, dt: float, cond: Conditions) -> None:
        """Advance producer biomass by ``dt`` days."""
        # Stress dynamics (coral bleaching style): above the threshold health
        # decays, below it health slowly recovers.
        threshold = self.producer.stress_above
        if threshold is not None:
            excess = cond.temperature - threshold
            if excess > 0:
                self.stress -= self.producer.stress_rate * excess * dt * 0.1
            else:
                self.stress += 0.02 * dt
            self.stress = max(0.05, min(1.0, self.stress))

        r = self.producer.growth_rate * self.growth_factor(cond)
        kf = self.capacity_factor(cond)
        for i in range(self.cells):
            row = self.biomass[i]
            base_row = self._base[i]
            for j in range(self.cells):
                k = base_row[j] * kf
                b = row[j]
                if k <= 0:
                    row[j] = max(0.0, b - b * 0.2 * dt)
                    continue
                # Small seed term so fully grazed cells can recover.
                seeded = max(b, 0.02 * k)
                b = b + r * seeded * (1 - seeded / k) * dt
                if b > k:  # capacity shrank (drought/heat): biomass dies back
                    b -= (b - k) * min(1.0, 0.5 * dt)
                row[j] = max(0.0, b)

    def graze(self, x: float, y: float, amount: float) -> float:
        """Remove up to ``amount`` biomass at a position; return what was eaten."""
        i, j = self.cell_of(x, y)
        available = self.biomass[i][j]
        eaten = min(available, amount)
        self.biomass[i][j] = available - eaten
        return eaten

    def biomass_at(self, x: float, y: float) -> float:
        i, j = self.cell_of(x, y)
        return self.biomass[i][j]

    def total_biomass(self) -> float:
        return sum(sum(row) for row in self.biomass)

    def max_biomass(self) -> float:
        return self._max_biomass

    def food_index(self) -> float:
        """Current biomass as a fraction of the normal maximum (0..~1.5)."""
        m = self.max_biomass()
        return self.total_biomass() / m if m > 0 else 0.0

    def best_food_near(self, x: float, y: float, radius: float) -> tuple[float, float] | None:
        """Return the centre of the richest reachable cell within ``radius``."""
        ci, cj = self.cell_of(x, y)
        reach = max(1, int(radius / self.cell_size))
        best, best_val = None, -1.0
        for i in range(max(0, ci - reach), min(self.cells, ci + reach + 1)):
            for j in range(max(0, cj - reach), min(self.cells, cj + reach + 1)):
                val = self.biomass[i][j]
                if val > best_val:
                    best_val, best = val, (i, j)
        if best is None or best_val <= 0.5:
            return None
        return self.cell_center(*best)
