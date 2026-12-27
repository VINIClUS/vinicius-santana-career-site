"""Shared wardrobe helpers: body sections, garment mesh tools, numpy atlas bake, materials, weight transfer, test
poses, checks, previews, and fitting to another body through MPFB's MakeClothes format (.mhclo).

Garments live in avatar/wardrobe/<id>/garment.py; avatar/scripts/clothes.py assembles them."""
import bpy, bmesh, math, sys, os, json, re, zlib, struct
import numpy as np
from pathlib import Path
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[1]                  # avatar/
sys.path.insert(0, str(ROOT / "scripts"))
import studio


N_BODY = 13380


def interp(x, table):
    a = np.array(table)
    return np.interp(x, a[:, 0], a[:, 1])


def sm(e0, e1, x):
    t = np.clip((np.asarray(x, float) - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


class Body:
    def __init__(self, co, faces, arm=None):
        """co: body vertices in the frame to build in; arm: per-vertex weight of the arm bones (excluded)."""
        self.co = np.asarray(co, float)
        self.faces = [tuple(f) for f in faces]
        self.fc = np.array([self.co[list(f)].mean(0) for f in self.faces])
        # torso, hips and legs only: drop arms and hands (they hang outside this profile)
        lim = np.interp(self.fc[:, 2], [0.0, 0.80, 0.90, 1.10, 1.25, 1.33, 1.42, 1.50, 1.60],
                        [0.34, 0.27, 0.215, 0.205, 0.205, 0.185, 0.180, 0.190, 0.20])
        self.torso_faces = [f for f, c, l in zip(self.faces, self.fc, lim)
                            if abs(c[0]) < l and (arm is None or arm[list(f)].mean() < 0.5)]
        self.edges = np.array(sorted({tuple(sorted((f[i - 1], f[i]))) for f in self.torso_faces for i in range(len(f))}))
        self.bvh = BVHTree.FromPolygons([Vector(p) for p in self.co], self.torso_faces)
        self.bvh_all = BVHTree.FromPolygons([Vector(p) for p in self.co], self.faces)
        self.lim = lambda z: float(np.interp(z, [0.0, 0.80, 0.90, 1.10, 1.25, 1.33, 1.42, 1.50, 1.60],
                                             [0.34, 0.27, 0.215, 0.205, 0.205, 0.185, 0.180, 0.190, 0.20]))
        self._sec = {}
        hits = [self.bvh.ray_cast(Vector((0, y, 0.6)), Vector((0, 0, 1)), 0.6)[0] for y in np.arange(-0.08, 0.05, 0.005)]
        self.crotch = min(h.z for h in hits if h)

    def section(self, z):
        """Points where the torso/leg faces cross the plane at z."""
        k = round(z, 4)
        if k not in self._sec:
            a, b = self.co[self.edges[:, 0]], self.co[self.edges[:, 1]]
            da, db = a[:, 2] - z, b[:, 2] - z
            c = (da < 0) != (db < 0)
            t = (da[c] / (da[c] - db[c]))[:, None]
            self._sec[k] = (a[c] + (b[c] - a[c]) * t)[:, :2]
        return self._sec[k]


def hull2d(pts):
    pts = sorted(map(tuple, np.round(pts, 6)))
    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return np.array(half(pts) + half(pts[::-1]))


def ray_radius(hull, c, d):
    """Distance from c along unit 2D direction d to the hull boundary."""
    best = 0.0
    n = len(hull)
    for i in range(n):
        a, b = hull[i] - c, hull[(i + 1) % n] - c
        e = b - a
        den = d[0] * e[1] - d[1] * e[0]
        if abs(den) < 1e-12:
            continue
        t = (a[0] * e[1] - a[1] * e[0]) / den
        s = (a[0] * d[1] - a[1] * d[0]) / den
        if t > best and -1e-6 <= s <= 1 + 1e-6:
            best = t
    return best


class Mesh:
    def __init__(self):
        self.co, self.faces, self.uv, self.isl = [], [], [], []

    def add(self, p):
        self.co.append(np.array(p, float))
        return len(self.co) - 1

    def face(self, vids, uvs, island):
        seen, v, u = set(), [], []
        for i, t in zip(vids, uvs):
            if i not in seen:
                seen.add(i); v.append(i); u.append(t)
        if len(v) >= 3:
            self.faces.append(v); self.uv.append(u); self.isl.append(island)

    def tris(self):
        return sum(len(f) - 2 for f in self.faces)

    def object(self, name, mat):
        me = bpy.data.meshes.new(name)
        me.from_pydata([tuple(p) for p in self.co], [], self.faces)
        me.materials.append(mat)
        me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
        lay = me.uv_layers.new(name="UVMap")
        li = 0
        for u in self.uv:
            for t in u:
                lay.data[li].uv = t
                li += 1
        me.update()
        o = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(o)
        return o

    def neighbours(self):
        nb = [set() for _ in self.co]
        edges = {}
        for f in self.faces:
            for i in range(len(f)):
                a, b = f[i], f[(i + 1) % len(f)]
                nb[a].add(b); nb[b].add(a)
                e = (min(a, b), max(a, b))
                edges[e] = edges.get(e, 0) + 1
        boundary = {}
        for (a, b), n in edges.items():
            if n == 1:
                boundary.setdefault(a, []).append(b)
                boundary.setdefault(b, []).append(a)
        return nb, boundary

    def normals(self):
        n = np.zeros((len(self.co), 3))
        for f in self.faces:
            p = [self.co[i] for i in f]
            fn = sum(np.cross(p[i], p[(i + 1) % len(p)]) for i in range(len(p)))
            for i in f:
                n[i] += fn
        return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]


def relax(m, body, ease, iters, pinned=(), weight=None, outer=None):
    """Fabric: smooth, then keep every vertex at least `ease` outside the skin (and outside `outer`)."""
    nb, boundary = m.neighbours()
    co = np.array(m.co)
    lists = [boundary[i] if i in boundary else list(nb[i]) for i in range(len(co))]
    idx = np.full((len(co), max(map(len, lists))), 0)
    wt = np.zeros(idx.shape)
    for i, l in enumerate(lists):
        idx[i, :len(l)] = l
        wt[i, :len(l)] = 1 / max(len(l), 1)
    w = np.full(len(co), 0.5) if weight is None else weight.copy()
    for i in pinned:
        w[i] = 0
    for it in range(iters):
        avg = (co[idx] * wt[..., None]).sum(1)
        co += (avg - co) * w[:, None]
        for tree, gap in (((body.bvh, ease),) if outer is None else ((body.bvh, ease), outer)):
            for i in range(len(co)):
                if w[i] == 0:
                    continue
                p = Vector(co[i])
                q, n, _, d = tree.find_nearest(p, 0.08)
                if q is None:
                    continue
                s = (p - q).dot(n)
                g = gap if np.isscalar(gap) else gap[i]
                if s < g:
                    co[i] = np.array(p + n * (g - s))
    m.co = list(co)


def band(m, loop, uv_island, u_origin, steps, normals, nb):
    """Rolled hem: extrude a boundary loop through `steps` = [(outward, along-normal), ...] in metres."""
    co = m.co
    inside = set(loop)
    dirs = []
    for k, i in enumerate(loop):
        a, b = loop[k - 1], loop[(k + 1) % len(loop)]
        tang = co[b] - co[a]
        tang /= np.linalg.norm(tang)
        inner = [j for j in nb[i] if j not in inside] or [j for x in (a, b) for j in nb[x] if j not in inside]
        out = co[i] - np.mean([co[j] for j in inner], axis=0)
        n = normals[i]
        out -= n * (out @ n)
        out -= tang * (out @ tang)
        dirs.append(out / max(np.linalg.norm(out), 1e-9))
    for _ in range(4):
        dirs = [dirs[k - 1] + 2 * dirs[k] + dirs[(k + 1) % len(dirs)] for k in range(len(dirs))]
        dirs = [d / np.linalg.norm(d) for d in dirs]
    rings = [loop]
    for o, h in steps:
        rings.append([m.add(co[i] + d * o + normals[i] * h) for i, d in zip(loop, dirs)])
    arc = [0.0]
    for k in range(len(loop)):
        arc.append(arc[-1] + np.linalg.norm(co[loop[(k + 1) % len(loop)]] - co[loop[k]]))
    v = [0.0]
    for a, b in zip(rings, rings[1:]):
        v.append(v[-1] + max(float(np.mean([np.linalg.norm(co[y] - co[x]) for x, y in zip(a, b)])), 0.002))
    # winding: opposite to the face that already owns the boundary edge
    a0, a1 = loop[0], loop[1]
    owner = next(f for f in m.faces if a0 in f and a1 in f)
    forward = owner[(owner.index(a0) + 1) % len(owner)] == a1
    for r, (ra, rb) in enumerate(zip(rings, rings[1:])):
        for k in range(len(loop)):
            k1 = (k + 1) % len(loop)
            q = [ra[k], ra[k1], rb[k1], rb[k]]
            uv = [(u_origin[0] + arc[k], u_origin[1] + v[r]), (u_origin[0] + arc[k + 1], u_origin[1] + v[r]),
                  (u_origin[0] + arc[k + 1], u_origin[1] + v[r + 1]), (u_origin[0] + arc[k], u_origin[1] + v[r + 1])]
            if forward:
                q, uv = q[::-1], uv[::-1]
            m.face(q, uv, uv_island)
    return rings, arc[-1]


def loops_of(m):
    nb, boundary = m.neighbours()
    seen, loops = set(), []
    for s in sorted(boundary):
        if s in seen:
            continue
        loop, prev, cur = [s], None, s
        seen.add(s)
        while True:
            nxt = [j for j in boundary[cur] if j != prev and j not in seen]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            loop.append(cur); seen.add(cur)
        loops.append(loop)
    return loops, nb


def surf_point(tree, x, z, back=False, off=0.0):
    o = Vector((x, 0.5 if back else -0.5, z))
    d = Vector((0, -1 if back else 1, 0))
    hit, n, _, _ = tree.ray_cast(o, d, 1.0)
    return None if hit is None else np.array(hit) + np.array(n) * off


def smooth_line(pts, n=6):
    p = np.array(pts, float)
    p = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = []
    for i in range(1, len(p) - 2):
        for t in np.linspace(0, 1, n, endpoint=False):
            a, b, c, d = p[i - 1:i + 3]
            out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    out.append(p[-2])
    return out


def load_objects(path, names):
    with bpy.data.libraries.load(str(path)) as (src, dst):
        dst.objects = [n for n in names if n in src.objects]
    for o in dst.objects:
        bpy.context.scene.collection.objects.link(o)
    return dst.objects


def tree_of(o):
    mw = o.matrix_world
    return BVHTree.FromPolygons([mw @ v.co for v in o.data.vertices], [p.vertices[:] for p in o.data.polygons])


def material(name, hex_, rough):
    old = bpy.data.materials.get(name)
    if old:
        old.name = name + "_old"
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    b.inputs["Base Color"].default_value = (*[lin(int(hex_[i:i + 2], 16) / 255) for i in (0, 2, 4)], 1)
    b.inputs["Roughness"].default_value = rough
    return m


VIEWS = {   # name: (target, direction to camera, ortho scale, (w, h))
    "front": ((0, 0, 0.92), (0, -1, 0.02), 1.92, (640, 1024)),
    "34": ((0, 0, 0.92), (0.62, -0.78, 0.04), 1.92, (640, 1024)),
    "side": ((0, 0, 0.92), (1, 0, 0.02), 1.92, (640, 1024)),
    "back": ((0, 0, 0.92), (0, 1, 0.02), 1.92, (640, 1024)),
    "collar": ((0.03, -0.03, 1.43), (0.3, -1, 0.14), 0.44, (768, 768)),
    "collar_bare": ((0.0, -0.03, 1.43), (0.12, -1, 0.22), 0.44, (768, 768)),
    "shoulder_bare": ((0.14, 0.0, 1.38), (1, -0.45, 0.3), 0.40, (768, 768)),
    "waist_bare": ((0.0, -0.08, 0.96), (0.25, -1, 0.1), 0.34, (768, 768)),
    "waistback_bare": ((0.0, 0.06, 0.95), (0.2, 1, 0.12), 0.40, (768, 768)),
    "waist": ((0.02, -0.08, 1.0), (0.35, -1, 0.06), 0.36, (768, 768)),
    "pocket": ((0.07, 0.05, 0.91), (0.2, 1, 0.08), 0.38, (768, 768)),
    "knee": ((0.11, -0.02, 0.50), (0.7, -0.72, 0.04), 0.46, (768, 768)),
    "hem": ((0.18, -0.06, 0.14), (0.62, -0.75, 0.28), 0.42, (768, 768)),
}


def camera(sc):
    cam = bpy.data.objects.get("CL_cam")
    if cam is None:
        cam = bpy.data.objects.new("CL_cam", bpy.data.cameras.new("CL_cam"))
        sc.collection.objects.link(cam)
    sc.camera = cam
    return cam


def shoot(path, target, direction, scale, size):
    sc = bpy.context.scene
    cam = camera(sc)
    d = Vector(direction).normalized()
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = scale
    cam.data.clip_start, cam.data.clip_end = 0.05, 20
    cam.location = Vector(target) + d * 4
    cam.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
    sc.render.resolution_x, sc.render.resolution_y = size
    studio.aim(cam)
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def set_mode(mode):
    """color: as built. clay/sil/wire: swap every material for a flat one (restored by mode color)."""
    store = set_mode.store
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.name.startswith("CL_")]
    for o, mats in store.items():
        for i, mm in enumerate(mats):
            o.data.materials[i] = mm
    store.clear()
    for o in [o for o in bpy.data.objects if o.name.startswith("CL_wire")]:
        bpy.data.objects.remove(o)
    if mode == "color":
        return
    def flat(name, v, rough=0.75, emit=False):
        mm = bpy.data.materials.get(name)
        if not mm:
            mm = material(name, "000000", rough)
            b = mm.node_tree.nodes["Principled BSDF"]
            b.inputs["Base Color"].default_value = (*v, 1)
            b.inputs["Specular IOR Level"].default_value = 0.2
            if emit:
                b.inputs["Base Color"].default_value = (0, 0, 0, 1)
                b.inputs["Specular IOR Level"].default_value = 0
                b.inputs["Emission Color"].default_value = (*v, 1)
                b.inputs["Emission Strength"].default_value = 1
        return mm
    clay = flat("CL_clay", (0.30, 0.29, 0.28))
    for o in meshes:
        store[o] = list(o.data.materials)
        for i in range(len(o.data.materials)):
            if mode == "sil":
                m_ = flat("CL_sil_%s" % ("a" if o.name in ("AV_Tank", "AV_Jeans") else "b"),
                          (0.004, 0.004, 0.004) if o.name in ("AV_Tank", "AV_Jeans") else (0.32, 0.32, 0.32), emit=True)
            else:
                m_ = clay
            o.data.materials[i] = m_
    if mode == "wire":
        black = flat("CL_line", (0.01, 0.01, 0.01), emit=True)
        for o in [o for o in meshes if o.name in ("AV_Tank", "AV_Jeans")]:
            w = o.copy(); w.data = o.data.copy(); w.name = "CL_wire" + o.name
            bpy.context.scene.collection.objects.link(w)
            w.data.materials.clear(); w.data.materials.append(black)
            mod = w.modifiers.new("w", "WIREFRAME")
            mod.thickness, mod.use_even_offset = 0.0011, False


set_mode.store = {}


def render_set(folder, names, mode, samples=32):
    folder.mkdir(parents=True, exist_ok=True)
    studio.setup(bpy.context.scene, samples=samples)
    set_mode(mode)
    for n in names:
        t, d, s, size = VIEWS[n]
        for o in bpy.context.scene.objects:                  # *_bare views: without the headphones
            if o.name == "AV_Headphones":
                o.hide_render = n.endswith("_bare")
            if o.name == "AV_Tank":
                o.hide_render = n.startswith("waist") and n.endswith("_bare")
        shoot(folder / ("%s_%s.png" % (mode, n)), t, d, s, size)
    set_mode("color")


def pack(meshes_uv, isl):
    """Shelf-pack the metric UV islands into a square; writes 0..1 UVs, returns (side in metres, offsets)."""
    box = {}
    for uv, name in zip(meshes_uv, isl):
        a = np.array(uv)
        lo, hi = a.min(0), a.max(0)
        if name in box:
            lo, hi = np.minimum(lo, box[name][0]), np.maximum(hi, box[name][1])
        box[name] = (lo, hi)
    order = sorted(box, key=lambda n: (-round(float(box[n][1][1] - box[n][0][1]), 2), n))
    gap = 0.012

    def place(side):
        x, y, row, off = gap, gap, 0.0, {}
        for n in order:
            w, h = box[n][1] - box[n][0]
            if x + w + gap > side:
                x, y, row = gap, y + row + gap, 0.0
            if x + w + gap > side or y + h + gap > side:
                return None
            off[n] = np.array((x, y)) - box[n][0]
            x, row = x + w + gap, max(row, h)
        return off
    side = 0.5
    while place(side) is None:
        side += 0.005
    return side, place(side)


def rasterise(m, size, side, off, attrs):
    """Per texel: island id and linearly interpolated position, metric uv and vertex attributes."""
    co = np.array(m.co)
    names = sorted(set(m.isl))
    ident = np.full((size, size), -1, np.int16)
    out = np.zeros((size, size, 5 + len(attrs)), np.float32)
    data = np.column_stack([co] + list(attrs))
    for f, uv, name in zip(m.faces, m.uv, m.isl):
        P2 = (np.array(uv) + off[name]) / side * size
        for t in range(1, len(f) - 1):
            tri = (0, t, t + 1)
            a, b, c = P2[list(tri)]
            den = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
            if abs(den) < 1e-9:
                continue
            lo = np.maximum(np.floor(np.minimum(np.minimum(a, b), c)).astype(int), 0)
            hi = np.minimum(np.ceil(np.maximum(np.maximum(a, b), c)).astype(int) + 1, size)
            X, Y = np.meshgrid(np.arange(lo[0], hi[0]) + 0.5, np.arange(lo[1], hi[1]) + 0.5)
            w1 = ((X - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (Y - a[1])) / den
            w2 = ((b[0] - a[0]) * (Y - a[1]) - (X - a[0]) * (b[1] - a[1])) / den
            w0 = 1 - w1 - w2
            inside = (w0 >= -0.002) & (w1 >= -0.002) & (w2 >= -0.002)
            if not inside.any():
                continue
            yy, xx = np.nonzero(inside)
            yy, xx = yy + lo[1], xx + lo[0]
            W = np.stack([w0[inside], w1[inside], w2[inside]], 1)
            vals = W @ data[[f[i] for i in tri]]
            muv = W @ np.array(uv)[list(tri)]
            out[yy, xx, :3] = vals[:, :3]
            out[yy, xx, 3:5] = muv
            out[yy, xx, 5:] = vals[:, 3:]
            ident[yy, xx] = names.index(name)
    return ident, out, names


class Atlas:
    def __init__(self, m, size, attrs, base):
        self.side, self.off = pack(m.uv, m.isl)
        self.size = size
        self.ident, d, self.names = rasterise(m, size, self.side, self.off, attrs)
        self.pos, self.U, self.V, self.attr = d[..., :3], d[..., 3], d[..., 4], d[..., 5:]
        self.mpx = self.side / size
        self.H = np.zeros((size, size), np.float32)
        self.C = np.empty((size, size, 3), np.float32)
        self.C[:] = base
        self.R = np.full((size, size), 0.8, np.float32)
        self.M = np.zeros((size, size), np.float32)

    def mask(self, name):
        return self.ident == self.names.index(name) if name in self.names else np.zeros_like(self.ident, bool)

    def window(self, name, pts, pad):
        """Array slice covering polyline `pts` (metres, island uv) plus pad."""
        a = (np.array(pts) + self.off[name]) / self.mpx
        lo = np.maximum((a.min(0) - pad / self.mpx - 2).astype(int), 0)
        hi = np.minimum((a.max(0) + pad / self.mpx + 3).astype(int), self.size)
        return (slice(lo[1], hi[1]), slice(lo[0], hi[0]))

    def line(self, name, pts, pad=0.012):
        """(window, island mask, distance to the polyline, arc length at the nearest point, signed side)."""
        pts = np.array(pts, float)
        w = self.window(name, pts, pad)
        U, V = self.U[w], self.V[w]
        D = np.full(U.shape, 1e3, np.float32)
        S, sign = np.zeros_like(D), np.ones_like(D)
        arc = 0.0
        for a, b in zip(pts, pts[1:]):
            e = b - a
            L = float(np.hypot(*e))
            if L < 1e-7:
                continue
            t = np.clip(((U - a[0]) * e[0] + (V - a[1]) * e[1]) / (L * L), 0, 1)
            d = np.hypot(U - a[0] - t * e[0], V - a[1] - t * e[1])
            near = d < D
            D[near], S[near] = d[near], arc + t[near] * L
            sign[near] = np.where((e[0] * (V - a[1]) - e[1] * (U - a[0])) >= 0, 1, -1)[near]
            arc += L
        return w, self.mask(name)[w], D, S, sign

    def stitch(self, name, pts, offsets, colour, dash=0.0043, gap=0.0010, width=0.00068, height=0.0004):
        w, inside, D, S, sign = self.line(name, pts, 0.016)
        for o in offsets:
            d = np.abs(D * sign - o)
            row = inside & (d < 0.0024)
            groove = np.exp(-(d / 0.0014) ** 2) * row
            thread = inside & (d < width) & (np.mod(S, dash) > gap)
            self.H[w] -= (0.00035 * groove).astype(np.float32)
            self.H[w][thread] += height
            C = self.C[w]
            C *= (1 - 0.22 * groove)[..., None]
            C[thread] = colour

    def seam(self, name, pts, height=0.0009, width=0.0045, dark=0.16, wear=None):
        w, inside, D, S, sign = self.line(name, pts, 0.02)
        ridge = np.exp(-(D / width) ** 2) * inside
        cut = np.exp(-((D * sign + width * 0.2) / 0.0009) ** 2) * inside
        self.H[w] += (height * ridge - 0.0007 * cut).astype(np.float32)
        C = self.C[w]
        C *= (1 - dark * cut)[..., None]
        if wear is not None:                                  # rubbed, puckered edge
            puck = ridge * (0.55 + 0.45 * np.sin(S * 2 * math.pi / 0.014 + 2 * np.sin(S * 90)))
            C += (np.array(wear, np.float32) - C) * (0.32 * puck)[..., None]
            self.H[w] += (0.00035 * puck).astype(np.float32)

    def finish(self, folder, prefix, normal_gain=1.0, ao_colour=0.45):
        size = self.size
        used = self.ident >= 0
        ao = np.clip(self.attr[..., 0], 0, 1)
        H = self.H
        same = lambda ax, k: np.roll(self.ident, k, ax) == self.ident
        def grad(ax):
            p = np.where(same(ax, -1), np.roll(H, -1, ax), H)
            q = np.where(same(ax, 1), np.roll(H, 1, ax), H)
            return (p - q) / (2 * self.mpx)
        du, dv = grad(1) * normal_gain, grad(0) * normal_gain
        n = np.dstack([-du, -dv, np.ones_like(du)])
        n /= np.linalg.norm(n, axis=2)[..., None]
        cavity = np.clip((blur(H, 4) - H) / 0.0005, 0, 1)
        occl = ao * (1 - 0.35 * cavity)
        colour = self.C * (1 - ao_colour * (1 - occl))[..., None]
        maps = {"color": colour, "normal": n * 0.5 + 0.5, "orm": np.dstack([occl, self.R, self.M])}
        files, total = {}, 0
        for kind, a in maps.items():
            a = dilate(np.clip(a, 0, 1).astype(np.float32), used, 8)
            a[~dilate_mask(used, 8)] = (0.5, 0.5, 1.0) if kind == "normal" else a[used].mean(0)
            if kind == "orm":
                a = a.reshape(size // 2, 2, size // 2, 2, 3).mean((1, 3))
            path = folder / ("cloth_%s_%s.png" % (prefix, kind))
            step = {"color": 3, "normal": 4, "orm": 4}[kind]
            write_png(path, np.round(a * 255 / step) * step)
            files[kind] = path
            total += path.stat().st_size
        return files, total


def blur(a, r):
    for ax in (0, 1):
        c = np.cumsum(np.pad(a, [(r + 1, r) if i == ax else (0, 0) for i in range(2)], mode="edge"), axis=ax, dtype=np.float64)
        n = a.shape[ax]
        hi = np.take(c, range(2 * r + 1, 2 * r + 1 + n), ax)
        lo = np.take(c, range(0, n), ax)
        a = ((hi - lo) / (2 * r + 1)).astype(np.float32)
    return a


def dilate_mask(m, n):
    for _ in range(n):
        m = m | np.roll(m, 1, 0) | np.roll(m, -1, 0) | np.roll(m, 1, 1) | np.roll(m, -1, 1)
    return m


def dilate(rgb, used, n):
    rgb, used = rgb.copy(), used.copy()
    for _ in range(n):
        for shift, ax in ((1, 0), (-1, 0), (1, 1), (-1, 1)):
            new = ~used & np.roll(used, shift, ax)
            rgb[new] = np.roll(rgb, shift, ax)[new]
            used |= new
    return rgb


def write_png(path, a):
    """a: HxWx3 in 0..255, row 0 at the bottom. 'Up' or 'Sub' filter per row, whichever is smaller."""
    a = np.clip(a[::-1], 0, 255).astype(np.uint8)
    h, w, _ = a.shape
    sub = a.copy(); sub[:, 1:] -= a[:, :-1]
    up = a.copy(); up[1:] -= a[:-1]
    cost = lambda x: np.abs(x.astype(np.int8).astype(np.int32)).sum((1, 2))
    use = cost(sub) < cost(up)
    raw = b"".join(bytes([1 if use[i] else 2]) + (sub if use[i] else up)[i].tobytes() for i in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def noise(U, V, su, sv, seed):
    """Smooth value noise in -1..1 with cell size (su, sv) metres."""
    rng = np.random.default_rng(seed)
    t = rng.uniform(-1, 1, (256, 256)).astype(np.float32)
    x, y = U / su, V / sv
    xi, yi = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - xi, y - yi
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    g = lambda i, j: t[(yi + j) % 256, (xi + i) % 256]
    return ((g(0, 0) * (1 - fx) + g(1, 0) * fx) * (1 - fy) + (g(0, 1) * (1 - fx) + g(1, 1) * fx) * fy).astype(np.float32)


def vertex_ao(m, trees, rays=28, reach=0.06):
    n = m.normals()
    rng = np.random.default_rng(3)
    d = rng.normal(size=(rays, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    out = np.ones(len(m.co))
    for i, (p, nn) in enumerate(zip(m.co, n)):
        occ = 0.0
        for r in d:
            v = nn + r * 0.97                                  # cosine-weighted about the normal
            v /= np.linalg.norm(v)
            o = Vector(p + nn * 0.0015)
            best = None
            for t in trees:
                hit = t.ray_cast(o, Vector(v), reach)
                if hit[0] is not None:
                    best = hit[3] if best is None else min(best, hit[3])
            if best is not None:
                occ += 1 - (best / reach) ** 2
        out[i] = 1 - occ / rays
    return out


def rgb(h):
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)], np.float32)


def textured(name, files, sheen=0.0, spec=0.3, normal=1.0):
    m = material(name, "808080", 0.8)
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]

    def tex(kind, data):
        n = nt.nodes.new("ShaderNodeTexImage")
        img = bpy.data.images.load(str(files[kind]), check_existing=False)
        img.name = files[kind].stem
        if data:
            img.colorspace_settings.name = "Non-Color"
        n.image = img
        return n
    nt.links.new(tex("color", False).outputs["Color"], b.inputs["Base Color"])
    orm = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(tex("orm", True).outputs["Color"], orm.inputs["Color"])
    nt.links.new(orm.outputs["Green"], b.inputs["Roughness"])
    nt.links.new(orm.outputs["Blue"], b.inputs["Metallic"])
    group = bpy.data.node_groups.get("glTF Material Output")
    if group is None:
        group = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        group.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    g = nt.nodes.new("ShaderNodeGroup")
    g.node_tree = group
    nt.links.new(orm.outputs["Red"], g.inputs["Occlusion"])
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.uv_map = "UVMap"
    nm.inputs["Strength"].default_value = normal
    nt.links.new(tex("normal", True).outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    b.inputs["Specular IOR Level"].default_value = spec
    if sheen:
        b.inputs["Sheen Weight"].default_value = sheen
        b.inputs["Sheen Roughness"].default_value = 0.42
        b.inputs["Sheen Tint"].default_value = (0.30, 0.29, 0.31, 1)
    return m


def normalise_uv(o, m, atlas):
    lay = o.data.uv_layers["UVMap"]
    li = 0
    for uv, name in zip(m.uv, m.isl):
        for t in uv:
            lay.data[li].uv = tuple((np.array(t) + atlas.off[name]) / atlas.side)
            li += 1


def bake(garments, body, folder_of):
    """garments: [(spec, mesh, info, object)] ordered from the skin outwards. Paints and writes each atlas."""
    trees, total = [body.bvh_all], {}
    for spec, m, info, o in garments:
        trees = trees + [BVHTree.FromPolygons([Vector(p) for p in m.co], m.faces)]
        atlas = spec.paint(m, info, trees)
        folder = folder_of(spec) / "textures"
        folder.mkdir(parents=True, exist_ok=True)
        files, size = atlas.finish(folder, spec.ID)
        normalise_uv(o, m, atlas)
        o.data.materials[0] = textured(spec.MATERIAL, files, **spec.SHADER)
        total[spec.ID] = {"texel_mm": round(atlas.mpx * 1000, 2), "texture_bytes": size}
    assert sum(t["texture_bytes"] for t in total.values()) < 8e6, "texture budget"
    return total


# ---------------------------------------------------------------- the wardrobe: garment specs, assets, fit
WARDROBE = ROOT / "wardrobe"


def load_spec(gid):
    """avatar/wardrobe/<gid>/garment.py as a module."""
    import importlib.util
    mod = importlib.util.spec_from_file_location("garment_" + gid, WARDROBE / gid / "garment.py")
    spec = importlib.util.module_from_spec(mod)
    mod.loader.exec_module(spec)
    return spec


def makehuman(coords):
    """A temporary MPFB base mesh shaped like `coords` (all 19158 vertices of body_maps styled_full)."""
    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.mpfb")
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    h = HumanService.create_human(scale=0.1)
    if h.data.shape_keys:
        h.shape_key_clear()
    assert len(h.data.vertices) == len(coords), "base mesh mismatch"
    h.data.vertices.foreach_set("co", np.asarray(coords, np.float32).ravel())
    h.data.update()
    return h


def bind(o, coords, path, gid):
    """Write MPFB's MakeClothes binding (.mhclo) of garment `o` to the body it was built on."""
    import uuid
    h = makehuman(coords)
    from bl_ext.user_default.mpfb.services.clothesservice import ClothesService
    proxy = o.copy()
    proxy.data = o.data.copy()
    bpy.context.scene.collection.objects.link(proxy)
    bm = bmesh.new(); bm.from_mesh(proxy.data)                # MPFB wants one face size; vertex order is kept
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bm.to_mesh(proxy.data); bm.free()
    proxy.vertex_groups.clear()                               # its matcher reads groups the base mesh also has
    proxy.vertex_groups.new(name="body").add(list(range(len(proxy.data.vertices))), 1.0, "REPLACE")
    m = ClothesService.create_mhclo_from_clothes_matching(
        h, proxy, properties_dict={"name": gid, "uuid": str(uuid.uuid5(uuid.NAMESPACE_URL, gid))})
    m.write_mhclo(str(path), reference_scale=ClothesService.get_reference_scale(h), also_export_obj=False)
    for x in (proxy, h):
        bpy.data.objects.remove(x)


def refit(o, coords, path):
    """Move the vertices of `o` onto another body of the same topology, through its .mhclo."""
    h = makehuman(coords)
    from bl_ext.user_default.mpfb.services.clothesservice import ClothesService
    from bl_ext.user_default.mpfb.entities.clothes.mhclo import Mhclo
    m = Mhclo()
    m.load(str(path))
    m.clothes = o
    ClothesService.fit_clothes_to_human(o, h, mhclo=m, set_parent=False)
    bpy.data.objects.remove(h)


def mesh_of(o):
    m = Mesh()
    m.co = [np.array(v.co, float) for v in o.data.vertices]
    m.faces = [list(p.vertices) for p in o.data.polygons]
    return m


def load_garment(spec, folder):
    with bpy.data.libraries.load(str(folder / (spec.ID + ".blend"))) as (src, dst):
        dst.objects = [spec.OBJECT]
    o = dst.objects[0]
    bpy.context.scene.collection.objects.link(o)
    o.vertex_groups.clear()
    o.shape_key_clear()            # correctives are per body; MPFB would fit the keyed mesh differently
    return o


def save_garment(spec, o, folder, manifest):
    """One folder per garment: <id>.blend (the object, textures by relative path) and manifest.json."""
    for slot in o.material_slots:
        for n in slot.material.node_tree.nodes:
            if n.type == "TEX_IMAGE" and not n.image.filepath.startswith("//"):
                n.image.filepath = "//textures/" + Path(n.image.filepath).name
    bpy.data.libraries.write(str(folder / (spec.ID + ".blend")), {o}, path_remap="NONE", compress=True,
                             fake_user=True)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")


# ---------------------------------------------------------------- landmarks: any body <-> the design frame
# Fixed vertices of the MakeHuman base mesh (hm08) and where they sit on the body the garments were designed on.
LANDMARKS = {"ankle": (12983, (0.2021, -0.0566, 0.0931)), "knee": (11269, (0.1413, -0.0740, 0.5011)),
             "crotch": (6431, (0.0, -0.0325, 0.8918)), "hip": (10938, (0.1563, -0.0111, 0.9257)),
             "waist": (4317, (0.0, -0.1321, 1.0251)), "waist_back": (4205, (0.0, 0.0561, 1.0342)),
             "chest": (1891, (0.0, -0.1000, 1.3013)), "chest_back": (3946, (0.0, 0.0648, 1.2983)),
             "armpit": (8295, (0.1817, 0.0139, 1.3172)), "neck_front": (815, (0.0, -0.0793, 1.4856)),
             "neck_back": (858, (0.0, 0.0337, 1.5295))}
REF_TOP = 1.7989


class Fit:
    """Piecewise-linear map between a body and the design frame: heights follow the landmarks, widths and depths
    scale by the body's own measurements at each height. Identity on the design body."""

    def __init__(self, co):
        at = lambda n: co[LANDMARKS[n][0]]
        ref = lambda n: np.array(LANDMARKS[n][1])
        zs = ("ankle", "knee", "crotch", "waist", "armpit", "neck_front", "neck_back")
        self.zr = np.array([0.0] + [ref(n)[2] for n in zs] + [REF_TOP])
        self.zc = np.array([0.0] + [at(n)[2] for n in zs] + [co[:N_BODY, 2].max()])
        assert np.all(np.diff(self.zc) > 0), "landmarks out of order"
        wk = ("ankle", "knee", "hip", "armpit")
        self.wz = np.array([ref(n)[2] for n in wk])
        self.sx = np.array([abs(at(n)[0]) / abs(ref(n)[0]) for n in wk])
        depth = lambda a, b: abs(at(a)[1] - at(b)[1]) / abs(ref(a)[1] - ref(b)[1])
        dw, dc = depth("waist", "waist_back"), depth("chest", "chest_back")
        self.dz = np.array([ref("knee")[2], ref("waist")[2], ref("chest")[2]])
        self.sy = np.array([float(self.sx[1]), dw, dc])
        self.ankle_shift = np.array((abs(at("ankle")[0]) - abs(ref("ankle")[0]), at("ankle")[1] - ref("ankle")[1]))

    def _scale(self, zr):
        return np.interp(zr, self.wz, self.sx), np.interp(zr, self.dz, self.sy)

    def to_design(self, co):
        co = np.asarray(co, float)
        out = co.copy()
        out[:, 2] = np.interp(co[:, 2], self.zc, self.zr)
        sx, sy = self._scale(out[:, 2])
        out[:, 0] /= sx
        out[:, 1] /= sy
        return out

    def to_body(self, co):
        co = np.asarray(co, float)
        out = co.copy()
        sx, sy = self._scale(co[:, 2])
        out[:, 0] *= sx
        out[:, 1] *= sy
        out[:, 2] = np.interp(co[:, 2], self.zr, self.zc)
        return out


# ---------------------------------------------------------------- rig, weights, poses
ARM = ("upperarm02", "lowerarm", "wrist", "finger", "metacarpal")
LEG_BONES = ("upperleg", "lowerleg", "foot", "toe")
SMOOTH = 6                              # neighbour-averaging passes on the interpolated weights
WAIST_HOLD = (0.7, 0.90, 1.02)          # thigh weight moved to the spine: amount, from z, to z (design frame)


class Rig:
    """MPFB base mesh in the body's shape with the default rig; used for weights and test poses, then removed."""

    def __init__(self, full):
        from_ops = makehuman(full)
        from bl_ext.user_default.mpfb.services.humanservice import HumanService
        self.human = from_ops
        self.rig = HumanService.add_builtin_rig(self.human, "default")
        self.human.hide_render = self.rig.hide_render = True      # never part of a render
        bones = self.rig.data.bones
        self.bones = [b.name for b in bones]
        self.parent = [self.bones.index(b.parent.name) if b.parent else -1 for b in bones]
        self.head = [np.array(self.rig.matrix_world @ b.head_local) for b in bones]
        col = {g.index: self.bones.index(g.name) for g in self.human.vertex_groups if g.name in self.bones}
        self.W = np.zeros((N_BODY, len(self.bones)))
        for v in self.human.data.vertices:
            if v.index < N_BODY:
                for g in v.groups:
                    if g.group in col:
                        self.W[v.index, col[g.group]] = g.weight
        self.W /= np.maximum(self.W.sum(1), 1e-9)[:, None]

    def like(self, prefixes, side=None):
        return [i for i, b in enumerate(self.bones) if b.startswith(prefixes) and (side is None or b.endswith(side))]

    def remove(self):
        bpy.data.objects.remove(self.rig)
        bpy.data.objects.remove(self.human)

    def matrices(self, pose):
        """pose: {bone: [("X"|"Y"|"Z", degrees) | ("to", end bone, direction)]}. Axes are the rest world axes;
        "to" aims the segment from this bone's head to the end bone's head, whatever the rest pose is."""
        G = []
        for i, name in enumerate(self.bones):
            P_ = G[self.parent[i]] if self.parent[i] >= 0 else np.eye(4)
            R = np.eye(3)
            for op in pose.get(name, ()):
                if op[0] == "to":
                    a = self.head[self.bones.index(op[1])] - self.head[i]
                    b = P_[:3, :3].T @ np.array(op[2], float)
                    step = np.array(Vector(a).rotation_difference(Vector(b)).to_matrix())
                else:
                    step = np.array(Matrix.Rotation(math.radians(op[1]), 3, op[0]))
                R = step @ R
            M = np.eye(4)
            M[:3, :3] = R
            M[:3, 3] = self.head[i] - R @ self.head[i]
            G.append(P_ @ M)
        return np.array(G)


def vertex_matrices(W, G):
    return np.einsum("vb,bij->vij", W, G[:, :3, :])


def skin(co, M):
    return np.einsum("vij,vj->vi", M[:, :, :3], co) + M[:, :, 3]


def _both(fn):
    out = {}
    for sfx, s in ((".L", 1), (".R", -1)):
        out.update(fn(sfx, s))
    return out


def _arms(upper, lower):
    return _both(lambda f, s: {
        "upperarm01" + f: [("to", "lowerarm01" + f, (s * upper[0], upper[1], upper[2]))],
        "lowerarm01" + f: [("to", "wrist" + f, (s * lower[0], lower[1], lower[2]))]})


def _legs(thigh, shin):
    return _both(lambda f, s: {
        "upperleg01" + f: [("to", "lowerleg01" + f, (s * thigh[0], thigh[1], thigh[2]))],
        "lowerleg01" + f: [("to", "foot" + f, (s * shin[0], shin[1], shin[2]))]})


POSES = {
    "reference": _arms((0.28, 0.05, -1), (-0.22, -0.18, -1)),            # arms down, thumbs at the pockets
    "sit": _legs((0.10, -1, 0.02), (0.03, 0.03, -1)),
    "arms_up": {**_arms((0.42, 0.0, 1), (0.12, -0.05, 1)), "clavicle.L": [("Y", -14)], "clavicle.R": [("Y", 14)]},
    "stride": {"upperleg01.L": [("X", -34)], "lowerleg01.L": [("X", 12)], "upperleg01.R": [("X", 24)],
               "lowerleg01.R": [("X", 45)], "upperarm01.L": [("X", 24)], "upperarm01.R": [("X", -24)]},
    "squat": {**_legs((0.42, -1, 0.22), (0.05, 0.62, -0.78)), **_arms((0.2, -0.8, -0.5), (0.05, -1, 0.1)),
              "spine05": [("X", 12)], "spine03": [("X", 10)]},
    "twist": {f"spine0{i}": [("Z", 6), ("Y", 4)] for i in range(1, 6)},
}


def mpfb_weights(o, rig, mhclo_path):
    """Bone weights of garment `o` as MPFB interpolates them from the body through its .mhclo."""
    from bl_ext.user_default.mpfb.services.clothesservice import ClothesService
    from bl_ext.user_default.mpfb.entities.clothes.mhclo import Mhclo
    m = Mhclo()
    m.load(str(mhclo_path))
    m.clothes = o
    o.vertex_groups.clear()
    ClothesService.interpolate_weights(rig.human, o, rig.rig, m)
    col = {g.index: rig.bones.index(g.name) for g in o.vertex_groups if g.name in rig.bones}
    W = np.zeros((len(o.data.vertices), len(rig.bones)))
    for v in o.data.vertices:
        for g in v.groups:
            if g.group in col:
                W[v.index, col[g.group]] = g.weight
    return W / np.maximum(W.sum(1), 1e-9)[:, None]


def correct_weights(W, design_co, rig, base, mesh):
    """The named corrections, each a function of where a vertex is on the body, never of another garment:
    a leg ignores the other leg, the trunk ignores forearms, the waistline follows the spine; then 4 influences."""
    W = W.copy()
    x, z = design_co[:, 0], design_co[:, 2]
    nb, _ = mesh.neighbours()                                  # even out: the .mhclo matches neighbours to unlike triangles
    for _ in range(SMOOTH):
        W = np.array([(W[i] + W[list(l)].mean(0)) / 2 if l else W[i] for i, l in enumerate(nb)])
    if base:                                                   # loose extras move with the cloth beneath them
        nv = base[0]
        from mathutils.kdtree import KDTree
        kd = KDTree(nv)
        for i in range(nv):
            kd.insert(Vector(design_co[i]), i)
        kd.balance()
        for i in range(nv, len(W)):
            near = kd.find_n(Vector(design_co[i]), 3)
            k = np.array([1 / max(d, 1e-4) for _, _, d in near])
            W[i] = (k / k.sum()) @ W[[j for _, j, _ in near]]
    for side, sfx in ((1, ".R"), (-1, ".L")):
        W[np.ix_(x * side > 0.012, rig.like(LEG_BONES, sfx))] = 0
    W[:, rig.like(ARM[1:])] = 0
    legs, spine = rig.like(("upperleg",)), rig.bones.index("spine05")
    k = WAIST_HOLD[0] * sm(WAIST_HOLD[1], WAIST_HOLD[2], z)
    moved = W[:, legs] * k[:, None]
    W[:, legs] -= moved
    W[:, spine] += moved.sum(1)
    drop = np.argsort(W, axis=1)[:, :-4]
    np.put_along_axis(W, drop, 0, axis=1)
    return W / np.maximum(W.sum(1), 1e-9)[:, None]


def set_groups(o, rig, W):
    o.vertex_groups.clear()
    for b in np.where(W.max(0) > 0.001)[0]:
        g = o.vertex_groups.new(name=rig.bones[b])
        for i in np.where(W[:, b] > 0.001)[0]:
            g.add([int(i)], float(W[i, b]), "REPLACE")


# ---------------------------------------------------------------- skin under the cloth
def vnormals(co, faces):
    m = Mesh(); m.co, m.faces = list(co), faces
    return m.normals()


def covered_mask(body_co, normals, m, base, candidates, inside):
    """Skin under garment `m`: its normal leaves through the cloth from inside, `inside` metres from any opening.
    `base` = (verts, faces) of the garment proper (loose patches have rims that are not openings)."""
    from mathutils.kdtree import KDTree
    proper = Mesh()
    proper.co, proper.faces = (m.co[:base[0]], m.faces[:base[1]]) if base else (m.co, m.faces)
    edge = [proper.co[i] for i in proper.neighbours()[1]]
    kd = KDTree(len(edge))
    for i, p in enumerate(edge):
        kd.insert(Vector(p), i)
    kd.balance()
    tree = BVHTree.FromPolygons([Vector(p) for p in proper.co], proper.faces)
    out = np.zeros(len(body_co), bool)
    for i in candidates:
        p, n = Vector(body_co[i]), Vector(normals[i])
        hit, hn, _, _ = tree.ray_cast(p - n * 0.001, n, 0.07)
        out[i] = hit is not None and hn.dot(n) > 0.0 and kd.find(p)[2] > inside
    return out


def covered_by(co, normals, tree, m):
    """Which points lie under `tree` (hit along their normal), at least 8 mm inside the openings of `m`."""
    from mathutils.kdtree import KDTree
    edge = [m.co[i] for i in m.neighbours()[1]]
    kd = KDTree(len(edge))
    for i, p in enumerate(edge):
        kd.insert(Vector(p), i)
    kd.balance()
    return np.array([tree.ray_cast(Vector(p) - Vector(n) * 0.0005, Vector(n), 0.04)[0] is not None
                     and kd.find(Vector(p))[2] > 0.008 for p, n in zip(co, normals)])


HIDE_INSIDE = 0.015
REGIONS = (("head", ("head", "jaw", "eye", "oris", "orbicularis", "levator", "risorius", "temporalis", "tongue",
                     "special")), ("neck", ("neck",)), ("chest", ("spine01", "spine02", "clavicle", "breast")),
           ("abdomen", ("spine03", "spine04", "spine05")), ("hips", ("pelvis", "root")), ("thigh", ("upperleg",)),
           ("shin", ("lowerleg",)), ("foot", ("foot", "toe")), ("upper_arm", ("shoulder01", "upperarm")),
           ("forearm", ("lowerarm",)), ("hand", ("wrist", "finger", "metacarpal")))


def body_regions(rig, co):
    """Named body regions per vertex (dominant bone; trunk split front/back, limbs left/right)."""
    out = []
    for i, b in enumerate(rig.W.argmax(1)):
        name = rig.bones[b]
        reg = next((r for r, pre in REGIONS if name.startswith(pre)), "head")
        if reg in ("thigh", "shin", "foot", "upper_arm", "forearm", "hand"):
            reg += "_l" if co[i, 0] > 0 else "_r"
        elif reg in ("chest", "abdomen", "hips"):
            reg += "_front" if co[i, 1] < -0.01 else "_back"
        out.append(reg)
    return np.array(out)


# ---------------------------------------------------------------- correctives
def anchors(points, body_co, faces):
    """Each point's rest foot on the skin: (vertex ids, barycentric weights)."""
    from mathutils.interpolate import poly_3d_calc
    tree = BVHTree.FromPolygons([Vector(p) for p in body_co], faces)
    out = []
    for p in points:
        q, _, f, _ = tree.find_nearest(Vector(p))
        ids = list(faces[f])
        out.append((ids, np.array(poly_3d_calc([Vector(body_co[v]) for v in ids], q))))
    return out


def corrective(rest, posed, M, anchor, bco, bn, faces, nb, gap, cap, skin_ids):
    """Rest-space offsets that keep a posed garment `gap` outside the skin it sits on (and inside `cap`)."""
    s = np.array([w @ bco[ids] for ids, w in anchor])
    n = np.array([w @ bn[ids] for ids, w in anchor])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]
    p = posed.copy()

    def constrain(p):
        d = ((p - s) * n).sum(1)
        push = np.maximum(gap - d, 0) - np.maximum(d - cap, 0)
        return n * push[:, None]
    disp = constrain(p)
    for _ in range(6):                                         # spread, without losing what is needed
        avg = np.array([disp[list(l)].mean(0) if l else disp[i] for i, l in enumerate(nb)])
        disp = 0.4 * disp + 0.6 * avg
        short = constrain(p + disp)
        disp += short
    p = p + disp
    for _ in range(8):                                         # skin still in front of the cloth: push its face out
        tree = BVHTree.FromPolygons([Vector(v) for v in p], faces)
        add = np.zeros_like(p)
        worst = 0
        for i in skin_ids:
            q, sn = Vector(bco[i]), Vector(bn[i])
            if tree.ray_cast(q - sn * 0.0005, sn, 0.08)[0] is not None:
                continue
            hit, _, f, dist = tree.ray_cast(q, -sn, 0.04)
            if hit is None:
                continue
            need = dist + 0.0025
            worst += 1
            for v in faces[f]:
                if need > np.linalg.norm(add[v]):
                    add[v] = np.array(sn) * need
        if not worst:
            break
        p += add
    R = M[:, :, :3]
    back = np.linalg.solve(R, (p - M[:, :, 3])[..., None])[..., 0]
    delta = back - rest
    delta[np.linalg.norm(delta, axis=1) > 0.06] = 0            # degenerate skin matrices, never a real need
    return delta



# ---------------------------------------------------------------- pixel test
def _flat(name, rgb_):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*rgb_, 1)
    return m


def pixel_count(views, centre, size, is_poke):
    """Render flat ID colours without anti-aliasing from `views` cameras. Returns [skin poking through the cloth,
    lower layer through upper, skin seen through an opening] in pixels; `is_poke(origin, direction)` tells them apart."""
    sc = bpy.context.scene
    keep = (sc.render.engine, sc.view_settings.view_transform, sc.view_settings.look, sc.view_settings.exposure)
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light, sh.color_type = "FLAT", "MATERIAL"
    sh.show_object_outline = sh.show_shadows = sh.show_cavity = False
    sc.display.render_aa = "OFF"
    sc.view_settings.view_transform, sc.view_settings.look, sc.view_settings.exposure = "Standard", "None", 0
    sc.render.dither_intensity = 0
    sc.render.film_transparent = True
    cam = camera(sc)
    cam.data.type, cam.data.ortho_scale = "ORTHO", size
    sc.render.resolution_x = sc.render.resolution_y = 700
    total = np.zeros(3, int)
    import tempfile
    tmp = Path(tempfile.gettempdir()) / ("cl_px_%d.png" % os.getpid())
    for k in range(views):
        a = 2 * math.pi * k / views
        d = Vector((math.sin(a), -math.cos(a), 0.22)).normalized()
        cam.location = Vector(centre) + d * 4
        cam.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
        sc.render.filepath = str(tmp)
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(str(tmp), check_existing=False)
        px = np.empty(len(img.pixels), np.float32)
        img.pixels.foreach_get(px)
        bpy.data.images.remove(img)
        px = px.reshape(-1, 4)
        red = (px[:, 0] > 0.8) & (px[:, 1] < 0.2) & (px[:, 2] < 0.2) & (px[:, 3] > 0.5)
        mag = (px[:, 0] > 0.8) & (px[:, 1] < 0.2) & (px[:, 2] > 0.8) & (px[:, 3] > 0.5)
        rot = cam.rotation_euler.to_matrix()
        right, up = rot.col[0], rot.col[1]
        poke = 0
        for i in np.where(red)[0]:
            y, x = divmod(int(i), 700)
            at = Vector(centre) + right * (((x + 0.5) / 700 - 0.5) * size) + up * (((y + 0.5) / 700 - 0.5) * size)
            poke += bool(is_poke(at + d * 4, -d))
        total += (poke, mag.sum(), red.sum() - poke)
    tmp.unlink(missing_ok=True)
    sc.render.engine, sc.view_settings.view_transform, sc.view_settings.look, sc.view_settings.exposure = keep
    sc.render.film_transparent = False
    return total.tolist()


# ---------------------------------------------------------------- manifests and licences
FREE_LICENCES = ("cc0", "cc0-1.0")
OWN_LICENCE = "LicenseRef-Avatar-Project"                     # our own work, the owner has not chosen a licence
OWN_NOTE = "licence not chosen yet"


def own_work(folder):
    """True only for a garment whose manifest says it has no third-party source."""
    try:
        s = json.loads((Path(folder) / "manifest.json").read_text())["source"]
    except (OSError, ValueError, KeyError):
        return False
    return s.get("kind") == "own" and not s.get("url") and not s.get("credit")


def allowed_licence(lic, folder):
    key = lic.lower().replace(" ", "-")
    return key in FREE_LICENCES or key == OWN_LICENCE.lower() and own_work(folder)


def licences_in(path):
    """Licence statements written inside one asset file (.mhclo, .obj, .mhmat, garment.py)."""
    text = Path(path).read_text(errors="replace")
    code = str(path).endswith(".py")
    found = [] if code else [m.group(1).strip() for m in
                             re.finditer(r"(?im)^\W*(?:licen[cs]e)\b[ \t]*[:=]?[ \t]*([^\r\n\"']*)", text)]
    found += [m.group(1).strip() for m in re.finditer(r"(?m)^LICENCE\s*=\s*[\"']([^\"']*)", text)]
    if re.search(r"(?i)\bA?GPL|affero", "\n".join(l for l in text.splitlines()[:80] if l.startswith(("#", "//")))):
        found.append("GPL family")
    return found


def check_licence(files):
    """Error text, or None when every file states a licence and each is CC0, or ours in a garment of our own."""
    stated = []
    for f in files:
        for lic in licences_in(f):
            stated.append((Path(f).name, lic))
    if not stated:
        return "no licence stated"
    for name, lic in stated:
        if not allowed_licence(lic, Path(files[0]).parent):
            return "%s says %r" % (name, lic or "(empty)")
    return None


def split_body(o, regions, names, masks):
    """Cut body object `o` into parts that can be hidden by name: one mesh per (region, set of garments hiding it).
    Border vertices are duplicated with the same position, normal and weights. masks: {garment: per-vertex bool}."""
    me = o.data
    normals = [Vector(c.vector) for c in me.corner_normals]
    groups = {}
    for p in me.polygons:
        hid = tuple(sorted(g for g, m in masks.items() if all(m[v] for v in p.vertices)))
        ids = [int(regions[v]) for v in p.vertices]
        groups.setdefault((names[max(set(ids), key=ids.count)], hid), []).append(p)
    parts = []
    for (region, hid), polys in sorted(groups.items()):
        used = sorted({v for p in polys for v in p.vertices})
        at = {v: i for i, v in enumerate(used)}
        new = bpy.data.meshes.new("part")
        new.from_pydata([tuple(me.vertices[v].co) for v in used], [], [[at[v] for v in p.vertices] for p in polys])
        for m in me.materials:
            new.materials.append(m)
        new.polygons.foreach_set("use_smooth", np.ones(len(new.polygons), bool))
        new.normals_split_custom_set([normals[i] for p in polys for i in p.loop_indices])
        part = bpy.data.objects.new("AV_Body_%s%s" % (region, "".join("__" + g for g in hid)), new)
        bpy.context.scene.collection.objects.link(part)
        for g in o.vertex_groups:
            part.vertex_groups.new(name=g.name)
        for i, v in enumerate(used):
            for g in me.vertices[v].groups:
                part.vertex_groups[g.group].add([i], g.weight, "REPLACE")
        part["hidden_by"] = list(hid)
        parts.append(part)
    return parts


def asset_files(folder):
    return [p for p in sorted(Path(folder).iterdir()) if p.suffix in (".mhclo", ".obj", ".mhmat") or p.name in ("garment.py", "source.md")]


def read_png(path, height):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    a = a.reshape(h, w, 4)[..., :3]
    k = max(1, h // height)
    a = a[:h // k * k, :w // k * k].reshape(h // k, k, w // k, k, 3).mean((1, 3))
    yi = (np.arange(height) * a.shape[0] / height).astype(int)
    xi = (np.arange(int(a.shape[1] * height / a.shape[0])) * a.shape[0] / height).astype(int)
    return a[yi][:, xi]


def sheet(folder, out, mode):
    """Contact sheet: full body, close-ups, poses (full body mesh underneath)."""
    rows = [(["%s_%s.png" % (mode, n) for n in ("front", "34", "side", "back")], 760),
            (["%s_%s.png" % (mode, n) for n in ("collar", "collar_bare", "shoulder_bare", "waist", "waist_bare", "waistback_bare", "pocket", "knee", "hem")], 420),
            (["pose_%s_%s.png" % (p, v) for p in POSES for v in "a"], 420)]
    strips = []
    for names, h in rows:
        ims = [read_png(folder / n, h) for n in names if (folder / n).exists()]
        if ims:
            strips.append(np.concatenate(ims, 1))
    width = max(s_.shape[1] for s_ in strips)
    bg = strips[0][0, 0]
    padded = []
    for s_ in strips:
        canvas = np.empty((s_.shape[0], width, 3), np.float32)
        canvas[:] = bg
        x = (width - s_.shape[1]) // 2
        canvas[:, x:x + s_.shape[1]] = s_
        padded.append(canvas)
    write_png(out, np.concatenate(padded[::-1], 0) * 255)          # rows are stored bottom-up
