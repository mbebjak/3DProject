"""Weight and centre of gravity; writes BOM.md and SHOPPING.md.

    .venv/bin/python mass.py      # build, print the summary, write the files (no viewer)
    build.py calls report() on every build.

Mass sources
* Bought components (BOUGHT): weighed by the user; position = centroid of the part in the assembly.
* Small stock (rods, tubes, bearings): the part modules' bought_items().
* M2 screws: the part modules' screws(), weight per length (screw_g).
* Allowances (ALLOWANCES): estimates for wiring, glue etc. - edit as known.
* Printed parts: the slicer's grams (sliced.json, tools/slice.py) while the piece's print STL still has
  the volume that was sliced (scaled by the volume ratio, SLICED_TOL); else estimated from the geometry:
  solid skin (the profile's walls x line width) around a core at the profile's infill, scaled by
  params.PRINT_MASS_FACTOR.

Volumes are integrated on triangle meshes (OCCT .volume can be wrong on lofted / spline solids).
"""
import json
import math
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import params as P
from colors import FILAMENTS, filament_for, profile_for

# ------------------------------------------------------------------ bill of materials
BOUGHT = {}           # name -> (grams each, qty, part name in the assembly, note)
ALLOWANCES = {}       # name -> (grams, (x, y, z) where the mass sits, note)
WHERE = {}            # shop links: BOM item name prefix -> markdown (note the date checked)
HAVE = ()             # already in the user's spare parts (BOM item name prefixes): not to buy
# where each M2 length comes from. Stainless ISO 7380 M2 isn't sold by CZ / SK shops (only black-oxide
# steel, which rusts)
SCREW_WHERE = {6: "AliExpress (304)", 8: "AliExpress (304)", 10: "user's stock", 12: "user's stock"}


def screw_g(length):
    """Grams of an M2 button head screw (estimate: 0.20 at 6 mm, 0.25 at 8, 0.30 at 10)."""
    return 0.05 + 0.025 * length


# ------------------------------------------------------------------ meshes
def _vol(tri):
    return np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6


def mesh(shape, tol=0.05):
    """(vertices (n, 3), triangles (m, 3)) of a shape, outward-wound (checked by signed volume)."""
    v, t = shape.tessellate(tol, 0.2)
    V = np.array([(p.X, p.Y, p.Z) for p in v])
    T = np.array(t, dtype=int)
    return (V, T[:, ::-1]) if _vol(V[T]) < 0 else (V, T)


def props(V, T):
    """volume, volume centroid, surface area, area centroid of a closed mesh."""
    tri = V[T]
    d = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])) / 6     # tetra volumes
    vol = d.sum()
    cv = (d[:, None] * tri.sum(1) / 4).sum(0) / vol
    a = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    area = a.sum()
    return vol, cv, area, (a[:, None] * tri.mean(1)).sum(0) / area


def stl_volume(path):
    """mm³ of a binary STL (signed, divergence theorem)."""
    b = Path(path).read_bytes()
    n = int.from_bytes(b[80:84], "little")
    a = np.frombuffer(b, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                      count=n, offset=84)["v"].astype(float)
    return float(_vol(a))


# ------------------------------------------------------------------ printed parts
SLICED = ROOT / "sliced.json"
SLICED_TOL = 0.03       # slicer grams still used (scaled) while the volume is within 3 % of the sliced one


@lru_cache(maxsize=1)
def sliced():
    """{piece: {g, volume, profile, filament, ...}} from tools/slice.py, or {}."""
    return json.loads(SLICED.read_text())["pieces"] if SLICED.exists() else {}


def printed_mass(name, shape):
    """(grams, CoG) estimate of a print: solid skin + sparse core, the piece's profile and filament."""
    pr = P.PRINT_PROFILES[profile_for(name)]
    skin_t, infill = pr["wall_loops"] * P.PRINT_LINE_W, float(pr["sparse_infill_density"].rstrip("%")) / 100
    fk = filament_for(name)
    dens = getattr(P, FILAMENTS[fk].get("density", "PETG_DENSITY")) if fk else P.PETG_DENSITY
    k = dens * P.PRINT_MASS_FACTOR / 1000
    vol, cv, area, ca = props(*mesh(shape))
    skin = area * skin_t
    if skin >= vol:                          # thin part: all solid
        return vol * k, cv
    core = vol - skin
    m_core = core * infill
    c_core = (vol * cv - skin * ca) / core
    return (skin + m_core) * k, (skin * ca + m_core * c_core) / (skin + m_core)


# ------------------------------------------------------------------ report
def masses(parts, printed):
    """rows: (section, name, qty, grams total, CoG, note)"""
    import build
    from parts import hardware
    rows = []
    for name, (g, q, ref, note) in BOUGHT.items():
        rows.append(("Bought", name, q, g * q, props(*mesh(parts[ref]))[1], note))
    for m in build.modules().values():
        for name, q, g, c, note in getattr(m, "bought_items", list)():
            rows.append(("Bought", name, q, g, np.asarray(c, float), note))
    for use, length, seats, note in hardware.items():
        rows.append(("M2 hardware", f"M2x{length:g} button head - {use}", len(seats), screw_g(length) * len(seats),
                     np.mean([s for s, _ in seats], axis=0), note))
    for name, (g, pos, note) in ALLOWANCES.items():
        rows.append(("Allowances", name, 1, g, np.array(pos, float), note))
    stale = []
    for name, shp in printed.items():
        g, c = printed_mass(name, shp)
        fk = filament_for(name)
        how = f"estimated ({profile_for(name)})"
        s, stl = sliced().get(name), ROOT / "exports" / "print" / f"{name}.stl"   # build.py just wrote it
        if s and stl.exists():
            k = stl_volume(stl) / s["volume"]
            if abs(k - 1) <= SLICED_TOL:
                g, how = s["g"] * k, f"sliced ({s['profile']})"
            else:
                stale.append(name)
                how += f"; slicer data stale (volume x{k:.2f})"
        rows.append(("Printed", name, 1, g, c,
                     f"{how}; {FILAMENTS[fk]['name'] if fk else 'filament not set (colors.py)'}"))
    if stale:
        print(f"SLICED stale ({len(stale)}, estimated instead): {', '.join(stale)} - run tools/slice.py")
    return rows


def report(parts, printed, write=True):
    """Console summary + BOM.md + SHOPPING.md. Returns dict(rows, total, cog)."""
    rows = masses(parts, printed)
    total = sum(r[3] for r in rows)
    res = dict(rows=rows, total=total, cog=sum(r[3] * r[4] for r in rows) / total)
    print(f"WEIGHT {total:.0f} g   CoG ({', '.join(f'{v:.1f}' for v in res['cog'])}) mm")
    if write:
        write_bom(res)
        write_shopping(res)
    return res


def _by_filament(rows):
    out = {}
    for r in rows:
        if r[0] == "Printed":
            out.setdefault(filament_for(r[1]), []).append(r)
    return out


def write_bom(res):
    f = lambda v: ", ".join(f"{c:.0f}" for c in v)
    out = ["# Bill of materials and weight", "",
           "Generated by `build.py` / `mass.py` - don't edit here. What to buy: [SHOPPING.md](SHOPPING.md).", "",
           f"**Total {res['total']:.0f} g** - CoG ({f(res['cog'])}) mm", "",
           "Coordinates: see `params.py`.", ""]
    for sec in dict.fromkeys(r[0] for r in res["rows"]):
        rows = [r for r in res["rows"] if r[0] == sec]
        out += [f"## {sec} ({sum(r[3] for r in rows):.1f} g)", "",
                "| Item | Qty | Weight g | CoG x, y, z mm | Note |", "|---|--:|--:|---|---|"]
        out += [f"| {n} | {q} | {g:.1f} | {f(c)} | {note} |" for _, n, q, g, c, note in rows]
        out.append("")
    (ROOT / "BOM.md").write_text("\n".join(out))


def write_shopping(res):
    from parts import hardware
    where = lambda n: next((v for k, v in WHERE.items() if n.startswith(k)), "")
    out = ["# Shopping list", "",
           "Generated by `build.py` / `mass.py` - don't edit here: shop links in `mass.py` (`WHERE`, "
           "`SCREW_WHERE`). Weights and positions: [BOM.md](BOM.md).", ""]
    by_len = {}
    for use, length, seats, _ in hardware.items():
        by_len.setdefault(length, []).append((use, len(seats)))
    if by_len:
        out += [f"**Screws** - ISO 7380-1 M2 button head, hex socket (1.3 key), stainless A2 / 304; holes: "
                f"Ø{P.M2_TAP_D} pilot / Ø{P.M2_CLEAR_D} clearance. Buy = qty + spares.", "",
                "| Item | Qty | Buy | Uses | Where |", "|---|--:|--:|---|---|"]
        for L in sorted(by_len):
            q = sum(n for _, n in by_len[L])
            out.append(f"| M2x{L:g} | {q} | {q + max(2, math.ceil(q * 0.1))} | "
                       f"{', '.join(f'{u} {n}' for u, n in by_len[L])} | {SCREW_WHERE.get(L, 'not sourced - check')} |")
        out.append("")
    bought = [r for r in res["rows"] if r[0] == "Bought"]
    for title, rows in (("Parts and stock", [r for r in bought if not r[1].startswith(tuple(HAVE))]),
                        ("Have (spare parts, not to buy)", [r for r in bought if r[1].startswith(tuple(HAVE))])):
        if rows:
            out += [f"**{title}**", "", "| Item | Qty | Note | Where |", "|---|--:|---|---|"]
            out += [f"| {r[1]} | {r[2]} | {r[5]} | {where(r[1])} |" for r in rows] + [""]
    fil = _by_filament(res["rows"])
    if fil:
        out += ["**Filament** (model weight; +~20 % for supports / purge / brims)", "",
                "| Filament | g | ~g to have | Pieces |", "|---|--:|--:|---|"]
        for fk, rows in fil.items():
            g = sum(r[3] for r in rows)
            out.append(f"| {FILAMENTS[fk]['name'] if fk else 'not set'} | {g:.0f} | {g * 1.2:.0f} | "
                       f"{', '.join(r[1] for r in rows)} |")
        out.append("")
    (ROOT / "SHOPPING.md").write_text("\n".join(out))


if __name__ == "__main__":
    import build
    built = build.build()
    if built:
        report(built, build.printed_pieces(built))
    else:
        print("nothing to weigh yet (build.PARTS is empty)")
