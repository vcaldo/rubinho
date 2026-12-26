"""Build and install the native mod with the shared measurement and snapshot code."""
import json
import tempfile
import zlib
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZipInfo

from beamng.lab import LAPLAB
from beamng import lap_photo, outlap
from shared import telemetry
from beamng import vehicle_config
from tracks import registry
from . import game

SOURCE = Path(__file__).resolve().parent / "mod"
COURSE = SOURCE.parent / "course.lua"
NAME = "RubinhoRecorder.zip"
FILES = (
    "lua/ge/extensions/rubinhoRecorder.lua",
    "lua/ge/extensions/core/input/actions/rubinho.json",
    "ui/modules/apps/RubinhoRecorder/app.json",
    "ui/modules/apps/RubinhoRecorder/app.js",
)
MARKER = b"Rubinho Lap Recorder"
INTERLAGOS_START_Z = 109.27314  # m, nearest calibrated AI road node at the 1,080 m start


def layout_guard(course):
    """Run the same VFS and scene checks before moving a car from the desktop."""
    spec = json.dumps(dict(courses=[registry.identity(course)]), separators=(",", ":"), ensure_ascii=False)
    return f"""
local nativeSpec = jsonDecode([=[{spec}]=])
local courseRules = (function()
{COURSE.read_text(encoding="utf-8")}
end)()
local verified, problem = courseRules.current()
if not verified then return problem end
"""


def native_source():
    """Bundle the same measurement, setup and render code used by the desktop."""
    courses = []
    for course in registry.COURSES:
        start = outlap.gp_guide(course.SHORT_START, course)
        if course is registry.interlagos:
            # The installer builds the mod without access to the map ZIP.
            start["z"] = INTERLAGOS_START_Z
        courses.append(dict(registry.native_spec(course), shortStart=start))
    settings = dict(courses=courses, rolling=registry.ROLLING,
                    spawn=dict(speed=outlap.SPAWN_SPEED, settle=outlap.SPAWN_SETTLE,
                               tolerance=outlap.SPAWN_TOLERANCE, dot=outlap.SPAWN_DOT),
                    units=telemetry.HUMAN_UNITS, schema=telemetry.SCHEMA)
    render = lap_photo.RENDER_TEMPLATE.replace("%(vehicle)d", "vehicle").replace(
        "'rubinho_%(name)s'", "'rubinho_' .. id")
    for axis in "xyz":
        render = render.replace("GATE_" + axis.upper(), "gate." + axis)
    return f"""
local nativeSpec = jsonDecode([=[{json.dumps(settings, separators=(",", ":"), sort_keys=True, ensure_ascii=False)}]=])
local courseRules = (function()
{COURSE.read_text(encoding="utf-8")}
end)()
local function newLab()
{LAPLAB.read_text(encoding="utf-8")}
end
local function snapshot(expectedId, expectedModel, name)
local backup, tolerance = false, {vehicle_config.TUNING_TOLERANCE}
{vehicle_config.SAVE_CONFIG}
end
local function inventory()
{vehicle_config.PART_SOURCES}
end
local function photograph(vehicle, id, gate)
{render}
end
""".encode()


def payload():
    files = {name: (SOURCE / name).read_bytes().replace(b"\r\n", b"\n") for name in FILES}
    files[FILES[0]] = native_source() + files[FILES[0]]
    return files


def matches(archive, files):
    return (archive.comment == MARKER and sorted(archive.namelist()) == sorted(files)
            and all(archive.read(k).replace(b"\r\n", b"\n") == v for k, v in files.items()))


def verify(folder):
    try:
        with ZipFile(folder / "mods" / NAME) as archive:
            if not matches(archive, payload()):
                raise ValueError("Install the current Rubinho mod.")
    except (BadZipFile, EOFError, RuntimeError, zlib.error) as error:
        raise ValueError("Invalid Rubinho mod.") from error


def install(folder):
    if not folder.is_dir() or folder.name.lower() == "mods":
        raise ValueError("Select the active BeamNG user folder, one level above mods.")
    files = payload()
    mods = folder / "mods"
    target = mods / NAME
    update = target.exists()
    if update:
        try:
            with ZipFile(target) as old:
                if old.comment != MARKER:
                    raise ValueError(f"Different mod at {target}. Move it before installing.")
                if matches(old, files):
                    return "Rubinho recorder already installed."
        except (BadZipFile, EOFError, RuntimeError, zlib.error) as error:
            raise ValueError(f"Invalid ZIP at {target}. Move it before installing.") from error
    # Replacing a mounted ZIP can make ui/apps.lua read a nil appData.
    game.require_closed()
    mods.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".rubinho-") as stage:
        archive = Path(stage) / NAME
        # Fixed entries and stored bytes give both platforms the same release digest.
        with ZipFile(archive, "w") as package:
            package.comment = MARKER
            for name, content in files.items():
                entry = ZipInfo(name)
                entry.create_system = 0
                package.writestr(entry, content)
        game.require_closed()
        if update:
            archive.replace(target)
        else:
            archive.rename(target)
    return "Rubinho recorder installed. Restart BeamNG and search Controls for Rubinho."
