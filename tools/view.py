"""Show STEP files in the OCP CAD Viewer (standalone browser viewer).

    python tools/view.py                       # all bought components (reference/parts)
    python tools/view.py a.step b.step             
    python tools/view.py --transparent         # see-through, to check internals

Needs the standalone viewer running in another terminal:
    .venv/bin/python -m ocp_viewer      -> open http://localhost:3939
"""
import sys
from pathlib import Path
from build123d import import_step, Shape
try:  # standalone browser viewer (preferred)
    from ocp_viewer import show, set_defaults
except ImportError:  # VS Code extension backend
    from ocp_vscode import show, set_defaults

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from colors import color_for
args = [a for a in sys.argv[1:] if not a.startswith("--")]
files = [Path(a) for a in args] or sorted((ROOT / "reference" / "parts").glob("*.step"))

shapes, names = [], []
for f in files:
    s = import_step(f)
    s = Shape.cast(s.wrapped) if s.wrapped is not None else s  # drop XCAF metadata
    shapes.append(s)
    names.append(f.stem)

set_defaults(reset_camera=False)
show(*shapes, names=names, colors=[color_for(n) for n in names], transparent="--transparent" in sys.argv)
print("shown:", ", ".join(names))
