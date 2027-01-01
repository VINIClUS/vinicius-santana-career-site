"""The head's seed shape: MPFB with the head macros and targets plus the old broad warps. The head in the avatar is
`seed + head_shape.npz offset`, and only what is above the neck ring is used (the body is built on its own, so it can
change without moving the head). Frozen: change it only together with head_shape.py.
"""
import numpy as np

N_BODY = 13380         # base-mesh vertices [0, N_BODY) are the body; the rest are helpers/joints
K = 0.9185533878136669                          # MPFB units -> avatar metres (frozen: the head must not rescale the body)
LEG_STRETCH, NECK_THICK, TORSO_HEAD_SCALE = 1.035, 0.03, 1.14
HEAD_SCALE, NECK_Z = 0.95, 1.505                # final scale above the neck; the body below is stretched back up
HEAD_DROP = (1.80 - NECK_Z) * (1 - HEAD_SCALE)


MACROS = dict(gender=1.0, age=0.5, muscle=0.92, weight=0.55, proportions=0.95, height=0.6)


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


# ---------------------------------------------------------------- seed warps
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


