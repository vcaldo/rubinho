"""Rubinho Installer entry point for Windows and SteamOS."""
import sys


def main():
    if sys.argv[1:2] in (["--install-mod"], ["--verify-install"]):
        import argparse
        from pathlib import Path

        from installer import setup

        parser = argparse.ArgumentParser(prog=f"{Path(sys.argv[0]).name} {sys.argv[1]}")
        parser.add_argument("--report-file", type=Path, help="write the check results to a UTF-16LE text file")
        args = parser.parse_args(sys.argv[2:])
        install = sys.argv[1] == "--install-mod"
        if args.report_file:
            with args.report_file.open("w", encoding="utf-16-le", newline="\r\n") as stream:
                return setup.run(install=install, report=lambda line: print(line, file=stream), replace_unknown=False)
        return setup.run(install=install, report=print if sys.stdout is not None else None, replace_unknown=False)
    from manager import app
    return app.main()


if __name__ == "__main__":
    sys.exit(main())
