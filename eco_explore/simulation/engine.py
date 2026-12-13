"""The ecosystem simulation engine.

``Simulation`` owns the world (resource grid), all organisms, the environmental
conditions and the statistics recorder. It is completely independent of the
3D engine so it can be unit-tested and run headless (the Simulation Lab runs a
second copy of it for scenario comparison).
"""

from __future__ import annotations

import math
import random
from collections import Counter, deque
from dataclasses import dataclass
from typing import Iterable

from .environment import Conditions, ProducerProfile, World, comfort
from .layout import make_water_fn
from .organism import (
    CATCH_RADIUS, FLEEING, Organism,
)
from .spatial import SpatialHash
from .species import Species
from .stats import StatsRecorder

MAX_STEP = 0.05        # largest internal integration step (days)
THINK_INTERVAL = 0.15  # how often organisms re-evaluate their behaviour (days)
IMMIGRATION_RATE = 0.04  # chance per day that a locally extinct species recolonises


@dataclass
class SimEvent:
    day: float
    kind: str        # "predation", "birth", "starvation", "old_age", "dehydration", "info"
    text: str
    species_id: str | None = None


class Simulation:
    def __init__(
        self,
        species: Iterable[Species],
        producer: ProducerProfile,
        conditions: Conditions,
        world_size: float = 120.0,
        grid_cells: int = 24,
        water_layout: dict | None = None,
        seed: int = 7,
        population_scale: float = 1.0,
        immigration: bool = True,
    ) -> None:
        self.species: dict[str, Species] = {s.id: s for s in species}
        if not self.species:
            raise ValueError("a simulation needs at least one species")
        for s in self.species.values():
            for prey in s.diet:
                if prey not in self.species:
                    raise ValueError(f"{s.id} eats unknown species {prey!r}")
        # predators_of[prey_id] -> set of predator ids, used for flee checks
        self.predators_of: dict[str, set[str]] = {sid: set() for sid in self.species}
        for s in self.species.values():
            for prey in s.diet:
                self.predators_of[prey].add(s.id)

        self.producer = producer
        self.initial_conditions = conditions.copy().clamp()
        self.world_size = world_size
        self.grid_cells = grid_cells
        self.water_layout = water_layout
        self.seed = seed
        self.population_scale = population_scale
        self.immigration = immigration
        self.reset()

    # ----------------------------------------------------------- construction
    @classmethod
    def from_ecosystem(cls, eco, seed: int = 7, population_scale: float = 1.0,
                       conditions: Conditions | None = None) -> "Simulation":
        """Create a simulation from an :class:`~eco_explore.data.registry.Ecosystem`."""
        return cls(
            species=eco.species,
            producer=eco.producer,
            conditions=conditions or eco.default_conditions(),
            world_size=eco.world_size,
            grid_cells=eco.grid_cells,
            water_layout=eco.water,
            seed=seed,
            population_scale=population_scale,
        )

    def reset(self, conditions: Conditions | None = None, population_scale: float | None = None) -> None:
        """Restore the initial state (same seed => identical run)."""
        if conditions is not None:
            self.initial_conditions = conditions.copy().clamp()
        if population_scale is not None:
            self.population_scale = max(0.1, population_scale)
        self.rng = random.Random(self.seed)
        self.conditions = self.initial_conditions.copy()
        self.world = World(self.world_size, self.grid_cells, self.producer,
                           make_water_fn(self.water_layout, self.world_size), rng=self.rng)
        self.organisms: list[Organism] = []
        self._counts: Counter = Counter()   # live population per species (O(1) lookups)
        self.day = 0.0
        self._next_id = 1
        self._think_clock = 0.0
        self.stats = StatsRecorder()
        self.events: deque[SimEvent] = deque(maxlen=60)
        self._hash = SpatialHash(cell_size=12.0)
        for sp in self.species.values():
            self.add_organisms(sp.id, max(0, round(sp.initial_count * self.population_scale)), log=False)
        self._hash.rebuild(self.organisms)
        self.stats.maybe_sample(self)

    def _random_position(self, sp: Species) -> tuple[float, float]:
        half = self.world.size / 2 - 2
        for _ in range(200):
            x = self.rng.uniform(-half, half)
            y = self.rng.uniform(-half, half)
            if self.can_enter(sp, x, y):
                return x, y
        return 0.0, 0.0

    def add_organisms(self, species_id: str, count: int, log: bool = True) -> int:
        """Introduce ``count`` adult organisms of a species. Returns number added."""
        if species_id not in self.species:
            raise KeyError(species_id)
        sp = self.species[species_id]
        added = 0
        for _ in range(count):
            if self.population(species_id) >= sp.max_population:
                break
            x, y = self._random_position(sp)
            age = self.rng.uniform(sp.maturity_age, sp.maturity_age + (sp.max_age - sp.maturity_age) * 0.4)
            energy = sp.max_energy * self.rng.uniform(0.6, 0.9)
            self.organisms.append(Organism(self._new_id(), sp, x, y, self.rng.uniform(0, math.tau), energy, age))
            self._counts[sp.id] += 1
            added += 1
        if log and added:
            self._event("info", f"{added} {sp.name if added == 1 else _plural(sp.name)} introduced", sp.id)
        return added

    def _new_id(self) -> int:
        oid = self._next_id
        self._next_id += 1
        return oid

    # ---------------------------------------------------------------- queries
    def population(self, species_id: str) -> int:
        return self._counts.get(species_id, 0)

    def population_counts(self) -> dict[str, int]:
        return {sid: self._counts.get(sid, 0) for sid in self.species}

    def can_enter(self, sp: Species, x: float, y: float) -> bool:
        if sp.zone == "air":
            return True
        if sp.zone == "canopy":
            # Tree-dwellers travel through the canopy, and trees grow on land: no crossing open water.
            return not self.world.is_water(x, y) or self.world.all_water
        water = self.world.is_water(x, y)
        if sp.zone == "water":
            return water
        return not water or self.world.all_water

    def nearest_threat(self, org: Organism) -> Organism | None:
        hunters = self.predators_of.get(org.species.id)
        if not hunters:
            return None
        # Predators approach stealthily: prey notice them at 60% of their sight.
        best, best_d = None, org.species.sight * 0.6
        for other in self._hash.query(org.x, org.y, best_d):
            if other.alive and other.species.id in hunters:
                d = math.hypot(other.x - org.x, other.y - org.y)
                if d < best_d:
                    best, best_d = other, d
        return best

    def nearest_prey(self, org: Organism) -> Organism | None:
        diet = org.species.diet
        best, best_d = None, org.species.sight
        for other in self._hash.query(org.x, org.y, best_d):
            if other.alive and other.species.id in diet:
                d = math.hypot(other.x - org.x, other.y - org.y)
                if d < best_d:
                    best, best_d = other, d
        return best

    def nearest_mate(self, org: Organism) -> Organism | None:
        """Find a suitable partner.

        Common species look within 2x their sight. Rare species (fewer than 12
        individuals, typically top predators) locate partners across the whole
        territory - a stand-in for long-range calls and scent marking, without
        which sparse predator populations could never meet.
        """
        sp = org.species

        def suitable(other: Organism) -> bool:
            return (other is not org and other.alive and other.species is sp
                    and other.is_adult and other.energy > sp.reproduce_energy * 0.6)

        best, best_d = None, sp.sight * 2.0
        for other in self._hash.query(org.x, org.y, best_d):
            if suitable(other):
                d = math.hypot(other.x - org.x, other.y - org.y)
                if d < best_d:
                    best, best_d = other, d
        if best is None and self.population(sp.id) < 12:
            best_d = float("inf")
            for other in self.organisms:
                if suitable(other):
                    d = math.hypot(other.x - org.x, other.y - org.y)
                    if d < best_d:
                        best, best_d = other, d
        return best

    def organism_by_id(self, oid: int) -> Organism | None:
        for o in self.organisms:
            if o.id == oid:
                return o
        return None

    # ---------------------------------------------------------------- actions
    def reproduce(self, parent: Organism, mate: Organism) -> int:
        sp = parent.species
        if self.population(sp.id) >= sp.max_population:
            parent.cooldown = sp.reproduce_cooldown * 0.5
            return 0
        # Temperature outside the comfort zone lowers breeding success.
        success = comfort(self.conditions.temperature, sp.temp_optimum, sp.temp_tolerance) ** 0.5
        # Density dependence (crowding, territory limits): breeding success
        # falls as the population approaches the species' ceiling.
        crowding = self.population(sp.id) / max(1, sp.max_population)
        success *= max(0.0, 1.0 - crowding ** 2)
        parent.cooldown = sp.reproduce_cooldown
        mate.cooldown = max(mate.cooldown, sp.reproduce_cooldown * 0.5)
        if self.rng.random() > success:
            parent.energy -= sp.max_energy * 0.1
            return 0
        born = 0
        litter = max(1, sp.litter_size)
        cost_each = sp.max_energy * 0.28 / litter
        for _ in range(litter):
            if self.population(sp.id) >= sp.max_population:
                break
            x = parent.x + self.rng.uniform(-1.5, 1.5)
            y = parent.y + self.rng.uniform(-1.5, 1.5)
            x, y = self.world.clamp_position(x, y)
            if not self.can_enter(sp, x, y):
                x, y = parent.x, parent.y
            child = Organism(self._new_id(), sp, x, y, self.rng.uniform(0, math.tau),
                             energy=sp.max_energy * 0.45, age=0.0,
                             generation=max(parent.generation, mate.generation) + 1, parent_id=parent.id)
            child.cooldown = sp.reproduce_cooldown
            self.organisms.append(child)
            self._counts[sp.id] += 1
            parent.energy -= cost_each
            mate.energy -= cost_each * 0.5
            born += 1
        if born:
            parent.offspring += born
            self.stats.record_birth(sp.id, born)
            if self.rng.random() < 0.35:
                self._event("birth", f"A {sp.name.lower()} gave birth" + (f" to {born} young" if born > 1 else ""), sp.id)
        return born

    def attempt_catch(self, predator: Organism, prey: Organism) -> bool:
        sp = predator.species
        # Faster prey escape more often; a fleeing prey is harder to catch.
        speed_ratio = sp.speed / max(1.0, prey.species.speed)
        chance = sp.catch_chance * min(1.3, speed_ratio ** 0.5) * (1.0 - prey.species.defense)
        if prey.state == FLEEING:
            chance *= 0.85
        # Type III functional response: when a prey species becomes rare the
        # survivors occupy refuges (dense cover, water, burrows) and predators
        # switch attention, so per-capita predation risk drops sharply.
        refuge_level = 0.3 * prey.species.max_population
        rarity = min(1.0, self.population(prey.species.id) / max(1.0, refuge_level))
        chance *= rarity ** 2
        chance = max(0.05, min(0.95, chance))
        predator.target = None
        if self.rng.random() < chance:
            self.kill(prey, "predation")
            predator.energy = min(sp.max_energy, predator.energy + prey.species.prey_energy)
            predator.kills += 1
            if self.rng.random() < 0.5:
                self._event("predation", f"{_with_article(sp.name, True)} caught {_with_article(prey.species.name)}",
                            sp.id)
            return True
        # Missed: the chase cost energy and the prey bolts.
        predator.energy -= sp.max_energy * 0.04
        prey.heading = math.atan2(prey.y - predator.y, prey.x - predator.x)
        prey.speed_factor = 1.0
        prey.state = FLEEING
        return False

    def kill(self, org: Organism, cause: str) -> None:
        if not org.alive:
            return
        org.alive = False
        self._counts[org.species.id] -= 1
        self.stats.record_death(org.species.id, cause)
        if cause in ("starvation", "dehydration") and self.rng.random() < 0.12:
            self._event(cause, f"A {org.species.name.lower()} died of {cause}", org.species.id)

    def introduce_predators(self, count: int = 3) -> tuple[str, int] | None:
        """Add the ecosystem's top predator (the one with the broadest diet)."""
        predators = [s for s in self.species.values() if s.diet]
        if not predators:
            return None
        top = max(predators, key=lambda s: (len(s.diet), s.prey_energy * -1, s.max_energy))
        return top.id, self.add_organisms(top.id, count)

    def set_conditions(self, temperature: float | None = None, water: float | None = None,
                       food: float | None = None) -> None:
        if temperature is not None:
            self.conditions.temperature = temperature
        if water is not None:
            self.conditions.water = water
        if food is not None:
            self.conditions.food = food
        self.conditions.clamp()

    def _event(self, kind: str, text: str, species_id: str | None = None) -> None:
        self.events.append(SimEvent(round(self.day, 1), kind, text, species_id))

    # ------------------------------------------------------------------ step
    def step(self, days: float) -> None:
        """Advance the simulation by ``days`` simulated days."""
        if days <= 0:
            return
        remaining = days
        while remaining > 1e-9:
            dt = min(MAX_STEP, remaining)
            self._substep(dt)
            remaining -= dt

    def _substep(self, dt: float) -> None:
        cond = self.conditions
        self.day += dt
        self.world.update(dt, cond)

        self._think_clock += dt
        thinking = self._think_clock >= THINK_INTERVAL
        if thinking:
            self._think_clock = 0.0
            self._hash.rebuild(o for o in self.organisms if o.alive)

        for org in self.organisms:
            if not org.alive:
                continue
            sp = org.species
            if thinking:
                org.think(self)
            org.move(self, dt)
            org.act(self, dt)

            # Metabolism: discomfort (temperature) and drought raise energy costs.
            temp_stress = 1.0 - comfort(cond.temperature, sp.temp_optimum, sp.temp_tolerance)
            drought = max(0.0, 1.0 - cond.water) * sp.water_need
            burn = sp.metabolism * (1.0 + 1.5 * temp_stress + 1.2 * drought)
            org.energy -= burn * dt
            org.age += dt
            org.cooldown -= dt

            if org.energy <= 0:
                self.kill(org, "dehydration" if drought > 0.45 else "starvation")
            elif org.age >= sp.max_age:
                self.kill(org, "old_age")

        if thinking:
            self.organisms = [o for o in self.organisms if o.alive]
            if self.immigration:
                self._immigration(THINK_INTERVAL)
        self.stats.maybe_sample(self)

    def _immigration(self, dt: float) -> None:
        """Rescue effect: locally extinct species can recolonise from outside.

        The simulated area is a patch of a much larger ecosystem. When a species
        disappears locally, individuals from neighbouring areas occasionally
        wander in - but only if the patch can actually support them. Under
        hostile conditions (heat, drought, no food or prey) nothing arrives,
        so genuine collapses still happen.
        """
        counts = self.population_counts()
        for sid, count in counts.items():
            if count > 0:
                continue
            sp = self.species[sid]
            if comfort(self.conditions.temperature, sp.temp_optimum, sp.temp_tolerance) < 0.35:
                continue
            if self.conditions.water < 0.3 and sp.water_need > 0.3:
                continue
            if sp.diet:
                if sum(counts.get(p, 0) for p in sp.diet) < 6:
                    continue
            elif self.world.food_index() < 0.2:
                continue
            if self.rng.random() < IMMIGRATION_RATE * dt:
                n = self.add_organisms(sid, 2, log=False)
                if n:
                    self.stats.immigrants += n
                    self._event("info", f"{n} {_plural(sp.name)} arrived from neighbouring territory", sid)

    # ------------------------------------------------------------- summaries
    def summary(self) -> dict:
        counts = self.population_counts()
        return {
            "day": self.day,
            "populations": counts,
            "total": sum(counts.values()),
            "food_index": self.world.food_index(),
            "producer_health": self.world.stress,
            "births": self.stats.total_births,
            "deaths": self.stats.total_deaths,
        }

    def health_label(self) -> tuple[str, str]:
        """Short qualitative description of the ecosystem's state."""
        counts = self.population_counts()
        extinct = [self.species[s].name for s, c in counts.items() if c == 0]
        food = self.world.food_index()
        if len(extinct) == len(counts):
            return "Collapsed", "Every animal population has died out."
        if self.world.stress < 0.5:
            return "Critical", "Heat stress is destroying the primary producers."
        if extinct:
            return "Disrupted", f"Locally extinct: {', '.join(extinct[:3])}."
        if food < 0.25:
            return "Stressed", "Food is scarce; herbivores are competing hard."
        return "Balanced", "Species interactions are within natural ranges."


def _plural(name: str) -> str:
    lower = name.lower()
    if lower.endswith(("fish", "deer", "caribou", "wildebeest")):
        return lower
    if lower.endswith("y") and not lower.endswith(("ey", "ay", "oy")):
        return lower[:-1] + "ies"
    if lower.endswith(("s", "x", "ch", "sh")):
        return lower + "es"
    return lower + "s"


# Words that stay capitalised inside a sentence ("an African elephant", "a Thomson's gazelle").
_PROPER = {"african", "thomson's", "arctic", "amazon", "american", "asian", "atlantic", "indian", "pacific"}


def _with_article(name: str, start: bool = False) -> str:
    """'African Elephant' -> 'an African elephant'; 'Plains Zebra' -> 'a plains zebra' ('A ...' at a start)."""
    words = [w if w.lower() in _PROPER else w.lower() for w in name.split()]
    phrase = " ".join(words)
    article = "an" if phrase[:1].lower() in "aeiou" else "a"
    return f"{article.capitalize() if start else article} {phrase}"
