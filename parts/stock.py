"""Bought components by name: reference/parts/<name>.step (maker's / GrabCAD model, or one we drew),
in the model pose given by POSES. For the assembly (build.py), checks and keepouts."""
from functools import lru_cache
from pathlib import Path

from build123d import import_step
from build123d.topology import Shape

DIR = Path(__file__).resolve().parents[1] / "reference" / "parts"

POSES = {}            # name -> function(shape in its STEP frame) -> shape in model coordinates


@lru_cache(None)
def reference(name):
    """The STEP as it is. Re-wrapped: shapes straight from import_step carry metadata that makes
    export_step fail."""
    return Shape.cast(import_step(DIR / f"{name}.step").wrapped)


@lru_cache(None)
def load(name):
    return POSES.get(name, lambda s: s)(reference(name))


def names():
    return sorted(f.stem for f in DIR.glob("*.step"))
