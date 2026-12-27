"""Body shape of the avatar: writes avatar/data/body_shape.npz, the per-vertex offsets (all 19158 MPFB vertices, A rest
pose, metres) over "Step A", the MPFB-only body that body.py rebuilds by itself. Needed only to re-make the shape; the
avatar builds without the scan.

    B=avatar/scripts/blender.sh; W=avatar/work/body/shape
    $B --python avatar/scripts/body.py -- --dump-body $PWD/$W/in.npz
    $B <bundle>/human_base_meshes_bundle.blend --python avatar/scripts/scan_export.py -- $PWD/$W/scan.npz
    <python with numpy, scipy, trimesh> avatar/scripts/body_shape.py

Stages: fit the MPFB topology to the CC0 scan (skeleton match, then trimesh nricp_amberg); re-proportion; blend 60 %
with Step A; rest pose; knee joint; shoulders, trapezius, clavicle and neck; neutral pelvis.
"""
import json
import os
import sys

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import body_measure as bm
import neck_ring
from mpfb_np import (N_ALL, N_BODY, RIG, ROOT, WEIGHTS, arms, between, branch, cube, joints, lbs, rot,
                     sym, target, under)

WORK = os.path.join(ROOT, "avatar/work/body/shape")
OUT = os.path.join(os.environ.get("AV_BODY_DATA") or os.path.join(ROOT, "avatar/data"), "body_shape.npz")

SCAN_BLEND = 0.6                    # share of the scan fit in the result (below the neck, not on hands and feet)
ARM_ANGLE, ELBOW, ANKLE_GAP = 40.0, 12.0, 0.300
KNEE_BACK = 0.010                   # the knee joint moves this much back inside the leg
# shoulder top line in the front view (|x|, z) from the side of the neck to the acromion and over the deltoid
TRAP_X = (0.070, 0.080, 0.100, 0.130, 0.160, 0.180, 0.200)
TRAP_Z = (1.527, 1.523, 1.515, 1.503, 1.491, 1.483, 1.478)
NECK_GIRTH = 0.388
DELTOID = 0.008                     # extra side volume of the deltoid                  # at the narrowest section below the ring

d_in = np.load(os.path.join(WORK, "in.npz"))
A0, PLAIN, HEAD = d_in["a"], d_in["plain"], d_in["head"]
FACES = [list(map(int, f)) for f in np.split(d_in["fv"], np.cumsum(d_in["fs"])[:-1])]
BF = np.array([f for f in FACES if max(f) < N_BODY])
EDGES = np.unique(np.sort(np.concatenate([BF[:, [i, (i + 1) % 4]] for i in range(4)]), 1), axis=0)


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def floor(c):
    c = c.copy()
    c[:, 2] -= c[:N_BODY, 2].min()
    return c


def normals(co):
    q = co[BF]
    fn = np.cross(q[:, 2] - q[:, 0], q[:, 3] - q[:, 1])
    n = np.zeros((N_BODY, 3))
    for i in range(4):
        np.add.at(n, BF[:, i], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


def relax(co, w, iters, mu=-0.53):
    """Taubin smoothing of the skin where w > 0 (does not shrink); helpers untouched."""
    out = co.copy()
    deg = np.bincount(EDGES.ravel(), minlength=N_BODY)[:N_BODY]
    ids = w > 0
    for k in range(iters * 2):
        acc = np.zeros((N_BODY, 3))
        np.add.at(acc, EDGES[:, 0], out[EDGES[:, 1]])
        np.add.at(acc, EDGES[:, 1], out[EDGES[:, 0]])
        d = acc[ids] / deg[ids, None] - out[:N_BODY][ids]
        out[:N_BODY][ids] += d * w[ids, None] * (0.5 if k % 2 == 0 else mu)
    return out


# ---------------------------------------------------------------- scan fit
def scan_fit():
    """MPFB topology on the scan, in the avatar rest pose (cached: it depends only on the neutral MPFB and the scan)."""
    cache = os.path.join(WORK, "fit.npz")
    if os.path.exists(cache) and os.path.getmtime(cache) > os.path.getmtime(os.path.join(WORK, "in.npz")):
        return np.load(cache)["co"]
    import trimesh
    H = np.load(os.path.join(WORK, "scan.npz"))
    hv, HF = H["v"], H["F"]
    # joints of the scan, read off its sections
    JH = {k: np.array(v) for k, v in {"upperarm01.L": (.195, .02, 1.435), "lowerarm01.L": (.305, .0, 1.175),
                                      "wrist.L": (.40, -.06, .945), "upperleg01.L": (.095, -.01, .91),
                                      "lowerleg01.L": (.155, .01, .47), "foot.L": (.185, .06, .09),
                                      "head": (0, -.02, 1.585)}.items()}
    S, E, W = JH["upperarm01.L"], JH["lowerarm01.L"], JH["wrist.L"]
    for n, axis in (("lowerarm01.L", W - S), ("wrist.L", W - E), ("lowerleg01.L", bm.UP), ("foot.L", bm.UP)):
        l = bm.girth(hv, HF, JH[n], axis)[1]
        JH[n] = (l.max(0) + l.min(0)) / 2
    S, E, W, h, k = [JH[n] for n in ("upperarm01.L", "lowerarm01.L", "wrist.L", "upperleg01.L", "lowerleg01.L")]
    src = PLAIN * (1.8 / PLAIN[:N_BODY, 2].max())
    J = joints(src)
    chains = [("upperarm01", "lowerarm01"), ("lowerarm01", "wrist"), ("wrist", None),
              ("upperleg01", "lowerleg01"), ("lowerleg01", "foot"), ("foot", None)]
    out, tot = np.zeros_like(src), np.zeros(N_ALL)
    zs = [J["upperleg01.L"][0][2], J["upperarm01.L"][0][2], J["head"][0][2]]
    zt = [h[2], S[2], JH["head"][2]]
    torso = src.copy()
    torso[:, 2] = np.interp(src[:, 2], [0] + zs + [1.8], [0] + zt + [zt[2] + 1.8 - zs[2]])
    for side, m in ((".L", 1), (".R", -1)):
        prev = np.eye(3)
        for r, nx in chains:
            a0 = J[r + side][0]
            a1 = JH[r + ".L"] * (m, 1, 1)
            if nx:
                b0, b1 = J[nx + side][0], JH[nx + ".L"] * (m, 1, 1)
                u = (b0 - a0) / np.linalg.norm(b0 - a0)
                R, sc = between(b0 - a0, b1 - a1), np.linalg.norm(b1 - a1) / np.linalg.norm(b0 - a0)
            else:
                u, sc, R = np.array((0, 0, 1.0)), 1.0, prev if r == "wrist" else np.eye(3)
            prev = R
            w = sum(WEIGHTS[b] for b in RIG if under(b, r + side) and not (nx and under(b, nx + side)))
            d = src - a0
            p = d + np.outer(d @ u, u) * (sc - 1)
            out += w[:, None] * (p @ R.T + a1)
            tot += w
    rest = np.clip(1 - tot, 0, None)
    out += rest[:, None] * torso
    out /= (tot + rest)[:, None]
    posed = sym(out)
    hand = branch("wrist.L") + branch("wrist.R")
    foot = branch("foot.L") + branch("foot.R")
    z = posed[:N_BODY, 2]
    keep = (z < 1.545) & (hand[:N_BODY] < .5) & (foot[:N_BODY] < .5) & ~((z > 1.5) & (posed[:N_BODY, 1] < -.075))
    f = BF[keep[BF].all(1)]
    used = np.unique(f)
    rm = -np.ones(N_BODY, int)
    rm[used] = np.arange(len(used))
    fq = rm[f]
    sm = trimesh.Trimesh(posed[used], np.r_[fq[:, [0, 1, 2]], fq[:, [0, 2, 3]]], process=False)
    tm = trimesh.Trimesh(hv, np.r_[HF[:, [0, 1, 2]], HF[:, [0, 2, 3]]], process=False)
    r = trimesh.registration.nricp_amberg(
        sm, tm, steps=[(.05, 0, .5, 3), (.01, 0, .5, 3), (.003, 0, .3, 3), (.001, 0, .1, 3), (.0004, 0, 0, 3)],
        distance_threshold=.06, use_faces=False)
    d = np.zeros((N_ALL, 3))
    d[used] = np.asarray(r) - posed[used]
    # carry the offsets to the parts left out of the fit by harmonic diffusion
    alle = np.unique(np.sort(np.concatenate([BF[:, [i, (i + 1) % 4]] for i in range(4)]), 1), axis=0)
    deg = np.bincount(alle.ravel(), minlength=N_ALL)
    fixed = np.zeros(N_ALL, bool)
    fixed[used] = True
    free = ~fixed & (deg > 0)
    for _ in range(400):
        acc = np.zeros_like(d)
        np.add.at(acc, alle[:, 0], d[alle[:, 1]])
        np.add.at(acc, alle[:, 1], d[alle[:, 0]])
        d[free] = acc[free] / deg[free, None]
    fit = floor(sym(posed + d))
    res = cKDTree(hv).query(fit[used])[0] * 1000
    print("scan fit: distance to scan points mm p50/p95/max", np.percentile(res, [50, 95, 100]).round(1))
    # re-proportion the height (arms and head ride rigidly), then the girth targets
    J = joints(fit)
    H, hz = fit[:N_BODY, 2].max(), J["head"][0][2]
    knots = [(0, 0), (.09, .09), (.455, .495), (.80, .858), (1.09, 1.118), (1.42, 1.442), (1.49, 1.514),
             (hz, 1.8 - (H - hz)), (H + .1, 1.9)]
    f_ = PchipInterpolator(*zip(*knots))
    dz = f_(fit[:, 2]) - fit[:, 2]
    for r_ in ("upperarm01.L", "upperarm01.R", "head"):
        w = branch(r_)
        z0 = J[r_][0][2]
        dz = dz * (1 - w) + w * (f_(z0) - z0)
    c = fit.copy()
    c[:, 2] += dz
    c = floor(sym(c))
    for t, w in (("torso/measure-waist-circ-decr", .35), ("torso/measure-bust-circ-decr", .35),
                 ("torso/measure-hips-circ-decr", .2), ("neck/measure-neck-circ-decr", .3),
                 ("hands/*-hand-scale-decr", .30)):
        c = c + target(t) * w
    c = floor(sym(arms(floor(sym(c)), ARM_ANGLE, ELBOW)))
    np.savez(cache, co=c)
    return c


def blend(a, b):
    """a + SCAN_BLEND (b - a) below the neck; hands and feet keep a's shape and ride on the limb."""
    hand, foot = branch("wrist.L") + branch("wrist.R"), branch("foot.L") + branch("foot.R")
    z = a[:, 2]
    k = SCAN_BLEND * smooth(1.50, 1.41, z) * (1 - hand) * (1 - foot)
    k[:N_BODY] *= 1 - pelvis_patch(a)           # no scan anatomy at the front of the crotch
    c = a + (b - a) * k[:, None]
    Ja, Jb = joints(a), joints(b)
    for end in ("wrist", "foot"):
        for side in (".L", ".R"):
            c += SCAN_BLEND * branch(end + side)[:, None] * (Jb[end + side][0] - Ja[end + side][0])
    return floor(sym(c))


def armpit(c):
    """The blend of two posed shapes keeps a pinch behind the armpit: relax that patch."""
    J = joints(c)
    S = J["upperarm01.L"][0]
    p = np.c_[np.abs(c[:N_BODY, 0]), c[:N_BODY, 1], c[:N_BODY, 2]]
    q = (p - (S[0] - 0.015, S[1] + 0.055, S[2] - 0.115)) / (0.050, 0.055, 0.065)
    w = np.clip(1.6 * np.exp(-(q * q).sum(1)), 0, 1)
    w[w < 0.05] = 0
    return relax(c, w, 25)


def stance(c):
    """Ankle joints ANKLE_GAP apart by turning each leg at the hip; the foot turns back so the sole stays flat."""
    J = joints(c)
    hip, ankle = J["upperleg01.L"][0], J["foot.L"][0]
    dx, dz = ankle[0] - hip[0], hip[2] - ankle[2]
    want = ANKLE_GAP / 2 - hip[0]
    ang = np.degrees(np.arctan2(dx, dz) - np.arcsin(want / np.hypot(dx, dz)))
    r = {}
    for side, m in ((".L", 1), (".R", -1)):
        R = rot((0, 1, 0), m * ang)
        if (R @ (J["foot" + side][0] - J["upperleg01" + side][0]))[0] * m > (ankle[0] - hip[0]):
            R = R.T
        r["upperleg01" + side], r["foot" + side] = R, R.T
    print("stance: legs turned %.2f degrees" % ang)
    return floor(sym(lbs(c, r)))


def knee(c):
    """Move the knee joint back inside the leg: only the joint cubes (the skin stays)."""
    out = c.copy()
    for side in (".L", ".R"):
        ids = sorted(set(cube("lowerleg01" + side)) | set(cube("upperleg02" + side, "tail")))
        out[ids] += (0, KNEE_BACK, 0)
    return out


def top_line(co, xs):
    """Highest point of the shoulders (below the neck ring) in the front view, per |x|."""
    ax, y, z = np.abs(co[:N_BODY, 0]), co[:N_BODY, 1], co[:N_BODY, 2]
    under = z < neck_ring.ring_z(y)
    return np.array([z[under & (np.abs(ax - x) < 0.009)].max() for x in xs])


def shoulders(c):
    """Lower the top of the shoulders to a line from the side of the neck (trapezius) to the acromion; a bilaplacian
    displacement carries it into the deltoid, chest and scapula."""
    xs = np.array(TRAP_X)
    out = c.copy()
    for it in range(3):
        cur = top_line(out, xs)
        dz = np.clip(np.array(TRAP_Z) - cur, -0.040, 0.004)
        print("shoulder line %d: now" % it, np.round(cur * 1000).astype(int).tolist(), "move mm",
              np.round(dz * 1000).astype(int).tolist())
        n = normals(out)
        ax, y, z = np.abs(out[:N_BODY, 0]), out[:N_BODY, 1], out[:N_BODY, 2]
        body = z < neck_ring.ring_z(y) - 0.004
        top = PchipInterpolator(xs, cur)(np.clip(ax, xs[0], xs[-1]))
        hold = body & (ax >= xs[0] - 0.006) & (ax <= xs[-1] + 0.006) & (n[:, 2] > 0.45) & (z > top - 0.030)
        free = body & ~hold & (ax > 0.040) & (ax < 0.31) & (z > 1.31)
        d = np.zeros((N_BODY, 3))
        d[hold, 2] = PchipInterpolator(xs, dz)(np.clip(ax[hold], xs[0], xs[-1]))
        out[:N_BODY] += neck_ring.solve(d, free, FACES)
    return sym(out)


def clavicle(c):
    """A low S-shaped ridge (3 mm) with a shallow hollow above it, and the notch between the two."""
    n = normals(c)
    p = c[:N_BODY]
    ax = np.abs(p[:, 0])
    s = np.clip((ax - 0.018) / 0.150, 0, 1)
    zc = 1.447 + 0.020 * s + 0.004 * np.sin(s * np.pi * 2)
    front = smooth(-0.005, -0.045, p[:, 1]) * smooth(0.010, 0.030, ax) * smooth(0.185, 0.150, ax)
    d = 0.0042 * np.exp(-((p[:, 2] - zc) / 0.018) ** 2) - 0.0030 * np.exp(-((p[:, 2] - zc - 0.032) / 0.018) ** 2)
    d *= front
    d -= 0.0040 * np.exp(-((ax / 0.016) ** 2 + ((p[:, 2] - 1.455) / 0.014) ** 2)) * smooth(-0.02, -0.05, p[:, 1])
    out = c.copy()
    out[:N_BODY] += n * d[:, None]
    return out


def deltoid(c):
    """A little more side deltoid (the scan's arms hang lower and carry less of it in this pose)."""
    J = joints(c)
    S, E = J["upperarm01.L"][0], J["lowerarm01.L"][0]
    mid = S + (E - S) * 0.16
    p = np.c_[np.abs(c[:N_BODY, 0]), c[:N_BODY, 1], c[:N_BODY, 2]]
    n = normals(c)
    out_side = smooth(0.0, 0.5, n[:, 0] * np.sign(c[:N_BODY, 0]))
    w = np.exp(-(((p - mid) / (0.055, 0.050, 0.055)) ** 2).sum(1)) * out_side
    out = c.copy()
    out[:N_BODY] += n * (DELTOID * w)[:, None]
    return out


def neck(c):
    """Bring the neck section below the ring to the target girth (wider at the base)."""
    out = c.copy()
    for _ in range(4):
        full = neck_ring.join(out, HEAD, FACES)
        g = min(bm.girth(full, BF, np.array((0, float(np.interp(z, (1.48, 1.54), (0.0, -0.022))), z)),
                         np.array((0, -0.30, 1.0)))[0] for z in np.arange(1.488, 1.54, 0.006)) / 1000
        k = np.clip(NECK_GIRTH / g, 0.94, 1.08) - 1
        x, y, z = out[:, 0], out[:, 1], out[:, 2]
        cy = np.interp(z, (1.45, 1.56), (0.000, -0.030))
        w = smooth(1.448, 1.492, z) * smooth(1.575, 1.545, z) * smooth(0.110, 0.072, np.abs(x))
        out[:, 0] += x * k * w
        out[:, 1] += (y - cy) * k * w
    print("neck: narrowest section below the ring %.0f mm" % (g * 1000))
    return out


def pelvis_patch(c):
    """Weight 0..1 of the front of the crotch."""
    z, x, y = c[:N_BODY, 2], c[:N_BODY, 0], c[:N_BODY, 1]
    crotch = z[(np.abs(x) < 0.004) & (z > 0.7) & (z < 1.0)].min()
    q = np.c_[x / 0.075, (z - crotch - 0.040) / 0.085]
    return np.clip(2.0 * np.exp(-(q * q).sum(1) ** 2), 0, 1) * smooth(0.01, -0.035, y)


def pelvis(c):
    """Neutral smooth front at the crotch (the scan is anatomical; the avatar is not): a smooth fill of the patch."""
    free = pelvis_patch(c) > 0.3
    return sym(c + np.r_[neck_ring.solve(c[:N_BODY].copy(), free, FACES) - c[:N_BODY], np.zeros((N_ALL - N_BODY, 3))])


def carry_helpers(before, after):
    """Helpers that are not joint cubes follow the nearest skin."""
    joint = set()
    for b in RIG:
        for end in ("head", "tail"):
            if RIG[b][end]["strategy"] == "CUBE":
                joint |= set(cube(b, end))
    ids = np.array([i for i in range(N_BODY, N_ALL) if i not in joint])
    j = cKDTree(before[:N_BODY]).query(before[ids])[1]
    out = after.copy()
    out[ids] = before[ids] + (after - before)[j]
    return out


def main():
    a = floor(sym(arms(A0, ARM_ANGLE, ELBOW)))
    b = scan_fit()
    c = blend(a, b)
    c = armpit(c)
    c = pelvis(c)
    c = knee(stance(c))
    c *= 1.8 / c[:N_BODY, 2].max()
    c = neck_ring.join(c, HEAD, FACES)          # sculpt on the joined body (joining again changes nothing)
    before = c
    c = shoulders(c)
    c = clavicle(deltoid(c))
    c = sym(neck(sym(c)))
    c = floor(carry_helpers(before, c))
    final = neck_ring.join(c, HEAD, FACES)
    np.savez(os.path.join(WORK, "stages.npz"), a=a, b=b, c=c, final=final)
    print(json.dumps(bm.measure(final, FACES, joints(final))))
    np.savez_compressed(OUT, offset=(c - A0).astype(np.float32))


main()
