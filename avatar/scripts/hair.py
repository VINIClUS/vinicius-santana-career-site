"""AV_Hair: one smooth hair mass with the finished silhouette, with long unbroken locks lying on it.

    avatar/scripts/blender.sh --python avatar/scripts/hair.py -- --body avatar/work/body/body.blend
Options: --out DIR (default avatar/work/hair) | --no-render | --stage mass|front|all | --clay | --tag NAME

Everything lives in one map (s, t) per side of the head: t runs from the mid part / crown whorl (0) to the
hem (1), s runs along the part from the forehead opening (0) round the side to the back centre (8). Nine
hand-placed guides give direction and height over the scalp; the mass is the grid of that map and every
lock is a narrow strip of it, so all hair shares one flow field and no lock can start mid-surface.

The body file is only read. Outputs: hair.blend (AV_Hair only), hair_guides.json, stats.json, renders/,
sheet.png. Character's left = +X; az 0 = front (-Y), +90 = left.
"""
import argparse
import json
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COLOUR = "3B2A20"
BUDGET = 12000
SEED = 11
MM = 0.001


def smooth(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def v_az(az, el):
    a, e = math.radians(az), math.radians(el)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))


def v_top(lat, phi):
    """phi 0 = front, 90 = up, 180 = back; lat leans towards +X."""
    l, p = math.radians(lat), math.radians(phi)
    return Vector((math.sin(l), -math.cos(l) * math.cos(p), math.cos(l) * math.sin(p)))


# ---------------------------------------------------------------- head

class Head:
    def __init__(self):
        body = bpy.data.objects["AV_Body"]
        co = [body.matrix_world @ v.co for v in body.data.vertices]
        self.bvh = BVHTree.FromPolygons(co, [list(p.vertices) for p in body.data.polygons])

        def pts(name):
            o = bpy.data.objects[name]
            return [o.matrix_world @ v.co for v in o.data.vertices], o

        eye, _ = pts("AV_Eye_L")
        self.eye_z = (min(p.z for p in eye) + max(p.z for p in eye)) / 2
        self.eye_outer = max(p.x for p in eye)
        self.brow_co, br = pts("AV_Brows")
        self.brow = max(p.z for p in self.brow_co)
        self.brow_bvh = BVHTree.FromPolygons(self.brow_co, [list(p.vertices) for p in br.data.polygons])
        self.top = max(p.z for p in co)
        self.hairline = float(bpy.context.scene.get("av_hairline_z", self.eye_z + 0.0615))
        ez = self.eye_z
        band = [p for p in co if ez + 0.035 < p.z < ez + 0.055]
        self.half = max(abs(p.x) for p in band)
        yc = (min(p.y for p in band) + max(p.y for p in band)) / 2
        self.C = Vector((0, yc, ez + 0.012))
        self._grid()

    def _grid(self):
        """Scalp radius from the head centre, smoothed."""
        na, ne = 72, 55
        r = np.full((na, ne), np.nan)
        for i in range(na):
            for j in range(ne):
                h = self.bvh.ray_cast(self.C, v_az(i * 5, -72 + j * 3), 0.4)
                if h[0] is not None:
                    r[i, j] = h[3]
        r = np.minimum(np.where(np.isnan(r), np.nanmedian(r), r), 0.16)
        for _ in range(4):
            med = np.median(np.stack([np.roll(np.roll(r, a, 0), b, 1) for a in (-1, 0, 1) for b in (-1, 0, 1)]), 0)
            med[:, 0], med[:, -1] = r[:, 0], r[:, -1]
            r = med * 0.7 + r * 0.3
        for _ in range(8):                                  # hair hides small skull bumps
            m = (np.roll(r, 1, 0) + np.roll(r, -1, 0) + np.c_[r[:, :1], r[:, :-1]] + np.c_[r[:, 1:], r[:, -1:]]) / 4
            r = np.maximum((r + m) / 2, r - 0.0008)
        self.R = r

    def radius(self, d):
        a = (math.degrees(math.atan2(d.x, -d.y)) % 360) / 5
        e = min(53.999, max(0.0, (math.degrees(math.asin(max(-1, min(1, d.z)))) + 72) / 3))
        i, j = int(a), int(e)
        fa, fe = a - i, e - j
        R, n = self.R, self.R.shape[0]
        return float((R[i % n, j] * (1 - fa) + R[(i + 1) % n, j] * fa) * (1 - fe)
                     + (R[i % n, j + 1] * (1 - fa) + R[(i + 1) % n, j + 1] * fa) * fe)

    def point(self, d, h):
        r = self.radius(d)
        if d.y < -0.4 and h > 0:                  # hair hanging over the brow rides on it, not under it
            hit = self.brow_bvh.ray_cast(self.C, d, 0.3)
            if hit[0] is not None:
                h = max(h, hit[3] - r + 0.0025)
        return self.C + d * (r + h)

    def resolve(self, spec):
        """Guide point spec -> (unit direction from the head centre, height in metres)."""
        kind, a, b, h = spec
        if kind == "T":
            d = v_top(a, b)
        elif kind == "A":
            d = v_az(a, b)
        elif kind == "F":                       # seen from the front at (x, z)
            hit = self.bvh.ray_cast(Vector((a, -0.5, b)), Vector((0, 1, 0)))[0]
            p = hit if hit is not None else Vector((a, self.C.y - 0.06, b))
            d = (p - self.C).normalized()
        else:                                   # "Z": azimuth and world height
            lo, hi = -70.0, 85.0
            for _ in range(40):
                m = (lo + hi) / 2
                if self.point(v_az(a, m), 0).z < b:
                    lo = m
                else:
                    hi = m
            d = v_az(a, lo)
        return d, h * MM


# ---------------------------------------------------------------- the (s, t) map

# Nine guides for his left side (+X), front to back: root on the part, then down to the hem.
# (kind, a, b, height over scalp in mm). g0 is the edge of the forehead opening.
WHORL = ("T", 0, 112, 15)
GUIDES = [
    # g0 is the visible lower edge of the curtain: high near the part, brow at its outer third, eye height outside
    [("F", 0, "HL+7", 8), ("F", .010, 1.7430, 14), ("F", .021, 1.7330, 14), ("F", .033, 1.7195, 12),
     ("F", .043, 1.7045, 9), ("Z", 42, 1.6900, 6), ("Z", 48, 1.6780, 4)],
    # g1-g2 lie above it and travel sideways over the temple towards the ear
    [("T", 0, 58, 14), ("T", 12, 55, 18), ("F", .045, 1.7520, 20), ("Z", 50, 1.7290, 10),
     ("Z", 63, 1.7080, 7), ("Z", 74, 1.6880, 4)],
    [("T", 0, 80, 16), ("T", 20, 70, 16), ("Z", 45, 1.7640, 13), ("Z", 62, 1.7460, 17),
     ("Z", 74, 1.7130, 7), ("Z", 83, 1.6820, 3.5)],
    # g3 narrow sideburn, g4 ear top, g5 close behind the ear, g6-g8 narrow thin nape
    [("T", 0, 96, 17), ("T", 30, 88, 11), ("Z", 68, 1.7580, 10), ("Z", 81, 1.7280, 6),
     ("Z", 84, 1.6920, 4), ("Z", 82, 1.6580, 2)],
    [WHORL, ("A", 112, 62, 11), ("Z", 96, 1.7580, 10), ("Z", 96, 1.7150, 5), ("Z", 98, 1.6870, 3.5)],
    [WHORL, ("A", 140, 56, 12), ("Z", 122, 1.7450, 11), ("Z", 118, 1.6980, 5), ("Z", 108, 1.6700, 3)],
    [WHORL, ("A", 156, 52, 18), ("Z", 146, 1.7360, 12), ("Z", 145, 1.6900, 5), ("Z", 149, 1.6450, 1.5)],
    [WHORL, ("A", 171, 50, 17), ("Z", 163, 1.7300, 12), ("Z", 166, 1.6780, 5), ("Z", 169, 1.6260, 1.2)],
    [WHORL, ("A", 180, 49, 17), ("Z", 180, 1.7300, 12), ("Z", 180, 1.6740, 5), ("Z", 180, 1.6240, 1.2)],
]
NG = len(GUIDES)
NT = 41                                          # samples along each guide


def blend(y, x):
    """Catmull-Rom through y (n, ...) at integer knots, sampled at x. The weights depend on x only, so a line of
    constant s is as smooth along t as the guides themselves."""
    n = len(y)
    m = np.empty_like(y)
    m[1:-1] = (y[2:] - y[:-2]) / 2
    m[0], m[-1] = y[1] - y[0], y[-1] - y[-2]
    if y.ndim == 3:                              # where neighbours coincide (the whorl), do not overshoot
        d = np.linalg.norm(np.diff(y[..., :3], axis=0), axis=2)
        m[1:-1] *= np.clip(np.minimum(d[1:], d[:-1]) / 0.08, 0, 1)[..., None]
    i = np.clip(np.floor(x).astype(int), 0, n - 2)
    f = (x - i).reshape((-1,) + (1,) * (y.ndim - 1))
    f2, f3 = f * f, f * f * f
    return (y[i] * (2 * f3 - 3 * f2 + 1) + m[i] * (f3 - 2 * f2 + f) + y[i + 1] * (-2 * f3 + 3 * f2)
            + m[i + 1] * (f3 - f2))


def spline(P, n):
    """Centripetal Catmull-Rom through P (k, c), resampled to n points evenly spaced by xyz length."""
    P = np.asarray(P, float)
    Q = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]])
    out = []
    for s in range(len(P) - 1):
        p0, p1, p2, p3 = Q[s:s + 4]
        t = [0.0]
        for a, b in ((p0, p1), (p1, p2), (p2, p3)):
            t.append(t[-1] + max(1e-6, np.linalg.norm(b[:3] - a[:3])) ** 0.5)
        u = np.linspace(t[1], t[2], 24, endpoint=False)[:, None]

        def L(a, b, ta, tb):
            return (tb - u) / (tb - ta) * a + (u - ta) / (tb - ta) * b

        a1, a2, a3 = L(p0, p1, t[0], t[1]), L(p1, p2, t[1], t[2]), L(p2, p3, t[2], t[3])
        b1, b2 = L(a1, a2, t[0], t[2]), L(a2, a3, t[1], t[3])
        out.append(L(b1, b2, t[1], t[2]))
    out = np.vstack(out + [P[-1:]])
    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(out[:, :3], axis=0), axis=1))]
    at = np.linspace(0, arc[-1], n)
    return np.stack([np.interp(at, arc, out[:, c]) for c in range(out.shape[1])], 1)


class Map:
    """P(side, s, t): side +1 = his left."""

    def __init__(self, H):
        self.H = H
        self.G = {}
        for side in (1, -1):
            guides = []
            for k, g in enumerate(GUIDES):
                pts = []
                for i, (kind, a, b, h) in enumerate(g):
                    if b == "HL+7":
                        b = H.hairline + 0.007
                    # left side a touch fuller than the right, nothing differs on the part or back centre
                    if i and k not in (0, NG - 1):
                        h *= 1.10 if side > 0 else 0.93
                    d, hh = H.resolve((kind, a, b, h))
                    q = H.point(d, hh) - H.C
                    pts.append([q.x, q.y, q.z, hh])
                c = spline(pts, NT)
                for _ in range(60):                  # relax corners; root and tip stay put
                    c[1:-1, :3] = c[1:-1, :3] * 0.5 + (c[:-2, :3] + c[2:, :3]) * 0.25
                d = c[:, :3] / np.linalg.norm(c[:, :3], axis=1, keepdims=True)
                guides.append(np.c_[d, c[:, 3]])
            self.G[side] = np.array(guides)

    def raw(self, side, s, t):
        """(direction, height) at (s, t); t beyond 1 and s below 0 extrapolate."""
        col = blend(self.G[side], np.array([min(max(s, 0.0), NG - 1.0)]))[0]
        if s < 0:
            nxt = blend(self.G[side], np.array([0.25]))[0]
            col = col + (nxt - col) * (s / 0.25)
        x = min(t, 1.0) * (NT - 1)
        i = min(int(x), NT - 2)
        v = col[i] + (col[i + 1] - col[i]) * (x - i)
        if t > 1:
            v = col[-1] + (col[-1] - col[-4]) / 3 * (t - 1) * (NT - 1)
            v[3] = max(0.0015, col[-1, 3])
        d = Vector(v[:3]).normalized()
        if side < 0:
            d.x = -d.x
        w = v_top(WHORL[1], WHORL[2])
        th = d.angle(w, 0.0)
        d = Matrix.Rotation(0.75 * math.exp(-((th / 0.55) ** 2)), 3, w) @ d
        return d, float(v[3])

    def point(self, side, s, t, dh=0.0, floor=None):
        d, h = self.raw(side, s, t)
        h += dh
        if floor is not None:
            h = max(h, floor)
        return self.H.point(d, h)


# ---------------------------------------------------------------- geometry

class Mesh:
    def __init__(self):
        self.V, self.F, self.UV, self.ST, self.TONE = [], [], [], [], []
        self.islands = []                        # (first face, last face)

    def vert(self, p, tone=1.0):
        self.V.append(Vector(p))
        self.TONE.append(tone)
        return len(self.V) - 1

    def face(self, idx, uv, st):
        self.F.append(list(idx))
        self.UV.append(list(uv))
        self.ST.append(list(st))


def mass_hem(side, s):
    """How far down the mass goes at s: short of the lock tips, with a few broad uneven scallops."""
    k = s + (0 if side > 0 else 0.37) * smooth(NG - 1, NG - 2, s)
    return 0.915 + 0.022 * math.sin(k * 3.7 + 0.6) + 0.014 * math.sin(k * 8.3 + 2.0) - 0.06 * smooth(0.6, 0.0, s) + 0.02 * smooth(3.8, 4.6, s)


def make_mass(M, mesh):
    H = M.H
    COLS, ROWS = 48, 20                          # per side

    def s_of(i):                                  # denser at the opening edge
        x = i / COLS
        return (NG - 1) * (0.55 * x + 0.45 * x ** 1.5)

    def t_of(side, s, j):
        x = j / ROWS
        return mass_hem(side, s) * (0.7 * x + 0.3 * x ** 0.6 if x else 0.0)

    cache = {}

    def get(p, uv_key=None):
        key = tuple(int(round(c * 20000)) for c in p)
        if key not in cache:
            cache[key] = mesh.vert(p, 0.97)
        return cache[key]

    def grid(side, ci, rj, inner):
        out = []
        for i in ci:
            col = []
            for j in rj:
                s = s_of(i)
                t = t_of(side, s, j)
                lo = 0.24 * smooth(0.38, 0.68, t)
                s = lo + s * (1 - lo / (NG - 1))
                d, h = M.raw(side, s, t)
                if inner:
                    hh = max(h - 0.008, -0.0015) if t > 0.05 else -0.002
                    col.append((H.point(d, hh), t, s))
                else:
                    # faint ribs running with the flow, so light catches the mass even between locks
                    rib = 0.0005 * math.sin(s * 2 * math.pi * 1.9 + 0.8) * smooth(0.08, 0.3, t)
                    col.append((H.point(d, max(0.0008, h - 0.0012 * smooth(0.0, 0.12, t) + rib)), t, s))
            out.append(col)
        return out

    def emit(side, g, flip, record):
        idx = [[get(p) for p, _t, _s in col] for col in g]
        arc = []
        for col in g:
            a = [0.0]
            for k in range(1, len(col)):
                a.append(a[-1] + (col[k][0] - col[k - 1][0]).length)
            arc.append(a)
        first = len(mesh.F)
        for i in range(len(g) - 1):
            for j in range(len(g[0]) - 1):
                q = [(i, j), (i, j + 1), (i + 1, j + 1), (i + 1, j)]
                if flip:
                    q = q[::-1]
                vs, uv, st = [], [], []
                for a, b in q:
                    if idx[a][b] in vs:
                        continue
                    s = g[a][b][2]
                    vs.append(idx[a][b])
                    uv.append((arc[a][b], side * 0 + s * 0.045 * record))
                    st.append((arc[a][b] / 0.06, side * s * 2.2))
                if len(vs) > 2:
                    mesh.face(vs, uv, st)
        mesh.islands.append((first, len(mesh.F)))
        return idx

    loops = {}
    for inner in (False, True):
        ci = list(range(0, COLS + 1, 4 if inner else 1))
        rj = list(range(0, ROWS + 1, 4 if inner else 1))
        idx = {}
        for side in (1, -1):
            g = grid(side, ci, rj, inner)
            idx[side] = emit(side, g, (side > 0) == inner, 0.35 if inner else 1.0)
        L, R = idx[1], idx[-1]
        # boundary: left opening edge down, left hem back, right hem forward, right opening edge up
        loop = L[0][:] + [c[-1] for c in L[1:]] + [c[-1] for c in R[::-1][1:]] + R[0][::-1][1:-1]
        loops[inner] = loop

    # stitch the two boundaries by arc length fraction
    A, B = loops[False], loops[True]

    def fr(loop):
        a = [0.0]
        for k in range(1, len(loop) + 1):
            a.append(a[-1] + (mesh.V[loop[k % len(loop)]] - mesh.V[loop[k - 1]]).length)
        return [x / a[-1] for x in a]

    fa, fb = fr(A), fr(B)
    i = j = 0
    first = len(mesh.F)
    run = 0.0
    while i < len(A) or j < len(B):
        a0, b0 = A[i % len(A)], B[j % len(B)]
        if j >= len(B) or (i < len(A) and fa[i + 1] <= fb[j + 1]):
            tri = [A[(i + 1) % len(A)], a0, b0]
            fr3 = [(fa[i + 1], 0), (fa[i], 0), (fb[j], 1)]
            i += 1
        else:
            tri = [b0, B[(j + 1) % len(B)], a0]
            fr3 = [(fb[j], 1), (fb[j + 1], 1), (fa[i], 0)]
            j += 1
        if len(set(tri)) == 3:
            mesh.face(tri, [(f * 0.6, v * 0.008) for f, v in fr3], [(f * 8, v * 0.4) for f, v in fr3])
    mesh.islands.append((first, len(mesh.F)))


TOP_U = (-1.0, -0.55, 0.0, 0.55, 1.0)
BOT_U = (0.0,)


def make_lock(M, mesh, lk, rings=17):
    """A lens-section strip of the map: sunk edges, lifted ridge, free pointed tip over the last quarter."""
    H = M.H
    side, s0, hw, tip = lk["side"], lk["s"], lk["hw"], lk["tip"]
    t0 = lk.get("t0", 0.015)
    ring_t = [t0 + (tip - t0) * (0.6 * x + 0.4 * x * x * (3 - 2 * x)) for x in np.linspace(0, 1, rings)]
    centre_s, verts, path, widths = [], [], [], []

    def metric(sc, t):
        """Metres per unit of s, across the lock."""
        lo, hi = max(-0.6, sc - 0.12), min(NG - 1.0, sc + 0.12)
        across = M.point(side, hi, t) - M.point(side, lo, t)
        fwd = (M.point(side, sc, t + 0.03) - M.point(side, sc, max(0, t - 0.03))).normalized()
        return max(1e-4, (across - fwd * across.dot(fwd)).length / (hi - lo))

    full = min(hw * metric(max(0.0, s0), 0.6), lk["max_mm"] * MM / 2)
    for k, t in enumerate(ring_t):
        x = (t - t0) / (tip - t0)
        sc = (s0 + lk["sway"] * math.sin(math.pi * min(1, x * 1.15) * lk["wave"]) * x
              + lk["drift"] * (smooth(0.15, 0.85, x) - 0.35 * smooth(0.0, 0.3, x))
              + lk["hook"] * smooth(0.45, 1.0, x))
        sc = min(NG - 1.0, max(lk.get("low", 0.0), sc))
        taper = smooth(-0.05, 0.35, x) * 0.7 + 0.3
        taper *= 1.0 - smooth(0.66, 1.0, x) ** lk.get("blunt", 1.15) if x < 1 else 0.0
        half = full * taper
        ds = min(half / metric(sc, t), 1.6 * hw)
        free = smooth(0.70, 0.86, x)
        hug = 1.0 - 0.6 * smooth(1.8, 3.6, s0) * smooth(0.30, 0.70, t)
        lift = lk["lift"] * MM * smooth(0.0, 0.32, x) * (1 - 0.45 * smooth(0.6, 1.0, x)) * hug
        lift += lk.get("flick", 0.0) * MM * smooth(0.45, 1.0, x) ** 1.5
        sink = 2.3 * MM + 1.2 * MM * smooth(0.12, 0.0, x)
        ring = []
        uvals = TOP_U + BOT_U
        for n, u in enumerate(uvals):
            top = n < len(TOP_U)
            v = u + lk["skew"] * (1 - u * u)          # ridge off centre
            s = sc + v * ds
            if top:
                prof = (1 - u * u) ** 0.75
                dh = -sink * u * u + lift * prof + 0.25 * MM
                if abs(u - 0.0) < 0.01:
                    dh -= lk["crease"] * MM * smooth(0.15, 0.4, x) * (1 - free)
                dh = dh * (1 - free) + (lift * (0.55 + 0.45 * prof)) * free
            else:
                sunk = -sink - 1.2 * MM
                lens = lift - (2.4 * MM) * (1 - smooth(0.85, 1.0, x))
                dh = sunk * (1 - free) + lens * free
                if lk.get("flick"):
                    dh += lk["flick"] * MM * smooth(0.55, 1.0, x) * (1 - free)
            if x >= 0.999:
                dh = lift * (0.95 if lk.get("flick") else 0.6)
            ring.append(M.point(side, min(NG - 1, s), t, dh, floor=0.0008 if top else 0.0002))
        centre_s.append(sc)
        path.append(M.point(side, min(NG - 1, sc), t, lift))
        widths.append(2 * half)
        verts.append(ring)
    n = len(TOP_U) + len(BOT_U)
    tone = lk["tone"]
    arc = [0.0]
    for k in range(1, rings):
        arc.append(arc[-1] + (path[k] - path[k - 1]).length)
    ids = [[mesh.vert(p, tone) for p in ring] for ring in verts[:-1]]
    tip_pt = sum(verts[-1], Vector()) / n
    ids_tip = mesh.vert(tip_pt, tone * 1.06)
    cross = [0.0]
    ref = verts[rings // 2]
    for k in range(1, n + 1):
        cross.append(cross[-1] + max(0.0015, (ref[k % n] - ref[k - 1]).length))
    first = len(mesh.F)

    def uvst(k, c):
        return (arc[k], cross[c] * (0.35 if c > len(TOP_U) else 1.0) + (0 if c <= len(TOP_U) else cross[len(TOP_U)] * 0.65)), \
               (arc[k] / 0.06 + lk["phase"], cross[c] / 0.014 + lk["phase"] * 3)

    for k in range(rings - 2):
        for c in range(n):
            d = (c + 1) % n
            q = [(k, c), (k + 1, c), (k + 1, c + 1), (k, c + 1)]
            vs = [ids[a][b % n] for a, b in q]
            u = [uvst(a, b) for a, b in q]
            mesh.face(vs, [p[0] for p in u], [p[1] for p in u])
    k = rings - 2
    for c in range(n):
        u = [uvst(k, c), uvst(k + 1, c), uvst(k, c + 1)]
        u[1] = ((arc[k + 1], (u[0][0][1] + u[2][0][1]) / 2), u[1][1])
        mesh.face([ids[k][c], ids_tip, ids[k][(c + 1) % n]], [p[0] for p in u], [p[1] for p in u])
    # root cap
    u = [((-0.001 - 0.002 * math.sin(math.pi * c / (n - 1)), cross[c] * 0.6), (0, 0)) for c in range(n)]
    mesh.face([ids[0][c] for c in range(n)], [p[0] for p in u], [p[1] for p in u])
    mesh.islands.append((first, len(mesh.F)))
    # make sure the closed tube faces outward
    o = mesh.V[ids[0][0]]
    vol = 0.0
    for f in mesh.F[first:]:
        for m in range(1, len(f) - 1):
            vol += (mesh.V[f[0]] - o).dot((mesh.V[f[m]] - o).cross(mesh.V[f[m + 1]] - o))
    if vol < 0:
        for i in range(first, len(mesh.F)):
            mesh.F[i].reverse()
            mesh.UV[i].reverse()
            mesh.ST[i].reverse()
    lk.update(points=path, widths=widths, faces=(first, len(mesh.F)))


# ---------------------------------------------------------------- lock layout

def lock_specs(M, stage):
    """Unequal locks along the hem of each side. Neighbours gather into groups of two or three that share one
    point, so the hem breaks into soft unequal tufts and never into a comb."""
    rng = np.random.default_rng(SEED)
    out = []
    for side, weights, groups, crossers in (
            (1, (1.0, 1.5, .6, 1.3, .55, 1.6, .9, .65, 1.4, .6, 1.25, 1.55, .7, 1.1, .6, 1.45, .8, 1.0),
             (2, 3, 2, 2, 3, 2, 2, 2), {3: 1.1, 8: -1.0, 12: 1.2}),
            (-1, (1.1, .7, 1.55, .6, 1.35, .9, .55, 1.5, .75, 1.4, .6, 1.2, 1.5, .65, 1.3, .6, 1.1, .8),
             (2, 2, 3, 2, 3, 2, 2, 2), {2: -0.9, 7: 1.1, 13: -1.1})):
        ss = np.linspace(0, NG - 1, 161)
        P = [M.point(side, s, 0.6) for s in ss]
        along = np.r_[0, np.cumsum([(P[i] - P[i - 1]).length for i in range(1, len(P))])]
        w = np.array(weights)
        edges = np.r_[0, np.cumsum(w)] / w.sum() * along[-1]
        S = [float(np.interp((edges[i] + edges[i + 1]) / 2, along, ss)) for i in range(len(w))]
        DS = [float(np.interp(edges[i + 1], along, ss) - np.interp(edges[i], along, ss)) for i in range(len(w))]
        S[0] = 0.55 * DS[0]
        first = 0
        mine = []
        for size in groups:
            ids = range(first, min(first + size, len(w)))
            first += size
            lead = max(ids, key=lambda i: w[i])
            meet = S[lead]
            base = 1.0 + 0.045 * rng.uniform(-1, 1)
            for i in ids:
                s, ds = S[i], DS[i]
                front = s < 2.6
                tip = base + (0.04 if i == lead else -0.055 * rng.uniform(0.4, 1.2))
                if s > 3.6:
                    tip = min(tip, 1.02) + 0.015 * math.sin(i * 2.4 + side)
                cross = crossers.get(i, 0.0) * ds
                mine.append(dict(
                    layer="lock", side=side, s=s, hw=ds * (0.68 if w[i] > 1 else 0.74), tip=tip,
                    blunt=1.5 if i == lead else 2.1, max_mm=38,
                    lift=((5.4 if w[i] > 1 else 2.6) if front else (4.4 if w[i] > 1 else 2.4))
                    + 0.6 * rng.uniform(-1, 1) + (2.6 if cross else 0.0),
                    skew=0.22 * rng.uniform(-1, 1), crease=1.8 if w[i] > 1.25 else 0.0,
                    sway=ds * 0.22 * rng.uniform(-1, 1), wave=rng.uniform(0.8, 1.4),
                    drift=cross if cross else ds * 0.3 * rng.uniform(-1, 1),
                    hook=(meet - s) * 0.75, phase=float(rng.random()), tone=1.0 + 0.07 * rng.uniform(-1, 1)))
        # the first lock is the visible edge of the curtain: it follows g0 to its point
        mine[0].update(lift=4.0, tip=1.04, hook=-0.7 * mine[0]["s"], sway=0.0, drift=0.0, blunt=1.2)
        for k, (tip, past) in enumerate(((0.66, 0.24), (0.86, 0.24), (1.05, 0.17)), 1):
            mine[k].update(tip=tip, blunt=1.2, hook=-(mine[k]["s"] + past) + mine[k]["hw"] * 0.3, drift=0.0,
                           sway=0.0, low=-past)
        out += [lk for lk in mine if stage != "front" or lk["s"] <= 4.0]
    return out


def accent_specs(M):
    rng = np.random.default_rng(SEED + 5)
    out = []
    # thin strands riding across the locks
    for side, s, tip, w, drift in ((1, 2.2, 1.02, 8, .5), (1, 4.8, 1.0, 8, -.55), (-1, 2.6, 1.0, 8, -.5),
                                   (-1, 6.2, 1.0, 8, .5)):
        out.append(dict(layer="accent", side=side, s=s, hw=0.2, tip=tip, max_mm=w, lift=5.6 + rng.uniform(-.5, .5),
                        skew=0.0, crease=0.0, sway=0.08 * rng.uniform(-1, 1), wave=1.3, drift=drift, hook=0.0,
                        phase=float(rng.random()), tone=1.04, t0=0.05))
    # short tufts from the part and whorl whose tips lift off the crown
    for side, s, tip, w, flick in ((1, 3.6, .50, 10, 5), (-1, 3.3, .42, 9, 6), (1, 5.6, .34, 9, 7),
                                   (-1, 4.9, .48, 9, 5)):
        out.append(dict(layer="accent", side=side, s=s, hw=0.3, tip=tip, max_mm=w, lift=5.0, flick=flick,
                        skew=0.0, crease=0.0, sway=0.0, wave=1.0, drift=0.25 * rng.uniform(-1, 1), hook=0.0,
                        phase=float(rng.random()), tone=1.04, t0=0.04))
    return out


def make_sideburn(M, mesh, side, rings=8, sides=4):
    """Short tapering tuft in front of the ear, rooted under the curtain."""
    H = M.H
    pts = []
    for az, z, h, w in ((72, 1.7350, 4, 10.0), (79, 1.7070, 4, 10.5), (81, 1.6820, 3, 7.5), (78, 1.6580, 1.5, 0.6)):
        d, hh = H.resolve(("Z", side * az, z, h))
        skin = H.bvh.ray_cast(H.C, d, 0.4)
        if skin[0] is not None:
            hh = max(hh, skin[3] - H.radius(d) + h * MM * 0.6)
        q = H.point(d, hh) - H.C
        pts.append([q.x, q.y, q.z, w * MM])
    c = spline(pts, rings)
    line = [H.C + Vector(p[:3]) for p in c]
    ids, arc = [], [0.0]
    for i, p in enumerate(line):
        if i:
            arc.append(arc[-1] + (p - line[i - 1]).length)
        tan = (line[min(i + 1, rings - 1)] - line[max(0, i - 1)]).normalized()
        nrm = (p - H.C).normalized()
        sd = tan.cross(nrm).normalized()
        nn = sd.cross(tan).normalized()
        r = float(c[i, 3])
        ids.append([mesh.vert(p + sd * r * math.cos(a) + nn * min(r * 0.35, 0.0022) * math.sin(a), 0.99)
                    for a in (2 * math.pi * k / sides for k in range(sides))])
    first = len(mesh.F)
    for i in range(rings - 1):
        for k in range(sides):
            q = [(i, k), (i, k + 1), (i + 1, k + 1), (i + 1, k)]
            mesh.face([ids[a][b % sides] for a, b in q], [(arc[a], b * 0.004) for a, b in q],
                      [(arc[a] / 0.06, b * 0.3) for a, b in q])
    ring_uv = [(0.004 * math.cos(2 * math.pi * k / sides), 0.004 * math.sin(2 * math.pi * k / sides)) for k in range(sides)]
    mesh.face(ids[0][::-1], [(u - 0.008, v) for u, v in ring_uv], [(0, 0)] * sides)
    mesh.face(ids[-1], [(u + arc[-1] + 0.008, v) for u, v in ring_uv], [(0, 0)] * sides)
    mesh.islands.append((first, len(mesh.F)))
    return dict(layer="sideburn", side=side, s=3.0, points=line, widths=[2 * float(w) for w in c[:, 3]],
                faces=(first, len(mesh.F)))


def make_stray(M, mesh, rings=12, sides=4):
    """The one loose strand: from the front of the part across the forehead."""
    H = M.H
    z0 = H.hairline + 0.012
    ctrl = [("F", .001, z0, 8), ("F", -.0045, H.hairline - .004, 9), ("F", -.0105, H.hairline - .019, 5),
            ("F", -.0125, H.brow + .010, 3.0), ("F", -.0095, H.brow - .002, 2.2)]
    pts = []
    for c in ctrl:
        d, h = H.resolve(c)
        q = H.point(d, h) - H.C
        pts.append([q.x, q.y, q.z])
    line = [H.C + Vector(p) for p in spline(pts, rings)]
    ids = []
    arc = [0.0]
    for i, p in enumerate(line):
        if i:
            arc.append(arc[-1] + (p - line[i - 1]).length)
        tan = (line[min(i + 1, rings - 1)] - line[max(0, i - 1)]).normalized()
        nrm = (p - H.C).normalized()
        sd = tan.cross(nrm).normalized()
        nn = sd.cross(tan).normalized()
        r = 0.0013 * (1 - 0.85 * (i / (rings - 1)) ** 2)
        ids.append([mesh.vert(p + sd * r * math.cos(a) + nn * r * 0.6 * math.sin(a), 1.05)
                    for a in (2 * math.pi * k / sides for k in range(sides))])
    first = len(mesh.F)
    for i in range(rings - 1):
        for k in range(sides):
            q = [(i, k), (i, k + 1), (i + 1, k + 1), (i + 1, k)]
            mesh.face([ids[a][b % sides] for a, b in q], [(arc[a], b * 0.0015) for a, b in q],
                      [(arc[a] / 0.06, b * 0.1) for a, b in q])
    mesh.face(ids[0][::-1], [(-0.0025 + 0.001 * math.cos(2 * math.pi * k / sides), 0.001 * math.sin(2 * math.pi * k / sides)) for k in range(sides)], [(0, 0)] * sides)
    mesh.face(ids[-1], [(arc[-1] + 0.0025 + 0.001 * math.cos(2 * math.pi * k / sides), 0.001 * math.sin(2 * math.pi * k / sides)) for k in range(sides)], [(0, 0)] * sides)
    mesh.islands.append((first, len(mesh.F)))
    return dict(layer="stray", side=-1, points=line, widths=[0.0026 * (1 - 0.85 * (i / (rings - 1)) ** 2)
                                                           for i in range(rings)], faces=(first, len(mesh.F)))


# ---------------------------------------------------------------- UVs and material

def pack(mesh, pad=0.0012):
    """Shelf-pack every island (U along the hair) into the unit square."""
    boxes = []
    for k, (a, b) in enumerate(mesh.islands):
        u = [p for f in mesh.UV[a:b] for p in f]
        lo = (min(p[0] for p in u), min(p[1] for p in u))
        hi = (max(p[0] for p in u), max(p[1] for p in u))
        boxes.append((k, lo, hi[0] - lo[0], hi[1] - lo[1]))
    boxes.sort(key=lambda b: -b[3])

    def place(scale):
        x = y = pad
        row = 0.0
        out = {}
        for k, _lo, w, h in boxes:
            w, h = w * scale, h * scale
            if w + 2 * pad > 1:
                return None
            if x + w + pad > 1:
                x, y, row = pad, y + row + pad, 0.0
            if y + h + pad > 1:
                return None
            out[k] = (x, y)
            x += w + pad
            row = max(row, h)
        return out

    lo, hi = 0.05, 40.0
    for _ in range(40):
        m = (lo + hi) / 2
        if place(m) is None:
            hi = m
        else:
            lo = m
    pos = place(lo)
    for k, blo, _w, _h in boxes:
        a, b = mesh.islands[k]
        ox, oy = pos[k]
        for i in range(a, b):
            mesh.UV[i] = [(ox + (p[0] - blo[0]) * lo, oy + (p[1] - blo[1]) * lo) for p in mesh.UV[i]]


def srgb(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c] + [1.0]


def strand_images(n=256):
    """Tileable strand grooves along U: albedo and tangent-space normal map."""
    u, v = np.meshgrid(np.arange(n) / n, np.arange(n) / n)
    rng = np.random.default_rng(SEED)
    h = np.zeros((n, n))
    for k, amp in ((3, 0.5), (5, 1.0), (7, 0.7), (11, 0.45), (17, 0.2)):
        h += amp * np.sin(2 * np.pi * (k * v + rng.random()) + 0.12 * np.sin(2 * np.pi * (u + rng.random())))
    h /= np.abs(h).max()
    slope = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * n / (4 * np.pi * 10)
    nrm = np.dstack([np.zeros_like(h), -slope, np.ones_like(h)])
    nrm /= np.linalg.norm(nrm, axis=2, keepdims=True)
    out = []
    for name, rgb in (("hair_strand_col", np.dstack([0.92 + 0.08 * h] * 3)), ("hair_strand_nrm", nrm * 0.5 + 0.5)):
        img = bpy.data.images.new(name, n, n, alpha=True)
        img.colorspace_settings.name = "Non-Color"
        img.pixels.foreach_set(np.dstack([rgb, np.ones((n, n))]).astype(np.float32).ravel())
        img.pack()
        out.append(img)
    return out


def material():
    old = bpy.data.materials.get("AVM_Hair")
    if old:
        old.name = "AVM_Hair_old"
    m = bpy.data.materials.new("AVM_Hair")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Roughness"].default_value = 0.68
    b.inputs["Specular IOR Level"].default_value = 0.16
    col, nrm = strand_images()
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "strand"
    tc, tn = nt.nodes.new("ShaderNodeTexImage"), nt.nodes.new("ShaderNodeTexImage")
    tc.image, tn.image = col, nrm
    nt.links.new(uv.outputs["UV"], tc.inputs["Vector"])
    nt.links.new(uv.outputs["UV"], tn.inputs["Vector"])
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.uv_map = "strand"
    nm.inputs["Strength"].default_value = 0.3
    nt.links.new(tn.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    att = nt.nodes.new("ShaderNodeAttribute")
    att.attribute_name = "hair_tone"
    mul = nt.nodes.new("ShaderNodeVectorMath")
    mul.operation = "MULTIPLY"
    mul.inputs[0].default_value = [c / 0.92 for c in srgb(COLOUR)[:3]]
    nt.links.new(att.outputs["Color"], mul.inputs[1])
    mul2 = nt.nodes.new("ShaderNodeVectorMath")
    mul2.operation = "MULTIPLY"
    nt.links.new(mul.outputs["Vector"], mul2.inputs[0])
    nt.links.new(tc.outputs["Color"], mul2.inputs[1])
    nt.links.new(mul2.outputs["Vector"], b.inputs["Base Color"])
    m.diffuse_color = srgb(COLOUR)
    return m


def build(H, stage):
    M = Map(H)
    mesh = Mesh()
    make_mass(M, mesh)
    mass_faces = len(mesh.F)
    locks = []
    if stage != "mass":
        for lk in lock_specs(M, stage):
            make_lock(M, mesh, lk)
            locks.append(lk)
    if stage == "all":
        for lk in accent_specs(M):
            make_lock(M, mesh, lk, rings=8)
            locks.append(lk)
        locks += [make_sideburn(M, mesh, 1), make_sideburn(M, mesh, -1)]
        locks.append(make_stray(M, mesh))
    for i, lk in enumerate(locks):
        lk["id"] = "%s_%02d" % (lk["layer"], i)
    pack(mesh)
    for o in list(bpy.data.objects):
        if o.name.startswith("AV_Hair"):
            bpy.data.objects.remove(o)
    me = bpy.data.meshes.new("AV_Hair")
    me.from_pydata(mesh.V, [], mesh.F)
    assert not me.validate(), "invalid geometry"
    for name, data in (("UVMap", mesh.UV), ("strand", mesh.ST)):
        layer = me.uv_layers.new(name=name)
        layer.data.foreach_set("uv", [c for f in data for uv in f for c in uv])
    me.uv_layers.active_index = 0
    me.materials.append(material())
    val = np.array(mesh.TONE, dtype=np.float32)
    att = me.color_attributes.new("hair_tone", "FLOAT_COLOR", "POINT")
    att.data.foreach_set("color", np.c_[val, val, val, np.ones_like(val)].ravel())
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(75))
    o = bpy.data.objects.new("AV_Hair", me)
    bpy.context.scene.collection.objects.link(o)
    return o, locks, mesh, mass_faces


# ---------------------------------------------------------------- checks

def uv_overlap(uvs, res=2048):
    hit = np.zeros((res, res), dtype=np.int32)
    for f in uvs:
        for k in range(1, len(f) - 1):
            a, b, c = (np.array(f[i]) * res for i in (0, k, k + 1))
            lo = np.floor(np.minimum(np.minimum(a, b), c)).astype(int)
            hi = np.ceil(np.maximum(np.maximum(a, b), c)).astype(int)
            xs, ys = np.meshgrid(np.arange(lo[0], hi[0]) + 0.5, np.arange(lo[1], hi[1]) + 0.5)
            area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(area) < 1e-9 or xs.size == 0:
                continue
            inside = np.ones(xs.shape, bool)
            for p, q in ((a, b), (b, c), (c, a)):
                e = ((q[0] - p[0]) * (ys - p[1]) - (q[1] - p[1]) * (xs - p[0])) * np.sign(area)
                inside &= e > 0.15 * np.linalg.norm(q - p)
            np.add.at(hit, (ys[inside].astype(int), xs[inside].astype(int)), 1)
    return int((hit > 1).sum()), float((hit > 0).mean())


def check(H, o, locks, mesh, mass_faces):
    me = o.data
    me.calc_loop_triangles()
    bm = bmesh.new()
    bm.from_mesh(me)
    open_edges = sum(1 for e in bm.edges if not e.is_manifold)
    bm.free()
    stray = set()
    for lk in locks:
        if lk["layer"] == "stray":
            stray.update(range(*lk["faces"]))
    co = [v.co.copy() for v in me.vertices]
    solid = BVHTree.FromPolygons(co, [list(p.vertices) for p in me.polygons if p.index not in stray])

    def covered(x, z):
        a = solid.ray_cast(Vector((x, -0.5, z)), Vector((0, 1, 0)))
        b = H.bvh.ray_cast(Vector((x, -0.5, z)), Vector((0, 1, 0)))
        return a[0] is not None and (b[0] is None or a[3] < b[3])

    eyes = {}
    for name, s in (("left", 1), ("right", -1)):
        pts = [(s * x, z) for x in np.arange(.014, H.eye_outer, .0015) for z in np.arange(H.eye_z - .010, H.eye_z + .0085, .0015)]
        eyes[name] = round(100 * sum(covered(*p) for p in pts) / len(pts), 1)
    opening = {}
    for name, z in (("brow_top+16", H.brow + .016), ("brow_top+8", H.brow + .008), ("brow_top", H.brow),
                    ("brow_top-6", H.brow - .006)):
        edge = []
        for s in (1, -1):
            x = 0.0
            while x < 0.09 and not covered(s * x, z):
                x += 0.0005
            edge.append(round(1000 * x, 1))
        opening[name] = dict(left=edge[0], right=edge[1], width=round(sum(edge), 1))
    inside = 0
    for v in co:
        q, qn, _i, dist = H.bvh.find_nearest(v)
        inside += (v - q).dot(qn) < 0 and dist > 0.0025
    over, used = uv_overlap(mesh.UV)
    main = [lk for lk in locks if lk["layer"] == "lock"]
    widths = [1000 * max(lk["widths"]) for lk in main]
    v = np.array([p[:] for p in co])
    by_z = {}
    for z in (1.64, 1.66, 1.68, 1.70, 1.72, 1.74, 1.76, 1.78):
        band = v[np.abs(v[:, 2] - z) < 0.006]
        by_z["%.2f" % z] = [round(1000 * float(band[:, 0].max())), round(-1000 * float(band[:, 0].min()))] if len(band) else None
    M_ = Map(H)
    edge = [[round(1000 * p.x), round(p.z, 3)] for p in (M_.point(1, 0, t) for t in np.linspace(0, 1, 11))]
    print("EDGE g0 (x mm, z)", edge, "HALFWIDTH [left,right] by z", by_z)
    side_tips = {}
    for name, sg in (("left", 1), ("right", -1)):
        front = [lk for lk in locks if lk["layer"] not in ("stray", "sideburn") and lk["side"] == sg and lk["s"] <= 3.3]
        side_tips[name] = round(min((float(lk["points"][-1].z) for lk in front), default=0), 4)
    low = {}
    for name, sel in (("left", v[:, 0] > H.eye_outer), ("right", v[:, 0] < -H.eye_outer)):
        front = sel & (v[:, 1] < H.C.y - 0.045)
        low[name] = round(float(v[front, 2].min()), 4) if front.any() else None
    return dict(
        tris=len(me.loop_triangles), mass_faces=mass_faces, locks=len(main),
        accents=sum(lk["layer"] == "accent" for lk in locks),
        lock_max_width_mm=[round(min(widths), 1), round(float(np.median(widths)), 1), round(max(widths), 1)] if widths else None,
        non_manifold_edges=open_edges, degenerate_faces=sum(1 for p in me.polygons if p.area < 1e-10),
        verts_deeper_than_2_5mm=int(inside), uv_overlap_texels=over, uv_used=round(used, 3),
        eye_covered_pct=eyes, opening_mm=opening, temple_lowest_tip_z=side_tips, outer_front_low_z=low, eye_z=round(H.eye_z, 4),
        top_z=round(float(v[:, 2].max()), 4), skull_top_z=round(H.top, 4), lowest_z=round(float(v[:, 2].min()), 4),
        width_mm=round(float(v[:, 0].max() - v[:, 0].min()) * 1000, 1))


def save_guides(path, locks, H):
    r = lambda v: [round(float(x), 5) for x in v]
    data = dict(
        head=dict(centre=r(H.C), eye_z=round(H.eye_z, 5), brow_z=round(H.brow, 5), hairline_z=round(H.hairline, 5)),
        note="metres, world space; points run root (part/whorl) to tip; half_width per point",
        locks=[dict(id=lk["id"], layer=lk["layer"], side="L" if lk["side"] > 0 else "R",
                    points=[r(p) for p in lk["points"]], half_width=r([w / 2 for w in lk["widths"]]),
                    normals=[r((p - H.C).normalized()) for p in lk["points"]]) for lk in locks])
    with open(path, "w") as f:
        json.dump(data, f, separators=(",", ":"))


# ---------------------------------------------------------------- preview renders

VIEWS = [("face_front", 0, 0), ("face_34", 35, 0), ("face_34_other", -35, 0), ("face_profile", 90, 0),
         ("back", 180, 8), ("top", 0, 88), ("profile_other", -90, 0), ("back_34", 140, 10)]


def studio_setup():
    """Camera plus the shared studio (avatar/scripts/studio.py); plain suns if that file is missing."""
    sc = bpy.context.scene
    for o in list(sc.collection.all_objects):
        if o.type in ("LIGHT", "CAMERA"):
            bpy.data.objects.remove(o)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.lens = 120
    try:
        sys.path.insert(0, os.path.join(ROOT, "avatar/scripts"))
        import studio
        studio.setup(sc, samples=32)
        return sc, cam, studio.aim
    except ImportError:
        pass
    sc.render.engine = "BLENDER_EEVEE"
    sc.view_settings.view_transform = "Standard"
    lamps = []
    for direction, energy in (((-0.4, 0.5, 0.75), 2.2), ((0.7, 0.0, 0.7), 1.1), ((0.7, 0.35, -0.6), 1.5)):
        li = bpy.data.lights.new("l", "SUN")
        li.energy, li.angle = energy, math.radians(45)
        o = bpy.data.objects.new("l", li)
        sc.collection.objects.link(o)
        lamps.append((o, Vector(direction)))

    def aim(camera):
        bpy.context.view_layer.update()
        basis = camera.matrix_world.to_3x3().normalized()
        for o, d in lamps:
            o.rotation_euler = (basis @ d).to_track_quat("Z", "Y").to_euler()

    return sc, cam, aim


def render(H, folder, views, size):
    sc, cam, aim = studio_setup()
    os.makedirs(folder, exist_ok=True)
    target = Vector((0, H.C.y - 0.005, H.eye_z + 0.012))
    sc.render.resolution_x = sc.render.resolution_y = size
    for name, az, el in VIEWS:
        if name not in views:
            continue
        d = v_az(az, el)
        cam.location = target + d * 1.18
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        aim(cam)
        sc.render.filepath = os.path.join(folder, name + ".png")
        bpy.ops.render.render(write_still=True)


def sheet(folder, path, views):
    tiles = []
    for name in views:
        img = bpy.data.images.load(os.path.join(folder, name + ".png"))
        a = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
        a = a.reshape(img.size[1], img.size[0], 4)
        if img.size[0] == 800:
            a = (a[::2, ::2] + a[1::2, ::2] + a[::2, 1::2] + a[1::2, 1::2]) / 4
        tiles.append(a)
        bpy.data.images.remove(img)
    if len(tiles) > 4:
        tiles += [np.zeros_like(tiles[0])] * (-len(tiles) % 4)
    rows = [np.concatenate(tiles[i:i + 4], 1) for i in range(0, len(tiles), 4)]
    full = np.concatenate(rows[::-1], 0).astype(np.float32)
    img = bpy.data.images.new("sheet", full.shape[1], full.shape[0], alpha=True)
    img.pixels.foreach_set(full.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", default=os.path.join(ROOT, "avatar/work/body/body.blend"))
    ap.add_argument("--out", default=os.path.join(ROOT, "avatar/work/hair"))
    ap.add_argument("--stage", choices=("mass", "front", "all"), default="all")
    ap.add_argument("--clay", action="store_true", help="grey preview renders; hair.blend not saved")
    ap.add_argument("--tag", help="iteration preview: 400 px sheet in renders/<tag>.png, nothing else saved")
    ap.add_argument("--views", help="comma list, with --tag")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    os.makedirs(os.path.join(out, "renders"), exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.body))
    for ob in bpy.data.objects:
        if ob.name.startswith("AV_Hair"):
            ob.hide_render = True
    H = Head()
    o, locks, mesh, mass_faces = build(H, a.stage)
    stats = check(H, o, locks, mesh, mass_faces)
    print("STATS", json.dumps(stats))
    if a.clay:
        m = bpy.data.materials.new("clay")
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (0.32, 0.32, 0.32, 1)
        b.inputs["Roughness"].default_value = 0.65
        o.data.materials[0] = m
    names = [v[0] for v in VIEWS]
    if a.tag:
        views = a.views.split(",") if a.views else names
        folder = os.path.join(out, "renders", "tmp_" + a.tag)
        render(H, folder, views, 400)
        sheet(folder, os.path.join(out, "renders", a.tag + ".png"), [n for n in names if n in views])
        return
    if not a.no_render:
        render(H, os.path.join(out, "renders"), names, 800)
        sheet(os.path.join(out, "renders"), os.path.join(out, "sheet.png"), names)
    if a.clay or a.stage != "all":
        return
    save_guides(os.path.join(out, "hair_guides.json"), locks, H)
    with open(os.path.join(out, "stats.json"), "w") as f:
        json.dump(stats, f, indent=1)
    for ob in list(bpy.data.objects):
        if ob != o:
            bpy.data.objects.remove(ob)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.images, bpy.data.worlds):
        for block in list(coll):
            if block != o.data and block not in list(o.data.materials) and not block.name.startswith("hair_strand"):
                coll.remove(block)
    bpy.data.orphans_purge(do_recursive=True)
    o.data.materials[0].name = "AVM_Hair"
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "hair.blend"), compress=True)
    assert stats["tris"] <= BUDGET, "over budget: %d" % stats["tris"]


main()
