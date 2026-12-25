"""Read recorder packages in memory. Only publish validated, named members."""
import hashlib
import io
import json
import re
import stat
import zipfile
import zlib
from functools import lru_cache
from pathlib import Path, PurePosixPath

MODS = Path("/downloads/mods")
MAX_SETUP = 1024**2  # bytes for each vehicle file
MAX_LAP = 48 * 1024**2  # uncompressed telemetry bytes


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


def dependencies(data):
    result = data.get("vehicle_dependencies")
    if result is None:
        return None
    mods, unresolved = result["mods"], result["unresolved"]
    if not isinstance(mods, dict) or not isinstance(unresolved, list):
        raise ValueError
    for key in ("model_label", "config_label"):
        if key in result and (not isinstance(result[key], str) or len(result[key]) > 200):
            raise ValueError
    if not all(isinstance(part, str) for part in unresolved):
        raise ValueError
    for name, spec in mods.items():
        if not isinstance(spec, dict) or "/" in name or "\\" in name:
            raise ValueError
        if not isinstance(spec["title"], str) or not isinstance(spec["parts"], list):
            raise ValueError
        if not all(isinstance(part, str) for part in spec["parts"]):
            raise ValueError
        if "resource_id" in spec and type(spec["resource_id"]) is not int:
            raise ValueError
        if "version" in spec and not isinstance(spec["version"], str):
            raise ValueError
        digest = spec.get("sha256")
        if digest is not None and not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError
        spec["download"] = f"/downloads/mods/{digest}.zip" if mod_file(digest) else None
    return result


def read_package(raw, parse):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) not in (2, 3):
                raise ValueError
            for member in members:
                if (member.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
                        or member.flag_bits & 1 or member.orig_filename != member.filename
                        or stat.S_ISLNK(member.external_attr >> 16)):
                    raise ValueError
            laps = [m for m in members if re.fullmatch(r"[a-zA-Z0-9_-]{1,120}\.json", m.filename)]
            if len(laps) != 1 or laps[0].file_size > MAX_LAP:
                raise ValueError
            lap = archive.read(laps[0])
            data = parse(lap)
            model, path = data["vehicle"], data["vehicle_config_path"]
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", model) or not re.fullmatch(
                    rf"vehicles/{model}/[a-zA-Z0-9_-]{{1,120}}\.pc", path):
                raise ValueError
            companion = f"vehicles/{model}/info_{PurePosixPath(path).stem}.json"
            expected = {laps[0].filename, path}
            if len(members) == 3:
                expected.add(companion)
            if set(archive.namelist()) != expected:
                raise ValueError
            if any(m.file_size > MAX_SETUP for m in members if m != laps[0]):
                raise ValueError
            pc = archive.read(path)
            if hashlib.sha256(pc).hexdigest() != data["vehicle_config_sha256"]:
                raise ValueError
            config = parse(pc)
            if config["format"] != 2 or config["model"] != model or not isinstance(config["parts"], dict):
                raise ValueError
            if not config["parts"] or not all(isinstance(p, str) for p in config["parts"].values()):
                raise ValueError
            if not isinstance(config.get("vars", {}), dict) or not all(
                    type(v) in (float, int) for v in config.get("vars", {}).values()):
                raise ValueError
            if not isinstance(config.get("Configuration", ""), str):
                raise ValueError
            if companion in expected:
                info = parse(archive.read(companion))
                if not isinstance(info, dict) or info.get("Configuration") != config.get("Configuration"):
                    raise ValueError
            if not isinstance(data.get("vehicle_config_effective_tuning"), dict):
                raise ValueError
            # Rebuild from the approved names, dropping extra fields, comments and embedded payloads.
            clean = io.BytesIO()
            with zipfile.ZipFile(clean, "w", zipfile.ZIP_DEFLATED) as output:
                for member in members:
                    output.writestr(member.filename, archive.read(member))
            return lap, data, pc, clean.getvalue()
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error, OSError) as exc:
        raise ValueError("Invalid package") from exc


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
                  dependencies=dependencies(data))
    if pc:
        config = json.loads(pc)
        result.update(name=config.get("Configuration"), parts=config["parts"], overrides=config.get("vars", {}))
    return result
