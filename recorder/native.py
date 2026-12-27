"""Build and install the native mod with the shared measurement and snapshot code."""
import json
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZipInfo

from beamng.lab import LAPLAB
from beamng import lap_photo, outlap
from shared import release, storage, telemetry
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
VERSION_FILE = "rubinho-recorder.version"
VERSION_LIMIT = 18  # bytes, including newline after three five-digit components
INTERLAGOS_START_Z = 109.27314  # m, nearest calibrated AI road node at the 1,080 m start


@dataclass(frozen=True)
class ModCheck:
    state: str
    message: str
    installed_version: str | None = None

    @property
    def can_install(self):
        return self.state in ("missing", "outdated", "unknown")


def layout_guard(course):
    """Run the same VFS and scene checks before moving a car from the desktop."""
    spec = json.dumps(dict(courses=[registry.identity(course)]), separators=(",", ":"), ensure_ascii=False)
    return f"""
local nativeSpec = jsonDecode([=[{spec}]=])
local courseRules = (function()
{COURSE.read_text(encoding="utf-8")}
end)()
local requested = nativeSpec.courses[1]
if requested.choice then
  local hud = extensions.rubinhoRecorder
  if not hud or not hud.state or hud.state().layout ~= requested.layout then
    return 'Select the same layout in the Rubinho HUD'
  end
  courseRules.choose(requested.layout)
end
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


def local_payload():
    try:
        return payload()
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Bundled Rubinho mod {release.VERSION} is unavailable or invalid.") from error


def mod_version(archive):
    with archive.open(VERSION_FILE) as entry:
        data = entry.read(VERSION_LIMIT + 1)
    if len(data) > VERSION_LIMIT:
        raise ValueError("Invalid version")
    name = data.decode("ascii").removesuffix("\n")
    return name, release.version(name)


def check_archive(target, files):
    bundled = release.VERSION
    try:
        with ZipFile(target) as archive:
            if archive.comment != MARKER:
                return ModCheck("invalid", f"Different mod at {target}. Move it before installing.")
            names = archive.namelist()
            if len(names) != len(set(names)) or not set(FILES).issubset(names):
                return ModCheck("invalid", f"Invalid Rubinho mod at {target}. Move it before installing.")
            contents = {key: archive.read(key).replace(b"\r\n", b"\n") for key in FILES}
            same_payload = contents == files and set(names) <= {*FILES, VERSION_FILE}
            if VERSION_FILE not in names:
                if same_payload:
                    return ModCheck("current", f"Rubinho mod is up to date. Unversioned files match bundled {bundled}.")
                return ModCheck("unknown", f"Rubinho mod version unknown. Bundled version is {bundled}.")
            try:
                installed, number = mod_version(archive)
            except ValueError:
                return ModCheck("unknown", f"Rubinho mod version unknown. Bundled version is {bundled}.")
    except FileNotFoundError:
        return ModCheck("missing", f"Rubinho mod is missing. Bundled version is {bundled}.")
    except (BadZipFile, EOFError, RuntimeError, UnicodeError, zlib.error):
        return ModCheck("invalid", f"Invalid Rubinho mod at {target}. Move it before installing.")
    except OSError:
        return ModCheck("invalid", f"Cannot read the installed Rubinho mod at {target}.")

    local = release.version(bundled)
    if number < local:
        return ModCheck("outdated", f"Rubinho mod {installed} is out of date. Bundled version is {bundled}.", installed)
    if number > local:
        return ModCheck("newer", f"Rubinho mod {installed} is newer than bundled {bundled}.", installed)
    if same_payload:
        return ModCheck("current", f"Rubinho mod {installed} is up to date.", installed)
    return ModCheck("unknown", f"Rubinho mod {installed} differs from the bundled files.", installed)


def check(folder):
    try:
        files = local_payload()
    except ValueError as error:
        return ModCheck("unavailable", str(error))
    return check_archive(folder / "mods" / NAME, files)


def verify(folder):
    status = check(folder)
    if status.state != "current":
        raise ValueError(status.message)
    return status.message


def install(folder, *, report=None, replace_unknown=True):
    if not folder.is_dir() or folder.name.lower() == "mods":
        raise ValueError("Select the active BeamNG user folder, one level above mods.")
    files = local_payload()
    mods = folder / "mods"
    target = mods / NAME
    status = check_archive(target, files)
    if status.state == "current":
        return status.message
    if not status.can_install:
        raise ValueError(status.message)
    if status.state == "unknown" and not replace_unknown:
        raise ValueError("Recorder version unknown. Review the existing ZIP before reinstalling in Rubinho.")
    if report:
        report(status.message)
    # Replacing a mounted ZIP can make ui/apps.lua read a nil appData.
    game.require_closed()
    mods.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".rubinho-") as stage:
        archive = Path(stage) / NAME
        # Fixed entries and stored bytes give both platforms the same release digest.
        with ZipFile(archive, "w") as package:
            package.comment = MARKER
            for name, content in {**files, VERSION_FILE: (release.VERSION + "\n").encode("ascii")}.items():
                entry = ZipInfo(name)
                entry.create_system = 0
                package.writestr(entry, content)
        if check_archive(target, files) != status:
            raise ValueError("The installed mod changed. Check again before installing.")
        game.require_closed()
        if status.state == "missing":
            storage.publish_new(archive, target)
        else:
            archive.replace(target)
    return f"Rubinho mod {release.VERSION} installed. Restart BeamNG and search Controls for Rubinho."
