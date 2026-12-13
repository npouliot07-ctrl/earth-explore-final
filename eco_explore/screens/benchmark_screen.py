"""3D Animal Quality Benchmark screen (``python main.py --benchmark``).

Shows the benchmark GLB animals inside a real EARTH EXPLORE environment with the
application's own lighting, fog and shadows. Provides inspection camera presets
(front, sides, back, face, legs, top), a turntable, a side-by-side comparison
with the current procedural style for the same species, and a multi-instance
performance test. Completely separate from the 24-species library.
"""

from __future__ import annotations

import math
import time

from ..benchmark.models import geometry_stats, load_glb, load_manifest
from ..simulation.species import Species
from ..ui import theme
from ..ui import widgets as w
from ..world.biome import Biome
from ..world.camera import OrbitCamera
from ..world.creatures import CreatureModel
from .base import Screen

# Camera presets: (yaw, pitch, distance in body heights, target height fraction, target forward fraction)
# Animals face +Y, so yaw 180 looks at the face, yaw 0 at the back, -90 at the left flank.
VIEWS = {
    "three_quarter": (145, 12, 3.4, 0.5, 0.0),
    "front": (180, 6, 3.0, 0.5, 0.0),
    "left": (-90, 5, 3.2, 0.5, 0.0),
    "right": (90, 5, 3.2, 0.5, 0.0),
    "back": (0, 8, 3.0, 0.5, 0.0),
    "face": (160, 6, 1.0, 0.78, 0.36),
    "legs": (125, 2, 1.7, 0.2, 0.0),
    "top": (150, 72, 3.2, 0.3, 0.0),
}
VIEW_LABELS = [("three_quarter", "¾"), ("front", "Front"), ("left", "Left"), ("right", "Right"),
               ("back", "Back"), ("face", "Face"), ("legs", "Legs"), ("top", "Top")]
SPACING = 5.0


class BenchmarkScreen(Screen):
    name = "benchmark"

    def __init__(self, app) -> None:
        super().__init__(app)
        self.manifest, self.infos = load_manifest()
        self.loaded = []          # LoadedModel
        self.compare_nodes = []
        self.instances = []
        self.selected = 0
        self.view = "three_quarter"
        self.biome = None
        self.cam = None
        self.eco = None
        self._frame_times: list[float] = []
        self._last = time.perf_counter()
        self.compare_on = False
        self.errors: list[str] = []

    @property
    def ambient(self):
        return self.eco.audio.get("ambient") if self.eco else None

    # ---------------------------------------------------------- lifecycle
    def enter(self, env: str | None = None, **kwargs) -> None:
        eco_id = env or self.manifest.get("environment", "arctic")
        if self.biome is None or self.eco.id != eco_id:
            self._build_world(eco_id)
        super().enter()
        self.app.set_backdrop(None)
        lens = self.app.camLens
        lens.setFov(50)
        lens.setNearFar(0.05, 900)
        self.apply_view(self.view, instant=True)

    def _build_world(self, eco_id: str) -> None:
        if self.biome is not None:
            self.biome.destroy()
        for lm in self.loaded:
            lm.node.removeNode()
        self.loaded.clear()
        self.eco = self.app.eco_by_id[eco_id]
        self.app.set_accent(self.eco.visual.get("accent", theme.ACCENT))
        self.biome = Biome(self.app, self.eco, self.scene, "low" if self.app.lite else "high")
        self.cam = OrbitCamera(self.app.camera, self.biome.ground_height, self.eco.world_size / 2)
        n = len(self.infos)
        for i, info in enumerate(self.infos):
            x = (i - (n - 1) / 2) * SPACING
            try:
                lm = load_glb(self.app.loader, info)
            except Exception as exc:          # missing/broken file: keep going, report it
                self.errors.append(f"{info.name}: {exc}")
                print(f"[benchmark] {info.name} failed to load: {exc}")
                continue
            lm.node.reparentTo(self.biome.root)
            lm.node.setPos(x, 0, self._ground(x, 0, lm))
            lm.home = (x, 0)
            self.loaded.append(lm)
        self._build_compare()
        self._build_hud()

    def _ground(self, x, y, lm) -> float:
        """Lowest terrain point under the footprint so no foot sinks into a slope."""
        dx, dy = lm.stats["dims_m"][0] / 2, lm.stats["dims_m"][1] / 2
        return max(self.biome.ground_height(x + sx * dx, y + sy * dy) for sx in (-1, 0, 1) for sy in (-1, 0, 1)) - 0.01

    def _build_compare(self) -> None:
        """Current-library procedural counterparts, placed behind each GLB animal."""
        for lm in self.loaded:
            c = lm.info.compare
            if not c:
                continue
            sp = Species(id=f"cmp_{lm.info.id}", name=lm.info.name, scientific_name="", role="herbivore",
                         body=c.get("body", "quadruped"), color=tuple(c.get("color", (0.5, 0.4, 0.3))),
                         accent=tuple(c.get("accent", (0.2, 0.15, 0.1))), scale=1.0)
            model = CreatureModel(sp, "benchmark")
            node = model.root
            node.reparentTo(self.biome.root)
            b = node.getTightBounds()
            node.setScale(lm.info.height_m / max((b[1] - b[0]).z, 1e-6))
            x, y = lm.home
            node.setPos(x + 1.6 * lm.info.height_m + 0.6, y, self.biome.ground_height(x + 2, y))
            node.hide()
            self.compare_nodes.append(node)

    # ---------------------------------------------------------------- HUD
    def _build_hud(self) -> None:
        w.destroy_children(self.ui)
        a = self.app.getAspectRatio()
        acc = self.app.accent
        top = self.ui.attachNewNode("bench-title")
        top.setPos(-a + 0.1, 0, 0.78)
        w.text(top, "QUALITY BENCHMARK  ·  SEPARATE FROM THE 24-SPECIES LIBRARY", (0, 0.02), theme.EYEBROW,
               theme.TEXT_DIM, "medium", shadow=True)
        w.text(top, "3D Animal Benchmark", (0, -0.06), theme.H2, theme.TEXT, "light", shadow=True)
        self.sub = w.text(top, "", (0, -0.12), theme.SMALL, theme.TEXT_DIM, "regular", shadow=True)
        # Animal selector.
        y = 0.5
        self.sel_buttons = []
        for i, lm in enumerate(self.loaded):
            b = w.Button(self.ui, f"{i + 1}  {lm.info.name}", self.select, (-a + 0.32, y), 0.44, 0.07, "glass",
                         extra_args=[i], uppercase=False, align="left", text_scale=theme.SMALL)
            self.sel_buttons.append(b)
            y -= 0.085
        for err in self.errors:
            w.text(self.ui, "Missing: " + err[:70], (-a + 0.1, y), theme.SMALL * 0.8, theme.WARNING, "regular")
            y -= 0.05
        # Stats panel (right).
        pw, ph = 0.84, 0.9
        self.stats_panel = w.panel(self.ui, pw, ph, (a - pw / 2 - 0.08, 0.3), radius=0.03,
                                   fill=theme.SURFACE)
        self.stats_text = w.text(self.stats_panel, "", (-pw / 2 + 0.05, ph / 2 - 0.08), theme.SMALL * 0.9,
                                 theme.TEXT, "regular", wrap=(pw - 0.1) / (theme.SMALL * 0.9))
        # View bar.
        bar_w = 1.9
        bar = w.panel(self.ui, bar_w, 0.11, (0, -0.88), radius=0.055, fill=theme.SURFACE)
        x = -bar_w / 2 + 0.1
        for key, label in VIEW_LABELS:
            w.Button(bar, label, self.apply_view, (x, 0), 0.15, 0.075, "ghost", extra_args=[key],
                     uppercase=False, text_scale=theme.SMALL)
            x += 0.155
        x += 0.05
        self.turn_btn = w.Button(bar, "Turntable", self.toggle_turntable, (x + 0.04, 0), 0.22, 0.075, "glass",
                                 uppercase=False, text_scale=theme.SMALL)
        x += 0.27
        self.cmp_btn = w.Button(bar, "Compare", self.toggle_compare, (x + 0.03, 0), 0.2, 0.075,
                                w.accent_style(acc), uppercase=False, text_scale=theme.SMALL)
        self._refresh_stats()

    def on_resize(self) -> None:
        self._build_hud()

    def _refresh_stats(self) -> None:
        if not self.loaded:
            self.stats_text.setText("No benchmark models found.\nPut GLB files in assets/benchmark/models/.")
            return
        lm = self.loaded[self.selected]
        s = lm.stats
        tex = "\n".join("   " + t for t in s["textures"][:6]) or "   none"
        notes = lm.info.notes
        self.stats_text.setText(
            f"{lm.info.name.upper()}   ·   {lm.info.scientific_name}\n"
            f"Tool: {lm.info.tool}\n\n"
            f"File: {lm.info.file.name}  ({s['file_mb']} MB)\n"
            f"Triangles: {s['triangles']:,}   Vertices: {s['vertices']:,}\n"
            f"Draw calls: {s['draw_calls']}   Load time: {s['load_seconds']} s\n"
            f"Textures (GPU est. {s['texture_gpu_mb']} MB):\n{tex}\n"
            f"Real size: {s['dims_m'][0]} × {s['dims_m'][1]} × {s['dims_m'][2]} m (scale {s['scale_applied']})\n\n"
            f"{notes.get('summary', '')}")
        for i, b in enumerate(self.sel_buttons):
            b.setColorScale(1, 1, 1, 1 if i == self.selected else 0.6)

    # ------------------------------------------------------------ actions
    def select(self, i: int) -> None:
        if not self.loaded:
            return
        self.selected = i % len(self.loaded)
        self._refresh_stats()
        self.apply_view(self.view)

    def apply_view(self, key: str, instant: bool = False) -> None:
        if not self.loaded:
            return
        self.view = key
        lm = self.loaded[self.selected]
        yaw, pitch, dist_h, th, tf = VIEWS[key]
        p = lm.node.getPos()
        H = lm.info.height_m
        L = lm.stats["dims_m"][1]
        tx, ty, tz = p.x, p.y + tf * L, p.z + th * H
        if key == "face" and lm.info.face_view:          # head turned sideways in the source pose
            yaw, fx, fy = lm.info.face_view
            tx, ty = p.x + fx * L, p.y + fy * L
        dist = dist_h * max(H, L * 0.6)
        self.cam.cinematic = False
        self.cam.follow = None
        self.cam.min_dist = 0.3
        self.cam.goal.update(yaw=yaw, pitch=pitch, dist=dist, target=[tx, ty, tz])
        if instant:
            self.cam.yaw, self.cam.pitch, self.cam.dist, self.cam.target = yaw, pitch, dist, [tx, ty, tz]
        self._fixed_target = (tx, ty, tz)
        self.sub.setText(f"{lm.info.name}  ·  view: {dict(VIEW_LABELS)[key]}  ·  {self.eco.name} lighting")

    def toggle_turntable(self) -> None:
        self.cam.cinematic = not self.cam.cinematic

    def toggle_compare(self) -> None:
        self.compare_on = not self.compare_on
        for n in self.compare_nodes:
            n.show() if self.compare_on else n.hide()

    def stress(self, copies_per_model: int) -> None:
        """Place many instances of every model (performance test)."""
        for n in self.instances:
            n.removeNode()
        self.instances.clear()
        k = 0
        for lm in self.loaded:
            for c in range(copies_per_model):
                ang = k * 2.399
                r = 8 + 2.2 * math.sqrt(k)
                x, y = math.cos(ang) * r, math.sin(ang) * r
                inst = self.biome.root.attachNewNode(f"inst-{k}")
                lm.node.instanceTo(inst)
                inst.setPos(x, y, self._ground(x, y, lm))
                inst.setH((k * 47) % 360)
                self.instances.append(inst)
                k += 1

    def stress_procedural(self, copies_per_model: int) -> None:
        """Same layout as ``stress`` but with the current-library procedural models."""
        for n in self.instances:
            n.removeNode()
        self.instances.clear()
        k = 0
        for node in self.compare_nodes:
            for c in range(copies_per_model):
                ang = k * 2.399
                r = 8 + 2.2 * math.sqrt(k)
                x, y = math.cos(ang) * r, math.sin(ang) * r
                inst = self.biome.root.attachNewNode(f"pinst-{k}")
                node.instanceTo(inst)
                node.show()
                inst.setPos(x - node.getX(), y - node.getY(), self.biome.ground_height(x, y) - node.getZ())
                self.instances.append(inst)
                k += 1

    def frame_stats(self) -> dict:
        ft = sorted(self._frame_times[-240:])
        if not ft:
            return {}
        return {"frames": len(ft), "median_ms": round(ft[len(ft) // 2] * 1000, 1),
                "p95_ms": round(ft[int(len(ft) * 0.95) - 1] * 1000, 1),
                "fps": round(1.0 / (sum(ft) / len(ft)), 1)}

    def scene_triangles(self) -> int:
        return geometry_stats(self.biome.root)["triangles"]

    # --------------------------------------------------------------- input
    def on_key(self, key: str) -> bool:
        if key in ("1", "2", "3"):
            self.select(int(key) - 1)
            return True
        keys = {"f": "front", "l": "left", "r": "right", "b": "back", "c": "face", "g": "legs", "t": "top",
                "q": "three_quarter"}
        if key in keys:
            self.apply_view(keys[key])
            return True
        if key == " ":
            self.toggle_turntable()
            return True
        if key == "x":
            self.toggle_compare()
            return True
        if key == "m":
            self.cycle_motion()
            return True
        if key == "k":
            self.walking = not getattr(self, "walking", False)
            return True
        return False

    MOTIONS = (None, "idle", "walk", "trot")

    def cycle_motion(self) -> str | None:
        """M: cycle the rigged animals' clip (automatic by speed -> idle -> walk -> trot)."""
        self.motion_idx = (getattr(self, "motion_idx", 0) + 1) % len(self.MOTIONS)
        clip = self.MOTIONS[self.motion_idx]
        for lm in self.loaded:
            if lm.anim is not None:
                lm.anim.force(clip)
        self.app.toast(f"Animation: {clip or 'automatic (by speed)'}  -  K walks the animals around", 2.5)
        return clip

    def _update_animation(self, dt: float) -> None:
        """Rigged animals: K walks them round a circle at their clip's ground speed (feet stay planted)."""
        import math
        for lm in self.loaded:
            if lm.anim is None:
                continue
            clip = self.MOTIONS[getattr(self, "motion_idx", 0)] or "walk"
            speed = lm.anim.speeds.get(clip, 0.0) if getattr(self, "walking", False) else 0.0
            if getattr(self, "walking", False) and speed > 0:
                r = 2.0 + lm.info.height_m * 2
                lm.angle = getattr(lm, "angle", 0.0) + speed / r * dt
                hx, hy = lm.home
                x, y = hx + math.cos(lm.angle) * r - r, hy + math.sin(lm.angle) * r
                lm.node.setPos(x, y, self.biome.ground_height(x, y))
                lm.node.setH(math.degrees(lm.angle))
            lm.anim.update(dt, speed if getattr(self, "walking", False) else 0.0)

    def on_mouse_down(self, button: int) -> None:
        self._drag_from = self.app.mouse_pos()

    def on_mouse_up(self, button: int) -> None:
        self._drag_from = None

    def on_wheel(self, direction: int) -> None:
        self.cam.zoom(0.88 if direction > 0 else 1.14)

    def on_escape(self) -> bool:
        self.app.userExit()
        return True

    def help_lines(self):
        return [("1 – 3", "Select animal"), ("Q F L R B", "¾ / front / left / right / back view"),
                ("C  G  T", "Face / legs / top view"), ("Space", "Turntable"), ("X", "Compare with current library"),
                ("Drag · Scroll", "Orbit · zoom")]

    # -------------------------------------------------------------- update
    def update(self, dt: float) -> None:
        now = time.perf_counter()
        self._frame_times.append(now - self._last)
        self._last = now
        drag = getattr(self, "_drag_from", None)
        if drag:
            m = self.app.mouse_pos()
            if m:
                self.cam.rotate(-(m[0] - drag[0]) * 140, -(m[1] - drag[1]) * 70)
                self._drag_from = m
        self.cam.update(dt)
        if getattr(self, "_fixed_target", None) and not self.cam.follow:
            self.cam.target = list(self._fixed_target)
            self.cam.update(0.0)
        self.biome.update(dt, self.cam.position())
        self._update_animation(dt)
