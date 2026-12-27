"""Headless actions used by NSIS. Missing maps do not prevent mod installation."""
from recorder import game, inbox, native
from shared import storage
from tracks import registry
from . import folders, track

SETTINGS = storage.USER.config / "desktop.json"
FAILED, MISSING, INCOMPATIBLE, GAME_OPEN = 1, 2, 3, 4  # exit codes shared with setup.nsi


def preferences():
    try:
        return storage.read_settings(SETTINGS, storage.USER.legacy / "desktop.json")
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError("Cannot read desktop.json. Check the saved folder and privacy settings in Rubinho.") from error


def run(install, *, folder=None, report=None, course=None, archive=None, replace_unknown=True):
    try:
        settings = preferences() if not folder or install else {}
        if not folder:
            folder = folders.selected(settings) if settings.get("folder") else folders.detect()
        if not folder:
            raise ValueError("BeamNG user folder not found. Specify the active user folder above mods.")
        if report:
            report(f"BeamNG user folder: {folder}")
        if archive:
            if not install or not course:
                raise ValueError("Choose --install and a track for a local ZIP.")
            track.install(folder, archive, course)
        if install:
            message = native.install(folder, report=report, replace_unknown=replace_unknown)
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
        if not track.enabled(folder, [folder / "mods" / native.NAME]):
            raise ValueError("Enable Rubinho in BeamNG's Mod Manager and check again.")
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
                report(f"{registry.title(selected)} calibration verified. {path.name} ({selected.MAP_VERSION})")
    return 0 if ready else MISSING
