"""Black smooth-jersey tank top with fine rib bands, hem resting on the jeans waistband."""
import math
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from wardrobe import *

P = dict(
    tank_cols=64, tank_rows=31, hem_z=0.990, arm_z=1.318, tank_ease=0.0065,
    neck_half=0.084, neck_front=1.462, neck_back=1.514, neck_side=1.512, strap_out=0.137, arm_mid=0.139,
    tank_px=1024,
)
WAIST_GAP = 0.0090                 # distance from the skin where the tank lies over a lower garment
LICENCE = "LicenseRef-Avatar-Project"     # licence not chosen yet


def folds_tank(p, n):
    x, y, z = p
    th = math.atan2(x, -(y + 0.01))                          # 0 front, +90 left side
    deg = math.degrees(th)
    d = 0.0

    def ang(c, w):
        a = (deg - c + 180) % 360 - 180
        return math.exp(-(a / w) ** 2)

    def ridge(dz, amp, s):
        return amp * (math.exp(-(dz / s) ** 2) - 0.55 * math.exp(-((dz - 1.6 * s) / s) ** 2))
    # soft horizontal-diagonal breaks above the hem, strongest at the sides
    for zc, amp, c, w, slope in ((1.040, 0.0031, 80, 50, 0.016), (1.090, 0.0072, -88, 55, -0.022),
                                 (1.108, 0.0064, 62, 42, 0.030), (1.096, 0.0050, -38, 32, 0.022),
                                 (1.060, 0.0048, 180, 60, 0.010), (1.136, 0.0052, -104, 40, 0.030),
                                 (1.084, 0.0036, 30, 30, -0.026), (1.140, 0.0034, 118, 34, -0.020)):
        t = ((deg - c + 180) % 360 - 180) / 60.0
        d += ridge(z - (zc + slope * t + 0.004 * math.sin(3 * th + zc * 90)), amp, 0.0095) * ang(c, w)
    # drag lines from the underarms towards the sternum
    for side in (1, -1):
        for k, (z0, amp) in enumerate(((1.285, 0.0042), (1.240, 0.0032))):
            t = (side * x - 0.04) / 0.11
            if 0 < t < 1.35 and y < 0.01:
                zz = z0 - 0.085 * (1 - t) - 0.006 * k * side
                d += ridge(z - zz, amp, 0.010) * math.sin(math.pi * min(t / 1.35, 1))
    d += 0.0016 * math.sin(5 * th + z * 14) * float(sm(1.12, 1.02, z))
    return d


def build_tank(body):
    m = Mesh()
    N, R = P["tank_cols"], P["tank_rows"]
    hem, za, ease = P["hem_z"], P["arm_z"], P["tank_ease"]
    ring_c = {}

    def ring_point(j, z, extra=0.0):
        key = round(z, 4)
        if key not in ring_c:
            s = body.section(key)
            s = s[np.abs(s[:, 0]) < body.lim(key) - 0.012]
            ring_c[key] = (hull2d(s), np.array((0.0, (s[:, 1].min() + s[:, 1].max()) / 2)))
        hull, c = ring_c[key]
        th = 2 * math.pi * j / N
        d = np.array((math.sin(th), -math.cos(th)))
        r = ray_radius(hull, c, d) + ease + extra
        # leave the layer below its reserved room over the waist (waistband, loops and button stay under 7 mm)
        r += (WAIST_GAP - ease) * float(sm(1.11, 1.07, z))
        # fabric hangs a little off the waist, then comes back to rest on the waistband
        r += 0.004 * float(sm(1.20, 1.13, z) * sm(1.03, 1.09, z))
        return np.array((c[0] + d[0] * r, c[1] + d[1] * r, z))

    low = []
    # rows bunch at the waist, where the creases are
    zs = np.linspace(hem, za, 400)
    dens = np.cumsum(1.0 + 1.4 * np.exp(-((zs - 1.09) / 0.065) ** 4))
    levels = np.interp(np.linspace(dens[0], dens[-1], R + 1), dens, zs)
    for zz in levels:
        z = []
        for j in range(N):
            z.append(m.add(ring_point(j, float(zz))))                # a level hem
        low.append(z)
    top_row = low[-1]

    # upper panels: columns run over the shoulder on arcs about an x axis
    HC = 13                                                   # columns either side of the centre
    KN = 8                                                    # |column| < KN stops at the neckline
    YC, ZC = -0.008, 1.335
    nh = P["neck_half"]
    x0 = {i: float(m.co[top_row[i % N]][0]) for i in range(-HC, HC + 1)}
    UP = 14

    def cast(x, phi):
        d = Vector((0, -math.cos(phi), math.sin(phi)))
        o = Vector((x, YC, ZC))
        hit, n, _, dist = body.bvh.ray_cast(o, d, 0.6)
        if hit is None:
            return None
        return np.array(hit + d * ease)

    def column(i, front):
        s = abs(i)
        sign = 1 if i > 0 else -1
        xa = abs(x0[i])
        pts = []
        for step in range(0, 91, 2):
            q = step / 90
            phi = math.radians(step) if front else math.radians(180 - step)
            w = float(np.interp(q, [0, 0.35, 0.7, 1.0], [abs(x0[HC]), P["arm_mid"], P["strap_out"] - 0.004, P["strap_out"]]))
            xn = abs(x0[sign * KN]) + (nh - abs(x0[sign * KN])) * float(sm(0.0, 0.8, q))
            if s >= KN:
                x = xn + (w - xn) * (s - KN) / (HC - KN)
            else:
                x = xn * s / KN
            x = x * sign if i else 0.0
            p = cast(x, phi)
            if p is None:
                continue
            if s < KN:
                zn = (P["neck_front"] if front else P["neck_back"])
                zside = P["neck_side"]
                limit = zn + (zside - zn) * min(1.0, abs(x) / nh) ** 2.6
                if p[2] >= limit and pts:
                    a = pts[-1]
                    f = (limit - a[2]) / max(p[2] - a[2], 1e-6)
                    pts.append(a + (p - a) * min(max(f, 0), 1))
                    break
            pts.append(p)
        pts[0] = m.co[top_row[i % N]] if front else m.co[top_row[(N // 2 - i) % N]]
        arc = np.concatenate([[0], np.cumsum([np.linalg.norm(b - a) for a, b in zip(pts, pts[1:])])])
        u = np.linspace(0, arc[-1], UP + 1)
        pts = np.array(pts)
        return [np.array([np.interp(t, arc, pts[:, k]) for k in range(3)]) for t in u]

    front, back, apex = {}, {}, {}
    for i in range(-HC, HC + 1):
        cf, cb = column(i, True), column(i, False)
        front[i] = [top_row[i % N]] + [m.add(p) for p in cf[1:-1]]
        back[i] = [top_row[(N // 2 - i) % N]] + [m.add(p) for p in cb[1:-1]]
        if abs(i) >= KN:
            a = m.add((cf[-1] + cb[-1]) / 2)
            front[i].append(a); back[i].append(a)
        else:
            front[i].append(m.add(cf[-1])); back[i].append(m.add(cb[-1]))

    # UVs: front and back islands, metres; u round from the centre, v up from the hem
    def ucum(row, centre, js):
        pts = {0: 0.0}
        for sgn in (1, -1):
            acc, prev = 0.0, m.co[row[centre % N]]
            for k in range(1, js + 1):
                p = m.co[row[(centre + sgn * k) % N]]
                acc += float(np.linalg.norm(p - prev))
                pts[sgn * k] = sgn * acc
                prev = p
        return pts

    quarter = N // 4
    vrow = [0.0]
    for r in range(1, R + 1):
        vrow.append(vrow[-1] + float(np.linalg.norm(m.co[low[r][0]] - m.co[low[r - 1][0]])))
    uv_low = {}
    for name, centre in (("front", 0), ("back", N // 2)):
        U = [ucum(low[r], centre, quarter) for r in range(R + 1)]
        uv_low[name] = U
        for r in range(R):
            for k in range(-quarter, quarter):
                j, j1 = (centre + k) % N, (centre + k + 1) % N
                q = [low[r][j], low[r][j1], low[r + 1][j1], low[r + 1][j]]
                uv = [(U[r][k], vrow[r]), (U[r][k + 1], vrow[r]), (U[r + 1][k + 1], vrow[r + 1]), (U[r + 1][k], vrow[r + 1])]
                m.face(q, uv, name)
    uv_up = {}
    for name, panel, centre, flip in (("front", front, 0, 1), ("back", back, N // 2, -1)):
        vup, uup = {}, {}
        for i in panel:
            acc = vrow[R]
            vup[(i, 0)] = acc
            for r in range(1, UP + 1):
                acc += float(np.linalg.norm(m.co[panel[i][r]] - m.co[panel[i][r - 1]]))
                vup[(i, r)] = acc
            k = i * flip
            uup[(i, 0)] = uv_low[name][R][k]
        for r in range(1, UP + 1):
            acc = {0: 0.0}
            for sgn in (1, -1):
                a = 0.0
                for c in range(1, HC + 1):
                    a += float(np.linalg.norm(m.co[panel[sgn * c][r]] - m.co[panel[sgn * (c - 1)][r]]))
                    acc[sgn * c] = sgn * a
            for i in panel:
                uup[(i, r)] = acc[i] * flip
        for i in range(-HC, HC):
            for r in range(UP):
                q = [panel[i][r], panel[i + 1][r], panel[i + 1][r + 1], panel[i][r + 1]]
                uv = [(uup[(i, r)], vup[(i, r)]), (uup[(i + 1, r)], vup[(i + 1, r)]),
                      (uup[(i + 1, r + 1)], vup[(i + 1, r + 1)]), (uup[(i, r + 1)], vup[(i, r + 1)])]
                if flip < 0:
                    q, uv = q[::-1], uv[::-1]
                m.face(q, uv, name)
        uv_up[name] = (uup, vup)

    # fabric: bridge chest and spine, no skin bumps
    w = np.full(len(m.co), 0.5)
    for j in range(N):
        w[low[0][j]] = 0.0
        w[low[1][j]] = 0.2
    outer_gap = np.where(np.array([p[2] for p in m.co]) < 1.07, WAIST_GAP, -1.0)
    relax(m, body, ease * 0.8, 60, weight=w, outer=(body.bvh, outer_gap))
    nrm = m.normals()
    for i, p in enumerate(m.co):
        f = float(sm(hem + 0.022, hem + 0.045, p[2]) * sm(1.34, 1.27, p[2]) if p[2] < 1.34 else 0.0)
        m.co[i] = p + nrm[i] * max(folds_tank(p, nrm[i]) * f, -0.0035)
    relax(m, body, ease * 0.55, 1, weight=w * 0.3, outer=(body.bvh, outer_gap))

    loops, nb = loops_of(m)
    nrm = m.normals()
    v = 0.0
    lips = []
    for l in loops:
        is_hem = np.mean([m.co[i][2] for i in l]) < hem + 0.02
        steps = [(0.0012, 0.0002), (0.0022, -0.0008), (0.0012, -0.0018), (-0.006, -0.0022), (-0.012, -0.0022)] if is_hem \
            else [(0.0030, 0.0036), (0.0120, 0.0030), (0.0128, -0.0012), (0.0095, -0.0026), (-0.003, -0.0030)]
        lips.append(band(m, l, "band", (0.0, v), steps, nrm, nb))
        v += 0.028
    # no vertex inside the skin, the turned-in edges of hems and bindings included
    for i, p in enumerate(m.co):
        q, n, _, _ = body.bvh.find_nearest(Vector(p))
        if (Vector(p) - q).dot(n) < 0.0006:
            m.co[i] = np.array(q + n * 0.0006)
    info = dict(low=low, front=front, back=back, vrow=vrow, uv_low=uv_low, uv_up=uv_up, lips=lips, HC=HC, KN=KN)
    return m, info


def paint_tank(tm, ti, trees):
    nrm = tm.normals()
    fold = np.array([folds_tank(p, n) if p[2] < 1.33 else 0.0 for p, n in zip(tm.co, nrm)])
    A = Atlas(tm, P["tank_px"], [vertex_ao(tm, trees), fold], rgb("171717"))
    U, V = A.U, A.V
    body = A.mask("front") | A.mask("back")
    knit = noise(U, V, 1.7 * A.mpx, 2.6 * A.mpx, 12)
    heather = noise(U, V, 0.004, 0.009, 13)
    A.H += np.where(body, 0.00004 * knit, 0).astype(np.float32)
    A.C *= (1 + 0.05 * knit + 0.05 * heather)[..., None]
    band_ = A.mask("band")
    cross = np.cos(2 * math.pi * U / max(5.0 * A.mpx, 0.0042))
    A.H += np.where(band_, 0.00028 * cross, 0).astype(np.float32)
    A.C *= (1 + np.where(band_, 0.10 * cross, 0))[..., None]
    A.C[band_] *= 1.06
    thread = rgb("232324")
    N = P["tank_cols"]
    for name in ("front", "back"):
        low, (uup, vup) = ti["uv_low"][name], ti["uv_up"][name]
        vrow = ti["vrow"]
        R = len(vrow) - 1
        for sg in (-1, 1):
            side = [(low[r][sg * N // 4], vrow[r]) for r in range(R + 1)]
            A.seam(name, side, height=0.0006, width=0.0032, dark=0.25)
            A.stitch(name, side, (0.0042 * sg,), thread)
            shoulder = [(uup[(sg * i, 14)], vup[(sg * i, 14)]) for i in range(ti["KN"], ti["HC"] + 1)]
            A.seam(name, shoulder, height=0.0006, width=0.0025, dark=0.25)
        r_ = next(r for r in range(R + 1) if vrow[r] >= 0.020)
        hem = [(low[r_][k], 0.0140) for k in sorted(low[r_])]
        A.stitch(name, hem, (0.0, 0.0055), thread)                 # twin needle, 20 mm hem
    for k in range(len(ti["lips"])):
        u_end = ti["lips"][k][1]
        for v0 in (0.0045,):
            A.stitch("band", [(u, k * 0.028 + v0) for u in np.linspace(0, u_end, 40)], (0,), thread, height=0.0003)
    x, z = np.abs(A.pos[..., 0]), A.pos[..., 2]
    g = lambda v, w: np.exp(-(v / w) ** 2)
    zone = np.clip(g(z - 1.07, 0.055) * (0.45 + 0.55 * np.clip((x - 0.03) / 0.09, 0, 1))
                   + 0.8 * g(z - 1.27, 0.035) * g(x - 0.12, 0.04), 0, 1) * body
    cr = noise(U + 0.2 * V, V - 0.35 * np.abs(U) + 0.010 * noise(U, V, 0.04, 0.04, 15), 0.075, 0.013, 14)
    cr = np.sign(cr) * np.abs(cr) ** 1.5
    A.H += (0.0022 * zone * cr).astype(np.float32)
    ridge = np.clip(A.attr[..., 1] / 0.005 + 0.8 * zone * cr, -1, 1) * body
    A.C *= (1 + 0.20 * ridge)[..., None]                       # near-black needs a little help to show its folds
    A.R[:] = np.clip(0.64 + 0.04 * knit - 0.08 * ridge, 0, 1)
    return A


# ---------------------------------------------------------------- wardrobe spec
ID, OBJECT, MATERIAL, SLOT, LAYER, BUDGET = "tank_black", "AV_Tank", "AVM_Tank", "upper_inner", 20, 10000
COLOUR, ROUGH, SHADER = "171717", 0.62, dict(spec=0.26, sheen=0.85, normal=0.85)
paint = paint_tank


def build(body, shoes):
    return build_tank(body)

TUCK, EASE_CM, OFFSET_MM = "over", {"chest": 3.0, "waist": 5.0, "hem": 5.9}, {"free": 6.5, "over_lower": 9.0, "max": 16}
CORRECTIVES = ("reference", "sit", "squat", "arms_up", "twist", "stride")


def gaps(z):
    """Smallest and largest distance from the skin a posed vertex may have, by rest height (design frame)."""
    return np.where(z < 1.07, 0.0085, 0.004), np.full(len(z), 1.0)
