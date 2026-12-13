"""Scripted, automated tour of EARTH EXPLORE that saves screenshots.

Used for testing (every screen is opened and exercised) and for README images.

    xvfb-run -s "-screen 0 1600x900x24" python tools/capture.py [steps...]

Each step is ``name`` from STEPS below; with no arguments every step runs.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"   # never read or write the user's settings

from eco_explore.app import configure_panda  # noqa: E402

OUT = ROOT / "docs" / "screenshots"


def run(script, size=(1600, 900), out=OUT, start_screen="globe"):
    configure_panda(*size, vsync=False, msaa=4)
    from eco_explore.app import EcoExploreApp
    app = EcoExploreApp(start_screen=start_screen)
    out.mkdir(parents=True, exist_ok=True)
    state = {"i": 0, "wait": 0.0, "t0": time.time()}
    errors = []

    def shot(name):
        app.graphicsEngine.renderFrame()
        app.screenshot(str(out / f"{name}.png"), defaultFilename=False)
        print("screenshot", name, flush=True)

    def tick(task):
        if state["wait"] > 0:
            state["wait"] -= globalClock.getDt()  # noqa: F821
            return task.cont
        if getattr(app, "transitioning", False):
            return task.cont       # like a person: wait for a screen to finish loading before the next action
        if state["i"] >= len(script):
            print(f"tour finished in {time.time() - state['t0']:.1f}s", flush=True)
            app.userExit()
            return task.done
        step = script[state["i"]]
        state["i"] += 1
        try:
            result = step(app, shot)
            state["wait"] = result if isinstance(result, (int, float)) else 0.1
        except Exception as exc:
            import traceback
            traceback.print_exc()
            errors.append(repr(exc))
            state["wait"] = 0.1
        return task.cont

    app.taskMgr.add(tick, "capture-tour", sort=100)
    try:
        app.run()
    except SystemExit:
        pass
    return errors


def globe_steps():
    return [
        lambda app, shot: 2.0,
        lambda app, shot: shot("01_globe"),
        lambda app, shot: (app.screen.select("amazon"), 2.0)[1],
        lambda app, shot: shot("02_globe_selected"),
    ]


def env_steps(ecos=("amazon", "savannah", "arctic", "coral_reef")):
    steps = []
    for i, eco in enumerate(ecos):
        steps += [
            (lambda e: lambda app, shot: (app.show_screen("environment", instant=True, eco_id=e), 4.0)[1])(eco),
            (lambda e, i: lambda app, shot: shot(f"1{i}_env_{e}"))(eco, i),
        ]
    return steps


def select_steps():
    def pick(app, shot):
        scr = app.screen
        org = [o for o in app.sim.organisms if o.species.zone == "land" or o.species.zone == "water"][0]
        scr.select(org.id)
        return 3.0
    return [lambda app, shot: (app.show_screen("environment", instant=True, eco_id="savannah"), 3.0)[1],
            pick, lambda app, shot: shot("20_env_selected")]


def intro_steps():
    return [lambda app, shot: (app.show_screen("intro", instant=True, eco_id="amazon"), 2.5)[1],
            lambda app, shot: shot("05_intro_amazon"),
            lambda app, shot: (app.screen.show_chapter(3), 1.5)[1],
            lambda app, shot: shot("06_intro_foodweb")]


def lab_steps():
    def compare(app, shot):
        app.screen.compare_toggle.set(True, notify=True)
        app.screen.s_temp.set(34, notify=True)
        app.screen.s_speed.set(20, notify=True)
        return 12.0
    return [lambda app, shot: (app.show_screen("lab", instant=True, eco_id="coral_reef"), 1.0)[1],
            compare, lambda app, shot: shot("30_lab_compare")]


def tour_steps():
    """Full user journey: every screen and the main controls, with assertions."""
    def check(cond, msg):
        if not cond:
            raise AssertionError(msg)

    def globe(app, shot):
        check(app.screen.name == "globe", "app should start on the globe")
        return 2.5

    def pick(app, shot):
        app.screen.select("savannah")
        check(app.screen.panel is not None, "info panel should open")
        return 2.0

    def fav(app, shot):
        app.screen._toggle_favorite()
        check("savannah" in app.settings["favorites"], "favourite should be saved")
        app.screen._toggle_favorite()
        check("savannah" not in app.settings["favorites"], "favourite should be removed")
        return 0.2

    def to_intro(app, shot):
        app.screen.enter_simulation()
        return 2.5

    def intro(app, shot):
        check(app.screen.name == "intro", "intro should open")
        check(app.narrator.speaking, "guided mode should start narration")
        app.screen.next_chapter()
        check(app.screen.chapter == 1, "next chapter")
        app.screen.toggle_narration()
        check(app.narrator.paused, "pause narration")
        app.screen.toggle_narration()
        check(not app.narrator.paused, "resume narration")
        return 1.5

    def skip(app, shot):
        app.screen.enter_environment()
        return 4.0

    def env(app, shot):
        check(app.screen.name == "environment", "environment should open")
        check(len(app.screen.views) == sum(app.sim.population_counts().values()), "one 3D view per organism")
        day0 = app.sim.day
        app.screen.toggle_pause()
        app.screen.toggle_pause()
        app.screen.speed_ctl.select(2, notify=True)
        app.screen._advance()
        check(app.sim.day >= day0 + 10, "advance 10 days")
        return 1.0

    def select(app, shot):
        scr = app.screen
        zebra = [o for o in app.sim.organisms if o.species.id == "zebra"]
        check(zebra, "zebras exist")
        scr.select(zebra[0].id)
        check(scr.info is not None, "species panel should open")
        return 3.0

    def lab(app, shot):
        app.screen._open_lab()
        return 2.5

    def lab_run(app, shot):
        scr = app.screen
        check(scr.name == "lab", "lab should open")
        check(scr.lab.a.sim is app.sim, "lab scenario A is the live simulation")
        scr.compare_toggle.set(True, notify=True)
        check(scr.lab.compare and scr.lab.b is not None, "compare creates scenario B")
        scr.s_water.set(0.15, notify=True)
        check(abs(scr.lab.b.sim.conditions.water - 0.15) < 1e-6, "slider changes scenario B water")
        scr._add_predators()
        scr.s_speed.set(20, notify=True)
        scr._advance()
        return 8.0

    def lab_reset(app, shot):
        scr = app.screen
        check(scr.lab.b.sim.day > 5, "scenario B advanced")
        scr.reset()
        check(scr.lab.a.sim.day == 0 and scr.lab.b.sim.day == 0, "reset restores day 0")
        return 1.0

    def back(app, shot):
        app.screen._back_env()
        return 3.0

    def to_globe(app, shot):
        app.screen._back_to_globe()
        return 2.5

    def settings(app, shot):
        app.toggle_settings()
        check(app.settings_panel is not None, "settings open")
        return 0.8

    def settings_close(app, shot):
        app.toggle_settings()
        app.toggle_help()
        return 0.8

    def resize(app, shot):
        from panda3d.core import WindowProperties
        wp = WindowProperties()
        wp.setSize(1280, 800)
        app.win.requestProperties(wp)
        return 1.5

    def resize_back(app, shot):
        from panda3d.core import WindowProperties
        wp = WindowProperties()
        wp.setSize(1600, 900)
        app.win.requestProperties(wp)
        return 1.5

    return [globe, lambda a, s: s("40_tour_globe"), pick, fav, lambda a, s: s("41_tour_selected"), to_intro, intro,
            lambda a, s: s("42_tour_intro"), skip, env, lambda a, s: s("43_tour_env"), select,
            lambda a, s: s("44_tour_species"), resize, lambda a, s: s("49_tour_resized"), resize_back, lab, lab_run, lambda a, s: s("45_tour_lab"), lab_reset, back,
            lambda a, s: s("46_tour_env_again"), to_globe, settings, lambda a, s: s("47_tour_settings"),
            settings_close, lambda a, s: s("48_tour_help")]


if __name__ == "__main__":
    names = sys.argv[1:] or ["globe"]
    steps = []
    for n in names:
        steps += globals()[f"{n}_steps"]()
    size = tuple(int(v) for v in os.environ.get("CAPTURE_SIZE", "1600x900").split("x"))
    errs = run(steps, size=size, out=Path(os.environ.get("CAPTURE_OUT", OUT)))
    print("ERRORS:", errs if errs else "none")
    sys.exit(1 if errs else 0)
