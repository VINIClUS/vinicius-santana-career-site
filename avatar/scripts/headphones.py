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
        self.verts, self.faces, self.mats = [], [], []

    def add(self, verts, faces, mat=0, outward=None):
        """outward: fn(face_centre) -> direction for open sheets; else recalculated."""
        bm = bmesh.new()
        bv = [bm.verts.new(v) for v in verts]
        for f in faces:
            try:
                bm.faces.new([bv[i] for i in f])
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
            self.mats.append(mat)
        bm.free()

    def to_object(self, name, materials, sharp_deg=38):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.verts, [], self.faces)
        for m in materials:
            mesh.materials.append(m)
        mesh.polygons.foreach_set("material_index", self.mats)
        mesh.shade_smooth()
        mesh.set_sharp_from_angle(angle=math.radians(sharp_deg))
        mesh.update()
        ob = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(ob)
        return ob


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


def render_views(prefix, views, floor_z=None, size=1024):
    """views: list of (name, direction_to_camera, [objects shown])."""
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
    all_obs = {o for _, _, obs in views for o in obs}
    for name, direction, obs in views:
        d = Vector(direction).normalized()
        rot = d.to_track_quat("Z", "Y")
        right, up = rot @ Vector((1, 0, 0)), rot @ Vector((0, 1, 0))
        pts = [o.matrix_world @ v.co for o in obs for v in o.data.vertices]
        lo = Vector([min(p[i] for p in pts) for i in range(3)])
        hi = Vector([max(p[i] for p in pts) for i in range(3)])
        centre = (lo + hi) / 2
        dist = max((p - centre).dot(d)
                   + max(abs((p - centre).dot(right)), abs((p - centre).dot(up))) / math.tan(half)
                   for p in pts) * 1.10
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
SEG = 36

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


def cup_frame(side, neck_r):
    """side +1 = character's left (+X)."""
    az, el = math.radians(46), math.radians(14)
    n = Vector((side * math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    v = (Vector((0, 0, 1)) - n * n.z).normalized()
    u = n.cross(v).normalized()
    if u.y < 0:          # u points back along the neck, toward the band
        u = -u
    pos_az = math.radians(32)
    dist = neck_r + 0.02
    while True:
        c = Vector((side * dist * math.sin(pos_az), -dist * math.cos(pos_az), -0.030))
        pts = [c + n * a + (u * math.cos(t) * CUP_RX + v * math.sin(t) * CUP_RY) * r
               for r, a in SHELL + CUSHION
               for t in [i * math.tau / SEG for i in range(SEG)]]
        if min(math.hypot(p.x, p.y) for p in pts) >= neck_r + 0.001:
            gap = 2 * min(p.x * side for p in pts)
            assert gap > 0.008, f"cups collide: gap {gap}"
            print(f"cup gap={gap:.4f}")
            return c, n, u, v
        dist += 0.001


def build_cup(mb, c, n, u, v):
    def ring(r, a):
        return [c + n * a + (u * math.cos(t) * CUP_RX + v * math.sin(t) * CUP_RY) * r
                for t in (i * math.tau / SEG for i in range(SEG))]

    for profile in (SHELL, CUSHION):
        mb.add(*loft([ring(r, a) for r, a in profile]))


def round_rect(w, h, k=8):
    """Superellipse section, w along the first axis."""
    out = []
    for i in range(k):
        t = math.tau * (i + 0.5) / k
        cx, cy = math.cos(t), math.sin(t)
        out.append((math.copysign(abs(cx) ** 0.55, cx) * w / 2,
                    math.copysign(abs(cy) ** 0.55, cy) * h / 2))
    return out


def sweep(mb, path, section_at, radial_at):
    """path: points; section_at(i)->[(a,b)]; radial_at(i)->preferred 'a' axis."""
    rings = []
    for i, p in enumerate(path):
        tan = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
        a = radial_at(i)
        a = (a - tan * a.dot(tan)).normalized()
        b = tan.cross(a).normalized()
        rings.append([p + a * x + b * y for x, y in section_at(i)])
    mb.add(*loft(rings, cap_start=True, cap_end=True))


def disc(mb, centre, axis, radius, height, seg=10):
    axis = axis.normalized()
    a = axis.orthogonal().normalized()
    b = axis.cross(a)
    prof = [(0.0, -0.3), (0.85, -0.3), (1.0, 0.0), (1.0, 0.75), (0.82, 1.0), (0.0, 1.0)]
    mb.add(*loft([[centre + axis * (h * height)
                   + (a * math.cos(t) + b * math.sin(t)) * (r * radius)
                   for t in (i * math.tau / seg for i in range(seg))] for r, h in prof]))


def build_headphones(neck_r):
    mb = MeshBuilder()
    r_band = neck_r + 0.0097
    apexes = []
    for side in (1, -1):
        c, n, u, v = cup_frame(side, neck_r)
        build_cup(mb, c, n, u, v)

        # fork: half ellipse behind the cup, pivoting on top and bottom
        def fork(t, c=c, n=n, u=u, v=v):
            return (c + n * 0.003 + v * (math.cos(t) * (CUP_RY + 0.0036))
                    + u * (math.sin(t) * (CUP_RX + 0.0062)))

        path = [fork(math.pi * i / 16) for i in range(17)]
        sweep(mb, path,
              lambda i: round_rect(0.0062, 0.0105 + 0.004 * math.sin(math.pi * i / 16) ** 6),
              lambda i, path=path, c=c: path[i] - c)
        for end, sign in ((path[0], 1), (path[-1], -1)):
            disc(mb, end + n * 0.0012, n, 0.0062, 0.0032)
            disc(mb, end - v * (sign * 0.0028), -v * sign, 0.0036, 0.004, 8)
        apexes.append(path[8])

    # headband: left fork apex -> behind the neck -> right fork apex
    def half_point(side, apex, t):
        ra = math.hypot(apex.x, apex.y)
        pa = math.atan2(apex.x * side, -apex.y)
        phi = lerp(pa, math.pi, t)
        r = lerp(ra, r_band, smooth(t * 2.2))
        r = max(r, neck_r + 0.0097 * smooth(t * 3))
        z = lerp(apex.z, 0.014, smooth(t * 1.5))
        return Vector((side * r * math.sin(phi), -r * math.cos(phi), z))

    half_n = 18
    path = [half_point(1, apexes[0], i / half_n) for i in range(half_n + 1)]
    path += [half_point(-1, apexes[1], i / half_n) for i in range(half_n - 1, -1, -1)]
    ts = [min(i, 2 * half_n - i) / half_n for i in range(len(path))]

    def radial(i):
        return Vector((path[i].x, path[i].y, 0))

    sweep(mb, path,
          lambda i: round_rect(lerp(0.0072, 0.0074, smooth(ts[i] * 2)),
                               lerp(0.0145, 0.0215, smooth((ts[i] - 0.22) * 3))),
          radial)
    # sliders: chunky sleeves with a lip, where the arm extends
    for lo, hi in ((7, 13), (2 * half_n - 13, 2 * half_n - 7)):
        ids = list(range(lo, hi + 1))
        sweep(mb, [path[i] for i in ids],
              lambda k, ids=ids: round_rect(*[x + (0.0012 if k in (0, len(ids) - 1) else 0.0026)
                                              for x in (0.0072, lerp(0.0148, 0.020, (ts[ids[k]] - 0.4) * 2))]),
              lambda k, ids=ids: radial(ids[k]))
    # padded inner face behind the neck
    ids = list(range(10, 2 * half_n - 9))
    inner = [path[i] - radial(i).normalized() * 0.0046 for i in ids]

    def pad_section(k):
        e = min(1.0, min(k, len(ids) - 1 - k) / 3)
        return round_rect(lerp(0.003, 0.0098, smooth(e)), lerp(0.010, 0.0182, smooth(e)), 10)

    sweep(mb, inner, pad_section, lambda k: radial(ids[k]))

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
    clear = min(math.hypot(v.co.x, v.co.y) for v in ob.data.vertices)
    print(f"HEADPHONES tris={tris} min_neck_radius={clear:.4f} dims={tuple(round(d, 4) for d in ob.dimensions)}")
    assert tris <= 6000, tris
    assert clear >= args.neck_radius - 0.0005, clear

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
