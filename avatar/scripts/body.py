"""Clay head and body of the avatar, built on the MPFB base mesh.

Rebuild:  avatar/scripts/blender.sh --python avatar/scripts/body.py
Options:  -- --views face_front,face_34 (subset) | --no-render | --expr (face target smoke test)

Outputs avatar/work/body/{body.blend, body_maps.npz, renders/*.png}.
`stylize()` is a pure warp of full base-mesh coordinates, so a face target delta d is
transferred exactly with stylize(base + d) - stylize(base) (see `styled_delta`).
"""
import bpy, bmesh, sys, os, glob, gzip, heapq, json, math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
sys.path.insert(0, os.path.join(ROOT, "avatar/scripts"))
import studio
DATA = os.path.join(ROOT, "avatar/work/body")      # target packs and the other inputs
OUT = DATA
# Variant C (the user's choice, stylized like sheet 7) is the default; A is the judge-4 face it is warped from.
VARIANTS = {"A": dict(EYE_SCALE=1.0, LID_OPEN=0.0, JAW_IN=0.0, HEAD_UP=1.0, BROW_FULL=1.0, CHARM=0.0, SUBDIV=False),
            "C": dict(EYE_SCALE=1.165, LID_OPEN=0.0006, JAW_IN=0.0068, HEAD_UP=1.035, BROW_FULL=1.27, CHARM=1.0, SUBDIV=True)}
VARIANT = "C"
V_ = dict(VARIANTS["C"])
MOLE_SIDE = 1          # +1 = character's left (image right in sheet 7); flip if the photo was mirrored
HEIGHT = 1.80
CORNER_LIFT, LID_LIFT = 0.0022, 0.0004      # a touch of warmth: mouth corners and lower lids (see MOUTH_CORNER_DROP)
CORNER_RELAX = 3
# ---- face measurements (metres at 1.80 m). Retune here; the build prints what it got.
GONION = (0.064, -0.058, 1.593)     # jaw corner below the ear: |x|, y, z (top of the rounded corner)
BIZYGOMATIC = 0.1545                # cheek width just in front of the ear (0.1545 = unchanged cheeks)
# the three thirds: hairline - brow - nose base - chin bottom (heights)
HAIRLINE_Z = 1.742                  # saved on the scene as "av_hairline_z" for the hair module
BROW_CENTRE_Z = 1.6935              # brow CENTRE line, inner and middle (lower edge 1.6885); the tail follows
NOSE_Z = 1.631                      # reference only (the nose is not moved): used for the printed thirds
CHIN_Z = 1.5547
JAW_HOLD_Z = 1.583                  # the jaw keeps nearly full width down to here, then tapers
CHIN_OUT = 0.0036                   # forward projection of the chin
RAMUS_DEG = 60.0                    # ear lobe to corner, from horizontal, down and forward
LOBE_Z, LOBE_Y = 1.620, -0.050      # ear lobe bottom (lower half of the ear is stretched down to it)
EYE_DROP, BROW_DROP = 0.002, 0.005
# ---- eyes and brows (judge-depth). The person may still measure the first two.
PUPIL_DIST = 0.0618                 # between the eyeball centres (was 0.0648); eyeball, lids and lashes move together
BROW_EYE_GAP = 0.0084               # lower brow edge to upper lid edge as measured on his left; BROW_THICK shifts it too
BROW_THICK = 0.0078                 # visible thickness; the top edge stays where it was
BROW_INNER_RELAX = 0.0007           # inner ends a touch up: less stern
EYE_DEPTH = 0.0010                  # eyeball and lids back (uncertain)
BRIDGE_FILL = 0.0015                # fills the hollow of the nose bridge (uncertain)
NOSTRIL_X = 0.0075                  # nostril centres (were 0.0095)
CREASE_ABOVE = 0.0025               # upper lid crease above the lid edge (groove and paint)
WING_OUT, WING_CREASE, WING_TUCK = 0.0023, 0.0017, 0.0009   # nose wings (judge-4 item 5)
TIP_ROUND, BRIDGE_STRAIGHT = 0.0005, 0.0017
UNDER_EYE = 0.0013         # fills half the groove under the eye
EAR_TURN, LOBE_ROUND = 6.0, 6
NECK_SLIM, JAW_STEP = 0.045, 0.0032
SSS_WEIGHT, SSS_SCALE = 0.18, 0.004   # soft warmth; 4 mm scatter
JAW_ROUND = 2                       # relaxation passes that round the jaw corner
# a little life: one-sided smile (his left) and a slightly higher brow (his right)
SMILE_ASYM, BROW_ASYM = 0.0007, 0.0007
NASION_DEPTH = 0.0017               # clear nasion
COLUMELLA_DROP = 0.0016             # under-tip down: nasolabial angle towards 100 degrees
COLUMELLA_BACK = 0.0012             # and its base back, so the underside of the nose lies flatter
LIP_Z = (1.6164, 1.5988)            # painted lip border at the middle: top of upper, bottom of lower
SMILE_LIFT = np.zeros(13380)
EYE_X0 = 0.0324                     # eyeball centre the lids were shaped around
EYE_XC = PUPIL_DIST / 2
EYE_Y = -0.1326 + EYE_DEPTH
# |x| before -> after: the inner corner stays, the middle of the eye moves by the full shift
EYE_REMAP = ([0, 0.0155, 0.0325, 0.0477, 0.062, 1], [0, 0.0155, 0.0325 - (EYE_X0 - EYE_XC), 0.0475, 0.062, 1])
EYE_OUTER_IN = 0.0015               # outer eye corners towards the nose, per eye
MOUTH_CORNER_DROP = 0.0004
CHEEK_SMILE = 0.0009                # apple of the cheek forward: keeps a faint friendly look
NOSE_WING_OUT = 0.0008              # per side
NOSE_TIP_OUT = 0.0                  # 0.003 tried (joint solve): profile better, photo-matched views no different
EYE_OUTER_X = 0.0490 - EYE_OUTER_IN
MOLE_AT, MOLE_VERT = (0.0416, 1.594), 11837     # |x|, z on the final skin; cage vertex that carries its motion
N_BODY = 13380         # base-mesh vertices [0, N_BODY) are the body; the rest are helpers/joints

MACROS = dict(gender=1.0, age=0.5, muscle=0.92, weight=0.55, proportions=0.95, height=0.6)
RACE = dict(asian=0.05, caucasian=0.9, african=0.05)

# MPFB detail targets: "folder/name" (l-/r- pairs are expanded from "*-name")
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

S = dict(               # custom sculpt, metres in the pre-normalisation mesh
    head_scale=1.14, eye_scale=1.42, leg_stretch=1.035,
    jaw_out=0.0045, jaw_down=0.002, chin_wide=0.14, chin_flat=0.005, lip_full=0.0022, jaw_under=0.0055, face_long=0.0, face_narrow=0.09, chin_drop=0.006,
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


# Judge pass, in final space before the 0.95 head scale. Landmarks of the v1 shape (metres):
EYE_X, EYE_Z = 0.0318, 1.6767          # eye helper centre
Z_MOUTH, Z_LL, Z_CHIN = 1.598, 1.585, 1.537
HEAD_SCALE, NECK_Z = 0.95, 1.505       # final head scale and its pivot; body below is stretched back to HEIGHT
HEAD_DROP = (1.80 - NECK_Z) * (1 - HEAD_SCALE)


def sculpt(p):
    """Pure spatial warp of final-space coordinates (proportions of face, neck, shoulders, waist)."""
    q = p.copy()
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    P = np.c_[ax, y, z]

    def g(c, r):
        return gauss(P, c, r)

    def both_sides(d):                  # d > 0 pushes away from the midline
        q[:, 0] += sx * d

    def scale_x(f, w):
        q[:, 0] += x * (f - 1) * w

    # fuller, rounded cranium above the temples
    scale_x(1.10, smooth(1.675, 1.725, z) * smooth(0.12, 0.10, ax))
    # shorter lower face: chin up 8 mm
    w = smooth(Z_LL, Z_LL - 0.034, z) * smooth(1.478, 1.530, z) * smooth(-0.075, -0.135, y) * smooth(0.075, 0.035, ax)
    q[:, 2] += 0.008 * w
    q[:, 2] += 0.0035 * g((0.050, -0.10, 1.550), (0.020, 0.035, 0.018))
    # narrower, rounder chin; slightly slimmer jaw
    scale_x(0.88, g((0, -0.150, 1.548), (0.055, 0.060, 0.022)))
    w = g((0.030, -0.158, 1.546), (0.012, 0.022, 0.012))
    q[:, 1] += 0.0045 * w
    both_sides(-0.0025 * w)
    scale_x(0.950, g((0, -0.12, Z_MOUTH - 0.012), (0.20, 0.09, 0.030)) * smooth(0.11, 0.085, ax))

    # eyes: outer corner in, relaxed upper lid
    both_sides(-0.0022 * g((0.052, -0.138, EYE_Z), (0.009, 0.022, 0.011)))
    q[:, 2] -= 0.0036 * g((EYE_X + 0.001, -0.158, EYE_Z + 0.0090), (0.015, 0.018, 0.0052))

    # nose: wider wings and bridge, shorter rounder tip
    scale_x(1.16, g((0, -0.170, 1.634), (0.022, 0.016, 0.011)))
    both_sides(0.0016 * smooth(0.0, 0.007, ax) * g((0.008, -0.168, 1.662), (0.010, 0.022, 0.022)))
    w = g((0, -0.185, 1.633), (0.012, 0.013, 0.010))
    q[:, 2] += 0.004 * w
    q[:, 1] += 0.0012 * g((0, -0.188, 1.634), (0.006, 0.010, 0.006))
    scale_x(1.12, w)

    # mouth: wider, a touch fuller, cupid's bow, faint smile
    scale_x(1.09, g((0, -0.162, Z_MOUTH), (0.050, 0.030, 0.013)))
    q[:, 2] += 0.06 * (z - Z_MOUTH) * g((0, -0.170, Z_MOUTH), (0.024, 0.022, 0.012))
    w = g((0.0285, -0.158, Z_MOUTH), (0.009, 0.022, 0.0065))
    q[:, 2] += 0.0027 * w
    q[:, 1] += 0.0006 * w
    q[:, 2] -= 0.0015 * g((0, -0.170, 1.607), (0.0042, 0.020, 0.0035))
    q[:, 2] += 0.0007 * g((0.008, -0.170, 1.608), (0.0042, 0.020, 0.0035))

    # ears: longer lobe, tucked towards the head
    ear = smooth(0.072, 0.086, ax) * smooth(-0.075, -0.045, y) * smooth(1.595, 1.615, z)
    low = smooth(1.678, 1.628, z) * ear
    q[:, 2] -= 0.0042 * low
    both_sides(-0.007 * low)

    # slimmer neck
    w = gauss(np.c_[x * 0, y * 0, z], (0, 0, 1.512), (1, 1, 0.028)) * smooth(0.095, 0.070, ax)
    scale_x(0.94, w)
    q[:, 1] += (y + 0.045) * -0.06 * w * smooth(-0.13, -0.10, y)

    # shoulders in, waist out
    both_sides(-0.010 * smooth(0.17, 0.23, ax) * gauss(np.c_[x * 0, y * 0, z], (0, 0, 1.43), (1, 1, 0.07)))
    w = gauss(np.c_[x * 0, y * 0, z], (0, 0, 1.045), (1, 1, 0.075)) * smooth(0.24, 0.19, ax)
    scale_x(1.05, w)
    q[:, 1] += (y + 0.030) * 0.03 * w
    return q


def head_scale(p):
    """The final 0.95 head scale, then stretch below the neck so the skull top stays at HEIGHT."""
    pivot = np.array((0.0, -0.05, NECK_Z))
    w = smooth(NECK_Z - 0.015, NECK_Z + 0.035, p[:, 2]) * smooth(0.17, 0.12, np.abs(p[:, 0]))
    q = pivot + (p - pivot) * (1 - (1 - HEAD_SCALE) * w)[:, None]
    z = q[:, 2]
    q[:, 2] = np.where(z < NECK_Z, z * (NECK_Z + HEAD_DROP) / NECK_Z, z + HEAD_DROP)
    return q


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


def relax_offset(co, faces):
    """Constant offset on the sculpted shape (before head scale): frown ridges, eye bags, cheek hollow,
    chest detail, armpit creases, upper teeth. Does not affect face-target deltas."""
    x, y, z = np.abs(co[:, 0]), co[:, 1], co[:, 2]
    P = np.c_[x, y, z]
    front = smooth(-0.07, -0.11, y)
    w = gauss(P, (0, -0.165, EYE_Z + 0.014), (0.017, 0.05, 0.022)) * front                  # glabella
    w = np.maximum(w, 0.95 * gauss(P, (EYE_X, -0.150, EYE_Z - 0.019), (0.019, 0.035, 0.0085)))   # bags
    w = np.maximum(w, 0.8 * gauss(P, (0.050, -0.135, 1.630), (0.022, 0.035, 0.022)))        # cheek
    w = np.maximum(w, 0.45 * gauss(P, (0.028, -0.150, 1.556), (0.026, 0.040, 0.016)))       # chin
    w = np.maximum(w, 0.35 * gauss(P, (0.0, -0.16, 1.575), (0.022, 0.03, 0.008)))           # under lip
    for c in ((EYE_X, -0.150, EYE_Z),):
        w *= smooth(0.0175, 0.028, np.linalg.norm(P - c, axis=1) * 1.0)
    w[N_BODY:] = 0
    out = laplacian(co, faces, w, 22)
    chest = smooth(1.19, 1.23, z) * smooth(1.45, 1.41, z) * smooth(0.19, 0.15, x) * smooth(-0.04, -0.09, y)
    pit = gauss(P, (0.180, -0.02, 1.345), (0.030, 0.06, 0.035))
    w = np.maximum(chest, 0.8 * pit)
    w[N_BODY:] = 0
    out = laplacian(out, faces, w, 500)
    # fill the hollow under the cheekbone
    w = gauss(P, (0.050, -0.135, 1.628), (0.017, 0.035, 0.018))
    w[N_BODY:] = 0
    n = np.c_[np.sign(co[:, 0]) * 0.55, -np.ones(len(co)) * 0.83, np.zeros(len(co))]
    out += n * (0.0032 * w)[:, None]
    out[15060:15128, 2] -= 0.0062                   # upper teeth show a little on an open jaw
    return out - co


def judge2_offset(co):
    """Round-2 judge fixes as constant offsets in final space (after the 0.95 head scale): brow ridge, nose,
    upper lip, under-eye bag, lower jaw. Head skin only; face-target deltas are unaffected."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    P = np.c_[ax, y, z]
    d = np.zeros_like(co)
    # brow ridge 5 mm down (nothing below z 1.6865: upper lid stays)
    d[:, 2] -= 0.005 * smooth(1.6865, 1.699, z) * smooth(1.737, 1.709, z) * smooth(0.0, 0.016, ax) \
        * smooth(0.075, 0.060, ax) * smooth(-0.095, -0.125, y)
    # nose: wings 2 mm out per side, tip 3 mm up, nostril base fixed
    d[:, 0] -= sx * 0.0003 * smooth(0.004, 0.012, ax) * smooth(0.024, 0.017, ax) * smooth(1.627, 1.636, z) \
        * smooth(1.660, 1.648, z) * smooth(-0.144, -0.155, y)
    d[:, 2] += 0.003 * gauss(P, (0.0, -0.177, 1.643), (0.012, 0.014, 0.011)) * smooth(1.628, 1.637, z)
    # upper lip: red part 2 mm taller, bulge above it 2 mm back; slit and corners fixed
    front = smooth(-0.155, -0.160, y)
    border = np.interp(ax, [0.0, 0.004, 0.008, 0.012, 0.018], [1.6146, 1.6165, 1.6174, 1.6168, 1.6150])
    slit = 1.6090
    rise = np.where(z < border, np.clip((z - slit) / (border - slit), 0, 1),
                    smooth(0.0, 1.0, (1.6275 - z) / (1.6275 - border)))
    d[:, 2] += 0.002 * rise * smooth(0.019, 0.010, ax) * front
    d[:, 1] += 0.002 * smooth(1.6130, 1.6170, z) * smooth(1.628, 1.621, z) * smooth(0.024, 0.010, ax) * front
    # under-eye bag halved: roll below the lid back, hollow under it forward; lid margin fixed
    bag = np.interp(z, [1.643, 1.650, 1.655, 1.659, 1.662, 1.664, 1.6655, 1.6669, 1.6683, 1.6712],
                    [0, -1.5, -3.6, -4.5, -4.3, -3.2, -1.2, 0.3, 0.8, 0]) * 0.001
    d[:, 1] += bag * smooth(0.013, 0.024, ax) * smooth(0.052, 0.042, ax) * smooth(-0.135, -0.143, y)
    # lower jaw 3 mm in per side, gone by the mouth line; chin height unchanged
    d[:, 0] -= sx * 0.003 * smooth(1.544, 1.560, z) * smooth(1.600, 1.586, z) * smooth(0.012, 0.042, ax) \
        * smooth(0.11, 0.085, ax) * smooth(-0.045, -0.075, y)
    d[N_BODY:] = 0
    return d


def youth_offset(co, faces):
    """Read as 21-24: softer nasolabial, under-eye and brow ridge, fuller mid-cheek and lips, tighter
    jaw-to-neck line, slimmer neck, more upper lid showing. Jaw width and chin stay. Head skin only."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    P = np.c_[ax, y, z]
    w = 0.8 * gauss(P, (0.022, -0.152, 1.622), (0.009, 0.030, 0.015))                       # nasolabial
    w = np.maximum(w, 0.8 * gauss(P, (0.033, -0.150, 1.661), (0.018, 0.030, 0.007)))        # under eye
    w = np.maximum(w, 0.6 * gauss(P, (0.032, -0.155, 1.699), (0.028, 0.035, 0.008)))        # brow ridge
    w = np.maximum(w, 0.7 * gauss(P, (0.028, -0.095, 1.538), (0.030, 0.045, 0.012)))        # under jaw
    w[N_BODY:] = 0
    d = laplacian(co, faces, w, 14) - co
    cheek = gauss(P, (0.043, -0.135, 1.642), (0.017, 0.035, 0.017))
    d += np.c_[sx * 0.5, -0.85 * np.ones(len(co)), np.zeros(len(co))] * (0.0020 * cheek)[:, None]
    d[:, 2] += 0.0022 * gauss(P, (0.012, -0.092, 1.534), (0.030, 0.035, 0.011))             # under chin up
    neck = smooth(1.512, 1.530, z) * smooth(1.562, 1.540, z) * smooth(-0.095, -0.065, y) * smooth(0.090, 0.072, ax)
    d[:, 0] -= x * 0.045 * neck
    d[:, 1] -= 0.0010 * gauss(P, (0.0, -0.166, 1.6075), (0.017, 0.012, 0.0085))             # fuller lips
    # close the slit near the mouth corners: lift the lower-lip margin (vertex list: +X side, mirrored)
    lift = np.zeros(len(co))
    lift[[7265, 7236, 7237, 7230, 7231, 7266, 7281, 7258, 7197, 7198, 7206, 7251, 7203, 7205, 7252, 7202, 7274]] = 1.0
    lift[[7232, 7259, 7199, 7200]] = 0.45
    for i in np.nonzero(lift)[0]:
        lift[int(np.argmin(np.linalg.norm(co[:N_BODY] - co[i] * (-1, 1, 1), axis=1)))] = lift[i]
    d[:, 2] += lift * np.interp(ax, [0.011, 0.014, 0.018, 0.021, 0.024, 0.027], [0.0, 0.0006, 0.0015, 0.0022, 0.0021, 0.0])
    d[N_BODY:] = 0
    return d


# visible eye opening before judge 3 (mm: |x|, upper edge z, lower edge z), and how far the upper lid drops
LID = np.array([[13.0, 1678.0, 1677.6, 0.0], [17, 1678.7, 1676.9, 0.2], [22, 1683.4, 1674.3, 1.3], [27, 1685.1, 1673.3, 1.9],
                [32, 1685.8, 1672.8, 2.0], [37, 1685.8, 1672.8, 2.3], [42, 1685.0, 1673.5, 2.3], [47, 1682.5, 1675.0, 1.6],
                [50.5, 1679.0, 1675.5, 0.4], [55, 1678.0, 1676.0, 0.0]])


def lid_line(ax):
    """New upper lid edge z (m) at |x|, in pre-remap x."""
    return (np.interp(ax * 1000, LID[:, 0], LID[:, 1]) - np.interp(ax * 1000, LID[:, 0], LID[:, 3])) / 1000


def judge3_offset(co):
    """Judge round 3: smaller hooded eyes, narrower nose with nostrils, level mouth with an M-shaped upper lip and a
    shorter lower lip, narrower lower jaw with an edge under it, slimmer neck. Constant offset, head skin only."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    P = np.c_[ax, y, z]
    d = np.zeros_like(co)
    # ---- eyes: upper lid down (with everything just above it), crease, fold, then corners in/out
    up = lid_line(ax) + np.interp(ax * 1000, LID[:, 0], LID[:, 3]) / 1000          # old upper edge
    low = np.interp(ax * 1000, LID[:, 0], LID[:, 2]) / 1000
    mid = (up + low) / 2
    orbit = smooth(-0.128, -0.138, y)
    w = smooth(mid, np.maximum(up - 0.0008, mid + 0.0004), z) * smooth(up + 0.0072, up + 0.0008, z) * orbit
    d[:, 2] -= np.interp(ax * 1000, LID[:, 0], LID[:, 3]) / 1000 * w
    across = smooth(0.016, 0.023, ax) * smooth(0.052, 0.045, ax) * orbit
    zn = z + d[:, 2]
    d[:, 1] += (0.0010 * np.exp(-((zn - lid_line(ax) - CREASE_ABOVE) / 0.0009) ** 2)
                - 0.0005 * np.exp(-((zn - lid_line(ax) - 0.0055) / 0.0013) ** 2)) * across
    new_x = np.interp(ax, [0, 0.008, 0.016, 0.0325, 0.0505, 0.062, 1], [0, 0.008, 0.0165, 0.0325, EYE_OUTER_X, 0.062, 1])
    d[:, 0] += sx * (new_x - ax) * smooth(0.020, 0.008, np.abs(z - 0.0 - 1.6795)) * orbit
    # the lids slide over the eyeball: keep their clearance in front of the sphere
    def front_of_eye(px, pz):
        r2 = (px - 0.0324) ** 2 + (pz - 1.6805) ** 2
        return -np.sqrt(np.maximum(0.0209 ** 2 - r2, 0.010 ** 2))
    d[:, 1] += (front_of_eye(ax + sx * d[:, 0], z + d[:, 2]) - front_of_eye(ax, z)) * smooth(-0.138, -0.144, y)
    # lower lid a touch higher (warmer look, less white under the iris)
    d[:, 2] += LID_LIFT * np.exp(-((z - low) / 0.0026) ** 2) * (z < mid) * smooth(0.018, 0.027, ax) \
        * smooth(0.049, 0.041, ax) * orbit
    # skin that was in front of the eyeball stays at least 0.9 mm clear of it
    cx, cy, cz, R = 0.0324, -0.1326, 1.6805, 0.02038
    old = np.sqrt((ax - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2) - R
    q = co + d
    qx, r2 = np.abs(q[:, 0]) - cx, (np.abs(q[:, 0]) - cx) ** 2 + (q[:, 2] - cz) ** 2
    want = np.clip(old, 0, 0.0009)
    front_y = cy - np.sqrt(np.maximum((R + want) ** 2 - r2, 0))
    m = (old > -0.0005) & (old < 0.008) & (y < cy - 0.008) & (r2 < R ** 2)
    # outer canthus: the corner moved inwards, so its skin has to come out over the sphere
    canthus = (np.abs(q[:, 0]) > 0.0452) & (old > -0.0022) & (old < 0.008) & (y < cy - 0.006) & (r2 < R ** 2) \
        & (np.abs(z - 1.6765) < 0.0050)
    want = np.where(canthus, np.maximum(want, 0.0004), want)
    front_y = cy - np.sqrt(np.maximum((R + want) ** 2 - r2, 0))
    d[:, 1] += np.where(m | canthus, np.minimum(front_y - q[:, 1], 0), 0)
    # ---- nose: slimmer bridge at eye level, rounder tip with a defined underside, real nostrils
    d[:, 0] -= sx * 0.0010 * np.exp(-((z - 1.668) / 0.010) ** 2) * smooth(0.002, 0.007, ax) \
        * smooth(0.016, 0.010, ax) * smooth(-0.146, -0.152, y)
    d[:, 1] -= 0.0008 * gauss(P, (0.0, -0.177, 1.645), (0.008, 0.010, 0.006))
    d[:, 2] += 0.0009 * gauss(P, (0.0, -0.172, 1.635), (0.008, 0.007, 0.004))
    hole = np.hypot((ax - 0.0100) / 0.0032, (y + 0.1672) / 0.0034)
    d[:, 2] += 0.0040 * smooth(1.35, 0.55, hole) * smooth(0.0030, 0.0015, np.abs(z - 1.6388))
    # ---- mouth: M-shaped upper lip (2 mm), lower lip 2 mm shorter, level corners
    front = smooth(-0.146, -0.153, y)
    d[:, 2] -= 0.0015 * np.exp(-((ax - 0.025) / 0.0065) ** 2 - ((z - 1.6105) / 0.0060) ** 2) * smooth(-0.135, -0.142, y)
    # ---- lower jaw 4 mm in per side, a 3 mm step under the jaw line from chin to ear, neck 6% narrower
    d[:, 0] -= sx * 0.0034 * smooth(1.548, 1.565, z) * smooth(1.604, 1.590, z) * smooth(0.012, 0.042, ax) \
        * smooth(0.11, 0.085, ax) * smooth(-0.045, -0.075, y)
    neck = smooth(1.488, 1.515, z) * smooth(1.566, 1.540, z) * smooth(-0.098, -0.070, y) * smooth(0.090, 0.072, ax)
    d[:, 0] -= x * 0.060 * neck
    d[N_BODY:] = 0
    return d


# The mandible is one edge loop (+X side), chin to ear: snapped to the border curve, it is what reads as a defined
# jaw. Under it a second loop is tucked in (the step to the neck). Everything between them and the fixed skin
# (cheeks above 1.63, ear, mouth, front of chin, neck) follows harmonically.
JAW_LOOP = [7622, 7463, 10364, 7462, 7461, 7460, 7459, 7613]
JAW_LOOP_Y = [-0.113, -0.106, -0.0985, -0.0905, -0.0825, -0.0750, -0.0675, -0.060]   # the last is the corner
JAW_UNDER = [7688, 7689, 10363, 7694, 7693, 7695, 7692, 7691]                     # same order, one loop lower
JAW_RAMUS = 7458                                           # a point of the ramus, between lobe and corner
JAW_BEHIND = 7690                                          # behind and below the ramus: tucked so its edge shows
STEP_IN, STEP_DOWN = 0.0078, 0.0045


def jaw_offset(co, faces):
    """Jaw border out and back to GONION, chin bottom to CHIN_Z, cheek width to BIZYGOMATIC. Head skin only."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    gx, gy, gz = GONION
    # border in side view: y -> |x|, z (front to back)
    cy = np.array([-0.140, -0.118, -0.100, -0.086, -0.074, gy])
    w = np.array([0.0, 0.0, 0.3, 0.6, 0.85, 1.0])                                     # how much each follows GONION
    cx = np.array([0.012, 0.025, 0.044, 0.056, 0.0625, 0.064]) + w * (gx - 0.064)
    cz = np.array([1.5560, 1.5610, 1.5700, 1.5785, JAW_HOLD_Z + 0.003, 1.593]) + w * (gz - 1.593)

    def mirror(i):
        return int(np.argmin(np.linalg.norm(co[:N_BODY] - co[i] * (-1, 1, 1), axis=1)))

    d = np.zeros_like(co)
    fixed = np.zeros(len(co), bool)

    def pin(i, target):
        for j, s_ in ((i, 1), (mirror(i), -1)):
            d[j] = (np.array(target) - (ax[i], y[i], z[i])) * (s_, 1, 1)
            fixed[j] = True

    head = np.zeros(len(co), bool)
    head[:N_BODY] = (z[:N_BODY] > 1.50) & (z[:N_BODY] < 1.70)
    zline = np.interp(y, cy, cz)
    free = head & (ax > 0.008) & (ax < 0.085) & (y > -0.130) & (y < -0.040) & (z < 1.630) & (z > zline - 0.020)
    fixed[~free] = True
    for i, u, yy in zip(JAW_LOOP, JAW_UNDER, JAW_LOOP_Y):
        yy += (gy + 0.060) * np.interp(yy, [-0.113, -0.060], [0, 1])
        t = np.array((np.interp(yy, cy, cx), yy, np.interp(yy, cy, cz)))
        pin(i, t)
        fade = np.interp(yy, [-0.113, -0.090, -0.076, -0.060], [0.15, 1.0, 0.8, 0.2])
        pin(u, t + fade * np.array((-STEP_IN, 0.002, -STEP_DOWN)))
    rz = 1.6075                                                           # the corner starts to round below this
    pin(JAW_RAMUS, (gx + 0.0025, LOBE_Y - (LOBE_Z - rz) / math.tan(math.radians(RAMUS_DEG)), rz))
    pin(JAW_BEHIND, (gx - 0.0030, y[JAW_BEHIND], z[JAW_BEHIND]))
    w = (~fixed).astype(float)
    w[N_BODY:] = 0
    e = np.array(sorted({(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1])
                         if a < N_BODY and b < N_BODY}))
    deg = np.bincount(e.ravel(), minlength=len(co)).astype(float)
    for _ in range(300):
        acc = np.zeros_like(d)
        np.add.at(acc, e[:, 0], d[e[:, 1]])
        np.add.at(acc, e[:, 1], d[e[:, 0]])
        d = np.where((w > 0)[:, None], acc / np.maximum(deg, 1)[:, None], d)
    d[:, 2] += (CHIN_Z - 1.5567) * smooth(1.515, 1.535, z) * smooth(1.582, 1.562, z) * smooth(-0.112, -0.132, y) * smooth(0.050, 0.028, ax)
    P = np.c_[ax, y, z]
    d[:, 1] -= CHIN_OUT * gauss(P, (0.0, -0.135, 1.567), (0.024, 0.030, 0.012)) * smooth(-0.110, -0.125, y)
    ear = smooth(0.0650, 0.0705, ax) * smooth(-0.068, -0.060, y) * smooth(-0.028, -0.040, y) \
        * smooth(1.606, 1.614, z) * smooth(1.660, 1.630, z)
    d[:, 2] += (LOBE_Z - 1.6277) * ear
    d[:, 0] += sx * NOSE_WING_OUT * gauss(P, (0.0180, -0.157, 1.637), (0.006, 0.014, 0.009)) * smooth(0.004, 0.010, ax)
    d[:, 1] -= NOSE_TIP_OUT * gauss(P, (0.0, -0.177, 1.646), (0.012, 0.018, 0.012))
    d[:, 1] -= CHEEK_SMILE * gauss(P, (0.036, -0.142, 1.640), (0.013, 0.030, 0.012))
    cheek = gauss(np.c_[ax, y, z], (0.074, -0.062, 1.658), (0.016, 0.040, 0.022))
    d[:, 0] += sx * (BIZYGOMATIC - 0.1545) / 2 * cheek
    d[N_BODY:] = 0
    return d


def depth_offset(co, faces):
    """judge-depth: nostrils in, eyes in and back, bridge filled, rounder jaw corner. Head skin only."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    d = np.zeros_like(co)
    # nostrils closer: openings and outer rim move in, the outside of the wing stays, so the wing gets thicker
    nose = smooth(1.627, 1.633, z) * smooth(1.652, 1.644, z) * smooth(-0.146, -0.153, y)
    d[:, 0] += sx * (np.interp(ax, [0, 0.0045, 0.0095, 0.0150, 0.0205, 1],
                               [0, 0.0034, NOSTRIL_X, 0.0122, 0.0205, 1]) - ax) * nose
    # eyes: lids follow the eyeball
    orbit = smooth(1.650, 1.664, z) * smooth(1.712, 1.697, z) * smooth(-0.128, -0.139, y) * smooth(0.066, 0.056, ax)
    d[:, 0] += sx * (np.interp(ax, *EYE_REMAP) - ax) * orbit
    lids = smooth(0.0125, 0.0180, ax) * smooth(0.058, 0.048, ax) * smooth(1.660, 1.669, z) * smooth(1.700, 1.688, z) \
        * smooth(-0.130, -0.141, y)
    d[:, 1] += EYE_DEPTH * lids
    # the sphere moved towards the inner corner: skin in front of it keeps its clearance
    cz, R = 1.6805, 0.02038
    old = np.sqrt((ax - EYE_X0) ** 2 + (y + 0.1326) ** 2 + (z - cz) ** 2) - R
    qx = np.abs(x + d[:, 0]) - EYE_XC
    r2 = qx ** 2 + (z - cz) ** 2
    front_y = EYE_Y - np.sqrt(np.maximum((R + np.clip(old, 0, 0.0009)) ** 2 - r2, 0))
    m = (old > -0.0005) & (old < 0.008) & (y < -0.1406) & (r2 < R ** 2)
    d[:, 1] += np.where(m, np.minimum(front_y - (y + d[:, 1]), 0), 0)
    # nose bridge
    bridge = np.interp(z, [1.650, 1.660, 1.665, 1.670, 1.680], [0.0, 1.0, 1.07, 0.93, 0.0])
    d[:, 1] -= BRIDGE_FILL * bridge * smooth(0.0095, 0.0025, ax) * smooth(-0.135, -0.150, y)
    d[:, 1] += NASION_DEPTH * gauss(np.c_[ax, y, z], (0.0, -0.157, 1.6815), (0.008, 0.014, 0.0055))
    d[:, 1] += COLUMELLA_BACK * gauss(np.c_[ax, y, z], (0.0, -0.170, 1.6335), (0.007, 0.010, 0.0038))
    d[:, 2] -= COLUMELLA_DROP * gauss(np.c_[ax, y, z], (0.0, -0.1735, 1.6375), (0.0065, 0.008, 0.0050))
    d[N_BODY:] = 0
    out = co + d
    # jaw corner: a rounded angle, not a cut plane
    w = gauss(np.c_[np.abs(out[:, 0]), out[:, 1], out[:, 2]], (GONION[0], GONION[1] - 0.002, GONION[2]),
              (0.007, 0.010, 0.008))
    w[N_BODY:] = 0
    return laplacian(out, faces, w, JAW_ROUND)


def vertex_normals(co, faces):
    n = np.zeros_like(co)
    for f in faces:
        p = co[list(f)]
        n[list(f)] += np.cross(p - p.mean(0), np.roll(p, -1, 0) - p.mean(0)).sum(0)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


def judge4_offset(co, faces):
    """Judge round 4: rounded nose wings with a crease, small round tip, straighter bridge; half the groove under
    each eye; ears closer with rounder lobes; neck a little narrower and a step under the jaw. Head skin only."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    sx, ax = np.sign(x), np.abs(x)
    P = np.c_[ax, y, z]
    nr = vertex_normals(co, faces)
    d = np.zeros_like(co)
    # ---- nose wings: a round bulb, a groove where it meets the cheek, its rim tucked a little over the nostril
    bulb = gauss(P, (0.0120, -0.1650, 1.6425), (0.0042, 0.0055, 0.0048)) * smooth(0.0085, 0.0110, ax)   # not the nostrils
    d[:, 0] += sx * WING_OUT * bulb
    d[:, 1] -= 0.35 * WING_OUT * bulb
    crease = np.maximum.reduce([gauss(P, c, (0.0022, 0.0045, 0.0030)) for c in
                                ((0.0150, -0.1590, 1.6375), (0.0153, -0.1590, 1.6425), (0.0130, -0.1605, 1.6475),
                                 (0.0130, -0.1595, 1.6335))])
    d -= WING_CREASE * crease[:, None] * nr * smooth(0.0095, 0.0115, ax)[:, None]
    d[:, 2] -= WING_TUCK * gauss(P, (0.0110, -0.1660, 1.6398), (0.0030, 0.0040, 0.0022))
    # ---- tip: a small ball, less upturned; bridge: fill the scoop so the profile runs nearly straight
    tip = gauss(P, (0.0, -0.1775, 1.6462), (0.0062, 0.0070, 0.0050))
    d += TIP_ROUND * tip[:, None] * nr
    d[:, 2] -= 0.0007 * tip
    fill = np.interp(z, [1.654, 1.659, 1.664, 1.6705, 1.676, 1.682], [0, 0.45, 1.05, 1.0, 0.55, 0])
    d[:, 1] -= BRIDGE_STRAIGHT * fill * smooth(0.0100, 0.0020, ax) * smooth(-0.140, -0.150, y)
    # ---- under the eye: push the trough forward, lid margin (above z 1.671) untouched
    d[:, 1] -= UNDER_EYE * np.exp(-((z - 1.6655) / 0.0038) ** 2) * smooth(0.017, 0.031, ax) * smooth(0.052, 0.040, ax) \
        * smooth(-0.134, -0.142, y) * smooth(1.6725, 1.6700, z)
    # ---- ears: the outer and rear part turns in about a hinge at the front root
    ear = smooth(0.0700, 0.0790, ax) * smooth(-0.072, -0.058, y) * smooth(-0.012, -0.026, y) \
        * smooth(1.600, 1.615, z) * smooth(1.710, 1.695, z)
    d[:, 0] -= sx * ear * np.clip(y + 0.064, 0, 0.040) * math.tan(math.radians(EAR_TURN))
    # ---- neck narrower below the jaw; under the jaw border the surface steps back, chin to ear
    border = np.interp(y, [-0.140, -0.118, -0.100, -0.086, -0.074, GONION[1]],
                       [1.5560, 1.5610, 1.5700, 1.5785, JAW_HOLD_Z + 0.003, 1.593])
    below = border - z
    neck = smooth(0.006, 0.022, below) * smooth(1.488, 1.512, z) * smooth(-0.112, -0.095, y) * smooth(0.090, 0.072, ax)
    d[:, 0] -= x * NECK_SLIM * neck
    step = smooth(0.0025, 0.0090, below) * smooth(0.040, 0.014, below) * smooth(-0.128, -0.112, y) \
        * smooth(-0.040, -0.056, y) * smooth(0.078, 0.066, ax)
    axis = np.c_[x, y + 0.060]
    axis /= np.maximum(np.linalg.norm(axis, axis=1), 1e-9)[:, None]
    d[:, :2] -= JAW_STEP * step[:, None] * axis
    d[:, 2] += 0.5 * JAW_STEP * step
    # ---- mouth corners slightly tucked in
    d[:, 1] += 0.0006 * gauss(P, (0.0258, -0.1500, 1.6098), (0.0032, 0.0070, 0.0032))
    d[N_BODY:] = 0
    out = co + d
    lobe = gauss(np.c_[np.abs(out[:, 0]), out[:, 1], out[:, 2]], (0.0715, -0.047, 1.617), (0.007, 0.011, 0.007))
    lobe[N_BODY:] = 0
    return laplacian(out, faces, lobe, LOBE_ROUND)


def lid_open(co):
    """Upper lid a little higher (variant C: more open, friendlier eye); the skin stays on the eyeball."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    ax = np.interp(np.abs(x), EYE_REMAP[1], EYE_REMAP[0])
    old_ax = np.interp(ax, [0, 0.008, 0.0165, 0.0325, EYE_OUTER_X, 0.062, 1], [0, 0.008, 0.016, 0.0325, 0.0505, 0.062, 1])
    up = lid_line(old_ax)
    low = np.interp(old_ax * 1000, LID[:, 0], LID[:, 2]) / 1000
    mid = (up + low) / 2
    w = smooth(mid, up - 0.0006, z) * smooth(up + 0.0075, up + 0.0008, z) * smooth(-0.138, -0.144, y) \
        * smooth(0.0165, 0.0260, ax) * smooth(0.0505, 0.0400, ax)
    d = np.zeros_like(co)
    d[:, 2] = V_["LID_OPEN"] * w

    def front(pz):
        r2 = (np.abs(x) - EYE_XC) ** 2 + (pz - 1.6805) ** 2
        return EYE_Y - np.sqrt(np.maximum(0.0209 ** 2 - r2, 0.010 ** 2))
    d[:, 1] = (front(z + d[:, 2]) - front(z)) * (w > 0)
    d[N_BODY:] = 0
    return d


EYE_PIVOT = [0.0, -0.1505, 1.68]      # set by build(): |x|, y (front of the eyeball, so it grows backwards), z


def warp(p, eyeball=False):
    """Variant A -> variant C as one smooth, mirror-symmetric function of position. Everything (skin, eyes, brows,
    lashes, clothes, posed shapes) goes through it, so nothing drifts apart. `eyeball`: exact similarity."""
    p = np.asarray(p, float)
    if V_["CHARM"] == 0:
        return p.copy()
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    sx, ax = np.where(x < 0, -1.0, 1.0), np.abs(x)
    P = np.c_[ax, y, z]
    d = np.zeros_like(p)
    cx, cy, cz = EYE_PIVOT
    du, dv = ax - cx - 0.001, z - cz
    r_ = np.hypot(du / 0.0200, dv / 0.0082)                                  # 1 = edge of the exact similarity
    reach_u = np.where(du > 0, 2.00, 1.55)                                   # out 40 mm, in 31 mm
    reach_v = np.where(dv > 0, 1.50, 3.00)                                   # up 12 mm, down 25 mm
    k_ = np.hypot(du * reach_u, dv * reach_v) / np.maximum(np.hypot(du, dv), 1e-9)
    w = np.ones(len(p)) if eyeball else smooth(k_, np.ones_like(r_), r_) * smooth(-0.122, -0.140, y)
    rel = np.c_[sx * (ax - cx), y - cy, z - cz]
    d += (V_["EYE_SCALE"] - 1) * w[:, None] * rel
    if eyeball:
        d_h = p + d
    else:
        # jaw: masculine but tapering, full effect at the corner
        jz = np.interp(z, [1.530, 1.548, 1.565, 1.580, 1.593, 1.612, 1.635, 1.665, 1.695],
                       [0.0, 0.35, 0.75, 0.97, 1.0, 0.82, 0.45, 0.10, 0.0])
        d[:, 0] -= sx * V_["JAW_IN"] * jz * smooth(0.0455, 0.0630, ax) * smooth(-0.005, -0.030, y)
        neck = smooth(1.470, 1.505, z) * smooth(1.566, 1.538, z) * smooth(-0.112, -0.092, y) * smooth(0.092, 0.072, ax)
        d[:, 0] -= x * 0.040 * neck
        d[:, 1] -= (y + 0.060) * 0.030 * neck
        # youth: a soft apple and cheekbone, a small one-piece smile
        d[:, 1] -= 0.0011 * gauss(P, (0.040, -0.142, 1.646), (0.012, 0.028, 0.012))
        d[:, 1] -= 0.0009 * gauss(P, (0.052, -0.122, 1.662), (0.010, 0.030, 0.008))
        lips = gauss(P, (0.0, -0.166, 1.608), (0.022, 0.018, 0.010))
        d[:, 0] -= x * 0.030 * gauss(P, (0.0, -0.160, 1.608), (0.034, 0.026, 0.012))
        d[:, 1] -= 0.0007 * lips
        corner = gauss(P, (0.0265, -0.150, 1.6095), (0.0075, 0.014, 0.0075))
        d[:, 2] += 0.0011 * corner + 0.0007 * gauss(P, (0.038, -0.143, 1.634), (0.012, 0.030, 0.012))
        # nose: a little less projection, not narrower
        d[:, 1] += 0.0012 * gauss(P, (0.0, -0.178, 1.648), (0.012, 0.016, 0.013))
        d[:, 0] += x * 0.11 * gauss(P, (0.012, -0.164, 1.642), (0.006, 0.010, 0.007))
        d[:, 0] -= sx * 0.0005 * gauss(P, (0.0085, -0.163, 1.664), (0.004, 0.010, 0.008))   # clearer side planes
        d_h = p + d
    # head a little larger relative to the body, pivot at the base of the neck
    hw = smooth(1.500, 1.552, p[:, 2]) * smooth(0.17, 0.12, np.abs(p[:, 0]))
    pivot = np.array((0.0, -0.055, 1.520))
    return d_h + (V_["HEAD_UP"] - 1) * hw[:, None] * (d_h - pivot)


def rigid(co):
    """A small thing (the mole) moves with the warp of its centre and keeps its shape."""
    c = co.mean(0)
    return warp(c[None])[0] + (co - c) * V_["HEAD_UP"]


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


def relax_corners(before, after, faces):
    """Even out the judge-3 offsets at the outer canthus and mouth corner, where they folded quads."""
    P = np.c_[np.abs(after[:, 0]), after[:, 1], after[:, 2]]
    w = np.maximum(gauss(P, (0.047, -0.145, 1.677), (0.005, 0.010, 0.006)),
                   gauss(P, (0.026, -0.147, 1.609), (0.004, 0.008, 0.003)))
    w[N_BODY:] = 0
    return before + laplacian(after - before, faces, w, CORNER_RELAX)


def jaw_fix(rest, delta, faces):
    """Corrective for jawOpen: the raw target leaves a kink in the middle of the lower lip."""
    w = np.zeros(len(rest))
    P = np.c_[np.abs(rest[:, 0]), rest[:, 1], rest[:, 2]]
    w[:N_BODY] = gauss(P[:N_BODY], (0.0, -0.160, 1.600), (0.024, 0.018, 0.008)) * smooth(0.0265, 0.0200, P[:N_BODY, 0])
    return laplacian(delta, faces, w, 24)


def blink_delta(rest):
    """Closed-lid offsets for any points around the eyes (skin, lashes): the upper lid slides down over the
    eyeball onto the lower lid line, fading to nothing 11 mm above its edge. Smooth function of position."""
    x, y, z = rest[:, 0], rest[:, 1], rest[:, 2]
    ax = np.abs(x)
    ax = np.interp(ax, EYE_REMAP[1], EYE_REMAP[0])                # work in the lids' own x
    old_ax = np.interp(ax, [0, 0.008, 0.0165, 0.0325, EYE_OUTER_X, 0.062, 1], [0, 0.008, 0.016, 0.0325, 0.0505, 0.062, 1])
    up = lid_line(old_ax) + V_["LID_OPEN"] * smooth(0.0165, 0.0260, ax) * smooth(0.0505, 0.0400, ax)
    low = np.interp(old_ax * 1000, LID[:, 0], LID[:, 2]) / 1000 + LID_LIFT * smooth(0.018, 0.027, ax) * smooth(0.049, 0.041, ax)
    mid = (up + low) / 2
    shift = np.maximum(up - low + 0.0007 + 0.0020 * np.exp(-((ax - 0.0208) / 0.0036) ** 2), 0) * smooth(0.0130, 0.0175, ax) * smooth(0.0530, 0.0450, ax)
    w = smooth(mid - 0.0006, mid + 0.0006, z) * smooth(up + (0.0085 if V_["CHARM"] else 0.0110), up + 0.0006, z) * smooth(-0.138, -0.144, y)
    d = np.zeros_like(rest)
    d[:, 2] = -shift * w

    def front(pz, r):
        r2 = (np.abs(x) - EYE_XC) ** 2 + (pz - 1.6805) ** 2
        return EYE_Y - np.sqrt(np.maximum(r ** 2 - r2, 0.010 ** 2))
    d[:, 1] = (front(z + d[:, 2], 0.0209) - front(z, 0.0209)) * (w > 0)
    d[:, 1] += np.minimum(front(z + d[:, 2], 0.0213) - (y + d[:, 1]), 0) * smooth(0.0, 0.6, w)
    return d


def blink_fix(rest, delta):
    """eyeBlink for this face: replaces the raw target (tuned to the open MPFB lids) by blink_delta on every
    side that the target closes. rest, delta: full-mesh final-space arrays. Returns the new delta."""
    out = delta.copy()
    closed = blink_delta(rest)
    body = np.arange(len(rest)) < N_BODY
    for side in (1, -1):
        half = (np.sign(rest[:, 0]) == side) & body
        if np.max(-delta[half, 2]) < 0.002:
            continue
        near = half & (np.abs(rest[:, 2] - 1.685) < 0.035) & (np.abs(np.abs(rest[:, 0]) - EYE_XC) < 0.030)
        out[near] = closed[near]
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


def normaliser(styled):
    zmin, zmax = styled[:N_BODY, 2].min(), styled[:N_BODY, 2].max()
    k = HEIGHT / (zmax - zmin)
    return k, np.array((0.0, 0.0, zmin))


def styled_delta(base, delta, L, k):
    """Face-target delta (full mesh, base units) -> delta in final avatar space (head and neck)."""
    s0 = stylize(base, L)
    origin = normaliser(s0)[1]
    a = head_scale(sculpt((s0 - origin) * k))
    b = head_scale(sculpt((stylize(base + delta, L) - origin) * k))
    return b - a


# ---------------------------------------------------------------- objects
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


# ---------------------------------------------------------------- eyes, brows, mole, lips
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


BROW_LINE = [(-0.0213, 0.0197), (-0.0185, 0.0200), (-0.009, 0.0206), (0.003, 0.0215), (0.019, 0.0218), (0.0325, 0.0180)]
BROW_PROFILE = ([0.0, 0.12, 0.30, 0.50, 0.66, 0.78, 0.89, 1.0],          # along the brow, inner -> tail
                [0.0056, 0.0068, 0.0078, 0.0087, 0.0091, 0.0067, 0.0038, 0.0008])   # visible height, m
BROW_IN, BROW_OUT = 0.0155, 0.0632          # |x| of the inner and outer ends (gap 31 mm)


def brow_shape(eye, k):
    """|x| along the brow -> (centre z, visible thickness)."""
    xs = np.array([eye[0] + a * k for a, _ in BROW_LINE])
    zs = np.array([eye[2] + b * k for _, b in BROW_LINE])
    fine = np.linspace(xs[0], xs[-1], 400)                        # centreline with its corners rounded off
    line = np.interp(fine, xs, zs)
    win = np.hanning(61); win /= win.sum()
    line = np.convolve(np.pad(line, 30, mode="reflect", reflect_type="odd"), win, "valid")

    def at(ax):
        t = (ax - BROW_IN) / (BROW_OUT - BROW_IN)
        # full to t = 0.6, then the thickness itself tapers to a point
        th = np.interp(t, [0.6, 0.7, 0.8, 0.9, 1.0], [0.0106, 0.0089, 0.0064, 0.0038, 0.0015])
        th = np.where(t < 0.6, 0.0068 + 0.0038 * smooth(0.0, 0.18, t), th)
        inner = BROW_CENTRE_Z + np.interp(ax, [BROW_IN, 0.040], [0.0, 0.0004])            # inner and middle at BROW_CENTRE_Z
        follow = smooth(0.040, BROW_OUT, ax)                                         # tail keeps its own fall
        z = inner * (1 - follow) + (np.interp(ax, fine, line) - 0.0030) * follow
        vis = th * (BROW_THICK / 0.0095)
        z = z + 0.45 * (th - vis) + (BROW_EYE_GAP - 0.0080)                          # the top edge stays
        z = z + BROW_INNER_RELAX * smooth(0.032, BROW_IN, ax)
        # the lower edge stays where the tape put it; the top now rises softly to a peak at two thirds and ends thin
        lower = z - vis / 2
        vis = np.interp(t, *BROW_PROFILE) * V_["BROW_FULL"]
        return (lower + vis / 2, vis)
    return at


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


def make_lashes(body_bvh):
    """Upper lid detail in one object, so that one blink motion moves it all: the lash line (a smooth curve with
    tapered ends), the soft shadow the lid casts on the eyeball and the lid crease."""
    eyes = {s: bvh_of(bpy.data.objects[n]) for s, n in ((1, "AV_Eye_L"), (-1, "AV_Eye_R"))}
    verts, faces, cols = [], [], []
    lash, crease, shade = srgb("24150F")[:3], srgb("713524")[:3], srgb("3A1E16")[:3]

    def strip(rows):
        """Rows of (points, rgba) along the lid -> quads between neighbours."""
        base, n = len(verts), len(rows[0])
        for i in range(len(rows)):
            for p, c in rows[i]:
                verts.append(p)
                cols.append(c)
        for i in range(len(rows) - 1):
            for j in range(n - 1):
                q = base + i * n + j
                faces.append([q, q + 1, q + n + 1, q + n])

    for side in (1, -1):
        edge = []
        for ax in np.arange(0.0156, 0.0540, 0.0008):
            vis = []
            for z in np.arange(1.668, 1.692, 0.0001):
                h = eyes[side].ray_cast(Vector((side * ax, -1, z)), Vector((0, 1, 0)))[0]
                if h is not None:
                    skin = front_hit(body_bvh, side * ax, z)[0]
                    if skin is None or h.y < skin.y:
                        vis.append(z)
            if vis:
                edge.append((ax, max(vis) + 0.0001))
        e = np.array(edge)[:-1]                        # keep the inner end: it covers the corner
        fit = np.poly1d(np.polyfit(e[:, 0], e[:, 1], 5))
        e = e[(np.abs(e[:, 1] - fit(e[:, 0])) < 0.00045) | ((e[:, 0] > 0.022) & (e[:, 0] < 0.046))]
        fit = np.poly1d(np.polyfit(e[:, 0], e[:, 1], 5))
        xs = np.linspace(e[0, 0], e[-1, 0], 48)
        t = (xs - xs[0]) / (xs[-1] - xs[0])                                   # inner -> outer
        zs = fit(xs)
        th = np.interp(t, [0, 0.14, 0.55, 0.74, 0.90, 1.0], [0.0006, 0.0012, 0.0015, 0.0021, 0.0014, 0.0001])

        def skin(ax, z, lift, fwd=0.00025):
            p, nr = front_hit(body_bvh, side * ax, z)
            return p + nr * lift + Vector((0, -fwd, 0))

        def even(row):                                                        # even depth: no steps
            y = np.array([p.y for p in row])
            y = np.minimum(y, np.convolve(np.pad(y, 3, "edge"), np.ones(7) / 7, "valid"))
            for p, yy in zip(row, y):
                p.y = yy
            return row

        low = even([skin(a, z + 0.00015, 0.0004) for a, z in zip(xs, zs)])
        rows = []
        for f, dz_, lift in ((-1, -0.00022, 0.0004), (0, 0.45, 0.0006), (1, 1.0, 0.00015)):
            pts = even([skin(a, z + max(dz_ * h, 0.00015), lift) for a, z, h in zip(xs, zs, th)])
            row = []
            for p, z, h, u, ax in zip(pts, zs, th, t, xs):
                q = p.copy()
                q.z = z + (dz_ if f < 0 else dz_ * h)
                fade = float(smooth(-0.05, 0.03, np.array(u)) * smooth(1.0, 0.93, np.array(u)))
                row.append((q, (*lash, fade * (0.0 if f > 0 else 1.0) + (0.25 * fade if f > 0 else 0.0))))
            rows.append(row)
        strip(rows)
        # shadow of the upper lid lying on the eyeball, fading downwards
        rows = []
        for dz_, alpha in ((0.00005, 0.66), (-0.0012, 0.36), (-0.0030, 0.0)):
            row = []
            for ax, z, u in zip(xs, zs, t):
                h = eyes[side].ray_cast(Vector((side * ax, -1, z + dz_)), Vector((0, 1, 0)))[0]
                p = (h + Vector((0, -0.00035, 0))) if h is not None else low[0].copy()
                if h is None:
                    p = Vector((side * ax, low[int(round(u * 47))].y + 0.0012, z + dz_))
                fade = float(smooth(0.02, 0.22, np.array(u)) * smooth(0.98, 0.80, np.array(u)))
                row.append((p, (*shade, alpha * fade)))
            rows.append(row)
        strip(rows)
        # lid thickness and tear line: a little wall from the skin edge back to the eyeball, upper and lower
        def ball(ax, z, proud=0.0003):
            h = eyes[side].ray_cast(Vector((side * ax, -1, z)), Vector((0, 1, 0)))[0]
            return None if h is None else h + Vector((0, -proud, 0))

        low_edge = []
        for ax in xs:
            seen = None
            for z in np.arange(1.668, 1.684, 0.0001):
                h = ball(ax, z, 0.0)
                if h is not None:
                    sk = front_hit(body_bvh, side * ax, z)[0]
                    if sk is None or h.y < sk.y:
                        seen = z
                        break
            low_edge.append(seen)
        known = [i for i, z in enumerate(low_edge) if z is not None]
        lz = np.poly1d(np.polyfit(xs[known], [low_edge[i] for i in known], 4))(xs)
        for edge_z, sgn, rim, wet, show in ((zs, -1.0, srgb("8E4A3C")[:3], srgb("7A3A30")[:3], 0.00045),
                                            (lz, 1.0, srgb("C9826C")[:3], srgb("E4A69A")[:3], 0.00075)):
            rows = []
            for k_, (dz_, c_) in enumerate(((-sgn * 0.00010, rim), (sgn * show * 0.6, wet), (sgn * show, wet))):
                row = []
                for ax, z, u in zip(xs, edge_z, t):
                    fade = float(smooth(0.03, 0.16, np.array(u)) * smooth(0.99, 0.86, np.array(u)))
                    on_skin = skin(ax, z - sgn * 0.00015, 0.00025, 0.0001)
                    on_ball = ball(ax, z + dz_) or on_skin
                    q = on_skin if k_ == 0 else on_skin.lerp(on_ball, 0.55) if k_ == 1 else on_ball
                    q = q.copy(); q.z = z + dz_
                    if q.y > on_ball.y:
                        q.y = on_ball.y
                    row.append((q, (*c_, fade)))
                rows.append(row)
            strip(rows)
        # lash clumps: short curved points off the lash line, longer towards the outer corner
        for n_, u in enumerate(np.linspace(0.16, 0.97, 13)):
            i = int(round(u * 47))
            root = skin(xs[i], zs[i] + float(th[i]) * 0.35, 0.0006)
            length = float(np.interp(u, [0.16, 0.6, 0.85, 1.0], [0.0007, 0.0013, 0.0023, 0.0016])) * (1 + 0.18 * noise(n_, 7.0 + side))
            out_ = np.interp(u, [0.0, 0.5, 1.0], [-0.15, 0.25, 0.9]) * side
            d_ = Vector((float(out_), -0.85, 0.55)).normalized()
            w_ = Vector((side * 0.00055, 0, 0.0))
            mid_ = root + d_ * length * 0.55 + Vector((0, 0, -0.00012))
            tip_ = root + d_ * length + Vector((0, 0, 0.00035))
            base_ = len(verts)
            for q, a_ in ((root - w_, 1.0), (root + w_, 1.0), (mid_ + w_ * 0.55, 1.0), (mid_ - w_ * 0.55, 1.0), (tip_, 0.8),
                          (root + Vector((0, 0, 0.00035)), 1.0), (mid_ + Vector((0, 0, 0.00022)), 1.0)):
                verts.append(q); cols.append((*lash, a_))
            r0, r1, m1, m0, tp, rt, mt = range(base_, base_ + 7)
            faces.extend([[r0, r1, m1, m0], [m0, m1, tp], [r0, m0, mt, rt], [r1, rt, mt, m1], [m0, tp, mt], [m1, mt, tp]])
        # lid crease: a narrow soft line that follows the lid edge
        cx = np.linspace(0.0205, 0.0505, 40)
        u = (cx - cx[0]) / (cx[-1] - cx[0])
        cz = fit(cx) + np.interp(u, [0, 0.5, 1.0], [CREASE_ABOVE + 0.0002, CREASE_ABOVE + 0.0006, CREASE_ABOVE - 0.0004])
        rows = []
        for dz_, alpha in ((-0.00065, 0.0), (0.0, 0.92), (0.00095, 0.0)):
            pts = even([skin(a, z + dz_, 0.00040, 0.00035) for a, z in zip(cx, cz)])
            rows.append([(p, (*crease, alpha * float(smooth(0.0, 0.28, np.array(v)) * smooth(1.0, 0.70, np.array(v)))))
                         for p, v in zip(pts, u)])
        strip(rows)
    o = new_obj("AV_Lashes", verts, faces, ["AVM_Lash"])
    fix_front(o)
    wire_rgba(o, "av_lash", cols)
    o.visible_shadow = False


def make_mole(body_bvh):
    """Small disc on the skin at MOLE_AT; returns the cage vertex used for its motion."""
    loc, nrm = front_hit(body_bvh, MOLE_SIDE * MOLE_AT[0], MOLE_AT[1])
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.0022)
    rot = Vector((0, 0, 1)).rotation_difference(nrm)
    for v in bm.verts:
        v.co = rot @ Vector((v.co.x, v.co.y, v.co.z * 0.4)) + loc + nrm * 0.0003
    me = bpy.data.meshes.new("AV_Mole")
    bm.to_mesh(me); bm.free()
    me.materials.append(mat("AVM_Mole"))
    o = bpy.data.objects.new("AV_Mole", me)
    bpy.context.scene.collection.objects.link(o)
    return MOLE_VERT


# ---------------------------------------------------------------- hair
def noise(a, b=0.0):
    v = math.sin(a * 12.9898 + b * 78.233) * 43758.5453
    return (v - math.floor(v)) * 2 - 1


def make_hair(body_bvh, eye, k):
    """Placeholder: thin scalp layer with a ragged hairline under layered locks. Part on the character's
    right (-X), long mass swept to the character's left (+X). az: 0 = front, +90 = character's left."""
    ez = eye[2]
    C = Vector((0, -0.052, ez + 0.012 * k))

    def vec(az, el):
        a, e = math.radians(az), math.radians(el)
        return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))

    def surface(d):
        hit = body_bvh.ray_cast(C + d * 0.3, -d)
        return hit[0] if hit[0] is not None else C + d * 0.08

    def hairline(az):
        aa = abs((az + 180) % 360 - 180)
        h = float(np.interp(aa, [0, 22, 42, 56, 63, 67, 75, 80, 92, 104, 116, 132, 152, 180],
                            [0.069, 0.072, 0.063, 0.045, 0.010, -0.020, -0.021, 0.019, 0.023, 0.018, -0.006, -0.040, -0.052, -0.057]))
        sa = (az + 180) % 360 - 180
        h += 0.010 * math.exp(-((sa + 17) / 8.0) ** 2)          # open triangle at the part
        h -= 0.004 * math.exp(-((sa - 2) / 6.0) ** 2)           # slight peak
        h += 0.0028 * math.sin(math.radians(az) * 29) + 0.0022 * math.sin(math.radians(az) * 47 + 1.3)
        return ez + h * k

    def shell_th(d, p, az, t):
        top = float(smooth(ez + 0.050 * k, ez + 0.105 * k, np.array(p.z)))
        low = float(smooth(ez - 0.050 * k, ez + 0.020 * k, np.array(p.z)))
        th = (0.0072 + 0.0110 * top + 0.002 * top * max(0.0, math.sin(math.radians(az)))) * (0.45 + 0.55 * low)
        th *= 0.08 + 0.92 * float(smooth(0.0, 0.22, np.array(t)))
        part = math.exp(-(((az + 180) % 360 - 180 + 17) / 7.0) ** 2) * (1 if math.cos(math.radians(az)) > 0 else 0)
        return th * (1 - 0.45 * part) * k

    NA, NE = 120, 14
    verts, faces = [], []
    for i in range(NA):
        az = 360.0 * i / NA
        zmin = hairline(az)
        lo, hi = -60.0, 86.0
        for _ in range(22):
            mid = (lo + hi) / 2
            if surface(vec(az, mid)).z < zmin: lo = mid
            else: hi = mid
        for j in range(NE):
            t = j / NE
            el = hi + (90 - hi) * t
            d = vec(az, el)
            p = surface(d)
            verts.append(p + d * shell_th(d, p, az, t))
    verts.append(surface(vec(0, 90)) + vec(0, 90) * 0.012)
    for i in range(NA):
        i2 = (i + 1) % NA
        for j in range(NE - 1):
            faces.append([i * NE + j, i2 * NE + j, i2 * NE + j + 1, i * NE + j + 1])
        faces.append([i * NE + NE - 1, i2 * NE + NE - 1, len(verts) - 1])

    def lock(cps, width, lift=0.010, flat=0.44, seed=0, n=12, m=8, root=0.45, tip=None):
        """cps: [(az, el, extra lift)], a tapered chunk lying on the scalp. The root starts under the shell.
        tip: height of the tip above the lowered brow top; the last control point's elevation is solved."""
        if tip is not None:
            target = ez - BROW_DROP + 0.0258 + tip
            a_, _, x_ = cps[-1]
            d_h = (0.0058 + lift * math.sin(math.pi * 0.92) + x_) * k
            lo, hi = -20.0, 60.0
            for _ in range(20):
                mid = (lo + hi) / 2
                d = vec(a_ + 2.5 * noise(seed, len(cps) - 1), mid + 2.0 * noise(len(cps) - 1, seed))
                if (surface(d) + d * d_h).z < target: lo = mid
                else: hi = mid
            cps = cps[:-1] + [(a_, hi, x_)]
        ctr = [(*vec(a + 2.5 * noise(seed, q), e + 2.0 * noise(q, seed)), x) for q, (a, e, x) in enumerate(cps)]
        path = catmull(ctr, n)
        pts, nrms = [], []
        for i, c in enumerate(path):
            t = i / (n - 1)
            d = Vector((c[0], c[1], c[2])).normalized()
            h = (0.0058 + lift * math.sin(math.pi * min(1.0, 0.12 + 0.80 * t)) + c[3]) * k
            p = surface(d)
            top = float(smooth(ez + 0.050 * k, ez + 0.105 * k, np.array(p.z)))
            h += 0.0045 * top * k * (1 - 0.5 * t)          # top volume
            az_ = math.degrees(math.atan2(d.x, -d.y))
            sunk = shell_th(d, p, az_, 1.0) - 0.0045 * k
            h = sunk + (h - sunk) * float(smooth(0.0, 0.30, np.array(t)))
            pts.append(p + d * h)
            nrms.append(d)
        base = len(verts)
        for i, (p, d) in enumerate(zip(pts, nrms)):
            t = i / (n - 1)
            tan = (pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized()
            side = tan.cross(d).normalized()
            up = side.cross(tan).normalized()
            w = width * k * (1.0 if width < 0.004 else 1.18) * max(0.05, (root + (1 - root) * math.sin(math.pi * min(1.0, t / 0.8))) * (1 - t ** 3.6) * (0.35 + 0.65 * min(1.0, t / 0.2)))
            for j in range(m):
                a = 2 * math.pi * j / m
                verts.append(p + side * math.cos(a) * w + up * math.sin(a) * w * flat)
        for i in range(n - 1):
            for j in range(m):
                a, b = base + i * m + j, base + i * m + (j + 1) % m
                faces.append([a, b, b + m, a + m])
        faces.append([base + j for j in range(m)][::-1])
        faces.append([base + (n - 1) * m + j for j in range(m)])

    X = 0.0
    # fringe: sweeps from the part to the character's left and ends just above the brow
    lock([(-13, 50, X), (4, 45, 0.001), (17, 29, 0.003), (24, 10, 0.002)], 0.0150, 0.010, seed=1, tip=0.004)
    lock([(-10, 60, X), (14, 52, 0.002), (32, 33, 0.004), (41, 11, 0.001)], 0.0165, 0.012, seed=2, tip=0.002)
    lock([(-13, 46, X), (-5, 39, 0.001), (5, 26, 0.002), (8, 12, 0.002)], 0.0110, 0.008, seed=3, tip=0.006)
    lock([(-6, 66, X), (26, 56, 0.002), (46, 37, 0.003), (55, 16, X)], 0.0170, 0.012, seed=4, tip=0.001)
    lock([(-14, 52, X), (10, 41, 0.003), (27, 23, 0.004), (33, 8, 0.001)], 0.0105, 0.012, seed=5, tip=0.003)
    lock([(2, 57, X), (19, 42, 0.004), (33, 22, 0.004), (42, 7, 0.001)], 0.0120, 0.009, seed=8.5, tip=0.002)
    lock([(-8, 55, X), (1, 40, 0.004), (13, 23, 0.005), (16, 8, 0.002)], 0.0115, 0.010, seed=9.5, tip=0.004)
    lock([(18, 58, X), (36, 43, 0.003), (47, 25, 0.003), (50, 11, 0.001)], 0.0130, 0.008, seed=11.5, tip=0.003)
    lock([(0, 62, X), (24, 50, 0.005), (38, 30, 0.004), (52, 20, 0.001)], 0.0150, 0.012, seed=12.5)
    lock([(-9, 50, X), (7, 40, 0.004), (20, 29, 0.003), (27, 19, 0.001)], 0.0125, 0.008, seed=13.5, tip=0.009)
    lock([(6, 54, X), (23, 41, 0.005), (37, 29, 0.003), (46, 18, 0.001)], 0.0125, 0.008, seed=14.5, tip=0.006)
    lock([(-16, 52, X), (-12, 41, 0.003), (-4, 31, 0.003), (1, 21, 0.001)], 0.0095, 0.007, seed=15.5, tip=0.007)
    lock([(-13, 44, X), (-9, 31, 0.002), (-3, 20, 0.003), (-4, 6, 0.004)], 0.0022, 0.005, flat=0.7, seed=6, tip=-0.001)
    # short side of the part
    lock([(-19, 49, X), (-28, 40, 0.001), (-38, 26, 0.002), (-40, 11, X)], 0.0120, 0.007, seed=7)
    lock([(-17, 46, X), (-20, 36, 0.001), (-24, 25, 0.002), (-28, 13, X)], 0.0080, 0.006, seed=7.5)
    lock([(-22, 56, X), (-40, 44, X), (-55, 29, X), (-61, 12, X)], 0.0120, 0.007, seed=8)
    lock([(-24, 66, X), (-48, 52, X), (-66, 34, X), (-74, 14, X)], 0.0120, 0.006, seed=9)
    # top mass, part -> left and back
    for i, (a0, e0, a1, e1, a2, e2) in enumerate((
            (-20, 72, 40, 64, 76, 30), (-35, 82, 70, 68, 100, 32), (-80, 80, 100, 66, 120, 30),
            (-10, 66, 45, 55, 66, 27), (-120, 76, 140, 60, 140, 28), (-25, 62, 20, 68, 70, 46),
            (-60, 78, 40, 76, 98, 50))):
        lock([(a0, e0, 0), ((a0 + a1) / 2, max(e0, e1) + 2, 0), (a1, e1, 0), (a2, e2, -0.002)], 0.0165, 0.007, seed=10 + i)
    # sides: down and back, tapering at the temples and above the ears
    for i, (s_, a0, e0, a1, e1) in enumerate((
            (1, 52, 46, 72, 14), (1, 66, 50, 98, 20), (1, 84, 52, 122, 14), (1, 100, 56, 140, 2),
            (-1, 44, 62, 80, 22), (-1, 62, 68, 100, 22), (-1, 88, 68, 124, 14), (-1, 104, 58, 142, 0),
            (1, 40, 50, 60, 24), (-1, 56, 44, 72, 20))):
        lock([(s_ * a0, e0, 0), (s_ * (a0 + a1) / 2, (e0 + e1) / 2 + 5, 0), (s_ * a1, e1, -0.002)], 0.0135, 0.0035, seed=20 + i)
    # cover the seam between the fringe and the side hair
    for s_ in (1, -1):
        lock([(s_ * 36, 60, 0), (s_ * 52, 44, 0.001), (s_ * 57, 22, -0.001)], 0.0150, 0.004, seed=33)
    # sideburn wedges to mid-ear
    for s_ in (1, -1):
        lock([(s_ * 64, 28, 0), (s_ * 69, 8, 0), (s_ * 71, -19, -0.002)], 0.0075, 0.002, flat=0.3, seed=31, root=0.9)
    # back: layered rows down to the nape, wisps behind the lobes
    for r, (e0, e1, e2) in enumerate(((82, 52, 26), (58, 30, 4), (34, 8, -20))):
        for i, a in enumerate(range(128 - r * 8, 240 + r * 8, 22)):
            lock([(a - 6, e0, 0), (a, e1, 0), (a + 7 * noise(i, r), e2 + 6 * noise(r, i), 0)], 0.0145, 0.0045, seed=40 + 9 * r + i)
    for i, (a, e) in enumerate(((122, -36), (134, -44), (150, -47), (170, -46), (192, -48), (212, -46), (227, -43), (238, -35))):
        lock([(a - 3, -10, -0.002), (a, (e - 10) / 2, 0), (a + 4 * noise(i, 3), e, 0.001)], 0.0062, 0.002, flat=0.35, seed=80 + i)

    o = new_obj("AV_Hair_Placeholder", verts, faces, ["AVM_Hair"])
    o.data.set_sharp_from_angle(angle=math.radians(62)) if hasattr(o.data, "set_sharp_from_angle") else None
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


# ---------------------------------------------------------------- hidden skin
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


# ---------------------------------------------------------------- build
def report_measures(co):
    v = co[:N_BODY]
    ax = np.abs(v[:, 0])

    def out(y, z):                                          # outermost skin near (y, z)
        m = (np.hypot(v[:, 1] - y, v[:, 2] - z) < 0.008) & (ax > 0.02) & (ax < 0.085)
        return float(ax[m].max()) if m.any() else float("nan")

    cheek = float(ax[(np.abs(v[:, 2] - 1.655) < 0.004) & (np.abs(v[:, 1] + 0.060) < 0.006) & (ax < 0.085)].max())
    chin = float(v[(ax < 0.006) & (v[:, 1] < -0.132) & (v[:, 2] < 1.575) & (v[:, 2] > 1.535), 2].min())
    brow = bpy.data.objects["AV_Brows"]
    print("MEASURE gonion target x %.4f y %.4f z %.4f | skin half width there %.4f" % (*GONION, out(*GONION[1:])))
    print("MEASURE bizygomatic target %.4f skin %.4f" % (BIZYGOMATIC, 2 * cheek))
    mid = [c.co.z for c in brow.data.vertices if 0.030 < abs(c.co.x) < 0.036]
    b = (min(mid) + max(mid)) / 2
    top, m_, low = HAIRLINE_Z - BROW_CENTRE_Z, BROW_CENTRE_Z - NOSE_Z, NOSE_Z - chin
    t = top + m_ + low
    print("MEASURE brow line %.4f (brow mesh mid %.4f) nose base %.4f chin %.4f hairline %.4f" % (BROW_CENTRE_Z, b, NOSE_Z, chin, HAIRLINE_Z))
    print("MEASURE thirds mm %.1f %.1f %.1f pct %.1f %.1f %.1f" % (top * 1000, m_ * 1000, low * 1000, top / t * 100, m_ / t * 100, low / t * 100))


def brow_low():
    """Measured lower edge of the left brow above the pupil."""
    o = bpy.data.objects["AV_Brows"]
    v = coords(o)
    a = np.empty(len(v) * 4, np.float32)
    o.data.color_attributes["av_brow"].data.foreach_get("color", a)
    return float(v[(np.abs(v[:, 0] - EYE_XC) < 0.003) & (a[3::4] > 0.5), 2].min())


def report_real(co, faces):
    """The person's tape measurements, printed in real millimetres (model / 0.973)."""
    r = lambda m: m / 0.973 * 1000
    v = co[:N_BODY]
    tip = v[(np.abs(v[:, 0]) < 0.002) & (v[:, 1] < -0.130) & (v[:, 2] < 1.575) & (v[:, 2] > 1.535)]
    tip_i = int(np.argmin(np.linalg.norm(v - tip[np.argmin(tip[:, 2])], axis=1)))
    tip = v[tip_i]
    adj = {}
    for i, j in {(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1])}:     # cage, base indices
        l = float(np.linalg.norm(co[i] - co[j]))
        adj.setdefault(i, []).append((j, l)); adj.setdefault(j, []).append((i, l))
    end = JAW_LOOP[0]
    dist, q = {end: 0.0}, [(0.0, end)]
    while q:
        d0, i = heapq.heappop(q)
        if i == tip_i:
            break
        for j, l in adj[i]:
            if co[j, 0] > -0.001 and d0 + l < dist.get(j, 9.0):
                dist[j] = d0 + l
                heapq.heappush(q, (d0 + l, j))
    length = dist[tip_i] + sum(float(np.linalg.norm(co[i] - co[j])) for i, j in zip(JAW_LOOP, JAW_LOOP[1:]))
    widths = []
    for wz in (1.601, 1.593, 1.583, 1.575, 1.565):
        m_ = (np.abs(v[:, 2] - wz) < 0.004) & (v[:, 1] < -0.050) & (v[:, 1] > -0.110) & (np.abs(v[:, 0]) < 0.080)
        widths.append("z %.3f: %.1f" % (wz, np.abs(v[m_, 0]).max() * 1000))
    print("REAL jaw half width, model mm: " + ", ".join(widths))
    lobe = v[(np.abs(v[:, 0]) > 0.070) & (v[:, 1] > -0.068) & (v[:, 1] < -0.035) & (v[:, 2] > 1.605) & (v[:, 2] < 1.66)]
    lobe = lobe[np.argmin(lobe[:, 2])]
    g, ram = co[JAW_LOOP[-1]], co[JAW_RAMUS]
    hl, nz = float(bpy.context.scene["av_hairline_z"]), float(bpy.context.scene["av_nose_z"])
    rows = [("hairline - brow lower edge", hl - brow_low(), "55"), ("brow lower edge - nose base", brow_low() - nz, "57.5"),
            ("nose base - chin", nz - tip[2], "agrees"), ("hairline - chin", hl - tip[2], "agrees"),
            ("taper starts above chin bottom", JAW_HOLD_Z - tip[2], "30"), ("corner - chin tip along edge", length, "120"),
            ("lobe bottom - corner", float(np.linalg.norm(np.abs(lobe) - np.abs(g))), "20")]
    for name, m, his in rows:
        print("REAL %-32s model %6.1f mm  real %6.1f mm  person %s" % (name, m * 1000, r(m), his))
    bend = np.array((lobe[1] - (lobe[2] - 1.601) / math.tan(math.radians(RAMUS_DEG)), 1.601))
    b = float(np.linalg.norm((bend[0] - lobe[1], bend[1] - lobe[2])))
    print("REAL %-32s model %6.1f mm  real %6.1f mm  person 20 (computed from RAMUS_DEG)" % ("lobe bottom - start of bend", b * 1000, r(b)))
    print("REAL ramus edge lobe to mid ramus %.0f deg from horizontal (person 60); lobe z %.4f y %.4f; corner y %.4f z %.4f" % (
        math.degrees(math.atan2(lobe[2] - ram[2], abs(ram[1] - lobe[1]))), lobe[2], lobe[1], g[1], g[2]))


def build(full_body=False):
    h = mpfb_base()
    base = symmetrize(coords(h))
    faces = [list(p.vertices) for p in h.data.polygons]
    L = landmarks(base)
    base = base + smoothing_offset(base, faces, L)     # creases removed before the warp
    styled = stylize(base, L)
    k, origin = normaliser(styled)
    pre = (styled - origin) * k
    shaped = sculpt(pre)
    shaped += relax_offset(shaped, faces)
    final = head_scale(shaped)
    final += judge2_offset(final)
    final += youth_offset(final, faces)
    before = final.copy()
    final += judge3_offset(final)
    final = relax_corners(before, final, faces)
    final = smooth_lip_border(final, faces)
    final += jaw_offset(final, faces)
    final = depth_offset(final, faces)
    final = judge4_offset(final, faces)
    if V_["LID_OPEN"]:
        final += lid_open(final)
    weights, joints = rig_data(h, final)
    final = symmetrize(arm_pose(final, weights, joints))
    w = corner_weight(np.abs(final[:, 0]), final[:, 2]) * smooth(-0.138, -0.143, final[:, 1]) * (final[:, 0] > 0.008)
    w[N_BODY:] = 0
    final[:, 2] += SMILE_ASYM * w
    SMILE_LIFT[:] = SMILE_ASYM * w[:N_BODY]                  # paint() works in the mirrored face
    bpy.data.objects.remove(h)

    v, bfaces, i_body = subset(final, faces, [(0, N_BODY - 1)])
    assert len(i_body) == N_BODY and i_body[-1] == N_BODY - 1
    if V_["CHARM"]:
        w_ = gauss(np.c_[np.abs(final[:, 0]), final[:, 1], final[:, 2]], (0.072, -0.051, 1.651), (0.012, 0.007, 0.007))
        w_[N_BODY:] = 0
        final = laplacian(final, faces, w_, 8)
        v = final[:N_BODY].copy()
    # the un-subdivided cage first: clothes and the hidden-face cull are decided on it
    cage = new_obj("AV_Body", v, bfaces, ["AVM_Skin"])
    make_clothes(cage, final)
    keep = np.arange(N_BODY) if full_body else cull_hidden(cage)
    cage.name = cage.data.name = "AV_Body_Cage"
    # the body everything else is built on: face and ears subdivided once (cage vertices keep their order)
    sel = []
    for f_ in bfaces:
        c = v[f_].mean(0)
        sel.append(bool(V_["SUBDIV"] and v[f_][:, 2].min() > 1.522 and not (c[1] > -0.005 and c[2] > 1.62)))
    op, count, sfaces, parent, epoint = subdivide(v, bfaces, sel)
    body = new_obj("AV_Body", apply_op(op, count, v), sfaces, ["AVM_Skin"])
    body.data.name = "AV_Body"
    v, f, i_teeth = subset(final, faces, [(14992, 15127)])
    new_obj("AV_Teeth", v, f, ["AVM_Teeth"])
    v, f, i_tongue = subset(final, faces, [(13380, 13605)])
    new_obj("AV_Tongue", v, f, ["AVM_Tongue"])

    el = pre[14598:14670]
    centre = (el.min(0) + el.max(0)) / 2
    radius = (el[:, 0].max() - el[:, 0].min()) / 2 * 0.985
    eye_y = el[:, 1].min() + radius + 0.0026
    eye = head_scale(np.array([(abs(centre[0]) + 0.0027, eye_y, centre[2])]))[0]
    brow_eye = eye.copy()                                    # the brows do not follow the eyes inwards
    eye = np.array((EYE_XC, eye[1] + EYE_DEPTH, eye[2]))
    radius *= HEAD_SCALE
    for side, name in ((1, "AV_Eye_L"), (-1, "AV_Eye_R")):
        make_eye(name, eye * (side, 1, 1) - (0, 0, EYE_DROP), radius, side)

    bvh = bvh_of(body)
    make_brows(bvh, brow_eye - (0, 0, BROW_DROP), HEAD_SCALE)
    mole_vert = make_mole(bvh)
    make_hair(bvh, eye, HEAD_SCALE)
    paint(body, faces, brow_eye, op, count, epoint)
    make_lashes(bvh)
    eye_c = eye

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

    # ---- variant warp, last, over everything alike
    EYE_PIVOT[:] = (EYE_XC - 0.002, -0.1505, float(eye[2]) - EYE_DROP)
    rest_a = {o.name: coords(o) for o in bpy.data.objects if o.type == "MESH"}
    for o in bpy.data.objects:
        if o.type == "MESH":
            new_co = warp(rest_a[o.name], o.name.startswith("AV_Eye"))
            if o.name == "AV_Mole":
                new_co = rigid(rest_a[o.name])
            o.data.vertices.foreach_set("co", new_co.astype(np.float32).ravel())
            o.data.update()
    full_mesh = bpy.data.meshes.get("AV_Body_Full")
    if full_mesh:
        c_ = np.array([q.co for q in full_mesh.vertices])
        full_mesh.vertices.foreach_set("co", warp(c_).astype(np.float32).ravel())
    if not V_["SUBDIV"]:
        bpy.data.objects.remove(cage)
    else:
        cage.hide_render = True
        cage.hide_viewport = True
    final_w = warp(final)
    zw = lambda z_, y_=-0.14: float(warp(np.array([(0.0, y_, z_)]))[0, 2])
    bpy.context.scene["av_hairline_z"] = zw(HAIRLINE_Z, -0.12)
    bpy.context.scene["av_nose_z"] = zw(NOSE_Z, -0.165)
    bpy.context.scene["av_variant"] = VARIANT
    report_measures(final_w)
    report_real(final_w, bfaces)
    i_body = keep

    np.savez_compressed(os.path.join(OUT, "body_maps.npz"), base_full=base, styled_full=final_w,
                        AV_Body=i_body, mole_vert=mole_vert, AV_Teeth=i_teeth, AV_Tongue=i_tongue,
                        scale=k, origin=origin, params=json.dumps(dict(S=S, MACROS=MACROS, RACE=RACE, TARGETS=TARGETS)),
                        # posing: shapes are added in variant-A space, then warp()-ed (see posed_coords)
                        variant=VARIANT, rest_a=final, sub_a=rest_a["AV_Body"], sub_keep=sub_keep,
                        op_rows=op[0], op_cols=op[1], op_vals=op[2], op_count=count, eye_pivot=np.array(EYE_PIVOT),
                        **{"a_" + n: rest_a[n] for n in ("AV_Brows", "AV_Lashes", "AV_Mole")})
    return dict(base=base, L=L, k=k, eye=eye_c, final=final_w, faces=faces)


# vertex-loop waypoints (+X side) of the vermilion border, centre to corner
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


def corner_weight(ax, z):
    return np.exp(-((ax - 0.0262) / 0.0085) ** 2 - ((z - 1.6092) / 0.0065) ** 2)


def smooth_lip_border(co, faces):
    """Even out the border loops so the colour edge is a clean curve (vertex positions only, both sides)."""
    out = co.copy()
    for p in lip_paths(co, faces):
        line = co[p].copy()
        for _ in range(4):
            line[1:-1, 2] = 0.25 * line[:-2, 2] + 0.5 * line[1:-1, 2] + 0.25 * line[2:, 2]
        for i, q in zip(p, line):
            mirror = int(np.argmin(np.linalg.norm(co[:N_BODY] - co[i] * (-1, 1, 1), axis=1)))
            out[i, 2] = out[mirror, 2] = q[2]
    # M-shaped upper lip, after smoothing so that it survives
    ax = np.abs(out[:, 0])
    m = np.interp(ax, [0.0, 0.003, 0.0065, 0.0095, 0.013, 0.017], [-0.0008, -0.0003, 0.0008, 0.0007, 0.0002, 0.0]) \
        * np.exp(-((out[:, 2] - 1.6163) / 0.0026) ** 2) * smooth(-0.152, -0.158, out[:, 1])
    m[N_BODY:] = 0
    out[:, 2] += m
    # close the pinholes left at the mouth corners
    pin = np.exp(-((ax - 0.0250) / 0.0022) ** 2 - ((out[:, 2] - 1.6082) / 0.0014) ** 2) \
        * smooth(1.6094, 1.6088, out[:, 2]) * smooth(-0.140, -0.145, out[:, 1])
    pin[N_BODY:] = 0
    out[:, 2] += 0.0009 * pin
    # corners up a little: still neutral
    out[:, 2] += (CORNER_LIFT - MOUTH_CORNER_DROP) * corner_weight(np.abs(out[:, 0]), out[:, 2]) * smooth(-0.138, -0.143, out[:, 1]) \
        * (np.arange(len(out)) < N_BODY)
    return out


def inside(poly, x, z):
    hit = False
    for (x1, z1), (x2, z2) in zip(poly, poly[1:] + poly[:1]):
        if (z1 > z) != (z2 > z) and x < x1 + (z - z1) * (x2 - x1) / (z2 - z1):
            hit = not hit
    return hit


def paint(body, faces, eye, op, count, epoint):
    """Skin colour variation (point colour "av_color"), skin roughness ("av_rough"), and lips as a
    face material slot so their edge stays crisp ("av_lip" shades the lip towards the slit)."""
    from bl_ext.user_default.mpfb.services.locationservice import LocationService
    co = coords(body)
    n_ = len(co)
    co[:, 2] -= apply_op(op, count, SMILE_LIFT)
    z = co[:, 2]
    P = np.c_[np.abs(co[:, 0]), co[:, 1], co[:, 2]]
    mags = {}
    for part in ("upperlip", "lowerlip"):
        path = os.path.join(LocationService.get_mpfb_data("targets"), "mouth/mouth-%s-volume-incr.target.gz" % part)
        mag = np.zeros(N_BODY)
        for line in gzip.open(path, "rt"):
            w = line.split()
            if len(w) == 4 and not line.startswith("#") and int(w[0]) < N_BODY:
                mag[int(w[0])] = np.linalg.norm([float(v) for v in w[1:]])
        mags[part] = apply_op(op, count, mag / mag.max())
    lip = np.maximum(mags["upperlip"], mags["lowerlip"])
    top, bottom = lip_paths(co, faces)
    outline = [(abs(co[i, 0]), co[i, 2]) for i in top + bottom[::-1]]

    col = np.tile(np.array(srgb("D89374")[:3]), (n_, 1))            # warm peach, a little pink

    def blend(hex_, w):
        col[:] = col + (np.array(srgb(hex_)[:3]) - col) * np.clip(w, 0, 1)[:, None]

    # blush high on the apples of the cheeks, a little on the nose tip, ears and chin
    blush = gauss(P, (0.042, -0.145, 1.6545), (0.018, 0.040, 0.0130))
    tip = gauss(P, (0.0, -0.178, 1.6465), (0.0115, 0.014, 0.0100))
    ear = smooth(0.070, 0.082, P[:, 0]) * smooth(-0.085, -0.060, co[:, 1]) * smooth(1.595, 1.615, z) * smooth(1.715, 1.695, z)
    chin = gauss(P, (0.0, -0.152, 1.5700), (0.016, 0.020, 0.010))
    blend("CC5246", np.maximum.reduce([0.34 * blush, 0.30 * tip, 0.34 * ear, 0.12 * chin]))
    beard = np.maximum(gauss(P, (0.0, -0.140, 1.572), (0.040, 0.050, 0.020)),
                       gauss(P, (0.0, -0.165, 1.6205), (0.022, 0.022, 0.0050)))
    beard = np.maximum(beard, 0.7 * gauss(P, (0.052, -0.095, 1.578), (0.020, 0.050, 0.022)))
    blend("8E7A70", 0.055 * beard * (1 - smooth(0.05, 0.30, lip)))
    # soft shade under the brow hairs, lid crease, lid rim
    at = brow_shape(eye - (0, 0, BROW_DROP), HEAD_SCALE)
    zc, th = at(P[:, 0])
    w = np.exp(-((z - zc) / (th * 0.42)) ** 2) * smooth(BROW_IN - 0.001, BROW_IN + 0.009, P[:, 0]) \
        * smooth(BROW_OUT + 0.001, BROW_OUT - 0.008, P[:, 0]) * smooth(-0.11, -0.13, co[:, 1])
    blend("8A4E3A", 0.18 * w)
    across = smooth(0.017, 0.024, P[:, 0]) * smooth(0.051, 0.043, P[:, 0]) * smooth(-0.130, -0.140, co[:, 1])
    zl = lid_line(P[:, 0])
    blend("95533C", 0.60 * np.exp(-((z - zl - CREASE_ABOVE) / 0.0009) ** 2) * across)
    # nostrils: dark, soft edged, on the recessed vertices (6 x 4 mm)
    r_ = np.hypot((P[:, 0] - NOSTRIL_X - 0.0003) / 0.0030, (co[:, 1] + 0.1668) / 0.0032)
    facing_down = smooth(-0.15, -0.55, np.array([v.normal.z for v in body.data.vertices]))
    blend("4A2620", facing_down * smooth(1.45, 0.75, r_) * smooth(0.0050, 0.0030, np.abs(z - 1.6415)))
    # deep-set, hooded orbit: a faint shade between the brow and the upper lid
    blend("B46450", 0.14 * gauss(P, (0.026, -0.156, 1.6915), (0.017, 0.022, 0.0050)))
    border = set(top) | set(bottom)
    for path in (top, bottom):                                           # the loop now has a point on every edge
        border |= {epoint[e] for e in ((min(a, b), max(a, b)) for a, b in zip(path, path[1:])) if e in epoint}
    border |= {int(np.argmin(np.linalg.norm(co - co[i] * (-1, 1, 1), axis=1))) for i in border}
    adj = [[] for _ in range(n_)]
    for e in body.data.edges:
        i, j = e.vertices
        l = float(np.linalg.norm(co[i] - co[j]))
        adj[i].append((j, l)); adj[j].append((i, l))
    dist = np.full(n_, 1.0)
    queue = [(0.0, i) for i in border]
    for _, i in queue:
        dist[i] = 0.0
    heapq.heapify(queue)
    while queue:
        d0, i = heapq.heappop(queue)
        for j, l in adj[i]:
            if d0 + l < dist[j] and d0 + l < 0.006:
                dist[j] = d0 + l
                heapq.heappush(queue, (d0 + l, j))
    # 2.5 mm soft blend centred on the border loop, the same value in both slots so there is no seam
    lip_faces = []
    for p in body.data.polygons:
        c = co[list(p.vertices)].mean(0)
        if c[1] < -0.140 and inside(outline, abs(c[0]), c[2]):
            lip_faces.append(p)
    within = np.zeros(n_, bool)
    within[[v for p in lip_faces for v in p.vertices]] = True
    # the visible lip reaches past the mesh loop, out to LIP_Z at the middle and tapering into the corners
    edge = []
    for path, target in ((top, LIP_Z[0]), (bottom, LIP_Z[1])):
        q = sorted((abs(co[i, 0]), co[i, 2]) for i in path)
        xq, zq = np.array(q).T
        edge.append(np.interp(P[:, 0], xq, zq) + (target - zq[0]) * smooth(0.0265, 0.0070, P[:, 0]))
    soft = smooth(-0.0015, 0.0013, np.minimum(edge[0] - z, z - edge[1])) * smooth(0.0285, 0.0250, P[:, 0]) \
        * smooth(-0.146, -0.153, co[:, 1])
    loop = np.where(within, 0.62 + 0.38 * smooth(0.0, 0.0017, dist), 0.62 * smooth(0.0028, 0.0, dist))
    wing = np.maximum.reduce([gauss(P, c, (0.0016, 0.0045, 0.0024)) for c in
                              ((0.0148, -0.1590, 1.6385), (0.0148, -0.1590, 1.6430), (0.0128, -0.1603, 1.6472))])
    blend("9A4636", 0.34 * wing)                                  # the fold where each nose wing meets the cheek
    lipw = np.maximum(loop, 0.92 * soft)
    blend("B96759", lipw)
    # satin skin, a little glossier on the nose and glossier still on the lips; one field, so no seam between slots
    rough = 0.52 - 0.12 * gauss(P, (0.0, -0.172, 1.650), (0.014, 0.022, 0.022)) - 0.11 * np.clip(lipw, 0, 1)
    r = body.data.attributes.new("av_rough", "FLOAT", "POINT")
    r.data.foreach_set("value", rough.astype(np.float32))
    a = body.data.color_attributes.new("av_color", "FLOAT_COLOR", "POINT")
    a.data.foreach_set("color", np.c_[col, np.ones(n_)].astype(np.float32).ravel())
    lipcol = col.copy()
    line = 1.6092 + (CORNER_LIFT - MOUTH_CORNER_DROP) * corner_weight(P[:, 0], z)
    slit = np.exp(-((z - line) / 0.0012) ** 2) * smooth(0.0285, 0.0245, P[:, 0])
    lipcol += (np.array(srgb("8A4A44")[:3]) - lipcol) * slit[:, None]
    a = body.data.color_attributes.new("av_lip", "FLOAT_COLOR", "POINT")
    a.data.foreach_set("color", np.c_[lipcol, np.ones(n_)].astype(np.float32).ravel())

    def wire(m, layer, rough_layer=None):
        nt = m.node_tree
        n = nt.nodes.new("ShaderNodeVertexColor"); n.layer_name = layer
        nt.links.new(n.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
        if rough_layer:
            n = nt.nodes.new("ShaderNodeAttribute"); n.attribute_name = rough_layer
            nt.links.new(n.outputs["Fac"], nt.nodes["Principled BSDF"].inputs["Roughness"])

    wire(body.data.materials[0], "av_color", "av_rough")
    for name in ("AVM_Lip",):
        body.data.materials.append(mat(name))
    wire(body.data.materials[1], "av_lip", "av_rough")
    for m in body.data.materials:
        # a little light under the skin. glTF drops it, so the warmth itself is in the colour above
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Subsurface Weight"].default_value = SSS_WEIGHT
        b.inputs["Subsurface Radius"].default_value = (1.0, 0.45, 0.25)
        b.inputs["Subsurface Scale"].default_value = SSS_SCALE
    for p in lip_faces:
        p.material_index = 1


# ---------------------------------------------------------------- render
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


def clay():
    """Neutral grey materials except hair, brows, lashes and irises (render only, after saving)."""
    body = bpy.data.objects["AV_Body"]
    for layer, g in (("av_color", 0.36), ("av_lip", 0.27)):
        a = body.data.color_attributes[layer]
        a.data.foreach_set("color", np.tile((g, g, g, 1.0), len(a.data)).astype(np.float32))
    keep = ("AVM_Hair", "AVM_Brow", "AVM_Lash", "AVM_Iris", "AVM_Pupil", "AVM_Glint", "AVM_Mole")
    for m in bpy.data.materials:
        if m.name in keep:
            continue
        g = {"AVM_EyeWhite": 0.5, "AVM_Tank": 0.10, "AVM_Denim": 0.17, "AVM_ShoeDark": 0.08}.get(m.name, 0.36)
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Subsurface Weight"].default_value = 0.0
        if m.name not in ("AVM_Skin", "AVM_Lip"):
            b.inputs["Base Color"].default_value = (g, g, g, 1)
        if m.name != "AVM_Skin":
            b.inputs["Roughness"].default_value = 0.6


def colour_pass(cam, V):
    """Colour preview with the materials as saved."""
    for n in ("face_front", "face_34", "face_profile", "body_34"):
        shoot(cam, os.path.join(OUT, "renders", "color_%s.png" % n), **V[n])


def views(eye):
    face = (0, eye[1] + 0.07, eye[2] - 0.012)
    body = (0, 0, 0.91)
    V = {}
    for n, az in (("face_front", 0), ("face_34", 35), ("face_profile", 90)):
        V[n] = dict(target=face, az=az, dist=1.25, lens=120)
    V["face_34_photo4"] = dict(target=face, az=-35, dist=1.25, lens=120, flip=True)
    for n, az in (("body_front", 0), ("body_34", 35), ("body_profile", 90), ("body_back", 180)):
        V[n] = dict(target=body, az=az, dist=4, ortho=1.95)
    return V


def main():
    global OUT, VARIANT
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--variant" in argv:
        VARIANT = argv[argv.index("--variant") + 1]
        V_.update(VARIANTS[VARIANT])
    if "--out" in argv:
        OUT = os.path.abspath(argv[argv.index("--out") + 1])
    elif VARIANT != "C":
        OUT = os.path.join(DATA, "variants", VARIANT)
    os.makedirs(os.path.join(OUT, "renders"), exist_ok=True)
    R = build("--full-body" in argv)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "body.blend"), compress=True)
    tris = {o.name: sum(len(p.vertices) - 2 for p in o.data.polygons)
            for o in bpy.data.objects if o.type == "MESH"}
    zs = [v.co.z for v in bpy.data.objects["AV_Body"].data.vertices]
    print("TRIS", json.dumps(tris), "total", sum(tris.values()))
    print("BODY z", round(min(zs), 4), round(max(zs), 4))
    if "--no-render" in argv:
        return
    cam = setup_render()
    V = views(R["eye"])
    if "--expr" not in argv and "--views" not in argv:
        colour_pass(cam, V)
    clay()
    if "--expr" in argv:
        expression_test(R, cam, V)
        return
    want = argv[argv.index("--views") + 1].split(",") if "--views" in argv else list(V)
    for n in want:
        shoot(cam, os.path.join(OUT, "renders", n + ".png"), **V[n])


EXPRESSIONS = {
    "neutral": {},
    "smile": {"mouthSmileLeft": 0.68, "mouthSmileRight": 0.55, "cheekSquintLeft": 0.8, "cheekSquintRight": 0.65,
              "eyeSquintLeft": 0.3, "eyeSquintRight": 0.3, "jawOpen": 0.11},
    "wink": {"eyeBlinkLeft": 1.0, "mouthSmileLeft": 0.95, "mouthSmileRight": 0.6, "cheekSquintLeft": 0.3,
             "browOuterUpRight": 0.35},
    "surprise": {"browInnerUp": 1.0, "browOuterUpLeft": 1.0, "browOuterUpRight": 1.0, "eyeWideLeft": 0.9,
                 "eyeWideRight": 0.9, "jawOpen": 0.5, "viseme_O": 0.3},
    "blink": {"eyeBlinkLeft": 1.0, "eyeBlinkRight": 1.0},
    "jaw": {"jawOpen": 1.0},
    "viseme": {"viseme_O": 1.0},
}


def pose(R, weights):
    """Put the loaded scene into an expression: face-unit targets through the styling warp, on the un-warped
    (variant A) coordinates, then warp() again. Brows and mole ride on the skin, lashes follow blink_delta."""
    base, L, k = R["base"], R["L"], R["k"]
    maps = np.load(os.path.join(OUT, "body_maps.npz"))
    V_.update(VARIANTS[str(maps["variant"])])          # warp() needs the same settings as the build
    EYE_PIVOT[:] = maps["eye_pivot"]
    rest = maps["rest_a"]
    delta = np.zeros_like(base)
    for n, w in weights.items():
        if n.startswith("eyeBlink"):
            continue
        for line in open(glob.glob(os.path.join(DATA, "packs/*/targets/*/%s.target" % n))[0]):
            p = line.split()
            if len(p) == 4 and not line.startswith("#"):
                # .target offsets are in MakeHuman units with Y up
                delta[int(p[0])] += w * np.array((float(p[1]) * 0.1, -float(p[3]) * 0.1, float(p[2]) * 0.1))
    full = styled_delta(base, delta, L, k) if delta.any() else np.zeros_like(rest)
    if weights.get("jawOpen"):
        full = jaw_fix(rest, full, R["faces"])
    sides = [s_ for s_, n in ((1, "eyeBlinkLeft"), (-1, "eyeBlinkRight")) if weights.get(n)]
    closed = blink_delta(rest)
    for s_ in sides:            # the lids take the closing shape; the rest of the face keeps the expression (soft edge)
        z_, ax_ = rest[:, 2], np.abs(rest[:, 0])
        a_ = smooth(1.660, 1.672, z_) * smooth(1.700, 1.692, z_) * smooth(0.028, 0.020, np.abs(ax_ - EYE_XC)) \
            * (np.sign(rest[:, 0]) == s_) * (np.arange(len(rest)) < N_BODY)
        full = full * (1 - a_)[:, None] + closed * (np.sign(rest[:, 0]) == s_)[:, None] * (np.arange(len(rest)) < N_BODY)[:, None]
    op = (maps["op_rows"], maps["op_cols"], maps["op_vals"])
    count, sub_keep, sub_a = int(maps["op_count"]), maps["sub_keep"], maps["sub_a"]
    dsub = apply_op(op, count, full[:N_BODY])[sub_keep]

    def set_(name, co):
        o = bpy.data.objects[name]
        o.data.vertices.foreach_set("co", warp(co).astype(np.float32).ravel())
        o.data.update()
    set_("AV_Body", sub_a + dsub)
    for n in ("AV_Teeth", "AV_Tongue"):
        set_(n, rest[maps[n]] + full[maps[n]])
    mole = rigid(maps["a_AV_Mole"] + full[maps["mole_vert"]])
    bpy.data.objects["AV_Mole"].data.vertices.foreach_set("co", mole.astype(np.float32).ravel())
    bpy.data.objects["AV_Mole"].data.update()
    brows = maps["a_AV_Brows"]
    set_("AV_Brows", brows + transfer(brows, sub_a, dsub))
    lashes = maps["a_AV_Lashes"]
    move = transfer(lashes, sub_a, dsub)
    bd = blink_delta(lashes)
    for s_ in sides:
        side = np.sign(lashes[:, 0]) == s_
        move[side] = bd[side]
    set_("AV_Lashes", lashes + move)


def expression_test(R, cam, V):
    """Render the expressions on the unsaved scene to see that they still work."""
    for label, weights in EXPRESSIONS.items():
        pose(R, weights)
        shoot(cam, os.path.join(OUT, "renders", "expr_%s.png" % label), **V["face_front"])
    pose(R, {})


if __name__ == "__main__":
    main()
