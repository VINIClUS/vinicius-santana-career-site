"""Deformation tests (plain linear skinning, MPFB default weights) and renders of a neutral grey mannequin in shorts.

    avatar/scripts/blender.sh --python avatar/scripts/body_pose_test.py -- [--maps body_maps.npz] [--out DIR]
        [--tag after] [--no-render] [--views front,q34,...] [--poses armsup,...]
Prints, per pose, the faces turned inside out on each side (cage and subdivided) and the edge stretch."""
import bpy, json, math, os, sys
import numpy as np
from mathutils import Vector

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
sys.path.insert(0, os.path.join(ROOT, "avatar/scripts"))
import body as B
import body_index, studio
from mpfb_np import N_BODY, WEIGHTS, joints, skin, test_poses

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
arg = lambda n, d: argv[argv.index(n) + 1] if n in argv else d
MAPS = os.path.abspath(arg("--maps", os.path.join(ROOT, "avatar/work/body/body_maps.npz")))
OUT = os.path.abspath(arg("--out", os.path.join(ROOT, "avatar/work/body/shape/poses")))
TAG = arg("--tag", "after")
os.makedirs(OUT, exist_ok=True)

full = np.load(MAPS)["styled_full"]
index = dict(np.load(body_index.PATH))
faces = [list(map(int, f)) for f in index["skin_faces"]]
sel = np.zeros(len(faces), bool)
sel[index["sub_faces"]] = True
op, count, sfaces, parent, _ = B.subdivide(full[:N_BODY], faces, sel)
sub = B.apply_op(op, count, full[:N_BODY])
W = {b: w[:N_BODY] for b, w in WEIGHTS.items() if w[:N_BODY].any()} if "--default-weights" in argv else body_index.skin_weights(full)
WS = {b: B.apply_op(op, count, w) for b, w in W.items()}
if "--default-weights" not in argv:
    W, WS = body_index.top4(W), body_index.top4(WS)
J = joints(full)
POSES = dict(rest={}, **test_poses(full))


def face_normals(co, F):
    """Newell normals: right for the n-gons at the subdivision borders too."""
    out = np.zeros((len(F), 3))
    for k, f in enumerate(F):
        p = co[f]
        out[k] = np.cross(p, np.roll(p, -1, 0)).sum(0) if len(f) > 2 else 0
    return out / np.maximum(np.linalg.norm(out, axis=1), 1e-12)[:, None]


def folded(co, F, weights, rots):
    """Faces whose posed normal points against their skinned rest normal, per side."""
    posed, R = skin(co, rots, J, weights)
    n0, n1 = face_normals(co, F), face_normals(posed, F)
    want = np.einsum("fij,fj->fi", np.array([R[f].mean(0) for f in F]), n0)
    bad = np.flatnonzero((n1 * want).sum(1) < 0)
    x = np.array([co[F[i]][:, 0].mean() for i in bad])
    return posed, bad, int((x > 0).sum()), int((x < 0).sum())


def material(name, c, rough):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (c, c, c, 1)
    b.inputs["Roughness"].default_value = rough
    return m


stats = {}
posed = {}
e = np.array(sorted({(min(a, b), max(a, b)) for f in faces for a, b in zip(f, f[1:] + f[:1])}))
for name, rots in POSES.items():
    _, _, cl, cr = folded(full[:N_BODY], faces, W, rots)
    p, bad, l, r = folded(sub, sfaces, WS, rots)
    posed[name] = p
    c = skin(full[:N_BODY], rots, J, W)[0]
    k = np.linalg.norm(c[e[:, 0]] - c[e[:, 1]], axis=1) / np.linalg.norm(full[e[:, 0]] - full[e[:, 1]], axis=1)
    stats[name] = dict(folded_cage_L_R=[cl, cr], folded_sub_L_R=[l, r],
                       stretch_p995=round(float(np.percentile(k, 99.5)), 2), squash_p05=round(float(np.percentile(k, 0.5)), 2))
    if True:
        print("POSE", name, json.dumps(stats[name]))
json.dump(stats, open(os.path.join(OUT, "stats_%s.json" % TAG), "w"), indent=1)

if "--no-render" not in argv:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    studio.setup(s, 16)
    cam = bpy.data.objects.new("CAM", bpy.data.cameras.new("CAM"))
    s.collection.objects.link(cam)
    s.camera = cam
    me = bpy.data.meshes.new("M")
    me.from_pydata([tuple(p) for p in sub], [], sfaces)
    me.materials.append(material("clay", 0.42, 0.55))
    crotch = full[body_index.CHECKED["crotch"], 2]
    at = me.attributes.new("rest", "FLOAT_VECTOR", "POINT")
    at.data.foreach_set("vector", sub.astype(np.float32).ravel())
    nt = me.materials[0].node_tree
    node = lambda kind, **kw: nt.nodes.new(kind)

    def math_(op, a, b):
        n = nt.nodes.new("ShaderNodeMath"); n.operation = op
        for i, v in enumerate((a, b)):
            if isinstance(v, float):
                n.inputs[i].default_value = v
            else:
                nt.links.new(v, n.inputs[i])
        return n.outputs[0]
    ar = nt.nodes.new("ShaderNodeAttribute"); ar.attribute_name = "rest"
    xyz = nt.nodes.new("ShaderNodeSeparateXYZ"); nt.links.new(ar.outputs["Vector"], xyz.inputs[0])
    x, z = math_("ABSOLUTE", xyz.outputs["X"], 0.0), xyz.outputs["Z"]
    on = math_("MULTIPLY", math_("MULTIPLY", math_("GREATER_THAN", z, float(crotch - 0.09)),
                                 math_("LESS_THAN", z, float(crotch + 0.17))), math_("LESS_THAN", x, 0.24))
    col = math_("SUBTRACT", 0.42, math_("MULTIPLY", on, 0.33))
    rgb = nt.nodes.new("ShaderNodeCombineColor")
    for i in range(3):
        nt.links.new(col, rgb.inputs[i])
    nt.links.new(rgb.outputs[0], nt.nodes["Principled BSDF"].inputs["Base Color"])
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
    o = bpy.data.objects.new("M", me)
    s.collection.objects.link(o)

    def shoot(path, target, az, el, ortho, size):
        a, el_, t = math.radians(az), math.radians(el), Vector(target)
        cam.data.type, cam.data.ortho_scale = "ORTHO", ortho
        cam.location = t + 6 * Vector((math.sin(a) * math.cos(el_), -math.cos(a) * math.cos(el_), math.sin(el_)))
        cam.rotation_euler = (t - cam.location).to_track_quat("-Z", "Y").to_euler()
        s.render.resolution_x, s.render.resolution_y = size
        s.render.filepath = path
        studio.aim(cam)
        bpy.ops.render.render(write_still=True)

    def show(name):
        me.vertices.foreach_set("co", posed[name].astype(np.float32).ravel())
        me.update()

    tall = (520, 960)
    views = dict(front=("rest", 0, (0, 0, 0.91), 1.90, tall), q34=("rest", 35, (0, 0, 0.91), 1.90, tall),
                 side=("rest", 90, (0, 0, 0.91), 1.90, tall), back=("rest", 180, (0, 0, 0.91), 1.90, tall),
                 bust_front=("rest", 0, (0, 0, 1.43), 0.62, (640, 640)), bust_34=("rest", 35, (0, 0, 1.43), 0.62, (640, 640)),
                 bust_side=("rest", 90, (0, 0, 1.43), 0.62, (640, 640)), bust_back=("rest", 180, (0, 0, 1.43), 0.62, (640, 640)),
                 armpit=("rest", 155, (0.17, 0, 1.33), 0.45, (640, 640)), hand=("rest", 60, tuple(J["finger3-1.L"][0]), 0.28, (640, 640)),
                 armsup=("armsup", 0, (0, 0, 1.25), 1.6, (800, 800)), armsup_back=("armsup", 180, (0, 0, 1.25), 1.6, (800, 800)),
                 elbow90=("elbow90", 60, (0, 0, 1.2), 1.1, (800, 800)), seated=("seated", 60, (0, -0.1, 0.95), 1.6, (800, 800)),
                 step=("step", 60, (0, 0, 0.9), 1.9, (800, 800)))
    fk = skin(full[:N_BODY], POSES["fist"], J, W)[0]
    hand_c = tuple(fk[np.argsort(np.linalg.norm(full[:N_BODY] - J["finger3-1.L"][0], axis=1))[:40]].mean(0))
    views["fist"] = ("fist", 60, hand_c, 0.28, (640, 640))
    for pose in ("turn", "tilt", "nod"):
        for n, az in (("front", 0), ("side", 90), ("back", 180)):
            views["%s_%s" % (pose, n)] = (pose, az, (0, 0, 1.55), 0.50, (640, 640))
    want = arg("--views", ",".join(views)).split(",")
    for n in want:
        pose, az, tgt, sc, size = views[n]
        show(pose)
        shoot(os.path.join(OUT, "%s_%s.png" % (TAG, n)), tgt, az, 8 if pose != "rest" else 0, sc, size)

if "--where" in argv:
    for name in ("seated", "step"):
        _, bad, _, _ = folded(sub, sfaces, WS, POSES[name])
        c = [tuple(np.round(1000 * sub[sfaces[i]].mean(0)).astype(int).tolist()) for i in bad]
        print("WHERE", name, [q for q in c if q[0] > 0])
