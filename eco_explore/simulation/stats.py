"""Statistics recorded while a simulation runs.

All values recorded here are *model output* - they describe the simulated
ecosystem, not field measurements of the real one.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field


def shannon_index(counts: dict[str, int] | list[int]) -> float:
    """Shannon diversity H' = -sum(p_i * ln p_i) over species with p_i > 0."""
    values = list(counts.values()) if isinstance(counts, dict) else list(counts)
    total = sum(values)
    if total <= 0:
        return 0.0
    h = 0.0
    for c in values:
        if c > 0:
            p = c / total
            h -= p * math.log(p)
    return h


def evenness(counts: dict[str, int]) -> float:
    """Pielou's evenness J = H' / ln(S) where S is the number of species present."""
    present = [c for c in counts.values() if c > 0]
    if len(present) <= 1:
        return 0.0
    return shannon_index(present) / math.log(len(present))


@dataclass
class Sample:
    day: float
    populations: dict[str, int]
    births: dict[str, int]
    deaths: dict[str, int]
    deaths_by_cause: dict[str, int]
    food_index: float
    shannon: float
    producer_health: float
    temperature: float
    water: float
    food: float


@dataclass
class StatsRecorder:
    sample_interval: float = 1.0
    samples: list[Sample] = field(default_factory=list)
    plant_eaten: float = 0.0
    total_births: int = 0
    total_deaths: int = 0
    immigrants: int = 0

    def __post_init__(self) -> None:
        self._births: dict[str, int] = defaultdict(int)
        self._deaths: dict[str, int] = defaultdict(int)
        self._causes: dict[str, int] = defaultdict(int)
        self._next_sample = 0.0

    def record_birth(self, species_id: str, n: int = 1) -> None:
        self._births[species_id] += n
        self.total_births += n

    def record_death(self, species_id: str, cause: str) -> None:
        self._deaths[species_id] += 1
        self._causes[cause] += 1
        self.total_deaths += 1

    def maybe_sample(self, sim) -> bool:
        if sim.day + 1e-9 < self._next_sample:
            return False
        pops = sim.population_counts()
        self.samples.append(Sample(
            day=round(sim.day, 3),
            populations=pops,
            births=dict(self._births),
            deaths=dict(self._deaths),
            deaths_by_cause=dict(self._causes),
            food_index=sim.world.food_index(),
            shannon=shannon_index(pops),
            producer_health=sim.world.stress,
            temperature=sim.conditions.temperature,
            water=sim.conditions.water,
            food=sim.conditions.food,
        ))
        self._births.clear()
        self._deaths.clear()
        self._causes.clear()
        self._next_sample = sim.day + self.sample_interval
        return True

    # Convenience accessors used by the charts -----------------------------
    def series(self, species_id: str) -> tuple[list[float], list[int]]:
        return ([s.day for s in self.samples], [s.populations.get(species_id, 0) for s in self.samples])

    def days(self) -> list[float]:
        return [s.day for s in self.samples]

    def latest(self) -> Sample | None:
        return self.samples[-1] if self.samples else None
