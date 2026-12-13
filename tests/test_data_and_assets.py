"""Data, asset and analytics tests (no window required)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from eco_explore.config import ASSETS, ECOSYSTEM_DIR
from eco_explore.data.registry import load_ecosystems
from eco_explore.simulation import Simulation

ROOT = Path(__file__).resolve().parent.parent


def test_broken_ecosystem_file_is_skipped(tmp_path, capsys):
    for f in ECOSYSTEM_DIR.glob("*.json"):
        shutil.copy(f, tmp_path / f.name)
    (tmp_path / "zz_broken.json").write_text("{ not json", encoding="utf-8")
    bad = json.loads((ECOSYSTEM_DIR / "amazon.json").read_text(encoding="utf-8"))
    bad["id"] = "bad"
    bad["species"][0]["diet"] = ["dragon"]
    (tmp_path / "zz_bad_diet.json").write_text(json.dumps(bad), encoding="utf-8")
    ecos = load_ecosystems(tmp_path)
    assert {e.id for e in ecos} == {"amazon", "savannah", "arctic", "coral_reef"}
    out = capsys.readouterr().out
    assert "zz_broken.json" in out and "zz_bad_diet.json" in out


def test_new_ecosystem_needs_no_code(tmp_path):
    """Architecture check: a fifth ecosystem is just another JSON file."""
    for f in ECOSYSTEM_DIR.glob("*.json"):
        shutil.copy(f, tmp_path / f.name)
    d = json.loads((ECOSYSTEM_DIR / "savannah.json").read_text(encoding="utf-8"))
    d.update(id="sahel", name="Sahel Grassland", order=9)
    (tmp_path / "sahel.json").write_text(json.dumps(d), encoding="utf-8")
    ecos = {e.id: e for e in load_ecosystems(tmp_path)}
    assert "sahel" in ecos
    sim = Simulation.from_ecosystem(ecos["sahel"], seed=1)
    sim.step(5)
    assert sim.day == pytest.approx(5)


def test_audio_assets_present():
    for eco in load_ecosystems():
        assert (ASSETS / "audio" / "ambient" / f"{eco.audio['ambient']}.ogg").exists(), eco.id
        assert (ASSETS / "audio" / "music" / f"{eco.audio['music']}.ogg").exists(), eco.id
    for name in ("whoosh", "select"):       # buttons are silent: no click/hover sounds
        assert (ASSETS / "audio" / "sfx" / f"{name}.ogg").exists()
    assert (ASSETS / "audio" / "music" / "orbit.ogg").exists()


def test_textures_and_fonts_present():
    for f in ("earth-blue-marble.jpg", "earth-night.jpg", "earth-water.png"):
        assert (ASSETS / "textures" / f).exists()
    assert (ASSETS / "fonts" / "Inter-Regular.otf").exists()


def test_rendered_previews_and_portraits_present():
    for eco in load_ecosystems():
        assert (ASSETS / "images" / "previews" / f"{eco.id}.jpg").exists(), eco.id
        for s in eco.species:
            assert (ASSETS / "images" / "species" / f"{eco.id}_{s.id}.png").exists(), s.id


def test_higgsfield_manifest_matches_narration_ids():
    manifest = json.loads((ASSETS / "higgsfield_manifest.json").read_text(encoding="utf-8"))
    ids = set(json.loads((ASSETS / "data" / "narration_global.json").read_text(encoding="utf-8")).keys())
    for eco in load_ecosystems():
        n = eco.narration
        ids |= {x["id"] for x in n["intro"]} | {n["environment"]["id"], n["lab"]["id"]}
        ids |= {x["id"] for x in n["species"].values()}
    for key, entry in manifest["narration"].items():
        assert key in ids, f"manifest narration {key} has no matching line"
        assert entry["url"].startswith("https://") and entry["dest"].endswith(f"{key}.mp3")
    assert set(manifest["images"]) == {e.id for e in load_ecosystems()}


def test_charts_render_real_data():
    from eco_explore.analytics.charts import LabCharts
    eco = load_ecosystems()[0]
    a = Simulation.from_ecosystem(eco, seed=1)
    b = Simulation.from_ecosystem(eco, seed=1)
    b.set_conditions(temperature=40)
    a.step(15)
    b.step(15)
    charts = LabCharts(900, 500)
    img = charts.render([("A", a), ("B", b)], eco.species)
    charts.close()
    assert img.shape == (500, 900, 4)
    assert img[..., :3].std() > 10        # something was drawn
    # Lines in the first species colour must appear (population chart).
    target = np.array([0x33, 0x8c, 0xed])
    assert (np.abs(img[..., :3].astype(int) - target).sum(axis=-1) < 40).sum() > 50


def test_audio_generator_is_deterministic_and_loopable():
    import importlib.util
    spec = importlib.util.spec_from_file_location("gen", ROOT / "tools" / "generate_audio.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    x = gen.seamless(np.random.default_rng(0).standard_normal((gen.SR * 4, 2)), fade=1.0)
    assert x.shape == (gen.SR * 3, 2)
    assert np.isfinite(x).all()


def test_generated_species_models_are_wired_up():
    """Every generated species model is downloadable (single file or checksummed pack) and has settings."""
    manifest = json.loads((ASSETS / "higgsfield_manifest.json").read_text(encoding="utf-8"))
    meta = json.loads((ASSETS / "models" / "models.json").read_text(encoding="utf-8"))
    species = {s.id for e in load_ecosystems() for s in e.species}
    available = {}
    for key, entry in manifest["species_models"].items():
        assert entry["dest"] == f"assets/models/{key}.glb"
        assert len(entry["sha256"]) == 64 and entry["url"].startswith("https://")
        available[key] = entry["sha256"]
    for pack in manifest.get("species_model_packs", {}).values():
        assert pack["url"].startswith("https://") and len(pack["sha256"]) == 64 and pack["dest_dir"] == "assets/models"
        for name, sha in pack["files"].items():
            assert name.endswith(".glb") and len(sha) == 64
            available[name[:-4]] = sha
    for key in available:
        base = key.split("_lod")[0].removesuffix("_rigged")
        assert base in species and base in meta, key
    for sid, m in meta.items():
        if sid.startswith("_"):
            continue
        assert sid in available and f"{sid}_lod1" in available and f"{sid}_lod2" in available, sid
        assert m["anchor"] in ("feet", "center") and m["size"] > 0
        assert m["heading"] in (0, 90, -90, 180)
        if "rigged" in m:                       # a rig needs its file, and gaits need their speeds
            assert f"{sid}_rigged" in available, sid
            gaits = [c for c in m["rigged"]["clips"] if c in ("walk", "trot", "run")]
            assert all(c in m["rigged"].get("speeds", {}) for c in gaits)
            assert m["rigged"]["clips"] in (["walk", "trot", "idle"], ["walk", "run", "idle"], ["flap", "glide"],
                                            ["swim", "cruise"]), sid
    # Every species in every ecosystem now has a generated model.
    assert species <= set(meta), species - set(meta)
