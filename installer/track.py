"""Check installed courses and add a verified local archive without replacing a mod."""
import json
import shutil
import tempfile
import zlib
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from recorder import game
from shared import storage
from tracks import registry
from . import folders


class MissingTrack(ValueError):
    pass


class DisabledTrack(ValueError):
    pass


class AmbiguousTrack(ValueError):
    pass


def candidates(folder, course=registry.DEFAULT):
    """Support release and hotfix filenames in the local and repository mod folders."""
    mods = folder / "mods"
    for directory in (mods, mods / "repo"):
        try:
            files = sorted(directory.iterdir())
        except FileNotFoundError:
            continue
        for path in files:
            name = path.name.lower().replace("-", "_").replace(" ", "_")
            if path.suffix.lower() == ".zip" and name.startswith(course.PREFIX) and path.is_file():
                yield path


def disabled(folder):
    try:
        db = json.loads((folder / "mods/db.json").read_bytes())
        return {entry["fullpath"].lower() for entry in db.get("mods", {}).values() if entry.get("active") is False}
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise OSError("Cannot read the mod list. Check BeamNG's Mod Manager and retry.") from error


def enabled(folder, found):
    inactive = disabled(folder)
    return [p for p in found if "/" + p.relative_to(folder).as_posix().lower() not in inactive]


def default_mod():
    """Find the legacy elevation guide on Windows or inside the Proton prefix."""
    try:
        folder = folders.detect()
        active = enabled(folder, candidates(folder)) if folder else []
        if len(active) == 1:
            return active[0]
    except OSError:
        pass
    return registry.DEFAULT.DEFAULT_MOD


def verify(path, course=registry.DEFAULT):
    try:
        with ZipFile(path) as archive:
            registry.verify_layout(archive, course)
    except (BadZipFile, EOFError, zlib.error, KeyError, TypeError, AttributeError, RuntimeError,
            ValueError, RecursionError) as exc:
        raise ValueError(f"{path.name} is unreadable or incompatible with {registry.title(course)}.") from exc


def check(folder, course=registry.DEFAULT):
    found = list(candidates(folder, course))
    if not found:
        raise MissingTrack(f"{course.NAME} is missing. Install the original ZIP from GheoLei.")
    active = enabled(folder, found)
    if not active:
        raise DisabledTrack(f"Enable {course.NAME} in BeamNG's Mod Manager.")
    if len(active) != 1:
        raise AmbiguousTrack(f"Multiple {course.NAME} ZIPs found. Enable only the calibrated release.")
    verify(active[0], course)
    return active[0]


def install(folder, source, course):
    """Stage outside mods. A concurrent file creation must never clobber another ZIP."""
    if not folder.is_dir() or folder.name.lower() == "mods":
        raise ValueError("Select the active BeamNG user folder above mods.")
    verify(source, course)
    if list(candidates(folder, course)):
        return check(folder, course)
    game.require_closed()
    target = folder / "mods" / course.ARCHIVE
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".rubinho-map-") as stage:
        copy = shutil.copyfile(source, Path(stage) / target.name)
        verify(copy, course)
        if list(candidates(folder, course)):
            return check(folder, course)
        game.require_closed()
        storage.publish_new(copy, target)
    return target
