"""AV_Hair: scalp cap plus layered solid locks, fitted to whatever head is in the body file.

    avatar/scripts/blender.sh --python avatar/scripts/hair.py -- --body avatar/work/body/body.blend
Options: --out DIR (default avatar/work/hair) | --no-render

Hair is long tapered locks grown in clumps from the part and a crown whorl: arched one-sided "card"
ribbons over a textured cap, closed "free" locks for fringe, strays and nape. Strand grooves come from
a generated, packed normal map on the second UV map "strand"; albedo is modulated by hair_tone.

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
COLOUR = "2A2320"          # judge 3: photos win over the sheet palette
BUDGET = 12000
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
        br = bpy.data.objects["AV_Brows"]
        self.brow_co = [br.matrix_world @ v.co for v in br.data.vertices]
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

    def brow_at(self, x):
        """Top of the brow at x (clamped to the brow's own span)."""
        xs = [p.x for p in self.brow_co if p.x * x > 0]
        x = max(min(xs), min(max(xs), x))
        return max(p.z for p in self.brow_co if abs(p.x - x) < 0.006)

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
        t = 0.0080 + 0.0058 * side + 0.0022 * math.exp(-((az + 55) / 28.0) ** 2) * smooth(0.0, 0.35, d.z) - 0.0012 * smooth(110, 165, aa)
        up = smooth(0.55, 0.95, d.z)
        t = t * (1 - up) + 0.0082 * up
        t *= 0.35 + 0.65 * smooth(self.eye_z - 0.065, self.eye_z + 0.015, z)
        t *= 1.0 - 0.35 * smooth(50, 15, aa) * smooth(0.85, 0.55, d.z)      # flat over the forehead
        t += 0.0022 * smooth(65, 20, aa) * math.exp(-((d.z - 0.72) / 0.2) ** 2) * smooth(-0.25, 0.1, d.x)
        lat = math.degrees(math.asin(max(-1, min(1, d.x))))
        t *= 1 - 0.14 * smooth(0.0, 0.45, -d.y) * math.exp(-((lat - PART_LAT) / 6.0) ** 2) * up   # small notch
        return t

    def hairline(self, az):
        """Height of the cap's edge."""
        sa = (az + 180) % 360 - 180
        aa = abs(sa)
        b, ez, et = self.brow, self.eye_z, self.ear_top
        k = self.burn_az
        z = float(np.interp(aa, [0, 20, 36, 44, 52, k - 13, k - 5, k + 1, k + 6, 92, 104, 114, 126, 140, 158, 180],
                            [b + .046, b + .048, b + .040, b + .022, b + .010, b - .006, et - .012, et - .014, et,
                             et + .003, et, ez - .016, ez - .036, ez - .048, ez - .055, ez - .058]))
        if sa > 0:                                  # swept side covers the temple down to the sideburn
            z -= 0.022 * smooth(34, 52, aa) * smooth(self.burn_az + 4, self.burn_az - 8, aa)
        z += 0.004 * math.exp(-((sa + 16) / 9.0) ** 2)                      # the part
        z -= 0.004 * math.exp(-((sa - 2) / 6.0) ** 2)
        z += 0.0055 * smooth(122, 150, aa)
        return z + (0.0022 * math.sin(math.radians(az) * 29) + 0.0018 * math.sin(math.radians(az) * 47 + 1.3)) * smooth(150, 110, aa)


# ---------------------------------------------------------------- lock definitions
# A lock is a list of (direction, height over the scalp) points plus a half width. Locks are grown in
# clumps around master curves so neighbours stay parallel. "card" = arched one-sided ribbon whose long
# edges are tucked into the cap; "free" = closed grooved section for anything that hangs in the air.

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


def along(path, t):
    x = max(0.0, min(1.0, t)) * (len(path) - 1)
    i = min(int(x), len(path) - 2)
    return path[i].lerp(path[i + 1], x - i).normalized()


def lock_list(H):
    L = []
    A, P = v_az, v_top
    part, brow, ez = PART_LAT, H.brow, H.eye_z
    T = H.thick

    def F(x, z):
        return H.front(x, z)

    def el_for(az, z):
        lo, hi = -65.0, 60.0
        for _ in range(20):
            m = (lo + hi) / 2
            if H.at(v_az(az, m), 0.008).z < z: lo = m
            else: hi = m
        return hi

    def add(layer, dirs, hs, w, kind="card", rings=7):
        n = len(L)
        L.append(dict(id="%s_%03d" % (layer, n), layer=layer, kind=kind, dirs=dirs, hs=hs, w=w,
                      rings=rings, seed=n))

    def clump(layer, ctrl, n, gap, w, rise=0.0, f=(0.55, 1.0, 1.0, 0.8), kind="card", rings=7, seed=0,
              short=0.22):
        """n parallel locks around one master curve, gap metres apart, with staggered ends."""
        ctrl = [c.normalized() for c in ctrl]
        ctrl = [ctrl[0]] + [(c + Vector((jit(seed, q, 1), jit(seed, q, 2), jit(seed, q, 3))) * 0.018).normalized()
                            for q, c in enumerate(ctrl[1:-1], 1)] + [ctrl[-1]]
        master = [v.normalized() for v in catmull(ctrl, 24)]
        order = [k - (n - 1) / 2 for k in range(n)]
        for k, off in enumerate(order):
            t0 = 0.05 * abs(jit(seed, k, 4))
            t1 = 1.0 - short * abs(jit(seed, k, 5) + (0.6 if k % 2 else 0.0)) / 1.6
            dirs, hs = [], []
            for q in range(6):
                u = q / 5
                t = t0 + (t1 - t0) * u
                d = along(master, t)
                tan = (along(master, t + 0.03) - along(master, t - 0.03)).normalized()
                lat = tan.cross(d).normalized()
                spread = off * gap * (0.45 + 0.75 * math.sin(math.pi * min(1.0, 0.15 + 0.7 * u)))
                d = (d + lat * (spread + 0.0012 * jit(seed, k, 9)) / H.radius(d)).normalized()
                dirs.append(d)
                fr = float(np.interp(t, np.linspace(0, 1, len(f)), f))
                lift = rise * smooth(0, 0.3, u) + (0.0009 if k % 2 else -0.0002) * math.sin(math.pi * u)
                hs.append(T(d) * fr + lift)
            add(layer, dirs, hs, w * (1 + 0.22 * jit(seed, k, 6)), kind, rings)

    def free(layer, dirs, w, hs=(0.5, 1.0, 0.9, 0.55), lift=0.0, rings=8):
        out, h = [], []
        master = [v.normalized() for v in catmull([d.normalized() for d in dirs], 20)]
        for q in range(7):
            u = q / 6
            d = along(master, u)
            out.append(d)
            h.append(T(d) * float(np.interp(u, np.linspace(0, 1, len(hs)), hs)) + lift * smooth(0, 0.3, u))
        add(layer, out, h, w, "free", rings)

    # ---- fringe: falls diagonally from the part over the left brow, fine points of unequal length
    # clumps: (tip x, tip z above the brow), then the members' x/z offsets, root spread and half widths
    for c, (cx, cz, members) in enumerate((
            (.020, .012, ((-.003, .003, .0040), (.002, .000, .0032))),
            (.040, .000, ((-.005, .003, .0046), (.000, -.002, .0062), (.003, .001, .0036), (-.002, .005, .0050))),
            (.051, .003, ((.000, .000, .0034), (-.004, .004, .0050))),
            (.066, .000, ((-.006, .004, .0055), (.000, -.001, .0064), (.004, .006, .0040))),
            (.076, -.010, ((-.003, .008, .0052), (.000, .000, .0046), (.002, .011, .0034))))):
        u = (c + 0.3) / 4.6
        root = P(part + 2 + 3 * (c % 2), 52 + 56 * u)
        for k, (ox, oz, w) in enumerate(members):
            tx, dz = cx + ox, cz + oz
            r = P(part + 2 + 3 * (c % 2) + 1.5 * k, 52 + 56 * u + 7 * (k - len(members) / 2))
            bend = F(tx * 0.55 - .008, brow + .044 + .003 * (k % 2))
            near = F(cx * 0.9 - .007 + ox * 0.6, brow + .022 + dz * 0.5)
            free("fringe", [r, bend, near, F(tx, H.brow_at(tx) + max(0.0, dz) * 0.9 + min(0.0, dz) - .0005)], w,
                 hs=(0.45, 1.15, 0.95, 0.55), lift=0.0010 + 0.0007 * ((c + k) % 3), rings=7)
    for i, (tx, dz) in enumerate(((.026, .027), (.047, .022), (.068, .014))):
        free("under", [P(part + 3, 58 + 14 * i), F(tx * 0.6, brow + .042), F(tx, brow + dz)], 0.0066,
             hs=(0.35, 0.6, 0.35), rings=7)
    # ---- left temple: long points from the part over the brow tail to the hair in front of the ear
    for i, (phi, az1, dz1, az2, dz2) in enumerate(((84, 38, .030, 45, .000), (94, 44, .034, 52, -.008),
                                                   (102, 50, .024, 58, -.018), (110, 56, .020, 64, -.016),
                                                   (90, 42, .040, 50, .012))):
        free("temple", [P(part + 10 + 5 * i, phi), A(az1 - 8, el_for(az1 - 8, brow + dz1 + .016)),
                        A(az1, el_for(az1, brow + dz1)), A(az2, el_for(az2, brow + dz2))],
             0.0050, hs=(0.45, 1.0, 0.85, 0.45), lift=0.0006 * (i % 2), rings=7)

    # ---- long side: from the part across to the left and down, long overlapping locks
    for i, (phi, lat2, phi2, n) in enumerate(((60, 50, 30, 4), (76, 57, 42, 5), (92, 62, 66, 5),
                                              (106, 64, 96, 5), (118, 59, 128, 4))):
        clump("sweep", [P(part - 2, phi), P(part + 16, phi + 0.3 * (phi2 - phi) + 3),
                        P((part + lat2) / 2 + 14, (phi + phi2) / 2 + 5), P(lat2, phi2)],
              n, 0.0068, 0.0052, rise=(0.0012, 0.0016, 0.0003, 0.0008, 0.0002)[i], f=(0.65, 1.1, 0.95, 0.75), rings=8,
              seed=100 + i)
    # ---- short side: up and back from the part and the hairline, then down behind the ear
    for i, (phi, lat2, phi2) in enumerate(((66, -58, 72), (80, -64, 96), (96, -63, 122), (112, -54, 146))):
        clump("short", [P(part + 1, phi), P((part + lat2) / 2 - 4, (phi + phi2) / 2 + 3), P(lat2, phi2)], 4,
              0.0070, 0.0052, f=(0.7, 1.05, 1.0, 0.75), rings=6, seed=200 + i)
    for i, x in enumerate((-.019, -.028, -.034, -.044, -.050)):                  # fine roots on the hairline
        z = brow + .050 - .0017 * i * i + .0025 * jit(i, 61)
        clump("hairline", [F(x, z), P(part - 6 - 7 * i, 66 - 2 * i), A(-50 - 9 * i, 50 - 4 * i),
                           A(-72 - 10 * i, 38 - 4 * i)], 2, 0.0050, 0.0042, f=(0.15, 0.85, 1.0, 0.7),
              rings=5, seed=220 + i)
    for i, x in enumerate((-.016, -.009, -.002, .006)):
        z = brow + .046 + .002 * jit(i, 63)
        clump("hairline", [F(x, z - .001 * i), P(part - 3 - 2 * i, 66 + 2 * i), A(-44 - 7 * i, 62),
                           A(-72 - 8 * i, 46)], 2, 0.0045, 0.0040, f=(0.15, 0.85, 1.0, 0.7), rings=5, seed=280 + i)
    for i, (phi, lat2, phi2) in enumerate(((56, -52, 56), (74, -58, 82))):
        clump("lift_r", [P(part, phi), P((part + lat2) / 2 - 3, (phi + phi2) / 2 + 3), P(lat2, phi2)], 3, 0.0068,
              0.0048, rise=0.0010, f=(0.6, 1.05, 0.75), seed=260 + i)
    clump("temple_r", [A(-38, el_for(-38, brow + .040)), A(-54, el_for(-54, brow + .020)),
                       A(-70, el_for(-70, H.eye_z + .012))], 4, 0.0058, 0.0046, f=(0.3, 1.0, 0.6), rings=6, seed=240)
    clump("temple_r2", [A(-30, el_for(-30, brow + .050)), A(-52, el_for(-52, brow + .038)),
                        A(-80, el_for(-80, H.ear_top + .008))], 3, 0.0065, 0.0048, f=(0.3, 1.0, 0.7), rings=6, seed=250)

    # ---- over and behind the ears
    zt = H.ear_top
    for s in (1, -1):
        for i, (a0, e0, a2, dz) in enumerate(((50, 46, 74, .000), (68, 50, 100, .001), (90, 50, 122, -.012),
                                              (108, 46, 134, -.030))):
            e2 = el_for(s * a2, zt + dz)
            clump("side", [A(s * a0, e0), A(s * (a0 + a2) / 2, (e0 + e2) / 2 + 7), A(s * a2, e2)], 3, 0.0060,
                  0.0048, rise=0.0002, f=(0.65, 1.0, 0.65), rings=6, seed=300 + 10 * i + (s > 0))
        # sideburn, 10 mm shorter than round 2
        k, zmid = H.burn_az, (H.ear_top + H.ear_bot) / 2
        for j, (da, z) in enumerate(((0, zmid - .006), (-6, zmid + .002))):
            free("burn", [A(s * (k - 10 + da), 30), A(s * (k - 2 + da / 2), el_for(s * (k - 2), ez + .010)),
                          A(s * (k + da / 2), el_for(s * k, z))], 0.0046 - 0.0010 * j, hs=(0.45, 0.55, 0.25),
                 rings=6)

    # ---- back: everything radiates from one crown whorl
    W = P(3, 118)
    for i, az in enumerate((122, 148, 172, 197, 222, 244)):
        d = A(az, 14 + 4 * jit(i, 3))
        clump("crown", [W, W.slerp(d, 0.45), d], 4, 0.0076, 0.0062, rise=0.0002,
              f=(0.6, 0.9, 0.85), rings=8, seed=400 + i, short=0.3)
    for i, az in enumerate((120, 148, 180, 212, 240)):
        e = -28 if abs(az - 180) < 40 else -22
        clump("low", [A(az, 40 - 9 * (i % 2)), A(az, 6), A(az + 5 * jit(i, 8), e - 6)], 4, 0.0078, 0.0080,
              f=(0.7, 0.95, 0.75), rings=6, seed=440 + i, short=0.3)
    for i, a in enumerate((150, 166, 181, 197, 212)):
        free("nape", [A(a - 3, -20), A(a, el_for(a, ez - .050)), A(a + 7 * jit(i, 15), el_for(a, ez - .070 - .007 * jit(i, 16)))],
             0.0042, hs=(0.6, 0.8, 0.7), rings=4)
    for i, (a, dz) in enumerate(((118, -.058), (138, -.064), (160, -.072), (182, -.068))):
        for s in (1, -1):
            a_ = s * (a + 4 * jit(i, s, 11))
            free("nape", [A(a_ - s * 5, -8), A(a_, el_for(a_, ez + dz * 0.55)),
                          A(a_ + s * 7, el_for(a_, ez + dz - .004 * jit(i, s, 13)))], 0.0036,
                 hs=(0.55, 0.7, 0.9), rings=5)

    # ---- short points over the cap edge, so the hairline is not a ruled line
    for i, az in enumerate((-58, -50, 50, 58, 146, 174, 206)):
        z = H.hairline(az)
        free("edge", [A(az - 3, el_for(az, z + .014)), A(az, el_for(az, z + .003)), A(az + 2, el_for(az, z - .007))],
             0.0026, hs=(0.3, 0.45, 0.3), rings=3)
    # ---- six loose strands: two across the forehead, four at the nape behind the ears
    free("stray", [F(.024, brow + .048), F(.015, brow + .030), F(.006, brow + .006), F(-.001, brow - .016)],
         0.0010, hs=(0.6, 1.4, 1.1, 0.6), lift=0.003, rings=9)
    free("stray", [F(.042, brow + .044), F(.037, brow + .028), F(.031, brow + .010), F(.026, brow - .006)],
         0.0010, hs=(0.5, 1.2, 1.0, 0.7), lift=0.0028, rings=8)
    for j, (dx, dz) in enumerate(((0, 0), (.003, -.004), (.001, .004))):
        free("wisp", [F(-.050, brow + .040 + dz), F(-.038 + dx, brow + .034 + dz), F(-.026 + dx, brow + .028 + dz),
                      F(-.015 + dx * 2, brow + .030 + dz * 1.5)],
             0.0022 - 0.0004 * j, hs=(0.3, 0.9, 0.9, 0.7), lift=0.0012, rings=6)
    for s in (1, -1):
        for j, (a, dz) in enumerate(((112, -.070), (132, -.082))):
            free("stray", [A(s * (a + 8), -14), A(s * a, el_for(s * a, ez + dz * 0.75)),
                           A(s * (a - 7), el_for(s * a, ez + dz))], 0.0010, hs=(0.6, 0.9, 1.3), lift=0.001, rings=6)
    return L


# ---------------------------------------------------------------- geometry

FREE = [(0, -0.55), (-1, 0), (-0.5, 0.85), (0, 0.45), (0.5, 0.85), (1, 0)]
CARD = [-1.0, -0.52, 0.0, 0.52, 1.0]


def guide(H, lk):
    """Centre line, outward normals, half widths and half thicknesses of one lock."""
    n = lk["rings"] + 1
    path = catmull([np.array((*d, h * 10)) for d, h in zip(lk["dirs"], lk["hs"])], n)
    free = lk["kind"] == "free"
    pts, nrm, wid, thk = [], [], [], []
    for i, c in enumerate(path):
        t = i / (n - 1)
        d = Vector(c[:3].tolist()).normalized()
        w = lk["w"] * (1.0 if free else 1.28) * ((0.08 + 0.92 * smooth(0, 0.45, t)) if lk["layer"] == "hairline" else (0.42 + 0.58 * smooth(0, 0.3, t))) * (1 - t ** 1.7)
        th = max(0.00035, w * 0.30)
        h = float(c[3]) / 10
        sink = 1 - smooth(0.0, 0.14 if lk["layer"] in ("sweep", "short", "lift_r") else 0.28, t)      # root under the cap or the layer above
        if lk["layer"] == "hairline":
            sink = 0.0
            h = max(h, 0.0004)
        h = min(h, h * (1 - sink) + (cap_height(H, d) - 0.0020) * sink)
        if not free and lk["layer"] != "hairline" and t < 0.9:
            floor = cap_top(H, d) + 0.0016 + 0.0008 * abs(jit(lk["seed"], 51))
            h += max(0.0, floor - h) * smooth(0.02, 0.2, t)
        p = H.at(d, h)
        need = th * 0.55 + 0.0008
        if t > 0.2 and lk["layer"] != "hairline":
            for _ in range(3):
                q, qn, _i, dist = H.bvh.find_nearest(p)
                signed = dist if (p - q).dot(qn) >= 0 else -dist
                if signed >= need:
                    break
                p += (qn * 0.5 + d * 0.5).normalized() * (need - signed)
        pts.append(p); nrm.append((p - H.C).normalized()); wid.append(w); thk.append(th)
    for i in range(2, n - 1):
        pts[i] = pts[i] * 0.6 + (pts[i - 1] + pts[i + 1]) * 0.2
    return pts, nrm, wid, thk


def cap_top(H, d):
    """Height of the built cap over the scalp along d (analytic value beyond its edge)."""
    hit = H.cap_bvh.ray_cast(H.C + d * 0.3, -d, 0.3)
    if hit[0] is None or (hit[0] - H.C).dot(d) <= 0:
        return cap_height(H, d)
    return (hit[0] - H.C).length - H.radius(d)


def make_lock(H, lk, V, F, UV, ST, TONE):
    pts, nrm, wid, thk = guide(H, lk)
    lk["g"] = (pts, nrm, wid, thk)
    free = lk["kind"] == "free"
    n = len(pts)
    m = len(FREE) if free else len(CARD)
    arc = [0.0]
    for i in range(1, n):
        arc.append(arc[-1] + (pts[i] - pts[i - 1]).length)
    if free:
        across = [0.0]
        for j in range(m):
            a, b = Vector(FREE[j]), Vector(FREE[(j + 1) % m])
            across.append(across[-1] + Vector(((b - a).x * lk["w"], (b - a).y * lk["w"] * 0.3)).length)
    else:
        across = [(x + 1) * lk["w"] for x in CARD]
    base_tone = 1.0 + 0.13 * jit(lk["seed"], 41)
    roll = math.radians(12 * jit(lk["seed"], 21))

    def put(p, t, col):
        V.append(p)
        d = (p - H.C).normalized()
        el = math.degrees(math.asin(max(-1, min(1, d.z))))
        band = 1 + 0.55 * math.exp(-((el - 50 - 5 * math.sin(3 * d.x)) / 9.0) ** 2)   # one soft highlight
        TONE.append(base_tone * (0.80 + 0.28 * smooth(0.0, 0.6, t)) * col * band)

    base = len(V)
    for i in range(n - 1):
        t = i / (n - 1)
        tan = (pts[i + 1] - pts[max(i - 1, 0)]).normalized()
        side = tan.cross(nrm[i]).normalized()
        up = side.cross(tan).normalized()
        if free:
            r = roll * t
            s_, u_ = side * math.cos(r) + up * math.sin(r), up * math.cos(r) - side * math.sin(r)
            for j, (x, y) in enumerate(FREE):
                put(pts[i] + s_ * x * wid[i] + u_ * y * thk[i], t, (0.75, 0.8, 1.12, 0.82, 1.12, 0.8)[j])
        else:
            h = (pts[i] - H.C).length - H.radius(nrm[i])
            for j, x in enumerate(CARD):
                d = (pts[i] + side * x * wid[i] - H.C).normalized()
                cap = cap_top(H, d)
                lo = cap + 0.0015 if i else cap - 0.0006                # body of the card stays outside
                if j in (0, m - 1):
                    hx = cap + (0.0006 if i else -0.0006)
                elif j == 2:
                    hx = max(h - 0.0001, lo)
                else:
                    hx = max(h + 0.0008 * min(1.0, wid[i] / 0.003) * (1 if x * jit(lk["seed"], 7) < 0 else 0.6), lo)
                put(H.at(d, hx), t, (0.84, 1.10, 0.92, 1.07, 0.84)[j])
    put(pts[-1], 1.0, 1.0)
    tip = len(V) - 1
    ou, ov = abs(jit(lk["seed"], 31)), abs(jit(lk["seed"], 32))
    st = lambda u, v: (u / 0.06 + ou, v / 0.014 + ov)
    half = lambda i, j: (FREE[j % m][0] if free else CARD[j]) * wid[i]
    W = across[-1]
    cols = m if free else m - 1
    for i in range(n - 2):
        for j in range(cols):
            a, b = base + i * m + j, base + i * m + (j + 1) % m
            F.append([a, b, b + m, a + m])
            q = [(arc[i], across[j]), (arc[i], across[j + 1]), (arc[i + 1], across[j + 1]), (arc[i + 1], across[j])]
            UV.append(q)
            ST.append([st(arc[i], half(i, j)), st(arc[i], half(i, j + 1)), st(arc[i + 1], half(i + 1, j + 1)),
                       st(arc[i + 1], half(i + 1, j))])
    for j in range(cols):
        a, b = base + (n - 2) * m + j, base + (n - 2) * m + (j + 1) % m
        F.append([a, b, tip])
        q = [(arc[n - 2], across[j]), (arc[n - 2], across[j + 1]), (arc[-1], (across[j] + across[j + 1]) / 2)]
        UV.append(q); ST.append([st(arc[n - 2], half(n - 2, j)), st(arc[n - 2], half(n - 2, j + 1)), st(arc[-1], 0.0)])
    R = 0.0
    if free:
        R = W / 6.0
        F.append([base + j for j in range(m)][::-1])
        q = [(-R * 1.2 + R * math.cos(2 * math.pi * j / m), W / 2 + R * math.sin(2 * math.pi * j / m))
             for j in range(m)][::-1]
        UV.append(q); ST.append([st(*c) for c in q])
    lk["box"] = (-R * 2.2, arc[-1], 0.0, max(W, 2 * R))


def cap_height(H, d):
    z = H.C.z + d.z * H.radius(d)
    az = math.degrees(math.atan2(d.x, -d.y))
    edge = smooth(0.0, 0.028, z - H.hairline(az))
    h = H.thick(d) - 0.0022
    hit = H.bvh.ray_cast(H.C, d, 0.4)
    if hit[0] is not None:
        need = hit[3] - H.radius(d) + 0.0080
        w = max(smooth(0.45, 0.65, d.z), smooth(0.2, 0.5, d.y) * smooth(-0.3, 0.0, d.z))
        h += max(0.0, need - h) * w
    return 0.0006 + (h - 0.0006) * edge


def make_cap(H, V, F, UV, ST, TONE):
    """Scalp layer: hairline edge tucked into the skin, then up to the crown."""
    NA = 56
    ts = [0.0, 0.0, 0.07, 0.15, 0.24, 0.33, 0.42, 0.51, 0.60, 0.69, 0.79, 0.89]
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
    vv = [0.0, 0.04, 0.11, 0.19, 0.27, 0.35, 0.44, 0.52, 0.61, 0.7, 0.8, 0.9]
    for i in range(NA):
        i2 = (i + 1) % NA
        u0, u1 = i / NA, (i + 1) / NA
        for j in range(NE - 1):
            F.append([base + i * NE + j, base + i2 * NE + j, base + i2 * NE + j + 1, base + i * NE + j + 1])
            UV.append([(u0, vv[j]), (u1, vv[j]), (u1, vv[j + 1]), (u0, vv[j + 1])])
            ST.append([(vv[j] * 2, u0 * 36), (vv[j] * 2, u1 * 36), (vv[j + 1] * 2, u1 * 36), (vv[j + 1] * 2, u0 * 36)])
        F.append([base + i * NE + NE - 1, base + i2 * NE + NE - 1, pole])
        UV.append([(u0, vv[-1]), (u1, vv[-1]), ((u0 + u1) / 2, 1.0)])
        ST.append([(vv[-1] * 2, u0 * 36), (vv[-1] * 2, u1 * 36), (2.0, (u0 + u1) * 18)])
    TONE.extend([0.66] * (len(V) - base))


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


def strand_images(n=256):
    """Tileable strands running along U: an albedo factor and the matching tangent-space normal map."""
    u, v = np.meshgrid(np.arange(n) / n, np.arange(n) / n)
    rng = np.random.default_rng(SEED)
    h = np.zeros((n, n))
    for k, amp in ((7, 0.55), (11, 1.0), (13, 0.8), (17, 0.5), (23, 0.3)):
        h += amp * np.sin(2 * np.pi * (k * v + rng.random()) + 0.7 * np.sin(2 * np.pi * (u + rng.random())))
    h /= np.abs(h).max()
    slope = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * n / (4 * np.pi * 14)
    nrm = np.dstack([np.zeros_like(h), -slope * 0.9, np.ones_like(h)])
    nrm /= np.linalg.norm(nrm, axis=2, keepdims=True)
    out = []
    for name, rgb in (("hair_strand_col", np.dstack([0.78 + 0.22 * h] * 3)), ("hair_strand_nrm", nrm * 0.5 + 0.5)):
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
    b.inputs["Base Color"].default_value = srgb(COLOUR)
    b.inputs["Roughness"].default_value = 0.50
    b.inputs["Specular IOR Level"].default_value = 0.22
    col, nrm = strand_images()
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "strand"
    tc, tn = nt.nodes.new("ShaderNodeTexImage"), nt.nodes.new("ShaderNodeTexImage")
    tc.image, tn.image = col, nrm
    nt.links.new(uv.outputs["UV"], tc.inputs["Vector"])
    nt.links.new(uv.outputs["UV"], tn.inputs["Vector"])
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.uv_map = "strand"
    nm.inputs["Strength"].default_value = 0.9
    nt.links.new(tn.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    att = nt.nodes.new("ShaderNodeAttribute")
    att.attribute_name = "hair_tone"
    mul = nt.nodes.new("ShaderNodeVectorMath")
    mul.operation = "MULTIPLY"
    mul.inputs[0].default_value = [c / 0.78 for c in srgb(COLOUR)[:3]]
    nt.links.new(att.outputs["Color"], mul.inputs[1])
    mul2 = nt.nodes.new("ShaderNodeVectorMath")
    mul2.operation = "MULTIPLY"
    nt.links.new(mul.outputs["Vector"], mul2.inputs[0])
    nt.links.new(tc.outputs["Color"], mul2.inputs[1])
    nt.links.new(mul2.outputs["Vector"], b.inputs["Base Color"])
    m.diffuse_color = srgb(COLOUR)
    return m


def build(H):
    locks = lock_list(H)
    V, F, cap_uv, ST, TONE = [], [], [], [], []
    make_cap(H, V, F, cap_uv, ST, TONE)
    ncap = len(F)
    H.cap_bvh = BVHTree.FromPolygons(V, F)
    lock_uv = []
    for lk in locks:
        UV = []
        first, v0 = len(F), len(V)
        make_lock(H, lk, V, F, UV, ST, TONE)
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
    for name, data in (("UVMap", uvs), ("strand", ST)):
        layer = me.uv_layers.new(name=name)
        layer.data.foreach_set("uv", [c for f in data for uv in f for c in uv])
    me.uv_layers.active_index = 0
    me.materials.append(material())
    val = np.array(TONE, dtype=np.float32)
    val /= val.mean()
    att = me.color_attributes.new("hair_tone", "FLOAT_COLOR", "POINT")
    att.data.foreach_set("color", np.c_[val, val, val, np.ones_like(val)].ravel())
    # consistent winding comes from construction: cards face out, closed locks are outward
    me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(70))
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
    # first thing hit from outside on top, sides and back: should be lock body, not cap or lock root
    owner = {}
    for lk in locks:
        for fi in range(*lk["faces"]):
            owner[fi] = lk
    centre = {}
    for lk in locks:
        for fi in range(*lk["faces"]):
            c = me.polygons[fi].center
            k = min(range(len(lk["g"][0])), key=lambda i: (lk["g"][0][i] - c).length_squared)
            centre[fi] = k / lk["rings"]
    seen_cap = seen_root = seen = 0
    regions = {k: [0, 0] for k in ("front", "part", "sides", "back", "nape")}
    min_clear, min_at = 9e9, None
    clear = []
    for i in range(0, 360, 3):
        for el in range(0, 90, 2):
            d = v_az(i, el)
            aa = abs((i + 180) % 360 - 180)
            base = H.bvh.ray_cast(H.C, d, 0.4)
            if base[0] is None or base[0].z < H.hairline(i) + 0.012:
                continue
            hit = hbvh.ray_cast(H.C + d * 0.3, -d, 0.3)
            if hit[0] is None:
                continue
            seen += 1
            lat = math.degrees(math.asin(max(-1, min(1, d.x))))
            if abs(lat - PART_LAT) < 5 and el > 40 and aa < 150: reg = "part"
            elif hit[0].z < H.eye_z - 0.01 and aa > 110: reg = "nape"
            elif aa < 60: reg = "front"
            elif aa > 130: reg = "back"
            else: reg = "sides"
            regions[reg][1] += 1
            regions[reg][0] += hit[2] not in owner
            if ((aa > 135 and el > 6) or el > 55) and base[0].z > H.hairline(i) + 0.03:
                c_ = (hit[0] - H.C).length - base[3]
                if c_ < min_clear: min_clear, min_at = c_, (i, el)
            if hit[2] not in owner: seen_cap += 1
            elif centre[hit[2]] < 0.12: seen_root += 1
            if (aa > 135 and el > 0) or el > 55:
                clear.append((hit[0] - H.C).length - base[3])
    clear = np.array(clear) * 1000
    inward = inverted = 0
    for lk in locks:
        polys = [me.polygons[i] for i in range(*lk["faces"])]
        if lk["kind"] == "card":
            inward += sum(1 for p in polys if p.normal.dot(p.center - H.C) < 0)
        else:
            o0 = me.vertices[lk["verts"][0]].co
            vol = sum((me.vertices[p.vertices[0]].co - o0).dot(
                (me.vertices[p.vertices[k]].co - o0).cross(me.vertices[p.vertices[k + 1]].co - o0))
                for p in polys for k in range(1, len(p.vertices) - 1))
            inverted += vol < 0
    # lock and cap surfaces inside the head or ears, beyond the roots and the tucked cap edge
    skin = 0
    for v in me.vertices:
        q, qn, _i, dist = H.bvh.find_nearest(v.co)
        if (v.co - q).dot(qn) < 0 and dist > 0.0025:
            skin += 1
    co = np.array([v.co for v in me.vertices])
    stats = dict(tris=tris, locks=len(locks), first_hit_cap_pct=round(100 * seen_cap / seen, 1),
                 first_hit_root_pct=round(100 * seen_root / seen, 1),
                 card_normals_inward=inward, closed_locks_inverted=inverted,
                 cap_first_hit_pct_by_region={k: round(100 * a / max(1, b), 1) for k, (a, b) in regions.items()},
                 min_clearance_mm=round(min_clear * 1000, 2), min_clearance_az_el=min_at,
                 max_y=round(float(co[:, 1].max()), 4), crown_back_clearance_mm=[round(float(x), 1) for x in np.percentile(clear, (1, 5, 50, 95, 99))], degenerate_faces=degenerate, open_card_edges=open_edges,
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
        locks=[dict(id=lk["id"], layer=lk["layer"], points=[r(p) for p in lk["g"][0]],
                    kind=lk["kind"], normals=[r(n) for n in lk["g"][1]], half_width=r(lk["g"][2][:-1] + [0.0]),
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
            if block != o.data and block not in list(o.data.materials) and not block.name.startswith("hair_strand"):
                coll.remove(block)
    bpy.data.orphans_purge(do_recursive=True)
    o.data.materials[0].name = "AVM_Hair"
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "hair.blend"), compress=True)
    assert stats["tris"] <= BUDGET, "over budget: %d" % stats["tris"]


main()
