"""Check the real screen transitions into each environment, frame by frame.

    python tools/transition_check.py amazon coral_reef savannah arctic

For every environment: starts on its intro screen, presses "Enter environment" (the real animated path)
and watches each frame. Verifies the phases run in order (fade to black -> loading screen -> settle ->
loading text clears -> fade in), the loading screen shows real, never-decreasing progress, the loading
text is gone before the world appears, the fade-in lasts several frames, nothing raises, and the world
and its interface are complete at the end. Prints "TRANSITIONS OK" or the problems found.
"""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ECO_EXPLORE_SETTINGS", "none")
os.environ.setdefault("ALSOFT_DRIVERS", "null")

from eco_explore.app import configure_panda  # noqa: E402


def main(ecos: list[str]) -> int:
    configure_panda(1280, 800, vsync=False, msaa=0)
    from eco_explore.app import EcoExploreApp
    app = EcoExploreApp(start_screen="globe")
    problems: list[str] = []
    errors: list[str] = []
    orig_tb = traceback.print_exc

    def record_tb(*a, **k):
        errors.append(traceback.format_exc())
        orig_tb(*a, **k)
    traceback.print_exc = record_tb
    queue = list(ecos)
    st = {"eco": None, "frames": [], "t": 0, "wait": 0}

    def start(eco):
        st.update(eco=eco, frames=[], wait=0)
        app.show_screen("intro", instant=True, eco_id=eco)
        st["sounds"] = (app.audio.music.current, app.audio.ambient.current)
        app.screen.enter_environment()

    def finish(eco):
        fr = st["frames"]
        phases = [f["phase"] for f in fr]
        order = []
        for p in phases:
            if p and (not order or order[-1] != p):
                order.append(p)
        expect = ["fade_in", "swap", "loading", "settle", "clear_loading", "fade_out"]
        seq = [p for p in order if p in expect]
        if seq != [p for p in expect if p in seq] or "loading" not in seq or "fade_out" not in seq:
            problems.append(f"{eco}: phase order {order}")
        prog = [f["progress"] for f in fr if f["phase"] in ("loading", "settle")]
        if any(b < a - 1e-9 for a, b in zip(prog, prog[1:])):
            problems.append(f"{eco}: loading progress went backwards")
        if not prog or max(prog) < 0.99:
            problems.append(f"{eco}: loading never reached 100% ({max(prog) if prog else None})")
        labels = {f["label"] for f in fr if f["phase"] == "loading" and f["label"]}
        if len(labels) < 2:
            problems.append(f"{eco}: loading screen showed no step labels")
        fade = [f for f in fr if f["phase"] == "fade_out" and f["cover"] > 0.0]
        if len(fade) < 8:
            problems.append(f"{eco}: fade-in lasted only {len(fade)} frames")
        if any(f["loading_ui_visible"] for f in fade):
            problems.append(f"{eco}: loading text still visible while the world fades in")
        if any(f["cover"] < 0.999 and f["phase"] in ("loading", "settle") for f in fr):
            problems.append(f"{eco}: world visible before it was ready")
        scr = app.screen
        if not (scr.name == "environment" and scr.biome is not None and scr.biome.build_done
                and not scr.loading and scr.views and scr.pop_rows):
            problems.append(f"{eco}: environment incomplete after loading")
        if app.transitioning or not app.fade.isHidden():
            problems.append(f"{eco}: transition did not finish")
        # Audio: the intro's soundtrack and soundscape carry straight on into the world (same ecosystem,
        # so no restart), the previous ecosystem's tracks fade out, and no layer ever jumps in volume.
        eco_audio = app.eco_by_id[eco].audio
        if (app.audio.music.current_key, app.audio.ambient.current_key) != (eco_audio["music"], eco_audio["ambient"]):
            problems.append(f"{eco}: wrong sounds after loading ({app.audio.music.current_key}, "
                            f"{app.audio.ambient.current_key})")
        if (app.audio.music.current, app.audio.ambient.current) != st["sounds"]:
            problems.append(f"{eco}: soundtrack or soundscape restarted between intro and world")
        if max(f["voices"] for f in fr) > 2:
            problems.append(f"{eco}: more than two tracks of one layer sounding at once")
        jumps = [abs(b["vol"].get(k, 0) - a["vol"].get(k, 0)) for a, b in zip(fr, fr[1:]) for k in b["vol"]]
        if jumps and max(jumps) > 0.06:
            problems.append(f"{eco}: a layer's volume jumped by {max(jumps):.3f} in one frame")
        longest = max(f["dt"] for f in fr)
        print(f"  {eco:11} {len(fr):3} frames, {len(labels)} loading steps, fade-in {len(fade)} frames, "
              f"longest frame {longest:.2f} s, sounds {app.audio.music.current_key}+{app.audio.ambient.current_key}, "
              f"largest per-frame volume change {max(jumps) if jumps else 0:.3f}, "
              f"memory {int(open('/proc/self/status').read().split('VmRSS:')[1].split()[0]) // 1024} MB", flush=True)

    def tick(task):
        if st["eco"] is None:
            if st["wait"] < 2:
                st["wait"] += 1
                return task.cont
            if not queue:
                if errors:
                    problems.append(f"{len(errors)} error(s) printed: {errors[0][-400:]}")
                print("TRANSITIONS OK" if not problems else "TRANSITION PROBLEMS:\n  " + "\n  ".join(problems),
                      flush=True)
                app.userExit()
                return task.done
            start(queue.pop(0))
            return task.cont
        tr = getattr(app, "_tr", None) or {}
        frac, label = getattr(app.screen, "load_progress", (0.0, "")) if app.screen.name == "environment" else (0, "")
        st["frames"].append({"phase": tr.get("phase") if app.transitioning else None,
                             "cover": float(app.fade.getColorScale()[3]) if not app.fade.isHidden() else 0.0,
                             "loading_ui_visible": not app._loading_ui.isHidden()
                             and app._loading_ui.getColorScale()[3] > 0.01,
                             "progress": app._ld_shown if hasattr(app, "_ld_shown") else 0.0,
                             "label": label, "dt": globalClock.getDt(),  # noqa: F821
                             "voices": max(len(app.audio.music.playing()), len(app.audio.ambient.playing())),
                             "vol": {(ch.name, v.key): v.sound.getVolume() for ch in (app.audio.music, app.audio.ambient)
                                     for v in ch.voices}})
        if not app.transitioning and len(st["frames"]) > 5:
            finish(st["eco"])
            st["eco"] = None
            st["wait"] = 0
        return task.cont

    app.taskMgr.add(tick, "transition-check", sort=100)
    try:
        app.run()
    except SystemExit:
        pass
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["arctic"]))
