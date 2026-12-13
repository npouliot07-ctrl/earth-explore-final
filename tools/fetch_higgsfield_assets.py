"""Download the assets generated with Higgsfield for EARTH EXPLORE.

The cinematic ecosystem photographs and the documentary narration were
generated with Higgsfield (GPT Image 2.6 and Seed Audio 1.0), and the three
benchmark 3D animals (fox, deer, bear - 3 detail levels each, checksum-verified)
with Hunyuan3D v3. The licence-free environment pack (plants, ground, icebergs, reef, wreck - the
stand-ins for the scanned assets, which may not be shared) and the soundtracks also come as zips. The species models come as single files and, for the 22 added later, as
one zip pack (``species_model_packs``: every file inside is checksum-verified). The generation
environment could not download them itself, so their URLs are recorded in
``assets/higgsfield_manifest.json``. Run this once on your own machine:

    python tools/fetch_higgsfield_assets.py            # download everything missing
    python tools/fetch_higgsfield_assets.py --force    # re-download everything
    python tools/fetch_higgsfield_assets.py --check    # only report what is installed

Uses only the Python standard library. Files already present are skipped.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "assets" / "higgsfield_manifest.json"


def _ssl_context():
    """Certificates for HTTPS. python.org's macOS Python ships without them (until "Install
    Certificates.command" is run), so fall back to certifi's bundle - pip always carries a copy."""
    import ssl
    for mod in ("certifi", "pip._vendor.certifi"):
        try:
            where = __import__(mod, fromlist=["where"]).where()
            return ssl.create_default_context(cafile=where)
        except Exception:
            continue
    return None


_CTX = None


def download(url: str, dest: Path, retries: int = 3) -> bool:
    global _CTX
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "eco-explore-asset-fetcher/1.0"})
            with urllib.request.urlopen(req, timeout=60, context=_CTX) as resp, open(tmp, "wb") as fh:
                while True:
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    fh.write(chunk)
            if tmp.stat().st_size < 1000:
                raise ValueError("file too small - probably an error page")
            tmp.replace(dest)
            return True
        except (urllib.error.URLError, OSError, ValueError) as exc:
            if "CERTIFICATE_VERIFY_FAILED" in str(exc) and _CTX is None:
                _CTX = _ssl_context()              # retry at once with a bundled certificate store
                if _CTX is not None:
                    print("   (using bundled HTTPS certificates)")
                    continue
                print("   macOS tip: run '/Applications/Python 3.x/Install Certificates.command' once")
            print(f"   attempt {attempt}/{retries} failed: {exc}")
            time.sleep(1.5 * attempt)
    if tmp.exists():
        tmp.unlink()
    return False


def _sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_packs(manifest: dict, check: bool, force: bool, key: str = "species_model_packs",
                optional: bool = False) -> tuple[int, int, int]:
    """Zip packs of files: download a pack when any file in it is missing or outdated. A file that is
    replaced is first copied to ``_previous/`` beside it (once), so the earlier version can be restored.
    ``optional`` packs (the audio upgrade) are not reported as missing by --check."""
    import tempfile
    import zipfile
    ok = skipped = failed = 0
    for name, pack in manifest.get(key, {}).items():
        dest_dir = ROOT / pack["dest_dir"]
        files = pack["files"]
        need = [f for f, sha in files.items()
                if force or not (dest_dir / f).exists() or _sha256(dest_dir / f) != sha]
        if not need:
            skipped += len(files)
            continue
        if check:
            for f in need:
                print(f"{'optional' if optional else 'missing '} {'pack':9s} {f}")
            failed += 0 if optional else len(need)
            continue
        print(f"fetching {'pack':9s} {name} ({pack['bytes'] / 1e6:.0f} MB, {len(files)} files)")
        with tempfile.TemporaryDirectory() as tmpd:
            zpath = Path(tmpd) / "pack.zip"
            if not download(pack["url"], zpath) or _sha256(zpath) != pack["sha256"]:
                print(f"   could not download {name} (or its checksum did not match) - you can retry later")
                failed += len(need)
                continue
            with zipfile.ZipFile(zpath) as z:
                for f in need:
                    target = dest_dir / f
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists():
                        keep = target.parent / "_previous" / target.name
                        if not keep.exists():
                            keep.parent.mkdir(exist_ok=True)
                            keep.write_bytes(target.read_bytes())
                    target.write_bytes(z.read(f))
                    if _sha256(target) != files[f]:
                        target.unlink()
                        failed += 1
                        print(f"   {f}: checksum mismatch - file removed, please retry")
                    else:
                        ok += 1
    return ok, skipped, failed


def fetch_whole_packs(manifest: dict, check: bool, force: bool) -> tuple[int, int, int]:
    """Packs that are installed whole (``free_asset_packs``): the zip's checksum is verified, every file
    in it is extracted under the project folder (files it replaces are kept in ``_previous/``), and a
    marker file records the installed version. Afterwards the new 3D files are converted to .bam (faster
    to load) and the world dressing is re-sized to the new assets (tools/free_pack/map_free.py)."""
    import subprocess
    import tempfile
    import zipfile
    ok = skipped = failed = 0
    for name, pack in manifest.get("free_asset_packs", {}).items():
        marker = ROOT / pack["marker"]
        if not force and marker.exists() and marker.read_text().strip() == pack["sha256"]:
            skipped += 1
            continue
        if check:
            print(f"missing  {'pack':9s} {name} (licence-free stand-ins for the scanned assets)")
            failed += 1
            continue
        print(f"fetching {'pack':9s} {name} ({pack['bytes'] / 1e6:.0f} MB)")
        with tempfile.TemporaryDirectory() as tmpd:
            zpath = Path(tmpd) / "pack.zip"
            if not download(pack["url"], zpath) or _sha256(zpath) != pack["sha256"]:
                print(f"   could not download {name} (or its checksum did not match) - you can retry later")
                failed += 1
                continue
            folders = set()
            with zipfile.ZipFile(zpath) as z:
                for info in z.infolist():
                    rel = Path(info.filename)
                    if info.is_dir() or rel.is_absolute() or ".." in rel.parts:
                        continue
                    target = ROOT / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists() and rel.parts[:2] != ("assets", "env"):
                        keep = target.parent / "_previous" / target.name
                        if not keep.exists():
                            keep.parent.mkdir(exist_ok=True)
                            keep.write_bytes(target.read_bytes())
                    target.write_bytes(z.read(info))
                    if rel.parts[:2] == ("assets", "env") and len(rel.parts) > 3:
                        folders.add(ROOT / Path(*rel.parts[:3]))
            for f in folders:                     # mock builds made for testing are replaced entirely
                (f / "MOCK").unlink(missing_ok=True)
            ok += 1
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(pack["sha256"] + "\n")
            if folders:
                r = subprocess.run([sys.executable, str(ROOT / "tools" / "envgen" / "to_bam.py"), *map(str, sorted(folders))],
                                   capture_output=True, text=True)
                print(f"   converted {len(folders)} assets to .bam" if r.returncode == 0 else
                      "   (could not convert to .bam - the app loads the .glb files instead)")
            subprocess.run([sys.executable, str(ROOT / "tools" / "free_pack" / "map_free.py")])
    return ok, skipped, failed


def convert_narration() -> int:
    """Make an OGG copy of every MP3 voice line (needs ffmpeg). The app prefers OGG: Panda3D decodes
    Vorbis itself, while MP3 relies on its FFmpeg plugin, which does not play on every Mac."""
    import shutil
    import subprocess
    if shutil.which("ffmpeg") is None:
        return 0
    n = 0
    for mp3 in sorted((ROOT / "assets" / "audio" / "narration").glob("*.mp3")):
        ogg = mp3.with_suffix(".ogg")
        if ogg.exists() and ogg.stat().st_mtime >= mp3.stat().st_mtime:
            continue
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(mp3), "-map_metadata", "-1", "-vn",
                            "-ac", "1", "-ar", "44100", "-c:a", "libvorbis", "-q:a", "5", str(ogg)])
        n += r.returncode == 0
    if n:
        print(f"converted {n} narration lines to OGG")
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="re-download files that already exist")
    ap.add_argument("--check", action="store_true", help="only report status, download nothing")
    args = ap.parse_args(argv)

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = [("image", k, v) for k, v in manifest.get("images", {}).items()]
    items += [("narration", k, v) for k, v in manifest.get("narration", {}).items()]
    items += [("3d-model", k, v) for k, v in manifest.get("benchmark_models", {}).items()]
    items += [("species", k, v) for k, v in manifest.get("species_models", {}).items()]
    ok = skipped = failed = 0
    for kind, key, entry in items:
        dest = ROOT / entry["dest"]
        stale = dest.exists() and entry.get("sha256") and _sha256(dest) != entry["sha256"]
        if dest.exists() and not stale and not args.force:
            skipped += 1
            continue
        if stale and not args.check:
            print(f"updating {kind:9s} {key} (a newer version is available)")
        if args.check:
            print(f"missing  {kind:9s} {key}")
            failed += 1
            continue
        print(f"fetching {kind:9s} {key}")
        if download(entry["url"], dest):
            if entry.get("sha256") and _sha256(dest) != entry["sha256"]:
                dest.unlink()
                failed += 1
                print(f"   {key}: checksum mismatch - file removed, please retry")
                continue
            ok += 1
        else:
            failed += 1
            print(f"   could not download {key} - you can retry later")
    p_ok, p_skip, p_fail = fetch_packs(manifest, args.check, args.force)
    # The environment pack first: the audio pack may hold newer versions of files it also contains.
    f_ok, f_skip, f_fail = fetch_whole_packs(manifest, args.check, args.force)
    a_ok, a_skip, a_fail = fetch_packs(manifest, args.check, args.force, "audio_packs", optional=True)
    p_ok, p_skip, p_fail = p_ok + a_ok + f_ok, p_skip + a_skip + f_skip, p_fail + a_fail + f_fail
    if not args.check:
        convert_narration()
    ok, skipped, failed = ok + p_ok, skipped + p_skip, failed + p_fail
    print(f"\n{ok} downloaded, {skipped} already present, {failed} {'missing' if args.check else 'failed'}")
    if ok:
        print("Restart EARTH EXPLORE to use the new assets.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
