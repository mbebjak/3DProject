"""Build the whole model: parametric parts (parts/*.py) + bought components (reference/parts/*.step).

    .venv/bin/python build.py            # build, export to exports/, show in viewer
    .venv/bin/python build.py --no-show  # build + export only
    .venv/bin/python build.py --explode  # show the print pieces pulled apart (EXPLODE)
    .venv/bin/python build.py --no-hardware               # without the M2 screws
    .venv/bin/python build.py --readme-image [name,...]   # README_VIEWS -> docs/*.png (viewer running)

Every build prints weight + CoG (mass.py) and rewrites BOM.md / SHOPPING.md. Exports:
exports/<SLUG>.step (assembly), exports/<part>.step/.stl, exports/print/<part>[_<piece>].stl -
printable pieces, already in print orientation.

A part module (parts/<name>.py, listed in PARTS) provides, all in model coordinates:
    build() -> shape
and optionally:
    print_pieces(part) -> {piece: solid}   split for printing ("" = the part itself)
    to_print(solid, name) -> solid         print orientation (name = <part>_<piece>)
    screws() -> [(use, length, [(head seat point, thread direction)], note)]     M2 screws
    bought_items() -> [(name, qty, grams total, centre, note)]     small stock: rods, tubes, bearings
"""
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import params as P
from build123d import Color, Compound, Pos, Sphere, export_step, export_stl
from colors import alpha_for, color_for, material_for, styled

PARTS = []            # parts/<name>.py with build()

# viewer tree groups: group -> part / print-piece names, name* = prefix (first match wins; the rest
# -> "components")
GROUPS = {
    "hardware": ["hw_*"],
}
EXPLODE = {}          # --explode directions: piece -> (x, y, z), x 20 mm


def look(position, target, zoom=1.0):
    """Perspective camera at position looking at target, z up (three.js quaternion)."""
    import numpy as np
    from scipy.spatial.transform import Rotation
    p, t = np.array(position, float), np.array(target, float)
    z = (p - t) / np.linalg.norm(p - t)
    x = np.cross((0, 0, 1), z)
    x /= np.linalg.norm(x)
    q = Rotation.from_matrix(np.column_stack([x, np.cross(z, x), z])).as_quat()
    return dict(ortho=False, zoom=zoom, position=tuple(position), target=tuple(target),
                quaternion=tuple(float(v) for v in q))


# README pictures: docs/<file> -> (camera, hidden parts: name or prefix*). Camera: look(...), or one the
# user picked in the viewer (ocp_vscode.status(): position / quaternion / target / zoom). Example:
#   "model.png": (look((-400, -500, 300), (0, 150, 60)), [])
README_VIEWS = {}
README_IMAGE_MARGIN = 40    # px of empty space kept round the model when cropping
README_STUDIO = dict(tab="studio", studio_background="transparent")   # environment lighting, shadows


def modules():
    return {n: importlib.import_module(f"parts.{n}") for n in PARTS}


def build():
    """{name: shape} of every part + bought component, in place."""
    from parts import stock
    out = {n: m.build() for n, m in modules().items()}
    out.update({n: stock.load(n) for n in stock.names() if n not in out})
    return out


def printed_pieces(parts):
    """{piece name: solid in model coordinates} of everything printed (split parts as pieces)."""
    out = {}
    for n, m in modules().items():
        if hasattr(m, "print_pieces"):
            out.update({f"{n}_{k}" if k else n: v for k, v in m.print_pieces(parts[n]).items()})
        else:
            out[n] = parts[n]
    return out


def matches(name, pats):
    return any(name == p or (p.endswith("*") and name.startswith(p[:-1])) for p in pats)


def _style(shp, n):
    """Design colour (viewer) + as-printed material (Studio). Material first: build123d's material
    setter overwrites .color."""
    shp.material = material_for(n)                     # None keeps the colour in Studio
    shp.label, shp.color = n, Color(color_for(n), alpha_for(n))


def grouped(shapes):
    """Labelled, coloured shapes -> one Compound per GROUPS entry (+ "components")."""
    groups = {g: [] for g in [*GROUPS, "components"]}
    for n, shp in shapes.items():
        kids = [k for k in getattr(shp, "children", ()) if k.label and styled(k.label)]
        if kids:                                       # bought compound: style its named children
            shp.label = n
            for k in kids:
                _style(k, k.label)
        else:
            _style(shp, n)
        groups[next((g for g, names in GROUPS.items() if matches(n, names)), "components")].append(shp)
    return [Compound(children=c, label=g) for g, c in groups.items() if c]


def scene(parts, in_place, hardware=True, explode=0):
    """{name: shape} the viewer gets: print pieces in place (pulled apart along EXPLODE by explode mm),
    bought parts, M2 screws ("hw_<use>"). Also used by tools/manual.py."""
    shown = {n: Pos(*(explode * c for c in EXPLODE.get(n, (0, 0, 0)))) * s for n, s in in_place.items()}
    shown.update({n: s for n, s in parts.items() if n not in PARTS})
    if hardware:
        from parts import hardware as hw
        shown.update(hw.build_screws())
    return shown


def export(parts, in_place):
    out = ROOT / "exports"
    pr = out / "print"
    pr.mkdir(parents=True, exist_ok=True)
    for n in PARTS:
        export_step(parts[n], str(out / f"{n}.step"))
        export_stl(parts[n], str(out / f"{n}.stl"), tolerance=0.02, angular_tolerance=0.1)
    for n, s in parts.items():
        s.label = n
    if parts:
        export_step(Compound(list(parts.values())), str(out / f"{P.SLUG}.step"))
    written = set()             # print STLs of this build; leftovers of renamed / removed pieces go
    for n, m in modules().items():
        pieces = {k: v for k, v in in_place.items()
                  if k == n or (k.startswith(n + "_") and k not in PARTS)}
        for pn, shp in pieces.items():
            if hasattr(m, "to_print"):
                shp = m.to_print(shp, pn)
            export_stl(shp, str(pr / f"{pn}.stl"), tolerance=0.01, angular_tolerance=0.1)
            written.add(f"{pn}.stl")
            size = shp.bounding_box().size
            fits = all(a <= b for a, b in zip(size, P.PRINT_MAX))   # x, y, z as oriented
            print(f"PRINT {'ok ' if fits else 'TOO BIG'} {pn}: {' x '.join(f'{v:.1f}' for v in size)} mm "
                  f"(max {' x '.join(f'{v:.0f}' for v in P.PRINT_MAX)})")
    for f in pr.glob("*.stl"):
        if f.name not in written:
            print(f"PRINT removed stale {f.name}")
            f.unlink()


def readme_image(shapes, only, show):
    """Show the model at the README_VIEWS camera and save the viewer canvas, cropped, to docs/."""
    import time
    from PIL import Image
    from ocp_viewer import Camera
    from ocp_vscode import save_screenshot, set_port
    for fname, (view, hide) in README_VIEWS.items():
        if only and fname.removesuffix(".png") not in only:
            continue
        show(*grouped({n: s for n, s in shapes.items() if not matches(n, hide)}),
             reset_camera=Camera.RESET, **view, **README_STUDIO)
        time.sleep(10)                              # let the viewer render (environment map, shadows)
        set_port(3939)
        out = ROOT / "docs" / fname
        old = out.read_bytes() if out.exists() else None
        out.unlink(missing_ok=True)                 # else the wait below finds the old picture
        save_screenshot(str(out))
        for _ in range(60):                         # the viewer writes the file asynchronously
            if out.exists():
                break
            time.sleep(0.5)
        if not out.exists():
            if old is not None:
                out.write_bytes(old)
            raise SystemExit(f"README image {fname}: the viewer sent no screenshot (is its tab open and visible?)")
        time.sleep(1)
        im = Image.open(out)
        x0, y0, x1, y1 = im.getbbox()               # transparent background -> the model's bbox
        m = README_IMAGE_MARGIN
        im.crop((max(x0 - m, 0), max(y0 - m, 0), min(x1 + m, im.width), min(y1 + m, im.height))).save(out)
        print("README image:", out.relative_to(ROOT))


def cog_marker(res):
    c = Pos(*res["cog"]) * Sphere(3)
    c.label, c.color = "CoG", Color(0.9, 0.1, 0.1)
    return Compound(children=[c], label=f"WEIGHT {res['total']:.0f} g")


def main():
    args = sys.argv[1:]
    readme = "--readme-image" in args
    only = next((a.split(",") for a in args[args.index("--readme-image") + 1:][:1]
                 if not a.startswith("-")), None) if readme else None
    if readme and not README_VIEWS:
        raise SystemExit("README_VIEWS is empty: add a camera first (build.py)")
    if readme and not only:
        # one process per picture: in one session the viewer kept the first camera for the others
        import subprocess
        for f in README_VIEWS:
            subprocess.run([sys.executable, __file__, "--readme-image", f.removesuffix(".png")], check=True)
        return
    import mass
    parts = build()
    if not parts:
        print("nothing to build yet: add parts/<name>.py and list it in PARTS (build.py)")
        return
    in_place = printed_pieces(parts)
    export(parts, in_place)
    res = mass.report(parts, in_place)
    print("built:", ", ".join(parts))
    if "--no-show" in args:
        return
    from ocp_viewer import show
    from ocp_viewer_core.config import Render
    shown = scene(parts, in_place, hardware="--no-hardware" not in args,
                  explode=20 if "--explode" in args else 0)
    if readme:
        readme_image(shown, only, show)
        return
    groups = [*grouped(shown), cog_marker(res)]     # CoG marker: in the tree, unchecked
    show(*groups, modes=[Render.NONE if g.label.startswith("WEIGHT") else Render.ALL for g in groups])


if __name__ == "__main__":
    main()
