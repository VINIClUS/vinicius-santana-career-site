"""AV_Hair: scalp cap plus layered solid locks, fitted to whatever head is in the body file.

    avatar/scripts/blender.sh --python avatar/scripts/hair.py -- --body avatar/work/body/body.blend
Options: --out DIR (default avatar/work/hair) | --no-render

Hair is sculpted clumps (closed rounded tubes with lift, S-bend and forked points) traced through one flow
field from the part and crown, over a low dark under-layer. --clay renders a grey silhouette check.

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
COLOUR = "33261F"          # art direction: matte, warm dark brown, lighter tips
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
            z -= 0.011 * smooth(34, 52, aa) * smooth(self.burn_az + 4, self.burn_az - 8, aa)
        z += 0.004 * math.exp(-((sa + 16) / 9.0) ** 2)                      # the part
        z -= 0.004 * math.exp(-((sa - 2) / 6.0) ** 2)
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


# flow guides: at (az, el) the hair runs towards (az2, el2)
FLOW = (
    (-5, 50, 40, 38), (15, 62, 56, 36), (10, 85, 62, 50), (30, 75, 72, 36),          # front/top: forward-left
    (55, 45, 80, 14), (90, 40, 116, 8), (110, 25, 135, -10),                          # left side: down, back
    (-28, 62, -64, 44), (-55, 48, -92, 30), (-90, 35, -125, 8), (-110, 20, -138, -12),  # right side: out, back
    (180, 75, 180, 40), (150, 60, 135, 25), (-150, 60, -135, 25),                     # behind the whorl
    (180, 35, 180, -15), (140, 25, 158, -20), (-140, 25, -158, -20),                  # back and nape: down
    (80, 65, 105, 32), (-70, 70, -105, 42), (130, 55, 142, 18), (-130, 55, -142, 18),
)


def flow(d):
    v = Vector((0, 0, 0))
    for a, e, a2, e2 in FLOW:
        p = v_az(a, e)
        t = v_az(a2, e2) - p
        t -= p * t.dot(p)
        w = math.exp(-(d.angle(p) / 0.42) ** 2) + 1e-6
        v += t.normalized() * w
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


def lock_list(H):
    L = []
    brow, ez, part = H.brow, H.eye_z, PART_LAT

    def F(x, z):
        return H.front(x, z)

    def el_for(az, z):
        lo, hi = -65.0, 70.0
        for _ in range(20):
            m = (lo + hi) / 2
            if H.at(v_az(az, m), 0.008).z < z: lo = m
            else: hi = m
        return hi

    def add(layer, dirs, hs, w, sides=6, rings=8, bend=0.0, thick=0.36):
        n = len(L)
        if sides == 6:
            w = min(w, 0.0137)
        L.append(dict(id="%s_%03d" % (layer, n), layer=layer, kind="free", dirs=dirs, hs=hs, w=w, sides=sides,
                      rings=rings, bend=bend, thick=thick, seed=n))
        return L[-1]

    def fork(lk, side, frac=0.55, w=0.45):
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
            add("fork", sub, shs, lk["w"] * w, sides=4, rings=4)

    def profile(root_d, n, crest, tip):
        """Buried root, quick rise, crest at about a third, falling tip."""
        h0 = 0.002
        return [float(np.interp(i / (n - 1), [0, 0.12, 0.30, 0.55, 0.80, 1.0],
                                [h0, crest * 0.72, crest, crest * 0.9, (crest + tip) * 0.5, tip]))
                for i in range(n)]

    # ---- fringe and front: rooted behind the hairline, rising, rolling forward and falling to the left
    # (root lat, root phi, crest x, crest z above brow, mid x, mid z, tip x, tip z, half width, crest h, fork)
    for i, (lat, phi, cx, cz, mx, mz, tx, tz, w, hc, fk) in enumerate((
            (part + 2, 62, -.018, .056, -.010, .038, .004, .009, .0105, .020, 1),
            (part + 6, 76, -.012, .068, .006, .046, .027, .004, .0160, .028, 0),
            (part + 9, 60, -.002, .054, .016, .035, .032, .013, .0095, .018, 1),
            (part + 11, 88, .004, .070, .025, .049, .049, .002, .0170, .027, 0),
            (part + 16, 70, .020, .060, .042, .039, .061, .008, .0115, .022, 1),
            (part + 22, 94, .032, .064, .058, .042, .077, -.005, .0150, .021, 0),
            (part + 3, 90, -.010, .078, .016, .062, .042, .012, .0150, .030, 1),     # upper roll
            (part + 14, 96, .022, .076, .052, .055, .076, .010, .0150, .025, 1),
            (part + 1, 52, -.016, .050, -.013, .034, -.003, .011, .0075, .013, 0),
            (part - 2, 60, -.028, .054, -.036, .038, -.047, .010, .0100, .015, 1),   # right of the small opening
            (part - 3, 74, -.040, .062, -.054, .040, -.063, .010, .0125, .018, 0),
    )):
        if lat > part - 1:
            lat, phi = lat - 6, phi + (-9, 6, -3, 10, 2, -8, 7, -4, 5)[i]
        ctrl = [v_top(lat, phi), F(cx, brow + cz), F(mx, brow + mz), F(tx, H.brow_at(tx) + tz)]
        dirs = [v.normalized() for v in catmull(ctrl, 12)]
        hs = [float(np.interp(j / 11, [0, 0.2, 0.42, 0.72, 1], [0.002, hc * 0.95, hc, hc * 0.5, 0.0045]))
              for j in range(12)]
        lk = add("fringe", dirs, hs, w, rings=10, bend=(0.55, -0.45, 0.3)[i % 3])
        if fk:
            fork(lk, (1, -1)[i % 2], frac=0.5, w=0.5)

    # ---- right of the part: a smaller mass rolling outward over the temple
    # (root lat, root phi, mid az, mid z above brow, tip az, tip z above brow, half width, crest)
    for i, (lat, phi, ma, mz, ta, tz, w, hc) in enumerate((
            (part - 3, 56, -30, .048, -40, .020, .0105, .016),
            (part - 2, 72, -42, .060, -64, .018, .0145, .022),
            (part - 3, 88, -52, .066, -82, .022, .0145, .019),
            (part - 8, 64, -48, .044, -62, .006, .0105, .012),
    )):
        ctrl = [v_top(lat, phi), v_az(ma, el_for(ma, brow + mz)), v_az(ta, el_for(ta, brow + tz))]
        dirs = [v.normalized() for v in catmull(ctrl, 12)]
        hs = profile(dirs[0], 12, hc, 0.004)
        lk = add("front_r", dirs, hs, w, rings=9, bend=0.2)
        if i % 2:
            fork(lk, 1)

    # ---- top, sides and back: roots spread evenly, each traced through the flow field
    N, made = 190, []
    golden = math.pi * (3 - math.sqrt(5))
    for i in range(N):
        z = 1 - 1.75 * (i + 0.5) / N
        r = math.sqrt(1 - z * z)
        d = Vector((r * math.cos(golden * i), r * math.sin(golden * i), z))
        az = math.degrees(math.atan2(d.x, -d.y))
        el = math.degrees(math.asin(d.z))
        aa = abs(az)
        pz = H.C.z + d.z * H.radius(d)
        if pz < H.hairline(az) + 0.012 or (aa < 50 and el < 68) or (aa > 105 and el < 40):
            continue
        if any(d.angle(o) < (0.245 if el > 55 else 0.27 if el > 40 else 0.25) for o in made):
            continue
        made.append(d)
        top = smooth(30, 70, el) * (1 - 0.35 * smooth(120, 180, aa))
        hc = (0.0058 + 0.0180 * top * (1 - 0.22 * smooth(70, 140, aa))) * (1 + 0.40 * jit(i, 71)) * (0.65 + 0.35 * smooth(10, 45, el))
        w = (0.0116 + 0.0022 * top) * (1 + 0.45 * jit(i, 72))
        length = (0.070 + 0.035 * top) * (1 + 0.28 * jit(i, 73))
        turn = 11 * jit(i // 4, 74) + 7 * jit(i, 75)
        # the root sits a little upstream of its sample so the sample itself is covered by the full width
        back = (d - flow(d) * (0.012 / H.radius(d))).normalized()
        dirs = trace(H, back, length, turn)
        if len(dirs) < 5:
            continue
        lk = add("top" if el > 45 else ("back" if aa > 120 else "side"), dirs,
                 profile(d, len(dirs), hc, hc * (0.5 if top > 0.5 else 0.3)), w, rings=7,
                 bend=0.45 * jit(i // 4, 76), thick=0.24 + 0.14 * top)
        if jit(i, 77) > 0.3:
            fork(lk, 1 if jit(i, 78) > 0 else -1)

    # ---- back: long clumps from the crown area to the nape, staggered ends
    for i, (a0, e0, a1, z1) in enumerate((
            (105, 56, 126, -.028), (118, 44, 140, -.050), (130, 62, 146, -.036), (142, 46, 157, -.056),
            (156, 66, 166, -.040), (166, 48, 176, -.060), (180, 68, 186, -.044), (192, 46, 196, -.058),
            (204, 64, 208, -.038), (216, 45, 220, -.054), (230, 58, 232, -.034), (244, 46, 238, -.046),
            (255, 56, 250, -.020))):
        e1 = el_for(a1, ez + z1)
        am = (a0 + a1) / 2 + 6 * jit(i, 85)
        ctrl = [v_az(a0, e0), v_az(am, (e0 + e1) / 2 + 9), v_az(a1, e1)]
        dirs = [v.normalized() for v in catmull(ctrl, 14)]
        hc = 0.0085 + 0.0030 * jit(i, 86) + (0.002 if e0 > 55 else 0.0)
        lk = add("back", dirs, profile(dirs[0], 14, hc, 0.0035), 0.0134 * (1 + 0.18 * jit(i, 87)), rings=9,
                 bend=0.45 * jit(i, 88), thick=0.28)
        if i % 3 != 2:
            fork(lk, (1, -1)[i % 2], frac=0.55)
    # ---- left temple: long clumps swept back and down, ending in the sideburn
    for i, (a0, e0, a1, z1, w) in enumerate(((28, 50, 58, .018, .0115), (38, 58, 76, .020, .0125),
                                             (34, 40, 60, -.002, .0100), (48, 48, 76, .000, .0115),
                                             (58, 60, 90, .012, .0125), (46, 32, 63, -.013, .0085))):
        e1 = el_for(a1, ez + z1)
        ctrl = [v_az(a0, e0), v_az((a0 + a1) / 2 - 3, (e0 + e1) / 2 + 6), v_az(a1, e1)]
        dirs = [v.normalized() for v in catmull(ctrl, 11)]
        lk = add("temple", dirs, profile(dirs[0], 11, 0.0115, 0.0045), w, rings=7, bend=0.3 * (-1) ** i, thick=0.3)
        if i % 3 == 0:
            fork(lk, 1)

    # ---- right temple: the same sweep, mirrored and a little tighter to the head
    for i, (a0, e0, a1, z1, w) in enumerate(((40, 46, 66, .012, .0105), (50, 52, 82, .016, .0110),
                                             (50, 36, 70, -.004, .0095), (46, 30, 62, -.012, .0080))):
        e1 = el_for(-a1, ez + z1)
        ctrl = [v_az(-a0, e0), v_az(-(a0 + a1) / 2 + 3, (e0 + e1) / 2 + 6), v_az(-a1, e1)]
        dirs = [v.normalized() for v in catmull(ctrl, 11)]
        lk = add("temple", dirs, profile(dirs[0], 11, 0.0095, 0.0040), w, rings=7, bend=0.3 * (-1) ** i, thick=0.3)
        if i % 2 == 0:
            fork(lk, -1)

    # ---- under-layer: broad low clumps between the mains, along the same flow
    under = []
    for i in range(160):
        z = 1 - 1.75 * (i + 0.5) / 160
        r = math.sqrt(1 - z * z)
        d = Vector((r * math.cos(golden * i + 1.9), r * math.sin(golden * i + 1.9), z))
        az = math.degrees(math.atan2(d.x, -d.y))
        el = math.degrees(math.asin(d.z))
        aa = abs(az)
        if H.C.z + d.z * H.radius(d) < H.hairline(az) + 0.014 or (aa < 45 and el < 55) or (aa > 115 and el < 30) \
                or (25 < az < 95 and el < 34) or (-85 < az < -35 and el < 28):
            continue
        if any(d.angle(o) < 0.30 for o in under):
            continue
        under.append(d)
        back = (d - flow(d) * (0.022 / H.radius(d))).normalized()
        dirs = trace(H, back, 0.085, 8 * jit(i, 81), steps=14)
        if len(dirs) < 4:
            continue
        crown = smooth(40, 70, el)
        add("under", dirs, profile(d, len(dirs), 0.0064 + 0.0050 * crown, 0.0046 + 0.0014 * crown), 0.0170,
            sides=4, rings=5, thick=0.22 + 0.10 * crown)

    for i, (az, el) in enumerate(((150, 78), (-120, 80), (60, 82), (-40, 74), (180, 62))):     # crown filler
        d = v_az(az, el)
        dirs = trace(H, (d - flow(d) * (0.02 / H.radius(d))).normalized(), 0.055, 0, steps=8)
        add("under", dirs, profile(d, len(dirs), 0.0110, 0.006), 0.0160, sides=4, rings=5, thick=0.32)
    # ---- accents: thin locks riding on the big shapes, a little off their direction
    acc = []
    for i in range(400):
        d = v_az(360 * ((i * 0.618034) % 1), 8 + 78 * ((i * 0.414214) % 1))
        az = math.degrees(math.atan2(d.x, -d.y))
        el = math.degrees(math.asin(d.z))
        if H.C.z + d.z * H.radius(d) < H.hairline(az) + 0.025 or (abs(az) < 55 and el < 60):
            continue
        if any(d.angle(o) < 0.42 for o in acc) or len(acc) >= 22:
            continue
        acc.append(d)
        top = smooth(30, 70, el)
        dirs = trace(H, d, 0.042 + 0.018 * abs(jit(i, 91)), 18 * jit(i, 92), steps=10)
        if len(dirs) < 4:
            continue
        hc = 0.0062 + 0.0075 * top
        add("accent", dirs, [float(x) for x in np.interp(np.linspace(0, 1, len(dirs)), [0, .3, .65, 1],
                                                         [hc * 0.5, hc, hc * 0.8, hc * 0.45])],
            0.0034 + 0.0006 * jit(i, 93), sides=4, rings=5, thick=0.4, bend=0.6 * jit(i, 94))
    # ---- two thin loose strands in the middle of the fringe
    for i, ctrl in enumerate((
            (v_top(part - 2, 62), F(-.012, brow + .048), F(-.004, brow + .022), F(.006, brow - .008)),
            (v_top(part + 10, 60), F(.026, brow + .050), F(.038, brow + .026), F(.036, brow - .002)))):
        add("stray", [v.normalized() for v in catmull(list(ctrl), 10)],
            [.004, .020, .029, .030, .027, .023, .019, .015, .012, .010], .0019, sides=4, rings=9, thick=0.65)

    # ---- sideburns: short wedges in front of each ear
    zmid = (H.ear_top + H.ear_bot) / 2
    for s in (1, -1):
        k = H.burn_az
        for j, (da, z, w) in enumerate(((0, zmid - .004, .0062), (-9, zmid + .012, .0070))):
            ctrl = [v_az(s * (k - 6 + da), 34), v_az(s * (k - 1 + da / 2), el_for(s * (k - 1), ez + .016)),
                    v_az(s * (k + da / 2), el_for(s * k, z))]
            add("burn", [v.normalized() for v in catmull(ctrl, 8)], [0.002, .005, .0065, .006, .0052, .0045, .0035, .0025],
                w, rings=6, thick=0.3)
        # hair tucked behind and over the ear
        for j, (a0, a1, z1) in enumerate(((66, 90, H.ear_top + .002), (86, 112, H.ear_top - .004),
                                          (104, 124, H.ear_top - .026), (118, 134, ez - .030))):
            e1 = el_for(s * a1, z1)
            ctrl = [v_az(s * a0, 40), v_az(s * (a0 + a1) / 2, (40 + e1) / 2 + 5), v_az(s * a1, e1)]
            add("side", [v.normalized() for v in catmull(ctrl, 10)], [float(x) for x in np.interp(
                np.linspace(0, 1, 10), [0, .2, .5, 1], [.002, .0075, .0075, .003])], .0085, rings=7)

    # ---- nape: short tapered points
    for i, (a, z0, z1, w) in enumerate((
            (125, -.026, -.060, .0070), (140, -.030, -.070, .0085), (156, -.036, -.064, .0075),
            (171, -.030, -.074, .0090), (187, -.038, -.068, .0080), (202, -.030, -.073, .0088),
            (219, -.034, -.064, .0072), (235, -.026, -.062, .0075))):
        a1 = a + 6 * jit(i, 15)
        ctrl = [v_az(a - 3, el_for(a, ez + z0 + .030)), v_az(a, el_for(a, ez + z0)), v_az(a1, el_for(a1, ez + z1))]
        add("nape", [v.normalized() for v in catmull(ctrl, 8)],
            [.002, .006, .007, .0065, .0055, .0045, .0035, .0025], w, rings=6)
    return L


def fill_gaps(H, locks, spare):
    """Lay a flat flow-aligned lock over every patch where the under-layer would still be seen."""
    rays = []
    for i in range(0, 360, 3):
        for el in range(-45, 89, 3):
            d = v_az(i, el)
            hit = H.bvh.ray_cast(H.C, d, 0.4)
            aa = abs((i + 180) % 360 - 180)
            if (25 < i < 95 or 275 < i < 325) and el < 24:
                continue
            if hit[0] is not None and hit[0].z > H.hairline(i) + (0.006 if aa > 45 else 0.014):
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
        r0 = 0.18 if lk["layer"] == "under" else 0.50
        w = lk["w"] * (r0 + (1 - r0) * smooth(0, 0.34, t))
        t0 = {"fringe": 0.55, "top": 0.36, "back": 0.4, "side": 0.4, "under": 0.34}.get(lk["layer"], 0.45)
        if t > t0:
            w *= max(0.0, 1 - ((t - t0) / (1 - t0)) ** 1.35)
        th = max(0.0004, w * lk["thick"])
        p = H.at(d, float(c[3]) / 10)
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
            TONE.append(base_tone * (0.55 + 1.65 * smooth(0.18, 0.95, t)) * TONE_J[m][j])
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
        z = H.hairline(az) + 0.005 * smooth(75, 40, aa) + 0.012 * smooth(30, 45, aa) * smooth(85, 65, aa) \
            + 0.015 * smooth(115, 150, aa)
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
    TONE.extend([0.6] * (len(V) - base))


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
