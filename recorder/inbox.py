"""Shared inbox paths and capture-time publication preference."""
import json
from pathlib import Path

from beamng import lap_photo

ROOT = Path("settings/rubinho")


def preference(user, enabled):
    root = user / ROOT
    root.mkdir(parents=True, exist_ok=True)
    lap_photo.atomic(root / "publish.json", json.dumps(dict(enabled=enabled)).encode())
