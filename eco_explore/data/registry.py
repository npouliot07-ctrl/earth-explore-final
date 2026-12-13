"""Ecosystem registry: loads ecosystem definitions from JSON.

Adding a new ecosystem only requires dropping a new JSON file into
``assets/data/ecosystems/`` - the globe, introduction, 3D builder, simulation
and lab all read from the :class:`Ecosystem` objects produced here.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import ECOSYSTEM_DIR
from ..simulation.environment import Conditions, ProducerProfile
from ..simulation.species import Species


@dataclass
class Ecosystem:
    id: str
    name: str
    region: str
    lat: float
    lon: float
    tagline: str
    description: str
    reference: dict[str, Any]
    visual: dict[str, Any]
    audio: dict[str, Any]
    narration: dict[str, Any]
    chapters: list[dict[str, str]]
    producer: ProducerProfile
    species: list[Species]
    world_size: float = 120.0
    grid_cells: int = 24
    water: dict | None = None
    default_temperature: float = 25.0
    temperature_range: tuple[float, float] = (0.0, 40.0)
    order: int = 0
    source_file: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def default_conditions(self) -> Conditions:
        return Conditions(temperature=self.default_temperature, water=1.0, food=1.0)

    def species_by_id(self, sid: str) -> Species:
        for s in self.species:
            if s.id == sid:
                return s
        raise KeyError(sid)

    def food_chain(self) -> list[tuple[str, str]]:
        """List of (eaten, eater) edges including the producer level."""
        edges = []
        for s in self.species:
            if s.eats_plants:
                edges.append((self.producer.name, s.name))
            for prey in s.diet:
                edges.append((self.species_by_id(prey).name, s.name))
        return edges

    def trophic_levels(self) -> list[list[str]]:
        """Group species names into producer / primary / secondary consumer levels."""
        level: dict[str, int] = {}

        def lvl(sp: Species, depth: int = 0) -> int:
            if sp.id in level:
                return level[sp.id]
            if depth > 10:
                return 1
            if not sp.diet:
                level[sp.id] = 1
            else:
                level[sp.id] = 1 + max(lvl(self.species_by_id(p), depth + 1) for p in sp.diet)
            return level[sp.id]

        for s in self.species:
            lvl(s)
        top = max(level.values()) if level else 1
        groups: list[list[str]] = [[self.producer.name]] + [[] for _ in range(top)]
        for s in self.species:
            groups[level[s.id]].append(s.name)
        return groups


def _load_one(path: Path) -> Ecosystem:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    try:
        species = [Species.from_dict(s) for s in data["species"]]
        eco = Ecosystem(
            id=data["id"],
            name=data["name"],
            region=data["region"],
            lat=float(data["location"]["lat"]),
            lon=float(data["location"]["lon"]),
            tagline=data.get("tagline", ""),
            description=data.get("description", ""),
            reference=data.get("reference", {}),
            visual=data.get("visual", {}),
            audio=data.get("audio", {}),
            narration=data.get("narration", {}),
            chapters=data.get("chapters", []),
            producer=ProducerProfile.from_dict(data.get("producer", {})),
            species=species,
            world_size=float(data.get("world_size", 120.0)),
            grid_cells=int(data.get("grid_cells", 24)),
            water=data.get("water"),
            default_temperature=float(data.get("default_temperature", 25.0)),
            temperature_range=tuple(data.get("temperature_range", [0.0, 40.0])),
            order=int(data.get("order", 0)),
            source_file=path.name,
        )
    except KeyError as exc:
        raise ValueError(f"{path.name}: missing required field {exc}") from exc
    ids = [s.id for s in species]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path.name}: duplicate species ids")
    for s in species:
        for prey in s.diet:
            if prey not in ids:
                raise ValueError(f"{path.name}: {s.id} eats unknown species {prey!r}")
    return eco


def load_ecosystems(directory: Path | None = None) -> list[Ecosystem]:
    """Load every ``*.json`` ecosystem, skipping (and reporting) broken files."""
    directory = directory or ECOSYSTEM_DIR
    ecosystems: list[Ecosystem] = []
    errors: list[str] = []
    for path in sorted(Path(directory).glob("*.json")):
        try:
            ecosystems.append(_load_one(path))
        except (ValueError, json.JSONDecodeError) as exc:
            errors.append(f"{path.name}: {exc}")
    for err in errors:
        print(f"[eco-explore] skipped ecosystem file - {err}")
    ecosystems.sort(key=lambda e: (e.order, e.name))
    return ecosystems
