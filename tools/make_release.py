"""Package EARTH EXPLORE as one download: the code plus every licence-free texture, model, sound and voice.

    python tools/make_release.py                 # -> dist/earth-explore-<date>.zip
    python tools/make_release.py --check         # list what would be missing, build nothing

Run it after ``python tools/fetch_higgsfield_assets.py`` so the Higgsfield assets (narration, photographs,
animal models, soundtracks, the environment pack) are in place. The Quixel/Fab photoscans in
``assets/scans/`` are never included (their licence does not allow redistribution); the app replaces
each one with its generated stand-in, so the downloaded copy looks like the one in the demo video.
Someone who downloads the zip only needs ``pip install -r requirements.txt`` and ``python main.py``.
Uses only the Python standard library.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".git", ".venv", "venv", "logs", "frames", "dist",
                "_previous", "_to_delete", ".idea", ".vscode"}
EXCLUDE_PATHS = {"assets/scans", "docs/env_audit"}            # photoscans; working screenshots
EXCLUDE_FILES = {"user_settings.json", ".DS_Store"}
EXCLUDE_SUFFIXES = {".pyc", ".part"}


def _wanted(rel: Path) -> bool:
    if any(p in EXCLUDE_DIRS for p in rel.parts):
        return False
    s = rel.as_posix()
    if any(s == p or s.startswith(p + "/") for p in EXCLUDE_PATHS):
        return False
    return rel.name not in EXCLUDE_FILES and rel.suffix not in EXCLUDE_SUFFIXES


def problems() -> list[str]:
    """Reasons the download would not match the demo."""
    out = []
    mock = sorted(p.parent.name for p in (ROOT / "assets" / "env").glob("*/MOCK"))
    if mock:
        out.append("test (mock) builds of the environment pack are installed: " + ", ".join(mock)
                   + " - run tools/fetch_higgsfield_assets.py")
    man = json.loads((ROOT / "assets" / "higgsfield_manifest.json").read_text())
    for name, pack in man.get("free_asset_packs", {}).items():
        marker = ROOT / pack["marker"]
        if not marker.exists() or marker.read_text().strip() != pack["sha256"]:
            out.append(f"the environment pack {name} is not installed - run tools/fetch_higgsfield_assets.py")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "fetch_higgsfield_assets.py"), "--check"],
                       capture_output=True, text=True)
    out += [f"Higgsfield asset missing: {line.split(None, 2)[-1]}" for line in r.stdout.splitlines()
            if line.startswith("missing")]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only report problems")
    ap.add_argument("--force", action="store_true", help="build even if assets are missing")
    ap.add_argument("--out", default=None, help="zip file to write")
    a = ap.parse_args(argv)
    issues = problems()
    for i in issues:
        print("!", i)
    if a.check:
        print("ready to package" if not issues else f"{len(issues)} problem(s)")
        return 1 if issues else 0
    if issues and not a.force:
        print("Not packaging (use --force to package anyway).")
        return 1
    out = Path(a.out) if a.out else ROOT / "dist" / f"earth-explore-{_dt.date.today():%Y-%m-%d}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and _wanted(p.relative_to(ROOT)))
    total = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in files:
            rel = p.relative_to(ROOT)
            stored = p.suffix.lower() in {".jpg", ".png", ".ogg", ".mp3", ".mp4", ".glb", ".bam", ".zip"}
            z.write(p, Path("earth-explore") / rel, compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
            total += p.stat().st_size
    print(f"{out} - {len(files)} files, {total / 1e6:.0f} MB of content, zip {out.stat().st_size / 1e6:.0f} MB")
    print("Upload it as a GitHub release asset (Releases -> Draft a new release -> attach the zip).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
