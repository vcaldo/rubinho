"""Look up a calibrated layout without guessing from filenames or driving speeds."""
import hashlib
import json
import math
from bisect import bisect_left
from functools import lru_cache

from shared.projection import END_MARGIN, MARGIN, Track
from . import gp_strecke, interlagos, marina_bay, nordschleife, spa, suzuka

COURSES = (interlagos, spa, suzuka, marina_bay, gp_strecke, nordschleife)
DEFAULT = interlagos  # the only course in the archive before layout IDs
MAX_LAYOUT_BYTES = 2 * 1024**2  # bytes per road or mission JSON
MAX_MEMBER_BYTES = 96 * 1024**2  # bytes per compressed scene member after expansion
GATE_EPSILON = .00001  # coordinate precision of the native JSON writer
ROLLING = .5  # m/s at the opening crossing, above the stationary tolerance


class UnsupportedCourse(ValueError):
    """A recording or selection has no matching calibrated course."""


def resolve(level, layout):
    for course in COURSES:
        if (level, layout) == (course.LEVEL, course.LAYOUT):
            return course
    raise UnsupportedCourse("Unsupported track or layout")


def identify(data):
    """Only legacy Interlagos files may omit the layout and calibrated release."""
    level = data.get("level", DEFAULT.LEVEL)
    if not isinstance(level, str):
        raise ValueError("Invalid level")
    if "layout" not in data and "map_version" not in data:
        if level.lower() == DEFAULT.LEVEL and data.get("reference") not in (
                c.GP_REFERENCE for c in COURSES if c is not DEFAULT):
            return DEFAULT
        raise UnsupportedCourse("Missing track layout or map version")
    course = resolve(level.lower(), data.get("layout"))
    if ("level" not in data or data.get("map_version") != course.MAP_VERSION
            or data.get("reference") != course.GP_REFERENCE):
        raise UnsupportedCourse("Unsupported map version or timing reference")
    gate = data.get("gate")
    for group in (None, "dir"):
        expected = course.GP_GATE if not group else course.GP_GATE[group]
        actual = gate if not group else gate.get(group)
        if not isinstance(actual, dict) or any(
                type(actual.get(k)) not in (int, float)
                or not math.isclose(actual[k], expected[k], abs_tol=GATE_EPSILON) for k in "xyz"):
            raise UnsupportedCourse("Incorrect timing gate for the selected layout")
    return course


def layout_name(course):
    return getattr(course, "LAYOUT_NAME", course.LAYOUT.upper())


def title(course):
    return f"{course.NAME} {layout_name(course)}"


def metadata(course):
    return dict(level=course.LEVEL, layout=course.LAYOUT, map_version=course.MAP_VERSION,
                name=course.NAME, label=f"{course.NAME} · {layout_name(course)}")


@lru_cache(maxsize=len(COURSES))
def calibration(course):
    data = json.loads(course.REFERENCE.read_bytes())
    return Track(data["sections"], data["outlines"], level=course.LEVEL,
                 layout=course.LAYOUT, heights=data.get("heights"), edge_search=course.EDGE_SEARCH,
                 stacked=getattr(course, "STACKED", False), end_margin=getattr(course, "END_MARGIN", END_MARGIN))


def viewer_data(course):
    return dict(calibration(course).as_dict(), **metadata(course), gateHalfWidth=course.GATE_HALF_WIDTH)


@lru_cache(maxsize=len(COURSES))
def checkpoints(course):
    """Preserve the exact original Interlagos indices, including nonuniform spacing."""
    track = calibration(course)
    if hasattr(course, "STATIONS"):
        stations = [seg[-1] for seg in track.segments]
        indices = [bisect_left(stations, s) for s in course.STATIONS]
    else:
        indices = [len(track.sections) * i // (course.CHECKPOINTS + 1)
                   for i in range(1, course.CHECKPOINTS + 1)]
    return [list(track.segments[i][:2]) for i in indices]


def identity(course):
    return dict(**metadata(course), groups=course.GROUPS, signatures=course.SIGNATURES,
                mission=course.MISSION, choice=getattr(course, "CHOICE", False))


def native_spec(course):
    track = calibration(course)
    return dict(**identity(course), gate=course.GP_GATE, length=course.GP_LENGTH, reference=course.GP_REFERENCE,
                halfWidth=course.GATE_HALF_WIDTH, checkpoints=checkpoints(course), radius=course.CHECKPOINT_RADIUS,
                sections=track.sections, heights=track.heights, stacked=track.stacked,
                margin=MARGIN, edgeSearch=track.edge_search, endMargin=track.end_margin)


def verify_layout(archive, course):
    """Check the painted geometry, scene transforms, navigation and actual timing node."""
    data = json.loads(course.REFERENCE.read_bytes())
    if (archive.getinfo(course.MISSION).file_size > MAX_LAYOUT_BYTES
            or archive.getinfo(course.BASE + course.ROADS).file_size > MAX_LAYOUT_BYTES
            or not all(archive.getinfo(course.BASE + name).CRC == crc for name, crc in data["files"].items())):
        raise ValueError("Incompatible GP layout")
    # Check the same VFS members as the HUD, including the rest of the mission and layout groups.
    filenames = [name.casefold() for name in archive.namelist()]
    for path, digest in course.SIGNATURES.items():
        if filenames.count(path.casefold()) != 1 or archive.getinfo(path).file_size > MAX_MEMBER_BYTES:
            raise ValueError("Missing or ambiguous map file")
        with archive.open(path) as member:
            if hashlib.file_digest(member, "sha1").hexdigest() != digest:
                raise ValueError("Unrecognized map release")
    if hasattr(course, "roads_forward") and not course.roads_forward(archive):
        raise ValueError("Missing road guide")
    race = json.loads(archive.read(course.MISSION))
    start = int(course.GP_REFERENCE.rsplit("/", 1)[1])
    node = next((p for p in race["pathnodes"] if p["oldId"] == start), None)
    if (race["startNode"] != start or not node or node["pos"] != [course.GP_GATE[k] for k in "xyz"]
            or node["normal"] != [course.GP_GATE["dir"][k] for k in "xyz"]):
        raise ValueError("Incompatible GP gate")
