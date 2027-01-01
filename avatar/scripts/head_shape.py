"""Head shape of the avatar: fits the clean MPFB head to a FaceBuilder head and writes avatar/data/head_shape.npz.

Needed only to re-make the shape (body.py just reads the npz). Run from the repo root, in a Python with numpy and scipy:
    avatar/work/kt/venv/bin/python avatar/scripts/head_shape.py [--fit avatar/work/kt/export/main]

The FaceBuilder mesh is only read. The npz holds per-vertex offsets on MPFB topology, a few points measured on the
result (eyes, brows, mole) and MPFB vertex loops; no FaceBuilder vertex or face.

The npz lacks the fit fields (fit, fit_*) that --refine needs: a full fit writes them to the local, git-ignored
avatar/work/head/head_shape_fit.npz.
"""
import collections, json, os, subprocess, sys
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
OUT = os.path.join(ROOT, "avatar/data/head_shape.npz")
WORK = os.path.join(ROOT, "avatar/work/head")
FIT = os.path.join(WORK, "head_shape_fit.npz")
N_BODY = 13380

# FaceBuilder (metres, origin between the eye corners) -> avatar
SCALE, ORIGIN = 0.98, np.array((0.0, -0.140, 1.684))
EYE_GROW = 1.05                 # lid aperture and eyeball against the fit
EYE_R = 0.0128
SYMMETRY = 0.8                  # share of the left/right difference removed
Z_FIXED, Z_FREE = 1.472, 1.52   # neck: body below, head shape above
# MPFB edge loops (an edge on each): lid margin, lid inner loops, lip contact, inside of the mouth
LID_EDGE, EYE_DEEP, LIP_CONTACT, MOUTH_DEEP = (13352, 13353), (8025, 8036), (497, 504), (418, 433)


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def gauss(p, c, r):
    d = (p - np.asarray(c)) / np.asarray(r)
    return np.exp(-(d * d).sum(-1))


# ---------------------------------------------------------------- mesh helpers
class Mesh:
    def __init__(self, V, F):
        self.V, self.F = V, [list(map(int, f)) for f in F]
        self.adj, self.ef = collections.defaultdict(set), collections.defaultdict(set)
        for i, f in enumerate(self.F):
            for a, b in zip(f, f[1:] + f[:1]):
                self.adj[a].add(b); self.adj[b].add(a); self.ef[(a, b)].add(i); self.ef[(b, a)].add(i)

    def walk(self, u, v):
        """Edge loop through the edge u-v (quads, valence 4); stops at poles."""
        path = [u, v]
        while len(path) < 201:
            if len(self.adj[v]) != 4:
                break
            n = [w for w in self.adj[v] if w != u and not (self.ef[(v, w)] & self.ef[(u, v)])]
            if len(n) != 1 or n[0] == path[0]:
                break
            u, v = v, n[0]
            path.append(v)
        return path

    def tris(self):
        return np.array([(f[0], f[i], f[i + 1]) for f in self.F for i in range(1, len(f) - 1)])


def normals(V, T):
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    n = np.zeros_like(V)
    for i in range(3):
        np.add.at(n, T[:, i], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


def arc(points, u):
    """Points at the arc-length parameters u of a polyline."""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    return np.stack([np.interp(u, s / s[-1], points[:, i]) for i in range(3)], -1)


def params(points):
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    return s / s[-1]


def split_loop(V, loop):
    """Closed loop -> (upper, lower) paths from the smallest-x corner to the largest."""
    loop = list(loop)
    i = int(np.argmin(V[loop, 0]))
    loop = loop[i:] + loop[:i]
    j = int(np.argmax(V[loop, 0]))
    a, b = loop[:j + 1], [loop[0]] + loop[:j - 1:-1]
    return (a, b) if V[a, 2].mean() > V[b, 2].mean() else (b, a)


def flood(mesh, seeds, wall):
    seen, todo = set(seeds), list(seeds)
    while todo:
        for j in mesh.adj[todo.pop()]:
            if j not in seen and j not in wall:
                seen.add(j); todo.append(j)
    return seen


# ---------------------------------------------------------------- FaceBuilder target
def style(p):
    """The light stylisation, as a few broad and smooth warps of the target (avatar space)."""
    q = p.copy()
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    sx, ax = np.sign(x), np.abs(x)
    P = np.stack([ax, y, z], -1)
    # lower face less heavy: a little narrower from the mouth down, most at the jaw corner
    w = smooth(1.648, 1.600, z) * smooth(1.490, 1.545, z) * smooth(0.012, 0.050, ax)
    q[..., 0] -= sx * 0.0030 * w
    w = gauss(P, (0.055, -0.055, 1.588), (0.022, 0.035, 0.020))             # softer jaw corner
    q[..., 0] -= sx * 0.0012 * w
    q[..., 2] += 0.0015 * w
    # nose: narrower wings and base
    q[..., 0] -= x * 0.09 * gauss(P, (0.0, -0.160, 1.650), (0.024, 0.024, 0.016))
    # fuller lower lip, a relaxed hint of a smile
    q[..., 1] -= 0.0016 * gauss(P, (0.0, -0.165, 1.6075), (0.016, 0.016, 0.0050))
    q[..., 2] -= 0.0006 * gauss(P, (0.0, -0.163, 1.6055), (0.016, 0.016, 0.0050))
    c = gauss(P, (0.0240, -0.152, 1.6145), (0.0085, 0.018, 0.0085))
    q[..., 2] += 0.0029 * c
    q[..., 1] += 0.0004 * c
    q[..., 1] -= 0.0006 * gauss(P, (0.006, -0.167, 1.6215), (0.012, 0.014, 0.0040))
    # youthful cheeks
    w = gauss(P, (0.040, -0.140, 1.645), (0.017, 0.030, 0.016))
    q[..., 1] -= 0.0012 * w
    q[..., 0] += sx * 0.0005 * w
    return q


def facebuilder(folder):
    name = os.path.basename(os.path.normpath(folder))
    d = np.load(os.path.join(folder, "head_%s.npz" % name))
    F = np.split(d["face_vertices"], np.cumsum(d["face_sizes"])[:-1])
    mesh = Mesh(d["vertices"] * SCALE + ORIGIN, F)
    L = json.load(open(os.path.join(folder, "landmarks.json")))["landmarks_m"]
    return mesh, {k: np.array(v) * SCALE + ORIGIN for k, v in L.items()}


def near(V, p):
    return int(np.argmin(np.linalg.norm(V - p, axis=1)))


def fb_lid(M, L, s):
    """(upper, lower) vertex paths inner -> outer of one FaceBuilder lid margin."""
    V = M.V
    up = near(V, L["eyelid_up_" + s])
    co = V[near(V, L["eye_outer_" + s])]
    short, long_ = None, None
    for p in (M.walk(up, j) for j in M.adj[up]):
        d = np.linalg.norm(V[p] - co, axis=1)
        i = int(np.argmin(d))
        if d[i] < 0.0017 and i:
            p = p[:i + 1]
            if np.abs(V[p, 0]).min() < abs(V[up, 0]) - 0.008:
                long_ = p                               # up -> inner corner -> lower lid -> outer corner
            else:
                short = p                               # up -> outer corner
    k = int(np.argmin(np.abs(V[long_, 0])))
    return long_[:k + 1][::-1] + short[1:], long_[k:]


def fb_lips(M, L):
    """Vermilion (upper, lower) and contact line of the FaceBuilder mouth, each right corner -> left corner."""
    V = M.V
    top = near(V, L["upper_lip_top"])
    loops = [M.walk(top, j) for j in M.adj[top]]
    loop = [p for p in loops if 40 < len(p) < 140 and np.ptp(V[p, 0]) > 0.04][0]
    cl, cr = near(V[loop], L["mouth_corner_L"]), near(V[loop], L["mouth_corner_R"])
    loop = loop[cr:] + loop[:cr]
    j = (cl - cr) % len(loop)
    a, b = loop[:j + 1], [loop[0]] + loop[:j - 1:-1]
    upper, lower = (a, b) if V[a, 2].mean() > V[b, 2].mean() else (b, a)
    mid = near(V, L["stomion"])
    halves = [p for p in (M.walk(mid, j) for j in M.adj[mid]) if np.ptp(V[p, 2]) < 0.006 and np.ptp(V[p, 0]) > 0.015]
    right = min(halves, key=lambda p: V[p, 0].min())
    left = max(halves, key=lambda p: V[p, 0].max())
    return V[upper], V[lower], V[right[::-1] + left[1:]]


# ---------------------------------------------------------------- MPFB landmarks
def midline(V, N, mask, key):
    idx = np.nonzero(mask)[0]
    return int(idx[np.argmin(key(V[idx], N[idx]))])


def umeyama(a, b, scale_range=(0.85, 1.15)):
    ca, cb = a.mean(0), b.mean(0)
    A, B = a - ca, b - cb
    U, S, Vt = np.linalg.svd(B.T @ A)
    D = np.diag((1, 1, np.sign(np.linalg.det(U @ Vt))))
    R = U @ D @ Vt
    s = np.clip(np.trace(np.diag(S) @ D) / (A ** 2).sum(), *scale_range)
    return lambda p: (p - ca) @ R.T * s + cb


def rbf(ctrl, target, pts, reg=2e-4):
    """Biharmonic RBF with an affine part: displacement of `pts` given ctrl -> target."""
    n = len(ctrl)
    phi = lambda a, b: np.linalg.norm(a[:, None] - b[None], axis=2)
    A = np.zeros((n + 4, n + 4))
    A[:n, :n] = -phi(ctrl, ctrl) + np.eye(n) * reg
    A[:n, n] = A[n, :n] = 1
    A[:n, n + 1:] = ctrl
    A[n + 1:, :n] = ctrl.T
    w = np.linalg.solve(A, np.r_[target - ctrl, np.zeros((4, 3))])
    return pts + -phi(pts, ctrl) @ w[:n] + w[n] + pts @ w[n + 1:]


def self_hidden(V, N, T, idx, reach=0.012):
    """Which of the vertices idx have the mesh itself within `reach` along the normal (mouth, nostrils, sockets)."""
    a, e1, e2 = V[T[:, 0]], V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]
    cen = a + (e1 + e2) / 3
    out = np.zeros(len(idx), bool)
    for k, i in enumerate(idx):
        o, d = V[i] + N[i] * 3e-4, N[i]
        m = np.linalg.norm(cen - o, axis=1) < reach + 0.012
        p = np.cross(d, e2[m])
        det = (e1[m] * p).sum(1)
        det = np.where(np.abs(det) < 1e-14, 1e-14, det)
        s = o - a[m]
        u = (s * p).sum(1) / det
        q = np.cross(s, e1[m])
        v = (q @ d) / det
        t = (e2[m] * q).sum(1) / det
        out[k] = bool(((u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0) & (t < reach)).any())
    return out



# ---------------------------------------------------------------- portrait refinement (numpy only)
# Art direction over the fit (avatar/docs/FACE.md). Always applied to the stored fit (FIT), so it never stacks:
#     python3 avatar/scripts/head_shape.py --refine [--out FILE]
EYE_MORE = 0.028                # eyes and lids scaled again (EYE_GROW * this stays within 8 %)
BASE_OBJ = os.path.join(ROOT, "avatar/work/blender_user/extensions/user_default/mpfb/data/3dobjs/base.obj")


def g1(t):
    return np.exp(-t * t)


def base_faces():
    out = []
    for line in open(BASE_OBJ):
        if line.startswith("f "):
            f = [int(q.split("/")[0]) - 1 for q in line.split()[1:]]
            if max(f) < N_BODY:
                out.append(f)
    return np.array(out)


def vertex_normals(P, Q):
    fn = np.cross(P[Q[:, 2]] - P[Q[:, 0]], P[Q[:, 3]] - P[Q[:, 1]])
    n = np.zeros((N_BODY, 3))
    for i in range(4):
        np.add.at(n, Q[:, i], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


def relax(P, Q, w, iters):
    e = np.unique(np.sort(np.r_[Q[:, [0, 1]], Q[:, [1, 2]], Q[:, [2, 3]], Q[:, [3, 0]]], axis=1), axis=0)
    deg = np.maximum(np.bincount(e.ravel(), minlength=N_BODY), 1)[:, None]
    P = P.copy()
    for _ in range(iters):
        a = np.zeros((N_BODY, 3))
        np.add.at(a, e[:, 0], P[e[:, 1]])
        np.add.at(a, e[:, 1], P[e[:, 0]])
        P[:N_BODY] += (a / deg - P[:N_BODY]) * (0.6 * w)[:, None]
    return P


def neighbours(Q, seeds, rings):
    seen, out = set(seeds), [set(seeds)]
    for _ in range(rings):
        nxt = {int(v) for f in Q if out[-1] & set(map(int, f)) for v in f} - seen
        seen |= nxt
        out.append(nxt)
    return out


def refine(S, fit):
    """`fit`: all vertices of the fitted head (metres). Returns (new positions, updated copies of the points)."""
    P = fit.copy()
    Q = base_faces()
    c = S["eye"].astype(float)
    R = float(S["eye_radius"])
    eye_in = S["eye_inside"]
    ears = np.zeros(len(P), bool)
    ears[S["ears"]] = True
    st, sub, chin = S["stomion"].astype(float), S["subnasale"].astype(float), S["chin"].astype(float)

    def mir(P):                     # |x| coordinates and the side of every vertex
        return np.abs(P[:, 0]), np.where(P[:, 0] < 0, -1.0, 1.0)

    # ---- eyes: a touch larger, then the upper lid up (calm, not staring) and the lower lid up (warm)
    ax, sx = mir(P)
    cs = np.c_[sx * c[0], np.full(len(P), c[1]), np.full(len(P), c[2])]
    w = smooth(0.031, 0.019, np.linalg.norm(P - cs, axis=1))
    P = cs + (P - cs) * (1 + EYE_MORE * w)[:, None]
    R_new = R * (1 + 0.6 * EYE_MORE)
    lines = {}
    for key in ("lid_up", "lid_lo"):
        q = P[S[key]]
        o = np.argsort(q[:, 0])
        lines[key] = (q[o, 0], q[o, 2])
    ax, sx = mir(P)
    x, z = ax, P[:, 2]
    zu, zl = np.interp(x, *lines["lid_up"]), np.interp(x, *lines["lid_lo"])
    mid = 0.5 * (zu + zl)
    front = smooth(c[1] + 0.004, c[1] - 0.001, P[:, 1])
    front[N_BODY:] = 0
    xc = x - c[0]                                                      # + towards the outer corner
    X_ = (-0.0145, -0.008, -0.002, 0.003, 0.008, 0.0125, 0.0150)
    amp_up = np.interp(xc, X_, (0.0, 0.00095, 0.00170, 0.00150, 0.00085, 0.00030, 0.0))
    amp_lo = np.interp(xc, X_, (0.0, 0.00085, 0.00158, 0.00185, 0.00205, 0.00085, 0.0))
    up = smooth(mid - 0.0008, mid + 0.0008, z)
    wu = up * smooth(0.0095, 0.0006, z - zu) * front
    wl = (1 - up) * smooth(0.0085, 0.0006, zl - z) * front
    P[:, 2] += amp_up * wu + amp_lo * wl
    # margins and lid skin ride the (slightly larger) eyeball
    zu2, zl2 = zu + amp_up, zl + amp_lo
    ride = np.maximum(smooth(0.0030, 0.0004, np.abs(P[:, 2] - zu2)), smooth(0.0030, 0.0004, np.abs(P[:, 2] - zl2))) * front
    ride *= smooth(0.0175, 0.0125, np.abs(xc))
    ride[eye_in] = 0
    r2 = (R_new + 0.00065) ** 2 - (np.abs(P[:, 0]) - c[0]) ** 2 - (P[:, 2] - c[2]) ** 2
    on = ride * smooth(0.000008, 0.000045, r2)
    on[N_BODY:] = 0
    margin = np.zeros(len(P), bool)
    for key in ("lid_up", "lid_lo"):
        margin[S[key]] = True
    m_all = np.zeros(len(P))
    for i in np.nonzero(margin)[0]:
        j = np.argmin(np.linalg.norm(P[:N_BODY] - P[i] * (-1, 1, 1), axis=1))
        m_all[i] = m_all[j] = 1
    yb = c[1] - np.sqrt(np.maximum(r2, 0))
    P[:, 1] = np.where(m_all > 0, P[:, 1] * (1 - on) + yb * on, np.minimum(P[:, 1], P[:, 1] * (1 - on) + yb * on))
    # upper lid crease, and a soft low fold (not a bag) under the eye
    over = smooth(0.0155, 0.008, np.abs(xc)) * front
    P[:, 1] += 0.00045 * g1((P[:, 2] - zu2 - 0.0038) / 0.0016) * over
    P[:, 1] -= 0.00035 * g1((P[:, 2] - zl2 + 0.0026) / 0.0017) * over
    # socket skin stays behind the eyeball
    for i in eye_in:
        side = 1.0 if P[i, 0] > 0 else -1.0
        v = P[i] - c * (side, 1, 1)
        r = np.linalg.norm(v)
        if v[1] < 0.004 and r > 1e-6:
            P[i] = c * (side, 1, 1) + v / r * min(r, R_new - 0.0008)

    # ---- lips: an M-shaped parting line, two peaks in the bow, fuller lower centre, corners a little up
    ax, sx = mir(P)
    dz = P[:, 2] - st[2]
    front = smooth(st[1] + 0.034, st[1] + 0.022, P[:, 1])
    zone = front * smooth(0.0155, 0.0060, np.abs(dz)) * smooth(0.033, 0.025, ax)
    line = 0.00080 * g1((ax - 0.0085) / 0.0048) - 0.00050 * g1(ax / 0.0042) \
        + 0.00135 * smooth(0.012, 0.0205, ax) * smooth(0.031, 0.023, ax)
    bow = (0.00085 * g1((ax - 0.0062) / 0.0040) - 0.00055 * g1(ax / 0.0028)) * g1((dz - 0.0078) / 0.0032)
    P[:, 2] += (line + bow) * zone
    P[:, 1] += (-0.00105 * g1(ax / 0.0125) * g1((dz + 0.0062) / 0.0036)
                - 0.00050 * g1(ax / 0.0060) * g1((dz - 0.0030) / 0.0028)
                - 0.00035 * g1((ax - 0.0065) / 0.0045) * g1((dz - 0.0072) / 0.0026)) * zone
    # soft fold between lip and chin
    P[:, 1] += 0.00095 * g1(ax / 0.016) * g1((dz + 0.0185) / 0.0042) * front

    # ---- cheeks: volume high and forward, a slight hollow below
    n = np.zeros_like(P)
    n[:N_BODY] = vertex_normals(P, Q)
    ax, sx = mir(P)
    A = np.c_[ax, P[:, 1], P[:, 2]]
    skin = np.zeros(len(P))
    skin[:N_BODY] = 1
    skin[eye_in] = 0
    skin[S["mouth_inside"]] = 0
    hi = gauss(A, (0.042, -0.138, sub[2] + 0.010), (0.015, 0.028, 0.012)) * skin
    low = gauss(A, (0.043, -0.118, st[2] + 0.001), (0.014, 0.030, 0.012)) * skin
    P += n * (0.0014 * hi - 0.0009 * low)[:, None]
    # ---- chin: narrower front, gentler lower edge
    w = gauss(A, (0.026, chin[1] + 0.010, chin[2] + 0.004), (0.014, 0.026, 0.017)) * smooth(0.006, 0.018, ax)
    P[:, 0] -= sx * 0.0027 * w
    w = gauss(A, (0.012, chin[1], chin[2] - 0.001), (0.022, 0.020, 0.009))[:N_BODY]
    P = relax(P, Q, 0.7 * w, 6)

    # ---- nose: open oval nostrils (the three inner rings of MPFB's flat nostril cap) and a soft wing crease
    for seed in (7158, int(np.argmin(np.linalg.norm(fit[:N_BODY] - fit[7158] * (-1, 1, 1), axis=1)))):
        rings = neighbours(Q, [seed], 3)
        for ring, (up_, back) in zip(rings, ((0.0064, 0.0012), (0.0058, 0.0010), (0.0036, 0.0006), (-0.0002, 0.0))):
            ids = list(ring)
            P[ids] += (0, back, up_)
    ax, sx = mir(P)
    A = np.c_[ax, P[:, 1], P[:, 2]]
    wing = fit[int(S["wing"])].copy()
    wing[0] = abs(wing[0])
    d = np.linalg.norm((A - wing) * (1.0, 0.55, 1.0), axis=1)
    crease = g1((d - 0.0062) / 0.0020) * smooth(wing[0] - 0.001, wing[0] + 0.004, ax) * skin
    n[:N_BODY] = vertex_normals(P, Q)
    P -= n * (0.00020 * crease)[:, None]

    # ---- ears: no crease in the skull around them, a smoother concha
    ear_pts = P[:N_BODY][ears[:N_BODY]]
    near_ear = np.zeros(N_BODY)
    cand = np.nonzero((np.abs(P[:N_BODY, 0]) > 0.045) & (P[:N_BODY, 2] > 1.62) & (P[:N_BODY, 2] < 1.76) & ~ears[:N_BODY])[0]
    for i in cand:
        dd = np.min(np.linalg.norm(ear_pts - P[i], axis=1))
        near_ear[i] = smooth(0.022, 0.010, dd) * smooth(0.0015, 0.0050, dd)
    near_ear *= smooth(1.645, 1.670, P[:N_BODY, 2])
    P = relax(P, Q, near_ear, 40)
    P = relax(P, Q, 0.35 * ears[:N_BODY], 2)

    # helper geometry (teeth, lash and eye helpers) rides the skin near it
    new = dict(S)
    new["eye"] = c.copy()
    new["eye_radius"] = R_new
    for key in ("brow_inner", "brow_outer", "brow_lower", "nasion", "nose_tip", "subnasale", "stomion", "chin"):
        p = S[key].astype(float)
        d = np.linalg.norm(fit[:N_BODY] - p, axis=1)
        near = np.argsort(d)[:4]
        new[key] = p + (P[near] - fit[near]).mean(0)
    return P, new


def apply_refinement(out=None):
    S = dict(np.load(FIT)) if os.path.exists(FIT) else {}
    missing = [k for k in ["fit", "offset_fit"] + ["fit_" + k for k in POINTS] if k not in S]
    if missing:
        sys.exit("head_shape: %s is missing or incomplete (no %s). The versioned head_shape.npz does not carry the "
                 "fit fields; --refine needs this local file, made by a full fit (head_shape.py without --refine)."
                 % (FIT, ", ".join(missing)))
    fit = S["fit"].astype(float)
    for k in [k for k in S if k.startswith("fit_")]:     # the points as fitted
        S[k[4:]] = S[k]
    P, new = refine(S, fit)
    new["offset"] = (S["offset_fit"] + (P - fit)).astype(np.float32)
    out = out or OUT
    np.savez_compressed(out, **{k: v for k, v in new.items() if not (k == "fit" or k.startswith("fit_"))})
    print("refined", out, "max move mm", round(float(np.abs(P - fit).max()) * 1000, 2))


POINTS = ("eye", "eye_radius", "brow_inner", "brow_outer", "brow_lower", "nasion", "nose_tip", "subnasale",
          "stomion", "chin")


def store_fit(path, full):
    """Keep the plain fit (offsets, full positions, points) of the npz at `path` in FIT, the input of every
    refinement. `path` is only read."""
    S = dict(np.load(path))
    if "offset_fit" in S:
        sys.exit("head_shape: %s is already refined; storing it as the fit would stack refinements." % path)
    S["offset_fit"], S["fit"] = S["offset"], full.astype(np.float32)
    for k in POINTS:
        S["fit_" + k] = S[k]
    os.makedirs(os.path.dirname(FIT), exist_ok=True)
    np.savez_compressed(FIT, **S)


# ---------------------------------------------------------------- fit
def main():
    if "--store-fit" in sys.argv:
        store_fit(OUT, np.load(sys.argv[sys.argv.index("--store-fit") + 1])["styled_full"])
        return
    if "--refine" in sys.argv:
        apply_refinement(sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None)
        return
    import scipy.sparse as sp
    from scipy.sparse.linalg import spsolve
    from scipy.spatial import cKDTree

    folder = os.path.join(ROOT, "avatar/work/kt/export/main")
    if "--fit" in sys.argv:
        folder = os.path.abspath(sys.argv[sys.argv.index("--fit") + 1])
    os.makedirs(WORK, exist_ok=True)
    base_npz = os.path.join(WORK, "base.npz")
    subprocess.run([os.path.join(ROOT, "avatar/scripts/blender.sh"), "--python", os.path.join(ROOT, "avatar/scripts/body.py"),
                    "--", "--dump-base", base_npz], check=True, stdout=subprocess.DEVNULL)
    d = np.load(base_npz)
    base, body, mirror = d["base"], d["body"], d["mirror"]
    faces = np.split(d["fv"], np.cumsum(d["fs"])[:-1])
    mp = Mesh(base, [f for f in faces if max(f) < N_BODY])
    T = mp.tris()
    V = base[:N_BODY]
    N = normals(V, T)
    M, L = facebuilder(folder)

    # ---- MPFB features
    lid_up, lid_lo = split_loop(V, mp.walk(*LID_EDGE))
    contact_up, contact_lo = split_loop(V, mp.walk(*LIP_CONTACT))
    lip_top, lip_bot = list(d["lip_top"]), list(d["lip_bottom"])            # middle -> his left corner
    ears_l = d["ears_l"]
    eye_c = base[14598:14670].mean(0)
    mid = (np.abs(V[:, 0]) < 1e-4)
    front = mid & (V[:, 1] < eye_c[1] + 0.01)
    mouth_z = V[contact_up, 2].mean()
    nose_tip = midline(V, N, front & (V[:, 2] < eye_c[2] - 0.02) & (V[:, 2] > eye_c[2] - 0.055), lambda p, n: p[:, 1])
    nasion = midline(V, N, front & (V[:, 2] > eye_c[2] - 0.008) & (V[:, 2] < eye_c[2] + 0.018) & (N[:, 1] < -0.5),
                     lambda p, n: -p[:, 1])
    glabella = midline(V, N, front & (V[:, 2] > eye_c[2] + 0.015) & (V[:, 2] < eye_c[2] + 0.033), lambda p, n: p[:, 1])
    subnasale = midline(V, N, front & (V[:, 2] < V[nose_tip, 2] - 0.009) & (V[:, 2] > V[nose_tip, 2] - 0.024)
                        & (V[:, 1] < V[nose_tip, 1] + 0.024), lambda p, n: np.abs(p[:, 2] - (V[nose_tip, 2] - 0.0155)))
    pogonion = midline(V, N, front & (V[:, 2] < mouth_z - 0.022) & (V[:, 2] > mouth_z - 0.048) & (V[:, 1] < eye_c[1]),
                       lambda p, n: p[:, 1])
    menton = midline(V, N, front & (V[:, 2] < V[pogonion, 2]) & (V[:, 2] > V[pogonion, 2] - 0.03) & (V[:, 1] < eye_c[1] + 0.02),
                     lambda p, n: np.linalg.norm(n - (0, -0.45, -0.89), axis=1))

    # ---- correspondences (his left, then mirrored to his right with the right side of the target)
    ids, tgt, wgt = [], [], []

    def add(i, p, w=1.0):
        ids.append(int(i)); tgt.append(p); wgt.append(w)

    eyes = {}
    for side, s in ((1, "L"), (-1, "R")):
        up, lo = fb_lid(M, L, s)
        pts = np.r_[M.V[up], M.V[lo]]
        # eyeball: a sphere of fixed radius behind the lid margin
        c = pts.mean(0) + (0, EYE_R * 0.85, 0)
        R = EYE_R
        for _ in range(60):
            v = pts - c
            r = np.linalg.norm(v, axis=1)
            w = np.where(np.abs(pts[:, 0] - pts[:, 0].mean()) < 0.008, 1.0, 0.15)     # the middle of the lid rides it
            g = (v / r[:, None] * ((r - R - 0.0005) * w)[:, None]).sum(0) / w.sum()
            c[1:] += g[1:]
        c[0] = (M.V[up][:, 0].min() + M.V[up][:, 0].max()) / 2 - side * 0.0004
        eyes[side] = c
        for path, mine, lift in ((up, lid_up, 1), (lo, lid_lo, -1)):
            t = arc(M.V[path], params(V[mine]))
            t[:, 0] = c[0] + (t[:, 0] - c[0]) * EYE_GROW
            zm = (M.V[up][:, 2].mean() + M.V[lo][:, 2].mean()) / 2
            t[:, 2] = zm + (t[:, 2] - zm) * EYE_GROW
            r2 = (R + 0.0006) ** 2 - (t[:, 0] - c[0]) ** 2 - (t[:, 2] - c[2]) ** 2
            on = smooth(0.000010, 0.000070, r2)
            t[:, 1] = t[:, 1] * (1 - on) + (c[1] - np.sqrt(np.maximum(r2, 0))) * on
            if lift > 0:
                t[:, 2] -= 0.00055 * np.sin(np.pi * params(V[mine])) ** 2
            for i, p in zip(mine, t):
                add(i if side > 0 else mirror[i], p, 4.0)
    R = EYE_R * EYE_GROW ** 0.5

    fb_up, fb_lo, fb_st = fb_lips(M, L)
    fb_up, fb_lo, fb_st = style(fb_up), style(fb_lo), style(fb_st)
    for mine, line, dz in ((contact_up, fb_st, 0.00015), (contact_lo, fb_st, -0.00015)):
        u = params(V[mine])                      # mine run his right -> left, like the target
        for i, p in zip(mine, arc(line, u)):
            add(i, p + (0, 0, dz), 2.0)
    for mine, line in ((lip_top, fb_up), (lip_bot, fb_lo)):
        half = params(line)
        m = float(np.interp(0, line[:, 0], half))
        for side in (1, -1):
            for i, u in zip(mine, params(V[mine])):
                if side < 0 and abs(V[i, 0]) < 1e-4:
                    continue
                v = m + u * (1 - m) if side > 0 else m * (1 - u)
                add(i if side > 0 else mirror[i], arc(line, v), 1.5)

    for i, name, w in ((nose_tip, "nose_tip", 2), (nasion, "nasion", 1), (glabella, "glabella", 0.5),
                       (subnasale, "subnasale", 1.5), (pogonion, "pogonion", 0.7), (menton, "menton", 0.7)):
        add(i, style(L[name]), w)
    for side, s in ((1, "L"), (-1, "R")):
        wing = int(d["wing"])
        add(wing if side > 0 else mirror[wing], style(L["nose_wing_" + s]), 0.6)

    ids, tgt, wgt = np.array(ids), np.array(tgt), np.array(wgt)

    # ---- initial guess: similarity, then RBF on a spread of the correspondences and the ears
    ctrl_i = list(ids[::3]) + [nose_tip, nasion, glabella, subnasale, pogonion, menton]
    ctrl = {}
    for i, p in zip(ids, tgt):
        ctrl[int(i)] = p
    # the skull has no landmarks: hold it with a few points found on the target surface
    tmesh = M
    TT = tmesh.tris()
    rng = np.random.default_rng(1)
    TV = style(tmesh.V)
    a, b, c = TV[TT[:, 0]], TV[TT[:, 1]], TV[TT[:, 2]]
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    pick = rng.choice(len(TT), 150000, p=area / area.sum())
    u, v = rng.random(len(pick)), rng.random(len(pick))
    u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
    TN = normals(TV, TT)
    S = a[pick] + (b - a)[pick] * u[:, None] + (c - a)[pick] * v[:, None]
    Sn = TN[TT[pick, 0]] * (1 - u - v)[:, None] + TN[TT[pick, 1]] * u[:, None] + TN[TT[pick, 2]] * v[:, None]
    Sn /= np.linalg.norm(Sn, axis=1)[:, None]
    # ---- ears: the MPFB pinna placed on the fitted ear as one block (landmarks, then similarity ICP)
    ear_t = {}
    for side, sd in ((1, "L"), (-1, "R")):
        ear = ears_l if side > 0 else mirror[ears_l]
        P = V[ear]
        keys = [P[np.argmax(P[:, 2])], P[np.argmin(P[:, 2])], P[np.argmax(P[:, 1])]]
        f = umeyama(np.array(keys), np.array([L["ear_top_" + sd], L["ear_lobe_" + sd], L["ear_back_" + sd]]), (0.88, 1.08))
        Q = f(P)
        ec = (L["ear_top_" + sd] + L["ear_lobe_" + sd] + L["ear_back_" + sd] + L["ear_out_" + sd]) / 4
        cloud = S[(np.linalg.norm((S - ec) / (0.024, 0.026, 0.038), axis=1) < 1)]
        ct = cKDTree(cloud)
        outer = np.abs(P[:, 0]) > np.percentile(np.abs(P[:, 0]), 45)
        for _ in range(25):
            dist, j = ct.query(Q[outer])
            keep = dist < 0.009
            f = umeyama(np.r_[P[outer][keep], keys], np.r_[cloud[j[keep]], [L["ear_top_" + sd], L["ear_lobe_" + sd], L["ear_back_" + sd]]], (0.90, 1.06))
            Q = f(P)
        ear_t[side] = (ear, Q - (side * 0.002, 0, 0), 0.15 + 0.85 * smooth(np.percentile(np.abs(P[:, 0]), 5), np.percentile(np.abs(P[:, 0]), 45), np.abs(P[:, 0])))
    for side in (1, -1):
        core, Q, _ = ear_t[side]
        for i, p in list(zip(core, Q))[::12]:
            ctrl[int(i)] = p
            ctrl_i.append(int(i))
    ctrl_i = list(dict.fromkeys(int(i) for i in ctrl_i))
    src = np.array([V[i] for i in ctrl_i])
    dst = np.array([ctrl[i] for i in ctrl_i])
    sim = umeyama(src, dst, (0.8, 1.2))
    start = sim(V)
    ok = np.ones(len(S), bool)
    for s in "LR":
        ec = (L["ear_top_" + s] + L["ear_lobe_" + s] + L["ear_back_" + s] + L["ear_out_" + s]) / 4
        ok &= (np.linalg.norm((S - ec) / (0.028, 0.022, 0.035), axis=1) > 1) | (np.abs(S[:, 0]) < abs(L["ear_top_" + s][0]) - 0.008) \
            | (S[:, 2] > L["ear_top_" + s][2] - 0.004)
    ok &= S[:, 2] > 1.50
    S, Sn = S[ok], Sn[ok]
    tree = cKDTree(S)
    top = int(np.argmax(np.where(mid, start[:, 2], -9)))
    back = int(np.argmax(np.where(mid & (start[:, 2] > ORIGIN[2] + 0.02), start[:, 1], -9)))
    extra = [(top, S[np.argmax(S[:, 2] - 4 * np.abs(S[:, 0]))]), (back, S[np.argmax(S[:, 1] - 4 * np.abs(S[:, 0]) - (S[:, 2] < ORIGIN[2] + 0.02))])]
    for z in (ORIGIN[2] + 0.045,):
        band = np.abs(S[:, 2] - z) < 0.004
        for side in (1, -1):
            p = S[band][np.argmax(side * S[band, 0])]
            i = int(np.argmin(np.linalg.norm(start - p, axis=1) + 9 * (np.abs(start[:, 2] - z) > 0.008)))
            extra.append((i, p))
    src = np.r_[src, V[[i for i, _ in extra]]]
    dst = np.r_[dst, np.array([p for _, p in extra])]
    X1 = rbf(sim(src), dst, start, reg=1e-3)

    # ---- which vertices move, and which may be projected
    z = body[:N_BODY, 2]
    head = (z > Z_FIXED) & (np.abs(body[:N_BODY, 0]) < 0.13)
    eye_in = set()
    mouth_in = set()
    for side in (1, -1):
        wall = {int(i if side > 0 else mirror[i]) for i in lid_up + lid_lo}
        seeds = [int(i if side > 0 else mirror[i]) for i in mp.walk(*EYE_DEEP)]
        eye_in |= flood(mp, seeds, wall)
    mouth_in = flood(mp, mp.walk(*MOUTH_DEEP), set(contact_up) | set(contact_lo))
    ear_all = set(map(int, ears_l)) | set(map(int, mirror[ears_l]))
    assert len(eye_in) < 1200 and len(mouth_in) < 1500, (len(eye_in), len(mouth_in))
    proj = head & (z > 1.50)
    for i in eye_in | mouth_in | ear_all:
        proj[i] = False
    cand = np.nonzero(proj)[0]
    proj[cand[self_hidden(V, N, T, cand, 0.005)]] = False
    print("ear verts", len(ears_l), "not projected above ears", int((~proj & head & (z > 1.69)).sum() - len([i for i in eye_in if z[i] > 1.69])))
    proj_w = smooth(1.50, 1.545, z) * proj
    proj_w *= 0.25 + 0.75 * smooth(1.545, 1.575, X1[:, 2] + 0.35 * np.maximum(X1[:, 1] + 0.11, 0))   # the neck is vague

    # ---- linear operators
    E = np.array(sorted({(min(p, q), max(p, q)) for f in mp.F for p, q in zip(f, f[1:] + f[:1])}))
    A = sp.coo_matrix((np.ones(len(E) * 2), (np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]])), (N_BODY, N_BODY)).tocsr()
    deg = np.asarray(A.sum(1)).ravel()
    Lap = sp.identity(N_BODY) - sp.diags(1 / deg) @ A
    # vertex points of one Catmull-Clark level: the surface body.py shows
    fm = sp.csr_matrix((np.concatenate([[1 / len(f)] * len(f) for f in mp.F]),
                        (np.concatenate([[k] * len(f) for k, f in enumerate(mp.F)]), np.concatenate(mp.F))), (len(mp.F), N_BODY))
    vf = sp.csr_matrix((fm > 0).T, dtype=float)
    nf = np.asarray(vf.sum(1)).ravel()
    F_avg = sp.diags(1 / nf) @ vf @ fm
    R_avg = 0.5 * sp.identity(N_BODY) + 0.5 * sp.diags(1 / deg) @ A
    Sub = (sp.diags(1 / nf) @ F_avg + sp.diags(2 / nf) @ R_avg + sp.diags((nf - 3) / nf)).tocsr()

    free = np.nonzero(head)[0]
    fixed = np.nonzero(~head)[0]
    D = np.zeros((N_BODY, 3))
    D[fixed] = body[fixed] - X1[fixed]
    B = (Lap.T @ Lap).tocsr()
    ear_i = np.r_[ear_t[1][0], ear_t[-1][0]]
    ear_p = np.r_[ear_t[1][1], ear_t[-1][1]]
    ear_w = np.r_[ear_t[1][2], ear_t[-1][2]]
    lm = sp.csr_matrix((np.ones(len(ids)), (np.arange(len(ids)), ids)), (len(ids), N_BODY))
    lm_sub = (lm @ Sub).tocsr()
    ex = sp.csr_matrix((np.ones(len(ear_i)), (np.arange(len(ear_i)), ear_i)), (len(ear_i), N_BODY))

    X = X1 + D
    for it, stiff in enumerate((60, 30, 15, 8, 4, 2.5, 1.6, 1.0, 0.7, 0.5, 0.5, 0.5)):
        SX = Sub @ X
        SN = normals(SX, T)
        dist, j = tree.query(SX)
        q, n = S[j], Sn[j]
        w = proj_w * (dist < 0.014) * smooth(0.35, 0.75, (SN * n).sum(1))
        if it < 2:
            w *= 0.4
        # unknown: D for all three coordinates at once; point-to-plane couples them
        W = sp.diags(w)
        lw = sp.diags(wgt * (1.0 if it < 4 else 1.6))
        common = stiff * B + ex.T @ sp.diags(12.0 * ear_w) @ ex
        data_pt = 0.06 * (Sub.T @ W @ Sub) + lm_sub.T @ lw @ lm_sub
        blocks = [[None] * 3 for _ in range(3)]
        rhs = []
        off = (w * ((q - Sub @ X1) * n).sum(1))
        SX1 = Sub @ X1
        for a_ in range(3):
            for b_ in range(3):
                blocks[a_][b_] = Sub.T @ sp.diags(w * n[:, a_] * n[:, b_]) @ Sub
            blocks[a_][a_] = blocks[a_][a_] + common + data_pt
            r = Sub.T @ (off * n[:, a_]) + 0.06 * (Sub.T @ (w * (q[:, a_] - SX1[:, a_])))
            r += lm_sub.T @ (lw @ (tgt[:, a_] - lm_sub @ X1[:, a_]))
            r += ex.T @ (12.0 * ear_w * (ear_p[:, a_] - X1[ear_i, a_]))
            rhs.append(r)
        K = sp.bmat(blocks).tocsr()
        rhs = np.concatenate(rhs)
        fr = np.r_[free, free + N_BODY, free + 2 * N_BODY]
        fx = np.r_[fixed, fixed + N_BODY, fixed + 2 * N_BODY]
        Dflat = D.T.ravel()
        sol = spsolve(K[fr][:, fr].tocsc(), rhs[fr] - K[fr][:, fx] @ Dflat[fx])
        D[free] = sol.reshape(3, -1).T
        X = X1 + D
        err = np.abs((((Sub @ X) - q) * n).sum(1))[w > 0.1]
        lme = np.linalg.norm(lm_sub @ X - tgt, axis=1)
        print("iter %2d stiff %5.1f surface mm mean %.2f p95 %.2f | landmarks mm mean %.2f max %.2f (n %d)" % (
            it, stiff, err.mean() * 1000, np.percentile(err, 95) * 1000, lme.mean() * 1000, lme.max() * 1000, len(err)))

    # ---- symmetrise, keep a hint
    m = mirror[:N_BODY]
    X = X + SYMMETRY * 0.5 * (X[m] * (-1, 1, 1) - X)
    X[fixed] = body[fixed]
    ec = {s: eyes[s] for s in (1, -1)}
    c_l = (ec[1] + ec[-1] * (-1, 1, 1)) / 2
    # the socket skin inside the lids stays behind the eyeball
    for i in sorted(eye_in):
        side = 1 if X[i, 0] > 0 else -1
        v = X[i] - c_l * (side, 1, 1)
        r = np.linalg.norm(v)
        if v[1] < 0.004 and r > 1e-6:
            X[i] = c_l * (side, 1, 1) + v / r * min(r, R - 0.0008)

    # the inside of the mouth stays well behind the face (it would show through the skin above the lips)
    st = X[contact_up][np.argmin(np.abs(X[contact_up, 0]))]
    for i in sorted(mouth_in):
        X[i, 1] = max(X[i, 1], st[1] + 0.010 * smooth(0.003, 0.012, abs(X[i, 2] - st[2])))

    # ---- the other vertices: helpers follow the skin, teeth and tongue move as blocks
    full = body.copy()
    full[:N_BODY] = X
    delta = X - body[:N_BODY]
    skin = cKDTree(body[:N_BODY])
    dist, j = skin.query(body[N_BODY:], k=12)
    w = 1 / (dist ** 2 + 1e-5)
    full[N_BODY:] = body[N_BODY:] + (delta[j] * w[..., None]).sum(1) / w.sum(1)[:, None]
    lips = np.array(contact_up + contact_lo)
    shift = (X[lips] - body[lips]).mean(0)
    for lo, hi, dz in ((14992, 15059, 0.0), (15060, 15127, -0.0050), (13380, 13605, 0.0)):
        full[lo:hi + 1] = body[lo:hi + 1] + shift + (0, 0.0015, dz)
    lower = style(L["lower_lip_bottom"])

    brow = {k: (style(L["brow_%s_L" % k]) + style(L["brow_%s_R" % k]) * (-1, 1, 1)) / 2 for k in ("inner", "outer", "lower")}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    np.savez_compressed(
        OUT, offset=(full - body).astype(np.float32), eye=c_l, eye_radius=R,
        brow_inner=brow["inner"], brow_outer=brow["outer"], brow_lower=brow["lower"],
        nasion=X[nasion], nose_tip=X[nose_tip], subnasale=X[subnasale], stomion=X[contact_up][np.argmin(np.abs(X[contact_up, 0]))],
        chin=X[menton], lid_up=np.array(lid_up), lid_lo=np.array(lid_lo), contact_up=np.array(contact_up),
        contact_lo=np.array(contact_lo), lip_top=np.array(lip_top), lip_bottom=np.array(lip_bot),
        eye_inside=np.array(sorted(eye_in)), mouth_inside=np.array(sorted(mouth_in)), ears=np.array(sorted(ear_all)),
        wing=int(d["wing"]))
    np.save(os.path.join(WORK, "fit_target.npy"), S[::6])
    store_fit(OUT, full)
    apply_refinement()
    print("eye centre", c_l.round(4), "radius", round(R, 4), "eye_in", len(eye_in), "mouth_in", len(mouth_in))
    print("top %.4f chin %.4f half width %.4f" % (X[:, 2].max(), X[menton, 2], np.abs(X[X[:, 2] > 1.55, 0]).max()))
    print("saved", OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
