"""AV_Hair: scalp cap plus layered solid locks, fitted to whatever head is in the body file.

    avatar/scripts/blender.sh --python avatar/scripts/hair.py -- --body avatar/work/body/body.blend
Options: --out DIR (default avatar/work/hair) | --no-render

The body file is only read. Outputs: hair.blend (AV_Hair only), hair_guides.json, renders/, sheet.png.
Convention: az 0 = front (-Y), +90 = character's left (+X). Part on the character's right, long mass to +X.
"""
import argparse
import json
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise
from mathutils.bvhtree import BVHTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COLOUR = "34241B"          # contract 3B2A20, a touch darker: the photos read near-black
SEED = 7
PART_LAT = -12.0           # degrees about the head centre, about 18 mm to the character's right


def smooth(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def jit(*k):
    """Deterministic value noise in about -1..1."""
    k = list(k) + [0, 0, 0]
    return noise.noise(Vector((k[0] * 7.31 + SEED * 0.137, k[1] * 3.77 + 0.41, k[2] * 5.13 + 0.73))) * 1.6


def v_az(az, el):
    a, e = math.radians(az), math.radians(el)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))


def v_top(lat, phi):
    """Coordinates about the X axis, handy on top: phi 0 = front, 90 = up, 180 = back."""
    l, p = math.radians(lat), math.radians(phi)
    return Vector((math.sin(l), -math.cos(l) * math.cos(p), math.cos(l) * math.sin(p)))


# ---------------------------------------------------------------- head measurements

class Head:
    def __init__(self):
        body = bpy.data.objects["AV_Body"]
        co = [body.matrix_world @ v.co for v in body.data.vertices]
        self.bvh = BVHTree.FromPolygons(co, [list(p.vertices) for p in body.data.polygons])

        def bbox(name):
            o = bpy.data.objects[name]
            c = [o.matrix_world @ v.co for v in o.data.vertices]
            return (Vector([min(p[i] for p in c) for i in range(3)]),
                    Vector([max(p[i] for p in c) for i in range(3)]))

        lo, hi = bbox("AV_Eye_L")
        self.eye_z = (lo.z + hi.z) / 2
        self.brow = bbox("AV_Brows")[1].z
        self.top = max(p.z for p in co)
        ez = self.eye_z
        band = [p for p in co if ez + 0.035 < p.z < ez + 0.055]
        self.half = max(abs(p.x) for p in band)
        yc = (min(p.y for p in band) + max(p.y for p in band)) / 2
        self.C = Vector((0, yc, ez + 0.012))
        ear = [p for p in co if ez - 0.09 < p.z < ez + 0.05 and abs(p.x) > self.half + 0.004
               and abs(p.y - yc) < 0.06]
        self.ear_top = max(p.z for p in ear) if ear else ez + 0.014
        self.ear_bot = min(p.z for p in ear) if ear else ez - 0.055
        self.ear_y = sum(p.y for p in ear) / len(ear) if ear else yc + 0.02
        low = [p for p in ear if self.ear_bot + 0.012 < p.z < self.ear_top - 0.006]
        self.ear_front = min(p.y for p in low) if low else self.ear_y - 0.015
        self.burn_az = math.degrees(math.atan2(self.half - 0.004, -(self.ear_front - 0.006 - yc)))
        self._grid()

    def _grid(self):
        """Scalp radius seen from the head centre (cast outward, so the ear flaps are ignored), smoothed."""
        na, ne = 72, 55                                  # 5 deg azimuth, el -72..90 every 3 deg
        r = np.zeros((na, ne))
        for i in range(na):
            for j in range(ne):
                d = v_az(i * 5, -72 + j * 3)
                h = self.bvh.ray_cast(self.C, d, 0.4)
                r[i, j] = h[3] if h[0] is not None else np.nan
        r = np.where(np.isnan(r), np.nanmedian(r), r)
        r = np.minimum(r, 0.16)
        for _ in range(3):
            med = np.median(np.stack([np.roll(np.roll(r, a, 0), b, 1) for a in (-1, 0, 1) for b in (-1, 0, 1)]), 0)
            med[:, 0], med[:, -1] = r[:, 0], r[:, -1]
            r = med * 0.7 + r * 0.3
        self.R = r

    def radius(self, d):
        az = math.degrees(math.atan2(d.x, -d.y)) % 360
        el = math.degrees(math.asin(max(-1, min(1, d.z))))
        a, e = az / 5, min(53.999, max(0.0, (el + 72) / 3))
        i, j = int(a), int(e)
        fa, fe = a - i, e - j
        R, n = self.R, self.R.shape[0]
        return ((R[i % n, j] * (1 - fa) + R[(i + 1) % n, j] * fa) * (1 - fe)
                + (R[i % n, j + 1] * (1 - fa) + R[(i + 1) % n, j + 1] * fa) * fe)

    def at(self, d, h):
        return self.C + d * (self.radius(d) + h)

    def front(self, x, z):
        """Direction of the face point seen from the front at (x, z)."""
        hit = self.bvh.ray_cast(Vector((x, -0.5, z)), Vector((0, 1, 0)))
        p = hit[0] if hit[0] is not None else Vector((x, self.C.y - 0.09, z))
        return (p - self.C).normalized()

    def thick(self, d):
        """Depth of the hair mass over the scalp: this draws the silhouette."""
        az = math.degrees(math.atan2(d.x, -d.y))
        aa = abs(az)
        z = self.C.z + d.z * self.radius(d)
        side = math.exp(-((aa - 100) / 50.0) ** 2)
        t = 0.0080 + 0.0045 * side + 0.0065 * smooth(95, 160, aa)
        up = smooth(0.55, 0.95, d.z)
        t = t * (1 - up) + 0.0105 * up
        t *= 0.35 + 0.65 * smooth(self.eye_z - 0.065, self.eye_z + 0.015, z)
        t *= 1.0 - 0.45 * smooth(50, 15, aa) * smooth(0.85, 0.55, d.z)      # flat over the forehead
        t += 0.0032 * smooth(65, 20, aa) * math.exp(-((d.z - 0.72) / 0.2) ** 2)    # front volume
        t += 0.002 * up * max(0.0, d.x * 2)                                 # swept side stands higher
        lat = math.degrees(math.asin(max(-1, min(1, d.x))))
        t += 0.0040 * up * max(0.0, -d.x * 2.5)                             # short side lifted
        t *= 1 - 0.14 * smooth(0.0, 0.45, -d.y) * math.exp(-((lat - PART_LAT) / 6.0) ** 2) * up       # furrow at the part
        return t

    def hairline(self, az):
        """Height of the cap's edge."""
        sa = (az + 180) % 360 - 180
        aa = abs(sa)
        b, ez, et = self.brow, self.eye_z, self.ear_top
        k = self.burn_az
        z = float(np.interp(aa, [0, 20, 38, 52, k - 13, k - 5, k + 1, k + 6, 92, 104, 114, 126, 140, 158, 180],
                            [b + .047, b + .050, b + .042, b + .024, b - .006, et - .022, et - .024, et,
                             et + .003, et, ez - .016, ez - .036, ez - .048, ez - .055, ez - .058]))
        if sa > 0:                                  # swept side covers the temple down to the sideburn
            z -= 0.022 * smooth(34, 52, aa) * smooth(self.burn_az + 4, self.burn_az - 8, aa)
        z += 0.010 * math.exp(-((sa + 16) / 9.0) ** 2)                      # open triangle at the part
        z -= 0.004 * math.exp(-((sa - 2) / 6.0) ** 2)
        return z + 0.0022 * math.sin(math.radians(az) * 29) + 0.0018 * math.sin(math.radians(az) * 47 + 1.3)


# ---------------------------------------------------------------- lock definitions

def lock_list(H):
    """Each lock: dict(id, layer, pts=[(direction, height)], w, sides, rings)."""
    L = []
    T = H.thick

    def add(layer, dirs, w, f=(0.35, 0.95, 1.0, 0.75), lift=0.0, sides=6, rings=9, wob=1.0, flat=0.25,
            tipw=0.0):
        n = len(L)
        pts = []
        for q, d in enumerate(dirs):
            t = q / (len(dirs) - 1)
            fr = float(np.interp(t, np.linspace(0, 1, len(f)), f))
            if 0 < q < len(dirs) - 1:
                d = (d + Vector((jit(n, q, 1), jit(n, q, 2), jit(n, q, 3))) * 0.016 * wob).normalized()
            pts.append((d, T(d) * fr + lift * smooth(0, 0.35, t) + 0.0007 * jit(n, q, 4) * wob))
        L.append(dict(id="%s_%02d" % (layer, n), layer=layer, pts=pts, w=w * (1 + 0.14 * jit(n, 9)),
                      sides=sides, rings=rings, flat=flat, tipw=tipw, seed=n))

    A, P = v_az, v_top
    part = PART_LAT
    brow = H.brow

    def F(x, z):
        return H.front(x, z)

    def el_for(az, z):
        lo, hi = -65.0, 60.0
        for _ in range(20):
            m = (lo + hi) / 2
            if H.at(v_az(az, m), 0.008).z < z: lo = m
            else: hi = m
        return hi

    # fringe: from the part, sweeping to the character's left, separate points down to the brow
    fr = [  # root (lat, phi), bend (x, z above brow), tip (x, z above brow), width
        ((part, 70), (-.001, .040), (.024, .012), .0140),
        ((part + 2, 88), (.012, .047), (.044, .001), .0185),
        ((part, 58), (.008, .032), (.032, .013), .0080),
        ((part + 4, 100), (.028, .050), (.062, .004), .0180),
        ((part + 8, 78), (.036, .037), (.056, -.002), .0070),
        ((part + 10, 94), (.047, .043), (.075, .009), .0170),
        ((part + 2, 114), (.052, .048), (.077, -.016), .0145),
        ((part + 1, 50), (-.006, .034), (.004, .017), .0075),
    ]
    for (lat, phi), (bx, bz), (tx, dz), w in fr:
        r, b, t = P(lat, phi), F(bx, brow + bz), F(tx, brow + dz)
        mid = r.slerp(b, 0.55)
        add("fringe", [r, mid, b, t], w, f=(0.45, 1.3, 1.15, 0.6), lift=0.002, rings=10, wob=0.4)
    # thinner points under the main fringe so the gaps show hair, not the cap edge
    for i, (bx, bz, tx, dz) in enumerate(((.004, .042, .018, .025), (.022, .043, .040, .020),
                                          (.040, .037, .061, .018), (.053, .028, .069, -.002))):
        add("under", [P(part + 3, 60 + 9 * i), F(bx, brow + bz), F(tx, brow + dz)], 0.0095,
            f=(0.3, 0.55, 0.35), rings=8, wob=0.5)
    # loose strands falling from the part, past the brow
    add("stray", [P(part + 3, 66), F(-.010, brow + .040), F(.003, brow + .016), F(.012, brow - .017)],
        0.0021, f=(0.5, 1.3, 1.0, 0.55), sides=4, rings=10, wob=0.2, flat=0.6, lift=0.003)
    add("stray", [P(part + 5, 58), F(.006, brow + .038), F(.015, brow + .022), F(.013, brow + .003)],
        0.0014, f=(0.5, 1.2, 0.95, 0.6), sides=4, rings=8, wob=0.2, flat=0.6, lift=0.003)
    # left temple: overlapping points joining the fringe to the sideburn
    for i, (lat, phi, az1, dz1, az2, dz2, w) in enumerate((
            (part + 12, 90, 40, .032, 46, -.002, .0120), (part + 18, 98, 50, .028, 55, -.012, .0125),
            (part + 30, 108, 58, .020, 63, -.014, .0100))):
        add("fringe", [P(lat, phi), A(az1 - 8, el_for(az1 - 8, brow + dz1 + .016)), A(az1, el_for(az1, brow + dz1)),
                       A(az2, el_for(az2, brow + dz2))], w, f=(0.45, 1.05, 0.85, 0.45), rings=8, wob=0.4)
    # short side of the part: a lock that dips onto the forehead and curls out to the temple
    add("fringe", [P(part - 3, 60), F(-.031, brow + .045), F(-.043, brow + .027), F(-.058, brow + .013)],
        0.0135, f=(0.4, 1.0, 1.0, 0.7), lift=0.002, rings=10, wob=0.4)
    add("fringe", [P(part - 4, 74), F(-.040, brow + .048), F(-.058, brow + .024), A(-62, 2)],
        0.0165, f=(0.4, 1.0, 0.9, 0.55), rings=10, wob=0.5)
    add("fringe", [P(part - 3, 50), F(-.022, brow + .046), F(-.034, brow + .040), F(-.046, brow + .030)],
        0.0100, f=(0.3, 0.9, 0.7), lift=0.001, rings=8, wob=0.4)

    # top, long side: from the part over to the character's left and down-back
    for i, (phi, az1, el1, az2, el2, w) in enumerate((
            (50, 32, 56, 60, 28, .0150), (64, 46, 64, 80, 31, .0170), (80, 70, 68, 106, 34, .0165),
            (96, 92, 68, 126, 32, .0170), (112, 118, 68, 146, 32, .0160), (128, 142, 66, 166, 30, .0150),
            (58, 20, 66, 72, 44, .0125), (88, 58, 74, 108, 50, .0135))):
        r = P(part + 1, phi)
        m1 = P(part + 26, phi + 9 + 3 * jit(i, 31))
        add("top", [r, m1, A(az1, el1 - 8), A(az2, el2)], w, f=(0.45, 0.92, 0.95, 0.78),
            lift=0.0006 + 0.0008 * (i % 3 == 1), rings=10)
    # top, short side
    for i, (phi, az2, el2, w) in enumerate(((56, -58, 30, .0160), (70, -74, 32, .0175), (86, -94, 32, .0175),
                                            (102, -116, 30, .0170), (118, -140, 30, .0160))):
        r = P(part - 1, phi)
        add("top", [r, P(part - 18, phi + 7), A(az2 * 0.88, el2 + 17), A(az2, el2 - 6)], w,
            f=(0.4, 1.0, 1.0, 0.75), lift=0.001 * (i % 2))
    # short side front: from the part down to the temple, over the cap
    for i, (phi, az2, el2, w) in enumerate(((44, -44, 37, .0120), (60, -52, 40, .0140), (74, -64, 44, .0140))):
        add("top", [P(part - 1, phi), P(part - 15, phi + 1), A(az2, el2)], w * 1.25, f=(0.55, 1.0, 0.7),
            lift=0.0006, rings=8)
    # cross the part behind the front, so the crown reads as one dome
    for i, (phi, lat2, phi2) in enumerate(((84, 16, 100), (108, 14, 126), (128, -34, 140))):
        side = -1 if lat2 > part else 1
        add("top", [P(part + side * 13, phi - 6), P(part, phi + 4), P(lat2, phi2)], 0.0175, f=(0.6, 0.9, 0.8),
            rings=7, wob=0.4)
    # front lift next to the part
    add("top", [P(part + 2, 46), P(part + 10, 58), P(part + 24, 70), P(part + 40, 80)], 0.0140,
        f=(0.3, 1.15, 1.1, 0.8), lift=0.001)
    add("top", [P(part - 2, 46), P(part - 10, 60), P(part - 20, 76), P(part - 24, 96)], 0.0115,
        f=(0.3, 1.0, 1.0, 0.7))

    # sides, two tiers flowing down and back; tips stop on the ear top
    zt = H.ear_top

    for s in (1, -1):
        for i, (a0, e0, a2, dz, w) in enumerate((          # tier over the ear
                (48, 48, 70, .002, .0115), (60, 52, 84, .006, .0145), (74, 54, 100, .004, .0155),
                (90, 52, 116, -.004, .0150), (104, 52, 128, -.022, .0150), (66, 38, 80, -.005, .0085),
                (84, 36, 108, .003, .0100))):
            a2_ = a2 + 4 * jit(s, i, 5)
            e2 = el_for(s * a2_, zt + dz)
            am = (a0 + a2_) / 2
            add("side", [A(s * a0, e0), A(s * am, (e0 + e2) / 2 + 7), A(s * a2_, e2)], w,
                f=(0.35, 1.0, 0.65), rings=6)
        for i, (a0, a2, e0, e2) in enumerate(((52, 92, 66, 24), (80, 122, 64, 18), (108, 148, 60, 8))):
            add("top", [A(s * a0, e0), A(s * (a0 + a2) / 2, (e0 + e2) / 2 + 9), A(s * a2, e2)], 0.0135,
                f=(0.45, 0.95, 0.75), lift=0.001, rings=7)
        # sideburn: a wedge right in front of the ear, to mid-ear
        zmid = (H.ear_top + H.ear_bot) / 2
        k = H.burn_az
        add("burn", [A(s * (k - 9), 30), A(s * (k - 1), el_for(s * (k - 1), H.eye_z + .006)),
                     A(s * k, el_for(s * k, zmid - .016))], 0.0110,
            f=(0.5, 0.6, 0.3), rings=8, wob=0.3, flat=0.26)
        add("burn", [A(s * (k - 16), 34), A(s * (k - 8), el_for(s * (k - 8), H.eye_z + .016)),
                     A(s * (k - 5), el_for(s * (k - 5), H.eye_z - .014))], 0.0065,
            f=(0.5, 0.65, 0.3), sides=4, rings=7, wob=0.4)
        # behind the ear, hugging it down to the lobe
        for i, (a0, e0, a2, dz) in enumerate(((100, 30, 116, -.018), (116, 28, 128, -.040))):
            add("side", [A(s * a0, e0), A(s * (a0 + a2) / 2 + s * 4, e0 / 2 - 4),
                         A(s * a2, el_for(s * a2, H.eye_z + dz))], 0.0105, f=(0.5, 0.95, 0.5), rings=8)

    # back: layered rows from the crown to a tapered nape
    for r, (e0, e2, step, n, w) in enumerate(((78, 24, 30, 5, .0215), (52, 0, 26, 6, .0220),
                                              (28, -22, 25, 6, .0195))):
        for i in range(n):
            a = 180 + (i - (n - 1) / 2) * step
            end = A(a + 9 * jit(r, i, 7), e2 + 6 * jit(r, i, 8))
            start = A(a - 8, e0 + 4 * jit(r, i, 9))
            add("back", [start, A(a - 1, (e0 + e2) / 2 + 3), end], w, f=(0.45, 0.82, 0.62),
                lift=0.0006 * (i % 2), rings=7)
    for i in range(5):
        a = 180 + (i - 2) * 27 + 6 * jit(i, 61)
        add("back", [A(a - 5, 4), A(a, -17), A(a + 6 * jit(i, 62), el_for(a, H.eye_z - .060 - .004 * jit(i, 63)))],
            0.0180, f=(0.5, 0.9, 0.55), rings=6)
    for i, (a, dz, w) in enumerate(((112, -.060, .0050), (124, -.072, .0062), (139, -.070, .0075),
                                    (156, -.078, .0085), (174, -.072, .0080))):
        for s in (1, -1):
            a_ = s * (a + 4 * jit(i, s, 11))
            add("nape", [A(a_ - s * 4, -8), A(a_, el_for(a_, H.eye_z + dz * 0.55)),
                         A(a_ - s * 6 + 5 * jit(i, s, 12), el_for(a_, H.eye_z + dz - .004 * jit(i, s, 13)))],
                w, f=(0.6, 0.75, 0.6), sides=4, rings=7, flat=0.3)

    # thin accents that break up the big shapes and the outline
    for i, (lat, phi, lat2, phi2) in enumerate((
            (part + 3, 62, 30, 72), (part + 6, 92, 28, 118), (part - 6, 66, -40, 84))):
        add("accent", [P(lat, phi), P((lat + lat2) / 2, (phi + phi2) / 2 + 6), P(lat2, phi2)], 0.0055,
            f=(0.6, 0.95, 0.9), sides=4, rings=8, wob=0.8)
    for i, (az, el) in enumerate(((74, 40), (-84, 40), (150, 34), (-160, 30))):
        add("accent", [A(az - 14, el + 18), A(az, el + 3), A(az + 12, el - 13)], 0.0060,
            f=(0.6, 1.0, 0.85), sides=4, rings=7, wob=1.0)
    return L


# ---------------------------------------------------------------- geometry

def catmull(ctr, n):
    P = [ctr[0] * 2 - ctr[1]] + ctr + [ctr[-1] * 2 - ctr[-2]]
    k = len(ctr) - 1
    out = []
    for i in range(n):
        x = i / (n - 1) * k
        s = min(int(x), k - 1)
        t = x - s
        p0, p1, p2, p3 = P[s:s + 4]
        out.append(0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                          + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3))
    return out


PROFILE = {6: [(0, -0.55), (-1, 0), (-0.55, 0.75), (0.08, 1.05), (0.62, 0.66), (1, 0)],
           4: [(0, -0.6), (-1, 0.05), (0.05, 1.0), (1, 0)]}


def guide(H, lk):
    """Centre line, outward normals, half widths and half thicknesses of one lock."""
    n = lk["rings"] + 1
    # 4D spline: direction + height, then back onto the scalp
    ctr = [np.array((*d, h * 10)) for d, h in lk["pts"]]
    path = catmull(ctr, n)
    pts, nrm, wid, thk = [], [], [], []
    for i, c in enumerate(path):
        t = i / (n - 1)
        d = Vector(c[:3].tolist()).normalized()
        base = (0.10 + 0.90 * smooth(0, 0.42, t)) if lk["layer"] not in ("nape",) else 0.8
        taper = 1 - (1 - lk["tipw"]) * t ** 2.1
        w = lk["w"] * base * taper
        th = max(0.0005, w * lk["flat"])
        h = float(c[3]) / 10
        # root hidden under the cap or the layer above
        h = min(h, h * smooth(0.0, 0.3, t) + (cap_height(H, d) - 0.0032) * (1 - smooth(0.0, 0.3, t)))
        p = H.at(d, h)
        # keep clear of forehead and ears
        need = th * 0.55 + 0.0009
        if t > 0.2:
            for _ in range(3):
                q, qn, _i, dist = H.bvh.find_nearest(p)
                signed = dist if (p - q).dot(qn) >= 0 else -dist
                if signed >= need:
                    break
                p += (qn * 0.5 + d * 0.5).normalized() * (need - signed)
        pts.append(p); nrm.append(d); wid.append(w); thk.append(th)
    for i in range(2, n - 1):                              # relax kinks left by the clearance pushes
        pts[i] = pts[i] * 0.6 + (pts[i - 1] + pts[i + 1]) * 0.2
    return pts, nrm, wid, thk


def cap_height(H, d):
    z = H.C.z + d.z * H.radius(d)
    az = math.degrees(math.atan2(d.x, -d.y))
    edge = smooth(0.0, 0.028, z - H.hairline(az))
    return 0.0006 + (H.thick(d) * 0.60 - 0.0006) * edge


def make_lock(H, lk, V, F, UV):
    pts, nrm, wid, thk = guide(H, lk)
    lk["g"] = (pts, nrm, wid, thk)
    prof = PROFILE[lk["sides"]]
    m, n = len(prof), len(pts)
    per = [0.0]
    for j in range(m):
        a, b = Vector(prof[j]), Vector(prof[(j + 1) % m])
        per.append(per[-1] + Vector(((b - a).x * lk["w"], (b - a).y * lk["w"] * lk["flat"])).length)
    arc = [0.0]
    for i in range(1, n):
        arc.append(arc[-1] + (pts[i] - pts[i - 1]).length)
    roll = math.radians(10 * jit(lk["seed"], 21))
    base = len(V)
    for i in range(n - 1):
        tan = (pts[i + 1] - pts[max(i - 1, 0)]).normalized()
        side = tan.cross(nrm[i]).normalized()
        up = side.cross(tan).normalized()
        r = roll * (i / n)
        side, up = side * math.cos(r) + up * math.sin(r), up * math.cos(r) - side * math.sin(r)
        for x, y in prof:
            V.append(pts[i] + side * x * wid[i] + up * y * thk[i])
    V.append(pts[-1])
    tip = len(V) - 1
    R = per[-1] / 6.0                                       # root cap disk, placed left of the strip
    W = per[-1]
    for i in range(n - 2):
        for j in range(m):
            a, b = base + i * m + j, base + i * m + (j + 1) % m
            F.append([a, b, b + m, a + m])
            UV.append([(arc[i], per[j]), (arc[i], per[j + 1]), (arc[i + 1], per[j + 1]), (arc[i + 1], per[j])])
    for j in range(m):
        a, b = base + (n - 2) * m + j, base + (n - 2) * m + (j + 1) % m
        F.append([a, b, tip])
        UV.append([(arc[n - 2], per[j]), (arc[n - 2], per[j + 1]), (arc[-1], (per[j] + per[j + 1]) / 2)])
    F.append([base + j for j in range(m)][::-1])
    UV.append([(-R * 1.2 + R * math.cos(2 * math.pi * j / m), W / 2 + R * math.sin(2 * math.pi * j / m))
               for j in range(m)][::-1])
    lk["box"] = (-R * 2.2, arc[-1], 0.0, max(W, 2 * R))


def make_cap(H, V, F, UV):
    """Scalp layer: hairline edge tucked into the skin, then up to the crown."""
    NA = 56
    ts = [0.0, 0.0, 0.07, 0.16, 0.30, 0.48, 0.68, 0.85]
    NE = len(ts)
    base = len(V)
    for i in range(NA):
        az = 360.0 * i / NA
        z = H.hairline(az)
        lo, hi = -70.0, 88.0
        for _ in range(22):
            mid = (lo + hi) / 2
            if H.at(v_az(az, mid), 0.0).z < z: lo = mid
            else: hi = mid
        for j, t in enumerate(ts):
            d = v_az(az, hi + (90 - hi) * t)
            V.append(H.at(d, -0.0012 if j == 0 else cap_height(H, d) if j > 1 else 0.0007))
    d = Vector((0, 0, 1))
    V.append(H.at(d, cap_height(H, d)))
    pole = len(V) - 1
    vv = [0.0, 0.04, 0.13, 0.25, 0.41, 0.6, 0.78, 0.9]
    for i in range(NA):
        i2 = (i + 1) % NA
        u0, u1 = i / NA, (i + 1) / NA
        for j in range(NE - 1):
            F.append([base + i * NE + j, base + i2 * NE + j, base + i2 * NE + j + 1, base + i * NE + j + 1])
            UV.append([(u0, vv[j]), (u1, vv[j]), (u1, vv[j + 1]), (u0, vv[j + 1])])
        F.append([base + i * NE + NE - 1, base + i2 * NE + NE - 1, pole])
        UV.append([(u0, vv[-1]), (u1, vv[-1]), ((u0 + u1) / 2, 1.0)])


def pack(locks, lock_uv, cap_uv):
    """Shelf packing at one common scale, strips never rotated so U always runs root to tip.
    The cap takes the bottom band."""
    pad, cap_h = 0.004, 0.22
    order = sorted(range(len(locks)), key=lambda k: -locks[k]["box"][3])

    def place(s):
        x, y, row, out = pad, cap_h + pad, 0.0, {}
        for k in order:
            u0, u1, v0, v1 = locks[k]["box"]
            w, h = (u1 - u0) * s, (v1 - v0) * s
            if x + w + pad > 1:
                x, y, row = pad, y + row + pad, 0.0
            if w + 2 * pad > 1 or y + h + pad > 1:
                return None
            out[k] = (x - u0 * s, y - v0 * s)
            x += w + pad
            row = max(row, h)
        return out

    lo, hi = 0.1, 40.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if place(mid) is None: hi = mid
        else: lo = mid
    pos = place(lo)
    uvs = []
    for f in cap_uv:
        uvs.append([(pad + u * (1 - 2 * pad), pad + v * (cap_h - 2 * pad)) for u, v in f])
    for k, faces in enumerate(lock_uv):
        ox, oy = pos[k]
        uvs += [[(ox + u * lo, oy + v * lo) for u, v in f] for f in faces]
    return uvs


def srgb(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c] + [1.0]


def material():
    old = bpy.data.materials.get("AVM_Hair")
    if old:
        old.name = "AVM_Hair_old"
    m = bpy.data.materials.new("AVM_Hair")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = srgb(COLOUR)
    b.inputs["Roughness"].default_value = 0.47
    b.inputs["Specular IOR Level"].default_value = 0.28
    b.inputs["Anisotropic"].default_value = 0.65        # Cycles uses this; EEVEE shows the plain lobe
    att = nt.nodes.new("ShaderNodeAttribute")
    att.attribute_name = "hair_tone"
    mul = nt.nodes.new("ShaderNodeVectorMath")
    mul.operation = "MULTIPLY"
    mul.inputs[0].default_value = srgb(COLOUR)[:3]
    nt.links.new(att.outputs["Color"], mul.inputs[1])
    nt.links.new(mul.outputs["Vector"], b.inputs["Base Color"])
    tan = nt.nodes.new("ShaderNodeTangent")
    tan.direction_type = "UV_MAP"
    tan.uv_map = "UVMap"
    nt.links.new(tan.outputs["Tangent"], b.inputs["Tangent"])
    m.diffuse_color = srgb(COLOUR)
    return m


def tones(H, me, locks, ncap):
    val = np.full(len(me.vertices), 0.62, dtype=np.float32)
    for lk in locks:
        v0, v1 = lk["verts"]
        m = lk["sides"]
        base = 1.0 + 0.16 * jit(lk["seed"], 41)
        for k, i in enumerate(range(v0, v1)):
            t = min(1.0, (k // m) / lk["rings"])
            val[i] = base * (0.68 + 0.40 * smooth(0.0, 0.55, t) + 0.08 * (k % m == 3))
    ncv = locks[0]["verts"][0]
    for i in range(ncv):
        c = me.vertices[i].co - H.C
        az = math.atan2(c.x, -c.y)
        val[i] = 0.50 + 0.10 * jit(int((az + math.pi) * 56 / (2 * math.pi) + 0.5), 51)
    att = me.color_attributes.new("hair_tone", "FLOAT_COLOR", "POINT")
    att.data.foreach_set("color", np.c_[val, val, val, np.ones_like(val)].ravel())


def build(H):
    locks = lock_list(H)
    V, F, cap_uv = [], [], []
    make_cap(H, V, F, cap_uv)
    ncap = len(F)
    lock_uv = []
    for lk in locks:
        UV = []
        first, v0 = len(F), len(V)
        make_lock(H, lk, V, F, UV)
        lk["verts"] = (v0, len(V))
        lk["faces"] = (first, len(F))
        lock_uv.append(UV)
    uvs = pack(locks, lock_uv, cap_uv)
    for o in list(bpy.data.objects):
        if o.name.startswith("AV_Hair"):
            bpy.data.objects.remove(o)
    me = bpy.data.meshes.new("AV_Hair")
    me.from_pydata(V, [], F)
    assert not me.validate(), "invalid geometry"
    layer = me.uv_layers.new(name="UVMap")
    flat = [c for f in uvs for uv in f for c in uv]
    layer.data.foreach_set("uv", flat)
    me.materials.append(material())
    tones(H, me, locks, ncap)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(58))
    o = bpy.data.objects.new("AV_Hair", me)
    bpy.context.scene.collection.objects.link(o)
    return o, locks, uvs, ncap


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
            ix, iy = (xs[inside].astype(int), ys[inside].astype(int))
            np.add.at(hit, (iy, ix), 1)
    return int((hit > 1).sum()), float((hit > 0).mean())


def check(H, o, locks, uvs):
    me = o.data
    me.calc_loop_triangles()
    tris = len(me.loop_triangles)
    degenerate = sum(1 for p in me.polygons if p.area < 1e-9)
    open_edges = 0
    bm = bmesh.new()
    bm.from_mesh(me)
    open_edges = sum(1 for e in bm.edges if not e.is_manifold)
    bm.free()
    # skin showing through: scalp points well above the hairline must have hair outside them
    hbvh = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [list(p.vertices) for p in me.polygons])
    bare = total = 0
    for i in range(0, 360, 4):
        for el in range(-60, 89, 3):
            d = v_az(i, el)
            hit = H.bvh.ray_cast(H.C, d, 0.4)
            if hit[0] is None or hit[0].z < H.hairline(i) + 0.006:
                continue
            total += 1
            if hbvh.ray_cast(hit[0] - d * 0.0005, d, 0.08)[0] is None:
                bare += 1
    buried, deepest = 0, 0.0
    for lk in locks:
        for i, (p, w) in enumerate(zip(lk["g"][0], lk["g"][2])):
            if i > lk["rings"] * 0.3:
                q, qn, _i, dist = H.bvh.find_nearest(p)
                if (p - q).dot(qn) < 0:
                    buried += 1
                    deepest = max(deepest, dist)
    over, used = uv_overlap(uvs)
    # lock and cap surfaces inside the head or ears, beyond the roots and the tucked cap edge
    skin = 0
    for v in me.vertices:
        q, qn, _i, dist = H.bvh.find_nearest(v.co)
        if (v.co - q).dot(qn) < 0 and dist > 0.0025:
            skin += 1
    co = np.array([v.co for v in me.vertices])
    stats = dict(tris=tris, locks=len(locks), degenerate_faces=degenerate, cap_open_edges=open_edges,
                 scalp_bare_rays="%d/%d" % (bare, total), guide_points_inside_body=buried,
                 deepest_mm=round(deepest * 1000, 2), verts_deeper_than_2_5mm=skin, uv_overlap_texels=over, uv_used=round(used, 3),
                 width_mm=round(float(co[:, 0].max() - co[:, 0].min()) * 1000, 1),
                 top_z=round(float(co[:, 2].max()), 4), skull_top_z=round(H.top, 4), brow_top_z=round(H.brow, 4),
                 lowest_z=round(float(co[:, 2].min()), 4))
    print("STATS", json.dumps(stats))
    return stats


def save_guides(path, locks, H):
    r = lambda v: [round(float(x), 5) for x in v]
    data = dict(
        head=dict(centre=r(H.C), eye_z=round(H.eye_z, 5), brow_z=round(H.brow, 5), ear_top_z=round(H.ear_top, 5)),
        note="metres, world space; half_width/half_thick per point; last point is the tip",
        locks=[dict(id=lk["id"], layer=lk["layer"], sides=lk["sides"], points=[r(p) for p in lk["g"][0]],
                    normals=[r(n) for n in lk["g"][1]], half_width=r(lk["g"][2][:-1] + [0.0]),
                    half_thick=r(lk["g"][3][:-1] + [0.0])) for lk in locks])
    with open(path, "w") as f:
        json.dump(data, f, separators=(",", ":"))


# ---------------------------------------------------------------- preview renders

VIEWS = [("face_front", 0, 0), ("face_34", 35, 0), ("face_34_other", -35, 0), ("face_profile", 90, 0),
         ("back", 180, 8), ("top", 0, 88), ("profile_other", -90, 0), ("back_34", 140, 10)]


def render(H, out):
    sc = bpy.context.scene
    for o in list(sc.collection.all_objects):
        if o.type in ("LIGHT", "CAMERA"):
            bpy.data.objects.remove(o)
    sc.render.engine = "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 32
    sc.view_settings.view_transform = "Standard"
    w = bpy.data.worlds.new("w_hair"); sc.world = w; w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (0.11, 0.11, 0.125, 1)
    lights = {}
    for name, energy, angle in (("key", 2.6, 25), ("fill", 0.8, 60), ("rim", 1.6, 20)):
        li = bpy.data.lights.new(name, "SUN")
        li.energy, li.angle = energy, math.radians(angle)
        li.shadow_maximum_resolution = 0.0004
        lights[name] = bpy.data.objects.new(name, li)
        sc.collection.objects.link(lights[name])
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.lens = 120
    target = Vector((0, H.C.y - 0.01, H.eye_z + 0.008))
    sc.render.resolution_x = sc.render.resolution_y = 800
    for name, az, el in VIEWS:
        d = v_az(az, el)
        cam.location = target + d * 1.2
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        for n, (rx, rz) in (("key", (48, -38)), ("fill", (72, 55)), ("rim", (55, 165))):
            lights[n].rotation_euler = (math.radians(rx), 0, math.radians(rz + az * 0.85))
        sc.render.filepath = os.path.join(out, "renders", name + ".png")
        bpy.ops.render.render(write_still=True)


def sheet(out):
    tiles = []
    for name, _a, _e in VIEWS:
        img = bpy.data.images.load(os.path.join(out, "renders", name + ".png"))
        a = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
        img.pixels.foreach_get(a)
        tiles.append(a.reshape(img.size[1], img.size[0], 4)[::2, ::2])
        bpy.data.images.remove(img)
    rows = [np.concatenate(tiles[i:i + 4], 1) for i in (0, 4)]
    full = np.concatenate(rows[::-1], 0)
    img = bpy.data.images.new("sheet", full.shape[1], full.shape[0], alpha=True)
    img.pixels.foreach_set(full.ravel())
    img.filepath_raw = os.path.join(out, "sheet.png")
    img.file_format = "PNG"
    img.save()


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", default=os.path.join(ROOT, "avatar/work/body/body.blend"))
    ap.add_argument("--out", default=os.path.join(ROOT, "avatar/work/hair"))
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    os.makedirs(os.path.join(out, "renders"), exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.body))
    H = Head()
    print("HEAD eye_z %.4f brow %.4f top %.4f half %.4f ear %.4f..%.4f" %
          (H.eye_z, H.brow, H.top, H.half, H.ear_bot, H.ear_top))
    o, locks, uvs, _ = build(H)
    stats = check(H, o, locks, uvs)
    save_guides(os.path.join(out, "hair_guides.json"), locks, H)
    with open(os.path.join(out, "stats.json"), "w") as f:
        json.dump(stats, f, indent=1)
    if not a.no_render:
        render(H, out)
        sheet(out)
    for ob in list(bpy.data.objects):
        if ob != o:
            bpy.data.objects.remove(ob)
    for coll in (bpy.data.meshes, bpy.data.materials, bpy.data.images, bpy.data.worlds):
        for block in list(coll):                     # including fake-user leftovers from the body file
            if block != o.data and block not in list(o.data.materials):
                coll.remove(block)
    bpy.data.orphans_purge(do_recursive=True)
    o.data.materials[0].name = "AVM_Hair"
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "hair.blend"), compress=True)
    assert stats["tris"] <= 10000, "over budget: %d" % stats["tris"]


main()
