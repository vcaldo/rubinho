"""Build both Windows distributions from the native mod's file list."""
import sys
from pathlib import Path

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from recorder.native import FILES, SOURCE
from beamng.lab import LAPLAB
from tracks.interlagos import REFERENCE

name = "Rubinho Lap Recorder"
single = "--single" in sys.argv
assets = [LAPLAB, REFERENCE, *(SOURCE / filename for filename in FILES)]
analysis = Analysis([str(root / "rubinho_recorder.py")], pathex=[str(root)],
                    datas=[(str(p), str(p.parent.relative_to(root))) for p in assets])
code = PYZ(analysis.pure)
program = EXE(code, analysis.scripts, analysis.binaries if single else [],
              analysis.datas if single else [], name=name, console=False, exclude_binaries=not single)
if not single:
    COLLECT(program, analysis.binaries, analysis.datas, name=name)
