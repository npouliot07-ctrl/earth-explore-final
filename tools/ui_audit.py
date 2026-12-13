"""Automated UI audit: layout collisions, click reachability and real mouse clicks on every button.

    xvfb-run -a -s "-screen 0 2000x1200x24" python tools/ui_audit.py layout 1470x956 [out_dir]
    xvfb-run -a -s "-screen 0 2000x1200x24" python tools/ui_audit.py clicks 1470x956 [out_dir]

``layout`` visits every main screen/overlay state and checks, for everything visible:
  * text overlapping a button it does not belong to, button overlapping button, text overlapping text;
  * anything outside the window; button labels spilling out of their button;
  * reachability - whether a click at the centre of each button reaches *that* button, or is swallowed by
    something drawn on top of it (the classic "dead button" cause).
``clicks`` moves the real (X server) mouse onto every button of every state and clicks it, then records
whether the button's command ran, whether it raised, and what visibly changed.

Writes ``report.json`` plus a screenshot per state. Development tool only (needs python-xlib).
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ALSOFT_DRIVERS", "null")
os.environ["ECO_EXPLORE_SETTINGS"] = "none"

from eco_explore.app import configure_panda  # noqa: E402

COMMAND_LOG: list[dict] = []
MIN_TEXT_PX = 11.0          # smallest legible font size (em, pixels) at a 956-pixel-high window


def _patch_buttons():
    """Log every DirectButton command call (and keep going if one raises)."""
    from direct.gui.DirectButton import DirectButton
    orig = DirectButton.commandFunc

    def commandFunc(self, event):
        entry = {"label": _label(self), "error": None}
        COMMAND_LOG.append(entry)
        try:
            orig(self, event)
        except Exception:
            entry["error"] = traceback.format_exc(limit=4)
    DirectButton.commandFunc = commandFunc


def _label(gui) -> str:
    try:
        t = gui["text"]
        if isinstance(t, (list, tuple)):
            t = t[0]
        if t:
            return str(t)
    except Exception:
        pass
    icon = getattr(gui, "icon_name", None)
    if icon:
        return f"[{icon}]"
    return gui.getName() if hasattr(gui, "getName") else "?"


# ------------------------------------------------------------------ geometry helpers
def _to_px(app, x, z):
    w, h = app.win.getXSize(), app.win.getYSize()
    return (x + 1) * 0.5 * w, (1 - z) * 0.5 * h


def _rect(app, np_, l, r, b, t):
    from panda3d.core import Point3
    m = np_.getMat(app.render2d)
    pts = [m.xformPoint(Point3(x, 0, z)) for x in (l, r) for z in (b, t)]
    xs, zs = [p[0] for p in pts], [p[2] for p in pts]
    x0, y0 = _to_px(app, min(xs), max(zs))
    x1, y1 = _to_px(app, max(xs), min(zs))
    return [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]


def _visible(np_) -> bool:
    if np_.isHidden() or np_.isStashed():
        return False
    a = 1.0
    p = np_
    while not p.isEmpty():
        if p.hasColorScale():
            a *= p.getColorScale()[3]
        if p.hasColor():
            pass
        p = p.getParent()
    return a > 0.05


def _inter(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h), w, h


def _area(r):
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def _related(a, b) -> bool:
    if a == b or a.isAncestorOf(b) or b.isAncestorOf(a):
        return True
    # A slider and its thumb are one control (the thumb lives in the slider's state graph).
    for x, y in ((a, b), (b, a)):
        g = _gui_of(x)
        if g is not None and hasattr(g, "thumb") and g.thumb.getName() == y.getName():
            return True
    return False


def collect(app):
    from panda3d.core import PGButton, PGSliderBar, TextNode
    from direct.showbase.DirectObject import DirectObject  # noqa: F401
    items, texts = [], []
    for np_ in app.render2d.findAllMatches("**/+PGItem"):
        node = np_.node()
        if not _visible(np_):
            continue
        interactive = isinstance(node, (PGButton, PGSliderBar)) and node.getActive()
        if not node.hasFrame():
            continue
        f = node.getFrame()
        if f[1] - f[0] <= 0 or f[3] - f[2] <= 0:
            continue
        rect = _rect(app, np_, f[0], f[1], f[2], f[3])
        gui = _gui_of(np_)
        entry = {"np": np_, "rect": rect, "interactive": interactive, "label": _label(gui) if gui else np_.getName(),
                 "gui": gui, "content": None}
        if interactive:
            try:
                from panda3d.core import NodePath
                sd = NodePath(node.getStateDef(0))
                bmin, bmax = sd.getTightBounds() or (None, None)
                if bmin is not None:
                    entry["content"] = _rect(app, np_, bmin[0], bmax[0], bmin[2], bmax[2])
            except Exception:
                pass
        items.append(entry)
    for np_ in app.render2d.findAllMatches("**/+TextNode"):
        tn = np_.node()
        if not tn.getText().strip() or not _visible(np_):
            continue
        b = np_.getTightBounds(app.render2d)
        if not b:
            continue
        bmin, bmax = b
        x0, y0 = _to_px(app, bmin[0], bmax[2])
        x1, y1 = _to_px(app, bmax[0], bmin[2])
        # OnscreenText keeps its scale in the TextNode's own transform, not on the NodePath.
        from panda3d.core import LVector3f
        tm = tn.getTransform()
        z_axis = tm.xformVec(LVector3f(0, 0, 1))
        net = np_.getMat(app.render2d).xformVec(z_axis)
        em_px = abs(net[2]) * app.win.getYSize() / 2
        texts.append({"np": np_, "rect": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                      "text": tn.getText().strip().replace("\n", " ")[:50], "em_px": round(em_px, 1)})
    return items, texts


def _container(app, np_):
    """(label, pixel rect) of the nearest enclosing panel/card/button of ``np_`` - a GUI item with a
    visible surface - or None when it sits directly on the screen."""
    from panda3d.core import PGItem
    p = np_.getParent()
    while not p.isEmpty() and p != app.aspect2d and p != app.render2d:
        node = p.node()
        if isinstance(node, PGItem) and node.hasFrame():
            f = node.getFrame()
            gui = _gui_of(p)
            has_surface = False
            try:
                has_surface = gui is not None and gui["frameTexture"] is not None
            except Exception:
                pass
            if f[1] - f[0] > 0 and f[3] - f[2] > 0 and has_surface:
                return (_label(gui) if gui else p.getName()), _rect(app, p, f[0], f[1], f[2], f[3])
        p = p.getParent()
    return None


def _gui_of(np_):
    from direct.gui.DirectGuiBase import DirectGuiWidget
    return DirectGuiWidget.guiDict.get(np_.getName().rsplit("-", 1)[-1])


def _related_by_id(items, region_id, np_):
    for o in items:
        if o["np"].node().getId() == region_id:
            return _related(o["np"], np_)
    return False


def _surface_alpha(gui) -> float | None:
    """Opacity of a widget's own surface: centre texel of its frame texture x frame colour alpha."""
    try:
        tex = gui["frameTexture"]
        col = gui["frameColor"]
    except Exception:
        return None
    if isinstance(tex, (list, tuple)):
        tex = tex[0] if tex else None
    a_col = float(col[3]) if col is not None else 1.0
    if tex is None or isinstance(tex, str):
        return a_col
    from panda3d.core import LVecBase4f
    peek = tex.peek()
    if peek is None:
        return None
    v = LVecBase4f()
    peek.lookup(v, 0.5, 0.5)
    return float(v[3]) * a_col


def _surface_colour(gui):
    """RGB at the centre of a widget's own surface (frame texture x frame colour)."""
    try:
        tex = gui["frameTexture"]
        col = gui["frameColor"]
    except Exception:
        return None
    if isinstance(tex, (list, tuple)):
        tex = tex[0] if tex else None
    if tex is None or isinstance(tex, str):
        return [float(col[0]), float(col[1]), float(col[2])] if col is not None else None
    from panda3d.core import LVecBase4f
    peek = tex.peek()
    if peek is None:
        return None
    v = LVecBase4f()
    peek.lookup(v, 0.5, 0.5)
    k = col if col is not None else (1, 1, 1, 1)
    return [float(v[0]) * k[0], float(v[1]) * k[1], float(v[2]) * k[2]]


def audit_layout(app):
    w, h = app.win.getXSize(), app.win.getYSize()
    items, texts = collect(app)
    issues = []
    buttons = [i for i in items if i["interactive"]]
    mw = app.mouseWatcherNode
    # Solid-surface rule: every button, slider and panel surface must be fully opaque.
    for it in items:
        np_, gui = it["np"], it["gui"]
        if gui is None or np_.getPythonTag("ui_scrim"):
            continue
        is_panel = (not it["interactive"]) and np_.node().getActive()
        if not (it["interactive"] or is_panel):
            continue                       # disabled decoration: icons, pictures, progress bars
        a = _surface_alpha(gui)
        if not np_.getPythonTag("ui_data"):
            c = _surface_colour(gui)
            if c is not None and max(c) - min(c) > 0.06:
                issues.append({"type": "coloured_surface", "label": it["label"],
                               "rgb": [round(v, 2) for v in c], "rect": it["rect"]})
        if a is not None and a < 0.99:
            issues.append({"type": "translucent_surface", "label": it["label"], "alpha": round(a, 3),
                           "rect": it["rect"]})
    for b in buttons:
        r = b["rect"]
        # Off-screen.
        if r[0] < -2 or r[1] < -2 or r[2] > w + 2 or r[3] > h + 2:
            issues.append({"type": "button_offscreen", "label": b["label"], "rect": r})
        # Label spilling out of the button.
        c = b["content"]
        if c and (c[0] < r[0] - 3 or c[2] > r[2] + 3 or c[1] < r[1] - 3 or c[3] > r[3] + 3):
            issues.append({"type": "label_overflow", "label": b["label"], "rect": r, "content": c})
        # Reachability: does a click at the centre land on this button?
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        if 0 <= cx < w and 0 <= cy < h:
            mx, my = cx / w * 2 - 1, 1 - cy / h * 2
            over = mw.getOverRegion(mx, my)
            mine_id = b["np"].node().getId()
            if over is None or over.getName() != mine_id:
                blocker, modal = None, False
                if over is not None:
                    for o in items:
                        if o["np"].node().getId() == over.getName():
                            blocker = o["label"]
                            # Covered by a large non-interactive panel = behind a modal overlay (intended).
                            modal = (not o["interactive"] and not _related(o["np"], b["np"])
                                     and (app.overlay.isAncestorOf(o["np"]) or _area(o["rect"]) > 0.15 * w * h))
                if over is not None and _related_by_id(items, over.getName(), b["np"]):
                    continue
                issues.append({"type": "click_blocked", "label": b["label"], "rect": r, "by": blocker,
                               "modal": modal, "_np": b["np"]})
    behind = {id(i["_np"]) for i in issues if i["type"] == "click_blocked" and i.get("modal")}
    audit_layout.behind = [(i["label"], i["by"]) for i in issues if i["type"] == "click_blocked" and i.get("modal")]
    issues = [i for i in issues if not (i["type"] == "click_blocked" and i.get("modal"))]
    for i in issues:
        i.pop("_np", None)
    buttons = [b for b in buttons if id(b["np"]) not in behind]
    for i, a in enumerate(buttons):
        for b in buttons[i + 1:]:
            if _related(a["np"], b["np"]):
                continue
            ar, ww, hh = _inter(a["rect"], b["rect"])
            if ww > 2 and hh > 2:
                issues.append({"type": "button_overlap", "a": a["label"], "b": b["label"],
                               "rects": [a["rect"], b["rect"]]})
    def _behind_modal(t):
        r = t["rect"]
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        if not (0 <= cx < w and 0 <= cy < h):
            return False
        over = mw.getOverRegion(cx / w * 2 - 1, 1 - cy / h * 2)
        if over is None:
            return False
        for o in items:
            if o["np"].node().getId() == over.getName():
                return (not o["interactive"] and not _related(o["np"], t["np"])
                        and (app.overlay.isAncestorOf(o["np"]) or _area(o["rect"]) > 0.5 * w * h))
        return False
    texts = [t for t in texts if not _behind_modal(t)]
    for t in texts:
        tc = t["np"].node().getTextColor()
        if max(tc[0], tc[1], tc[2]) - min(tc[0], tc[1], tc[2]) > 0.06:
            issues.append({"type": "coloured_text", "text": t["text"], "rgb": [round(v, 2) for v in tc][:3]})
    for t in texts:
        r = t["rect"]
        if t["em_px"] < 0.97 * MIN_TEXT_PX * app.win.getYSize() / 956:
            issues.append({"type": "text_too_small", "text": t["text"], "em_px": t["em_px"]})
        if r[0] < -2 or r[1] < -2 or r[2] > w + 2 or r[3] > h + 2:
            issues.append({"type": "text_offscreen", "text": t["text"], "rect": r})
        for b in buttons:
            if _related(t["np"], b["np"]):
                continue
            ar, ww, hh = _inter(r, b["rect"])
            if ww > 2 and hh > 2 and ar > 0.08 * min(_area(r), _area(b["rect"])):
                issues.append({"type": "text_over_button", "text": t["text"], "button": b["label"],
                               "rects": [r, b["rect"]]})
    # Containment: text and pictures stay inside the panel, card or tile they were placed in.
    for kind, entries in (("text", texts), ("image", [i for i in items if not i["interactive"]])):
        for e in entries:
            box = _container(app, e["np"])
            if box is None:
                continue
            r, c = e["rect"], box[1]
            if r[0] < c[0] - 2 or r[1] < c[1] - 2 or r[2] > c[2] + 2 or r[3] > c[3] + 2:
                issues.append({"type": f"{kind}_outside_container", "what": e.get("text") or e.get("label"),
                               "container": box[0], "rect": r, "container_rect": c})
    for i, a in enumerate(texts):
        for b in texts[i + 1:]:
            if _related(a["np"], b["np"]):
                continue
            ar, ww, hh = _inter(a["rect"], b["rect"])
            if ww > 1.5 and hh > 1.5 and ar > 0.12 * min(_area(a["rect"]), _area(b["rect"])):
                issues.append({"type": "text_overlap", "a": a["text"], "b": b["text"],
                               "rects": [a["rect"], b["rect"]]})
    return issues, buttons, texts


# ------------------------------------------------------------------ states
def _env(a, eco="amazon"):
    """Open the environment (instant when it is already showing that ecosystem)."""
    if not (a.screen is not None and a.screen.name == "environment" and a.screen.eco is not None
            and a.screen.eco.id == eco):
        a.show_screen("environment", instant=True, eco_id=eco)


def _first_animal(app):
    orgs = [o for o in app.sim.organisms if o.species.zone in ("land", "water")]
    return orgs[0].id if orgs else app.sim.organisms[0].id


STATES = {
    "globe": [(lambda a: a.show_screen("globe", instant=True), 2.5)],
    "globe_panel": [(lambda a: a.show_screen("globe", instant=True), 2.0), (lambda a: a.screen.select("amazon"), 1.5)],
    "intro": [(lambda a: a.show_screen("intro", instant=True, eco_id="amazon"), 2.5)],
    "intro_chapter": [(lambda a: a.show_screen("intro", instant=True, eco_id="amazon"), 2.0),
                      (lambda a: a.screen.show_chapter(3), 1.2)],
    "environment": [(lambda a: a.show_screen("environment", instant=True, eco_id="amazon"), 5.0)],
    "env_species": [(lambda a: _env(a), 3.0),
                    (lambda a: a.screen.select(_first_animal(a)), 2.0)],
    "lab": [(lambda a: a.show_screen("lab", instant=True, eco_id="amazon"), 2.5)],
    "lab_compare": [(lambda a: a.show_screen("lab", instant=True, eco_id="amazon"), 2.0),
                    (lambda a: a.screen.compare_toggle.set(True, notify=True), 1.5)],
    "settings": [(lambda a: a.show_screen("globe", instant=True), 2.0), (lambda a: a.toggle_settings(), 1.0)],
    "help": [(lambda a: _env(a), 3.0),
             (lambda a: a.toggle_help(), 1.0)],
}


ECOS = ["amazon", "savannah", "arctic", "coral_reef"]


def _species_org(app, k):
    """An organism of the k-th species of the current ecosystem (any species, so every info panel is seen)."""
    sp = app.screen.eco.species
    sid = sp[k % len(sp)].id
    orgs = [o for o in app.sim.organisms if o.species.id == sid]
    return orgs[0].id if orgs else _first_animal(app)


# Every ecosystem: its globe panel, each intro chapter, each animal's info panel and the lab.
for _e in ECOS:
    STATES[f"globe_panel_{_e}"] = [(lambda a: a.show_screen("globe", instant=True), 2.0),
                                   (lambda a, e=_e: a.screen.select(e), 1.5)]
    for _c in range(5):
        STATES[f"intro_{_e}_{_c}"] = [(lambda a, e=_e: a.show_screen("intro", instant=True, eco_id=e)
                                       if not (a.screen.name == "intro" and a.screen.eco.id == e) else None, 2.0),
                                      (lambda a, c=_c: a.screen.show_chapter(c), 1.2)]
    for _k in range(6):
        STATES[f"env_{_e}_species{_k}"] = [(lambda a, e=_e: _env(a, e), 3.0),
                                           (lambda a, k=_k: a.screen.select(_species_org(a, k)), 1.5)]
    STATES[f"lab_{_e}"] = [(lambda a, e=_e: a.show_screen("lab", instant=True, eco_id=e), 2.5)]


# Click sweep: one state per screen, with every panel open, so each button is reached once.
CLICK_STATES = ["globe_panel", "intro_chapter", "env_species", "lab_compare", "settings", "help"]


def _close_overlays(app):
    if getattr(app, "settings_panel", None) is not None:
        app.toggle_settings()
    if getattr(app, "help_panel", None) is not None:
        app.toggle_help()


# ------------------------------------------------------------------ X11 clicks
class XMouse:
    def __init__(self):
        from Xlib import X, display
        from Xlib.ext import xtest
        self.X, self.xtest = X, xtest
        self.d = display.Display()

    def click(self, x, y):
        X = self.X
        self.xtest.fake_input(self.d, X.MotionNotify, x=int(x), y=int(y))
        self.d.sync()
        time.sleep(0.03)
        self.xtest.fake_input(self.d, X.ButtonPress, 1)
        self.d.sync()
        time.sleep(0.05)
        self.xtest.fake_input(self.d, X.ButtonRelease, 1)
        self.d.sync()

    def move(self, x, y):
        self.xtest.fake_input(self.d, self.X.MotionNotify, x=int(x), y=int(y))
        self.d.sync()


def _window_origin(app):
    from panda3d.core import WindowProperties  # noqa: F401
    p = app.win.getProperties()
    return (p.getXOrigin() if p.hasOrigin() else 0), (p.getYOrigin() if p.hasOrigin() else 0)


def _thumb(app):
    from panda3d.core import PNMImage
    img = PNMImage()
    app.win.getScreenshot(img)
    small = PNMImage(64, 36)
    small.gaussianFilterFrom(1.0, img)
    return [small.getBright(x, y) for y in range(36) for x in range(64)]


def main():
    mode = sys.argv[1]
    size = tuple(int(v) for v in sys.argv[2].split("x"))
    out = Path(sys.argv[3] if len(sys.argv) > 3 else f"/tmp/ui_audit/{mode}_{sys.argv[2]}")
    out.mkdir(parents=True, exist_ok=True)
    _patch_buttons()
    configure_panda(*size, vsync=False, msaa=4)
    from panda3d.core import loadPrcFileData
    loadPrcFileData("audit", "win-origin 0 0\n")
    from eco_explore.app import EcoExploreApp
    app = EcoExploreApp(start_screen="globe")
    report = {"size": size, "mode": mode, "states": {}}
    queue: list = []
    mouse = XMouse() if mode == "clicks" else None

    def enqueue_state(name):
        queue.append(("call", lambda: _close_overlays(app), 0.3))
        for fn, wait in STATES[name]:
            queue.append(("call", (lambda f=fn: f(app)), wait))

    def layout_step(name):
        issues, buttons, texts = audit_layout(app)
        app.screenshot(str(out / f"{name}.png"), defaultFilename=False)
        report["states"][name] = {"issues": issues, "buttons": [b["label"] for b in buttons],
                                  "n_texts": len(texts), "behind_modal": getattr(audit_layout, "behind", []),
                                  "min_text_px": min((t["em_px"] for t in texts), default=None)}
        print(f"[{name}] {len(buttons)} buttons, {len(texts)} texts, {len(issues)} issues", flush=True)

    if mode == "layout":
        only = os.environ.get("AUDIT_STATES")          # comma-separated names or prefixes
        names = [n for n in STATES if not only or any(n == o or n.startswith(o) for o in only.split(","))]
        for name in names:
            enqueue_state(name)
            queue.append(("call", (lambda n=name: layout_step(n)), 0.1))
    else:
        def discover_and_schedule(name):
            _, buttons, _ = audit_layout(app)
            entries = [(b["label"], b["rect"]) for b in buttons]
            report["states"][name] = {"clicks": []}
            steps = []
            for label, rect in entries:
                steps += [("call", lambda: _close_overlays(app), 0.3)]
                for fn, wait in STATES[name]:
                    steps.append(("call", (lambda f=fn: f(app)), max(0.7, wait * 0.45)))
                steps.append(("call", (lambda n=name, lb=label, r=rect: before_click(n, lb, r)), 0.0))
                steps.append(("call", (lambda n=name, lb=label, r=rect: do_click(n, lb, r)), 0.9))
                steps.append(("call", (lambda n=name, lb=label: after_click(n, lb)), 0.0))
            queue[0:0] = steps
            print(f"[{name}] clicking {len(entries)} buttons", flush=True)

        ctx = {}

        def before_click(name, label, rect):
            ctx.update(screen=app.screen.name, log=len(COMMAND_LOG), thumb=_thumb(app),
                       settings=app.settings_panel is not None, help=getattr(app, "help_panel", None) is not None)

        def do_click(name, label, rect):
            ox, oy = _window_origin(app)
            mouse.click(ox + (rect[0] + rect[2]) / 2, oy + (rect[1] + rect[3]) / 2)

        def after_click(name, label):
            new = COMMAND_LOG[ctx["log"]:]
            thumb = _thumb(app)
            diff = sum(abs(a - b) for a, b in zip(thumb, ctx["thumb"])) / len(thumb)
            res = {"label": label, "command_ran": [e["label"] for e in new],
                   "errors": [e["error"] for e in new if e["error"]],
                   "screen_before": ctx["screen"], "screen_after": app.screen.name,
                   "overlay_change": (ctx["settings"] != (app.settings_panel is not None)
                                      or ctx["help"] != (getattr(app, "help_panel", None) is not None)),
                   "image_change": round(diff, 4)}
            report["states"][name]["clicks"].append(res)
            flag = "OK" if new and not res["errors"] else ("ERROR" if res["errors"] else "NO COMMAND")
            print(f"  {name}: {label!r:28} -> {flag} screen {res['screen_before']}->{res['screen_after']} "
                  f"img {res['image_change']}", flush=True)

        only = os.environ.get("AUDIT_STATES")
        for name in (only.split(",") if only else CLICK_STATES):
            enqueue_state(name)
            queue.append(("call", (lambda n=name: discover_and_schedule(n)), 0.1))

    state = {"wait": 0.0}

    def tick(task):
        if state["wait"] > 0:
            state["wait"] -= globalClock.getDt()  # noqa: F821
            return task.cont
        if getattr(app, "transitioning", False):
            return task.cont        # a click started a screen change: let it finish loading first
        if not queue:
            (out / "report.json").write_text(json.dumps(report, indent=1, default=str))
            print("AUDIT DONE", out, flush=True)
            app.userExit()
            return task.done
        _, fn, wait = queue.pop(0)
        try:
            fn()
        except Exception:
            traceback.print_exc()
            report.setdefault("step_errors", []).append(traceback.format_exc(limit=3))
        state["wait"] = wait
        return task.cont

    app.taskMgr.add(tick, "ui-audit", sort=100)
    try:
        app.run()
    except SystemExit:
        pass


if __name__ == "__main__":
    main()
