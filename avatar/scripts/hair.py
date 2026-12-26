"""Hybrid hair: AV_Hair_Base (volume shell) + AV_Hair_Locks (large modelled locks) + AV_Hair_Cards (borders),
all reading one baked 2048 atlas. Full documentation: avatar/docs/HAIR.md.

    avatar/scripts/blender.sh --python avatar/scripts/hair.py -- --body avatar/work/body/body.blend

Options: --out DIR (default avatar/work/hair) | --textures DIR (default avatar/textures; baked by hair_bake.py
when missing, or with --rebake) | --no-render | --stage base|locks|cards|full | --mode shaded|silhouette|clay|layers
| --tag NAME and --views a,b (quick iteration renders only, nothing saved).

The body file is only read. Outputs in --out: hair.blend (the three objects), hair.glb, hair_guides.json,
stats.json, sheet.png, layers.png, shading.png, reimport.png. Character's left = +X; az 0 = front (-Y).
"""
import argparse
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hair_bake  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
while not os.path.isdir(os.path.join(ROOT, "avatar", "scripts")) and os.path.dirname(ROOT) != ROOT:
    ROOT = os.path.dirname(ROOT)
MM = 0.001
TEXTURES = os.path.join(ROOT, "avatar/textures")


def smooth(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def v_az(az, el):
    a, e = math.radians(az), math.radians(el)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))


def curve(knots, x):
    """Monotone-safe cubic through (x, y...) knots."""
    k = np.asarray(knots, float)
    xs, ys = k[:, 0], k[:, 1:]
    x = min(xs[-1], max(xs[0], x))
    i = min(len(xs) - 2, max(0, int(np.searchsorted(xs, x, "right")) - 1))
    h = xs[i + 1] - xs[i]
    t = (x - xs[i]) / h

    def slope(j):
        a, b = max(0, j - 1), min(len(xs) - 1, j + 1)
        return (ys[b] - ys[a]) / (xs[b] - xs[a])

    t2, t3 = t * t, t * t * t
    v = ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h * slope(i)
         + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h * slope(i + 1))
    return v if len(v) > 1 else float(v[0])


# ================================================================ head fit
# Everything below is authored in head-relative coordinates, so a new head only needs a rebuild:
#   az  degrees round the head centre, 0 = front (-Y), 90 = his left (+X)
#   u   height, 0 = eye centre, 1 = top of the skull

class Head:
    def __init__(self):
        body = bpy.data.objects["AV_Body"]
        co = [body.matrix_world @ v.co for v in body.data.vertices]
        self.bvh = BVHTree.FromPolygons(co, [list(p.vertices) for p in body.data.polygons])

        def pts(name):
            o = bpy.data.objects[name]
            return [o.matrix_world @ v.co for v in o.data.vertices], o

        eye, _ = pts("AV_Eye_L")
        self.eye_lo, self.eye_hi = min(p.z for p in eye), max(p.z for p in eye)
        self.eye_z = (self.eye_lo + self.eye_hi) / 2
        self.eye_outer = max(p.x for p in eye)
        brow, br = pts("AV_Brows")
        self.brow = max(p.z for p in brow)
        self.brow_bvh = BVHTree.FromPolygons(brow, [list(p.vertices) for p in br.data.polygons])
        self.top = max(p.z for p in co)
        band = [p for p in co if self.eye_z + 0.035 < p.z < self.eye_z + 0.055]
        self.half = max(abs(p.x) for p in band)
        self.C = Vector((0, (min(p.y for p in band) + max(p.y for p in band)) / 2, self.eye_z + 0.012))
        self.k = self.half / 0.0826                 # size of this head against the one the mm values were set on
        self._grid()
        self._hem = {}

    def hem_el(self, az):
        """Elevation of the base hem at azimuth az (cached per degree)."""
        a = int(round(abs(az))) * (1 if az >= 0 else -1)
        if a not in self._hem:
            self._hem[a] = self.el_at(a, self.z(curve(HEM, abs(a))))
        return self._hem[a]

    def z(self, u):
        return self.eye_z + u * (self.top - self.eye_z)

    def skin_r(self, d):
        hit = self.bvh.ray_cast(self.C, d, 0.4)
        return hit[3] if hit[0] is not None else 0.1

    def _grid(self):
        """Scalp radius, smoothed so that the shell hides small skull bumps."""
        r = np.array([[min(0.16, self.skin_r(v_az(i * 5, -72 + j * 3))) for j in range(55)] for i in range(72)])
        for _ in range(12):
            m = (np.roll(r, 1, 0) + np.roll(r, -1, 0) + np.c_[r[:, :1], r[:, :-1]] + np.c_[r[:, 1:], r[:, -1:]]) / 4
            r = np.maximum((r + m) / 2, r - 0.0008)
        self.R = r

    def scalp_r(self, d):
        a = (math.degrees(math.atan2(d.x, -d.y)) % 360) / 5
        e = min(53.999, max(0.0, (math.degrees(math.asin(max(-1, min(1, d.z)))) + 72) / 3))
        i, j = int(a), int(e)
        fa, fe = a - i, e - j
        R = self.R
        return float((R[i % 72, j] * (1 - fa) + R[(i + 1) % 72, j] * fa) * (1 - fe)
                     + (R[i % 72, j + 1] * (1 - fa) + R[(i + 1) % 72, j + 1] * fa) * fe)

    def point(self, d, h):
        """Point at height h (metres) over the scalp along d. Thin hair follows the real skin."""
        skin = self.skin_r(d)
        r = self.scalp_r(d)
        if abs(skin - r) < 0.012:
            r = skin + (r - skin) * smooth(0.002, 0.010, h)
        else:
            r = skin
        if h > 0 and d.y < -0.4:                    # hair over the brow rides on it
            hit = self.brow_bvh.ray_cast(self.C, d, 0.3)
            if hit[0] is not None:
                h = max(h, hit[3] - r + 0.0025)
        return self.C + d * max(r + h, skin + min(h, 0.0008))

    def el_at(self, az, z):
        """Elevation at which the skin under azimuth az is at height z."""
        lo, hi = -70.0, 89.0
        for _ in range(30):
            m = (lo + hi) / 2
            d = v_az(az, m)
            if self.C.z + d.z * self.skin_r(d) < z:
                lo = m
            else:
                hi = m
        return lo


# ================================================================ atlas layout (see hair_bake.py)
def uv_lock(strip, u, across):
    """across 0..1 within one of the six lock strips."""
    return (0.002 + 0.996 * u, 0.25 + 0.125 * strip + 0.004 + 0.117 * across)


def uv_base(u, across):
    return (0.002 + 0.996 * u, 0.125 + 0.004 + 0.117 * across)


def uv_card(tile, u, across):
    return ((tile + 0.01 + 0.98 * u) / 8, 0.002 + 0.121 * across)


# ================================================================ layer 1: base shell
# The volume of the haircut and nothing else. Two zones: a lifted top that overhangs, and short tight sides and
# nape under it. It stops well short of the fringe tips; the locks draw that edge.

# hem height u against |az|: front hairline, temple recess, broken diagonal to the sideburn, over the ear, nape
HEM = [(0, .58), (8, .54), (18, .59), (32, .52), (44, .34), (54, .25), (64, .06), (69, -.17), (75.5, -.09), (83, .27),
       (96, .31), (108, .22), (118, -.02), (132, -.22), (150, -.33), (165, -.40), (180, -.42)]
# thickness in mm over the scalp, rows = elevation, columns = |az|
AZ = (0, 30, 55, 80, 105, 140, 180)
THICK = {90: (20, 21, 20, 19, 18, 17, 17),
         65: (22, 24, 24, 20, 18, 18, 17),
         45: (14, 23, 23, 17, 15, 17, 18),
         28: (6, 13, 14, 9, 8, 13, 16),
         10: (2, 7, 6, 4, 4, 8, 11),
         -10: (1, 3, 3, 3, 3, 4, 5),
         -45: (1, 2, 2, 2, 2, 2, 3)}
FULLER_LEFT = 1.07


def thickness(H, az, el, x):
    """Base volume in metres at azimuth az (signed degrees), elevation el."""
    a = abs(az)
    rows = sorted(THICK)
    by_az = [curve([(AZ[i], THICK[r][i]) for i in range(len(AZ))], a) for r in rows]
    h = curve(list(zip(rows, by_az)), el)
    if az > 0:
        h *= 1.0 + (FULLER_LEFT - 1.0) * smooth(5, 40, a)
    front = 1.0 - smooth(100, 150, a)
    h *= 1.0 - 0.32 * math.exp(-(x / (9 * MM)) ** 2) * front * smooth(35, 55, el)       # the part
    return h * MM * H.k


def base_columns(n):
    """Signed azimuths, denser at the front and sides where the hem turns."""
    half = curve([(0, 0), (0.45, 70), (0.75, 120), (1, 180)], 0) if False else None
    m = n // 2
    pos = [float(curve([(0, 0), (.3, 45), (.6, 95), (1, 180)], i / m)) for i in range(m + 1)]
    return pos + [-p for p in pos[-2:0:-1]]


# width of the fade above the hem, degrees, against |az|: narrow at the forehead, wide at the nape
FADE = [(0, 5), (22, 6), (40, 13), (90, 12), (110, 16), (130, 24), (180, 26)]
FADE_U = 0.75                      # atlas U where the colour fade starts (BASE_FADE in hair_bake.py)


def base_u(az, el, el_h):
    fade = curve(FADE, abs(az))
    d = el - el_h
    if d < fade:
        return 1.0 - (1.0 - FADE_U) * max(0.0, d) / fade
    return FADE_U * max(0.0, 1.0 - (d - fade) / max(1.0, 90.0 - el_h - fade))


def make_base(H, cols=40, rows=16):
    V, F, UV = [], [], []
    azs = base_columns(cols)
    apex_el = 90.0
    apex = H.point(v_az(0, apex_el), thickness(H, 0, 89, 0.02))
    V.append(apex)
    US = []
    jitter = np.random.default_rng(5)
    for az in azs:
        a = abs(az)
        u = curve(HEM, a)
        el_h = H.el_at(az, H.z(u)) + float(jitter.uniform(-2.2, 2.2)) * smooth(50, 25, a)      # ragged forehead edge
        US.append([0.0])
        for j in range(1, rows + 1):
            v = j / rows
            v = 0.55 * v + 0.45 * v * v * (3 - 2 * v)             # rows gather at the crown and at the hem
            el = apex_el + (el_h - apex_el) * v
            US[-1].append(base_u(az, el, el_h))
            d = v_az(az, el)
            x = d.x * (H.scalp_r(d))
            h = thickness(H, az, el, x)
            edge = smooth(1.0, 0.72, v)                            # thin out into the hem
            h = h * edge + 1.3 * MM * (1 - edge)
            V.append(H.point(d, h))
    n = len(azs)

    def uvs(c, j):
        t = (c / 5.0) % 2.0
        u = (US[int(c) % n][j] + US[int(math.ceil(c)) % n][j]) / 2
        return uv_base(u, 2.0 - t if t > 1.0 else t)

    def vid(c, j):
        return 1 + (c % n) * rows + j - 1

    for c in range(n):
        F.append((0, vid(c + 1, 1), vid(c, 1)))
        UV.append((uvs(c + 0.5, 0), uvs(c + 1, 1), uvs(c, 1)))
        for j in range(1, rows):
            F.append((vid(c, j), vid(c + 1, j), vid(c + 1, j + 1), vid(c, j + 1)))
            UV.append((uvs(c, j), uvs(c + 1, j), uvs(c + 1, j + 1), uvs(c, j + 1)))
    return V, F, UV


def surface(H, d):
    """Radius of the outside of the base along d; the bare skin where the base has ended."""
    az = math.degrees(math.atan2(d.x, -d.y))
    el = math.degrees(math.asin(max(-1.0, min(1.0, d.z))))
    hem = H.hem_el(az)
    h = thickness(H, az, el, d.x * H.scalp_r(d)) * smooth(hem - 2, hem + 16, el)
    return (H.point(d, h) - H.C).length


# ================================================================ layer 2: large locks
# Each lock is authored on its own: (az, el, lift mm) control points from the root on the part or whorl to the
# tip. lift is the height of the lock's crest over the base (over the skin where the base has ended).
# az signed: + his left, - his right. width in mm is the widest point. twist in degrees turns the section.

LOCKS = [
    # ---- left curtain, front to back
    ("L1", 22, 0, [(2, 41, -2), (13, 46, 11), (23, 35, 13), (21, 21, 8), (20, 7, 5)]),
    ("L2", 34, 12, [(2, 50, -2), (18, 55, 9), (34, 40, 15), (34, 23, 11), (29.5, 11, 8), (40.5, 0, 7)]),
    ("L3", 30, -10, [(4, 63, -2), (22, 65, 10), (37, 46, 11), (42, 29, 9), (46, 12, 7), (51, -3, 6)]),
    ("L4", 17, 20, [(3, 48, -1), (24, 59, 10), (52, 46, 11), (67, 30, 10), (64, 17, 4)]),
    ("L5", 36, -8, [(10, 74, -2), (46, 66, 11), (64, 50, 10), (69, 36, 6), (66, 24, 3)]),
    ("L6", 30, 6, [(30, 84, -2), (72, 68, 9), (86, 52, 8), (87, 37, 6), (82, 27, 3)]),
    # ---- right curtain, a little flatter
    ("R1", 24, -6, [(-2, 40, -2), (-13, 45, 9), (-22, 34, 11), (-20, 21, 8), (-20, 7, 5)]),
    ("R2", 36, -12, [(-2, 51, -2), (-18, 55, 9), (-34, 40, 13), (-34, 23, 10), (-30, 9, 8), (-42, -4, 6)]),
    ("R3", 26, 14, [(-4, 66, -2), (-23, 64, 10), (-36, 45, 11), (-41, 28, 9), (-46, 12, 7), (-52, -1, 5)]),
    ("R4", 16, -24, [(-3, 47, -1), (-22, 52, 9), (-40, 35, 10), (-47, 18, 11), (-42, 6, 8)]),
    ("R5", 36, 8, [(-12, 76, -2), (-50, 66, 10), (-66, 50, 9), (-70, 36, 6), (-68, 23, 3)]),
    ("R6", 28, -4, [(-36, 83, -2), (-76, 68, 8), (-88, 52, 7), (-89, 37, 5), (-83, 27, 3)]),
    # ---- crown and sides, from the whorl forward and down
    ("CL", 38, 10, [(160, 66, -2), (132, 70, 9), (108, 55, 8), (106, 39, 5), (105, 27, 2)]),
    ("CR", 36, -10, [(-165, 68, -2), (-134, 70, 8), (-110, 55, 8), (-108, 39, 5), (-108, 26, 2)]),
    ("TL", 22, 14, [(12, 84, -2), (96, 82, 6), (142, 68, 6), (156, 50, 5), (160, 38, 3)]),
    ("TR", 20, -18, [(-30, 82, -2), (-108, 80, 6), (-150, 66, 6), (-157, 48, 5), (-154, 36, 3)]),
    # ---- back, whorl to nape
    ("B1", 36, 8, [(175, 66, -2), (145, 58, 8), (122, 36, 7), (118, 14, 4), (122, 2, 2)]),
    ("B2", 34, -6, [(178, 70, -2), (162, 48, 9), (146, 24, 7), (140, 2, 5), (142, -12, 3)]),
    ("B3", 40, 6, [(-175, 72, -2), (178, 46, 9), (168, 20, 7), (162, -2, 5), (164, -17, 3)]),
    ("B4", 32, -8, [(-172, 66, -2), (-160, 46, 8), (-164, 22, 7), (-172, 0, 5), (-176, -15, 3)]),
    ("B5", 36, 8, [(-168, 68, -2), (-140, 50, 8), (-140, 26, 7), (-150, 4, 4), (-152, -10, 3)]),
    ("B6", 34, -10, [(-160, 72, -2), (-122, 56, 8), (-116, 34, 7), (-118, 14, 4), (-126, 2, 2)]),
    # ---- two that cross the flow and lift off the crown outline
    # the one loose strand: from the part down across the right of the forehead, ending above the brow
    ("S1", 4.2, 20, [(3, 42, 0), (-2, 35, 7), (-9, 26, 5), (-10, 17, 4), (-5, 11, 4)]),
    ("X2", 16, -30, [(170, 60, -1), (-156, 62, 7), (-132, 50, 9), (-122, 36, 8), (-120, 26, 4)]),
]
SEG = 16
BLUNT = dict(L2=0.62, R1=0.66, R3=0.60)      # how far the tip narrows (default 0.88): these end less like needles
SHEEN_MIX = 0.62                              # lock normals are bent towards the head's radial direction
WIDTH = 1.22                      # scales every lock
MAX_WIDTH = 39.0                  # mm on the reference head
# S-curve of each lock, mm of sideways swing at its two halves (+ towards one side, then the other)
SWAY = dict(L1=2, L2=-5, L3=6, L4=-4, L5=5, L6=-3, R1=-2, R2=5, R3=-6, R4=4, R5=-5, R6=3,
            CL=6, CR=-6, TL=-5, TR=5, B1=-7, B2=5, B3=-4, B4=6, B5=-6, B6=4, X2=0, S1=1.5)
TOP_U = (-1.0, -0.62, 0.0, 0.62, 1.0)
BOT_U = (0.55, 0.0, -0.55)


def catmull(P, n):
    """Centripetal Catmull-Rom through the points, resampled to n+1 points evenly by length."""
    P = [np.asarray(p, float) for p in P]
    P = [2 * P[0] - P[1]] + P + [2 * P[-1] - P[-2]]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1:i + 3]
        t = [0.0]
        for a, b in ((p0, p1), (p1, p2), (p2, p3)):
            t.append(t[-1] + max(1e-6, np.linalg.norm((b - a)[:3])) ** 0.5)
        for x in np.linspace(t[1], t[2], 24, endpoint=False):
            def lerp(a, b, ta, tb):
                return a * ((tb - x) / (tb - ta)) + b * ((x - ta) / (tb - ta))
            a1, a2, a3 = lerp(p0, p1, t[0], t[1]), lerp(p1, p2, t[1], t[2]), lerp(p2, p3, t[2], t[3])
            out.append(lerp(lerp(a1, a2, t[0], t[2]), lerp(a2, a3, t[1], t[3]), t[1], t[2]))
    out.append(P[-2])
    out = np.array(out)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(out[:, :3], axis=0), axis=1))]
    s = np.linspace(0, d[-1], n + 1)
    return np.stack([np.interp(s, d, out[:, k]) for k in range(out.shape[1])], 1)


def lock_path(H, ctrl):
    """Centreline on the head: directions and lifts interpolated, then measured from the base surface."""
    pts = [(*(v_az(a, e) * 0.1), h * MM) for a, e, h in ctrl]
    path, lift = [], []
    for row in catmull(pts, SEG):
        d = Vector(row[:3]).normalized()
        path.append(H.C + d * (surface(H, d) + row[3] * H.k))
        lift.append(row[3] * H.k)
    for _ in range(2):                                   # the base has small steps; a lock does not
        path = [path[0]] + [(path[i - 1] + path[i] * 2 + path[i + 1]) / 4 for i in range(1, SEG)] + [path[-1]]
    return path, lift


def clear(H, p, gap):
    """Push p out so that it stays gap metres over the skin and brows."""
    d = (p - H.C).normalized()
    r = H.skin_r(d)
    if d.y < -0.4:
        hit = H.brow_bvh.ray_cast(H.C, d, 0.3)
        if hit[0] is not None:
            r = max(r, hit[3] + 0.002)
    return H.C + d * max((p - H.C).length, r + gap)


def make_locks(H, under_base):
    V, F, UV, VU, guides = [], [], [], [], []
    for li, (name, width, twist, ctrl) in enumerate(LOCKS):
        path, lift = lock_path(H, ctrl)
        rings, widths = [], []
        for i in range(SEG + 1):
            x = i / SEG
            T = (path[min(SEG, i + 1)] - path[max(0, i - 1)]).normalized()
            N = (path[i] - H.C).normalized()
            N = (N - T * N.dot(T)).normalized()
            B = T.cross(N).normalized()
            p0 = path[i] + B * (SWAY[name] * MM * H.k * math.sin(2 * math.pi * x) * (1 - 0.3 * x))
            a = math.radians(twist) * math.sin(math.pi * x)
            N, B = N * math.cos(a) + B * math.sin(a), B * math.cos(a) - N * math.sin(a)
            w = min(MAX_WIDTH, width * WIDTH) * MM * H.k / 2 * (0.55 + 0.45 * smooth(0.0, 0.3, x)) * (1 - BLUNT.get(name, 0.88) * smooth(0.55, 1.0, x) ** 1.3)
            dome = min(0.36 * w + 0.6 * MM, 6.5 * MM)
            sink = smooth(0.0, 0.18, x)                  # the root is buried
            ring = []
            for u in TOP_U:
                p = p0 + B * (w * u) + N * (-dome * abs(u) ** 1.8 - (1 - sink) * 1.5 * MM * abs(u))
                ring.append(clear(H, p, 0.9 * MM))
            for u in BOT_U:
                p = p0 + B * (w * u) + N * (-dome - 1.6 * MM * (1 - u * u) * min(1.0, w / (6 * MM)))
                ring.append(clear(H, p, 0.3 * MM))
            rings.append(ring)
            widths.append(2 * w)
        tip = sum(rings[-1], Vector()) / len(rings[-1])
        tip = path[-1] * 0.6 + tip * 0.4
        base = len(V)
        n = len(TOP_U) + len(BOT_U)
        for ring in rings[:-1]:
            V.extend(ring)
        V.append(tip)
        end = len(V) - 1
        strip = (li * 5 + 1) % 6
        across = [0.04 + 0.34 * (u + 1) for u in TOP_U] + [0.75 + 0.11 * (u + 1) for u in BOT_U]
        for i in range(SEG):
            VU.extend(uv_lock(strip, i / SEG, c) for c in across)
        VU.append(uv_lock(strip, 1.0, 0.38))
        hidden = [under_base(p) for p in V[base:end]] + [False]
        faces = []
        for i in range(SEG - 1):
            for c in range(n):
                a, b = base + i * n + c, base + i * n + (c + 1) % n
                faces.append(((a, b, b + n, a + n), c >= len(TOP_U) - 1))
        for c in range(n):
            a, b = base + (SEG - 1) * n + c, base + (SEG - 1) * n + (c + 1) % n
            faces.append(((a, b, end), c >= len(TOP_U) - 1))
        for f, below in faces:
            if all(hidden[v - base] for v in f) and (below or max(f) - base < 2 * n):
                continue                                 # never seen: inside the base
            F.append(f)
            UV.append(tuple(VU[v] for v in f))
        guides.append(dict(name=name, width_mm=width, points=[[round(c, 5) for c in p] for p in path],
                           widths=[round(w, 5) for w in widths]))
    used = sorted({v for f in F for v in f})
    remap = {v: i for i, v in enumerate(used)}
    return [V[v] for v in used], [tuple(remap[v] for v in f) for f in F], UV, guides


# ================================================================ layer 3: border cards
# Only at the borders, two deep: they feather the hem of the base and the ends of the locks. Each card is a strip
# along a short path, curved across, dense at the root (hidden) and thinning in the atlas alpha towards the tip.

CARD_SEG = 4
FRINGE = ("L1", "L2", "L3", "L4", "L5", "R1", "R2", "R3", "R4", "R5")
OTHER_TIPS = ("L6", "R6", "CL", "CR", "TL", "TR", "B1", "B2", "B3", "B4", "B5", "B6")
# flyaways: (az, el, lift mm) paths, low over the outline so that they never read as wire loops
FLY = [[(10, 50, 3), (28, 55, 6), (46, 48, 6), (56, 38, 4)],
       [(-14, 60, 3), (-36, 62, 6), (-54, 52, 5), (-62, 42, 3)],
       [(48, 26, 3), (58, 20, 5), (68, 12, 5), (73, 4, 4)]]

def surface_path(H, pts, n):
    """(az, el, lift mm) points -> n+1 points over the hair surface."""
    rows = [(*(v_az(a, e) * 0.1), h * MM * H.k) for a, e, h in pts]
    out = []
    for row in catmull(rows, n):
        d = Vector(row[:3]).normalized()
        out.append(H.C + d * (surface(H, d) + row[3]))
    return out


def make_cards(H, guides):
    rng = np.random.default_rng(31)
    V, F, UV, specs = [], [], [], []

    def card(path, w0, w1, tile, bow=1.0, gap=0.5):
        base = len(V)
        n = len(path) - 1
        for i, p in enumerate(path):
            x = i / n
            T = (path[min(n, i + 1)] - path[max(0, i - 1)]).normalized()
            N = (p - H.C).normalized()
            B = T.cross(N).normalized()
            w = (w0 + (w1 - w0) * x) * MM * H.k / 2
            for u in (-1.0, 0.0, 1.0):
                q = p + B * (w * u) + N * ((1 - u * u) * bow * MM)
                V.append(clear(H, q, gap * MM))
        for i in range(n):
            for k in range(2):
                a = base + i * 3 + k
                quad = [a, a + 3, a + 4, a + 1]
                uv = [uv_card(tile, i / n, k / 2), uv_card(tile, (i + 1) / n, k / 2),
                      uv_card(tile, (i + 1) / n, (k + 1) / 2), uv_card(tile, i / n, (k + 1) / 2)]
                nrm = (V[quad[1]] - V[quad[0]]).cross(V[quad[3]] - V[quad[0]])
                if nrm.dot(V[a] - H.C) < 0:
                    quad.reverse()
                    uv.reverse()
                F.append(tuple(quad))
                UV.append(tuple(uv))
        specs.append(n)

    # hem: sideburns, round the ears and the nape; two layers, the upper one shorter and offset
    for side in (1, -1):
        for layer, (first, step, up, down, lift) in enumerate(((42, 5.3, 8.0, 4.0, 0.6), (45, 6.5, 13.0, 0.5, 1.4))):
            az = first + (0 if side > 0 else 2.5)
            tiles = (0, 2) if layer == 0 else (2, 3)          # only the outer layer leans towards the skin
            while az <= 180:
                hem = H.hem_el(side * az)
                if 73 < az < 85:                             # a card here lands on the top of the ear
                    az += step
                    continue
                nape = smooth(105, 140, az)
                burn = smooth(62, 70, az) * smooth(92, 84, az)
                back = 3.5 * smooth(40, 62, az) * smooth(95, 80, az) + 2.0 * smooth(100, 115, az) * smooth(175, 140, az)
                drop = down * (1 + 0.5 * nape + 0.3 * burn) * rng.uniform(0.7, 1.25)
                root = (side * (az - back), H.hem_el(side * (az - back)) + up + 2 * nape, -0.4)
                tip = (side * (az + rng.uniform(-2, 2)), hem - drop, 0.7)
                mid = (side * (az - back * 0.4), (root[1] + tip[1]) / 2, lift + 0.4)
                width = rng.uniform(17, 22) * (1 - 0.15 * burn)
                card(surface_path(H, [root, mid, tip], 3), width * 0.7, width * 0.7, int(rng.integers(*tiles)))
                az += step * rng.uniform(0.85, 1.1)
    # front hairline and part: short darker cards of uneven length crossing the edge of the base, skin between
    for side in (1, -1):
        for az in (1.5, 5.5, 10, 15.5, 21, 28, 36):
            az += rng.uniform(-1.2, 1.2)
            hem = H.hem_el(side * az)
            pts = [(side * max(0.5, az - 2), hem + 7, -0.4), (side * (az + 1.5), hem + 2.5, 0.9),
                   (side * (az + rng.uniform(2, 5)), hem - rng.uniform(1.0, 6.0), 0.7)]
            card(surface_path(H, pts, 3), rng.uniform(4, 7), 3.0, 2)
    # lock ends: the card carries on where the lock stops
    for g in guides:
        name = g["name"]
        P = [Vector(p) for p in g["points"]]
        W = g["widths"]
        if name in FRINGE:
            layers = ((-6, 10.0, 0.62, 0.2), (-4, 5.0, 0.42, 1.2))
        elif name in OTHER_TIPS:
            layers = ((-5, 8.0, 0.62, 0.3),)
        else:
            continue
        for k, (start, beyond, wk, lift) in enumerate(layers):
            T = (P[-1] - P[-3]).normalized()
            T = (T + Vector((0, 0, -0.25))).normalized()
            path = [P[start], P[(start - 1) // 2], P[-1], P[-1] + T * beyond * MM * 0.5, P[-1] + T * beyond * MM]
            path = [p + (p - H.C).normalized() * (lift * min(1.0, i / 1.5) - 0.8 * (i == 0)) * MM for i, p in enumerate(path)]
            width = max(7.0, W[start] / MM / H.k * wk * (1 + 0.3 * k))
            card(path, width, width * 0.6, (4, 5)[k] if name in FRINGE else int(rng.integers(3, 5)), gap=0.8)
    for k, pts in enumerate(FLY):
        card(surface_path(H, pts, 4), 9, 6, 6, bow=0.6)
    return V, F, UV


# ================================================================ materials
# Both materials share the three textures, so base, locks and cards have the same colour. Everything colour
# related is already in the textures: glTF keeps image -> socket links, not colour-mixing nodes.

ALPHA_CUTOFF = 0.35
ANISOTROPY = 0.45


def hair_material(name, textures, cards=False, tint=None, textured=True):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Specular IOR Level"].default_value = 0.14
    b.inputs["Specular Tint"].default_value = (0.80, 0.64, 0.54, 1.0)      # warm sheen, never grey plastic

    def image(file, data=True):
        n = nt.nodes.new("ShaderNodeTexImage")
        img = bpy.data.images.load(os.path.join(textures, file), check_existing=True)
        if data:
            img.colorspace_settings.name = "Non-Color"
        n.image = img
        return n

    col = image("hair_color.png", data=False)
    if tint:
        b.inputs["Base Color"].default_value = (*tint, 1)
        b.inputs["Roughness"].default_value = 0.6
    else:
        nt.links.new(col.outputs["Color"], b.inputs["Base Color"])
    if cards:
        less = nt.nodes.new("ShaderNodeMath")
        less.operation = "LESS_THAN"
        less.inputs[1].default_value = ALPHA_CUTOFF
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.inputs[0].default_value = 1.0
        nt.links.new(col.outputs["Alpha"], less.inputs[0])
        nt.links.new(less.outputs[0], inv.inputs[1])
        nt.links.new(inv.outputs[0], b.inputs["Alpha"])
        m.surface_render_method = "DITHERED"
    m.use_backface_culling = not cards                 # only the cards are double sided
    if not textured:
        return m
    orm = image("hair_orm.png")
    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(orm.outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Green"], b.inputs["Roughness"])
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.uv_map = "UVMap"
    nt.links.new(image("hair_normal.png").outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], b.inputs["Normal"])
    tangent = nt.nodes.new("ShaderNodeTangent")
    tangent.direction_type, tangent.uv_map = "UV_MAP", "UVMap"
    nt.links.new(tangent.outputs["Tangent"], b.inputs["Tangent"])
    b.inputs["Anisotropic"].default_value = ANISOTROPY
    group = bpy.data.node_groups.get("glTF Material Output")
    if group is None:
        group = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        group.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
        group.nodes.new("NodeGroupInput")
    occ = nt.nodes.new("ShaderNodeGroup")
    occ.node_tree = group
    nt.links.new(sep.outputs["Red"], occ.inputs["Occlusion"])
    return m


# ================================================================ scene objects

def new_object(name, V, F, UV, mat):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in V], [], F)
    me.update()
    me.uv_layers.new(name="UVMap").data.foreach_set("uv", [c for face in UV for uv in face for c in uv])
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(mat)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def outward(o, centre):
    me = o.data
    s = sum((p.center - centre).dot(p.normal) * p.area for p in me.polygons)
    if s < 0:
        me.flip_normals()


def tris(o):
    return sum(len(p.vertices) - 2 for p in o.data.polygons)


def flat_material(name, rgb, rough=0.6, emission=False):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    if emission:
        b.inputs["Base Color"].default_value = (0, 0, 0, 1)
        b.inputs["Specular IOR Level"].default_value = 0
        b.inputs["Emission Color"].default_value = (*rgb, 1)
        b.inputs["Emission Strength"].default_value = 1
    else:
        b.inputs["Base Color"].default_value = (*rgb, 1)
        b.inputs["Roughness"].default_value = rough
    return m


# ================================================================ checks

def check(H, objs, textures):
    img = bpy.data.images.load(os.path.join(textures, "hair_color.png"), check_existing=True)
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    alpha = px.reshape(h, w, 4)[..., 3]
    trees = []
    for o in objs:
        me = o.data
        V = [v.co.copy() for v in me.vertices]
        uv = np.empty(len(me.loops) * 2, np.float32)
        me.uv_layers[0].data.foreach_get("uv", uv)
        T, U = [], []
        me.calc_loop_triangles()
        for t in me.loop_triangles:
            T.append(tuple(t.vertices))
            U.append([Vector(uv[2 * l:2 * l + 2].tolist()) for l in t.loops])
        trees.append((o.name.endswith("Cards"), BVHTree.FromPolygons(V, T), V, T, U))

    def covered(x, z):
        """Is the face at front point (x, z) hidden by hair? Card texels below the cutoff do not count."""
        start, aim = Vector((x, -0.5, z)), Vector((0, 1, 0))
        skin = H.bvh.ray_cast(start, aim)
        limit = skin[3] if skin[0] is not None else 1e9
        for is_card, tree, V, T, U in trees:
            o = start.copy()
            for _ in range(8):
                hit = tree.ray_cast(o, aim)
                if hit[0] is None or (hit[0] - start).length >= limit:
                    break
                if not is_card:
                    return True
                i = hit[2]
                a, b, c = (V[k] for k in T[i])
                n = (b - a).cross(c - a)
                s = (b - a).cross(hit[0] - a).dot(n) / n.length_squared
                t = (hit[0] - a).cross(c - a).dot(n) / n.length_squared
                uv = U[i][0] * (1 - s - t) + U[i][1] * t + U[i][2] * s
                if alpha[min(h - 1, int(uv.y * h)), min(w - 1, int(uv.x * w))] >= ALPHA_CUTOFF:
                    return True
                o = hit[0] + aim * 1e-4
        return False

    eyes = {}
    for name, s in (("left", 1), ("right", -1)):
        pts = [(s * x, z) for x in np.arange(.014, H.eye_outer, .0015)
               for z in np.arange(H.eye_z - .010, H.eye_hi - .012, .0015)]
        eyes[name] = round(100 * sum(covered(*p) for p in pts) / len(pts), 1)
    opening = {}
    for name, z in (("brow+8", H.brow + .008), ("brow", H.brow), ("brow-6", H.brow - .006)):
        edge = []
        for s in (1, -1):
            x = 0.012                      # past the loose strand
            while x < 0.09 and not covered(s * x, z):
                x += 0.0005
            edge.append(round(1000 * x, 1))
        opening[name] = dict(left=edge[0], right=edge[1], width=round(sum(edge), 1))
    out = dict(eye_covered_pct=eyes, opening_mm=opening, triangles={o.name: tris(o) for o in objs},
               total=sum(tris(o) for o in objs))
    out["degenerate_faces"] = sum(p.area < 1e-10 for o in objs for p in o.data.polygons)
    co = [v.co for o in objs for v in o.data.vertices]
    out["width_mm"] = round(1000 * (max(p.x for p in co) - min(p.x for p in co)), 1)
    out["above_skull_mm"] = round(1000 * (max(p.z for p in co) - H.top), 1)
    return out


# ================================================================ renders

VIEWS = [("front", 0, 0), ("34_l", 35, 0), ("34_r", -35, 0), ("prof_l", 90, 0),
         ("prof_r", -90, 0), ("back", 180, 8), ("top", 0, 88), ("back_34", 140, 10)]


def studio_setup():
    sc = bpy.context.scene
    for o in list(sc.collection.all_objects):
        if o.type in ("LIGHT", "CAMERA"):
            bpy.data.objects.remove(o)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.lens = 120
    sys.path.insert(0, os.path.join(ROOT, "avatar/scripts"))
    import studio
    studio.setup(sc, samples=24)
    return sc, cam, studio.aim


def render(H, folder, views, size, dist=1.18):
    sc, cam, aim = studio_setup()
    os.makedirs(folder, exist_ok=True)
    target = Vector((0, H.C.y - 0.005, H.eye_z + 0.012))
    sc.render.resolution_x = sc.render.resolution_y = size
    for name, az, el in VIEWS:
        if name not in views:
            continue
        d = v_az(az, el)
        cam.location = target + d * dist
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        aim(cam)
        sc.render.filepath = os.path.join(folder, name + ".png")
        bpy.ops.render.render(write_still=True)


# ================================================================ main

def load_body(path):
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(path))
    for o in list(bpy.data.objects):
        if o.name.startswith("AV_Hair"):
            bpy.data.objects.remove(o)
    for m in list(bpy.data.materials):                  # the body file has a placeholder AVM_Hair
        if m.name.startswith("AVM_Hair"):
            bpy.data.materials.remove(m)


def build(H, stage, mats):
    V, F, UV = make_base(H)
    # the base fades out in strands at its hem, so it takes the cut-out material (its own colour in the layers view)
    base = new_object("AV_Hair_Base", V, F, UV, mats[0] if mats[2].name.startswith("AVM_layers") else mats[2])
    outward(base, H.C)
    objs, guides = [base], []
    bvh = BVHTree.FromPolygons(V, F)

    def under_base(p):
        d = (p - H.C).normalized()
        hit = bvh.ray_cast(H.C, d, 0.4)
        return hit[0] is not None and (p - H.C).length < hit[3] - 0.4 * MM

    if stage != "base":
        V2, F2, UV2, guides = make_locks(H, under_base)
        objs.append(new_object("AV_Hair_Locks", V2, F2, UV2, mats[1]))
        me = objs[-1].data
        # one soft sheen over all locks, no bright outline along their edges
        me.normals_split_custom_set_from_vertices(
            [tuple((v.normal * (1 - SHEEN_MIX) + (v.co - H.C).normalized() * SHEEN_MIX).normalized()) for v in me.vertices])
        print("lock crest faces outward: %.2f" % (sum((p.center - H.C).dot(p.normal) > 0 for p in me.polygons) / len(me.polygons)))
    if stage in ("cards", "full"):
        V3, F3, UV3 = make_cards(H, guides)
        cards = new_object("AV_Hair_Cards", V3, F3, UV3, mats[2])
        # shade as one mass with the base: take its normals
        def base_normal(p):
            q, n, _i, _d = bvh.find_nearest(p)
            radial = (p - H.C).normalized()
            if n.dot(radial) < 0:
                n = -n
            out = n + radial
            out.z = max(out.z, 0.15)          # edge hair must not look down, or the nape turns into a dark band
            return out.normalized()

        cards.data.normals_split_custom_set_from_vertices([tuple(base_normal(p)) for p in V3])
        base.data.normals_split_custom_set_from_vertices([tuple(base_normal(v.co)) for v in base.data.vertices])
        objs.append(cards)
    return objs, guides


def materials(mode, textures):
    if mode in ("shaded",):
        solid = hair_material("AVM_Hair", textures)
        return [solid, solid, hair_material("AVM_HairCards", textures, cards=True)]
    if mode == "silhouette":
        pal = [(0.001, 0.001, 0.001)] * 3
    elif mode == "clay":
        pal = [(0.35, 0.35, 0.36)] * 3
    else:
        pal = [(0.05, 0.2, 0.6), (0.7, 0.25, 0.03), (0.1, 0.55, 0.12)]
    mats = []
    for i, c in enumerate(pal):
        if i == 2:
            mats.append(hair_material("AVM_%s_%d" % (mode, i), textures, cards=True, tint=c, textured=False))
        else:
            mats.append(flat_material("AVM_%s_%d" % (mode, i), c, emission=mode == "silhouette"))
    return mats


# ================================================================ outputs
# The body file is only read. hair.blend holds the three hair objects alone, with relative texture paths.

LAYER_COLOURS = [(0.05, 0.2, 0.6), (0.7, 0.25, 0.03), (0.1, 0.55, 0.12)]


def read_png(path):
    img = bpy.data.images.load(path, check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    a = np.empty(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_get(a)
    a = a.reshape(img.size[1], img.size[0], 4)[::-1]
    bpy.data.images.remove(img)
    return (a[..., :3] * 255 + 0.5).astype(np.uint8)


def compose(path, rows, tile):
    """rows of png paths -> one image, tiles downscaled by a whole factor to about `tile` px."""
    out = []
    for row in rows:
        imgs = []
        for f in row:
            a = read_png(f).astype(np.float32)
            k = max(1, a.shape[0] // tile)
            a = sum(a[i::k, j::k] for i in range(k) for j in range(k)) / (k * k)
            imgs.append(a)
        out.append(np.concatenate(imgs, 1))
    hair_bake.write_png(path, np.concatenate(out, 0).astype(np.uint8))


def layer_sheet(H, objs, folder, out):
    """Each layer in its own colour, then the same with its wireframe."""
    views = ["front", "34_l", "prof_l", "back", "top"]
    keep = [o.data.materials[0] for o in objs]
    for i, o in enumerate(objs):
        m = (hair_material("layer%d" % i, TEXTURES, cards=True, tint=LAYER_COLOURS[i], textured=False) if i == 2
             else flat_material("layer%d" % i, LAYER_COLOURS[i]))
        o.data.materials[0] = m
    render(H, os.path.join(folder, "layers"), views, 800)
    black = flat_material("wire", (0.0, 0.0, 0.0), emission=True)
    plain = [flat_material("plain%d" % i, c) for i, c in enumerate(LAYER_COLOURS)]
    wires = []
    for i, o in enumerate(objs):
        o.data.materials[0] = plain[i]                      # cards as whole quads here
        w = o.copy()
        w.data = o.data.copy()
        bpy.context.scene.collection.objects.link(w)
        w.data.materials[0] = black
        mod = w.modifiers.new("wire", "WIREFRAME")
        mod.thickness, mod.use_even_offset = 0.00022, False
        wires.append(w)
    render(H, os.path.join(folder, "wire"), views, 800)
    for w in wires:
        bpy.data.objects.remove(w)
    for o, m in zip(objs, keep):
        o.data.materials[0] = m
    compose(os.path.join(out, "layers.png"),
            [[os.path.join(folder, d, v + ".png") for v in views] for d in ("layers", "wire")], 400)


def shading_sheet(H, folder, out):
    """Rows: the studio, one hard light from the side, backlit. Columns: front, 34, back 34."""
    views = ["front", "34_l", "back_34"]
    sc, cam, aim = studio_setup()
    sc.render.resolution_x = sc.render.resolution_y = 800
    target = Vector((0, H.C.y - 0.005, H.eye_z + 0.012))
    rows = []
    for name, sun in (("studio", None), ("side", (1.0, 0.25, 0.15)), ("backlit", (0.25, 0.55, -1.0))):
        aim(cam)
        lamps = [o for o in sc.collection.objects if o.name.startswith("ST_")]
        for o in lamps:
            o.hide_render = sun is not None
        extra = None
        if sun:
            light = bpy.data.lights.new("test", "SUN")
            light.energy, light.angle = (4.5 if name == "side" else 6.0), math.radians(3)
            extra = bpy.data.objects.new("test", light)
            sc.collection.objects.link(extra)
        row = []
        for v, az, el in VIEWS:
            if v not in views:
                continue
            d = v_az(az, el)
            cam.location = target + d * 1.18
            cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
            aim(cam)
            if extra:
                basis = cam.matrix_world.to_3x3().normalized()
                extra.rotation_euler = (basis @ Vector(sun)).to_track_quat("Z", "Y").to_euler()
            sc.render.filepath = os.path.join(folder, "shading", name + "_" + v + ".png")
            bpy.ops.render.render(write_still=True)
            row.append(sc.render.filepath)
        rows.append(row)
        if extra:
            bpy.data.objects.remove(extra)
    compose(os.path.join(out, "shading.png"), rows, 400)


def export_glb(objs, path):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True,
                              export_tangents=True, export_normals=True)
    blob = open(path, "rb").read()
    doc = json.loads(blob[20:20 + int.from_bytes(blob[12:16], "little")])
    mats = {}
    for m in doc["materials"]:
        pbr = m.get("pbrMetallicRoughness", {})
        mats[m["name"]] = dict(alphaMode=m.get("alphaMode", "OPAQUE"), alphaCutoff=m.get("alphaCutoff"),
                               doubleSided=m.get("doubleSided", False), baseColorTexture="baseColorTexture" in pbr,
                               roughnessTexture="metallicRoughnessTexture" in pbr, normalTexture="normalTexture" in m,
                               occlusionTexture="occlusionTexture" in m,
                               extensions={k: v for k, v in m.get("extensions", {}).items()})
    prims = [sorted(p["attributes"]) for mesh in doc["meshes"] for p in mesh["primitives"]]
    return dict(bytes=len(blob), materials=mats, attributes=prims, images=len(doc.get("images", [])))


def reimport_check(body, glb, folder, out):
    load_body(body)
    H = Head()
    bpy.ops.import_scene.gltf(filepath=glb)
    views = ["front", "34_l", "prof_r", "back"]
    render(H, os.path.join(folder, "reimport"), views, 800)
    compose(os.path.join(out, "reimport.png"), [[os.path.join(folder, "reimport", v + ".png") for v in views]], 400)


def save_blend(objs, path):
    for o in list(bpy.data.objects):
        if o not in objs:
            bpy.data.objects.remove(o)
    bpy.ops.outliner.orphans_purge(do_recursive=True)
    bpy.context.preferences.filepaths.save_version = 0          # no .blend1
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=True)
    bpy.ops.file.make_paths_relative()
    bpy.ops.wm.save_mainfile(compress=True)


def main():
    global TEXTURES
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", default=os.path.join(ROOT, "avatar/work/body/body.blend"))
    ap.add_argument("--out", default=os.path.join(ROOT, "avatar/work/hair"))
    ap.add_argument("--textures", default=os.path.join(ROOT, "avatar/textures"))
    ap.add_argument("--stage", default="full", choices=["base", "locks", "cards", "full"])
    ap.add_argument("--mode", default="shaded", choices=["shaded", "silhouette", "clay", "layers"])
    ap.add_argument("--views", default=",".join(v[0] for v in VIEWS))
    ap.add_argument("--tag", default="", help="only render this iteration into out/renders/TAG")
    ap.add_argument("--size", type=int, default=800)
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--rebake", action="store_true")
    a = ap.parse_args(argv)
    TEXTURES = os.path.abspath(a.textures)
    body, out = os.path.abspath(a.body), os.path.abspath(a.out)
    if a.rebake or not os.path.exists(os.path.join(TEXTURES, "hair_color.png")):
        hair_bake.bake(TEXTURES)
    os.makedirs(out, exist_ok=True)
    load_body(body)
    H = Head()
    objs, guides = build(H, a.stage, materials(a.mode, TEXTURES))
    stats = check(H, objs, TEXTURES)
    renders = os.path.join(out, "renders")
    views = a.views.split(",")
    if a.tag or a.stage != "full" or a.mode != "shaded":
        print("STATS", json.dumps(stats))
        render(H, os.path.join(renders, a.tag or a.mode), views, a.size)
        return
    with open(os.path.join(out, "hair_guides.json"), "w") as f:
        json.dump(dict(units="m", head=dict(centre=list(H.C), eye_z=H.eye_z, top_z=H.top), locks=guides), f)
    if not a.no_render:
        render(H, os.path.join(renders, "final"), views, 800)
        final = [os.path.join(renders, "final", v + ".png") for v in views]
        compose(os.path.join(out, "sheet.png"), [final[i:i + 4] for i in range(0, len(final), 4)], 400)
        layer_sheet(H, objs, renders, out)
        shading_sheet(H, renders, out)
    glb = os.path.join(out, "hair.glb")
    stats["glb"] = export_glb(objs, glb)
    stats["textures_bytes"] = {f: os.path.getsize(os.path.join(TEXTURES, f))
                               for f in ("hair_color.png", "hair_normal.png", "hair_orm.png")}
    with open(os.path.join(out, "stats.json"), "w") as f:
        json.dump(stats, f, indent=1)
    print("STATS", json.dumps(stats))
    save_blend(objs, os.path.join(out, "hair.blend"))
    if not a.no_render:
        reimport_check(body, glb, renders, out)


main()
