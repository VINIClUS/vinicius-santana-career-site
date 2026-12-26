"""AV_Headphones: matte black over-ear headphones worn around the neck.

Rebuild:  avatar/scripts/blender.sh --python avatar/scripts/headphones.py -- [--neck-radius 0.075] [--no-render]

Origin = neck-ring centre, character faces -Y, Z up. No modifiers, one object.
The mesh/material/render helpers here are shared with shoes.py.
"""
import argparse
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[2]
PROPS = ROOT / "avatar" / "work" / "props"


# ----------------------------------------------------------------- helpers ---
def lerp(a, b, t):
    return a + (b - a) * t


def smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def material(name, hex_srgb, roughness, specular=0.5):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    rgb = [lin(int(hex_srgb[i:i + 2], 16)) for i in (0, 2, 4)]
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True  # still required on 5.x
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*rgb, 1)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Specular IOR Level"].default_value = specular
    mat.diffuse_color = (*rgb, 1)
    return mat


class MeshBuilder:
    """Collects independent parts, each welded and oriented on its own."""

    def __init__(self):
        self.verts, self.faces, self.mats, self.soft = [], [], [], []

    def add(self, verts, faces, mat=0, outward=None, soft=False):
        """mat: index or one per face. outward: fn(face_centre) -> direction for
        open sheets; else recalculated. soft: never split normals on this part."""
        bm = bmesh.new()
        bv = [bm.verts.new(v) for v in verts]
        for i, f in enumerate(faces):
            try:
                face = bm.faces.new([bv[k] for k in f])
                face.material_index = mat if isinstance(mat, int) else mat[i]
            except ValueError:  # repeated vertex / duplicate face
                pass
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
        if outward is None:
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        else:
            bm.normal_update()
            for f in bm.faces:
                if f.normal.dot(outward(f.calc_center_median())) < 0:
                    f.normal_flip()
        bm.verts.index_update()
        base = len(self.verts)
        self.verts += [v.co.copy() for v in bm.verts]
        for f in bm.faces:
            self.faces.append([base + v.index for v in f.verts])
            self.mats.append(f.material_index)
            self.soft.append(soft)
        bm.free()

    def bvh(self):
        return BVHTree.FromPolygons(self.verts, self.faces)

    def to_object(self, name, materials, sharp_deg=38):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.verts, [], self.faces)
        for m in materials:
            mesh.materials.append(m)
        mesh.polygons.foreach_set("material_index", self.mats)
        mesh.shade_smooth()
        mesh.set_sharp_from_angle(angle=math.radians(sharp_deg))
        keys = {k for p, soft in zip(mesh.polygons, self.soft) if soft for k in p.edge_keys}
        sharp = mesh.attributes.get("sharp_edge")
        if sharp:
            for e in mesh.edges:
                if e.key in keys:
                    sharp.data[e.index].value = False
        mesh.update()
        ob = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(ob)
        return ob


def health(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    out = dict(
        boundary=sum(len(e.link_faces) == 1 for e in bm.edges),
        nonmanifold=sum(len(e.link_faces) > 2 for e in bm.edges),
        badwind=sum(len(e.link_faces) == 2 and not e.is_contiguous for e in bm.edges),
        zero=sum(f.calc_area() < 1e-10 for f in bm.faces),
        doubles=len(bmesh.ops.find_doubles(bm, verts=bm.verts[:], dist=1e-6)["targetmap"]),
    )
    bm.free()
    print("HEALTH", ob.name, out)
    return out


def loft(rings, closed=True, cap_start=False, cap_end=False):
    """Quads between equally sized rings."""
    n = len(rings[0])
    verts = [v for r in rings for v in r]
    faces = []
    for j in range(len(rings) - 1):
        for i in range(n if closed else n - 1):
            a, b = j * n + i, j * n + (i + 1) % n
            faces.append((a, b, b + n, a + n))
    if cap_start:
        faces.append(tuple(range(n))[::-1])
    if cap_end:
        faces.append(tuple(range((len(rings) - 1) * n, len(rings) * n)))
    return verts, faces


def tri_count(ob):
    ob.data.calc_loop_triangles()
    return len(ob.data.loop_triangles)


def check_clean(ob):
    assert not ob.modifiers, ob.name + " has modifiers"
    assert tuple(ob.scale) == (1, 1, 1) and tuple(ob.rotation_euler) == (0, 0, 0)
    assert tuple(ob.location) == (0, 0, 0)


def unwrap(ob, mirror=None):
    """Smart-projected, packed UVs; fails if any two triangles overlap.
    mirror: the same mesh with every face reversed; it receives the same layout."""
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)

    def edit(*ops):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        for op, kwargs in ops:
            op(**kwargs)
        bpy.ops.object.mode_set(mode="OBJECT")

    edit((bpy.ops.uv.smart_project, dict(angle_limit=math.radians(60), island_margin=0.003)))
    refaced = 0
    for attempt in range(5):
        bad = set()
        n = uv_overlaps(ob, bad)
        if mirror:                       # its quads split along the other diagonal
            copy_uvs_mirrored(ob, mirror)
            n += uv_overlaps(mirror, bad)
        if not n or attempt == 4:
            break
        refaced += len(bad)
        # give each folded face its own flat island, then pack everything again
        me = ob.data
        uv = me.uv_layers.active.uv
        for slot, index in enumerate(sorted(bad)):
            poly = me.polygons[index]
            # a convex polygon of about the face's size can never fold over itself
            radius = max(math.sqrt(poly.area), 1e-3) * 0.7
            centre = Vector((2.0 + slot % 40 * 0.1, attempt + slot // 40 * 0.1))
            for k, loop in enumerate(poly.loop_indices):
                t = math.tau * k / poly.loop_total
                uv[loop].vector = centre + Vector((math.cos(t), math.sin(t))) * radius
        bpy.context.scene.tool_settings.use_uv_select_sync = True
        edit((bpy.ops.uv.average_islands_scale, {}),
             (bpy.ops.uv.pack_islands, dict(margin=0.003, rotate=True)))
    ob.select_set(False)
    name = ob.name + (f"+{mirror.name}" if mirror else "")
    print(f"UV {name} overlapping_triangle_pairs={n} refaced_faces={refaced}")
    assert n == 0, n


def copy_uvs_mirrored(src, dst):
    """One texture for a mirrored pair: each corner takes its source corner's UV."""
    if not dst.data.uv_layers:
        dst.data.uv_layers.new(name=src.data.uv_layers.active.name)
    a, b = src.data.uv_layers.active.uv, dst.data.uv_layers.active.uv
    for p, q in zip(src.data.polygons, dst.data.polygons):
        for i, j in zip(p.loop_indices, reversed(q.loop_indices)):
            assert src.data.loops[i].vertex_index == dst.data.loops[j].vertex_index
            b[j].vector = a[i].vector


def uv_overlaps(ob, bad=None, cells=200):
    me = ob.data
    me.calc_loop_triangles()
    uv = me.uv_layers.active.uv
    grid, tris, owner, count, seen = {}, [], [], 0, set()
    for lt in me.loop_triangles:
        pts = [uv[i].vector.copy() for i in lt.loops]
        mid = (pts[0] + pts[1] + pts[2]) / 3
        pts = [mid + (p - mid) * 0.98 for p in pts]      # shared edges do not count
        area = (pts[1] - pts[0]).cross(pts[2] - pts[0])
        if abs(area) < 1e-10:
            continue
        i = len(tris)
        tris.append(pts)
        owner.append(lt.polygon_index)
        lo = [int(min(p[a] for p in pts) * cells) for a in (0, 1)]
        hi = [int(max(p[a] for p in pts) * cells) for a in (0, 1)]
        for x in range(lo[0], hi[0] + 1):
            for y in range(lo[1], hi[1] + 1):
                for j in grid.setdefault((x, y), []):
                    if (j, i) not in seen:
                        seen.add((j, i))
                        if _tri_overlap(tris[j], pts):
                            count += 1
                            if bad is not None:
                                bad.add(lt.polygon_index)
                grid[(x, y)].append(i)
    inside = all(-1e-4 <= c <= 1.0001 for d in uv for c in d.vector)
    assert inside, "UV outside 0..1"
    return count


def _tri_overlap(a, b):
    for t in (a, b):                       # separating axis test
        for i in range(3):
            e = t[(i + 1) % 3] - t[i]
            axis = Vector((-e.y, e.x))
            pa, pb = [axis.dot(p) for p in a], [axis.dot(p) for p in b]
            if max(pa) <= min(pb) or max(pb) <= min(pa):
                return False
    return True


def render_views(prefix, views, floor_z=None, size=1024, margin=1.10):
    """views: list of (name, direction_to_camera, [objects shown][, points to frame])."""
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.view_settings.view_transform = "Standard"
    scene.eevee.taa_render_samples = 32
    world = bpy.data.worlds.new("w")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (0.19, 0.18, 0.19, 1)
    bg.inputs["Strength"].default_value = 1.0

    if floor_z is not None:
        fm = material("floor", "77747A", 0.9, 0.1)
        me = bpy.data.meshes.new("floor")
        me.from_pydata([(-3, -3, floor_z), (3, -3, floor_z), (3, 3, floor_z), (-3, 3, floor_z)],
                       [], [(0, 1, 2, 3)])
        me.materials.append(fm)
        scene.collection.objects.link(bpy.data.objects.new("floor", me))

    def sun(direction, energy, angle=25, shadow=True):
        light = bpy.data.lights.new("s", "SUN")
        light.energy = energy
        light.angle = math.radians(angle)
        light.use_shadow = shadow
        ob = bpy.data.objects.new("s", light)
        ob.rotation_euler = Vector(direction).normalized().to_track_quat("Z", "Y").to_euler()
        scene.collection.objects.link(ob)
        return ob

    cam = bpy.data.cameras.new("cam")
    cam.lens = 85
    cam_ob = bpy.data.objects.new("cam", cam)
    scene.collection.objects.link(cam_ob)
    scene.camera = cam_ob
    half = math.atan(cam.sensor_width / 2 / cam.lens)

    lights = []
    out = PROPS / "renders"
    out.mkdir(parents=True, exist_ok=True)
    all_obs = {o for v in views for o in v[2]}
    for name, direction, obs, *focus in views:
        d = Vector(direction).normalized()
        rot = d.to_track_quat("Z", "Y")
        right, up = rot @ Vector((1, 0, 0)), rot @ Vector((0, 1, 0))
        pts = focus[0] if focus else [o.matrix_world @ v.co for o in obs for v in o.data.vertices]
        lo = Vector([min(p[i] for p in pts) for i in range(3)])
        hi = Vector([max(p[i] for p in pts) for i in range(3)])
        centre = (lo + hi) / 2
        dist = max((p - centre).dot(d)
                   + max(abs((p - centre).dot(right)), abs((p - centre).dot(up))) / math.tan(half)
                   for p in pts) * margin
        cam_ob.location = centre + d * dist
        cam_ob.rotation_euler = rot.to_euler()
        for o in all_obs:
            o.hide_render = o not in obs
        # lights follow the camera so every view reads the same
        for ob in lights:
            bpy.data.objects.remove(ob)
        upz = Vector((0, 0, 1))
        lights = [
            sun(d * 0.6 - right * 0.7 + upz * 0.8, 2.6, 30),
            sun(d * 0.8 + right * 0.8 + upz * 0.2, 0.9, 60, False),
            sun(-d * 0.7 + right * 0.8 + upz * 0.7, 4.0, 10, False),
            sun(-d * 0.5 - right * 0.7 + upz * 0.9, 2.5, 10, False),
        ]
        scene.render.filepath = str(out / f"{prefix}_{name}.png")
        bpy.ops.render.render(write_still=True)


def script_args(parser):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return parser.parse_args(argv)


# -------------------------------------------------------------- headphones ---
CUP_RX, CUP_RY = 0.0365, 0.0425   # oval cup half width / half height
SEG = 34
CUP_Z = -0.055         # cup centre below the neck ring
ELEVATION = 14         # degrees the cup axis tips upward
RISE = 2.4             # how quickly the arms climb from the cups to the nape
HALF_N = 29            # band samples from yoke to nape
PITCH = 0.0            # extra drape about X, applied after the clearance check

# lathe profile: (radius as fraction of the oval, axial offset; + = outward)
SHELL = [
    (0.00, 0.0232), (0.45, 0.0230), (0.50, 0.0210),   # centre cap
    (0.53, 0.0192), (0.60, 0.0192),                                   # recess
    (0.62, 0.0205), (0.68, 0.0205), (0.70, 0.0184),                   # raised ring
    (0.84, 0.0170), (0.93, 0.0150), (1.00, 0.0085),  # shoulder
    (1.00, -0.0030), (0.975, -0.0052), (0.86, -0.0058), (0.84, -0.0075),
]
CUSHION = [
    (0.84, -0.0068), (0.93, -0.0085), (1.00, -0.0125), (1.015, -0.0162),
    (0.985, -0.0170), (1.012, -0.0179),                               # stitched seam
    (0.98, -0.0225), (0.88, -0.0270), (0.68, -0.0280),
    (0.55, -0.0250), (0.50, -0.0200), (0.48, -0.0130), (0.00, -0.0115),
]


def cup_frame(side, neck_r, cup_z, elevation, verbose=True):
    """side +1 = character's left (+X)."""
    az, el = math.radians(46), math.radians(elevation)
    n = Vector((side * math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    v = (Vector((0, 0, 1)) - n * n.z).normalized()
    u = n.cross(v).normalized()
    if u.y < 0:          # u points back along the neck, toward the band
        u = -u
    pos_az = math.radians(27)
    dist = neck_r + 0.02
    while True:
        c = Vector((side * dist * math.sin(pos_az), -dist * math.cos(pos_az), cup_z))
        pts = [c + n * a + (u * math.cos(t) * CUP_RX + v * math.sin(t) * CUP_RY) * r
               for r, a in SHELL + CUSHION
               for t in [i * math.tau / SEG for i in range(SEG)]]
        if min(math.hypot(p.x, p.y) for p in pts) >= neck_r + 0.001:
            gap = 2 * min(p.x * side for p in pts)
            assert gap > 0.008, f"cups collide: gap {gap}"
            if verbose:
                print(f"cup gap={gap:.4f}")
            return c, n, u, v
        dist += 0.001


def build_cup(mb, c, n, u, v):
    def ring(r, a):
        return [c + n * a + (u * math.cos(t) * CUP_RX + v * math.sin(t) * CUP_RY) * r
                for t in (i * math.tau / SEG for i in range(SEG))]

    # one closed lathe: shell then cushion, no hidden open rims
    mb.add(*loft([ring(r, a) for r, a in SHELL[:-1] + CUSHION[1:]]))


def round_rect(w, h, k=8):
    """Superellipse section, w along the first axis."""
    out = []
    for i in range(k):
        t = math.tau * (i + 0.5) / k
        cx, cy = math.cos(t), math.sin(t)
        out.append((math.copysign(abs(cx) ** 0.55, cx) * w / 2,
                    math.copysign(abs(cy) ** 0.55, cy) * h / 2))
    return out


def sweep(mb, path, section_at, radial_at, soft=True):
    """path: points; section_at(i)->[(a,b)]; radial_at(i)->preferred 'a' axis."""
    rings = []
    for i, p in enumerate(path):
        tan = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
        a = radial_at(i)
        a = (a - tan * a.dot(tan)).normalized()
        b = tan.cross(a).normalized()
        rings.append([p + a * x + b * y for x, y in section_at(i)])
    mb.add(*loft(rings, cap_start=True, cap_end=True), soft=soft)


def lathe(mb, centre, axis, profile, seg):
    """Closed solid of revolution; profile = [(radius, offset along axis)]."""
    axis = axis.normalized()
    a = axis.orthogonal().normalized()
    b = axis.cross(a)
    mb.add(*loft([[centre + axis * h + (a * math.cos(t) + b * math.sin(t)) * r
                   for t in (i * math.tau / seg for i in range(seg))] for r, h in profile]))


def bez(p0, p1, p2, p3, t):
    return (p0 * (1 - t) ** 3 + p1 * (3 * t * (1 - t) ** 2)
            + p2 * (3 * t * t * (1 - t)) + p3 * t ** 3)


def resample(pts, n):
    """n + 1 points evenly spaced by arc length."""
    acc = [0.0]
    for a, b in zip(pts, pts[1:]):
        acc.append(acc[-1] + (b - a).length)
    out, j = [], 0
    for i in range(n + 1):
        d = acc[-1] * i / n
        while j < len(pts) - 2 and acc[j + 1] < d:
            j += 1
        out.append(pts[j].lerp(pts[j + 1], (d - acc[j]) / (acc[j + 1] - acc[j])))
    return out


def resample_turn(pts, n, turn_weight):
    """n + 1 points, denser where the path turns."""
    acc = [0.0]
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        turn = 0.0
        if i:
            turn = (a - pts[i - 1]).angle(b - a, 0.0)
        acc.append(acc[-1] + (b - a).length + turn * turn_weight)
    out, j = [], 0
    for i in range(n + 1):
        d = acc[-1] * i / n
        while j < len(pts) - 2 and acc[j + 1] < d:
            j += 1
        out.append(pts[j].lerp(pts[j + 1], (d - acc[j]) / (acc[j + 1] - acc[j])))
    return out


def build_headphones(neck_r, pitch=PITCH, cup_z=CUP_Z, elevation=ELEVATION, rise=RISE):
    mb = MeshBuilder()
    r_band = neck_r + 0.0068
    z_back = 0.022
    arms = []
    for side in (1, -1):
        c, n, u, v = cup_frame(side, neck_r, cup_z, elevation)
        build_cup(mb, c, n, u, v)

        # fork: half ellipse behind the cup, ending inside the two pivots
        def fork(t, c=c, n=n, u=u, v=v):
            return (c + n * 0.003 + v * (math.cos(t) * (CUP_RY + 0.0040))
                    + u * (math.sin(t) * (CUP_RX + 0.0062)))

        path = [fork(math.pi * i / 20) for i in range(21)]
        sweep(mb, path,
              lambda i: round_rect(0.0062, 0.0105 + 0.0035 * math.sin(math.pi * i / 20) ** 6),
              lambda i, path=path, c=c: path[i] - c)
        for sign in (1, -1):
            axis = v * sign
            centre = c + n * 0.003 + axis * (CUP_RY + 0.0040)
            rad, h = 0.0068, 0.0046
            lathe(mb, centre, axis, [(0, -h), (rad - 0.0016, -h), (rad, -h + 0.0016),
                                     (rad, h - 0.0016), (rad - 0.0016, h), (0, h)], 16)
            lathe(mb, centre, axis, [(0, -0.0115), (0.0036, -0.0115), (0.0036, -0.002),
                                     (0, -0.002)], 8)

        # arm: tangent to the yoke at its apex, blending into the neck circle
        apex = path[10]
        phi = math.radians(112)

        def circle(p, side=side):
            return Vector((side * r_band * math.sin(p), -r_band * math.cos(p), apex.z))

        join = circle(phi)
        tan = Vector((side * math.cos(phi), math.sin(phi), 0))
        flat = [bez(apex, apex + u * 0.032, join - tan * 0.032, join, i / 40) for i in range(41)]
        flat += [circle(lerp(phi, math.pi, i / 30)) for i in range(1, 31)]
        dense = resample(flat, 104)
        z = [lerp(apex.z, z_back, smooth(i / 104 * rise)) for i in range(105)]
        for _ in range(24):          # ease where the climb levels off at the sleeve
            z = [z[0]] + [(z[i - 1] + 2 * z[i] + z[i + 1]) / 4 for i in range(1, 104)] + [z[-1]]
        for p, h in zip(dense, z):
            p.z = h
        even = resample(dense, 26)
        half = resample_turn(dense, HALF_N, 0.045)
        arms.append((half, u, apex, even))

    half_n = HALF_N
    path = arms[0][0] + arms[1][0][-2::-1]
    length = [0.0]
    for a, b in zip(arms[0][0], arms[0][0][1:]):
        length.append(length[-1] + (b - a).length)
    frac = [x / length[-1] for x in length]
    ts = frac + frac[-2::-1]                     # 0 at the yoke, 1 at the nape

    def radial(i):
        return Vector((path[i].x, path[i].y, 0))

    def arm_height(f):
        return lerp(0.015, 0.0215, smooth((f - 0.25) * 3))

    sweep(mb, path, lambda i: round_rect(0.0074, arm_height(ts[i])), radial)
    # tapered sockets blending each arm into its yoke
    for _, u, apex, even in arms:
        pts = [apex - u * 0.0050, apex - u * 0.0034, apex] + even[1:6]
        size = [(0.004, 0.008), (0.0105, 0.0170), (0.0122, 0.0200), (0.0112, 0.0188),
                (0.0098, 0.0176), (0.0088, 0.0166), (0.0078, 0.0157), (0.0064, 0.0138)]
        sweep(mb, pts, lambda i, size=size: round_rect(*size[i], 10),
              lambda i, pts=pts: Vector((pts[i].x, pts[i].y, 0)))
    # sliders: sleeves whose ends tuck into the band, with chamfered lips
    lo = min(i for i, f in enumerate(frac) if f >= 0.37)
    hi = max(i for i, f in enumerate(frac) if f <= 0.66)
    for ids in (list(range(lo, hi + 1)), list(range(2 * half_n - hi, 2 * half_n - lo + 1))):
        def sleeve(k, ids=ids):
            grow = (-0.0006, 0.0014, 0.0022)[min(2, k, len(ids) - 1 - k)]
            return round_rect(0.0074 + grow, arm_height(ts[ids[k]]) + grow)

        sweep(mb, [path[i] for i in ids], sleeve, lambda k, ids=ids: radial(ids[k]))
    # padded inner face behind the neck
    start = hi + 1                                # stops short of both sliders
    ids = list(range(start, 2 * half_n - start + 1))
    inner = [path[i] - radial(i).normalized() * 0.0037 for i in ids]

    def pad_section(k):
        e = smooth(min(k, len(ids) - 1 - k) / 3)
        return round_rect(lerp(0.003, 0.0062, e), lerp(0.010, 0.0180, e))

    sweep(mb, inner, pad_section, lambda k: radial(ids[k]))

    clear = min(math.hypot(v.x, v.y) for v in mb.verts)
    assert clear >= neck_r - 0.0005, clear
    print(f"neck clearance radius={clear:.4f}")
    cs, sn = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    mb.verts = [Vector((v.x, v.y * cs - v.z * sn, v.y * sn + v.z * cs)) for v in mb.verts]

    mat = material("AVM_Headphones", "1C1D1F", 0.48, 0.45)
    return mb.to_object("AV_Headphones", [mat])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--neck-radius", type=float, default=0.075)
    ap.add_argument("--no-render", action="store_true")
    args = script_args(ap)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    ob = build_headphones(args.neck_radius)

    check_clean(ob)
    tris = tri_count(ob)
    print(f"HEADPHONES tris={tris} dims={tuple(round(d, 4) for d in ob.dimensions)}")
    assert tris <= 6500, tris
    h = health(ob)
    assert not (h["boundary"] or h["nonmanifold"] or h["badwind"]), h

    unwrap(ob)
    PROPS.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(PROPS / "headphones.blend"))

    if not args.no_render:
        render_views("headphones", [
            ("front", (0, -1, 0.22), [ob]),
            ("34", (0.65, -0.75, 0.42), [ob]),
            ("side", (1, 0, 0.08), [ob]),
            ("back", (0, 1, 0.3), [ob]),
            ("top", (0.001, -0.05, 1), [ob]),
        ])


if __name__ == "__main__":
    main()
