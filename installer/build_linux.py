"""Build the standalone SteamOS archive on x86-64 Linux, without the game or any maps."""
import argparse
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from shared.release import LINUX_ARCHIVE

HERE = Path(__file__).resolve().parent
NAME = "Rubinho-Installer"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE.parent.parent / "Rubinho-packages")
    args = parser.parse_args()
    if sys.platform != "linux" or platform.machine() != "x86_64":
        parser.error("Build this package on x86-64 Linux.")
    target = args.output.resolve() / LINUX_ARCHIVE
    if target.exists():
        parser.error("Archive already exists. Choose another output directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rubinho-build-") as work:
        subprocess.run([sys.executable, "-B", "-m", "PyInstaller", "--clean", "--log-level", "WARN",
                        "--distpath", work, str(HERE / "recorder.spec")], cwd=work, check=True)
        bundle = Path(work) / NAME
        shutil.copy2(HERE / "START HERE.txt", bundle)
        shutil.copytree(HERE / "licenses", bundle / "licenses")
        stage = Path(work) / LINUX_ARCHIVE
        with tarfile.open(stage, "w:gz", compresslevel=6) as archive:
            archive.add(bundle, arcname=NAME)
        with stage.open("rb") as source, target.open("xb") as destination:
            shutil.copyfileobj(source, destination)
    print(target)


if __name__ == "__main__":
    main()
