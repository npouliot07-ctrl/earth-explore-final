"""Assemble an ecosystem's 3D world from its JSON ``visual`` description.

The builder is data-driven: sky colours, fog, light, ground palette,
vegetation types/counts, water, particles and light shafts all come from the
ecosystem definition, so a new biome needs no new code unless it introduces a
brand-new plant type.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageFilter
from panda3d.core import (
    AmbientLight, CardMaker, ColorBlendAttrib, DirectionalLight, Fog, NodePath, SamplerState,
    TexGenAttrib, Texture, TextureStage, TransparencyAttrib, Vec3, Vec4,
)

from ..ui import textures as tx
from .geometry import MeshBuilder
from .particles import ParticleField
from .terrain import Terrain, fbm
from . import vegetation as veg
from . import render_pipeline as rp
from . import scan_assets


def _caustics_texture(size: int = 256, seed: int = 3):
    """Tileable caustic pattern (bright cell edges) for underwater light."""
    rng = np.random.default_rng(seed)
    pts = rng.random((26, 2)) * size
    y, x = np.mgrid[0:size, 0:size].astype(np.float32)
    # Curve the cell edges with a periodic warp (integer frequencies keep the texture tileable).
    w = 2 * np.pi / size
    x, y = (x + 7 * np.sin(w * 2 * y + 1.3) + 4 * np.sin(w * 3 * (x + y)),
            y + 7 * np.sin(w * 2 * x + 0.4) + 4 * np.sin(w * 3 * (x - y) + 2.1))
    d1 = np.full((size, size), 1e9, np.float32)
    d2 = np.full((size, size), 1e9, np.float32)
    for px_, py_ in pts:
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                d = np.hypot(x - px_ - ox, y - py_ - oy)
                m = d < d1
                d2 = np.where(m, d1, np.minimum(d2, d))
                d1 = np.where(m, d, d1)
    edge = np.clip(1 - (d2 - d1) / 9.0, 0, 1) ** 2.2
    arr = np.zeros((size, size, 4), np.uint8)
    arr[..., :3] = (edge[..., None] * np.array([95, 120, 130])).astype(np.uint8)
    arr[..., 3] = 255
    img = Image.fromarray(arr, "RGBA").filter(ImageFilter.GaussianBlur(1.2))
    t = tx.pil_to_texture(img, "caustics", mipmap=True)
    t.setWrapU(SamplerState.WM_repeat)
    t.setWrapV(SamplerState.WM_repeat)
    return t


def _ripple_texture(size: int = 256, seed: int = 5):
    xs, ys = np.meshgrid(np.arange(size), np.arange(size))
    n = fbm(xs.astype(float) * 1.0, ys.astype(float) * 1.0, 1 / 24, 4, seed) * 0.5 + 0.5
    arr = np.zeros((size, size, 4), np.uint8)
    v = (180 + n * 75).astype(np.uint8)
    arr[..., 0] = arr[..., 1] = arr[..., 2] = v
    arr[..., 3] = 255
    t = tx.pil_to_texture(Image.fromarray(arr, "RGBA"), "ripple", mipmap=True)
    t.setWrapU(SamplerState.WM_repeat)
    t.setWrapV(SamplerState.WM_repeat)
    return t


def _cloud_texture(w: int = 512, h: int = 512, seed: int = 8):
    xs, ys = np.meshgrid(np.arange(w), np.arange(h))
    n = fbm(xs.astype(float), ys.astype(float), 1 / 90, 5, seed) * 0.5 + 0.5
    a = np.clip((n - 0.52) * 3.2, 0, 1)
    arr = np.zeros((h, w, 4), np.uint8)
    arr[..., :3] = 255
    arr[..., 3] = (a * 200).astype(np.uint8)
    t = tx.pil_to_texture(Image.fromarray(arr, "RGBA"), "clouds", mipmap=True)
    t.setWrapU(SamplerState.WM_repeat)
    t.setWrapV(SamplerState.WM_repeat)
    return t


class Biome:
    def __init__(self, app, eco, parent: NodePath, quality: str = "high", defer: bool = False) -> None:
        """Build the 3D world for ``eco``. With ``defer`` nothing heavy happens here: call
        :meth:`build_step` until it returns ``None`` (each call does one labelled piece of work), so the
        app keeps drawing a loading screen with real progress instead of freezing for seconds."""
        self.app = app
        self.eco = eco
        self.vis = eco.visual
        self.parent = parent
        self.root = parent.attachNewNode(f"biome-{eco.id}")
        self.natural = rp.ACTIVE == "natural"
        self.lighting: rp.NaturalLighting | None = None
        self.scan_plan = scan_assets.plan(eco.id)
        self.replaced = self.scan_plan["replaces"] if self.scan_plan else set()
        self.scans: scan_assets.ScanDressing | None = None
        self.reflection = None
        self.quality = quality
        self.rng = np.random.default_rng(42)
        self.particles: list[ParticleField] = []
        self.animated: list = []
        self.t = 0.0
        self.underwater = bool(self.vis.get("underwater", False))
        self.cinematic: dict | None = None
        from .wind import Wind
        self.wind = Wind(self.root, self.vis.get("wind"))      # sways every plant that has sway weights

        self.perches = None
        self.perch_index = None
        self._plan = [("Shaping the terrain", self._terrain),
                      ("Lighting the sky", lambda: (self._sky(), self._horizon(), self._lights(), self._fog())),
                      ("Filling rivers and seas", self._water),
                      ("Growing the vegetation", lambda: (self._vegetation(), self._rocks()))]
        if self.scan_plan:
            self._plan.append(("Preparing scanned plants and rocks", self._start_scans))
        self._plan += [("Finding branches for climbers", self._build_perches),
                       ("Adding atmosphere", self._atmosphere)]
        self._step = 0
        if not defer:
            while self.build_step() is not None:
                pass

    # ------------------------------------------------------------ build steps
    @property
    def build_total(self) -> int:
        n = len(self._plan)
        if self.scan_plan and self.scans is None and self._step <= len(self._plan):
            cfg = self.scan_plan
            n += (len(cfg.get("heroes", [])) + 1 + ("ground" in cfg) + len(cfg.get("rocks", []))
                  + len(cfg.get("plants", [])) + len(cfg.get("cards", [])) + len(cfg.get("trees", [])))
        return n

    @property
    def build_done(self) -> bool:
        return self._step >= len(self._plan)

    def next_step_label(self) -> str | None:
        return self._plan[self._step][0] if self._step < len(self._plan) else None

    def build_step(self) -> tuple[int, int, str] | None:
        """Do the next piece of work. Returns (done, total, label of what comes next) or None when built."""
        if self._step >= len(self._plan):
            return None
        _, fn = self._plan[self._step]
        self._step += 1
        fn()
        total = max(self.build_total, len(self._plan))
        return self._step, total, (self.next_step_label() or "Ready")

    def _terrain(self) -> None:
        res = 110 if self.quality == "low" else 150
        self.terrain = Terrain(self.eco, resolution=res)
        self.ground = self.terrain.build()
        self.ground.reparentTo(self.root)

    def _start_scans(self) -> None:
        try:
            self.scans = scan_assets.ScanDressing(self, self.scan_plan, defer=True)
        except Exception as exc:   # never let optional assets break the ecosystem
            print(f"[eco-explore] scanned assets skipped ({exc})")
            self.scans = None
            return
        # Run each scanned layer as its own step; any failure drops the scans, never the ecosystem.
        steps = []
        for label, fn in self.scans.plan:
            def guarded(fn=fn):
                if self.scans is None:
                    return
                try:
                    fn()
                except Exception as exc:
                    print(f"[eco-explore] scanned assets skipped ({exc})")
                    self.scans.root.removeNode()
                    self.scans = None
            steps.append((label, guarded))
        self._plan[self._step:self._step] = steps

    def _atmosphere(self) -> None:
        self._particles()
        self._light_rays()
        if self.underwater:
            self._caustics()

    # ------------------------------------------------------------------ sky
    def _sky(self) -> None:
        top = self.vis.get("sky_top", (0.3, 0.45, 0.65))
        hor = self.vis.get("sky_horizon", (0.8, 0.85, 0.9))
        m = MeshBuilder("sky")

        def cf(u, v, p):
            t = max(0.0, min(1.0, (v - 0.45) / 0.4))
            t = t ** 0.8
            c = [hor[i] * (1 - t) + top[i] * t for i in range(3)]
            return (c[0], c[1], c[2], 1.0)
        m.ellipsoid((400, 400, 260), (1, 1, 1), rows=16, cols=24, color_fn=cf, inward=True)
        self.sky = m.node_path()
        self.sky.reparentTo(self.root)
        self.sky.setLightOff()
        self.sky.setFogOff()
        self.sky.setBin("background", 0)
        self.sky.setDepthWrite(False)
        self.sky.setShaderOff()
        self.sky.setCompass()
        self.sky.setTwoSided(True)     # also visible to the mirrored water-reflection camera
        rp.no_shadow(self.sky)
        if not self.underwater:
            # Sun glow sprite.
            h, p, _ = self.vis.get("sun_hpr", (30, -40, 0))
            cm = CardMaker("sun")
            cm.setFrame(-60, 60, -60, 60)
            sun = self.sky.attachNewNode(cm.generate())
            dx = -math.sin(math.radians(h)) * math.cos(math.radians(p))
            dy = math.cos(math.radians(h)) * math.cos(math.radians(p))
            dz = -math.sin(math.radians(p))
            sun.setPos(-dx * 330, -dy * 330, max(25, dz * 330))
            sun.setBillboardPointEye()
            sun.setTexture(tx.soft_dot(128, (1, 0.95, 0.85), 2.2))
            sun.setTransparency(TransparencyAttrib.MAlpha)
            sun.setAttrib(ColorBlendAttrib.make(ColorBlendAttrib.MAdd, ColorBlendAttrib.OIncomingAlpha, ColorBlendAttrib.OOne))
            sun.setColorScale(1, 1, 1, 0.55)
            sun.setLightOff()
            sun.setFogOff()
            sun.setDepthWrite(False)
        if self.eco.id == "savannah" or self.vis.get("clouds"):
            cm = CardMaker("clouds")
            cm.setFrame(-400, 400, -400, 400)
            cl = self.root.attachNewNode(cm.generate())
            cl.setP(-90)
            cl.setZ(70)
            cl.setTexture(_cloud_texture())
            cl.setTexScale(TextureStage.getDefault(), 2.5, 2.5)
            cl.setTransparency(TransparencyAttrib.MAlpha)
            cl.setTwoSided(True)
            cl.setLightOff()
            cl.setFogOff()
            cl.setDepthWrite(False)
            cl.setBin("background", 2)
            cl.setShaderOff()
            rp.no_shadow(cl)
            cl.setColorScale(1.0, 0.92, 0.85, 0.65)
            self.clouds = cl
            self.animated.append(lambda t, c=cl: c.setTexOffset(TextureStage.getDefault(), t * 0.002, t * 0.001))

    def _horizon(self) -> None:
        """The land beyond the playable terrain, out to and including the distant ranges.

        One continuous mesh: an apron that starts under the terrain's own border (hidden), continues the
        border's exact height outwards and settles into rolling plains - or stays below the sea where the
        border is under water - then rises into the mountain ranges. Without it the terrain ended at its
        edge and the mountains stood on nothing (a flat haze or a lake showed in between), so the world
        read as a floating plateau."""
        spec = self.vis.get("horizon_hills")
        t = self.terrain
        if self.underwater:
            # Under water: the seabed rolls on past the reef and slopes gently away into the blue.
            spec = {"radius": [t.half * 1.5, t.half * 6.0], "height": [0.0, 0.0], "style": "plain", "haze": 0.0}
        if not spec:
            return
        r0, r1 = spec.get("radius", [190, 420])
        h0, h1 = spec.get("height", [8, 30])
        col = spec.get("color", (0.6, 0.55, 0.45))
        mountains = spec.get("style") == "mountains"
        segs = 540 if mountains else 180
        ra = t.half * 0.9                                   # inside the terrain square: starts hidden under it
        r0 = max(r0, t.half * 1.35)
        rad = np.concatenate([np.linspace(ra, t.half * 1.42, 18)[:-1], np.linspace(t.half * 1.42, r0, 10)[:-1],
                              np.linspace(r0, r1, 40 if mountains else 10)])
        ang = np.linspace(0, 2 * math.pi, segs + 1)
        A, R = np.meshgrid(ang, rad)
        X, Y = np.cos(A) * R, np.sin(A) * R
        rings = len(rad)

        # Height of the terrain's border in every direction, and the plain each direction settles into.
        ca, sa = np.cos(ang), np.sin(ang)
        k = (t.half - 1.0) / np.maximum(np.abs(ca), np.abs(sa))
        edge_h = np.array([t.height_at(float(x), float(y)) for x, y in zip(ca * k, sa * k)])
        wl = t.water_level
        sea = (edge_h < wl + 0.2) & (not self.underwater)
        win = max(3, segs // 24)                           # smooth over ~15 degrees
        ext = np.concatenate([edge_h[-win:], edge_h, edge_h[:win]])
        plain = np.convolve(ext, np.ones(2 * win + 1) / (2 * win + 1), "same")[win:-win]
        land = ~sea
        if land.any() and not self.underwater:
            plain = np.where(sea, np.minimum(plain, wl - 2.5), np.maximum(plain, wl + 0.6))
        H = float(self.vis.get("terrain_height", 3.0))
        out = np.maximum(np.abs(X), np.abs(Y)) - t.half       # metres outside the terrain square
        inside = out < -0.5
        s_ = np.clip(out / 70.0, 0, 1)
        s_ = s_ * s_ * (3 - 2 * s_)
        roll = fbm(X, Y, 1 / 70.0, 4, 61) * H * 1.3 * s_
        sea_dir = np.broadcast_to(sea[None, :], X.shape)
        roll = np.where(sea_dir, np.minimum(roll, 0.0), roll)
        Z = edge_h[None, :] * (1 - s_) + plain[None, :] * s_ + roll
        if self.underwater:
            Z -= np.clip(out / 160.0, 0, 1) ** 1.5 * 9.0      # the reef flat drops away to deeper sand
        # Under the terrain: follow it, a little lower, so nothing shows through and there is no crack.
        if inside.any():
            Z[inside] = np.array([t.height_at(float(x), float(y)) for x, y in zip(X[inside], Y[inside])]) - 0.6
        Z[~inside & (out < 2.0)] -= 0.15

        # Mountains on top of the plain.
        n = fbm(X, Y, 1 / 90.0, 4, 21) * 0.5 + 0.5
        u = np.clip((R - r0) / (r1 - r0), 0, 1)
        ridge = np.sin(u * math.pi) ** (0.45 if mountains else 0.6)
        if mountains:
            r = np.clip(1.0 - np.abs(fbm(X, Y, 1 / 130.0, 5, 33) * 2.0), 0.0, 1.0)
            mass = 0.5 + 0.5 * np.sin(A * float(spec.get("massifs", 5)) + fbm(X, Y, 1 / 200.0, 2, 7) * 3.0)
            rug = float(spec.get("rugged", 1.0))             # 1 = alpine crests, 0 = old, rounded hills
            soft = np.clip(fbm(X, Y, 1 / 160.0, 3, 51) * 1.4 + 0.45, 0, 1)
            shape = (r ** 1.6) * rug + soft * (1 - rug)
            n = np.clip(shape * (0.35 + 0.8 * mass) + 0.12 * n * rug, 0, 1)
        M = (h0 + (h1 - h0) * np.clip(n, 0, 1)) * ridge * (R > r0)
        Z = Z + M
        pos = np.stack([X, Y, Z], -1).reshape(-1, 3).astype(np.float32)
        tris = []
        for i in range(rings - 1):
            for j in range(segs):
                a, b = i * (segs + 1) + j, (i + 1) * (segs + 1) + j
                # Counter-clockwise seen from above. The old winding faced down, so back-face culling
                # dropped every gentle slope: the land at the foot of the ranges vanished and the sky's
                # pale lower half showed through as a white band (the "floating plateau").
                tris += [(a, b, a + 1), (a + 1, b, b + 1)]
        tris = np.array(tris, np.int64)
        fn = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])
        nrm = np.zeros_like(pos)
        for kk in range(3):
            np.add.at(nrm, tris[:, kk], fn)
        nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
        nrm[nrm[:, 2] < 0] *= -1

        # Colour: the terrain's own ground colours on the plains, rock (and snow) on the ranges, then
        # aerial perspective towards the haze colour with distance.
        grounds = [np.array(c, float) for c in self.vis.get("ground", [col])]
        g = np.clip(fbm(X, Y, 1 / 45.0, 3, 77) * 0.9 + 0.5, 0, 1).reshape(-1, 1)
        g0, g1 = grounds[0][None, :], grounds[min(1, len(grounds) - 1)][None, :]
        ground_c = (g0 * (1 - g) + g1 * g) * (0.82 + 0.25 * n.reshape(-1, 1))
        rock = np.array(col)[None, :] * (0.8 + 0.4 * n.reshape(-1, 1))
        if mountains:
            zt = M.reshape(-1)
            line = float(spec.get("snow_line", 0.45)) * h1
            jitter = fbm(pos[:, 0], pos[:, 1], 1 / 25.0, 3, 5) * h1 * 0.12
            snow = np.clip((zt + jitter - line) / (h1 * 0.12), 0, 1) * np.clip((nrm[:, 2] - 0.3) / 0.25, 0, 1)
            snow_c = np.array(spec.get("snow_color", (0.86, 0.9, 0.96)))[None, :]
            rock = rock * (1 - snow[:, None]) + snow_c * snow[:, None]
        wm = np.clip(M.reshape(-1, 1) / max(h0 * 0.8, 1.0), 0, 1)
        rgb = ground_c * (1 - wm) + rock * wm
        haze = np.array(spec.get("haze_color", self.vis.get("fog_color", (0.78, 0.8, 0.82))))[None, :]
        far = np.clip((R.reshape(-1) - t.half) / (r1 - t.half), 0, 1)[:, None] * float(spec.get("haze", 0.55))
        rgb = rgb * (1 - far) + haze * far
        colors = np.concatenate([np.clip(rgb, 0, 1), np.ones((len(pos), 1))], 1)
        uvs = np.zeros((len(pos), 2), np.float32)
        from .geometry import fast_mesh
        node = fast_mesh("horizon", pos, nrm.astype(np.float32), colors.astype(np.float32), uvs, tris)
        node.reparentTo(self.root)
        rp.no_shadow(node)
        # Far outside the shadow map: sampling it there reads as random black facets.
        node.setShaderInput("shadow_params", Vec4(0.0, 0.0015, 1.0 / 2048, 0.0))
        # Rough, non-metallic land. Without a roughness map the shader read the plains as mirror-smooth,
        # and at grazing angles they reflected the sky as a white band between the terrain and the ranges.
        orm = Texture("horizon-orm")
        orm.setup2dTexture(1, 1, Texture.TUnsignedByte, Texture.FRgb8)
        orm.setRamImage(bytes((0, 245, 255)))           # stored BGR: B = metal 0, G = rough 0.96, R = AO 1
        ts = TextureStage("orm")
        ts.setMode(TextureStage.MSelector)
        node.setTexture(ts, orm, 1)
        node.setShaderInput("normal_strength", 0.0)

    def _lights(self) -> None:
        sun = DirectionalLight("sun")
        c = self.vis.get("sun_color", (1, 0.95, 0.85))
        k = float(self.vis.get("sun_strength", 1.0))
        sun.setColor(Vec4(c[0] * k, c[1] * k, c[2] * k, 1))
        self.sun_np = self.root.attachNewNode(sun)
        self.sun_np.setHpr(*self.vis.get("sun_hpr", (30, -45, 0)))
        amb = AmbientLight("ambient")
        a = self.vis.get("ambient", (0.4, 0.4, 0.45))
        amb.setColor(Vec4(a[0], a[1], a[2], 1))
        self.amb_np = self.root.attachNewNode(amb)
        if self.natural:
            # Light the whole screen scene (terrain, plants *and* animals) with the realistic shader.
            self.parent.setLight(self.sun_np)
            self.parent.setLight(self.amb_np)
            if self.quality == "high":
                rp.setup_shadow_caster(sun, 2048)
                lens = sun.getLens()
                lens.setFilmSize(170, 170)
                lens.setNearFar(-120, 220)
            self.lighting = rp.NaturalLighting(self.parent, self.vis, self.quality, self.underwater)
            self.lighting.apply()
            self._cinematic_lighting()
            return
        self.root.setLight(self.sun_np)
        self.root.setLight(self.amb_np)
        if self.quality == "high":
            sun.setShadowCaster(True, 2048, 2048)
            lens = sun.getLens()
            lens.setFilmSize(170, 170)
            lens.setNearFar(-120, 220)
            self.root.setShaderAuto()
        else:
            self.root.setShaderAuto()

    def _cinematic_lighting(self) -> None:
        """Environment (HDRI-style) light, AgX colour and aerial fog from ``visual.cinematic``."""
        cfg = self.vis.get("cinematic")
        if not cfg:
            return
        from panda3d.core import LVecBase3f, PTA_LVecBase3f
        from . import envlight
        sh = envlight.environment_sh(self.vis)
        p = self.parent
        p.setShaderInput("sh_coef", PTA_LVecBase3f([LVecBase3f(*map(float, c)) for c in sh]))
        p.setShaderInput("ibl_strength", float(cfg.get("environment_strength", 1.0)))
        p.setShaderInput("tone_mode", 1.0 if cfg.get("tone_mapping", "agx") == "agx" else 0.0)
        fog = cfg.get("fog", {})
        sc = fog.get("sun_color", self.vis.get("sun_color", (1, 0.95, 0.85)))
        p.setShaderInput("aerial", Vec4(float(fog.get("sun_glow", 0.0)), float(fog.get("height_falloff", 0.0)),
                                        float(fog.get("base_height", 0.0)), float(cfg.get("punch", 0.0))))
        p.setShaderInput("aerial_sun", Vec3(*sc))
        if "exposure" in cfg:
            p.setShaderInput("exposure", float(cfg["exposure"]))
        self.cinematic = cfg

    def _fog(self) -> None:
        fog = Fog("fog")
        fog.setMode(Fog.MExponential)
        fc = self.vis.get("fog_color", (0.7, 0.75, 0.8))
        fog.setColor(*fc)
        fog.setExpDensity(float(self.vis.get("fog_density", 0.01)))
        self.fog_np = self.root.attachNewNode(fog)
        self.root.setFog(fog)
        self.app.setBackgroundColor(*fc)

    def _water(self) -> None:
        spec = self.eco.water or {}
        wc = self.vis.get("water_color", (0.2, 0.3, 0.35, 0.8))
        lvl = self.terrain.water_level
        cm = CardMaker("water")
        # A sea or an all-water world reaches the horizon; pools and rivers belong to the terrain (beyond it
        # the land continues, see _horizon) - a plane reaching past the edge read as a lake around a plateau.
        far = float((self.vis.get("horizon_hills") or {}).get("radius", [0, 0])[1])
        size = (max(self.terrain.half * 2 + 400, 2 * far + 100) if spec.get("type") in ("coast", "all")
                else self.terrain.half * 2)
        if self.underwater:
            size = max(size, 1800.0)          # the surface overhead must reach far into the fog, never end

        cm.setFrame(-size / 2, size / 2, -size / 2, size / 2)
        if not spec or (spec.get("type") != "all" and self.terrain.water_mask.max() < 0.01):
            return
        water = self.root.attachNewNode(cm.generate())
        water.setP(-90)
        water.setZ(lvl)
        water.setColor(wc[0], wc[1], wc[2], 1)
        water.setTransparency(TransparencyAttrib.MAlpha)
        water.setAlphaScale(wc[3])
        water.setDepthWrite(not self.underwater)
        water.setTwoSided(True)
        rip = _ripple_texture()
        ts1 = TextureStage("ripple1")
        ts1.setMode(TextureStage.MModulate)
        water.setTexture(ts1, rip)
        water.setTexScale(ts1, size / 18, size / 18)
        ts2 = TextureStage("ripple2")
        ts2.setMode(TextureStage.MModulate)
        water.setTexture(ts2, rip)
        water.setTexScale(ts2, size / 11, size / 11)
        water.setBin("transparent", 5)
        rp.no_shadow(water)
        if self.natural:
            water.setShaderAuto()   # keeps its scrolling ripple layers; lit by the same sun
            water.setMaterialOff()  # the scene's PBR default material would wash its colour out
        if self.underwater:
            water.setLightOff()
            water.setColor(0.55, 0.8, 0.9, 1)
            water.setAlphaScale(0.55)
        self.water = water
        self.animated.append(lambda t, w=water: (w.setTexOffset(ts1, t * 0.010, t * 0.006),
                                                 w.setTexOffset(ts2, -t * 0.007, t * 0.009)))
        refl = self.vis.get("water_reflections")
        if self.natural and refl and not self.underwater:
            try:
                from .water_reflect import WaterReflection
                fc = self.vis.get("fog_color", (0.7, 0.75, 0.8))
                self.reflection = WaterReflection(
                    self.app, water, lvl, refl.get("color", (0.30, 0.32, 0.26, 0.97)), rip,
                    Vec4(fc[0], fc[1], fc[2], float(self.vis.get("fog_density", 0.01))),
                    scale=float(refl.get("resolution", 0.5)))
            except Exception as exc:     # reflections are optional
                print(f"[eco-explore] water reflections disabled ({exc})")
                self.reflection = None
        # Ice floes on Arctic open water.
        floes = int(self.vis.get("ice_floes", 0))
        if floes:
            pts = []
            tries = 0
            while len(pts) < floes and tries < 2000:
                tries += 1
                x, y = self.rng.uniform(-self.terrain.half, self.terrain.half, 2)
                if self.terrain.height_at(x, y) < lvl - 0.6:
                    pts.append((x, y, lvl, self.rng.uniform(0, 360), 1.0))
            variants = [veg.ice_floe(self.rng) for _ in range(4)]
            node = veg.instance_mesh("ice", variants, pts, self.rng)
            if node:
                node.reparentTo(self.root)

    def _vegetation(self) -> None:
        scale = 0.6 if self.quality == "low" else 1.0
        sim_half = self.eco.world_size / 2
        for item in self.vis.get("vegetation", []):
            kind = item["type"]
            if kind in self.replaced:
                continue
            builder = veg.BUILDERS.get(kind)
            if builder is None:
                print(f"[eco-explore] unknown vegetation type {kind!r} - skipped")
                continue
            count = int(item.get("count", 50) * scale)
            if kind == "grass":
                variants = [veg.grass(self.rng, dry=True) for _ in range(6)]
            else:
                variants = [builder(self.rng) for _ in range(5 if kind in veg.TALL else 6)]
            # Tall plants keep a clearing in the middle so wildlife stays visible.
            avoid = 14.0 if kind in veg.TALL else 0.0
            inner = self.terrain.half - 6
            land = kind not in ("kelp", "branch_coral", "brain_coral", "fan_coral", "table_coral")
            # Concentrate ~65% of plants in and around the simulated area (where
            # the camera usually is); the rest dresses the distant scenery.
            near = int(count * 0.65)
            pts2 = self.terrain.random_points(near, self.rng, land=land, inner=sim_half + 12, avoid_center=avoid)
            pts2 += self.terrain.random_points(count - near, self.rng, land=land, inner=inner, avoid_center=avoid)
            placements = []
            for x, y in pts2:
                z = self.terrain.height_at(x, y) - 0.05
                s = self.rng.uniform(0.75, 1.25)
                if kind in veg.TALL and abs(x) < sim_half and abs(y) < sim_half:
                    s *= 1.0
                placements.append((x, y, z, self.rng.uniform(0, 360), s))
            node = veg.instance_mesh(kind, variants, placements, self.rng)
            if node is None:
                continue
            node.reparentTo(self.root)
            if self.wind.enabled and veg.SWAY.get(kind):
                from .wind import sway_from_terrain
                prof, stiff = veg.SWAY[kind]
                sway_from_terrain(node, self.terrain, prof, stiff, reference=self.root)
            if kind in ("grass", "fern", "palm", "kelp", "fan_coral", "lichen"):
                node.setTwoSided(True)

    def _rocks(self) -> None:
        n = int(self.vis.get("rocks", 0)) if "rocks" not in self.replaced else 0
        if not n:
            return
        color = (0.42, 0.42, 0.42) if self.eco.id != "savannah" else (0.55, 0.47, 0.38)
        if self.underwater:
            color = (0.45, 0.43, 0.40)
        variants = [veg.rock(self.rng, color) for _ in range(6)]
        pts = self.terrain.random_points(n, self.rng, land=not self.underwater, inner=self.terrain.half - 8)
        placements = [(x, y, self.terrain.height_at(x, y) - 0.2, self.rng.uniform(0, 360), self.rng.uniform(0.6, 1.6))
                      for x, y in pts]
        node = veg.instance_mesh("rocks", variants, placements, self.rng)
        if node:
            node.reparentTo(self.root)

    def _particles(self) -> None:
        cam_parent = self.root
        mult = 0.5 if self.quality == "low" else 1.0
        for i, p in enumerate(self.vis.get("particles", [])):
            try:
                field = ParticleField(cam_parent, p["type"], int(p.get("count", 200) * mult), seed=i + 1)
                self.particles.append(field)
            except KeyError:
                print(f"[eco-explore] unknown particle type {p.get('type')!r}")

    def _light_rays(self) -> None:
        if not self.vis.get("light_rays"):
            return
        w, h = 32, 256
        arr = np.zeros((h, w, 4), np.uint8)
        xs = np.linspace(-1, 1, w)
        ys = np.linspace(0, 1, h)
        a = (1 - np.abs(xs)[None, :]) ** 2 * (ys[:, None] ** 0.8)
        arr[..., :3] = 255
        arr[..., 3] = (a * 255).astype(np.uint8)
        tex = tx.pil_to_texture(Image.fromarray(arr, "RGBA"), "ray", mipmap=True)
        color = (0.75, 0.95, 1.0) if self.underwater else (1.0, 0.95, 0.78)
        self.rays = []
        cfg = (self.cinematic or {}).get("shafts") if not self.underwater else None
        if cfg:
            # Sun shafts that follow the real sun angle: each card hangs from a node whose Z axis points at
            # the sun, and turns around that axis to face the camera.
            from . import envlight
            sd = envlight.sun_direction(self.vis.get("sun_hpr", (30, -45, 0)))
            n_rays = int(cfg.get("count", 16))
            length = float(cfg.get("length", 55))
            strength = float(cfg.get("strength", 0.1))
            color = tuple(cfg.get("color", color))
            for k in range(n_rays):
                x, y = self.rng.uniform(-38, 38, 2)
                gz = self.ground_height(x, y)
                holder = self.root.attachNewNode(f"shaft{k}")
                holder.setPos(x, y, gz - 1.0)
                holder.lookAt(holder.getPos() + Vec3(*sd))   # +Y towards the sun ...
                holder.setP(holder.getP() - 90)               # ... then make +Z point there instead
                cm = CardMaker(f"ray{k}")
                width = self.rng.uniform(3.0, 8.0)
                cm.setFrame(-width / 2, width / 2, 0, length)
                ray = holder.attachNewNode(cm.generate())
                ray.setBillboardAxis()
                ray.setTexture(tex)
                ray.setTransparency(TransparencyAttrib.MAlpha)
                ray.setAttrib(ColorBlendAttrib.make(ColorBlendAttrib.MAdd, ColorBlendAttrib.OIncomingAlpha,
                                                    ColorBlendAttrib.OOne))
                ray.setDepthWrite(False)
                ray.setLightOff()
                ray.setShaderOff()
                ray.setFogOff()
                ray.setBin("fixed", 5)
                rp.no_shadow(ray)
                base_a = self.rng.uniform(0.5, 1.0) * strength
                ray.setColorScale(color[0], color[1], color[2], base_a)
                ph = self.rng.uniform(0, 6.28)
                self.animated.append(lambda t, r=ray, b=base_a, ph=ph, c=color:
                                     r.setColorScale(c[0], c[1], c[2], b * (0.65 + 0.35 * math.sin(t * 0.3 + ph))))
            return
        for k in range(10):
            cm = CardMaker(f"ray{k}")
            width = self.rng.uniform(2.5, 6)
            cm.setFrame(-width / 2, width / 2, 0, 40)
            ray = self.root.attachNewNode(cm.generate())
            x, y = self.rng.uniform(-35, 35, 2)
            ray.setPos(x, y, -6 if not self.underwater else -4)
            ray.setR(self.rng.uniform(-14, 14) + (-18 if not self.underwater else 0))
            ray.setBillboardAxis()
            ray.setTexture(tex)
            ray.setTransparency(TransparencyAttrib.MAlpha)
            ray.setAttrib(ColorBlendAttrib.make(ColorBlendAttrib.MAdd, ColorBlendAttrib.OIncomingAlpha, ColorBlendAttrib.OOne))
            ray.setDepthWrite(False)
            ray.setLightOff()
            ray.setShaderOff()
            ray.setBin("fixed", 5)
            rp.no_shadow(ray)
            base_a = self.rng.uniform(0.05, 0.12)
            ray.setColorScale(color[0], color[1], color[2], base_a)
            ph = self.rng.uniform(0, 6.28)
            self.animated.append(lambda t, r=ray, b=base_a, ph=ph, c=color:
                                 r.setColorScale(c[0], c[1], c[2], b * (0.6 + 0.4 * math.sin(t * 0.4 + ph))))

    def _caustics(self) -> None:
        tex = _caustics_texture()
        if self.natural and self.lighting is not None:
            scale = 1 / 9.0
            targets = [self.ground]
            if getattr(self, "scans", None) is not None:
                targets.append(self.scans.root)          # corals and rocks catch the light too
            for g in targets:
                self.lighting.set_caustics(g, tex, scale)
                self.animated.append(lambda t, g=g: rp.NaturalLighting.animate_caustics(g, t, scale))
            return
        ts = TextureStage("caustics")
        ts.setMode(TextureStage.MAdd)
        self.ground.setTexGen(ts, TexGenAttrib.MWorldPosition)
        self.ground.setTexture(ts, tex)
        self.ground.setTexScale(ts, 1 / 9.0, 1 / 9.0)
        self.ground.setColorScale(1, 1, 1, 1)
        self.animated.append(lambda t, g=self.ground: g.setTexOffset(ts, math.sin(t * 0.15) * 0.4, t * 0.02))

    # ---------------------------------------------------------------- update
    def update(self, dt: float, cam_pos) -> None:
        self.t += dt
        if self.wind.enabled:
            self.wind.update(self.t)
        if self.lighting is not None and getattr(self, "cinematic", None):
            self.parent.setShaderInput("cam_pos", Vec3(*cam_pos))
        if self.reflection is not None:
            self.reflection.update(dt)
        for fn in self.animated:
            fn(self.t)
        for p in self.particles:
            p.update(dt, cam_pos)

    def _build_perches(self) -> None:
        """Index the branch tops of the generated trees, so tree-dwelling animals stand on real branches."""
        self.perches = None
        self.perch_index = None
        chunks = getattr(self.scans, "perches", None) if self.scans is not None else None
        if not chunks:
            return
        p = np.concatenate([c for c in chunks if len(c)], axis=0) if any(len(c) for c in chunks) else None
        if p is None or len(p) < 10:
            return
        from scipy.spatial import cKDTree
        self.perches = p
        self.perch_index = cKDTree(p[:, :2])

    def ground_height(self, x: float, y: float) -> float:
        return self.terrain.height_at(x, y)

    def destroy(self) -> None:
        if self.reflection is not None:
            self.reflection.destroy()
            self.reflection = None
        self.root.clearLight()
        self.root.clearFog()
        if self.natural:
            self.parent.clearLight(self.sun_np)
            self.parent.clearLight(self.amb_np)
            if self.lighting is not None:
                self.lighting.clear()
        self.root.removeNode()
        # Other objects still hold this Biome for a while (the camera's ground function, queued build
        # steps, callbacks), and a NodePath kept in an attribute keeps its whole subtree's geometry and
        # textures alive. Let go of everything except what those callers need (the height field).
        scans = getattr(self, "scans", None)
        if scans is not None:
            vars(scans).clear()
        keep = {"terrain", "eco", "vis", "app", "parent", "water_level", "t"}
        for name in list(vars(self)):
            if name not in keep:
                setattr(self, name, None)
        release_world_memory()


def release_world_memory() -> None:
    """Free what the world that was just left still holds: asset templates, generated tree textures and
    every model and texture no longer used by anything. Without this each visited world stayed in memory
    (about a gigabyte each), and touring all four could exhaust a laptop."""
    import gc
    from panda3d.core import ModelPool, RenderState, TexturePool, TransformState
    from . import scan_assets, trees
    for tpl in scan_assets._cache.values():
        try:
            tpl.removeNode()
        except Exception:                                  # noqa: BLE001 - already gone
            pass
    scan_assets._cache.clear()
    trees._TEX_CACHE.clear()
    gc.collect()
    ModelPool.garbageCollect()
    TexturePool.garbageCollect()
    RenderState.garbageCollect()
    TransformState.garbageCollect()
    try:                                                   # hand freed memory back to the OS (Linux/glibc)
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
