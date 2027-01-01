"""Tape measures of a body in the A rest pose, in mm. Pure numpy (runs in Blender and outside).
co: (19158, 3) MPFB vertex order; faces: base faces; J: {bone: (head, tail)}."""
import math
import numpy as np

import neck_ring
from mpfb_np import arms, branch

N_BODY = 13380
UP = np.array((0.0, 0.0, 1.0))


def loops(co, F, o, n):
    """Connected pieces of the section of the mesh by the plane (o, n); F is an (m, 4) array."""
    d = (co - o) @ n
    up = d[F] > 0
    adj, P = {}, {}
    for f in F[up.any(1) & ~up.all(1)].tolist():
        k = []
        for a, b in zip(f, f[1:] + f[:1]):
            if (d[a] > 0) != (d[b] > 0):
                e = (min(a, b), max(a, b))
                P[e] = co[a] + d[a] / (d[a] - d[b]) * (co[b] - co[a])
                k.append(e)
        if len(k) == 2:
            adj.setdefault(k[0], []).append(k[1])
            adj.setdefault(k[1], []).append(k[0])
    out, seen = [], set()
    for s in adj:
        if s in seen:
            continue
        stack, lp = [s], []
        seen.add(s)
        while stack:
            c = stack.pop()
            lp.append(P[c])
            for m in adj[c]:
                if m not in seen:
                    seen.add(m)
                    stack.append(m)
        if len(lp) > 6:
            out.append(np.array(lp))
    return out


def hull(p):
    """Perimeter of the convex hull of 2D points: what a tape reads."""
    p = sorted(map(tuple, p))

    def half(seq):
        h = []
        for q in seq:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) <= (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]):
                h.pop()
            h.append(q)
        return h[:-1]
    r = np.array(half(p) + half(p[::-1]))
    return float(np.linalg.norm(r - np.roll(r, 1, 0), axis=1).sum())


def girth(co, F, o, n):
    n = n / np.linalg.norm(n)
    L = loops(co, F, o, n)
    if not L:
        return 0.0, None
    l = min(L, key=lambda l: np.linalg.norm(l.mean(0) - o))
    u = np.cross(n, (0, 1, 0) if abs(n[1]) < 0.9 else (1, 0, 0))
    u /= np.linalg.norm(u)
    return hull(np.c_[(l - o) @ u, (l - o) @ np.cross(n, u)]) * 1000, l


def measure(co, faces, J):
    F = np.array([f for f in faces if max(f) < N_BODY and len(f) == 4])
    b = co[:N_BODY]
    m = {}
    j = lambda n, k=0: np.asarray(J[n][k])
    H = b[:, 2].max()
    S, E, W = j("upperarm01.L"), j("lowerarm01.L"), j("wrist.L")
    h, k, a = j("upperleg01.L"), j("lowerleg01.L"), j("foot.L")
    lim = lambda p, q, ts, f=max: f(girth(co, F, p + (q - p) * t, q - p)[0] for t in ts)
    L = np.linspace
    m["height"] = H * 1000
    m["neck"] = lim(j("neck01"), j("head"), L(0.2, 0.9, 12), min)
    m["shoulder_joint_z"] = S[2] * 1000
    m["biacromial_joints"] = 2000 * S[0]

    arm = branch("upperarm02.L") + branch("upperarm02.R")
    TF = F[arm[F].mean(1) < 0.3]                        # torso faces: chest sections without the arms

    def torso(z, faces=F):
        g, l = girth(co, faces, np.array((0, -0.03, z)), UP)
        return g, 1000 * np.ptp(l[:, 0]), 1000 * np.ptp(l[:, 1])
    crotch = next(p for p in np.arange(0.66, 1, 0.004) if any(
        abs(l[:, 0].mean()) < 0.02 and np.ptp(l[:, 0]) > 0.2 for l in loops(co, F, np.array((0, 0, p)), UP)))
    m["crotch_z"] = crotch * 1000

    def chest(z):
        pts = np.concatenate(loops(co, TF, np.array((0, 0, z)), UP))
        pts = pts[np.abs(pts[:, 0]) < 0.23]
        return hull(pts[:, :2]) * 1000, 1000 * np.ptp(pts[:, 0]), 1000 * np.ptp(pts[:, 1])
    for name, rng, fn, pick in (("chest", np.arange(1.28, 1.345, 0.008), chest, np.argmax),
                                ("waist", np.arange(crotch + 0.14, 1.24, 0.01), torso, np.argmin),
                                ("hip", np.arange(crotch + 0.02, crotch + 0.12, 0.01), torso, np.argmax)):
        T = [fn(p) for p in rng]
        i = int(pick([t[0] for t in T]))
        m[name], m[name + "_w"], m[name + "_d"] = T[i]
        m[name + "_z"] = rng[i] * 1000
    m["upperarm"] = lim(S, E, L(0.45, 0.75, 7))
    m["elbow"] = girth(co, F, E, W - S)[0]
    m["forearm"] = lim(E, W, L(0.1, 0.4, 7))
    m["wrist"] = lim(E, W, L(0.8, 1, 6), min)
    m["thigh"] = girth(co, F, h + (k - h) * (0.03 + (h[2] - crotch) / (h[2] - k[2])), UP)[0]
    m["knee"] = girth(co, F, k, UP)[0]
    m["calf"] = lim(k, a, L(0.15, 0.5, 8))
    m["ankle"] = lim(k, a, L(0.75, 0.98, 8), min)
    m["knee_z"] = k[2] * 1000
    m["upperarm_len"] = 1000 * np.linalg.norm(E - S)
    m["forearm_len"] = 1000 * np.linalg.norm(W - E)
    head = j("head")
    mid = (np.abs(b[:, 0]) < 0.012) & (b[:, 2] > head[2] - 0.13)
    front = mid & (b[:, 1] < b[mid, 1].min() + 0.042)
    m["head"] = (H - b[front, 2].min()) * 1000
    m["hand"] = 1000 * (np.linalg.norm(j("finger3-1.L") - W) +
                        sum(np.linalg.norm(j("finger3-%d.L" % i, 1) - j("finger3-%d.L" % i)) for i in (1, 2, 3)))
    foot = b[(b[:, 2] < 0.04) & (b[:, 0] > 0)]
    m["foot"] = 1000 * np.ptp(foot[:, 1])
    low = arms(co, 8.0, 5.0)                            # deltoid width with the arms lowered to the sides
    zl = low[:N_BODY, 2]
    m["deltoid_width"] = 2000 * np.abs(low[:N_BODY, 0])[(zl > S[2] - 0.085) & (zl < S[2] - 0.020)].max()

    def top(x):
        under = (b[:, 2] < neck_ring.ring_z(b[:, 1])) & (np.abs(np.abs(b[:, 0]) - x) < 0.009)
        return b[under, 2].max()
    m["shoulder_top_z200"] = 1000 * top(0.20)
    m["trapezius_slope_deg"] = math.degrees(math.atan2(top(0.08) - top(0.18), 0.10))
    d = (E - S) / np.linalg.norm(E - S)
    e = (W - E) / np.linalg.norm(W - E)
    m["arm_angle_deg"] = math.degrees(math.atan2(abs(d[0]), -d[2]))
    m["elbow_bend_deg"] = math.degrees(math.acos(min(1, d @ e)))
    m["ankle_gap"] = 2000 * a[0]
    m["knee_joint_depth_pct"] = 100 * (k[1] - loops_y(co, F, k)[0]) / np.ptp(loops_y(co, F, k))
    return {n: round(float(v), 1) for n, v in m.items()}


def loops_y(co, F, p):
    g, l = girth(co, F, p, UP)
    return np.array((l[:, 1].min(), l[:, 1].max()))
