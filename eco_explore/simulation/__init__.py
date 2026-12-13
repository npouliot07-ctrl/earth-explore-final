"""Pure-Python ecosystem simulation (no 3D or GUI dependencies)."""

from .environment import Conditions, ProducerProfile, World, comfort
from .engine import Simulation, SimEvent
from .organism import Organism
from .scenario import ScenarioLab
from .species import Species
from .stats import shannon_index, evenness

__all__ = [
    "Conditions", "ProducerProfile", "World", "comfort", "Simulation", "SimEvent",
    "Organism", "ScenarioLab", "Species", "shannon_index", "evenness",
]
