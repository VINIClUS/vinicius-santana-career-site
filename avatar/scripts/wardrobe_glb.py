"""The wardrobe as GLB: one file per item on AV_Rig, LOD1 and LOD2, one colour variant.

  avatar/scripts/blender.sh --python avatar/scripts/wardrobe_glb.py -- --rig RIG.blend [--outfit default]

RIG.blend is rig.py's rigged copy of the body the wardrobe was built on; it must carry the frozen skeleton.
Writes wardrobe/<id>/<id>.glb (with the corrective morphs), <id>_lod1.glb, <id>_lod2.glb, and records them in the
manifest. Weights are the ones saved with each garment (the body's own, through the .mhclo, plus the named
corrections), folded onto the 63 bones by rig.py's table."""
import argparse, json, math, os, sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import correctives
import rig as R
from wardrobe import Fit, LANDMARKS, WARDROBE

ROOT = HERE.parent
NECK = LANDMARKS["neck_front"][0]
LODS = {"1": 0.5, "2": 0.2}
VARIANTS = {"tank_black": ("white", "D9D6CF"), "tshirt_grey": ("navy", "2B3550"), "jeans_blue": ("black", "232427")}


def append(path, names=None):
    with bpy.data.libraries.load(str(path)) as (src, dst):
        dst.objects = [n for n in src.objects if names is None or n in names]
    for o in dst.objects:
        bpy.context.scene.collection.objects.link(o)
    return dst.objects


def folded(o, B, order):
    """The object's vertex groups (MPFB bone names) as a 63-column weight matrix, four influences."""
    names = {g.index: g.name for g in o.vertex_groups}
    W = {n: np.zeros(len(o.data.vertices), np.float32) for n in names.values()}
    for v in o.data.vertices:
        for g in v.groups:
            W[names[g.group]][v.index] = g.weight
    C = R.collapse(W, B, order, len(o.data.vertices))
    assert (C.sum(1) > 0.99).all(), o.name + ": vertices without weight"
    return R.limit4(C)


def export(objects, rig, path, morphs):
    bpy.ops.object.select_all(action="DESELECT")
    for o in [rig] + objects:
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True, export_yup=True,
                              export_animations=False, export_def_bones=False, export_extras=True,
                              export_morph=morphs, export_morph_normal=False, export_morph_tangent=False,
                              export_image_format="WEBP", export_image_quality=90)
    for o in objects:
        o.data.calc_loop_triangles()
    return sum(len(o.data.loop_triangles) for o in objects)


def reduced(o, ratio):
    """A decimated copy (Blender's Decimate keeps the vertex groups and UVs) with the smooth normals of the full mesh
    (Data Transfer) and its corrective keys, sampled at the nearest point of the full mesh."""
    c = o.copy()
    c.data = o.data.copy()
    c.name = o.name + "_lod"
    bpy.context.scene.collection.objects.link(c)
    blocks = c.data.shape_keys.key_blocks if c.data.shape_keys else None
    keys = {}
    if blocks:
        base = np.array([v.co for v in blocks[0].data])
        keys = {k.name: np.array([v.co for v in k.data]) - base for k in blocks[1:]}
        c.shape_key_clear()
        c.data.vertices.foreach_set("co", base.astype(np.float32).ravel())
    else:
        base = np.array([v.co for v in o.data.vertices])
    for m in list(c.modifiers):
        c.modifiers.remove(m)
    bpy.context.view_layer.objects.active = c
    c.modifiers.new("lod", "DECIMATE").ratio = ratio
    bpy.ops.object.modifier_apply(modifier="lod")
    move = c.modifiers.new("normals", "DATA_TRANSFER")
    move.object, move.use_loop_data, move.data_types_loops = o, True, {"CUSTOM_NORMAL"}
    move.loop_mapping = "NEAREST_POLYNOR"                       # a turned hem has two sides: match by facing
    o.parent, parent = None, o.parent
    bpy.ops.object.modifier_apply(modifier="normals")
    o.parent = parent
    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    c.modifiers.new("Arm", "ARMATURE").object = c.parent
    if keys:
        faces = [list(p.vertices) for p in o.data.polygons]
        tree = BVHTree.FromPolygons([Vector(p) for p in base], faces)
        ids, weights = [], []
        for v in c.data.vertices:
            q, _, f, _ = tree.find_nearest(v.co)
            ids.append(faces[f])
            weights.append(np.array(poly_3d_calc([Vector(base[i]) for i in faces[f]], q)))
        correctives.add_keys(c, {n: np.array([w @ d[f] for f, w in zip(ids, weights)]) for n, d in keys.items()})
    return c


def shrink(objects, ratio):
    """Smaller texture maps for a level of detail (in memory only: the files stay)."""
    for img in {n.image for o in objects for s in o.material_slots if s.material and s.material.use_nodes
                for n in s.material.node_tree.nodes if n.type == "TEX_IMAGE"}:
        w, h = img.size
        img.scale(max(int(w * ratio), 4), max(int(h * ratio), 4))
        img.pack()


def variant(folder, manifest):
    """A second colour map: the same cloth detail carried onto another base colour."""
    name, hex_ = VARIANTS[manifest["id"]]
    mat, maps = next(iter(manifest["materials"].items()))
    src = bpy.data.images.load(str(folder / maps["color"]), check_existing=False)
    w, h = src.size
    px = np.array(src.pixels[:], np.float32).reshape(h, w, 4)
    rgb = px[..., :3]
    base = np.median(rgb.reshape(-1, 3), axis=0)
    new = np.array([int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4)], np.float32)
    lum = lambda c: c @ np.array((0.2126, 0.7152, 0.0722), np.float32)
    detail = (lum(rgb) - lum(base))[..., None]
    px[..., :3] = np.clip(new + detail * (0.6 + lum(new)), 0, 1)
    out = bpy.data.images.new(name, w, h, alpha=True)
    out.pixels.foreach_set(px.ravel())
    rel = maps["color"].replace("_color.png", "_color_%s.png" % name)
    out.filepath_raw, out.file_format = str(folder / rel), "PNG"
    out.save()
    manifest["variants"] = {"default": {}, name: {mat: {"color": rel}}}


def seats(objects, rig, folder, co, baked, default):
    """One more GLB for every other outfit that seats the headphones its own way."""
    files = {default: "headphones.glb"}
    for path in sorted((WARDROBE / "outfits").glob("*.json")):
        at = next((i.get("fit") for i in json.loads(path.read_text())["items"] if i["id"] == "headphones"), None)
        if path.stem == default or not at:
            continue
        for o in objects:
            o.data.transform(seat_matrix(co, at) @ baked.inverted())
        files[path.stem] = "headphones_%s.glb" % path.stem
        export(objects, rig, folder / files[path.stem], False)
        for o in objects:
            o.data.transform(baked @ seat_matrix(co, at).inverted())
    return files


def seat_matrix(co, at):
    return Matrix.Translation(Vector(co[NECK]) + Vector(at["offset_from_neck_m"])) @ Matrix.Rotation(
        math.radians(at["rotation_x_deg"]), 4, "X")


def main():
    global WARDROBE
    ap = argparse.ArgumentParser()
    ap.add_argument("--wardrobe", default=str(WARDROBE))
    ap.add_argument("--rig", required=True)
    ap.add_argument("--outfit", default="default")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    WARDROBE = Path(a.wardrobe).resolve()
    bpy.ops.wm.open_mainfile(filepath=str(Path(a.rig).resolve()))
    rig = bpy.data.objects["AV_Rig"]
    frozen = json.loads((ROOT / "data" / "skeleton.json").read_text())
    assert rig["av_skeleton_hash"] == frozen["hash"], "rig %s is not the frozen %s" % (rig["av_skeleton_hash"],
                                                                                     frozen["hash"])
    body = bpy.data.objects["AV_Body"]
    maps = dict(np.load(Path(a.rig).resolve().parent / "body_maps.npz"))
    co = maps["styled_full"].astype(float)
    joints, parents, _, _ = R.mpfb_fit(co)
    B = R.layout(joints, parents, maps["lid_c"])
    order = list(B)
    fit = Fit(co)
    for o in list(bpy.data.objects):
        if o != rig:
            bpy.data.objects.remove(o)
    bpy.data.orphans_purge(do_recursive=True)

    worn = {i["id"]: i for i in json.loads((WARDROBE / "outfits" / (a.outfit + ".json")).read_text())["items"]}
    report = {}
    for folder in sorted(WARDROBE.iterdir()):
        path = folder / "manifest.json"
        if not path.exists():
            continue
        manifest = json.loads(path.read_text())
        gid = manifest["id"]
        if gid == "headphones":
            objects = append(ROOT / "work" / "props" / "headphones.blend", ["AV_Headphones"])
            at = (worn.get(gid) or {}).get("fit")
            move = seat_matrix(co, at)
        elif gid == "sneakers":
            objects = append(ROOT / "work" / "props" / "shoes.blend", ["AV_Shoe_L", "AV_Shoe_R"])
        else:
            objects = append(folder / (gid + ".blend"))
            for o in objects:
                for slot in o.material_slots:
                    for n in slot.material.node_tree.nodes:
                        if n.type == "TEX_IMAGE":
                            n.image.filepath = str(folder / "textures" / Path(n.image.filepath).name)
                            n.image.reload()
                            assert n.image.size[0] > 0, "missing texture " + n.image.filepath
        for o in objects:
            if gid == "headphones":
                o.data.transform(move)
                o.matrix_world = Matrix.Identity(4)
                C = R.rigid(o, "spine_03", order)
            elif gid == "sneakers":
                side = 1 if o.name.endswith("L") else -1
                o.data.transform(Matrix.Translation((side * fit.ankle_shift[0], fit.ankle_shift[1], 0)))
                o.matrix_world = Matrix.Identity(4)
                C = R.shoe_weights(o, o.name[-1].lower(), B, order)
            else:
                C = folded(o, B, order)
            R.skin(o, C, order, rig)
        lods = {"0": export(objects, rig, folder / (gid + ".glb"), True)}
        if gid == "headphones":                                # the seat differs from outfit to outfit
            manifest["outfit_glb"] = seats(objects, rig, folder, co, move, a.outfit)
        for level, ratio in LODS.items():
            shrink(objects, 0.5)
            small = [reduced(o, ratio) for o in objects]
            lods[level] = export(small, rig, folder / ("%s_lod%s.glb" % (gid, level)), True)
            for o in small:
                bpy.data.objects.remove(o)
        if gid in VARIANTS:
            variant(folder, manifest)
        manifest["lods"] = lods
        manifest["glb"] = {"0": gid + ".glb", "1": gid + "_lod1.glb", "2": gid + "_lod2.glb"}
        manifest["skeleton"] = frozen["hash"]
        path.write_text(json.dumps(manifest, indent=1) + "\n")
        report[gid] = dict(tris=lods, mb=round((folder / (gid + ".glb")).stat().st_size / 2**20, 2),
                           morphs=[k.name for o in objects if o.data.shape_keys for k in o.data.shape_keys.key_blocks[1:]])
        for o in objects:
            bpy.data.objects.remove(o)
        bpy.data.orphans_purge(do_recursive=True)
    print("GLB", json.dumps(report))


if __name__ == "__main__":
    main()
