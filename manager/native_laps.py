"""Import complete BeamNG saves into the existing desktop library and outbox."""
import hashlib
import json
import logging
import re
import tempfile
import time
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from beamng import lap_photo
from shared import packages, photos, recording, storage, telemetry

from recorder.inbox import ROOT
from tracks import registry

PHOTO_WAIT = 6  # seconds for BeamNG's asynchronous render
ID = re.compile(r"[0-9]{8}_[0-9]{6}_[0-9]{6}")
LOG = logging.getLogger("rubinho")


def read(path, limit):
    if path.is_symlink() or path.resolve() != path or path.stat().st_size > limit:
        raise ValueError("Unexpected native file")
    return path.read_bytes()


def picture(user, key):
    for view, suffix in (("external", ""), ("current", "_current")):
        path = user / "screenshots/rubinho" / f"rubinho_{key}{suffix}.png"
        try:
            if view == "current":
                # With rendering suspended BeamNG can flush several screenshots of a later menu.
                finish = user / ROOT / "laps" / f"{key}.json"
                if abs(path.stat().st_mtime - finish.stat().st_mtime) > PHOTO_WAIT:
                    LOG.warning("Ignoring delayed driver view for %s", key)
                    continue
            return view, photos.opaque(read(path, photos.LIMIT))
        except FileNotFoundError:
            continue
        except ValueError:
            LOG.warning("Cannot import %s", path.name)
    return "failed", None


def package(file, data, source):
    setup = recording.parse(read(source, 3 * packages.MAX_SETUP))
    name = data["vehicle_config_path"]
    if name != setup["path"]:
        raise ValueError("Wrong setup")
    pc = setup["pc"].encode()
    if hashlib.sha256(pc).hexdigest() != data["vehicle_config_sha256"]:
        raise ValueError("Changed setup")
    data["vehicle_dependencies"] = dict(mods=setup["mods"], unresolved=sorted(setup["unknown"]))
    for key in ("model_label", "config_label"):
        if setup.get(key):
            data["vehicle_dependencies"][key] = setup[key]
    share = file.with_name(file.stem + "_share.zip")
    with ZipFile(share, "w") as archive:
        # Stable member timestamps let an interrupted import resume byte for byte.
        archive.writestr(ZipInfo(file.name), json.dumps(data, separators=(",", ":")), ZIP_DEFLATED)
        archive.writestr(ZipInfo(name), pc, ZIP_DEFLATED)
        if setup.get("info"):
            path = PurePosixPath(name)
            companion = str(path.with_name(f"info_{path.stem}.json"))
            archive.writestr(ZipInfo(companion), setup["info"].encode(), ZIP_DEFLATED)
    raw, _, _, _ = packages.read_package(share.read_bytes(), recording.parse)
    file.write_bytes(raw)
    return share


def needs_copy(item, target):
    """Preflight the whole lap before exposing any new attachments."""
    try:
        if storage.linked(target):
            raise ValueError("Unexpected link in the recordings folder")
    except FileNotFoundError:
        return True
    original, staged = target.read_bytes(), item.read_bytes()
    if item.suffix == ".photo":
        original, staged = json.loads(original), json.loads(staged)
        original.pop("upload", None)
        staged.pop("upload", None)
    if original != staged:
        raise FileExistsError(f"A different {target.name} is already in your recordings folder.")
    return False


def import_one(user, source, folder, fallback, worker):
    key = source.stem
    if not ID.fullmatch(key) or source.with_suffix(".imported").exists():
        return None
    raw = read(source, packages.MAX_LAP)
    data = recording.parse(raw)
    recording.validate(data)
    if data["run_id"] != "human_native_" + key or data["schema"] != telemetry.SCHEMA:
        raise ValueError("Wrong lap ID or format")
    driver = data.get("driver") or fallback
    if isinstance(driver, str) and driver.strip() and driver.isprintable() and len(driver) <= 80:
        data["driver"] = driver.strip()
    else:
        data.pop("driver", None)
    shot = picture(user, key)
    if not shot[1] and time.time() - source.stat().st_mtime < PHOTO_WAIT:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".native-") as tmp:
        file = Path(tmp) / (data["run_id"] + ".json")
        share = None
        if data.get("vehicle_config_path"):
            try:
                share = package(file, data, source.with_suffix(".setup"))
            except (FileNotFoundError, ValueError, TypeError, KeyError, AttributeError):
                LOG.exception("Setup unavailable for %s", key)
                data.pop("vehicle_dependencies", None)
        if not share:
            file.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        view = lap_photo.save(file, shot, share)
        if shot[1] and view == "failed":
            raise OSError("Could not save the finish photo")
        # JSON is the last file committed. A retry can reuse a previous partial copy.
        assets = (share, file.with_suffix(".photo.png"), file.with_suffix(".photo"), file)
        pending = [item for item in assets if item and item.exists() and needs_copy(item, folder / item.name)]
        for item in pending:
            storage.publish_new(item, folder / item.name)
    publish = source.with_suffix(".publish")
    if worker and data.get("driver") and publish.exists() and json.loads(read(publish, 128)).get("enabled") is True:
        if not worker(data["driver"]).enqueue(folder / (share or file).name):
            raise OSError("Could not queue native lap")
    source.with_suffix(".imported").touch(exist_ok=False)
    details = [registry.metadata(registry.identify(data))["label"]]
    if not share:
        details.append("No setup")
    if view == "failed":
        details.append("No photo")
    if not data.get("driver"):
        details.append("No driver name. Kept local.")
    return " · ".join(details)


def pending(user):
    try:
        return sorted(p for p in (user / ROOT / "laps").iterdir()
                      if p.suffix == ".json" and ID.fullmatch(p.stem)
                      and not p.with_suffix(".imported").exists())
    except FileNotFoundError:
        return []
