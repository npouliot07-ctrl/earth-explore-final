"""Procedural, animated wildlife models.

Every species is assembled from simple primitives according to its body plan
(cat, horse, giraffe, elephant, bird, fish, ...), coloured with the species'
colours and - where relevant - a procedurally drawn coat pattern (stripes,
rosettes, patches). Moving parts (legs, wings, tails, fins) are separate nodes
so they can be animated from the simulation state every frame.

If a GLB/GLTF model exists at ``assets/models/<species_id>.glb`` it is used
instead (see docs/ASSET_PIPELINE.md).
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from panda3d.core import Filename, NodePath, SamplerState, TextureStage

from ..config import MODELS
from ..ui import textures as tx
from .geometry import MeshBuilder, hpr_matrix

# Per-species tweaks on top of the body plan (presentation only).
EXTRAS = {
    "lion": {"mane": True},
    "cheetah": {"pattern": "spots", "slim": True},
    "jaguar": {"pattern": "rosettes"},
    "zebra": {"pattern": "stripes"},
    "giraffe": {"pattern": "patches"},
    "tapir": {"trunk": 0.35},
    "caribou": {"antlers": True},
    "gazelle": {"horns": True, "pattern": "flank"},
    "clownfish": {"pattern": "bands"},
    "tang": {"deep": True},
    "parrotfish": {"deep": True},
    "grouper": {"pattern": "dots"},
}


# ----------------------------------------------------------------- patterns
@lru_cache(maxsize=32)
def pattern_texture(kind: str, base: tuple, accent: tuple, seed: int = 1):
    W, H = 256, 128
    img = Image.new("RGB", (W, H), tuple(int(c * 255) for c in base))
    d = ImageDraw.Draw(img)
    rng = np.random.default_rng(seed)
    ac = tuple(int(c * 255) for c in accent)
    if kind == "stripes":
        x = 0
        while x < W:
            w = rng.integers(5, 10)
            pts = [(x + rng.integers(-3, 4), 0), (x + w + rng.integers(-3, 4), 0),
                   (x + w + rng.integers(-6, 7), H), (x + rng.integers(-6, 7), H)]
            d.polygon(pts, fill=ac)
            x += w + rng.integers(7, 12)
    elif kind in ("rosettes", "spots", "dots"):
        n = {"rosettes": 90, "spots": 160, "dots": 120}[kind]
        for _ in range(n):
            cx, cy = rng.integers(0, W), rng.integers(0, H)
            r = rng.integers(3, 7) if kind != "dots" else rng.integers(2, 4)
            if kind == "rosettes":
                d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=ac, width=2)
            else:
                d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ac)
    elif kind == "patches":
        # Giraffe: light network lines between dark polygons.
        img = Image.new("RGB", (W, H), tuple(int(c * 255 * 1.35) for c in base))
        d = ImageDraw.Draw(img)
        for gx in range(0, W, 22):
            for gy in range(0, H, 22):
                cx, cy = gx + rng.integers(0, 8), gy + rng.integers(0, 8)
                pts = [(cx + math.cos(a) * rng.integers(7, 11), cy + math.sin(a) * rng.integers(7, 11))
                       for a in np.linspace(0, math.tau, 7)[:-1]]
                d.polygon(pts, fill=ac)
    elif kind == "bands":
        for x in (40, 128, 210):
            d.rectangle((x, 0, x + 18, H), fill=ac)
            d.rectangle((x - 2, 0, x, H), fill=(20, 20, 20))
            d.rectangle((x + 18, 0, x + 20, H), fill=(20, 20, 20))
    elif kind == "flank":
        d.rectangle((0, int(H * 0.42), W, int(H * 0.5)), fill=ac)
        d.rectangle((0, 0, W, int(H * 0.38)), fill=(235, 228, 215))
    img = img.filter(ImageFilter.GaussianBlur(0.8))
    t = tx.pil_to_texture(img.convert("RGBA"), f"pattern_{kind}", mipmap=True)
    t.setWrapU(SamplerState.WM_repeat)
    t.setWrapV(SamplerState.WM_repeat)
    return t


def _c(col, k=1.0):
    return (min(1, col[0] * k), min(1, col[1] * k), min(1, col[2] * k), 1.0)


# --------------------------------------------------------------- the model
class CreatureModel:
    """A built model: ``root`` plus named animatable parts."""

    def __init__(self, species, eco_id: str) -> None:
        self.species = species
        self.root = NodePath(f"creature-{species.id}")
        self.body = self.root.attachNewNode("body")         # bobbing part
        self.legs: list[tuple[NodePath, float]] = []        # (node, phase offset)
        self.wings: list[tuple[NodePath, int]] = []
        self.tail: NodePath | None = None
        self.head: NodePath | None = None
        self.kind = species.body
        self.extras = EXTRAS.get(species.id, {})
        self.height = 1.0
        self.glb = False
        self.anim = None          # AnimatedAnimal when a rigged model is installed
        self.anim_unit = 1.0      # rig metres -> local units of self.root (before species scale)
        glb = MODELS / f"{species.id}.glb"
        if glb.exists():
            self._load_glb(glb)
        else:
            builder = getattr(self, f"_build_{self.kind}", self._build_quadruped)
            builder()
        self.root.setScale(species.scale)

    # ---------------------------------------------------------- utilities
    def _part(self, parent: NodePath, name: str, mesh: MeshBuilder, pos=(0, 0, 0)) -> NodePath:
        np_ = parent.attachNewNode(mesh.build())
        np_.setName(name)
        np_.setPos(*pos)
        return np_

    def _apply_pattern(self, np_: NodePath, scale=(1, 1)) -> None:
        kind = self.extras.get("pattern")
        if not kind:
            return
        tex = pattern_texture(kind, tuple(self.species.color), tuple(self.species.accent))
        np_.setTexture(tex, 1)
        np_.setTexScale(TextureStage.getDefault(), *scale)
        # Vertex colours are white on patterned parts so the texture shows true.
        np_.setColorScale(1, 1, 1, 1)

    def _load_glb(self, path) -> None:
        """Generated/scanned species model: ``assets/models/<id>.glb`` (+ ``_lod1``/``_lod2``).

        ``assets/models/models.json`` gives each one its facing (``heading``),
        its largest dimension in model units (``size``, before the species
        scale) and whether it stands on the ground (``anchor: feet``) or flies
        (``anchor: center``). With a ``rigged`` entry and ``<id>_rigged.glb``
        present, the skinned, animated version is drawn near the camera and
        the static low-detail model further away (where the motion would not
        be visible anyway and skinning would only cost time).
        """
        try:
            import builtins
            try:
                import gltf  # noqa: F401  - registers the .glb/.gltf loader (panda3d-gltf)
            except ImportError:
                pass
            from .glb_material import adapt_glb_for_app
            meta = _model_meta().get(self.species.id, {})
            loader = builtins.base.loader

            def load(p):
                m = loader.loadModel(Filename.fromOsSpecific(str(p)))
                adapt_glb_for_app(m)
                return m
            model = load(path)
            pivot = NodePath("glb")
            model.reparentTo(pivot)
            pivot.setH(float(meta.get("heading", 0.0)))
            holder = self.body.attachNewNode("glb-holder")
            pivot.reparentTo(holder)
            b = pivot.getTightBounds(holder)
            size = b[1] - b[0]
            pivot.setScale(float(meta.get("size", 1.6)) / max(size.x, size.y, size.z, 1e-3))
            b = pivot.getTightBounds(holder)
            c = (b[0] + b[1]) * 0.5
            dz = -c.z if meta.get("anchor") == "center" else -b[0].z
            pivot.setPos(pivot.getPos() + (-c.x, -c.y, dz))
            levels = [pivot]
            for k in (1, 2):
                lp = path.with_name(f"{path.stem}_lod{k}{path.suffix}")
                if lp.exists():
                    lv = NodePath(f"glb-lod{k}")
                    load(lp).reparentTo(lv)
                    lv.setTransform(pivot.getTransform())
                    levels.append(lv)
            self.height = max(0.3, (b[1] - b[0]).z)
            self.glb = True
            rig = meta.get("rigged")
            rig_path = path.with_name(f"{path.stem}_rigged{path.suffix}")
            if rig and rig_path.exists() and self._load_rigged(rig_path, rig, meta, holder, levels):
                return
            if len(levels) > 1:
                from .lod import build_lod
                pivot.detachNode()
                build_lod(levels, float(meta.get("size", 1.6)) * self.species.scale, f"lod-{self.species.id}") \
                    .reparentTo(holder)
        except Exception as exc:
            print(f"[eco-explore] could not load {path.name}: {exc}; using procedural model")
            builder = getattr(self, f"_build_{self.kind}", self._build_quadruped)
            builder()

    def _load_rigged(self, rig_path, rig: dict, meta: dict, holder: NodePath, static_levels: list) -> bool:
        """Animated model near the camera, the lightest static model beyond ``anim_distance``."""
        try:
            from panda3d.core import LODNode
            from . import lod
            from .animated import AnimatedAnimal
            anim = AnimatedAnimal(rig_path, rig.get("speeds"))
        except Exception as exc:
            print(f"[eco-explore] could not load {rig_path.name}: {exc}; using the static model")
            return False
        apivot = NodePath("glb-anim")
        anim.node.reparentTo(apivot)
        apivot.setH(float(meta.get("heading", 0.0)))
        apivot.reparentTo(holder)
        b = apivot.getTightBounds(holder)
        size = b[1] - b[0]
        k = float(meta.get("size", 1.6)) / max(size.x, size.y, size.z, 1e-3)
        apivot.setScale(k)
        b = apivot.getTightBounds(holder)
        c = (b[0] + b[1]) * 0.5
        dz = -c.z if meta.get("anchor") == "center" else -b[0].z
        apivot.setPos(apivot.getPos() + (-c.x, -c.y, dz))
        far = static_levels[-1]
        for lvl in static_levels:
            lvl.detachNode()
        node = LODNode(f"anim-lod-{self.species.id}")
        lod_np = holder.attachNewNode(node)
        dist = float(rig.get("anim_distance", 45.0)) * lod.LOD_SCALE
        apivot.reparentTo(lod_np)
        node.addSwitch(dist, 0.0)
        if far is not None and len(static_levels) > 1:
            far.reparentTo(lod_np)
            node.addSwitch(4000.0, dist)
        self.anim = anim
        self.anim_unit = k
        return True

    def _leg(self, parent, pos, length, radius, color, phase, hoof=None):
        pivot = parent.attachNewNode("leg-pivot")
        pivot.setPos(*pos)
        m = MeshBuilder("leg")
        m.cylinder(radius * 0.75, radius, length, color, hpr_matrix(0, 180, 0), cols=6)
        if hoof:
            m.cylinder(radius * 0.8, radius * 0.9, length * 0.1, hoof, hpr_matrix(0, 180, 0, pos=(0, 0, -length * 0.9)), cols=6)
        pivot.attachNewNode(m.build())
        self.legs.append((pivot, phase))
        return pivot

    # ------------------------------------------------------------ body plans
    def _build_quadruped(self, body=(0.42, 0.85, 0.42), leg_len=0.45, leg_r=0.09, neck_len=0.2, neck_pitch=40,
                         head=(0.22, 0.32, 0.22), snout=0.12, ears="round", tail_len=0.15, tail_r=0.04,
                         pattern_body=False):
        sp = self.species
        col, acc = _c(sp.color), _c(sp.accent)
        bx, by, bz = body
        hip_z = leg_len + bz * 0.55
        patterned = bool(self.extras.get("pattern"))
        body_col = (1, 1, 1, 1) if patterned else col
        mb = MeshBuilder("torso")
        mb.ellipsoid((bx, by, bz), body_col, rows=8, cols=14)
        torso = self._part(self.body, "torso", mb, (0, 0, hip_z))
        if patterned:
            self._apply_pattern(torso, (2, 1))
        if self.extras.get("mane"):
            mm = MeshBuilder("mane")
            mm.ellipsoid((bx * 1.15, by * 0.32, bz * 1.15), _c(sp.accent), rows=6, cols=10, noise=0.12, seed=3)
            self._part(torso, "mane", mm, (0, by * 0.78, bz * 0.25))
        # Neck and head.
        neck = self.body.attachNewNode("neck")
        neck.setPos(0, by * 0.8, hip_z + bz * 0.25)
        neck.setP(neck_pitch)
        mn = MeshBuilder("neck")
        mn.cylinder(head[0] * 0.75, head[0] * 0.55, neck_len + 0.05, body_col, hpr_matrix(0, -90 + 0, 0), cols=8)
        neck_np = neck.attachNewNode(mn.build())
        if patterned:
            self._apply_pattern(neck_np, (1, 1))
        self.head = neck.attachNewNode("head")
        self.head.setPos(0, neck_len, 0)
        self.head.setP(-neck_pitch)
        mh = MeshBuilder("head")
        mh.ellipsoid(head, col, rows=6, cols=10)
        if snout:
            mh.ellipsoid((head[0] * 0.6, snout + 0.05, head[2] * 0.55), _c(sp.color, 0.85),
                         hpr_matrix(pos=(0, head[1] * 0.85, -head[2] * 0.25)), rows=5, cols=8)
            mh.sphere(head[0] * 0.18, color=(0.08, 0.07, 0.07, 1), mat=hpr_matrix(pos=(0, head[1] + snout * 0.9, -head[2] * 0.15)), rows=3, cols=5)
        for sx in (-1, 1):
            mh.sphere(head[0] * 0.13, color=(0.05, 0.05, 0.05, 1),
                      mat=hpr_matrix(pos=(sx * head[0] * 0.7, head[1] * 0.45, head[2] * 0.35)), rows=3, cols=5)
            if ears == "round":
                mh.ellipsoid((head[0] * 0.35, 0.04, head[0] * 0.35), col,
                             hpr_matrix(pos=(sx * head[0] * 0.65, -head[1] * 0.1, head[2] * 0.95)), rows=4, cols=6)
            elif ears == "pointed":
                mh.cone(head[0] * 0.3, head[2] * 1.0, col, hpr_matrix(0, 0, sx * 15, pos=(sx * head[0] * 0.55, -head[1] * 0.1, head[2] * 0.7)), cols=5)
            elif ears == "long":
                mh.ellipsoid((0.05, 0.06, head[2] * 1.9), col,
                             hpr_matrix(0, -15, sx * 10, pos=(sx * head[0] * 0.4, -head[1] * 0.3, head[2] * 2.0)), rows=4, cols=6)
            elif ears == "horse":
                mh.cone(head[0] * 0.22, head[2] * 0.9, col, hpr_matrix(0, 0, sx * 10, pos=(sx * head[0] * 0.45, -head[1] * 0.5, head[2] * 0.7)), cols=5)
        if self.extras.get("horns"):
            for sx in (-1, 1):
                mh.cylinder(0.025, 0.008, 0.45, (0.15, 0.12, 0.1, 1),
                            hpr_matrix(0, -20, sx * 8, pos=(sx * head[0] * 0.35, -head[1] * 0.2, head[2] * 0.8)), cols=5)
        if self.extras.get("antlers"):
            for sx in (-1, 1):
                ant = (0.55, 0.48, 0.38, 1)
                base = (sx * head[0] * 0.4, -head[1] * 0.3, head[2] * 0.8)
                mh.cylinder(0.035, 0.02, 0.7, ant, hpr_matrix(0, -35, sx * 25, pos=base), cols=5)
                for k in range(3):
                    mh.cylinder(0.02, 0.008, 0.3, ant,
                                hpr_matrix(0, 10 + k * 15, sx * (40 + k * 10), pos=(base[0] + sx * 0.08 * (k + 1), base[1] - 0.15 * (k + 1), base[2] + 0.18 * (k + 1))), cols=4)
        trunk = self.extras.get("trunk")
        if trunk:
            mh.cylinder(0.07, 0.05, trunk, _c(sp.color, 0.9), hpr_matrix(0, -110, 0, pos=(0, head[1] * 0.9, -head[2] * 0.2)), cols=6)
        self.head.attachNewNode(mh.build())
        # Legs.
        leg_col = (1, 1, 1, 1) if patterned else col
        hoof = (0.1, 0.09, 0.08, 1) if self.kind in ("horse", "antelope", "giraffe", "deer") else None
        for (sx, sy, ph) in ((-1, 1, 0.0), (1, 1, math.pi), (-1, -1, math.pi), (1, -1, 0.0)):
            leg = self._leg(self.body, (sx * bx * 0.55, sy * by * 0.6, hip_z - bz * 0.2), leg_len + bz * 0.25,
                            leg_r, leg_col, ph, hoof)
            if patterned:
                self._apply_pattern(leg, (0.5, 1))
        # Tail.
        if tail_len > 0:
            self.tail = self.body.attachNewNode("tail")
            self.tail.setPos(0, -by * 0.95, hip_z + bz * 0.3)
            mt = MeshBuilder("tail")
            mt.cylinder(tail_r, tail_r * 0.5, tail_len, _c(sp.accent if self.kind in ("cat",) else sp.color),
                        hpr_matrix(0, -120, 0), cols=5)
            if self.kind in ("wolf", "fox"):
                mt.ellipsoid((0.1, 0.1, tail_len * 0.45), _c(sp.color), hpr_matrix(0, -120, 0, pos=(0, -tail_len * 0.4, -tail_len * 0.2)), rows=5, cols=7)
            self.tail.attachNewNode(mt.build())
        self.height = hip_z + bz

    def _build_cat(self):
        slim = self.extras.get("slim")
        self._build_quadruped(body=(0.3 if slim else 0.36, 0.95, 0.33), leg_len=0.55 if slim else 0.45, leg_r=0.07,
                              neck_len=0.2, neck_pitch=20, head=(0.2, 0.24, 0.19), snout=0.07, ears="round",
                              tail_len=0.85, tail_r=0.035)

    def _build_horse(self):
        self._build_quadruped(body=(0.36, 0.95, 0.4), leg_len=0.75, leg_r=0.07, neck_len=0.55, neck_pitch=55,
                              head=(0.15, 0.35, 0.16), snout=0.12, ears="horse", tail_len=0.6, tail_r=0.03)

    def _build_antelope(self):
        self._build_quadruped(body=(0.24, 0.62, 0.27), leg_len=0.62, leg_r=0.045, neck_len=0.35, neck_pitch=55,
                              head=(0.11, 0.22, 0.12), snout=0.08, ears="pointed", tail_len=0.18, tail_r=0.025)

    def _build_giraffe(self):
        self._build_quadruped(body=(0.38, 0.85, 0.42), leg_len=1.55, leg_r=0.07, neck_len=1.6, neck_pitch=62,
                              head=(0.13, 0.32, 0.15), snout=0.1, ears="horse", tail_len=0.6, tail_r=0.025)
        if self.head is not None:
            m = MeshBuilder("ossicones")
            for sx in (-1, 1):
                m.cylinder(0.025, 0.03, 0.18, _c(self.species.accent), hpr_matrix(pos=(sx * 0.05, -0.1, 0.12)), cols=5)
            self.head.attachNewNode(m.build())

    def _build_elephant(self):
        sp = self.species
        self._build_quadruped(body=(0.85, 1.45, 0.85), leg_len=1.2, leg_r=0.24, neck_len=0.1, neck_pitch=10,
                              head=(0.5, 0.55, 0.55), snout=0.0, ears="none", tail_len=0.6, tail_r=0.04)
        if self.head is not None:
            m = MeshBuilder("elephant-head")
            col = _c(sp.color)
            m.cylinder(0.17, 0.08, 1.5, col, hpr_matrix(0, -165, 0, pos=(0, 0.42, -0.05)), cols=8, rows=4,
                       bend=(0, 0.25))
            for sx in (-1, 1):
                m.ellipsoid((0.06, 0.55, 0.6), _c(sp.color, 0.92), hpr_matrix(sx * 25, 0, 0, pos=(sx * 0.55, -0.05, 0.05)),
                            rows=5, cols=8)
                m.cylinder(0.05, 0.02, 0.6, (0.92, 0.9, 0.84, 1), hpr_matrix(0, -130, sx * 8, pos=(sx * 0.2, 0.42, -0.3)), cols=5)
            self.head.attachNewNode(m.build())

    def _build_deer(self):
        self._build_quadruped(body=(0.36, 0.9, 0.4), leg_len=0.75, leg_r=0.06, neck_len=0.45, neck_pitch=45,
                              head=(0.15, 0.3, 0.16), snout=0.1, ears="pointed", tail_len=0.15, tail_r=0.04)

    def _build_wolf(self):
        self._build_quadruped(body=(0.28, 0.75, 0.3), leg_len=0.55, leg_r=0.055, neck_len=0.25, neck_pitch=30,
                              head=(0.16, 0.25, 0.16), snout=0.17, ears="pointed", tail_len=0.55, tail_r=0.06)

    def _build_fox(self):
        self._build_quadruped(body=(0.2, 0.55, 0.22), leg_len=0.32, leg_r=0.04, neck_len=0.15, neck_pitch=30,
                              head=(0.13, 0.2, 0.13), snout=0.15, ears="pointed", tail_len=0.5, tail_r=0.06)

    def _build_rodent(self):
        self._build_quadruped(body=(0.32, 0.5, 0.3), leg_len=0.1, leg_r=0.06, neck_len=0.02, neck_pitch=10,
                              head=(0.22, 0.24, 0.2), snout=0.05, ears="round", tail_len=0.05, tail_r=0.03)

    def _build_hare(self):
        self._build_quadruped(body=(0.28, 0.5, 0.32), leg_len=0.25, leg_r=0.06, neck_len=0.1, neck_pitch=40,
                              head=(0.16, 0.2, 0.16), snout=0.06, ears="long", tail_len=0.04, tail_r=0.07)

    def _build_monkey(self):
        self._build_quadruped(body=(0.3, 0.45, 0.42), leg_len=0.45, leg_r=0.06, neck_len=0.05, neck_pitch=15,
                              head=(0.22, 0.22, 0.22), snout=0.08, ears="round", tail_len=1.0, tail_r=0.035)

    def _build_bird(self, wing=0.75, body=(0.16, 0.42, 0.16), tail=0.5, beak=(0.08, 0.12), crest=False, owl=False):
        sp = self.species
        col, acc = _c(sp.color), _c(sp.accent)
        mb = MeshBuilder("bird")
        mb.ellipsoid(body, col, rows=6, cols=10)
        hr = body[0] * (1.25 if owl else 0.85)
        head_pos = (0, body[1] * (0.55 if owl else 0.85), body[2] * (0.55 if owl else 0.5))
        mb.sphere(hr, color=col, mat=hpr_matrix(pos=head_pos), rows=6, cols=8)
        mb.cone(beak[0], beak[1], (0.95, 0.85, 0.55, 1) if not owl else (0.2, 0.2, 0.2, 1),
                hpr_matrix(0, -90, 0, pos=(0, head_pos[1] + hr * 0.85, head_pos[2] - 0.02)), cols=5)
        for sx in (-1, 1):
            mb.sphere(hr * (0.28 if owl else 0.18), color=(0.95, 0.8, 0.2, 1) if owl else (0.05, 0.05, 0.05, 1),
                      mat=hpr_matrix(pos=(sx * hr * 0.5, head_pos[1] + hr * 0.55, head_pos[2] + hr * 0.2)), rows=3, cols=5)
        if tail:
            mb.quad([(-0.08, -body[1] * 0.8, 0), (0.08, -body[1] * 0.8, 0), (0.05, -body[1] * 0.8 - tail, -0.05),
                     (-0.05, -body[1] * 0.8 - tail, -0.05)], acc)
        if crest:
            mb.cone(0.06, 0.18, acc, hpr_matrix(0, 20, 0, pos=(0, head_pos[1] - 0.05, head_pos[2] + hr * 0.8)), cols=5)
        self._part(self.body, "bird-body", mb)
        for sx in (-1, 1):
            pivot = self.body.attachNewNode("wing")
            pivot.setPos(sx * body[0] * 0.8, 0, body[2] * 0.3)
            mw = MeshBuilder("wing")
            mw.quad([(0, -0.2, 0), (0, 0.22, 0), (sx * wing, 0.05, 0), (sx * wing * 0.9, -0.32, 0)],
                    acc if self.species.id == "macaw" else col, colors=[col, col, acc, acc])
            pivot.attachNewNode(mw.build())
            self.wings.append((pivot, sx))
        self.height = 0.3

    def _build_raptor(self):
        self._build_bird(wing=1.1, body=(0.18, 0.45, 0.18), tail=0.35, beak=(0.06, 0.1), crest=True)

    def _build_owl(self):
        self._build_bird(wing=0.85, body=(0.24, 0.32, 0.26), tail=0.15, beak=(0.04, 0.06), owl=True)

    def _build_fish(self):
        sp = self.species
        col, acc = _c(sp.color), _c(sp.accent)
        deep = self.extras.get("deep")
        patterned = bool(self.extras.get("pattern"))
        body = (0.16, 0.55, 0.36 if deep else 0.22)
        mb = MeshBuilder("fish")
        mb.ellipsoid(body, (1, 1, 1, 1) if patterned else col, rows=8, cols=12)
        for sx in (-1, 1):
            mb.sphere(0.045, color=(0.05, 0.05, 0.05, 1), mat=hpr_matrix(pos=(sx * body[0] * 0.75, body[1] * 0.62, body[2] * 0.25)), rows=3, cols=5)
        # Dorsal + pectoral fins.
        mb.triangle((0, -0.2, body[2] * 0.85), (0, 0.25, body[2] * 0.9), (0, -0.25, body[2] + 0.18), acc)
        mb.triangle((0, -0.15, -body[2] * 0.85), (0, 0.15, -body[2] * 0.85), (0, -0.2, -body[2] - 0.12), acc)
        torso = self._part(self.body, "fish-body", mb)
        if patterned:
            self._apply_pattern(torso, (1, 1))
        self.tail = self.body.attachNewNode("tail")
        self.tail.setPos(0, -body[1] * 0.9, 0)
        mt = MeshBuilder("tailfin")
        mt.triangle((0, 0, 0), (0, -0.32, body[2] * 0.9), (0, -0.32, -body[2] * 0.9), acc)
        self.tail.attachNewNode(mt.build())
        self.height = 0.2

    def _build_shark(self):
        sp = self.species
        col, acc = _c(sp.color), _c(sp.accent)
        mb = MeshBuilder("shark")

        def cf(u, v, p):
            belly = max(0.0, min(1.0, (0.45 - v) * 3))
            return (col[0] + (0.92 - col[0]) * belly, col[1] + (0.92 - col[1]) * belly, col[2] + (0.9 - col[2]) * belly, 1)
        mb.ellipsoid((0.22, 1.0, 0.25), col, rows=8, cols=14, color_fn=cf)
        mb.triangle((0, -0.15, 0.22), (0, 0.25, 0.22), (0, -0.2, 0.62), col)
        mb.triangle((0, -0.15, 0.55), (0, -0.05, 0.47), (0, -0.2, 0.62), acc)        # black tip
        for sx in (-1, 1):
            mb.triangle((sx * 0.15, 0.25, -0.1), (sx * 0.15, 0.0, -0.12), (sx * 0.6, -0.15, -0.3), col)
            mb.sphere(0.03, color=(0.02, 0.02, 0.02, 1), mat=hpr_matrix(pos=(sx * 0.15, 0.75, 0.05)), rows=3, cols=5)
        self._part(self.body, "shark-body", mb)
        self.tail = self.body.attachNewNode("tail")
        self.tail.setPos(0, -0.95, 0)
        mt = MeshBuilder("sharktail")
        mt.triangle((0, 0, 0), (0, -0.4, 0.5), (0, -0.15, 0), col)
        mt.triangle((0, 0, 0), (0, -0.15, 0), (0, -0.3, -0.3), col)
        self.tail.attachNewNode(mt.build())
        self.height = 0.3

    def _build_turtle(self):
        sp = self.species
        col, acc = _c(sp.color), _c(sp.accent)
        mb = MeshBuilder("turtle")

        def cf(u, v, p):
            k = 0.85 + 0.15 * math.sin(u * 40) * math.sin(v * 20)
            return (col[0] * k, col[1] * k, col[2] * k, 1)
        mb.ellipsoid((0.45, 0.55, 0.2), col, rows=8, cols=12, color_fn=cf)
        mb.ellipsoid((0.4, 0.5, 0.08), acc, hpr_matrix(pos=(0, 0, -0.08)), rows=4, cols=10)
        mb.ellipsoid((0.13, 0.18, 0.11), acc, hpr_matrix(pos=(0, 0.62, 0.0)), rows=5, cols=8)
        self._part(self.body, "turtle-body", mb)
        for (sx, sy, ph) in ((-1, 1, 0), (1, 1, math.pi), (-1, -1, math.pi), (1, -1, 0)):
            pivot = self.body.attachNewNode("flipper")
            pivot.setPos(sx * 0.38, sy * 0.3, -0.03)
            mf = MeshBuilder("flipper")
            L = 0.55 if sy > 0 else 0.3
            mf.ellipsoid((L * 0.5, 0.12, 0.03), acc, hpr_matrix(sx * -20, 0, 0, pos=(sx * L * 0.45, 0, 0)), rows=3, cols=8)
            pivot.attachNewNode(mf.build())
            self.wings.append((pivot, sx))
        self.height = 0.25


_META: dict | None = None


def _model_meta() -> dict:
    """Per-species settings for generated models (assets/models/models.json)."""
    global _META
    if _META is None:
        import json
        f = MODELS / "models.json"
        try:
            _META = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        except (OSError, ValueError):
            _META = {}
    return _META


# ---------------------------------------------------------------- the view
class CreatureView:
    """Links one simulated organism to its 3D model and animates it."""

    def __init__(self, parent: NodePath, org, eco_id: str, biome) -> None:
        self.org_id = org.id
        self.model = CreatureModel(org.species, eco_id)
        self.np = parent.attachNewNode(f"org-{org.id}")
        self.model.root.reparentTo(self.np)
        self.biome = biome
        self.phase = (org.id * 0.731) % 6.28
        self.heading_vis = math.degrees(org.heading) - 90
        self.zone = org.species.zone
        self.species_scale = org.species.scale
        self.alt_offset = ((org.id * 7919) % 100) / 100.0
        self.prev = (org.x, org.y)
        self.speed_vis = 0.0
        # Tree-dwellers: the branch they stand on, where they are drawn, and an in-progress leap.
        self.perch: int | None = None
        self.vis_pos = None
        self.leap = None
        self.alive = True
        self.dying = 0.0
        # Newborns start small and grow up.
        self.place(org, 0.0, first=True)
        self.np.setPythonTag("org_id", org.id)

    def _altitude(self, x: float, y: float, t: float) -> float:
        g = self.biome.ground_height(x, y)
        if self.zone == "air":
            return max(g + 3, 12.0 + 6.0 * self.alt_offset + math.sin(t * 0.7 + self.phase) * 1.2)
        # "canopy" animals stand on branches (_place_on_branches). Without a forest to climb (classic renderer,
        # trees not installed) they walk on the ground rather than hang in the air.
        if self.zone == "water":
            surface = self.biome.terrain.water_level - 1.5
            return min(surface, g + 1.6 + 5.0 * self.alt_offset + math.sin(t * 0.5 + self.phase) * 0.4)
        return g

    # ------------------------------------------------------------ tree-dwellers
    def _choose_perch(self, x: float, y: float) -> int:
        """Nearest branch top to the simulated position, sticking with the current branch unless another
        is clearly closer (no flickering between two equally near perches)."""
        b = self.biome
        k = min(8, len(b.perches))
        d, idx = b.perch_index.query((x, y), k=k)
        d, idx = np.atleast_1d(d), np.atleast_1d(idx)
        # Troop members spread over the nearby branches instead of all standing on the same point.
        pref = int(self.org_id * 2654435761 % k)
        best = int(idx[pref]) if d[pref] < d[0] + 2.5 else int(idx[0])
        d = d[0]
        if self.perch is not None:
            cur = b.perches[self.perch]
            d_cur = math.hypot(cur[0] - x, cur[1] - y)
            if d_cur < float(d) + 3.0:          # stay put until another branch is clearly closer
                best = self.perch
        return best

    def _place_on_branches(self, org, dt: float, first: bool) -> None:
        """Stand on real branches: walk along them, leap between trees in a short arc."""
        P = self.biome.perches
        target_i = self._choose_perch(org.x, org.y) if self.leap is None else self.leap["to_i"]
        tgt = P[target_i, :3]
        if first or self.vis_pos is None:
            self.vis_pos = tgt.copy()
            self.perch = target_i
        elif self.leap is not None:
            lp = self.leap
            lp["t"] = min(1.0, lp["t"] + dt / lp["dur"])
            s = lp["t"]
            pos = lp["a"] + (lp["b"] - lp["a"]) * s
            pos[2] += 4.0 * lp["arc"] * s * (1.0 - s)
            self.vis_pos = pos
            if s >= 1.0:
                self.leap = None
                self.perch = target_i
        else:
            delta = tgt - self.vis_pos
            dist = float(np.linalg.norm(delta))
            if dist > 3.5:
                # A different branch or tree: jump to it (howlers leap and swing between crowns).
                self.leap = {"a": self.vis_pos.copy(), "b": tgt.copy(), "t": 0.0, "to_i": target_i,
                             "dur": float(np.clip(dist / 6.0, 0.35, 1.4)), "arc": float(min(2.0, 0.22 * dist))}
            else:
                # Walk along the branch at a monkey's pace; the target is on wood, so the path stays on it.
                step = min(dist, 2.6 * dt)
                if dist > 1e-6:
                    self.vis_pos = self.vis_pos + delta / dist * step
                self.perch = target_i
        x, y, z = (float(v) for v in self.vis_pos)
        if not first and dt > 0:
            v = math.hypot(x - self.prev[0], y - self.prev[1]) / dt
            self.speed_vis += (v - self.speed_vis) * min(1.0, dt * 6)
            if v > 0.15:                                  # face the way it is actually moving
                target_h = math.degrees(math.atan2(y - self.prev[1], x - self.prev[0])) - 90
                diff = (target_h - self.heading_vis + 180) % 360 - 180
                self.heading_vis += diff * min(1.0, dt * 6)
        self.prev = (x, y)
        self.np.setPos(x, y, z)
        self.np.setH(self.heading_vis)
        grow = 0.55 + 0.45 * min(1.0, org.age / max(1e-3, org.species.maturity_age))
        self.np.setScale(grow)

    def place(self, org, dt: float, first: bool = False, t: float = 0.0) -> None:
        if self.zone == "canopy" and getattr(self.biome, "perch_index", None) is not None:
            self._place_on_branches(org, dt, first)
            return
        x, y = org.x, org.y
        if not first and dt > 0:
            v = math.hypot(x - self.prev[0], y - self.prev[1]) / dt
            self.speed_vis += (v - self.speed_vis) * min(1.0, dt * 6)
        self.prev = (x, y)
        z = self._altitude(x, y, t)
        self.np.setPos(x, y, z)
        target = math.degrees(org.heading) - 90
        if org.state in ("Resting", "Grazing") and not first:
            target = self.heading_vis
        diff = (target - self.heading_vis + 180) % 360 - 180
        self.heading_vis += diff * (1.0 if first else min(1.0, dt * 5))
        self.np.setH(self.heading_vis)
        grow = 0.55 + 0.45 * min(1.0, org.age / max(1e-3, org.species.maturity_age))
        self.np.setScale(grow)

    def animate(self, dt: float, org, sim_running: bool) -> None:
        m = self.model
        speed = self.speed_vis if sim_running else 0.0
        if m.anim is not None:
            # Simulated speed (world units/s) -> the rig's own metres, so feet match the ground.
            unit = m.anim_unit * self.species_scale * max(0.1, self.np.getScale().x)
            m.anim.update(dt, speed / max(unit, 1e-4))
        rate = 2.0 + speed * 0.9
        self.phase += dt * rate
        swing = min(35.0, speed * 6.0)
        for pivot, off in m.legs:
            pivot.setP(math.sin(self.phase + off) * swing)
        if m.kind in ("bird", "raptor", "owl"):
            flap = 35 + 25 * math.sin(self.phase * 2.6)
            for pivot, sx in m.wings:
                pivot.setR(-sx * flap)
            m.body.setZ(math.sin(self.phase * 2.6) * 0.06)
            if m.glb:   # a static generated bird glides: slow bank and a little pitch
                m.body.setR(9 * math.sin(self.phase * 0.45))
                m.body.setP(3 * math.sin(self.phase * 0.9))
        elif m.kind == "turtle":
            for pivot, sx in m.wings:
                pivot.setH(sx * 25 * math.sin(self.phase * 0.8))
        if m.tail is not None:
            amp = 25 if m.kind in ("fish", "shark") else 10
            m.tail.setH(math.sin(self.phase * (2.2 if m.kind in ("fish", "shark") else 1.0)) * amp)
        if m.kind in ("fish", "shark"):
            m.body.setH(math.sin(self.phase * 2.2 + 1.2) * 5)
        elif not m.wings and m.anim is None:
            m.body.setZ(abs(math.sin(self.phase)) * min(0.06, speed * 0.01))
        if m.head is not None and org.state == "Grazing":
            m.head.setP(-35 + 4 * math.sin(self.phase * 0.5))
        elif m.head is not None:
            m.head.setP(m.head.getP() * 0.9)

    def destroy(self) -> None:
        if self.model.anim is not None:
            self.model.anim.actor.cleanup()
        self.np.removeNode()
