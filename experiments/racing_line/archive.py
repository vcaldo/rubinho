"""Portable raw evidence for re-auditing starts without a running game."""
import zipfile
from contextlib import contextmanager

from tracks import interlagos as track
from . import bench


def pack(folder, row):
    """Keep the original byte streams, with fixed container timestamps."""
    ident = row["id"]
    directory = folder / "raw" / ident
    target = folder / "evidence" / (ident + ".zip")
    if not directory.is_dir():
        if target.is_file():
            return
        raise ValueError(f"No original files for {ident}")
    files = sorted(directory.rglob("*.json"))
    if not files or any(p.is_symlink() or not p.resolve().is_relative_to(directory.resolve()) for p in files):
        raise ValueError("Invalid attempt directory")
    target.parent.mkdir(exist_ok=True)
    if target.exists():
        with zipfile.ZipFile(target) as saved:
            if any(saved.read(path.relative_to(directory).as_posix()) != path.read_bytes() for path in files):
                raise ValueError(f"Originals differ from archived attempt {ident}")
        return
    tmp = target.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w") as saved:
        for path in files:
            name = path.relative_to(directory).as_posix()
            saved.writestr(zipfile.ZipInfo(name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    tmp.replace(target)


@contextmanager
def attempt(folder, row, packed=False):
    directory = folder / "raw" / row["id"]
    if directory.is_dir() and not packed:
        yield directory
        return
    file = folder / "evidence" / (row["id"] + ".zip")
    with zipfile.ZipFile(file) as saved:
        yield zipfile.Path(saved)


def calibration(folder):
    """For replay only. Live experiments still require the installed matching ZIP."""
    spec = bench.read(folder / "protocol.json")
    raw = bench.CALIBRATION.read_text(encoding="utf-8")
    hashes = [bench.digest(s.encode()) for s in (raw, raw.replace("\n", "\r\n"))]
    if spec["calibration_sha256"] not in hashes:
        raise ValueError("The archived calibration differs from this checkout")
    data = bench.read(bench.CALIBRATION)
    return track.Track(data["sections"], data["outlines"])
