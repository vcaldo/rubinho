"""Locate BeamNG's active user folder and install the calibrated track intact."""
import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from dashboard import track

NAME = "Gheo_Interlagos.zip"
SHA256 = "232d24cb7072ef1ebdf8d34e32bda9234aafe6d75d577e4652da18c376e18f86"
PACKAGE = Path(sys.executable).parent / NAME if getattr(sys, "frozen", False) else track.DEFAULT_MOD


def setting(file, key):
    try:
        lines = file.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return ""
    for line in lines:
        name, sep, value = line.partition("=")
        if sep and name.strip().lower() == key.lower():
            return os.path.expandvars(value.strip().strip('"'))
    return ""


def detect(local=None):
    base = (local or Path(os.environ.get("LOCALAPPDATA", Path.home()))) / "BeamNG"
    ini = base / "BeamNG.drive.ini"
    install = setting(ini, "installPath")
    custom = setting(ini, "userPath")
    if install:
        override = setting(Path(install) / "startup.ini", "UserPath")
        if override:
            custom = Path(install) / override
    if custom:
        folder = Path(custom)
        if not folder.is_absolute():
            return None
        for candidate in (folder / "current", folder):
            if candidate.is_dir() and (candidate.name.lower() == "current" or
                                       (candidate / "mods").is_dir() or (candidate / "settings").is_dir()):
                return candidate.resolve()
        return None
    default = base / "BeamNG.drive" / "current"
    try:
        with (default / "beamng-launcher.log").open(encoding="utf-8", errors="replace") as log:
            match = re.search(r"\buserpath\s*=\s*'([^']+)'", log.read(65536), re.I)
        if match and Path(match[1]).is_dir():
            return Path(match[1]).resolve()
    except OSError:
        pass
    return default if default.is_dir() else None


def verify(file):
    with file.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != SHA256:
            raise ValueError("This ZIP does not match the bundled Interlagos release.")
    course = track.load_track(file)
    if not course.sections or not course.road:
        raise ValueError("Track calibration failed. Reinstall Rubinho.")


def install(folder, source=PACKAGE):
    if not folder.is_dir() or folder.name.lower() == "mods":
        raise ValueError("Select the active BeamNG user folder, one level above mods.")
    mods = folder / "mods"
    target = mods / NAME
    if target.exists():
        try:
            verify(target)
        except ValueError as error:
            raise ValueError(f"A different ZIP already exists. Move it outside mods and retry.\n{target}") from error
        return f"Already installed. Calibration verified.\n{target}"
    mods.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=mods, prefix=".rubinho-") as stage:
        temporary = Path(stage) / "track.tmp"
        shutil.copyfile(source, temporary)
        verify(temporary)
        # Windows rename fails if another installer created the destination.
        temporary.rename(target)
    return f"Track installed. Calibration verified. Restart BeamNG.\n{target}"
