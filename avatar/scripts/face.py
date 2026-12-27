"""The face of the avatar: eyes, lashes, brows, teeth, tongue, skin textures and face shape keys. See docs/FACE.md.

    import face
    face.build_face(body_obj, maps)     # maps: "styled_full" and "base_full" (all 19158 MPFB vertices)

`body_obj` is AV_Body with any subdivision and any culling: everything is defined on MPFB base vertices and carried
to the body by the base face under each body face, so no index of `body_obj` is assumed. Does not import body.py.

Inputs: avatar/data/head_shape.npz, the MPFB add-on's base.obj, the face-unit and viseme target packs, and the CC0
asset packs in avatar/work/face/dl (fetched on first use). Outputs: objects in the scene, avatar/textures/face_*.png.
"""
import glob, math, os, urllib.request, zipfile
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
SHAPE = os.environ.get("AV_HEAD_SHAPE") or os.path.join(ROOT, "avatar/data/head_shape.npz")
TEX = os.path.join(ROOT, "avatar/textures")
MAPS = os.path.join(ROOT, "avatar/textures")   # body_normal/ao/tint.png from master.py: read only, never from TEX
DL = os.path.join(ROOT, "avatar/work/face/dl")
PACKS = os.path.join(ROOT, "avatar/work/body/packs")
BASE_OBJ = os.path.join(ROOT, "avatar/work/blender_user/extensions/user_default/mpfb/data/3dobjs/base.obj")
ASSETS = "http://files.makehumancommunity.org/asset_packs/makehuman_system_assets/makehuman_system_assets_cc0.zip"
SCALP = os.path.join(ROOT, "avatar/work/hair/scalp_mask.npz")   # optional, from the hair module
SCALP_STRENGTH = 0.55                  # dark brown at density 1
N_BODY, N_ALL = 13380, 19158
K = 0.9185533878136669                 # MPFB units -> metres (head_seed.K)
LID_LASH = 0.0056                      # longest upper lash, metres


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def gauss(p, c, r):
    d = (p - np.asarray(c)) / np.asarray(r)
    return np.exp(-(d * d).sum(-1))


def g1(t):
    return np.exp(-t * t)


def rgb(h):
    """sRGB hex -> array 0..1 (still sRGB: textures are painted in sRGB)."""
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def lin(h):
    c = rgb(h)
    return tuple(np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)) + (1.0,)


# ---------------------------------------------------------------- base mesh
def base_obj():
    """faces (all, MPFB vertex order), uv per corner, group name per face."""
    vt, faces, uvs, groups, g = [], [], [], [], ""
    for line in open(BASE_OBJ):
        if line.startswith("vt "):
            vt.append([float(a) for a in line.split()[1:3]])
        elif line.startswith("g "):
            g = line.split()[1]
        elif line.startswith("f "):
            c = [p.split("/") for p in line.split()[1:]]
            faces.append([int(p[0]) - 1 for p in c])
            uvs.append([int(p[1]) - 1 for p in c])
            groups.append(g)
    vt = np.array(vt)
    return faces, [vt[u] for u in uvs], groups


def normals_of(V, faces):
    n = np.zeros_like(V)
    for f in faces:
        p = V[f]
        fn = np.cross(p[2] - p[0], p[(3 if len(f) > 3 else 1)] - p[1 if len(f) > 3 else 0])
        n[f] += fn
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


# ---------------------------------------------------------------- body_obj <-> base
def catmull_clark(V, faces):
    """One level on the body faces: points, quads, (row, base vertex, weight) of the operator, parent face per quad."""
    ids = [k for k, f in enumerate(faces) if max(f) < N_BODY]
    fp = {k: {int(v): 1 / len(faces[k]) for v in faces[k]} for k in ids}
    edges, vfaces, vedges = {}, {}, {}
    for k in ids:
        f = faces[k]
        for a, b in zip(f, f[1:] + f[:1]):
            edges.setdefault((min(a, b), max(a, b)), []).append(k)
            vfaces.setdefault(a, []).append(k)

    def add(row, other, scale):
        for i, w in other.items():
            row[i] = row.get(i, 0) + w * scale
    for e, fs in edges.items():
        for v in e:
            vedges.setdefault(v, []).append(e)
    rows = []
    for v in range(N_BODY):
        es = vedges.get(v, [])
        border = [e for e in es if len(edges[e]) == 1]
        row = {}
        if border:
            row[v] = 0.75
            for e in border[:2]:
                o = e[0] if e[1] == v else e[1]
                row[o] = row.get(o, 0) + 0.125
        elif es:
            n = len(es)
            for k in vfaces[v]:
                add(row, fp[k], 1 / (n * len(vfaces[v])))
            for e in es:
                for i in e:
                    row[i] = row.get(i, 0) + 1 / (n * n)
            row[v] = row.get(v, 0) + (n - 3) / n
        else:
            row[v] = 1.0
        rows.append(row)
    eid, fid = {}, {}
    for e, fs in edges.items():
        row = {}
        if len(fs) == 2:
            for i in e:
                row[i] = row.get(i, 0) + 0.25
            for k in fs:
                add(row, fp[k], 0.25)
        else:
            row = {e[0]: 0.5, e[1]: 0.5}
        eid[e] = len(rows); rows.append(row)
    for k in ids:
        fid[k] = len(rows); rows.append(fp[k])
    quads, parent = [], []
    for k in ids:
        f = faces[k]
        n = len(f)
        for i in range(n):
            a, b, c = f[i - 1], f[i], f[(i + 1) % n]
            quads.append((b, eid[(min(b, c), max(b, c))], fid[k], eid[(min(a, b), max(a, b))]))
            parent.append(k)
    pts = np.array([sum(V[i] * w for i, w in r.items()) for r in rows])
    return pts, quads, rows, parent


class Surface:
    """Where every vertex of body_obj lies on the once-subdivided base (weights on base vertices, to carry offsets),
    and a UV for every corner."""

    def __init__(self, me, V, faces, uvs):
        pts, quads, rows, parent = catmull_clark(V, faces)
        tris = [t for q in quads for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]
        tree = BVHTree.FromPolygons([Vector(p) for p in pts], tris)
        co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
        self.co = co = co.reshape(-1, 3).astype(float)

        def locate(p, n):
            near = sorted(tree.find_nearest_range(Vector(p), 0.004), key=lambda h: h[3])[:12]
            for h in near:
                if h[1].dot(Vector(n)) > 0.2:
                    return h
            return tree.find_nearest(Vector(p))
        vi, vj, vw = [], [], []
        for i, v in enumerate(me.vertices):
            t = locate(co[i], v.normal)[2]
            b = np.clip(self.bary(pts[list(tris[t])], co[i]), 0, 1)
            b /= b.sum()
            acc = {}
            for c, bw in zip(tris[t], b):
                if bw > 1e-6:
                    for j, w in rows[c].items():
                        acc[j] = acc.get(j, 0) + w * bw
            for j, w in acc.items():
                vi.append(i); vj.append(j); vw.append(w)
        self.op = np.array(vi), np.array(vj), np.array(vw)
        self.uv = np.zeros((len(me.loops), 2))
        if me.uv_layers:                       # the body's own UVs (the MPFB layout) are exact: keep them
            flat = np.empty(len(me.loops) * 2, np.float32)
            me.uv_layers[0].data.foreach_get("uv", flat)
            self.uv = flat.reshape(-1, 2).astype(float)
            return
        for p in me.polygons:
            k = parent[locate(p.center, p.normal)[2] // 2]
            f, u = faces[k], uvs[k]
            fans = [(V[[f[0], f[i], f[i + 1]]], np.array((u[0], u[i], u[i + 1]))) for i in range(1, len(f) - 1)]
            for li in p.loop_indices:
                q = co[me.loops[li].vertex_index]
                best = None
                for a, tu in fans:
                    b = self.bary(a, q)
                    out = -min(b.min(), 0)
                    if best is None or out < best[0]:
                        best = (out, b @ tu)
                self.uv[li] = best[1]

    @staticmethod
    def bary(a, p):
        e1, e2, w = a[1] - a[0], a[2] - a[0], p - a[0]
        d11, d12, d22 = e1 @ e1, e1 @ e2, e2 @ e2
        det = d11 * d22 - d12 * d12 + 1e-30
        v = (d22 * (w @ e1) - d12 * (w @ e2)) / det
        u = (d11 * (w @ e2) - d12 * (w @ e1)) / det
        return np.array((1 - v - u, v, u))

    def carry(self, delta):
        """Base-vertex offsets -> body_obj vertex offsets."""
        i, j, w = self.op
        out = np.zeros((len(self.co), 3))
        np.add.at(out, i, delta[j] * w[:, None])
        return out


# ---------------------------------------------------------------- small mesh helpers
def new_obj(name, verts, faces, mats, fm=None, uv=None):
    old = bpy.data.objects.get(name)
    if old:
        bpy.data.objects.remove(old)
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in verts], [], faces)
    for m in mats:
        me.materials.append(m)
    if fm is not None:
        me.polygons.foreach_set("material_index", np.array(fm, np.int32))
    if uv is not None:
        layer = me.uv_layers.new(name="UVMap")
        layer.data.foreach_set("uv", np.array([c for f in uv for c in f], np.float32).ravel())
    me.polygons.foreach_set("use_smooth", np.ones(len(faces), bool))
    me.update()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def save_png(name, arr, data=False):
    """arr (h, w, 3|4) in 0..1, row 0 = bottom (UV v = 0)."""
    h, w, c = arr.shape
    old = bpy.data.images.get(name)          # a new buffer each time: a reopened file's one may not load
    if old:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(name, w, h, alpha=c == 4)
    if data:
        img.colorspace_settings.name = "Non-Color"
    a = np.ones((h, w, 4), np.float32)
    a[..., :c] = np.clip(arr, 0, 1)
    img.pixels.foreach_set(a.ravel())
    img.filepath_raw = os.path.join(TEX, name)
    img.file_format = "PNG"
    img.save()
    return img


def read_png(path):
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    a = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    return a.reshape(h, w, 4)


def material(name, color=None, rough=0.5, orm=None, alpha=False, spec=0.5, flat=None):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled"); b.name = "Principled BSDF"
    nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])
    b.inputs["Roughness"].default_value = rough
    b.inputs["Specular IOR Level"].default_value = spec
    if flat:
        b.inputs["Base Color"].default_value = lin(flat)
    if color:
        t = nt.nodes.new("ShaderNodeTexImage"); t.image = color; t.name = "color"
        t.extension = "EXTEND"
        nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
        if alpha:
            nt.links.new(t.outputs["Alpha"], b.inputs["Alpha"])
            m.surface_render_method = "BLENDED" if alpha == "blend" else "DITHERED"
    if orm:
        t = nt.nodes.new("ShaderNodeTexImage"); t.image = orm
        s = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(t.outputs["Color"], s.inputs["Color"])
        nt.links.new(s.outputs["Green"], b.inputs["Roughness"])
    return m


# ---------------------------------------------------------------- eyes
IRIS_R, PUPIL_R, BULGE = 0.00635, 0.00215, 0.0006
EYE_SPAN = 0.0285                      # metres covered by the eye texture (planar, from the front)


def eye_texture():
    n = 512
    y, x = (np.mgrid[0:n, 0:n] + 0.5) / n * EYE_SPAN - EYE_SPAN / 2
    r, a = np.hypot(x, y), np.arctan2(y, x)
    rng = np.random.default_rng(3)

    def angular(k):                                    # smooth random signal around the iris
        v = rng.random(k)
        t = (a / (2 * math.pi) % 1) * k
        i = t.astype(int) % k
        f = t - np.floor(t)
        return v[i] * (1 - f) + v[(i + 1) % k] * f

    def mix(c, col, w):
        return c + (col - c) * np.clip(w, 0, 1)[..., None]

    col = np.ones((n, n, 3)) * rgb("CDBDB0")           # warm, not white
    col = mix(col, rgb("AD877E"), smooth(IRIS_R + 0.0012, IRIS_R + 0.0075, r))        # pinker to the corners
    col = mix(col, rgb("9C6A62"), smooth(0.0100, 0.0135, np.abs(x)) * 0.8)
    for _ in range(46):                                # faint veins from the sides
        side, z0 = rng.choice((-1, 1)), rng.uniform(-0.006, 0.006)
        s = np.clip((side * x - 0.0078) / 0.006, 0, 1)
        path = z0 + 0.0014 * np.sin(s * rng.uniform(4, 11) + rng.uniform(0, 6)) * s
        col = mix(col, rgb("A8554C"), 0.22 * g1((y - path) / 0.00007) * smooth(0.0, 0.3, s))
    col = mix(col, rgb("8D7468"), 0.55 * g1((r - IRIS_R - 0.00025) / 0.00055))        # soft limbus on the white
    f = r / IRIS_R
    down = np.clip(-y / np.maximum(r, 1e-6), -1, 1)
    iris = mix(np.ones_like(col) * rgb("3F2A1F"), rgb("6B4630"), smooth(-0.2, 0.9, down) * smooth(0.40, 0.62, f))
    iris = mix(iris, rgb("261812"), smooth(0.1, -0.9, down) * 0.75)
    fibres = 0.55 * angular(70) + 0.45 * angular(23)
    iris = iris * (1 + (fibres - 0.5) * 0.55 * smooth(0.36, 0.55, f) * smooth(0.95, 0.75, f))[..., None]
    iris = mix(iris, rgb("7E5637"), 0.35 * g1((f - 0.47 - 0.07 * angular(17)) / 0.07))    # collarette
    iris = mix(iris, rgb("1B110D"), smooth(0.74, 0.98, f))                                # limbal ring
    col = mix(col, iris, smooth(1.035, 0.965, f))
    col = mix(col, rgb("0B0605"), smooth(PUPIL_R + 0.00016, PUPIL_R - 0.00016, r))
    # the shade the upper lid and both corners cast on the ball
    shade = 0.42 * smooth(0.0008, 0.0050, y) + 0.30 * smooth(0.0062, 0.0125, np.abs(x))
    col = mix(col, rgb("3A211C"), np.minimum(shade, 0.55))
    return save_png("face_eye.png", col)


def make_eye(name, centre, radius, side, mats):
    """Sphere with a small corneal bulge; iris and sclera in one front-projected texture. Gaze: converging about
    2 m ahead, a touch down. Origin stays at the world origin; the pivot is `centre`."""
    seg = 36
    iris = math.degrees(math.asin(IRIS_R / radius))
    ang = [0, 3.5, 7, 11, 15, 19, 23, iris - 2, iris, iris + 3, iris + 7, iris + 13, iris + 22, 62, 76, 92, 112, 135, 160, 180]
    th_c = math.radians(iris + 7)
    verts, faces, fm, uv = [], [], [], []
    for a in ang[:-1]:
        a = math.radians(a)
        r = radius + BULGE * max(0.0, 1 - (a / th_c) ** 2) ** 2
        for s in range(seg if a else 1):
            t = 2 * math.pi * s / seg
            verts.append(r * np.array((math.sin(a) * math.cos(t), -math.cos(a), math.sin(a) * math.sin(t))))
    verts.append(np.array((0, radius, 0)))
    ring = lambda i, s: 1 + (i - 1) * seg + s % seg

    def tc(v):
        p = verts[v]
        if p[1] > 0:                    # the back half samples the outer white
            d = np.array((p[0], p[2])); d = d / (np.linalg.norm(d) + 1e-12) * 0.0138
            return d / EYE_SPAN + 0.5
        return np.array((p[0], p[2])) / EYE_SPAN + 0.5

    def face(f, hi):
        faces.append(f); fm.append(1 if hi <= iris + 0.1 else 0); uv.append([tc(v) for v in f])
    for s in range(seg):
        face([0, ring(1, s), ring(1, s + 1)], ang[1])
    for i in range(1, len(ang) - 2):
        for s in range(seg):
            face([ring(i, s), ring(i + 1, s), ring(i + 1, s + 1), ring(i, s + 1)], ang[i + 1])
    last = len(ang) - 2
    for s in range(seg):
        face([ring(last, s), len(verts) - 1, ring(last, s + 1)], 180)
    yaw, pitch = -side * math.atan(abs(centre[0]) / 2.0), math.radians(1.2)
    Rx = np.array([[1, 0, 0], [0, math.cos(pitch), -math.sin(pitch)], [0, math.sin(pitch), math.cos(pitch)]])
    Rz = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1]])
    o = new_obj(name, np.array(verts) @ (Rz @ Rx).T + centre, faces, mats, fm, uv)
    o["av_pivot"] = [float(v) for v in centre]
    return o


# ---------------------------------------------------------------- MPFB proxies (mhclo)
def assets():
    d = os.path.join(DL, "sys")
    if not os.path.isdir(os.path.join(d, "teeth")):
        os.makedirs(DL, exist_ok=True)
        z = os.path.join(DL, "makehuman_system_assets_cc0.zip")
        if not os.path.exists(z):
            urllib.request.urlretrieve(ASSETS, z)
        with zipfile.ZipFile(z) as f:
            f.extractall(d, [n for n in f.namelist() if n.split("/")[0] in ("eyelashes", "teeth", "tongue")])
    return d


class Proxy:
    """One .mhclo asset: its mesh with UVs, and `fit(all_base_vertices)` -> positions."""

    def __init__(self, path):
        self.path = path
        folder, scale, verts, obj, on = os.path.dirname(path), {}, [], None, False
        for line in open(path, encoding="utf-8"):
            p = line.split()
            if line.startswith("#"):
                continue
            if on and p and p[0].lstrip("-").isdigit():
                if len(p) == 1:
                    i = int(p[0]); verts.append(((i, i, i), (1, 0, 0), (0, 0, 0)))
                else:
                    verts.append((tuple(map(int, p[:3])), tuple(map(float, p[3:6])), tuple(map(float, p[6:9]))))
                continue
            on = bool(p) and p[0] == "verts"
            if p and p[0] in ("x_scale", "y_scale", "z_scale"):
                scale[p[0][0]] = (int(p[1]), int(p[2]), float(p[3]))
            if p and p[0] == "obj_file":
                obj = os.path.join(folder, p[1])
        self.i = np.array([v[0] for v in verts]); self.w = np.array([v[1] for v in verts], float)
        self.o = np.array([v[2] for v in verts], float); self.scale = scale
        vt, self.faces, self.uv = [], [], []
        for line in open(obj, encoding="utf-8"):
            if line.startswith("vt "):
                vt.append([float(a) for a in line.split()[1:3]])
            elif line.startswith("f "):
                c = [q.split("/") for q in line.split()[1:]]
                self.faces.append([int(q[0]) - 1 for q in c])
                self.uv.append([vt[int(q[1]) - 1] for q in c])

    def keep(self, mask):
        """Drop the vertices outside `mask` and the faces that use them."""
        new = np.cumsum(mask) - 1
        sel = [k for k, f in enumerate(self.faces) if mask[f].all()]
        self.faces = [[int(new[v]) for v in self.faces[k]] for k in sel]
        self.uv = [self.uv[k] for k in sel]
        self.i, self.w, self.o = self.i[mask], self.w[mask], self.o[mask]

    def shells(self, ids=False):
        """Size (or label) of the connected piece each vertex belongs to."""
        root = list(range(len(self.i)))

        def find(a):
            while root[a] != a:
                root[a] = root[root[a]]
                a = root[a]
            return a
        for f in self.faces:
            for a in f[1:]:
                root[find(a)] = find(f[0])
        r = np.array([find(a) for a in range(len(root))])
        return r if ids else np.bincount(r, minlength=len(r))[r]

    def fit(self, V, neutral=None):
        """`neutral`: the head the offsets are scaled from (a posed jaw must not stretch the teeth)."""
        mh = np.c_[V[:, 0], V[:, 2], -V[:, 1]]                       # MakeHuman axes: y up, z forward
        n = V if neutral is None else neutral
        nm = np.c_[n[:, 0], n[:, 2], -n[:, 1]]
        s = np.array([abs(nm[a, k] - nm[b, k]) / d for k, (a, b, d) in enumerate(self.scale[c] for c in "xyz")])
        p = (mh[self.i] * self.w[..., None]).sum(1) + self.o * s
        return np.c_[p[:, 0], -p[:, 2], p[:, 1]]


# ---------------------------------------------------------------- face data
class Face:
    def __init__(self, maps):
        self.S = dict(np.load(SHAPE))
        self.faces, self.uvs, self.groups = base_obj()
        self.V = np.array(maps["styled_full"], float)
        self.base = np.array(maps["base_full"], float)
        self.N = normals_of(self.V, self.faces)
        self.mirror = self.mirror_table()
        S = self.S
        self.eye, self.R = S["eye"].astype(float), float(S["eye_radius"])
        self.lid = self.lids()
        self.J = None

    def mirror_table(self):
        from mathutils.kdtree import KDTree
        kd = KDTree(N_ALL)
        for i, p in enumerate(self.base):
            kd.insert(p, i)
        kd.balance()
        return np.array([kd.find(p * (-1, 1, 1))[1] for p in self.base])

    def margin(self, key, side=1, n=48):
        """Smooth polyline along a lid margin, inner corner first."""
        ids = self.S[key]
        p = self.V[ids if side > 0 else self.mirror[ids]]
        if abs(p[0, 0]) > abs(p[-1, 0]):
            p = p[::-1]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        u = np.linspace(0, s[-1], n)
        out = np.stack([np.interp(u, s, p[:, i]) for i in range(3)], 1)
        for _ in range(3):
            out[1:-1] = 0.25 * out[:-2] + 0.5 * out[1:-1] + 0.25 * out[2:]
        return out

    def in_mouth(self, proxy):
        """A teeth or tongue proxy: fitted on MPFB's own proportions (the head fit spread the two jaws apart, which
        would stretch it), then set behind the lips by the upper incisors."""
        p = proxy.fit(self.base * K)
        if not hasattr(self, "mouth_at"):
            t = Proxy(os.path.join(assets(), "teeth/teeth_base/teeth_base.mhclo"))
            v = t.fit(self.base * K)
            mid = (upper_share(t) > 0.9) & (np.abs(v[:, 0]) < 0.007)
            edge = v[mid, 2].min()                                   # upper incisors: their edge and front
            front = v[mid & (v[:, 2] < edge + 0.004), 1].min()
            st = self.S["stomion"]
            # 7 mm behind the lips, the edge 2.5 mm below the parting line
            self.mouth_at = np.array((0.0, st[1] + 0.0070 - front, st[2] - 0.0038 - edge))
            self.edge = edge
        return p + self.mouth_at

    def lids(self):
        up, lo = self.margin("lid_up"), self.margin("lid_lo")
        x = np.linspace(max(up[:, 0].min(), lo[:, 0].min()), min(up[:, 0].max(), lo[:, 0].max()), 32)
        d = dict(x=x, c=self.eye, R=self.R)
        for key, line in (("up", up), ("low", lo)):
            o = np.argsort(line[:, 0])
            d[key] = np.interp(x, line[o, 0], line[o, 2])
        return d


# ---------------------------------------------------------------- lashes
def make_lashes(F):
    """The CC0 MakeHuman lash cards (eyelashes01, clumped), fitted, then each root pulled onto the lid margin."""
    prox = Proxy(os.path.join(assets(), "eyelashes/eyelashes01/eyelashes01.mhclo"))
    P = prox.fit(F.V)
    tex = read_png(os.path.join(DL, "sys/eyelashes/eyelashes01/eyelashes01.png"))
    h, w = tex.shape[:2]
    n = len(P)
    adj = [[] for _ in range(n)]
    for f in prox.faces:
        for a, b in zip(f, f[1:] + f[:1]):
            adj[a].append(b); adj[b].append(a)
    comp = np.full(n, -1)
    nc = 0
    for i in range(n):
        if comp[i] < 0:
            todo, comp[i] = [i], nc
            while todo:
                for j in adj[todo.pop()]:
                    if comp[j] < 0:
                        comp[j] = nc; todo.append(j)
            nc += 1
    upper = np.zeros(n, bool)
    for c in range(nc):                     # each card: is it an upper or a lower lid card
        m = np.nonzero(comp == c)[0]
        side = 1 if P[m, 0].mean() > 0 else -1
        up, lo = F.margin("lid_up", side), F.margin("lid_lo", side)
        d_up = np.median([np.linalg.norm(up - P[i], axis=1).min() for i in m])
        d_lo = np.median([np.linalg.norm(lo - P[i], axis=1).min() for i in m])
        is_up = d_up < d_lo
        upper[m] = is_up
        line = up if is_up else lo
        d = np.array([np.linalg.norm(line - P[i], axis=1) for i in m])
        j, dist = d.argmin(1), d.min(1)
        root = dist <= np.percentile(dist, 35)
        shift = np.array([(line[j[root]] - P[m[root]])[:, k] for k in range(3)]).T
        for a, i in enumerate(m):                      # move the card so that its root row sits on the margin
            near = np.argsort(np.abs(P[m[root], 0] - P[i, 0]))[:4]
            P[i] += shift[near].mean(0)
        reach = np.array([np.linalg.norm(line - P[i], axis=1).min() for i in m])
        want = LID_LASH if is_up else LID_LASH * 0.50
        tip = max(reach.max(), 1e-4)
        ends = np.abs(line[:, 0])
        for a, i in enumerate(m):
            q = line[np.linalg.norm(line - P[i], axis=1).argmin()]
            f_ = reach[a] / tip                                  # 0 at the root, 1 at the longest tip
            length = want * f_ * (1 - 0.45 * smooth(ends.max() - 0.006, ends.max(), abs(q[0])))
            th = math.radians(6 + 48 * f_) if is_up else -math.radians(8 + 32 * f_)
            spread = np.clip(P[i][0] - q[0], -0.0008, 0.0008)     # along the margin: the clumps keep some splay
            P[i] = q + (spread, -length * math.cos(th), length * math.sin(th))
    for i in range(n):                                 # never inside the eyeball
        c = F.eye * (1 if P[i, 0] > 0 else -1, 1, 1)
        v = P[i] - c
        r = np.linalg.norm(v)
        if r < F.R + 0.0009:
            P[i] = c + v / r * (F.R + 0.0009)
    # texture: dark brown hairs, lower lashes sparser and fainter
    dense = read_png(os.path.join(DL, "sys/eyelashes/eyelashes02/eyelashes02.png"))
    a = np.maximum(tex[..., 3] * 0.95, dense[..., 3] * 0.55) if dense.shape == tex.shape else tex[..., 3].copy()
    lower_px = np.zeros((h, w), bool)
    for f, u in zip(prox.faces, prox.uv):
        if not upper[f].any():
            u = np.array(u)
            x0, y0 = (u.min(0) * (w, h)).astype(int); x1, y1 = np.ceil(u.max(0) * (w, h)).astype(int)
            lower_px[max(y0, 0):y1, max(x0, 0):x1] = True
    a = np.where(lower_px, a * 0.32, a)
    img = np.zeros((h, w, 4), np.float32)
    img[..., :3] = rgb("2E1C13")
    img[..., 3] = a
    f = max(1, h // 512)
    img = img[:h // f * f, :w // f * f].reshape(h // f, f, w // f, f, 4).mean((1, 3))
    img[..., 3] = np.clip(img[..., 3] * 1.15, 0, 1)
    mat = material("AVM_Lash", save_png("face_lash.png", img), 0.7, alpha="hashed", spec=0.15)
    o = new_obj("AV_Lashes", P, prox.faces, [mat], uv=prox.uv)
    o.visible_shadow = False
    return o, upper


# ---------------------------------------------------------------- brows
BROW_IN, BROW_OUT = 0.0128, 0.0550          # |x| of the ends; the tail stops on the nose wing -> outer eye corner line


def brow_shape(S):
    """|x| along the brow -> (centre z, visible height): thick, low, nearly straight, a tapered tail."""
    zi, zm = float(S["brow_inner"][2]), float(S["brow_lower"][2])

    def at(ax):
        t = (ax - BROW_IN) / (BROW_OUT - BROW_IN)
        lower = np.interp(t, [0.0, 0.3, 0.62, 0.82, 1.0], [zm - 0.0022, zm - 0.0015, zm - 0.0004, zm - 0.0008, zm - 0.0028])
        th = np.interp(t, [0.0, 0.12, 0.4, 0.62, 0.78, 0.9, 1.0], [0.0066, 0.0078, 0.0079, 0.0070, 0.0056, 0.0040, 0.0020])
        return lower + th / 2, th
    return at


def brow_ink(t):
    """Painted height of the brow along it, as a share of 0.0079 m, and how far its middle sits above the card's:
    thicker through the body than the card's own line (`brow_shape`, which only places the strip), mostly upwards."""
    base = np.interp(t, [0.0, 0.12, 0.4, 0.62, 0.78, 0.9, 1.0], [0.84, 0.98, 1.0, 0.89, 0.71, 0.5, 0.26])
    full = base * np.interp(t, [0.0, 0.12, 0.5, 0.78, 1.0], [1.08, 1.18, 1.20, 1.14, 1.04])
    up = 0.55 * (full - base)
    return full * np.interp(t, [0.0, 0.55, 0.72, 0.9, 1.0], [1.0, 1.0, 1.30, 1.30, 1.10]), up    # a fuller outer third


def brow_texture():
    """u: inner -> outer end, v: below -> above the brow (card half height = 0.8 brow heights). Hairs 0.1-0.2 mm."""
    W, H = 1024, 256
    mm = (W / ((BROW_OUT - BROW_IN) * 1000), H / (0.0079 * 1.6 * 1000))      # pixels per mm along u and v
    alpha = np.zeros((H, W))
    col = np.ones((H, W, 3)) * rgb("3A2A22")
    rng = np.random.default_rng(11)
    for k in range(1150):
        t = rng.random() ** 0.92
        v = rng.triangular(-1.0, -0.05, 1.0)
        if t < 0.28 and rng.random() < 0.40 * (1 - t / 0.28):
            continue                                                       # inner end at half density
        if t > 0.60 and rng.random() < 0.55 * (t - 0.60) / 0.40:
            continue                                                       # and the tail thins out
        th, up = brow_ink(t)
        x, y = t * W, H / 2 + (v * th + up) * H / (2 * 1.6)
        ang = math.radians(np.interp(t, [0, 0.12, 0.3, 0.65, 1.0], [70, 48, 23, 5, -18]) - 20 * v * min(1, t * 2.5)
                           + rng.uniform(-11, 11))
        length = rng.uniform(3.0, 5.6) * (0.7 if t < 0.14 else 1.0)          # mm
        width = rng.uniform(0.11, 0.20)
        shade = rgb("2A1C16") + (rgb("503B30") - rgb("2A1C16")) * rng.random() ** 2
        strength = rng.uniform(0.62, 0.98) * (0.72 if t < 0.12 else 1.0) * min(1.0, 1.45 - 0.62 * t / 0.75) * (1 - 0.30 * smooth(0.70, 1.0, t))
        bend = rng.uniform(-0.5, 0.15)
        pts = []
        px, py = x - 0.35 * length * math.cos(ang) * mm[0], y - 0.35 * length * math.sin(ang) * mm[1]
        for s in range(9):
            pts.append((px, py))
            a2 = ang + bend * (s / 8 - 0.5)
            px += length / 8 * math.cos(a2) * mm[0]
            py += length / 8 * math.sin(a2) * mm[1]
        for s in range(8):
            (ax, ay), (bx, by) = pts[s], pts[s + 1]
            r = width / 2 * (1 - 0.75 * (s / 8) ** 1.5)                    # mm
            x0, x1 = int(max(min(ax, bx) - 3, 0)), int(min(max(ax, bx) + 4, W))
            y0, y1 = int(max(min(ay, by) - 3, 0)), int(min(max(ay, by) + 4, H))
            if x0 >= x1 or y0 >= y1:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
            ex, ey = (bx - ax) / mm[0], (by - ay) / mm[1]
            qx, qy = (gx - ax) / mm[0], (gy - ay) / mm[1]
            u = np.clip((qx * ex + qy * ey) / (ex * ex + ey * ey + 1e-9), 0, 1)
            d = np.hypot(qx - u * ex, qy - u * ey)
            cov = np.clip((r - d) * mm[1] + 0.5, 0, 1) * strength * (1 - 0.35 * (s / 8))
            old = alpha[y0:y1, x0:x1]
            new = old + cov * (1 - old)
            col[y0:y1, x0:x1] += (shade - col[y0:y1, x0:x1]) * (cov / np.maximum(new, 1e-6))[..., None]
            alpha[y0:y1, x0:x1] = new
    u, v = np.meshgrid((np.arange(W) + 0.5) / W, (np.arange(H) + 0.5) / H * 2 - 1)
    th, up = brow_ink(u)
    bed = 0.44 * smooth(1.05, 0.25, np.abs(v - up / 1.6) * 1.6 / th) * smooth(0.02, 0.30, u) * smooth(0.95, 0.45, u)
    alpha = bed + alpha * (1 - bed)
    alpha *= smooth(0.0, 0.015, u) * smooth(1.0, 0.985, u) * smooth(1.0, 0.92, np.abs(v))
    return save_png("face_brow.png", np.dstack([col, alpha]))


def make_brows(F, tree):
    at = brow_shape(F.S)
    nu, nv = 26, 6
    mat = material("AVM_Brow", brow_texture(), 0.85, alpha="blend", spec=0.1)
    verts, faces, uv = [], [], []
    for side in (1, -1):
        base = len(verts)
        for i in range(nu):
            t = i / (nu - 1)
            ax = BROW_IN + t * (BROW_OUT - BROW_IN)
            zc, _ = at(ax)
            for j in range(nv):
                v = -1 + 2 * j / (nv - 1)
                z = zc + v * 0.0079 * 0.8 + (0.0003 * math.sin(t * 9) if side < 0 else 0)
                hit = tree.ray_cast(Vector((side * ax, -1.0, z)), Vector((0, 1, 0)))
                verts.append(hit[0] + hit[1] * 0.0008)
        for i in range(nu - 1):
            for j in range(nv - 1):
                q = base + i * nv + j
                f = [q, q + nv, q + nv + 1, q + 1] if side > 0 else [q, q + 1, q + nv + 1, q + nv]
                faces.append(f)
                uv.append([((c - base) // nv / (nu - 1), (c - base) % nv / (nv - 1)) for c in f])
    o = new_obj("AV_Brows", verts, faces, [mat], uv=uv)
    o.visible_shadow = False
    return o


# ---------------------------------------------------------------- teeth, tongue
# one side, from the midline: central, lateral, canine, two premolars, first molar (metres along the arch)
TOOTH_W = (0.0086, 0.0066, 0.0072, 0.0064, 0.0062, 0.0070)
ARCH_HALF, ARCH_DEPTH = 0.0245, 0.0240          # half width and depth of the upper arch
CROWN, GUM = 0.0128, 0.0150                     # height of the enamel and of the whole band
TEETH_EDGE = -0.0005                            # biting edge of the upper arch from the lip parting line: one level line


def teeth_texture():
    """u: along the arch (molar to molar), v: from the biting edge (0) to the top of the gum (1)."""
    W, H = 1024, 192
    total = sum(TOOTH_W)
    u, v = np.meshgrid((np.arange(W) + 0.5) / W, (np.arange(H) + 0.5) / H)
    s_, z = np.abs(u - 0.5) * 2 * total, v * GUM
    bounds = np.r_[0.0, np.cumsum(TOOTH_W)]
    k = np.clip(np.searchsorted(bounds, s_) - 1, 0, len(TOOTH_W) - 1)
    f = np.clip((s_ - bounds[k]) / np.array(TOOTH_W)[k], 0, 1)         # 0..1 across the tooth
    gap = np.min(np.abs(s_[..., None] - bounds), axis=-1)
    enamel = rgb("EDE6DA") + (rgb("D9CDBA") - rgb("EDE6DA")) * smooth(0.0065, 0.0128, z)[..., None]
    enamel = enamel * (1 - 0.10 * (2 * np.abs(f - 0.5)) ** 4)[..., None]           # each crown is rounded
    enamel += (rgb("A8927E") - enamel) * (0.75 * g1(gap / 0.00022))[..., None]
    enamel *= (1 - 0.22 * smooth(0.012, total, s_))[..., None]                     # darker towards the back
    margin = CROWN - 0.0014 * g1(gap / 0.0012)                                     # the gum dips between teeth
    gum = rgb("B9625F") + (rgb("8E4343") - rgb("B9625F")) * smooth(CROWN, GUM, z)[..., None]
    col = enamel + (gum - enamel) * smooth(margin - 0.00025, margin + 0.00025, z)[..., None]
    return save_png("face_teeth.png", col)


def teeth_arches(F):
    """Two smooth arches with rounded crowns: (vertices, faces, uv, 1 where the vertex is of the lower jaw)."""
    total = sum(TOOTH_W)
    bounds = np.r_[0.0, np.cumsum(TOOTH_W)]
    half = np.unique(np.r_[np.concatenate([[a, a + 0.0007, (a + b) / 2, b - 0.0007] for a, b in zip(bounds, bounds[1:])]), total])
    s_all = np.r_[-half[::-1], half[1:]]
    # the arch: a parabola-like curve of length `total` per side
    t = np.linspace(0, 1.25, 400)
    curve = np.c_[ARCH_HALF * np.sin(t * math.pi / 2.5), ARCH_DEPTH * (t / 1.25) ** 2.2]
    length = np.r_[0, np.cumsum(np.linalg.norm(np.diff(curve, axis=0), axis=1))]
    curve *= total / length[-1]
    length *= total / length[-1]
    # profile: (depth behind the front, height from the biting edge)
    prof = ((0.0011, 0.0), (0.0001, 0.0009), (-0.0004, 0.0040), (0.0, CROWN - 0.0012), (0.0008, CROWN + 0.0008),
            (0.0012, GUM), (0.0036, GUM), (0.0032, 0.0012), (0.0024, 0.0))
    st = F.S["stomion"].astype(float)
    verts, faces, uv, lower = [], [], [], []
    for low in (False, True):
        y0 = st[1] + 0.0070 + (0.0031 if low else 0.0)
        edge = st[2] + (-0.0026 if low else TEETH_EDGE)
        scale = 0.93 if low else 1.0
        base = len(verts)
        for s_ in s_all:
            a = abs(s_)
            x = np.interp(a, length, curve[:, 0]) * np.sign(s_) * scale
            y = np.interp(a, length, curve[:, 1])
            dx = np.interp(a + 4e-4, length, curve[:, 0]) - np.interp(a - 4e-4, length, curve[:, 0])
            dy = np.interp(a + 4e-4, length, curve[:, 1]) - np.interp(a - 4e-4, length, curve[:, 1])
            n = np.array((-dy * np.sign(s_) if s_ else 0.0, dx))           # inwards
            n /= np.linalg.norm(n)
            for depth, h in prof:
                verts.append((x + n[0] * depth, y0 + y + n[1] * depth, edge - h if low else edge + h))
                lower.append(1.0 if low else 0.0)
        m = len(prof)
        coord = lambda i, j: (0.5 + s_all[i] / total / 2, prof[j % m][1] / GUM)
        for i in range(len(s_all) - 1):
            for j in range(m):
                q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
                if low:
                    q = q[::-1]
                faces.append([base + a * m + b % m for a, b in q])
                uv.append([coord(a, b) for a, b in q])
        for i, flip in ((0, False), (len(s_all) - 1, True)):
            cap = [(i, j) for j in range(m)]
            if flip != low:
                cap = cap[::-1]
            faces.append([base + a * m + b for a, b in cap])
            uv.append([coord(a, b) for a, b in cap])
    return np.array(verts), faces, uv, np.array(lower)


def make_mouth(F):
    d = assets()
    V, faces, uv, lower = teeth_arches(F)
    mt = material("AVM_Teeth", teeth_texture(), 0.28, spec=0.4)
    o = new_obj("AV_Teeth", V, faces, [mt], uv=uv)
    import bmesh
    bm = bmesh.new(); bm.from_mesh(o.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(o.data); bm.free()
    teeth = (V, lower)
    tongue = Proxy(os.path.join(d, "tongue/tongue01/tongue01.mhclo"))
    mg = material("AVM_Tongue", None, 0.45, flat="A9504E", spec=0.3)
    g = new_obj("AV_Tongue", F.in_mouth(tongue), tongue.faces, [mg], uv=tongue.uv)
    return (o, teeth), (g, tongue)


UPPER_TEETH, LOWER_TEETH = slice(15060, 15128), slice(14992, 15060)      # MPFB helper vertices of the two jaws


def upper_share(proxy):
    w = proxy.w * ((proxy.i >= UPPER_TEETH.start) & (proxy.i < UPPER_TEETH.stop))
    return w.sum(1) / proxy.w.sum(1)


def rigid(a, b):
    """The rotation and translation that best take points a to points b, as a function."""
    ca, cb = a.mean(0), b.mean(0)
    U, _, Vt = np.linalg.svd((b - cb).T @ (a - ca))
    R = U @ np.diag((1, 1, np.sign(np.linalg.det(U @ Vt)))) @ Vt
    return lambda p: (p - ca) @ R.T + cb


# ---------------------------------------------------------------- skin
SKIN_BASE, SKIN_ROUGH = "D79875", 0.52          # the body below the collar is exactly this
ORANGE_CUT = 0.09                               # share of the face's colour pulled towards grey
BLUSH = 0.60                                    # share of the first cheek and nose blush that is left
FOREHEAD = (0.070, 0.155, 0.220)                   # forehead albedo taken down per channel: the render reads it as the arms
SHADE = (0.105, 0.110, 0.105)                   # painted darkening under cheekbones and jaw, about 5 L


def triangles(me):
    """(loop indices, vertex indices) of the render triangles, taken once from the real positions."""
    me.calc_loop_triangles()
    loops = np.array([t.loops[:] for t in me.loop_triangles])
    return loops, np.array([t.vertices[:] for t in me.loop_triangles])


def rasterize(tris, values, uv, size):
    """A per-vertex 3-vector (position, normal, mask) under every texel covered by the UV layout."""
    pos = np.zeros((size, size, 3))
    done = np.zeros((size, size), bool)
    for loops, verts in zip(*tris):
        q = uv[loops] * size - 0.5
        x0, y0 = np.maximum(np.floor(q.min(0) - 0.6).astype(int), 0)
        x1, y1 = np.minimum(np.ceil(q.max(0) + 0.6).astype(int), size - 1)
        if x1 < x0 or y1 < y0:
            continue
        e1, e2 = q[1] - q[0], q[2] - q[0]
        det = e1[0] * e2[1] - e1[1] * e2[0]
        if abs(det) < 1e-9:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) - q[0, 0], np.arange(y0, y1 + 1) - q[0, 1])
        u = (gx * e2[1] - gy * e2[0]) / det
        v = (gy * e1[0] - gx * e1[1]) / det
        tol = 0.6 / math.sqrt(abs(det))
        m = (u >= -tol) & (v >= -tol) & (u + v <= 1 + tol)
        ys, xs = np.nonzero(m)
        P = values[verts]
        pos[ys + y0, xs + x0] = P[0] + u[m][:, None] * (P[1] - P[0]) + v[m][:, None] * (P[2] - P[0])
        done[ys + y0, xs + x0] = True
    return pos, done


def vnoise(P, cell, seed):
    """Value noise in space, 0..1, features of size `cell` metres."""
    q = P / cell
    i = np.floor(q).astype(np.int64)
    f = q - i
    f = f * f * (3 - 2 * f)

    def h(dx, dy, dz):
        k = (i[:, 0] + dx) * 73856093 ^ (i[:, 1] + dy) * 19349663 ^ (i[:, 2] + dz) * 83492791 ^ (seed * 2654435761)
        k = (k ^ (k >> 13)) * 1274126177
        return ((k ^ (k >> 16)) & 0xFFFF) / 65535.0
    out = 0
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                out = out + h(dx, dy, dz) * (f[:, 0] if dx else 1 - f[:, 0]) * (f[:, 1] if dy else 1 - f[:, 1]) \
                    * (f[:, 2] if dz else 1 - f[:, 2])
    return out


def poly_dist(x, z, poly):
    """Signed distance (positive inside) of points to a closed polygon."""
    d = np.full(len(x), 9.0)
    inside = np.zeros(len(x), bool)
    for (x1, z1), (x2, z2) in zip(poly, poly[1:] + poly[:1]):
        ex, ez = x2 - x1, z2 - z1
        u = np.clip(((x - x1) * ex + (z - z1) * ez) / (ex * ex + ez * ez + 1e-12), 0, 1)
        d = np.minimum(d, np.hypot(x - x1 - u * ex, z - z1 - u * ez))
        cross = (z1 > z) != (z2 > z)
        inside ^= cross & (x < x1 + (z - z1) * ex / (ez if ez else 1e-12))
    return np.where(inside, d, -d)


LIP_AO_FLOOR = 0.87                           # least occlusion value kept on the lip line
LIP_AO_SOFT = 0.0028                          # half height of the lifted band, m (Gaussian)


def paint_skin(F, body, surf, size=2048):
    S, V = F.S, F.V
    me = body.data
    while me.uv_layers:
        me.uv_layers.remove(me.uv_layers[0])
    me.uv_layers.new(name="UVMap").data.foreach_set("uv", surf.uv.astype(np.float32).ravel())
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
    pos, done = rasterize(F.tris, co.reshape(-1, 3).astype(float), surf.uv, size)
    head = done & (pos[..., 2] > 1.47) & (np.abs(pos[..., 0]) < 0.12)
    color = np.ones((size, size, 3)) * rgb(SKIN_BASE)
    rough = np.full((size, size), SKIN_ROUGH)
    P = pos[head]
    n = len(P)
    x, y, z = P[:, 0], P[:, 1], P[:, 2]
    A = np.c_[np.abs(x), y, z]
    col = np.tile(rgb(SKIN_BASE), (n, 1))
    ro = np.full(n, 0.50)

    def blend(hex_, w):
        col[:] += (rgb(hex_) - col) * np.clip(w, 0, 1)[:, None]

    tip, sub, st, chin = (S[k].astype(float) for k in ("nose_tip", "subnasale", "stomion", "chin"))
    eye = F.eye
    above = smooth(1.475, 1.515, z)                      # fades to the body colour before the collar
    face = smooth(-0.06, -0.11, y)
    # three zones: yellower forehead, redder middle third, cooler and greyer lower third
    blend("D6A077", 0.55 * smooth(eye[2] + 0.012, eye[2] + 0.04, z))
    blend("D38E74", 0.36 * g1((z - (sub[2] + 0.012)) / 0.028) * above)
    blend("C4937C", 0.45 * smooth(st[2] + 0.028, st[2] + 0.004, z) * face * above)
    blend("C96652", BLUSH * (0.30 * gauss(A, (0.040, -0.138, sub[2] + 0.013), (0.024, 0.048, 0.018))
                             + 0.30 * gauss(A, tuple(tip), (0.013, 0.014, 0.012))
                             + 0.20 * gauss(A, (0.016, tip[1] + 0.014, tip[2] - 0.005), (0.009, 0.014, 0.009)))
          + 0.14 * gauss(A, (0.0, chin[1], chin[2] + 0.012), (0.014, 0.020, 0.009)))
    ears = np.zeros(N_ALL, bool); ears[S["ears"]] = True
    from mathutils.kdtree import KDTree
    ek = KDTree(int(ears.sum()))
    for i, k in enumerate(np.nonzero(ears)[0]):
        ek.insert(V[k], i)
    ek.balance()
    side_pts = np.nonzero((np.abs(x) > 0.035) & (z > 1.60) & (z < 1.75))[0]
    d_ear = np.full(n, 1.0)
    for i in side_pts:
        d_ear[i] = ek.find(P[i])[2]
    ear_w = smooth(0.004, 0.0005, d_ear)
    blend("C9705C", 0.45 * ear_w * smooth(0.062, 0.078, np.abs(x)))
    # soft mottling
    m1, m2 = vnoise(P, 0.0048, 1), vnoise(P, 0.0016, 2)
    col *= (1 + ((m1 - 0.5) * 0.055 + (m2 - 0.5) * 0.045) * above)[:, None]
    blend("BF7560", np.clip(vnoise(P, 0.0030, 3) - 0.62, 0, 1) * 0.55 * face * above)
    # clean-shaven beard shadow with follicle noise
    lip_z = st[2]
    beard = np.maximum.reduce([
        gauss(A, (0.0, chin[1] + 0.006, chin[2] + 0.010), (0.034, 0.040, 0.022)),
        gauss(A, (0.0, st[1] - 0.004, lip_z + 0.0125), (0.022, 0.022, 0.0055)),
        0.85 * gauss(A, (0.050, -0.098, lip_z - 0.025), (0.024, 0.052, 0.021)),
        0.55 * gauss(A, (0.066, -0.055, lip_z + 0.012), (0.012, 0.030, 0.030))])
    fol = vnoise(P, 0.00055, 4)
    blend("8E776B", beard * (0.17 + 0.30 * smooth(0.60, 0.85, fol)) * above)
    # eyes: lid warmth, crease, orbit shade, waterline and caruncle
    lid = F.lids()
    ax = A[:, 0]
    front = smooth(eye[1] - 0.002, eye[1] - 0.008, y)
    across = smooth(eye[0] - 0.017, eye[0] - 0.008, ax) * smooth(eye[0] + 0.018, eye[0] + 0.008, ax) * front
    zu, zl = np.interp(ax, lid["x"], lid["up"]), np.interp(ax, lid["x"], lid["low"])
    xin = smooth(lid["x"][0] - 0.001, lid["x"][0] + 0.002, ax) * smooth(lid["x"][-1] + 0.001, lid["x"][-1] - 0.002, ax) * front
    blend("B27563", 0.30 * gauss(A, (eye[0], eye[1] - 0.012, eye[2] + 0.001), (0.019, 0.016, 0.011)))
    blend("9C5B47", 0.50 * g1((z - zu - 0.0038) / 0.0009) * across)
    blend("AC6C5A", 0.50 * g1((z - zu - 0.0002) / 0.0007) * xin)
    blend("C78074", 0.70 * g1((z - zl + 0.0001) / 0.0006) * xin)
    blend("B9806F", 0.16 * g1((z - zl + 0.0042) / 0.0016) * across)
    inner = gauss(A, (lid["x"][0] + 0.0012, eye[1] - 0.009, lid["low"][0]), (0.0022, 0.006, 0.0016))
    blend("B85F5C", 0.9 * inner)
    ro = ro + (0.30 - ro) * np.clip(g1((z - zl + 0.0001) / 0.0007) * xin + inner, 0, 1)
    # skin under the brows
    at = brow_shape(S)
    zc, th = at(ax)
    brow = g1((z - zc - 0.0004) / (th * 0.56)) * smooth(BROW_IN, BROW_IN + 0.009, ax) * smooth(BROW_OUT, BROW_OUT - 0.008, ax) \
        * smooth(-0.11, -0.13, y)
    blend("7A503E", 0.22 * brow)
    # nostrils and wing shade
    hole = gauss(A, (0.0102, sub[1] - 0.012, sub[2] + 0.0122), (0.0052, 0.0076, 0.0068))
    hole = hole * smooth(0.30, -0.20, F.N_tex[head][:, 2]) * smooth(sub[2] + 0.0142, sub[2] + 0.0110, z) \
        * smooth(0.0165, 0.0138, A[:, 0])                              # not up the outside of the wing
    blend("6E332A", 0.75 * smooth(0.12, 0.85, hole))
    blend("4E1F1B", 0.85 * smooth(0.45, 0.95, hole))
    # lips: a painted M-shaped border, 1.2 mm blend, darker upper, warmer fuller lower, fine vertical lines
    top, bot = list(S["lip_top"]), list(S["lip_bottom"])

    def half(ids):
        return [(abs(V[i, 0]), V[i, 2]) for i in ids]
    contact = V[S["contact_up"]]
    contact = contact[np.argsort(np.abs(contact[:, 0]))]
    cz = np.interp(ax, np.abs(contact[:, 0]), contact[:, 2])
    right = half(top) + half(bot)[::-1]
    outline = right + [(-a, b) for a, b in right[::-1]]
    lipfront = smooth(st[1] + 0.016, st[1] + 0.010, y)
    d = poly_dist(x, z, outline)
    lipw = smooth(-0.0007, 0.0007, d) * lipfront * (ax < 0.03)
    upper = smooth(-0.0003, 0.0003, z - cz)
    lc = rgb("B16157") + (rgb("BA7062") - rgb("B16157")) * upper[:, None]
    lc = lc + (rgb("B6695D") - lc) * (0.35 * gauss(A, (0.0, st[1], st[2] - 0.0062), (0.010, 0.02, 0.0030)))[:, None]
    lines = vnoise(P * (1.0, 0.12, 0.10), 0.00062, 6)
    lc = lc * (1 + (lines - 0.5) * 0.12)[:, None]
    col = col + (lc - col) * (0.90 * lipw)[:, None]
    blend("A96456", 0.28 * g1((d + 0.0001) / 0.0006) * lipfront * (1 - upper) * (ax < 0.022))      # soft edge
    blend("E7B295", 0.07 * g1((z - (np.interp(ax, [a for a, _ in half(top)], [b for _, b in half(top)]) + 0.0010)) / 0.0007)
          * smooth(0.011, 0.007, ax) * lipfront)                      # the light ridge of the cupid's bow
    slit = g1((z - cz) / 0.00075) * smooth(0.0240, 0.0196, ax) * smooth(st[1] + 0.016, st[1] + 0.010, y)
    blend("824039", 0.75 * slit)
    deep = np.zeros(N_ALL); deep[S["mouth_inside"]] = 1
    deep = F.deep_tex[head]
    blend("551C1D", deep)
    # short-hair shade on the scalp: density 0..1 per base vertex, so the cut has no hard edge
    if F.scalp_tex is not None:
        dens = np.clip(F.scalp_tex[head], 0, 1)
        ear_c = V[ears & (V[:, 0] > 0)].mean(0)
        behind = smooth(ear_c[1] + 0.004, ear_c[1] + 0.014, y) * smooth(ear_c[2] - 0.012, ear_c[2] + 0.004, z) \
            * smooth(ear_c[2] + 0.050, ear_c[2] + 0.030, z) * smooth(0.040, 0.022, d_ear) * (1 - smooth(0.75, 1.0, F.ear_tex[head]))
        dens = (dens + (0.92 - dens) * behind * (dens < 0.92)) * (0.82 + 0.36 * vnoise(P, 0.0009, 12))
        blend("3B2A20", SCALP_STRENGTH * dens ** 1.25)
        ro = ro + (0.60 - ro) * np.clip(dens, 0, 1)
    # mole on his left, and a few faint freckles
    hit = F.tree.ray_cast(Vector((0.0395, -1.0, st[2] - 0.0150)), Vector((0, 1, 0)))[0]
    r = np.linalg.norm(P - np.array(hit), axis=1) + (vnoise(P, 0.0006, 9) - 0.5) * 0.00045
    blend("5A3A2C", 0.95 * smooth(0.00150, 0.00075, r))
    rng = np.random.default_rng(5)
    for _ in range(70):
        fx = rng.choice((-1, 1)) * rng.triangular(0.0, 0.030, 0.050)
        fz = tip[2] + rng.triangular(-0.008, 0.008, 0.022)
        h_ = F.tree.ray_cast(Vector((fx, -1.0, fz)), Vector((0, 1, 0)))[0]
        if h_ is None:
            continue
        rr = np.linalg.norm(P - np.array(h_), axis=1)
        blend("A8654A", 0.28 * rng.uniform(0.3, 1) * smooth(rng.uniform(0.0006, 0.0011), 0.0002, rr))
    # roughness zones with fine breakup
    fore = smooth(eye[2] + 0.014, eye[2] + 0.03, z) * face
    ro = ro + (0.45 - ro) * np.clip(fore + 0.7 * gauss(A, tuple(tip), (0.014, 0.022, 0.028)), 0, 1)
    ro = ro + (0.47 - ro) * gauss(A, (0.042, -0.132, sub[2] + 0.010), (0.024, 0.040, 0.020))
    ro = ro + (0.53 - ro) * np.clip(beard, 0, 1)
    ro = ro + (0.42 - ro) * gauss(A, (eye[0], eye[1] - 0.012, eye[2]), (0.018, 0.016, 0.010))
    ro = ro + (0.40 - ro) * lipw
    ro = ro + (vnoise(P, 0.0013, 7) - 0.5) * 0.09 * (1 - lipw)
    ro = ro + (0.62 - ro) * deep
    ro = SKIN_ROUGH + (ro - SKIN_ROUGH) * above
    # less orange over the face, the rose of nose and cheeks kept
    rose = np.clip(gauss(A, (0.040, -0.138, sub[2] + 0.013), (0.021, 0.040, 0.016))
                   + gauss(A, tuple(tip), (0.013, 0.014, 0.012)) + lipw, 0, 1)
    grey = col @ (0.299, 0.587, 0.114)
    calm_skin = smooth(-0.045, -0.085, y) * smooth(chin[2] - 0.035, chin[2] + 0.01, z) * (1 - rose)
    fore_w = smooth(eye[2] + 0.010, eye[2] + 0.034, z) * face       # soft lower edge, above the brows
    fore_w *= 1 - 0.55 * smooth(eye[2] + 0.028, eye[2] + 0.058, z)  # the hairline sits in the fringe's shade: orange there
    col += (grey[:, None] - col) * (ORANGE_CUT * calm_skin * (1 - fore_w))[:, None]
    col *= 1 - np.array(FOREHEAD) * fore_w[:, None]
    # shade that slims the lower face: the hollow under the cheekbones, the side planes and the underside of the jaw
    normal = F.N_tex[head]
    normal = normal / np.maximum(np.linalg.norm(normal, axis=1), 1e-9)[:, None]
    hollow = np.zeros(n)
    a_, b_ = np.array((0.068, -0.075, st[2] + 0.024)), np.array((0.040, -0.128, st[2] + 0.001))
    along = np.clip(((A - a_) @ (b_ - a_)) / ((b_ - a_) @ (b_ - a_)), 0, 1)
    off = (A - a_ - along[:, None] * (b_ - a_)) / np.array((0.014, 0.022, 0.009))
    hollow = np.exp(-(off * off).sum(1)) * (1 - 0.35 * along)
    jaw_side = smooth(0.45, 0.85, np.abs(normal[:, 0])) * smooth(0.033, 0.048, A[:, 0]) * smooth(st[2] + 0.030, st[2] - 0.004, z) \
        * smooth(chin[2] - 0.004, chin[2] + 0.022, z) * smooth(-0.030, -0.065, y)
    under = smooth(-0.15, -0.60, normal[:, 2]) * smooth(chin[2] - 0.028, chin[2] - 0.004, z) \
        * smooth(st[2] - 0.012, st[2] - 0.028, z) * smooth(-0.030, -0.065, y)
    shade = np.clip(0.95 * hollow + 1.00 * jaw_side + 0.90 * under, 0, 1) * (1 - lipw)
    col *= 1 - np.array(SHADE) * shade[:, None]
    # roughness breaks up in patches of about a centimetre, +-0.08; only small spots get smoother
    patch = vnoise(P, 0.0075, 21) - 0.5
    ro = ro + np.where(patch > 0, 0.16, 0.10) * patch * above * (1 - lipw) * (1 - deep)
    col = rgb(SKIN_BASE) + (col - rgb(SKIN_BASE)) * above[:, None]
    color[head], rough[head] = col, ro
    # the line between the lips: viewers that apply the baked occlusion turn it hard, so lift it there (to the corners)
    lift = np.zeros((size, size))
    lift[head] = np.exp(-((z - cz) / LIP_AO_SOFT) ** 2) * smooth(0.031, 0.026, ax) * lipfront * np.clip(1 - deep, 0, 1)

    # pad the islands
    mask = done.copy()
    for _ in range(6):
        for ax_, s in ((0, 1), (0, -1), (1, 1), (1, -1)):
            m = ~mask & np.roll(mask, s, ax_)
            color[m] = np.roll(color, s, ax_)[m]
            rough[m] = np.roll(rough, s, ax_)[m]
            lift[m] = np.roll(lift, s, ax_)[m]
            mask |= m
    assert np.isfinite(color).all() and np.isfinite(rough).all()
    tint = read_png(os.path.join(MAPS, "body_tint.png"))               # elbows and knuckles; clear on the head
    k = size // tint.shape[0]
    tint = tint.repeat(k, 0).repeat(k, 1)
    color += (tint[..., :3] - color) * tint[..., 3:]
    cimg = save_png("face_color.png", color)
    half_ = rough.reshape(size // 2, 2, size // 2, 2).mean((1, 3))
    ao = read_png(os.path.join(MAPS, "body_ao.png"))[..., 0]           # occlusion: glTF reads it from red
    ao = ao + np.maximum(LIP_AO_FLOOR - ao, 0) * lift.reshape(size // 2, 2, size // 2, 2).mean((1, 3))
    orm = np.dstack([ao, half_, np.zeros_like(half_)])
    mat = material("AVM_Skin", cimg, SKIN_ROUGH, orm=save_png("face_orm.png", orm, data=True), spec=0.42)
    b = mat.node_tree.nodes["Principled BSDF"]
    b.inputs["Subsurface Weight"].default_value = 0.40
    b.inputs["Subsurface Radius"].default_value = (1.0, 0.36, 0.20)
    b.inputs["Subsurface Scale"].default_value = 0.0045
    me.materials.clear()
    me.materials.append(mat)
    me.polygons.foreach_set("material_index", np.zeros(len(me.polygons), np.int32))
    skin_maps(mat)


def skin_maps(mat=None):
    """The baked maps on the skin material: body_normal.png, and the red channel of face_orm.png as the glTF
    occlusion (EEVEE ignores it; the exporter looks for the "glTF Material Output" group). Safe to run twice, and on
    the material of the released body.blend, which predates the maps."""
    mat = mat or bpy.data.materials["AVM_Skin"]
    nt = mat.node_tree
    b = nt.nodes["Principled BSDF"]
    if "skin_normal" not in nt.nodes:
        t = nt.nodes.new("ShaderNodeTexImage"); t.name = "skin_normal"
        t.image = bpy.data.images.load(os.path.join(MAPS, "body_normal.png"), check_existing=True)
        t.image.colorspace_settings.name = "Non-Color"
        n = nt.nodes.new("ShaderNodeNormalMap"); n.uv_map = "UVMap"
        nt.links.new(t.outputs["Color"], n.inputs["Color"])
        nt.links.new(n.outputs["Normal"], b.inputs["Normal"])
    if "skin_occlusion" not in nt.nodes:
        orm = b.inputs["Roughness"].links[0].from_node          # Separate Color of face_orm.png
        group = bpy.data.node_groups.get("glTF Material Output")
        if group is None:
            group = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
            group.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
        g = nt.nodes.new("ShaderNodeGroup"); g.node_tree = group; g.name = "skin_occlusion"
        nt.links.new(orm.outputs["Red"], g.inputs["Occlusion"])


# ---------------------------------------------------------------- shading
def soften_wing(body, sub):
    """The head fit leaves a tiny fold in each nose wing crease that reads as a drawn hairline. Vertices stay where
    they are (the rest shape is frozen): only the shading normals around the fold are evened out."""
    me = body.data
    co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(float)
    region = (np.abs(co[:, 0]) > 0.0095) & (np.abs(co[:, 0]) < 0.026) & (co[:, 1] < sub[1] + 0.012) \
        & (co[:, 2] > sub[2] + 0.003) & (co[:, 2] < sub[2] + 0.026)
    faces_at = {}
    for p in me.polygons:
        for a, b in zip(p.vertices, list(p.vertices[1:]) + [p.vertices[0]]):
            faces_at.setdefault((min(a, b), max(a, b)), []).append(p.normal.copy())
    bad = np.zeros(len(co), bool)
    for (a, b), n in faces_at.items():
        if region[a] and region[b] and len(n) == 2 and n[0].dot(n[1]) < 0.35:
            bad[a] = bad[b] = True
    edges = np.array(list(faces_at))
    near = bad.copy()
    for _ in range(2):
        grow = near.copy()
        for a, b in (edges.T, edges.T[::-1]):
            grow[a] |= near[b]
        near = grow
    auto = np.array([v.normal for v in me.vertices])
    n = auto.copy()
    n[bad] = 0
    for _ in range(12):
        acc = n.copy()
        for a, b in (edges.T, edges.T[::-1]):
            np.add.at(acc, a, n[b])
        length = np.linalg.norm(acc, axis=1)[:, None]
        n = np.where(near[:, None], acc / np.maximum(length, 1e-9), auto)
    me.normals_split_custom_set_from_vertices([tuple(v) if m else (0.0, 0.0, 0.0) for v, m in zip(n, near)])
    return int(bad.sum()), int(near.sum())


# ---------------------------------------------------------------- face units
def target(name):
    """Offsets of one face-unit target in Blender axes, MPFB base units."""
    delta = np.zeros((N_ALL, 3))
    for line in open(glob.glob(os.path.join(PACKS, "*/targets/*/%s.target" % name))[0]):
        p = line.split()
        if len(p) == 4 and not line.startswith("#"):
            delta[int(p[0])] = np.array((float(p[1]), -float(p[3]), float(p[2]))) * 0.1
    return delta


def unit_names():
    return sorted(os.path.basename(p)[:-7] for p in glob.glob(os.path.join(PACKS, "*/targets/*/*.target"))
                  if os.path.getsize(p) > 100)


def jacobians(base, final, faces):
    """Per-vertex linear map from MPFB base offsets to offsets on the fitted shape."""
    e = np.array(sorted({(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1])}))
    i, j = np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]]
    p, q = (base[j] - base[i]) * K, final[j] - final[i]
    n = len(base)
    PP, QP = np.zeros((n, 3, 3)), np.zeros((n, 3, 3))
    np.add.at(PP, i, p[:, :, None] * p[:, None, :])
    np.add.at(QP, i, q[:, :, None] * p[:, None, :])
    reg = 0.15 * np.trace(PP, axis1=1, axis2=2)[:, None, None] / 3 + 1e-12
    J = (QP + reg * np.eye(3)) @ np.linalg.inv(PP + reg * np.eye(3))
    deg = np.bincount(i, minlength=n)[:, None, None]
    for _ in range(4):
        acc = np.zeros_like(J)
        np.add.at(acc, i, J[j])
        J = np.where(deg > 0, 0.5 * J + 0.5 * acc / np.maximum(deg, 1), J)
    return J * K


class Relax:
    """Weighted Laplacian relaxation of body-vertex offsets."""

    def __init__(self, faces):
        self.e = np.array(sorted({(min(a, b), max(a, b)) for f in faces if max(f) < N_BODY for a, b in zip(f, f[1:] + f[:1])}))
        self.deg = np.maximum(np.bincount(self.e.ravel(), minlength=N_ALL), 1)[:, None]

    def __call__(self, co, w, iters):
        ids = np.nonzero(w > 1e-3)[0]
        if not len(ids):
            return co
        out = co.copy()
        for _ in range(iters):
            acc = np.zeros_like(out)
            np.add.at(acc, self.e[:, 0], out[self.e[:, 1]])
            np.add.at(acc, self.e[:, 1], out[self.e[:, 0]])
            out[ids] += (acc[ids] / self.deg[ids] - out[ids]) * (0.6 * w[ids])[:, None]
        return out


def blink_delta(rest, lid, close=1.0):
    """Skin around the eyes at `close` (0 open .. 1 shut): the upper lid rides down over the eyeball to the lower
    lid line; the corners stay where they are."""
    x, y, z = rest[:, 0], rest[:, 1], rest[:, 2]
    ax = np.abs(x)
    up, low = np.interp(ax, lid["x"], lid["up"]), np.interp(ax, lid["x"], lid["low"])
    cx, cy, cz = lid["c"]
    R = float(lid["R"])
    x0, x1 = lid["x"][0], lid["x"][-1]
    across = smooth(x0 - 0.0045, x0 + 0.0030, ax) * smooth(x1 + 0.0045, x1 - 0.0030, ax)
    chord = np.interp(ax, [x0, x1], [lid["low"][0], lid["low"][-1]])
    meet = low + 0.30 * np.maximum(chord - low, 0) + 0.0007 * across        # the lower lid eases up about 1 mm
    gap = np.maximum(up - meet, 0) + 0.00045
    mid = low + 0.45 * (up - low)
    front_side = smooth(cy + 0.0040, cy, y) * across
    w = smooth(mid - 0.0007, mid + 0.0007, z) * smooth(up + 0.0076, up + 0.0006, z) * front_side
    lower = (1 - smooth(mid - 0.0007, mid + 0.0007, z)) * smooth(low - 0.0065, low - 0.0004, z) * front_side
    w[N_BODY:] = lower[N_BODY:] = 0
    d = np.zeros_like(rest)
    d[:, 2] = (-gap * w + (meet - low) * lower) * close

    def front(pz, r):
        return cy - np.sqrt(np.maximum(r ** 2 - (ax - cx) ** 2 - (pz - cz) ** 2, (0.55 * r) ** 2))
    moving = np.maximum(w, lower)
    d[:, 1] = (front(z + d[:, 2], R) - front(z, R)) * (moving > 1e-4)
    skin = R + BULGE + 0.0006                                             # clears the cornea all the way down
    d[:, 1] += np.minimum(front(z + d[:, 2], skin) - (y + d[:, 1]), 0) * smooth(0.0, 0.5, w) * min(1.0, 3 * close) * smooth(x1 + 0.0005, x1 - 0.0065, ax)
    return d


def off_eyes(F, d):
    """Skin in front of an eyeball stays in front of it, clear of the cornea, when a key moves it."""
    out = d.copy()
    for side in (1, -1):
        c = F.eye * (side, 1, 1)
        r0 = np.linalg.norm(F.V - c, axis=1)
        v = F.V + d - c
        r = np.linalg.norm(v, axis=1)
        axis = -v[:, 1] / np.maximum(r, 1e-9)                   # cos of the angle from straight ahead
        need = np.minimum(F.R + 0.00055 + BULGE * smooth(0.80, 0.97, axis), np.maximum(r0, F.R + 0.00055))
        m = (np.arange(N_ALL) < N_BODY) & (r0 > F.R - 0.0001) & (r0 < 0.03) & (r < need) & (v[:, 1] < 0)
        out[m] = c + v[m] / r[m, None] * need[m, None] - F.V[m]
        # skin moving up or down near the eye follows the curve of the ball (keys add up, so each must do it alone)
        near = (np.arange(N_ALL) < N_BODY) & (r0 < F.R + 0.0042) & (F.V[:, 1] < c[1]) & (np.abs(out[:, 2]) > 1e-4)

        def front(z):
            return c[1] - np.sqrt(np.maximum((F.R + 0.0008) ** 2 - (F.V[:, 0] - c[0]) ** 2 - (z - c[2]) ** 2,
                                             (0.55 * F.R) ** 2))
        ride = front(F.V[:, 2] + out[:, 2]) - front(F.V[:, 2]) - 0.35 * np.abs(out[:, 2])
        out[near, 1] = np.minimum(out[near, 1], ride[near])
    return out


def shape_deltas(F):
    """name -> offsets for all 19158 base vertices (the face units, fitted to this head, with their correctives)."""
    V = F.V
    J = jacobians(F.base, V, F.faces)
    relax = Relax(F.faces)
    lid = F.lids()
    S = F.S
    st = S["stomion"].astype(float)
    ax = np.abs(V[:, 0])
    A = np.c_[ax, V[:, 1], V[:, 2]]
    body = np.arange(N_ALL) < N_BODY
    near_mouth = gauss(A, (0.0, -0.150, st[2] - 0.010), (0.040, 0.050, 0.030))[:, None]
    corner = gauss(A, (0.028, -0.152, st[2]), (0.012, 0.022, 0.013)) * body
    low_lip = gauss(A, (0.0, st[1] + 0.006, st[2] - 0.008), (0.030, 0.018, 0.009)) * smooth(0.029, 0.022, ax) * body
    low_mid = gauss(A, (0.0, st[1] + 0.010, st[2] - 0.004), (0.014, 0.012, 0.007)) * body
    up_lip = gauss(A, (0.0, st[1] + 0.006, st[2] + 0.006), (0.028, 0.016, 0.007)) * body
    # which lip a vertex belongs to: the lower one is what the jaw takes with it
    jz = np.einsum("nij,nj->ni", J, target("jawOpen"))[:, 2]
    drop = -jz / -np.percentile(jz[low_mid > 0.6], 5)       # 1 = goes with the jaw
    lips = smooth(st[1] + 0.022, st[1] + 0.014, V[:, 1]) * smooth(0.032, 0.026, ax) * body
    upper_lip = (1 - smooth(0.08, 0.30, drop)) * lips * smooth(st[2] + 0.016, st[2] + 0.004, V[:, 2]) \
        * smooth(st[2] - 0.006, st[2] - 0.002, V[:, 2])
    lower_lip = smooth(0.15, 0.55, drop) * lips * smooth(st[2] - 0.026, st[2] - 0.011, V[:, 2])

    def edge_curve(mm, weight):
        return np.interp(ax, np.arange(7) * 0.004, mm) * 0.001 / weight
    out = {}
    for name in unit_names():
        raw = target(name)
        full = np.einsum("nij,nj->ni", J, raw)
        full = full + (raw * K - full) * np.clip(1.4 * near_mouth, 0, 1)
        side = 1 if name.endswith("Left") else -1 if name.endswith("Right") else 0
        sm = np.ones(N_ALL) if not side else (np.sign(V[:, 0]) == side).astype(float)
        mouthy = name.startswith(("mouth", "jaw", "viseme", "tongue", "cheekPuff"))
        if name == "viseme_O":                       # round, lips forward: not a beak
            extra = sum(w * target(n) for n, w in (("mouthFunnel", 0.40), ("mouthPucker", 0.22)))
            full = full * 0.62 + np.einsum("nij,nj->ni", J, extra) * 0.9
        if name in ("jawOpen", "viseme_aa", "viseme_O", "viseme_E", "mouthFunnel"):
            full = relax(full, low_lip, 40)          # U-shaped inner lip, no rolled band
            full = relax(full, low_mid, 90 if name == "jawOpen" else 30)     # and no point in the middle
            full = relax(full, 0.5 * up_lip, 10)
        if mouthy:
            full = relax(full, corner, 16)
        if name.startswith("mouthUpperUp"):          # the bow flattens as the lip is drawn up
            bow = gauss(A, (0.0, st[1] + 0.001, st[2] + 0.002), (0.0065, 0.014, 0.006)) * body
            full[:, 2] += 0.0009 * bow
        if name.startswith("mouthSmile"):
            # cheek mass lifts, a dimple, the lower lid pushed up a little
            cheek = gauss(A, (0.040, -0.132, st[2] + 0.030), (0.018, 0.035, 0.016)) * sm * body
            full += np.array((0.0, -0.0016, 0.0022)) * cheek[:, None]
            dimple = gauss(A, (0.0345, -0.138, st[2] + 0.002), (0.0032, 0.012, 0.0055)) * sm * body
            full += np.array((0.0, 0.0011, 0.0)) * dimple[:, None]
        if name.startswith("eyeBlink"):
            full = blink_delta(V, lid) * sm[:, None]
        if name.startswith(("cheekSquint", "eyeSquint")):
            lidz = gauss(A, (lid["c"][0], -0.150, lid["low"].mean() - 0.006), (0.020, 0.025, 0.008)) * body
            full = relax(full, 0.8 * lidz, 14)
        # the two edges of an open mouth are drawn as curves against |x| (mm added at the presets' weights), so
        # that the upper teeth show under one smooth arc and the lower lip stays clear of their level edge
        if name.startswith(("mouthUpperUp", "mouthLowerDown")):
            share = smooth(-0.004, 0.004, side * V[:, 0])
            if name.startswith("mouthUpperUp"):
                full[:, 2] += edge_curve((4.0, 3.2, 1.7, 1.0, 0.4, 0.0, 0.0), 0.85) * upper_lip * share
            else:
                full[:, 2] += edge_curve((-4.8, -4.4, -3.1, -1.4, 0.0, 0.0, 0.0), 0.80) * lower_lip * share
        if name.startswith("cheekSquint"):           # smiling eyes: the lower lid and the cheek come up
            front_ = smooth(lid["c"][1] + 0.004, lid["c"][1], V[:, 1]) * body * sm
            low_z = np.interp(ax, lid["x"], lid["low"])
            under = smooth(low_z - 0.0090, low_z - 0.0008, V[:, 2]) * smooth(low_z + 0.0012, low_z + 0.0002, V[:, 2])
            under *= smooth(lid["x"][0] - 0.002, lid["x"][0] + 0.006, ax) * smooth(lid["x"][-1] + 0.003, lid["x"][-1] - 0.006, ax)
            full[:, 2] += 0.0016 * under * front_
            cheek = gauss(A, (0.040, -0.133, lid["c"][2] - 0.027), (0.017, 0.035, 0.012)) * sm * body
            full += np.array((0.0, -0.0012, 0.0040)) * cheek[:, None]
        if name == "viseme_O":                       # narrower, lips forward, a tall oval
            pull = gauss(A, (0.026, st[1] + 0.010, st[2] - 0.002), (0.012, 0.022, 0.014)) * body
            full[:, 0] -= np.sign(V[:, 0]) * 0.0048 * pull
            full[:, 1] -= 0.0025 * gauss(A, (0.0, st[1] + 0.004, st[2] - 0.002), (0.022, 0.018, 0.014)) * body
            oval = np.sqrt(np.clip(1 - (ax / 0.0140) ** 4, 0, 1))          # a flat, round bottom, not a point
            full[:, 2] += oval * (-0.0007 * upper_lip - 0.0076 * lower_lip)
        if name == "browInnerUp":
            zb = float(S["brow_inner"][2])
            full[:, 2] += 0.0033 * gauss(A, (0.017, -0.155, zb), (0.013, 0.030, 0.012)) * body
        out[name] = full if name.startswith("eyeBlink") else off_eyes(F, full)
    for s, sfx in ((1, "Left"), (-1, "Right")):      # in-between: the lid follows the ball instead of cutting it
        sm = (np.sign(V[:, 0]) == s).astype(float)[:, None]
        out["eyeBlink%s_mid" % sfx] = (blink_delta(V, lid, 0.5) - 0.5 * blink_delta(V, lid, 1.0)) * sm
    # blink + smile: undo what the smile does to the lids, so that one closed line stays (driven by both)
    zu, zl = np.interp(ax, lid["x"], lid["up"]), np.interp(ax, lid["x"], lid["low"])
    band = smooth(zl - 0.0140, zl - 0.0070, V[:, 2]) * smooth(zu + 0.0080, zu + 0.0030, V[:, 2])
    band *= smooth(lid["x"][0] - 0.0070, lid["x"][0] - 0.0010, ax) * smooth(lid["x"][-1] + 0.0080, lid["x"][-1] + 0.0020, ax)
    band *= smooth(lid["c"][1] + 0.0060, lid["c"][1], V[:, 1]) * body
    for sfx in ("Left", "Right"):
        stack = sum(w * out[n] for n, w in EXPRESSIONS["smile"].items() if n.endswith(sfx))
        out["eyeBlink%s_smile" % sfx] = -stack * band[:, None]
    return out


def add_keys(obj, deltas):
    """Shape keys from {name: offsets per vertex}; the *_mid keys follow their parent with a driver."""
    obj.shape_key_clear()
    co = np.empty(len(obj.data.vertices) * 3, np.float32); obj.data.vertices.foreach_get("co", co)
    obj.shape_key_add(name="Basis", from_mix=False)
    for name, d in deltas.items():
        if np.abs(d).max() < 2e-5:
            continue
        k = obj.shape_key_add(name=name, from_mix=False)
        k.data.foreach_set("co", (co + d.astype(np.float32).ravel()))
    keys = obj.data.shape_keys
    for k in (keys.key_blocks if keys else []):
        if k.name.endswith("_mid"):
            parent = k.name[:-4]
            if parent not in keys.key_blocks:
                continue
            drv = k.driver_add("value").driver
            v = drv.variables.new(); v.name = "v"
            v.targets[0].id_type = "KEY"
            v.targets[0].id = keys
            v.targets[0].data_path = 'key_blocks["%s"].value' % parent
            drv.expression = "4*v*(1-v)"
        elif k.name.endswith("_smile") and k.name.startswith("eyeBlink"):     # blink x smile corrective
            parent = k.name[:-6]
            squint = "cheekSquint" + parent[8:]
            if parent not in keys.key_blocks or squint not in keys.key_blocks:
                continue
            drv = k.driver_add("value").driver
            for var, key in (("b", parent), ("s", squint)):
                v = drv.variables.new(); v.name = var
                v.targets[0].id_type = "KEY"
                v.targets[0].id = keys
                v.targets[0].data_path = 'key_blocks["%s"].value' % key
            drv.expression = "b*min(s/%g,1)" % EXPRESSIONS["smile"][squint]


def shape_keys(F, body, surf, follow):
    """Shape keys with the same names on the body and on everything that rides on it."""
    D = shape_deltas(F)
    lashes, upper = follow["lashes"]
    brows = follow["brows"]
    from mathutils.kdtree import KDTree
    kd = KDTree(len(surf.co))
    for i, p in enumerate(surf.co):
        kd.insert(p, i)
    kd.balance()

    def riders(obj):
        co = [obj.data.vertices[i].co for i in range(len(obj.data.vertices))]
        idx = np.zeros((len(co), 4), int)
        w = np.zeros((len(co), 4))
        for i, p in enumerate(co):
            for k, (_, j, d) in enumerate(kd.find_n(p, 4)):
                idx[i, k], w[i, k] = j, 1 / (d + 2e-4) ** 2
        return idx, w / w.sum(1)[:, None]
    bi = riders(brows)
    bco = np.array([v.co for v in brows.data.vertices])
    polys = [list(p.vertices) for p in body.data.polygons]
    # lashes: each vertex rides the nearest point of its lid margin
    lp = np.array([v.co for v in lashes.data.vertices])
    mids = {}
    anchor = np.zeros((len(lp), 3), int)          # the three margin vertices it lies between: a smooth line
    share = np.zeros((len(lp), 3))
    margin_ids = {}
    for key in ("lid_up", "lid_lo"):
        ids = F.S[key]
        margin_ids[key] = np.r_[ids, F.mirror[ids]]
    for i, p in enumerate(lp):
        ids = margin_ids["lid_up" if upper[i] else "lid_lo"]
        d = np.linalg.norm(F.V[ids] - p, axis=1)
        o = np.argsort(d)[:6]
        o = o[np.unique(ids[o], return_index=True)[1]]
        o = o[np.argsort(d[o])][:3]
        anchor[i] = ids[o]
        share[i] = 1 / (d[o] + 4e-4) ** 2
    share /= share.sum(1)[:, None]
    body_d, brow_d, lash_d, teeth_d, tongue_d = {}, {}, {}, {}, {}
    (teeth, (t0, lower)), (tongue, gp) = follow["teeth"], follow["tongue"]
    g0 = F.in_mouth(gp)
    jaw_of = lower[:, None]
    for name, d in D.items():
        body_d[name] = surf.carry(d)
        idx, w = bi
        if name.startswith("eyeBlink"):                  # the brow stays, only clear of the skin that moves
            posed = BVHTree.FromPolygons([Vector(p) for p in surf.co + body_d[name]], polys)
            lift = np.zeros((len(bco), 3))
            for i, p in enumerate(bco):
                hit = posed.ray_cast(Vector((p[0], -1.0, p[2])), Vector((0, 1, 0)))[0]
                if hit is not None:
                    lift[i, 1] = min(hit[1] - 0.0008 - p[1], 0.0)
            brow_d[name] = lift
        else:
            brow_d[name] = (body_d[name][idx] * w[..., None]).sum(1)
        moved = (d[anchor] * share[..., None]).sum(1)
        lash_d[name] = moved.copy()
        if name.startswith("eyeBlink"):
            drop = np.clip(-moved[:, 2] / 0.0025, 0, 1) * upper
            rel = lp - (F.V[anchor] * share[..., None]).sum(1)
            lash_d[name][:, 2] -= 1.45 * np.maximum(rel[:, 2], 0) * drop
        for i in np.nonzero(np.linalg.norm(lash_d[name], axis=1) > 0.001)[0]:      # keep clear of the eyeball
            c = F.eye * (1 if lp[i, 0] > 0 else -1, 1, 1)
            v = lp[i] + lash_d[name][i] - c
            r = np.linalg.norm(v)
            if r < F.R + 0.0013:
                lash_d[name][i] += v / r * (F.R + 0.0013 - r)
        if name.startswith(("jaw", "viseme", "tongue", "mouthClose")):     # only these move the lower jaw
            raw = target(name)[LOWER_TEETH] * K                              # the upper teeth never move
            low = rigid(F.V[LOWER_TEETH], F.V[LOWER_TEETH] + raw)
            teeth_d[name] = (low(t0) - t0) * jaw_of
            if name == "viseme_O":                                           # out of sight in the round opening
                teeth_d[name] = teeth_d[name] + np.array((0.0, 0.0, -0.0050)) * jaw_of
            tongue_d[name] = (gp.fit(F.base * K + target(name) * K, neutral=F.base * K) - gp.fit(F.base * K)
                              if name.startswith("tongue") else low(g0) - g0)
    add_keys(body, body_d)
    add_keys(brows, brow_d)
    add_keys(lashes, lash_d)
    add_keys(teeth, teeth_d)
    add_keys(tongue, tongue_d)


# named mixes (documented in FACE.md)
EXPRESSIONS = {
    "neutral": {},           # the frozen shape itself
    # the face at rest, "calm, present": lids open, brows almost level, both mouth corners barely up (his left a
    # little more). The build and every clip start here; lay other expressions over it with `over()`
    "calm": {"eyeBlinkRight": 0.015, "browDownLeft": 0.05, "browDownRight": 0.04, "browInnerUp": 0.08,
             "mouthSmileLeft": 0.12, "mouthSmileRight": 0.095, "mouthDimpleLeft": 0.03},
    "smile": {"mouthSmileLeft": 0.62, "mouthSmileRight": 0.52, "cheekSquintLeft": 0.75, "cheekSquintRight": 0.65,
              "eyeSquintLeft": 0.40, "eyeSquintRight": 0.36, "mouthDimpleLeft": 0.25, "mouthDimpleRight": 0.2},
    "grin": {"mouthSmileLeft": 0.85, "mouthSmileRight": 0.85, "mouthUpperUpLeft": 0.85, "mouthUpperUpRight": 0.85,
             "mouthLowerDownLeft": 0.80, "mouthLowerDownRight": 0.80, "jawOpen": 0.28, "cheekSquintLeft": 0.85,
             "cheekSquintRight": 0.8, "eyeSquintLeft": 0.55, "eyeSquintRight": 0.5},
    "wink": {"eyeBlinkLeft": 1.0, "mouthSmileLeft": 0.88, "mouthSmileRight": 0.85, "mouthUpperUpLeft": 0.80,
             "mouthUpperUpRight": 0.80, "mouthLowerDownLeft": 0.75, "mouthLowerDownRight": 0.75, "jawOpen": 0.26,
             "cheekSquintLeft": 0.60, "cheekSquintRight": 0.55, "eyeSquintRight": 0.3, "browOuterUpRight": 0.35},
    "surprise": {"browInnerUp": 1.0, "browOuterUpLeft": 0.90, "browOuterUpRight": 0.90, "eyeWideLeft": 0.75,
                 "eyeWideRight": 0.75, "jawOpen": 0.52, "viseme_O": 0.30},
    "blink": {"eyeBlinkLeft": 1.0, "eyeBlinkRight": 1.0},
    "jaw": {"jawOpen": 1.0},
    "viseme": {"viseme_O": 1.0},
}
FACE_OBJECTS = ("AV_Body", "AV_Brows", "AV_Lashes", "AV_Teeth", "AV_Tongue")


def pose(weights):
    """Set the shape keys of the face to `weights` (all others to 0)."""
    for n in FACE_OBJECTS:
        k = bpy.data.objects[n].data.shape_keys
        if not k:
            continue
        for b in k.key_blocks:
            if not b.name.endswith(("_mid", "_smile")) and b.name != "Basis":
                b.value = weights.get(b.name, 0.0)
    bpy.context.view_layer.update()


def over(expr, base=None):
    """An expression on top of the resting face, as weights for `pose()`: value = base + (1 - base) * expression, so
    nothing passes 1. Widened eyes take the resting lids back, raised inner brows take the resting frown back."""
    w = dict(EXPRESSIONS["calm"] if base is None else base)
    for side in ("Left", "Right"):
        for key, by in (("eyeBlink" + side, "eyeWide" + side), ("browDown" + side, "browInnerUp")):
            if key in w:
                w[key] *= 1 - min(1.0, expr.get(by, 0.0))
    for k, v in expr.items():
        w[k] = w.get(k, 0.0) + (1 - w.get(k, 0.0)) * v
    return w


def gaze(yaw=0.0, pitch=0.0):
    """Turn both eyeballs about their centres (degrees; + looks to his left, up). For renders and checks."""
    from mathutils import Matrix
    for n in ("AV_Eye_L", "AV_Eye_R"):
        o = bpy.data.objects[n]
        c = Vector(o["av_pivot"])
        rot = Matrix.Rotation(math.radians(yaw), 4, "Z") @ Matrix.Rotation(math.radians(-pitch), 4, "X")
        o.matrix_world = Matrix.Translation(c) @ rot @ Matrix.Translation(-c)


# ---------------------------------------------------------------- entry point
def build_face(body_obj, maps, keys=True):
    """Build every face part and give `body_obj` its UVs, skin material and face shape keys. Returns a summary."""
    F = Face(maps)
    body_obj.shape_key_clear()
    surf = Surface(body_obj.data, F.V, F.faces, F.uvs)
    F.tree = BVHTree.FromPolygons([v.co.copy() for v in body_obj.data.vertices],
                                  [list(p.vertices) for p in body_obj.data.polygons])
    for n in ("AV_Mole",):
        if n in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects[n])
    tex = eye_texture()
    mats = [material("AVM_EyeWhite", tex, 0.09, spec=0.35), material("AVM_Iris", tex, 0.04, spec=0.5)]
    for side, name in ((1, "AV_Eye_L"), (-1, "AV_Eye_R")):
        make_eye(name, F.eye * (side, 1, 1), F.R - 0.0002, side, mats)
    lashes, upper = make_lashes(F)
    brows = make_brows(F, F.tree)
    teeth, tongue = make_mouth(F)
    # per-texel fields that live on the mesh: the inside of the mouth and the surface normal
    size = 2048
    me = body_obj.data
    deep_v = np.zeros(N_ALL); deep_v[F.S["mouth_inside"]] = 1
    deep = surf.carry(deep_v[:, None] * np.ones(3))[:, 0]
    nrm = np.array([v.normal for v in me.vertices])
    F.tris = triangles(me)
    fields = [("deep_tex", np.c_[deep, deep, deep]), ("N_tex", nrm)]
    # the pinna alone: the ear group also takes in a strip of skull behind it, peeled off ring by ring
    ear_v = np.zeros(N_ALL, bool); ear_v[F.S["ears"]] = True
    back = ear_v & (F.V[:, 1] > F.V[ear_v, 1].mean())
    for _ in range(2):
        edge = np.zeros(N_ALL, bool)
        for f in F.faces:
            if not ear_v[f].all():
                edge[f] = True
        ear_v &= ~(edge & back)
    ear_v = ear_v.astype(float)
    fields.append(("ear_tex", surf.carry(ear_v[:, None] * np.ones(3))))
    F.scalp_tex = None
    if os.path.exists(SCALP):
        z = np.load(SCALP)
        key = "density" if "density" in z.files else z.files[0]
        dens = np.zeros(N_ALL)
        n_ = min(len(z[key]), N_ALL)
        dens[:n_] = np.clip(z[key][:n_], 0, 1)
        d = surf.carry(dens[:, None] * np.ones(3))[:, 0]
        fields.append(("scalp_tex", np.c_[d, d, d]))
    for field, values in fields:
        out, _ = rasterize(F.tris, values, surf.uv, size)
        setattr(F, field, out if field == "N_tex" else out[..., 0])
    paint_skin(F, body_obj, surf, size)
    for m in list(bpy.data.materials):
        if m.name in ("AVM_Lip", "AVM_Pupil", "AVM_Glint", "AVM_Mole") and not m.users:
            bpy.data.materials.remove(m)
    if keys:
        shape_keys(F, body_obj, surf, dict(lashes=(lashes, upper), brows=brows, teeth=teeth, tongue=tongue))
    print("FACE wing fold verts", soften_wing(body_obj, F.S["subnasale"]))
    names = ["AV_Eye_L", "AV_Eye_R", "AV_Lashes", "AV_Brows", "AV_Teeth", "AV_Tongue"]
    tris = {n: sum(len(p.vertices) - 2 for p in bpy.data.objects[n].data.polygons) for n in names}
    return dict(tris=tris, total=sum(tris.values()), lid=F.lid, eye=F.eye)


def main():
    """Repaint the face textures from the released body without building it: body.blend is read, never saved.
        avatar/scripts/blender.sh --python avatar/scripts/face.py [-- FOLDER]        (default avatar/textures)"""
    import sys
    global TEX
    if "--" in sys.argv:
        TEX = os.path.abspath(sys.argv[sys.argv.index("--") + 1])
    os.makedirs(TEX, exist_ok=True)
    work = os.path.join(ROOT, "avatar/work/body")
    bpy.ops.wm.open_mainfile(filepath=os.path.join(work, "body.blend"))
    m = np.load(os.path.join(work, "body_maps.npz"))
    build_face(bpy.data.objects["AV_Body"], dict(base_full=m["base_full"], styled_full=m["styled_full"]), keys=False)


if __name__ == "__main__":
    main()
