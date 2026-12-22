"""Movable parts animated in the viewer (play / pause / time slider at the bottom right).

    .venv/bin/python tools/animate.py <scene>|all [seconds per cycle]

A new motion (steering, suspension travel, tilting cab, ...) = a scene function listed in SCENES.

Moving parts stay in model coordinates. The viewer's rotation tracks turn a group about the world
origin, so each rotation track ("rx" / "ry" / "rz") gets a translation track ("t") t = p - R p (+ any
travel) that keeps the pivot axis in place: keep_pivot(). Tracks go on the group paths (/Group/<name>),
never on the leaf parts inside them.
"""
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build123d import Color, Compound


def group(shapes, label, color=None):
    for s in shapes:
        if color is not None:
            s.color = Color(color)
    return Compound(children=list(shapes), label=label)


def rot(axis, deg, p):
    """p rotated by deg about the world axis 'x' / 'y' / 'z' through the origin."""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    x, y, z = p
    return {"x": (x, y * c - z * s, y * s + z * c),
            "y": (x * c + z * s, y, -x * s + z * c),
            "z": (x * c - y * s, x * s + y * c, z)}[axis]


def keep_pivot(axis, pivot, deg, travel=(0.0, 0.0, 0.0)):
    """Translation that, after a rotation by deg about the world axis, puts pivot back (+ travel)."""
    r = rot(axis, deg, pivot)
    return tuple(p - q + t for p, q, t in zip(pivot, r, travel))


def ramp(t, t0, t1):
    """0 before t0, 1 after t1, smooth (cosine) in between."""
    if t <= t0:
        return 0.0
    if t >= t1:
        return 1.0
    return 0.5 - 0.5 * math.cos(math.pi * (t - t0) / (t1 - t0))


# ----------------------------------------------------------------------------- scenes
# Each scene returns (static shapes, {name: group}, [(name, action, values(u) -> list)]): values
# are taken at u = 0..1 of the cycle.

SCENES = {}          # name -> (scene function, seconds per cycle)


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if not SCENES or (which != "all" and which not in SCENES):
        raise SystemExit(f"no such scene: {which} (SCENES: {', '.join(SCENES) or 'none yet'})")
    names = list(SCENES) if which == "all" else [which]
    period = float(sys.argv[2]) if len(sys.argv) > 2 else max(SCENES[n][1] for n in names)

    static, moving, tracks = [], {}, []
    for n in names:
        s, m, t = SCENES[n][0]()
        static += s
        moving.update(m)
        tracks += t

    from ocp_vscode import Animation, set_port, show
    set_port(3939)
    fixed = Compound(children=static, label="fixed")
    show(fixed, *moving.values(), names=["fixed", *moving])

    steps = 96
    us = [i / steps for i in range(steps + 1)]
    times = [period * u for u in us]
    anim = Animation()
    for name, action, f in tracks:
        anim.add_track(f"/Group/{name}", action, times, [f(u) for u in us])
    anim.animate(speed=1)
    print(f"animating {', '.join(names)}: {period:g} s per cycle")


if __name__ == "__main__":
    main()
