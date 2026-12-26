"""Clay head and body of the avatar, built on the MPFB base mesh.

Rebuild:  avatar/scripts/blender.sh --python avatar/scripts/body.py
Options:  -- --views face_front,face_34 (subset) | --no-render | --expr (face target smoke test)

Outputs avatar/work/body/{body.blend, body_maps.npz, renders/*.png}.
`stylize()` is a pure warp of full base-mesh coordinates, so a face target delta d is
transferred exactly with stylize(base + d) - stylize(base) (see `styled_delta`).
"""
import bpy, bmesh, sys, os, glob, gzip, json, math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
OUT = os.path.join(ROOT, "avatar/work/body")
MOLE_SIDE = 1          # +1 = character's left (image right in sheet 7); flip if the photo was mirrored
HEIGHT = 1.80
N_BODY = 13380         # base-mesh vertices [0, N_BODY) are the body; the rest are helpers/joints

MACROS = dict(gender=1.0, age=0.5, muscle=0.92, weight=0.55, proportions=0.95, height=0.6)
RACE = dict(asian=0.05, caucasian=0.9, african=0.05)

# MPFB detail targets: "folder/name" (l-/r- pairs are expanded from "*-name")
TARGETS = {
    "head/head-rectangular": 0.2, "head/head-oval": 0.45, "head/head-invertedtriangular": 0.2,
    "chin/chin-width-incr": 0.35, "chin/chin-height-incr": 0.35, "chin/chin-bones-incr": 0.45,
    "chin/chin-prominent-incr": 0.2,
    "nose/nose-point-width-incr": 0.35,
    "nose/nose-hump-decr": 0.2, "nose/nose-flaring-decr": 0.2,
    "mouth/mouth-lowerlip-volume-incr": 0.8, "mouth/mouth-upperlip-volume-incr": 0.35,
    "mouth/mouth-scale-horiz-incr": 0.35, "mouth/mouth-angles-up": 0.25,
    "eyebrows/eyebrows-trans-down": 0.4,
    "eyes/*-eye-height2-incr": 0.45, "eyes/*-eye-bag-decr": 0.6, "eyes/*-eye-scale-incr": 0.5,
    "cheek/*-cheek-volume-incr": 0.35, "cheek/*-cheek-bones-incr": 0.15, "ears/*-ear-shape-round": 0.6,
    "ears/*-ear-scale-incr": 0.25, "ears/*-ear-wing-incr": 0.35,
    "neck/measure-neck-height-incr": 0.45, "neck/measure-neck-circ-incr": 0.35,
    "torso/torso-vshape-incr": 0.6, "torso/measure-shoulder-dist-incr": 0.45,
    "torso/torso-muscle-pectoral-incr": 0.8,
    "torso/torso-muscle-dorsi-incr": 0.15,
    "hip/hip-scale-horiz-decr": 0.3,
    "arms/*-upperarm-shoulder-muscle-incr": 1.0, "arms/*-upperarm-muscle-incr": 1.0,
    "arms/*-lowerarm-muscle-incr": 0.9, "arms/measure-upperarm-circ-incr": 0.7,
}

S = dict(               # custom sculpt, metres in the pre-normalisation mesh
    head_scale=1.14, eye_scale=1.42, leg_stretch=1.035,
    jaw_out=0.0045, jaw_down=0.002, chin_wide=0.14, chin_flat=0.005, lip_full=0.0022, jaw_under=0.004, face_long=0.0, face_narrow=0.09, chin_drop=0.006,
    lid_drop=0.0006, brow_flat=0.0025, ear_out=0.003, neck_thick=0.03,
)


# ---------------------------------------------------------------- MPFB base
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


# ---------------------------------------------------------------- warp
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


def stylize(p, L):
    """Pure warp of full-mesh coordinates (N,3) before height normalisation."""
    q = p.copy()
    ez = L["eye_z"]
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    sx = np.sign(x)
    ax = np.abs(x)
    head = smooth(ez - 0.175, ez - 0.13, z)

    # squared, defined jaw: push the jaw angle out and down
    w = gauss(np.c_[ax, y, z], (0.055, -0.075, ez - 0.092), (0.026, 0.05, 0.026)) * head
    q[:, 0] += sx * S["jaw_out"] * w
    q[:, 2] -= S["jaw_down"] * w
    # wide, flat-fronted chin
    w = gauss(np.c_[ax, y, z], (0.0, -0.15, ez - 0.118), (0.045, 0.045, 0.022)) * head
    q[:, 0] *= 1 + S["chin_wide"] * w
    q[:, 1] -= S["chin_flat"] * gauss(np.c_[ax, y, z], (0.022, -0.15, ez - 0.115), (0.018, 0.04, 0.018)) * head
    # fuller lower lip
    q[:, 1] -= S["lip_full"] * gauss(np.c_[ax, y, z], (0.0, -0.168, ez - 0.081), (0.017, 0.016, 0.0055))
    # crisper jaw line: pull the soft tissue under the jaw upwards
    q[:, 2] += S["jaw_under"] * gauss(np.c_[ax, y, z], (0.022, -0.105, ez - 0.132), (0.035, 0.032, 0.014)) * head
    # long face: stretch below the eyes (neck follows rigidly)
    q[:, 2] -= S["face_long"] * np.clip(ez - 0.015 - z, 0, 0.11) * head * smooth(0.06, -0.02, y)
    # straighter, lower brow ridge
    q[:, 2] -= S["brow_flat"] * gauss(np.c_[ax, y, z], (0.05, -0.15, ez + 0.022), (0.025, 0.035, 0.010))
    # hooded upper lids
    q[:, 2] -= S["lid_drop"] * gauss(np.c_[ax, y, z], (abs(L["eye_l"][0]) + 0.004, -0.152, ez + 0.011),
                                     (0.016, 0.018, 0.006))
    # long oval-rectangular face: narrow the sides (eyes stay put), drop the chin
    w = smooth(ez - 0.15, ez - 0.105, z) * smooth(ez + 0.11, ez + 0.05, z)
    q[:, 0] -= sx * S["face_narrow"] * np.maximum(ax - 0.030, 0) * w
    w = smooth(ez - 0.080, ez - 0.115, z) * smooth(ez - 0.185, ez - 0.140, z) * smooth(-0.055, -0.115, y) * smooth(0.075, 0.035, ax)
    q[:, 2] -= S["chin_drop"] * w
    # ears stand out a little
    w = smooth(0.072, 0.092, ax) * gauss(np.c_[ax * 0, y, z], (0, -0.05, ez - 0.02), (1, 0.035, 0.045))
    q[:, 0] += sx * S["ear_out"] * w
    # solid neck
    w = gauss(np.c_[x * 0, y * 0, z], (0, 0, ez - 0.19), (1, 1, 0.045)) * smooth(0.11, 0.07, ax)
    q[:, 0] *= 1 + S["neck_thick"] * w

    # bigger eyes (lids, lashes and eye helpers move together)
    grow = np.zeros_like(q)        # summed from the same input so left/right stay symmetric
    for c in (L["eye_l"], L["eye_r"]):
        d = q - c
        w = smooth(0.064, 0.017, np.linalg.norm(d, axis=1)) * smooth(0.0, 0.017, np.sign(c[0]) * q[:, 0])
        grow += d * ((S["eye_scale"] - 1) * w)[:, None]
    q = q + grow

    # bigger head, pivot at the top of the neck
    pivot = np.array((0.0, -0.05, ez - 0.14))
    w = smooth(ez - 0.20, ez - 0.11, q[:, 2]) * smooth(0.16, 0.11, np.abs(q[:, 0]))
    q = pivot + (q - pivot) * (1 + (S["head_scale"] - 1) * w)[:, None]

    # longer legs: stretch below the hips, shift the rest up
    hip = 0.53 * L["top"]
    q[:, 2] = np.where(q[:, 2] < hip, q[:, 2] * S["leg_stretch"], q[:, 2] + hip * (S["leg_stretch"] - 1))
    return q


def smoothing_offset(co, faces, L):
    """Laplacian smoothing of the skin of the face (not lids, lips, nostrils, ears): removes creases."""
    edges = {(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1]) if a < N_BODY and b < N_BODY}
    e = np.array(sorted(edges))
    ez = L["eye_z"]
    x, y, z = np.abs(co[:, 0]), co[:, 1], co[:, 2] - ez
    w = smooth(-0.16, -0.13, z) * smooth(0.105, 0.075, z) * smooth(0.085, 0.068, x) * smooth(-0.06, -0.09, y)
    for c in (L["eye_l"], L["eye_r"]):
        w *= smooth(0.016, 0.027, np.linalg.norm(co - c, axis=1))
    w *= (0.3 + 0.7 * smooth(-0.102, -0.082, z + 0.25 * np.maximum(x - 0.03, 0)))  # light on jaw and chin
    w *= 1 - 0.75 * gauss(np.c_[x, y, z], (0, -0.172, -0.028), (0.016, 0.045, 0.030))
    w *= 1 - gauss(np.c_[x, y, z], (0, -0.165, -0.076), (0.034, 0.05, 0.018))
    w *= 1 - 0.85 * gauss(np.c_[x, y, z], (0, -0.175, -0.047), (0.022, 0.035, 0.012))
    # round off the pointed tip of the ears
    w = np.maximum(w, 0.45 * smooth(0.066, 0.075, x) * smooth(-0.005, 0.012, z) * smooth(0.075, 0.05, z))
    out = co.copy()
    deg = np.bincount(e.ravel(), minlength=len(co)).astype(float)
    for _ in range(14):
        acc = np.zeros_like(out)
        np.add.at(acc, e[:, 0], out[e[:, 1]])
        np.add.at(acc, e[:, 1], out[e[:, 0]])
        avg = np.where(deg[:, None] > 0, acc / np.maximum(deg, 1)[:, None], out)
        out += (avg - out) * (0.55 * w)[:, None]
    return out - co


def normaliser(styled):
    zmin, zmax = styled[:N_BODY, 2].min(), styled[:N_BODY, 2].max()
    k = HEIGHT / (zmax - zmin)
    return k, np.array((0.0, 0.0, zmin))


def styled_delta(base, delta, L, k):
    """Face-target delta (full mesh, base units) -> delta in final avatar space."""
    return (stylize(base + delta, L) - stylize(base, L)) * k


# ---------------------------------------------------------------- objects
def srgb(hex_):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(lin(int(hex_[i:i + 2], 16)) for i in (0, 2, 4)) + (1.0,)


PALETTE = {"AVM_Skin": ("E0A07C", 0.55), "AVM_Hair": ("32231B", 0.55),
           "AVM_Tank": ("171717", 0.8), "AVM_Denim": ("2F4E82", 0.8), "AVM_ShoeDark": ("1C1D1F", 0.6),
           "AVM_EyeWhite": ("EDE8E4", 0.3), "AVM_Iris": ("4A2A17", 0.25), "AVM_Pupil": ("0C0806", 0.2),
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


# ---------------------------------------------------------------- eyes, brows, mole, lips
def make_eye(name, centre, radius):
    seg, rings = 24, 16
    cuts = [0, 6, 11, 17, 23, 29, 34]  # fine rings around pupil/iris, degrees from the -Y pole
    angles = cuts + list(np.linspace(34, 180, rings - 6)[1:])
    verts = [centre + np.array((0, -radius * 1.0, 0))]
    for a in angles[1:-1]:
        a = math.radians(a)
        for s in range(seg):
            t = 2 * math.pi * s / seg
            verts.append(centre + radius * np.array((math.sin(a) * math.cos(t), -math.cos(a), math.sin(a) * math.sin(t))))
    verts.append(centre + np.array((0, radius, 0)))
    faces, fm = [], []
    def band(i):
        a = angles[i + 1]
        return 2 if a <= 12 else 1 if a <= 30 else 0
    ring = lambda i, s: 1 + i * seg + s % seg
    for s in range(seg):
        faces.append([0, ring(0, s), ring(0, s + 1)]); fm.append(2)
    for i in range(len(angles) - 3):
        for s in range(seg):
            faces.append([ring(i, s), ring(i + 1, s), ring(i + 1, s + 1), ring(i, s + 1)]); fm.append(band(i + 1))
    last = len(angles) - 3
    for s in range(seg):
        faces.append([ring(last, s), len(verts) - 1, ring(last, s + 1)]); fm.append(0)
    o = new_obj(name, verts, faces, ["AVM_EyeWhite", "AVM_Iris", "AVM_Pupil"], fm)
    return o


def catmull(pts, n):
    pts = [np.array(p, float) for p in pts]
    pts = [2 * pts[0] - pts[1]] + pts + [2 * pts[-1] - pts[-2]]
    out = []
    segs = len(pts) - 3
    for k in range(n):
        u = k / (n - 1) * segs
        i = min(int(u), segs - 1)
        t = u - i
        p0, p1, p2, p3 = pts[i:i + 4]
        out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                          + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    return out


def make_brows(body_bvh, eye_l, k):
    ex, ez = eye_l[0], eye_l[2]
    # (dx from eye centre, dz above eye, half-height) inner -> outer: thick, low, almost straight
    spec = [(-0.0235, 0.0180, 0.0012), (-0.020, 0.0185, 0.0040), (-0.011, 0.0196, 0.0056), (0.004, 0.0200, 0.0053),
            (0.019, 0.0207, 0.0040), (0.031, 0.0180, 0.0009)]
    verts, faces = [], []
    n = 18
    for side in (1, -1):
        base = len(verts)
        path = catmull([(a, b, c) for a, b, c in spec], n)
        for dx, dz, hh in path:
            hh = max(hh, 0.0006) * k
            x = side * (ex + dx * k)
            for t, lift in ((-1, 0.0008), (-0.45, 0.0034), (0.45, 0.0034), (1, 0.0008)):
                p, nrm = front_hit(body_bvh, x, ez + dz * k + t * hh)
                verts.append(p + nrm * lift)
        for i in range(n - 1):
            for j in range(3):
                a = base + i * 4 + j
                f = [a, a + 4, a + 5, a + 1]
                faces.append(f if side > 0 else f[::-1])
    o = new_obj("AV_Brows", verts, faces, ["AVM_Hair"])
    o.data.flip_normals() if sum(p.normal.y for p in o.data.polygons) > 0 else None
    return o


def make_mole(body_bvh, base, final, L):
    target = np.array((MOLE_SIDE * 0.047, -0.135, L["eye_z"] - 0.082))
    i = int(np.argmin(np.linalg.norm(base[:N_BODY] - target, axis=1)))
    loc, nrm, _, _ = body_bvh.find_nearest(Vector(final[i]))
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.0026)
    rot = Vector((0, 0, 1)).rotation_difference(nrm)
    for v in bm.verts:
        v.co = rot @ Vector((v.co.x, v.co.y, v.co.z * 0.4)) + loc + nrm * 0.0003
    me = bpy.data.meshes.new("AV_Mole")
    bm.to_mesh(me); bm.free()
    me.materials.append(mat("AVM_Mole"))
    o = bpy.data.objects.new("AV_Mole", me)
    bpy.context.scene.collection.objects.link(o)
    return o




# ---------------------------------------------------------------- hair
def make_hair(body_bvh, L):
    ez, k = L["eye_z"], L["k"]
    C = Vector((0, -0.052 * k, ez + 0.012 * k))
    # hairline height (relative to eye) by azimuth from the front, degrees
    az_k = [0, 25, 45, 62, 76, 86, 100, 112, 126, 150, 180]
    hl_k = [0.068, 0.067, 0.058, 0.036, 0.000, 0.028, 0.031, 0.008, -0.038, -0.062, -0.068]

    def ray(az, el):
        d = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
        hit = body_bvh.ray_cast(C + d * 0.3, -d)
        return hit[0], d

    NA, NE = 96, 16
    verts, faces = [], []
    for i in range(NA):
        az = 2 * math.pi * i / NA
        a = math.degrees(az)
        aa = a if a <= 180 else 360 - a
        zmin = ez + float(np.interp(aa, az_k, hl_k)) * k
        lo, hi = math.radians(-60), math.radians(85)
        for _ in range(24):
            mid = (lo + hi) / 2
            p, _d = ray(az, mid)
            if p.z < zmin: lo = mid
            else: hi = mid
        for j in range(NE):
            t = j / NE
            el = hi + (math.radians(90) - hi) * t
            p, d = ray(az, el)
            front = max(0.0, math.cos(az))
            side = abs(math.sin(az))
            top = smooth(ez + 0.05, ez + 0.11, np.array(p.z)).item()
            th = 0.009 + 0.015 * top + 0.010 * top * front - 0.003 * side * (1 - top)
            th *= smooth(-0.05, 0.22, np.array(t)).item() * 0.9 + 0.1
            # swept texture: broad grooves running from the parting
            th *= 1 + 0.10 * math.sin(az * 11 + t * 7) * smooth(0.05, 0.3, np.array(t)).item()
            verts.append(p + d * th * k)
    p, d = ray(0, math.radians(90))
    verts.append(p + d * 0.027 * k)
    for i in range(NA):
        i2 = (i + 1) % NA
        for j in range(NE - 1):
            faces.append([i * NE + j, i2 * NE + j, i2 * NE + j + 1, i * NE + j + 1])
        faces.append([i * NE + NE - 1, i2 * NE + NE - 1, len(verts) - 1])

    # fringe: tapered locks swept from the parting (character's left) across the forehead
    locks = [  # list of (x, dz above eye, lift off skin, half width)
        [(0.034, 0.108, 0.020, 0.016), (0.012, 0.090, 0.024, 0.020), (-0.020, 0.064, 0.016, 0.015), (-0.048, 0.040, 0.009, 0.001)],
        [(0.030, 0.096, 0.020, 0.012), (0.000, 0.072, 0.021, 0.016), (-0.026, 0.050, 0.013, 0.010), (-0.038, 0.032, 0.008, 0.001)],
        [(0.040, 0.112, 0.018, 0.016), (-0.006, 0.100, 0.022, 0.022), (-0.042, 0.076, 0.016, 0.016), (-0.068, 0.044, 0.008, 0.001)],
        [(0.030, 0.098, 0.018, 0.012), (0.014, 0.075, 0.018, 0.012), (-0.002, 0.056, 0.012, 0.007), (-0.012, 0.037, 0.008, 0.0007)],
        [(0.026, 0.110, 0.018, 0.014), (0.048, 0.090, 0.018, 0.017), (0.063, 0.066, 0.012, 0.012), (0.068, 0.038, 0.008, 0.001)],
        [(0.022, 0.118, 0.016, 0.016), (-0.026, 0.114, 0.020, 0.022), (-0.060, 0.092, 0.014, 0.017), (-0.074, 0.052, 0.008, 0.001)],
        [(0.030, 0.104, 0.018, 0.012), (0.040, 0.078, 0.017, 0.012), (0.046, 0.060, 0.012, 0.007), (0.052, 0.042, 0.008, 0.0008)],
    ]
    n, m = 16, 8
    for lock in locks:
        path = catmull(lock, n)
        pts, nrms = [], []
        for x, dz, lift, w in path:
            q = Vector((x * k, -0.3, ez + dz * k))
            hit = body_bvh.ray_cast(q, Vector((0, 1, 0)))
            if hit[0] is None:
                loc, nrm, _, _ = body_bvh.find_nearest(Vector((x * k, -0.1 * k, ez + dz * k)))
            else:
                loc, nrm = hit[0], hit[1]
            pts.append(loc + nrm * lift * k); nrms.append(nrm)
        base = len(verts)
        for i, (p, nrm) in enumerate(zip(pts, nrms)):
            t = (pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized()
            side = t.cross(nrm).normalized()
            up = side.cross(t).normalized()
            w = max(path[i][3], 0.0006) * k
            for j in range(m):
                a = 2 * math.pi * j / m
                verts.append(p + side * math.cos(a) * w + up * math.sin(a) * w * 0.34)
        for i in range(n - 1):
            for j in range(m):
                a, b = base + i * m + j, base + i * m + (j + 1) % m
                faces.append([a, b, b + m, a + m])
        faces.append([base + j for j in range(m)][::-1])
        faces.append([base + (n - 1) * m + j for j in range(m)])
    o = new_obj("AV_Hair_Placeholder", verts, faces, ["AVM_Hair"])
    recalc(o)
    return o


def recalc(o):
    bm = bmesh.new(); bm.from_mesh(o.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(o.data); bm.free()


# ---------------------------------------------------------------- placeholder clothes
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
    bm.to_mesh(o.data); bm.free()
    o.data.polygons.foreach_set("use_smooth", np.ones(len(o.data.polygons), dtype=bool))
    return o


def make_clothes(body, rig_co):
    """rig_co: final full-mesh coordinates, used for joint cubes."""
    co = coords(body)
    zc = lambda a, b: co[(co[:, 2] > a) & (co[:, 2] < b)]
    waist = 1.015
    sh_z = 1.50

    def arm_limit(z):           # |x| of the armhole edge, per height
        return float(np.interp(z, [0.9, 1.15, 1.30, 1.36, 1.45, 1.55], [0.235, 0.20, 0.182, 0.168, 0.155, 0.150]))

    def neck_z(x, y):           # neckline height: scoop in front, higher behind
        low = 1.465 if y < -0.02 else 1.515
        return low + (1.545 - low) * min(1.0, (abs(x) / 0.085)) ** 2.5

    def tank_keep(c):
        return waist - 0.05 < c.z < neck_z(c.x, c.y) and abs(c.x) < arm_limit(c.z)

    def tank_snap(v):
        if v.z < waist:
            v.z = waist - 0.035
        elif v.z > neck_z(v.x, v.y) - 0.035 and abs(v.x) < 0.095:
            v.z = neck_z(v.x, v.y)
        elif v.z > 1.2:
            v.x = math.copysign(arm_limit(v.z), v.x)

    shell("AV_Tank_Placeholder", body, "AVM_Tank", tank_keep, 0.012, tank_snap, relax=10, plain=lambda c: c.z < 1.44, floor=0.3)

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
        # iron out per-slice noise on the legs and soften the crotch
        soft = [v for v in bm.verts if (v.co.z < 0.66 and not v.is_boundary)
                or (abs(v.co.x) < 0.09 and 0.78 < v.co.z < 0.96)
                or (abs(v.co.x) < 0.14 and v.co.y > 0 and 0.80 < v.co.z < 1.0)]
        for _ in range(25):
            bmesh.ops.smooth_vert(bm, verts=soft, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)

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


# ---------------------------------------------------------------- build
def build():
    h = mpfb_base()
    base = symmetrize(coords(h))
    faces = [list(p.vertices) for p in h.data.polygons]
    L = landmarks(base)
    base = base + smoothing_offset(base, faces, L)     # creases removed before the warp
    styled = stylize(base, L)
    k, origin = normaliser(styled)
    final = (styled - origin) * k
    bpy.data.objects.remove(h)

    v, f, i_body = subset(final, faces, [(0, N_BODY - 1)])
    assert len(i_body) == N_BODY and i_body[-1] == N_BODY - 1
    body = new_obj("AV_Body", v, f, ["AVM_Skin"])
    v, f, i_teeth = subset(final, faces, [(14992, 15127)])
    new_obj("AV_Teeth", v, f, ["AVM_Teeth"])
    v, f, i_tongue = subset(final, faces, [(13380, 13605)])
    new_obj("AV_Tongue", v, f, ["AVM_Tongue"])

    el = final[14598:14670]
    centre = (el.min(0) + el.max(0)) / 2
    radius = (el[:, 0].max() - el[:, 0].min()) / 2 * 0.985
    eye_y = el[:, 1].min() + radius + 0.0022
    for side, name in ((1, "AV_Eye_L"), (-1, "AV_Eye_R")):
        make_eye(name, np.array((side * abs(centre[0]), eye_y, centre[2])), radius)

    bvh = bvh_of(body)
    Lf = dict(eye_z=centre[2], k=k)
    eye_c = np.array((abs(centre[0]), eye_y, centre[2]))
    make_brows(bvh, eye_c, k)
    make_mole(bvh, base, final, L)
    make_hair(bvh, Lf)
    lips(body)
    make_clothes(body, final)

    np.savez_compressed(os.path.join(OUT, "body_maps.npz"), base_full=base, styled_full=final,
                        AV_Body=i_body, AV_Teeth=i_teeth, AV_Tongue=i_tongue,
                        scale=k, origin=origin, params=json.dumps(dict(S=S, MACROS=MACROS, RACE=RACE, TARGETS=TARGETS)))
    return dict(base=base, L=L, k=k, eye=eye_c, final=final, faces=faces)


def lips(body):
    """Lip tint as a point colour attribute (mask taken from MPFB's lip targets), mixed into AVM_Skin."""
    # lip vertices = those moved by MPFB's own lip-volume targets
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    mask, wide, centre_z = np.zeros(N_BODY), np.zeros(N_BODY), []
    z = coords(body)[:, 2]
    for part in ("upperlip", "lowerlip"):
        path = os.path.join(LocationService.get_mpfb_data("targets"), "mouth/mouth-%s-volume-incr.target.gz" % part)
        mag = np.zeros(N_BODY)
        for line in gzip.open(path, "rt"):
            w = line.split()
            if len(w) == 4 and not line.startswith("#") and int(w[0]) < N_BODY:
                mag[int(w[0])] = np.linalg.norm([float(v) for v in w[1:]])
        mask = np.maximum(mask, smooth(0.20, 0.42, mag / mag.max()))
        wide = np.maximum(wide, smooth(0.03, 0.14, mag / mag.max()))
        centre_z.append(float((z * mag).sum() / mag.sum()))
    # carry the tint into the mouth corners along the slit only
    mask = np.maximum(mask, wide * smooth(0.0045, 0.002, np.abs(z - np.mean(centre_z))))
    skin, lip = np.array(srgb("E0A07C")), np.array(srgb("BC7664"))
    col = skin + (lip - skin) * mask[:, None]
    a = body.data.color_attributes.new("av_color", "FLOAT_COLOR", "POINT")
    a.data.foreach_set("color", col.astype(np.float32).ravel())
    nt = body.data.materials[0].node_tree
    n = nt.nodes.new("ShaderNodeVertexColor"); n.layer_name = "av_color"
    nt.links.new(n.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])


# ---------------------------------------------------------------- render
def setup_render():
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 48
    sc.view_settings.view_transform = "Standard"
    w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (0.075, 0.085, 0.11, 1)
    bg.inputs["Strength"].default_value = 1.0
    sc.render.film_transparent = False
    for name, rot, energy, angle in (("key", (50, 0, -40), 3.3, 20), ("fill", (70, 0, 55), 0.9, 60),
                                     ("rim", (55, 0, 165), 1.8, 20)):
        light = bpy.data.lights.new(name, "SUN")
        light.energy = energy
        light.angle = math.radians(angle)
        light.shadow_maximum_resolution = 0.0004
        o = bpy.data.objects.new(name, light)
        o.rotation_euler = [math.radians(a) for a in rot]
        sc.collection.objects.link(o)
    cam = bpy.data.cameras.new("cam")
    co = bpy.data.objects.new("cam", cam)
    sc.collection.objects.link(co)
    sc.camera = co
    return co


def shoot(cam, path, target, az, dist, lens=None, ortho=None, size=(1024, 1024)):
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = size
    a = math.radians(az)
    d = Vector((math.sin(a), -math.cos(a), 0))
    cam.location = Vector(target) + d * dist
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam.data.type = "ORTHO" if ortho else "PERSP"
    if ortho: cam.data.ortho_scale = ortho
    else: cam.data.lens = lens
    for o in sc.collection.objects:
        if o.type == "LIGHT":
            o.rotation_euler.z = math.radians({"key": -40, "fill": 55, "rim": 165}[o.name] + az * 0.8)
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


def clay():
    """Neutral grey materials except hair, brows and irises (render only, after saving)."""
    body = bpy.data.objects["AV_Body"]
    a = body.data.color_attributes["av_color"]
    c = np.empty(len(a.data) * 4, dtype=np.float32); a.data.foreach_get("color", c); c = c.reshape(-1, 4)
    skin, lip = np.array(srgb("E0A07C")), np.array(srgb("BC7664"))
    m_ = np.clip((skin[1] - c[:, 1]) / (skin[1] - lip[1]), 0, 1)
    g_ = 0.36 - 0.19 * m_
    a.data.foreach_set("color", np.c_[g_, g_, g_, np.ones(len(g_))].astype(np.float32).ravel())
    for m in bpy.data.materials:
        if m.name in ("AVM_Hair", "AVM_Iris", "AVM_Pupil", "AVM_Mole"):
            continue
        g = {"AVM_EyeWhite": 0.62, "AVM_Tank": 0.10, "AVM_Denim": 0.17, "AVM_ShoeDark": 0.08}.get(m.name, 0.36)
        b = m.node_tree.nodes["Principled BSDF"]
        if m.name != "AVM_Skin":
            b.inputs["Base Color"].default_value = (g, g, g, 1)
        b.inputs["Roughness"].default_value = 0.6


def views(eye):
    face = (0, eye[1] + 0.07, eye[2] - 0.012)
    body = (0, 0, 0.91)
    V = {}
    for n, az in (("face_front", 0), ("face_34", 35), ("face_profile", 90)):
        V[n] = dict(target=face, az=az, dist=1.25, lens=120)
    for n, az in (("body_front", 0), ("body_34", 35), ("body_profile", 90), ("body_back", 180)):
        V[n] = dict(target=body, az=az, dist=4, ortho=1.95)
    return V


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    os.makedirs(os.path.join(OUT, "renders"), exist_ok=True)
    R = build()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "body.blend"), compress=True)
    tris = {o.name: sum(len(p.vertices) - 2 for p in o.data.polygons)
            for o in bpy.data.objects if o.type == "MESH"}
    zs = [v.co.z for v in bpy.data.objects["AV_Body"].data.vertices]
    print("TRIS", json.dumps(tris), "total", sum(tris.values()))
    print("BODY z", round(min(zs), 4), round(max(zs), 4))
    if "--no-render" in argv:
        return
    clay()
    cam = setup_render()
    V = views(R["eye"])
    if "--expr" in argv:
        expression_test(R, cam, V)
        return
    want = argv[argv.index("--views") + 1].split(",") if "--views" in argv else list(V)
    for n in want:
        shoot(cam, os.path.join(OUT, "renders", n + ".png"), **V[n])


def expression_test(R, cam, V):
    """Apply face-unit targets through the warp on the unsaved scene to see that they still work."""
    base, L, k = R["base"], R["L"], R["k"]
    maps = np.load(os.path.join(OUT, "body_maps.npz"))
    parts = [(bpy.data.objects[n], maps[n]) for n in ("AV_Body", "AV_Teeth", "AV_Tongue")]
    rest = {o.name: coords(o) for o, _ in parts}
    for label, names in (("blink", ["eyeBlinkLeft", "eyeBlinkRight"]), ("jaw", ["jawOpen"]), ("viseme", ["viseme_O"])):
        delta = np.zeros_like(base)
        for n in names:
            path = glob.glob(os.path.join(OUT, "packs/*/targets/*/%s.target" % n))[0]
            for line in open(path):
                p = line.split()
                if len(p) == 4 and not line.startswith("#"):
                    # .target offsets are in MakeHuman units with Y up
                    delta[int(p[0])] += (float(p[1]) * 0.1, -float(p[3]) * 0.1, float(p[2]) * 0.1)
        full = styled_delta(base, delta, L, k)
        for o, idx in parts:
            o.data.vertices.foreach_set("co", (rest[o.name] + full[idx]).astype(np.float32).ravel())
            o.data.update()
        shoot(cam, os.path.join(OUT, "renders", "expr_%s.png" % label), **V["face_front"])


if __name__ == "__main__":
    main()
