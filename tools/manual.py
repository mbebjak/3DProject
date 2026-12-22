"""Assembly manual: docs/assembly/MANUAL.md + one picture per step (docs/assembly/img/<step>.jpg).

    .venv/bin/python tools/manual.py               # pictures (viewer running, tab visible) + MANUAL.md + PDF
    .venv/bin/python tools/manual.py cab_2 axle_*   # only these steps' pictures (+ MANUAL.md + PDF)
    .venv/bin/python tools/manual.py --pdf         # MANUAL.md + manual.pdf from the pictures there are
    .venv/bin/python tools/manual.py --text        # MANUAL.md only

PDF: docs/assembly/manual.pdf, A4, printed by headless Chrome (google-chrome / chromium) from html().

The steps live in SECTIONS below: each step names the parts already fitted (`ctx`, drawn grey, see-through
with `ghost`), the parts it adds (`new`, in their as-printed look, pulled `explode` mm out along `move`
so you see where they go) and a camera (`cam`: target, azimuth, elevation, distance). Part names = the
viewer's (build.scene(): print pieces, "hw_<use>" screws, bought compounds' children as "parent/child");
a trailing * matches a prefix. Screw counts and lengths come from the part modules' screws() - regenerate
the manual after design changes.

The built scene is cached as BREPs in .cache/manual-<hash of params.py + parts/*.py>/.
"""
import fnmatch
import json
import math
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import params as P  # noqa: E402  (memory cap)

OUT = ROOT / "docs" / "assembly"
IMG = OUT / "img"
COVER = ROOT / "docs" / "model.png"      # cover picture (build.py README_VIEWS), if there is one
CTX_COLOR = "#8e9aa8"         # parts already fitted
GHOST_ALPHA = 0.22            # see-through context (look inside)
ARROW_COLOR = "#e0402a"
NEW_LOOK = {}                 # {pattern: hex}: new parts drawn in a plain colour (e.g. clear ones would vanish)
FRAME = 7.1                  # zoom = FRAME * scene size / camera distance (the viewer fits the camera
                             # to the shown parts' bounding box; this undoes that, so dist frames)


# ----------------------------------------------------------------------------- scene (cached)
def scene():
    """{name: shape} of everything the viewer shows (build.scene()); compounds with
    labelled children are flattened to "parent/child" entries as well. Cached as BREPs."""
    import diskcache
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape
    from build123d.topology import Shape
    d = diskcache.DIR / f"manual-{diskcache.key()}"
    idx = d / "index.json"
    if diskcache.enabled() and idx.exists():
        out = {}
        for n, f in json.loads(idx.read_text()).items():
            sh = TopoDS_Shape()
            BRepTools.Read_s(sh, str(d / f), BRep_Builder())
            out[n] = Shape.cast(sh)
        return out
    import build
    parts = build.build()
    shown = build.scene(parts, build.printed_pieces(parts))
    out = {}
    for n, s in shown.items():
        out[n] = s
        for c in getattr(s, "children", ()) or ():
            if c.label:
                out[f"{n}/{c.label}"] = c
    if diskcache.enabled():
        for old in diskcache.DIR.glob("manual-*"):
            for f in old.iterdir():
                f.unlink()
            old.rmdir()
        d.mkdir(parents=True)
        files = {}
        for i, (n, s) in enumerate(out.items()):
            files[n] = f"{i:03d}.brep"
            BRepTools.Write_s(s.wrapped, str(d / files[n]))
        idx.write_text(json.dumps(files, indent=1))
    return out


def pick(names, pats):
    """Names matching any pattern (exact, or fnmatch with * / ?); keeps the scene's order. A compound and
    its children are not both returned (a pattern naming the parent takes the whole compound)."""
    hit = [n for n in names if any(n == p or fnmatch.fnmatchcase(n, p) for p in pats)]
    parents = {n for n in hit if "/" not in n}
    return [n for n in hit if "/" not in n or n.split("/")[0] not in parents]


# ----------------------------------------------------------------------------- steps
def cam(target, az, el, dist, zoom=1.0):
    """Camera looking at target from azimuth az (deg; 0 = from behind (+y), 90 = from +x,
    180 = from the front) and elevation el (deg above the horizon; negative = from below), dist mm away."""
    dist = dist * 1.6                                # less perspective
    a, e = math.radians(az), math.radians(el)
    tx, ty, tz = target
    pos = (tx + dist * math.cos(e) * math.sin(a), ty + dist * math.cos(e) * math.cos(a),
           tz + dist * math.sin(e))
    return dict(target=target, position=pos, zoom=zoom, dist=dist)


def S(key, title, text, new, ctx=(), move=(0, 0, 0), explode=0.0, cam_=None, ghost=False, hide=(),
      moves=None):
    """moves: {pattern: direction} overrides move for some of the new parts ((0, 0, 0) = in place)."""
    return dict(key=key, title=title, text=text.strip("\n"), new=list(new), ctx=list(ctx),
                move=move, explode=explode, cam=cam_, ghost=ghost, hide=list(hide), moves=moves or {})


# (section title, intro markdown, [S(step key, title, text, new parts, already fitted parts, ...)])
SECTIONS = [
    ("Before you start", """
**Print** every piece in `exports/print/` (sliced plates per filament: `exports/plates/`, profiles and
printability notes: [PRINTING.md](../../PRINTING.md)). **Buy** what [SHOPPING.md](../../SHOPPING.md)
lists; weights and the full parts list are in [BOM.md](../../BOM.md).

**Rules for every step:**
- All screws are M2 stainless button heads (ISO 7380, 1.3 hex key). Holes: **Ø1.75** = pilot, the screw
  taps its own thread (there is a small chamfer at the entry to start it); **Ø2.2** = clearance. If a
  printed hole came out tight, open it with a drill of that size by hand. Don't overtighten screws in
  PETG: snug, then stop.
- Clean up the first layer (elephant foot) on mating faces with a knife before you dry-fit.
- **Dry-fit every step first**, glue second. Rough glued faces with 240 sandpaper, wipe with alcohol.
- Pictures: grey = parts already fitted, colour = parts added in this step, pulled out along the
  direction they go in (red line). Screws are drawn in place.
""", []),
]


def steps():
    return [s for _, _, st in SECTIONS for s in st]


# ----------------------------------------------------------------------------- pictures
def render(step, sc, show):
    """Show one step in the viewer (Studio, transparent background) and save its cropped picture."""
    from build123d import Color, Compound, Edge, Pos
    from ocp_viewer import Camera
    from ocp_viewer_core.config import Render
    from ocp_vscode import save_screenshot, set_port
    from PIL import Image
    from colors import alpha_for, color_for, material_for
    names = list(sc)
    hide = set(pick(names, step["hide"]))
    new = [n for n in pick(names, step["new"]) if n not in hide]
    ctx = [n for n in pick(names, step["ctx"]) if n not in new and n not in hide]
    # a compound shown as context, a child of it new: drop that child from the context compound
    ctx = [n for n in ctx if not any(m.startswith(n + "/") for m in new)] + \
          [m for n in ctx if any(x.startswith(n + "/") for x in new)
           for m in names if m.startswith(n + "/") and m not in new]
    v = step["move"]
    d = step["explode"]
    objs, arrows = [], []
    for n in ctx:
        s = sc[n].moved(Pos(0, 0, 0))
        s.label = n.replace("/", "_")
        s.color = Color(CTX_COLOR, GHOST_ALPHA if step["ghost"] else 1.0)
        objs.append(s)
    for n in new:
        v = next((m for p, m in step["moves"].items() if n == p or fnmatch.fnmatchcase(n, p)), step["move"])
        leaf = n.split("/")[-1]
        key = leaf if "/" in n and color_for(leaf) != color_for("") else n.split("/")[0]
        s = Pos(*(d * c for c in v)) * sc[n]
        look = next((c for p, c in NEW_LOOK.items() if fnmatch.fnmatchcase(n, p)), None)
        mat = None if look else material_for(key)
        if mat is not None:
            s.material = mat
        s.label = n.replace("/", "_")
        s.color = Color(look or color_for(key), 1.0 if look else alpha_for(key))
        objs.append(s)
        if d:
            if not any(v):
                continue
            c = sc[n].bounding_box().center()
            e = Edge.make_line(c, c + tuple(d * k for k in v))
            e.label, e.color = f"arrow_{len(arrows)}", Color(ARROW_COLOR)
            arrows.append(e)
    groups = [Compound(children=objs, label="step")]
    if arrows:
        groups.append(Compound(children=arrows, label="arrows"))
    modes = [Render.ALL] * len(groups)
    c = step["cam"]
    bb = Compound(objs).bounding_box()
    zoom = c["zoom"] * FRAME * bb.diagonal / 2 / c["dist"]
    show(*groups, reset_camera=Camera.RESET, ortho=False, zoom=zoom, position=c["position"],
         target=c["target"], quaternion=_quat(c["position"], c["target"]),
         tab="studio", studio_background="transparent", modes=modes)
    time.sleep(8)
    set_port(3939)
    out = IMG / f"{step['key']}.png"
    out.unlink(missing_ok=True)
    save_screenshot(str(out), timeout_s=30)
    if not out.exists():
        raise SystemExit(f"{step['key']}: no screenshot from the viewer (is its tab open and visible?)")
    time.sleep(1)
    im = Image.open(out)
    x0, y0, x1, y1 = im.getbbox()
    m = 30
    im = im.crop((max(x0 - m, 0), max(y0 - m, 0), min(x1 + m, im.width), min(y1 + m, im.height)))
    im.thumbnail((1400, 1000))
    bg = Image.new("RGBA", im.size, "white")
    bg.alpha_composite(im.convert("RGBA"))
    jpg = out.with_suffix(".jpg")
    bg.convert("RGB").save(jpg, quality=85, optimize=True)
    out.unlink()
    print(f"{step['key']}: {jpg.relative_to(ROOT)} {im.size}")


def _quat(position, target):
    import build
    return build.look(position, target)["quaternion"]


# ----------------------------------------------------------------------------- text
def markdown():
    L = [f"# Assembly manual - {P.NAME}", "",
         "Generated by `tools/manual.py` from the model (pictures: the OCP viewer's Studio mode) - "
         "don't edit here: the steps' text lives in that script. Regenerate after design changes. "
         "Printable version: [manual.pdf](manual.pdf).", "",
         *([f"![The finished model](../{COVER.name})", ""] if COVER.exists() else []), "## Contents", ""]
    for title, _, st in SECTIONS:
        a = re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-")
        L.append(f"- [{title}](#{a})" + (": " + ", ".join(s["title"] for s in st) if st else ""))
    n = 0
    for title, intro, st in SECTIONS:
        L += ["", f"## {title}", "", intro.strip("\n")]
        for s in st:
            n += 1
            L += ["", f"### Step {n}: {s['title']}", ""]
            if (IMG / f"{s['key']}.jpg").exists():
                L += [f"![{s['title']}](img/{s['key']}.jpg)", ""]
            L.append(s["text"])
    L += ["", "## Screw summary", "", "| Screw | Qty | Where |", "|---|--:|---|"]
    L += [f"| {size} | {q} | {use} |" for size, q, use in screw_rows()]
    return "\n".join(L) + "\n"


def screw_rows():
    """[(size, qty, use)] of every screw use (the part modules' screws())."""
    from parts import hardware
    return [(f"M2x{length:g}", len(seats), use) for use, length, seats, _ in hardware.items()]


# ----------------------------------------------------------------------------- PDF
CSS = """
@page { size: A4; margin: 14mm 14mm 16mm 14mm; }
body { font-family: "DejaVu Sans", Arial, sans-serif; font-size: 10pt; line-height: 1.38; color: #222; }
h1 { font-size: 22pt; margin: 0 0 4mm; }
h2 { font-size: 15pt; border-bottom: 2px solid #2f5fa8; padding-bottom: 1mm; margin: 0 0 3mm;
     break-before: page; color: #1d3f75; }
h3 { font-size: 11.5pt; margin: 0 0 2mm; color: #1d3f75; }
.step { break-inside: avoid; margin: 0 0 6mm; padding-top: 2mm; border-top: 1px solid #ccd; }
.step img { display: block; max-width: 100%; max-height: 82mm; margin: 1mm auto 2mm; }
.cover img { width: 100%; margin: 8mm 0; }
.intro { margin-bottom: 4mm; }
table { border-collapse: collapse; margin: 2mm 0; font-size: 9pt; }
th, td { border: 1px solid #bbb; padding: 1mm 2mm; text-align: left; vertical-align: top; }
code { font-size: 8.5pt; background: #f1f2f5; padding: 0 1px; }
ul { margin: 1mm 0 1mm 0; padding-left: 5mm; } li { margin: 0.6mm 0; }
a { color: inherit; text-decoration: none; }
.toc li { margin: 1.2mm 0; } .small { color: #666; font-size: 8.5pt; }
"""


def html():
    """The manual as one HTML page for printing: a section per page break, steps never split."""
    import datetime
    import markdown as md
    def conv(t):
        t = re.sub(r"\[([^\]]+)\]\((?:\.\./)*([^)]+)\)",          # repo links -> plain text
                   lambda m: m[1] if m[1] == m[2] else f"{m[1]} ({m[2]})", t)
        t = re.sub(r"(?m)^((?!- |  )[^\n]+)\n(- )", r"\1\n\n\2", t)   # a list needs a blank line before it
        return md.markdown(t, extensions=["tables"])
    H = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{P.NAME} - assembly manual</title>"
         f"<style>{CSS}</style></head><body>",
         f"<div class='cover'><h1>{P.NAME}</h1><p>Assembly manual</p>",
         f"<img src='../{COVER.name}'>" if COVER.exists() else "",
         f"<p class='small'>Generated from the model by tools/manual.py, {datetime.date.today():%Y-%m-%d}.</p>",
         "<ol class='toc'>"]
    for title, _, st in SECTIONS:
        H.append(f"<li><b>{title}</b>" + (": " + ", ".join(s["title"] for s in st) if st else "") + "</li>")
    H.append("</ol></div>")
    n = 0
    for title, intro, st in SECTIONS:
        H += [f"<h2>{title}</h2>", f"<div class='intro'>{conv(intro)}</div>"]
        for s in st:
            n += 1
            img = IMG / f"{s['key']}.jpg"
            H.append(f"<div class='step'><h3>Step {n}: {s['title']}</h3>"
                     + (f"<img src='img/{img.name}'>" if img.exists() else "") + conv(s["text"]) + "</div>")
    rows = "".join(f"<tr><td>{size}</td><td>{q}</td><td>{use}</td></tr>" for size, q, use in screw_rows())
    H.append(f"<h2>Screw summary</h2><table><tr><th>Screw</th><th>Qty</th><th>Where</th></tr>{rows}</table>")
    H.append("</body></html>")
    return "\n".join(H)


def _no_memcap():
    """Child process: lift memlimit.py's soft RLIMIT_AS (only the soft limit is set) back to the hard one."""
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (resource.getrlimit(resource.RLIMIT_AS)[1],) * 2)


def pdf():
    """docs/assembly/manual.pdf: html() printed by headless Chrome (its own throwaway profile)."""
    import shutil
    import subprocess
    import tempfile
    chrome = next((shutil.which(c) for c in ("google-chrome", "chromium", "chromium-browser")
                   if shutil.which(c)), None)
    if chrome is None:
        raise SystemExit("PDF: no Chrome / Chromium found")
    page = OUT / "_manual_print.html"             # next to img/ so the relative paths work
    page.write_text(html())
    out = OUT / "manual.pdf"
    try:
        with tempfile.TemporaryDirectory() as prof:
            subprocess.run([chrome, "--headless=new", "--disable-gpu", f"--user-data-dir={prof}",
                            "--no-pdf-header-footer", f"--print-to-pdf={out}", page.as_uri()],
                           check=True, capture_output=True, timeout=120,
                           preexec_fn=_no_memcap)   # Chrome reserves far more address space than 12 GB
    finally:
        page.unlink(missing_ok=True)
    print("wrote", out.relative_to(ROOT), f"{out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    args = sys.argv[1:]
    OUT.mkdir(parents=True, exist_ok=True)
    IMG.mkdir(exist_ok=True)
    if not ("--text" in args or "--pdf" in args) or [a for a in args if not a.startswith("-")]:
        only = [a for a in args if not a.startswith("-")]
        todo = [s for s in steps() if not only or any(fnmatch.fnmatchcase(s["key"], p) for p in only)]
        sc = scene()
        from ocp_viewer import show
        for s in todo:
            render(s, sc, show)
        keys = {s["key"] for s in steps()}
        for f in IMG.glob("*.jpg"):
            if f.stem not in keys:
                f.unlink()
    (OUT / "MANUAL.md").write_text(markdown())
    print("wrote", (OUT / "MANUAL.md").relative_to(ROOT))
    if "--text" not in args:
        pdf()
