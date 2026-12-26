"""Copy 1.x libraries without replacing a file or reviving a delivered upload."""
import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from beamng.lap_photo import atomic, digest
from shared import storage

QUEUE = ".rubinho-pending"
PREFERENCES = ("desktop.json", "sharing.json")


class MigrationError(Exception):
    def __init__(self, path, message, other=None):
        self.path = path
        self.other = other
        super().__init__(message)


@dataclass(frozen=True)
class Result:
    copied: int
    matched: int
    kept: tuple
    sources: tuple


def regular(path):
    if storage.linked(path) or not stat.S_ISREG(path.stat().st_mode):
        raise MigrationError(path, f"Use a regular file in place of {path.name}, then retry.")


def entries(folder):
    try:
        if storage.linked(folder) or not folder.is_dir():
            raise MigrationError(folder, f"Check the folder {folder.name}. Linked folders are skipped.")
    except FileNotFoundError:
        return
    for child in sorted(folder.iterdir()):
        if child.is_dir() and not storage.linked(child):
            yield from entries(child)
        else:
            regular(child)
            yield child


def same_record(source, destination):
    if digest(source) == digest(destination):
        return True
    if source.suffix == ".photo":
        # A second Desktop path may point at a copy from before a successful upload.
        try:
            left = storage.read_settings(source)
            right = storage.read_settings(destination)
        except (ValueError, RecursionError):
            return False
        left.pop("upload", None)
        right.pop("upload", None)
        return "lap" in left and left == right
    return False


def queue_marker(name):
    pieces = name.split("/")
    return (len(pieces) == 3 and pieces[0] == QUEUE and pieces[-1].startswith(("human_", "lap_"))
            and pieces[-1].endswith((".json", "_share.zip")))


def compare(source, existing):
    if not same_record(source, existing):
        raise MigrationError(existing, f"Two different files are named {existing.name}. "
                             "Move one complete lap and its attachments to a separate folder, then retry.", source)


def copy_checked(source, destination, base):
    """Use a private sibling for staging. A competing destination must win the race."""
    regular(source)
    base.mkdir(parents=True, exist_ok=True)
    if storage.linked(base):
        raise MigrationError(base, "Choose a regular destination folder, then retry.")
    parent = base
    for part in destination.parent.relative_to(base).parts:
        parent /= part
        parent.mkdir(exist_ok=True)
        if storage.linked(parent):
            raise MigrationError(parent, f"Move the link {parent.name} out of the library, then retry.")
    try:
        regular(destination)
    except FileNotFoundError:
        pass
    else:
        compare(source, destination)
        return False

    before = source.stat()
    with tempfile.TemporaryDirectory(dir=parent, prefix=".migration-") as stage:
        temp = Path(stage) / "copy"
        shutil.copy2(source, temp)
        after = source.stat()
        if ((before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
                or digest(source) != digest(temp)):
            raise MigrationError(source, f"Could not verify {source.name}. Close the old app and retry.")
        storage.publish_new(temp, destination)
    return True


def migrate(locations=storage.USER, progress=None, libraries=None):
    """Run before starting import or upload workers. A failed pass is safe to repeat."""
    ledger = locations.data / "migration-v2.json"
    current = ledger
    try:
        done = storage.read_settings(ledger)
        if not all(isinstance(paths, list) and all(isinstance(p, str) for p in paths)
                   for paths in done.values()):
            raise MigrationError(ledger, "Check the migration history before retrying.")
        if libraries is None:
            libraries = storage.old_libraries(locations)
        sources, kept, jobs = [], [], []
        completed = {key: set(paths) for key, paths in done.items()}
        for name in PREFERENCES:
            current = locations.legacy / name
            if name in completed.get("settings", set()):
                continue
            try:
                regular(current)
            except FileNotFoundError:
                continue
            target = locations.config / name
            try:
                regular(target)
            except FileNotFoundError:
                try:
                    storage.read_settings(current)
                except (ValueError, RecursionError) as error:
                    raise MigrationError(current, f"Cannot read {name}. Restore a good copy or move it to a "
                                         "backup folder, retry and review your privacy settings.") from error
                jobs.append(("settings", name, current, target, locations.config))
            else:
                if digest(current) != digest(target):
                    kept.append(name)
                completed.setdefault("settings", set()).add(name)

        for root in libraries:
            current = root
            if locations.data.resolve().is_relative_to(root.resolve()):
                raise MigrationError(root, "Keep the new data directory outside the old library, then retry.")
            key = os.path.normcase(str(root))
            for source in entries(root):
                if root not in sources:
                    sources.append(root)
                relative = source.relative_to(root)
                if relative.as_posix() in completed.get(key, set()):
                    continue
                jobs.append((key, relative.as_posix(), source, locations.recordings / relative,
                             locations.recordings))

        # Detect conflicting lap sets before copying any part of either one.
        staged = {}
        for _, _, current, target, _ in jobs:
            if target in staged:
                compare(current, staged[target])
            else:
                try:
                    regular(target)
                except FileNotFoundError:
                    pass
                else:
                    compare(current, target)
                staged[target] = current

        copied = matched = 0
        # A marker is actionable. Install it only after its original and attachments.
        jobs.sort(key=lambda job: queue_marker(job[1]))
        for index, (key, name, current, target, base) in enumerate(jobs, 1):
            if progress:
                progress(index, len(jobs))
            if queue_marker(name):
                # The same redirected Desktop can also appear under another path.
                if any(name in paths for paths in completed.values()):
                    completed.setdefault(key, set()).add(name)
                    continue
                original = current.parents[2] / current.name
                if not original.is_file() or digest(original) != digest(base / current.name):
                    raise MigrationError(current, f"Restore {current.name} beside the old upload queue, then retry.")
            if copy_checked(current, target, base):
                copied += 1
            else:
                matched += 1
            completed.setdefault(key, set()).add(name)
        current = ledger
        records = {key: sorted(paths) for key, paths in completed.items()}
        if records != done:
            locations.data.mkdir(parents=True, exist_ok=True)
            atomic(ledger, json.dumps(records, sort_keys=True).encode())
        return Result(copied, matched, tuple(kept), tuple(sources))
    except (ValueError, RecursionError) as error:
        raise MigrationError(current, f"Check the contents of {current.name} and retry. Originals are safe.") from error
    except OSError as error:
        path = Path(error.filename) if error.filename else current
        raise MigrationError(path, f"Could not copy {path.name}. Check folder access and free space, then retry.") from error
