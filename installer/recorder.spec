"""Build Windows and SteamOS packages from the native mod's file list."""
import sys
import sysconfig
from pathlib import Path

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from shared.release import VERSION
from recorder.native import COURSE, FILES, SOURCE
from beamng.lab import LAPLAB
from tracks.registry import COURSES

single = "--single" in sys.argv
options = {}
if sys.platform == "win32":
    from PyInstaller.utils.win32 import versioninfo as vi

    # Keep the executable name used by the 1.x signed update handoff.
    name = "Rubinho Lap Recorder"
    # Explorer and Setup should identify the exact same build as the updater.
    number = (*map(int, VERSION.split(".")), 0)
    version = vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=number, prodvers=number),
        kids=[
            vi.StringFileInfo([vi.StringTable("040904B0", [
                vi.StringStruct("FileDescription", "Rubinho Installer"),
                vi.StringStruct("FileVersion", VERSION),
                vi.StringStruct("ProductName", "Rubinho Installer"),
                vi.StringStruct("ProductVersion", VERSION),
                vi.StringStruct("OriginalFilename", name + ".exe"),
            ])]),
            vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])]),
        ],
    )
    options.update(version=version, icon=str(root / "installer/rubinho.ico"))
else:
    name = "Rubinho-Installer"

assets = [LAPLAB, COURSE, root / "manager/theme.qss", root / "installer/rubinho.ico",
          *sorted((root / "installer/licenses").glob("*.txt")), *(course.REFERENCE for course in COURSES),
          *(SOURCE / filename for filename in FILES)]
data = [(str(p), str(p.parent.relative_to(root))) for p in assets]
for folder in (Path(sys.base_prefix), Path(sysconfig.get_path("stdlib"))):
    license_file = folder / "LICENSE.txt"
    if license_file.is_file():
        data.append((str(license_file), "installer/licenses/python"))
        break
analysis = Analysis([str(root / "rubinho_recorder.py")], pathex=[str(root)], excludes=["tkinter"],
                    datas=data)
if sys.platform == "linux":
    # SteamOS font rules need the matching system parser.
    analysis.binaries = [entry for entry in analysis.binaries if entry[0] != "libfontconfig.so.1"]
code = PYZ(analysis.pure)
program = EXE(code, analysis.scripts, analysis.binaries if single else [],
              analysis.datas if single else [], name=name, **options,
              console=False, upx=False, exclude_binaries=not single)
if not single:
    COLLECT(program, analysis.binaries, analysis.datas, name=name)
