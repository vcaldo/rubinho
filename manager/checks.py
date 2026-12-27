"""Read-only installation checks and next steps, independent of the GUI."""
from dataclasses import dataclass
from pathlib import Path

from installer import folders, track
from recorder import game, native
from shared.release import VERSION
from tracks import registry

UNKNOWN_MAP = "Check the track in the in-game Rubinho HUD."


@dataclass(frozen=True)
class Status:
    state: str
    title: str
    detail: str
    tone: str = "info"


@dataclass(frozen=True)
class Installation:
    folder: Path | None
    game: Status
    mod: Status
    tracks: dict
    signature: tuple = ()


def game_status():
    try:
        running = game.is_open()
    except game.GameOpenError:
        return Status("unknown", "Game status unknown",
                      "Close BeamNG and its launcher, then check again. Installation needs a process check.", "warn")
    if running:
        return Status("open", "BeamNG or launcher open",
                      "Close BeamNG and its launcher to install files. Imports and uploads still work.")
    return Status("closed", "BeamNG closed", "You can install files, import laps and upload now.", "good")


def mod_status(folder):
    check = native.check(folder)
    state, version = check.state, check.installed_version
    if state == "current":
        try:
            if not track.enabled(folder, [folder / "mods" / native.NAME]):
                return Status("disabled", "Mod disabled", "Enable Rubinho in BeamNG’s Mod Manager.", "warn")
        except OSError:
            return Status("unchecked", "Mod files verified", "Check activation in BeamNG’s Mod Manager.", "warn")
        info = f"Version {version}" if version else f"Unversioned files match {VERSION}"
        return Status(state, "Mod installed", info, "good")
    if state == "missing":
        return Status(state, "Mod missing", "Install Rubinho to record laps in BeamNG.", "warn")
    if state == "outdated":
        return Status(state, "Update available", f"Installed {version}  ·  Bundled {VERSION}", "warn")
    if state == "unknown":
        text = f"Files differ from {version}." if version else "This copy has no reliable version."
        return Status(state, "Mod version unknown", f"{text} Reinstall {VERSION} to verify it.", "warn")
    if state == "newer":
        return Status(state, "Newer mod installed", f"Version {version}. Update this app to verify it.", "info")
    if state == "unavailable":
        return Status(state, "Bundled files missing", "Install a fresh copy of the app.", "error")
    return Status("invalid", "Cannot verify mod", "Check access to RubinhoRecorder.zip. "
                  "Move a damaged or unrelated ZIP out of mods, then check again.", "error")


def track_status(folder, course):
    try:
        path = track.check(folder, course)
    except track.MissingTrack:
        return Status("missing", "Track missing", "Get the original ZIP from GheoLei, then install it here.", "warn")
    except track.DisabledTrack:
        return Status("disabled", "Track disabled", "Enable this track in BeamNG’s Mod Manager.", "warn")
    except track.AmbiguousTrack:
        return Status("multiple", "Multiple copies", "Enable only one copy in BeamNG’s Mod Manager.", "warn")
    except OSError:
        return Status("unknown", "Track status unknown", "Check folder access and BeamNG’s Mod Manager.", "warn")
    except ValueError:
        return Status("incompatible", "Unrecognized ZIP or layout",
                      f"Use the original release {course.MAP_VERSION}. Move other versions out of mods first.",
                      "warn")
    return Status("verified", f"{registry.layout_name(course)} verified", f"{course.MAP_VERSION}  ·  {path.name}", "good")


def signature(folder):
    # The automatic refresh should not unpack unchanged tracks every few seconds.
    result = []
    for path in (folder / "mods/db.json", folder / "mods" / native.NAME,
                 *(p for c in registry.COURSES for p in track.candidates(folder, c))):
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        result.append((path, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return tuple(result)


def unknown_installation(running):
    waiting = Status("unknown", "Not checked", "Choose the BeamNG user folder first.")
    return Installation(None, running, waiting, dict.fromkeys(registry.COURSES, waiting))


def scan(manual="", previous=None):
    running = game_status()
    try:
        folder = folders.selected({"folder": manual}) if manual else folders.detect()
    except (OSError, ValueError):
        folder = None
    if not folder:
        return unknown_installation(running)
    try:
        stamp = signature(folder)
    except OSError:
        stamp = None
    if (previous and previous.folder == folder and stamp is not None
            and previous.signature == stamp and previous.game == running):
        return previous
    return Installation(folder, running, mod_status(folder),
                        {c: track_status(folder, c) for c in registry.COURSES}, stamp)


def active_map(request, course):
    """Only the live recorder can confirm the layout. Never infer it from a lap or log."""
    if not request or not request.get("scene", True):
        return Status("unknown", "Active map unknown", UNKNOWN_MAP)
    if request.get("scene") and request.get("level") and str(request["scene"]).lower() != request["level"]:
        return Status("unknown", "Active map unknown", UNKNOWN_MAP)
    if request.get("problem") == "Choose a layout":
        return Status("unknown", "Choose a layout", "Select the matching layout in the Rubinho HUD.", "warn")
    if request.get("problem") == "Unsupported map version":
        return Status("version", "Map version not recognized", "Load a verified release from Tracks.", "warn")
    if request.get("problem") or request.get("level"):
        try:
            active = registry.resolve(request.get("level"), request.get("layout"))
        except ValueError:
            return Status("unsupported", "Unsupported track or layout",
                          "Open a supported circuit in single-player Freeroam.", "warn")
        if active is not course:
            return Status("different", f"{registry.title(active)} is active",
                          f"Select it in Tracks or load {registry.title(course)} in BeamNG.", "warn")
        return Status("match", f"{registry.title(active)} active", "The in-game layout matches your selection.", "good")
    return Status("unknown", "Active map unknown", UNKNOWN_MAP)


def next_step(result, course, active):
    if not result.folder:
        return ("Find your BeamNG folder", "In the launcher, open Manage User Folder. "
                "Choose the folder that contains mods.", "Choose folder", "choose")
    mod = result.mod
    if mod.state in ("missing", "outdated", "unknown"):
        if result.game.state == "unknown":
            return (result.game.title, result.game.detail, "Check again", "refresh")
        if result.game.state != "closed":
            return ("Close BeamNG and its launcher", "Both must be closed to install the mod. "
                    "You can still import and upload laps.", "Check again", "refresh")
        action = {"missing": "Install Mod", "outdated": "Update mod", "unknown": "Reinstall mod"}[mod.state]
        if mod.state == "missing":
            return ("Set up the recorder", "Install and verify the Rubinho mod in your BeamNG user folder. "
                    "You can add tracks separately.", action, "install")
        return (mod.title, mod.detail, action, "install")
    if mod.state != "current":
        page = "settings" if mod.state in ("newer", "unavailable") else "diagnostics"
        return mod.title, mod.detail, "Settings" if page == "settings" else "View checks", page
    selected = result.tracks[course]
    if selected.state != "verified":
        return f"Check {registry.title(course)}", selected.detail, "View tracks", "tracks"
    if result.game.state != "closed" and active.tone == "warn":
        return active.title, active.detail, "View tracks", "tracks"
    if result.game.state != "closed" and active.state == "unknown":
        return ("Check the layout in BeamNG", f"Open {registry.title(course)} in single-player Freeroam. "
                "Check the active layout in the Rubinho HUD before driving.", "How to record", "guide")
    if result.game.state != "closed" and active.state == "match":
        return ("Ready to record", f"{registry.title(course)} is active. Stop and hold the brake, "
                "then press Record in the Rubinho HUD.", "View controls", "guide")
    return ("Ready to record", f"Open {registry.title(course)} in single-player Freeroam. "
            "Press Record in the Rubinho HUD.", "How to record", "guide")
