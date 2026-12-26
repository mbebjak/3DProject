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
    LOOKS = {"shaft": ["#8a8d90", 0.9, 0.4, 1]}   # instead of colors.material_for(): hex, metalness, roughness, opacity
    SHOPPING = "SHOPPING.md"                  # its tables (Item, Uses, Where) give bought parts and screws a description + shop links
    BUY = {"bought_motor": "Motor 2440"}      # bought part -> start of its Item there, or any text; notes and prices are not exported
                                              # (item, text): the item's shop links, but its own text (one of several pieces cut from a stock)
    PHOTO = "docs/truck.png"                  # picture for the start page
    DETAILS = [dict(name="Axle", parts=["axle_*", "bought_axle_*"], view=(1, -1, 0.5), gap=6,        # assemblies shown alone
                    explode=[((1, 0, 0), ["axle_case", ["axle_shaft", "bought_axle_joint"], "axle_hub"])],
                    motions=[dict(name="Steer", seconds=4, body=..., pose=...)])]
    def shapes(build): ...                    # {name: shape or (V, T)}; default: build.scene(...) as in the desktop viewer
    def morph(name, V): ...                   # bending parts: displacement of the points per unit of bend, or None

explode: sequences (direction, [step, step, ...]); a step = name / prefix* or a list of them. The first step stays, each next one
moves until it is clear of the one before by gap mm, measured on the real parts, so it follows the design. Sequences run one
after the other; a part may be in several.
motions: body(part name) -> name of the rigid body it belongs to, pose(body, u) -> (4 x 4 matrix, bend) for u = 0..1 of the cycle and
for u = None: the position in the model. Optional: frames=24 per cycle, terrain=dict(terms=[[height, kx, ky, phase], ...],
box=[x0, y0, x1, y1], path=u -> (x, y, yaw)): bumpy ground, sum of height * sin(kx x + ky y + phase), under the model driving along path.
A DETAILS entry may have without=[...] (parts left out again) and autoplay=True (starts its first motion)
and options=[...] (like PRESETS: on / off buttons that hide parts of it, also while it moves).
Files that viewer.py names in quotes ("docs/truck.png") count as sources of the model (fingerprint.py).

GLB: mm, z up, positions as 16-bit integers (KHR_mesh_quantization), one node per part with extras: id, part, group, sub, kind,
about, links [[text, url], ...], design [hex, alpha], real [hex, metalness, roughness, opacity], size [x, y, z]; the DETAILS are in the scene's extras.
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
import readme

VIEW = (0.55, -0.9, 0.33)
FRAMES = 24                 # default per motion cycle, the app interpolates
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
    if isinstance(shape, tuple):
        return np.array(shape[0], float), np.array(shape[1], int)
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


def fine_mesh(shape, tol, angle):
    """Mesh a CAD shape: tol in mm, angle in rad. shape.tessellate(tol) alone takes tol relative to each edge's size (flat spots on long curves)."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    BRepTools.Clean_s(shape.wrapped)
    BRepMesh_IncrementalMesh(shape.wrapped, tol, False, angle, True)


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
    limit = pick(limits, name)
    mesh = stored_mesh(shape)
    if mesh is None:
        fine_mesh(shape, *((0.08, 0.6) if name.startswith("hw_") else (0.03, 0.15)))
        v, t = shape.tessellate(1000)                       # only reads the mesh made above
        mesh = np.array([(p.X, p.Y, p.Z) for p in v]), np.array(t, int)
        if not limit:
            return mesh[0], outward(*mesh)
    V, T = mesh
    return welded(V, outward(V, T), limit)


# ------------------------------------------------------------------ looks
def pick(table, name):
    """Value of the first name / prefix* that fits."""
    return next((v for p, v in table.items() if matches(name, [p])), None)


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
            kind = pick(cfg.get("KINDS", {}), name) or ("screws" if name.startswith("hw_") else "printed" if colors.filament_for(name) else "bought")
            out.append(dict(name=name, group=group, sub=" / ".join(sub), kind=kind, V=V, T=T, real=pick(cfg.get("LOOKS", {}), name) or real_look(colors, name),
                            morph=cfg["morph"](name, V) if "morph" in cfg else None))
    return out


# ------------------------------------------------------------------ assemblies: exploded, moving
def detail(parts, d, cfg):
    """What the app needs of a DETAILS entry: parts [[id, dx, dy, dz], ...] = offsets when fully exploded, motions."""
    ids = [i for i, p in enumerate(parts) if matches(p["name"], d["parts"]) and not matches(p["name"], d.get("without", []))]
    off = {i: np.zeros(3) for i in ids}

    def find(pats):
        for p in pats:
            if not any(matches(parts[i]["name"], [p]) for i in ids):
                print(f"DETAILS {d['name']}: nothing matches {p}")
        return [i for i in ids if matches(parts[i]["name"], pats)]
    find(d["parts"])
    for axis, steps in d.get("explode", []):
        a, end = np.array(axis, float) / np.linalg.norm(axis), None
        for own in filter(None, (find([s] if isinstance(s, str) else s) for s in steps)):
            along = np.concatenate([(parts[i]["V"] + off[i]) @ a for i in own])
            move = 0 if end is None else max(0.0, end + d.get("gap", 6) - along.min())
            for i in own:
                off[i] = off[i] + a * move
            end = along.max() + move
    options = []
    for o in d.get("options", []):
        find(o.get("hide_parts", []))
        options.append(dict(name=o["name"], hide=[i for i in ids if parts[i]["group"] in o.get("hide_groups", []) or matches(parts[i]["name"], o.get("hide_parts", []))]))
    return dict(name=d["name"], options=options, view=list(d.get("view", cfg.get("VIEW", VIEW))), parts=[[i, *(round(float(x), 1) for x in off[i])] for i in ids], autoplay=d.get("autoplay", False),
                motions=[motion(parts, ids, m) for m in d.get("motions", [])])


def motion(parts, ids, m):
    """bodies: per moving body frames + 1 times (quaternion x y z w, translation, bend) from the position in the model."""
    from scipy.spatial.transform import Rotation
    of, bodies = {i: m["body"](parts[i]["name"]) for i in ids}, {}
    n = m.get("frames", FRAMES)
    for b in sorted(set(of.values())):
        M0, w0 = m["pose"](b, None)
        rows, last, back = [], None, np.linalg.inv(M0)
        for k in range(n + 1):
            M, w = m["pose"](b, k / n)
            D = M @ back
            q = Rotation.from_matrix(D[:3, :3]).as_quat()
            q = -q if last is not None and q @ last < 0 else q
            last = q
            rows.append([*q, *D[:3, 3], w - w0])
        rows = np.array(rows)
        if np.abs(rows - (0, 0, 0, 1, 0, 0, 0, 0)).max() > 1e-6:          # else it doesn't move
            bodies[b] = rows
    names, ground = list(bodies), m.get("terrain")
    if ground:
        ground = ground | dict(path=[round(float(x), 5) for k in range(n + 1) for x in ground["path"](k / n)])
    return dict(terrain=ground, name=m["name"], seconds=m["seconds"], bodies=[[*(round(float(x), 5) for x in r.reshape(-1))] for r in bodies.values()],
                parts=[[i, names.index(b)] for i, b in of.items() if b in bodies])


def photo(repo, path, out):
    """Picture for the start page, 3:2 on a light background; returns its file name."""
    import hashlib
    import io
    from PIL import Image, ImageOps
    im, size = Image.open(repo / path).convert("RGBA"), (960, 640)
    if im.getextrema()[3][0] == 255:                        # has its own background: cropped
        im = ImageOps.fit(im, size, Image.LANCZOS)
    else:
        im = ImageOps.pad(im, size, Image.LANCZOS, color=(0, 0, 0, 0))
        t = np.linspace(0, 1, size[1])[:, None, None]
        back = np.broadcast_to((1 - t) * np.array((246, 248, 250, 255)) + t * np.array((206, 212, 219, 255)), (size[1], size[0], 4))
        im = Image.alpha_composite(Image.fromarray(back.round().astype("uint8")), im)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "WEBP", quality=82)
    name = hashlib.sha256(buf.getvalue()).hexdigest()[:12] + ".webp"
    (out / name).write_bytes(buf.getvalue())
    return name


# ------------------------------------------------------------------ what a part is: filament, shop item
def shopping(path):
    """[dict(item, uses, where)] of all tables with an Item column in a Markdown file."""
    rows, head = [], None
    for line in path.read_text().splitlines():
        if not line.startswith("|"):
            head = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if head is None:
            head = [c.lower() for c in cells]
        elif "item" in head and not set(line) <= set("|-: ") and "](" not in line.split("|")[1]:
            r = dict(zip(head, cells))
            rows.append({k: r.get(k, "") for k in ("item", "uses", "where")})
    return rows


def about(part, colors, rows, cfg):
    """(description, [[text, url], ...]) of a part."""
    import re
    name, plain = part["name"], lambda s: re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    if part["kind"] == "printed":
        return colors.FILAMENTS[colors.filament_for(name)]["name"] if colors.filament_for(name) else "", []
    if part["kind"] == "screws":
        found = [r for r in rows if plain(name[3:]) in [plain(u) for u in re.split(r" \d+(?:, |$)", r["uses"]) if u]]        # "servo tabs 4, straps 6"
        text = ", ".join(r["item"] for r in found)
    else:
        text, own = pick(cfg.get("BUY", {}), name) or "", None
        if isinstance(text, tuple):
            text, own = text
        found = [r for r in rows if text and r["item"].startswith(text)][:1]
        text = own or (found[0]["item"] if found else text)
        if part["kind"] == "bought" and not text:
            print("no description (BUY):", name)
    links = [[("Search the shop" if t == "search" else t), u] for r in found for t, u in re.findall(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r["where"])]
    return text, links


# ------------------------------------------------------------------ GLB
def glb(parts, colors, details=()):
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
    for i, p in enumerate(parts):
        V, T = p["V"], p["T"]
        P, N = np.zeros((len(V), 4), "<u2"), np.zeros((len(V), 4), "i1")
        P[:, :3], N[:, :3] = np.round((V - lo) / step), np.round(normals(V, T)[0] * 127)
        big = len(V) > 65535
        I = T.reshape(-1).astype("<u4" if big else "<u2")
        a = len(acc)
        acc += [dict(bufferView=put(P, 34962), componentType=5123, count=len(V), type="VEC3", min=P[:, :3].min(0).tolist(), max=P[:, :3].max(0).tolist()),
                dict(bufferView=put(N, 34962), componentType=5120, normalized=True, count=len(V), type="VEC3"),
                dict(bufferView=put(I, 34963), componentType=5125 if big else 5123, count=len(I), type="SCALAR")]
        prim = dict(attributes=dict(POSITION=a, NORMAL=a + 1), indices=a + 2)
        if p["morph"] is not None:                          # moved by the bend: in the units of the quantized points
            D = (p["morph"] / step).astype("<f4")
            acc.append(dict(bufferView=put(D, 34962), componentType=5126, count=len(D), type="VEC3", min=D.min(0).tolist(), max=D.max(0).tolist()))
            prim["targets"] = [dict(POSITION=a + 3)]
        meshes.append(dict(primitives=[prim]))
        n = p["name"]
        nodes.append(dict(mesh=len(meshes) - 1, name=n, scale=[step] * 3, translation=lo.tolist(), extras=dict(
            id=i, part=n, about=p["about"], links=p["links"], group=p["group"], sub=p["sub"], kind=p["kind"], design=[colors.color_for(n), colors.alpha_for(n)],
            real=p["real"], size=[round(float(x), 1) for x in np.ptp(V, axis=0)])))
    ext = ["KHR_mesh_quantization"]
    blob.extend(b"\0" * (-len(blob) % 4))
    js = json.dumps(dict(asset=dict(version="2.0"), extensionsUsed=ext, extensionsRequired=ext, scene=0, scenes=[dict(nodes=list(range(len(nodes))), extras=dict(details=details))],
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
    rows = shopping(repo / cfg["SHOPPING"]) if cfg.get("SHOPPING") else []
    for p in parts:
        p["about"], p["links"] = about(p, colors, rows, cfg)
    data = glb(parts, colors, [detail(parts, d, cfg) for d in cfg.get("DETAILS", [])])
    if bad := [n for n in part_names(data) if matches(n, cfg.get("EXCLUDE", []))]:
        raise SystemExit(f"excluded parts in the GLB: {bad}")
    key = fp.fingerprint(repo)
    slug = fp.slug(repo)
    out.mkdir(parents=True, exist_ok=True)
    info = dict(schema=1, slug=slug, title=cfg.get("TITLE", repo.name), commit=fp.git(repo, "rev-parse", "HEAD").strip()[:7],
                built=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), status="ok", fingerprint=key,
                glb=f"{key}.glb", glb_bytes=len(data), view=list(cfg.get("VIEW", VIEW)), presets=cfg.get("PRESETS", []),
                photo=photo(repo, cfg["PHOTO"], out) if cfg.get("PHOTO") else None, **readme.texts(repo))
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
