"""Windows entry point for the recordings manager and native mod installer."""
import sys


def main():
    if sys.argv[1:] in (["--install-mod"], ["--verify-install"]):
        from installer import setup
        return setup.run(install=sys.argv[1] == "--install-mod")
    from manager import app
    return app.main()


if __name__ == "__main__":
    sys.exit(main())
