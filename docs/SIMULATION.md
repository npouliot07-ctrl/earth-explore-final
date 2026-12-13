# The ecosystem model

EARTH EXPLORE's simulation is an **individual-based (agent-based) model**: every
animal is an `Organism` with its own position, energy, age and behaviour, living
on a grid of plant (or algae) biomass. Population curves are never scripted -
they *emerge* from thousands of individual decisions.

All code lives in `eco_explore/simulation/` and has no dependency on the 3D
engine, so it is unit-tested on its own (`tests/test_simulation.py`).

## Time

* The unit of time is the **simulated day**. At 1x speed the 3D world runs at
  0.5 days per real second; the lab runs up to 20x.
* Internally the engine integrates in steps of at most 0.05 days, and
  organisms re-evaluate their behaviour every 0.15 days.
* Life histories are **compressed** (a lion lives ~150 simulated days, not 15
  years) so that births, deaths and predator-prey cycles are visible within
  minutes. Ratios between species (who lives longer, who breeds faster) are
  kept plausible; absolute durations are not realistic.

## Producers - the resource grid

The world (110-130 units square) is divided into 22-24 cells per side. Each
cell holds plant biomass `B` that grows logistically:

```
dB/dt = r · B · (1 − B / K)
r = r0 · food · comfort(T) · min(water, 1.4)^0.8
K = K0 · fertility(cell) · min(1.5, 0.25 + 0.75·water) · health
```

* `comfort(T)` is a Gaussian tolerance curve around the producers' optimum
  temperature (e.g. 27 °C for the Amazon, 10 °C for tundra lichen).
* Fertility varies per cell so herds move between rich and poor patches.
* Water cells (rivers, waterholes, sea) grow nothing for land animals.
* **Coral bleaching:** reef producers have a stress threshold (29.5 °C). Above
  it, `health` falls in proportion to the excess temperature; below it, it
  recovers slowly. This reproduces the qualitative behaviour of real bleaching
  events (NOAA Coral Reef Watch uses ~1 °C above the summer maximum).

## Animals - the behaviour state machine

Every 0.15 days each organism chooses the highest-priority behaviour that
applies:

| Priority | State | Trigger | Action |
|---|---|---|---|
| 1 | Fleeing | a predator of this species within 60% of sight | run directly away at full speed |
| 2 | Hunting | hungry predator, prey in sight | pursue (re-aims every step), attempt a catch within 1.6 units |
| 3 | Grazing | hungry herbivore on a rich cell | stop and eat biomass |
| 4 | Searching for food | hungry, nothing here | walk to the richest cell in sight; predators patrol |
| 5 | Seeking a mate | adult, well fed, not on cooldown | approach a partner, then reproduce |
| 6 | Wandering / Resting | otherwise | drift on a smoothly varying heading, or rest |

*Hunger has hysteresis:* an animal starts feeding below 65% energy and keeps
going until 95%, otherwise it could never build the reserves needed to breed.

### Energy

```
energy −= metabolism · (1 + 1.5·(1 − comfort(T)) + 1.2·drought·water_need) · dt
energy −= move_cost · distance
```

Grazing adds 90% of the biomass eaten; a successful hunt adds the prey's
`prey_energy`. An animal dies of **starvation** (or **dehydration** when the
drought term dominates) at zero energy, and of **old age** at `max_age`.

### Predation

```
p(catch) = catch_chance · min(1.3, √(v_pred / v_prey)) · (1 − defence) · (0.85 if fleeing) · rarity²
rarity   = min(1, N_prey / (0.3 · max_population_prey))
```

* `defence` models size and group defence (adult elephants 0.92, giraffes 0.7).
* The `rarity²` term is a **Type III functional response**: when a prey species
  is rare, survivors find refuges and predators switch to more common prey.
  Without it, predators wiped out their prey in most runs.

### Reproduction

* Needs adulthood, energy above a threshold, no cooldown and a partner.
* Success probability `= √comfort(T) · (1 − (N / N_max)²)` - temperature stress
  and crowding (territory limits) both reduce breeding.
* Litter size is per species (lemmings 3, elephants 1); offspring start at 45%
  energy and grow to full size visually as they mature.
* **Partner search:** common species look within 2x their sight. Species with
  fewer than 12 individuals (typically top predators) find partners across the
  territory - a stand-in for long-range calls and scent marking.

### Immigration (rescue effect)

The simulated area is a patch of a much larger ecosystem. When a species is
locally extinct, two individuals may arrive from neighbouring territory
(probability 4% per day) **only if the patch can support them**: temperature
comfort ≥ 0.35, enough water, and food or prey available. Under hostile
conditions nothing arrives, so genuine collapses still happen. The lab has a
toggle to switch immigration off for closed-system experiments.

## Algorithms and data structures

* **Spatial hash** (`spatial.py`): organisms are bucketed into 12-unit cells so
  "nearest predator / prey / mate" queries inspect only nearby buckets - roughly
  O(n) per tick instead of O(n²). Verified against brute force in the tests.
* **O(1) population counters** maintained on every birth and death (profiling
  showed population scans were the hottest path; see *Lessons learned*).
* Cached world layout (water cells, base capacity) - a 3x speed-up on the reef.
* Deterministic `random.Random(seed)` per simulation: the same seed and
  conditions give an identical run, which is what makes A/B comparison a
  controlled experiment.

## Statistics

`StatsRecorder` samples once per simulated day: population per species,
births, deaths by cause, food index, producer health, conditions, and the
**Shannon diversity index** `H′ = −Σ pᵢ ln pᵢ`.

## Simulated vs. real data

Everything in the live population panel, the lab charts and the metrics row is
**model output** and is labelled *SIMULATED* / *MODEL OUTPUT* in the interface.
Published, real-world figures (average temperature, rainfall, area, species
counts, IUCN status) appear only in the information panels and the lab's
*Real-world reference* box, marked "published figures - not simulated", with
sources listed in `docs/CREDITS.md`. The biodiversity score shown on the globe
is an editorial index, labelled as such.

## Known simplifications

* Producers are a grid, not individual plants; all herbivores in an ecosystem
  share one food resource (canopy feeders and grazers compete directly).
* No seasons, day/night cycle, age structure beyond juvenile/adult, disease or
  sex ratios (any two adults can breed).
* Movement is 2D; altitude (flight, canopy, swimming depth) is visual only.
* Parameters were tuned so each ecosystem is dynamic but persistent at default
  conditions over hundreds of days across many random seeds - they are not
  fitted to field data.
