"""EARTH EXPLORE - interactive 3D ecosystem exploration simulator.

Run:  python main.py            (windowed 1600x900)
      python main.py --lite     (lower detail for older/integrated GPUs)
      python main.py --fullscreen
"""

from __future__ import annotations

import argparse
import sys


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="EARTH EXPLORE - interactive ecosystem simulator")
    p.add_argument("--size", default="1600x900", help="window size, e.g. 1280x720")
    p.add_argument("--fullscreen", action="store_true", help="start in fullscreen")
    p.add_argument("--lite", action="store_true", help="reduced detail for slower GPUs")
    p.add_argument("--no-vsync", action="store_true", help="disable vertical sync")
    p.add_argument("--fps", action="store_true", help="show a frame-rate counter")
    p.add_argument("--classic-renderer", action="store_true",
                   help="use the original flat-shaded look instead of realistic lighting")
    p.add_argument("--screen", default="globe", choices=["globe", "intro", "environment", "lab"],
                   help="start on a specific screen (development)")
    p.add_argument("--eco", default=None, help="ecosystem id for --screen (e.g. amazon)")
    p.add_argument("--no-splash", action="store_true", help="skip the opening 'wear headphones' card")
    p.add_argument("--benchmark", action="store_true",
                   help="open the 3D animal quality benchmark (separate from the species library)")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        width, height = (int(v) for v in args.size.lower().split("x"))
    except ValueError:
        print("--size must look like 1600x900")
        return 2
    try:
        import panda3d  # noqa: F401
    except ImportError:
        print("Panda3D is not installed. Run:  pip install -r requirements.txt")
        return 1

    from eco_explore.app import configure_panda
    if args.fps:
        from panda3d.core import loadPrcFileData
        loadPrcFileData("fps", "show-frame-rate-meter #t")
    configure_panda(width, height, args.fullscreen, vsync=not args.no_vsync, msaa=0 if args.lite else 4)
    from eco_explore.app import EcoExploreApp

    app = EcoExploreApp(start_screen="benchmark" if args.benchmark else "globe", lite=args.lite,
                         classic_renderer=args.classic_renderer,
                         splash=not args.no_splash and not args.benchmark and args.screen == "globe")
    if args.screen != "globe":
        eco = args.eco or app.ecosystems[0].id
        app.current_eco = app.eco_by_id[eco]
        app.show_screen(args.screen, instant=True, eco_id=eco)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
