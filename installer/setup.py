"""Headless actions used by NSIS. Missing maps do not prevent mod installation."""
import json
from pathlib import Path

from recorder import game, inbox, native
from tracks.interlagos import DISTRIBUTION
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


def run(install, *, folder=None, report=None):
    settings = preferences()
    try:
        folder = folder or folders.selected(settings) or folders.detect()
        if not folder:
            raise ValueError("BeamNG user folder not found. Specify the active user folder above mods.")
        if report:
            report(f"BeamNG user folder: {folder}")
        if install:
            message = native.install(folder)
            if report:
                report(message)
            if "upload" in settings or not (folder / inbox.ROOT / "publish.json").exists():
                inbox.preference(folder, settings.get("upload") is True)
        native.verify(folder)
    except (ValueError, OSError) as exc:
        if report:
            report(f"Recorder check failed. {exc}")
        return GAME_OPEN if isinstance(exc, game.GameOpenError) else FAILED
    try:
        path = track.check(folder)
    except (ValueError, OSError) as exc:
        if report:
            report(f"{exc} {DISTRIBUTION}")
        return MISSING if isinstance(exc, track.MissingTrack) else INCOMPATIBLE
    if report:
        report(f"Recorder and GP calibration verified. {path.name}")
    return 0
