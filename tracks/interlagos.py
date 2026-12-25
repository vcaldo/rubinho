"""Gheo Interlagos GP layout, file identity, reference and forward course rules."""
import json
import math
import os
import zipfile
import zlib
from pathlib import Path

from shared.projection import Track

LEVEL = "gheo_interlagos"
SLUG = "interlagos"
LAYOUT = "gp"
MAP_VERSION = "2026-11-18"  # last map edit in the calibrated archive
PREFIX = "gheo_interlagos"
NAME = "Gheo Interlagos"
DISTRIBUTION = "https://www.beamng.com/threads/interlagos-circuit-free.111694/"
ARCHIVE = "Gheo_Interlagos.zip"
MISSION = "gameplay/missions/gheo_interlagos/timeTrial/001-InterlagosGPTT/race.race.json"
ROADS = "main/MissionGroup/Objs/aiRoads/items.level.json"
MAX_LAYOUT_BYTES = 2 * 1024**2  # bytes per road or mission JSON
DEFAULT_MOD = Path(os.path.expandvars(r"%LOCALAPPDATA%\BeamNG\BeamNG.drive\current\mods")) / ARCHIVE
BASE = "levels/Gheo_Interlagos/"
REFERENCE = Path(__file__).with_name("interlagos.json")
# Gheo GP time trial, race.race.json, startNode 5. The gate uses the horizontal normal.
GP_REFERENCE = "001-InterlagosGPTT/startNode/5"
GP_GATE = dict(x=-479.49047851562, y=-272.35830688477, z=137.07734680176,  # m
               dir=dict(x=0.24682676589758, y=-0.96859176951995, z=0.030108664114353))
GP_LENGTH = 4309.945  # m along REFERENCE, for the minimum lap distance
GATE_HALF_WIDTH = 17.5  # m on each side of the GP gate
SHORT_START = 1080  # m before the GP line
CHECKPOINTS = 11  # required ordered stations between the two crossings
CHECKPOINT_RADIUS = 45  # m from the painted centreline
EDGE_SEARCH = 4  # sections on either side, as in the original GP calibration
GROUPS = ("GP", "CART1", "GPCHICANE")
SIGNATURES = {
    BASE + "info.json": "eca8b544548e08b449ee74db468c0a8c6cee8425",
    BASE + ROADS: "b5a4eafcef4ba3ce2800aa5c44fd5557b4bec7f5",
    MISSION: "502572bc598c06a036ead0dba5768e4f40a70034",
    BASE + "main/MissionGroup/LAYOUTS/items.level.json": "e9b0c325b1278630a40f55672d921d59157e737d",
    BASE + "main/MissionGroup/Objs/DAEs/items.level.json": "0b9bebc6ddadaed242866dcb4f4f43f5df5b8d80",
    BASE + "art/shapes/nocol/nocol.cdae": "f59583901cc73e432825d1240314f4b1016820e2",
    BASE + "art/shapes/nocol/roadln_ALPH.dds": "ad82f678afcce78b2b7f35c17a06e0b3179e3714",
    BASE + "art/shapes/base/base.cdae": "cdc9560bbb2638f2daa476bb655afad949d095cc",
}
START_RADIUS = 20  # m from the GP timing node to the first and last samples
START_HALF_WIDTH = 12  # m, GP gate half-width plus room for the car and sample spacing
GATE_TOLERANCE = 1  # m of longitudinal tolerance for samples near the timing plane


SECTORS = (
    (0, 360, "1", "First left"),
    (360, 460, "2", "Right switchback"),
    (460, 1200, "3", "Long left and back straight"),
    (1200, 1450, "4", "Downhill left"),
    (1450, 1800, "5", "Lake exit"),
    (1800, 2180, "6–7", "Double right"),
    (2180, 2340, "8", "Tight right"),
    (2340, 2530, "9", "Long left"),
    (2530, 2800, "10", "Right hairpin"),
    (2800, 3050, "11", "Downhill sweep"),
    (3050, 3290, "12", "Uphill exit"),
    (3290, 3800, "13–14", "Climb"),
    (3800, 4310, "15", "Finish straight"),
)  # m along the dashboard reference, informal corner groups
BRAKE = 0.1  # fraction of applied pedal travel
THROTTLE = 0.9  # fraction of applied pedal travel


def viewer_data(course):
    return dict(course.as_dict(), level=LEVEL, name=NAME, gateHalfWidth=GATE_HALF_WIDTH)


def calibration():
    data = json.loads(REFERENCE.read_bytes())
    return Track(data["sections"], data["outlines"], level=LEVEL, layout=LAYOUT)


def calibrated(archive, data):
    return all(archive.getinfo(BASE + k).CRC == v for k, v in data["files"].items())


def roads_forward(archive):
    if archive.getinfo(BASE + ROADS).file_size > MAX_LAYOUT_BYTES:
        raise ValueError("Unexpected road data")
    items = archive.read(BASE + ROADS)
    roads = {r.get("name"): r["nodes"] for r in map(json.loads, items.splitlines()) if "nodes" in r}
    # AI road links run opposite the recorded racing direction.
    return list(reversed(roads["aiRoad"] + roads["aiRoadTen"]))


def load_track(mod=DEFAULT_MOD):
    """Only trust calibrated lines if the corresponding shapes and placements still match."""
    try:
        with zipfile.ZipFile(mod) as archive:
            road = roads_forward(archive)
            data = json.loads(REFERENCE.read_bytes())
            if calibrated(archive, data):
                return Track(data["sections"], data["outlines"], road, level=LEVEL, layout=LAYOUT)
            return Track([], {}, road)
    except (OSError, EOFError, zlib.error, KeyError, TypeError, ValueError, AttributeError, RuntimeError, zipfile.BadZipFile):
        return Track([], {}, [])


def validate_gp(positions, heading):
    """Check the seam against the GP gate and wind once around the GP reference."""
    origin = tuple(GP_GATE[k] for k in "xyz")
    forward = GP_GATE["dir"]["x"], GP_GATE["dir"]["y"]
    first, last = positions[0], positions[-1]
    start_side, end_side = [sum((p[i] - origin[i]) * forward[i] for i in range(2))
                            for p in (first, last)]
    lateral = max(abs((p[0] - origin[0]) * forward[1] - (p[1] - origin[1]) * forward[0])
                  for p in (first, last))
    if (max(math.dist(p, origin) for p in (first, last)) > START_RADIUS
            or lateral > START_HALF_WIDTH
            or start_side < -GATE_TOLERANCE or end_side > GATE_TOLERANCE):
        raise ValueError("the trace must start and finish at the Gheo Interlagos GP timing line")
    if sum(a * b for a, b in zip(heading, forward)) <= 0:
        raise ValueError("the initial heading must face forward at the GP timing line")

    reference = calibration()
    stations = []
    for x, y, _ in positions:
        projection = reference.locate(x, y)
        if projection is None:
            raise ValueError("the trace leaves the Gheo Interlagos GP reference")
        stations.append(projection[1])
    advance = sum(math.remainder(b - a, reference.length)
                  for a, b in zip(stations, stations[1:] + stations[:1]))
    if not math.isclose(advance, reference.length, abs_tol=1):
        raise ValueError("the trace must cover one forward Gheo Interlagos GP lap")
