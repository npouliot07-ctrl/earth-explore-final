"""Press "Narrate" for every animal in every world and check what the narrator actually does.

    xvfb-run python tools/species_narration_check.py

For each of the 24 species, in its own world, with guided mode OFF (so only the button speaks):
  * select one individual (as a click would) - nothing must start by itself;
  * press Narrate - exactly that species' line must start, from a real voice file, and be playing;
  * the button must read "Stop" while it plays;
  * select the next animal - the previous line must stop (never two voices);
  * for the last animal: press the button again - the line must stop and the button read "Narrate".
Leaving the world must leave the narrator silent. Prints one row per species and SPECIES NARRATION OK.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ.setdefault("ECO_EXPLORE_SETTINGS", "none")
os.environ.setdefault("ECO_EXPLORE_LOG", "none")
os.environ["ECO_EXPLORE_SCANS"] = "off"          # the plain world loads fastest; narration is the same


def main() -> int:
    from eco_explore.app import EcoExploreApp, configure_panda
    configure_panda(960, 540, False, vsync=False, msaa=0)
    app = EcoExploreApp(start_screen="globe")
    app.settings["guided_mode"] = False
    app.settings["narration_enabled"] = True
    ecos = [e.id for e in app.ecosystems]
    events = []
    app.narrator.listeners.append(lambda e, line: events.append((e, line.id if line else None)))
    st = {"eco": -1, "phase": "next_eco", "t": time.time(), "queue": [], "sid": None}
    rows, errors = [], []

    def fail(msg):
        errors.append(msg)

    def tick(task):
        scr, n = app.screen, app.narrator
        now = time.time()
        if now - st["t"] < 0.6:
            return task.cont
        if st["phase"] == "next_eco":
            if st["eco"] >= 0 and n.current is not None:
                fail(f"{ecos[st['eco']]}: narrator still speaking after the last animal was stopped")
            st["eco"] += 1
            if st["eco"] >= len(ecos):
                app.show_screen("globe", instant=True)
                st["phase"] = "left"
                st["t"] = now
                return task.cont
            app.show_screen("environment", instant=True, eco_id=ecos[st["eco"]])
            st["phase"] = "loading"
        elif st["phase"] == "loading":
            if getattr(scr, "biome", None) is not None and not getattr(scr, "loading", False):
                n.stop()
                events.clear()
                st["queue"] = list(dict.fromkeys(o.species.id for o in app.sim.organisms))
                st["phase"] = "select"
                st["t"] = now + 1.0
        elif st["phase"] == "select":
            if not st["queue"]:
                # Last animal of this world: the button must also stop its own line.
                scr._narrate_species(st["sid"])
                scr._sync_narrate_button()
                if n.current is not None:
                    fail(f"{st['sid']}: pressing the button while playing did not stop the line")
                if scr.narrate_btn is not None and scr.narrate_btn["text"] != "Narrate":
                    fail(f"{st['sid']}: button did not return to 'Narrate'")
                scr.select(None)
                st["phase"] = "next_eco"
                st["t"] = now
                return task.cont
            prev = st["sid"]
            sid = st["queue"].pop(0)
            alive = [o for o in app.sim.organisms if o.species.id == sid and o.alive]
            if not alive:
                fail(f"{sid}: no living individual to select")
                return task.cont
            events.clear()
            scr.select(alive[0].id)
            if prev and n.current is not None:
                fail(f"{sid}: {n.current.id} (previous animal) kept playing after selecting another")
            if any(e == "start" for e, _ in events):
                fail(f"{sid}: narration started by itself with guided mode off")
            st["sid"] = sid
            events.clear()
            scr._narrate_species(sid)                       # what the Narrate button calls
            st["phase"] = "listen"
            st["t"] = now
        elif st["phase"] == "listen":
            sid = st["sid"]
            want = scr.eco.narration["species"].get(sid, {}).get("id")
            starts = [i for e, i in events if e == "start"]
            cur = n.current.id if n.current else None
            snd = n.sound
            playing = snd is not None and snd.length() > 1.0 and (snd.status() == snd.PLAYING or snd.getTime() > 0.05)
            scr._sync_narrate_button()
            label = scr.narrate_btn["text"] if scr.narrate_btn is not None else "?"
            ok = want is not None and starts == [want] and cur == want and playing and label == "Stop"
            voice = Path(getattr(n, "_voice_path", "")).name if snd is not None else "-"
            rows.append((scr.eco.id, sid, want, voice, f"{snd.length():.1f}s" if snd is not None else "-", label, "ok" if ok else "FAIL"))
            if not ok:
                fail(f"{sid}: wanted {want}, started {starts}, current {cur}, playing {playing}, button '{label}'")
            st["phase"] = "select"
            st["t"] = now
        elif st["phase"] == "left":
            if n.current is not None or n.sound is not None:
                fail("narrator still active after leaving the world")
            app.userExit()
        if now - st["t"] > 600:
            fail("timed out")
            app.userExit()
        return task.cont

    app.taskMgr.add(tick, "species-narration-check")
    try:
        app.run()
    except SystemExit:
        pass
    for r in rows:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, (11, 12, 24, 26, 6, 8, 4))))
    for e in errors:
        print("ERROR:", e)
    ok = not errors and len(rows) == 24
    print(f"{len(rows)} species checked")
    print("SPECIES NARRATION OK" if ok else "SPECIES NARRATION FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
