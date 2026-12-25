"""Starts tools/respawn/build_map.py for the editor's build menu, in a release or in a checkout."""
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
for script in (HERE / 'respawn/build_map.py', HERE.parents[1] / 'tools/respawn/build_map.py'):
    if script.is_file():
        sys.argv[0] = str(script)
        runpy.run_path(str(script), run_name='__main__')
        break
else:
    sys.exit(f'build_map.py was not found; copy tools/respawn from the MRVN-Radiant source to {HERE / "respawn"}')
