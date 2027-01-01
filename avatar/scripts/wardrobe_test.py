"""Cloth against skin on AV_Rig with the corrective keys driven: rest, six poses and every clip in avatar/motion.

  avatar/scripts/blender.sh --python avatar/scripts/wardrobe_test.py

One command: it rigs the body (rig.py, private skeleton file), loads the saved garments and poses them as the GLB
would (rest + keys at the drivers' weights, then linear skinning on the 63 bones). Two faults are counted, in pixels
from 8 cameras: skin outside the cloth that lies just beneath it (hidden skin removed), and lower-layer cloth through
the upper one. Exit code 1 when any frame has either.

  --wardrobe DIR     assets to test (default avatar/wardrobe)
  --outfit a,b       default: default,tshirt        --lod 0|1|2   test the meshes of that GLB level
  --step N           every Nth frame of each clip (default 5; the last frame always)
  --only a,b         only these frames by name (rest, sit, idle_relaxed:40 ...)
  --render a,b       colour pictures of these frames, front and 3/4, instead of testing
  --keys saved|none|transfer    saved keys (default), no garment keys, or keys sampled from the body now
  --out DIR          default avatar/work/clothes/posetest
  --write            record the results in each manifest (checks.poses)"""
import argparse, hashlib, json, math, os, sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import correctives as COR
import retarget as R
import rig as RIG
import studio
import wardrobe as WR
from wardrobe_glb import append, folded

ROOT = HERE.parent
BODY = ROOT / "work" / "body" / "body.blend"
MAPS = ROOT / "work" / "body" / "body_maps.npz"
MOTION = ROOT / "motion"
ITEMS_WITH_CLOTH = ("jeans_blue", "tank_black", "tshirt_grey", "zz_sweater_test")


def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wardrobe", default=str(ROOT / "wardrobe"))
    ap.add_argument("--outfit", default="default,tshirt")
    ap.add_argument("--lod", default="0")
    ap.add_argument("--step", type=int, default=5)
    ap.add_argument("--only")
    ap.add_argument("--render")
    ap.add_argument("--keys", default="saved", choices=("saved", "none", "transfer"))
    ap.add_argument("--out", default=str(ROOT / "work" / "clothes" / "posetest"))
    ap.add_argument("--write", action="store_true")
    return ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])


# ---------------------------------------------------------------- the rigged body
def open_rig(out):
    """AV_Rig on the frozen body, rebuilt each run so that rig.py's current weights are the ones tested."""
    RIG.build(str(BODY), str(MAPS), str(out / "rig.blend"), str(out / "skeleton.json"))
    frozen = json.loads((ROOT / "data" / "skeleton.json").read_text())["hash"]
    av = bpy.data.objects["AV_Rig"]
    assert av["av_skeleton_hash"] == frozen, "rig is not the frozen skeleton"
    L = COR.lab()
    for o in list(bpy.data.objects):
        if o != L.av:
            bpy.data.objects.remove(o)
    return L


def pose_tables(L, full):
    """The six test poses (written for the MPFB rig) as AV_Rig local rotations."""
    mp = WR.Rig(full)
    src = {"pelvis": "spine05", "spine_01": "spine04", "spine_02": "spine03", "spine_03": "spine01",
           "neck_01": "neck01", "neck_02": "neck03", "head": "head"}
    for s, S in (("l", ".L"), ("r", ".R")):
        for a, b in (("clavicle", "shoulder01"), ("upperarm", "upperarm01"), ("lowerarm", "lowerarm01"),
                     ("hand", "wrist"), ("thigh", "upperleg01"), ("calf", "lowerleg01"), ("foot", "foot")):
            src["%s_%s" % (a, s)] = b + S
        for i, f in enumerate(RIG.FINGERS, 1):
            for k in (1, 2, 3):
                src["%s_0%d_%s" % (f, k, s)] = "finger%d-%d%s" % (i, k, S)
    rg = R.Rig(L.av)
    out = {}
    for name, pose in WR.POSES.items():
        G = mp.matrices(pose)
        want = {n: Matrix(G[mp.bones.index(b)][:3, :3].tolist()) @ rg.T[n] for n, b in src.items()}
        _, basis = R.solve_frame(rg, want, {})
        basis.update(R.twist_bones(rg, want, basis))
        out[name] = {n: m.to_quaternion() for n, m in basis.items()}
    mp.remove()
    return out


def set_pose(av, q):
    if av.animation_data:
        av.animation_data.action = None
    for p in av.pose.bones:
        p.rotation_mode = "QUATERNION"
        p.rotation_quaternion = q.get(p.name, (1, 0, 0, 0))
        p.location, p.scale = (0, 0, 0), (1, 1, 1)
    bpy.context.view_layer.update()


def clips(step, snapshot):
    """[(clip, frames, sha256)] of everything in avatar/motion, copied to `snapshot` as it is now: the clips are
    still being improved, and may be rewritten or removed while the test runs."""
    out = []
    for path in sorted(MOTION.glob("*/clip.blend")):
        man = json.loads((path.parent / "manifest.json").read_text())
        data = path.read_bytes()
        (snapshot / (path.parent.name + ".blend")).write_bytes(data)
        last = man["frames"] if man["loop"] else man["frames"] + 1
        frames = sorted(set(range(0, last, step)) | {last - 1})
        out.append((path.parent.name, frames, hashlib.sha256(data).hexdigest()[:12]))
    return out


def play(av, clip, snapshot):
    set_pose(av, {})
    with bpy.data.libraries.load(str(snapshot / (clip + ".blend"))) as (a, b):
        b.actions = [clip]
    act = b.actions[0]
    av.animation_data_create()
    av.animation_data.action = act
    if act.slots:
        av.animation_data.action_slot = act.slots[0]


def bone_matrices(av, order):
    out = np.zeros((len(order), 3, 4))
    for i, n in enumerate(order):
        p = av.pose.bones[n]
        out[i] = np.array(p.matrix @ p.bone.matrix_local.inverted())[:3]
    return out


# ---------------------------------------------------------------- what is worn
def coords(data):
    co = np.empty(len(data) * 3, np.float32)
    data.foreach_get("co", co)
    return co.reshape(-1, 3).astype(float)


def load_item(L, A, gid, fit):
    """The saved garment at rest: coordinates, faces, weights on the 63 bones, cor_* deltas, masks."""
    folder = Path(A.wardrobe).resolve() / gid
    man = json.loads((folder / "manifest.json").read_text())
    if A.lod == "0":
        o = append(folder / (gid + ".blend"))[0]
        W = folded(o, L.layout, L.ORDER)
    else:                                                     # the meshes that ship at that level
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(folder / ("%s_lod%s.glb" % (gid, A.lod))))
        new = set(bpy.data.objects) - before
        o = next(x for x in new if x.type == "MESH" and x.vertex_groups)
        o.parent = None
        o.modifiers.clear()
        o.data.transform(o.matrix_world, shape_keys=True)
        o.matrix_world = Matrix.Identity(4)
        me = bmesh.new()                                      # glTF splits vertices at UV seams: weld them back,
        me.from_mesh(o.data)                                  # or every seam reads as an open rim
        bmesh.ops.remove_doubles(me, verts=me.verts, dist=1e-5)
        me.to_mesh(o.data)
        me.free()
        W = np.zeros((len(o.data.vertices), len(L.ORDER)))
        for v in o.data.vertices:
            for g in v.groups:
                W[v.index, L.ORDER.index(o.vertex_groups[g.group].name)] = g.weight
        for x in new - {o}:
            bpy.data.objects.remove(x)
    blocks = o.data.shape_keys.key_blocks if o.data.shape_keys else None
    co = coords(blocks[0].data if blocks else o.data.vertices)
    keys = {k.name: coords(k.data) - co for k in blocks[1:] if k.name.startswith("cor_")} if blocks else {}
    if A.keys != "saved":
        keys = {}
    if A.keys == "transfer":
        if blocks:
            o.shape_key_clear()
        COR.transfer(o)
        if o.data.shape_keys:
            keys = {k.name: coords(k.data) - co for k in o.data.shape_keys.key_blocks[1:]}
    for slot in o.material_slots:
        for n in slot.material.node_tree.nodes if slot.material and slot.material.use_nodes else []:
            if n.type == "TEX_IMAGE" and n.image and not n.image.packed_file:
                n.image.filepath = str(folder / "textures" / Path(n.image.filepath).name)
    faces = [list(p.vertices) for p in o.data.polygons]
    spec = WR.load_spec(gid) if (WR.WARDROBE / gid / "garment.py").exists() else None
    if o.data.shape_keys:
        o.shape_key_clear()
    o.data.vertices.foreach_set("co", co.astype(np.float32).ravel())
    hidden = np.load(folder / "hidden.npz")["hidden"]
    return dict(id=gid, o=o, co=co, faces=faces, W=W, keys=keys, layer=man["layer"], spec=spec, hidden=hidden,
                base=man.get("base") if A.lod == "0" else None)


def load_shoes(L, fit):
    out = []
    for o in append(ROOT / "work" / "props" / "shoes.blend", ["AV_Shoe_L", "AV_Shoe_R"]):
        side = 1 if o.name.split(".")[0].endswith("L") else -1
        o.data.transform(Matrix.Translation((side * fit.ankle_shift[0], fit.ankle_shift[1], 0)))
        o.matrix_world = Matrix.Identity(4)
        out.append(dict(o=o, co=coords(o.data.vertices), W=RIG.shoe_weights(o, o.name.split(".")[0][-1].lower(), L.layout, L.ORDER)))
    return out


def as_mesh(item):
    m = WR.Mesh()
    m.co, m.faces = [p for p in item["co"]], item["faces"]
    return m


# ---------------------------------------------------------------- one outfit
class Outfit:
    def __init__(self, L, A, name, fit):
        self.L, self.name = L, name
        ids = [i["id"] for i in json.loads((Path(A.wardrobe).resolve() / "outfits" / (name + ".json")).read_text())["items"]]
        self.items = sorted((load_item(L, A, g, fit) for g in ids if g in ITEMS_WITH_CLOTH), key=lambda g: g["layer"])
        self.shoes = load_shoes(L, fit) if "sneakers" in ids else []
        n, sub = L.count, L.sub
        normals = WR.vnormals(sub, L.sfaces)
        arm = L.W[:, [i for i, b in enumerate(L.ORDER) if b.split("_")[0] in
                      ("upperarm", "lowerarm", "hand") + RIG.FINGERS]].sum(1)
        feet = (L.B.apply_op(L.op, n, (L.full[:L.N_BODY, 2] < 0.045).astype(float)) > 0.999) if self.shoes else np.zeros(n, bool)
        covered, masks = np.zeros(n, bool), [feet]
        for g in self.items:
            spec = g["spec"]
            candidates = np.where(~feet & ((arm < 0.5) | bool(getattr(spec, "SLEEVES", False))))[0]
            covered |= WR.covered_mask(sub, normals, as_mesh(g), g["base"], candidates, 0.0025)
            masks.append(L.B.apply_op(L.op, n, g["hidden"].astype(float)) > 0.999)
        self.covered, self.hidden = covered & ~feet, np.logical_or.reduce(masks)
        fmat = np.array([1 if all(self.covered[v] for v in f) else 0 for f in L.sfaces])
        # a face goes only when one item hides all of it, exactly as the split body parts do
        self.shown = np.array([not any(all(m[v] for v in f) for m in masks) for f in L.sfaces])
        self.faces = [tuple(f) for f, s in zip(L.sfaces, self.shown) if s]
        self.face_ids = np.where(self.shown)[0]
        red, grey = flat("CL_red", (1, 0, 0)), flat("CL_grey", (0.35, 0.35, 0.35))
        mag, dark = flat("CL_mag", (1, 0, 1)), flat("CL_dark", (0.02, 0.02, 0.02))
        self.body_o = mesh_object("CL_body_" + name, sub, self.faces, [grey, red], fmat[self.shown])
        for i, g in enumerate(self.items):
            under = np.zeros(len(g["co"]), bool)
            for up in self.items[i + 1:]:
                tree = BVHTree.FromPolygons([Vector(p) for p in up["co"]], up["faces"])
                under |= WR.covered_by(g["co"], WR.vnormals(g["co"], g["faces"]), tree, as_mesh(up))
            g["under"] = under
            fm = [int(i + 1 < len(self.items))] * len(g["faces"])     # any of the lower layer may come through
            g["px"] = mesh_object("CL_px_%s_%s" % (name, g["id"]), g["co"], g["faces"], [dark, mag], fm)
        for s in self.shoes:
            s["px"] = mesh_object("CL_px_%s_%s" % (name, s["o"].name), s["co"], [list(p.vertices) for p in s["o"].data.polygons],
                                  [dark])
        self.objects = [self.body_o] + [g["px"] for g in self.items] + [s["px"] for s in self.shoes]

    def pose(self, T, w, body_keys):
        """Posed coordinates of skin and cloth: keys at weights `w`, then linear skinning with matrices `T`."""
        L = self.L
        skin = lambda W, co: np.einsum("vij,vj->vi", (M := np.einsum("vb,bij->vij", W, T))[:, :, :3], co) + M[:, :, 3]
        add = lambda keys, n: sum((w[k] * d for k, d in keys.items() if w.get(k, 0) > 0), np.zeros((n, 3)))
        self.bco = skin(L.W, L.sub + add(body_keys, L.count))
        set_co(self.body_o, self.bco)
        for g in self.items:
            g["posed"] = skin(g["W"], g["co"] + add(g["keys"], len(g["co"])))
            set_co(g["px"], g["posed"])
        for s in self.shoes:
            set_co(s["px"], skin(s["W"], s["co"]))

    def count(self, found):
        """Pixels of the two faults from 8 cameras; `found` collects where they are."""
        bco, L = self.bco, self.L
        bn = WR.vnormals(bco, L.sfaces)
        trees = [BVHTree.FromPolygons([Vector(p) for p in g["posed"]], g["faces"]) for g in self.items]
        lower = [(t, i) for i, t in enumerate(trees[:-1])]
        rims = []
        for g in self.items:
            edge = sorted(as_mesh(g).neighbours()[1])
            kd = KDTree(len(edge))
            for k, v in enumerate(edge):
                kd.insert(Vector(g["posed"][v]), k)
            kd.balance()
            rims.append(kd)
        skin_tree = BVHTree.FromPolygons([Vector(p) for p in bco], self.faces)

        def is_poke(origin, direction):
            p, _, f, _ = skin_tree.ray_cast(origin, direction, 8)
            if p is None:
                return False
            out = sum((Vector(bn[v]) for v in self.faces[f]), Vector()).normalized()
            if any(t.ray_cast(p - out * 0.0005, out, 0.08)[0] is not None for t in trees):
                return False                                    # cloth outside it: seen through an opening
            if not any(t.ray_cast(p, -out, 0.03)[0] is not None for t in trees):
                return False
            found["poke"].update(self.faces[f])
            return True

        def is_through(origin, direction):
            for tree, i in lower:
                p, n, f, _ = tree.ray_cast(origin, direction, 8)
                if p is None:
                    continue
                if n.dot(direction) > 0:
                    n = -n
                above = trees[i + 1:]
                if any(t.ray_cast(p - n * 0.0005, n, 0.08)[0] is not None for t in above):
                    continue
                # lying over the upper cloth, and not by one of its openings, where it may well show
                hits = [(t.ray_cast(p, -n, 0.03)[0], rim) for t, rim in zip(above, rims[i + 1:])]
                if any(h is not None and rim.find(h)[2] > 0.012 for h, rim in hits):
                    found["through"].setdefault(self.items[i]["id"], set()).update(self.items[i]["faces"][f])
                    return True
            return False

        lo, hi = bco.min(0), bco.max(0)
        px = WR.pixel_count(8, tuple((lo + hi) / 2), float(max(hi - lo)) * 1.25, is_poke, is_through)
        return dict(poke=px[0], through=px[1], opening=px[2], past_edge=px[3])


def flat(name, rgb):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*rgb, 1)
    return m


def mesh_object(name, co, faces, mats, face_mat=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in co], [], [tuple(f) for f in faces])
    for m in mats:
        me.materials.append(m)
    if face_mat is not None:
        me.polygons.foreach_set("material_index", np.asarray(face_mat, np.int32))
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def set_co(o, co):
    o.data.vertices.foreach_set("co", np.asarray(co, np.float32).ravel())
    o.data.update()


# ---------------------------------------------------------------- pictures
def pictures(outfit, name, folder):
    """The posed outfit with its own materials, front and 3/4, arms and all."""
    skin = WR.material("CL_skinview", "C98E6E", 0.6)
    made = [mesh_object("PV_body", outfit.bco, outfit.faces, [skin])]
    for g in outfit.items:
        o = g["o"].copy()
        o.data = g["o"].data.copy()
        o.name = "PV_" + g["id"]
        bpy.context.scene.collection.objects.link(o)
        set_co(o, g["posed"])
        made.append(o)
    shoe = WR.material("CL_shoeview", "1A1A1C", 0.5)
    for s in outfit.shoes:
        made.append(mesh_object("PV_" + s["o"].name, coords(s["px"].data.vertices),
                                [list(p.vertices) for p in s["o"].data.polygons], [shoe]))
    for o in bpy.context.scene.objects:
        o.hide_render = o.type == "MESH" and o not in made
    studio.setup(bpy.context.scene, samples=16)
    lo, hi = outfit.bco.min(0), outfit.bco.max(0)
    centre, size = tuple((lo + hi) / 2), float(max(hi - lo)) * 1.08
    for view, to in (("front", (0, -1, 0.05)), ("34", (0.62, -0.78, 0.1)), ("side", (1, 0, 0.03)), ("back", (-0.25, 1, 0.1))):
        WR.shoot(folder / ("%s_%s_%s.png" % (outfit.name, name.replace(":", "_"), view)), centre, to, size, (600, 800))
    for o in made:
        bpy.data.objects.remove(o)


def main():
    A = parse()
    out = Path(A.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    L = open_rig(out)
    full = np.load(MAPS)["styled_full"].astype(float)
    L.full = full
    fit = WR.Fit(full)
    poses = dict(rest={}, **pose_tables(L, full))
    spine = 2 * math.degrees(math.acos(min(1.0, abs(Quaternion(poses["twist"]["spine_02"]).w))))
    assert spine > 3, "the twist pose does not turn the spine"
    want = (A.only or A.render or "").split(",") if (A.only or A.render) else None
    frames = [(p, None, None) for p in poses]
    hashes = {}
    (out / "clips").mkdir(exist_ok=True)
    for clip, fs, digest in clips(A.step, out / "clips"):
        hashes[clip] = digest
        extra = [int(n.split(":")[1]) for n in (want or []) if n.startswith(clip + ":")]
        frames += [("%s:%d" % (clip, f), clip, f) for f in sorted(set(fs) | set(extra))]
    if want:
        frames = [f for f in frames if f[0] in want]
    outfits = [Outfit(L, A, n, fit) for n in A.outfit.split(",")]
    co_, _, D = COR.surface()
    at = {tuple(np.round(p, 5)): i for i, p in enumerate(co_.astype(np.float32))}
    src = np.array([at.get(tuple(np.round(p.astype(np.float32), 5)), -1) for p in L.sub])
    body_keys = {n: np.where((src >= 0)[:, None], d[src], 0) for n, d in D.items()}
    table = COR.table()
    results = {o.name: {} for o in outfits}
    where = {o.name: {"poke": np.zeros(L.count, int), "through": {}} for o in outfits}
    playing = None
    for name, clip, f in frames:
        if clip is None:
            playing = None
            set_pose(L.av, poses[name])
        else:
            if clip != playing:
                play(L.av, clip, out / "clips")
                playing = clip
            bpy.context.scene.frame_set(f)
        T, w = bone_matrices(L.av, L.ORDER), COR.weights(L.av, table)
        for o in outfits:
            for x in outfits:
                for ob in x.objects:
                    ob.hide_render = x is not o
            o.pose(T, w, body_keys)
            if A.render:
                pictures(o, name, out)
                continue
            found = {"poke": set(), "through": {}}
            r = o.count(found)
            results[o.name][name] = r
            where[o.name]["poke"][list(found["poke"])] += 1
            for gid, ids in found["through"].items():
                where[o.name]["through"].setdefault(gid, {}).setdefault(name, sorted(int(i) for i in ids))
            print("POSE %-8s %-26s poke %5d through %5d" % (o.name, name, r["poke"], r["through"]), flush=True)
    if A.render:
        return
    bad = 0
    for o in outfits:
        res = results[o.name]
        worst = {k: max(res, key=lambda n: res[n][k]) for k in ("poke", "through")}
        fails = [n for n in res if res[n]["poke"] or res[n]["through"]]
        bad += len(fails)
        print("TEST %s lod%s: %d frames, %d with faults; worst poke %d (%s), worst through %d (%s)" % (
            o.name, A.lod, len(res), len(fails), res[worst["poke"]]["poke"], worst["poke"],
            res[worst["through"]]["through"], worst["through"]))
    tag = "lod%s_%s" % (A.lod, A.keys)
    (out / ("report_%s.json" % tag)).write_text(json.dumps(dict(clips=hashes, step=A.step, results=results), indent=1))
    np.savez_compressed(out / ("where_%s.npz" % tag), **{o.name: where[o.name]["poke"] for o in outfits})
    (out / ("through_%s.json" % tag)).write_text(json.dumps({o.name: where[o.name]["through"] for o in outfits}))
    if A.write:
        for o in outfits:
            for g in o.items:
                path = Path(A.wardrobe).resolve() / g["id"] / "manifest.json"
                man = json.loads(path.read_text())
                man["correctives"] = sorted(g["keys"])
                checks = man.setdefault("checks", {})
                old = checks.get("poses") if checks.get("rig") == "AV_Rig" else {}
                checks["rig"], checks["clips"] = "AV_Rig", hashes
                checks["poses"] = {**old, o.name: {n: results[o.name][n] for n in results[o.name]}}
                path.write_text(json.dumps(man, indent=1) + "\n")
    if bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
