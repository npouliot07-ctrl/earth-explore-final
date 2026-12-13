"""The narrator prefers OGG voice files (decoded by Panda3D itself) and falls back to MP3."""

from types import SimpleNamespace

from eco_explore.audio import narrator as nm


def _fake(tmp_path, monkeypatch, files):
    folder = tmp_path / "narration"
    folder.mkdir()
    for f in files:
        (folder / f).write_bytes(b"x")
    monkeypatch.setattr(nm, "AUDIO", tmp_path)
    return SimpleNamespace(failed_formats=set())


def test_ogg_is_preferred(tmp_path, monkeypatch):
    n = _fake(tmp_path, monkeypatch, ["a.mp3", "a.ogg"])
    assert [p.suffix for p in nm.Narrator.voice_paths(n, "a")] == [".ogg", ".mp3"]


def test_mp3_only_still_works(tmp_path, monkeypatch):
    n = _fake(tmp_path, monkeypatch, ["a.mp3"])
    assert [p.suffix for p in nm.Narrator.voice_paths(n, "a")] == [".mp3"]
    assert nm.Narrator.has_voice(n, "a")


def test_a_format_that_failed_is_skipped(tmp_path, monkeypatch):
    n = _fake(tmp_path, monkeypatch, ["a.mp3", "a.ogg"])
    n.failed_formats.add(".ogg")
    assert [p.suffix for p in nm.Narrator.voice_paths(n, "a")] == [".mp3"]
