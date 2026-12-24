"""Export a model repo for the phone viewer: <fingerprint>.glb + model.json. Run with the model repo's own Python:

    .venv/bin/python ../3DProject/viewer/export.py [model repo] --out DIR

It calls the functions of the repo's build.py, not its main(): BOM.md, SHOPPING.md and exports/ stay untouched.
Optional settings in <model repo>/viewer.py, all of them optional:

    TITLE = "Tatra 813 8x8"
    VIEW = (0.55, -0.9, 0.33)                 # start view: direction from the model to the camera
    PRESETS = [dict(name="Chassis only", hide_groups=["cab"], hide_parts=["hw_cab*"])]
    EXCLUDE = ["bought_ground"]               # never exported: name or prefix*
    TRIANGLES = {"driver": 45000}             # simplify to about this many: name or prefix*
    KINDS = {"interior": "shown"}             # instead of the guess: printed, bought, screws, shown (not a real part)
    def shapes(build): ...                    # {name: shape}; default: build.scene(...) as in the desktop viewer

GLB: mm, z up, positions as 16-bit integers (KHR_mesh_quantization), one node per part with extras: part, group, sub, kind,
design [hex, alpha], real [hex, metalness, roughness, opacity], size [x, y, z].
"""
import argparse
import datetime
import importlib.util
import json
import struct
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fingerprint as fp

SHARP = 40                  # deg: edges of meshes sharper than this stay sharp


def matches(name, pats):
    return any(name == p or (p.endswith("*") and name.startswith(p[:-1])) for p in pats)


def settings(repo):
    f = repo / "viewer.py"
    if not f.exists():
        return {}
    spec = importlib.util.spec_from_file_location("project_viewer", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return vars(m)


def default_shapes(build):
    parts = build.build()
    return build.scene(parts, build.printed_pieces(parts))


# ------------------------------------------------------------------ shapes -> triangles
def stored_mesh(shape):
    """(V, T) of a shape with faces that are only a mesh (no surface); None for a CAD shape."""
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    faces = shape.faces()
    if not faces or BRep_Tool.Surface_s(faces[0].wrapped) is not None:
        return None
    Vs, Ts, n = [], [], 0
    for f in faces:
        loc = TopLoc_Location()
        t = BRep_Tool.Triangulation_s(f.wrapped, loc)
        if t is None:
            continue
        tr = loc.Transformation()
        pts = [t.Node(k).Transformed(tr) for k in range(1, t.NbNodes() + 1)]
        Vs.append([(p.X(), p.Y(), p.Z()) for p in pts])
        Ts.append(np.array([t.Triangle(k).Get() for k in range(1, t.NbTriangles() + 1)]) - 1 + n)
        n += len(pts)
    return np.concatenate(Vs), np.concatenate(Ts)


def outward(V, T):
    """T wound so that the volume is positive."""
    vol = np.einsum("ij,ij->", V[T[:, 0]], np.cross(V[T[:, 1]], V[T[:, 2]]))
    return T[:, ::-1] if vol < 0 else T


def welded(V, T, limit=None):
    """Mesh with shared points, simplified to about limit triangles, split again along its sharp edges."""
    V, i = np.unique(np.round(V, 4), axis=0, return_inverse=True)
    T = i.reshape(-1)[T]
    T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
    if limit and len(T) > limit:
        import fast_simplification
        V, T = fast_simplification.simplify(V.astype("f4"), T.astype("i4"), target_count=limit)
        V, T = V.astype(float), T.astype(int)
    N, own = normals(V, T)
    a, b = np.nonzero(np.einsum("ijk,ik->ij", N[T], own) < np.cos(np.radians(SHARP)))
    T = T.copy()
    V, T[a, b] = np.r_[V, V[T[a, b]]], len(V) + np.arange(len(a))      # these corners get a point of their own
    used, T = np.unique(T, return_inverse=True)
    return V[used], T.reshape(-1, 3)


def normals(V, T):
    """(per point, per triangle) unit normals."""
    n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    N = np.zeros_like(V)
    for i in range(3):
        np.add.at(N, T[:, i], n)
    unit = lambda a: a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
    return unit(N), unit(n)


def triangles(name, shape, group, limits):
    limit = next((n for p, n in limits.items() if matches(name, [p])), None)
    mesh = stored_mesh(shape)
    if mesh is None:
        v, t = shape.tessellate(0.08, 0.6 if group == "hardware" else 0.3)
        mesh = np.array([(p.X, p.Y, p.Z) for p in v]), np.array(t, int)
        if not limit:
            return mesh[0], outward(*mesh)
    V, T = mesh
    return welded(V, outward(V, T), limit)


# ------------------------------------------------------------------ looks
def real_look(colors, name):
    """[hex, metalness, roughness, opacity] of the planned material (colors.material_for), else the design colour."""
    m = colors.material_for(name)
    if m is None:
        return [colors.color_for(name), 0, 0.5, colors.alpha_for(name)]
    v = m.pbr.values
    val = lambda k, d: d if getattr(v, k, None) is None else float(getattr(v, k))
    rgb = "#" + "".join(f"{round(c * 255):02x}" for c in list(v.color)[:3])
    metal = val("metalness", 0)
    # a perfect mirror only shows the empty room of the viewer
    return [rgb, round(min(metal, 0.9), 3), round(max(val("roughness", 0.5), 0.3 if metal > 0.5 else 0.05), 3), round(val("opacity", 1), 3)]


def collect(build, colors, cfg):
    """[dict(name, group, sub, kind, V, T)] of every exported part."""
    out, exclude = [], cfg.get("EXCLUDE", [])
    shown = cfg.get("shapes", default_shapes)(build)
    for path, shape in shown.items():
        if matches(path, exclude):
            continue
        group = next((g for g, pats in build.GROUPS.items() if matches(path, pats)), "components")
        sub = build.subgroup(group, path)[1] if hasattr(build, "subgroup") else ()
        kids = [k for k in getattr(shape, "children", ()) if k.label and colors.styled(k.label)]
        for name, s in [(k.label, k) for k in kids] or [(path, shape)]:
            if matches(name, exclude):
                continue
            V, T = triangles(name, s, group, cfg.get("TRIANGLES", {}))
            if not len(T):
                print("no triangles, left out:", name)
                continue
            kind = cfg.get("KINDS", {}).get(name) or ("screws" if name.startswith("hw_") else "printed" if colors.filament_for(name) else "bought")
            out.append(dict(name=name, group=group, sub=" / ".join(sub), kind=kind, V=V, T=T))
    return out


# ------------------------------------------------------------------ GLB
def glb(parts, colors):
    lo = np.min([p["V"].min(0) for p in parts], axis=0)
    hi = np.max([p["V"].max(0) for p in parts], axis=0)
    step = float((hi - lo).max() / 65535)
    blob, views, acc, meshes, nodes = bytearray(), [], [], [], []

    def put(a, target):
        blob.extend(b"\0" * (-len(blob) % 4))
        v = dict(buffer=0, byteOffset=len(blob), byteLength=a.nbytes, target=target)
        if target == 34962:
            v["byteStride"] = a.nbytes // len(a)
        blob.extend(a.tobytes())
        views.append(v)
        return len(views) - 1
    for p in parts:
        V, T = p["V"], p["T"]
        P, N = np.zeros((len(V), 4), "<u2"), np.zeros((len(V), 4), "i1")
        P[:, :3], N[:, :3] = np.round((V - lo) / step), np.round(normals(V, T)[0] * 127)
        big = len(V) > 65535
        I = T.reshape(-1).astype("<u4" if big else "<u2")
        a = len(acc)
        acc += [dict(bufferView=put(P, 34962), componentType=5123, count=len(V), type="VEC3", min=P[:, :3].min(0).tolist(), max=P[:, :3].max(0).tolist()),
                dict(bufferView=put(N, 34962), componentType=5120, normalized=True, count=len(V), type="VEC3"),
                dict(bufferView=put(I, 34963), componentType=5125 if big else 5123, count=len(I), type="SCALAR")]
        meshes.append(dict(primitives=[dict(attributes=dict(POSITION=a, NORMAL=a + 1), indices=a + 2)]))
        n = p["name"]
        nodes.append(dict(mesh=len(meshes) - 1, name=n, scale=[step] * 3, translation=lo.tolist(), extras=dict(
            part=n, group=p["group"], sub=p["sub"], kind=p["kind"], design=[colors.color_for(n), colors.alpha_for(n)],
            real=real_look(colors, n), size=[round(float(x), 1) for x in np.ptp(V, axis=0)])))
    ext = ["KHR_mesh_quantization"]
    blob.extend(b"\0" * (-len(blob) % 4))
    js = json.dumps(dict(asset=dict(version="2.0"), extensionsUsed=ext, extensionsRequired=ext, scene=0, scenes=[dict(nodes=list(range(len(nodes))))],
                         nodes=nodes, meshes=meshes, accessors=acc, bufferViews=views, buffers=[dict(byteLength=len(blob))]), separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    return (struct.pack("<III", 0x46546C67, 2, 28 + len(js) + len(blob)) + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))


def part_names(data):
    """Part names in a GLB (checks what is really in the file)."""
    n = struct.unpack("<I", data[12:16])[0]
    return [x["extras"]["part"] for x in json.loads(data[20:20 + n])["nodes"]]


def export(repo, out):
    """Write <out>/<fingerprint>.glb and <out>/model.json; returns the model.json dict."""
    t0 = time.time()
    repo, out = Path(repo).resolve(), Path(out).resolve()
    sys.path.insert(0, str(repo))
    import build
    import colors
    cfg = settings(repo)
    parts = collect(build, colors, cfg)
    if not parts:
        raise SystemExit("nothing to export: build.PARTS is empty")
    data = glb(parts, colors)
    if bad := [n for n in part_names(data) if matches(n, cfg.get("EXCLUDE", []))]:
        raise SystemExit(f"excluded parts in the GLB: {bad}")
    key = fp.fingerprint(repo)
    slug = fp.slug(repo)
    info = dict(schema=1, slug=slug, title=cfg.get("TITLE", repo.name), commit=fp.git(repo, "rev-parse", "HEAD").strip()[:7],
                built=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), status="ok", fingerprint=key,
                glb=f"{key}.glb", glb_bytes=len(data), view=list(cfg.get("VIEW", (0.55, -0.9, 0.33))), presets=cfg.get("PRESETS", []))
    out.mkdir(parents=True, exist_ok=True)
    (out / info["glb"]).write_bytes(data)
    (out / "model.json").write_text(json.dumps(info, indent=1, ensure_ascii=False) + "\n")
    by = sorted(parts, key=lambda p: -len(p["T"]))
    print(f"{slug}: {len(parts)} parts, {sum(len(p['T']) for p in parts):,} triangles, {len(data) / 1e6:.1f} MB, {time.time() - t0:.0f} s")
    print("largest:", ", ".join(f"{p['name']} {len(p['T']):,}" for p in by[:8]))
    return info


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("repo", nargs="?", default=".")
    a.add_argument("--out", required=True)
    a = a.parse_args()
    export(a.repo, a.out)
