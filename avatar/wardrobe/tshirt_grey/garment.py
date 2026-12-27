"""Grey jersey T-shirt: a CC0 MakeHuman shirt, pushed out over the lower layer and painted here."""
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from wardrobe import *

LICENCE = "CC0"
SOURCE = dict(kind="library", author="Elvaerwyn", url="http://www.makehumancommunity.org/node/1416", licence=LICENCE,
              credit="Makehuman edited by Elvaerwyn")
LIBRARY = "source/elvs_crude_t-shirt_male.mhclo"             # fitted to the body by clothes.py before build()


def cover(m, body, clear=0.003):
    """The library mesh is coarse: push out the faces that the skin still comes through."""
    normals = vnormals(body.co, body.faces)
    for _ in range(5):
        tree = BVHTree.FromPolygons([Vector(q) for q in m.co], m.faces)
        add = np.zeros((len(m.co), 3))
        for q, n in zip(body.co, normals):
            if tree.find_nearest(Vector(q), 0.02)[0] is None:
                continue
            p_, n_ = Vector(q), Vector(n)
            hit, _, f, dist = tree.ray_cast(p_ - n_ * 0.0005, n_, 0.03)
            need = clear - (dist - 0.0005) if hit else 0.0
            if hit is None:
                hit, hn, f, dist = tree.ray_cast(p_, -n_, 0.02)
                need = clear + dist if hit and hn.dot(n_) > 0.3 else 0.0
            if need > 0:
                for v in m.faces[f]:
                    if need > np.linalg.norm(add[v]):
                        add[v] = n * need
        if not add.any():
            break
        m.co = [q + a for q, a in zip(m.co, add)]


def build(body, shoes, m):
    """`m`: the library shirt, already on this body, in the design frame."""
    z = np.array([p[2] for p in m.co])
    over = np.where(z < 1.07, 0.0095, -1.0)                  # room for the waistband, loops and button
    w = np.full(len(m.co), 0.25)
    relax(m, body, 0.006, 8, weight=w, outer=(body.bvh, over))
    # below the ribs the shirt spans the hollows of the back, as the waistband under it does
    for i, q in enumerate(m.co):
        if q[2] < 1.11:
            sec = body.section(round(float(q[2]), 3))
            sec = sec[np.abs(sec[:, 0]) < body.lim(q[2]) - 0.012]
            c = np.array((0.0, (sec[:, 1].min() + sec[:, 1].max()) / 2))
            d = q[:2] - c
            r = np.linalg.norm(d)
            need = ray_radius(hull2d(sec), c, d / r) + 0.0105 * float(sm(1.11, 1.07, q[2]))
            if need > r:
                m.co[i] = np.array((*(c + d / r * need), q[2]))
    cover(m, body)
    a3 = sum(np.linalg.norm(np.cross(m.co[f[i]] - m.co[f[0]], m.co[f[i + 1]] - m.co[f[0]])) / 2
             for f in m.faces for i in range(1, len(f) - 1))
    cross = lambda a, b: a[0] * b[1] - a[1] * b[0]
    a2 = sum(abs(cross(np.subtract(u[i], u[0]), np.subtract(u[i + 1], u[0]))) / 2
             for u in m.uv for i in range(1, len(u) - 1))
    k = float(np.sqrt(a3 / a2))                              # the atlas works in metres
    m.uv = [[(a * k, b * k) for a, b in u] for u in m.uv]
    return m, {}


def paint(m, info, trees):
    A = Atlas(m, 1024, [vertex_ao(m, trees)], rgb("7C7F84"))
    U, V = A.U, A.V
    knit = noise(U, V, 1.7 * A.mpx, 2.6 * A.mpx, 21)
    heather = noise(U, V, 0.0022, 0.0034, 22)
    A.H += (0.00004 * knit).astype(np.float32)
    A.C *= (1 + 0.06 * knit + 0.11 * heather)[..., None]
    # stitch rows beside every opening: hem, neck and sleeves, following each face's own uv edge
    edges = {}
    for f, u in zip(m.faces, m.uv):
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            edges.setdefault(frozenset((a, b)), []).append((u[i], u[(i + 1) % len(f)], (a, b)))
    for hits in edges.values():
        if len(hits) != 1:
            continue
        a, b, (i, j) = hits[0]
        zc = (m.co[i][2] + m.co[j][2]) / 2
        inset = 0.018 if zc < 1.1 else 0.012                 # 20 mm hem, narrower neck and sleeves
        e = np.subtract(b, a)
        n = np.array((-e[1], e[0])) / max(np.linalg.norm(e), 1e-9)
        line = [tuple(np.add(a, n * inset)), tuple(np.add(b, n * inset))]
        A.stitch(A.names[0], line, (0.0, -0.005), rgb("696C71"))
    A.R[:] = np.clip(0.72 + 0.04 * knit, 0, 1)
    return A


ID, OBJECT, MATERIAL, SLOT, LAYER, BUDGET = "tshirt_grey", "AV_TShirt", "AVM_TShirt", "upper_inner", 20, 6000
COLOUR, ROUGH, SHADER = "7C7F84", 0.72, dict(spec=0.25, sheen=0.3)
TUCK, EASE_CM, OFFSET_MM = "over", {}, {"free": 6.0, "over_lower": 9.5, "max": 30}
SLEEVES = True                                              # upper-arm skin is masked and tested too
CORRECTIVES = ("reference", "sit", "squat", "arms_up", "twist", "stride")


def gaps(z):
    return np.where(z < 1.07, 0.0085, 0.004), np.full(len(z), 1.0)
