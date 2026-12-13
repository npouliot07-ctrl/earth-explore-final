"""Species parameters used by the simulation.

Every organism in the simulation belongs to a :class:`Species`. The values are
loaded from the ecosystem JSON files in ``assets/data/ecosystems`` so that new
species (and whole new ecosystems) can be added without touching any code.

Time in the simulation is measured in *simulated days*. Lifespans and breeding
cycles are deliberately compressed (a lion does not live 15 simulated years) so
that population dynamics become visible within a few minutes of observation.
This simplification is documented in the README.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Trophic roles understood by the engine.
PRODUCER = "producer"
HERBIVORE = "herbivore"
CARNIVORE = "carnivore"
OMNIVORE = "omnivore"

VALID_ROLES = {HERBIVORE, CARNIVORE, OMNIVORE}

# Where an organism may move. "land" organisms avoid water cells, "water"
# organisms stay inside them, "air" and "canopy" organisms can go anywhere.
VALID_ZONES = {"land", "water", "air", "canopy"}


@dataclass
class Species:
    """Static, shared parameters for one species."""

    id: str
    name: str
    scientific_name: str
    role: str
    zone: str = "land"
    diet: list[str] = field(default_factory=list)  # prey species ids (carnivores/omnivores)
    eats_plants: bool = True

    # Movement (world units per simulated day) and perception (world units).
    speed: float = 20.0
    sight: float = 12.0

    # Energy budget (arbitrary energy units).
    max_energy: float = 100.0
    metabolism: float = 6.0          # energy spent per day at rest
    move_cost: float = 0.08          # extra energy per unit travelled
    bite: float = 12.0               # plant biomass eaten per day while feeding
    prey_energy: float = 60.0        # energy gained by a predator that eats this species

    # Life history.
    maturity_age: float = 8.0        # days before it can reproduce
    max_age: float = 80.0            # days before death of old age
    reproduce_energy: float = 70.0   # energy needed to reproduce
    reproduce_cooldown: float = 6.0  # days between births
    litter_size: int = 1
    catch_chance: float = 0.6        # base probability a predator succeeds when in range
    defense: float = 0.0             # 0..1, reduces predators' success (size, horns, herding)

    # Environmental tolerance.
    temp_optimum: float = 25.0       # deg C
    temp_tolerance: float = 6.0      # standard deviation of the comfort curve
    water_need: float = 0.5          # 0 = insensitive to drought, 1 = very sensitive

    # Initial state and limits.
    initial_count: int = 10
    max_population: int = 80

    # Presentation (used by the 3D layer, not by the simulation rules).
    body: str = "quadruped"
    color: tuple[float, float, float] = (0.6, 0.5, 0.4)
    accent: tuple[float, float, float] = (0.3, 0.25, 0.2)
    scale: float = 1.0
    info: dict[str, Any] = field(default_factory=dict)

    @property
    def is_predator(self) -> bool:
        return bool(self.diet)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Species":
        """Build a species from a JSON dictionary, validating key fields."""
        if "id" not in data or "name" not in data:
            raise ValueError("species definition needs at least 'id' and 'name'")
        role = data.get("role", HERBIVORE)
        if role not in VALID_ROLES:
            raise ValueError(f"species {data['id']!r}: unknown role {role!r}")
        zone = data.get("zone", "land")
        if zone not in VALID_ZONES:
            raise ValueError(f"species {data['id']!r}: unknown zone {zone!r}")

        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        kwargs = {k: v for k, v in data.items() if k in known}
        kwargs.setdefault("scientific_name", "")
        kwargs["role"] = role
        kwargs["zone"] = zone
        if "color" in kwargs:
            kwargs["color"] = tuple(kwargs["color"])
        if "accent" in kwargs:
            kwargs["accent"] = tuple(kwargs["accent"])
        if role == CARNIVORE and "eats_plants" not in data:
            kwargs["eats_plants"] = False
        species = cls(**kwargs)
        if species.max_age <= species.maturity_age:
            raise ValueError(f"species {species.id!r}: max_age must exceed maturity_age")
        return species
