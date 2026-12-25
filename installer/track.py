"""Read-only checks for the player's separately installed course."""
import json
import zlib
from zipfile import BadZipFile, ZipFile

from tracks import interlagos as track


class MissingTrack(ValueError):
    pass


def candidates(folder):
    """Support release and hotfix filenames in the local and repository mod folders."""
    mods = folder / "mods"
    for directory in (mods, mods / "repo"):
        if directory.is_dir():
            for path in sorted(directory.iterdir()):
                if path.suffix.lower() == ".zip" and track.is_archive(path.name) and path.is_file():
                    yield path


def disabled(folder):
    try:
        db = json.loads((folder / "mods/db.json").read_bytes())
        return {entry["fullpath"].lower() for entry in db["mods"].values() if entry.get("active") is False}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def verify(path):
    """A calibration match is about the course and gate, independent of ZIP compression."""
    try:
        with ZipFile(path) as archive:
            track.verify_layout(archive)
    except (BadZipFile, EOFError, zlib.error, KeyError, TypeError, AttributeError, RuntimeError, ValueError, OSError) as exc:
        raise ValueError(f"{path.name} is unreadable or incompatible with the GP calibration.") from exc


def check(folder):
    found = list(candidates(folder))
    if not found:
        raise MissingTrack(f"{track.NAME} is missing. Get the map from GheoLei and put the ZIP in {folder / 'mods'}.")
    inactive = disabled(folder)
    active = [p for p in found if "/" + p.relative_to(folder).as_posix().lower() not in inactive]
    if not active:
        raise ValueError(f"Enable {track.NAME} in BeamNG's Mod Manager.")
    if len(active) != 1:
        raise ValueError(f"Multiple {track.NAME} ZIPs found. Enable only the calibrated release.")
    verify(active[0])
    return active[0]
