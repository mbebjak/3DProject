"""M2 pilot holes (self-tapping): Ø M2_TAP_D with a 45° M2_TAP_CHAMFER at the entry so the screw's
first thread has a place to catch. Every pilot in the model is cut with `pilot()`."""
import math

from build123d import Align, Cone, Cylinder, Pos

import params as P

CMIN = (Align.CENTER, Align.CENTER, Align.MIN)


def pilot_volume(depth):
    """Volume pilot(depth) removes below its entry face (bore + entry chamfer)."""
    r, c = P.M2_TAP_D / 2, P.M2_TAP_CHAMFER
    return math.pi * (r * r * depth + c * c * (r + c / 3))


def pilot(depth, over=1.0):
    """Pilot tool: entry face at z = 0, hole runs `depth` into +z (the material); the plain bore
    overshoots `over` out of the entry face, the chamfer cone 0.2 (booleans need no coincident faces).
    Place it with Pos(entry) * Rot(...) so +z points into the part."""
    r, c, o = P.M2_TAP_D / 2, P.M2_TAP_CHAMFER, 0.2
    bore = Pos(0, 0, -over) * Cylinder(r, depth + over, align=CMIN)
    cone = Pos(0, 0, -o) * Cone(r + c + o, r, c + o, align=CMIN)
    return bore + cone
