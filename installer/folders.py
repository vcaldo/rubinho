"""Resolve the active BeamNG 0.41 user directory without creating a guessed path."""
import os
import re
import sys
from pathlib import Path


def user_folder(path):
    if not path.is_absolute() or path.name.lower() == "mods":
        return None
    for folder in (path / "current", path):
        if folder.is_dir() and (folder.name.lower() == "current" or (folder / "mods").is_dir()
                                or (folder / "settings").is_dir()):
            return folder.resolve()
    return None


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


def proton(home, compat=None):
    """Use the Windows game prefix for Steam app 284160, never a native Linux profile."""
    prefix = Path(compat) if compat else home / ".local/share/Steam/steamapps/compatdata/284160"
    local = prefix / "pfx/drive_c/users/steamuser/AppData/Local"
    return user_folder(local / "BeamNG/BeamNG.drive/current")


def detect(local=None):
    if local is None and sys.platform == "linux" and not os.getenv("LOCALAPPDATA"):
        return proton(Path.home(), os.getenv("STEAM_COMPAT_DATA_PATH"))
    base = (local or Path(os.environ.get("LOCALAPPDATA", Path.home()))) / "BeamNG"
    ini = base / "BeamNG.drive.ini"
    install = setting(ini, "installPath")
    custom = setting(ini, "userPath")
    if install:
        override = setting(Path(install) / "startup.ini", "UserPath")
        if override:
            custom = Path(install) / override
    if custom:
        return user_folder(Path(custom))
    default = base / "BeamNG.drive" / "current"
    try:
        log = (default / "beamng-launcher.log").read_text(encoding="utf-8", errors="replace")
        matches = re.findall(r"\buserpath\s*=\s*'([^']+)'", log, re.I)
        if matches:
            return user_folder(Path(matches[-1]))
    except OSError:
        pass
    return user_folder(default)


def selected(settings):
    """Honor Browse when it still resolves, otherwise defer to the launcher."""
    saved = settings.get("folder")
    return user_folder(Path(saved)) if isinstance(saved, str) and saved else None
