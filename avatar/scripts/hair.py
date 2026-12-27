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


def wrap(az):
    return (az + 180.0) % 360.0 - 180.0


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
        self._landmarks(co)
        self._grid()
        self._hem = {}

    def _landmarks(self, co):
        """Ears found by shape (no vertex indices): what stands out more than EAR_OUT from the side of the head
        measured above them, at the same depth. Gives ear top, lobe, front and back."""
        P = np.array([p[:] for p in co])
        above = P[(P[:, 2] > self.eye_z + 0.040) & (P[:, 2] < self.eye_z + 0.060)]
        ys = np.arange(-0.046, 0.076, 0.005) + self.C.y
        side = np.array([np.abs(above[np.abs(above[:, 1] - y) < 0.006, 0]).max(initial=0.0) for y in ys])
        ear = P[(P[:, 2] > self.eye_z - 0.075) & (P[:, 2] < self.eye_z + 0.030) & (P[:, 1] > self.C.y - 0.041) & (P[:, 1] < self.C.y + 0.059)]
        ear = ear[np.abs(ear[:, 0]) > np.interp(ear[:, 1], ys, side) + EAR_OUT]
        if len(ear) < 20:
            raise SystemExit("no ears found on AV_Body: check EAR_OUT")
        lm = dict(eartop=ear[ear[:, 2].argsort()[-4:]], lobe=ear[ear[:, 2].argsort()[:4]],
                  front=ear[ear[:, 1].argsort()[:4]], rear=ear[ear[:, 1].argsort()[-4:]])
        self.z_knots = [float(lm["lobe"][:, 2].mean()) / MM, float(lm["eartop"][:, 2].mean()) / MM, self.top / MM]

        # front and back edge: side rays along the ear, looking for where the surface steps out of the head
        def side_x(y, z):
            hit = self.bvh.ray_cast(Vector((0.3, y, z)), Vector((-1, 0, 0)))
            return hit[0].x if hit[0] is not None else 0.0

        front, rear = [], []
        for z in np.arange(self.z_knots[0] * MM + 0.004, self.z_knots[1] * MM - 0.002, 0.004):
            y0 = self.C.y
            for edge, ys, ref in ((front, np.arange(-0.012, 0.024, 0.001) + y0, y0 - 0.012),
                                  (rear, np.arange(0.039, 0.004, -0.001) + y0, y0 + 0.039)):
                base = side_x(ref, z)
                y = next((y for y in ys if side_x(y, z) > base + EAR_STEP), None)
                if y is not None:
                    edge.append((y, side_x(y, z)))
        self.az_knots = [0.0, 30.0] + [math.degrees(math.atan2(x, -(y - self.C.y)))
                                       for y, x in (min(front), max(rear))] + [180.0]

    def wz(self, z):
        """A height authored on the reference head (mm) -> metres on this one, held to lobe, ear top and skull."""
        r, n = REF_Z, self.z_knots
        if z < r[0]:
            return (z - r[0] + n[0]) * MM
        return float(np.interp(z, r, n)) * MM + max(0.0, z - r[-1]) * MM

    def wa(self, az):
        """An azimuth authored on the reference head -> this one, held to the front and back of the ear."""
        return math.copysign(float(np.interp(abs(az), REF_AZ, self.az_knots)), az)

    def hem_z(self, az):
        """Height (m) of the hem at azimuth az of this head."""
        a = float(np.interp(abs(az), self.az_knots, REF_AZ))
        return self.wz(REF_EYE + curve(HEM, a) * (REF_Z[-1] - REF_EYE))

    def hem_el(self, az):
        """Elevation of the hem at azimuth az (cached per quarter degree)."""
        a = round(az * 4) / 4
        if a not in self._hem:
            self._hem[a] = self.el_at(a, self.hem_z(a))
        return self._hem[a]

    def dz(self, d, az):
        """mm of the skin along d above the hem at that azimuth."""
        return (self.C.z + d.z * self.skin_r(d) - self.hem_z(az)) / MM / self.k

    def at(self, az, z):
        """(azimuth, elevation) on this head of a point authored as (azimuth, height in mm) on the reference head."""
        a = self.wa(az)
        return a, self.el_at(a, self.wz(z))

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
            # a steep ray can miss the skin and leave through the open neck: that counts as below, not as skin_r's 0.1 m
            hit = self.bvh.ray_cast(self.C, d, 0.4)
            if hit[0] is None or self.C.z + d.z * hit[3] < z:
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

# Landmarks: the ears and the top of the skull, and what they measured on the head the cut was designed on (mm).
EAR_OUT = 0.0025                           # how far the ear stands out from the head above it
EAR_STEP = 0.004                           # and from the skin in front of and behind it
REF_Z = [1654.1, 1694.4, 1808.8]           # foot of the ear (where it starts to stand out), ear top, skull top
REF_EYE = 1686.0
REF_AZ = [0.0, 30.0, 84.37, 104.59, 180.0]      # 0, 30, front and back of the ear, 180

# hem height u (0 = eye centre, 1 = top of the skull) against |az|: front hairline, temple recess, soft square
# sideburn, arch over the ear, steep drop behind it, round turn into the nape
HEM = [(0, .58), (8, .54), (18, .59), (32, .52), (44, .34), (54, .25), (58, .07), (61, -.155), (63, -.18), (70, -.18),
       (73, -.14), (75.5, .02), (78, .10), (82, .170), (90, .174), (100, .168), (105, .12), (110, .0), (116, -.17), (122, -.33),
       (130, -.43), (140, -.495), (150, -.54), (160, -.57), (170, -.588), (180, -.594)]
# thickness in mm over the scalp, rows = elevation, columns = |az|
AZ = (0, 30, 55, 80, 105, 140, 180)
THICK = {90: (16, 17, 16, 15, 14, 13, 13),
         65: (18, 20, 20, 16, 13, 12, 11),
         45: (14, 23, 23, 14.5, 13, 14, 15),
         28: (6, 13, 14, 7.5, 7, 12, 15),
         10: (2, 7, 6, 4, 4, 8, 11),
         -10: (1, 3, 3, 3, 3, 4, 5),
         -45: (1, 2, 2, 2, 2, 2, 3)}
FULLER_LEFT = 1.07
PART_X = 8 * MM                  # the part lies this far to his right of the middle


def thickness(H, az, el, x):
    """Base volume in metres at azimuth az (signed degrees), elevation el."""
    a = abs(az)
    rows = sorted(THICK)
    by_az = [curve([(AZ[i], THICK[r][i]) for i in range(len(AZ))], a) for r in rows]
    h = curve(list(zip(rows, by_az)), el)
    if az > 0:
        h *= 1.0 + (FULLER_LEFT - 1.0) * smooth(5, 40, a)
    front = 1.0 - smooth(100, 150, a)
    h *= 1.0 - 0.32 * math.exp(-((x + PART_X) / (9 * MM)) ** 2) * front * smooth(35, 55, el)       # the part
    return h * MM * H.k


# the low scissor taper: total thickness (mm) against mm above the hem, at the side and at the back
TAPER_SIDE = [(-2, 0.0), (0, 0.7), (10, 3.0), (20, 5.0), (32, 7.0), (46, 11.0), (56, 14.0), (76, 17.0), (100, 20.0)]
TAPER_BACK = [(-2, 0.0), (0, 0.5), (10, 1.0), (20, 1.5), (32, 2.0), (46, 2.75), (56, 3.5), (71, 5.0), (91, 9.0),
              (115, 14.0), (140, 17.0)]


def shell_h(H, az, el, edge=None):
    """Height of the shell over the scalp (m): front and top from THICK, sides and back from the taper.
    edge is the hem fade of the front; None takes the one in degrees that the locks ride on."""
    d = v_az(az, el)
    a = abs(az)
    front = thickness(H, az, el, d.x * H.scalp_r(d))
    if edge is None:
        hem = H.hem_el(az)
        front *= smooth(hem - 2, hem + 16, el)
    else:
        front = front * edge + 1.3 * MM * (1 - edge)
    w = smooth(40, 58, a)
    if w <= 0:
        return front
    dz = H.dz(d, az)
    b = smooth(112, 148, a)
    side = float(np.interp(dz, *zip(*TAPER_SIDE)))
    back = float(np.interp(dz, *zip(*TAPER_BACK)))
    taper = side * (1 - b) + back * b
    taper -= 4.0 * smooth(28, 46, dz) * (1 - b)                 # the locks lie on top and add their depth
    taper *= (1.0 + (FULLER_LEFT - 1.0) * (az > 0) * smooth(30, 60, dz)) * MM * H.k
    up = smooth(58 + 34 * b, 92 + 40 * b, dz)                    # above the taper: the volume of the top
    taper = taper * (1 - up) + thickness(H, az, el, d.x * H.scalp_r(d)) * up
    return front * (1 - w) + taper * w


# shell columns (|az| on the reference head): packed where the hem turns, at the sideburn and behind the ear
COLS = [0, 6, 12, 18, 25, 32, 39, 46, 53, 58, 60.5, 62, 66, 70, 74, 77.5, 79, 80.5, 82, 86, 91, 96, 101, 105, 108,
        111, 114, 117, 120, 124, 128, 132, 137, 142, 147, 153, 159, 165, 170, 175, 180]


def base_columns(H):
    pos = [H.wa(c) for c in COLS]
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


def make_base(H, rows=18):
    V, F, UV = [], [], []
    azs = base_columns(H)
    apex_el = 90.0
    apex = H.point(v_az(0, apex_el), thickness(H, 0, 89, 0.02))
    V.append(apex)
    US = []
    jitter = np.random.default_rng(5)
    for az in azs:
        a = abs(az)
        # forehead: the shell stops short of the hairline, so that only cards draw the edge (its own end is square)
        el_h = H.el_at(az, H.hem_z(az)) + (1.8 + float(jitter.uniform(-0.8, 0.8))) * smooth(50, 25, a)
        if 56 < a < 76:                                           # sideburn foot: only strands draw it
            el_h = H.el_at(az, H.hem_z(az) + (11.0 + float(jitter.uniform(-2.5, 2.5))) * MM)
        US.append([0.0])
        for j in range(1, rows + 1):
            v = j / rows
            v = 0.55 * v + 0.45 * v * v * (3 - 2 * v)             # rows gather at the crown and at the hem
            el = apex_el + (el_h - apex_el) * v
            d = v_az(az, el)
            uf = base_u(az, el, el_h)
            dz = max(0.0, H.dz(d, az))                              # sides and back: skin only in the last 6 mm
            us = 1.0 - (1.0 - FADE_U) * dz / 6 if dz < 6 else FADE_U * max(0.0, 1 - (dz - 6) / 170)
            w = smooth(40, 60, a)
            US[-1].append(uf * (1 - w) + us * w)
            V.append(H.point(d, shell_h(H, az, el, smooth(1.0, 0.72, v))))
    n = len(azs)

    turn = [a % 360 for a in azs]
    turn = [t if i == 0 or t > 0 else 360.0 for i, t in enumerate(turn)]

    def uvs(c, j):
        k = int(math.floor(c))                                   # strands by arc, not by column
        a0, a1 = turn[k % n], turn[(k + 1) % n] + (360.0 if (k + 1) % n == 0 else 0.0)
        t = (a0 + (a1 - a0) * (c - k)) / 27.69 % 2.0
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
    return (H.point(d, shell_h(H, az, el)) - H.C).length


# ================================================================ layer 2: large locks
# Each lock is authored on its own: (az, el, lift mm) control points from the root on the part or whorl to the
# tip. lift is the height of the lock's crest over the base (over the skin where the base has ended).
# az signed: + his left, - his right. width in mm is the widest point. twist in degrees turns the section.

LOCKS = [
    # ---- the fringe: from a part 8 mm to his right of the middle, the mass sweeps to HIS LEFT down to the brow and the
    # outer eye corner, in overlapping locks of different lengths (L1-L4, and R1, the short one that closes the middle)
    ("L1", 27, 4, [(-6, 44, -2), (-1, 38, 10), (4, 28, 11), (9, 19, 10), (13, 11, 8), (17, 4, 6)]),
    ("L2", 32, 10, [(-6, 54, -2), (4, 48, 10), (15, 34, 14), (22, 22, 12), (27, 11, 9), (31, 2, 7)]),
    ("L3", 30, -10, [(-7, 65, -2), (10, 62, 6), (26, 45, 13), (37, 28, 11), (43, 12, 8), (46, -4, 6)]),
    ("L4", 20, 18, [(-6, 74, -1), (26, 71, 6), (54, 52, 11), (68, 32, 9), (67, 14, 4)]),
    ("R1", 18, -4, [(-9, 45, -2), (-6, 41, 7), (-1, 32, 9), (5, 23, 8), (11, 16, 6)]),
    # ---- his right side, lighter and shorter: swept back off the forehead
    ("R2", 25, -12, [(-10, 55, -2), (-17, 50, 6), (-28, 43, 9), (-40, 33, 8), (-49, 23, 6)]),
    ("R3", 24, 14, [(-10, 66, -2), (-27, 63, 6), (-42, 49, 10), (-52, 36, 8), (-60, 23, 5)]),
    ("R4", 17, -20, [(-10, 49, -1), (-19, 52, 8), (-33, 42, 8), (-46, 31, 7), (-56, 21, 5)]),
    # first of three loose strands over the forehead, each of its own length (the other two are STRAYS)
    ("S1", 2.7, 8, [(-6, 47, -3), (-3, 39, 5), (2, 29, 8), (4, 17, 7), (0, 1, 6)]),
]
# built after every other lock: a lock's place in the list picks its atlas strip, so nothing may be inserted before the
# layered ones
STRAYS = [("S1b", 2.4, -8, [(-9, 45, 0), (-7, 37, 8), (-9, 29, 8), (-15, 22, 7), (-17, 13, 6)], 16),
          ("S1c", 2.3, 16, [(-13, 45, 0), (-23, 37, 11), (-29, 28, 12), (-27, 20, 11), (-20, 19, 10)], 16),
          # the light fringe of the character's right side, swept outwards from the part: longest near the outer eye corner
          ("R5", 15, -8, [(-9, 48, -2), (-12, 40, 8), (-16, 29, 10), (-20, 18, 9), (-22, 10, 8), (-23, 2.5, 7)], 14),
          ("R6", 14, 14, [(-10, 58, -2), (-19, 49, 8), (-27, 37, 10), (-32, 27, 9), (-35, 18, 8), (-37, 10, 7)], 14),
          ("R7", 11, -14, [(-9, 43, -1), (-11, 36, 8), (-15, 27, 9), (-18, 19, 8), (-19, 11, 7)], 12),
          ("R8", 12, 10, [(-12, 62, -2), (-27, 50, 8), (-38, 35, 9), (-44, 21, 8), (-47, 10, 6)], 12)]
SEG = 16
BLUNT = dict(L2=0.62, R1=0.66, R3=0.60)      # how far the tip narrows (default 0.88): these end less like needles
SHEEN_MIX = 0.62                              # lock normals are bent towards the head's radial direction
WIDTH = 1.22                      # scales every lock
MAX_WIDTH = 39.0                  # mm on the reference head
STRIP = dict(L1=1, L2=0, L3=5, L4=4, R1=1, R2=0, R3=5, R4=4, S1=5, S1b=5, S1c=5, R5=0, R6=1, R7=5, R8=4)      # atlas strip of the front locks
# S-curve of each lock, mm of sideways swing at its two halves (+ towards one side, then the other)
SWAY = dict(L1=2, L2=-3, L3=3, L4=-3, L5=5, L6=-3, R1=-1, R2=3, R3=-3, R4=3, R5=-5, R6=3,
            CL=6, CR=-6, TL=-5, TR=5, B1=-7, B2=5, B3=-4, B4=6, B5=-6, B6=4, X2=0, S1=0, S1b=0, S1c=0, R7=-1, R8=2)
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


# The sides, crown and back are cut in layers. A lock here is one row: where it starts, where its point is
# (azimuth, height in mm on the reference head), true width mm, lift mm on the way and at the point. Lower tiers are
# listed first; each tier above is lifted over the one below.
WHORL = (-171.0, 58.0)            # az, el: 10 mm to his right of the middle, one clockwise turn


def layered(H):
    """-> [(name, width mm / WIDTH, twist, control points, segments)] for every lock that is not a front lock."""
    rng = np.random.default_rng(11)
    out = []

    def add(name, width, root, tip_az, tip_z, mid, end, swing=0.0, seg=10):
        raz, rel = root
        taz, tel = H.at(tip_az, tip_z)
        d_az = (taz - raz + 180.0) % 360.0 - 180.0
        pts = []
        for t, lift in ((0.0, -2.0), (0.3, mid), (0.62, mid), (0.85, (mid + end) / 2), (1.0, end)):
            az = raz + d_az * t ** 0.9 + swing * math.sin(math.pi * t)
            pts.append(((az + 180.0) % 360.0 - 180.0, rel + (tel - rel) * t ** 1.05, lift))
        out.append((name, width / WIDTH, float(rng.uniform(-22, 22)), pts, seg))

    def root_at(az, z):
        return H.at(az, z)

    j = lambda v: float(rng.uniform(-v, v))
    # back, three graduated tiers; neighbouring points differ in height by 6 to 18 mm
    for i, az in enumerate((142, 156, 170, -174, -160, -146)):
        add("B1%d" % i, 16 + j(2), root_at(az - 4 + j(3), 1748), az + j(3), 1686 + (i % 2) * 9 + j(2), 3.2, 1.2, 5)
    for i, az in enumerate((118, 137, 156, 175, -165, -146, -127)):
        add("B2%d" % i, 19 + j(2), root_at(az - 8 + j(3), 1776), az + j(3), 1707 + (i % 2) * 10 + j(2), 5.0, 2.4, 6)
    for i, az in enumerate((110, 130, 150, 170, -170, -150, -130)):
        add("B3%d" % i, 20 + j(2), (WHORL[0] + (az - 180 if az > 0 else az + 180) * 0.35, 63 + j(3)), az + j(3),
            1731 + (i % 2) * 11 + j(2), 7.0, 3.5, 8, seg=12)
    # sides: a middle layer under the weight line, then the pieces that make it
    for side, tag in ((1, "l"), (-1, "r")):
        for i, az in enumerate((54, 66, 78, 90, 102, 114)):
            add("M%s%d" % (tag, i), 15 + j(2), root_at(side * (az - 8 + j(3)), 1784 + j(4)), side * (az + 5),
                1736 + ((i + (side < 0)) % 2) * 10 + j(2), 3.5, 1.5, side * 3)
        for i, (raz, rel, az, z) in enumerate((
                (12, 76, 50, 1751), (20, 79, 63, 1739), (40, 80, 74, 1752), (62, 79, 85, 1731),
                (88, 77, 96, 1744), (112, 74, 108, 1729), (135, 72, 118, 1741))):
            add("U%s%d" % (tag, i), 20 + j(3), (side * raz, rel), side * (az + j(2)), z + j(2) + (side < 0) * 3,
                (6.0 if side > 0 else 5.0) - (2.8 if side > 0 and i == 0 else 0.0), 2.5, side * 6, seg=12)
    # temple: short pieces under the tail of the fringe, so that it joins the sideburn without a bare notch
    for side, tag in ((1, "l"), (-1, "r")):
        for i, (raz, rz, az, z) in enumerate(((30, 1737, 52, 1709), (38, 1737, 59, 1699), (46, 1736, 65, 1688))):
            if side < 0:                                   # his right temple is open now: these roots start further back
                raz += 12
            add("T%s%d" % (tag, i), 13 + j(1), root_at(side * raz, rz), side * (az + j(2)), z + j(2), 2.0, 0.8, side * 2)
    # the fringe tails that read as tusks end in two finer points each
    front = {l[0]: l for l in LOCKS}
    for name in ("L2", "L3", "R2", "R3"):
        ctrl = front[name][3]
        side = 1 if name[0] == "L" else -1
        a0, e0, h0 = ctrl[-3]
        a1, e1_, h1 = ctrl[-1]
        for k, (da, de) in enumerate(((5.0, 3.0), (-4.0, 6.0))):
            pts = [(a0, e0, h0 - 3.0), ((a0 + a1) / 2 + side * da * 0.4, (e0 + e1_) / 2, h0 - 1.0),
                   (a1 + side * da, e1_ + de, h1 - 1.0)]
            out.append(("F%s%d" % (name, k), 7.5 / WIDTH, float(rng.uniform(-20, 20)), pts, 8))
    # a few lifted pieces that break the outline of the crown and ridge
    for i, (az, el, az2, el2) in enumerate(((150, 66, 122, 54), (-158, 68, -128, 57), (-178, 50, 172, 36),
                                            (70, 68, 96, 56), (-76, 66, -102, 53), (30, 80, 62, 68))):
        d_az = (az2 - az + 180.0) % 360.0 - 180.0                       # the short way round
        low = 2.5 if i == 5 else 6.0                                      # X5 lies down on the hair
        pts = [(az, el, 2.0), (az + d_az / 2, (el + el2) / 2 + 1, low), (az + d_az, el2, low + (0.0 if i == 5 else 0.5))]
        out.append(("X%d" % i, 6.5 / WIDTH, float(rng.uniform(-30, 30)), pts, 8))
    # crown: one clockwise spiral from the whorl
    W = v_az(*WHORL)
    e1 = W.orthogonal().normalized()
    e2 = W.cross(e1)
    for i in range(10):
        phi0 = 2 * math.pi * (i + 0.5 * (i % 2) * 0.3) / 10
        reach = math.radians(34 + (i % 2) * 9 + j(3))
        pts = []
        for t, lift in ((0.0, -1.0), (0.25, 4.0), (0.55, 5.0), (0.8, 4.0), (1.0, 2.5)):
            phi = phi0 - math.radians(85) * t                        # clockwise seen from above
            rho = math.radians(2.5) + (reach - math.radians(2.5)) * t
            d = W * math.cos(rho) + (e1 * math.cos(phi) + e2 * math.sin(phi)) * math.sin(rho)
            pts.append((math.degrees(math.atan2(d.x, -d.y)), math.degrees(math.asin(max(-1.0, min(1.0, d.z)))), lift))
        out.append(("K%d" % i, (17 + j(2)) / WIDTH, float(rng.uniform(-15, 15)), pts, 10))

    rng = np.random.default_rng(61)                                       # j() and add() draw from this now
    # back: a second set in the gaps of the two lower tiers, every second one with two finer points
    for n, (tier, az, z, root_z) in enumerate((
            (1, 134, 1697, 1752), (1, 149, 1701, 1754), (1, 163, 1696, 1753), (1, 178, 1702, 1755), (1, -167, 1697, 1753),
            (1, -153, 1701, 1754), (1, -138, 1696, 1752),
            (2, 127, 1720, 1778), (2, 146, 1724, 1780), (2, 166, 1719, 1779), (2, -175, 1725, 1781), (2, -155, 1720, 1779),
            (2, -136, 1724, 1778))):
        width = 23.5 + j(0.5)
        add("B%dg%02d" % (tier, n), width, root_at(az - 5 + j(2), root_z), az + j(2), z + j(2), 2.6 if tier == 1 else 4.0,
            1.0 + j(0.4), j(3))
        if n % 2 == 0:
            for k, side in enumerate((-1, 1)):
                add("B%ds%02d%d" % (tier, n, k), 7.5, root_at(az - 2, (z + root_z) / 2), az + side * 6 + j(1),
                    z + 4 + 5 * k + j(1), 2.6 if tier == 1 else 3.8, 0.9, 0.0, seg=6)
    # one crown: from the part over the top of the head, turning into the spiral, over the pole of the shell
    end = v_az(*WHORL)
    for i, (x0, y0) in enumerate(((-13, -76), (-7, -66), (0, -80), (7, -68), (13, -74))):
        start = (Vector((x0 * MM, H.C.y + (y0 + 54) * MM, H.top)) - H.C).normalized()
        side = (i - 2) / 2.0
        goal = (end + Vector((0.34 * side + 0.10, -0.10 * abs(side) - 0.05, 0.02))).normalized()
        across = start.cross(goal).normalized()
        pts = []
        for t, lift in ((0.0, 0.0), (0.2, 2.6 - 0.8 * (i > 2)), (0.55, 3.2 - 0.9 * (i > 2)), (0.8, 2.6 - 0.6 * (i > 2)), (1.0, 1.0)):
            d = (start.slerp(goal, t) + across * (0.09 * math.sin(math.pi * t))).normalized()
            pts.append((math.degrees(math.atan2(d.x, -d.y)), math.degrees(math.asin(max(-1.0, min(1.0, d.z)))), lift))
        out.append(("P%d" % i, (19 + j(1)) / WIDTH, float(rng.uniform(-12, 12)), pts, 10))
    rng = np.random.default_rng(63)
    for n, (az, z) in enumerate(((113, 1712), (-119, 1716))):
        add("B2e%d" % n, 14.0, root_at(az, 1770), az + j(1), z + j(1), 3.6, 1.0, j(2), seg=8)
    return out


def lock_path(H, ctrl, SEG=SEG, passes=2):
    """Centreline on the head: directions and lifts interpolated, then measured from the base surface."""
    pts = [(*(v_az(a, e) * 0.1), h * MM) for a, e, h in ctrl]
    path, lift = [], []
    for row in catmull(pts, SEG):
        d = Vector(row[:3]).normalized()
        path.append(H.C + d * (surface(H, d) + row[3] * H.k))
        lift.append(row[3] * H.k)
    for _ in range(passes):                              # the base has small steps; a lock does not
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
    for li, (name, width, twist, ctrl, SEG) in enumerate([(*l, globals()["SEG"]) for l in LOCKS] + layered(H) + STRAYS):
        path, lift = lock_path(H, ctrl, SEG, 24 if name[0] == "S" else 2)
        if name[0] == "S":
            path = [clear(H, p, 1.2 * MM) for p in path]
        rings, widths = [], []
        for i in range(SEG + 1):
            x = i / SEG
            T = (path[min(SEG, i + 1)] - path[max(0, i - 1)]).normalized()
            N = (path[i] - H.C).normalized()
            N = (N - T * N.dot(T)).normalized()
            B = T.cross(N).normalized()
            p0 = path[i] + B * (SWAY.get(name, 3.0 if li % 2 else -3.0) * MM * H.k * math.sin(2 * math.pi * x) * (1 - 0.3 * x))
            a = math.radians(twist) * math.sin(math.pi * x)
            N, B = N * math.cos(a) + B * math.sin(a), B * math.cos(a) - N * math.sin(a)
            w = min(MAX_WIDTH, width * WIDTH) * MM * H.k / 2 * (0.55 + 0.45 * smooth(0.0, 0.3, x)) * (1 - BLUNT.get(name, 0.65 if name[0] == "B" else 0.88) * smooth(0.55, 1.0, x) ** 1.3)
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
        strip = STRIP.get(name, (li * 5 + 1) % 6)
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
# taper cards, one row each: (tip mm above the hem, length mm, lift mm); row 0 runs past the hem instead
CARD_ROWS = [(0.0, 5.0, 0.15), (-2.0, 9.0, 0.2), (4.0, 12.0, 0.25), (9.0, 15.0, 0.3), (15.0, 19.0, 0.35),
             (26.0, 19.0, 0.4), (39.0, 20.0, 0.45)]
FRINGE = ("L1", "L2", "L3", "L4", "L5", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")
OTHER_TIPS = ("L6", "R6", "CL", "CR", "TL", "TR", "B1", "B2", "B3", "B4", "B5", "B6")
# flyaways, (root az, el, tip az, el, lift mm at the tip): wisps that stay close to the outline
FLY = [(160, 70, 130, 62, 3), (-150, 72, -118, 66, 3), (178, 56, 160, 44, 5), (-168, 44, -150, 34, 3),
       (120, 76, 88, 70, 3), (-100, 78, -70, 70, 3),                                                    # crown
       (100, 48, 112, 34, 3), (-96, 46, -110, 33, 3), (66, 56, 82, 44, 3), (-60, 58, -78, 46, 3),     # ridge
       (10, 52, 30, 56, 3), (-14, 62, -38, 60, 3), (48, 30, 60, 20, 3), (-44, 34, -58, 22, 3),        # fringe
       (128, 6, 134, -10, 2), (-124, 8, -130, -8, 2), (176, -12, 170, -30, 2), (84, 36, 96, 22, 3)]   # nape, ears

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

    # sides and nape: the low scissor taper, rows of short cards from the hem up, every row offset half a card
    def place(az, z, lift):
        d = v_az(az, H.el_at(az, z))
        return clear(H, H.C + d * (surface(H, d) + lift * MM), lift * MM)

    over = [(45, 4.0), (62, 4.5), (80, 2.5), (105, 2.5), (125, 2.5), (148, 3.0), (170, 5.0), (180, 5.0)]      # mm past the hem
    for side in (1, -1):
        k = 0
        for row, (tip_dz, length, lift) in enumerate(CARD_ROWS):
            a = H.wa(56.0) + (row % 2) * 2.5 + (0.0 if side > 0 else 1.3)
            while a < 184.0:                                       # the last cards cross the centre of the nape
                b = smooth(112, 148, a)
                step = (2.6 if row < 2 else 4.3) * rng.uniform(0.7, 1.3) * (1.0 + 0.25 * (row > 2))
                top_dz = tip_dz + length
                if top_dz > 46 + 20 * b:                          # the side taper is shorter than the nape's
                    a += step
                    continue
                over_mm = float(np.interp(a, *zip(*over)))
                tdz = -over_mm * rng.uniform(0.45, 1.25) if tip_dz is None or row == 0 else tip_dz + rng.uniform(-1.5, 1.5)
                L = (top_dz - tdz) * rng.uniform(0.85, 1.15)
                swing = math.radians(8 + 9 * smooth(100, 118, a) - 4 * b)       # down and back; nape to the centre
                shift = L * math.tan(swing) / 1.45                                # mm -> degrees of azimuth
                ref = float(np.interp(a, H.az_knots, REF_AZ))
                if 73.5 < ref < 77.0:                             # the rear edge of the sideburn: the hem jumps here
                    a += step
                    continue
                edge = ref < 82.0                                 # one hem height per card there, or it is sheared
                if ref <= 73.5 and row == 0:
                    tdz = -over_mm * rng.uniform(0.2, 1.4)
                    L = top_dz - tdz
                if row > 3:
                    L *= rng.uniform(0.75, 1.3)                   # no common root line at the top of the taper
                pts = []
                n = 1 if L < 8 else 2
                k += 1
                # rows stack and neighbours alternate, so that cut-outs do not share one depth
                level = 0.25 + 0.06 * row + 0.12 * (k % 2)
                for i in range(n + 1):
                    x = i / n
                    az = a - shift * (1 - x)
                    zaz = wrap(side * (a if edge else az))
                    pts.append(place(side * az, H.hem_z(zaz) + (tdz + L * (1 - x)) * MM * H.k, level + 0.2 * x))
                tile = 0 if L < 7 else (1 if L < 11 else 2)
                w = (4.0 if edge else 5.0) if row < 2 else 8.0
                if not (58 < ref <= 73.5 and tdz < 12):      # the foot of the sideburn is made of strands, below
                    card(pts, w, w * 0.8, tile, bow=0.0, gap=level)
                a += step
    # sideburn and temple: a soft front edge of short cards leaning back into the shell
    for side in (1, -1):
        a0 = H.wa(46.0)
        for k in range(11):
            a = a0 + (H.wa(66.0) - a0) * (k + 0.5) / 11 + rng.uniform(-1, 1)
            for dz in (2.0 + rng.uniform(0, 3), 12.0 + rng.uniform(0, 4)):
                z = H.hem_z(side * a) + dz * MM
                if H.wa(58.0) < a and dz < 8:
                    z += 9 * MM                                        # the foot belongs to the strands below
                pts = [place(side * (a + 1.5), z + 7 * MM, 0.2), place(side * a, z - rng.uniform(1, 4) * MM, 0.5)]
                card(pts, 4.0, 3.0, 0 if dz < 8 else 1, bow=0.3, gap=0.25)
        feather = np.random.default_rng(41 + side)
        for k, ref in enumerate((73.8, 74.6, 75.4, 76.2, 77.0)):              # rear edge, where the hem jumps
            a = H.wa(ref)
            low = H.hem_z(side * H.wa(72.0))
            high = H.hem_z(side * H.wa(84.0))
            top = high + 2 * MM
            tip = low + (high - low) * (k + 0.5) / 5.5 - feather.uniform(1, 4) * MM
            for z1, z0 in ((top, (top + tip) / 2 - 2 * MM), ((top + tip) / 2 + 2 * MM, tip)):
                pts = [place(side * (a + 0.6), z1, 0.25 + 0.1 * (k % 2)), place(side * a, z0, 0.45 + 0.1 * (k % 2))]
                card(pts, 3.0, 2.4, 1, bow=0.2, gap=0.3)
    # foot of the sideburn: separate tapering strands that end at very different heights over the painted skin
    foot = np.random.default_rng(83)
    for side in (1, -1):
        ref = 60.5
        while ref < 73.5:
            a = H.wa(ref)
            z = H.hem_z(side * a)
            # the ends follow a point that is lowest near the back of the foot, each one its own length
            end = z + (abs(ref - 68.0) * 1.7 + foot.uniform(-4.0, 3.0)) * MM
            top = z + foot.uniform(17.0, 24.0) * MM
            pts = [place(side * (a + 2.2), top, 0.35), place(side * (a + 1.0), (top + end) / 2, 0.8),
                   place(side * (a + foot.uniform(-1.2, 0.4)), end, 0.5)]
            card(pts, foot.uniform(3.4, 4.8), 0.3, 2, bow=0.2, gap=0.3)
            ref += foot.uniform(1.1, 2.2)
    # both sides of the sideburn are cut lines: fine hairs lie across them at uneven heights, so none runs straight
    edge_tree = BVHTree.FromPolygons(V, F)
    tuft = np.random.default_rng(79)
    for side in (1, -1):
        def side_hit(tree, y, z):
            return tree.ray_cast(Vector((side * 0.3, y, z)), Vector((-side, 0, 0)))[0]

        def at(y, z, lift):
            skin = side_hit(H.bvh, y, z)
            return None if skin is None else clear(H, skin + Vector((side * lift * MM, 0, 0)), lift * MM)

        z = H.hem_z(side * H.wa(68.0)) + 12.0 * MM       # not at the foot: there a loose tuft floats over skin
        stop = z + 14 * MM
        y_front = H.C.y - 0.1 * math.cos(math.radians(H.wa(56.0)))       # forward of the sideburn
        y_back = H.C.y - 0.1 * math.cos(math.radians(H.wa(88.0)))        # over the front of the ear
        while z < stop:
            for inward, ys in ((1, np.arange(y_back, y_front, -0.0008)), (-1, np.arange(y_front, y_back, 0.0008))):
                # inward is +1 on the rear edge (towards the back of the head, out of the hair) and -1 on the front edge
                y = next((y for y in ys if side_hit(edge_tree, y, z) is not None), None)
                if y is None or abs(y - ys[0]) < 0.001:
                    continue
                # nearly parallel to the fall, or the pair of edges reads as a saw blade
                over = tuft.uniform(1.6, 2.0) if tuft.random() < 0.1 else tuft.uniform(0.2, 1.5)
                drop = tuft.uniform(8.0, 14.0)
                tip = at(y + inward * over * MM, z - tuft.uniform(0.0, 3.0) * MM, 0.55)
                root = at(y - inward * tuft.uniform(0.5, 1.5) * MM, z + drop * MM, 0.35)
                if tip is not None and root is not None:
                    card([root, root.lerp(tip, 0.5), tip], tuft.uniform(1.0, 1.8), 0.7, 0 if tuft.random() < 0.6 else 1,
                         bow=0.1, gap=0.3)
            z += tuft.uniform(1.0, 5.0) * MM
    # front hairline: fine hairs of very unequal length that lie along the sweep (his left side towards his left, his
    # right side back towards his right), so that no row of equal teeth forms
    front = np.random.default_rng(77)
    az = -44.0
    while az < 42.0:
        side = 1 if az > -6 else -1
        for row in range(2):
            a = az + front.uniform(-1.5, 1.5) + row * 1.1
            hem = H.hem_el(a)
            lean = side * front.uniform(5.0, 13.0)
            below = front.uniform(-1.5, 1.6) if front.random() < 0.8 else front.uniform(2.0, 4.5)
            pts = [(a - 0.7 * lean, hem + 6.5 - 2 * row, -0.4), (a - 0.2 * lean, hem + 2.0, 0.5 + 0.3 * row),
                   (a + 0.45 * lean, hem - below, 0.45 + 0.3 * row)]
            card(surface_path(H, pts, 3), front.uniform(2.0, 3.6), 0.8, 7 if front.random() < 0.5 else 1, bow=0.2, gap=0.3)
        az += front.uniform(2.0, 4.0)
    # lock ends: the card carries on where the lock stops
    for g in guides:
        name = g["name"]
        P = [Vector(p) for p in g["points"]]
        W = g["widths"]
        if name in FRINGE:
            layers = ((-6, 10.0, 0.62, 0.2), (-4, 5.0, 0.42, 1.2))
        elif name[0] in "BMUKT" and not name[2:].startswith("s"):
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
    for az, el, az2, el2, lift in FLY:
        d_az = (az2 - az + 180.0) % 360.0 - 180.0
        pts = [(az, el, 1.0), (az + d_az / 2, (el + el2) / 2 + 1.5, lift * 0.7), (az + d_az, el2, lift)]
        card(surface_path(H, pts, 3), 6.0, 3.0, 6, bow=0.3)
    # right temple and front of the sideburn: the shell ends in a step there; short thin hairs of uneven length lie
    # across it, forwards and down. Built last, with their own generator, so that no other card changes.
    soft = np.random.default_rng(97)
    edge = [(a, H.hem_z(-a)) for a in np.linspace(H.wa(40.0), H.wa(63.0), 200)]
    pts3 = [place(-a, z, 0.3) for a, z in edge]
    run = 0.0
    for i in range(1, len(edge)):
        run -= (pts3[i] - pts3[i - 1]).length
        if run > 0:
            continue
        run = soft.uniform(1.6, 3.4) * MM
        a, z = edge[i]
        back, fore = soft.uniform(3.0, 6.0), soft.uniform(0.3, 2.6)          # degrees of azimuth
        root = place(-(a + back), z + soft.uniform(5.0, 10.0) * MM, 0.25)
        tip = place(-(a - fore), z - soft.uniform(0.5, 4.0) * MM, 0.5)
        mid = place(-(a + (back - fore) / 2), z + soft.uniform(1.5, 3.5) * MM, 0.55)
        card([root, mid, tip], soft.uniform(1.4, 2.6), 0.5, 1 if soft.random() < 0.7 else 0, bow=0.1, gap=0.3)
    return V, F, UV


# ================================================================ materials
# Both materials share the three textures, so base, locks and cards have the same colour. Everything colour
# related is already in the textures: glTF keeps image -> socket links, not colour-mixing nodes.

ALPHA_CUTOFF = 0.35
# 0: the assembled GLB has no tangents, and three.js then shades anisotropic double-sided cards as black dashes
# (back faces) and a white glint at the crown. EEVEE renders the same with or without it.
ANISOTROPY = 0.0


def hair_material(name, textures, cards=False, tint=None, textured=True):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Specular IOR Level"].default_value = 0.15      # more lifts the dark brown to grey-brown in three.js
    b.inputs["Specular Tint"].default_value = (0.80, 0.64, 0.54, 1.0)      # warm sheen, never grey plastic

    def image(file, data=True):
        n = nt.nodes.new("ShaderNodeTexImage")
        img = bpy.data.images.load(os.path.join(textures, file), check_existing=True)
        if data:
            img.colorspace_settings.name = "Non-Color"
        img.alpha_mode = "CHANNEL_PACKED"          # straight colour: premultiplied edge texels render as black dashes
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


# ================================================================ short-hair shadow for the skin
# Cards are hard cut-outs and cannot fade, so the face module paints the fade on the scalp from this mask:
# density 0..1 per base MPFB vertex (body_maps.npz styled_full, metres). face.py darkens by 0.55 * density ** 1.25.

SCALP_HEM, SCALP_HEM_FRONT = 0.70, 0.45      # density at the hem: about 35 % and 20 % of the paint
SCALP_FADE, SCALP_FADE_FRONT = 13.5, 5.0     # mm past the hem down to nothing
SCALP_IN = 6.0                               # mm inside the hem up to full


def scalp_density(H, V, ears):
    """V: (n, 3) base vertex positions in metres -> density per vertex."""
    azs = np.arange(-180.0, 180.01, 0.5)
    line = []
    for a in azs:
        d = v_az(a, H.hem_el(a))
        line.append(H.C + d * H.skin_r(d))
    pts = []
    for p, q in zip(line, line[1:]):                                     # the hem drops steeply in places
        n = max(1, int((q - p).length / (0.7 * MM)))
        pts += [p.lerp(q, i / n) for i in range(n)]
    pts = np.array([p[:] for p in pts])
    out = np.zeros(len(V))
    for i, v in enumerate(V):
        if i >= 13380 or i in ears or not (H.eye_z - 0.11 < v[2] < H.top + 0.01):
            continue
        p = Vector(v)
        r = (p - H.C).length
        d = (p - H.C) / r
        if r > 0.16 or abs(r - H.skin_r(d)) > 0.012:     # inner surfaces, shoulders; the cage stands proud of the skin
            continue
        az = math.degrees(math.atan2(d.x, -d.y))
        el = math.degrees(math.asin(max(-1.0, min(1.0, d.z))))
        dist = float(np.sqrt(((pts - v) ** 2).sum(1).min())) / MM
        front = 1.0 - smooth(40, 60, abs(az))
        level = SCALP_HEM + (SCALP_HEM_FRONT - SCALP_HEM) * front
        if el > H.hem_el(az):
            out[i] = level + (1.0 - level) * smooth(0.0, SCALP_IN, dist)
        else:
            fade = SCALP_FADE + (SCALP_FADE_FRONT - SCALP_FADE) * front
            out[i] = level * (1.0 - smooth(0.0, fade, dist))
    return out


def save_scalp_mask(H, path):
    maps = np.load(os.path.join(ROOT, "avatar/work/body/body_maps.npz"))
    V = np.asarray(maps["styled_full"], float)
    ears = set(np.load(os.path.join(ROOT, "avatar/data/head_shape.npz"))["ears"].tolist())
    d = scalp_density(H, V, ears)
    np.savez_compressed(path, density=d.astype(np.float32))
    return dict(vertices=len(d), painted=int((d > 0.01).sum()), full=int((d > 0.99).sum()), ears_excluded=len(ears))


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
    cam.data.clip_start, cam.data.clip_end = 0.8, 2.0          # a wide clip range gives EEVEE black dashes on the hair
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
        for o in bpy.data.objects:
            if o.name.startswith("AV_Tank"):        # distracts in the head views; from the top the culled skin under it shows
                o.hide_render = name != "top"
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
    # EEVEE's ray tracing turns the backs of the dithered cards beside the head pure black; blended cards skip it.
    # Set here, after the GLB export, so that the web material keeps its alpha mask.
    for o in objs:
        if o.name == "AV_Hair_Cards":
            m = o.data.materials[0].copy()
            m.name, m.surface_render_method = "AVM_HairStrands", "BLENDED"
            o.data.materials[0] = m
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
    stats["scalp_mask"] = save_scalp_mask(H, os.path.join(out, "scalp_mask.npz"))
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
