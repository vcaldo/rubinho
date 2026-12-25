"""Public configuration downloads and operator-approved vehicle mod links."""
import hashlib
import io
import json
import re
import zipfile
from functools import lru_cache
from pathlib import Path, PurePosixPath

from shared import packages

MODS = Path("/downloads/mods")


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
