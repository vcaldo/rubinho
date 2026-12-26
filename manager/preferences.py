"""Persist the GUI choices while retaining legacy fields and explicit publication consent."""
import json
from pathlib import Path

from beamng import lap_photo
from manager.desktop import driver_names
from recorder import inbox
from shared import storage
from tracks import registry


class Preferences:
    def __init__(self, locations, *, read=True):
        self.path = locations.config / "desktop.json"
        self.original = storage.read_settings(self.path, locations.legacy / self.path.name) if read else {}
        names = driver_names(self.original.get("author"), [])
        self.author = names[0] if names else ""
        self.authors = driver_names(self.author, self.original.get("authors"))
        self.upload = self.original.get("upload") is True
        manual = self.original.get("folder")
        self.manual = manual if isinstance(manual, str) else ""
        self.course = next((course for course in registry.COURSES
                            if self.original.get("course") == [course.LEVEL, course.LAYOUT]), None)

    def save(self, **changes):
        settings = {**self.original, **changes}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lap_photo.atomic(self.path, json.dumps(settings, ensure_ascii=False, indent=2).encode())
        self.original = settings
        for key, value in changes.items():
            if key == "course":
                self.course = registry.resolve(*value)
            elif key == "folder":
                self.manual = value
            else:
                setattr(self, key, value)

    def save_driver(self, text):
        author = text.strip()
        if author and not driver_names(author, []):
            raise ValueError("Use up to 80 printable characters or leave the name blank.")
        self.save(author=author, authors=driver_names(author, self.authors))


def capture_choice(folder: Path):
    try:
        data = storage.read_settings(folder / inbox.ROOT / "publish.json")
    except (OSError, ValueError, RecursionError):
        return None
    return data.get("enabled") is True
