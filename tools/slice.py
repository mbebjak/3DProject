"""Slice every printed piece with Bambu Studio (CLI): print plates, exact grams, printability.

    .venv/bin/python tools/slice.py            # all groups (run build.py first: exports/print/*.stl)
    .venv/bin/python tools/slice.py black_0.4  # only these groups (<filament>_<nozzle>)

* Plates: one Bambu project 3MF per filament + nozzle (colors.FILAMENT_FOR / params.PRINT_NOZZLE_FOR)
  -> exports/plates/<filament>_<nozzle>.3mf: A1 mini, Smooth PEI (params.PRINT_SLICER), the
  filament's preset (colors.FILAMENTS["preset"]). Fixed plates first (params.PRINT_PLATES), the
  rest auto-arranged (rotations about Z allowed) onto as many plates as it takes; every plate is
  arranged by Bambu Studio (assemble list), each piece carrying its print profile's settings
  (params.PRINT_PROFILES via PRINT_PROFILE_FOR) as per-object settings. Sliced, ready to send;
  open it in Bambu Studio to look / tweak.
* Weights: grams per piece from the G-code (extrusion between the per-object markers) ->
  sliced.json (committed; mass.py uses it instead of its estimate while the piece's volume still
  matches) and PRINTING.md (plates, times, grams, printability).
* Printability (no supports, except the pieces in params.PRINT_SUPPORT_FOR: tree supports there,
  their grams kept apart from the piece's): the slicer's warnings (floating regions), and our own
  check of every layer against the one below (G-code, supports count as below): bridges
  spanning more than params.PRINT_MAX_BRIDGE over air (not over the part's own infill), paths
  with nothing printed below them (mid-air; a short span with both ends resting counts as a
  bridge), located in the piece's print STL coordinates; overhang-wall length per piece.

Bambu Studio: newest ~/Applications/*Bambu*Studio*.AppImage (or $BAMBU_STUDIO). Presets come from
its config (~/.config/BambuStudio: system + the user's own), flattened (the CLI doesn't follow
"inherits").
"""
import datetime
import json
import math
import os
import re
import shutil
import subprocess
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import params as P
from colors import FILAMENTS, filament_for, nozzle_for, profile_for

PRINT = ROOT / "exports" / "print"
PLATES = ROOT / "exports" / "plates"
WORK = ROOT / ".cache" / "slice"
CONF = Path.home() / ".config" / "BambuStudio"


# ------------------------------------------------------------------ Bambu Studio + presets
def bambu():
    if os.environ.get("BAMBU_STUDIO"):
        return os.environ["BAMBU_STUDIO"]
    def ver(p):                  # v02.09.02.62 in the file name; unversioned names sort first
        m = re.search(r"v(\d+)\.(\d+)\.(\d+)\.(\d+)", p.name)
        return tuple(map(int, m.groups())) if m else (0,)
    found = sorted(Path.home().glob("Applications/*ambu*tudio*.AppImage"), key=ver)
    if not found:
        raise SystemExit("Bambu Studio AppImage not found in ~/Applications (or set $BAMBU_STUDIO)")
    return str(found[-1])


_IDX = {}


def preset(name):
    """Flattened preset (inherits resolved) by name, from the system + user presets."""
    if not _IDX:
        for p in [*(CONF / "system" / "BBL").rglob("*.json"), *(CONF / "user").rglob("*.json")]:
            try:
                d = json.loads(p.read_text())
            except Exception:
                continue
            if isinstance(d, dict) and "name" in d:
                _IDX.setdefault(d["name"], d)
    if name not in _IDX:
        raise KeyError(f"Bambu Studio preset not found: {name!r}")
    d = _IDX[name]
    out = preset(d["inherits"]) if d.get("inherits") else {}
    out.update(d)
    out.pop("inherits", None)
    out["from"] = "system"
    return out


def filament_preset(key, nozzle):
    """The filament's preset, its "<preset> <n> nozzle" variant if there is one."""
    base = FILAMENTS[key]["preset"]
    try:
        return preset(f"{base} {nozzle} nozzle")
    except KeyError:
        return preset(base)


# ------------------------------------------------------------------ meshes
def _stl_triangles(path):
    b = path.read_bytes()
    n = int.from_bytes(b[80:84], "little")
    return np.frombuffer(b, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                         count=n, offset=84)["v"].astype(float)


def _stl_vertices(path):
    return _stl_triangles(path).reshape(-1, 3)


from mass import stl_volume  # noqa: E402  (volume of a print STL; sliced.json freshness)


# ------------------------------------------------------------------ 3MF
def piece_name(name):
    """Piece name of a Bambu object name: 'cab_front.stl' / assembled 'cab_front_1' -> 'cab_front'."""
    name = name.removesuffix(".stl")
    if not (PRINT / f"{name}.stl").exists():
        name = re.sub(r"_\d+$", "", name)
    return name


def plate_objects(path):
    """{plate index: {label id: name}} from a sliced 3MF."""
    s = zipfile.ZipFile(path).read("Metadata/slice_info.config").decode()
    out = {}
    for blk in s.split("<plate>")[1:]:
        i = int(re.search(r'key="index" value="(\d+)"', blk)[1])
        out[i] = {int(a): piece_name(b)
                  for a, b in re.findall(r'<object identify_id="(\d+)" name="([^"]+)"', blk)}
    return out


# ------------------------------------------------------------------ G-code
PLATE_STRIDE = 216.0  # Bambu lays plates out on a grid, bed size x 1.2 apart (A1 mini 180)
CELL = 0.25          # occupancy grid (mm) for the layer-below checks
STEP = 0.2           # sampling step along the paths
BRIDGE_REACH = 0.5   # a bridge sample rests on the layer below if something was printed within this
FLOAT_REACH = 2.0    # other paths: nothing printed below within this = in mid-air (a 1-2 mm ledge
                     # over one layer, e.g. a groove's ceiling, prints fine)
MIN_REGION = 5       # mid-air samples (every 5th of the 0.2 mm steps -> ~5 mm of path) to report a region


def _arc(x0, y0, x1, y1, i, j, cw):
    """Chord points of a G2 / G3 arc (excluding the start)."""
    cx, cy = x0 + i, y0 + j
    r = math.hypot(i, j)
    a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    da = a1 - a0
    if cw and da >= 0:
        da -= 2 * math.pi
    elif not cw and da <= 0:
        da += 2 * math.pi
    n = max(1, int(abs(da) * r / 0.5))
    return [(cx + r * math.cos(a0 + da * k / n), cy + r * math.sin(a0 + da * k / n)) for k in range(1, n + 1)]


class _Layers:
    """Per-layer check of every extrusion against what the layer below printed (per plate)."""

    def __init__(self):
        from scipy import ndimage
        self.nd = ndimage
        n = int(260 / CELL)                       # plate + margin
        self.prev = np.zeros((n, n), bool)
        self.sup = np.zeros((n, n), bool)         # support printed one layer further down: the part
                                                  # rests on it across the support's top z gap
        self.seg = []                             # (obj, kind, x0, y0, x1, y1) of the current layer
        self.first = True
        k = lambda r: np.hypot(*np.mgrid[-int(r / CELL):int(r / CELL) + 1,
                                         -int(r / CELL):int(r / CELL) + 1]) * CELL <= r
        self.kb, self.kf = k(BRIDGE_REACH), k(FLOAT_REACH)
        self.bridges = defaultdict(list)          # obj -> [(unsupported span mm, z, x, y)]
        self.floating = defaultdict(list)         # obj -> [(z, x, y)] samples in mid-air

    def flush(self, z):
        if not self.seg:
            return
        obj = np.array([s[0] for s in self.seg])
        kind = np.array([s[1] for s in self.seg])
        a = np.array([s[2:] for s in self.seg], float)
        L = np.hypot(a[:, 2] - a[:, 0], a[:, 3] - a[:, 1])
        n = np.maximum(1, np.ceil(L / STEP).astype(int)) + 1
        idx = np.repeat(np.arange(len(a)), n)
        t = np.concatenate([np.linspace(0, 1, k) for k in n])
        px = a[idx, 0] + (a[idx, 2] - a[idx, 0]) * t
        py = a[idx, 1] + (a[idx, 3] - a[idx, 1]) * t
        ix = np.clip((px / CELL).astype(int), 0, self.prev.shape[0] - 1)
        iy = np.clip((py / CELL).astype(int), 0, self.prev.shape[1] - 1)
        if not self.first:                       # dilate only round this layer's paths (speed)
            r = self.kf.shape[0]
            x0, y0 = max(ix.min() - r, 0), max(iy.min() - r, 0)
            sub = self.prev[x0:ix.max() + r + 1, y0:iy.max() + r + 1]
            okb = self.nd.binary_dilation(sub, self.kb)[ix - x0, iy - y0]
            okf = self.nd.binary_dilation(sub, self.kf)[ix - x0, iy - y0]
            starts = np.concatenate([[0], np.cumsum(n)[:-1]])
            for s in np.flatnonzero(kind == 1):                 # bridges: longest run in mid-air
                o = okb[starts[s]:starts[s] + n[s]]
                if o.all():
                    continue
                run = best = 0
                for v in o:
                    run = 0 if v else run + 1
                    best = max(best, run)
                if best * STEP > 2:
                    m = starts[s] + n[s] // 2
                    self.bridges[obj[s]].append((best * STEP, z, px[m], py[m]))
            bad = ~okf & (kind[idx] == 0)
            for s in np.unique(idx[bad]):          # a short span with both ends resting = a bridge
                o = okf[starts[s]:starts[s] + n[s]]
                i = 0
                while i < len(o):
                    if o[i]:
                        i += 1
                        continue
                    j = i
                    while j < len(o) and not o[j]:
                        j += 1
                    if i > 0 and j < len(o) and (j - i) * STEP <= P.PRINT_MAX_BRIDGE:
                        bad[starts[s] + i:starts[s] + j] = False
                    i = j
            for o_ in np.unique(obj[idx][bad]):
                sel = bad & (obj[idx] == o_)
                self.floating[o_] += [(z, x, y) for x, y in zip(px[sel][::5], py[sel][::5])]
        self.prev[:] = self.sup
        self.prev[ix, iy] = True
        self.sup[:] = False
        s_ = kind[idx] == 2
        self.sup[ix[s_], iy[s_]] = True
        self.seg = []
        self.first = False


def parse_gcode(path, only=None):
    """{label id: dict(mm=filament mm, support_mm, overhang_mm (overhang-wall length), bridges=
    [(span over air mm, z, x, y)], floating=[(z, x, y)] samples printed in mid-air)} + header
    (density, diameter). Plate coordinates. only: the label id of a plate's single object (Bambu
    writes no per-object markers then): everything but the prime line ("Custom") is it."""
    objs = defaultdict(lambda: dict(mm=0.0, support_mm=0.0, overhang_mm=0.0, bridges=[], floating=[]))
    head = {}
    lay = _Layers()
    cur, feat, z = None, "", 0.0
    x = y = 0.0
    num = re.compile(r"([XYEIJ])(-?[\d.]+)")
    with open(path) as f:
        for line in f:
            if line[0] == ";":
                if line.startswith("; FEATURE: "):
                    feat = line[11:].strip()
                    if only is not None:
                        cur = None if feat == "Custom" else only
                elif line.startswith("; Z_HEIGHT:"):
                    lay.flush(z)
                    z = float(line.split(":")[1])
                elif line.startswith("; start printing object, unique label id: "):
                    cur = int(line.rsplit(":", 1)[1])
                elif line.startswith("; stop printing object"):
                    cur = None
                elif line.startswith("; filament_density:"):
                    head["density"] = float(line.split(":")[1].split(",")[0])
                elif line.startswith("; filament_diameter:"):
                    head["diameter"] = float(line.split(":")[1].split(",")[0])
                continue
            g = line[:3]
            if g not in ("G1 ", "G0 ", "G2 ", "G3 "):
                continue
            v = dict(num.findall(line.split(";", 1)[0]))
            nx, ny = float(v.get("X", x)), float(v.get("Y", y))
            e = float(v.get("E", 0))
            if cur is not None and e > 0 and ("X" in v or "Y" in v):
                o = objs[cur]
                o["mm"] += 0 if "Support" in feat else e          # support: thrown away, own total
                pts = _arc(x, y, nx, ny, float(v.get("I", 0)), float(v.get("J", 0)), g == "G2 ") \
                    if g in ("G2 ", "G3 ") else [(nx, ny)]
                if "Support" in feat:
                    o["support_mm"] += e
                k = 1 if feat == "Bridge" else 2 if "Support" in feat else 0
                px, py = x, y
                for qx, qy in pts:
                    if feat == "Overhang wall":
                        o["overhang_mm"] += math.hypot(qx - px, qy - py)
                    lay.seg.append((cur, k, px, py, qx, qy))
                    px, py = qx, qy
            x, y = nx, ny
    lay.flush(z)
    for k, v in lay.bridges.items():
        objs[k]["bridges"] = v
    for k, v in lay.floating.items():
        objs[k]["floating"] = v
    return objs, head


def placements(path, plate, result_objects):
    """{name: function plate (x, y, z) -> STL (print orientation) coordinates} for one plate."""
    z = zipfile.ZipFile(path)
    ms = z.read("Metadata/model_settings.config").decode()
    names = dict(re.findall(r'<object id="(\d+)">\s*<metadata key="name" value="([^"]+)"', ms))
    model = z.read("3D/3dmodel.model").decode()
    rot = {}
    for oid, tr in re.findall(r'<item objectid="(\d+)"[^>]*transform="([^"]+)"', model):
        m = [float(v) for v in tr.split()]
        rot[names.get(oid, oid)] = np.array([[m[0], m[3]], [m[1], m[4]]])   # 3MF: row vectors
    out = {}
    for o in result_objects:
        R = rot.get(o["name"], np.eye(2))
        name = piece_name(o["name"])
        V = _stl_vertices(PRINT / f"{name}.stl")
        q = V[:, :2] @ R.T
        c_stl = (q.min(0) + q.max(0)) / 2
        c_pl = np.array([o["bbox"]["x"] + o["bbox"]["width"] / 2, o["bbox"]["y"] + o["bbox"]["depth"] / 2])
        c_pl = np.mod(c_pl, PLATE_STRIDE)        # project coords: plate n sits a stride over / down
        z0 = V[:, 2].min()
        out[name] = (lambda R, c_stl, c_pl, z0: lambda x, y, zz: (
            *(np.array([x, y]) - c_pl + c_stl) @ R, zz + z0))(R, c_stl, c_pl, z0)
    return out


def regions(samples, gap=3.0):
    """Cluster mid-air samples [(z, x, y)] into regions: [(n samples, (min xyz), (max xyz))]."""
    pts = np.array(samples, float)
    if not len(pts):
        return []
    lab = -np.ones(len(pts), int)
    k = 0
    for i in range(len(pts)):
        if lab[i] >= 0:
            continue
        lab[i] = k
        stack = [i]
        while stack:
            j = stack.pop()
            near = np.flatnonzero((lab < 0) & (np.abs(pts - pts[j]).max(1) <= gap))
            lab[near] = k
            stack += near.tolist()
        k += 1
    return sorted(((int((lab == c).sum()), pts[lab == c].min(0), pts[lab == c].max(0)) for c in range(k)),
                  key=lambda r: -r[0])


# ------------------------------------------------------------------ run
def run(cmd, log):
    r = subprocess.run(cmd, capture_output=True, text=True)
    log.write_text(r.stdout + r.stderr)
    return r.stdout + r.stderr


def slice_group(group, pieces, exe):
    fk, nozzle = group
    gname = f"{fk}_{nozzle}"
    wd = WORK / gname
    shutil.rmtree(wd, ignore_errors=True)
    (wd / "out").mkdir(parents=True)
    machine = preset(P.PRINT_SLICER["printer"].format(n=nozzle))
    process = preset(P.PRINT_SLICER["process"][nozzle])
    process["curr_bed_type"] = P.PRINT_SLICER["bed"]
    fil = filament_preset(fk, nozzle)
    fil["filament_colour"] = [FILAMENTS[fk]["hex"]]
    for n, d in (("machine", machine), ("process", process), ("filament", fil)):
        (wd / f"{n}.json").write_text(json.dumps(d, indent=1))
    settings = ["--load-settings", f"{wd / 'machine.json'};{wd / 'process.json'}",
                "--load-filaments", str(wd / "filament.json")]
    # plates: the fixed ones (params.PRINT_PLATES), then the rest as Bambu's arrange splits them
    plates_in = [(name, [p for p in ps if p in pieces])
                 for name, ps in {**P.PRINT_PLATES.get(fk, {}), **P.PRINT_PLATES.get(gname, {})}.items()]
    plates_in = [pl for pl in plates_in if pl[1]]
    rest = [p for p in pieces if not any(p in ps for _, ps in plates_in)]
    if rest:                     # 1) arrange the rest alone to see how it splits into plates
        (wd / "auto").mkdir()
        run([exe, "--debug", "2", "--arrange", "1", "--allow-rotations", *settings, "--slice", "0",
             "--outputdir", str(wd / "auto"), *[str(PRINT / f"{p}.stl") for p in rest]], wd / "auto.log")
        r = json.loads((wd / "auto" / "result.json").read_text())
        if r.get("return_code", -1) != 0:
            raise SystemExit(f"{gname}: arrange failed: {r.get('error_string')}, see {wd / 'auto.log'}")
        for pl in r["sliced_plates"]:
            plates_in.append(("", [piece_name(o["name"]) for o in pl["objects"]]))
    # 2) one assemble list: every plate arranged, each piece with its profile's print settings.
    # Supports need more room than step 1 saw: a piece that doesn't fit any more moves to an
    # overflow plate (a new one when the overflow plate itself is full)
    over = None
    for _ in range(len(pieces)):
        asm = dict(plates=[dict(
            plate_name=name, need_arrange=True,
            objects=[dict(path=str(PRINT / f"{p}.stl"), count=1, filaments=[1],
                          print_params={k: str(v) for k, v in print_settings(p).items()})
                     for p in ps]) for name, ps in plates_in])
        (wd / "assemble.json").write_text(json.dumps(asm, indent=1))
        shutil.rmtree(wd / "out", ignore_errors=True)
        (wd / "out").mkdir()
        out = run([exe, "--debug", "2", "--allow-rotations", *settings,
                   "--load-assemble-list", str(wd / "assemble.json"), "--slice", "0",
                   "--outputdir", str(wd / "out"), "--export-3mf", f"{gname}.3mf"], wd / "slice.log")
        res = json.loads((wd / "out" / "result.json").read_text())
        m = re.search(r"arrange failed: ap.name (\S+) .*?plate index (\d+)", out)
        if res.get("return_code", -1) == 0 or not m:
            break
        p, k = piece_name(m[1]), int(m[2])
        if k >= len(plates_in) or p not in plates_in[k][1] or len(plates_in[k][1]) == 1:
            break
        plates_in[k][1].remove(p)
        if over is None or over == k:
            plates_in.append(("", []))
            over = len(plates_in) - 1
        plates_in[over][1].append(p)
        print(f"  {p} doesn't fit plate {k + 1} any more (supports): -> plate {over + 1}")
    if res.get("return_code", -1) != 0:
        raise SystemExit(f"{gname}: slicing failed: {res.get('error_string')}, see {wd / 'slice.log'}")
    PLATES.mkdir(parents=True, exist_ok=True)
    final = PLATES / f"{gname}.3mf"
    shutil.copy(wd / "out" / f"{gname}.3mf", final)
    warn = defaultdict(list)
    for m in re.findall(r"slicing warnings: (.*)", out):
        o = re.search(r"object (\S+?)(?:\.stl)? ", m)
        msg = re.sub(r"\s*Please .*", "", m.replace(o[0], "object ") if o else m).strip()
        warn[piece_name(o[1]) if o else ""].append(msg)
    names = plate_objects(final)
    plates, rows = [], {}
    for pl in res["sliced_plates"]:
        i = pl["id"]
        objs, head = parse_gcode(wd / "out" / f"plate_{i}.gcode",
                                 only=next(iter(names[i])) if len(names[i]) == 1 else None)
        g_mm = math.pi * (head.get("diameter", 1.75) / 2) ** 2 * head.get("density", 1.27) / 1000
        plates.append(dict(file=final.name, plate=i, name=plates_in[i - 1][0], time_h=round(pl["total_predication"] / 3600, 2),
                           g=round(sum(f["total_used_g"] for f in pl["filaments"]), 1),
                           pieces=sorted(names[i].values())))
        to_stl = placements(final, i, pl["objects"])
        xyz = lambda name, z, x, y: [round(float(v), 1) for v in to_stl[name](x, y, z)]
        for lid, name in names[i].items():
            o = objs.get(lid, dict(mm=0, support_mm=0, overhang_mm=0, bridges=[], floating=[]))
            long = sorted((b for b in o["bridges"] if b[0] > P.PRINT_MAX_BRIDGE), key=lambda b: -b[0])
            mid_air = [r for r in regions(o["floating"]) if r[0] >= MIN_REGION]
            rows[name] = dict(
                g=round(o["mm"] * g_mm, 2), volume=round(stl_volume(PRINT / f"{name}.stl"), 1),
                filament=fk, nozzle=nozzle, profile=profile_for(name), plate=f"{final.name} #{i}",
                support_g=round(o["support_mm"] * g_mm, 2), overhang_wall_mm=round(o["overhang_mm"]),
                max_bridge_mm=round(max((b[0] for b in o["bridges"]), default=0), 1),
                long_bridges=[dict(span=round(b[0], 1), at=xyz(name, *b[1:])) for b in long[:5]],
                mid_air=[dict(samples=n, min=xyz(name, *lo), max=xyz(name, *hi)) for n, lo, hi in mid_air[:5]],
                warnings=warn.get(name, []))
    return plates, rows, warn.get("", [])


def print_settings(piece):
    """Per-object Bambu settings: the piece's profile (+ supports if it is in PRINT_SUPPORT_FOR)."""
    return {**P.PRINT_PROFILES[profile_for(piece)],
            **(P.PRINT_SUPPORT if piece in P.PRINT_SUPPORT_FOR else {})}


def flags(r):
    """Printability findings of a piece (sliced.json row) as text; coordinates = its print STL."""
    f = list(r["warnings"])
    if r["support_g"]:
        f.append(f"support {r['support_g']} g")
    for b in r["long_bridges"]:
        f.append(f"bridge {b['span']} mm over air at {tuple(b['at'])}")
    for m in r["mid_air"]:
        f.append(f"mid-air from {tuple(m['min'])} to {tuple(m['max'])}")
    return f


def report(plates, rows, version):
    """PRINTING.md."""
    L = ["# Printing", "",
         "Generated by `tools/slice.py` (Bambu Studio CLI) - don't edit here: printer / plate / profiles in "
         "`params.py` (`PRINT_SLICER`, `PRINT_PROFILES`, `PRINT_PROFILE_FOR`, `PRINT_SUPPORT_FOR`), filaments in `colors.py`.", "",
         f"Sliced with Bambu Studio {version}, {P.PRINT_SLICER['printer'].format(n='<n>')}, "
         f"{P.PRINT_SLICER['bed']} (Smooth PEI), tree supports only on: "
         f"{', '.join(P.PRINT_SUPPORT_FOR) or 'nothing'} (`PRINT_SUPPORT_FOR`; support grams in the flags, not in the piece's). "
         f"Plate files: `exports/plates/<filament>_<nozzle>.3mf` (open in Bambu Studio, already sliced).", "",
         "## Print profiles", "", "| Profile | Walls | Top / bottom layers | Infill | Pieces |", "|---|--:|--:|--:|---|"]
    for k, v in P.PRINT_PROFILES.items():
        ps = sorted(n for n, r in rows.items() if r["profile"] == k)
        L.append(f"| {k} | {v['wall_loops']} | {v['top_shell_layers']} / {v['bottom_shell_layers']} | "
                 f"{v['sparse_infill_density']} | {', '.join(ps)} |")
    L += ["", "## Plates", "", "| File | Plate | Filament | Time | Grams | Pieces |", "|---|--:|---|--:|--:|---|"]
    tot = defaultdict(lambda: [0.0, 0.0])
    for p in plates:
        fk = p["file"].removesuffix(".3mf").rsplit("_", 1)[0]
        tot[fk][0] += p["g"]; tot[fk][1] += p["time_h"]
        h = p["time_h"]
        L.append(f"| {p['file']} | {p['plate']}{' ' + p['name'] if p.get('name') else ''} | {FILAMENTS[fk]['name']} | {int(h)} h {round(h % 1 * 60):02d} min | "
                 f"{p['g']:.1f} | {', '.join(p['pieces'])} |")
    L += ["", "| Filament | Grams | Time |", "|---|--:|--:|"]
    for fk, (g, h) in tot.items():
        L.append(f"| {FILAMENTS[fk]['name']} | {g:.0f} | {h:.1f} h |")
    L.append(f"| **Total** | **{sum(v[0] for v in tot.values()):.0f}** | **{sum(v[1] for v in tot.values()):.1f} h** |")
    L += ["", "## Pieces", "",
          f"Flags: slicer warnings (floating regions), support material, bridges spanning more than "
          f"{P.PRINT_MAX_BRIDGE:.0f} mm over air (`PRINT_MAX_BRIDGE`; bridges over the part's own sparse "
          f"infill don't count), paths printed with nothing below within {FLOAT_REACH} mm (mid-air, "
          f"x y z range). Positions in the piece's print STL (`exports/print/`, print orientation, z up). "
          f"Longest bridge = over air. Overhang wall = length of perimeters the slicer printed as "
          f"overhangs (slowed, fan up) - a sag risk where large.", "",
          "| Piece | Profile | Grams | Longest bridge | Overhang wall | Flags |", "|---|---|--:|--:|--:|---|"]
    for n in sorted(rows):
        r = rows[n]
        L.append(f"| {n} | {r['profile']} | {r['g']:.1f} | {r['max_bridge_mm']:.1f} mm | "
                 f"{r['overhang_wall_mm'] / 1000:.2f} m | {'; '.join(flags(r)) or 'ok'} |")
    (ROOT / "PRINTING.md").write_text("\n".join(L) + "\n")


def main():
    exe = bambu()
    WORK.mkdir(parents=True, exist_ok=True)        # (it writes a result.json into the cwd)
    version = re.search(r"BambuStudio-([\d.]+)", subprocess.run([exe, "--help"], capture_output=True,
                                                                 text=True, cwd=WORK).stdout)[1]
    pieces = sorted(p.stem for p in PRINT.glob("*.stl"))
    if not pieces:
        raise SystemExit("no exports/print/*.stl - run build.py first")
    groups = defaultdict(list)
    for p in pieces:
        fk = filament_for(p)
        if fk is None:
            print(f"skip {p}: no filament (colors.FILAMENT_FOR)")
            continue
        groups[(fk, nozzle_for(p))].append(p)
    only = sys.argv[1:]
    old = json.loads((ROOT / "sliced.json").read_text()) if (ROOT / "sliced.json").exists() else {}
    plates = [p for p in old.get("plates", []) if only and p["file"].removesuffix(".3mf") not in only]
    rows = {k: v for k, v in old.get("pieces", {}).items()
            if only and f"{v['filament']}_{v['nozzle']}" not in only}
    for g, ps in groups.items():
        name = f"{g[0]}_{g[1]}"
        if only and name not in only:
            continue
        print(f"slicing {name}: {len(ps)} pieces ...", flush=True)
        pl, rw, w = slice_group(g, ps, exe)
        plates += pl
        rows.update(rw)
        for p in pl:
            print(f"  plate {p['plate']}: {p['g']:.1f} g, {p['time_h']:.1f} h - {', '.join(p['pieces'])}")
        for n, r in rw.items():
            for fl in flags(r):
                print(f"  ! {n}: {fl}")
        for m in w:
            print(f"  ! {m}")
    plates.sort(key=lambda p: (p["file"], p["plate"]))
    (ROOT / "sliced.json").write_text(json.dumps(dict(
        slicer=f"Bambu Studio {version}", date=datetime.date.today().isoformat(),
        plates=plates, pieces=dict(sorted(rows.items()))), indent=1) + "\n")
    report(plates, rows, version)
    print(f"{len(rows)} pieces, {sum(r['g'] for r in rows.values()):.0f} g -> sliced.json, PRINTING.md, "
          f"exports/plates/")


if __name__ == "__main__":
    main()
