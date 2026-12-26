"""Headless actions used by NSIS. Missing maps do not prevent mod installation."""
import json
from pathlib import Path

from recorder import game, inbox, native
from tracks import registry
from . import folders, track

SETTINGS = Path.home() / ".rubinho" / "desktop.json"
FAILED, MISSING, INCOMPATIBLE, GAME_OPEN = 1, 2, 3, 4  # exit codes shared with setup.nsi


def preferences():
    try:
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        if isinstance(settings, dict):
            return settings
    except (OSError, ValueError):
        pass
    return {}


def run(install, *, folder=None, report=None, course=None, archive=None):
    settings = preferences()
    try:
        folder = folder or folders.selected(settings) or folders.detect()
        if not folder:
            raise ValueError("BeamNG user folder not found. Specify the active user folder above mods.")
        if report:
            report(f"BeamNG user folder: {folder}")
        if archive:
            if not install or not course:
                raise ValueError("Choose --install and a track for a local ZIP.")
            track.install(folder, archive, course)
        if install:
            message = native.install(folder, report=report)
            if report:
                report(message)
            if "upload" in settings or not (folder / inbox.ROOT / "publish.json").exists():
                inbox.preference(folder, settings.get("upload") is True)
            native.verify(folder)
        else:
            status = native.check(folder)
            if report:
                report(status.message)
                if status.can_install:
                    report("Close BeamNG and its launcher before installing the bundled mod.")
            if status.state != "current":
                return FAILED
    except (ValueError, OSError) as exc:
        if report:
            report(f"Recorder check failed. {exc}")
        return GAME_OPEN if isinstance(exc, game.GameOpenError) else FAILED
    ready = False
    for selected in (course,) if course else registry.COURSES:
        try:
            path = track.check(folder, selected)
        except track.MissingTrack as exc:
            if report:
                report(f"{exc} {selected.DISTRIBUTION}")
        except (ValueError, OSError) as exc:
            if report:
                report(f"{exc} {selected.DISTRIBUTION}")
            return INCOMPATIBLE
        else:
            ready = True
            if report:
                report(f"GP calibration verified. {path.name} ({selected.MAP_VERSION})")
    return 0 if ready else MISSING
