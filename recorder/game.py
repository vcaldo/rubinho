"""Keep the mod archive stable while BeamNG has its UI files mounted."""
import csv
import os
import subprocess
import sys
from pathlib import Path, PureWindowsPath

TIMEOUT = 5  # seconds to obtain the Windows process list
IMAGES = {"beamng.drive.exe", "beamng.drive.x64.exe", "beamng.drive.x64"}


class GameOpenError(OSError):
    """The game is open or its state cannot be verified."""


def windows_images():
    # The MCP port can be closed during native recording or multiplayer.
    tool = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
    output = subprocess.check_output(
        [tool, "/FO", "CSV", "/NH"], timeout=TIMEOUT, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW)
    return [row[0].lower() for row in csv.reader(output.decode(errors="replace").splitlines())
            if len(row) >= 2 and row[1].isdigit()]


def proton_images(proc=Path("/proc")):
    # Wine can rename the main thread. Its first argument still names the Windows executable.
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            with (entry / "cmdline").open("rb") as stream:
                image = stream.read(4096).partition(b"\0")[0]
        except (FileNotFoundError, ProcessLookupError):
            continue
        if image:
            yield PureWindowsPath(os.fsdecode(image)).name.lower()


def process_images():
    if os.name == "nt":
        return windows_images()
    if sys.platform == "linux":
        return list(proton_images())
    raise OSError("Unsupported platform")


def is_open():
    """Keep unknown process state distinct from a running game in the manager."""
    try:
        images = process_images()
        if not images:
            raise OSError("Empty process list")
    except (OSError, KeyError, subprocess.SubprocessError, csv.Error) as exc:
        raise GameOpenError("Could not check whether BeamNG is open. Mod unchanged.") from exc
    return bool(IMAGES.intersection(images))


def require_closed():
    if is_open():
        raise GameOpenError("Close BeamNG and its launcher before installing the mod. Mod unchanged.")
