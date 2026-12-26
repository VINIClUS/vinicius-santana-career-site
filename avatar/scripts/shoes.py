"""AV_Shoe_L / AV_Shoe_R: low-top skate sneaker with an one raised heel-quarter panel and a hex stud.

Rebuild:  avatar/scripts/blender.sh --python avatar/scripts/shoes.py -- [--foot-x 0.195] [--no-render]

Sole bottom at z=0, toe toward -Y, ankle centre at y=0, heel at y=+0.075, toe at y=-0.215.
The right shoe (character's right, -X) is built; the left is its exact mirror in X.
Geometry is centred on x = -/+ foot_x with identity object transforms.
"""
import argparse
import bisect
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from headphones import (PROPS, MeshBuilder, check_clean, health, lerp, loft,  # noqa: E402
                        material, render_views, round_rect, script_args, smooth,
                        tri_count)

DARK, LIGHT, MID = 0, 1, 2
Y_TOE, Y_HEEL = -0.215, 0.075
TH = [0, 8, 19, 33, 48, 62, 74, 83, 90]     # degrees: 0 = at the sole, 90 = top edge
K = len(TH)

# Cross-section stations. Two are curves in (y, angle): the toe-cap seam and the front edge
# of the heel-quarter panel, each followed by/preceded by a bevel station.
CAP = [-0.1575, -0.1585, -0.161, -0.164, -0.167, -0.169, -0.1705, -0.1713, -0.172]
PANEL = [-0.031, -0.036, -0.0425, -0.044, -0.0425, -0.037, -0.0288, -0.0208, -0.0150]  # one even arc
_toe = [-0.215, -0.210, -0.203, -0.195, -0.1865, -0.1785]
# -0.145 / -0.135 / -0.125 are the toe-bend loops (ball of the foot), shared by sole and upper
_mid = [-0.152, -0.145, -0.135, -0.125, -0.113, -0.101, -0.088, -0.075, -0.062]
_heel = [-0.012, 0.000, 0.015, 0.028, 0.040, 0.050, 0.058, 0.064, 0.069, 0.0725, 0.075]
ROWS = ([[y] * K for y in _toe] + [[y - 0.0018 for y in CAP], CAP] + [[y] * K for y in _mid]
        + [PANEL, [y + 0.0022 for y in PANEL]] + [[y] * K for y in _heel])
NJ = len(ROWS)
CAP_J = len(_toe)                 # last raised toe-cap station
PANEL_J = CAP_J + 2 + len(_mid)   # front edge of the panel; raised from PANEL_J + 1 back
RAISE = 0.0013


def curve(pts, y):
    """Monotone-ish Catmull-Rom through (y, value) control points."""
    ys = [p[0] for p in pts]
    i = max(0, min(len(pts) - 2, bisect.bisect_right(ys, y) - 1))
    (y0, v0), (y1, v1) = pts[i], pts[i + 1]
    t = min(1, max(0, (y - y0) / (y1 - y0)))

    def slope(k):
        a, b = max(0, k - 1), min(len(pts) - 1, k + 1)
        return (pts[b][1] - pts[a][1]) / (pts[b][0] - pts[a][0])

    h, t2, t3 = y1 - y0, t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * v0 + (t3 - 2 * t2 + t) * h * slope(i)
            + (-2 * t3 + 3 * t2) * v1 + (t3 - t2) * h * slope(i + 1))


def sole_half(y):
    w = curve([(-0.215, 0.058), (-0.170, 0.063), (-0.130, 0.064), (-0.080, 0.056),
               (-0.040, 0.053), (0.010, 0.056), (0.075, 0.055)], y)
    for d, length in ((y - Y_TOE, 0.062), (Y_HEEL - y, 0.045)):
        if d < length:
            w *= max(0.0, 1 - (1 - d / length) ** 2) ** 0.45
    return max(w, 0.011)


def centre_x(y):                 # toe swings slightly toward the big-toe side (+x here)
    return 0.007 * smooth((-0.11 - y) / 0.10)


def spring(y):                   # toe spring
    return 0.010 * smooth((-0.135 - y) / 0.085) ** 1.3


def upper_half(y):
    return max(sole_half(y) - 0.0042, 0.007)


def top_z(y):
    return curve([(-0.215, 0.047), (-0.209, 0.058), (-0.195, 0.067), (-0.172, 0.072),
                  (-0.140, 0.072), (-0.105, 0.083), (-0.070, 0.099), (-0.040, 0.109),
                  (-0.010, 0.107), (0.020, 0.103), (0.050, 0.112), (0.065, 0.116),
                  (0.075, 0.108)], y)


def opening(y):
    pts = [(-0.0975, 0.0), (-0.078, 0.011), (-0.060, 0.017), (-0.040, 0.027),
           (-0.015, 0.043), (0.015, 0.045), (0.040, 0.036), (0.058, 0.022), (0.069, 0.0)]
    if y <= pts[0][0] or y >= pts[-1][0]:
        return 0.0
    return max(0.0, min(curve(pts, y), upper_half(y) - 0.005))


def z_base(y):
    return 0.0245 + spring(y)


def base_point(j, k, side):
    y = ROWS[j][k]
    w, o, z0 = upper_half(y), opening(y), z_base(y)
    th = math.radians(TH[k])
    e = 2 / 2.7
    x = o + (w - o) * max(0.0, math.cos(th)) ** e
    z = z0 + (top_z(y) - z0) * math.sin(th) ** e
    lean = 0.010 * smooth((y - 0.030) / 0.045) * math.sin(th) ** 2
    inset = 0.004 * (smooth((-0.165 - y) / 0.04) - smooth((y - 0.045) / 0.028))
    return Vector((centre_x(y) + side * x, y - lean + inset, z))


def axis_point(p):
    return Vector((centre_x(p.y), min(0.035, max(-0.165, p.y)), 0.040))


def outward(c):
    return c - axis_point(c)


def make_grid(side):
    base = [[base_point(j, k, side) for k in range(K)] for j in range(NJ)]
    out = [list(r) for r in base]
    for j in range(NJ):
        for k in range(K):
            if not (j <= CAP_J or (j > PANEL_J and 1 <= k <= 6)):
                continue
            dy = base[min(j + 1, NJ - 1)][k] - base[max(j - 1, 0)][k]
            dt = base[j][min(k + 1, K - 1)] - base[j][max(k - 1, 0)]
            n = dy.cross(dt)
            ref = outward(base[j][k])
            n = ref if n.length < 1e-10 else n
            n.normalize()
            if n.dot(ref) < 0:
                n = -n
            if k == K - 1 and opening(ROWS[j][k]) == 0:
                n.x = 0                  # keep the two halves welded on the centre line
                n.normalize()
            out[j][k] = base[j][k] + n * RAISE
    return out


GRID = {s: make_grid(s) for s in (1, -1)}


def S(y, th, side):
    """Point on the upper (bilinear in the station grid)."""
    th = min(90, max(0, th))
    k = max(0, min(K - 2, bisect.bisect_right(TH, th) - 1))
    b = (th - TH[k]) / (TH[k + 1] - TH[k])
    ys = [lerp(r[k], r[k + 1], b) for r in ROWS]
    y = min(ys[-1], max(ys[0], y))
    j = max(0, min(NJ - 2, bisect.bisect_right(ys, y) - 1))
    a = (y - ys[j]) / (ys[j + 1] - ys[j])
    g = GRID[side]
    return g[j][k].lerp(g[j + 1][k], a).lerp(g[j][k + 1].lerp(g[j + 1][k + 1], a), b)


class Surface:
    """Snapshot of what is built so far, to seat details on the real faces."""

    def __init__(self, mb):
        self.tree = mb.bvh()

    def seat(self, y, th, side):
        p = S(y, th, side)
        out = outward(p).normalized()
        hit, n, _, _ = self.tree.ray_cast(p + out * 0.012, -out, 0.03)
        if hit is None:
            hit, n, _, _ = self.tree.find_nearest(p)
        return hit, (n if n.dot(out) > 0 else -n)

    def top(self, x, y, fallback):
        hit = self.tree.ray_cast(Vector((x, y, 0.3)), Vector((0, 0, -1)))[0]
        return fallback if hit is None or hit.z < fallback - 0.016 else hit.z


def sweep(mb, pts, section, mat, up=Vector((0, 0, 1))):
    """Closed tube; section(i) -> [(across, normal)]."""
    rings = []
    for i, p in enumerate(pts):
        tan = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        side = tan.cross(up(i) if callable(up) else up).normalized()
        nrm = side.cross(tan).normalized()
        rings.append([p + side * a + nrm * b for a, b in section(i)])
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=mat, soft=True)


def flat_section(width, thick):
    """Rounded flat lace profile."""
    return [(width / 2, 0), (width * 0.30, thick / 2), (-width * 0.30, thick / 2),
            (-width / 2, 0), (-width * 0.30, -thick / 2), (width * 0.30, -thick / 2)]


def bezier(p0, p1, p2, p3, n):
    out = []
    for i in range(n + 1):
        t = i / n
        out.append(p0 * (1 - t) ** 3 + p1 * (3 * t * (1 - t) ** 2)
                   + p2 * (3 * t * t * (1 - t)) + p3 * t ** 3)
    return out


def stitches(mb, surf, path, length=0.0056, gap=0.0046, lift=0.0003):
    """path: list of (y, th, side); single quads with every corner 0.3 mm off the surface."""
    fine = []
    for (y0, t0, s0), (y1, t1, s1) in zip(path, path[1:]):
        if s0 != s1:                        # hop across the centre line
            continue
        for i in range(30):
            fine.append(surf.seat(lerp(y0, y1, i / 30), lerp(t0, t1, i / 30), s0))
    def height(p, n):
        """Signed height of p above the built surface, measured along n."""
        hit = surf.tree.ray_cast(p + n * 0.006, -n, 0.012)[0]
        return 0.0 if hit is None else (p - hit).dot(n)

    def dash(i0, i1):
        (a, na), (b, nb) = fine[i0], fine[i1]
        n = (na + nb).normalized()
        quad = []
        for p, pn, side in ((a, na, -1), (b, nb, -1), (b, nb, 1), (a, na, 1)):
            q = p + (b - a).cross(pn).normalized() * (0.00055 * side)
            quad.append(q + n * (lift - height(q, n)))
        c0, c1, c2, c3 = quad
        inner = [(c0 + c2) / 2, (c0 + c1) / 2, (c2 + c3) / 2, c0.lerp(c1, 0.25), c0.lerp(c1, 0.75),
                 c3.lerp(c2, 0.25), c3.lerp(c2, 0.75)]
        raise_by = max(0.0, 0.00015 - min(height(p, n) for p in inner))
        return [q + n * raise_by for q in quad], lift + raise_by, n

    def emit(i0, i1):
        quad, top, n = dash(i0, i1)
        if top > 0.0005 and i1 - i0 >= 6:        # too curved for one quad: two short ones
            mid = (i0 + i1) // 2
            emit(i0, mid - 1)
            emit(mid + 1, i1)
            return
        mb.add(quad, [(0, 1, 2, 3)], LIGHT, outward=lambda c, n=n: n)
        mb.stitch_count += 1

    dist, start = 0.0, None
    for i in range(1, len(fine)):
        dist += (fine[i][0] - fine[i - 1][0]).length
        if start is None and dist >= gap:
            start, dist = i, 0.0
        elif start is not None and dist >= length:
            if (fine[i][0] - fine[start][0]).length <= length * 1.6:
                emit(start, i)
            start, dist = None, 0.0


# ------------------------------------------------------------------- parts ---
def build_sole(mb):
    # (fraction of half width, height); z is offset by the toe spring
    half = [(0.90, 0.0), (1.0, 0.0080), (0.970, 0.0165),
            (0.970, 0.0183), (1.012, 0.0193), (1.012, 0.0228), (0.975, 0.0260)]
    n = len(half)
    rings = []
    for j in range(NJ):
        y = ROWS[j][0]
        w, cx, s = sole_half(y), centre_x(y), spring(y)
        ring = [Vector((cx + f * w, y, z + s)) for f, z in half]
        ring += [Vector((cx - f * w, y, z + s)) for f, z in half[::-1]]
        rings.append(ring)
    m = 2 * n
    verts = [v for r in rings for v in r]
    faces, mats = [], []
    stripe = (2, m - 2 - 2)                     # the foxing pinstripe
    for j in range(NJ - 1):
        for i in range(m):
            a, b = j * m + i, j * m + (i + 1) % m
            faces.append((a, b, b + m, a + m))
            mats.append(DARK if i in stripe else LIGHT)
    for base in (0, (NJ - 1) * m):              # quad strip across each end
        for i in range(n - 1):
            faces.append((base + i, base + i + 1, base + m - 2 - i, base + m - 1 - i))
            mats.append(DARK if i == 2 else LIGHT)
    mb.add(verts, faces, mats)


def opening_ids():
    ids = [j for j in range(NJ) if opening(ROWS[j][-1]) > 0.001]
    return ids[0] - 1, ids[-1] + 1


def build_upper(mb):
    """One closed shell: outside, closed bottom, lining and insole."""
    first, last = opening_ids()
    verts, faces, mats = [], [], []

    def v(p):
        verts.append(p)
        return len(verts) - 1

    def face(pts, mat):
        faces.append([v(p) for p in pts])
        mats.append(mat)

    for side in (1, -1):
        g = GRID[side]
        for j in range(NJ - 1):
            for k in range(K - 1):
                mat = MID if j >= PANEL_J and k < 7 else DARK
                face([g[j][k], g[j][k + 1], g[j + 1][k + 1], g[j + 1][k]], mat)
    a, b = GRID[1], GRID[-1]
    for j in (0, NJ - 1):                                   # toe and heel ends
        for k in range(K - 1):
            face([a[j][k], a[j][k + 1], b[j][k + 1], b[j][k]], MID if j and k < 7 else DARK)
    for j in range(NJ - 1):                                 # bottom, inside the sole
        face([a[j][0], a[j + 1][0], b[j + 1][0], b[j][0]], DARK)

    def low(p):
        return Vector((centre_x(p.y) + (p.x - centre_x(p.y)) * 0.90, p.y * 0.97, 0.033))

    for g in (a, b):                                        # lining wall
        for j in range(first, last):
            p, q = g[j][-1], g[j + 1][-1]
            face([p, q, low(q), low(p)], DARK)
    for j in range(first, last):                            # insole
        face([low(a[j][-1]), low(a[j + 1][-1]), low(b[j + 1][-1]), low(b[j][-1])], DARK)
    mb.add(verts, faces, mats)


def build_collar(mb):
    first, last = opening_ids()
    pad = [j for j in range(first, last + 1) if ROWS[j][-1] >= -0.030]
    pts = [GRID[1][j][-1] for j in pad] + [GRID[-1][j][-1] for j in pad[-2::-1]]
    path = []
    for i in range(len(pts) - 1):                           # Catmull-Rom midpoints
        p0, p1, p2, p3 = (pts[max(0, i - 1)], pts[i], pts[i + 1], pts[min(len(pts) - 1, i + 2)])
        path += [p1, (p1 + p2) * 0.5625 - (p0 + p3) * 0.0625]
    path.append(pts[-1])
    rings = []
    for i, p in enumerate(path):
        tan = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
        a = Vector((p.x - centre_x(p.y), p.y - min(0.02, max(-0.06, p.y)), 0))
        a = (a - tan * a.dot(tan)).normalized()
        b = tan.cross(a).normalized()
        e = smooth(min(i, len(path) - 1 - i) / 4)
        r = lerp(0.0018, 0.0057, e)
        rings.append([p + a * (math.cos(t) * r * 0.95) + b * (math.sin(t) * r)
                      for t in (q * math.tau / 6 for q in range(6))])
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=DARK, soft=True)
    near = [v for ring in rings for v in ring if abs(v.y) < 0.012]
    clear = (min(v.x - centre_x(v.y) for v in near if v.x > 0)
             - max(v.x - centre_x(v.y) for v in near if v.x < 0))
    print(f"ankle clear width={clear:.4f}")
    assert clear >= 0.075, clear


def tongue_point(y, a):
    """a in [-1, 1] across the tongue; top face height."""
    half = max(0.016, min(opening(y) + 0.008, 0.032))
    half *= lerp(1.0, 0.72, smooth((y + 0.022) / 0.016))
    rise = 0.016 * smooth((y + 0.048) / 0.038)
    z = top_z(y) - 0.0006 + rise - 0.0036 * a * a
    return Vector((centre_x(y) + a * half, y - 0.004 * (1 - a * a) * smooth((y + 0.02) / 0.012), z))


def build_tongue(mb):
    ys = [-0.099, -0.080, -0.066, -0.052, -0.040, -0.030, -0.020, -0.013, -0.009, -0.007]
    rings = []
    for i, y in enumerate(ys):
        squeeze = (1, 1, 1, 1, 1, 1, 0.98, 0.91, 0.77, 0.52)[i]
        thick = 0.0045 if i < 8 else 0.003
        top = [tongue_point(y, a * squeeze) for a in (-1, -0.72, -0.3, 0.3, 0.72, 1)]
        bottom = [tongue_point(y, a * squeeze) - Vector((0, 0, thick)) for a in (0.72, -0.72)]
        rings.append(top + bottom)
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=DARK, soft=True)


def build_eyestay(mb):
    """One U-shaped lace guard: thin seated edges, rounded corners."""
    half = [((-0.0165, 78), (-0.0175, 85)), ((-0.020, 71), (-0.019, 89)),
            ((-0.030, 68), (-0.030, 90)), ((-0.044, 68), (-0.044, 90)),
            ((-0.058, 68), (-0.058, 90)), ((-0.072, 68), (-0.072, 90)),
            ((-0.086, 69), (-0.084, 90)), ((-0.097, 73), (-0.090, 90)),
            ((-0.104, 80), (-0.092, 90))]
    path = [(o, i, 1) for o, i in half]
    path.append(((-0.106, 90), (-0.093, 90), 1))
    path += [(o, i, -1) for o, i in half[::-1]]
    rings = []
    for (yo, to), (yi, ti), side in path:
        pts = []
        for f, lift in ((0.0, -0.0003), (0.18, 0.0014), (0.80, 0.0014), (1.0, -0.0003)):
            y, t = lerp(yo, yi, f), lerp(to, ti, f)
            p = S(y, t, side)
            ref = outward(p).normalized()
            if t >= 89:
                ref = Vector((0, 0, 1))
            pts.append(p + ref * lift)
        rings.append(pts)
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=DARK)


def build_stitching(mb):
    surf = Surface(mb)
    seam = [(CAP[k] + 0.0042, TH[k], 1) for k in range(1, K)]
    stitches(mb, surf, seam + [(y, t, -1) for y, t, _ in seam[::-1]])
    for side in (1, -1):
        def run(*pts, side=side):
            stitches(mb, surf, [(y, t, side) for y, t in pts])

        run((-0.021, 74), (-0.044, 72), (-0.072, 72), (-0.090, 74))        # eyestay
        run((-0.094, 62), (-0.080, 42), (-0.063, 20), (-0.051, 8))         # vamp seam
        run((-0.151, 8), (-0.100, 8), (-0.038, 8))                        # above the foxing
        run(*[(PANEL[k] + 0.0058, TH[k]) for k in range(1, 7)])           # panel edge
        run((-0.018, 10), (0.020, 10), (0.060, 10))                       # panel bottom


def build_stud(mb):
    """Off-white hexagon near the heel, outer side only (-x on the right shoe)."""
    surf = Surface(mb)
    c, n = surf.seat(0.041, 44, -1)
    a = (Vector((0, 0, 1)) - n * n.z).normalized()
    b = n.cross(a)
    ring = [[c + n * h + (a * math.cos(t) + b * math.sin(t)) * r
             for t in (i * math.tau / 6 for i in range(6))]
            for r, h in ((0.0082, -0.0008), (0.0080, 0.0012), (0.0060, 0.0024))]
    mb.add(*loft(ring, cap_start=True, cap_end=True), mat=LIGHT)


def build_laces(mb):
    rows = [-0.086, -0.072, -0.058, -0.044, -0.029]
    surf = Surface(mb)
    eye = {}
    for side in (1, -1):
        eye[side] = []
        for y in rows:
            c, n = surf.seat(y, 80, side)
            a = n.orthogonal().normalized()
            b = n.cross(a)
            ring = [[c + n * h + (a * math.cos(t) + b * math.sin(t)) * r
                     for t in (i * math.tau / 8 for i in range(8))]
                    for r, h in ((0.0044, -0.0006), (0.0036, 0.0018))]
            mb.add(*loft(ring, cap_start=True, cap_end=True), mat=LIGHT, soft=True)
            eye[side].append(c + n * 0.0024)

    def strand(p, q, lift):
        mid = (p + q) / 2
        z = surf.top(mid.x, mid.y, tongue_point(mid.y, 0).z) + 0.0034 + lift
        c1 = Vector((lerp(p.x, q.x, 0.20), lerp(p.y, q.y, 0.20), z))
        c2 = Vector((lerp(p.x, q.x, 0.80), lerp(p.y, q.y, 0.80), z))
        sweep(mb, bezier(p, c1, c2, q, 4), lambda i: flat_section(0.0064, 0.0028), LIGHT)

    strand(eye[1][0], eye[-1][0], 0.0)
    for i in range(len(rows) - 1):
        strand(eye[1][i], eye[-1][i + 1], 0.0019)
        strand(eye[-1][i], eye[1][i + 1], 0.0)

    # bow: everything drapes onto whatever is below it
    surf = Surface(mb)
    y = rows[-1]
    cx = centre_x(y)
    knot = Vector((cx, y, surf.top(cx, y, tongue_point(y, 0).z) + 0.0030))
    rings = [[knot + Vector((0.0068 * r * math.cos(t), 0.0052 * r * math.sin(t), h))
              for t in (i * math.tau / 8 for i in range(8))]
             for r, h in ((0.55, -0.0030), (1.0, -0.0006), (0.92, 0.0022), (0.45, 0.0038))]
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=LIGHT, soft=True)

    def drape(pts, lift):
        low = [surf.top(p.x, p.y, knot.z - (0.007 if p.y > -0.022 else 0.035)) + lift
               for p in pts]
        z = [max(v, lerp(knot.z, v, smooth((p - knot).xy.length / 0.024)))
             for p, v in zip(pts, low)]
        for _ in range(3):      # ease the steps between strands, never sinking below
            z = [z[0]] + [max(low[i], (z[i - 1] + 2 * z[i] + z[i + 1]) / 4)
                          for i in range(1, len(z) - 1)] + [z[-1]]
        return [Vector((p.x, p.y, h)) for p, h in zip(pts, z)]

    for s in (1, -1):
        def at(x, dy, s=s):
            return Vector((cx + s * x, y + dy, knot.z))

        loop = bezier(knot, at(0.012, 0.011), at(0.036, 0.010), at(0.036, -0.002), 7)
        loop += bezier(at(0.036, -0.002), at(0.036, -0.013), at(0.016, -0.009), knot, 6)[1:]
        sweep(mb, drape(loop, 0.0022), lambda i: flat_section(0.0062, 0.0026), LIGHT)
        tail = drape(bezier(knot, at(0.016, -0.008), at(0.033, -0.012),
                            at(0.040 + 0.002 * s, -0.030 - 0.005 * s), 7), 0.0020)
        sweep(mb, tail, lambda i: flat_section(0.0060 if i < 7 else 0.0046, 0.0028), LIGHT)


def heel_y(z):
    """Back of the upper on the centre line at height z."""
    col = GRID[1][-1]
    k = max(0, min(K - 2, sum(p.z <= z for p in col) - 1))
    return lerp(col[k].y, col[k + 1].y, (z - col[k].z) / (col[k + 1].z - col[k].z))


def build_heel(mb):
    """Backstay strip and pull tab, both smooth closed strips."""
    top = GRID[1][-1][-1]
    cx = centre_x(Y_HEEL)
    z0 = z_base(Y_HEEL) + 0.003
    stay = [Vector((cx, heel_y(z) + 0.0006, z))
            for z in (lerp(z0, top.z - 0.010, i / 6) for i in range(7))]
    sweep(mb, stay, lambda i: flat_section(0.013, 0.0024), DARK, up=Vector((0, 1, 0)))
    base = Vector((cx, top.y, top.z))
    pts = bezier(base + Vector((0, 0.001, -0.016)), base + Vector((0, 0.009, 0.006)),
                 base + Vector((0, 0.003, 0.018)), base + Vector((0, -0.008, 0.001)), 7)
    # keep the strap's width along X while it curls through every direction
    sweep(mb, pts, lambda i: flat_section(0.017, 0.0034), DARK,
          up=lambda i: (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).cross(Vector((1, 0, 0))))


def build_shoe():
    mb = MeshBuilder()
    mb.stitch_count = 0
    build_sole(mb)
    build_upper(mb)
    build_collar(mb)
    build_tongue(mb)
    build_eyestay(mb)
    build_stitching(mb)
    build_stud(mb)
    build_laces(mb)
    build_heel(mb)
    return mb


def build_shoes(foot_x):
    mats = [material("AVM_ShoeDark", "1D1D20", 0.72, 0.3),
            material("AVM_ShoeLight", "DDD6CD", 0.68, 0.2),
            material("AVM_ShoeCharcoal", "4A4A4D", 0.62, 0.3)]
    base = build_shoe()
    base.verts = [v + Vector((-foot_x, 0, 0)) for v in base.verts]
    right = base.to_object("AV_Shoe_R", mats, 42)
    mirrored = MeshBuilder()
    mirrored.verts = [Vector((-v.x, v.y, v.z)) for v in base.verts]
    mirrored.faces = [f[::-1] for f in base.faces]
    mirrored.mats, mirrored.soft = list(base.mats), list(base.soft)
    left = mirrored.to_object("AV_Shoe_L", mats, 42)
    for ob in (left, right):
        ob["stitch_quads"] = base.stitch_count
    return left, right


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--foot-x", type=float, default=0.195)
    ap.add_argument("--no-render", action="store_true")
    args = script_args(ap)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    left, right = build_shoes(args.foot_x)

    total = 0
    for ob in (left, right):
        check_clean(ob)
        t = tri_count(ob)
        total += t
        co = [v.co for v in ob.data.vertices]
        length = max(c.y for c in co) - min(c.y for c in co)
        zmin = min(c.z for c in co)
        print(f"{ob.name} tris={t} length={length:.4f} zmin={zmin:.5f} "
              f"dims={tuple(round(d, 4) for d in ob.dimensions)}")
        assert abs(zmin) < 1e-6
        assert abs(length - 0.29) < 0.001, length
        h = health(ob)
        # the only open edges allowed are the single-quad stitches
        assert h["boundary"] == 4 * ob["stitch_quads"], (h["boundary"], ob["stitch_quads"])
        assert not (h["nonmanifold"] or h["badwind"]), h
    assert len(left.data.vertices) == len(right.data.vertices)
    for a, b in zip(left.data.vertices, right.data.vertices):
        assert (a.co - Vector((-b.co.x, b.co.y, b.co.z))).length < 1e-7
    assert total <= 9000, total

    PROPS.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(PROPS / "shoes.blend"))

    if not args.no_render:
        both = [left, right]
        render_views("shoes", [
            ("front", (0, -1, 0.38), both),
            ("34", (-0.75, -0.66, 0.5), both),
            ("side", (-1, 0, 0.06), [right]),
            ("medial", (1, 0, 0.06), [right]),
            ("back", (0, 1, 0.4), both),
            ("closeup", (-0.62, -0.62, 0.55), [right]),
            ("top", (0, -0.02, 1), [right]),
        ], floor_z=-0.0002)


if __name__ == "__main__":
    main()
