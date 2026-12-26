"""Install or check the native recorder without opening the desktop app."""
import argparse
from pathlib import Path

from . import folders, setup
from tracks import registry


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="If the mod needs an update, close BeamNG and run again with --install.")
    parser.add_argument("--user-folder", type=Path, help="active BeamNG user folder above mods")
    courses = {c.LEVEL + "/" + c.LAYOUT: c for c in registry.COURSES}
    parser.add_argument("--track", choices=courses, help="require this track and layout")
    parser.add_argument("--map-zip", type=Path, help="install the selected track from a local ZIP")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--install", action="store_true", help="install or update the Rubinho mod")
    action.add_argument("--verify", action="store_true", help="check the recorder and map without writing")
    args = parser.parse_args()
    folder = None
    if args.user_folder:
        folder = folders.user_folder(args.user_folder.expanduser().absolute())
        if not folder:
            parser.error("Choose an existing BeamNG user folder above mods.")
    if args.map_zip and not (args.track and args.install):
        parser.error("--map-zip requires --install and --track")
    return setup.run(args.install, folder=folder, report=print, course=courses.get(args.track),
                     archive=args.map_zip)


if __name__ == "__main__":
    raise SystemExit(main())
