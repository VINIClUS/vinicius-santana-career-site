"""Corrective shape keys cor_* for AV_Rig 1.0, over the frozen body (avatar/docs/CORRECTIVES.md).

As a module (inside Blender, rig space = rest):
    correctives.apply()              adds the cor_* keys (value 0) to every AV_Body in the file
    correctives.transfer(garment)    the same correction, sampled from the skin, onto a garment
    correctives.weights(rig)         {key: 0..1} for the current pose, by the rule rig.py's drivers and the bake use
As a script (solves the keys again and rewrites avatar/data/correctives.npz and .json):
    avatar/scripts/blender.sh RIG.blend --python avatar/scripts/correctives.py -- [--build] [--check]

body.blend is never written. The keys are solved on the full skin (under the clothes too), so AV_Body takes the
vertices it kept and a garment samples the whole surface."""
import json
import math
import os
import sys
from types import SimpleNamespace

import bpy
import numpy as np
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
DATA = os.path.join(ROOT, "avatar/data/correctives.npz")
TABLE = os.path.join(ROOT, "avatar/data/correctives.json")


# ------------------------------------------------------------------ reading a pose
def table():
    with open(TABLE) as f:
        return json.load(f)


def angle(q, axis):
    """Degrees of a bone's own rotation about local `axis`, exactly as a Blender driver reads it (SWING_TWIST_Y):
    twist about the bone's length, and for X or Z twice the arc sine of that component of the swing."""
    q = Quaternion(q)
    twist = 2 * math.atan2(q.y, q.w)
    if axis == "Y":
        return math.degrees((twist + math.pi) % (2 * math.pi) - math.pi)
    swing = q @ Quaternion((math.cos(twist / 2), 0, -math.sin(twist / 2), 0))
    v = swing["WXYZ".index(axis)] * (1 if swing.w >= 0 else -1)
    return math.degrees(2 * math.asin(max(-1.0, min(1.0, v))))


def weights(rig, keys=None):
    out = {}
    for name, c in (keys or table()).items():
        a = angle(rig.pose.bones[c["bone"]].matrix_basis.to_quaternion(), c["axis"])
        out[name] = min(max((a - c["start"]) / (c["full"] - c["start"]), 0.0), 1.0)
    return out


# ------------------------------------------------------------------ applying the data
def surface():
    """The stored patch of the full skin: rest coordinates, faces, {key: rest-space delta}."""
    z = np.load(DATA)
    ends = np.cumsum(z["face_size"])
    faces = [z["face_ids"][e - n:e].tolist() for e, n in zip(ends, z["face_size"])]
    return z["co"].astype(float), faces, {k[6:]: z[k].astype(float) for k in z.files if k.startswith("delta_")}


def rest_coords(o):
    src = o.data.shape_keys.key_blocks[0].data if o.data.shape_keys else o.data.vertices
    co = np.empty(len(src) * 3, np.float32)
    src.foreach_get("co", co)
    return co.reshape(-1, 3).astype(float)


def add_keys(o, deltas):
    """deltas {name: (vertices, 3)} as shape keys at value 0; an existing key of the same name is rewritten."""
    if not o.data.shape_keys:
        o.shape_key_add(name="Basis", from_mix=False)
    base = rest_coords(o)
    for name, d in deltas.items():
        key = o.data.shape_keys.key_blocks.get(name) or o.shape_key_add(name=name, from_mix=False)
        key.data.foreach_set("co", (base + d).astype(np.float32).ravel())
        key.value = 0.0
    o.data.update()


def apply(objects=None):
    """Add every cor_* key to AV_Body. Vertices are matched by rest position (they are the skin's own)."""
    from mathutils.kdtree import KDTree
    co, _, deltas = surface()
    tree = KDTree(len(co))
    for i, p in enumerate(co):
        tree.insert(p, i)
    tree.balance()
    done = []
    for o in objects or bpy.data.objects:
        if o.type != "MESH" or o.name.split(".")[0] != "AV_Body":
            continue
        base = rest_coords(o)
        near = np.full(len(base), -1)
        for i, p in enumerate(base):
            _, j, dist = tree.find(p)
            if dist < 5e-4:
                near[i] = j
        hit = near >= 0
        add_keys(o, {n: np.where(hit[:, None], d[near], 0.0) for n, d in deltas.items()})
        done.append((o.name, int(hit.sum())))
    return done


def transfer(o, reach=(0.03, 0.06)):
    """Give a garment bound to the body the body's correction: each vertex takes the delta at its nearest point on
    the skin (barycentric), full within reach[0] metres of it and nothing beyond reach[1]. A key that would move
    the garment less than 0.3 mm is left out. Returns {key: largest move in mm}."""
    co, faces, deltas = surface()
    tree = BVHTree.FromPolygons([Vector(p) for p in co], faces)
    pts = rest_coords(o)
    mw = np.array(o.matrix_world)
    world = pts @ mw[:3, :3].T + mw[:3, 3]
    ids, bary, amount = [], [], np.zeros(len(pts))
    for i, p in enumerate(world):
        q, _, f, dist = tree.find_nearest(Vector(p))
        face = faces[f]
        ids.append(face)
        bary.append(np.array(poly_3d_calc([Vector(co[v]) for v in face], q)))
        t = min(max((reach[1] - dist) / (reach[1] - reach[0]), 0.0), 1.0)
        amount[i] = t * t * (3 - 2 * t)
    inverse = np.linalg.inv(mw[:3, :3])
    out, keys = {}, {}
    for name, d in deltas.items():
        g = np.array([w @ d[f] for f, w in zip(ids, bary)]) * amount[:, None]
        top = 1000 * np.linalg.norm(g, axis=1).max()
        if top > 0.3:
            keys[name], out[name] = g @ inverse.T, round(float(top), 1)
    add_keys(o, keys)
    return out


# ------------------------------------------------------------------ the full skin, the poses and the measures
def lab():
    """Everything build() and check() measure with; needs AV_Rig in the open file and the body's body_maps.npz."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import body as B
    import body_index
    import rig as RIG
    import retarget as R
    from mpfb_np import N_BODY, joints, test_poses, rot, bone_mats
    from mathutils import Matrix
    M = dict(np.load(os.path.join(ROOT, "avatar/work/body/body_maps.npz")))
    full = M["styled_full"].astype(float)
    index = dict(np.load(body_index.PATH))
    faces = [list(map(int, f)) for f in index["skin_faces"]]
    sel = np.zeros(len(faces), bool); sel[index["sub_faces"]] = True
    op, count, sfaces, parent, _ = B.subdivide(full[:N_BODY], faces, sel)
    sub = B.apply_op(op, count, full[:N_BODY])
    av = bpy.data.objects["AV_Rig"]
    rg = R.Rig(av)
    ORDER = rg.order
    cw = body_index.top4(body_index.skin_weights(full))
    sw = body_index.top4({b: B.apply_op(op, count, w[:N_BODY]) for b, w in cw.items()})
    # same collapse as rig.py
    _j, _p, _, _ = RIG.mpfb_fit(full)
    layout = RIG.layout(_j, _p, M["lid_c"])
    W = RIG.limit4(RIG.collapse(sw, layout, ORDER, count)).astype(float)
    av = bpy.data.objects["AV_Rig"]; rg = R.Rig(av)          # MPFB fit adds and removes objects
    J = joints(full)
    keep = M["sub_keep"]


    # ------------------------------------------------------------------ poses
    SRC = {"clavicle": "shoulder01", "upperarm": "upperarm01", "lowerarm": "lowerarm01", "hand": "wrist", "thigh": "upperleg01",
           "calf": "lowerleg01", "foot": "foot"}
    SRCMID = {"neck_01": "neck01", "neck_02": "neck03", "head": "head"}


    def src_of(n):
        if n in SRCMID:
            return SRCMID[n]
        if n[-2:] in ("_l", "_r"):
            s, base = ".L" if n[-1] == "l" else ".R", n[:-2]
            if base in SRC:
                return SRC[base] + s
            for i, f in enumerate(RIG.FINGERS, 1):
                if base.startswith(f + "_0"):
                    return "finger%d-%s%s" % (i, base[-1], s)
        return None


    def basis_from_mpfb(rots):
        """MPFB-named world rotations (mpfb_np convention) -> AV_Rig local rotations."""
        mat = bone_mats(rots, J)
        G = {}
        for n in ORDER:
            s = src_of(n)
            if s:
                D = Matrix([list(r) for r in mat(s)[0]])
                G[n] = D @ rg.T[n]
        _, basis = R.solve_frame(rg, G, {})
        basis.update(R.twist_bones(rg, G, basis))
        return {n: m.to_quaternion() for n, m in basis.items()}


    def sides(f):
        r = {}
        for s, m in ((".L", 1), (".R", -1)):
            r.update({k + s: v for k, v in f(s, m).items()})
        return r


    def all_poses():
        X, Y = (1, 0, 0), (0, 1, 0)
        P = {k: v for k, v in test_poses(full).items()}
        elbow = lambda a: sides(lambda s, m: {"lowerarm01": rot(np.cross((J["lowerarm01" + s][1] - J["lowerarm01" + s][0]) / np.linalg.norm(J["lowerarm01" + s][1] - J["lowerarm01" + s][0]), (0, -1, 0)), a)})
        P["elbow45"] = elbow(40)
        P["arm90"] = sides(lambda s, m: {"clavicle": rot(Y, -m * 6), "upperarm01": rot(Y, -m * 45)})
        P["armfwd90"] = sides(lambda s, m: {"upperarm01": rot(X, -88) @ rot(Y, m * 35)})
        P["hip90"] = {"upperleg01.L": rot(X, -90)}
        P["hip45"] = {"upperleg01.L": rot(X, -45)}
        P["knee90"] = {"lowerleg01.L": rot(X, 90)}
        P["knee45"] = {"lowerleg01.L": rot(X, 45)}
        fist = P["fist"]
        half = {}
        for k, v in fist.items():
            w = R.Matrix(v.tolist()).to_quaternion()
            ax, an = w.to_axis_angle()
            half[k] = np.array(Matrix.Rotation(an / 2, 3, ax))
        P["halffist"] = half
        poses = {"rest": {}}
        poses.update({k: basis_from_mpfb(v) for k, v in P.items()})
        for clip, frames in (("wave_right", (15, 28, 40)), ("typing_seated", (0, 60, 120))):
            path = os.path.join(ROOT, "avatar/motion", clip, "clip.blend")
            if os.path.exists(path):
                with bpy.data.libraries.load(path) as (a, b):
                    b.actions = [clip]
                act = b.actions[0]
                av.animation_data_create(); av.animation_data.action = act
                if hasattr(av.animation_data, "action_slot") and act.slots:
                    av.animation_data.action_slot = act.slots[0]
                for f in frames:
                    bpy.context.scene.frame_set(f)
                    poses["%s_%d" % (clip.split("_")[0], f)] = {p.name: p.matrix_basis.to_quaternion() for p in av.pose.bones}
                av.animation_data.action = None
        return poses


    def set_pose(q):
        for p in av.pose.bones:
            p.rotation_mode = "QUATERNION"
            p.rotation_quaternion = q.get(p.name, (1, 0, 0, 0))
            p.location = (0, 0, 0)
        bpy.context.view_layer.update()


    def matrices(q):
        set_pose(q)
        out = np.zeros((len(ORDER), 3, 4))
        for i, n in enumerate(ORDER):
            p = av.pose.bones[n]
            out[i] = np.array(p.matrix @ p.bone.matrix_local.inverted())[:3]
        return out


    def blend(T, Wm=None):
        return np.einsum("vb,bij->vij", W if Wm is None else Wm, T)


    def apply_m(Mv, co):
        return np.einsum("vij,vj->vi", Mv[:, :, :3], co) + Mv[:, :, 3]


    # ------------------------------------------------------------------ metrics
    def fan(F):
        T, owner = [], []
        for k, f in enumerate(F):
            for a in range(1, len(f) - 1):
                T.append((f[0], f[a], f[a + 1])); owner.append(k)
        return np.array(T), np.array(owner)


    TRI, OWN = fan(sfaces)
    FACE_V = np.zeros(len(sfaces), int)
    NF = np.array([len(f) for f in sfaces])
    FLAT = np.concatenate([np.array(f) for f in sfaces])
    FSTART = np.r_[0, np.cumsum(NF)[:-1]]
    NEXT = np.concatenate([np.roll(np.array(f), -1) for f in sfaces])


    def normals(co):
        c = np.cross(co[FLAT], co[NEXT])
        n = np.add.reduceat(c, FSTART, axis=0)
        return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


    N0 = normals(sub)
    CENT = np.add.reduceat(sub[FLAT], FSTART, axis=0) / NF[:, None]
    kept = np.zeros(count, bool); kept[keep] = True
    FKEPT = np.array([kept[f].all() for f in sfaces])
    edges = np.array(sorted({(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1])}))
    L0 = np.linalg.norm(sub[edges[:, 0]] - sub[edges[:, 1]], axis=1)


    def folded(posed, Mv):
        R3 = np.add.reduceat(Mv[FLAT, :, :3], FSTART, axis=0) / NF[:, None, None]
        want = np.einsum("fij,fj->fi", R3, N0)
        return np.flatnonzero((normals(posed) * want).sum(1) < 0)


    def joint_points():
        return {n: np.array(rg.H[n]) for n in ORDER}


    def region_faces(bone_a, bone_b, side, half):
        """Faces within `half` metres (along the limb) of the joint between two bones."""
        H = joint_points()
        j = H[bone_b + "_" + side]
        axis = j - H[bone_a + "_" + side]
        end = H[{"lowerarm": "hand", "calf": "foot"}[bone_b] + "_" + side]
        u1, u2 = axis / np.linalg.norm(axis), (end - j) / np.linalg.norm(end - j)
        u = (u1 + u2) / np.linalg.norm(u1 + u2)
        cols = [ORDER.index(n) for n in ORDER if n.endswith("_" + side) and n.split("_")[0] in (bone_a, bone_b)]
        wsum = W[:, cols].sum(1)
        fw = np.add.reduceat(wsum[FLAT], FSTART) / NF
        d = (CENT - j) @ u
        radial = np.linalg.norm(CENT - j - d[:, None] * u, axis=1)
        return np.flatnonzero((np.abs(d) < half) & (radial < 0.11) & (fw > 0.7))


    def volume_setup(F):
        """Closed triangle set for the patch F: its triangles plus a fan over each boundary loop."""
        he = {}
        for k in F:
            f = sfaces[k]
            for a, b in zip(f, f[1:] + f[:1]):
                he[(a, b)] = 1
        nxt = {a: b for a, b in he if (b, a) not in he}
        loops, seen = [], set()
        for a in nxt:
            if a in seen:
                continue
            loop = []
            while a not in seen:
                seen.add(a); loop.append(a); a = nxt[a]
            loops.append(loop)
        T, _ = fan([sfaces[k] for k in F])
        return T, loops


    def volume(co, setup):
        T, loops = setup
        o = co[T[:, 0]].mean(0)
        a, b, c = (co[T[:, i]] - o for i in range(3))
        v = np.einsum("ij,ij->i", a, np.cross(b, c)).sum()
        for l in loops:
            p = co[l] - o
            c0 = p.mean(0)
            v += np.einsum("j,ij->i", c0, np.cross(np.roll(p, -1, 0), p)).sum()      # cap, opposite winding
        return v / 6


    VOL = {}
    for s in "lr":
        VOL["elbow_" + s] = volume_setup(region_faces("upperarm", "lowerarm", s, 0.06))
        VOL["knee_" + s] = volume_setup(region_faces("thigh", "calf", s, 0.07))
    V0 = {k: volume(sub, v) for k, v in VOL.items()}


    def measure(posed, Mv):
        bad = folded(posed, Mv)
        x = CENT[bad, 0]
        k = np.linalg.norm(posed[edges[:, 0]] - posed[edges[:, 1]], axis=1) / L0
        return dict(turned=[int((x > 0).sum()), int((x < 0).sum())], turned_av=[int(((x > 0) & FKEPT[bad]).sum()), int(((x < 0) & FKEPT[bad]).sum())],
                    p05=round(float(np.percentile(k, 0.5)), 2), p5=round(float(np.percentile(k, 5)), 2),
                    vol={n: round(float(volume(posed, v) / V0[n]), 3) for n, v in VOL.items()})
    return SimpleNamespace(**locals())


def check():
    """Every test pose, without and with the keys at the drivers' weights: turned faces a side (full skin and
    AV_Body), edge squash at the 0.5th and 5th percentile, elbow and knee volume against rest."""
    L = lab()
    co, _, D = surface()
    at = {tuple(np.round(p, 5)): i for i, p in enumerate(co.astype(np.float32))}
    src = np.array([at.get(tuple(np.round(p.astype(np.float32), 5)), -1) for p in L.sub])
    full = {n: np.where((src >= 0)[:, None], d[src], 0) for n, d in D.items()}
    keys, out = table(), {}
    for n, q in L.all_poses().items():
        Mv = L.blend(L.matrices(q))
        w = weights(L.av, keys)
        row = dict(before=L.measure(L.apply_m(Mv, L.sub), Mv),
                   after=L.measure(L.apply_m(Mv, L.sub + sum(w[k] * full[k] for k in keys)), Mv))
        out[n] = row
        a, b = row["before"], row["after"]
        print("CHECK %-11s turned %s>%s av %s>%s p0.5 %.2f>%.2f p5 %.2f>%.2f volume %.3f..%.3f>%.3f..%.3f" % (
            n, a["turned"], b["turned"], a["turned_av"], b["turned_av"], a["p05"], b["p05"], a["p5"], b["p5"],
            min(a["vol"].values()), max(a["vol"].values()), min(b["vol"].values()), max(b["vol"].values())))
    return out


# ------------------------------------------------------------------ solving
SIDES = (("l", 1), ("r", -1))
# name -> (bone, axis, test pose or flex angle it is solved in, centre bone, mask radii, degrees at which it starts)
JOINTS = {
    "shoulder_side": ("upperarm", "Z", "armsup", "upperarm", (0.16, 0.24), 0),
    "shoulder_fwd": ("upperarm", "X", "armfwd90", "upperarm", (0.13, 0.20), 0),
    "elbow": ("lowerarm", "X", 90, "lowerarm", (0.07, 0.12), 20),
    "hip": ("thigh", "X", 90, "thigh", (0.12, 0.20), 0),
    "knee": ("calf", "X", 90, "calf", (0.08, 0.14), 30),
    "fist": ("middle_02", "X", "fist", "middle_01", (0.09, 0.13), 0),
}


def smooth01(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


class Skin:
    """The full subdivided skin with AV_Rig weights, posed by Blender's own armature (and Corrective Smooth)."""

    def __init__(self, L):
        self.L = L
        me = bpy.data.meshes.new("COR_skin")
        me.from_pydata([tuple(p) for p in L.sub], [], L.sfaces)
        self.o = bpy.data.objects.new("COR_skin", me)
        bpy.context.scene.collection.objects.link(self.o)
        for j, n in enumerate(L.ORDER):
            ix = np.nonzero(L.W[:, j] > 0)[0]
            if len(ix):
                g = self.o.vertex_groups.new(name=n)
                for i in ix:
                    g.add([int(i)], float(L.W[i, j]), "REPLACE")
        self.arm = self.o.modifiers.new("Arm", "ARMATURE")
        self.arm.object = L.av
        self.cs = self.o.modifiers.new("Smooth", "CORRECTIVE_SMOOTH")
        self.cs.rest_source, self.cs.smooth_type = "ORCO", "SIMPLE"
        n = len(L.sub)
        self.nb = [set() for _ in range(n)]
        for f in L.sfaces:
            for a, b in zip(f, f[1:] + f[:1]):
                self.nb[a].add(b); self.nb[b].add(a)
        self.ea = np.array([(a, b) for a in range(n) for b in self.nb[a]])
        self.deg = np.maximum(np.bincount(self.ea[:, 0], minlength=n), 1)

    def evaluate(self, volume, smooth):
        self.arm.use_deform_preserve_volume = volume
        self.cs.show_viewport = smooth > 0
        self.cs.iterations, self.cs.factor = max(smooth, 1), 0.5
        dg = bpy.context.evaluated_depsgraph_get()
        me = self.o.evaluated_get(dg).data
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        return co.reshape(-1, 3).astype(float)

    def average(self, x):
        out = np.zeros_like(x)
        np.add.at(out, self.ea[:, 0], x[self.ea[:, 1]])
        return out / self.deg.reshape((-1,) + (1,) * (x.ndim - 1))

    def vertex_normals(self, co):
        L = self.L
        fn = L.normals(co)
        out = np.zeros_like(co)
        np.add.at(out, L.FLAT, np.repeat(fn, L.NF, axis=0))
        return out / np.maximum(np.linalg.norm(out, axis=1), 1e-12)[:, None]


def mask_of(L, joint, s, sign):
    """0..1 per skin vertex: where this key may move."""
    centre, (r0, r1) = JOINTS[joint][3:5]
    j = np.array(L.rg.H[centre + "_" + s])
    p = L.sub
    m = 1 - smooth01(r0, r1, np.linalg.norm(p - j, axis=1))
    own = L.W[:, [i for i, n in enumerate(L.ORDER) if n.endswith("_" + s)]].sum(1)
    if joint.startswith("shoulder"):
        m *= smooth01(0.02, 0.06, p[:, 0] * sign) * (1 - smooth01(1.530, 1.552, p[:, 2]))
    elif joint == "hip":
        m *= smooth01(-0.004, 0.030, p[:, 0] * sign)
    elif joint == "fist":
        hand = [i for i, n in enumerate(L.ORDER) if n.endswith("_" + s) and n.split("_")[0] in ("hand",) + L.RIG.FINGERS]
        m *= smooth01(0.3, 0.8, L.W[:, hand].sum(1))
    else:
        m *= smooth01(0.3, 0.8, own)
    return m


def score(L, posed, Mv, moved, vol_key):
    """Lower is better: turned faces near the joint, volume error beyond 2%, squash, and how far it strays."""
    bad = L.folded(posed, Mv)
    turned = int((moved[L.FLAT][L.FSTART][bad] > 0.01).sum())
    v = abs(L.volume(posed, L.VOL[vol_key]) / L.V0[vol_key] - 1) if vol_key else 0.0
    ratio = np.linalg.norm(posed[L.edges[:, 0]] - posed[L.edges[:, 1]], axis=1) / L.L0
    near = moved[L.edges].max(1) > 0.01
    p5 = float(np.percentile(ratio[near], 0.5))
    return 10 * turned + 100 * max(0.0, v - 0.02) + 20 * max(0.0, 0.55 - p5), turned, v, p5


def polish(L, K, posed, Mv, m, vol_key, rounds=250):
    """What the ready methods leave, sculpted by rule: relax around any turned face, push the joint band out along
    its normals while it has lost volume."""
    p = posed.copy()
    band = None
    if vol_key:
        ids = np.unique(L.VOL[vol_key][0])
        band = np.zeros(len(p)); band[ids] = 1
        for _ in range(6):
            band = K.average(band)
        band *= m
    for _ in range(rounds):
        bad = L.folded(p, Mv)
        bad = [f for f in bad if max(m[v] for v in L.sfaces[f]) > 0.05]
        vol = L.volume(p, L.VOL[vol_key]) / L.V0[vol_key] if vol_key else 1.0
        if not bad and abs(vol - 1) <= 0.025:
            break
        if bad:
            hot = np.zeros(len(p))
            for f in bad:
                hot[L.sfaces[f]] = 1
            hot = np.maximum(hot, (K.average(hot) > 0) * 0.6)
            hot = np.maximum(hot, (K.average(hot) > 0) * 0.3)
            p += 0.6 * (hot * (m > 0.02))[:, None] * (K.average(p) - p)
        if abs(vol - 1) > 0.025:
            p += (band * np.clip(1 - vol, -0.3, 0.3) * 0.006)[:, None] * K.vertex_normals(p)
    return p


def knuckles(L, K, p, m, s):
    """The fist by hand: plain skinning rounds the knuckles off, so each of the four stands out again. The bump sits on
    the posed joint, away from both the wrist and the second joint."""
    head = lambda n: np.array(L.av.pose.bones[n].head)
    normal = K.vertex_normals(p)
    out = p.copy()
    for f, height in (("index", 0.0040), ("middle", 0.0042), ("ring", 0.0038), ("pinky", 0.0030)):
        k = head("%s_01_%s" % (f, s))
        u = 2 * k - head("hand_" + s) - head("%s_02_%s" % (f, s))
        u /= np.linalg.norm(u)
        tip = k + 0.009 * u                              # the skin over the joint
        d = np.linalg.norm(p - tip, axis=1)
        w = np.exp(-0.5 * (d / 0.0065) ** 2) * np.clip(normal @ u, 0, 1) * (m > 0.3)
        out += height * w[:, None] * u
    return out


def fair_shoulder(L, K, p, m, sign):
    """Arm up, the clavicle crumples the skin over the shoulder beside the neck without turning any face: iron it
    (Taubin passes, which do not shrink)."""
    x, z = L.sub[:, 0] * sign, L.sub[:, 2]
    w = (smooth01(0.030, 0.055, x) * (1 - smooth01(0.19, 0.23, x)) * smooth01(1.41, 1.45, z) * (1 - smooth01(1.540, 1.560, z)) * (m > 0.001))[:, None]
    p = p.copy()
    for _ in range(60):
        p += 0.63 * w * (K.average(p) - p)
        p -= 0.60 * w * (K.average(p) - p)
    return p


def iron_both_shoulders(L, K, deltas, poses):
    """One more pass with both arms up, where the two keys meet the neck: each side takes its half."""
    Mv = L.blend(L.matrices(poses["armsup"]))
    posed = L.apply_m(Mv, L.sub + deltas["cor_shoulder_side_l"] + deltas["cor_shoulder_side_r"])
    R3 = Mv[:, :, :3]
    ok = np.linalg.det(R3) > 0.15
    for s, sign in SIDES:
        change = fair_shoulder(L, K, posed, np.ones(len(L.sub)), sign) - posed
        d = np.zeros_like(posed)
        d[ok] = np.linalg.solve(R3[ok], change[ok][..., None])[..., 0]
        d[np.linalg.norm(d, axis=1) < 5e-5] = 0
        deltas["cor_shoulder_side_" + s] = deltas["cor_shoulder_side_" + s] + d


def solve(L, K, joint, s, sign, poses, log):
    bone, axis, pose_name, _, _, start = JOINTS[joint]
    if isinstance(pose_name, str):
        q = {n: v for n, v in poses[pose_name].items() if n.endswith("_" + s)}
        full = angle(q[bone + "_" + s], axis)
    else:                                               # a hinge: a pure flexion of the one bone
        full = float(pose_name)
        q = {bone + "_" + s: Quaternion((1, 0, 0), math.radians(full))}
    vol_key = "%s_%s" % (joint, s) if joint in ("elbow", "knee") else None
    T = L.matrices(q)
    Mv = L.blend(T)
    plain = L.apply_m(Mv, L.sub)
    m = mask_of(L, joint, s, sign)
    tries = {}
    for name, (volume, smooth) in {"linear": (False, 0), "volume": (True, 0), "smooth": (False, 12), "volume+smooth": (True, 12),
                                   "volume+smooth40": (True, 40)}.items():
        L.set_pose(q)
        p = plain + m[:, None] * (K.evaluate(volume, smooth) - plain)
        tries[name] = (p, score(L, p, Mv, m, vol_key))
    log.append("%s_%s candidates (score, turned, volume error, squash): %s" % (
        joint, s, {n: tuple(round(float(x), 3) for x in v[1]) for n, v in tries.items()}))
    order = sorted(tries, key=lambda n: tries[n][1][0])[:3]
    done = {}
    for name in order:
        p = polish(L, K, tries[name][0], Mv, m, vol_key)
        done[name] = (p, score(L, p, Mv, m, vol_key))
    best = min(done, key=lambda n: (done[n][1][0], np.abs(done[n][0] - tries[n][0]).max()))
    if joint == "shoulder_side":
        done[best] = (fair_shoulder(L, K, done[best][0], m, sign), done[best][1])
    if joint == "fist":
        L.set_pose(q)
        done[best] = (knuckles(L, K, done[best][0], m, s), done[best][1])
    R3 = Mv[:, :, :3]
    ok = np.linalg.det(R3) > 0.15
    inside = (m > 0.001)[:, None]

    def rest_delta(posed):
        d = np.zeros_like(L.sub)
        d[ok] = np.linalg.solve(R3[ok], (posed - plain)[ok][..., None])[..., 0]
        d *= np.minimum(1.0, 0.05 / np.maximum(np.linalg.norm(d, axis=1), 1e-9))[:, None]
        return d * inside

    delta = rest_delta(done[best][0])
    for _ in range(2):                                  # take the grain out, inside the mask only
        delta += (0.5 * smooth01(0.0, 0.1, m))[:, None] * (K.average(delta) - delta)
    for _ in range(4):                                  # smoothing can turn a face again: sculpt it out once more
        posed = L.apply_m(Mv, L.sub + delta)
        if not [f for f in L.folded(posed, Mv) if max(m[v] for v in L.sfaces[f]) > 0.05]:
            break
        delta = rest_delta(polish(L, K, posed, Mv, m, vol_key))
    delta[np.linalg.norm(delta, axis=1) < 5e-5] = 0
    left = [f for f in L.folded(L.apply_m(Mv, L.sub + delta), Mv) if max(m[v] for v in L.sfaces[f]) > 0.05]
    log.append("%s_%s turned faces left in the key pose: %d" % (joint, s, len(left)))
    log.append("%s_%s uses %s: score %s, %d vertices, max %.1f mm" % (
        joint, s, best, tuple(round(float(x), 3) for x in done[best][1]), int(np.any(delta, axis=1).sum()),
        1000 * np.linalg.norm(delta, axis=1).max()))
    return delta, {"bone": bone + "_" + s, "axis": axis, "start": start, "full": round(full, 1)}


def build():
    L = lab()
    K = Skin(L)
    poses = L.all_poses()
    log, deltas, keys = [], {}, {}
    for joint in JOINTS:
        for s, sign in SIDES:
            name = "cor_%s_%s" % (joint, s)
            deltas[name], keys[name] = solve(L, K, joint, s, sign, poses, log)
            print(log[-3]); print(log[-2]); print(log[-1], flush=True)
    iron_both_shoulders(L, K, deltas, poses)
    moved = np.zeros(len(L.sub), bool)
    for d in deltas.values():
        moved |= np.any(d != 0, axis=1)
    patch = [f for f in L.sfaces if any(moved[v] for v in f)]
    ids = np.unique(np.concatenate(patch))
    new = np.full(len(L.sub), -1); new[ids] = np.arange(len(ids))
    np.savez_compressed(
        DATA, co=L.sub[ids].astype(np.float32), face_ids=np.concatenate([new[f] for f in patch]).astype(np.int32),
        face_size=np.array([len(f) for f in patch], np.int8), rig_hash=np.array(L.av["av_skeleton_hash"]),
        **{"delta_" + n: d[ids].astype(np.float32) for n, d in deltas.items()})
    with open(TABLE, "w") as f:
        json.dump(keys, f, indent=1)
        f.write("\n")
    print("DATA", len(ids), "vertices", len(patch), "faces", os.path.getsize(DATA), "bytes")


if __name__ == "__main__":
    if "--build" in sys.argv:
        build()
    if "--check" in sys.argv:
        check()
