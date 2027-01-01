"""Head and body of the avatar on the MPFB base mesh; the face is avatar/scripts/face.py. See avatar/docs/BODY.md.

Rebuild:  avatar/scripts/blender.sh --python avatar/scripts/body.py
Options:  -- --out DIR | --no-render | --views a,b | --expr [--expr-view a,b] | --full-body
          -- --freeze (recompute the index lists and the contract: a new body version)
          -- --dump-base FILE (inputs of head_shape.py) | --dump-body FILE (inputs of body_shape.py)

The body is Step A (MPFB targets) plus avatar/data/body_shape.npz; the head is head_seed.py plus
avatar/data/head_shape.npz; neck_ring.py joins them. No scan, FaceBuilder or photo is needed.
Outputs: body.blend, body_maps.npz, body_weights.npz, body_contract.json, renders/ in --out (avatar/work/body).
"""
import bpy, bmesh, sys, os, gzip, heapq, json, math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
sys.path.insert(0, os.path.join(ROOT, "avatar/scripts"))
import studio
import face
import neck_ring
import body_index
from head_seed import MACROS, TARGETS, N_BODY, K, body_shape, smooth
DATA = os.path.join(ROOT, "avatar/work/body")      # target packs and the other inputs
OUT = DATA
SHAPE = os.path.join(ROOT, "avatar/data/head_shape.npz")
BODY_SHAPE = os.path.join(body_index.DATA_DIR, "body_shape.npz")
SSS_WEIGHT, SSS_SCALE = 0.18, 0.004             # soft warmth; 4 mm scatter


def dump_base(path):
    """Everything head_shape.py needs from Blender and MPFB."""
    h = mpfb_base()
    base = symmetrize(coords(h))
    faces = [list(p.vertices) for p in h.data.polygons]
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    ears = set()                                        # the pinna: what the flap, wing and lobe targets move
    for part in ("flap-incr", "wing-incr", "lobe-incr"):
        moved = {}
        for line in gzip.open(os.path.join(LocationService.get_mpfb_data("targets"), "ears/l-ear-%s.target.gz" % part), "rt"):
            w = line.split()
            if len(w) == 4 and not line.startswith("#") and int(w[0]) < N_BODY:
                moved[int(w[0])] = np.linalg.norm([float(v) for v in w[1:]])
        ears |= {i for i, m in moved.items() if m > 0.08 * max(moved.values())}
    mirror = np.arange(len(base))
    for line in open(os.path.join(LocationService.get_mpfb_data("mesh_metadata"), "hm08.mirror")):
        w = line.split()
        if len(w) >= 2:
            mirror[int(w[0])] = int(w[1])
    lips = lip_paths(base * K, faces)
    mags = {}
    for line in gzip.open(os.path.join(LocationService.get_mpfb_data("targets"), "nose/nose-flaring-incr.target.gz"), "rt"):
        w = line.split()
        if len(w) == 4 and not line.startswith("#") and int(w[0]) < N_BODY and base[int(w[0]), 0] > 0.004 / K:
            mags[int(w[0])] = float(w[1]) * np.sign(base[int(w[0]), 0])
    np.savez(path, wing=max(mags, key=mags.get), base=base * K, body=body_shape(base, faces), fv=np.concatenate(faces),
             fs=np.array([len(f) for f in faces]), ears_l=np.array(sorted(ears)), mirror=mirror,
             lip_top=np.array(lips[0]), lip_bottom=np.array(lips[1]))


# ---------------------------------------------------------------- MPFB base, objects
RACE = dict(asian=0.05, caucasian=0.9, african=0.05)

# Step A of the body (avatar/docs/BODY.md): MPFB targets only. body_shape.npz holds the offsets on top of it.
BODY_MACROS = dict(gender=1.0, age=0.5, muscle=0.85, weight=0.60, proportions=0.85, height=0.60)
BODY_TARGETS = {
    "neck/measure-neck-circ-incr": 0.30, "torso/torso-muscle-pectoral-incr": 0.35,
    "torso/measure-waist-circ-incr": 0.30, "torso/measure-hips-circ-incr": 0.40,
    "buttocks/buttocks-volume-incr": 0.40, "pelvis/bulge-decr": 1.0,
    "arms/*-upperarm-shoulder-muscle-incr": 0.50, "arms/*-upperarm-muscle-incr": 0.25,
    "arms/measure-upperarm-circ-incr": 0.20, "arms/*-lowerarm-muscle-incr": 0.85,
    "hands/measure-wrist-circ-incr": 0.55, "hands/*-hand-scale-decr": 0.50, "legs/measure-knee-circ-incr": 0.25,
    "legs/*-upperleg-muscle-incr": 0.0, "legs/lowerlegs-height-decr": 0.25,
}
HEIGHT = 1.8


def mpfb_base(macros=MACROS, targets=TARGETS):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.mpfb")
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    from bl_ext.user_default.mpfb.services.targetservice import TargetService
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    macro = TargetService.get_default_macro_info_dict()
    macro.update(macros)
    macro["race"] = dict(RACE)
    h = HumanService.create_human(macro_detail_dict=macro, scale=0.1)
    TargetService.bake_targets(h)
    tdir = LocationService.get_mpfb_data("targets")
    for spec, w in targets.items():
        for name in ([spec.replace("*", s) for s in "lr"] if "*" in spec else [spec]):
            path = os.path.join(tdir, name + ".target.gz")
            if not os.path.exists(path):
                raise IOError("missing target " + path)
            TargetService.load_target(h, path, weight=w)
    TargetService.bake_targets(h)
    return h


def coords(obj):
    a = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.vertices.foreach_get("co", a)
    return a.reshape(-1, 3).astype(np.float64)


def symmetrize(co):
    """Make the mesh exactly X symmetric using MPFB's own vertex mirror table."""
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    path = os.path.join(LocationService.get_mpfb_data("mesh_metadata"), "hm08.mirror")
    out = co.copy()
    for line in open(path):
        w = line.split()
        if len(w) >= 2:
            i, j = int(w[0]), int(w[1])
            out[i] = (co[i] + co[j] * (-1, 1, 1)) / 2
    return out


def subdivide_uv(uv, faces, sel, epoint):
    """Per-corner UVs of subdivide()'s output faces (linear, so seams stay where they are)."""
    out = []
    for fi, f in enumerate(faces):
        u = uv[fi]
        n = len(f)
        has = [(min(f[i], f[(i + 1) % n]), max(f[i], f[(i + 1) % n])) in epoint for i in range(n)]
        mid = [(u[i] + u[(i + 1) % n]) / 2 for i in range(n)]
        if sel[fi]:
            centre = u.mean(0)
            out += [[u[i], mid[i], centre, mid[i - 1]] for i in range(n)]
        else:
            loop = []
            for i in range(n):
                loop.append(u[i])
                if has[i]:
                    loop.append(mid[i])
            out.append(loop)
    return out


def set_uv(o, per_face):
    layer = o.data.uv_layers.new(name="UVMap")
    layer.data.foreach_set("uv", np.concatenate([np.asarray(f) for f in per_face]).astype(np.float32).ravel())


def groups(o, table):
    """Vertex groups {name: per-vertex weight}."""
    for name, w in table.items():
        g = o.vertex_groups.new(name=name)
        for i in np.flatnonzero(w > 1e-4):
            g.add([int(i)], float(w[i]), "REPLACE")


def freeze_index(co, faces, bfaces, cage, uv, head, neck_w):
    """Compute and store the index lists (a new major body version)."""
    make_clothes(cage, co)
    lm = body_index.landmarks(co)
    own, free = neck_ring.compute_masks(head)
    np.savez_compressed(
        body_index.PATH, ring_own=own, ring_free=free, neck_w=neck_w, skin_faces=np.array(bfaces, np.int32), sub_faces=body_index.sub_faces(co, bfaces),
        regions=body_index.regions(co).astype(np.int8), region_names=np.array(body_index.REGIONS),
        hidden=hidden_mask(cage), uv=np.concatenate(uv).astype(np.float32),
        landmark_names=np.array(list(lm)), landmark_ids=np.array(list(lm.values())))
    for o in list(bpy.data.objects):
        if "Placeholder" in o.name:
            bpy.data.objects.remove(o)


def subdivide(co, faces, sel):
    """One Catmull-Clark level on the faces flagged in `sel`; cage vertices keep their indices, new points follow.
    Unflagged neighbours just receive the edge points (n-gons, no cracks). Returns (operator rows, cols, values:
    new = M @ cage), faces, parent cage face of every new face, {edge: point}."""
    n = len(co)
    rows, cols, vals = [], [], []
    vfaces, eadj = [[] for _ in range(n)], {}
    for fi, f in enumerate(faces):
        for a, b in zip(f, f[1:] + f[:1]):
            vfaces[a].append(fi)
            eadj.setdefault((min(a, b), max(a, b)), []).append(fi)
    vedges = [[] for _ in range(n)]
    for e in eadj:
        vedges[e[0]].append(e)
        vedges[e[1]].append(e)

    def put(i, weights):
        for j, w in weights.items():
            rows.append(i); cols.append(j); vals.append(w)

    def add(acc, more, k):
        for j, w in more.items():
            acc[j] = acc.get(j, 0.0) + w * k

    fpoint = {fi: {v: 1 / len(f) for v in f} for fi, f in enumerate(faces) if sel[fi]}
    for v in range(n):
        inner = vfaces[v] and all(sel[fi] for fi in vfaces[v]) and all(len(eadj[e]) == 2 for e in vedges[v])
        if not inner:
            put(v, {v: 1.0})
            continue
        k = len(vfaces[v])
        acc = {v: (k - 3) / k}
        for fi in vfaces[v]:
            add(acc, fpoint[fi], 1 / k / k)
        for e in vedges[v]:
            add(acc, {e[0]: 0.5, e[1]: 0.5}, 2 / k / len(vedges[v]))
        put(v, acc)
    count = n
    epoint, fid = {}, {}
    for e, fs in eadj.items():
        if not any(sel[fi] for fi in fs):
            continue
        if len(fs) == 2 and sel[fs[0]] and sel[fs[1]]:
            acc = {e[0]: 0.25, e[1]: 0.25}
            for fi in fs:
                add(acc, fpoint[fi], 0.25)
        else:
            acc = {e[0]: 0.5, e[1]: 0.5}
        put(count, acc)
        epoint[e] = count
        count += 1
    for fi, w in fpoint.items():
        put(count, w)
        fid[fi] = count
        count += 1
    out, parent = [], []
    for fi, f in enumerate(faces):
        pairs = list(zip(f, f[1:] + f[:1]))
        ep = [epoint.get((min(a, b), max(a, b))) for a, b in pairs]
        if sel[fi]:
            for i, v in enumerate(f):
                out.append([v, ep[i], fid[fi], ep[i - 1]])
                parent.append(fi)
        else:
            loop = []
            for (a, _), m in zip(pairs, ep):
                loop.append(a)
                if m is not None:
                    loop.append(m)
            out.append(loop)
            parent.append(fi)
    return (np.array(rows), np.array(cols), np.array(vals)), count, out, parent, epoint


def apply_op(op, count, co):
    """new = M @ co for the sparse subdivision operator (works for positions, deltas and weights)."""
    rows, cols, vals = op
    out = np.zeros((count,) + co.shape[1:])
    np.add.at(out, rows, co[cols] * vals.reshape((-1,) + (1,) * (co.ndim - 1)))
    return out


def srgb(hex_):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(lin(int(hex_[i:i + 2], 16)) for i in (0, 2, 4)) + (1.0,)


PALETTE = {"AVM_Skin": ("E0A07C", 0.55), "AVM_Hair": ("241914", 0.5),
           "AVM_Tank": ("171717", 0.8), "AVM_Denim": ("2F4E82", 0.8), "AVM_ShoeDark": ("1C1D1F", 0.6),
           "AVM_EyeWhite": ("DCCDC2", 0.20), "AVM_Iris": ("4A2A19", 0.10), "AVM_Pupil": ("1A0F0B", 0.10),
           "AVM_Glint": ("F4F4F4", 0.3), "AVM_Brow": ("2C1D17", 0.95), "AVM_Lash": ("2B1C17", 0.8),
           "AVM_Lip": ("BE7060", 0.55),
           "AVM_Teeth": ("E8E2D6", 0.35), "AVM_Tongue": ("B4605C", 0.5), "AVM_Mole": ("754635", 0.6)}


def mat(name):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    hex_, rough = PALETTE[name]
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb(hex_)
    b.inputs["Roughness"].default_value = rough
    m.diffuse_color = srgb(hex_)
    return m


def new_obj(name, verts, faces, materials, face_mats=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in verts], [], faces)
    me.update()
    for m in materials:
        me.materials.append(mat(m))
    if face_mats is not None:
        me.polygons.foreach_set("material_index", np.asarray(face_mats, dtype=np.int32))
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), dtype=bool))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def subset(full_co, faces, rng):
    """Faces whose vertices all lie in [a,b] ranges -> (verts, faces, original indices)."""
    keep = [f for f in faces if all(any(a <= i <= b for a, b in rng) for i in f)]
    idx = sorted({i for f in keep for i in f})
    remap = {o: n for n, o in enumerate(idx)}
    return full_co[idx], [[remap[i] for i in f] for f in keep], np.array(idx)


def bvh_of(o):
    return BVHTree.FromPolygons([v.co.copy() for v in o.data.vertices], [list(p.vertices) for p in o.data.polygons])


def shell(name, body, matname, keep, offset, snap=None, relax=6, shape=None, plain=None, floor=0.8):
    """Duplicate body faces chosen by keep(centre), subdivide, relax and push outside the skin."""
    src = body.data
    faces = [list(p.vertices) for p in src.polygons if keep(p.center)]
    idx = sorted({i for f in faces for i in f})
    remap = {o: n for n, o in enumerate(idx)}
    o = new_obj(name, [src.vertices[i].co for i in idx], [[remap[i] for i in f] for f in faces], [matname])
    bm = bmesh.new(); bm.from_mesh(o.data)
    if snap:
        bmesh.ops.subdivide_edges(bm, edges=bm.edges, cuts=1, use_grid_fill=True)
    boundary = {v for e in bm.edges if e.is_boundary for v in e.verts}
    if snap:
        for v in boundary:
            snap(v.co)
    for _ in range(relax):
        new = {}
        for v in bm.verts:
            nb = [e.other_vert(v) for e in v.link_edges if not (v in boundary) or e.is_boundary]
            if nb:
                new[v] = v.co.lerp(sum((n.co for n in nb), Vector()) / len(nb), 0.5)
        for v, c in new.items():
            v.co = c
    bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * offset
    if plain:
        soft = [v for v in bm.verts if v not in boundary and plain(v.co)]
        for _ in range(60):
            bmesh.ops.smooth_vert(bm, verts=soft, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bvh = bvh_of(body)
    for v in bm.verts:
        loc, nrm, _, _ = bvh.find_nearest(v.co)
        d = (v.co - loc).dot(nrm)
        if d < offset * floor:
            v.co = loc + nrm * offset * floor
    if shape:
        shape(bm)
    # nothing may end up under the skin after shaping/smoothing
    for v in bm.verts:
        loc, nrm, _, _ = bvh.find_nearest(v.co)
        if (v.co - loc).dot(nrm) < offset * floor * 0.75:
            v.co = loc + nrm * offset * floor * 0.75
    if plain:          # flat fabric over the chest: replace the front by a smooth fitted surface
        front = [v for v in bm.verts if 1.20 < v.co.z < 1.43 and abs(v.co.x) < 0.16 and v.co.y < -0.06]
        if front:
            P = np.array([v.co for v in front])
            def basis(c):
                x2, z = (c[:, 0] / 0.16) ** 2, (c[:, 2] - 1.315) / 0.115
                return np.c_[np.ones_like(z), x2, x2 ** 2, z, z * x2, z * z, z * z * x2, z ** 3]
            fit = basis(P) @ np.linalg.lstsq(basis(P), P[:, 1], rcond=None)[0] - 0.002
            w = smooth(1.20, 1.235, P[:, 2]) * smooth(1.43, 1.395, P[:, 2]) * smooth(0.16, 0.125, np.abs(P[:, 0])) \
                * smooth(-0.06, -0.085, P[:, 1])
            for v, y_, w_ in zip(front, P[:, 1] + (fit - P[:, 1]) * w, w):
                v.co.y = float(y_)
    if plain:          # iron out whatever detail the push-out brought back (stays well clear of the skin)
        soft = [v for v in bm.verts if v not in boundary and plain(v.co) and v.co.z > 1.20 and v.co.y < -0.06 and abs(v.co.x) < 0.14]
        for _ in range(40):
            bmesh.ops.smooth_vert(bm, verts=soft, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bm.to_mesh(o.data); bm.free()
    o.data.polygons.foreach_set("use_smooth", np.ones(len(o.data.polygons), dtype=bool))
    return o


def make_clothes(body, rig_co):
    """rig_co: final full-mesh coordinates, used for joint cubes."""
    co = coords(body)
    waist = 1.028

    def arm_limit(z):           # |x| of the armhole edge, per height
        return float(np.interp(z, [0.9, 1.165, 1.315, 1.375, 1.465, 1.565], [0.26, 0.232, 0.196, 0.172, 0.155, 0.150]))

    def neck_z(x, y):           # neckline height: scoop in front, higher behind
        low = 1.438 if y < -0.02 else 1.478
        return low + (1.515 - low) * min(1.0, (abs(x) / 0.090)) ** 2.5

    def tank_keep(c):
        return waist - 0.05 < c.z < neck_z(c.x, c.y) and abs(c.x) < arm_limit(c.z)

    def tank_snap(v):
        if v.z < waist:
            v.z = waist - 0.035
        elif v.z > neck_z(v.x, v.y) - 0.035 and abs(v.x) < 0.095:
            v.z = neck_z(v.x, v.y)
        elif v.z > 1.2:
            v.x = math.copysign(arm_limit(v.z), v.x)

    shell("AV_Tank_Placeholder", body, "AVM_Tank", tank_keep, 0.012, tank_snap, relax=10, plain=lambda c: c.z < 1.452, floor=0.3)

    def jeans_keep(c):
        return 0.075 < c.z < waist and abs(c.x) < 0.30

    def legs(bm):
        low = [v for v in bm.verts if v.co.z < 0.80]
        for v in low:
            z = v.co.z
            if z > 0.80:
                continue
            side = 1 if v.co.x > 0 else -1
            s = co[(np.abs(co[:, 2] - z) < 0.025) & (co[:, 0] * side > 0.005) & (np.abs(co[:, 0]) < 0.35)]
            if len(s) < 4:
                continue
            ax = Vector(((s[:, 0].min() + s[:, 0].max()) / 2, (s[:, 1].min() + s[:, 1].max()) / 2, z))
            d = v.co - ax
            r = math.hypot(d.x, d.y)
            rmin = float(np.interp(z, [0.08, 0.15, 0.45, 0.65, 0.80], [0.088, 0.085, 0.080, 0.086, 0.092]))
            if r < rmin and r > 1e-4:
                v.co.x = ax.x + d.x * rmin / r
                v.co.y = ax.y + d.y * rmin / r
            if v.co.x * side < 0.004:
                v.co.x = side * 0.004
        for v in bm.verts:            # loose jeans: crotch 55 mm lower
            w = float(smooth(0.74, 0.87, np.array(v.co.z)) * smooth(1.00, 0.90, np.array(v.co.z))
                      * smooth(0.095, 0.015, np.array(abs(v.co.x))))
            v.co.z -= 0.055 * w
        # iron out per-slice noise on the legs and soften the crotch
        soft = [v for v in bm.verts if (v.co.z < 0.66 and not v.is_boundary)
                or (abs(v.co.x) < 0.09 and 0.78 < v.co.z < 0.96)
                or (abs(v.co.x) < 0.14 and v.co.y > 0 and 0.80 < v.co.z < 1.0)]
        for _ in range(25):
            bmesh.ops.smooth_vert(bm, verts=soft, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
        seat = [v for v in bm.verts if not v.is_boundary and abs(v.co.x) < 0.11 and v.co.y > -0.01 and 0.76 < v.co.z < 1.0]
        for _ in range(90):
            bmesh.ops.smooth_vert(bm, verts=seat, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)

    def jeans_snap(v):
        if v.z > waist - 0.05:
            v.z = waist
        elif v.z < 0.16:
            v.z = 0.070

    shell("AV_Jeans_Placeholder", body, "AVM_Denim", jeans_keep, 0.012, jeans_snap, relax=5, shape=legs)

    for side, name in ((1, "L"), (-1, "R")):
        pts = co[(co[:, 2] < 0.10) & (co[:, 0] * side > 0)]
        bm = bmesh.new()
        ctr = pts.mean(0)
        for p in pts:
            q = ctr + (p - ctr) * np.array((1.22, 1.10, 1.0))
            q[2] = max(p[2] + 0.008 if p[2] > 0.02 else 0.0, 0.0)
            bm.verts.new(q)
        res = bmesh.ops.convex_hull(bm, input=bm.verts)
        bmesh.ops.delete(bm, geom=list({v for v in res["geom_interior"] if isinstance(v, bmesh.types.BMVert)}), context="VERTS")
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        me = bpy.data.meshes.new("AV_Shoe_Placeholder_" + name)
        bm.to_mesh(me); bm.free()
        me.materials.append(mat("AVM_ShoeDark"))
        o = bpy.data.objects.new(me.name, me)
        bpy.context.scene.collection.objects.link(o)


def hidden_mask(body):
    """Skin that the tank, jeans and shoes always hide, keeping >= 3 cm under every garment edge. Only used to
    freeze the mask (body_index.npz)."""
    from mathutils.kdtree import KDTree
    body.data.update()
    normals = [v.normal.copy() for v in body.data.vertices]
    co = [v.co.copy() for v in body.data.vertices]
    hidden = np.zeros(len(co), bool)
    for name in ("AV_Tank_Placeholder", "AV_Jeans_Placeholder"):
        g = bpy.data.objects[name]
        bvh = bvh_of(g)
        bm = bmesh.new(); bm.from_mesh(g.data)
        edge = [v.co.copy() for v in bm.verts if v.is_boundary]
        bm.free()
        tree = KDTree(len(edge))
        for i, v in enumerate(edge):
            tree.insert(v, i)
        tree.balance()
        for i, (p, n) in enumerate(zip(co, normals)):
            if bvh.ray_cast(p - n * 0.002, n, 0.09)[0] is not None and tree.find(p)[2] > 0.035:
                hidden[i] = True
    return hidden | np.array([p.z < 0.045 for p in co])      # inside the shoes, >3 cm below the collar


def cull(body, hidden):
    """Delete the hidden skin of the cage. The full cage stays in the file as mesh datablock AV_Body_Full."""
    full = body.data.copy()
    full.name = "AV_Body_Full"
    full.use_fake_user = True
    bm = bmesh.new(); bm.from_mesh(body.data)
    bm.verts.ensure_lookup_table()
    layer = bm.verts.layers.int.new("av_orig")
    for v in bm.verts:
        v[layer] = v.index
    drop = [f for f in bm.faces if all(hidden[v.index] for v in f.verts)]
    bmesh.ops.delete(bm, geom=drop, context="FACES")
    keep = np.array([v[layer] for v in bm.verts])
    bm.verts.layers.int.remove(layer)
    bm.to_mesh(body.data); bm.free()
    assert np.all(np.diff(keep) > 0)
    return keep


LIP_TOP = [466, 7219, 7216, 7211, 11953, 7207, 7173, 7172, 7184, 10404, 7182]


LIP_BOTTOM = [496, 7245, 7239, 7233, 7200, 7201, 10371, 7183, 7182]


def lip_paths(co, faces):
    """Vertex loops of the vermilion border (+X side): (top, bottom), centre to corner."""
    adj = {}
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1]):
            if a < N_BODY and b < N_BODY:
                l = np.linalg.norm(co[a] - co[b])
                adj.setdefault(a, {})[b] = l
                adj.setdefault(b, {})[a] = l

    def path(a, b):
        dist, prev, q = {a: 0.0}, {}, [(0.0, a)]
        while q:
            d, i = heapq.heappop(q)
            if i == b:
                break
            for j, l in adj[i].items():
                if d + l < dist.get(j, 9.0):
                    dist[j], prev[j] = d + l, i
                    heapq.heappush(q, (d + l, j))
        out = [b]
        while out[-1] != a:
            out.append(prev[out[-1]])
        return out[::-1]

    def chain(way):
        out = [way[0]]
        for a, b in zip(way, way[1:]):
            out += path(a, b)[1:]
        return out
    return chain(LIP_TOP), chain(LIP_BOTTOM)


def setup_render():
    """Camera plus the shared studio (avatar/scripts/studio.py): every preview uses the same light."""
    sc = bpy.context.scene
    studio.setup(sc)
    cam = bpy.data.cameras.new("cam")
    co = bpy.data.objects.new("cam", cam)
    sc.collection.objects.link(co)
    sc.camera = co
    return co


def shoot(cam, path, target, az, dist, lens=None, ortho=None, size=(1024, 1024), flip=False):
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = size
    a = math.radians(az)
    d = Vector((math.sin(a), -math.cos(a), 0))
    cam.location = Vector(target) + d * dist
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam.data.type = "ORTHO" if ortho else "PERSP"
    if ortho: cam.data.ortho_scale = ortho
    else: cam.data.lens = lens
    studio.aim(cam)
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    if flip:
        img = bpy.data.images.load(path)
        a = np.empty(size[0] * size[1] * 4, dtype=np.float32); img.pixels.foreach_get(a)
        img.pixels.foreach_set(a.reshape(size[1], size[0], 4)[:, ::-1].ravel())
        img.save(); bpy.data.images.remove(img)


# ---------------------------------------------------------------- brows
BROW_IN, BROW_OUT = 0.0135, 0.0595          # |x| of the inner and outer ends


# ---------------------------------------------------------------- head, body, neck ring
def head_coords():
    """Absolute coordinates of the frozen head (only used above the ring) and the MPFB base it was made from."""
    h = mpfb_base()
    base = symmetrize(coords(h))
    faces = [list(p.vertices) for p in h.data.polygons]
    off = np.load(SHAPE)["offset"].astype(np.float64)
    return base, symmetrize(body_shape(base, faces)) + off, faces


def step_a():
    """The MPFB-only body, feet on the floor, skull top at HEIGHT. Returns (object, coordinates in metres)."""
    h = mpfb_base(BODY_MACROS, BODY_TARGETS)
    co = symmetrize(coords(h)) * K
    co[:, 2] -= co[:N_BODY, 2].min()
    return h, co * (HEIGHT / co[:N_BODY, 2].max())


def body_owned():
    """The body before the neck join: what the body contract's coordinate hash covers."""
    return symmetrize(step_a()[1] + np.load(BODY_SHAPE)["offset"].astype(np.float64))


def compose():
    """(head MPFB base, head coordinates, faces, joined rest-pose coordinates, the same with the neck widened, the
    widening weights, the MPFB object)."""
    base, head, faces = head_coords()
    h, a = step_a()
    body = a + np.load(BODY_SHAPE)["offset"].astype(np.float64) if os.path.exists(BODY_SHAPE) else a
    joined = neck_ring.join(symmetrize(body), head, faces)
    S = np.load(SHAPE)
    w = neck_ring.neck_weight(joined, S["mouth_inside"], S["ears"], faces)
    return base, head, faces, joined, neck_ring.widen(joined, w), w, h


def dump_body(path):
    """Inputs of body_shape.py: Step A, the neutral MPFB of the same macros as the head, the head, the faces."""
    base, head, faces = head_coords()
    h = mpfb_base(MACROS, {})
    plain = symmetrize(coords(h)) * K
    h, a = step_a()
    np.savez(path, a=a, plain=plain, head=head, fv=np.concatenate(faces), fs=np.array([len(f) for f in faces]))


# ---------------------------------------------------------------- build
def build(full_body=False, freeze=False):
    owned = body_owned()
    base, head, faces, joined, final, neck_w, h = compose()
    S = dict(np.load(SHAPE))
    layer = h.data.uv_layers[0].data
    uv = [np.array([layer[i].uv[:] for i in p.loop_indices]) for p in h.data.polygons if max(p.vertices) < N_BODY]
    bpy.data.objects.remove(h)

    v, bfaces, i_body = subset(final, faces, [(0, N_BODY - 1)])
    assert len(i_body) == N_BODY and i_body[-1] == N_BODY - 1
    cage = new_obj("AV_Body", v, bfaces, ["AVM_Skin"])      # clothes and the hidden-face cull are decided on the cage
    if freeze or not os.path.exists(body_index.PATH):
        # the index lists are defined on the body before the neck widening, so widening never renumbers anything
        cage.data.vertices.foreach_set("co", joined[:N_BODY].astype(np.float32).ravel())
        cage.data.update()
        freeze_index(joined, faces, bfaces, cage, uv, head, neck_w)
        cage.data.vertices.foreach_set("co", final[:N_BODY].astype(np.float32).ravel())
        cage.data.update()
    index = dict(np.load(body_index.PATH))
    assert np.array_equal(index["skin_faces"], np.array(bfaces)), "the MPFB base mesh changed"
    set_uv(cage, uv)
    make_clothes(cage, final)
    keep = cull(cage, np.zeros(N_BODY, bool) if full_body else index["hidden"])
    cage.name = cage.data.name = "AV_Body_Cage"
    cage.hide_render = cage.hide_viewport = True
    # head, neck and the folding joints subdivided once, from the frozen list (cage vertices keep their order)
    sel = np.zeros(len(bfaces), bool)
    sel[index["sub_faces"]] = True
    op, count, sfaces, parent, epoint = subdivide(v, bfaces, sel)
    body = new_obj("AV_Body", apply_op(op, count, v), sfaces, ["AVM_Skin"])
    body.data.name = "AV_Body"
    set_uv(body, subdivide_uv(uv, bfaces, sel, epoint))
    tv, f, i_teeth = subset(final, faces, [(14992, 15127)])
    new_obj("AV_Teeth", tv, f, ["AVM_Teeth"])
    tv, f, i_tongue = subset(final, faces, [(13380, 13605)])
    new_obj("AV_Tongue", tv, f, ["AVM_Tongue"])

    sco = coords(body)
    # drop the sub-faces of the cage faces the cull removed
    have = {tuple(sorted(int(keep[i]) for i in p.vertices)) for p in cage.data.polygons}
    drop = [i for i, pf in enumerate(parent) if tuple(sorted(bfaces[pf])) not in have]
    bm = bmesh.new(); bm.from_mesh(body.data)
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    layer = bm.verts.layers.int.new("av_orig")
    for q in bm.verts:
        q[layer] = q.index
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in drop], context="FACES")
    sub_keep = np.array([q[layer] for q in bm.verts])
    bm.verts.layers.int.remove(layer)
    bm.to_mesh(body.data); bm.free()
    assert np.array_equal(sub_keep[:len(keep)], keep)                    # cage order recoverable

    # vertex groups: region masks and the MPFB default weights (163 bones), on the shipped mesh
    weights = body_index.top4({b: apply_op(op, count, w)[sub_keep] for b, w in body_index.skin_weights(final).items()})
    reg = index["regions"]
    masks = {"region_" + n: (apply_op(op, count, (reg == i).astype(float))[sub_keep] > 0.5).astype(float)
             for i, n in enumerate(index["region_names"])}
    groups(body, {**masks, **weights})
    groups(bpy.data.objects["AV_Body_Cage"], {"region_" + n: (reg[keep] == i).astype(float)
                                              for i, n in enumerate(index["region_names"])})
    names = list(weights)
    W = np.stack([weights[b] for b in names], 1)
    top = np.argsort(-W, axis=1)[:, :4]
    np.savez_compressed(os.path.join(OUT, "body_weights.npz"), bones=np.array(names), joints=top.astype(np.int16),
                        weights=np.take_along_axis(W, top, 1).astype(np.float32))
    # eyes, lashes, brows, teeth, tongue, skin textures and face shape keys (avatar/scripts/face.py)
    info = face.build_face(body, dict(base_full=base, styled_full=final))
    print("FACE TRIS", info["total"])
    face.pose({})                                       # build_face leaves the keys at 1: save the neutral face
    lid, centre = info["lid"], info["eye"]

    contract = body_index.contract(final, faces, index, owned, coords(body))
    if freeze:
        json.dump(contract, open(body_index.CONTRACT, "w"), indent=1)
    json.dump(contract, open(os.path.join(OUT, "body_contract.json"), "w"), indent=1)
    if os.path.exists(body_index.CONTRACT):
        frozen = json.load(open(body_index.CONTRACT))
        for k in ("hash_topology", "hash_index", "hash_weights", "hash_coords", "hash_joined"):
            if not freeze:
                print("CONTRACT", k, contract[k], "ok" if contract[k] == frozen[k] else "DIFFERS from " + frozen[k])

    # lid lines for the blink: one smooth curve per edge against |x| (both sides are near mirror images)
    brow_low = float(S["brow_lower"][2])
    bpy.context.scene["av_hairline_z"] = brow_low + 0.055
    bpy.context.scene["av_nose_z"] = float(S["subnasale"][2])
    np.savez_compressed(os.path.join(OUT, "body_maps.npz"), base_full=base, head_full=head, styled_full=final,
                        AV_Body=keep, AV_Teeth=i_teeth, AV_Tongue=i_tongue, scale=K,
                        origin=np.zeros(3), sub_keep=sub_keep, op_rows=op[0], op_cols=op[1], op_vals=op[2],
                        op_count=count, sub_a=sco,
                        mouth_z=float(S["stomion"][2]),
                        **{"lid_" + k: v_ for k, v_ in lid.items()})
    return dict(base=base, faces=faces, eye=centre)


# ---------------------------------------------------------------- render
def clay():
    """Neutral grey materials except hair, brows, lashes and irises (render only, after saving)."""
    keep = ("AVM_Brow", "AVM_Lash", "AVM_Iris", "AVM_Pupil", "AVM_Glint", "AVM_Mole")
    for m in bpy.data.materials:
        if m.name in keep:
            continue
        g = {"AVM_EyeWhite": 0.5, "AVM_Tank": 0.10, "AVM_Denim": 0.17, "AVM_ShoeDark": 0.08}.get(m.name, 0.36)
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Subsurface Weight"].default_value = 0.0
        if m.name not in ("AVM_Skin", "AVM_Lip"):
            b.inputs["Base Color"].default_value = (g, g, g, 1)


def views(eye):
    face = (0, -0.065, eye[2] - 0.014)
    body = (0, 0, 0.91)
    V = {}
    for n, az in (("face_front", 0), ("face_34", 35), ("face_o34", -35), ("face_profile", 90)):
        V[n] = dict(target=face, az=az, dist=1.25, lens=120)
    V["mouth"] = dict(target=(0, -0.14, eye[2] - 0.064), az=20, dist=1.25, lens=330)
    V["eye"] = dict(target=(0.030, -0.14, eye[2]), az=15, dist=1.25, lens=1100)
    V["eyes"] = dict(target=(0, -0.13, eye[2] - 0.004), az=0, dist=1.25, lens=300)
    for n, az in (("body_front", 0), ("body_34", 35), ("body_profile", 90), ("body_back", 180)):
        V[n] = dict(target=body, az=az, dist=4, ortho=1.95)
    return V


def main():
    global OUT
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--dump-body" in argv:
        dump_body(os.path.abspath(argv[argv.index("--dump-body") + 1]))
        return
    if "--dump-base" in argv:
        dump_base(os.path.abspath(argv[argv.index("--dump-base") + 1]))
        return
    if "--out" in argv:
        OUT = os.path.abspath(argv[argv.index("--out") + 1])
    os.makedirs(os.path.join(OUT, "renders"), exist_ok=True)
    if "--out" in argv:                                 # a trial build leaves the repo's face textures alone
        face.TEX = os.path.join(OUT, "textures")
        os.makedirs(face.TEX, exist_ok=True)
    R = build("--full-body" in argv, "--freeze" in argv)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "body.blend"), compress=True)
    tris = {o.name: sum(len(p.vertices) - 2 for p in o.data.polygons) for o in bpy.data.objects if o.type == "MESH"}
    zs = [v.co.z for v in bpy.data.objects["AV_Body"].data.vertices]
    print("TRIS", json.dumps(tris), "total", sum(tris.values()))
    print("BODY z", round(min(zs), 4), round(max(zs), 4))
    if "--no-render" in argv:
        return
    cam = setup_render()
    V = views(R["eye"])
    want = argv[argv.index("--views") + 1].split(",") if "--views" in argv else ["face_front", "face_34", "face_profile"]
    r = os.path.join(OUT, "renders")
    if "--expr" in argv:
        which = (argv[argv.index("--expr-view") + 1] if "--expr-view" in argv else "face_front").split(",")
        for label, w in face.EXPRESSIONS.items():
            face.pose(w)
            for n in which:
                shoot(cam, os.path.join(r, "expr_%s%s.png" % (label, "" if len(which) == 1 else "_" + n)), **V[n])
        return
    for n in want:
        shoot(cam, os.path.join(r, "color_%s.png" % n), **V[n])
    clay()
    for n in want:
        shoot(cam, os.path.join(r, n + ".png"), **V[n])


if __name__ == "__main__":
    main()
