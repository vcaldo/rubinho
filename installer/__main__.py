"""Install or check the native recorder without the Windows manager."""
import argparse
from pathlib import Path

from . import folders, setup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-folder", type=Path, help="active BeamNG user folder above mods")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--install", action="store_true", help="install or update the Rubinho mod")
    action.add_argument("--verify", action="store_true", help="check the recorder and map without writing")
    args = parser.parse_args()
    folder = None
    if args.user_folder:
        folder = folders.user_folder(args.user_folder.expanduser().absolute())
        if not folder:
            parser.error("Choose an existing BeamNG user folder above mods.")
    return setup.run(args.install, folder=folder, report=print)


if __name__ == "__main__":
    raise SystemExit(main())
