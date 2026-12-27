"""Assembles the avatar from the finished modules. Nothing is modelled here.

  avatar/scripts/blender.sh --python avatar/scripts/build.py -- [--outfit default|tshirt] [--out FILE]
                                                              [--no-transfer] [--body body.blend]

Writes avatar/work/assembly/avatar.blend: the frozen body 2.1.0 with face, on AV_Rig 1.0, hair, one outfit, the
`cor_*` correctives (on the body; on the garments their own keys, or the body's transferred unless --no-transfer), hidden skin for that outfit (a Mask
modifier, so no vertex of AV_Body is deleted or renumbered), studio lights, cameras and the clips as actions.
The garments' own pose keys (sit, stride, ...) are kept at 0: nothing drives them yet.

Needs the outputs of body.py (work/body), hair.py (work/hair), shoes.py and headphones.py (work/props); those
files are only read. Textures are linked by relative path."""
import argparse, hashlib, json, math, os, shutil, sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import body_index
import face
import rig as R
import studio
from wardrobe import Fit, WARDROBE
from wardrobe_glb import folded, seat_matrix

AV = HERE.parent
WORK = AV / "work"
SKELETON_HASH = "93918b2c02a76d19"
# name: (azimuth in degrees from the front towards the character's left, height of the target, ortho scale, size)
VIEWS = {"front": (0, 0.925, 1.96, (480, 1024)), "34": (35, 0.925, 1.96, (480, 1024)),
         "profile": (90, 0.925, 1.96, (480, 1024)), "back": (180, 0.925, 1.96, (480, 1024)),
         "bust_front": (0, 1.60, 0.60, (900, 900)), "bust_34": (35, 1.60, 0.60, (900, 900))}
HIDDEN = "av_hidden_skin"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def coords(o):
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3).astype(np.float64)


def weights(o, order):
    """The groups of an object already skinned to AV_Rig, as a (vertices, bones) matrix."""
    column = {g.index: order.index(g.name) for g in o.vertex_groups if g.name in order}
    C = np.zeros((len(o.data.vertices), len(order)), np.float32)
    for v in o.data.vertices:
        for g in v.groups:
            if g.group in column:
                C[v.index, column[g.group]] = g.weight
    return C


def collection(name, objects=()):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    for o in objects:
        for old in list(o.users_collection):
            old.objects.unlink(o)
        c.objects.link(o)
    return c


def append(path, names, group):
    """Append objects by name; every one must exist and keep its name."""
    with bpy.data.libraries.load(str(path)) as (src, dst):
        missing = sorted(set(names) - set(src.objects))
        assert not missing, "%s has no %s" % (path, missing)
        dst.objects = list(names)
    assert [o.name for o in dst.objects] == list(names), "renamed on append: %s" % [o.name for o in dst.objects]
    collection(group, dst.objects)
    return list(dst.objects)


def check_body(body, maps):
    """The body file, its maps and the frozen skeleton must be the released ones."""
    contract = json.loads((AV / "data" / "body_contract.json").read_text())
    skeleton = json.loads((AV / "data" / "skeleton.json").read_text())
    assert skeleton["hash"] == SKELETON_HASH, "data/skeleton.json is %s, not rig 1.0" % skeleton["hash"]
    assert contract["body_version"] == "2.1.0", contract["body_version"]
    assert sha(body) == skeleton["body"]["sha256"], "body.blend is not the file the rig was frozen on"
    assert sha(maps) == skeleton["body"]["maps_sha256"], "body_maps.npz is not the one the rig was frozen on"
    bpy.ops.wm.open_mainfile(filepath=str(body))
    joined = body_index.digest(np.round(coords(bpy.data.objects["AV_Body"]) * 1e4).astype(np.int32))
    assert joined == contract["hash_joined"], "AV_Body hash_joined %s != %s" % (joined, contract["hash_joined"])
    return contract, skeleton


def library():
    """(clips to load, clips left out, {clip: failed checks}). A clip is loaded when it is made for this skeleton and
    motion_check.py has written results into its manifest; loaded does not mean the checks passed."""
    ready, skipped, failed = [], [], {}
    for path in sorted((AV / "motion").glob("*/manifest.json")):
        m = json.loads(path.read_text())
        ok = m.get("skeleton_hash") == SKELETON_HASH and m.get("checks") and (path.parent / "clip.blend").exists()
        (ready if ok else skipped).append(path.parent.name)
        bad = [k for k, v in (m.get("checks") or {}).items() if isinstance(v, dict) and v.get("pass") is False]
        if ok and bad:
            failed[path.parent.name] = bad
    assert "idle_relaxed" in ready, "no idle_relaxed clip"
    return ready, skipped, failed


def regions():
    """{region_* group: vertex ids} of the open body file: rig.skin() clears every group, the contract keeps these."""
    o = bpy.data.objects["AV_Body"]
    names = {g.index: g.name for g in o.vertex_groups if g.name.startswith("region_")}
    out = {n: [] for n in names.values()}
    for v in o.data.vertices:
        for g in v.groups:
            if g.group in names and g.weight > 0.5:
                out[names[g.group]].append(v.index)
    assert out, "AV_Body has no region_* groups"
    return out


def hidden_skin(body, maps, items):
    """Hide the skin each worn item covers (its hidden.npz, on the 13 380 skin vertices). A face goes only when one
    item hides all of it, as the wardrobe's own tests do."""
    M = np.load(maps)
    n_sub = int(M["op_count"])
    n = len(body.data.vertices)
    assert len(M["sub_keep"]) == n, "sub_keep does not match AV_Body"
    faces = [list(p.vertices) for p in body.data.polygons]
    face_hidden = np.zeros(len(faces), bool)
    for gid in items:
        path = WARDROBE / gid / "hidden.npz"
        if not path.exists():
            continue
        mask = np.load(path)["hidden"].astype(float)
        sub = np.bincount(M["op_rows"], M["op_vals"] * mask[M["op_cols"]], minlength=n_sub)[M["sub_keep"]] > 0.999
        face_hidden |= np.array([sub[f].all() for f in faces])
    shown = np.zeros(n, bool)                     # a vertex goes only when all its faces do
    for f, h in zip(faces, face_hidden):
        if not h:
            shown[f] = True
    group = body.vertex_groups.new(name=HIDDEN)
    group.add(np.nonzero(~shown)[0].tolist(), 1.0, "REPLACE")
    mod = body.modifiers.new("AV_hidden_skin", "MASK")
    mod.vertex_group, mod.invert_vertex_group = HIDDEN, True
    body.modifiers.move(len(body.modifiers) - 1, 0)
    return int((~shown).sum())


def build(a):
    body_file = Path(a.body).resolve()
    maps = body_file.parent / "body_maps.npz"
    out = Path(a.out).resolve()
    contract, skeleton = check_body(body_file, maps)
    before = sha(body_file)
    kept = regions()                              # check_body left body.blend open
    tmp = out.parent / ("tmp_" + out.stem)

    # AV_Body and face on AV_Rig, correctives and their drivers: rig.py's own build, with scratch outputs
    report = R.build(str(body_file), str(maps), str(tmp / "rig.blend"), str(tmp / "skeleton.json"))
    assert report["hash"] == SKELETON_HASH, "rig.py now builds skeleton %s" % report["hash"]
    assert "MISSING_TEXTURES" not in report, report

    rig = bpy.data.objects["AV_Rig"]
    body = bpy.data.objects["AV_Body"]
    face.pose(face.EXPRESSIONS["calm"])           # the resting face; clips move bones only, so it stays under them
    face.skin_maps()
    for o in [o for o in bpy.data.objects if "Placeholder" in o.name or o.name == "AV_Body_Cage"]:
        bpy.data.objects.remove(o)
    cage = bpy.data.meshes.get("AV_Body_Full")
    if cage:
        cage.use_fake_user = False
    bpy.data.orphans_purge(do_recursive=True)
    for name, ids in kept.items():
        body.vertex_groups.new(name=name).add(ids, 1.0, "REPLACE")
    collection("AV_Rig", [rig])
    collection("AV_Body", [body])
    collection("AV_Face", [o for o in bpy.data.objects if o.type == "MESH" and o != body])

    styled = np.load(maps)["styled_full"].astype(float)
    joints, parents, _, _ = R.mpfb_fit(styled)
    B = R.layout(joints, parents, np.load(maps)["lid_c"])
    order = list(B)
    assert set(order) == {b.name for b in rig.data.bones}

    # hair: locks follow the head, cards and base take the nape's skin weights (rig.py)
    C_body = weights(body, order)
    for o in append(WORK / "hair" / "hair.blend", ["AV_Hair_Base", "AV_Hair_Cards", "AV_Hair_Locks"], "AV_Hair"):
        C = R.rigid(o, "head", order) if o.name == "AV_Hair_Locks" else R.hair_weights(o, body, C_body, order)
        o.matrix_world = Matrix.Identity(4)
        R.skin(o, C, order, rig)

    # outfit
    outfit = json.loads((WARDROBE / "outfits" / (a.outfit + ".json")).read_text())
    fit = Fit(styled)
    garments, stale = [], []
    for item in outfit["items"]:
        gid = item["id"]
        manifest = json.loads((WARDROBE / gid / "manifest.json").read_text())
        if gid == "headphones":
            o, = append(WORK / "props" / "headphones.blend", ["AV_Headphones"], "AV_Outfit")
            o.data.transform(seat_matrix(styled, item["fit"]))
            o.matrix_world = Matrix.Identity(4)
            R.skin(o, R.rigid(o, "spine_03", order), order, rig)
        elif gid == "sneakers":
            for o in append(WORK / "props" / "shoes.blend", ["AV_Shoe_L", "AV_Shoe_R"], "AV_Outfit"):
                side = 1 if o.name.endswith("L") else -1
                o.data.transform(Matrix.Translation((side * fit.ankle_shift[0], fit.ankle_shift[1], 0)))
                o.matrix_world = Matrix.Identity(4)
                R.skin(o, R.shoe_weights(o, o.name[-1].lower(), B, order), order, rig)
        else:
            o, = append(WARDROBE / gid / (gid + ".blend"), [manifest["object"]], "AV_Outfit")
            R.skin(o, folded(o, B, order), order, rig)
            for slot in o.material_slots:     # the maps as the wardrobe folder has them
                for node in slot.material.node_tree.nodes:
                    if node.type == "TEX_IMAGE":
                        node.image.filepath = str(WARDROBE / gid / "textures" / Path(node.image.filepath).name)
                        node.image.reload()
            garments.append(o)
            if manifest["body"]["built_on"] != hashlib.sha256(styled.astype(np.float32).tobytes()).hexdigest():
                stale.append(gid)

    # a garment that ships its own cor_* keys (smoothing and remainder inside) keeps them; the others take the body's
    moved = {}
    for o in garments:
        if o.data.shape_keys and any(k.name.startswith("cor_") for k in o.data.shape_keys.key_blocks):
            moved[o.name] = "own keys"
        elif not a.no_transfer:
            import correctives
            moved[o.name] = correctives.transfer(o)
    R.corrective_drivers(rig)
    n_hidden = hidden_skin(body, maps, [i["id"] for i in outfit["items"]])

    # clips: the actions only, by name
    clips, skipped, failed = library()
    for clip in clips:
        with bpy.data.libraries.load(str(AV / "motion" / clip / "clip.blend")) as (src, dst):
            assert clip in src.actions, clip
            dst.actions = [clip]
        assert dst.actions[0].name == clip
        dst.actions[0].use_fake_user = True
    scene = bpy.context.scene
    scene.render.fps = json.loads((AV / "motion" / "idle_relaxed" / "manifest.json").read_text())["fps"]
    rig.animation_data_create()
    rig.animation_data.action = bpy.data.actions["idle_relaxed"]
    rig.animation_data.action_slot = bpy.data.actions["idle_relaxed"].slots[0]
    scene.frame_start, scene.frame_end = 0, 239
    scene.frame_set(0)

    # studio and cameras
    studio.setup(scene)
    cameras = {}
    for name, (az, z, scale, size) in VIEWS.items():
        cam = bpy.data.cameras.new("AV_Cam_" + name)
        cam.type, cam.ortho_scale = "ORTHO", scale
        cam.clip_start, cam.clip_end = 1.0, 3.5          # tight: a wide range draws dark lines between hair cards
        o = bpy.data.objects.new(cam.name, cam)
        t = math.radians(az)
        d = Vector((math.sin(t), -math.cos(t), 0))
        o.location = Vector((0, 0, z)) + d * 2.2
        o.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
        cameras[name] = o
        collection("AV_Studio", [o])
    scene.camera = cameras["front"]
    scene.render.resolution_x, scene.render.resolution_y = VIEWS["front"][3]
    studio.aim(scene.camera)
    collection("AV_Studio", [o for o in scene.objects if o.type == "LIGHT"])

    # every module ships its own copy of the exporter's occlusion group: keep one
    for g in [g for g in bpy.data.node_groups if g.name.startswith("glTF Material Output.")]:
        g.user_remap(bpy.data.node_groups["glTF Material Output"])
        bpy.data.node_groups.remove(g)

    for m in [m for m in bpy.data.materials if not m.users]:
        bpy.data.materials.remove(m)
    bpy.data.orphans_purge(do_recursive=True)
    for o in bpy.data.objects:
        if o.data and o.type in ("MESH", "ARMATURE", "CAMERA", "LIGHT") and o.data.users == 1:
            o.data.name = o.name
    scene["av_outfit"] = a.outfit
    scene["av_build"] = json.dumps(dict(body=contract["body_version"], rig=report["hash"], rig_py=sha(HERE / "rig.py")[:16],
                                        garment_correctives=not a.no_transfer))
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
    bpy.ops.file.make_paths_relative()
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
    shutil.rmtree(tmp)
    assert sha(body_file) == before, "body.blend changed"
    facts = verify(out, clips)
    facts.update(outfit=a.outfit, body_sha256=before[:16], rig_py_sha256=sha(HERE / "rig.py")[:16],
                 hidden_body_vertices=n_hidden, transfer_mm=moved, built_on_differs=stale, clips=clips, clips_skipped=skipped, clips_failed_checks=failed,
                 clip_sha256={c: sha(AV / "motion" / c / "clip.blend")[:16] for c in clips})
    (out.parent / (out.stem + ".json")).write_text(json.dumps(facts, indent=1) + "\n")
    print("BUILD", json.dumps(facts))


def verify(out, clips):
    """Reopen the saved file and assert what the assembly promises."""
    bpy.ops.wm.open_mainfile(filepath=str(out))
    bad_names, images = [], []
    for kind in ("objects", "meshes", "materials", "images", "actions", "armatures", "lights", "cameras", "collections",
                 "node_groups", "worlds"):
        for d in getattr(bpy.data, kind):
            if len(d.name) > 4 and d.name[-4] == "." and d.name[-3:].isdigit() or "Placeholder" in d.name:
                bad_names.append(kind + "/" + d.name)
    assert not bad_names, bad_names
    for i in bpy.data.images:
        if i.source != "FILE" or not i.users:
            continue
        path = Path(bpy.path.abspath(i.filepath)).resolve()
        assert i.filepath.startswith("//") and not i.packed_file and path.exists(), "image " + i.filepath
        assert AV in path.parents and "avatar-refs" not in str(path), "image outside avatar/: " + str(path)
        images.append(i.name)
    assert not bpy.data.libraries, [l.filepath for l in bpy.data.libraries]
    assert b"avatar-refs" not in Path(out).read_bytes()
    assert sorted(a.name for a in bpy.data.actions) == clips, [a.name for a in bpy.data.actions]
    rig = bpy.data.objects["AV_Rig"]
    assert rig["av_skeleton_hash"] == SKELETON_HASH
    keys = [k for o in bpy.data.objects if o.type == "MESH" and o.data.shape_keys for k in [o.data.shape_keys]]
    invalid = [(k.name, f.data_path) for k in keys if k.animation_data for f in k.animation_data.drivers
               if not f.driver.is_valid]
    assert not invalid, invalid
    # the clips move the bones and the drivers answer
    before = rig.pose.bones["lowerarm_r"].matrix.copy()
    rig.animation_data.action = bpy.data.actions["wave_right"]
    rig.animation_data.action_slot = bpy.data.actions["wave_right"].slots[0]
    bpy.context.scene.frame_set(28)
    assert (rig.pose.bones["lowerarm_r"].matrix.translation - before.translation).length > 0.05, "clip did not move"
    body = bpy.data.objects["AV_Body"].evaluated_get(bpy.context.evaluated_depsgraph_get())
    value = body.data.shape_keys.key_blocks["cor_elbow_r"].value
    assert value > 0.3, "cor_elbow_r did not follow the elbow: %.3f" % value
    return dict(file_mb=round(Path(out).stat().st_size / 2**20, 2), images=len(images),
                actions=len(bpy.data.actions), cor_elbow_r_at_wave_28=round(value, 2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outfit", default="default")
    ap.add_argument("--body", default=str(WORK / "body" / "body.blend"))
    ap.add_argument("--out", default=str(WORK / "assembly" / "avatar.blend"))
    ap.add_argument("--no-transfer", action="store_true", help="do not transfer the body's cor_* keys to garments that lack their own")
    build(ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []))


if __name__ == "__main__":
    main()
