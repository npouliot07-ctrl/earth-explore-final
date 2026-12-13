"""Procedural materials for the environment generator (Blender node graphs, object-space).

Each recipe returns a material whose look is driven by 3D noise in the object's own coordinates, so it
needs no UVs and has no seams; ``core.bake_maps`` then bakes it onto the game mesh's UVs.

Recipes:

* ``granite``  - Arctic / Canadian-Shield granite and gneiss: grey with feldspar flecks, weathering
  stains, jointing cracks, orange (Xanthoria) and pale-green (map) lichens, optional snow settling on
  upward faces (``snow`` = how much).
* ``sandstone`` / ``kopje_granite`` - warm savannah rock with iron staining and dust.
* ``mossy_rock`` - rainforest rock under moss and dark wet streaks.
* ``ice``      - blue glacial / sea ice with internal fractures, bubbles and a snow dusting.
* ``snow``     - wind-packed snow with blue shadows in hollows.
* ``reef_rock`` - pale limestone reef rock with encrusting coralline algae (pink/purple) and turf.
* ``termite``  - termite-mound clay: ochre/red laterite with crumbly vertical runnels.
"""

from __future__ import annotations

import bpy


class G:
    """Tiny helper for building node graphs."""

    def __init__(self, name: str):
        self.mat = bpy.data.materials.new(name)
        self.mat.use_nodes = True
        self.nt = self.mat.node_tree
        self.nt.nodes.clear()
        self.out = self.node("ShaderNodeOutputMaterial")
        self.bsdf = self.node("ShaderNodeBsdfPrincipled")
        self.link(self.bsdf.outputs["BSDF"], self.out.inputs["Surface"])
        tc = self.node("ShaderNodeTexCoord")
        self.obj = tc.outputs["Object"]
        geo = self.node("ShaderNodeNewGeometry")
        self.normal = geo.outputs["Normal"]
        self.pointiness = geo.outputs["Pointiness"]

    def node(self, kind: str, **props):
        n = self.nt.nodes.new(kind)
        for k, v in props.items():
            if k in n.inputs:
                n.inputs[k].default_value = v
            else:
                setattr(n, k, v)
        return n

    def link(self, a, b):
        self.nt.links.new(a, b)

    def noise(self, scale, detail=6.0, rough=0.55, distortion=0.0, vec=None, dims="3D", w=0.0):
        n = self.node("ShaderNodeTexNoise", noise_dimensions=dims)
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = rough
        n.inputs["Distortion"].default_value = distortion
        if dims == "4D":
            n.inputs["W"].default_value = w
        self.link(vec or self.obj, n.inputs["Vector"])
        return n.outputs["Fac"]

    def voronoi(self, scale, feature="F1", out="Distance", vec=None, randomness=1.0):
        n = self.node("ShaderNodeTexVoronoi", feature=feature)
        n.inputs["Scale"].default_value = scale
        n.inputs["Randomness"].default_value = randomness
        self.link(vec or self.obj, n.inputs["Vector"])
        return n.outputs[out]

    def ramp(self, fac, stops):
        """stops: list of (position, (r, g, b)) - returns Color output."""
        r = self.node("ShaderNodeValToRGB")
        cr = r.color_ramp
        cr.elements[0].position, cr.elements[0].color = stops[0][0], (*stops[0][1], 1)
        cr.elements[1].position, cr.elements[1].color = stops[-1][0], (*stops[-1][1], 1)
        for pos, col in stops[1:-1]:
            e = cr.elements.new(pos)
            e.color = (*col, 1)
        self.link(fac, r.inputs["Fac"])
        return r.outputs["Color"]

    def mapr(self, val, a, b, lo=0.0, hi=1.0):
        """Smoothstep from [a, b] to [lo, hi]."""
        m = self.node("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP", clamp=True)
        m.inputs["From Min"].default_value = a
        m.inputs["From Max"].default_value = b
        m.inputs["To Min"].default_value = lo
        m.inputs["To Max"].default_value = hi
        self.link(val, m.inputs["Value"])
        return m.outputs["Result"]

    def math(self, op, a, b=None, clamp=False):
        m = self.node("ShaderNodeMath", operation=op, use_clamp=clamp)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                m.inputs[i].default_value = v
            else:
                self.link(v, m.inputs[i])
        return m.outputs[0]

    def mix(self, fac, a, b, blend="MIX"):
        m = self.node("ShaderNodeMix", data_type="RGBA", blend_type=blend, clamp_result=True)
        for i, (sock, v) in enumerate(((m.inputs[0], fac), (m.inputs[6], a), (m.inputs[7], b))):
            if isinstance(v, (int, float)):
                sock.default_value = v if i == 0 else (v, v, v, 1)
            elif isinstance(v, tuple):
                sock.default_value = (*v, 1) if len(v) == 3 else v
            else:
                self.link(v, sock)
        return m.outputs[2]

    def sep_z(self, vec):
        s = self.node("ShaderNodeSeparateXYZ")
        self.link(vec, s.inputs[0])
        return s.outputs["Z"]

    def bump(self, height, strength=0.4, distance=0.05):
        b = self.node("ShaderNodeBump")
        b.inputs["Strength"].default_value = strength
        b.inputs["Distance"].default_value = distance
        self.link(height, b.inputs["Height"])
        self.link(b.outputs["Normal"], self.bsdf.inputs["Normal"])

    def finish(self, colour, rough):
        self.link(colour, self.bsdf.inputs["Base Color"])
        if isinstance(rough, (int, float)):
            self.bsdf.inputs["Roughness"].default_value = rough
        else:
            self.link(rough, self.bsdf.inputs["Roughness"])
        return self.mat


def _snow_layer(g: G, colour, rough, amount: float, scale: float = 1.0, up_bias: float = 0.0):
    """Snow settles where faces point up; noise breaks its edge; wind scours the steep sides."""
    nz = g.sep_z(g.normal)
    edge = g.noise(1.4 / scale, detail=4, rough=0.6)
    lift = g.math("ADD", nz, g.math("MULTIPLY", g.math("SUBTRACT", edge, 0.5), 0.55))
    t0 = 0.72 - amount * 0.5 - up_bias
    mask = g.mapr(lift, t0, t0 + 0.12)
    sparkle = g.noise(60.0 / scale, detail=2, rough=0.4)
    snow_col = g.ramp(g.math("ADD", g.math("MULTIPLY", nz, 0.6), g.math("MULTIPLY", sparkle, 0.25)),
                      [(0.25, (0.70, 0.76, 0.86)), (0.6, (0.88, 0.91, 0.96)), (0.95, (0.96, 0.97, 0.99))])
    colour = g.mix(mask, colour, snow_col)
    rough = g.mix(mask, rough, 0.55) if not isinstance(rough, (int, float)) else g.mix(mask, (rough,) * 3, (0.55,) * 3)
    return colour, rough, mask


def granite(name="granite", snow: float = 0.0, lichen: float = 1.0, scale: float = 1.0, tint=(1.0, 1.0, 1.0)):
    g = G(name)
    big = g.noise(0.35 / scale, detail=3)
    grain = g.noise(9.0 / scale, detail=8, rough=0.6)
    base = g.ramp(grain, [(0.3, (0.085 * tint[0], 0.085 * tint[1], 0.09 * tint[2])),
                          (0.55, (0.17 * tint[0], 0.165 * tint[1], 0.165 * tint[2])),
                          (0.75, (0.27 * tint[0], 0.26 * tint[1], 0.25 * tint[2]))])
    warm = g.ramp(big, [(0.35, (0.85, 0.88, 0.95)), (0.7, (1.08, 1.0, 0.9))])
    colour = g.mix(1.0, base, warm, "MULTIPLY")
    fleck = g.mapr(g.voronoi(55.0 / scale, out="Distance"), 0.0, 0.12, 1.0, 0.0)          # feldspar flecks
    colour = g.mix(g.math("MULTIPLY", fleck, 0.35), colour, (0.55, 0.50, 0.46))
    crack = g.mapr(g.voronoi(1.1 / scale, "DISTANCE_TO_EDGE", "Distance"), 0.0, 0.018, 1.0, 0.0)
    crack = g.math("MULTIPLY", crack, g.mapr(g.noise(0.9 / scale, detail=2), 0.42, 0.58))   # joints come and go
    colour = g.mix(g.math("MULTIPLY", crack, 0.75), colour, (0.04, 0.04, 0.045))
    stain = g.noise(2.2 / scale, detail=5, distortion=1.2)
    colour = g.mix(g.mapr(stain, 0.55, 0.75, 0.0, 0.35), colour, (0.16, 0.13, 0.10))     # water streaks
    rough = g.mix(crack, (0.82,) * 3, (0.95,) * 3)
    if lichen > 0:
        nz = g.sep_z(g.normal)
        l1 = g.mapr(g.noise(5.0 / scale, detail=6, rough=0.7), 0.68 - 0.05 * lichen, 0.71 - 0.05 * lichen)
        l1 = g.math("MULTIPLY", l1, g.mapr(nz, -0.2, 0.4))
        colour = g.mix(g.math("MULTIPLY", l1, 0.85), colour,
                       g.ramp(g.noise(30 / scale), [(0.3, (0.45, 0.16, 0.03)), (0.7, (0.62, 0.30, 0.06))]))
        l2 = g.mapr(g.noise(3.3 / scale, detail=6, rough=0.65, vec=None), 0.64 - 0.04 * lichen, 0.67 - 0.04 * lichen)
        colour = g.mix(g.math("MULTIPLY", l2, 0.75), colour,
                       g.ramp(g.noise(24 / scale), [(0.3, (0.30, 0.34, 0.20)), (0.7, (0.44, 0.48, 0.32))]))
    if snow > 0:
        colour, rough, _ = _snow_layer(g, colour, rough, snow, scale)
    g.bump(g.math("ADD", g.math("MULTIPLY", grain, 0.6), g.math("MULTIPLY", crack, -0.8)), 0.35, 0.02 * scale)
    return g.finish(colour, rough)


def ice(name="ice", snow: float = 0.4, scale: float = 1.0):
    g = G(name)
    depth = g.noise(0.9 / scale, detail=5, distortion=0.6)
    colour = g.ramp(depth, [(0.25, (0.16, 0.42, 0.58)), (0.5, (0.36, 0.64, 0.78)), (0.8, (0.70, 0.86, 0.93))])
    frac = g.mapr(g.voronoi(1.3 / scale, "DISTANCE_TO_EDGE", "Distance"), 0.0, 0.02, 1.0, 0.0)
    frac = g.math("MULTIPLY", frac, g.mapr(g.noise(1.1 / scale, detail=2), 0.45, 0.6))
    colour = g.mix(g.math("MULTIPLY", frac, 0.45), colour, (0.88, 0.95, 1.0))                # internal fractures
    bubbles = g.mapr(g.voronoi(40.0 / scale, out="Distance"), 0.0, 0.06, 1.0, 0.0)
    colour = g.mix(g.math("MULTIPLY", bubbles, 0.25), colour, (0.92, 0.97, 1.0))
    rough = g.ramp(g.noise(6.0 / scale, detail=4), [(0.3, (0.08,) * 3), (0.8, (0.32,) * 3)])
    colour, rough, _ = _snow_layer(g, colour, rough, snow, scale, up_bias=0.05)
    g.bump(g.math("ADD", depth, g.math("MULTIPLY", frac, 0.4)), 0.25, 0.03 * scale)
    return g.finish(colour, rough)


def snow(name="snow", scale: float = 1.0, dirty: float = 0.0):
    g = G(name)
    ripples = g.noise(2.5 / scale, detail=3, distortion=2.0)
    nz = g.sep_z(g.normal)
    shade = g.math("ADD", g.math("MULTIPLY", nz, 0.5), g.math("MULTIPLY", ripples, 0.3))
    colour = g.ramp(shade, [(0.2, (0.66, 0.74, 0.86)), (0.55, (0.86, 0.90, 0.96)), (0.9, (0.97, 0.98, 1.0))])
    if dirty > 0:
        colour = g.mix(g.mapr(g.noise(1.2 / scale, detail=5), 0.6, 0.8, 0, dirty), colour, (0.55, 0.52, 0.48))
    g.bump(ripples, 0.3, 0.02 * scale)
    return g.finish(colour, 0.6)


def warm_rock(name="sandstone", style: str = "sandstone", scale: float = 1.0, dust: float = 0.5, lichen: float = 0.3):
    """Savannah rock: layered sandstone, or rounded granite of a kopje with iron staining."""
    g = G(name)
    if style == "sandstone":
        z = g.sep_z(g.obj)
        layers = g.noise(0.8 / scale, detail=2)
        strata = g.math("SINE", g.math("ADD", g.math("MULTIPLY", z, 9.0 / scale), g.math("MULTIPLY", layers, 4.0)))
        colour = g.ramp(g.math("ADD", g.math("MULTIPLY", strata, 0.25), 0.5),
                        [(0.2, (0.48, 0.30, 0.18)), (0.5, (0.66, 0.46, 0.30)), (0.85, (0.78, 0.62, 0.44))])
    else:
        grain = g.noise(8.0 / scale, detail=8, rough=0.6)
        colour = g.ramp(grain, [(0.3, (0.15, 0.12, 0.10)), (0.6, (0.25, 0.21, 0.18)), (0.8, (0.35, 0.30, 0.26))])
        iron = g.noise(1.5 / scale, detail=5, distortion=1.5)
        colour = g.mix(g.mapr(iron, 0.55, 0.75, 0, 0.55), colour, (0.48, 0.24, 0.12))
    crack = g.mapr(g.voronoi(1.2 / scale, "DISTANCE_TO_EDGE", "Distance"), 0.0, 0.015, 1.0, 0.0)
    crack = g.math("MULTIPLY", crack, g.mapr(g.noise(0.9 / scale, detail=2), 0.45, 0.6))
    colour = g.mix(g.math("MULTIPLY", crack, 0.7), colour, (0.05, 0.035, 0.025))
    if lichen > 0:
        l1 = g.mapr(g.noise(4.5 / scale, detail=6, rough=0.7), 0.66 - 0.06 * lichen, 0.7 - 0.06 * lichen)
        colour = g.mix(g.math("MULTIPLY", l1, 0.7), colour, (0.40, 0.38, 0.22))
    if dust > 0:
        nz = g.sep_z(g.normal)
        dmask = g.mapr(g.math("ADD", nz, g.math("MULTIPLY", g.noise(2.0 / scale), 0.4)), 0.55, 0.95, 0, dust)
        colour = g.mix(dmask, colour, (0.42, 0.30, 0.18))
    rough = g.mix(crack, (0.86,) * 3, (0.97,) * 3)
    g.bump(g.math("ADD", g.noise(14.0 / scale, detail=6), g.math("MULTIPLY", crack, -0.6)), 0.35, 0.02 * scale)
    return g.finish(colour, rough)


def mossy_rock(name="mossy_rock", scale: float = 1.0, moss: float = 0.7):
    g = G(name)
    grain = g.noise(7.0 / scale, detail=8, rough=0.6)
    colour = g.ramp(grain, [(0.3, (0.15, 0.15, 0.14)), (0.7, (0.32, 0.31, 0.28))])
    wet = g.noise(1.0 / scale, detail=4, distortion=1.0)
    colour = g.mix(g.mapr(wet, 0.5, 0.7, 0, 0.6), colour, (0.06, 0.06, 0.05))
    nz = g.sep_z(g.normal)
    mm = g.mapr(g.math("ADD", nz, g.math("MULTIPLY", g.noise(2.5 / scale, detail=6), 0.8)), 0.65 - moss * 0.5,
                0.8 - moss * 0.5)
    moss_col = g.ramp(g.noise(25.0 / scale, detail=4), [(0.3, (0.04, 0.085, 0.018)), (0.7, (0.11, 0.17, 0.04))])
    colour = g.mix(mm, colour, moss_col)
    rough = g.mix(mm, (0.6,) * 3, (0.95,) * 3)
    g.bump(g.math("ADD", grain, g.math("MULTIPLY", mm, 0.8)), 0.45, 0.02 * scale)
    return g.finish(colour, rough)


def reef_rock(name="reef_rock", scale: float = 1.0):
    g = G(name)
    pores = g.mapr(g.voronoi(30.0 / scale, out="Distance"), 0.0, 0.18, 0.0, 1.0)
    base = g.ramp(g.noise(5.0 / scale, detail=8), [(0.3, (0.52, 0.48, 0.40)), (0.7, (0.70, 0.66, 0.56))])
    colour = g.mix(g.math("SUBTRACT", 1.0, pores), base, (0.30, 0.27, 0.22))
    coralline = g.mapr(g.noise(3.0 / scale, detail=6, rough=0.7), 0.5, 0.58)
    colour = g.mix(g.math("MULTIPLY", coralline, 0.85), colour,
                   g.ramp(g.noise(12 / scale), [(0.3, (0.62, 0.32, 0.45)), (0.7, (0.75, 0.45, 0.62))]))
    turf = g.mapr(g.math("ADD", g.sep_z(g.normal), g.math("MULTIPLY", g.noise(2.0 / scale), 0.6)), 0.7, 0.95)
    colour = g.mix(g.math("MULTIPLY", turf, 0.7), colour, (0.30, 0.36, 0.16))
    g.bump(g.math("ADD", pores, g.noise(10.0 / scale)), 0.5, 0.02 * scale)
    return g.finish(colour, 0.9)


def termite(name="termite", scale: float = 1.0):
    g = G(name)
    z = g.sep_z(g.obj)
    runnels = g.noise(4.0 / scale, detail=6, distortion=2.0,
                      vec=None)
    tone = g.ramp(g.math("ADD", g.math("MULTIPLY", z, 0.15 / scale), g.math("MULTIPLY", runnels, 0.6)),
                  [(0.2, (0.42, 0.22, 0.12)), (0.5, (0.58, 0.34, 0.18)), (0.85, (0.72, 0.50, 0.30))])
    crumbs = g.mapr(g.voronoi(45.0 / scale, out="Distance"), 0.0, 0.1, 1.0, 0.0)
    colour = g.mix(g.math("MULTIPLY", crumbs, 0.3), tone, (0.30, 0.16, 0.09))
    g.bump(g.math("ADD", runnels, g.math("MULTIPLY", crumbs, 0.5)), 0.6, 0.03 * scale)
    return g.finish(colour, 0.95)


TUNDRA_PALETTES = {
    # leaves dark -> light, accent (berries / flowers), accent amount
    "crowberry": ([(0.10, 0.14, 0.05), (0.22, 0.28, 0.10), (0.38, 0.40, 0.16)], (0.05, 0.04, 0.06), 0.12),
    "dwarf_birch": ([(0.30, 0.07, 0.03), (0.58, 0.20, 0.06), (0.78, 0.42, 0.12)], (0.30, 0.25, 0.10), 0.10),
    "moss_campion": ([(0.12, 0.20, 0.05), (0.25, 0.36, 0.10), (0.40, 0.50, 0.18)], (0.82, 0.38, 0.62), 0.22),
    "bearberry": ([(0.20, 0.10, 0.05), (0.42, 0.18, 0.08), (0.55, 0.40, 0.14)], (0.62, 0.05, 0.04), 0.10),
}


def tundra_mat(name="tundra_mat", palette: str = "crowberry", scale: float = 1.0):
    """Leafy surface of a low tundra shrub mat: tiny leaf cells, shadowed gaps, berries or flowers."""
    leaves, accent, amount = TUNDRA_PALETTES[palette][0], TUNDRA_PALETTES[palette][1], TUNDRA_PALETTES[palette][2]
    g = G(name)
    cells = g.voronoi(70.0 / scale, out="Distance")
    gaps = g.voronoi(70.0 / scale, "DISTANCE_TO_EDGE", "Distance")
    tone = g.noise(4.0 / scale, detail=4)
    colour = g.ramp(g.math("ADD", g.math("MULTIPLY", tone, 0.7), g.math("MULTIPLY", cells, 0.5)),
                    [(0.2, leaves[0]), (0.5, leaves[1]), (0.85, leaves[2])])
    colour = g.mix(g.mapr(gaps, 0.0, 0.06, 0.8, 0.0), colour, (0.03, 0.03, 0.02))
    dots = g.mapr(g.voronoi(26.0 / scale, out="Distance"), 0.0, 0.09, 1.0, 0.0)
    sel = g.mapr(g.noise(9.0 / scale, detail=2), 0.62 - amount * 0.4, 0.66 - amount * 0.4)
    colour = g.mix(g.math("MULTIPLY", dots, sel), colour, accent)
    g.bump(g.math("ADD", g.math("MULTIPLY", gaps, 4.0), tone), 0.6, 0.01 * scale)
    return g.finish(colour, 0.85)


def coral(name="coral", style: str = "brain", palette=None, scale: float = 1.0):
    """Living coral surfaces. The skeleton's grooves and pits come from the sculpt (baked into the normal
    map and darkened by baked AO); the material adds tissue colour, polyp texture and pale growing edges.

    styles: ``brain`` (Diploria / Platygyra: tan ridges, green-brown valleys), ``porites`` (knobbly
    boulder coral, mustard to purple), ``acropora`` (table coral: pale tissue, fine radial branchlets,
    blue-violet growing tips), ``leather`` (Sarcophyton: smooth cream cap, fuzz of extended polyps)."""
    pal = palette or {
        "brain": [(0.10, 0.14, 0.05), (0.26, 0.28, 0.10), (0.44, 0.40, 0.18)],
        "porites": [(0.20, 0.13, 0.04), (0.36, 0.27, 0.08), (0.52, 0.42, 0.16)],
        "acropora": [(0.18, 0.16, 0.10), (0.34, 0.28, 0.18), (0.50, 0.44, 0.32)],
        "leather": [(0.26, 0.24, 0.12), (0.42, 0.40, 0.22), (0.58, 0.54, 0.34)],
    }[style]
    g = G(name)
    tone = g.noise(1.2 / scale, detail=4)
    fine = g.noise(18.0 / scale, detail=5, rough=0.6)
    colour = g.ramp(g.math("ADD", g.math("MULTIPLY", tone, 0.6), g.math("MULTIPLY", fine, 0.5)),
                    [(0.25, pal[0]), (0.55, pal[1]), (0.85, pal[2])])
    # Higher, more exposed parts are paler (Geometry "Pointiness" = convex).
    convex = g.mapr(g.pointiness, 0.48, 0.56)
    colour = g.mix(g.math("MULTIPLY", convex, 0.3), colour, pal[2])
    polyps = g.mapr(g.voronoi((60.0 if style != "leather" else 140.0) / scale, out="Distance"), 0.0, 0.25, 1.0, 0.0)
    colour = g.mix(g.math("MULTIPLY", polyps, 0.25), colour, (0.08, 0.07, 0.05))
    if style == "acropora":
        tips = g.mapr(g.noise(3.0 / scale, detail=3), 0.55, 0.7)
        colour = g.mix(g.math("MULTIPLY", tips, 0.35), colour, (0.26, 0.30, 0.52))
    if style == "brain":
        concave = g.mapr(g.pointiness, 0.5, 0.42)
        colour = g.mix(g.math("MULTIPLY", concave, 0.7), colour, (0.10, 0.16, 0.07))
    g.bump(g.math("ADD", g.math("MULTIPLY", polyps, 0.6), fine), 0.35, 0.004 * scale)
    return g.finish(colour, 0.6)


def seabed_rock(name="bommie", scale: float = 1.0):
    """Reef bommie / dead-coral rock: pale limestone, pink coralline crusts, turf algae on top,
    scattered encrusting sponges (orange, purple)."""
    g = G(name)
    pores = g.mapr(g.voronoi(24.0 / scale, out="Distance"), 0.0, 0.2, 0.0, 1.0)
    base = g.ramp(g.noise(4.0 / scale, detail=8), [(0.3, (0.16, 0.15, 0.12)), (0.7, (0.30, 0.28, 0.23))])
    colour = g.mix(g.math("SUBTRACT", 1.0, pores), base, (0.16, 0.14, 0.11))
    coralline = g.mapr(g.noise(2.2 / scale, detail=6, rough=0.7), 0.58, 0.63)
    colour = g.mix(g.math("MULTIPLY", coralline, 0.8), colour,
                   g.ramp(g.noise(10 / scale), [(0.3, (0.36, 0.12, 0.20)), (0.7, (0.48, 0.20, 0.32))]))
    nz = g.sep_z(g.normal)
    turf = g.mapr(g.math("ADD", nz, g.math("MULTIPLY", g.noise(1.6 / scale), 0.7)), 0.6, 0.95)
    colour = g.mix(g.math("MULTIPLY", turf, 0.8), colour,
                   g.ramp(g.noise(20 / scale), [(0.3, (0.08, 0.10, 0.03)), (0.7, (0.18, 0.20, 0.06))]))
    sponge = g.mapr(g.noise(1.3 / scale, detail=3, distortion=0.8), 0.7, 0.73)
    colour = g.mix(g.math("MULTIPLY", sponge, 0.9), colour,
                   g.ramp(g.noise(0.7 / scale), [(0.4, (0.70, 0.28, 0.06)), (0.6, (0.38, 0.14, 0.44))]))
    g.bump(g.math("ADD", pores, g.noise(9.0 / scale)), 0.5, 0.02 * scale)
    return g.finish(colour, 0.9)


def _stretched(g: G, z_scale: float):
    """Object coordinates squashed along Z, so noise forms vertical streaks (bark furrows, ice runnels)."""
    m = g.node("ShaderNodeMapping")
    m.inputs["Scale"].default_value = (1.0, 1.0, z_scale)
    g.link(g.obj, m.inputs["Vector"])
    return m.outputs["Vector"]


def bark(name="bark", style: str = "rainforest", moss: float = 0.6, scale: float = 1.0):
    """Tree bark and dead wood. ``rainforest``: grey-brown furrowed bark with pale lichen blotches and moss
    creeping up from the ground and over the tops of roots; ``dead``: sun-bleached, cracked grey wood
    (fallen savannah branches); ``log``: dark rotting wood under thick moss."""
    g = G(name)
    v = _stretched(g, 0.12)
    furrow = g.noise(9.0 / scale, detail=5, rough=0.6, vec=v)
    fine = g.noise(40.0 / scale, detail=4, vec=v)
    pal = {"rainforest": [(0.07, 0.055, 0.04), (0.17, 0.14, 0.11), (0.30, 0.27, 0.22)],
           "dead": [(0.16, 0.13, 0.10), (0.34, 0.30, 0.25), (0.52, 0.48, 0.42)],
           "log": [(0.03, 0.022, 0.015), (0.09, 0.065, 0.04), (0.17, 0.13, 0.09)]}[style]
    colour = g.ramp(g.math("ADD", g.math("MULTIPLY", furrow, 0.8), g.math("MULTIPLY", fine, 0.3)),
                    [(0.3, pal[0]), (0.55, pal[1]), (0.8, pal[2])])
    rough = 0.9
    if style != "dead":
        lichen = g.mapr(g.noise(2.2 / scale, detail=5, rough=0.7), 0.6, 0.64)
        colour = g.mix(g.math("MULTIPLY", lichen, 0.55), colour, (0.42, 0.46, 0.38))
    if moss > 0:
        nz = g.sep_z(g.normal)
        z = g.sep_z(g.obj)
        low = g.mapr(z, 0.3 * scale, 4.0 * scale, 1.0, 0.0) if style == "rainforest" else 0.6
        edge = g.noise(3.0 / scale, detail=6, rough=0.65)
        amount = g.math("ADD", g.math("MULTIPLY", nz, 0.7), g.math("MULTIPLY", edge, 0.9))
        if style == "rainforest":
            amount = g.math("ADD", amount, g.math("MULTIPLY", low, 0.55))
        mm = g.mapr(amount, 1.25 - moss * 0.7, 1.4 - moss * 0.7)
        moss_col = g.ramp(g.noise(30.0 / scale, detail=4), [(0.3, (0.035, 0.075, 0.015)), (0.7, (0.10, 0.16, 0.035))])
        colour = g.mix(mm, colour, moss_col)
    else:
        crack = g.mapr(g.voronoi(14.0 / scale, "DISTANCE_TO_EDGE", "Distance", vec=v), 0.0, 0.04, 1.0, 0.0)
        colour = g.mix(g.math("MULTIPLY", crack, 0.6), colour, (0.06, 0.05, 0.04))
    g.bump(g.math("ADD", furrow, g.math("MULTIPLY", fine, 0.3)), 0.6, 0.03 * scale)
    return g.finish(colour, rough)


def berg_ice(name="berg", scale: float = 1.0, snow: float = 0.5):
    """Glacier / iceberg ice: dense blue-white ice with darker blue bands and melt runnels down the faces,
    deep blue in crevasses, snow on the top surfaces."""
    g = G(name)
    v = _stretched(g, 0.2)
    band = g.noise(0.5 / scale, detail=3, distortion=0.8)
    runnel = g.noise(3.0 / scale, detail=5, vec=v)
    colour = g.ramp(g.math("ADD", g.math("MULTIPLY", band, 0.7), g.math("MULTIPLY", runnel, 0.4)),
                    [(0.3, (0.22, 0.48, 0.62)), (0.55, (0.52, 0.74, 0.84)), (0.85, (0.82, 0.92, 0.96))])
    concave = g.mapr(g.pointiness, 0.5, 0.40)
    colour = g.mix(g.math("MULTIPLY", concave, 0.8), colour, (0.05, 0.30, 0.50))
    rough = g.ramp(runnel, [(0.3, (0.12,) * 3), (0.8, (0.35,) * 3)])
    colour, rough, _ = _snow_layer(g, colour, rough, snow, scale, up_bias=0.1)
    g.bump(g.math("ADD", runnel, band), 0.3, 0.05 * scale)
    return g.finish(colour, rough)


def starfish_skin(name="starfish", scale: float = 0.2):
    """Sea-star skin: orange-red with paler raised tubercles."""
    g = G(name)
    bumps = g.mapr(g.voronoi(30.0 / scale, out="Distance"), 0.0, 0.25, 1.0, 0.0)
    base = g.ramp(g.noise(3.0 / scale, detail=4), [(0.3, (0.42, 0.08, 0.03)), (0.7, (0.62, 0.18, 0.05))])
    colour = g.mix(g.math("MULTIPLY", bumps, 0.7), base, (0.80, 0.52, 0.30))
    g.bump(bumps, 0.6, 0.004)
    return g.finish(colour, 0.7)
