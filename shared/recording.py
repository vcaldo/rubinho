"""Validate recordings and compute the same lap fingerprint on desktop and server."""
import hashlib
import json
import math
import re

from tracks import registry
from . import packages
from .telemetry import SCHEMA


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError
    return float(value) or 0.0


def parse(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object,
                      parse_constant=number, parse_float=lambda s: number(float(s)))


def validate(raw):
    lap = parse(raw) if isinstance(raw, bytes) else raw
    info, path = lap["info"], lap["path"]
    if set(info) != {"time_s", "distance_m", "top_speed_kmh", "points"}:
        raise ValueError
    setup = set(lap) - {"info", "path"}
    simulation = lap.get("schema") == SCHEMA
    if simulation:
        registry.identify(lap)
        if "track_exit" in lap and not isinstance(lap["track_exit"], bool):
            raise ValueError("Invalid track exit flag")
        if (lap["source"] != "human" or lap["clock"] != "simulation"
                or not isinstance(lap["level"], str)
                or lap["start"] not in (("rolling", "standing") if "layout" in lap else ("rolling",))):
            raise ValueError
        setup -= {"schema", "source", "clock", "level", "layout", "map_version", "start", "run_id", "lap", "game",
                  "configuration", "transmission", "units", "reference", "gate", "entry", "driver",
                  "vehicle_dependencies", "track_exit"}
        packages.dependencies(lap)
    if simulation and setup == {"vehicle"}:
        if not isinstance(lap["vehicle"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", lap["vehicle"]):
            raise ValueError
    elif setup:
        legacy = {"vehicle", "vehicle_config_path"}
        if setup not in (legacy, legacy | {"vehicle_config_sha256", "vehicle_config_effective_tuning"}):
            raise ValueError
        model = lap["vehicle"]
        if not isinstance(model, str) or not model or model in (".", "..") or "/" in model or "\\" in model:
            raise ValueError
        if not re.fullmatch(rf"vehicles/{re.escape(model)}/[\w-]+\.pc", lap["vehicle_config_path"]):
            raise ValueError
    if "vehicle_config_sha256" in setup:
        if not re.fullmatch("[a-f0-9]{64}", lap["vehicle_config_sha256"]):
            raise ValueError
        tuning = lap["vehicle_config_effective_tuning"]
        if not isinstance(tuning, dict):
            raise ValueError
        for value in tuning.values():
            number(value)
    if not isinstance(path, list) or len(path) < 2:
        raise ValueError
    if type(info["points"]) is not int or info["points"] != len(path):
        raise ValueError
    duration, length, peak = (number(info[k]) for k in ("time_s", "distance_m", "top_speed_kmh"))
    first = path[0]
    if "layout" in lap and lap["start"] != ("rolling" if number(first["v"]) >= registry.ROLLING else "standing"):
        raise ValueError("Inconsistent start type")
    for key in ("dir", "up"):
        if set(first[key]) != set("xyz"):
            raise ValueError
        for axis in "xyz":
            number(first[key][axis])
    digest = hashlib.sha256()
    previous = None
    distance = speed = last = 0.0
    for i, point in enumerate(path):
        if simulation:
            if not isinstance(point["wheels"], dict):
                raise ValueError
        elif set(point) != ({"x", "y", "z", "t", "v"} if i else {"x", "y", "z", "t", "v", "dir", "up"}):
            raise ValueError
        x, y, z, t, v = (number(point[k]) for k in "xyztv")
        if t < last or (not i and t != 0) or v < 0:
            raise ValueError
        if previous is not None:
            distance += math.dist(previous, (x, y, z))
        previous, last, speed = (x, y, z), t, max(speed, v)
        digest.update(repr((x, y, z, t, v)).encode())
    # Account for rounding of individual coordinates and the summary.
    if (duration <= 0 or length <= 0 or peak < 0 or distance <= 0
            or abs(last - duration) > .00056 or abs(speed * 3.6 - peak) > .052
            or abs(distance - length) > .051 + .00174 * len(path)):
        raise ValueError
    return digest.hexdigest(), duration, length, peak, len(path), "simulation" if simulation else "wall"
