"""Scenario comparison for the Simulation Lab.

Two simulations of the same ecosystem start from the same random seed. Only
the conditions the user changes differ, so any divergence between their
population curves is caused by those changes (a controlled experiment).
"""

from __future__ import annotations

import time

from .engine import Simulation
from .environment import Conditions


class Scenario:
    def __init__(self, label: str, sim: Simulation) -> None:
        self.label = label
        self.sim = sim


class ScenarioLab:
    def __init__(self, primary: Simulation, ecosystem) -> None:
        self.ecosystem = ecosystem
        self.a = Scenario("A", primary)
        self.b: Scenario | None = None
        self.compare = False

    def enable_compare(self, conditions: Conditions | None = None) -> Scenario:
        """Create scenario B as a fresh run of the same seed with its own conditions."""
        base = self.a.sim
        cond = conditions or base.initial_conditions.copy()
        sim_b = Simulation.from_ecosystem(self.ecosystem, seed=base.seed,
                                          population_scale=base.population_scale, conditions=cond)
        self.b = Scenario("B", sim_b)
        self.compare = True
        return self.b

    def disable_compare(self) -> None:
        self.compare = False

    def scenarios(self) -> list[Scenario]:
        if self.compare and self.b is not None:
            return [self.a, self.b]
        return [self.a]

    def reset(self) -> None:
        for sc in self.scenarios():
            sc.sim.reset()

    def advance(self, days: float, budget_seconds: float | None = None) -> float:
        """Advance every active scenario by up to ``days``.

        If ``budget_seconds`` is given, stop early when the wall-clock budget is
        exhausted (keeps the UI responsive). Returns the days actually simulated.
        """
        if days <= 0:
            return 0.0
        start = time.perf_counter()
        chunk = 0.1
        done = 0.0
        while done < days - 1e-9:
            step = min(chunk, days - done)
            for sc in self.scenarios():
                sc.sim.step(step)
            done += step
            if budget_seconds is not None and time.perf_counter() - start > budget_seconds:
                break
        return done
