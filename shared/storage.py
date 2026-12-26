"""Per-user desktop storage. Resolving a path or reading a preference never writes."""
import ctypes
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    data: Path
    config: Path
    state: Path
    cache: Path
    home: Path

    @property
    def recordings(self):
        return self.data / "recordings"

    @property
    def log(self):
        return self.state / "logs" / "recorder.log"

    @property
    def legacy(self):
        return self.home / ".rubinho"


def paths(home=None, env=None, windows=None):
    home = home or Path.home()
    env = os.environ if env is None else env

    def base(key, default):
        path = Path(env.get(key, ""))
        return path if path.is_absolute() else home / default

    if windows is None:
        windows = os.name == "nt"
    if windows:
        root = base("LOCALAPPDATA", "AppData/Local") / "Rubinho"
        return Paths(root / "data", root / "config", root / "state", root / "cache", home)
    return Paths(base("XDG_DATA_HOME", ".local/share") / "rubinho",
                 base("XDG_CONFIG_HOME", ".config") / "rubinho",
                 base("XDG_STATE_HOME", ".local/state") / "rubinho",
                 base("XDG_CACHE_HOME", ".cache") / "rubinho", home)


def windows_desktop(home):
    # The 1.x recorder used the shell Desktop, including redirected OneDrive folders.
    def shell_folder(key):
        value = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, key, None, 0, value) == 0:
            return Path(value.value)

    if shell_folder(0x28) == home:
        return shell_folder(0x10)


def old_libraries(locations, env=None, windows=None):
    env = os.environ if env is None else env
    home = locations.home
    desktops = [home / "Desktop"]
    if windows is None:
        windows = os.name == "nt"
    if windows:
        desktops.append(windows_desktop(home))
        for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            if env.get(name):
                desktops.append(Path(env[name]) / "Desktop")
    else:
        user_dirs = locations.config.parent / "user-dirs.dirs"
        try:
            for line in user_dirs.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                if key.strip() == "XDG_DESKTOP_DIR":
                    desktops.append(Path(value.strip().strip('"').replace("$HOME", str(home))))
        except FileNotFoundError:
            pass
    return tuple(dict.fromkeys(d / "rubinho-laps" for d in desktops if d and d.is_absolute()))


def linked(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        return True
    tag = getattr(info, "st_reparse_tag", 0)
    # OneDrive Files On-Demand placeholders are ordinary files when read. Never
    # follow a junction, symlink or an unrecognized filesystem redirect.
    cloud = tag & 0xFFFF0FFF == 0x9000001A
    return not cloud and bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def publish_new(staged, destination):
    """Make a complete sibling visible in one step and never replace a concurrent file."""
    if os.name == "nt":
        staged.rename(destination)
    else:
        os.link(staged, destination)


def read_settings(file, legacy=None):
    """Allow headless setup and the CLI to read old preferences before the first GUI launch."""
    try:
        raw = file.read_bytes()
    except FileNotFoundError:
        return read_settings(legacy) if legacy else {}
    settings = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(settings, dict):
        raise ValueError("Invalid settings file")
    return settings


USER = paths()
