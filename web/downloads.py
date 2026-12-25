"""Configuration downloads, vehicle mod links and the separate unlisted map."""
import hashlib
import io
import json
import re
import zipfile
from functools import lru_cache
from pathlib import Path, PurePosixPath

from shared import packages
from tracks import interlagos

MODS = Path("/downloads/mods")
MAPS = Path("/downloads/maps")
MAP_ROUTE = re.compile(r"/maps/([A-Za-z0-9_-]{22})/" + re.escape(interlagos.ARCHIVE))


def map_file(url):
    """Only serve the operator's original ZIP at a single unlisted address."""
    match = MAP_ROUTE.fullmatch(url)
    if match:
        path = MAPS / match[1] / interlagos.ARCHIVE
        if not path.parent.is_symlink() and not path.is_symlink() and path.is_file():
            return path


def byte_range(value, size):
    """Return one inclusive interval. Ignore unsupported units and multipart requests."""
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value, re.I)
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()
    start = int(first) if first else max(0, size - int(last))
    end = min(size - 1, int(last)) if first and last else size - 1
    if start > end:
        raise ValueError("Unsatisfiable range")
    return start, end


@lru_cache(maxsize=128)
def archive_digest(path, mtime_ns, size):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def mod_file(digest):
    """Only operator-reviewed files with a matching digest and license are public."""
    if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        return None
    archive = MODS / (digest + ".zip")
    license_file = MODS / (digest + ".txt")
    if archive.is_file() and license_file.is_file() and license_file.stat().st_size:
        meta = archive.stat()
        if archive_digest(archive, meta.st_mtime_ns, meta.st_size) == digest:
            return archive
    return None


def link_mods(dependencies):
    if dependencies:
        for spec in dependencies["mods"].values():
            digest = spec.get("sha256")
            spec["download"] = f"/downloads/mods/{digest}.zip" if mod_file(digest) else None


def configuration_zip(bundle, filename):
    """Keep the original vehicle folder layout, excluding even the lap JSON."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(bundle)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        pc, = (name for name in source.namelist()
               if re.fullmatch(r"vehicles/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+\.pc", name)
               and PurePosixPath(name).name == filename)
        info = str(PurePosixPath(pc).with_name(f"info_{PurePosixPath(pc).stem}.json"))
        for name in (pc, info):
            if name in source.namelist():
                target.writestr(name, source.read(name))
    return out.getvalue()


def describe(data, pc=None):
    result = dict(vehicle=data.get("vehicle"), configuration=data.get("configuration"),
                  path=data.get("vehicle_config_path"), sha256=data.get("vehicle_config_sha256"),
                  tuning=data.get("vehicle_config_effective_tuning"), game=data.get("game"),
                  dependencies=packages.dependencies(data))
    if pc:
        config = json.loads(pc)
        result.update(name=config.get("Configuration"), parts=config["parts"], overrides=config.get("vars", {}))
    return result
