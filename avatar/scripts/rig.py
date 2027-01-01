"""AV_Rig, the 63-bone export skeleton, fitted to any body from its mesh and the MPFB weights.

  avatar/scripts/blender.sh --python avatar/scripts/rig.py -- --body FILE [--maps NPZ] [--out rig.blend]
                                                              [--skeleton skeleton.json] [--freeze]

FILE is a body.blend; its body_maps.npz is looked for beside it. Writes the rigged and skinned copy (--out) and
avatar/data/skeleton.json (names, order, hierarchy, rest matrices, hash). Without --freeze the skeleton is marked
provisional.

  ... -- --control [--out rig.blend]     add the Rigify control rig to that file (-> control.blend), pose a test
                                         action on the controls, bake it to AV_Rig and report the difference
  ... -- --bake FILE.blend --action NAME --id CLIP [--once]     bake an action made on the controls into an AV_Rig action"""
import argparse, hashlib, json, math, os, sys
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
VERSION = "AV_Rig@1"
N_BODY = 13380
FINGERS = ("thumb", "index", "middle", "ring", "pinky")
FWD, UP, LAT = Vector((0, -1, 0)), Vector((0, 0, 1)), Vector((1, 0, 0))


def mpfb_fit(styled):
    """MPFB `default` rig fitted to the given full-mesh coordinates: joints, parents, per-vertex weights."""
    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.mpfb")
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    from bl_ext.user_default.mpfb.services.targetservice import TargetService
    h = HumanService.create_human(scale=0.1)
    TargetService.bake_targets(h)
    if len(h.data.vertices) != len(styled):
        raise SystemExit("rig: styled_full has %d vertices, MPFB base has %d" % (len(styled), len(h.data.vertices)))
    h.data.vertices.foreach_set("co", styled.astype(np.float32).ravel())
    h.data.update()
    h.location = (0, 0, 0)
    bpy.context.view_layer.update()
    src = HumanService.add_builtin_rig(h, "default")
    bpy.context.view_layer.update()
    joints = {b.name: (src.matrix_world @ b.head_local, src.matrix_world @ b.tail_local) for b in src.data.bones}
    parents = {b.name: (b.parent.name if b.parent else None) for b in src.data.bones}
    names = [g.name for g in h.vertex_groups]
    weights = np.zeros((len(styled), len(names)), np.float32)
    for v in h.data.vertices:
        for g in v.groups:
            weights[v.index, g.group] = g.weight
    for o in (src, h):
        bpy.data.objects.remove(o)
    return joints, parents, {n: i for i, n in enumerate(names)}, weights


def layout(joints, parents, eye):
    """name -> (parent, head, tail, [MPFB source bones]). The order of this dict is the frozen bone order."""
    def under(n, a):
        while n:
            if n == a:
                return True
            n = parents[n]
        return False
    h0 = lambda n: joints[n][0]
    t0 = lambda n: joints[n][1]
    B = {}

    def add(n, p, head, tail, src):
        B[n] = (p, Vector(head), Vector(tail), list(src))

    add("root", None, (0, 0, 0), (0, -0.15, 0), [])
    add("pelvis", "root", h0("spine05"), h0("spine04"), ["root", "spine05", "pelvis.L", "pelvis.R"])
    add("spine_01", "pelvis", h0("spine04"), h0("spine03"), ["spine04"])
    add("spine_02", "spine_01", h0("spine03"), h0("spine02"), ["spine03"])
    add("spine_03", "spine_02", h0("spine02"), h0("neck01"), ["spine02", "spine01", "breast.L", "breast.R"])
    add("neck_01", "spine_03", h0("neck01"), h0("neck02"), ["neck01"])
    add("neck_02", "neck_01", h0("neck02"), h0("head"), ["neck02", "neck03"])
    add("head", "neck_02", h0("head"), t0("head"), [])
    add("jaw", "head", h0("jaw"), t0("jaw"), [])                  # weightless: the jawOpen morph moves the mouth
    for s, S in (("l", ".L"), ("r", ".R")):
        x = 1 if s == "l" else -1
        e = Vector((x * abs(eye[0]), eye[1], eye[2]))
        add("eye_" + s, "head", e, e + Vector((0, -0.03, 0)), ["eye" + S])
        add("clavicle_" + s, "spine_03", h0("clavicle" + S), h0("upperarm01" + S), ["clavicle" + S, "shoulder01" + S])

        def limb(n, p, a, b, s1, s2, twist):
            # upper arm and thigh twist = proximal half (counter-turns); forearm twist = distal half (follows the hand)
            if n.startswith("lower"):
                add(n, p, a, b, [s1])
                add(twist, n, (a + b) / 2, b, [s2])
            else:
                add(n, p, a, b, [s2])
                add(twist, n, a, (a + b) / 2, [s1])

        limb("upperarm_" + s, "clavicle_" + s, h0("upperarm01" + S), h0("lowerarm01" + S),
             "upperarm01" + S, "upperarm02" + S, "upperarm_twist_01_" + s)
        limb("lowerarm_" + s, "upperarm_" + s, h0("lowerarm01" + S), h0("wrist" + S),
             "lowerarm01" + S, "lowerarm02" + S, "lowerarm_twist_01_" + s)
        add("hand_" + s, "lowerarm_" + s, h0("wrist" + S), h0("finger3-1" + S),
            ["wrist" + S] + ["metacarpal%d%s" % (i, S) for i in range(1, 5)])
        for i, f in enumerate(FINGERS, 1):
            p = "hand_" + s
            for k in (1, 2, 3):
                sn = "finger%d-%d%s" % (i, k, S)
                n = "%s_%02d_%s" % (f, k, s)
                add(n, p, h0(sn), t0(sn), [sn])
                p = n
        limb("thigh_" + s, "pelvis", h0("upperleg01" + S), h0("lowerleg01" + S),
             "upperleg01" + S, "upperleg02" + S, "thigh_twist_01_" + s)
        add("calf_" + s, "thigh_" + s, h0("lowerleg01" + S), h0("foot" + S), ["lowerleg01" + S, "lowerleg02" + S])
        add("foot_" + s, "calf_" + s, h0("foot" + S), h0("toe2-1" + S), ["foot" + S])
        toes = [n for n in parents if n.startswith("toe") and n.endswith(S)]
        add("ball_" + s, "foot_" + s, h0("toe2-1" + S), t0("toe2-1" + S) + Vector((0, -0.03, 0)), toes)
    used = {x for v in B.values() for x in v[3]}
    rest = [n for n in parents if n not in used]
    stray = [n for n in rest if not under(n, "head")]
    assert not stray, stray                          # everything left over is a face bone, jaw and tongue included
    B["head"][3].extend(rest)
    assert len(B) == 63, len(B)
    return B


def flex_axes(B):
    """World rest direction of local X for every bone: a positive turn about it flexes (or raises, or opens)."""
    d = {n: (v[2] - v[1]).normalized() for n, v in B.items()}
    X = {}

    def ortho(a, along):
        return (a - along * a.dot(along)).normalized()

    for n in B:
        s = n[-1] if n[-2:] in ("_l", "_r") else None
        side = 1 if s == "l" else -1
        base = n[:-2] if s else n
        if base in ("root", "pelvis", "spine_01", "spine_02", "spine_03", "neck_01", "neck_02", "head", "jaw", "eye", "calf"):
            a = LAT
        elif base in ("thigh", "thigh_twist_01", "foot", "ball", "upperarm", "upperarm_twist_01"):
            a = -LAT
        elif base == "clavicle":
            a = d[n].cross(UP)
        elif base in ("lowerarm", "lowerarm_twist_01"):
            a = d[n].cross(FWD)
        else:                                        # hand and fingers: bend towards the palm
            hand = "hand_" + s
            knuckles = B["index_01_" + s][1] - B["pinky_01_" + s][1]
            palm = (d[hand].cross(knuckles) * side).normalized()
            if base.startswith("thumb"):
                across = (B["pinky_01_" + s][1] - B["thumb_01_" + s][1]).normalized()
                palm = (palm + across).normalized()
            a = d[n].cross(palm)
        X[n] = ortho(a, d[n])
    return X


def build_armature(B):
    arm = bpy.data.armatures.new("AV_Rig")
    rig = bpy.data.objects.new("AV_Rig", arm)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    X = flex_axes(B)
    for n, (p, head, tail, _) in B.items():
        b = arm.edit_bones.new(n)
        b.head, b.tail = head, tail
        b.align_roll(X[n].cross((tail - head).normalized()))     # Z = X x Y
        b.use_deform = n != "root"
        if p:
            b.parent = arm.edit_bones[p]
    bpy.ops.object.mode_set(mode="OBJECT")
    for n, b in arm.bones.items():
        got = b.matrix_local.to_3x3().col[0]
        assert got.angle(X[n]) < math.radians(0.5), (n, math.degrees(got.angle(X[n])))
    return rig


def limit4(C):
    D = np.zeros_like(C)
    ix = np.argsort(-C, 1, kind="stable")[:, :4]
    np.put_along_axis(D, ix, np.take_along_axis(C, ix, 1), 1)
    D[D < 0.005] = 0
    D /= np.maximum(D.sum(1, keepdims=True), 1e-9)
    return D


def skin(o, C, order, rig):
    for m in list(o.modifiers):
        if m.type == "ARMATURE":
            o.modifiers.remove(m)
    o.vertex_groups.clear()
    o.parent = None
    for j, n in enumerate(order):
        ix = np.nonzero(C[:, j] > 0)[0]
        if len(ix):
            g = o.vertex_groups.new(name=n)
            for i in ix:
                g.add([int(i)], float(C[i, j]), "REPLACE")
    o.modifiers.new("Arm", "ARMATURE").object = rig
    o.parent = rig


def coords(o):
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3).astype(np.float64)


def nearest_weights(points, surface, C):
    from mathutils.kdtree import KDTree
    tree = KDTree(len(surface))
    for i, c in enumerate(surface):
        tree.insert(c, i)
    tree.balance()
    out = np.zeros((len(points), C.shape[1]), np.float32)
    for k, p in enumerate(points):
        for _, i, dist in tree.find_n(p, 4):
            out[k] += C[i] / (dist * dist + 1e-6)
    return limit4(out / np.maximum(out.sum(1, keepdims=True), 1e-9))


def collapse(weights, B, order, n):
    """{MPFB bone: per-vertex weight} folded onto the 63 bones through the layout table."""
    C = np.zeros((n, len(order)), np.float32)
    used = set()
    for j, bone in enumerate(order):
        for source in B[bone][3]:
            if source in weights:
                C[:, j] += weights[source]
                used.add(source)
    lost = sorted(k for k, w in weights.items() if k not in used and w.max() > 0.005)
    assert not lost, "weights on bones the layout table does not take: %s" % lost
    return C


def body_weights(o, B, order):
    """AV_Body: the weights the body module shipped in its vertex groups (corrected for the deep poses), collapsed."""
    names = {g.index: g.name for g in o.vertex_groups if not g.name.startswith("region_")}
    assert names, "AV_Body has no bone vertex groups"
    W = {n: np.zeros(len(o.data.vertices), np.float32) for n in names.values()}
    for v in o.data.vertices:
        for g in v.groups:
            if g.group in names:
                W[names[g.group]][v.index] = g.weight
    return limit4(collapse(W, B, order, len(o.data.vertices)))


def rigid(o, bone, order):
    C = np.zeros((len(o.data.vertices), len(order)), np.float32)
    C[:, order.index(bone)] = 1
    return C


NAPE_Z, NAPE_Y, NAPE_BLEND = 1.68, -0.02, 0.015


def hair_weights(o, body, C_body, order):
    """Cards and base under the back of the head move with the skin they lie on (head alone leaves it by up to 18 mm):
    below NAPE_Z and behind NAPE_Y (the fade lies in front of it) they take AV_Body's weights at the nearest surface point, faded into `head` over
    NAPE_BLEND so no crease shows."""
    from mathutils.bvhtree import BVHTree
    from mathutils.interpolate import poly_3d_calc
    bco = coords(body)
    faces = [list(p.vertices) for p in body.data.polygons]
    tree = BVHTree.FromPolygons(bco.tolist(), faces)
    co = coords(o)
    C = rigid(o, "head", order)
    t = np.clip((NAPE_Z - co[:, 2]) / NAPE_BLEND, 0, 1) * np.clip((co[:, 1] - NAPE_Y) / NAPE_BLEND + 1, 0, 1)
    t = t * t * (3 - 2 * t)
    for i in np.nonzero(t)[0]:
        q, _, f, _ = tree.find_nearest(Vector(co[i]))
        w = np.array(poly_3d_calc([Vector(bco[v]) for v in faces[f]], q))
        C[i] = (1 - t[i]) * C[i] + t[i] * (w @ C_body[faces[f]])
    return limit4(C)


def shoe_weights(o, side, B, order):
    """Foot and ball blended across a 40 mm band at the ball joint, so the toe can roll."""
    head, tail = B["foot_" + side][1], B["ball_" + side][1]
    fwd = Vector((tail.x - head.x, tail.y - head.y, 0)).normalized()
    s = (coords(o) - np.array(tail)) @ np.array(fwd)
    w = np.clip((s + 0.02) / 0.04, 0, 1)
    w = w * w * (3 - 2 * w)
    C = np.zeros((len(o.data.vertices), len(order)), np.float32)
    C[:, order.index("ball_" + side)] = w
    C[:, order.index("foot_" + side)] = 1 - w
    return limit4(C)


def skeleton_record(rig):
    bones = []
    for b in rig.data.bones:
        m = [[round(float(x), 5) + 0.0 for x in row] for row in b.matrix_local]
        bones.append({"name": b.name, "parent": b.parent.name if b.parent else None, "length": round(b.length, 5),
                      "matrix": m})
    digest = hashlib.sha256(json.dumps(bones, sort_keys=True).encode()).hexdigest()[:16]
    return bones, digest


def joint_order(bones):
    """Order of the joints in an exported GLB: depth first, children by name (the glTF exporter's)."""
    out = []

    def walk(parent):
        for name in sorted(b["name"] for b in bones if b["parent"] == parent):
            out.append(name)
            walk(name)

    walk(None)
    return out


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


# ---------------------------------------------------------------- correctives (hooks; the shape keys come from the body)
CORRECTIVES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../data/correctives.json")
RELEASE = "1.0"


def corrective_table():
    """{"cor_name": {"bone": AV bone, "axis": "X"|"Y"|"Z", "start": degrees, "full": degrees}}: weight 0 at start, 1 at
    full, linear between, from the bone's own rotation (swing-twist about its length). start > full for the other way."""
    if not os.path.exists(CORRECTIVES):
        return {}
    with open(CORRECTIVES) as f:
        return json.load(f)


def corrective_drivers(rig):
    """Drive every cor_* shape key on the meshes from the rig. Returns the keys driven; an unlisted one is an error."""
    table, done = corrective_table(), []
    for o in [o for o in bpy.data.objects if o.type == "MESH" and o.data.shape_keys]:
        for key in o.data.shape_keys.key_blocks:
            if not key.name.startswith("cor_"):
                continue
            assert key.name in table, "%s has no entry in %s" % (key.name, CORRECTIVES)
            c = table[key.name]
            key.driver_remove("value")
            d = key.driver_add("value").driver
            v = d.variables.new()
            v.name, v.type = "a", "TRANSFORMS"
            t = v.targets[0]
            t.id, t.bone_target, t.transform_space = rig, c["bone"], "LOCAL_SPACE"
            t.transform_type, t.rotation_mode = "ROT_" + c["axis"], "SWING_TWIST_Y"
            d.expression = "min(max((a * 57.29578 - %g) / %g, 0), 1)" % (c["start"], c["full"] - c["start"])
            done.append(key.name)
    return sorted(set(done))


def corrective_weights(rig, frames):
    """{key: [[frame, weight]]} of the current action, by the same rule as the drivers, for export. Empty without a
    table. Keys that stay at zero are left out."""
    table, out = corrective_table(), {}
    for f in range(frames + 1):
        bpy.context.scene.frame_set(f)
        for name, c in table.items():
            q = rig.pose.bones[c["bone"]].matrix_basis.to_quaternion()
            twist = 2 * math.atan2(q.y, q.w)
            if c["axis"] == "Y":                             # as the SWING_TWIST_Y driver reads it, in (-180, 180]
                a = (twist + math.pi) % (2 * math.pi) - math.pi
            else:
                swing = q @ Quaternion((math.cos(twist / 2), 0, -math.sin(twist / 2), 0))
                v = swing["WXYZ".index(c["axis"])] * (1 if swing.w >= 0 else -1)
                a = 2 * math.asin(max(-1.0, min(1.0, v)))
            w = min(max((math.degrees(a) - c["start"]) / (c["full"] - c["start"]), 0.0), 1.0)
            out.setdefault(name, []).append([f, round(w, 3)])
    return {k: v for k, v in out.items() if any(w for _, w in v)}


def build(body, maps, out, skeleton, freeze=False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import body_index                                        # the body's weights (mpfb_np, the body module's)
    bpy.ops.wm.open_mainfile(filepath=body)
    M = dict(np.load(maps))
    styled = M["styled_full"]
    # MPFB needs the open file: its objects are added beside ours and removed again
    joints, parents, _, _ = mpfb_fit(styled)
    eye = M["lid_c"]
    B = layout(joints, parents, eye)
    order = list(B)
    # the same weights on the whole cage, for what is skinned from the body surface (garments; AV_Body has no skin
    # under them)
    cage = body_index.top4(body_index.skin_weights(styled))
    C = collapse(cage, B, order, len(next(iter(cage.values()))))
    unweighted = int((C[:N_BODY].sum(1) < 0.5).sum())
    C = limit4(C)
    for o in list(bpy.data.objects):
        if o.type in ("LIGHT", "CAMERA", "ARMATURE") or o.name == "AV_Body_Cage":
            bpy.data.objects.remove(o)
    rig = build_armature(B)
    report = {"unweighted_body_vertices": unweighted}
    missing = sorted(i.name for i in bpy.data.images if i.source == "FILE" and i.users and not i.packed_file
                     and not os.path.exists(bpy.path.abspath(i.filepath)))
    if missing:                       # relative paths break when the body is copied somewhere else
        report["MISSING_TEXTURES"] = missing
    skin_obj = next(o for o in bpy.data.objects if o.type == "MESH" and o.name.split(".")[0] == "AV_Body")
    C_skin = body_weights(skin_obj, B, order)
    for o in [o for o in bpy.data.objects if o.type == "MESH"]:
        o.hide_set(False)
        o.hide_render = o.hide_viewport = False
        n = o.name.split(".")[0]                             # Blender's .001 suffix is not part of the name
        if n == "AV_Body":
            Cw, report["body_weights"] = C_skin, "AV_Body vertex groups"
        elif n.startswith("AV_Eye_"):
            Cw = rigid(o, "eye_" + n[-1].lower(), order)
        elif n in ("AV_Hair_Cards", "AV_Hair_Base"):
            Cw = hair_weights(o, skin_obj, C_skin, order)
        elif n.startswith(("AV_Hair", "AV_Brows", "AV_Lashes", "AV_Mole", "AV_Teeth", "AV_Tongue")):
            Cw = rigid(o, "head", order)
        elif n.startswith("AV_Headphones"):
            Cw = rigid(o, "spine_03", order)
        elif n.startswith("AV_Shoe"):
            Cw = shoe_weights(o, n[-1].lower(), B, order)
        else:
            Cw = nearest_weights(coords(o), styled[:N_BODY], C[:N_BODY])
        skin(o, Cw, order, rig)
    import correctives                                       # body.blend is frozen without the cor_* keys
    correctives.apply()
    driven = corrective_drivers(rig)
    bones, digest = skeleton_record(rig)
    rig["av_skeleton_hash"] = digest
    record = {"version": VERSION, "release": RELEASE if freeze else "0", "status": "frozen" if freeze else "provisional",
              "hash": digest,
              "axes": "metres, Z up, faces -Y; bone Y to child, +X turn flexes",
              "body": {"file": os.path.basename(body), "sha256": sha256(body), "maps_sha256": sha256(maps)},
              "joint_order": joint_order(bones), "bones": bones}
    os.makedirs(os.path.dirname(skeleton), exist_ok=True)
    with open(skeleton, "w") as f:
        json.dump(record, f, indent=1)
        f.write("\n")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True)
    infl = max(max((len(v.groups) for v in o.data.vertices), default=0) for o in bpy.data.objects if o.type == "MESH")
    report.update(bones=len(bones), max_influences=infl, hash=digest, correctives=driven)
    print("RIG", json.dumps(report))
    assert unweighted == 0 and infl <= 4
    return report


# ---------------------------------------------------------------- control rig (Rigify), animation only
def metarig_names():
    """AV bone -> metarig bone."""
    m = {"pelvis": "spine", "spine_01": "spine.001", "spine_02": "spine.002", "spine_03": "spine.003",
         "neck_01": "spine.004", "neck_02": "spine.005", "head": "spine.006"}
    for s, S in (("l", ".L"), ("r", ".R")):
        for a, b in (("clavicle", "shoulder"), ("upperarm", "upper_arm"), ("lowerarm", "forearm"), ("hand", "hand"),
                     ("thigh", "thigh"), ("calf", "shin"), ("foot", "foot"), ("ball", "toe")):
            m["%s_%s" % (a, s)] = b + S
        for f in FINGERS:
            for k in (1, 2, 3):
                m["%s_0%d_%s" % (f, k, s)] = "%s%s.0%d%s" % ("" if f == "thumb" else "f_", f, k, S)
    return m


def build_control(out):
    """Snap MPFB's Rigify metarig onto AV_Rig's joints and rolls, generate, and hook AV_Rig to it for viewing."""
    bpy.ops.wm.open_mainfile(filepath=out)
    for name in ("rigify", "bl_ext.user_default.mpfb"):
        bpy.ops.preferences.addon_enable(module=name)
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    from bl_ext.user_default.mpfb.services.targetservice import TargetService
    av = bpy.data.objects["AV_Rig"]
    h = HumanService.create_human(scale=0.1)
    TargetService.bake_targets(h)
    meta = HumanService.add_builtin_rig(h, "rigify.human_toes")
    meta.parent = None
    meta.matrix_world = Matrix.Identity(4)
    bpy.data.objects.remove(h)
    bpy.context.view_layer.objects.active = meta
    bpy.ops.object.mode_set(mode="EDIT")
    E = meta.data.edit_bones
    face = E.get("face")
    drop = ([face] + list(face.children_recursive)) if face else []
    drop += [b for b in E if b.name.startswith(("toe1", "toe2", "toe3", "toe4", "toe5", "DEF-", "breast", "MCH-breast"))]
    for b in set(drop):
        E.remove(b)
    B = av.data.bones
    following = {"pelvis": "spine_01", "spine_01": "spine_02", "spine_02": "spine_03", "spine_03": "neck_01",
                 "neck_01": "neck_02", "neck_02": "head"}
    for s in "lr":
        following.update({a + "_" + s: b + "_" + s for a, b in (
            ("clavicle", "upperarm"), ("upperarm", "lowerarm"), ("lowerarm", "hand"), ("thigh", "calf"),
            ("calf", "foot"), ("foot", "ball"))})
    for S in (".L", ".R"):                                    # clavicles hang from the chest, as in AV_Rig
        E["shoulder" + S].use_connect = False
        E["shoulder" + S].parent = E["spine.003"]
    names = metarig_names()
    for n in [b.name for b in B if b.name in names]:          # AV order is parent before child
        e = E[names[n]]
        e.head = B[n].head_local
        e.tail = B[following[n]].head_local if n in following else B[n].tail_local
        e.align_roll(B[n].matrix_local.to_3x3().col[2])
    for s, S in (("l", ".L"), ("r", ".R")):
        for k, f in enumerate(FINGERS[1:], 1):
            e = E.get("palm.0%d%s" % (k, S))
            if e:
                e.head = B["hand_" + s].head_local.lerp(B[f + "_01_" + s].head_local, 0.2)
                e.tail = B[f + "_01_" + s].head_local
        heel = E.get("heel.02" + S)
        shoe = next((o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("AV_Shoe")
                     and o.name.split(".")[0].endswith("_" + s.upper())), None)
        if heel and shoe:
            co = coords(shoe)
            y = co[:, 1].max()
            heel.head = (co[:, 0].min(), y, 0)
            heel.tail = (co[:, 0].max(), y, 0)
    bpy.ops.object.mode_set(mode="OBJECT")
    for p in meta.pose.bones:
        if p.rigify_type == "limbs.super_limb":
            p.rigify_parameters.rotation_axis = "x"
        if p.rigify_type == "limbs.super_finger":
            p.rigify_parameters.primary_rotation_axis = "X"
    for o in bpy.context.view_layer.objects:
        o.select_set(o == meta)
    bpy.ops.pose.rigify_generate()
    ctrl = next(o for o in bpy.data.objects if o.type == "ARMATURE" and o not in (meta, av))
    ctrl.name = "AV_Control"
    for p in ctrl.pose.bones:
        if "IK_Stretch" in p:
            p["IK_Stretch"] = 0.0
        p.ik_stretch = 0.0                # Rigify leaves 0.1 on the IK chain, which shortens the bones when bent
    meta.hide_set(True)
    meta.hide_render = True
    worst = 0.0
    for n, m in names.items():
        o = ctrl.data.bones["ORG-" + m]
        worst = max(worst, (o.head_local - B[n].head_local).length * 1000)
        for kind, on in (("COPY_ROTATION", True), ("COPY_LOCATION", n == "pelvis")):
            rest = o.matrix_local.to_quaternion().rotation_difference(B[n].matrix_local.to_quaternion()).angle
            if on and math.degrees(min(rest, 2 * math.pi - rest)) < 0.1:
                c = av.pose.bones[n].constraints.new(kind)
                c.name, c.target, c.subtarget = "AV_control", ctrl, "ORG-" + m
    return ctrl, av, round(worst, 4)


def bake(ctrl, av, clip_id, start, end, loop=True):
    """Sample the control rig's ORG chain and write AV_Rig keys (twist bones by the same rule as retarget.py)."""
    import retarget as R
    rig = R.Rig(av)
    names = metarig_names()
    for p in av.pose.bones:
        for c in [c for c in p.constraints if c.name == "AV_control"]:
            p.constraints.remove(c)
    frames, shifts = [], []
    for f in range(start, end if loop else end + 1):
        bpy.context.scene.frame_set(f)
        G, basis, head = {}, {}, {}
        for n, m in names.items():
            o = ctrl.pose.bones["ORG-" + m]
            G[n] = (o.matrix.to_3x3() @ o.bone.matrix_local.to_3x3().inverted()).normalized() @ rig.T[n]
            head[n] = o.head.copy()
        basis.update(R.twist_bones(rig, G, basis))
        frames.append((R.solve_frame(rig, G, basis)[1], head["pelvis"]))
        # Rigify's spine stretches a little between its controls: keep that as small bone translations
        shift = {}
        for n in names:
            p = rig.parent[n]
            if n != "pelvis" and p in names:
                rigid = G[p] @ rig.T[p].inverted() @ (rig.H[n] - rig.H[p])
                shift[n] = (G[p] @ rig.rel[n]).inverted() @ (head[n] - head[p] - rigid)
        shifts.append(shift)
    act = R.write_action(rig, clip_id, frames, loop)
    for n in shifts[0]:
        values = [s_[n] for s_ in shifts]
        if max(v.length for v in values) < 5e-5:
            continue
        for i in range(3):
            fc = act.fcurve_ensure_for_datablock(av, 'pose.bones["%s"].location' % n, index=i, group_name=n)
            for f, v in enumerate(values + values[:1] if loop else values):
                fc.keyframe_points.insert(f, v[i]).interpolation = "LINEAR"
    return act


def test_action(ctrl):
    """Keys on the controls only: torso, chest, FK arms, fingers, leg IK with foot roll."""
    act = bpy.data.actions.new("control_test")
    ctrl.animation_data_create()
    ctrl.animation_data.action = act
    P = ctrl.pose.bones
    for side in ("L", "R"):
        for limb in ("upper_arm_parent.", "thigh_parent."):
            P[limb + side]["IK_FK"] = 1.0 if limb.startswith("upper") else 0.0
    moves = [("torso", "location", (0.03, 0.0, -0.08)), ("chest", "rotation", (0.15, 0.2, 0.1)),
             ("head", "rotation", (-0.1, 0.25, 0.0)), ("upper_arm_fk.L", "rotation", (0.4, 0.1, 0.3)),
             ("forearm_fk.L", "rotation", (0.9, 0.0, 0.0)), ("hand_fk.L", "rotation", (0.2, 0.3, 0.1)),
             ("f_index.01_master.L", "rotation", (0.5, 0.0, 0.0)), ("foot_ik.L", "location", (0.0, -0.12, 0.08)),
             ("foot_heel_ik.R", "rotation", (-0.5, 0.0, 0.0))]
    missing = [n for n, _, _ in moves if n not in P]
    assert not missing, missing
    for n, kind, value in moves:
        p = P[n]
        if kind == "rotation":
            p.rotation_mode = "XYZ"
        path = "location" if kind == "location" else "rotation_euler"
        for f, k in ((0, 0.0), (10, 1.0), (20, 0.0)):
            setattr(p, path, tuple(v * k for v in value))
            p.keyframe_insert(path, frame=f)


def control(out):
    ctrl, av, snap = build_control(out)
    test_action(ctrl)
    target = os.path.join(os.path.dirname(out), "control.blend")
    import retarget as R
    render = bpy.context.scene.render
    render.fps, render.fps_base = R.FPS, 1                 # --bake keys one scene frame per clip frame
    bpy.ops.wm.save_as_mainfile(filepath=target, compress=True, copy=True)
    names = metarig_names()
    truth = []
    for f in range(20):
        bpy.context.scene.frame_set(f)
        truth.append({n: ((ctrl.matrix_world @ ctrl.pose.bones["ORG-" + m].matrix).copy()) for n, m in names.items()})
    bake(ctrl, av, "control_test_baked", 0, 20)
    mm = deg = 0.0
    per = {}
    for f in range(20):
        bpy.context.scene.frame_set(f)
        for n, m in names.items():
            got, want = av.pose.bones[n].matrix, truth[f][n]
            off = (got.translation - want.translation).length * 1000
            per[n] = max(per.get(n, 0), round(off, 2))
            mm = max(mm, off)
            d_got = got.to_3x3() @ av.data.bones[n].matrix_local.to_3x3().inverted()
            d_want = want.to_3x3().normalized() @ ctrl.data.bones["ORG-" + m].matrix_local.to_3x3().inverted()
            a = d_got.to_quaternion().rotation_difference(d_want.to_quaternion()).angle
            deg = max(deg, math.degrees(min(a, 2 * math.pi - a)))
    moved = max((truth[10][n].translation - truth[0][n].translation).length for n in names)
    ok = mm <= 0.1 and deg <= 0.1 and moved > 0.05
    print("CONTROL", json.dumps({"controls_file": target, "bones": len(ctrl.data.bones), "joint_snap_mm": snap,
                                 "bake_error_mm": round(mm, 4), "bake_error_deg": round(deg, 4),
                                 "test_moved_mm": round(moved * 1000, 1), "pass": ok,
                                 "worst_bones": sorted(per.items(), key=lambda k: -k[1])[:6]}))
    if not ok:
        raise SystemExit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--body")
    ap.add_argument("--control", action="store_true")
    ap.add_argument("--bake")
    ap.add_argument("--action")
    ap.add_argument("--id")
    ap.add_argument("--once", action="store_true", help="with --bake: a one-shot clip, not a loop")
    ap.add_argument("--maps")
    ap.add_argument("--out", default=os.path.join(ROOT, "avatar/work/motion/build/rig.blend"))
    ap.add_argument("--skeleton", default=os.path.join(ROOT, "avatar/data/skeleton.json"))
    ap.add_argument("--freeze", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if a.bake:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.bake))
        import retarget as R
        render = bpy.context.scene.render
        if render.fps != R.FPS or render.fps_base != 1:      # one key per scene frame: another rate changes the speed
            raise SystemExit("--bake: the scene runs at %g fps (fps %s, base %g); it must be %d fps with base 1. "
                             "Changing only the scene rate changes the speed: retime the keys too."
                             % (render.fps / render.fps_base, render.fps, render.fps_base, R.FPS))
        ctrl, av = bpy.data.objects["AV_Control"], bpy.data.objects["AV_Rig"]
        src = bpy.data.actions[a.action]
        ctrl.animation_data.action = src
        start, end = (round(v) for v in src.frame_range)
        bake(ctrl, av, a.id, start, end, not a.once)          # a loop is authored with key `end` = key `start`
        manifest = {"id": a.id, "version": 1, "skeleton": VERSION, "skeleton_hash": av["av_skeleton_hash"],
                    "fps": bpy.context.scene.render.fps, "frames": end - start, "loop": not a.once, "root_motion": False,
                    "speed_mps": 0.0, "tags": [], "contacts": [], "secondary": "none", "props": [], "checks": {},
                    "source": {"name": "hand keyed on the control rig: " + a.action, "url": None,
                               "licence": "project", "attribution": None}}
        av.animation_data.action = bpy.data.actions[a.id]
        R.save_clip(av, manifest, os.path.join(ROOT, "avatar/motion", a.id))
        print("BAKED", a.id)
        return
    if a.control and not a.body:
        control(os.path.abspath(a.out))
        return
    if not a.body:
        ap.error("--body is required to build the rig")
    body = os.path.abspath(a.body)
    maps = os.path.abspath(a.maps or os.path.join(os.path.dirname(body), "body_maps.npz"))
    build(body, maps, os.path.abspath(a.out), os.path.abspath(a.skeleton), a.freeze)


if __name__ == "__main__":
    main()
