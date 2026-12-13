"""Plain-language summary of what changed in a simulation recently, and the recorded reasons.

Everything here is read from the simulation's own statistics (populations, births, deaths and their
causes, plant food), so the Lab only ever describes changes that really happened in the model.
"""

from __future__ import annotations

CAUSES = {"starvation": "starvation", "dehydration": "thirst", "predation": "predators", "old_age": "old age"}


def window(sim, days: float = 10.0):
    """(first, last) samples spanning roughly the last ``days`` simulated days."""
    s = sim.stats.samples
    if len(s) < 2:
        return None
    last = s[-1]
    first = next((x for x in s if x.day >= last.day - days), s[0])
    if first is last:
        first = s[-2]
    return first, last


def trend(sim, days: float = 10.0) -> int | None:
    """Total population now minus ``days`` ago."""
    w = window(sim, days)
    if w is None:
        return None
    return sum(w[1].populations.values()) - sum(w[0].populations.values())


def summary(sim, species, days: float = 10.0) -> list[str]:
    """Up to four short lines: overall change, the species that moved most, why animals died, plant food."""
    w = window(sim, days)
    if w is None:
        return ["Run the simulation to see how the ecosystem changes over time."]
    first, last = w
    s = sim.stats.samples
    span = [x for x in s if first.day < x.day <= last.day]
    d0, d1 = first.day, last.day
    p0, p1 = sum(first.populations.values()), sum(last.populations.values())
    births = sum(sum(x.births.values()) for x in span)
    deaths = sum(sum(x.deaths.values()) for x in span)
    lines = []
    change = p1 - p0
    head = f"Days {d0:.0f}-{d1:.0f}: {p0} → {p1} animals"
    if change == 0:
        lines.append(f"{head} - births ({births}) balanced deaths ({deaths}).")
    else:
        lines.append(f"{head} ({'+' if change > 0 else '−'}{abs(change)}): {births} born, {deaths} died.")
    names = {sp.id: sp.name for sp in species}
    moves = sorted(((last.populations.get(k, 0) - first.populations.get(k, 0), k) for k in names),
                   key=lambda m: -abs(m[0]))
    moved = []
    for delta, k in moves[:3]:
        if delta == 0:
            continue
        a, b = first.populations.get(k, 0), last.populations.get(k, 0)
        note = " (gone from the area)" if b == 0 and a > 0 else ""
        moved.append(f"{names[k]} {a} → {b}{note}")
    if moved:
        lines.append("Biggest changes: " + ", ".join(moved) + ".")
    causes: dict[str, int] = {}
    for x in span:
        for c, n in x.deaths_by_cause.items():
            causes[c] = causes.get(c, 0) + n
    if deaths:
        top = sorted(causes.items(), key=lambda kv: -kv[1])
        lines.append("Why animals died: " + ", ".join(f"{CAUSES.get(c, c)} {n}" for c, n in top if n) + ".")
    f0, f1 = first.food_index * 100, last.food_index * 100
    cond = sim.conditions
    if abs(f1 - f0) >= 3:
        verb = "fell" if f1 < f0 else "recovered"
        lines.append(f"Plant food {verb} from {f0:.0f}% to {f1:.0f}% (water {cond.water * 100:.0f}%, "
                     f"food {cond.food * 100:.0f}%, {cond.temperature:.0f} °C).")
    else:
        lines.append(f"Plant food steady at about {f1:.0f}% of normal.")
    return lines[:4]
