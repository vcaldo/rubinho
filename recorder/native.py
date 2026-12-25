"""Build and install the native mod with the shared measurement and snapshot code."""
import json
import tempfile
import zlib
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from beamng.lab import LAPLAB
from beamng import lap_photo
from shared import telemetry
from beamng import vehicle_config
from tracks import interlagos as track
from . import game

SOURCE = Path(__file__).resolve().parent / "mod"
NAME = "RubinhoRecorder.zip"
FILES = (
    "lua/ge/extensions/rubinhoRecorder.lua",
    "lua/ge/extensions/core/input/actions/rubinho.json",
    "ui/modules/apps/RubinhoRecorder/app.json",
    "ui/modules/apps/RubinhoRecorder/app.js",
)
MARKER = b"Rubinho Lap Recorder"


def native_source():
    """Bundle the same measurement, setup and render code used by the desktop."""
    settings = dict(track.native_spec(), units=telemetry.HUMAN_UNITS, schema=telemetry.SCHEMA)
    render = lap_photo.RENDER.replace("%(vehicle)d", "vehicle").replace("'rubinho_%(name)s'", "'rubinho_' .. id")
    return f"""
local nativeSpec = jsonDecode([=[{json.dumps(settings)}]=])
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
local function photograph(vehicle, id)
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
        with ZipFile(archive, "w", ZIP_DEFLATED) as package:
            package.comment = MARKER
            for name, content in files.items():
                package.writestr(name, content)
        if update:
            archive.replace(target)
        else:
            archive.rename(target)
    return "Rubinho recorder installed. Restart BeamNG and search Controls for Rubinho."
