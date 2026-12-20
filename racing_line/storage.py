"""Audit local data boundaries and verify a separate copy of the two delivery archives."""
import argparse
import hashlib
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import bench, bundle, campaign

ARCHIVES = ("Interlagos-reference.zip", "Interlagos-study.zip")
LOCAL = (Path("RESUME.md"), Path("CAMPAIGN_ACTIVE.local.md"), Path("ai_runs/example.json"),
         Path("example.beamlap"), Path("experiments/example/runs/example.json"),
         Path("experiments/exports/Interlagos-study.zip"))


def git_paths(*args):
    data = subprocess.check_output(["git", "ls-files", "-z", *args]).decode("utf-8")
    return [Path(p) for p in data.split("\0") if p]


def policy():
    """Catch the common case of adding ignores that do not affect a tracked file."""
    if git_paths("--cached", "--ignored", "--exclude-standard"):
        raise ValueError("Check ignored paths already tracked by Git")
    tracked = git_paths()
    if any(p.suffix.lower() in (".beamlap", ".zip") or p.name.lower()=="resume.md" or
           p.parts[0] == "ai_runs" for p in tracked):
        raise ValueError("Check local-only files in the index")
    for p in LOCAL:
        if subprocess.run(["git", "check-ignore", "--no-index", "-q", "--", p.as_posix()]).returncode != 0:
            raise ValueError(f"Local data policy missing for {p}")
    tracked = [p for p in tracked if p.parts[0]=="experiments"]
    print(f"Versioned experiment files   {len(tracked)}   {sum(p.stat().st_size for p in tracked):,} bytes")
    return tracked


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def match(path, files):
    """Match both the source bytes and the archive's embedded checksums."""
    expected = {name: digest(file) for name, file in files.items()}
    with zipfile.ZipFile(path) as z:
        if sorted(z.namelist()) != sorted([*files, "START-HERE.txt", bundle.CHECKS]):
            raise ValueError(f"Unexpected archive members in {path.name}")
        expected["START-HERE.txt"] = bench.digest(z.read("START-HERE.txt"))
        checks = "".join(f"{h}  {k}\n" for k, h in sorted(expected.items())).encode("utf-8")
        if z.read(bundle.CHECKS) != checks:
            raise ValueError(f"Archive differs from the current workspace in {path.name}")
        for key, sha in expected.items():
            if bench.digest(z.read(key)) != sha:
                raise ValueError(f"Damaged archive member in {path.name}")
    print(f"Verified {len(expected)+1} members in {path.name}")


def check_copy(origin, target, make=False):
    """Copy only the two verified ZIPs. Refuse changed, linked or partial destinations."""
    if (origin.resolve().is_relative_to(target.resolve()) or target.resolve().is_relative_to(origin.resolve())
            or target.resolve().is_relative_to(Path.cwd().resolve())):
        raise ValueError("Choose a separate backup folder outside the repository")
    if make:
        target.mkdir(parents=True, exist_ok=True)
    records = []
    for name in ARCHIVES:
        src, dst = origin/name, target/name
        sha = digest(src)
        if make and not dst.exists():
            with tempfile.TemporaryDirectory(dir=target) as temp:
                draft = Path(temp)/name
                with src.open("rb") as reader, draft.open("xb") as writer:
                    shutil.copyfileobj(reader, writer, 1024*1024)
                    writer.flush()
                    os.fsync(writer.fileno())
                if digest(draft) != sha:
                    raise ValueError("Incomplete backup")
                if dst.exists():
                    raise FileExistsError("Destination changed during the copy")
                draft.rename(dst)
        if (not dst.is_file() or dst.is_symlink() or dst.samefile(src) or dst.resolve().parent!=target.resolve()
                or digest(dst) != sha):
            raise ValueError(f"Missing, linked or changed copy of {name}")
        records.append(f"{sha}  {name}\n")
        print(f"Verified copy {dst}   {sha}")
    manifest = target/bundle.CHECKS
    content = "".join(records).encode()
    if make and not manifest.exists():
        with manifest.open("xb") as file:
            file.write(content)
    if manifest.is_symlink() or manifest.read_bytes()!=content:
        raise ValueError("Backup checksum file differs")


def originals(files):
    """Match local raw duplicates to the archived copies without trusting their names alone."""
    starts, raw_files = 0, 0
    public_hashes = {digest(f) for f in files.values() if f.suffix.lower()==".beamlap"}
    for f in files.values():
        if f.suffix != ".zip" or f.parent.name != "evidence":
            continue
        folder = f.parents[1]/"raw"/f.stem
        if not folder.exists():
            continue
        if folder.is_symlink() or folder.resolve()!=Path.cwd()/folder:
            raise ValueError("Check local raw folder")
        raw = {p.relative_to(folder).as_posix():p for p in folder.rglob("*") if p.is_file()}
        with zipfile.ZipFile(f) as z:
            if sorted(z.namelist()) != sorted(raw):
                raise ValueError(f"Different raw members in {f.stem}")
            for name,p in raw.items():
                if p.is_symlink() or p.resolve()!=Path.cwd()/p or p.read_bytes()!=z.read(name):
                    raise ValueError(f"Raw copy differs in {f.stem}")
                raw_files += 1
        starts += 1
    # Public inputs are sometimes used twice under the survey and the selection tree.
    count = 0
    for study in ("beamlap", "board-survey"):
        for p in (bundle.ROOT/study/"inputs").glob("replay-*.beamlap"):
            if p.is_symlink() or p.resolve()!=Path.cwd()/p or digest(p) not in public_hashes:
                raise ValueError("Check the sanitized replay directory")
            count += 1
    print(f"Matched {raw_files} original files from {starts} starts and {count} local public inputs")
    return starts, raw_files, count


def audit(origin, target=None, make=False):
    tracked = policy()
    campaign.verify_plan(bundle.MANIFEST)
    small, full = bundle.reference(), bundle.study_files()
    if any(p.as_posix() not in full for p in tracked):
        raise ValueError("Tracked study material missing from the full archive")
    for name, files in zip(ARCHIVES, (small, full), strict=True):
        match(origin/name, files)
    originals(full)
    if target is not None:
        check_copy(origin, target, make)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exports", type=Path, default=bundle.ROOT/"exports")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--copy-to", type=Path, help="copy the verified pair to a separate local folder")
    group.add_argument("--check-copy", type=Path, help="verify an existing independent file copy")
    parser.add_argument("--policy-only", action="store_true", help="check the Git boundary without reading evidence")
    args = parser.parse_args()
    if args.policy_only:
        if args.copy_to or args.check_copy:
            parser.error("Choose either --policy-only or a full audit")
        policy()
    else:
        audit(args.exports, args.copy_to or args.check_copy, bool(args.copy_to))
