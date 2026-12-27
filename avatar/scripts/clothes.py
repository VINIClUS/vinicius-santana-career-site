"""Dresses the avatar with an outfit from avatar/wardrobe, tests it in six poses and renders previews.

  avatar/scripts/blender.sh --python avatar/scripts/clothes.py -- [--body FILE] [--maps FILE] [--refit]
      [--outfit ID] [--only a,b] [--with-lower FILE.mhclo] [--out DIR] [--stage geo|full] [--tag NAME]
      [--views a,b|none] [--mode color|clay|sil|wire] [--no-render] [--no-pose] [--no-save]
  ... -- --validate                      check manifests and licences
  ... -- --make-test-body DIR            write a body 5% taller and 10% wider (body.blend + body_maps.npz)

Default: generate each garment from its garment.py on this body, bake, bind (.mhclo), skin, mask, correct, test,
and save the assets. --refit: fit the saved garments to another body instead. The body file is only read."""
import argparse, datetime, hashlib, json, os, re, shutil, sys
from pathlib import Path
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wardrobe import *

PROPS = dict(head_seat=(0.0, -0.030, 1.537))
AUTHOR = "avatar project"                                  # written into our own .mhclo files and manifests
BLIND = 0.0025                                              # pixel and ray tests ignore skin this close to an opening
NECK = 815                                                  # base-mesh vertex the headphones follow
SLOTS = ("upper_inner", "upper_outer", "lower", "feet", "neck", "head")
WORK = ROOT / "work" / "clothes"


def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", default=str(WORK / "body_snapshot.blend"))
    ap.add_argument("--maps")
    ap.add_argument("--out")
    ap.add_argument("--outfit", default="default")
    ap.add_argument("--only")
    ap.add_argument("--with-lower")
    ap.add_argument("--make-test-body")
    ap.add_argument("--tag")
    ap.add_argument("--views")
    ap.add_argument("--mode", default="color")
    ap.add_argument("--stage", default="full")
    ap.add_argument("--assets")                              # wardrobe folder that --refit reads, default the repo's
    for flag in ("--refit", "--validate", "--no-render", "--no-pose", "--no-save", "--no-correctives", "--id-images"):
        ap.add_argument(flag, action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    a.body = Path(a.body).resolve()
    a.out = Path(a.out).resolve() if a.out else WORK / "refit" if a.refit else WORK
    a.own = a.out != WORK                                     # trial runs keep their assets under --out
    a.maps = Path(a.maps).resolve() if a.maps else a.body.parent / "body_maps.npz"
    return a


# ---------------------------------------------------------------- manifests
def validate():
    """Every manifest and outfit in the wardrobe; then proof that bad licences are refused."""
    errors, seen = [], {}
    need = ("schema", "id", "slot", "layer", "materials", "lods", "budget", "source", "checks", "hides")
    for d in sorted(WARDROBE.iterdir()):
        if not (d / "manifest.json").exists():
            continue
        m = json.loads((d / "manifest.json").read_text())
        seen[m["id"]] = m
        errors += ["%s: missing %s" % (d.name, k) for k in need if k not in m]
        if m.get("slot") not in SLOTS:
            errors.append("%s: unknown slot %r" % (d.name, m.get("slot")))
        if m.get("budget") and m.get("lods", {}).get("0", 0) > m["budget"]:
            errors.append(d.name + ": over budget")
        files = [m.get(k) for k in ("blend", "hides_file") if m.get(k)] + [
            v for mat in m.get("materials", {}).values() for v in mat.values()]
        if m.get("body", {}).get("refit"):
            files.append(m["body"]["refit"])
        errors += ["%s: missing file %s" % (d.name, f) for f in files if not (d / f).exists()]
        lic = check_licence(asset_files(d))
        if lic:
            errors.append("%s: licence: %s" % (d.name, lic))
        if not allowed_licence(m.get("source", {}).get("licence", ""), d):
            errors.append(d.name + ": manifest licence empty or not allowed")
    for f in sorted((WARDROBE / "outfits").glob("*.json")):
        used = {}
        for item in json.loads(f.read_text())["items"]:
            m = seen.get(item["id"])
            if m is None:
                errors.append("%s: unknown item %s" % (f.stem, item["id"]))
            elif m["slot"] in used:
                errors.append("%s: two items in slot %s" % (f.stem, m["slot"]))
            else:
                used[m["slot"]] = item["id"]
    print("VALIDATE items", sorted(seen), "errors", errors)
    rejected = {}
    for f in sorted((WORK / "audit" / "dl").rglob("*.mhclo")):
        if any(k in f.stem for k in ("tube_top_funky", "cortu_cargo", "cortu_jeans_shorts")):
            rejected[f.stem] = check_licence(asset_files(f.parent))
    probe = WORK / "licence_probe"
    probe.mkdir(exist_ok=True)
    (probe / "x.mhclo").write_text("# license: \nname x\n")
    rejected["empty licence"] = check_licence(asset_files(probe))
    (probe / "x.mhclo").write_text("# license: %s\nname x\n" % OWN_LICENCE)
    rejected["own licence without a manifest"] = check_licence(asset_files(probe))
    for label, source in (("own licence on a library garment", dict(kind="library", url="", credit="")),
                          ("own licence with a source url", dict(kind="own", url="https://example.org", credit=""))):
        (probe / "manifest.json").write_text(json.dumps({"source": source}))
        rejected[label] = check_licence(asset_files(probe))
    shutil.rmtree(probe)
    print("VALIDATE must-reject", json.dumps(rejected))
    assert not errors, "invalid wardrobe"
    assert all(rejected.values()), "a bad licence passed"


def make_test_body(src, maps, out):
    scale = np.array((1.10, 1.10, 1.05))
    bpy.ops.wm.open_mainfile(filepath=str(src))
    for me in bpy.data.meshes:
        co = np.array([v.co for v in me.vertices]) * scale
        me.vertices.foreach_set("co", co.astype(np.float32).ravel())
    out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "body.blend"), compress=True)
    data = dict(np.load(maps))
    data["styled_full"] = data["styled_full"] * scale
    np.savez(out / "body_maps.npz", **data)
    print("test body written to", out)


def source_of(spec):
    """Where a garment comes from; garment.py names a SOURCE when it uses third-party data."""
    return getattr(spec, "SOURCE", None) or dict(kind="own", author=AUTHOR, url="", licence=OWN_LICENCE, credit="",
                                                note=OWN_NOTE)


def cached_bind(o, full, gid, path, source):
    key = hashlib.sha256(full.astype(np.float32).tobytes()
                         + np.array([v.co for v in o.data.vertices], np.float32).tobytes()).hexdigest()[:16]
    cache = WORK / "cache" / ("%s_%s.mhclo" % (gid, key))
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        bind(o, full, cache, gid)
    head = "# author: %s" % source["author"]
    lic = "# license: %s" % source["licence"] + "".join("\n# %s: %s" % (k, source[k]) for k in ("url", "note") if source.get(k))
    text = re.sub(r"(?m)^# author:.*$", lambda _: head, cache.read_text())
    path.write_text(re.sub(r"(?m)^# licen[cs]e:.*$", lambda _: lic, text))


def set_co(o, co):
    o.data.vertices.foreach_set("co", np.asarray(co, np.float32).ravel())
    o.data.update()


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


# ---------------------------------------------------------------- tests
def run_tests(A, C, G_list, subset, render=False):
    """Six poses for the garments in `subset`. Returns {pose: numbers}."""
    body, rig = C["body"], C["rig"]
    items = sorted((g for g in G_list if g["id"] in subset), key=lambda g: g["layer"])
    n = len(body.co)
    covered = np.zeros(n, bool)
    feet = C["feet"] if C["sneakers"] else np.zeros(n, bool)
    hidden = feet.copy()
    for g in items:
        covered |= g["covered"]; hidden |= g["hidden"]
    masks = [g["hidden"] for g in items] + [feet]
    red, grey = flat("CL_red", (1, 0, 0)), flat("CL_grey", (0.35, 0.35, 0.35))
    mag, dark = flat("CL_mag", (1, 0, 1)), flat("CL_dark", (0.02, 0.02, 0.02))
    fmat = np.array([1 if all(covered[v] for v in f) else 0 for f in body.faces])
    # a face goes only when one item hides all of it, exactly as the split body parts do
    shown = np.array([not any(all(m[v] for v in f) for m in masks) for f in body.faces])
    full_o = mesh_object("CL_full", body.co, body.faces, [grey, red], fmat)
    cull_o = mesh_object("CL_cull", body.co, [f for f, s_ in zip(body.faces, shown) if s_], [grey, red], fmat[shown])
    cloth = []
    for i, g in enumerate(items):
        under = np.zeros(len(g["m"].co), bool)
        for up in items[i + 1:]:
            tree = BVHTree.FromPolygons([Vector(p) for p in up["m"].co], up["m"].faces)
            under |= covered_by(g["m"].co, vnormals(g["m"].co, g["m"].faces), tree, up["m"])
        fm = [1 if all(under[v] for v in f) else 0 for f in g["m"].faces]
        cloth.append((g, mesh_object("CL_px_" + g["id"], g["m"].co, g["m"].faces, [dark, mag], fm), under))
    shoes = []
    for o in C["shoes"]:
        c = o.copy(); c.data = o.data.copy(); c.name = "CL_px_" + o.name
        bpy.context.scene.collection.objects.link(c)
        c.data.materials.clear(); c.data.materials.append(dark)
        shoes.append((o, c, np.array([v.co for v in o.data.vertices]) + np.array(o.location)))
        c.location = (0, 0, 0)
    temp = [full_o, cull_o] + [c for _, c, _ in cloth] + [c for _, c, _ in shoes]
    state = {o.name: o.hide_render for o in bpy.context.scene.objects}
    results = {}
    hi = float(body.co[:, 2].max())
    for pname, pose in [("rest", {})] + list(POSES.items()):
        G = rig.matrices(pose)
        M = vertex_matrices(rig.W, G)
        bco = skin(body.co, M)
        bn = vnormals(bco, body.faces)
        set_co(full_o, bco); set_co(cull_o, bco)
        posed = []
        for g, o, under in cloth:
            delta = g["delta"].get(pname)
            co = skin(np.array(g["m"].co) + (0 if delta is None else delta), vertex_matrices(g["W"], G))
            set_co(o, co)
            posed.append(co)
        for src, c, rest in shoes:
            T = G[rig.bones.index("foot." + src.name[-1])]
            set_co(c, rest @ T[:3, :3].T + T[:3, 3])
        r = {}
        # diagnostic rays, 80 mm deep: covered skin that is outside every garment with cloth beneath it
        trees = [BVHTree.FromPolygons([Vector(p) for p in co], g["m"].faces) for co, (g, _, _) in zip(posed, cloth)]
        deep = near = 0
        for i in np.where(covered & ~feet)[0]:
            p, d = Vector(bco[i]), Vector(bn[i])
            if any(t.ray_cast(p - d * 0.0005, d, 0.08)[0] is not None for t in trees):
                continue
            hits = [t.ray_cast(p, -d, 0.08) for t in trees]
            if any(h[0] is not None and h[3] > 0.001 for h in hits):
                deep += bool(hidden[i]); near += not hidden[i]
        r["rays_masked_skin"], r["rays_near_openings"] = deep, near
        lower = [(t_, i) for i, (t_, (_, _, under)) in enumerate(zip(trees, cloth)) if under.any()]
        # pixels: what a camera really sees
        for o in bpy.context.scene.objects:
            o.hide_render = o.type == "MESH" and o not in temp
        centre = (0, -0.1 if pname in ("sit", "squat") else 0, hi * 0.56)
        for key, body_o, other in (("visible", cull_o, full_o), ("uncut", full_o, cull_o)):
            body_o.hide_render, other.hide_render = False, True
            faces_ = [tuple(p.vertices) for p in body_o.data.polygons]
            skin_tree = BVHTree.FromPolygons([Vector(p) for p in bco], faces_)

            def is_poke(origin, direction):
                """The skin at this pixel is outside every garment, with cloth just beneath it."""
                p, _, f, _ = skin_tree.ray_cast(origin, direction, 8)
                if p is None:
                    return False
                out = sum((Vector(bn[v]) for v in faces_[f]), Vector()).normalized()
                if any(t.ray_cast(p - out * 0.0005, out, 0.08)[0] is not None for t in trees):
                    return False                                # cloth outside it: seen through an opening
                hits = [t.ray_cast(p, -out, 0.03) for t in trees]
                return any(h[0] is not None for h in hits)
            def is_through(origin, direction):
                """A lower-layer pixel is a fault when the upper cloth lies just beneath it, not when it is only
                showing past the upper garment's edge."""
                for tree, i in lower:
                    p, n, _, _ = tree.ray_cast(origin, direction, 8)
                    if p is None:
                        continue
                    if n.dot(direction) > 0:
                        n = -n
                    above = trees[i + 1:]
                    if any(t.ray_cast(p - n * 0.0005, n, 0.08)[0] is not None for t in above):
                        continue
                    if any(t.ray_cast(p, -n, 0.03)[0] is not None for t in above):
                        return True
                return False
            poke_px, mag_px, open_px, shown_px = pixel_count(8, centre, hi * 1.35, is_poke, is_through)
            r["skin_px_poke_" + key] = poke_px
            if key == "visible":
                r["lower_through_upper_px"], r["skin_px_opening"] = mag_px, open_px
                r["lower_past_edge_px"] = shown_px
        results[pname] = r
        if render:
            folder = A.out / "renders" / (A.tag or "last")
            folder.mkdir(parents=True, exist_ok=True)
            keep = [o.hide_render for o in temp]
            for o in bpy.context.scene.objects:
                o.hide_render = state.get(o.name, True)
            body_skin = [material("CL_skin", "E0A07C", 0.6)]
            view = mesh_object("CL_view", bco, [f for f, s_ in zip(body.faces, shown) if s_], body_skin)
            dressed = []
            for (g, _, _), co in zip(cloth, posed):
                d = g["o"].copy(); d.data = g["o"].data.copy(); set_co(d, co); d.name = "CL_dress"
                bpy.context.scene.collection.objects.link(d); dressed.append(d)
                g["o"].hide_render = True
            for o in temp:
                o.hide_render = True
            for _, c, _ in shoes:
                c.hide_render = True
            for src, c, _ in shoes:
                v = src.copy(); v.data = src.data.copy(); v.location = (0, 0, 0); set_co(v, [p.co for p in c.data.vertices])
                bpy.context.scene.collection.objects.link(v); dressed.append(v)
                src.hide_render = True
            if "AV_Body" in bpy.data.objects:
                bpy.data.objects["AV_Body"].hide_render = True
            moved = []                                         # eyes, brows and headphones ride on the head and neck
            for o in bpy.context.scene.objects:
                if o.type == "MESH" and not o.hide_render and o.name.startswith("AV_") and not o.name.startswith("AV_Body") \
                        and o not in dressed and o is not view:
                    bone = "neck01" if o.name == "AV_Headphones" else "head"
                    moved.append((o, o.matrix_world.copy()))
                    o.matrix_world = Matrix(G[rig.bones.index(bone)].tolist()) @ o.matrix_world
            studio.setup(bpy.context.scene, samples=24)
            shoot(folder / ("pose_%s_a.png" % pname), (0, centre[1], hi * 0.55), (0.62, -0.78, 0.12), hi * 1.28, (640, 800))
            if pname == "reference":                           # arms down: how clothes will be seen
                for o in dressed + [view]:
                    o.name = "PV_" + o.name[3:] if o.name.startswith("CL_") else o.name   # set_mode skips CL_ helpers
                for mode in ("color", "clay"):
                    set_mode(mode)
                    for view_, to in (("front", (0, -1, 0.03)), ("34", (0.62, -0.78, 0.08))):
                        shoot(folder / ("down_%s_%s.png" % (mode, view_)), (0, 0, hi * 0.57), to, hi * 1.02, (640, 900))
                set_mode("color")
            for o, m_ in moved:
                o.matrix_world = m_
            for o in dressed + [view]:
                bpy.data.objects.remove(o)
            for g, _, _ in cloth:
                g["o"].hide_render = False
            for src, _, _ in shoes:
                src.hide_render = False
    for o in temp:
        bpy.data.objects.remove(o)
    for o in bpy.context.scene.objects:
        o.hide_render = state.get(o.name, False)
    return results


def flat(name, rgb_):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*rgb_, 1)
    return m


# ---------------------------------------------------------------- one garment
def seat_extras(m, base):
    """Pockets, loops and buttons: where each vertex sits on the garment proper (face, weights, height above)."""
    if not base:
        return []
    faces = m.faces[:base[1]]
    at = anchors(m.co[base[0]:], m.co, faces)
    normals = vnormals(m.co[:base[0]], faces)
    out = []
    for p, (ids, w) in zip(m.co[base[0]:], at):
        n = w @ normals[ids]
        out.append((ids, w, float((p - w @ np.array([m.co[i] for i in ids])) @ n / np.linalg.norm(n))))
    return out


def reseat(m, base, seats):
    """After a refit, put the extras back at the same height above the cloth, so that none sinks into it."""
    if not seats:
        return
    normals = vnormals(m.co[:base[0]], m.faces[:base[1]])
    for k, (ids, w, h) in enumerate(seats):
        n = w @ normals[ids]
        m.co[base[0] + k] = w @ np.array([m.co[i] for i in ids]) + n / np.linalg.norm(n) * h


def clear_skin(m, body, clear=0.0004):
    """No vertex inside the skin of the body it will be worn on, turned-in edges included."""
    for i, p in enumerate(m.co):
        q, n, _, _ = body.bvh_all.find_nearest(Vector(p))
        if (Vector(p) - q).dot(n) < clear:
            m.co[i] = np.array(q + n * clear)


def clear_shoes(m, shoes):
    """Push hem vertices that cut a shoe outwards from the leg, 1.5 mm a time, until no faces cross."""
    bpy.context.view_layer.update()
    for shoe in shoes:
        tree = tree_of(shoe)
        side = 1 if shoe.name.endswith("L") else -1
        hem = [p for p in m.co if p[2] < 0.16 and p[0] * side > 0]
        if not hem:
            continue
        axis = np.mean(hem, axis=0)
        nb, _ = m.neighbours()
        for _ in range(12):
            pairs = BVHTree.FromPolygons([Vector(p) for p in m.co], m.faces).overlap(tree)
            if not pairs:
                break
            push = {i: 0.0015 for f, _ in pairs for i in m.faces[f]}
            for share in (0.0009, 0.0004):                     # spread to the rows around, so no point sticks out
                for i in {j for i in push for j in nb[i]} - set(push):
                    push[i] = share
            for i, step in push.items():
                d = np.array((m.co[i][0] - axis[0], m.co[i][1] - axis[1], 0.0))
                m.co[i] = m.co[i] + d / max(np.linalg.norm(d), 1e-9) * step


def dress(A, C, gid):
    spec = load_spec(gid)
    home = (Path(A.assets).resolve() if A.assets else WARDROBE) / gid
    target = A.out / "wardrobe" / gid if A.own else home
    fit, body, design, rig = C["fit"], C["body"], C["design"], C["rig"]
    if A.refit:
        man = json.loads((home / "manifest.json").read_text())
        o = load_garment(spec, home)
        mhclo = home / man["body"]["refit"]
        base = man.get("base")
        seats = seat_extras(mesh_of(o), base)
        refit(o, C["full"], mhclo)
        m = mesh_of(o)
        reseat(m, base, seats)
        if hasattr(spec, "after_refit"):
            spec.after_refit(m, base)
        clear_skin(m, body)
        clear_shoes(m, C["shoes"])
        set_co(o, m.co)
    else:
        if getattr(spec, "LIBRARY", None):                     # a third-party mesh, cut to its type table
            m, info = library_mesh(C, spec, home / spec.LIBRARY)
        else:
            m, info = spec.build(design, C["design_shoes"])
        base = info.get("base")
        o = m.object(spec.OBJECT, material(spec.MATERIAL, spec.COLOUR, spec.ROUGH))
        if A.stage == "full":
            C["stats"].setdefault("bake", {}).update(bake([(spec, m, info, o)], design, lambda s_: target))
        m.co = list(fit.to_body(np.array(m.co)))
        clear_skin(m, body)
        clear_shoes(m, C["shoes"])                             # last, on the body it will be worn on
        set_co(o, m.co)
        target.mkdir(parents=True, exist_ok=True)
        mhclo = target / (gid + ".mhclo")
        cached_bind(o, C["full"], gid, mhclo, source_of(spec))
    assert m.tris() <= spec.BUDGET, "triangle budget: " + gid
    co = np.array(m.co)
    W = correct_weights(mpfb_weights(o, rig, mhclo), fit.to_design(co), rig, base, m,
                        forearm=getattr(spec, "FOREARM", False), hold=getattr(spec, "WAIST_HOLD", WAIST_HOLD))
    normals = vnormals(body.co, body.faces)
    skin_ids = range(len(body.co)) if getattr(spec, "SLEEVES", False) else C["candidates"]   # arms under sleeves
    hidden = covered_mask(body.co, normals, m, base, skin_ids, HIDE_INSIDE)
    covered = covered_mask(body.co, normals, m, base, skin_ids, BLIND)
    g = dict(id=gid, spec=spec, o=o, m=m, W=W, base=base, hidden=hidden, covered=covered, delta={},
             layer=spec.LAYER, target=target, mhclo=mhclo)
    if not A.no_pose:
        if not A.no_correctives:
            correctives(C, g)
    return g


def correctives(C, g):
    body, rig, spec, m = C["body"], C["rig"], g["spec"], g["m"]
    co = np.array(m.co)
    design_z = C["fit"].to_design(co)[:, 2]
    anchor = [None] * len(co)
    for side in (1, -1):                                      # a leg is anchored on its own leg
        pool = body.faces if getattr(spec, "SLEEVES", False) else body.torso_faces
        faces = [f for f, c in zip(pool, [body.co[list(f)].mean(0) for f in pool])
                 if c[0] * side > -0.004]
        idx = np.where((co[:, 0] * side > 0) if side > 0 else (co[:, 0] * side >= 0))[0]
        for i, a in zip(idx, anchors(co[idx], body.co, faces)):
            anchor[i] = a
    nb, _ = m.neighbours()
    lo, up = spec.gaps(design_z)
    skin_ids = np.where(g["covered"] & ~C["feet"])[0]
    for pname in spec.CORRECTIVES:
        G = rig.matrices(POSES[pname])
        M = vertex_matrices(g["W"], G)
        bco = skin(body.co, vertex_matrices(rig.W, G))
        bn = vnormals(bco, body.faces)
        g["delta"][pname] = corrective(co, skin(co, M), M, anchor, bco, bn, m.faces, nb, lo, up, skin_ids)
        if getattr(spec, "OVER_LOWER", None):
            trunk = rig.W[:, rig.like(ARM)].sum(1) < 0.3       # hands hang at hem height: not hips
            g["delta"][pname] = over_lower(co, g["delta"][pname], M, bco, bn, m.faces, C["design"].co, spec.OVER_LOWER, trunk)


def over_lower(rest, delta, M, bco, bn, faces, design_co, room, trunk):
    """A long hem moves over hips and thighs that are below it at rest: keep the posed cloth `room` outside them, so
    that whatever the lower slot wears fits underneath. Uses the body only, never another garment."""
    p = skin(rest + delta, M)
    ids = np.where((design_co[:, 2] > 0.70) & (design_co[:, 2] < 1.06) & trunk)[0]
    pts, out = bco[ids] + bn[ids] * room, bn[ids]
    for _ in range(8):
        tree = BVHTree.FromPolygons([Vector(v) for v in p], faces)
        add = np.zeros_like(p)
        for q, n in zip(pts, out):
            q, n = Vector(q), Vector(n)
            if tree.ray_cast(q - n * 0.0005, n, 0.08)[0] is not None:
                continue
            hit, hn, f, dist = tree.ray_cast(q, -n, 0.05)
            if hit is None or hn.dot(n) < 0.2:                 # only the near wall of the garment
                continue
            for v in faces[f]:
                if dist + 0.0015 > np.linalg.norm(add[v]):
                    add[v] = np.array(n) * (dist + 0.0015)
        if not add.any():
            break
        p = p + add
    back = np.linalg.solve(M[:, :, :3], (p - M[:, :, 3])[..., None])[..., 0]
    d = back - rest
    d[np.linalg.norm(d, axis=1) > 0.08] = 0
    return d


def add_shape_keys(g):
    o = g["o"]
    o.shape_key_add(name="Basis", from_mix=False)
    co = np.array(g["m"].co)
    for name, delta in g["delta"].items():
        key = o.shape_key_add(name=name, from_mix=False)
        key.data.foreach_set("co", (co + delta).astype(np.float32).ravel())
        key.value = 0.0                                        # correctives are driven by the pose, never on at rest


def manifest(C, g, checks):
    spec, m, gid = g["spec"], g["m"], g["id"]
    np.savez_compressed(g["target"] / "hidden.npz", hidden=g["hidden"])
    hides = sorted(n for n, by in C.get("parts", {}).items() if gid in by)
    return {
        "schema": 1, "id": gid, "object": spec.OBJECT, "slot": spec.SLOT, "layer": spec.LAYER,
        "body": {"topology": "mpfb-hm08", "built_on": hashlib.sha256(C["full"].astype(np.float32).tobytes()).hexdigest(),
                 "refit": g["mhclo"].name},
        "blend": gid + ".blend", "base": g["base"], "offset_mm": spec.OFFSET_MM, "tuck": spec.TUCK,
        "hides": hides, "hides_file": "hidden.npz", "ease_cm": spec.EASE_CM,
        "materials": {spec.MATERIAL: {k: "textures/cloth_%s_%s.png" % (gid, k) for k in ("color", "normal", "orm")}},
        "variants": {"default": {}}, "correctives": sorted(g["delta"]), "lods": {"0": m.tris()},
        "budget": spec.BUDGET,
        "source": source_of(spec),
        "checks": {"date": datetime.date.today().isoformat(), "poses": checks, "glb": "not tested"}}


def main():
    A = parse()
    if A.validate:
        return validate()
    if A.make_test_body:
        return make_test_body(A.body, A.maps, Path(A.make_test_body).resolve())
    A.out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(A.body))
    for o in list(bpy.data.objects):
        if "Placeholder" in o.name and any(k in o.name for k in ("Tank", "Jeans", "Shoe")) or o.type in ("CAMERA", "LIGHT"):
            bpy.data.objects.remove(o)
        elif o.name == "AV_Body_Cage":
            o.hide_render = True
    me = bpy.data.meshes.get("AV_Body_Full") or bpy.data.objects["AV_Body"].data
    co = np.array([v.co for v in me.vertices], float)
    faces = [tuple(p.vertices) for p in me.polygons]
    full = np.load(A.maps)["styled_full"].astype(float)
    assert len(co) == N_BODY and np.abs(full[:N_BODY] - co).max() < 0.002, "body_maps.npz does not match this body"
    fit, rig = Fit(co), Rig(full)
    arm = rig.W[:, rig.like(ARM)].sum(1)
    body = Body(co, faces, arm)
    design = Body(fit.to_design(co), faces, arm)

    shoe_objs = load_objects(ROOT / "work" / "props" / "shoes.blend", ["AV_Shoe_L", "AV_Shoe_R"])
    design_shoes = {}
    for o in shoe_objs:
        side = 1 if o.name.endswith("L") else -1
        o.location = (side * fit.ankle_shift[0], fit.ankle_shift[1], 0)
        world = np.array([v.co for v in o.data.vertices]) + np.array(o.location)
        design_shoes[side] = BVHTree.FromPolygons([Vector(p) for p in fit.to_design(world)],
                                                  [p.vertices[:] for p in o.data.polygons])
    bpy.context.view_layer.update()
    phones = load_objects(ROOT / "work" / "props" / "headphones.blend", ["AV_Headphones"])[0]
    seat = Vector(PROPS["head_seat"]) + (Vector(co[NECK]) - Vector(LANDMARKS["neck_front"][1]))
    outfit = json.loads((WARDROBE / "outfits" / (A.outfit + ".json")).read_text())
    worn = next((i.get("fit") for i in outfit["items"] if i["id"] == "headphones"), None)
    if worn:                                                   # seated on this outfit's neck and collar
        seat = Vector(co[NECK]) + Vector(worn["offset_from_neck_m"])
        phones.rotation_euler.x = math.radians(worn["rotation_x_deg"])
    phones.location = seat
    bpy.context.view_layer.update()
    ids = [i["id"] for i in outfit["items"] if (WARDROBE / i["id"] / "garment.py").exists()]
    if A.only:
        ids = [i for i in ids if i in A.only.split(",")]
    if A.with_lower:
        ids = [i for i in ids if load_spec(i).SLOT != "lower"]
    stats = {"mode": "refit" if A.refit else "build", "body": str(A.body.relative_to(ROOT.parent))}
    C = dict(fit=fit, rig=rig, body=body, design=design, full=full, design_shoes=design_shoes, shoes=shoe_objs,
             stats=stats, feet=design.co[:, 2] < 0.045,
             sneakers=any(i["id"] == "sneakers" for i in outfit["items"]),
             candidates=sorted({v for f in body.torso_faces for v in f}))
    garments = [dress(A, C, g) for g in ids]
    if A.with_lower:
        garments.append(library_lower(C, Path(A.with_lower).resolve()))
    for g in garments:
        stats[g["o"].name] = g["m"].tris()
    ids = [g["id"] for g in garments]
    print("TRIS", json.dumps(stats), flush=True)

    hp = tree_of(phones)
    stats["phones_overlap"] = [len(hp.overlap(body.bvh_all))] + [
        len(hp.overlap(BVHTree.FromPolygons([Vector(p) for p in g["m"].co], g["m"].faces))) for g in garments]
    stats["shoe_overlap"] = {g["id"]: [len(BVHTree.FromPolygons([Vector(p) for p in g["m"].co], g["m"].faces)
                                            .overlap(tree_of(o))) for o in shoe_objs] for g in garments}
    folder = A.out / "renders" / (A.tag or "last")
    if not A.no_render and A.views != "none":
        render_set(folder, A.views.split(",") if A.views else list(VIEWS), A.mode)
    index = A.body.parent / "body_index.npz"                  # the body contract's regions: the copy beside a
    if not index.exists():                                    # snapshot wins over the live one
        index = ROOT / "data" / "body_index.npz"
    if index.exists():
        data = np.load(index)
        names = [str(v) for v in data["region_names"]]
        regions = np.array(names)[data["regions"].astype(int)]
    else:
        regions = body_regions(rig, co)
        names = sorted(set(regions))
    np.savez_compressed(A.out / "regions.npz", region=regions)
    for g in garments:                                        # what was tested is what gets saved
        now = np.array([v.co for v in g["o"].data.vertices])
        assert np.abs(now - np.array(g["m"].co)).max() < 1e-4, g["id"] + ": object differs from tested mesh"
    feet = C["feet"] if C["sneakers"] else np.zeros(len(co), bool)
    if not A.no_save and A.stage == "full":
        skin_o = mesh_object("CL_skin_all", co, faces, [material("CL_skin", "E0A07C", 0.6)])
        set_groups(skin_o, rig, rig.W)
        ids_ = np.array([names.index(r) for r in regions])
        parts = split_body(skin_o, ids_, names, {**{g["id"]: g["hidden"] for g in garments}, "sneakers": feet})
        bpy.data.objects.remove(skin_o)
        C["parts"] = {p.name: list(p["hidden_by"]) for p in parts}
        stats["body_parts"] = len(parts)
        total = sum(len(p.data.polygons) for p in parts)
        assert total == len(faces), "parts lost faces"
        bpy.data.libraries.write(str(A.out / "body_parts.blend"), set(parts), compress=True, fake_user=True)
        for p in parts:
            bpy.data.objects.remove(p)
        if not A.refit and not A.own:
            np.savez_compressed(WARDROBE / "sneakers" / "hidden.npz", hidden=C["feet"])
    if not A.no_pose:
        render = not A.no_render and (not A.views or A.views == "none")
        stats["poses"] = run_tests(A, C, garments, ids, render)
        stats["alone"] = {g: run_tests(A, C, garments, [g]) for g in ids} if len(ids) > 1 else {}
    if not A.no_render and not A.no_pose and not A.views:
        sheet(folder, A.out / "sheet.png", A.mode)
    stats["props"] = {"AV_Headphones": [round(v, 4) for v in seat],
                      "AV_Shoe_L": [round(v, 4) for v in bpy.data.objects["AV_Shoe_L"].location]}
    rig.remove()

    if not A.no_save:
        for g in garments:
            add_shape_keys(g)
            set_groups(g["o"], C["rig"], g["W"])
        if not A.refit and A.stage == "full":
            for g in garments:
                if g["spec"] is None:
                    continue
                man = manifest(C, g, stats.get("alone", {}).get(g["id"]) or stats.get("poses", {}))
                save_garment(g["spec"], g["o"], g["target"], man)
        for g in garments:                                    # image paths are relative to the garment folder
            for slot in g["o"].material_slots:
                for n in slot.material.node_tree.nodes if slot.material.use_nodes else []:
                    if n.type == "TEX_IMAGE":
                        n.image["base"] = str((Path(A.assets).resolve() if A.assets else WARDROBE) / g["id"] if A.refit else g["target"])
        save_outfit(A, [g["o"] for g in garments])
    (A.out / ("stats.json" if A.stage == "full" else "stats_geo.json")).write_text(json.dumps(stats, indent=1))
    print("STATS", json.dumps(stats), flush=True)


def library_fit(C, mhclo):
    """A library garment on this body, fitted by MPFB, without modifiers."""
    assert check_licence(asset_files(mhclo.parent)) is None, "licence"
    from bl_ext.user_default.mpfb.services.humanservice import HumanService
    before = set(bpy.data.objects)
    HumanService.add_mhclo_asset(str(mhclo), C["rig"].human, subdiv_levels=0, material_type="NONE")
    o = next(x for x in set(bpy.data.objects) - before if x.type == "MESH")
    o.parent = None
    for mod in list(o.modifiers):
        o.modifiers.remove(mod)
    bpy.context.view_layer.update()
    co = np.array([o.matrix_world @ v.co for v in o.data.vertices])
    o.matrix_world.identity()
    set_co(o, co)
    return o, co


def library_mesh(C, spec, mhclo):
    """The fitted library garment, refined and tailored on the actual body, then taken to the design frame."""
    o, _ = library_fit(C, mhclo)
    refine(o)
    m = Mesh()
    uv = o.data.uv_layers.active.data
    co = [np.array(v.co, float) for v in o.data.vertices]
    m.co = co
    for p in o.data.polygons:
        m.face(list(p.vertices), [tuple(uv[i].uv) for i in p.loop_indices], "body")
    bpy.data.objects.remove(o)
    tailor(m, spec.CUT, C["body"], C["rig"], C["fit"])
    to_metric_uv(m)
    m.co = list(C["fit"].to_design(np.array(m.co)))
    return m, {"low": 1.10}


def library_lower(C, mhclo):
    """A CC0 library garment as the lower layer (independence test): fitted by MPFB, pulled in to 6 mm."""
    rig = C["rig"]
    o, co = library_fit(C, mhclo)
    body = C["body"]
    normals = vnormals(body.co, body.faces)
    for i, p in enumerate(co):
        q, n, _, d = body.bvh.find_nearest(Vector(p))
        s_ = (Vector(p) - q).dot(n)
        if s_ > 0.006:
            co[i] = p - np.array(n) * (s_ - 0.006)
    set_co(o, co)
    o.name = "CL_library_lower"
    m = mesh_of(o)
    W = correct_weights(mpfb_weights(o, rig, mhclo), C["fit"].to_design(co), rig, None, m)
    hidden = covered_mask(body.co, normals, m, None, C["candidates"], HIDE_INSIDE)
    covered = covered_mask(body.co, normals, m, None, C["candidates"], BLIND)
    return dict(id="library_lower", spec=None, o=o, m=m, W=W, base=None, hidden=hidden, covered=covered, delta={},
                layer=10, target=None, mhclo=mhclo)


def save_outfit(A, objects):
    for o in list(bpy.data.objects):
        if o not in objects:
            bpy.data.objects.remove(o)
    bpy.data.orphans_purge(do_recursive=True)
    for m in list(bpy.data.meshes):
        if m.users == 0 or m.name.startswith("AV_Body"):
            bpy.data.meshes.remove(m)
    bpy.data.orphans_purge(do_recursive=True)
    for img in bpy.data.images:
        if img.filepath and img.get("base"):
            img.filepath = "//" + os.path.relpath(bpy.path.abspath(img.filepath, start=img["base"]), A.out)
    bpy.ops.wm.save_as_mainfile(filepath=str(A.out / "clothes.blend"), compress=True, relative_remap=False)


if __name__ == "__main__":
    main()
