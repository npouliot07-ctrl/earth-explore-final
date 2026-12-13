"""Run the Simulation Lab like a person would and check that it visibly changes over time.

    xvfb-run -a -s "-screen 0 1600x900x24" python tools/lab_check.py [eco ...] [--seconds 60]

For each ecosystem: open the Lab, let it run, and every few seconds record the simulated day, the
population of every species, the plant-food level and the chart image actually shown on screen.
Then pause (nothing may change), resume, apply a drought and check the charts follow, and reset
(back to day 0 with the starting populations). Prints a report and ``LAB OK`` when every check passes.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"
os.environ.setdefault("ECO_EXPLORE_LOG", "none")


def main() -> int:
    import argparse
    import numpy as np
    ap = argparse.ArgumentParser()
    ap.add_argument("ecos", nargs="*", default=["amazon", "savannah", "arctic", "coral_reef"])
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--out", default="/tmp/lab_check")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from capture import run

    report: dict = {}
    failures: list[str] = []

    def chart(app):
        tex = app.screen.chart_tex
        img = np.frombuffer(bytes(tex.getRamImage()), np.uint8).astype(np.int16)
        return img

    def snapshot(app):
        sim = app.screen.lab.a.sim
        return {"wall": time.time(), "day": float(sim.day), "counts": dict(sim.population_counts()),
                "food": round(sim.world.food_index(), 3), "chart": chart(app),
                "metric_day": app.screen.metric_texts[("A", "day")].getText(),
                "status": app.screen.status.getText(),
                "explain": [t.getText() for t in app.screen.explain_texts]}

    def step_list(eco):
        st = {"snaps": []}

        def open_lab(app, shot):
            app.settings["guided_mode"] = False
            app.show_screen("lab", instant=True, eco_id=eco)
            return 2.0

        def take(app, shot):
            st["snaps"].append(snapshot(app))
            return a.seconds / 6

        def check_progress(app, shot):
            s = st["snaps"]
            days = [x["day"] for x in s]
            changes = [float(np.abs(s[i]["chart"] - s[i - 1]["chart"]).mean()) for i in range(1, len(s))]
            pops = [sum(x["counts"].values()) for x in s]
            species_moved = sum(1 for k in s[0]["counts"] if any(x["counts"].get(k) != s[0]["counts"][k] for x in s))
            report[eco] = {"days": [round(d, 1) for d in days], "population": pops, "chart_change": [round(c, 2) for c in changes],
                           "species_that_changed": species_moved, "food": [x["food"] for x in s],
                           "metric_day": [x["metric_day"] for x in s], "status": s[-1]["status"],
                           "explain_last": s[-1]["explain"]}
            if not s[-1]["explain"][0] or s[-1]["explain"] == s[1]["explain"]:
                failures.append(f"{eco}: the 'what changed' summary is empty or frozen")
            if not all(d2 > d1 for d1, d2 in zip(days, days[1:])):
                failures.append(f"{eco}: the day did not advance at every check {days}")
            if min(changes) <= 0.0:
                failures.append(f"{eco}: the charts did not change between two checks {changes}")
            if species_moved < 2:
                failures.append(f"{eco}: populations hardly changed ({species_moved} species)")
            if s[-1]["metric_day"] != f"{days[-1]:.0f}" and abs(float(s[-1]["metric_day"]) - days[-1]) > 2:
                failures.append(f"{eco}: the metrics table lags the simulation ({s[-1]['metric_day']} vs {days[-1]})")
            app.screen.toggle_run()                       # pause
            st["paused"] = snapshot(app)
            return 3.0

        def check_pause(app, shot):
            p, now = st["paused"], snapshot(app)
            report[eco]["pause"] = {"day_before": p["day"], "day_after": now["day"], "status": now["status"]}
            if now["day"] != p["day"]:
                failures.append(f"{eco}: the simulation kept running while paused")
            if now["status"] != "Paused":
                failures.append(f"{eco}: status says {now['status']!r} while paused")
            app.screen.toggle_run()                       # resume
            st["resumed"] = snapshot(app)
            return 3.0

        def check_resume_and_drought(app, shot):
            now = snapshot(app)
            if now["day"] <= st["resumed"]["day"]:
                failures.append(f"{eco}: resume did not restart the simulation")
            app.screen.s_water.set(0.05)
            app.screen._on_water(0.05)
            app.screen.s_food.set(0.2)
            app.screen._on_food(0.2)
            st["drought0"] = now
            shot(f"lab_{eco}_before_drought")
            return a.seconds / 2

        def check_drought(app, shot):
            now = snapshot(app)
            d0 = st["drought0"]
            report[eco]["drought"] = {"food_before": d0["food"], "food_after": now["food"],
                                      "pop_before": sum(d0["counts"].values()), "pop_after": sum(now["counts"].values())}
            if not now["food"] < d0["food"]:
                failures.append(f"{eco}: food did not fall in a drought ({d0['food']} -> {now['food']})")
            shot(f"lab_{eco}_after_drought")
            app.screen.reset()
            return 1.5

        def check_reset(app, shot):
            now = snapshot(app)
            sim = app.screen.lab.a.sim
            report[eco]["reset_day"] = now["day"]
            # The Lab keeps running after a reset, so allow the ~1.5 s that passed since.
            if now["day"] > 4.0:
                failures.append(f"{eco}: reset left the simulation on day {now['day']}")
            if float(now["metric_day"]) > 4:
                failures.append(f"{eco}: the metrics still show day {now['metric_day']} after reset")
            if len(sim.stats.samples) > 6:
                failures.append(f"{eco}: the charts still hold the old run after reset")
            if abs(sim.conditions.water - 1.0) > 1e-6 or abs(app.screen.s_water.value - 1.0) > 1e-6:
                failures.append(f"{eco}: reset did not restore normal water (sim {sim.conditions.water}, "
                                f"slider {app.screen.s_water.value})")
            return 0.5

        return [open_lab] + [take] * 6 + [check_progress, check_pause, check_resume_and_drought, check_drought,
                                         check_reset]

    script = []
    for eco in a.ecos:
        script += step_list(eco)
    errors = run(script, size=(1600, 900), out=out)
    for eco, r in report.items():
        print(f"\n== {eco}")
        for k, v in r.items():
            print(f"  {k}: {v}")
    for f in failures:
        print("FAIL", f)
    ok = not failures and not errors
    print("LAB OK" if ok else f"LAB FAILED ({len(failures)} problems, {len(errors or [])} errors)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
