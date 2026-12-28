"""Integration checks on avatar.blend / avatar_tshirt.blend. Writes checks.json next to them. "skin_poke_seen" keeps
only the pokes a camera can reach (exposed()).
  avatar/scripts/blender.sh --python avatar/scripts/check_assembly.py
Depths in mm. "poke" = shown vertex with cloth just under it (inward ray, 20 mm, over 8 mm from any opening) and none
over it (outward ray): geometry only, so it also counts places a camera could not see. A count is [vertices deeper
than the threshold, deepest]."""
import json, sys
from collections import Counter
from pathlib import Path
import bpy, numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

AV = Path(__file__).resolve().parents[1]
D = AV / "work" / "assembly"
ARM = ("upperarm", "lowerarm", "hand", "thumb", "index", "middle", "ring", "pinky")
UP = Vector((0, 0, 1))


def get(o):
    """Evaluated world geometry: coords, triangles, vertex normals."""
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = e.to_mesh()
    n = len(m.vertices)
    co = np.empty(n * 3, np.float32); m.vertices.foreach_get("co", co); co = co.reshape(-1, 3).astype(float)
    no = np.array([v.normal[:] for v in m.vertices])
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    M = np.array(e.matrix_world)
    e.to_mesh_clear()
    return co @ M[:3, :3].T + M[:3, 3], tris, no @ M[:3, :3].T


def tree(g):
    return BVHTree.FromPolygons(g[0].tolist(), g[1])


def klass(o):
    """0 trunk, 1/2 arm L/R, 3/4 leg L/R, by the dominant bone."""
    names = {g.index: g.name for g in o.vertex_groups}
    out = []
    for v in o.data.vertices:
        w = [(g.weight, names[g.group]) for g in v.groups
             if not names[g.group].startswith(("region_", "av_", "cor_"))]
        n = max(w)[1] if w else "pelvis"
        side = 0 if n.endswith("_l") else 1
        out.append(1 + side if n.startswith(ARM) else 3 + side if n.startswith(("thigh", "calf", "foot", "ball")) else 0)
    return np.array(out)


def compatible(a, b):
    if (a in (1, 2)) != (b in (1, 2)):
        return False
    if a in (1, 2):
        return a == b
    return not (a and b and a != b)


class Cloth:
    def __init__(self, o, margin=0.008):
        self.o, self.g = o, get(o)
        co, tris, _ = self.g
        self.tree = tree(self.g)
        edges = Counter()
        for p in o.data.polygons:
            for k in p.edge_keys:
                edges[k] += 1
        rim = sorted({v for k, c in edges.items() if c == 1 for v in k})
        kd = KDTree(len(rim))
        for i, v in enumerate(rim):
            kd.insert(co[v], i)
        kd.balance()
        self.rim = kd
        self.kl = klass(o)
        self.margin = margin


def pokes(co, no, ids, kl, cloths, covering, reach=0.02):
    """ids of `co` on the wrong side of one of `cloths`: the cloth lies under them (inward ray, 20 mm, not by an
    opening) and nothing in `covering` lies over them. -> [(vertex, depth mm, garment)]"""
    out = []
    for i in ids:
        p, n = Vector(co[i]), Vector(no[i]).normalized()
        for c in cloths:
            q, qn, f, d = c.tree.ray_cast(p - n * 0.0001, -n, reach)
            if q is None or qn.dot(n) <= 0.2:
                continue
            if not compatible(kl[i], c.kl[c.g[1][f][0]]) or c.rim.find(q)[2] < c.margin:
                continue
            if any(t.ray_cast(p + n * 0.0002, n, 0.05)[0] is not None for t in covering):
                continue
            out.append((int(i), (p - q).length * 1000, c.o.name))
            break
    return out


def exposed(p, n, trees, share=0.03):
    """Can the vertex be seen: at least `share` of 300 directions within 75 degrees of its normal leave it without
    meeting anything. A vertex in the armpit fold, or deep behind an opening, has next to none."""
    n = Vector(n).normalized()
    side = n.orthogonal().normalized()
    up = n.cross(side)
    free = 0
    for i in range(300):
        z = 1 - (1 - np.cos(np.radians(75))) * (i + 0.5) / 300
        a = i * np.pi * (3 - 5 ** 0.5)
        d = n * z + (side * np.cos(a) + up * np.sin(a)) * (1 - z * z) ** 0.5
        o = Vector(p) + d * 0.0003
        free += not any(t.ray_cast(o, d, 3.0)[0] is not None for t in trees)
    return free >= share * 300


def inside(t, p):
    """Ray parity against a closed mesh, majority of three directions."""
    votes = 0
    for d in (Vector((0.57, 0.53, 0.63)), Vector((-0.71, 0.11, 0.69)), Vector((0.13, -0.82, -0.56))):
        d, q, n = d.normalized(), Vector(p), 0
        while n < 64:
            hit = t.ray_cast(q, d)[0]
            if hit is None:
                break
            n, q = n + 1, hit + d * 1e-5
        votes += n % 2
    return votes >= 2


def under_skin(points, skin, limit=0.03):
    """Depth (mm) of the points that lie inside the skin."""
    out = []
    for p in points:
        q, n, _, d = skin.find_nearest(Vector(p), limit)
        if q is not None and (Vector(p) - q).dot(n) < 0:
            out.append(d * 1000)
    return out


def stat(depths, over=1.0):
    d = [x for x in depths if x > over]
    return [len(d), round(max(d), 1) if d else 0.0]


def pose(action, frame):
    if action == "still":                       # data/poses/relaxed.json, the pose of the stills
        sys.path.insert(0, str(AV / "scripts"))
        import render_sheet
        return render_sheet.still(json.loads((AV / "data" / "poses" / "relaxed.json").read_text()))
    rig = bpy.data.objects["AV_Rig"]
    ad = rig.animation_data
    ad.action = None
    for b in rig.pose.bones:
        b.matrix_basis = Matrix.Identity(4)
    if action:
        ad.action = bpy.data.actions[action]
        ad.action_slot = ad.action.slots[0]
    bpy.context.scene.frame_set(frame)
    bpy.context.view_layer.update()


def states():
    out = [("rest", None, 0), ("relaxed", "idle_relaxed", 0), ("still", "still", 0)]
    for c in sorted(a.name for a in bpy.data.actions):
        n = json.loads((AV / "motion" / c / "manifest.json").read_text())["frames"]
        out += [("%s@%d" % (c, f), c, f) for f in (n // 8, 3 * n // 8, 5 * n // 8, 7 * n // 8)]
    return out


def setup():
    body = bpy.data.objects["AV_Body"]
    body.modifiers["AV_hidden_skin"].show_viewport = False      # keep indices; hidden skin is excluded by group
    g = body.vertex_groups["av_hidden_skin"].index
    shown = np.array([not any(x.group == g for x in v.groups) for v in body.data.vertices])
    names = {x.index: x.name for x in body.vertex_groups}
    region = np.array([next((names[x.group][7:] for x in v.groups if names[x.group].startswith("region_")), "?")
                       for v in body.data.vertices])
    garments = [o for o in bpy.data.objects if o.name in ("AV_Tank", "AV_TShirt", "AV_Jeans")]
    return body, shown, region, klass(body), garments


def measure(body, shown, region, kl, garments, plant=False):
    S = get(body)
    skin = tree(S)
    cl = {o.name: Cloth(o) for o in garments}
    if plant:                                   # known defect: every upper garment slid 12 mm backwards
        for n, c in cl.items():
            if n != "AV_Jeans":
                c.g = (c.g[0] + np.array((0, 0.012, 0)), c.g[1], c.g[2])
                c.tree = tree(c.g)
    shoes = {s: get(bpy.data.objects["AV_Shoe_" + s]) for s in "LR"}
    covering = [c.tree for c in cl.values()] + [tree(s) for s in shoes.values()]
    p = pokes(S[0], S[2], np.nonzero(shown)[0], kl, list(cl.values()), covering)
    faces = [f for f in S[1] if shown[list(f)].all()]
    seen_by = covering + [BVHTree.FromPolygons(S[0].tolist(), faces)]
    seen = [x for x in p if x[1] > 1 and exposed(S[0][x[0]], S[2][x[0]], seen_by)]
    r = {"skin_poke": stat([x[1] for x in p]), "skin_poke_seen": stat([x[1] for x in seen]),
         "skin_poke_verts": [(x[0], round(x[1], 1), x[2], str(region[x[0]]), [round(float(v), 3) for v in S[0][x[0]]])
                             for x in p if x[1] > 1],
         "skin_poke_where": Counter("%s/%s" % (x[2][3:], region[x[0]]) for x in p if x[1] > 1).most_common(5)}

    # lower through upper: jeans under the shirt
    upper = next((c for n, c in cl.items() if n != "AV_Jeans"), None)
    if upper:
        j = cl["AV_Jeans"]
        if "under" not in setup.cache:
            setup.cache["under"] = [i for i, (q, n) in enumerate(zip(j.g[0], j.g[2]))
                                    if upper.tree.ray_cast(Vector(q), Vector(n).normalized(), 0.04)[0] is not None
                                    and upper.rim.find(Vector(q))[2] > 0.015]
        r["jeans_through_top"] = stat([x[1] for x in pokes(j.g[0], j.g[2], setup.cache["under"], j.kl,
                                                           [upper], [upper.tree])])

    hair = [get(bpy.data.objects["AV_Hair_" + n]) for n in ("Base", "Cards", "Locks")]
    for name, h in zip(("base", "cards", "locks"), hair):
        r["hair_in_skin_" + name] = stat(under_skin(h[0], skin), 1.0)
    ph = get(bpy.data.objects["AV_Headphones"])
    pt = tree(ph)
    r["phones_in_skin"] = stat(under_skin(ph[0], skin), 0.5)
    where = Counter()
    for q in ph[0]:
        w = skin.find_nearest(Vector(q), 0.03)
        if w[0] is not None and (Vector(q) - w[0]).dot(w[1]) < -0.0005:
            where[str(region[S[1][w[2]][0]])] += 1
    r["phones_in_skin_where"] = where.most_common(3)
    r["phones_min_gap_skin_mm"] = round(1000 * min(skin.find_nearest(Vector(q))[3] for q in ph[0]), 1)
    r["phones_x_skin_pairs"] = len(pt.overlap(skin))
    r["phones_x_hair_pairs"] = sum(len(pt.overlap(tree(h))) for h in hair)
    r["hair_verts_in_phones"] = sum(inside(pt, q) for h in hair for q in h[0] if q[2] < 1.68)
    if upper:
        r["phones_x_top_pairs"] = len(pt.overlap(upper.tree))
    j = cl["AV_Jeans"]
    r["hem_min_z_mm"] = round(1000 * float(j.g[0][:, 2].min()), 1)
    for s, g in shoes.items():
        st = tree(g)
        r["shoe%s_min_z_mm" % s] = round(1000 * float(g[0][:, 2].min()), 1)
        r["shoe%s_top_z_mm" % s] = round(1000 * float(g[0][:, 2].max()), 1)
        r["shoe%s_x_jeans_pairs" % s] = len(st.overlap(j.tree))
    r["body_min_z_shown_mm"] = round(1000 * float(S[0][shown, 2].min()), 1)
    return r


def holes(body, shown, garments):
    """Skin the frozen body mask removed that this outfit does not cover: rays from its faces at rest."""
    index = np.load(AV / "data" / "body_index.npz")
    co = np.load(AV / "work" / "body" / "body_maps.npz")["styled_full"][:13380]
    ids = json.loads((AV / "wardrobe" / "outfits" / (bpy.context.scene["av_outfit"] + ".json")).read_text())["items"]
    faces = index["skin_faces"]
    cut = index["hidden"][faces].all(1)
    for i in ids:
        f = AV / "wardrobe" / i["id"] / "hidden.npz"
        if f.exists():
            cut &= ~np.load(f)["hidden"][faces].all(1)
    trees = [tree(get(o)) for o in garments + [bpy.data.objects["AV_Shoe_L"], bpy.data.objects["AV_Shoe_R"]]]
    seen = []
    for f in faces[cut]:
        v = [Vector(co[i]) for i in f]
        c = sum(v, Vector()) / 4
        n = (v[2] - v[0]).cross(v[3] - v[1]).normalized()
        if not any(t.ray_cast(c, n, 0.15)[0] is not None for t in trees):
            seen.append([round(x, 3) for x in c])
    return dict(cut_not_hidden_faces=int(cut.sum()), uncovered_at_rest=len(seen), sample=seen[:3])


def triangles(body):
    body.modifiers["AV_hidden_skin"].show_viewport = True
    groups = {"body": ["AV_Body"], "face": ["AV_Eye_L", "AV_Eye_R", "AV_Brows", "AV_Lashes", "AV_Teeth", "AV_Tongue"],
              "hair": ["AV_Hair_Base", "AV_Hair_Cards", "AV_Hair_Locks"], "top": ["AV_Tank", "AV_TShirt"],
              "jeans": ["AV_Jeans"], "shoes": ["AV_Shoe_L", "AV_Shoe_R"], "headphones": ["AV_Headphones"]}
    out = {k: sum(len(get(bpy.data.objects[n])[1]) for n in v if n in bpy.data.objects) for k, v in groups.items()}
    body.modifiers["AV_hidden_skin"].show_viewport = False
    out["body_unmasked"] = len(get(body)[1])
    out["total"] = sum(v for k, v in out.items() if k != "body_unmasked")
    return out


# ---------------------------------------------------------------- item 4: cor_* keys against the garments' pose keys
def set_keys(objects, on):
    """on = True keeps the drivers; False mutes the cor_* drivers and zeroes the keys."""
    for o in objects:
        k = o.data.shape_keys
        if not k or not k.animation_data:
            continue
        for f in k.animation_data.drivers:
            if 'cor_' in f.data_path:
                f.mute = not on
                if not on:
                    k.key_blocks[f.data_path.split('"')[1]].value = 0.0
    bpy.context.view_layer.update()


def arms_synthetic(axis, angle):
    pose(None, 0)
    for s, m in (("l", 1), ("r", -1)):
        b = bpy.data.objects["AV_Rig"].pose.bones["upperarm_" + s]
        b.rotation_mode = "XYZ"
        b.matrix_basis = Matrix.Rotation(np.radians(angle * (m if axis == "Z" else 1)), 4, axis)
    bpy.context.view_layer.update()


def compare(body, shown, region, kl, garments):
    set_keys([body] + garments, True)
    cases = [("relaxed", "reference", lambda: pose("idle_relaxed", 0)),
             ("walk f4", "stride", lambda: pose("walk_relaxed_inplace", 4)),
             ("typing f0", "sit", lambda: pose("typing_seated", 0)),
             ("wave f28", "arms_up", lambda: pose("wave_right", 28)),
             ("arms Z+85", "arms_up", lambda: arms_synthetic("Z", 85)),
             ("arms X+85", "arms_up", lambda: arms_synthetic("X", 85))]
    out = {}
    for label, key, go in cases:
        go()
        set_keys([body] + garments, True)
        active = {k.name: round(k.value, 2) for k in body.data.shape_keys.key_blocks
                  if k.name.startswith("cor_") and k.value > 0.02}
        row, co = {"pose_key": key, "cor_active": active}, {}
        for state, on_body, on_cloth, pk in (("none", 0, 0, 0), ("body", 1, 0, 0), ("body+transfer", 1, 1, 0),
                                             ("body+posekey", 1, 0, 1), ("all", 1, 1, 1)):
            set_keys([body], on_body)
            set_keys(garments, on_cloth)
            for o in garments:
                kb = o.data.shape_keys.key_blocks
                if key in kb:
                    kb[key].value = pk
            bpy.context.view_layer.update()
            S = get(body)
            cl = [Cloth(o) for o in garments]
            shoes = [tree(get(bpy.data.objects["AV_Shoe_" + s])) for s in "LR"]
            p = pokes(S[0], S[2], np.nonzero(shown)[0], kl, cl, [c.tree for c in cl] + shoes)
            row[state] = {"poke": stat([x[1] for x in p]),
                          "where": Counter("%s/%s" % (x[2][3:], region[x[0]]) for x in p if x[1] > 1).most_common(3)}
            upper, j = next(c for c in cl if c.o.name != "AV_Jeans"), next(c for c in cl if c.o.name == "AV_Jeans")
            row[state]["through"] = stat([x[1] for x in pokes(j.g[0], j.g[2], setup.cache["under"], j.kl,
                                                              [upper], [upper.tree])])
            if state == "none":
                bare = S[0]
            elif state == "body":
                row["body_cor_max_mm"] = round(float(1000 * np.linalg.norm(S[0] - bare, axis=1).max()), 1)
            co[state] = {c.o.name: c.g[0] for c in cl}
        for n in co["none"]:
            t = co["body+transfer"][n] - co["body"][n]
            k = co["body+posekey"][n] - co["body"][n]
            a, b = np.linalg.norm(t, axis=1) * 1000, np.linalg.norm(k, axis=1) * 1000
            cos = (t * k).sum(1) / np.maximum(a * b / 1e6, 1e-12)
            row[n] = dict(transfer_max=round(float(a.max()), 1), posekey_max=round(float(b.max()), 1),
                          opposed=int(((a > 3) & (b > 3) & (cos < -0.3)).sum()),
                          doubled=int(((a > 3) & (b > 3) & (cos > 0.3)).sum()))
        for o in garments:
            kb = o.data.shape_keys.key_blocks
            if key in kb:
                kb[key].value = 0
        set_keys([body] + garments, True)
        out[label] = row
    return out


result = {}
for outfit, f in (("default", "avatar.blend"), ("tshirt", "avatar_tshirt.blend")):
    bpy.ops.wm.open_mainfile(filepath=str(D / f))
    setup.cache = {}
    body, shown, region, kl, garments = setup()
    r = result[outfit] = {"states": {}}
    pose(None, 0)
    r["planted_control"] = dict(clean=measure(body, shown, region, kl, garments)["skin_poke"],
                                planted=measure(body, shown, region, kl, garments, plant=True)["skin_poke"],
                                planted_seen=measure(body, shown, region, kl, garments, plant=True)["skin_poke_seen"])
    # hair detector: the whole hair pulled 3 mm towards the middle of the head must be found under the skin
    skin = tree(get(body))
    h = get(bpy.data.objects["AV_Hair_Base"])[0]
    d = np.array((0, 0, 1.70)) - h
    r["planted_hair"] = stat(under_skin(h + 0.003 * d / np.linalg.norm(d, axis=1)[:, None], skin), 1.0)
    r["holes"] = holes(body, shown, garments)
    r["triangles"] = triangles(body)
    r["file_mb"] = round((D / f).stat().st_size / 2**20, 2)
    for label, action, frame in states():
        pose(action, frame)
        r["states"][label] = measure(body, shown, region, kl, garments)
    r["compare"] = compare(body, shown, region, kl, garments)
(D / "checks.json").write_text(json.dumps(result, indent=1))
print("CHECKS done")
