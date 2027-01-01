"""MPFB data without Blender (numpy): targets as linear deltas, rig joints, default weights, mirror, linear skinning."""
import gzip, json, math, os
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
DATA = os.environ.get("MPFB_DATA", os.path.join(ROOT, "avatar/work/blender_user/extensions/user_default/mpfb/data"))
N_BODY, N_ALL = 13380, 19158
K = 0.9185533878136669
_read = lambda *p: json.load(open(os.path.join(DATA, *p)))

RIG = _read("rigs/standard/rig.default.json")
RIG = RIG.get("bones", RIG)
VG = _read("mesh_metadata/basemesh_vertex_groups.json")
PARENT = {b: v["parent"] for b, v in RIG.items()}
MIRROR = np.arange(N_ALL)
for line in open(os.path.join(DATA, "mesh_metadata/hm08.mirror")):
    w = line.split()
    if len(w) > 1:
        MIRROR[int(w[0])] = int(w[1])
WEIGHTS = {b: np.zeros(N_ALL) for b in RIG}
for b, l in _read("rigs/standard/weights.default.json")["weights"].items():
    if b in WEIGHTS:
        for i, w in l:
            WEIGHTS[b][int(i)] = w


def sym(c):
    return (c + c[MIRROR] * (-1, 1, 1)) / 2


def target(name):
    d = np.zeros((N_ALL, 3))
    for n in ([name.replace("*", s) for s in "lr"] if "*" in name else [name]):
        for line in gzip.open(os.path.join(DATA, "targets", n + ".target.gz"), "rt"):
            w = line.split()
            if len(w) == 4 and line[0] != "#":
                x, y, z = map(float, w[1:])
                d[int(w[0])] += (x * 0.1 * K, -z * 0.1 * K, y * 0.1 * K)
    return sym(d)


def cube(bone, end="head"):
    """Vertex ids that define this end of the bone."""
    e = RIG[bone][end]
    if e["strategy"] == "CUBE":
        return [i for a, b in VG[e["cube_name"]] for i in range(a, b + 1)]
    return [e["vertex_index"]] if e["strategy"] == "VERTEX" else list(e["vertex_indices"])


def joints(co):
    return {b: (co[cube(b, "head")].mean(0), co[cube(b, "tail")].mean(0)) for b in RIG}


def under(b, root):
    while b:
        if b == root:
            return True
        b = PARENT[b]
    return False


def branch(root):
    """Total weight of a bone and everything below it."""
    return sum(WEIGHTS[b] for b in RIG if under(b, root))


def rot(axis, degrees):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    t = math.radians(degrees)
    X = np.array(((0, -a[2], a[1]), (a[2], 0, -a[0]), (-a[1], a[0], 0)))
    return np.eye(3) + math.sin(t) * X + (1 - math.cos(t)) * X @ X


def between(a, b):
    """Rotation taking direction a onto direction b."""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v = np.cross(a, b)
    n = np.linalg.norm(v)
    return np.eye(3) if n < 1e-9 else rot(v, math.degrees(math.atan2(n, a @ b)))


def _helper_map(co):
    """Nearest body vertex of every helper vertex."""
    out = np.empty(N_ALL - N_BODY, int)
    for i in range(0, len(out), 256):
        d = ((co[N_BODY + i:N_BODY + i + 256, None] - co[None, :N_BODY]) ** 2).sum(2)
        out[i:i + 256] = d.argmin(1)
    return out


def bone_mats(rots, J):
    """bone -> (R, t) of the pose {bone: 3x3 about the bone head, inherited}."""
    M = {}

    def mat(b):
        if b not in M:
            R, t = mat(PARENT[b]) if PARENT[b] else (np.eye(3), np.zeros(3))
            if b in rots:
                h, L = J[b][0], rots[b]
                t = R @ (h - L @ h) + t
                R = R @ L
            M[b] = (R, t)
        return M[b]
    return mat


def test_poses(co):
    """The five deformation tests as rotations: arms up, elbow 90, fist, seated, step."""
    J = joints(co)
    X, Y = (1, 0, 0), (0, 1, 0)

    def two(f):
        r = {}
        for s, m in ((".L", 1), (".R", -1)):
            r.update({k + s: v for k, v in f(s, m).items()})
        return r

    def elbow(s, m):
        d = J["lowerarm01" + s][1] - J["lowerarm01" + s][0]
        return {"lowerarm01": rot(np.cross(d / np.linalg.norm(d), (0, -1, 0)), 78)}

    def fist(s, m):
        r = {}
        k2, k5, w = J["finger2-1" + s][0], J["finger5-1" + s][0], J["wrist" + s][0]
        n = np.cross(k2 - w, k5 - w) * m
        n /= np.linalg.norm(n)
        n = n if n @ (-m, 0, 0) > 0 else -n
        for f in range(2, 6):
            for g, a in ((1, 75), (2, 95), (3, 55)):
                b = "finger%d-%d" % (f, g)
                r[b] = rot(np.cross(J[b + s][1] - J[b + s][0], n), a)
        for g, a in ((1, 20), (2, 40), (3, 45)):
            b = "finger1-%d" % g
            r[b] = rot(np.cross(J[b + s][1] - J[b + s][0], n + (J["finger4-1" + s][0] - k2) / np.linalg.norm(k5 - k2)), a)
        return r
    def neck(axis):                     # 30 degrees spread over the neck bones and the head
        return {b: rot(axis, 7.5) for b in ("neck01", "neck02", "neck03", "head")}
    return {
        "turn": neck((0, 0, 1)), "tilt": neck(Y), "nod": neck(X),
        "armsup": two(lambda s, m: {"clavicle": rot(Y, -m * 20), "shoulder01": rot(Y, -m * 10), "upperarm01": rot(Y, -m * 85)}),
        "elbow90": two(elbow),
        "fist": two(fist),
        "seated": two(lambda s, m: {"upperleg01": rot(X, -88), "lowerleg01": rot(X, 88), "upperarm01": rot(Y, m * 25)}),
        "step": {"upperleg01.L": rot(X, -32), "lowerleg01.L": rot(X, 18), "upperleg01.R": rot(X, 18), "lowerleg01.R": rot(X, 32),
                 "upperarm01.L": rot(X, 18) @ rot(Y, 25), "upperarm01.R": rot(X, -18) @ rot(Y, -25)},
    }


def skin(co, rots, J, weights):
    """Linear blend skinning of any point set; weights {bone: per-point weight}. Returns points and blended R."""
    mat = bone_mats(rots, J)
    out, tot, Rb = np.zeros_like(co), np.zeros(len(co)), np.zeros((len(co), 3, 3))
    for b, w in weights.items():
        i = w > 0
        if i.any():
            R, t = mat(b)
            out[i] += w[i, None] * (co[i] @ R.T + t)
            Rb[i] += w[i, None, None] * R
            tot[i] += w[i]
    ok = tot > 1e-6
    out[ok] /= tot[ok, None]
    out[~ok] = co[~ok]
    Rb[~ok] = np.eye(3)
    return out, Rb


def lbs(co, rots, weights=None, J=None):
    """rots {bone: 3x3, about the bone head, inherited}; plain linear blend. Joint cubes move rigidly with their
    joint; other helpers follow the nearest skin."""
    weights = weights or WEIGHTS
    J = J or joints(co)
    mat = bone_mats(rots, J)
    out, tot = np.zeros_like(co), np.zeros(len(co))
    for b, w in weights.items():
        i = w > 0
        if i.any():
            R, t = mat(b)
            out[i] += w[i, None] * (co[i] @ R.T + t)
            tot[i] += w[i]
    ok = tot > 1e-6
    out[ok] /= tot[ok, None]
    out[~ok] = co[~ok]
    near = _helper_map(co)
    free = np.flatnonzero(~ok)
    free = free[free >= N_BODY]
    out[free] = co[free] + (out - co)[near[free - N_BODY]]
    for b in RIG:                                       # a bone's head stays with the bone, its tail too
        for end in ("head", "tail"):
            if RIG[b][end]["strategy"] == "CUBE":
                ids = cube(b, end)
                R, t = mat(b)
                out[ids] = co[ids] @ R.T + t
    return out


def arms(co, angle, bend, weights=None):
    """Set both arms: angle from vertical and elbow bend (forward), in degrees."""
    J = joints(co)
    r = {}
    for s, m in ((".L", 1), (".R", -1)):
        S, E, W = J["upperarm01" + s][0], J["lowerarm01" + s][0], J["wrist" + s][0]
        a = math.radians(angle)
        t = np.array((m * math.sin(a), 0.0, -math.cos(a)))
        R1 = between(E - S, t)
        f = R1 @ ((W - E) / np.linalg.norm(W - E))
        fw = np.array((0, -1.0, 0)) - t * -t[1]
        fw /= np.linalg.norm(fw)
        g = t * math.cos(math.radians(bend)) + fw * math.sin(math.radians(bend))
        r["upperarm01" + s] = R1
        r["lowerarm01" + s] = R1.T @ between(f, g) @ R1
    return lbs(co, r, weights, J)
