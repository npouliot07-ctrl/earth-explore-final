"""Individual organisms and their behaviour.

Each organism runs a small priority-based state machine every time it
"thinks" (a few times per simulated day):

1. FLEEING      - a predator that eats this species is within sight.
2. HUNTING      - hungry predator with prey in sight (chase, then attempt a catch).
3. GRAZING      - hungry herbivore/omnivore standing on enough plant biomass.
4. FORAGING     - hungry herbivore/omnivore moving toward the richest nearby cell.
5. MATING       - well-fed adult with a partner nearby and no cooldown.
6. WANDERING    - nothing urgent: drift with a smoothly varying heading.

Between decisions organisms move continuously along their current heading,
which is what the 3D layer animates.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from .species import Species

if TYPE_CHECKING:  # pragma: no cover
    from .engine import Simulation

FLEEING = "Fleeing"
HUNTING = "Hunting"
FEEDING = "Feeding"
GRAZING = "Grazing"
FORAGING = "Searching for food"
MATING = "Seeking a mate"
WANDERING = "Wandering"
RESTING = "Resting"

HUNGER_THRESHOLD = 0.65   # fraction of max energy below which an organism looks for food
SATIATED_THRESHOLD = 0.95 # once feeding, it continues until reaching this fraction
CATCH_RADIUS = 1.6        # world units


class Organism:
    __slots__ = (
        "id", "species", "x", "y", "heading", "speed_factor", "energy", "age",
        "cooldown", "state", "alive", "target", "generation", "parent_id",
        "_think_timer", "kills", "offspring",
    )

    def __init__(self, oid: int, species: Species, x: float, y: float, heading: float,
                 energy: float, age: float = 0.0, generation: int = 1, parent_id: int | None = None):
        self.id = oid
        self.species = species
        self.x = x
        self.y = y
        self.heading = heading
        self.speed_factor = 0.4
        self.energy = energy
        self.age = age
        self.cooldown = species.reproduce_cooldown * 0.5
        self.state = WANDERING
        self.alive = True
        self.target: Organism | None = None
        self.generation = generation
        self.parent_id = parent_id
        self._think_timer = 0.0
        self.kills = 0
        self.offspring = 0

    # ----------------------------------------------------------------- helpers
    @property
    def energy_fraction(self) -> float:
        return max(0.0, min(1.0, self.energy / self.species.max_energy))

    @property
    def is_adult(self) -> bool:
        return self.age >= self.species.maturity_age

    def _steer_towards(self, tx: float, ty: float) -> None:
        self.heading = math.atan2(ty - self.y, tx - self.x)

    def _steer_away(self, tx: float, ty: float) -> None:
        self.heading = math.atan2(self.y - ty, self.x - tx)

    # ------------------------------------------------------------- decisions
    def think(self, sim: "Simulation") -> None:
        sp = self.species
        rng = sim.rng

        # 1. Predator avoidance.
        threat = sim.nearest_threat(self)
        if threat is not None:
            self.state = FLEEING
            self._steer_away(threat.x, threat.y)
            self.heading += rng.uniform(-0.35, 0.35)
            self.speed_factor = 1.0
            self.target = None
            return

        # Hysteresis: once an organism starts feeding it keeps going until it is
        # well fed, otherwise it would never build the reserves needed to breed.
        feeding_now = self.state in (GRAZING, FORAGING, HUNTING)
        limit = SATIATED_THRESHOLD if feeding_now else HUNGER_THRESHOLD
        hungry = self.energy < sp.max_energy * limit

        # 2. Hunting.
        if hungry and sp.diet:
            prey = self.target if (self.target is not None and self.target.alive) else sim.nearest_prey(self)
            if prey is not None and _dist(self, prey) <= sp.sight * 1.3:
                self.target = prey
                self.state = HUNTING
                self._steer_towards(prey.x, prey.y)
                self.speed_factor = 1.0
                return
            self.target = None
            if not sp.eats_plants:
                # Hungry predator with nothing in sight: patrol the territory on
                # a fairly straight course (covers more ground than wandering).
                self.state = FORAGING
                self.heading += rng.uniform(-0.3, 0.3)
                self.speed_factor = 0.75
                return

        # 3/4. Grazing and foraging.
        if hungry and sp.eats_plants:
            here = sim.world.biomass_at(self.x, self.y)
            if here > sp.bite * 0.25:
                self.state = GRAZING
                self.speed_factor = 0.05
                return
            spot = sim.world.best_food_near(self.x, self.y, sp.sight)
            if spot is not None:
                self.state = FORAGING
                self._steer_towards(spot[0] + rng.uniform(-1, 1), spot[1] + rng.uniform(-1, 1))
                self.speed_factor = 0.7
                return

        # 5. Reproduction.
        if self.is_adult and self.cooldown <= 0 and self.energy >= sp.reproduce_energy:
            mate = sim.nearest_mate(self)
            if mate is not None:
                self.state = MATING
                if _dist(self, mate) < 2.5:
                    sim.reproduce(self, mate)
                    self.speed_factor = 0.1
                else:
                    self._steer_towards(mate.x, mate.y)
                    self.speed_factor = 0.6
                return

        # 6. Wander / rest.
        if not hungry and rng.random() < 0.25:
            self.state = RESTING
            self.speed_factor = 0.0
        else:
            self.state = WANDERING
            self.heading += rng.uniform(-0.8, 0.8)
            self.speed_factor = 0.35

    # --------------------------------------------------------------- physics
    def move(self, sim: "Simulation", dt: float) -> None:
        sp = self.species
        # Pursuit: a hunting predator continuously re-aims at its moving target.
        if self.state == HUNTING and self.target is not None and self.target.alive:
            self._steer_towards(self.target.x, self.target.y)
        dist = sp.speed * self.speed_factor * dt
        if dist > 0:
            nx = self.x + math.cos(self.heading) * dist
            ny = self.y + math.sin(self.heading) * dist
            nx, ny = sim.world.clamp_position(nx, ny)
            if sim.can_enter(sp, nx, ny):
                self.x, self.y = nx, ny
            else:
                # Blocked (e.g. land animal at a river bank): turn around.
                self.heading += math.pi * (0.6 + 0.8 * sim.rng.random())
            # Bounce off world edges.
            half = sim.world.size / 2 - 0.5
            if abs(self.x) >= half or abs(self.y) >= half:
                self._steer_towards(0.0, 0.0)
        self.energy -= sp.move_cost * dist

    def act(self, sim: "Simulation", dt: float) -> None:
        """Continuous actions that happen every update (eating, catching)."""
        sp = self.species
        if self.state == GRAZING:
            eaten = sim.world.graze(self.x, self.y, sp.bite * dt)
            self.energy = min(sp.max_energy, self.energy + eaten * 0.9)
            if eaten > 0:
                sim.stats.plant_eaten += eaten
        elif self.state == HUNTING and self.target is not None:
            prey = self.target
            if not prey.alive:
                self.target = None
                return
            if _dist(self, prey) <= CATCH_RADIUS:
                sim.attempt_catch(self, prey)


def _dist(a: Organism, b: Organism) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)
