"""Build both Windows distributions from the native mod's file list."""
import sys
from pathlib import Path

from PyInstaller.utils.win32 import versioninfo as vi

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from manager.recorder_update import VERSION
from recorder.native import COURSE, FILES, SOURCE
from beamng.lab import LAPLAB
from tracks.registry import COURSES

name = "Rubinho Lap Recorder"
single = "--single" in sys.argv
# Explorer and Setup should identify the exact same build as the updater.
number = (*map(int, VERSION.split(".")), 0)
version = vi.VSVersionInfo(
    ffi=vi.FixedFileInfo(filevers=number, prodvers=number),
    kids=[
        vi.StringFileInfo([vi.StringTable("040904B0", [
            vi.StringStruct("FileDescription", name),
            vi.StringStruct("FileVersion", VERSION),
            vi.StringStruct("ProductName", name),
            vi.StringStruct("ProductVersion", VERSION),
            vi.StringStruct("OriginalFilename", name + ".exe"),
        ])]),
        vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])]),
    ],
)
assets = [LAPLAB, COURSE, *(course.REFERENCE for course in COURSES), *(SOURCE / filename for filename in FILES)]
analysis = Analysis([str(root / "rubinho_recorder.py")], pathex=[str(root)],
                    datas=[(str(p), str(p.parent.relative_to(root))) for p in assets])
code = PYZ(analysis.pure)
program = EXE(code, analysis.scripts, analysis.binaries if single else [],
              analysis.datas if single else [], name=name, version=version,
              console=False, exclude_binaries=not single)
if not single:
    COLLECT(program, analysis.binaries, analysis.datas, name=name)
