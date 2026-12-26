"""AV_Hair: scalp cap plus layered solid locks, fitted to whatever head is in the body file.

    avatar/scripts/blender.sh --python avatar/scripts/hair.py -- --body avatar/work/body/body.blend
Options: --out DIR (default avatar/work/hair) | --no-render

Hair is sculpted clumps (closed rounded tubes with lift, S-bend and forked points) traced through one flow
field from the part and crown, over a low dark under-layer. --clay renders a grey silhouette check.

The body file is only read. Outputs: hair.blend (AV_Hair only), hair_guides.json, renders/, sheet.png.
Convention: az 0 = front (-Y), +90 = character's left (+X). Mid part, curtain fringe to both sides.
"""
import argparse
import json
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector, noise
from mathutils.bvhtree import BVHTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COLOUR = "3B2A20"          # art direction: matte, warm dark brown, lighter tips
BUDGET = 12000
SEED = 7
PART_LAT = 0.0             # mid part
HAIRLINE = 0.0615          # centre hairline over eye height (measured: z 1.742)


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
        self.brow_bvh = BVHTree.FromPolygons(self.brow_co, [list(p.vertices) for p in br.data.polygons])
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
                            [ez + HAIRLINE, b + .044, b + .040, b + .022, b + .010, b - .006, et - .012, et - .014, et,
                             et + .003, et, ez - .016, ez - .036, ez - .048, ez - .055, ez - .058]))
        if sa > 0:                                  # his left temple sits a touch fuller
            z -= 0.004 * smooth(34, 52, aa) * smooth(self.burn_az + 4, self.burn_az - 8, aa)
        z += 0.0055 * smooth(122, 150, aa)
        return z + (0.0022 * math.sin(math.radians(az) * 29) + 0.0018 * math.sin(math.radians(az) * 47 + 1.3)) * smooth(150, 110, aa)


# ---------------------------------------------------------------- clump definitions
# Every clump is a closed rounded tube: centre line = direction from the head centre + height over the
# scalp. Top, sides and back are traced through one flow field; fringe, sideburns and nape are placed by
# their tips. Heights give each clump a buried root, a quick rise, a crest and a falling tip.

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


# one off-centre whorl behind the top: everything behind the curtains radiates from it
WHORL = (166, 68)


def flow(d):
    w = v_az(*WHORL)
    away = d * w.dot(d) - w
    away = away.normalized() if away.length > 1e-6 else Vector((0, 1, 0))
    back = (away + d.cross(away) * 0.22).normalized()
    cur = Vector((1.0 if d.x >= 0 else -1.0, -0.15, -0.75))      # curtains: each side falls away from the mid part
    cur -= d * cur.dot(d)
    f = smooth(0.15, 0.65, -d.y)
    v = back * (1 - f) + cur.normalized() * f
    v -= d * v.dot(d)
    return v.normalized()


def trace(H, root, length, turn, steps=12):
    """Directions along the flow from root; turn (degrees) deviates the clump, fading along its length."""
    d, out = root.normalized(), [root.normalized()]
    for i in range(steps):
        t = i / steps
        v = flow(d)
        a = math.radians(turn * (1 - 0.6 * t))
        v = v * math.cos(a) + d.cross(v) * math.sin(a)
        d = (d + v * (length / steps / H.radius(d))).normalized()
        if t > 0.3 and (H.C.z + d.z * H.radius(d)) < H.hairline(math.degrees(math.atan2(d.x, -d.y))) - 0.004:
            break
        out.append(d)
    return out


# Curtain fringe (reference cut: lift at the part, then sweep sideways along the forehead edge and temple).
# x is |x| on the face, dz is height over the brow top; ("az", degrees, dz) places a point round the temple.
# (root phi on the part or None = on the hairline, points, half width, lift, side height, tip height)
# One table per side, on purpose unequal: (root phi on the part or None = hairline, points, half width, lift,
# side height, tip height). Tips make one line falling from part to temple: inner ones 8-15 mm over the brow,
# middle ones at the brow, outer ones at upper-lid height outside the eye corner, then round to the ear.
# The r5 curtain guides (the sweep that was liked), five big shapes in front plus two top-and-back sweeps.
# Changed from r5: the first two turned inward (narrower opening), the next three longer, arcing to the ear.
# (root phi or None = hairline, points, half width, lift, side height, tip height)
CURTAIN = (
    (None, ((.007, .049), (.014, .043), (.021, .034), (.029, .024), (.035, .012), (.040, -.004)),
     .0125, .0225, .0095, .0040),
    (62, ((.006, .068), (.013, .060), (.025, .054), (.037, .044), (.046, .031), (.051, .015), (.055, -.007)),
     .0137, .0255, .0100, .0040),
    (78, ((.008, .081), (.022, .074), (.040, .065), (.055, .048), ("az", 46, .030), ("az", 55, .012), ("az", 64, -.019)),
     .0137, .0250, .0095, .0035),
    (90, ((.009, .092), (.022, .085), ("az", 30, .073), ("az", 49, .055), ("az", 60, .034), ("az", 67, .011), ("az", 72, -.005),
          ("az", 77, -.020)), .0137, .0260, .0090, .0035),
    (102, ((.010, .099), ("az", 26, .093), ("az", 44, .080), ("az", 58, .063), ("az", 68, .041), ("az", 76, .014), ("az", 84, -.014)),
     .0137, .0220, .0095, .0035),
    (114, (("az", 71, .089), ("az", 87, .069), ("az", 99, .045), ("az", 108, .015), ("az", 119, -.022)),
     .0137, .0180, .0085, .0035),
    (70, ((.015, .066), (.032, .059), (.043, .047), (.050, .034), (.057, .022), (.064, .009)),
     .0080, .0180, .0085, .0035),
)


def lock_list(H):
    L = []
    brow, ez = H.brow, H.eye_z
    W = v_az(*WHORL)

    def F(x, z):
        return H.front(x, z)

    def el_for(az, z):
        lo, hi = -65.0, 70.0
        for _ in range(20):
            m = (lo + hi) / 2
            if H.at(v_az(az, m), 0.008).z < z: lo = m
            else: hi = m
        return hi

    def add(layer, dirs, hs, w, sides=6, rings=8, bend=0.0, thick=0.36, t0=None):
        n = len(L)
        if sides == 6:
            w = min(w, 0.0137)
        L.append(dict(id="%s_%03d" % (layer, n), layer=layer, kind="free", dirs=dirs, hs=hs, w=w, sides=sides,
                      rings=rings, bend=bend, thick=thick, seed=n, t0=t0))
        return L[-1]

    def fork(lk, side, frac=0.55, w=0.45, rings=4):
        """A thin second point splitting off a clump near its end."""
        dirs, hs = lk["dirs"], lk["hs"]
        k = int(len(dirs) * frac)
        sub, shs = [], []
        for q in range(k, len(dirs)):
            t = (q - k) / max(1, len(dirs) - 1 - k)
            tan = dirs[min(q + 1, len(dirs) - 1)] - dirs[max(q - 1, 0)]
            lat = tan.cross(dirs[q]).normalized()
            sub.append((dirs[q] + lat * side * lk["w"] * (0.35 + 1.0 * t) / H.radius(dirs[q])).normalized())
            shs.append(hs[q] - 0.0015 * (1 - t))
        if len(sub) >= 3:
            add("fork", sub, shs, lk["w"] * w, sides=4, rings=rings)

    def curve(ctrl, n):
        return [v.normalized() for v in catmull(ctrl, n)]

    def ramp(n, ts, hs):
        return [float(x) for x in np.interp(np.linspace(0, 1, n), ts, hs)]

    # ---- curtains
    def point(s, q):
        if q[0] == "az":
            return v_az(s * q[1], el_for(s * q[1], brow + q[2]))
        return F(s * q[0], brow + q[1])

    swept = {}
    for s in (1, -1):
        swept[s] = []
        for i, (phi, pts, w, lift, side, th) in enumerate(CURTAIN):
            if s > 0:                                   # his left: a little fuller and longer
                w, lift, side = w * 1.10, lift * .88, side * 1.12
                pts = pts[:-1] + ((pts[-1][:-1] + (pts[-1][-1] - .002,)),)
            else:
                w, lift = w * 1.0, lift * .80
                pts = tuple((q[0] * (1.0 + .04 * jit(i, j, 5)),) + q[1:] if q[0] != "az" else q
                            for j, q in enumerate(pts))
            if phi is None:
                root = F(s * .0015, ez + HAIRLINE + .001)
            else:                                       # each side roots on its own side: no braid
                root = v_top(s * (.9 + .6 * jit(i, s + 4)), phi + 2 * jit(i, s + 9))
            dirs = curve([root] + [point(s, q) for q in pts], 16)
            for _ in range(5):
                dirs = [dirs[0]] + [(dirs[k - 1] * .25 + dirs[k] * .5 + dirs[k + 1] * .25).normalized()
                                    for k in range(1, len(dirs) - 1)] + [dirs[-1]]
            swept[s].append(dirs)
            lk = add("fringe", dirs, ramp(16, [0, .18, .40, .64, .83, 1],
                                          [.0012 if phi is None else .0050, lift * .72, lift, side, side * .75, th]),
                     w, rings=11, bend=0.0, thick=0.28, t0=0.40)
            lk["inner"] = i == 0

    # ---- the sides: clumps halfway between neighbouring swept locks, so they share one flow and cannot cross
    for s, dirs_ in swept.items():
        # infill between neighbours, riding a little under them, so no skin, trench or gap shows
        lifts = [t[3] for t in CURTAIN]
        for i, (a, b) in enumerate(zip(dirs_[:5], dirs_[1:5])):
            mid = [(p + q).normalized() for p, q in zip(a, b)]
            cut = mid[:13 if i >= 2 else 10 - (i % 2)]
            h = .84 * (lifts[i] + lifts[i + 1]) / 2
            add("side", cut, ramp(len(cut), [0, .2, .55, 1], [.0040, h, h * .7, .0035]),
                .0137, rings=8, thick=0.22, t0=0.45)
        behind = curve([v_az(s * a, el_for(a, ez + dz)) for a, dz in ((96, .091), (112, .070), (124, .042),
                                                                      (132, .010), (139, -.028))], 16)
        add("side", behind, ramp(16, [0, .2, .6, 1], [.0030, .0120, .0095, .0030]), .0137, rings=10, thick=0.22, t0=0.45)
        chain = dirs_[4:6] + [behind]
        hs = lifts[4:6] + [.0140]
        for i, (a, b) in enumerate(zip(chain, chain[1:])):
            for f, t_from, t_to, k in ((.50, .04, 1.0, .90), (.22, .40, .93, .85), (.76, .30, .88, .85)):
                mid = [(p * (1 - f) + q * f).normalized() for p, q in zip(a, b)]
                cut = mid[int(t_from * 15):int(round(t_to * 15)) + 1]
                h = k * (hs[i] + hs[i + 1]) / 2
                add("side", cut, ramp(len(cut), [0, .2, .55, 1], [.0030, h, h * .75, .0030]),
                    .0137 if f == .5 else .0095, rings=8, thick=0.22, t0=0.45)

    # behind the last curtain root: locks leaving the part backwards and outwards, down to the whorl
    for s in (1, -1):
        for i, (lat0, phi0, path, w, h) in enumerate((
                (5.0, 106, ((92, .074), (106, .045), (115, .016), (119, -.008)), .0137, .0105),
                (7.0, 120, ((117, .076), (127, .050), (132, .018), (133, -.024)), .0125, .0095))):
            pts = [v_top(s * lat0, phi0 + 3 * s)]
            pts += [v_az(s * (a + 2 * jit(i, s + 70)), el_for(a, ez + dz)) for a, dz in path]
            add("side", curve(pts, 16), ramp(16, [0, .2, .6, 1], [.0012, h, h * .85, .0032]), w,
                rings=10, thick=0.22, t0=0.5)

    # ---- whorl clumps
    def radial(layer, i, az, z, start, w, hc, th, rings=8, swirl=0.16, t0=None):
        end = v_az(az, el_for(az, ez + z))
        q = W.rotation_difference(end)
        ax, ang = q.axis, q.angle
        def on(t, sw):
            return (Matrix.Rotation(sw, 3, W) @ (Matrix.Rotation(ang * t, 3, ax) @ W)).normalized()
        t_root = max(start, 0.03)
        pts = [on(t_root, swirl * t_root * (1 - t_root)), on((t_root + 1) / 2, swirl * 1.1), on(1.0, swirl * 0.35)]
        return add(layer, curve(pts, 13), ramp(13, [0, .18, .40, .72, 1], [.002, hc * .85, hc, hc * .75, th]), w,
                   rings=rings, bend=0.3 * jit(i, 61), thick=0.3, t0=t0)

    # crown: uneven gaps, widths and root distances, so it reads as a whorl and not as petals
    # (end az, end height over eye_z, start, half width, crest)
    for i, (a, z, start, w, hc) in enumerate((
            (133, .038, .03, .0105, .014), (150, .016, .14, .0137, .016), (171, .022, .02, .0095, .013),
            (191, -.004, .05, .0125, .015), (207, .018, .15, .0085, .013), (229, .036, .04, .0120, .014))):
        lk = radial("crown", i, a, z, start * (0.25 if i % 3 == 0 else 1.0), w, hc * (1.12, 0.86, 1.0)[i % 3], .003,
                    rings=9, swirl=0.40, t0=0.48)
        if i == 4:
            fork(lk, 1, frac=0.62)
    # long clumps from the upper occiput to the neck: these make the soft broken edge themselves
    # (end az, end height over eye_z, start, half width)
    for i, (a, z, start, w) in enumerate((
            (128, -.030, .24, .0137), (139, -.035, .08, .0105), (150, -.034, .34, .0130), (161, -.040, .16, .0137),
            (173, -.032, .28, .0115), (185, -.042, .10, .0137), (196, -.034, .36, .0125), (208, -.037, .20, .0137),
            (220, -.030, .30, .0105), (232, -.044, .12, .0137))):
        lk = radial("back", i, a + 3 * jit(i, 55), z + .004 * jit(i, 59), start, w * 1.06,
                    .0105 + .0045 * (i % 3 == 0) + .002 * (i % 3 == 1), .0022, rings=10,
                    swirl=0.14 + .08 * jit(i, 57), t0=0.34)
        if i % 4 == 1:
            fork(lk, (1, -1)[i % 8 == 1], frac=0.62, w=0.4)
    for i, (a, z, start, w) in enumerate(((111, -.012, .22, .0137), (123, -.030, .16, .0125), (237, -.026, .20, .0137),
                                          (249, -.008, .24, .0125))):
        radial("back", i + 50, a, z, start, w, .0135 + .001 * (i % 2), .0030, rings=10, swirl=0.16, t0=0.42)
    # two more a side from the whorl over the upper rear, where the under-layer showed as ragged ends and slits
    for i, (a, z, w) in enumerate(((101, .034, .0137), (123, .014, .0137), (237, .016, .0137), (259, .036, .0137))):
        radial("back", i + 60, a, z, .10, w, .0150, .0035, rings=10, swirl=0.22, t0=0.55)
    # a few shorter ones laid over them at irregular places
    for i, (a, z, start, w) in enumerate(((137, -.012, .30, .0095), (167, -.022, .42, .0110), (203, -.006, .26, .0090),
                                          (222, -.018, .46, .0100))):
        radial("back", i + 30, a, z, start, w, .0150, .009, rings=8, swirl=0.20, t0=0.45)

    # ---- nape taper: the hem is longest just off centre and rises toward the sides; locks bunch in clusters
    def hem(a):
        return -.062 + .019 * smooth(6, 46, abs(a - 186))
    for row, (angles, top, raise_, w) in enumerate((
            ((133, 141, 156, 163, 169, 184, 193, 198, 213, 224), .000, .016, .0080),
            ((138, 148, 154, 172, 179, 188, 205, 210, 221), -.016, .007, .0064),
            ((144, 160, 176, 182, 196, 201, 217), -.028, -.001, .0048))):
        for i, a in enumerate(angles):
            z1 = hem(a) + raise_ + .006 * jit(i, 33 + row)
            a1 = a + 11 * jit(i, 35 + row) + .06 * (180 - a)
            ctrl = [v_az(a, el_for(a, ez + top)), v_az((a + a1) / 2, el_for(a, ez + (top + z1) / 2)),
                    v_az(a1, el_for(a1, ez + z1))]
            add("nape", curve(ctrl, 8), [.0030, .0046, .0040, .0032, .0026, .0020, .0014, .0010], w * (1 + .4 * jit(i, 61)),
                sides=4, rings=5, thick=0.2, t0=0.3 + .2 * (i % 3))

    # ---- under-layer: low broad clumps along the same flow, kept away from every edge
    golden = math.pi * (3 - math.sqrt(5))
    under = []
    for i in range(130):
        z = 1 - 1.6 * (i + 0.5) / 130
        r = math.sqrt(1 - z * z)
        d = Vector((r * math.cos(golden * i + 1.9), r * math.sin(golden * i + 1.9), z))
        az = math.degrees(math.atan2(d.x, -d.y))
        el = math.degrees(math.asin(d.z))
        aa = abs(az)
        if aa < 128 or el < 8 or el > 58:
            continue
        if any(d.angle(o) < 0.33 for o in under):
            continue
        under.append(d)
        back = (d - flow(d) * (0.022 / H.radius(d))).normalized()
        dirs = trace(H, back, 0.080, 0, steps=14)
        if len(dirs) < 4:
            continue
        crown = smooth(35, 65, el)
        add("under", dirs, ramp(len(dirs), [0, .2, .5, 1], [.002, .0065 + .006 * crown, .0075 + .006 * crown,
                                                            .004 + .002 * crown]),
            0.0150, sides=4, rings=6, thick=0.24)

    # ---- accents: thin locks riding on the big shapes, calm around the whorl
    acc = []
    for i in range(400):
        d = v_az(360 * ((i * 0.618034) % 1), 8 + 70 * ((i * 0.414214) % 1))
        az = math.degrees(math.atan2(d.x, -d.y))
        el = math.degrees(math.asin(d.z))
        if H.C.z + d.z * H.radius(d) < H.hairline(az) + 0.025 or abs(az) < 128 or d.angle(W) < 0.45:
            continue
        if any(d.angle(o) < 0.45 for o in acc) or len(acc) >= 16:
            continue
        acc.append(d)
        dirs = trace(H, d, 0.040 + 0.018 * abs(jit(i, 91)), 12 * jit(i, 92), steps=10)
        if len(dirs) < 4:
            continue
        hc = 0.0085 + 0.0080 * smooth(30, 70, el)
        add("accent", dirs, ramp(len(dirs), [0, .3, .65, 1], [hc * .5, hc, hc * .85, hc * .55]),
            0.0033 + 0.0006 * jit(i, 93), sides=4, rings=5, thick=0.4, bend=0.5 * jit(i, 94))

    # ---- two fine loose strands across the forehead
    for pts, w in (
            (((.001, .048), (-.007, .030), (-.011, .013), (-.010, -.001)), .0016),):
        add("stray", curve([F(.001, ez + HAIRLINE + .001)] + [F(x, brow + z) for x, z in pts], 10),
            [.002, .009, .011, .010, .008, .007, .006, .005, .0045, .004], w, sides=4, rings=9, thick=0.65, t0=0.55)

    # ---- sideburns and the hair tucked over each ear
    zmid = (H.ear_top + H.ear_bot) / 2
    for s in (1, -1):
        k = H.burn_az
        for da, z, w in ((0, zmid + .006, .0058), (-9, zmid + .018, .0066)):
            ctrl = [v_az(s * (k - 6 + da), 34), v_az(s * (k - 1 + da / 2), el_for(s * (k - 1), ez + .016)),
                    v_az(s * (k + da / 2), el_for(s * k, z))]
            add("burn", curve(ctrl, 8), [0.002, .005, .0065, .006, .0052, .0045, .0035, .0025], w, rings=6, thick=0.3)
        for a0, a1, z1 in ():
            e1 = el_for(s * a1, z1)
            ctrl = [v_az(s * a0, 40), v_az(s * (a0 + a1) / 2, (40 + e1) / 2 + 5), v_az(s * a1, e1)]
            add("side", curve(ctrl, 10), ramp(10, [0, .2, .5, 1], [.002, .0075, .0075, .003]), .0085, rings=7)
    return L


def fill_gaps(H, locks, spare):
    """Lay a flat flow-aligned lock over every patch where the under-layer would still be seen."""
    rays = []
    for i in range(0, 360, 3):
        for el in range(-45, 89, 3):
            d = v_az(i, el)
            hit = H.bvh.ray_cast(H.C, d, 0.4)
            aa = abs((i + 180) % 360 - 180)
            if el < 12 or el > 58 or abs((i + 180) % 360 - 180) < 128:
                continue
            if hit[0] is not None and hit[0].z > H.hairline(i) + 0.016:
                rays.append(d)
    for _pass in range(3):
        V, F = [], []
        for lk in locks:
            make_lock(H, lk, V, F, [], [], [])
        bvh = BVHTree.FromPolygons(V, F)
        gaps = []
        for d in rays:
            h = bvh.ray_cast(H.C + d * 0.3, -d, 0.3)
            if h[0] is None or (h[0] - H.C).length < H.radius(d) + cap_height(H, d) + 0.0003:
                gaps.append(d)
        picked = []
        for d in gaps:
            if spare < 30:
                break
            if any(d.angle(o) < 0.19 for o in picked):
                continue
            picked.append(d)
            back = (d - flow(d) * (0.022 / H.radius(d))).normalized()
            dirs = trace(H, back, 0.050, 0, steps=8)
            if len(dirs) < 4:
                dirs = [(d - flow(d) * (k / H.radius(d))).normalized() for k in (0.024, 0.012, 0.0, -0.006)]
            top = cap_height(H, d) + 0.0020
            n = len(locks)
            locks.append(dict(id="fill_%03d" % n, layer="under", kind="free", sides=4, rings=4, seed=n, bend=0.0,
                              thick=0.18, w=0.0165, dirs=dirs,
                              hs=[float(x) for x in np.interp(np.linspace(0, 1, len(dirs)), [0, .25, .75, 1],
                                                              [0.002, top, top, top - 0.0015])]))
            spare -= 30
        print("FILL pass", _pass, "gaps", len(gaps), "added", len(picked))
    return spare


# ---------------------------------------------------------------- geometry

SECTION = {6: [(0, -0.8), (-1.0, -0.15), (-0.55, 0.9), (0.04, 0.55), (0.55, 1.0), (1.0, -0.15)],
           4: [(0, -1.0), (-1, 0), (0, 1.0), (1, 0)]}
TONE_J = {6: (0.80, 0.88, 1.16, 0.84, 1.16, 0.88), 4: (0.82, 0.96, 1.14, 0.96)}


def height_limit(H, d):
    """Close sides, low scissor taper at the nape, free lift only on top."""
    az = math.degrees(math.atan2(d.x, -d.y))
    el = math.degrees(math.asin(max(-1.0, min(1.0, d.z))))
    aa = abs(az)
    z = H.C.z + d.z * H.radius(d)
    side = smooth(38, 68, aa)                               # 0 over the forehead, 1 from the temple back
    back = smooth(120, 155, aa)
    low = 0.0050 + 0.0035 * back                            # at ear height
    high = 0.030 - 0.008 * back
    lim = low + (high - low) * smooth(12, 50, el)
    lim = lim * side + 0.030 * (1 - side)
    nape = smooth(H.eye_z - 0.012, H.eye_z - 0.050, z) * back
    return lim * (1 - nape) + 0.0030 * nape


def guide(H, lk):
    """Centre line, outward normals, half widths and half thicknesses of one clump."""
    n = lk["rings"] + 1
    path = catmull([np.array((*d, h * 10)) for d, h in zip(lk["dirs"], lk["hs"])], 40)
    # resample evenly by parameter
    path = [path[int(round(i * 39 / (n - 1)))] for i in range(n)]
    pts, nrm, wid, thk = [], [], [], []
    for i, c in enumerate(path):
        t = i / (n - 1)
        d = Vector(c[:3].tolist()).normalized()
        r0 = {"under": 0.18, "fringe": 0.45, "back": 0.30, "crown": 0.35, "nape": 0.85}.get(lk["layer"], 0.50)
        w = lk["w"] * (r0 + (1 - r0) * smooth(0, 0.34, t))
        t0 = lk.get("t0") or {"crown": 0.45, "back": 0.4, "side": 0.4, "under": 0.34}.get(lk["layer"], 0.42)
        if t > t0:
            w *= max(0.0, 1 - ((t - t0) / (1 - t0)) ** {"fringe": 1.15, "back": 1.25, "nape": 1.7, "crown": 1.6}.get(lk["layer"], 1.35))
        th = max(0.0004, w * lk["thick"])
        p = H.at(d, min(float(c[3]) / 10, height_limit(H, d)))
        pts.append(p); nrm.append(d); wid.append(w); thk.append(th)
    # S-bend across the scalp
    out = []
    for i, p in enumerate(pts):
        t = i / (n - 1)
        tan = pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]
        lat = tan.cross(nrm[i]).normalized()
        q = p + lat * lk["bend"] * lk["w"] * math.sin(2 * math.pi * t)
        need = thk[i] + 0.0007
        if t > 0.15:                                         # keep clear of skin and ears
            for _ in range(3):
                s, sn, _i, dist = H.bvh.find_nearest(q)
                signed = dist if (q - s).dot(sn) >= 0 else -dist
                if signed >= need:
                    break
                q = q + (sn * 0.5 + nrm[i] * 0.5).normalized() * (need - signed)
        out.append(q)
    for i in range(2, n - 1):
        out[i] = out[i] * 0.6 + (out[i - 1] + out[i + 1]) * 0.2
    for i, q in enumerate(out):
        if q.y < H.C.y - 0.06 and H.eye_z - 0.01 < q.z < H.brow + 0.030:
            need = thk[i] + 0.0022 + 0.004 * smooth(H.brow + 0.030, H.brow, q.z)
            for _ in range(3):                      # scale along the ray from C, so x and z stay where asked
                hits = [t.ray_cast(Vector((q.x, -0.5, q.z)), Vector((0, 1, 0)))[0] for t in (H.bvh, H.brow_bvh)]
                front = min((h.y for h in hits if h is not None), default=None)
                if front is None or q.y <= front - need + 1e-4:
                    break
                q = H.C + (q - H.C) * ((H.C.y - (front - need)) / (H.C.y - q.y))
                out[i] = q
    return out, [(p - H.C).normalized() for p in out], wid, thk


def make_lock(H, lk, V, F, UV, ST, TONE):
    pts, nrm, wid, thk = guide(H, lk)
    lk["g"] = (pts, nrm, wid, thk)
    sec = SECTION[lk["sides"]]
    m, n = len(sec), len(pts)
    arc = [0.0]
    for i in range(1, n):
        arc.append(arc[-1] + (pts[i] - pts[i - 1]).length)
    across = [0.0]
    for j in range(m):
        a, b = Vector(sec[j]), Vector(sec[(j + 1) % m])
        across.append(across[-1] + Vector(((b - a).x * lk["w"], (b - a).y * lk["w"] * lk["thick"])).length)
    base_tone = 1.0 + 0.14 * jit(lk["seed"], 41)
    roll = math.radians(16 * jit(lk["seed"], 21))
    base = len(V)
    for i in range(n - 1):
        t = i / (n - 1)
        tan = (pts[i + 1] - pts[max(i - 1, 0)]).normalized()
        side = tan.cross(nrm[i]).normalized()
        up = side.cross(tan).normalized()
        r = roll * t
        s_, u_ = side * math.cos(r) + up * math.sin(r), up * math.cos(r) - side * math.sin(r)
        for j, (x, y) in enumerate(sec):
            V.append(pts[i] + s_ * x * wid[i] + u_ * y * thk[i])
            TONE.append(base_tone * (0.72 + 1.55 * smooth(0.08, 0.95, t)) * TONE_J[m][j])
    V.append(pts[-1])
    TONE.append(base_tone * 2.4)
    tip = len(V) - 1
    ou, ov = abs(jit(lk["seed"], 31)), abs(jit(lk["seed"], 32))
    st = lambda u, v: (u / 0.06 + ou, v / 0.022 + ov)
    half = lambda i, j: sec[j % m][0] * wid[i]
    for i in range(n - 2):
        for j in range(m):
            a, b = base + i * m + j, base + i * m + (j + 1) % m
            F.append([a, b, b + m, a + m])
            UV.append([(arc[i], across[j]), (arc[i], across[j + 1]), (arc[i + 1], across[j + 1]), (arc[i + 1], across[j])])
            ST.append([st(arc[i], half(i, j)), st(arc[i], half(i, j + 1)), st(arc[i + 1], half(i + 1, j + 1)),
                       st(arc[i + 1], half(i + 1, j))])
    for j in range(m):
        a, b = base + (n - 2) * m + j, base + (n - 2) * m + (j + 1) % m
        F.append([a, b, tip])
        UV.append([(arc[n - 2], across[j]), (arc[n - 2], across[j + 1]), (arc[-1], (across[j] + across[j + 1]) / 2)])
        ST.append([st(arc[n - 2], half(n - 2, j)), st(arc[n - 2], half(n - 2, j + 1)), st(arc[-1], 0.0)])
    W = across[-1]
    R = W / 6.0
    F.append([base + j for j in range(m)][::-1])
    q = [(-R * 1.2 + R * math.cos(2 * math.pi * j / m), W / 2 + R * math.sin(2 * math.pi * j / m))
         for j in range(m)][::-1]
    UV.append(q)
    ST.append([st(*c) for c in q])
    lk["box"] = (-R * 2.2, arc[-1], 0.0, max(W, 2 * R))


def cap_height(H, d):
    z = H.C.z + d.z * H.radius(d)
    az = math.degrees(math.atan2(d.x, -d.y))
    edge = smooth(0.0, 0.022, z - H.hairline(az))
    h = 0.0042
    hit = H.bvh.ray_cast(H.C, d, 0.4)
    if hit[0] is not None:
        h = max(h, hit[3] - H.radius(d) + 0.0046)
    return 0.0006 + (h - 0.0006) * edge


def make_cap(H, V, F, UV, ST, TONE):
    """Dark under-layer: hairline edge tucked into the skin, kept low under the clumps."""
    NA = 40
    ts = [0.0, 0.0, 0.07, 0.15, 0.25, 0.36, 0.48, 0.61, 0.74, 0.87]
    NE = len(ts)
    base = len(V)
    for i in range(NA):
        az = 360.0 * i / NA
        aa = abs((az + 180) % 360 - 180)
        z = H.hairline(az) + 0.005 * smooth(75, 40, aa) + 0.008 * smooth(30, 45, aa) * smooth(85, 65, aa) + 0.016 * math.exp(-((aa - 128) / 24.0) ** 2) \
            + (0.022 + (0.004 if i % 2 else -0.003) + 0.003 * jit(i, 77)) * smooth(112, 148, aa)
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
    vv = [0.0, 0.05, 0.12, 0.20, 0.30, 0.41, 0.53, 0.65, 0.77, 0.89]
    for i in range(NA):
        i2 = (i + 1) % NA
        u0, u1 = i / NA, (i + 1) / NA
        for j in range(NE - 1):
            F.append([base + i * NE + j, base + i2 * NE + j, base + i2 * NE + j + 1, base + i * NE + j + 1])
            UV.append([(u0, vv[j]), (u1, vv[j]), (u1, vv[j + 1]), (u0, vv[j + 1])])
            ST.append([(vv[j] * 2, u0 * 22), (vv[j] * 2, u1 * 22), (vv[j + 1] * 2, u1 * 22), (vv[j + 1] * 2, u0 * 22)])
        F.append([base + i * NE + NE - 1, base + i2 * NE + NE - 1, pole])
        UV.append([(u0, vv[-1]), (u1, vv[-1]), ((u0 + u1) / 2, 1.0)])
        ST.append([(vv[-1] * 2, u0 * 22), (vv[-1] * 2, u1 * 22), (2.0, (u0 + u1) * 11)])
    TONE.extend([1.0] * (len(V) - base))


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
    for name, rgb in (("hair_strand_col", np.dstack([0.93 + 0.07 * h] * 3)), ("hair_strand_nrm", nrm * 0.5 + 0.5)):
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
    b.inputs["Roughness"].default_value = 0.57
    b.inputs["Specular IOR Level"].default_value = 0.24
    col, nrm = strand_images()
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "strand"
    tc, tn = nt.nodes.new("ShaderNodeTexImage"), nt.nodes.new("ShaderNodeTexImage")
    tc.image, tn.image = col, nrm
    nt.links.new(uv.outputs["UV"], tc.inputs["Vector"])
    nt.links.new(uv.outputs["UV"], tn.inputs["Vector"])
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.uv_map = "strand"
    nm.inputs["Strength"].default_value = 0.22
    nt.links.new(tn.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    att = nt.nodes.new("ShaderNodeAttribute")
    att.attribute_name = "hair_tone"
    mul = nt.nodes.new("ShaderNodeVectorMath")
    mul.operation = "MULTIPLY"
    mul.inputs[0].default_value = [c / 0.93 for c in srgb(COLOUR)[:3]]
    nt.links.new(att.outputs["Color"], mul.inputs[1])
    mul2 = nt.nodes.new("ShaderNodeVectorMath")
    mul2.operation = "MULTIPLY"
    nt.links.new(mul.outputs["Vector"], mul2.inputs[0])
    nt.links.new(tc.outputs["Color"], mul2.inputs[1])
    nt.links.new(mul2.outputs["Vector"], b.inputs["Base Color"])
    m.diffuse_color = srgb(COLOUR)
    return m


def clay(o):
    m = bpy.data.materials.new("clay")
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (0.32, 0.32, 0.32, 1)
    b.inputs["Roughness"].default_value = 0.65
    o.data.materials[0] = m


def build(H):
    locks = lock_list(H)
    V, F, cap_uv, ST, TONE = [], [], [], [], []
    make_cap(H, V, F, cap_uv, ST, TONE)
    ncap = len(F)
    used = sum(len(f) - 2 for f in F) + sum((lk["rings"] - 1) * lk["sides"] * 2 + lk["sides"] * 2 - 2 for lk in locks)
    fill_gaps(H, locks, BUDGET - 20 - used)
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


def face_checks(H, hbvh, locks, solid):
    """Seen from the front: eyes clear, where the part is, how long the curtains are."""
    skin = lambda x, z: H.bvh.ray_cast(Vector((x, -0.5, z)), Vector((0, 1, 0)))
    def covered(x, z, tree=None):
        a, b = (tree or hbvh).ray_cast(Vector((x, -0.5, z)), Vector((0, 1, 0))), skin(x, z)
        return a[0] is not None and (b[0] is None or a[3] < b[3])
    eyes = {}
    for name, s in (("left", 1), ("right", -1)):
        pts = [(s * x, z) for x in np.arange(.014, .0505, .0015) for z in np.arange(H.eye_z - .010, H.eye_z + .0085, .0015)]
        eyes[name] = round(100 * sum(covered(*p) for p in pts) / len(pts), 1)
    part = []
    for dz in (.000, .008, .016, .024, .032):
        z = H.brow + dz
        xs = [x for x in np.arange(-.07, .07001, .001) if not covered(x, z, solid)]
        runs = []
        for x in xs:
            if runs and x - runs[-1][-1] < .0015: runs[-1].append(x)
            else: runs.append([x])
        r = next((r for r in runs if r[0] - .0015 < 0 < r[-1] + .0015), max(runs, key=len) if runs else [])
        part.append([round(dz * 1000), round(1000 * float(np.mean(r))) if r else None, len(r)])
    lens, tips = {"inner": [], "outer": []}, {"left": [], "right": []}
    top = H.hairline(0)
    for lk in locks:
        if lk["layer"] != "fringe":
            continue
        p = lk["g"][0]
        lens["inner" if lk["inner"] else "outer"].append(1000 * sum((p[i] - p[i - 1]).length for i in range(1, len(p)) if p[i].z < top))
        tips["left" if p[-1].x > 0 else "right"].append(round((p[-1].z - (H.eye_z + .008)) * 1000))
    br = [v for v in H.brow_co]
    poke = sum(1 for lk in locks if lk["layer"] in ("fringe", "stray", "fork") for p in lk["g"][0]
               if min((p - q).length for q in br) < 0.002)
    hem_z = [lk['g'][0][-1].z for lk in locks if lk['layer'] == 'nape']
    gaps = {}
    for dz in (.008, .016):
        xs = [x for x in np.arange(-.06, .06001, .001) if not covered(x, H.brow + dz, solid)]
        runs = []
        for x in xs:
            if runs and x - runs[-1][-1] < .0015: runs[-1].append(x)
            else: runs.append([x])
        gaps[round(dz * 1000)] = [(round(1000 * float(r[0])), round(1000 * float(r[-1]))) for r in runs]
    lean = {"left": [], "right": []}                  # front-view angle from vertical at mid-length
    for lk in locks:
        if lk["layer"] == "fringe":
            p = lk["g"][0]
            arc = np.cumsum([0] + [(p[k] - p[k - 1]).length for k in range(1, len(p))])
            m = min(len(p) - 3, max(2, int(np.searchsorted(arc, arc[-1] / 2))))
            t = p[m + 2] - p[m - 2]
            lean["left" if p[-1].x > 0 else "right"].append(round(math.degrees(math.atan2(abs(t.x), abs(t.z)))))
    return dict(fringe_mid_angle_from_vertical_deg=lean, eye_covered_pct=eyes, nape_tip_z_low_high=[round(min(hem_z), 4), round(max(hem_z), 4)], bare_runs_x_mm=gaps, part_bare_dz_x_width_mm=part,
                fringe_tips_absx_mm_z_m={side: [(round(abs(lk['g'][0][-1].x) * 1000), round(lk['g'][0][-1].z, 4)) for lk in locks
                                            if lk['layer'] == 'fringe' and (lk['g'][0][-1].x > 0) == (side == 'left')]
                                     for side in ('left', 'right')},
                fringe_visible_len_mm={k: [round(min(v)), round(max(v))] for k, v in lens.items()},
                tip_above_upper_lid_mm=tips, fringe_points_in_brow=poke)


def check(H, o, locks, uvs):
    me = o.data
    me.calc_loop_triangles()
    tris = len(me.loop_triangles)
    degenerate = sum(1 for p in me.polygons if p.area < 1e-10)
    bm = bmesh.new()
    bm.from_mesh(me)
    open_edges = sum(1 for e in bm.edges if not e.is_manifold)
    bm.free()
    hbvh = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [list(p.vertices) for p in me.polygons])
    owner = {fi: lk for lk in locks for fi in range(*lk["faces"])}
    # scalp: nothing bare, and the first thing seen from outside is a clump, not the cap
    bare = total = 0
    regions = {k: [0, 0] for k in ("front", "top", "sides", "back", "ears")}
    over_skull = {k: [] for k in regions}
    for i in range(0, 360, 3):
        for el in range(-30, 90, 2):
            d = v_az(i, el)
            aa = abs((i + 180) % 360 - 180)
            base = H.bvh.ray_cast(H.C, d, 0.4)
            if base[0] is None or base[0].z < H.hairline(i) + (0.022 if aa > 115 else 0.012):
                continue
            total += 1
            if hbvh.ray_cast(base[0] - d * 0.0005, d, 0.09)[0] is None:
                bare += 1
                continue
            hit = hbvh.ray_cast(H.C + d * 0.3, -d, 0.3)
            reg = "top" if el > 55 else "ears" if 60 < aa <= 130 and el < 20 else "front" if aa < 60 else "back" if aa > 130 else "sides"
            regions[reg][1] += 1
            regions[reg][0] += hit[2] not in owner
            over_skull[reg].append(((hit[0] - H.C).length - base[3]) * 1000)
    over, used = uv_overlap(uvs)
    loose = {fi for lk in locks if lk["layer"] == "stray" for fi in range(*lk["faces"])}
    solid = BVHTree.FromPolygons([v.co.copy() for v in me.vertices],
                                 [list(p.vertices) for p in me.polygons if p.index not in loose])
    inverted = skin = 0
    for lk in locks:
        o0 = me.vertices[lk["verts"][0]].co
        vol = sum((me.vertices[p.vertices[0]].co - o0).dot(
            (me.vertices[p.vertices[k]].co - o0).cross(me.vertices[p.vertices[k + 1]].co - o0))
            for p in (me.polygons[i] for i in range(*lk["faces"])) for k in range(1, len(p.vertices) - 1))
        inverted += vol < 0
    for v in me.vertices:
        q, qn, _i, dist = H.bvh.find_nearest(v.co)
        if (v.co - q).dot(qn) < 0 and dist > 0.0025:
            skin += 1
    mains = [lk for lk in locks if lk["sides"] == 6]
    skinned = [2000 * max(lk["g"][2]) for lk in locks if lk["layer"] == "accent"]
    print("LAYERS", {k: sum(1 for lk in locks if lk["layer"] == k) for k in {lk["layer"] for lk in locks}})
    widths = np.array([2000 * lk["g"][2][int(round(0.5 * (len(lk["g"][2]) - 1)))] for lk in mains])
    tips = {}
    for lk in locks:
        if lk["layer"] == "fringe":
            p = lk["g"][0][-1]
            tips[lk["id"]] = (round(p.x * 1000), round((p.z - H.brow_at(p.x)) * 1000, 1))
    co = np.array([v.co for v in me.vertices])
    stats = dict(tris=tris, locks=len(locks), main_clumps=len(mains), accents=len(skinned), accent_width_mm=[round(min(skinned), 1), round(max(skinned), 1)],
                 main_mid_width_mm_p10_p50_p90=[round(float(x), 1) for x in np.percentile(widths, (10, 50, 90))],
                 height_over_skull_mm_p50_p95={k: [round(float(np.percentile(v, 50)), 1),
                                                   round(float(np.percentile(v, 95)), 1)] for k, v in over_skull.items()},
                 cap_first_hit_pct={k: round(100 * a / max(1, b), 1) for k, (a, b) in regions.items()},
                 fringe_tip_xmm_above_brow_mm=sorted(tips.values()),
                 scalp_bare_rays="%d/%d" % (bare, total), degenerate_faces=degenerate, open_cap_edges=open_edges,
                 closed_clumps_inverted=inverted, verts_deeper_than_2_5mm=skin, uv_overlap_texels=over,
                 uv_used=round(used, 3), width_mm=round(float(co[:, 0].max() - co[:, 0].min()) * 1000, 1),
                 top_z=round(float(co[:, 2].max()), 4), skull_top_z=round(H.top, 4), brow_top_z=round(H.brow, 4),
                 lowest_z=round(float(co[:, 2].min()), 4))
    stats.update(face_checks(H, hbvh, locks, solid))
    print("STATS", json.dumps(stats))
    return stats


def save_guides(path, locks, H):
    r = lambda v: [round(float(x), 5) for x in v]
    data = dict(
        head=dict(centre=r(H.C), eye_z=round(H.eye_z, 5), brow_z=round(H.brow, 5), ear_top_z=round(H.ear_top, 5)),
        note="metres, world space; half_width/half_thick per point; last point is the tip",
        locks=[dict(id=lk["id"], layer=lk["layer"], sides=lk["sides"], points=[r(p) for p in lk["g"][0]],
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
    for name, energy, angle in (("key", 2.9, 25), ("fill", 0.8, 60), ("rim", 1.6, 20)):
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
    ap.add_argument("--magenta", action="store_true", help="paint the cap magenta in the renders (debug)")
    ap.add_argument("--clay", action="store_true", help="grey preview renders; hair.blend is not saved")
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
    if a.magenta:
        m = bpy.data.materials.new("mag")
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (1, 0, 1, 1)
        b.inputs["Emission Color"].default_value = (1, 0, 1, 1)
        b.inputs["Emission Strength"].default_value = 1.0
        o.data.materials.append(m)
        for p_ in list(o.data.polygons)[:locks[0]["faces"][0]]:
            p_.material_index = 1
        render(H, out)
        return
    if a.clay:
        clay(o)
        render(H, out)
        sheet(out)
        return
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
