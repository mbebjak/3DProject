"""Disk cache for slow, deterministic results (big lofted or many-boolean solids) in .cache/.

Each entry is keyed by a hash of the source files it depends on (params.py + parts/*.py by
default) and the build123d / OCP versions, so any edit there rebuilds it. Writes are atomic
(several check scripts may run in parallel and race for the same entry); older entries of the
same name are removed. Set CAD_NO_CACHE=1 to bypass the cache (always rebuild, don't write).

    shape("frame", build_fn)                      # BREP (exact geometry; labels / colours not kept)
    arrays("name", fn, extra=[path, ...])         # fn() -> {name: (array, ...)} as .npz
"""
import hashlib
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIR = ROOT / ".cache"
SOURCES = ["params.py", "parts/*.py"]       # default dependencies (globs relative to ROOT)


def enabled():
    return os.environ.get("CAD_NO_CACHE", "") in ("", "0")


def key(sources=SOURCES, extra=()):
    """Hash of the source files' contents, extra files' size + mtime, library versions."""
    h = hashlib.sha256()
    for pat in sources:
        for f in sorted(ROOT.glob(pat)):
            h.update(f.relative_to(ROOT).as_posix().encode())
            h.update(f.read_bytes())
    for f in map(Path, extra):
        st = f.stat()
        h.update(f"{f}:{st.st_size}:{st.st_mtime_ns}".encode())
    import build123d, OCP
    h.update(f"{build123d.__version__}:{getattr(OCP, '__version__', '')}:{sys.version}".encode())
    return h.hexdigest()[:16]


def _path(name, k, ext):
    return DIR / f"{name}-{k}.{ext}"


def _store(path, write):
    """write(tmp_path) then rename into place; drop older entries of the same name."""
    DIR.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=DIR, suffix=path.suffix)
    os.close(fd)
    try:
        write(tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    name = path.name.rsplit("-", 1)[0]
    for old in DIR.glob(f"{name}-*{path.suffix}"):
        if old != path:
            old.unlink(missing_ok=True)


def shape(name, fn, sources=SOURCES, extra=()):
    """fn() -> build123d Shape, cached as BREP."""
    if not enabled():
        return fn()
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape
    from build123d.topology import Shape
    path = _path(name, key(sources, extra), "brep")
    if path.exists():
        sh = TopoDS_Shape()
        if BRepTools.Read_s(sh, str(path), BRep_Builder()) and not sh.IsNull():
            return Shape.cast(sh)
    out = fn()
    _store(path, lambda tmp: BRepTools.Write_s(out.wrapped, tmp))
    return out


def arrays(name, fn, sources=SOURCES, extra=()):
    """fn() -> {name: tuple of numpy arrays}, cached as .npz."""
    if not enabled():
        return fn()
    import numpy as np
    path = _path(name, key(sources, extra), "npz")
    if path.exists():
        with np.load(path) as z:
            out = {}
            for k in z.files:                      # stored as "<name>|<index>"
                n, i = k.rsplit("|", 1)
                out.setdefault(n, {})[int(i)] = z[k]
            return {n: tuple(v[i] for i in sorted(v)) for n, v in out.items()}
    out = fn()
    flat = {f"{n}|{i}": a for n, t in out.items() for i, a in enumerate(t)}
    _store(path, lambda tmp: np.savez(tmp, **flat))
    return out
