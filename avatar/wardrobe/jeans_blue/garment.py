"""Straight blue jeans. Heights and widths are tuned in metres on the avatar body; refit to another body
with clothes.py --refit (see avatar/docs/CLOTHES.md)."""
import math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from wardrobe import *

P = dict(
    waist_front=1.022, waist_back=1.044, split_z=0.858, jeans_ease=0.0095,
    hem_front=0.118, hem_back=0.101, jeans_px=2048,
)
LICENCE = "LicenseRef-Avatar-Project"     # licence not chosen yet


RING = 72                                                    # jeans pelvis ring


HALF = RING // 2


GUS = 12                                                     # gusset segments between front and back centre


LEG = HALF + GUS                                             # verts round one leg (48)


LEG_R = ((0.04, 0.0755), (0.12, 0.0740), (0.22, 0.0710), (0.34, 0.0710), (0.46, 0.0735), (0.55, 0.0755),
         (0.66, 0.0825), (0.76, 0.0900), (0.86, 0.0950))


def leg_phi(k):
    return math.radians(-45 + 7.5 * k)


def leg_rows():
    z, out = P["split_z"], []
    for lo, step in ((0.62, 0.022), (0.56, 0.015), (0.42, 0.0115), (0.25, 0.019), (0.0, 0.0105)):
        while z > lo + step * 0.5 and z > 0.085:
            z -= step
            out.append(z)
    n = len(out)
    top = P["split_z"]
    return [(top - zz) / (top - out[-1]) for zz in out], n


# Folds as separate arcs, never rings: (height, centre angle, angular half width, depth, thickness, tilt).
# Angles in degrees round the leg: 0 front, 90 outer side, 180 back, 270 inseam. Tilt is metres per 90 degrees.
# Below the shin, three per leg: a deep break over the instep, a softer one above it, a small one at the heel.
STACKS = {
    1: ((0.146, 8, 72, 0.0135, 0.0175, 0.016), (0.224, -28, 62, 0.0068, 0.0200, -0.022),
        (0.134, 182, 55, 0.0036, 0.0150, 0.008)),
    -1: ((0.156, -14, 68, 0.0125, 0.0185, -0.018), (0.248, 34, 60, 0.0062, 0.0210, 0.020),
         (0.142, 174, 52, 0.0034, 0.0150, -0.006)),
}
KNEE = {
    1: ((0.512, 178, 62, 0.0105, 0.0170, 0.030), (0.505, 22, 62, 0.0085, 0.0210, 0.042)),
    -1: ((0.498, 184, 58, 0.0100, 0.0170, -0.028), (0.538, 6, 58, 0.0078, 0.0210, -0.038)),
}
# The straight leg below the knee: (height, x of the axis, front line y, back line y, girth)
LOWER = ((0.09, 0.1910, -0.0420, 0.1275, 0.535), (0.14, 0.1880, -0.0410, 0.1245, 0.528),
         (0.20, 0.1815, -0.0380, 0.1228, 0.520), (0.28, 0.1730, -0.0390, 0.1212, 0.518),
         (0.34, 0.1665, -0.0430, 0.1192, 0.520), (0.42, 0.1565, -0.0520, 0.1110, 0.522),
         (0.50, 0.1480, -0.0650, 0.0980, 0.522))
# girths are in the design frame; on the body of contract 1.0.0 they come out about 6 cm smaller


def tube(z):
    """Axis (x, y) and half width and depth of the leg at height z."""
    zs = [r[0] for r in LOWER]
    x, front, back, girth = (float(np.interp(z, zs, [r[i] for r in LOWER])) for i in (1, 2, 3, 4))
    b = (back - front) / 2
    a = girth / math.pi - b                                   # an ellipse of that girth, near enough
    return np.array((x, (front + back) / 2)), a, b


def folds_leg(side, phi, z):
    """Radial displacement (m) of the big folds on one leg."""
    deg = math.degrees(phi) % 360

    def off(c):
        return (deg - c + 180) % 360 - 180

    def ang(c, w):
        return math.exp(-(off(c) / w) ** 2)

    def ridge(dz, amp, s):
        return amp * (math.exp(-(dz / s) ** 2) - 0.6 * math.exp(-((dz + 1.7 * s) / s) ** 2))
    d = 0.0
    for zc, c, width, amp, s, tilt in STACKS[side] + KNEE[side]:
        d += ridge(z - (zc + tilt * off(c) / 90), amp, s) * ang(c, width)
    # hip whiskers radiating from the crotch
    for i, (zc, slope, amp) in enumerate(((0.845, 0.050, 0.0042), (0.805, 0.075, 0.0035), (0.755, 0.095, 0.0028))):
        t = ((deg + 45) % 360) / 100.0                     # 0 at the centre front, 1.3 towards the outer seam
        if t < 1.8:
            d += ridge(z - (zc - slope * (1 - t) - 0.008 * i * side), amp, 0.012) * ang(5, 62)
    # under the seat and the inner thigh
    d += ridge(z - (0.815 + 0.018 * math.sin(phi)), 0.0055, 0.016) * ang(185, 60)
    d += ridge(z - (0.765 + 0.04 * math.cos(phi + side)), 0.0032, 0.02) * ang(285, 70)
    return d


def build_jeans(body, shoes):
    m = Mesh()
    split = P["split_z"]
    ease = P["jeans_ease"]
    assert split < body.crotch - 0.02, "split_z must sit under the body crotch"

    def pelvis_point(j, z):
        sec = body.section(z)
        sec = sec[np.abs(sec[:, 0]) < 0.24]
        hull = hull2d(sec)
        c = np.array((0.0, (sec[:, 1].min() + sec[:, 1].max()) / 2))
        th = math.radians(j * 360 / RING)
        d = np.array((math.sin(th), -math.cos(th)))
        e = ease - 0.0055 * float(sm(0.95, 1.0, z))        # the waistband sits close, under any upper layer
        front = max(0.0, math.cos(th)) ** 2
        e += 0.009 * front * math.exp(-((z - 0.925) / 0.045) ** 2)          # room at the fly for sitting
        r = ray_radius(hull, c, d) + e
        return np.array((c[0] + d[0] * r, c[1] + d[1] * r, z))

    ztop = lambda j: P["waist_front"] + (P["waist_back"] - P["waist_front"]) * (1 - math.cos(math.radians(j * 360 / RING))) / 2
    # pelvis rows as drop below the waist top (None = fraction of the remaining height)
    drops = [0.0, 0.007, 0.0215, 0.036, 0.043]
    n_rest = 9
    grid = []
    for r in range(len(drops) + n_rest):
        row = []
        for j in range(HALF + 1):
            top = ztop(j)
            if r < len(drops):
                z = top - drops[r]
            else:
                t = (r - len(drops) + 1) / n_rest
                z = (top - drops[-1]) * (1 - t) + split * t
            p = pelvis_point(j, z)
            if j in (0, HALF):
                p[0] = 0.0
            row.append(p)
        grid.append(row)
    nrow = len(grid)
    ids = []
    for row in grid:
        left = [m.add(p) for p in row]
        right = [left[0]] + [m.add(p * (-1, 1, 1)) for p in row[1:-1]] + [left[-1]]
        ids.append((left, right))

    # gusset: front centre -> back centre through the crotch (index order back -> front, as in the leg ring)
    p0, pb = grid[-1][0], grid[-1][HALF]
    gus = []
    for i in range(1, GUS):
        t = i / GUS
        y = pb[1] + (p0[1] - pb[1]) * t
        gus.append(m.add((0.0, y, split - 0.012 * math.sin(math.pi * t))))

    # leg centre line, smoothed from the body sections
    ts, nleg = leg_rows()
    zs = np.linspace(0.05, split, 40)
    cen = []
    for z in zs:
        s = body.section(z)
        s = s[(s[:, 0] > 0.004) & (s[:, 0] < 0.33)]
        cen.append(((s[:, 0].min() + s[:, 0].max()) / 2, (s[:, 1].min() + s[:, 1].max()) / 2))
    cen = np.array(cen)
    fx = np.polyfit(zs, cen[:, 0], 3)
    fy = np.polyfit(zs, cen[:, 1], 4)

    def centre(z):
        w = float(sm(0.30, 0.09, z))                      # over the shoe the tube centres on the ankle
        return np.array((np.polyval(fx, z) * (1 - w) + 0.190 * w,
                         np.polyval(fy, z) * (1 - w) + (-0.020) * w))

    hulls = {}

    def leg_point(k, z, side):
        phi = leg_phi(k)
        zz = max(z, 0.06)
        key = round(zz / 0.006) * 0.006
        if key not in hulls:
            s = body.section(key)
            hulls[key] = hull2d(s[(s[:, 0] > 0.004) & (s[:, 0] < 0.33)])
        c = centre(zz)
        d = np.array((math.sin(phi), -math.cos(phi)))
        r_body = ray_radius(hulls[key], c, d) + ease
        rf = float(interp(z, LEG_R))
        r = max(rf, r_body)
        low = float(sm(0.57, 0.48, z))                        # below the knee the cloth hangs, it does not follow
        if low > 0:
            ct, ha, hb = tube(z)
            rt = 1 / math.hypot(d[0] / ha, d[1] / hb)
            c = c * (1 - low) + ct * low
            r = r * (1 - low) + rt * low
        r += folds_leg(side, phi, z)
        x, y = c[0] + d[0] * r, c[1] + d[1] * r
        return np.array((side * max(x, 0.0035 + 0.004 * float(sm(0.80, 0.55, z))), y, z))

    legs = {}
    for side, half in ((1, 0), (-1, 1)):
        left_top = ids[-1][half]
        top = [None] * LEG
        for k in range(HALF + 1):
            top[k] = left_top[k]
        for i, g in enumerate(gus):
            top[HALF + 1 + i] = g
        rows = [top]
        for ri, t in enumerate(ts):
            row = []
            for k in range(LEG):
                phi = leg_phi(k)
                zhem = P["hem_front"] * (1 + math.cos(phi)) / 2 + P["hem_back"] * (1 - math.cos(phi)) / 2
                zhem += 0.004 * math.sin(3 * phi + side)
                z = split + (zhem - split) * t
                p = leg_point(k, z, side)
                w = float(sm(0.0, 0.10, split - z))        # blend from the pelvis split shape into the tube
                if w < 1:
                    base = m.co[top[k]]
                    p = base * (1 - w) + p * w
                    p[2] = z + (base[2] - split) * (1 - w)
                row.append(m.add(p))
            rows.append(row)
        legs[side] = rows

    # UV: one island per side, metres. u runs round (0 at the inseam), v down from the waist
    def arcs(row_pts, closed):
        a = [0.0]
        for p, q in zip(row_pts, row_pts[1:] + (row_pts[:1] if closed else [])):
            a.append(a[-1] + float(np.linalg.norm(q - p)))
        return a

    order = list(range(LEG - GUS // 2, LEG)) + list(range(0, LEG - GUS // 2))     # starts at the inseam (k=42)
    info = {}
    for side, isl, half in ((1, "legL", 0), (-1, "legR", 1)):
        rows = legs[side]
        # v: cumulative length down the outer seam (column 18)
        vacc = [0.0]
        for r in range(1, nrow):
            vacc.append(vacc[-1] + float(np.linalg.norm(m.co[ids[r][half][18]] - m.co[ids[r - 1][half][18]])))
        for r in range(1, len(rows)):
            vacc.append(vacc[-1] + float(np.linalg.norm(m.co[rows[r][18]] - m.co[rows[r - 1][18]])))
        uvmap = {}                                           # (row, k) -> (u, v); k as in the leg ring
        for r in range(nrow - 1):
            pts = [m.co[ids[r][half][j]] for j in range(HALF + 1)]
            a = arcs(pts, False)
            for j in range(HALF + 1):
                uvmap[(r, j)] = a[j] - a[18]
        for r, row in enumerate(rows):
            a = arcs([m.co[row[k]] for k in order], True)
            i18 = order.index(18)
            for n, k in enumerate(order):
                uvmap[(nrow - 1 + r, k)] = a[n] - a[i18]
            uvmap[(nrow - 1 + r, "wrap")] = a[LEG] - a[i18]
        # pieces of the split row that the wrap needs
        Vm = lambda r: -vacc[r]
        for r in range(nrow - 1):
            for j in range(HALF):
                q = [ids[r][half][j], ids[r][half][j + 1], ids[r + 1][half][j + 1], ids[r + 1][half][j]]
                uv = [(uvmap[(r, j)], Vm(r)), (uvmap[(r, j + 1)], Vm(r)),
                      (uvmap[(r + 1, j + 1)] if r + 1 < nrow - 1 else uvmap[(nrow - 1, j + 1)], Vm(r + 1)),
                      (uvmap[(r + 1, j)] if r + 1 < nrow - 1 else uvmap[(nrow - 1, j)], Vm(r + 1))]
                if side < 0:
                    uv = [(-u, v) for u, v in uv]
                else:
                    q, uv = q[::-1], uv[::-1]
                m.face(q, uv, isl)
        for r in range(len(rows) - 1):
            R = nrow - 1 + r
            for k in range(LEG):
                k1 = (k + 1) % LEG
                wrap = k1 == order[0]
                u = [uvmap[(R, k)], uvmap[(R, "wrap")] if wrap else uvmap[(R, k1)],
                     uvmap[(R + 1, "wrap")] if wrap else uvmap[(R + 1, k1)], uvmap[(R + 1, k)]]
                q = [rows[r][k], rows[r][k1], rows[r + 1][k1], rows[r + 1][k]]
                uv = [(u[0], Vm(R)), (u[1], Vm(R)), (u[2], Vm(R + 1)), (u[3], Vm(R + 1))]
                if side < 0:
                    uv = [(-a, v) for a, v in uv]
                else:
                    q, uv = q[::-1], uv[::-1]
                m.face(q, uv, isl)
        info[isl] = dict(uvmap=uvmap, vacc=vacc, rows=rows, half=half, side=side,
                         ids=[ids[r][half] for r in range(nrow - 1)])

    # iron the pelvis, seat and upper thigh, never the folds lower down
    w = np.zeros(len(m.co))
    for i, p in enumerate(m.co):
        if 0.80 < p[2] < 0.985:
            w[i] = 0.45 * float(sm(0.78, 0.84, p[2]))
        if abs(p[0]) < 0.06 and 0.76 < p[2] < 0.93:
            w[i] = 0.5
    relax(m, body, 0.006, 12, weight=w)

    loops, nb = loops_of(m)
    nrm = m.normals()
    waist = max(loops, key=lambda l: np.mean([m.co[i][2] for i in l]))
    lips = []
    lips.append(band(m, waist, "lip", (0.0, 0.0), [(0.0025, -0.0012), (0.0015, -0.003), (-0.012, -0.0035)], nrm, nb))
    v = 0.04
    for l in loops:
        if l is waist:
            continue
        lips.append(band(m, l, "lip", (0.0, v), [(0.003, 0.0022), (0.007, 0.0008), (0.0045, -0.0028),
                                                 (-0.022, -0.004)], nrm, nb))
        v += 0.04
    # collide the finished hems with the sneakers: radially out of the shoe, the inner lip less than the outer face
    inner = {i for rings, _ in lips[1:] for ring in rings[3:] for i in ring}
    for _ in range(2):
        for i, p in enumerate(m.co):
            if p[2] > 0.16:
                continue
            side = 1 if p[0] > 0 else -1
            c = centre(p[2])
            for dz in (-0.006, 0.0, 0.006):
                o = Vector((side * c[0], c[1], m.co[i][2] + dz))
                d = Vector((m.co[i][0] - o.x, m.co[i][1] - o.y, 0))
                r = d.length
                d.normalize()
                hit = shoes[side].ray_cast(o + d * 0.3, -d, 0.3)[0]
                need = (hit - o).dot(d) + (0.0045 if i in inner else 0.0095) if hit else 0
                if need > r:
                    m.co[i] = np.array((o.x + d.x * need, o.y + d.y * need, m.co[i][2]))
                    r = need
    # no vertex inside the skin, the turned-in edges of hems and bindings included
    for i, p in enumerate(m.co):
        q, n, _, _ = body.bvh.find_nearest(Vector(p))
        if (Vector(p) - q).dot(n) < 0.0006:
            m.co[i] = np.array(q + n * 0.0006)
    info["rows_pelvis"] = nrow
    info["centre"] = centre
    info["ztop"] = ztop
    return m, info


POCKET = ((-0.064, 0.0), (0.0, 0.004), (0.064, 0.0), (0.058, -0.104), (0.0, -0.142), (-0.058, -0.104))


def lift_over(m, patch, faces, tree, clear=0.0034):
    """Move a back patch outwards (+y) until the cloth beneath stays `clear` under every part of its faces."""
    at = {v: n for n, v in enumerate(patch)}
    steps = np.linspace(0, 1, 7)
    for _ in range(4):
        push = np.zeros(len(patch))
        for f in faces:
            a, b, c, d = (m.co[v] for v in f)
            for u in steps:
                for w in steps:
                    p = (a * (1 - u) + b * u) * (1 - w) + (d * (1 - u) + c * u) * w
                    q = tree.ray_cast(Vector((p[0], 0.5, p[2])), Vector((0, -1, 0)), 0.6)[0]
                    if q is None:
                        continue
                    for v in f:
                        push[at[v]] = max(push[at[v]], q[1] + clear - p[1])
        if push.max() <= 1e-5:
            break
        for v, h in zip(patch, push):
            m.co[v] = m.co[v] + np.array((0.0, h, 0.0))


def jeans_extras(m, info):
    """Back pockets (raised patches), belt loops and the waist button, all conformed to the jeans."""
    tree = BVHTree.FromPolygons([Vector(p) for p in m.co], m.faces)
    # back pockets: 6 x 6 patch + rim skirt
    for n, side in enumerate((1, -1)):
        cx, top, tilt = side * 0.087, 0.956, math.radians(-5 * side)
        def outline(u, v):                                    # u -1..1 across, v 0..1 down
            half = 0.064 - 0.006 * min(v / 0.73, 1)
            x = u * half
            bottom = -0.104 - 0.038 * (1 - abs(u))
            z = (0.004 * (1 - abs(u))) * (1 - v) + bottom * v
            return (cx + x * math.cos(tilt) - z * math.sin(tilt), top + x * math.sin(tilt) + z * math.cos(tilt))
        us = [-1, -0.9, -0.5, 0, 0.5, 0.9, 1]
        vs = [0, 0.07, 0.3, 0.52, 0.73, 0.93, 1]
        grid, uvg = [], []
        for v in vs:
            row, ur = [], []
            for u in us:
                x, z = outline(u, v)
                p = surf_point(tree, x, z, back=True, off=0.0032)
                row.append(m.add(p))
                ur.append((u * 0.064 + 0.07 + n * 0.16, -v * 0.142))
            grid.append(row); uvg.append(ur)
        for r in range(len(vs) - 1):
            for c in range(len(us) - 1):
                q = [grid[r][c], grid[r][c + 1], grid[r + 1][c + 1], grid[r + 1][c]]
                uv = [uvg[r][c], uvg[r][c + 1], uvg[r + 1][c + 1], uvg[r + 1][c]]
                # camera behind: +x is to the viewer's left
                m.face(q, uv, "pocket")
        lift_over(m, [i for row in grid for i in row],
                  [[grid[r][c], grid[r][c + 1], grid[r + 1][c + 1], grid[r + 1][c]]
                   for r in range(len(vs) - 1) for c in range(len(us) - 1)], tree)
        ring = grid[0] + [row[-1] for row in grid[1:]] + grid[-1][::-1][1:] + [row[0] for row in grid[::-1][1:-1]]
        ruv = uvg[0] + [row[-1] for row in uvg[1:]] + uvg[-1][::-1][1:] + [row[0] for row in uvg[::-1][1:-1]]
        low = []
        for i in ring:
            q, nn, _, _ = tree.find_nearest(Vector(m.co[i]))
            low.append(m.add(np.array(q) - np.array(nn) * 0.0004))
        for k in range(len(ring)):
            k1 = (k + 1) % len(ring)
            sh = lambda t: (t[0] * 1.02 - 0.02 * (0.07 + n * 0.16), t[1] * 1.02 + 0.0015)
            m.face([ring[k1], ring[k], low[k], low[k1]], [ruv[k1], ruv[k], sh(ruv[k]), sh(ruv[k1])], "pocket")
    # belt loops
    ztop = info["ztop"]
    for n, deg in enumerate((37, -37, 122, -122, 180)):
        th = math.radians(deg)
        j = (deg % 360) * RING / 360
        top = ztop(j)
        prof = ((top + 0.001, 0.0003), (top - 0.003, 0.0013), (top - 0.022, 0.0017), (top - 0.043, 0.0015),
                (top - 0.047, 0.0004))
        d = Vector((math.sin(th), -math.cos(th), 0))
        t = Vector((math.cos(th), math.sin(th), 0))
        rows = []
        for z, off in prof:
            row = []
            for s, extra in ((-0.0062, 0.0), (-0.0045, 1.0), (0.0045, 1.0), (0.0062, 0.0)):
                o = Vector((0, 0.0, z)) + t * s
                hit, nn, _, _ = tree.ray_cast(o + d * 0.4, -d, 0.4)
                q = np.array(hit) + np.array(d) * (off * (0.35 + 0.65 * extra))
                row.append(m.add(q))
            rows.append(row)
        for r in range(len(prof) - 1):
            for c in range(3):
                q = [rows[r][c], rows[r + 1][c], rows[r + 1][c + 1], rows[r][c + 1]]
                u0, us = 0.34 + n * 0.022, (0, 0.002, 0.011, 0.013)
                uv = [(u0 + us[c], -prof[0][0] + prof[r][0]), (u0 + us[c], -prof[0][0] + prof[r + 1][0]),
                      (u0 + us[c + 1], -prof[0][0] + prof[r + 1][0]), (u0 + us[c + 1], -prof[0][0] + prof[r][0])]
                m.face(q, uv, "loop")
    # button
    z = ztop(0) - 0.0245
    c = surf_point(tree, 0.0, z, off=0.0004)
    rings = []
    for rad, lift in ((0.0095, 0.0), (0.0085, 0.0009), (0.005, 0.0013)):       # laid on the denim, not a flat disc
        rings.append([m.add(surf_point(tree, rad * math.cos(a), z + rad * math.sin(a), off=0.0003 + lift))
                      for a in np.linspace(0, 2 * math.pi, 12, endpoint=False)])
    mid = m.add(surf_point(tree, 0.0, z, off=0.0015))
    buv = lambda i: (0.52 + m.co[i][0] - c[0], -0.02 + m.co[i][2] - c[2])
    for a, b in zip(rings, rings[1:]):
        for k in range(12):
            q = [a[k], a[(k + 1) % 12], b[(k + 1) % 12], b[k]]
            m.face(q, [buv(i) for i in q], "button")
    for k in range(12):
        q = [rings[-1][k], rings[-1][(k + 1) % 12], mid]
        m.face(q, [buv(i) for i in q], "button")


def after_refit(m, base):
    """Another body bends the denim differently under the patches: lift the back pockets clear again.
    The extras start with two pockets, each a 7 x 7 patch followed by its 24 rim vertices."""
    tree = BVHTree.FromPolygons([Vector(p) for p in m.co[:base[0]]], m.faces[:base[1]])
    for n in (0, 1):
        g = [[base[0] + n * 73 + r * 7 + c for c in range(7)] for r in range(7)]
        lift_over(m, [v for row in g for v in row],
                  [[g[r][c], g[r][c + 1], g[r + 1][c + 1], g[r + 1][c]] for r in range(6) for c in range(6)], tree)


def paint_jeans(jm, ji, trees):
    co = np.array(jm.co)
    fold = np.array([folds_leg(1 if p[0] >= 0 else -1,
                               math.atan2(abs(p[0]) - ji["centre"](p[2])[0], -(p[1] - ji["centre"](p[2])[1])), p[2])
                     if p[2] < 0.93 else 0.0 for p in co])
    A = Atlas(jm, P["jeans_px"], [vertex_ao(jm, trees), fold], rgb("2A3A57"))
    U, V, pos = A.U, A.V, A.pos
    x, y, z = np.abs(pos[..., 0]), pos[..., 1], pos[..., 2]
    fold = A.attr[..., 1]
    cloth = A.mask("legL") | A.mask("legR") | A.mask("lip") | A.mask("pocket") | A.mask("loop")

    # weave: stylised 3/1 twill, slubs and grain (pitch >= 5 texels so it does not alias)
    pitch = max(5.5 * A.mpx, 0.0036)
    tw = np.sin(2 * math.pi * (U * 0.83 + V * 0.56) / pitch + 0.8 * noise(U, V, 0.02, 0.02, 1))
    warp = noise(U, V, 0.0022, 0.035, 2)
    weft = noise(U, V, 0.05, 0.0024, 3)
    grain = noise(U, V, 1.6 * A.mpx, 1.6 * A.mpx, 4)
    blot = noise(U, V, 0.07, 0.10, 5)
    A.H += 0.00008 * tw + 0.00007 * warp + 0.00005 * grain
    A.C *= (1 + 0.030 * tw + 0.045 * warp + 0.030 * weft + 0.045 * grain + 0.05 * blot)[..., None]

    # wash: lighter front of thighs, knees and seat
    zz = np.linspace(0.05, 1.06, 80)
    cc = np.array([ji["centre"](min(v, 0.86)) for v in zz])
    cx, cy = np.interp(z, zz, cc[:, 0]), np.interp(z, zz, cc[:, 1])
    phi = np.degrees(np.arctan2(x - cx, -(y - cy)))
    g = lambda v, s: np.exp(-(v / s) ** 2)
    front = g(phi - 8, 58)
    fade = (1.04 * g(z - 0.70, 0.15) * front + 0.92 * g(z - 0.50, 0.065) * g(phi, 55)
            + 0.55 * g(z - 0.885, 0.065) * g(np.abs(phi) - 180, 70) + 0.30 * g(z - 0.33, 0.12) * front)
    fade *= 0.82 + 0.18 * noise(U, V, 0.012, 0.09, 6) + 0.12 * warp
    fade += np.clip(fold / 0.006, 0, 1) * 0.34
    knee = np.exp(-((z - 0.51) / 0.075) ** 2)                 # the knee folds are geometry only
    fade -= np.clip(fold / 0.006, 0, 1) * 0.34 * knee
    A.C += (rgb("57698A") - A.C) * (np.clip(fade, 0, 1) * 0.55 * cloth)[..., None]
    A.C *= (1 - 0.14 * np.clip(-fold / 0.004, 0, 1) * (1 - knee))[..., None]

    # small creases, only where jeans crease
    zone = (0.4 * g(z - 0.165, 0.06)
            + 0.7 * g(z - 0.83, 0.045) * g(phi, 75) + 0.5 * g(z - 0.82, 0.03))
    cr = noise(U + 0.25 * V, V + 0.012 * noise(U, V, 0.03, 0.03, 8), 0.045, 0.0085, 7)
    cr = np.sign(cr) * np.abs(cr) ** 1.6
    A.H += (0.0018 * np.clip(zone, 0, 1) * cr * cloth).astype(np.float32)
    A.C *= (1 + 0.10 * np.clip(zone, 0, 1) * cr)[..., None]

    grey = (A.C @ np.array((0.2126, 0.7152, 0.0722), A.C.dtype))[..., None]
    A.C += (grey - A.C) * (0.12 * cloth)[..., None]            # a calmer blue
    thread, wear = rgb("625D59"), rgb("647A9C")          # thread near the value of faded denim
    drop_band = 0.040

    def tack(name, p, q):                                     # bartack: a short dense bar, 8 to 12 mm
        A.stitch(name, [p, q], (0,), thread, dash=0.0009, gap=0.00022, width=0.0011, height=0.0005)
    for isl in ("legL", "legR"):
        I = ji[isl]
        uvmap, vacc, rows, nrow = I["uvmap"], I["vacc"], I["rows"], ji["rows_pelvis"]
        sgn = I["side"]

        def column(k):
            out = []
            if k <= HALF:
                out += [(jm.co[I["ids"][r][k]][2], uvmap[(r, k)], -vacc[r]) for r in range(nrow - 1)]
            out += [(jm.co[rows[r][k]][2], uvmap[(nrow - 1 + r, k)], -vacc[nrow - 1 + r])
                    for r in range(len(rows))]
            return out

        def at(k, zv):
            """uv at ring column k (fractional) and height zv; leg columns use the whole column."""
            def one(kk):
                c = column(kk)[::-1]
                zs_ = [t[0] for t in c]
                return np.array((np.interp(zv, zs_, [t[1] for t in c]), np.interp(zv, zs_, [t[2] for t in c])))
            a, b = int(math.floor(k)), int(math.ceil(k))
            p = one(a) * (b - k if b != a else 1) + (one(b) * (k - a) if b != a else 0)
            return (p[0] * (1 if sgn > 0 else -1), p[1])

        flip = lambda t: (t[1] if sgn > 0 else -t[1], t[2])
        outseam = [flip(t) for t in column(18)]
        A.seam(isl, outseam, wear=wear)
        A.stitch(isl, outseam[:len(outseam) // 3], (0.0058 * sgn,), thread)
        for edge in ([flip((0, uvmap[(nrow - 1 + r, 42)], -vacc[nrow - 1 + r])) for r in range(len(rows))],
                     [flip((0, uvmap[(nrow - 1 + r, "wrap")], -vacc[nrow - 1 + r])) for r in range(len(rows))]):
            A.seam(isl, edge, wear=wear)
        centre_front = [flip(t) for t in column(0)[:nrow - 1]]
        centre_back = [flip(t) for t in column(HALF)[:nrow - 1]]
        A.seam(isl, centre_front, height=0.0007)
        A.seam(isl, centre_back, wear=wear)
        A.stitch(isl, centre_back, (0.006 * sgn, -0.006 * sgn), thread)

        ring = lambda d, k0=0, k1=HALF: [at(k, ji["ztop"](k) - d) for k in np.arange(k0, k1 + 0.01, 1.0)]
        # waistband: its lower seam and two rows of stitching
        A.seam(isl, ring(drop_band + 0.001), height=0.0006, width=0.002, dark=0.4)
        A.stitch(isl, ring(0.0045), (0,), thread)
        A.stitch(isl, ring(drop_band - 0.0045), (0,), thread)
        A.stitch(isl, ring(drop_band + 0.0065), (0,), thread)
        # yoke
        yoke = [at(k, ji["ztop"](k) - d) for k, d in ((36, 0.098), (32, 0.088), (27, 0.074), (22, 0.063), (18, 0.058))]
        A.seam(isl, yoke, wear=wear)
        A.stitch(isl, yoke, (0.0055, -0.0055), thread)
        # front scoop pocket
        scoop = [at(k, ji["ztop"](k) - d) for k, d in ((7.0, 0.042), (7.4, 0.066), (8.6, 0.091), (10.8, 0.110),
                                                        (14.0, 0.121), (18.0, 0.126))]
        scoop = smooth_line(scoop)
        A.seam(isl, scoop, height=0.0016, width=0.0035, dark=0.55, wear=wear)
        A.stitch(isl, scoop, (-0.0052 * sgn, -0.0098 * sgn), thread)
        for k, d in ((7.0, 0.050), (16.6, 0.1245)):           # both ends of the pocket mouth
            a_, b_ = at(k, ji["ztop"](k) - d), at(k + 1.4, ji["ztop"](k + 1.4) - d - 0.002)
            tack(isl, a_, b_)
        if sgn < 0:                                            # coin pocket, wearer's right
            coin = [at(k, ji["ztop"](k) - d) for k, d in ((9.0, 0.047), (9.2, 0.098), (13.2, 0.104), (13.6, 0.047))]
            A.seam(isl, coin, height=0.0007, width=0.002)
            A.stitch(isl, coin, (0.0035, -0.0001), thread)
        if sgn > 0:                                            # fly: J topstitch on the wearer's left
            fly = smooth_line([at(k, ji["ztop"](k) - d) for k, d in ((3.3, 0.043), (3.3, 0.085), (3.1, 0.118),
                                                                     (2.2, 0.140), (0.2, 0.150))])
            A.seam(isl, fly, height=0.0008, width=0.003, dark=0.2, wear=wear)
            A.stitch(isl, fly, (0.0, 0.0055), thread)
            tack(isl, at(2.6, ji["ztop"](2.6) - 0.134), at(0.9, ji["ztop"](0.9) - 0.141))
            placket = [at(0.6, ji["ztop"](0) - d) for d in (0.043, 0.09, 0.142)]
            A.seam(isl, placket, height=0.0013, width=0.0028, dark=0.35, wear=wear)
        # hem: folded band with its stitch row
        bottom = -vacc[-1]
        lo_u = min(flip((0, uvmap[(nrow - 1 + len(rows) - 1, 42)], 0))[0], flip((0, uvmap[(nrow - 1 + len(rows) - 1, "wrap")], 0))[0])
        hi_u = max(flip((0, uvmap[(nrow - 1 + len(rows) - 1, 42)], 0))[0], flip((0, uvmap[(nrow - 1 + len(rows) - 1, "wrap")], 0))[0])
        us = np.linspace(lo_u, hi_u, 30)
        A.seam(isl, [(u, bottom + 0.017) for u in us], height=0.0008, width=0.0028, wear=wear)
        A.stitch(isl, [(u, bottom + 0.0145) for u in us], (0,), thread)

    # lips (waist inside and leg hems)
    lip = A.mask("lip")
    A.C[lip] += (rgb("647A9C") - A.C[lip]) * (0.35 * np.clip(0.5 + noise(U, V, 0.008, 0.02, 9), 0, 1)[lip])[:, None]
    u_end = float(U[lip].max())
    for v0 in (0.0, 0.04, 0.08):
        line = [(u, v0 + 0.0075) for u in np.linspace(0, u_end, 40)]
        A.stitch("lip", line, (0,), thread)
    # back pockets: double stitching round the patch and a shallow wing
    for n in (0, 1):
        c = 0.07 + n * 0.16
        q = lambda a, b: (c + a * 0.064, -b * 0.142)
        border = [q(-1, 0), q(-1, 1), q(1, 1), q(1, 0), q(-1, 0)]
        A.stitch("pocket", border, (0.0042, 0.0085), thread)
        A.stitch("pocket", [q(-1, 0.09), q(1, 0.09)], (0, 0.0045), thread)
        for a_ in (-1, 1):
            tack("pocket", q(a_ * 0.93, 0.02), q(a_ * 0.80, 0.09))
    w_edge = np.minimum(1 - np.abs((U - 0.07 - np.round((U - 0.07) / 0.16) * 0.16) / 0.064), np.minimum(-V / 0.142, 1 + V / 0.142) * 2)
    edge = np.clip(1 - w_edge / 0.09, 0, 1) * A.mask("pocket")
    A.C += (wear - A.C) * (0.45 * edge)[..., None]
    for n in range(5):
        u0 = 0.34 + n * 0.022
        for a in (0.0032, 0.0098):
            A.stitch("loop", [(u0 + a, 0.0), (u0 + a, -0.048)], (0,), thread, width=0.0007)
        for v_ in (-0.0055, -0.0425):
            tack("loop", (u0 + 0.0022, v_), (u0 + 0.0108, v_))
    # button: stamped copper, plain (no lettering)
    b = A.mask("button")
    r = np.hypot(U - 0.52, V + 0.02)
    A.C[b] = rgb("A8764C")
    A.C[b & (r > 0.0062) & (r < 0.0072)] = rgb("6E4A2E")
    A.H[b] = (0.0006 * np.exp(-((r - 0.0065) / 0.0012) ** 2))[b]
    A.M[b] = 1.0
    A.R[:] = np.clip(0.80 + 0.06 * grain - 0.07 * np.clip(fade, 0, 1), 0, 1)
    A.R[b] = 0.34
    return A


# ---------------------------------------------------------------- wardrobe spec
ID, OBJECT, MATERIAL, SLOT, LAYER, BUDGET = "jeans_blue", "AV_Jeans", "AVM_Denim", "lower", 10, 18000
COLOUR, ROUGH, SHADER = "2F4E82", 0.82, dict(spec=0.28)
paint = paint_jeans


def build(body, shoes):
    m, info = build_jeans(body, shoes)
    info["base"] = (len(m.co), len(m.faces))            # the trousers proper; pockets, loops and button follow
    jeans_extras(m, info)
    return m, info

TUCK, EASE_CM, OFFSET_MM = "under", {"waist": 3.0, "hip": 4.0, "thigh": 8.0, "knee": 13.0, "hem": 29.0}, \
    {"free": 9.5, "under_upper": 6.0, "max": 45}


def gaps(z):
    return np.full(len(z), 0.003), np.where(z > 0.985, 0.0065, 1.0)
