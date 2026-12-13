"""Tests for the ecosystem simulation engine (no 3D/GUI required)."""

from __future__ import annotations

import math
import random
import statistics

import pytest

from eco_explore.data.registry import load_ecosystems
from eco_explore.simulation import (
    Conditions, ScenarioLab, Simulation, Species, comfort, evenness, shannon_index,
)
from eco_explore.simulation.layout import make_water_fn
from eco_explore.simulation.spatial import SpatialHash


@pytest.fixture(scope="module")
def ecosystems():
    return {e.id: e for e in load_ecosystems()}


def herbivore_total(sim: Simulation) -> int:
    return sum(c for sid, c in sim.population_counts().items() if not sim.species[sid].diet)


# ----------------------------------------------------------------- registry
def test_all_four_ecosystems_load(ecosystems):
    assert set(ecosystems) == {"amazon", "savannah", "arctic", "coral_reef"}
    for eco in ecosystems.values():
        assert len(eco.species) >= 5
        assert any(s.diet for s in eco.species), f"{eco.id} has no predator"
        assert eco.narration["intro"], f"{eco.id} has no intro narration"
        assert len(eco.chapters) == len(eco.narration["intro"])
        for s in eco.species:
            assert s.id in eco.narration["species"], f"no narration for {s.id}"


def test_food_chain_levels(ecosystems):
    levels = ecosystems["amazon"].trophic_levels()
    assert levels[0] == ["Leaves & fruit"]
    assert "Jaguar" in levels[-1] or "Harpy Eagle" in levels[-1]


def test_species_validation_rejects_bad_data():
    with pytest.raises(ValueError):
        Species.from_dict({"id": "x", "name": "X", "role": "wizard"})
    with pytest.raises(ValueError):
        Species.from_dict({"id": "x", "name": "X", "role": "herbivore", "maturity_age": 50, "max_age": 10})


def test_unknown_prey_rejected(ecosystems):
    eco = ecosystems["amazon"]
    bad = Species.from_dict({"id": "ghost", "name": "Ghost", "role": "carnivore", "diet": ["unicorn"]})
    with pytest.raises(ValueError):
        Simulation(eco.species + [bad], eco.producer, eco.default_conditions())


# ------------------------------------------------------------------ maths
def test_shannon_index():
    assert shannon_index([10]) == 0.0
    assert shannon_index([0, 0]) == 0.0
    assert shannon_index([5, 5]) == pytest.approx(math.log(2))
    assert shannon_index({"a": 1, "b": 1, "c": 1, "d": 1}) == pytest.approx(math.log(4))
    assert evenness({"a": 5, "b": 5, "c": 0}) == pytest.approx(1.0)


def test_comfort_curve():
    assert comfort(25, 25, 5) == pytest.approx(1.0)
    assert comfort(30, 25, 5) == pytest.approx(math.exp(-0.5))
    assert comfort(40, 25, 5) < comfort(30, 25, 5)


def test_spatial_hash_matches_brute_force():
    class P:
        def __init__(self, x, y):
            self.x, self.y = x, y
    rng = random.Random(3)
    pts = [P(rng.uniform(-50, 50), rng.uniform(-50, 50)) for _ in range(400)]
    h = SpatialHash(7.5)
    h.rebuild(pts)
    for _ in range(25):
        qx, qy, r = rng.uniform(-50, 50), rng.uniform(-50, 50), rng.uniform(1, 20)
        fast = set(map(id, h.query(qx, qy, r)))
        slow = {id(p) for p in pts if (p.x - qx) ** 2 + (p.y - qy) ** 2 <= r * r}
        assert fast == slow


def test_water_layouts():
    river = make_water_fn({"type": "river", "width": 8, "amplitude": 0, "offset": 0}, 100)
    assert river(0, 10) and not river(20, 10)
    pools = make_water_fn({"type": "pools", "pools": [[0, 0, 5]]}, 100)
    assert pools(1, 1) and not pools(10, 10)
    assert make_water_fn({"type": "all"}, 100)(3, 3)
    assert not make_water_fn(None, 100)(0, 0)


# -------------------------------------------------------------- behaviour
def test_determinism_and_reset(ecosystems):
    eco = ecosystems["savannah"]
    a = Simulation.from_ecosystem(eco, seed=11)
    b = Simulation.from_ecosystem(eco, seed=11)
    a.step(25)
    b.step(25)
    assert a.population_counts() == b.population_counts()
    initial = Simulation.from_ecosystem(eco, seed=11).population_counts()
    a.reset()
    assert a.day == 0
    assert a.population_counts() == initial
    assert len(a.stats.samples) == 1


def test_step_size_independent_day_counter(ecosystems):
    sim = Simulation.from_ecosystem(ecosystems["arctic"], seed=2)
    sim.step(0.5)
    sim.step(1.5)
    assert sim.day == pytest.approx(2.0)
    assert len(sim.stats.samples) >= 3  # day 0, 1, 2


def test_land_animals_stay_out_of_water(ecosystems):
    sim = Simulation.from_ecosystem(ecosystems["amazon"], seed=5)
    sim.step(20)
    for o in sim.organisms:
        if o.species.zone == "land":
            assert not sim.world.is_water(o.x, o.y), o.species.id


def test_aquatic_animals_stay_in_water(ecosystems):
    sim = Simulation.from_ecosystem(ecosystems["coral_reef"], seed=5)
    sim.step(10)
    assert all(sim.world.is_water(o.x, o.y) for o in sim.organisms)


def test_births_and_deaths_happen(ecosystems):
    sim = Simulation.from_ecosystem(ecosystems["amazon"], seed=1)
    sim.step(60)
    assert sim.stats.total_births > 20
    assert sim.stats.total_deaths > 10
    causes = set()
    for s in sim.stats.samples:
        causes.update(s.deaths_by_cause)
    assert "predation" in causes


def _mean_herbivores(eco, cond: Conditions, days=50, seeds=(1, 2, 3)):
    vals = []
    for seed in seeds:
        sim = Simulation.from_ecosystem(eco, seed=seed, conditions=cond)
        sim.step(days)
        vals.append(herbivore_total(sim))
    return statistics.mean(vals)


def test_food_availability_affects_herbivores(ecosystems):
    eco = ecosystems["savannah"]
    normal = _mean_herbivores(eco, Conditions(eco.default_temperature, 1.0, 1.0))
    scarce = _mean_herbivores(eco, Conditions(eco.default_temperature, 1.0, 0.15))
    assert scarce < normal * 0.75, (scarce, normal)


def test_extreme_heat_harms_arctic_species(ecosystems):
    eco = ecosystems["arctic"]
    normal = _mean_herbivores(eco, Conditions(8, 1.0, 1.0))
    hot = _mean_herbivores(eco, Conditions(26, 1.0, 1.0))
    assert hot < normal * 0.6, (hot, normal)


def test_drought_causes_dehydration_deaths(ecosystems):
    eco = ecosystems["savannah"]
    sim = Simulation.from_ecosystem(eco, seed=4, conditions=Conditions(24, 0.05, 1.0))
    sim.step(30)
    causes = {}
    for s in sim.stats.samples:
        for k, v in s.deaths_by_cause.items():
            causes[k] = causes.get(k, 0) + v
    assert causes.get("dehydration", 0) > 0


def test_coral_bleaching(ecosystems):
    eco = ecosystems["coral_reef"]
    hot = Simulation.from_ecosystem(eco, seed=1, conditions=Conditions(32, 1, 1))
    cool = Simulation.from_ecosystem(eco, seed=1, conditions=Conditions(27, 1, 1))
    hot.step(40)
    cool.step(40)
    assert hot.world.stress < 0.5
    assert cool.world.stress == pytest.approx(1.0)
    assert hot.world.food_index() < cool.world.food_index()
    assert hot.health_label()[0] in ("Critical", "Collapsed")


def test_introducing_predators(ecosystems):
    eco = ecosystems["savannah"]
    sim = Simulation.from_ecosystem(eco, seed=3)
    before = sim.population("lion")
    sid, added = sim.introduce_predators(5)
    assert sid == "lion" and added == 5
    assert sim.population("lion") == before + 5
    # More predators => more prey killed over the next weeks (vs. control run).
    control = Simulation.from_ecosystem(eco, seed=3)
    sim.step(30)
    control.step(30)
    def predation(s):
        return sum(x.deaths_by_cause.get("predation", 0) for x in s.stats.samples)
    assert predation(sim) > predation(control)


def test_population_caps_respected(ecosystems):
    eco = ecosystems["arctic"]
    sim = Simulation.from_ecosystem(eco, seed=1, population_scale=5.0)
    for sid, count in sim.population_counts().items():
        assert count <= sim.species[sid].max_population


def test_immigration_toggle(ecosystems):
    eco = ecosystems["amazon"]
    sim = Simulation.from_ecosystem(eco, seed=1)
    sim.immigration = False
    for o in list(sim.organisms):
        if o.species.id == "jaguar":
            sim.kill(o, "predation")
    sim.step(60)
    assert sim.population("jaguar") == 0
    sim2 = Simulation.from_ecosystem(eco, seed=1)
    for o in list(sim2.organisms):
        if o.species.id == "jaguar":
            sim2.kill(o, "predation")
    sim2.step(120)
    assert sim2.stats.immigrants > 0


def test_population_counter_matches_list(ecosystems):
    sim = Simulation.from_ecosystem(ecosystems["coral_reef"], seed=9)
    sim.step(30)
    real = {}
    for o in sim.organisms:
        if o.alive:
            real[o.species.id] = real.get(o.species.id, 0) + 1
    assert {k: v for k, v in sim.population_counts().items() if v} == real


# --------------------------------------------------------------- scenario
def test_scenario_compare(ecosystems):
    eco = ecosystems["arctic"]
    primary = Simulation.from_ecosystem(eco, seed=8)
    lab = ScenarioLab(primary, eco)
    lab.enable_compare(Conditions(8, 1, 1))
    lab.advance(15)
    assert lab.a.sim.population_counts() == lab.b.sim.population_counts()  # same seed, same conditions
    lab.reset()
    lab.b.sim.reset(Conditions(24, 1, 1))
    done = lab.advance(40)
    assert done == pytest.approx(40)
    assert herbivore_total(lab.b.sim) < herbivore_total(lab.a.sim)


def test_advance_respects_time_budget(ecosystems):
    lab = ScenarioLab(Simulation.from_ecosystem(ecosystems["coral_reef"], seed=1), ecosystems["coral_reef"])
    done = lab.advance(1000, budget_seconds=0.05)
    assert 0 < done < 1000


# --------------------------------------------------------------- edge cases
def test_conditions_are_clamped():
    c = Conditions(temperature=500, water=-3, food=99).clamp()
    assert c.temperature == 60 and c.water == 0 and c.food == 3


def test_zero_or_negative_step_is_a_no_op(ecosystems):
    sim = Simulation.from_ecosystem(ecosystems["amazon"], seed=1)
    before = sim.population_counts()
    sim.step(0)
    sim.step(-5)
    assert sim.day == 0 and sim.population_counts() == before


def test_total_collapse_is_handled(ecosystems):
    """No food and no water: everything dies, nothing crashes, nothing immigrates."""
    eco = ecosystems["savannah"]
    sim = Simulation.from_ecosystem(eco, seed=2, conditions=Conditions(eco.default_temperature, 0.0, 0.0))
    sim.step(150)
    assert sum(sim.population_counts().values()) == 0
    assert sim.health_label()[0] == "Collapsed"
    assert sim.stats.immigrants == 0
    sim.step(5)                       # stepping an empty world is still fine
    from eco_explore.simulation import shannon_index
    assert shannon_index(sim.population_counts()) == 0.0


def test_unknown_species_rejected(ecosystems):
    sim = Simulation.from_ecosystem(ecosystems["amazon"], seed=1)
    with pytest.raises(KeyError):
        sim.add_organisms("unicorn", 3)


def test_long_run_stays_alive_at_default_conditions(ecosystems):
    """Tuning guard: at default conditions each ecosystem keeps most species for 200 days."""
    for eco in ecosystems.values():
        sim = Simulation.from_ecosystem(eco, seed=11)
        sim.step(200)
        alive = sum(1 for c in sim.population_counts().values() if c > 0)
        assert alive >= len(eco.species) - 2, (eco.id, sim.population_counts())


def test_change_summary_reads_the_model():
    """The Lab's 'what changed' lines come from the recorded statistics and follow a drought."""
    from eco_explore.analytics import explain
    from eco_explore.data.registry import load_ecosystems
    from eco_explore.simulation import Simulation
    eco = next(e for e in load_ecosystems() if e.id == "savannah")
    sim = Simulation.from_ecosystem(eco, seed=7)
    assert explain.summary(sim, eco.species)[0].startswith("Run the simulation")
    for _ in range(40):
        sim.step(0.5)
    lines = explain.summary(sim, eco.species)
    assert lines[0].startswith("Days ") and len(lines) >= 3
    total = sum(sim.population_counts().values())
    assert f"→ {total} animals" in lines[0]
    sim.set_conditions(water=0.05, food=0.2)
    for _ in range(40):
        sim.step(0.5)
    text = " ".join(explain.summary(sim, eco.species))
    assert "Plant food fell" in text or "steady at about" in text
    assert explain.trend(sim) is not None
