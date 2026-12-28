"""Version of the local Rubinho distribution."""
import re

VERSION = "2.1.3"
LINUX_ARCHIVE = "Rubinho-Installer-Linux-x86_64.tar.gz"
WINDOWS_PORTABLE = "Rubinho-Lap-Recorder-Windows-x64.zip"


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", value):
        raise ValueError("Invalid version")
    return tuple(map(int, value.split(".")))
