"""Record a 30-120 s demo video of EARTH EXPLORE (frames + soundtrack -> MP4).

Runs a scripted tour on a fixed-timestep clock (so the result is smooth even on
a slow machine), saves every frame, then mixes a soundtrack from the app's own
ambient beds and music. If the narration voice files are installed
(tools/fetch_higgsfield_assets.py), each line is mixed in at the moment the
narrator spoke it. Requires ffmpeg on PATH.

    python tools/record_demo.py                       # -> docs/demo/eco_explore_demo.mp4
    xvfb-run -s "-screen 0 1280x720x24" python tools/record_demo.py      (headless Linux)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"

FPS = 24
SIZE = (1280, 720)
OUT_DIR = ROOT / "docs" / "demo"
FRAMES = Path(os.environ.get("ECO_FRAMES_DIR", "/tmp/eco_explore_frames"))


def timeline():
    """(time_seconds, action) pairs. Actions receive the app."""
    def sel(eco):
        return lambda app: app.screen.select(eco)

    def env(eco):
        return lambda app: app.show_screen("environment", loading=f"Building the {app.eco_by_id[eco].name}", eco_id=eco)

    def cine(app):
        app.screen.cam.cinematic = True

    def pick(species_id):
        def f(app):
            scr = app.screen
            orgs = [o for o in app.sim.organisms if o.species.id == species_id]
            if orgs:
                cx, cy, _ = scr.cam.target
                orgs.sort(key=lambda o: (o.x - cx) ** 2 + (o.y - cy) ** 2)
                scr.select(orgs[0].id)
        return f

    def lab_experiment(app):
        scr = app.screen
        scr.compare_toggle.set(True, notify=True)
        scr.s_water.set(0.15, notify=True)
        scr.s_temp.set(31, notify=True)
        scr.s_speed.set(20, notify=True)

    def zoom_globe(app):
        app.screen.cam_dist_target = 4.6

    return [
        (0.0, lambda app: None),
        (3.5, sel("amazon")),
        (8.0, lambda app: app.screen.enter_simulation()),
        (13.0, lambda app: app.screen.next_chapter()),
        (16.5, lambda app: app.screen.show_chapter(3)),
        (20.0, lambda app: app.screen.enter_environment()),
        (22.5, cine),
        (27.0, pick("capybara")),
        (33.0, lambda app: app.screen.select(None)),
        (33.5, env("savannah")),
        (36.0, cine),
        (39.5, pick("zebra")),
        (45.0, lambda app: app.screen._open_lab()),
        (47.5, lab_experiment),
        (60.0, env("coral_reef")),
        (62.5, cine),
        (66.0, pick("turtle")),
        (71.0, env("arctic")),
        (73.5, cine),
        (80.0, lambda app: app.show_screen("globe", loading="Returning to the globe")),
        (82.5, zoom_globe),
        (87.0, None),   # end
    ]


SOUND_SEGMENTS = []   # (start, key, kind) filled while recording


def record() -> float:
    from eco_explore.app import configure_panda
    configure_panda(*SIZE, vsync=False, msaa=4)
    from panda3d.core import ClockObject, Filename
    from eco_explore.app import EcoExploreApp

    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True)
    app = EcoExploreApp()
    app.settings["guided_mode"] = True
    clock = ClockObject.getGlobalClock()
    clock.setMode(ClockObject.MNonRealTime)
    clock.setFrameRate(FPS)
    events = timeline()
    state = {"frame": 0, "next": 0}
    narration_log = []
    app.narrator.listeners.append(lambda ev, line: narration_log.append((state["frame"] / FPS, ev, line.id if line else None)))
    last = {"music": None, "ambient": None}

    def tick(task):
        t = state["frame"] / FPS
        while state["next"] < len(events) and events[state["next"]][0] <= t + 1e-9:
            _, action = events[state["next"]]
            state["next"] += 1
            if action is None:
                app.userExit()
                return task.done
            try:
                action(app)
            except Exception as exc:
                print("action failed:", exc, flush=True)
        for kind, ch in (("music", app.audio.music), ("ambient", app.audio.ambient)):
            if ch.current_key != last[kind]:
                last[kind] = ch.current_key
                SOUND_SEGMENTS.append((t, kind, ch.current_key))
        app.win.saveScreenshot(Filename.fromOsSpecific(str(FRAMES / f"f{state['frame']:05d}.jpg")))
        state["frame"] += 1
        if state["frame"] % (FPS * 5) == 0:
            print(f"recorded {t:.0f}s", flush=True)
        return task.cont

    app.taskMgr.add(tick, "recorder", sort=200)
    try:
        app.run()
    except SystemExit:
        pass
    (FRAMES / "narration_log.json").write_text(json.dumps(narration_log))
    (FRAMES / "sound_segments.json").write_text(json.dumps(SOUND_SEGMENTS))
    return state["frame"] / FPS


def mixdown(duration: float) -> Path:
    """Build the soundtrack with ffmpeg filters (crossfaded beds + narration)."""
    from eco_explore.config import AUDIO
    segs = json.loads((FRAMES / "sound_segments.json").read_text())
    log = json.loads((FRAMES / "narration_log.json").read_text())
    inputs, filters, labels = [], [], []
    n_inputs = 0
    vol = {"music": 0.30, "ambient": 0.65}
    for kind in ("music", "ambient"):
        track = [(t, k) for t, kk, k in segs if kk == kind]
        for i, (start, key) in enumerate(track):
            if not key or key == "__silence__":
                continue
            end = track[i + 1][0] if i + 1 < len(track) else duration
            path = AUDIO / kind / f"{key}.ogg"
            if not path.exists() or end - start < 0.5:
                continue
            idx = n_inputs
            n_inputs += 1
            inputs += ["-stream_loop", "-1", "-i", str(path)]
            d = end - start + 1.5
            filters.append(f"[{idx}:a]atrim=0:{d:.2f},asetpts=PTS-STARTPTS,volume={vol[kind]},"
                           f"afade=t=in:d=1.5,afade=t=out:st={max(0, d - 1.5):.2f}:d=1.5,"
                           f"adelay={int(start * 1000)}|{int(start * 1000)}[a{idx}]")
            labels.append(f"[a{idx}]")
    starts = [(t, lid) for t, ev, lid in log if ev == "start"]
    for i, (t, lid) in enumerate(starts):
        path = AUDIO / "narration" / f"{lid}.mp3"
        if not path.exists():
            continue
        stop = next((t2 for t2, ev, l2 in log if t2 > t and ev in ("stop", "end")), duration)
        idx = n_inputs
        n_inputs += 1
        inputs += ["-i", str(path)]
        filters.append(f"[{idx}:a]atrim=0:{max(0.5, stop - t):.2f},asetpts=PTS-STARTPTS,volume=1.4,"
                       f"aformat=channel_layouts=stereo,adelay={int(t * 1000)}|{int(t * 1000)}[a{idx}]")
        labels.append(f"[a{idx}]")
    out = FRAMES / "soundtrack.wav"
    if not labels:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                        "-t", f"{duration:.2f}", str(out)], check=True)
        return out
    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,atrim=0:{duration:.2f},"
                   f"alimiter=limit=0.9[mix]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters),
                    "-map", "[mix]", "-ar", "44100", str(out)], check=True)
    return out


def encode(audio: Path) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "eco_explore_demo.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(FRAMES / "f%05d.jpg"),
                    "-i", str(audio), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out)], check=True)
    return out


if __name__ == "__main__":
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg is required (https://ffmpeg.org/download.html)")
    if "--encode-only" not in sys.argv:
        dur = record()
    else:
        dur = len(list(FRAMES.glob("f*.jpg"))) / FPS
    print(f"captured {dur:.1f}s - mixing audio")
    video = encode(mixdown(dur))
    print("demo video:", video)
