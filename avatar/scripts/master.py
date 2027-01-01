"""The sculpt master of body and head, and the maps that bring its detail back to AV_Body (avatar/docs/MASTER.md).

    <python with numpy, scipy, trimesh, rtree> avatar/scripts/master.py          everything, from nothing
    avatar/scripts/blender.sh --python avatar/scripts/master.py -- build         master.blend from the cached fit
    avatar/scripts/blender.sh --python avatar/scripts/master.py -- bake          the maps from master.blend

Needs avatar/work/body/{body.blend, body_maps.npz} and avatar/work/body/shape/{in.npz, scan.npz} (avatar/docs/BODY.md).
body.blend is read, never written. The master is a multires (2 levels) over AV_Body: base vertices and order unchanged.
"""
import hashlib
import math
import os
import subprocess
import sys

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
SCRIPTS = os.path.join(ROOT, "avatar/scripts")
BODY = os.path.join(ROOT, "avatar/work/body")
WORK = os.path.join(ROOT, "avatar/work/master")
TEX = os.path.join(ROOT, "avatar/textures")
sys.path.insert(0, SCRIPTS)

LEVELS = 2
SCAN_GAIN = 0.95          # share of the scan's relief added along the master's normals
SCAN_CAP = 0.0035          # metres; no scan detail moves the surface more than this
NORMAL_SIZE, AO_SIZE, TINT_SIZE = 2048, 1024, 1024
NAIL_TILT, NAIL_STEP = 27, 15   # degrees; see calm_nails
TINT = ("B8705C", 0.30)   # colour and strongest alpha of the elbow and knuckle layer


# ------------------------------------------------------------------ fit: the scan in its own pose (plain python)
def fit():
    """body_shape.py's scan fit, stopped before it is re-posed, and the scan's relief (band-passed height)."""
    from scipy import sparse
    src = open(os.path.join(SCRIPTS, "body_shape.py")).read()
    for old, new in (('cache = os.path.join(WORK, "fit.npz")', 'cache = os.path.join(WORK, "no-cache")'),
                     ("    fit = floor(sym(posed + d))\n", "    return posed + d\n    fit = None\n")):
        assert old in src, "body_shape.py changed: " + old
        src = src.replace(old, new)
    ns = {"__file__": os.path.join(SCRIPTS, "body_shape.py")}
    exec(compile(src.rsplit("\nmain()", 1)[0], "body_shape", "exec"), ns)      # main() would rewrite body_shape.npz
    posed = ns["scan_fit"]()
    H = np.load(os.path.join(BODY, "shape/scan.npz"))
    v, F = H["v"], H["F"]
    e = np.concatenate([F[:, [i, (i + 1) % 4]] for i in range(4)])
    A = sparse.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (len(v), len(v))).tocsr()
    A = ((A + A.T) > 0).astype(np.float64)
    M = sparse.diags(1 / np.asarray(A.sum(1)).ravel()) @ A

    def smooth(x, k):
        for _ in range(k):
            x = M @ x
        return x

    base = smooth(v, 120)
    q = base[F]
    fn = np.cross(q[:, 2] - q[:, 0], q[:, 3] - q[:, 1])
    n = np.zeros_like(v)
    for i in range(4):
        np.add.at(n, F[:, i], fn)
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    d = ((v - base) * n).sum(1)
    d -= smooth(d, 250)
    os.makedirs(WORK, exist_ok=True)
    np.savez_compressed(os.path.join(WORK, "fit.npz"), fit=posed.astype(np.float32), v=v.astype(np.float32),
                        F=F.astype(np.int32), d=d.astype(np.float32))
    print("FIT scan relief mm p1/p99", np.round(np.percentile(d, [1, 99]) * 1000, 1))


def run_all():
    fit()
    for stage in ("build", "bake"):
        subprocess.run([os.path.join(SCRIPTS, "blender.sh"), "--python", os.path.abspath(__file__), "--", stage], check=True)


# ------------------------------------------------------------------ helpers (inside Blender)
def smooth01(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def read(seq, attr, n, k=3, dtype=np.float32):
    out = np.empty(n * k, dtype)
    seq.foreach_get(attr, out)
    return out.reshape(n, k) if k > 1 else out


def coords(me):
    return read(me.vertices, "co", len(me.vertices)).astype(float)


def vertex_normals(me, co):
    """Area-weighted normals of `co` on the faces of `me` (which are all quads once subdivided)."""
    f = read(me.loops, "vertex_index", len(me.loops), 1, np.int32).reshape(-1, 4)
    q = co[f]
    fn = np.cross(q[:, 2] - q[:, 0], q[:, 3] - q[:, 1])
    n = np.zeros_like(co)
    for i in range(4):
        for k in range(3):
            n[:, k] += np.bincount(f[:, i], fn[:, k], len(co))
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


class Relax:
    """Laplacian smoothing over the edges of a mesh."""

    def __init__(self, me):
        e = read(me.edges, "vertices", len(me.edges), 2, np.int32)
        self.a, self.b = np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]]
        self.n = len(me.vertices)
        self.deg = np.maximum(np.bincount(self.a, minlength=self.n), 1)

    def mean(self, x):
        if x.ndim == 1:
            return np.bincount(self.a, x[self.b], self.n) / self.deg
        return np.stack([np.bincount(self.a, x[self.b, k], self.n) / self.deg for k in range(x.shape[1])], 1)

    def __call__(self, x, iters, w=None):
        for _ in range(iters):
            d = self.mean(x) - x
            x = x + d * (0.5 if w is None else 0.5 * (w if x.ndim == 1 else w[:, None]))
        return x


def segment(P, a, b):
    """Distance from each point to the segment a-b, and the position 0..1 along it."""
    u = b - a
    t = np.clip((P - a) @ u / max(u @ u, 1e-12), 0, 1)
    return np.linalg.norm(P - a - t[:, None] * u, axis=1), t


def ridge(P, pts, width, taper=0.15):
    """0..1 profile of a soft cord through the polyline `pts`, fading over its first and last `taper`."""
    best, along = np.full(len(P), 1e9), np.zeros(len(P))
    lengths = [np.linalg.norm(b - a) for a, b in zip(pts, pts[1:])]
    total, start = sum(lengths), 0.0
    for a, b, l in zip(pts, pts[1:], lengths):
        d, t = segment(P, a, b)
        closer = d < best
        best[closer], along[closer] = d[closer], (start + t[closer] * l) / total
        start += l
    return np.exp(-(best / width) ** 2) * smooth01(0, taper, along) * smooth01(0, taper, 1 - along)


def blob(P, c, r):
    return np.exp(-(((P - c) / r) ** 2).sum(1))


# ------------------------------------------------------------------ build
def base_object(bpy):
    """AV_Body from the frozen body.blend: rest coordinates, no keys."""
    with bpy.data.libraries.load(os.path.join(BODY, "body.blend")) as (src, dst):
        dst.objects = ["AV_Body"]
    o = dst.objects[0]
    bpy.context.scene.collection.objects.link(o)
    o.shape_key_clear()
    o.vertex_groups.clear()
    o.parent = None
    o.modifiers.clear()
    return o


def body_attributes(n_keep):
    """Per AV_Body vertex: where it lies on the scan fit, and which part of the body it is."""
    maps = np.load(os.path.join(BODY, "body_maps.npz"))
    index = np.load(os.path.join(ROOT, "avatar/data/body_index.npz"))
    keep = maps["sub_keep"]
    assert len(keep) == n_keep
    rows, cols, vals, count = maps["op_rows"], maps["op_cols"], maps["op_vals"], int(maps["op_count"])

    def carry(x):
        out = np.zeros((count,) + x.shape[1:])
        np.add.at(out, rows, x[cols] * vals.reshape((-1,) + (1,) * (x.ndim - 1)))
        return out[keep]

    fit_pose = np.load(os.path.join(WORK, "fit.npz"))["fit"][:13380].astype(float)
    names = [str(n) for n in index["region_names"]]
    region = index["regions"]
    parts = {p: carry(np.isin(region, [i for i, n in enumerate(names) if n.startswith(p)]).astype(float))
             for p in ("hand", "foot", "head", "neck", "pelvis", "elbow")}
    return carry(fit_pose), parts, maps


def scan_relief(bpy, P, normals, fitted):
    """The scan's relief at each master vertex: the point of the scan nearest to where the vertex lies on the fit."""
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    z = np.load(os.path.join(WORK, "fit.npz"))
    v, F, d = z["v"].astype(float), z["F"], z["d"].astype(float)
    tree = BVHTree.FromPolygons(v.tolist(), F.tolist())
    face_d = d[F]
    out, weight = np.zeros(len(P)), np.zeros(len(P))
    for i, p in enumerate(fitted):
        q, _n, f, dist = tree.find_nearest(Vector(p))
        r = 1.0 / (np.linalg.norm(v[F[f]] - np.array(q), axis=1) + 1e-5)
        out[i] = (face_d[f] * r).sum() / r.sum()
        weight[i] = min(max((0.012 - dist) / 0.006, 0.0), 1.0)
    return out, weight


def features(P, N, part, J, S, mouth_z):
    """The sculpt by rule, metres along the normal: what the scan fit does not reach (hands, neck front, face)."""
    d = np.zeros(len(P))
    absP, sign = np.abs(P[:, 0]), np.where(P[:, 0] < 0, -1.0, 1.0)
    Q = np.c_[absP, P[:, 1], P[:, 2]]                                       # both sides from the left one
    M = np.c_[N[:, 0] * sign, N[:, 1], N[:, 2]]
    j = lambda b: J[b + ".L"][0].copy()
    # hands: tendons of the extensors, knuckles, the wrist bone
    wrist, index_mcp, little_mcp, middle_mcp = j("wrist"), j("finger2-1"), j("finger5-1"), j("finger3-1")
    back = np.cross(little_mcp - index_mcp, middle_mcp - wrist)
    back /= np.linalg.norm(back)
    back *= 1 if back[0] > 0 else -1                                          # the palm faces the thigh
    hand = smooth01(0.2, 0.7, part["hand"])
    dorsal = smooth01(0.25, 0.75, M @ back)
    for f in (2, 3, 4, 5):
        mcp, pip, dip = j("finger%d-1" % f), j("finger%d-2" % f), j("finger%d-3" % f)
        start = wrist + (mcp - wrist) * 0.18 + back * 0.012
        d += 0.0007 * ridge(Q, [start, mcp + back * 0.008], 0.0032, 0.25) * dorsal * hand
        d += 0.0012 * blob(Q, mcp + back * 0.008, 0.0060) * dorsal * hand
        d += 0.0006 * blob(Q, pip + back * 0.007, 0.0045) * dorsal * hand
        for joint in (pip, dip):                                              # a faint crease over each finger joint
            axis = (dip - mcp) / np.linalg.norm(dip - mcp)
            along = (Q - joint) @ axis
            near = np.exp(-(np.linalg.norm(Q - joint, axis=1) / 0.010) ** 4)
            d -= 0.00016 * np.exp(-(along / 0.0012) ** 2) * near * dorsal * hand
        if f < 5:
            gap = (mcp + j("finger%d-1" % (f + 1))) / 2
            d -= 0.0007 * blob(Q, gap + back * 0.008, 0.0050) * dorsal * hand
    ulna = wrist + (little_mcp - wrist) * -0.05 + back * 0.016 + (little_mcp - index_mcp) * 0.22
    d += 0.0011 * blob(Q, ulna, 0.0070) * smooth01(0.0, 0.6, M @ back)
    # neck: sternomastoid from behind the ear to the notch and the collarbone, and a hint of larynx
    ear = Q[S["ears_mask"] & (P[:, 0] > 0)]
    mastoid = np.array((ear[:, 0].mean() - 0.016, ear[:, 1].mean() + 0.008, ear[:, 2].min() - 0.004))
    notch = S["notch"]
    skin = lambda p: Q[np.argmin(((Q - p) ** 2).sum(1))]
    mid = skin(mastoid + (notch - mastoid) * 0.5 + np.array((0.022, -0.02, 0)))
    front = smooth01(0.035, -0.01, P[:, 1] + 0.02)
    neck = smooth01(1.455, 1.475, P[:, 2]) * smooth01(1.600, 1.575, P[:, 2]) * (absP < 0.085)
    d += 0.0013 * ridge(Q, [mastoid, mid, skin(notch + np.array((0.012, 0, 0.004)))], 0.0075, 0.2) * neck
    d -= 0.0007 * ridge(Q, [skin(mastoid + np.array((0.0, -0.022, -0.006))), skin(mid + np.array((-0.014, -0.006, 0))),
                            skin(notch + np.array((0.0, 0, 0.018)))], 0.0075, 0.25) * neck * front
    d += 0.0009 * blob(Q, skin(np.array((0.0, -0.09, 1.522))), np.array((0.010, 0.02, 0.012))) * neck
    return d


def build():
    import bpy
    sys.path.insert(0, SCRIPTS)
    from mpfb_np import joints
    bpy.ops.wm.read_factory_settings(use_empty=True)
    o = base_object(bpy)
    me = o.data
    n = len(me.vertices)
    base = coords(me)
    digest = hashlib.sha256(np.round(base, 6).tobytes()).hexdigest()[:16]
    fitted, parts, maps = body_attributes(n)

    def evaluated(kind):
        mod = o.modifiers.new("sub", "SUBSURF")
        mod.subdivision_type, mod.levels, mod.render_levels = kind, LEVELS, LEVELS
        mod.uv_smooth = "NONE"
        dg = bpy.context.evaluated_depsgraph_get()
        out = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        o.modifiers.remove(mod)
        return out

    catmull = coords(evaluated("CATMULL_CLARK"))
    ngon = np.zeros(n)                     # where AV_Body's subdivided faces meet the others, in faces of five and more
    for p in me.polygons:
        if len(p.vertices) > 4:
            ngon[list(p.vertices)] = 1
    for name, value in [("shrink", base - catmull[:n]), ("fitted", fitted), ("ngon", ngon)] + list(parts.items()):
        a = me.attributes.new("m_" + name, "FLOAT_VECTOR" if value.ndim == 2 else "FLOAT", "POINT")
        a.data.foreach_set("vector" if value.ndim == 2 else "value", value.astype(np.float32).ravel())
    high = evaluated("SIMPLE")
    nv = len(high.vertices)
    assert np.abs(coords(high)[:n] - base).max() < 1e-6, "subdivision does not keep the base vertices first"

    def attr(name, k):
        return read(high.attributes["m_" + name].data, "vector" if k == 3 else "value", nv, k).astype(float)

    part = {p: attr(p, 1) for p in parts}
    # round between the base vertices without moving them: Catmull-Clark plus what it shrank there
    P = catmull + attr("shrink", 3)
    relax = Relax(high)
    # the open edges (skin ends under the clothes) stay exactly on AV_Body's polyline
    linear = coords(high)
    faces_of = np.bincount(read(high.loops, "edge_index", len(high.loops), 1, np.int32), minlength=len(high.edges))
    edge_verts = read(high.edges, "vertices", len(high.edges), 2, np.int32)
    rim = np.zeros(nv)
    rim[edge_verts[faces_of == 1].ravel()] = 1
    for _ in range(14):
        rim = np.maximum(rim, relax.mean(rim) * 1.35).clip(0, 1)
    P = P + (linear - P) * rim[:, None]
    # those transitions print a crease (a line across the base of the neck): even the surface out there
    seam = np.clip(relax(attr("ngon", 1), 4) * 2, 0, 1) * (1 - rim) * (1 - np.clip(2 * part["hand"], 0, 1)) \
        * smooth01(1.60, 1.56, P[:, 2])
    P = relax(P, 40, seam)
    N = vertex_normals(high, P)

    relief, near = scan_relief(bpy, P, N, attr("fitted", 3))
    z, y = P[:, 2], P[:, 1]
    crotch = base[(np.abs(base[:, 0]) < 0.006) & (base[:, 2] > 0.7) & (base[:, 2] < 1.0), 2].min()
    neutral = np.clip(2.0 * np.exp(-(((P[:, 0] / 0.085) ** 2 + ((z - crotch - 0.04) / 0.095) ** 2) ** 2)), 0, 1) \
        * smooth01(0.01, -0.035, y)
    mask = near * (1 - np.clip(part["hand"] * 2, 0, 1)) * (1 - np.clip(part["foot"] * 2, 0, 1)) \
        * (1 - np.clip(part["head"] * 2, 0, 1)) * smooth01(1.545, 1.500, z) * (1 - neutral)
    # the top of the shoulders draws the silhouette against the background: less of the scan there
    mask *= 1 - 0.6 * smooth01(1.455, 1.495, z) * smooth01(0.20, 0.15, np.abs(P[:, 0]))
    # behind the armpit the rest shape has its own relaxed patch: the scan's folds turn into knobs there
    for side in (1, -1):
        axilla = np.array((side * 0.165, 0.035, 1.30))
        mask *= 1 - 0.7 * blob(P, axilla, 0.055)
    # the scan fit leaves out the front of the neck from z 1.5: fade the scan before that edge (it drew a line)
    mask *= 1 - smooth01(1.462, 1.490, z) * smooth01(-0.030, -0.060, y)
    mask = relax(mask, 12) * (1 - rim)
    scan = relax(SCAN_CAP * np.tanh(SCAN_GAIN * relief / SCAN_CAP) * mask, 24)       # a soft cap: no plateaus
    # elbows and the back of the armpits: folds of the scan turn into knobs and dots, keep only their broad shape
    calm = np.clip(relax(part["elbow"], 20) * 1.5, 0, 1)
    for side in (1, -1):
        calm = np.maximum(calm, blob(P, np.array((side * 0.165, 0.035, 1.30)), 0.055))
    scan = scan + (relax(scan, 80) - scan) * calm

    shape = np.load(os.path.join(ROOT, "avatar/data/head_shape.npz"))
    full = maps["styled_full"].astype(float)
    J = joints(full)
    S = {k: shape[k].astype(float) for k in ("nose_tip", "subnasale", "stomion", "chin")}
    S["notch"] = full[1528]
    ears = np.zeros(len(full), bool)
    ears[shape["ears"]] = True
    from mathutils.kdtree import KDTree
    tree = KDTree(int(ears.sum()))
    for i, p in enumerate(full[ears]):
        tree.insert(p, i)
    tree.balance()
    S["ears_mask"] = np.array([tree.find(p)[2] < 0.004 for p in P]) & (z > 1.6) & (np.abs(P[:, 0]) > 0.05)
    sculpt = features(P, N, part, J, S, float(maps["mouth_z"])) * (1 - rim)

    high_co = P + N * (scan + sculpt)[:, None]
    # the ear's own relief, a little stronger: tragus and helix read better
    ear_w = relax(S["ears_mask"].astype(float), 4)
    high_co += (high_co - relax(high_co, 30, ear_w)) * (0.45 * ear_w)[:, None]
    # smooth away the hairline round the nose wing and the faint band under the jaw
    sub = S["subnasale"]
    Q = np.c_[np.abs(high_co[:, 0]), high_co[:, 1], high_co[:, 2]]
    jaw = smooth01(1.530, 1.548, high_co[:, 2]) * smooth01(1.592, 1.570, high_co[:, 2]) \
        * smooth01(0.02, -0.035, high_co[:, 1]) * (Q[:, 0] < 0.085)
    jaw *= 1 - blob(Q, S["chin"], 0.016)
    before = high_co
    high_co = relax(high_co, 14, jaw)
    print("BUILD jaw band smoothed, mm max %.2f" % (1000 * np.linalg.norm(high_co - before, axis=1).max()))
    wing = np.clip(2 * blob(Q, np.array((0.019, sub[1] - 0.001, sub[2] + 0.009)), 0.006), 0, 1)
    high_co = relax(high_co, 10, wing)

    for name in list(me.attributes.keys()):
        if name.startswith("m_"):
            me.attributes.remove(me.attributes[name])
    mod = o.modifiers.new("Multires", "MULTIRES")
    mod.uv_smooth = "NONE"
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    for _ in range(LEVELS):
        bpy.ops.object.multires_subdivide(modifier=mod.name, mode="SIMPLE")
    for name in list(high.attributes.keys()):
        if name.startswith("m_"):
            high.attributes.remove(high.attributes[name])
    high.vertices.foreach_set("co", high_co.astype(np.float32).ravel())
    high.update()
    shape_obj = bpy.data.objects.new("shape", high)
    bpy.context.scene.collection.objects.link(shape_obj)
    shape_obj.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.multires_reshape(modifier=mod.name)
    bpy.data.objects.remove(shape_obj)
    mod.levels = mod.sculpt_levels = mod.render_levels = LEVELS
    dg = bpy.context.evaluated_depsgraph_get()
    got = coords(o.evaluated_get(dg).data)
    error = np.linalg.norm(got - high_co, axis=1)
    assert hashlib.sha256(np.round(coords(me), 6).tobytes()).hexdigest()[:16] == digest, "base moved"
    o.name = "AV_Body_Master"
    skin = bpy.data.materials.new("AVM_Master")                             # clay, with the pores and lip lines
    skin.use_nodes = True
    bsdf = skin.node_tree.nodes["Principled BSDF"]
    detail_nodes(skin.node_tree, bsdf)
    me.materials.clear()
    me.materials.append(skin)
    me.polygons.foreach_set("material_index", np.zeros(len(me.polygons), np.int32))
    # masks the bake needs, on the base mesh
    lips = smooth01(1.0, 0.6, ((base[:, 0] / 0.026) ** 2 + ((base[:, 2] - S["stomion"][2]) / 0.0095) ** 2)) \
        * smooth01(S["stomion"][1] + 0.016, S["stomion"][1] + 0.008, base[:, 1])
    pores = smooth01(1.50, 1.60, base[:, 2]) * (1 - lips) * (1 - np.clip(parts["hand"], 0, 1))
    wrist = J["wrist.L"][0]
    side = np.c_[np.abs(base[:, 0]), base[:, 1], base[:, 2]]
    tint = 0.8 * blob(side, full[10012], 0.028)
    idx, mid, lit = J["finger2-1.L"][0], J["finger3-1.L"][0], J["finger5-1.L"][0]
    back = np.cross(lit - idx, mid - wrist)
    back /= np.linalg.norm(back) * (1 if back[0] > 0 else -1)
    for f in (2, 3, 4, 5):
        tint += blob(side, J["finger%d-1.L" % f][0] + back * 0.010, 0.0085)
        tint += 0.6 * blob(side, J["finger%d-2.L" % f][0] + back * 0.008, 0.0062)
    # round the nose wings AV_Body already evens its shading normals (face.py, soften_wing): there the map stays flat,
    # or it would cancel that and bring the hairline back
    ax, sub = np.abs(base[:, 0]), S["subnasale"]
    flat = smooth01(0.0065, 0.0105, ax) * smooth01(0.030, 0.025, ax) * smooth01(sub[1] + 0.028, sub[1] + 0.022, base[:, 1]) \
        * smooth01(sub[2] - 0.001, sub[2] + 0.004, base[:, 2]) * smooth01(sub[2] + 0.030, sub[2] + 0.024, base[:, 2])
    for name, value in (("lips", lips), ("pores", pores), ("tint", np.clip(tint, 0, 1)), ("flat", flat)):
        a = me.attributes.new("av_" + name, "FLOAT", "POINT")
        a.data.foreach_set("value", value.astype(np.float32))
    os.makedirs(WORK, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "master.blend"), compress=True)
    tris = sum(len(p.vertices) - 2 for p in me.polygons)
    faces = sum(len(p.vertices) for p in me.polygons) * 4 ** (LEVELS - 1)
    print("BUILD base verts %d tris %d hash %s; master %d verts %d tris; reshape error mm max %.3f p99.9 %.3f; "
          "moved from the rounded base mm p99 %.2f max %.2f" % (
              n, tris, digest, nv, faces * 2, error.max() * 1000, np.percentile(error, 99.9) * 1000,
              np.percentile(np.linalg.norm(high_co - P, axis=1), 99) * 1000, np.linalg.norm(high_co - P, axis=1).max() * 1000))


# ------------------------------------------------------------------ bake
def detail_nodes(nt, bsdf):
    """Pores and lip lines, too fine for the mesh: bump on the master, baked with its normals."""
    N = nt.nodes.new
    coord = N("ShaderNodeTexCoord")

    def height(scale, mask_name, depth, chain):
        mapping = N("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = scale
        nt.links.new(coord.outputs["Object"], mapping.inputs["Vector"])
        noise = N("ShaderNodeTexVoronoi") if mask_name == "av_pores" else N("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 1.0
        nt.links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
        mask = N("ShaderNodeAttribute")
        mask.attribute_name = mask_name
        bump = N("ShaderNodeBump")
        bump.inputs["Distance"].default_value = depth
        nt.links.new(noise.outputs[0], bump.inputs["Height"])
        nt.links.new(mask.outputs["Fac"], bump.inputs["Strength"])
        if chain:
            nt.links.new(chain.outputs["Normal"], bump.inputs["Normal"])
        return bump

    pores = height((750, 750, 750), "av_pores", 0.00009, None)         # cells of 1.3 mm: about 2.5 texels
    lips = height((700, 220, 220), "av_lips", 0.00016, pores)          # upright lines
    nt.links.new(lips.outputs["Normal"], bsdf.inputs["Normal"])


def image(bpy, name, size, fill, data=True):
    img = bpy.data.images.new(name, size, size, alpha=False, float_buffer=True)
    if data:
        img.colorspace_settings.name = "Non-Color"
    img.generated_color = fill
    return img


def target(mat, img):
    nt = mat.node_tree
    t = nt.nodes.get("bake") or nt.nodes.new("ShaderNodeTexImage")
    t.name, t.image = "bake", img
    for node in nt.nodes:
        node.select = False
    t.select = True
    nt.nodes.active = t


def pixels(img):
    a = np.empty(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(img.size[1], img.size[0], 4)


def save_png(bpy, path, arr):
    h, w, c = arr.shape
    img = bpy.data.images.new(os.path.basename(path), w, h, alpha=c == 4)
    img.colorspace_settings.name = "Non-Color"
    a = np.ones((h, w, 4), np.float32)
    a[..., :c] = np.clip(arr, 0, 1)
    img.pixels.foreach_set(a.ravel())
    img.filepath_raw, img.file_format = path, "PNG"
    img.save()


def calm_nails(bpy, run, low, mat, nrm):
    """The fold round each nail is narrower than a few texels: its steep, uneven normals render as a dotted ring. On
    the ten finger tips only, texels tilted more than NAIL_TILT, or that far from their neighbours' mean by NAIL_STEP,
    are refilled from the texels round them."""
    from mpfb_np import joints
    J = joints(np.load(os.path.join(BODY, "body_maps.npz"))["styled_full"].astype(float))
    co = coords(low.data)
    tips = np.zeros(len(co))
    for side in "LR":
        for f in range(1, 6):
            head, tail = J["finger%d-3.%s" % (f, side)]
            mid = head + (tail - head) * 0.65
            tips[np.linalg.norm(co - mid, axis=1) < 0.6 * np.linalg.norm(tail - head) + 0.004] = 1
    low.data.attributes.new("av_tips", "FLOAT", "POINT").data.foreach_set("value", tips.astype(np.float32))
    nt = mat.node_tree
    a, em = nt.nodes.new("ShaderNodeAttribute"), nt.nodes.new("ShaderNodeEmission")
    a.attribute_name = "av_tips"
    nt.links.new(a.outputs["Fac"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], nt.nodes["Material Output"].inputs["Surface"])
    zone_img = image(bpy, "tips", NORMAL_SIZE, (0, 0, 0, 1))
    target(mat, zone_img)
    bpy.context.scene.cycles.samples = 1
    margin = bpy.context.scene.render.bake.margin
    bpy.context.scene.render.bake.margin = 0
    run(low, "EMIT")
    bpy.context.scene.render.bake.margin = margin
    zone = pixels(zone_img)[..., 0] > 0.99

    def unit(v):
        return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)

    def around(x, r):                                                      # mean over a (2r+1) square
        return sum(np.roll(x, (i, j), (0, 1)) for i in range(-r, r + 1) for j in range(-r, r + 1)) / (2 * r + 1) ** 2

    d = unit(nrm.astype(np.float64) * 2 - 1)
    mean = unit(around(d, 2))
    bad = zone & ((d[..., 2] < math.cos(math.radians(NAIL_TILT))) | ((d * mean).sum(-1) < math.cos(math.radians(NAIL_STEP))))
    fill = d.copy()
    for _ in range(30):
        fill[bad] = unit(around(fill, 1))[bad]
    out = nrm.copy()
    out[bad] = (fill[bad] * 0.5 + 0.5).astype(np.float32)
    print("BAKE nails: %d texels refilled, steepest on the tips %.0f -> %.0f degrees" % (
        bad.sum(), np.degrees(np.arccos(d[..., 2][zone].min())), np.degrees(np.arccos(unit(out * 2.0 - 1)[..., 2][zone].min()))))
    return out


def bake():
    import bpy
    bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "master.blend"))
    scene = bpy.context.scene
    master = bpy.data.objects["AV_Body_Master"]
    dg = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(master.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    bpy.data.objects.remove(master)                                        # one copy of the million in memory
    mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), bool))
    high = bpy.data.objects.new("high", mesh)
    scene.collection.objects.link(high)
    mat = mesh.materials[0]

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.render.bake.margin = 24
    scene.render.bake.margin_type = "EXTEND"
    scene.render.bake.use_clear = True

    def run(obj, kind, **kw):
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.bake(type=kind, **kw)

    # 1. the master's normals in object space, on its own UVs (they are AV_Body's, subdivided without smoothing)
    obj_n = image(bpy, "object_normal", NORMAL_SIZE, (0.5, 0.5, 0.5, 1))
    target(mat, obj_n)
    scene.cycles.samples = 1
    run(high, "NORMAL", normal_space="OBJECT")
    print("BAKE object normals", flush=True)
    # 2. occlusion, short range so the pose's arms and armpits do not print their shadow
    scene.world = scene.world or bpy.data.worlds.new("w")
    scene.world.light_settings.distance = 0.025
    ao = image(bpy, "ao", AO_SIZE, (1, 1, 1, 1))
    target(mat, ao)
    scene.render.bake.use_clear = False                                    # keep the white round the islands
    scene.cycles.samples = 48
    run(high, "AO")
    scene.render.bake.use_clear = True
    print("BAKE occlusion", flush=True)
    # 3. the colour layer's mask
    nt = mat.node_tree
    a, em = nt.nodes.new("ShaderNodeAttribute"), nt.nodes.new("ShaderNodeEmission")
    a.attribute_name = "av_tint"
    nt.links.new(a.outputs["Fac"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], nt.nodes["Material Output"].inputs["Surface"])
    tint = image(bpy, "tint", TINT_SIZE, (0, 0, 0, 1))
    target(mat, tint)
    scene.cycles.samples = 4
    run(high, "EMIT")
    a.attribute_name = "av_flat"
    flat = image(bpy, "flat", TINT_SIZE * 2, (0, 0, 0, 1))
    target(mat, flat)
    run(high, "EMIT")
    ao_px, tint_px, obj_px = pixels(ao)[..., 0], pixels(tint)[..., 0], pixels(obj_n).copy()
    flat_px = np.clip(pixels(flat)[..., :1], 0, 1)
    bpy.data.objects.remove(high)
    bpy.data.meshes.remove(mesh)

    # 4. the same normals in AV_Body's tangent space (its custom normals and rest shape)
    low = base_object(bpy)
    lmat = bpy.data.materials.new("bake_low")
    lmat.use_nodes = True
    nt = lmat.node_tree
    low.data.materials.clear()
    low.data.materials.append(lmat)
    low.data.polygons.foreach_set("material_index", np.zeros(len(low.data.polygons), np.int32))
    src = nt.nodes.new("ShaderNodeTexImage")
    src.image, src.extension = obj_n, "EXTEND"
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.space = "OBJECT"
    nt.links.new(src.outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], nt.nodes["Principled BSDF"].inputs["Normal"])
    obj_n.pixels.foreach_set(obj_px.ravel())
    obj_n.update()
    out = image(bpy, "body_normal", NORMAL_SIZE, (0.5, 0.5, 1, 1))
    target(lmat, out)
    scene.cycles.samples = 1
    run(low, "NORMAL", normal_space="TANGENT")
    nrm = pixels(out)[..., :3]
    nrm = nrm + (np.array((0.5, 0.5, 1.0), np.float32) - nrm) * flat_px
    nrm = calm_nails(bpy, run, low, lmat, nrm)
    save_png(bpy, os.path.join(TEX, "body_normal.png"), nrm)
    half = flat_px[..., 0].reshape(AO_SIZE, 2, AO_SIZE, 2).mean((1, 3))           # and no drawn line from occlusion
    ao_px = ao_px + (1 - ao_px) * 0.8 * half
    save_png(bpy, os.path.join(TEX, "body_ao.png"), np.repeat(ao_px[..., None], 3, 2))
    rgb = np.array([int(TINT[0][i:i + 2], 16) / 255 for i in (0, 2, 4)], np.float32)
    layer = np.dstack([np.broadcast_to(rgb, tint_px.shape + (3,)), tint_px * TINT[1]])
    save_png(bpy, os.path.join(TEX, "body_tint.png"), layer)
    d = nrm * 2 - 1
    print("BAKE tangent normal z p0.1/p50 %.3f %.3f; sizes %s" % (
        np.percentile(d[..., 2], 0.1), np.median(d[..., 2]),
        {f: os.path.getsize(os.path.join(TEX, f)) // 1024 for f in ("body_normal.png", "body_ao.png", "body_tint.png")}))


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    try:
        import bpy  # noqa: F401
        inside = True
    except ImportError:
        inside = False
    if not inside:
        run_all()
    else:
        for stage in args or ["build", "bake"]:
            {"build": build, "bake": bake}[stage]()
