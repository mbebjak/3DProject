"""Shared helpers for tools/check_<name>.py scripts (run together by tools/check_all.py).

    from checklib import finish, flag, vol
    flag(vol(a, b) < 0.05, f"a clear of b ({vol(a, b):.2f} mm3)")
    flag(a.distance_to(b) >= 0.5, ...)
    finish()                                  # prints ALL OK / SOME CHECKS FAILED, sets the exit code
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_ok = True


def flag(cond, msg):
    global _ok
    _ok &= bool(cond)
    print(("[OK ] " if cond else "[FAIL] ") + msg)


def vol(a, b):
    """Overlap volume (mm³) of two shapes; 0 only if they don't intersect. A failing boolean raises: it
    must not pass for "no collision"."""
    c = a & b
    if c is None:
        return 0.0
    return sum(s.volume for s in c.solids())


def finish():
    print("ALL OK" if _ok else "SOME CHECKS FAILED")
    sys.exit(0 if _ok else 1)
