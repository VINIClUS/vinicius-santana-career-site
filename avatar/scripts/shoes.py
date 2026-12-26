"""AV_Shoe_L / AV_Shoe_R: low-top skate sneaker with an original two-panel side motif.

Rebuild:  avatar/scripts/blender.sh --python avatar/scripts/shoes.py -- [--foot-x 0.12] [--no-render]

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
from headphones import (PROPS, MeshBuilder, check_clean, lerp, loft, material,  # noqa: E402
                        render_views, script_args, smooth, tri_count)

DARK, LIGHT = 0, 1
Y_TOE, Y_HEEL = -0.215, 0.075
# -0.145 / -0.135 / -0.125 are the toe-bend loops (ball of the foot), shared by sole and upper
YS = [-0.215, -0.212, -0.206, -0.197, -0.185, -0.171, -0.157, -0.145, -0.135, -0.125,
      -0.114, -0.103, -0.090, -0.075, -0.060, -0.045, -0.030, -0.015, 0.000, 0.015,
      0.028, 0.040, 0.050, 0.058, 0.064, 0.069, 0.0725, 0.075]
TH = [0, 8, 19, 33, 48, 62, 74, 83, 90]     # degrees: 0 = at the sole, 90 = top edge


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
    return 0.011 * smooth((-0.135 - y) / 0.085) ** 1.3


def upper_half(y):
    return max(sole_half(y) - 0.0042, 0.007)


def top_z(y):
    return curve([(-0.215, 0.050), (-0.205, 0.061), (-0.188, 0.070), (-0.160, 0.075),
                  (-0.135, 0.079), (-0.105, 0.088), (-0.070, 0.101), (-0.040, 0.109),
                  (-0.010, 0.107), (0.020, 0.103), (0.050, 0.112), (0.065, 0.116),
                  (0.075, 0.108)], y)


def opening(y):
    pts = [(-0.103, 0.0), (-0.090, 0.010), (-0.060, 0.017), (-0.040, 0.027),
           (-0.015, 0.043), (0.015, 0.045), (0.040, 0.036), (0.058, 0.022), (0.069, 0.0)]
    if y <= pts[0][0] or y >= pts[-1][0]:
        return 0.0
    return max(0.0, min(curve(pts, y), upper_half(y) - 0.005))


def z_base(y):
    return 0.034 + spring(y)


def base_point(j, k, side):
    y = YS[j]
    w, o, z0 = upper_half(y), opening(y), z_base(y)
    th = math.radians(TH[k])
    e = 2 / 2.7
    x = o + (w - o) * max(0.0, math.cos(th)) ** e
    z = z0 + (top_z(y) - z0) * math.sin(th) ** e
    lean = 0.010 * smooth((y - 0.030) / 0.045) * math.sin(th) ** 2
    inset = 0.004 * (smooth((-0.165 - y) / 0.04) - smooth((y - 0.045) / 0.028))
    return Vector((centre_x(y) + side * x, y - lean + inset, z))


GRID = {s: [[base_point(j, k, s) for k in range(len(TH))] for j in range(len(YS))] for s in (1, -1)}


def S(y, th, side):
    """Point on the faceted upper, so details sit on it instead of clipping."""
    y = min(Y_HEEL, max(Y_TOE, y))
    th = min(90, max(0, th))
    j = max(0, min(len(YS) - 2, bisect.bisect_right(YS, y) - 1))
    k = max(0, min(len(TH) - 2, bisect.bisect_right(TH, th) - 1))
    a = (y - YS[j]) / (YS[j + 1] - YS[j])
    b = (th - TH[k]) / (TH[k + 1] - TH[k])
    g = GRID[side]
    return g[j][k].lerp(g[j + 1][k], a).lerp(g[j][k + 1].lerp(g[j + 1][k + 1], a), b)


def axis_point(p):
    return Vector((centre_x(p.y), min(0.035, max(-0.165, p.y)), 0.045))


def N(y, th, side):
    dy = S(y + 0.005, th, side) - S(y - 0.005, th, side)
    dt = S(y, th + 6, side) - S(y, th - 6, side)
    n = dy.cross(dt)
    out = S(y, th, side) - axis_point(S(y, th, side))
    if n.length < 1e-9:
        return out.normalized()
    n.normalize()
    return n if n.dot(out) > 0 else -n


def P(y, th, side, off=0.0):
    return S(y, th, side) + N(y, th, side) * off


def outward(c):
    return c - axis_point(c)


def patch(mb, side, rows, off, mat):
    """rows: list of rows of (y, th). Raised panel with a skirt down to the upper."""
    top = [[P(y, t, side, off) for y, t in r] for r in rows]
    low = [[P(y, t, side, -0.0004) for y, t in r] for r in rows]
    mb.add(*loft(top, closed=False), mat=mat, outward=outward)
    border = [(0, i) for i in range(len(rows[0]))]
    border += [(j, len(rows[0]) - 1) for j in range(1, len(rows))]
    border += [(len(rows) - 1, i) for i in range(len(rows[0]) - 2, -1, -1)]
    border += [(j, 0) for j in range(len(rows) - 2, 0, -1)]
    ring_top = [top[j][i] for j, i in border]
    ring_low = [low[j][i] for j, i in border]
    mid = sum(ring_top, Vector()) / len(ring_top)
    mb.add(*loft([ring_top, ring_low]), mat=mat, outward=lambda c: c - mid)


def ribbon(mb, pts, width, thick, mat, up=Vector((0, 0, 1))):
    rings = []
    for i, p in enumerate(pts):
        tan = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        side = tan.cross(up).normalized()
        nrm = side.cross(tan).normalized()
        rings.append([p + side * (width / 2), p + nrm * (thick / 2),
                      p - side * (width / 2), p - nrm * (thick / 2)])
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=mat)


def bezier(p0, p1, p2, p3, n):
    out = []
    for i in range(n + 1):
        t = i / n
        out.append(p0 * (1 - t) ** 3 + p1 * (3 * t * (1 - t) ** 2)
                   + p2 * (3 * t * t * (1 - t)) + p3 * t ** 3)
    return out


def stitches(mb, side, path, off=0.0024, length=0.0062, gap=0.0048):
    """path: list of (y, th); dashed raised quads following the surface."""
    fine = []
    path = [q if len(q) == 3 else (*q, side) for q in path]
    for (y0, t0, side), (y1, t1, s1) in zip(path, path[1:]):
        if side != s1:                      # hop across the centre line
            continue
        for i in range(24):
            y, t = lerp(y0, y1, i / 24), lerp(t0, t1, i / 24)
            fine.append((P(y, t, side, off), N(y, t, side)))
    dist, start = 0.0, None
    for i in range(1, len(fine)):
        dist += (fine[i][0] - fine[i - 1][0]).length
        if start is None and dist >= gap:
            start, dist = i, 0.0
        elif start is not None and dist >= length:
            a, b, n = fine[start][0], fine[i][0], fine[i][1]
            w = (b - a).cross(n).normalized() * 0.00055
            mb.add([a - w, b - w, b + w, a + w], [(0, 1, 2, 3)], LIGHT, outward=lambda c, n=n: n)
            start, dist = None, 0.0


# ------------------------------------------------------------------- parts ---
def build_sole(mb):
    # (fraction of half width, height); z is offset by the toe spring
    half = [(0.0, 0.0), (0.90, 0.0), (0.985, 0.0035), (1.0, 0.012),
            (0.968, 0.0230), (0.970, 0.0252), (1.012, 0.0266), (1.012, 0.0310),
            (0.978, 0.0352)]
    n = len(half)
    rings = []
    for y in YS:
        w, cx, s = sole_half(y), centre_x(y), spring(y)
        ring = [Vector((cx + f * w, y, z + s)) for f, z in half]
        ring += [Vector((cx - f * w, y, z + s)) for f, z in half[:0:-1]]
        rings.append(ring)
    m = len(rings[0])
    verts = [v for r in rings for v in r]
    groups = {DARK: [], LIGHT: []}
    for j in range(len(rings) - 1):
        for i in range(m):
            a, b = j * m + i, j * m + (i + 1) % m
            stripe = i in (4, m - 1 - 4)          # the foxing pinstripe
            groups[DARK if stripe else LIGHT].append((a, b, b + m, a + m))
    for base in (0, (len(rings) - 1) * m):       # quad strip across each end
        for i in range(n - 1):
            a, b = i, i + 1
            groups[DARK if i == 4 else LIGHT].append((base + a, base + b, base + (m - b) % m, base + (m - a) % m))
    # weld as one shell for consistent normals, then assign materials by face
    start = len(mb.faces)
    mb.add(verts, groups[LIGHT] + groups[DARK], LIGHT)
    for k in range(len(mb.faces) - len(groups[DARK]), len(mb.faces)):
        assert k >= start
        mb.mats[k] = DARK


def build_upper(mb):
    k = len(TH)
    rings = [GRID[1][j] + GRID[-1][j][::-1] for j in range(len(YS))]
    verts = [v for r in rings for v in r]
    m = 2 * k
    faces = []
    for j in range(len(YS) - 1):
        for i in list(range(k - 1)) + list(range(k, m - 1)):
            faces.append((j * m + i, j * m + i + 1, (j + 1) * m + i + 1, (j + 1) * m + i))
    for base in (0, (len(YS) - 1) * m):
        for i in range(k - 1):
            faces.append((base + i, base + i + 1, base + m - 2 - i, base + m - 1 - i))
    mb.add(verts, faces, DARK, outward=outward)


def build_opening(mb):
    """Collar padding, lining and insole."""
    ids = [j for j, y in enumerate(YS) if opening(y) > 0.001]
    first, last = ids[0] - 1, ids[-1] + 1
    loop = [GRID[1][j][-1] for j in range(first, last + 1)]
    loop += [GRID[-1][j][-1] for j in range(last - 1, first, -1)]
    low = [Vector((centre_x(p.y) + (p.x - centre_x(p.y)) * 0.90, p.y * 0.97, 0.043)) for p in loop]

    def inward(c):
        return Vector((centre_x(c.y), min(0.02, max(-0.06, c.y)), c.z)) - c

    mb.add(*loft([loop, low]), mat=DARK, outward=inward)
    mb.add(low, [tuple(range(len(low)))], DARK, outward=lambda c: Vector((0, 0, 1)))

    pad = [j for j in range(first, last + 1) if YS[j] >= -0.032]
    path = [GRID[1][j][-1] for j in pad] + [GRID[-1][j][-1] for j in pad[-2::-1]]
    rings = []
    for i, p in enumerate(path):
        tan = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
        a = -inward(p)
        a.z = 0
        a = (a - tan * a.dot(tan)).normalized()
        b = tan.cross(a).normalized()
        e = min(1.0, min(i, len(path) - 1 - i) / 2)
        r = lerp(0.0022, 0.0056, e)
        rings.append([p + a * (math.cos(t) * r * 0.95) + b * (math.sin(t) * r)
                      for t in (q * math.tau / 8 for q in range(8))])
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=DARK)
    near = [v for ring in rings for v in ring if abs(v.y) < 0.012]
    clear = (min(v.x - centre_x(v.y) for v in near if v.x > 0)
             - max(v.x - centre_x(v.y) for v in near if v.x < 0))
    print(f"ankle clear width={clear:.4f}")
    assert clear >= 0.075, clear


def tongue_point(y, a):
    """a in [-1, 1] across the tongue; top face height."""
    half = max(0.015, min(opening(y) + 0.008, 0.033))
    half *= lerp(1.0, 0.80, smooth((y + 0.022) / 0.012))
    rise = 0.022 * smooth((y + 0.050) / 0.038)
    z = top_z(y) - 0.0015 + 0.0042 * (1 - a * a) + rise - 0.002 * a * a
    return Vector((centre_x(y) + a * half, y - 0.003 * (1 - a * a) * smooth((y + 0.02) / 0.01), z))


def build_tongue(mb):
    ys = [-0.090, -0.080, -0.065, -0.050, -0.038, -0.026, -0.016, -0.010]
    across = [-1, -0.6, 0, 0.6, 1]
    rings = []
    for y in ys:
        top = [tongue_point(y, a) for a in across]
        bottom = [tongue_point(y, a) - Vector((0, 0, 0.0045)) for a in across]
        rings.append(top + bottom[::-1])
    mb.add(*loft(rings, cap_start=True, cap_end=True), mat=DARK)


def build_throat(mb):
    def row(y, off):
        pts = [P(y, t, 1, off) for t in (68, 79)]
        pts += [S(y, 90, s) + Vector((0, 0, off)) for s in (1, -1)]
        return pts + [P(y, t, -1, off) for t in (79, 68)]

    ys = [-0.103, -0.096, -0.0885]
    top = [row(y, 0.0038) for y in ys]
    low = [row(y, -0.0004) for y in ys]
    mb.add(*loft(top, closed=False), mat=DARK, outward=outward)
    edge = [(0, i) for i in range(6)] + [(1, 5)] + [(2, i) for i in range(5, -1, -1)] + [(1, 0)]
    ring_top = [top[j][i] for j, i in edge]
    mid = sum(ring_top, Vector()) / len(ring_top)
    mb.add(*loft([ring_top, [low[j][i] for j, i in edge]]), mat=DARK, outward=lambda c: c - mid)


def build_overlays(mb):
    build_throat(mb)
    seam = [(-0.156, 2), (-0.160, 30), (-0.165, 62), (-0.168, 90)]
    stitches(mb, 1, [(*q, 1) for q in seam] + [(*q, -1) for q in seam[::-1]])
    for side in (1, -1):
        # eyestays along the lace opening
        ys = [-0.089, -0.075, -0.060, -0.045, -0.030, -0.018]
        patch(mb, side, [[(y, t) for t in (68, 79, 90)] for y in ys], 0.0022, DARK)
        stitches(mb, side, [(-0.018, 71), (-0.060, 71), (-0.102, 72)], 0.0033)
        # toe cap seam
        # vamp / quarter seam sweeping from the eyestay down to the sole
        stitches(mb, side, [(-0.106, 66), (-0.090, 42), (-0.068, 18), (-0.052, 3)])
        # heel counter
        stitches(mb, side, [(0.036, 4), (0.044, 40), (0.058, 70), (0.070, 80)])
        # sole-to-upper seam
        stitches(mb, side, [(-0.155, 7), (-0.052, 7), (0.033, 7)])
        # collar line
        stitches(mb, side, [(-0.018, 76), (0.015, 76), (0.048, 78)])
        # motif: two short slanted panels, separate, trapezoid shaped
        for yb0, yb1, yt0, yt1, t0, t1 in ((-0.047, -0.021, -0.028, -0.006, 15, 61),
                                           (-0.008, 0.018, 0.012, 0.035, 15, 55)):
            rows = []
            for i in range(4):
                f = i / 3
                t = lerp(t0, t1, f)
                a, b = lerp(yb0, yt0, f), lerp(yb1, yt1, f)
                rows.append([(a, t), ((a + b) / 2, t), (b, t)])
            patch(mb, side, rows, 0.0017, LIGHT)


def build_toe_cap(mb):
    ids = [j for j, y in enumerate(YS) if y <= -0.171]
    k = len(TH)
    rows = []
    for j in ids:
        rows.append([P(YS[j], TH[i], 1, 0.0013) for i in range(k)]
                    + [P(YS[j], TH[i], -1, 0.0013) for i in range(k - 1, -1, -1)])
    m = 2 * k
    verts = [v for r in rows for v in r]
    faces = []
    for j in range(len(rows) - 1):
        for i in list(range(k - 1)) + list(range(k, m - 1)):
            faces.append((j * m + i, j * m + i + 1, (j + 1) * m + i + 1, (j + 1) * m + i))
    for i in range(k - 1):
        faces.append((i, i + 1, m - 2 - i, m - 1 - i))
    edge = rows[-1][:k] + rows[-1][k + 1:]        # rear edge skirt
    low = [P(-0.171, TH[i], 1, -0.0004) for i in range(k)]
    low += [P(-0.171, TH[i], -1, -0.0004) for i in range(k - 2, -1, -1)]
    mb.add(verts, faces, DARK, outward=outward)
    mb.add(*loft([edge, low], closed=False), mat=DARK, outward=lambda c: Vector((0, 1, 0.3)))


def build_laces(mb):
    rows = [-0.091, -0.075, -0.059, -0.043, -0.028]
    eye = {s: [P(y, 81, s, 0.0042) for y in rows] for s in (1, -1)}
    for side in (1, -1):
        for y in rows:
            c, n = P(y, 81, side, 0.0022), N(y, 81, side)
            a = n.orthogonal().normalized()
            b = n.cross(a)
            ring = [[c + n * h + (a * math.cos(t) + b * math.sin(t)) * r
                     for t in (i * math.tau / 6 for i in range(6))]
                    for r, h in ((0.0039, -0.0008), (0.0034, 0.0014))]
            mb.add(*loft(ring, cap_end=True), mat=LIGHT, outward=lambda q, c=c, n=n: q - c + n * 0.002)

    def strand(p, q, lift):
        mid_y = (p.y + q.y) / 2
        z = tongue_point(mid_y, 0).z + 0.0035 + lift
        c1 = Vector((lerp(p.x, q.x, 0.28), lerp(p.y, q.y, 0.28), z))
        c2 = Vector((lerp(p.x, q.x, 0.72), lerp(p.y, q.y, 0.72), z))
        ribbon(mb, bezier(p, c1, c2, q, 5), 0.0068, 0.0028, LIGHT)

    strand(eye[1][0], eye[-1][0], 0.0)
    for i in range(len(rows) - 1):
        strand(eye[1][i], eye[-1][i + 1], 0.0022)
        strand(eye[-1][i], eye[1][i + 1], 0.0)

    # bow tied at the top row
    y = rows[-1]
    knot = Vector((centre_x(y), y - 0.001, tongue_point(y, 0).z + 0.0048))
    ribbon(mb, [knot + Vector((dx, 0, dz)) for dx, dz in
                ((-0.0065, -0.001), (-0.0035, 0.0018), (0.0035, 0.0018), (0.0065, -0.001))],
           0.0095, 0.0055, LIGHT)
    for s in (1, -1):
        def v(x, dy, z, s=s):
            return knot + Vector((s * x, dy, z))

        loop = bezier(knot, v(0.020, -0.018, 0.004), v(0.046, -0.006, -0.006),
                      v(0.033, 0.004, -0.008), 6)
        loop += bezier(v(0.033, 0.004, -0.008), v(0.020, 0.008, -0.007),
                       v(0.008, 0.004, -0.001), knot, 3)[1:]
        ribbon(mb, loop, 0.0062, 0.0026, LIGHT)
        end = [knot, v(0.014, -0.012, 0.001), P(y - 0.016, 80, s, 0.005),
               P(y - 0.024, 60, s, 0.0055)]
        ribbon(mb, bezier(*end, 5), 0.0060, 0.0026, LIGHT, up=Vector((s, 0, 1)).normalized())


def build_heel_tab(mb):
    top = GRID[1][-1][-1]
    pts = bezier(top + Vector((0, -0.001, -0.014)), top + Vector((0, 0.008, 0.004)),
                 top + Vector((0, 0.003, 0.016)), top + Vector((0, -0.007, 0.000)), 7)
    ribbon(mb, pts, 0.017, 0.0035, DARK, up=Vector((0, 1, 0)))
    # back seam strip over the heel
    j = len(YS) - 1
    for dx in (-0.0075, 0.0075):
        for a in range(1, 11):
            z = lerp(z_base(Y_HEEL) + 0.004, top.z - 0.014, a / 11)
            k = max(0, min(len(TH) - 2, sum(GRID[1][j][i].z <= z for i in range(len(TH))) - 1))
            p0, p1 = GRID[1][j][k], GRID[1][j][k + 1]
            y = lerp(p0.y, p1.y, (z - p0.z) / (p1.z - p0.z)) + 0.0005
            mb.add([(dx - 0.0006, y, z - 0.0026), (dx + 0.0006, y, z - 0.0026),
                    (dx + 0.0006, y, z + 0.0026), (dx - 0.0006, y, z + 0.0026)],
                   [(0, 1, 2, 3)], LIGHT, outward=lambda c: Vector((0, 1, 0)))


def build_shoe():
    mb = MeshBuilder()
    build_sole(mb)
    build_upper(mb)
    build_opening(mb)
    build_tongue(mb)
    build_toe_cap(mb)
    build_overlays(mb)
    build_laces(mb)
    build_heel_tab(mb)
    return mb


def build_shoes(foot_x):
    mats = [material("AVM_ShoeDark", "1D1D20", 0.72, 0.3),
            material("AVM_ShoeLight", "DDD6CD", 0.68, 0.2)]
    base = build_shoe()
    base.verts = [v + Vector((-foot_x, 0, 0)) for v in base.verts]
    right = base.to_object("AV_Shoe_R", mats, 42)
    mirrored = MeshBuilder()
    mirrored.verts = [Vector((-v.x, v.y, v.z)) for v in base.verts]
    mirrored.faces = [f[::-1] for f in base.faces]
    mirrored.mats = list(base.mats)
    left = mirrored.to_object("AV_Shoe_L", mats, 42)
    return left, right


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--foot-x", type=float, default=0.12)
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
    assert len(left.data.vertices) == len(right.data.vertices)
    for a, b in zip(left.data.vertices, right.data.vertices):
        assert (a.co - Vector((-b.co.x, b.co.y, b.co.z))).length < 1e-7
    assert total <= 8000, total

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
