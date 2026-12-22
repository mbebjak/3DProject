"""M2 hardware in 3D: every screw the part modules declare (their screws()), as a stainless ISO 7380
button head (params.M2_BUTTON) + plain Ø2 shank at its real head seat and axis. Viewer only ("hardware"
group; build.py --no-hardware leaves it out); mass.py counts and weighs the same list.

Each screw is one shared solid per length, placed by a Location (cheap: no booleans per screw).
"""
import math
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build123d import (Align, Compound, Cylinder, Plane, Pos, RegularPolygon, chamfer, extrude, fillet)

import params as P

CMIN = (Align.CENTER, Align.CENTER, Align.MIN)


@lru_cache(None)
def screw(length):
    """Screw in its own frame: head seat at the origin, thread along +z (0..length), head below."""
    k, r = P.M2_BUTTON["k"], P.M2_BUTTON["d"] / 2
    head = Pos(0, 0, -k) * Cylinder(r, k, align=CMIN)
    head = fillet(head.edges().sort_by()[0:1], 0.6 * k)          # dome-ish edge on the head top
    head -= Pos(0, 0, -k - 0.01) * extrude(RegularPolygon(1.3 / math.sqrt(3), 6), amount=0.7)   # 1.3 hex
    shank = Cylinder(1.0, length, align=CMIN)
    shank = chamfer(shank.edges().sort_by()[-1:], 0.25)
    s = head.fuse(shank).clean()
    s.label = f"M2x{length:g}"
    return s


def items():
    """[(use, length, [(seat point, thread direction)], note)] of every part module's screws()."""
    import build
    return [row for m in build.modules().values() for row in getattr(m, "screws", list)()]


def build_screws():
    """{"hw_<use>": compound of that use's screws}."""
    out = {}
    for use, length, seats, _ in items():
        placed = [screw(length).moved(Plane(origin=s, z_dir=d).location) for s, d in seats]
        out["hw_" + use.replace(" / ", "_").replace(" ", "_")] = Compound(placed)
    return out
