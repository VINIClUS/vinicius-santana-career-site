"""Head and body of the avatar, built on the MPFB base mesh.

Rebuild:  avatar/scripts/blender.sh --python avatar/scripts/body.py
Options:  -- --out DIR | --no-render | --views a,b | --expr | --full-body | --dump-base FILE

The body is MPFB plus a few broad warps (`body_shape`). The head shape is a per-vertex offset over it, read from
avatar/data/head_shape.npz (made once by avatar/scripts/head_shape.py; no FaceBuilder or photo is needed here).
Outputs: body.blend, body_maps.npz, renders/*.png in --out (default avatar/work/body).
"""
import bpy, bmesh, sys, os, glob, gzip, heapq, json, math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
sys.path.insert(0, os.path.join(ROOT, "avatar/scripts"))
import studio
import head_shape as HS
DATA = os.path.join(ROOT, "avatar/work/body")      # target packs and the other inputs
OUT = DATA
SHAPE = os.path.join(ROOT, "avatar/data/head_shape.npz")
N_BODY = 13380         # base-mesh vertices [0, N_BODY) are the body; the rest are helpers/joints
HEIGHT = 1.80
K = 0.9185533878136669                          # MPFB units -> avatar metres (frozen: the head must not rescale the body)
LEG_STRETCH, NECK_THICK, TORSO_HEAD_SCALE = 1.035, 0.03, 1.14
HEAD_SCALE, NECK_Z = 0.95, 1.505                # final scale above the neck; the body below is stretched back up
HEAD_DROP = (1.80 - NECK_Z) * (1 - HEAD_SCALE)
SSS_WEIGHT, SSS_SCALE = 0.18, 0.004             # soft warmth; 4 mm scatter


# ---------------------------------------------------------------- body shape
def body_shape(base, faces):
    """Un-posed full-mesh coordinates in final space: the body as built; the head is the plain MPFB head."""
    L = landmarks(base)
    ez = L["eye_z"]
    q = base.copy()
    ax, z = np.abs(base[:, 0]), base[:, 2]
    q[:, 0] *= 1 + NECK_THICK * np.exp(-((z - ez + 0.19) / 0.045) ** 2) * smooth(0.11, 0.07, ax)
    pivot = np.array((0.0, -0.05, ez - 0.14))
    w = smooth(ez - 0.20, ez - 0.11, q[:, 2]) * smooth(0.16, 0.11, np.abs(q[:, 0]))
    q = pivot + (q - pivot) * (1 + (TORSO_HEAD_SCALE - 1) * w)[:, None]
    hip = 0.53 * L["top"]
    q[:, 2] = np.where(q[:, 2] < hip, q[:, 2] * LEG_STRETCH, q[:, 2] + hip * (LEG_STRETCH - 1))
    p = q * K
    # neck, shoulders, waist
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    q = p.copy()
    w = np.exp(-((z - 1.512) / 0.028) ** 2) * smooth(0.095, 0.070, ax)
    q[:, 0] += x * -0.06 * w
    q[:, 1] += (y + 0.045) * -0.06 * w * smooth(-0.13, -0.10, y)
    q[:, 0] -= sx * 0.010 * smooth(0.17, 0.23, ax) * np.exp(-((z - 1.43) / 0.07) ** 2)
    w = np.exp(-((z - 1.045) / 0.075) ** 2) * smooth(0.24, 0.19, ax)
    q[:, 0] += x * 0.05 * w
    q[:, 1] += (y + 0.030) * 0.03 * w
    # chest detail and armpit creases smoothed away (the tank lies over them)
    x, y, z = np.abs(q[:, 0]), q[:, 1], q[:, 2]
    w = np.maximum(smooth(1.19, 1.23, z) * smooth(1.45, 1.41, z) * smooth(0.19, 0.15, x) * smooth(-0.04, -0.09, y),
                   0.8 * gauss(np.c_[x, y, z], (0.180, -0.02, 1.345), (0.030, 0.06, 0.035)))
    w[N_BODY:] = 0
    q = laplacian(q, faces, w, 500)
    # 0.95 head scale, then stretch below the neck so the skull top stays at HEIGHT
    pivot = np.array((0.0, -0.05, NECK_Z))
    w = smooth(NECK_Z - 0.015, NECK_Z + 0.035, q[:, 2]) * smooth(0.17, 0.12, np.abs(q[:, 0]))
    q = pivot + (q - pivot) * (1 - (1 - HEAD_SCALE) * w)[:, None]
    z = q[:, 2]
    q[:, 2] = np.where(z < NECK_Z, z * (NECK_Z + HEAD_DROP) / NECK_Z, z + HEAD_DROP)
    return q


def dump_base(path):
    """Everything head_shape.py needs from Blender and MPFB."""
    h = mpfb_base()
    base = symmetrize(coords(h))
    faces = [list(p.vertices) for p in h.data.polygons]
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    ears = set()
    for part in ("ear-scale-incr", "ear-shape-round"):
        for line in gzip.open(os.path.join(LocationService.get_mpfb_data("targets"), "ears/l-%s.target.gz" % part), "rt"):
            w = line.split()
            if len(w) == 4 and not line.startswith("#") and np.linalg.norm([float(v) for v in w[1:]]) > 1e-4:
                ears.add(int(w[0]))
    mirror = np.arange(len(base))
    for line in open(os.path.join(LocationService.get_mpfb_data("mesh_metadata"), "hm08.mirror")):
        w = line.split()
        if len(w) >= 2:
            mirror[int(w[0])] = int(w[1])
    lips = lip_paths(base * K, faces)
    np.savez(path, base=base * K, body=body_shape(base, faces), fv=np.concatenate(faces),
             fs=np.array([len(f) for f in faces]), ears_l=np.array(sorted(ears)), mirror=mirror,
             lip_top=np.array(lips[0]), lip_bottom=np.array(lips[1]))


# ---------------------------------------------------------------- MPFB base, objects
MACROS = dict(gender=1.0, age=0.5, muscle=0.92, weight=0.55, proportions=0.95, height=0.6)


RACE = dict(asian=0.05, caucasian=0.9, african=0.05)


TARGETS = {
    "head/head-rectangular": 0.2, "head/head-oval": 0.45, "head/head-invertedtriangular": 0.2,
    "chin/chin-width-incr": 0.35, "chin/chin-height-incr": 0.35, "chin/chin-bones-incr": 0.45,
    "chin/chin-prominent-incr": 0.2,
    "nose/nose-point-width-incr": 0.55,
    "nose/nose-hump-decr": 0.2, "nose/nose-flaring-decr": 0.2,
    "mouth/mouth-lowerlip-volume-incr": 0.8, "mouth/mouth-upperlip-volume-incr": 0.6,
    "mouth/mouth-scale-horiz-incr": 0.35, "mouth/mouth-angles-up": 0.25,
    "eyebrows/eyebrows-trans-down": 0.4,
    "eyes/*-eye-height2-incr": 0.45, "eyes/*-eye-bag-decr": 0.6, "eyes/*-eye-scale-incr": 0.5,
    "cheek/*-cheek-volume-incr": 0.12, "cheek/*-cheek-bones-incr": 0.15, "ears/*-ear-shape-round": 0.6,
    "ears/*-ear-scale-incr": 0.25, "ears/*-ear-wing-incr": 0.35,
    "neck/measure-neck-height-incr": 0.45, "neck/measure-neck-circ-incr": 0.35,
    "torso/torso-vshape-incr": 0.6, "torso/measure-shoulder-dist-incr": 0.3,
    "torso/torso-muscle-pectoral-incr": 0.8,
    "torso/torso-muscle-dorsi-incr": 0.15,
    "hip/hip-scale-horiz-decr": 0.3,
    "arms/*-upperarm-shoulder-muscle-incr": 1.0, "arms/*-upperarm-muscle-incr": 1.0,
    "arms/*-lowerarm-muscle-incr": 0.9, "arms/measure-upperarm-circ-incr": 0.7,
}


def mpfb_base():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.mpfb")
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    from bl_ext.user_default.mpfb.services.targetservice import TargetService
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    macro = TargetService.get_default_macro_info_dict()
    macro.update(MACROS)
    macro["race"] = dict(RACE)
    h = HumanService.create_human(macro_detail_dict=macro, scale=0.1)
    TargetService.bake_targets(h)
    tdir = LocationService.get_mpfb_data("targets")
    for spec, w in TARGETS.items():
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


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def gauss(p, c, r):
    d = (p - np.asarray(c)) / np.asarray(r)
    return np.exp(-(d * d).sum(1))


def landmarks(base):
    el, er = base[14598:14670].mean(0), base[14670:14742].mean(0)
    top = base[:N_BODY, 2].max()
    return dict(eye_l=el, eye_r=er, eye_z=el[2], top=top)


def laplacian(co, faces, w, iters):
    """Weighted Laplacian relaxation of body vertices."""
    e = np.array(sorted({(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1])
                         if a < N_BODY and b < N_BODY}))
    deg = np.bincount(e.ravel(), minlength=len(co)).astype(float)
    out = co.copy()
    for _ in range(iters):
        acc = np.zeros_like(out)
        np.add.at(acc, e[:, 0], out[e[:, 1]])
        np.add.at(acc, e[:, 1], out[e[:, 0]])
        avg = np.where(deg[:, None] > 0, acc / np.maximum(deg, 1)[:, None], out)
        out += (avg - out) * (0.6 * w)[:, None]
    return out


def vertex_normals(co, faces):
    n = np.zeros_like(co)
    for f in faces:
        p = co[list(f)]
        n[list(f)] += np.cross(p - p.mean(0), np.roll(p, -1, 0) - p.mean(0)).sum(0)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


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


def transfer(points, surface, delta):
    """Delta of the nearest surface points (inverse distance, 4) for decals that ride on the skin."""
    out = np.zeros_like(points)
    near = np.abs(delta).sum(1) > 1e-7
    for i, p in enumerate(points):
        d2 = ((surface - p) ** 2).sum(1)
        j = np.argpartition(d2, 4)[:4]
        w = 1 / (d2[j] + 1e-8)
        out[i] = (delta[j] * w[:, None]).sum(0) / w.sum()
    return out


def arm_pose(co, weights, joints):
    """Relax the A-pose (43 deg), almost straight elbow and wrist; girth of arm and fingers.
    weights: {bone: per-vertex weight}, joints: {bone: (head, tail)}. Left side is computed, both applied."""
    out = co.copy()
    for side, sfx in ((1, ".L"), (-1, ".R")):
        def W(*prefixes):
            tot = np.zeros(len(co))
            for n, w in weights.items():
                if n.endswith(sfx) and n.startswith(prefixes):
                    tot += w
            return np.clip(tot, 0, 1)
        J = lambda n: np.array(joints[n + sfx][0])
        hand_bones = ("wrist", "finger", "metacarpal")
        w_hand, w_fore = W(*hand_bones), W("lowerarm", *hand_bones)
        w_arm, w_up, w_low = W("upperarm", "lowerarm", *hand_bones), W("upperarm"), W("lowerarm")
        S0, E, Wr = J("upperarm01"), J("lowerarm01"), J("wrist")
        K = J("finger3-1")
        pts = [S0, E, Wr, K]

        def rotate(vec_from, vec_to, pivot_i, frac):
            a, b = vec_from / np.linalg.norm(vec_from), vec_to / np.linalg.norm(vec_to)
            axis = np.cross(a, b)
            sn = np.linalg.norm(axis)
            if sn < 1e-8:
                return
            axis, th = axis / sn, math.atan2(sn, float(a @ b))
            O = pts[pivot_i].copy()

            def rod(v, ang):
                c, s_ = np.cos(ang)[..., None], np.sin(ang)[..., None]
                return v * c + np.cross(axis, v) * s_ + axis * ((v @ axis)[..., None]) * (1 - c)
            m = frac > 0
            out[m] = O + rod(out[m] - O, th * frac[m])
            for i in range(pivot_i + 1, len(pts)):
                pts[i] = O + rod(pts[i] - O, np.array(th))

        up = pts[1] - pts[0]
        ang = math.radians(43)
        horiz = np.array((side * math.sin(ang), up[1] / np.linalg.norm(up), 0.0))
        rotate(up, np.array((side * math.sin(ang), up[1] / np.linalg.norm(up), -math.cos(ang))), 0, w_arm)
        d1 = (pts[1] - pts[0]) / np.linalg.norm(pts[1] - pts[0])
        fwd = np.array((0.0, -1.0, 0.0)) - d1 * -d1[1]
        fwd /= np.linalg.norm(fwd)
        bend = math.radians(6)
        rotate(pts[2] - pts[1], d1 * math.cos(bend) + fwd * math.sin(bend), 1, w_fore)
        rotate(pts[3] - pts[2], pts[2] - pts[1], 2, w_hand)

        def radial(a, b, w, factor, profile=None):
            d = b - a
            t = np.clip((out - a) @ d / (d @ d), 0, 1)
            near = a + t[:, None] * d
            f = factor if profile is None else np.interp(t, *profile)
            out[:] = near + (out - near) * (1 + (np.asarray(f) - 1) * w)[:, None]
        radial(pts[0], pts[1], w_up, 0.91)
        radial(pts[1], pts[2], w_low, 1.0, ([0, 0.25, 0.6, 1.0], [1.06, 1.14, 1.11, 1.04]))
        radial(pts[2], pts[3], W("wrist", "metacarpal"), 1.12)
        for f in range(1, 6):
            for seg in (1, 2, 3):
                n = "finger%d-%d%s" % (f, seg, sfx)
                head, tail = (np.array(v) for v in joints[n])
                # follow the pose: move the bone like the vertices it dominates
                m = weights[n] > 0.5
                if m.sum() < 3:
                    continue
                c_old, c_new = co[m].mean(0), out[m].mean(0)
                U, _, Vt = np.linalg.svd((co[m] - c_old).T @ (out[m] - c_new))
                R = (U @ Vt).T
                radial(R @ (head - c_old) + c_new, R @ (tail - c_old) + c_new, weights[n], 1.14)
    return out


def rig_data(h, co):
    """MPFB default rig fitted to the sculpted mesh: per-bone weights and joint positions."""
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    h.data.vertices.foreach_set("co", co.astype(np.float32).ravel())
    h.data.update()
    rig = HumanService.add_builtin_rig(h, "default")
    joints = {b.name: (tuple(b.head_local), tuple(b.tail_local)) for b in rig.data.bones}
    names = {g.index: g.name for g in h.vertex_groups}
    weights = {n: np.zeros(len(co)) for n in joints}
    for v in h.data.vertices:
        for g in v.groups:
            if names[g.group] in weights:
                weights[names[g.group]][v.index] = g.weight
    # helper and joint vertices carry no weights: copy the nearest body vertex in the arm region
    from mathutils.kdtree import KDTree
    tree = KDTree(N_BODY)
    for i in range(N_BODY):
        tree.insert(co[i], i)
    tree.balance()
    for i in range(N_BODY, len(co)):
        if abs(co[i, 0]) > 0.17:
            j = tree.find(co[i])[1]
            for w in weights.values():
                w[i] = w[j]
    bpy.data.objects.remove(rig)
    return weights, joints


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
           "AVM_Teeth": ("E8E2D6", 0.35), "AVM_Tongue": ("B4605C", 0.5), "AVM_Mole": ("5A3526", 0.6)}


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


def front_hit(bvh, x, z):
    hit = bvh.ray_cast(Vector((x, -1.0, z)), Vector((0, 1, 0)))
    return hit[0], hit[1]


def wire_rgba(o, layer, cols):
    """Point colour with alpha drives base colour and opacity of the object's (first) material."""
    a = o.data.color_attributes.new(layer, "FLOAT_COLOR", "POINT")
    a.data.foreach_set("color", np.array(cols, np.float32).ravel())
    m = o.data.materials[0]
    m.surface_render_method = "DITHERED"        # layers of one object sort right (BLENDED drops the lower one)
    nt = m.node_tree
    n = nt.nodes.new("ShaderNodeVertexColor"); n.layer_name = layer
    nt.links.new(n.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
    nt.links.new(n.outputs["Alpha"], nt.nodes["Principled BSDF"].inputs["Alpha"])


def fix_front(o):
    """Make every face of a thin skin decal point away from the head (-Y)."""
    bm = bmesh.new(); bm.from_mesh(o.data)
    for f in bm.faces:
        f.normal_update()
        if f.normal.y > 0:
            f.normal_flip()
    bm.to_mesh(o.data); bm.free()


def recalc(o):
    bm = bmesh.new(); bm.from_mesh(o.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(o.data); bm.free()


def noise(a, b=0.0):
    v = math.sin(a * 12.9898 + b * 78.233) * 43758.5453
    return (v - math.floor(v)) * 2 - 1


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
    zc = lambda a, b: co[(co[:, 2] > a) & (co[:, 2] < b)]
    waist = 1.028
    sh_z = 1.50

    def arm_limit(z):           # |x| of the armhole edge, per height
        return float(np.interp(z, [0.9, 1.165, 1.315, 1.375, 1.465, 1.565], [0.26, 0.232, 0.196, 0.172, 0.155, 0.150]))

    def neck_z(x, y):           # neckline height: scoop in front, higher behind
        low = 1.472 if y < -0.02 else 1.522
        return low + (1.555 - low) * min(1.0, (abs(x) / 0.085)) ** 2.5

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


def cull_hidden(body):
    """Delete skin that the tank, jeans and shoes always hide, keeping >= 3 cm under every garment edge.
    Reversible: the full mesh stays in the file as mesh datablock AV_Body_Full (and `-- --full-body`)."""
    from mathutils.kdtree import KDTree
    full = body.data.copy()
    full.name = "AV_Body_Full"
    full.use_fake_user = True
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
    hidden |= np.array([p.z < 0.045 for p in co])            # inside the shoes, >3 cm below the collar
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


def make_eye(name, centre, radius, side):
    """13.5 mm iris with a dark limbal ring and a lighter lower half, 6 mm pupil, both eyes converging ~2 m ahead
    and a touch down, a main highlight and a faint second one. Colours are in the corner colour "av_eye"."""
    seg = 40
    iris = math.degrees(math.asin(0.00675 * (1 + 0.07 * V_["CHARM"]) / radius))
    pupil = math.degrees(math.asin(0.0030 * (1 + 0.12 * V_["CHARM"]) / radius))
    cuts = [0, pupil * 0.6, pupil, pupil + 0.22 * (iris - pupil), pupil + 0.55 * (iris - pupil),
            iris * 0.86, iris * 0.94, iris, iris + 3.0, iris + 9]                  # degrees from the -Y pole
    angles = cuts + list(np.linspace(cuts[-1], 180, 9)[1:])
    verts = [np.array((0, -radius, 0))]
    for a in angles[1:-1]:
        a = math.radians(a)
        for s in range(seg):
            t = 2 * math.pi * s / seg
            verts.append(radius * np.array((math.sin(a) * math.cos(t), -math.cos(a), math.sin(a) * math.sin(t))))
    verts.append(np.array((0, radius, 0)))
    faces, fm, ang, where = [], [], [], []
    ring = lambda i, s: 1 + i * seg + s % seg
    band = lambda hi: 2 if hi <= pupil + 0.1 else 1 if hi <= iris + 0.1 else 0
    for s in range(seg):
        faces.append([0, ring(0, s), ring(0, s + 1)]); fm.append(2)
        ang.append([0, angles[1], angles[1]])
    for i in range(len(angles) - 3):
        for s in range(seg):
            faces.append([ring(i, s), ring(i + 1, s), ring(i + 1, s + 1), ring(i, s + 1)]); fm.append(band(angles[i + 2]))
            ang.append([angles[i + 1], angles[i + 2], angles[i + 2], angles[i + 1]])
    last = len(angles) - 3
    for s in range(seg):
        faces.append([ring(last, s), len(verts) - 1, ring(last, s + 1)]); fm.append(0)
        ang.append([angles[last + 1], 180, angles[last + 1]])

    def disc(direction, size, lift):                    # highlight: a tiny disc on the cornea
        g = np.array(direction, float); g /= np.linalg.norm(g)
        u = np.cross(g, (0, 0, 1)); u /= np.linalg.norm(u); v = np.cross(u, g)
        base = len(verts)
        for s in range(10):
            t = 2 * math.pi * s / 10
            verts.append(g * (radius + lift) + size * (math.cos(t) * u + math.sin(t) * v))
        faces.append(list(range(base, base + 10))); fm.append(3)
        ang.append([None] * 10)

    disc((-0.17, -1.0, 0.085), 0.00105, 0.00025)
    disc((0.13, -1.0, -0.15), 0.00045, 0.00022)

    def colour(vi, a, mi):
        """Sclera / iris / pupil colour at vertex vi (corner angle a) of a face with material mi."""
        if mi == 3:
            return np.array(srgb("F4F4F4")[:3])
        p = verts[vi]
        r = max(math.hypot(p[0], p[2]), 1e-9)
        down, spoke = -p[2] / r, math.atan2(p[2], p[0])
        if mi == 2:
            return np.array(srgb("140B08")[:3])
        if mi == 1:
            f = a / iris
            top, mid, low = (np.array(srgb(h)[:3]) for h in ("190C07", "32180C", "66391B"))
            c = mid + (top - mid) * float(smooth(0.1, -0.8, np.array(down))) if down < 0.1 else \
                mid + (low - mid) * float(smooth(0.0, 0.85, np.array(down))) * float(smooth(0.45, 0.65, np.array(f)))
            c = c * (1 + 0.16 * math.sin(spoke * 17 + 2 * math.sin(spoke * 5)) * float(smooth(0.5, 0.75, np.array(f))))
            limbal = float(smooth(0.78, 0.97, np.array(f)))
            return c + (np.array(srgb("170B07")[:3]) - c) * limbal
        c = np.array(srgb("D6C7BD")[:3])
        edge = float(smooth(iris + 3.0, iris, np.array(a)))              # the limbus is soft on the white side too
        c = c + (np.array(srgb("9A7A6C")[:3]) - c) * 0.65 * edge
        return c + (np.array(srgb("BE948A")[:3]) - c) * float(smooth(iris + 8, iris + 34, np.array(a)))

    yaw, pitch = -side * math.atan(abs(centre[0]) / 2.0), math.radians(2.8)
    Rx = np.array([[1, 0, 0], [0, math.cos(pitch), -math.sin(pitch)], [0, math.sin(pitch), math.cos(pitch)]])
    Rz = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1]])
    V = np.array(verts) @ (Rz @ Rx).T + centre
    o = new_obj(name, V, faces, ["AVM_EyeWhite", "AVM_Iris", "AVM_Pupil", "AVM_Glint"], fm)
    cols = []
    for f, mi, an in zip(faces, fm, ang):
        cols += [(*colour(vi, a, mi), 1.0) for vi, a in zip(f, an)]
    layer = o.data.color_attributes.new("av_eye", "FLOAT_COLOR", "CORNER")
    layer.data.foreach_set("color", np.array(cols, np.float32).ravel())
    for m in o.data.materials[:3]:
        nt = m.node_tree
        if not any(n.type == "VERTEX_COLOR" for n in nt.nodes):
            n = nt.nodes.new("ShaderNodeVertexColor"); n.layer_name = "av_eye"
            nt.links.new(n.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
    b = mat("AVM_Glint").node_tree.nodes["Principled BSDF"]
    b.inputs["Emission Color"].default_value = srgb("F4F4F4")
    b.inputs["Emission Strength"].default_value = 0.8
    return o


def make_brows(body_bvh, eye_l, k):
    """Each brow is a soft, faint bed (dense strip, matte) with tapered hair clumps lying on it in the direction
    of growth: upright at the inner end, sweeping out, falling along the tail. Colour and fade are in the point
    colour "av_brow", so there is no texture; the two sides use different hairs."""
    at = brow_shape(eye_l, k)
    nu, nv = 48, 9
    verts, faces, cols = [], [], []
    dark, light = np.array(srgb("251611")[:3]), np.array(srgb("48312A")[:3])

    def put(side, ax, v, lift):
        """A point at |x| = ax and height v across the brow (-1 lower edge .. 1 upper edge)."""
        t = float(np.clip((ax - BROW_IN) / (BROW_OUT - BROW_IN), 0, 1))
        zc, th = at(ax)
        if side < 0:
            zc = zc + BROW_ASYM * float(smooth(BROW_OUT, 0.030, np.array(ax)))
        p, nr = front_hit(body_bvh, side * ax, zc + v * th / 2)
        verts.append(p + nr * lift)
        return t

    for side in (1, -1):
        base = len(verts)
        for i in range(nu):
            for j in range(nv):
                v = -1.2 + 2.4 * j / (nv - 1)
                t = put(side, BROW_IN + i / (nu - 1) * (BROW_OUT - BROW_IN), v, 0.0007 + 0.0002 * max(0, 1 - v * v))
                alpha = float(smooth(1.16, 0.70, np.array(abs(v)))) * 0.97
                alpha *= float(smooth(-0.02, 0.14, np.array(t))) * float(smooth(1.0, 0.90, np.array(t)))
                cols.append((*(dark + (light - dark) * 0.2), alpha))
        for i in range(nu - 1):
            for j in range(nv - 1):
                q = base + i * nv + j
                faces.append([q, q + nv, q + nv + 1, q + 1])
        count, rows = 34, (-0.62, 0.0, 0.60)
        for c in range(count):
            for r, row in enumerate(rows):
                seed = c * 3.0 + r + (0.0 if side > 0 else 101.0)
                t0 = (c + 0.5 + 0.45 * noise(seed, 1.0)) / count * 0.93 + 0.005
                v0 = row + 0.30 * noise(seed, 2.0)
                # growth angle above horizontal: up at the inner end, outward, then down along the tail
                ang = math.radians(float(np.interp(t0, [0.0, 0.14, 0.35, 0.66, 1.0], [78, 52, 24, 4, -20]))
                                   - 14 * row * float(smooth(0.18, 0.45, np.array(t0))) + 13 * noise(seed, 3.0))
                length = (0.0062 + 0.0024 * noise(seed, 4.0)) * (0.55 if t0 < 0.15 else 1.0)
                ax0 = BROW_IN + t0 * (BROW_OUT - BROW_IN) - 0.35 * length * math.cos(ang)
                th = float(at(ax0 + 0.5 * length * math.cos(ang))[1])
                g = 0.30 + 0.5 * max(0.0, noise(seed, 5.0))
                colour = dark + (light - dark) * g
                alpha = 0.95 * (0.28 + 0.72 * float(smooth(0.0, 0.22, np.array(t0))))
                start = len(verts)
                rise_top = 0.00075 + 0.0004 * max(0.0, noise(seed, 6.0))
                for n, (u, half, up_) in enumerate(((0.0, 0.22, 0.0), (0.30, 0.55, 0.55), (0.68, 0.38, 0.85), (1.0, 0.02, 1.0))):
                    ax = ax0 + u * length * math.cos(ang)
                    bend = math.radians(16) * (u - 0.5) * (1 if t0 < 0.7 else -0.4)       # hairs curve as they grow out
                    rise = (v0 * th / 2 + (u - 0.35) * length * math.sin(ang - bend)) / max(th / 2, 1e-4)
                    rise = float(np.clip(rise, -0.86, 1.16))        # never below the measured lower edge
                    w = half * 0.001 * (0.8 if t0 > 0.85 else 1.0)
                    base_lift = 0.0009 + 0.00012 * r + rise_top * up_
                    ridge = 0.00045 * math.sin(math.pi * min(u, 0.92))
                    for e, h_ in ((-1, 0.0), (0, ridge), (1, 0.0)):
                        put(side, ax - e * w * math.sin(ang),
                            max(rise + e * w * math.cos(ang) / max(float(at(ax)[1]) / 2, 1e-4), -0.96), base_lift + h_)
                        cols.append((*(colour if e else colour + (light - colour) * 0.25), alpha * (1.0, 1.0, 0.95, 0.5)[n]))
                for n in range(3):
                    q = start + 3 * n
                    faces.append([q, q + 3, q + 4, q + 1])
                    faces.append([q + 1, q + 4, q + 5, q + 2])
    o = new_obj("AV_Brows", verts, faces, ["AVM_Brow"])
    fix_front(o)
    wire_rgba(o, "av_brow", cols)
    o.visible_shadow = False                              # a floating hair would draw a dashed line on the skin
    return o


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


def inside(poly, x, z):
    hit = False
    for (x1, z1), (x2, z2) in zip(poly, poly[1:] + poly[:1]):
        if (z1 > z) != (z2 > z) and x < x1 + (z - z1) * (x2 - x1) / (z2 - z1):
            hit = not hit
    return hit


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


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--dump-base" in argv:
        dump_base(os.path.abspath(argv[argv.index("--dump-base") + 1]))
