"""Headless renders for checking geometry without a GUI.

    python tools/render.py OUT.png file1.step [file2.step ...] [--view iso|front|side|top|bottom|rear]

Also importable: render(shapes, out, view=...) and sections(shape, ys, out).
"""
import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from build123d import import_step, Box, Location

VIEWS = {  # (elev, azim) - front of the model at -Y, up +Z
    "iso": (25, -140), "iso_rear": (25, 40), "front": (0, -90), "rear": (0, 90),
    "side": (0, 180), "top": (90, -90), "bottom": (-90, -90),
    "front_low": (-20, -150), "front_side": (5, -160),
}
PALETTE = ["#7fa7c7", "#9a9a9a", "#2f4f9a", "#c0c0c0", "#d0743c", "#5a9a5a", "#b05a9a", "#d0b040"]

def _tris(shape, tol=0.2):
    out = []
    for f in shape.faces():  # per face, so one bad face doesn't kill the render
        try:
            verts, tris = f.tessellate(tol, 0.3)
        except AttributeError:
            continue
        if tris:
            v = np.array([(p.X, p.Y, p.Z) for p in verts])
            out.append(v[np.array(tris)])
    return np.concatenate(out) if out else np.zeros((0, 3, 3))

def render(shapes, out, view="iso", size=(12, 8), colors=None, edges=True, zoom=None):
    """zoom = ((xmin,xmax),(ymin,ymax),(zmin,zmax)) to frame a region."""
    fig = plt.figure(figsize=size)
    ax = fig.add_subplot(111, projection="3d")
    light = np.array([0.4, -0.5, 0.8]); light /= np.linalg.norm(light)
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for i, s in enumerate(shapes):
        t = _tris(s)
        if not len(t):
            continue
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
        shade = 0.45 + 0.55 * np.abs(n @ light)
        base = matplotlib.colors.to_rgb((colors or PALETTE)[i % len(colors or PALETTE)])
        fc = np.clip(np.outer(shade, base), 0, 1)
        ax.add_collection3d(Poly3DCollection(t, facecolors=fc, edgecolors="none"))
        lo, hi = np.minimum(lo, t.reshape(-1, 3).min(0)), np.maximum(hi, t.reshape(-1, 3).max(0))
        if edges:
            for e in s.edges():
                p = [e.position_at(t) for t in np.linspace(0, 1, 24)]
                ax.plot([q.X for q in p], [q.Y for q in p], [q.Z for q in p], color="#202020", lw=0.4)
    if zoom is not None:
        lo, hi = np.array([z[0] for z in zoom], float), np.array([z[1] for z in zoom], float)
    c, r = (lo + hi) / 2, (hi - lo).max() / 2
    for setter, ci in zip((ax.set_xlim, ax.set_ylim, ax.set_zlim), c):
        setter(ci - r, ci + r)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(*VIEWS[view])
    ax.set_axis_off()
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)

def sections(shape, ys, out, ref=None):
    """2D plot of cross-sections (cut at Y = each value). Optional ref shape overlaid in red."""
    fig, axs = plt.subplots(1, len(ys), figsize=(3.2 * len(ys), 3.4), sharey=True)
    for ax, y in zip(np.atleast_1d(axs), ys):
        for shp, col in ((ref, "#d03030"), (shape, "#203080")):
            if shp is None:
                continue
            cut = shp & Box(1000, 0.02, 1000).moved(Location((0, y, 0)))
            for e in cut.edges():
                if abs(e.center().Y - y) > 0.05:
                    continue
                pts = [e.position_at(t) for t in np.linspace(0, 1, 12)]
                ax.plot([p.X for p in pts], [p.Z for p in pts], color=col, lw=1)
        ax.set_title(f"y={y}"); ax.set_aspect("equal"); ax.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(out, dpi=100); plt.close(fig)

if __name__ == "__main__":
    args = sys.argv[1:]
    view = "iso"
    if "--view" in args:
        i = args.index("--view"); view = args[i + 1]; del args[i:i + 2]
    out, files = args[0], args[1:]
    render([import_step(f) for f in files], out, view)
