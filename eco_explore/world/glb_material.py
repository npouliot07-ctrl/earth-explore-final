"""Make glTF/GLB assets render correctly in EARTH EXPLORE's (non-PBR) pipeline.

Classic renderer (Panda3D auto-shader) - two problems found in the 3D animal benchmark:

1. **Colour space.** panda3d-gltf marks base-colour textures as sRGB. The GPU
   then converts them to linear light when sampling, but the application's
   framebuffer is not sRGB, so the result is shown far too dark (a brown bear
   rendered almost black). The textures are reset to plain RGB(A).
2. **Metallic default.** Generated assets (Hunyuan3D) omit ``metallicFactor``,
   which glTF defines as 1.0 - fully metallic - so Panda's auto-shader drops
   the diffuse term. Fur is not metal: a matte, low-gloss material replaces it.

Colour and normal maps are kept.
"""

from __future__ import annotations

from panda3d.core import Material, NodePath, Texture

SRGB_FORMATS = {Texture.F_srgb: Texture.F_rgb, Texture.F_srgb_alpha: Texture.F_rgba,
                Texture.F_sluminance: Texture.F_luminance, Texture.F_sluminance_alpha: Texture.F_luminance_alpha}


def adapt_glb_for_app(model: NodePath, organic: bool = True) -> dict:
    """Prepare a loaded GLB for whichever renderer is active (see render_pipeline)."""
    from . import render_pipeline as rp
    if rp.ACTIVE == "natural":
        # The realistic shader handles sRGB textures and PBR maps properly; only fix the
        # metallic default and enable normal maps / leaf cut-outs.
        return {"renderer": "natural", **rp.mark_photo_asset(model, organic=organic)}
    return _classic_fix(model)


def _classic_fix(model: NodePath) -> dict:
    fixed = 0
    for tex in model.findAllTextures():
        fmt = tex.getFormat()
        if fmt in SRGB_FORMATS:
            tex.setFormat(SRGB_FORMATS[fmt])
            fixed += 1
    mat = Material("eco-explore-organic")
    mat.setDiffuse((1, 1, 1, 1))
    mat.setAmbient((1, 1, 1, 1))
    mat.setSpecular((0.06, 0.06, 0.06, 1))
    mat.setShininess(18)
    model.setMaterial(mat, 1)
    return {"renderer": "classic", "srgb_textures_converted": fixed}
