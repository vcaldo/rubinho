"""Read the local library, bind attachments and export a selected lap."""
import tempfile
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from beamng import lab, lap_photo
from manager import lap_upload, native_laps
from shared import storage
from tracks import registry


@dataclass(frozen=True)
class Library:
    files: tuple = ()
    queue: tuple = ()
    inbox: tuple = ()
    error: str = ""
    inbox_error: str = ""
    dates: tuple = ()
    unrecognized: tuple = ()


@dataclass(frozen=True)
class Details:
    file: Path
    track: str
    time: str
    driver: str
    vehicle: str
    setup: str
    photo: str
    image: bytes | None
    published: int | None = None


def scan(folder, user, authors, server=lap_upload.DEFAULT_SERVER):
    inbox = files = queue = dates = ()
    error = inbox_error = ""
    unrecognized = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        modified = {p: p.stat().st_mtime_ns for p in lap_upload.folder_files(folder)}
        files = tuple(sorted(modified, key=modified.get, reverse=True))
        dates = tuple(modified[p] for p in files)
        queue = tuple(lap_upload.pending_items(folder, server, authors, unrecognized=unrecognized))
    except (OSError, ValueError):
        error = "Cannot read recordings or the upload queue. Check folder permissions and try again."
    if user:
        try:
            inbox = tuple(native_laps.pending(user))
        except OSError:
            inbox_error = "Cannot read the BeamNG inbox. Check access to settings/rubinho/laps and try again."
    return Library(files, queue, inbox, error, inbox_error, dates, tuple(unrecognized))


def describe(file, server=lap_upload.DEFAULT_SERVER):
    raw, data, _ = lap_upload.read_recording(file)
    course = registry.identify(data)
    dependencies = data.get("vehicle_dependencies") or {}
    info, image = lap_photo.read(file, raw)
    photo = {"current": "Driver view", "external": "External view", "failed": "Photo unavailable"}
    vehicle = dependencies.get("model_label") or data.get("vehicle") or "Unknown car"
    setup = "No setup package"
    if file.name.endswith("_share.zip"):
        setup = dependencies.get("config_label") or Path(data["vehicle_config_path"]).name
    track = registry.metadata(course)["label"] if data.get("level") else "Track not recorded"
    return Details(file, track, lab.format_time(data["info"]["time_s"]),
                   data.get("driver") or "No recorded name", vehicle, setup,
                   photo[info["view"]] if info else "No finish photo", image,
                   lap_upload.published_id(file, raw, server))


def export(file, target):
    """Keep the original share ZIP intact so that the photo's package digest stays valid."""
    lap = lap_photo.base(file)
    items = dict.fromkeys((file, lap, lap.with_suffix(".photo"), lap.with_suffix(".photo.png")))
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".export-") as stage:
        archive = Path(stage) / "lap.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as out:
            for path in items:
                if path == file or path.exists():
                    if storage.linked(path) or not path.is_file():
                        raise ValueError("Check the original lap and its attachments.")
                    out.write(path, path.name)
        with ZipFile(archive) as check:
            if check.testzip():
                raise OSError("Export verification failed")
        storage.publish_new(archive, target)


def import_laps(inbox, user, folder, fallback, worker, notify):
    imported, errors = [], []
    for index, source in enumerate(inbox, 1):
        notify(index, len(inbox))
        try:
            detail = native_laps.import_one(user, source, folder, fallback, worker)
            if detail:
                imported.append(detail)
        except FileExistsError as error:
            errors.append(str(error) + " Move that lap and its attachments aside, then retry.")
        except registry.UnsupportedCourse as error:
            errors.append(f"{source.name} · {error}. Check the layout and release in Tracks.")
        except OSError:
            errors.append(f"Could not save {source.name}. Check space and access to both folders, then retry.")
        except (ValueError, KeyError, AttributeError, IndexError, TypeError, RecursionError, OverflowError):
            errors.append(f"Cannot read {source.name}. Let BeamNG finish saving, then retry. "
                          "If this continues, check the original file in the inbox.")
    if errors:
        return "error", f"{len(errors)} left in BeamNG. {errors[0]}"
    if imported:
        return "good", f"Imported {len(imported)}. Latest lap · {imported[-1]}"
    return "info", "Waiting for BeamNG to finish saving the photo."
