"""Measure a baked clip on the deformed meshes. Shares no code with the solver (retarget.py).

  avatar/scripts/blender.sh --python avatar/scripts/motion_check.py -- --clip avatar/motion/<id> [...] [--write]
  ... -- --self-test        a clean fixture must pass and five broken ones must fail the right check

--rig is the rigged body (default avatar/work/motion/build/rig.blend); --skeleton the bone list that rig must match
(default avatar/data/skeleton.json); --write stores the result in manifest.json.
Exit 1 when a check fails. Thresholds come from the motion sheet (avatar/docs/MOTION.md)."""
import argparse, json, math, os, sys
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
SKELETON = os.path.join(ROOT, "avatar/data/skeleton.json")
SIDES = (("l", 1), ("r", -1))

# degrees: (lowest, highest) used in clips
USED = {
    "neck_yaw": (-35, 35), "neck_pitch": (-20, 20), "neck_roll": (-10, 10),
    "spine_pitch": (-8, 15), "spine_roll": (-8, 8), "spine_yaw": (-12, 12),
    "shoulder_flex": (-25, 100), "shoulder_abduct": (-5, 100),
    "elbow": (5, 125), "pronation": (-75, 60), "wrist_flex": (-25, 25), "wrist_dev": (-15, 15),
    "mcp": (-10, 60), "pip": (-5, 80), "dip": (-5, 48),
    "hip_flex": (-15, 100), "hip_abduct": (-15, 15), "knee": (3, 95),
    "ankle": (-22, 12), "toe": (-10, 35),
}
# "used" limits that real walking passes (animator, motion-sheet-2 "Walk choice"); clips tagged locomotion only
WALK_USED = {
    "hip_flex": (-20, 100),     # hip extension at terminal stance reaches 20 in normal gait
    "elbow": (0, 125),          # a hanging, swinging arm straightens fully
    "toe": (-10, 45),           # the toes bend about 45 at push off
    "ankle": (-22, 17),         # late stance dorsiflexion: the captured walk itself reads 18 on this rig (16 after the
                                # foot fit); the animator suggested 15, normal gait is quoted as 10 to 20
}
# a wave with the elbow under the shoulder and the hand beside the head folds the arm further than the rest-to-desk
# clips do (human flexion reaches about 145); clips tagged gesture only
GESTURE_USED = {"elbow": (5, 140)}
# feet and toes flick after toe off: a real whip of the free foot, not noise
FLICK_FRAMES, FLICK_ACC = 6, 15.0       # frames after a contact ends; degrees per frame squared
# hard limits
HARD = {
    "neck_yaw": (-75, 75), "neck_pitch": (-50, 50), "neck_roll": (-40, 40),
    "spine_pitch": (-25, 70), "spine_roll": (-30, 30), "spine_yaw": (-40, 40),
    "shoulder_flex": (-50, 170), "shoulder_abduct": (-30, 170),
    "elbow": (0, 145), "pronation": (-80, 80), "wrist_flex": (-65, 75), "wrist_dev": (-30, 30),
    "mcp": (-20, 90), "pip": (-10, 105), "dip": (-10, 75),
    "hip_flex": (-20, 115), "hip_abduct": (-25, 40), "knee": (0, 140),
    "ankle": (-45, 20), "toe": (-30, 60),
}


def signed(a, b, axis):
    """Angle from a to b, positive about axis."""
    return math.degrees(math.atan2(a.cross(b).dot(axis), a.dot(b)))


class Body:
    def __init__(self, rig):
        self.rig = rig
        self.rest = {b.name: b.matrix_local.copy() for b in rig.data.bones}
        self.meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("AV_")]
        self.shoes = {s: next(o for o in self.meshes if o.name.startswith("AV_Shoe")
                               and o.name.split(".")[0].endswith("_" + s.upper())) for s, _ in SIDES}
        self.solids = [o for o in self.meshes if o.name.startswith(("AV_Body", "AV_Tank", "AV_Jeans"))]
        self.groups = {}
        for o in self.solids:
            names = {g.index: g.name for g in o.vertex_groups}
            self.groups[o.name] = [names[max(v.groups, key=lambda g: g.weight).group] if v.groups else "" for v in o.data.vertices]

    def eval(self, o):
        e = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        m = e.to_mesh()
        co = np.empty(len(m.vertices) * 3, np.float32)
        m.vertices.foreach_get("co", co)
        polys = [list(p.vertices) for p in m.polygons]
        e.to_mesh_clear()
        return co.reshape(-1, 3).astype(np.float64), polys

    def sample(self, frames, collide_every):
        sc = bpy.context.scene
        self.M, self.feet, self.depth = [], {"l": [], "r": []}, []
        for f in frames:
            sc.frame_set(f)
            self.M.append({p.name: p.matrix.copy() for p in self.rig.pose.bones})
            for s, _ in SIDES:
                self.feet[s].append(self.eval(self.shoes[s])[0])
            if f % collide_every == 0:
                self.depth.append((f, self.penetration()))

    def penetration(self):
        """Deepest forearm or hand vertex inside torso, hips or thighs, mm."""
        verts, tris, probes = [], [], []
        for o in self.solids:
            co, polys = self.eval(o)
            g = self.groups[o.name]
            base = len(verts)
            verts.extend(co.tolist())
            for p in polys:
                if all(g[i].startswith(("pelvis", "spine", "thigh", "neck")) for i in p):
                    tris.append([base + i for i in p])
            probes.extend(co[i] for i in range(0, len(co), 3)
                          if g[i].startswith(("hand", "thumb", "index", "middle", "ring", "pinky", "lowerarm")))
        tree = BVHTree.FromPolygons(verts, tris)
        worst = 0.0
        for p in probes:
            loc, normal, _, dist = tree.find_nearest(Vector(p), 0.04)
            if loc is not None and (Vector(p) - loc).dot(normal) < 0:
                worst = max(worst, dist)
        return worst * 1000

    # -------------------------------------------------- joint angles, from the segments, not from the rest pose
    def angles(self, M):
        head = lambda n: M[n].translation
        rot = lambda n: M[n].to_3x3().normalized()
        delta = lambda n: rot(n) @ self.rest[n].to_3x3().inverted()
        axis = lambda n, i: rot(n).col[i].normalized()
        out = {}
        for key, a, b in (("neck", "spine_03", "head"), ("spine", "pelvis", "spine_03")):
            e = (delta(a).inverted() @ delta(b)).to_euler("XYZ")
            out[key + "_pitch"], out[key + "_roll"], out[key + "_yaw"] = (math.degrees(v) for v in e)
        for s, side in SIDES:
            for key, base, a, b in (("shoulder", "spine_03", "upperarm_", "lowerarm_"), ("hip", "pelvis", "thigh_", "calf_")):
                v = delta(base).inverted() @ (head(b + s) - head(a + s)).normalized()
                out["%s_flex.%s" % (key, s)] = math.degrees(math.atan2(-v.y, -v.z))
                out["%s_abduct.%s" % (key, s)] = math.degrees(math.asin(max(-1, min(1, side * v.x))))
            upper = (head("lowerarm_" + s) - head("upperarm_" + s)).normalized()
            fore = (head("hand_" + s) - head("lowerarm_" + s)).normalized()
            out["elbow." + s] = signed(upper, fore, axis("lowerarm_" + s, 0))
            thigh = (head("calf_" + s) - head("thigh_" + s)).normalized()
            shin = (head("foot_" + s) - head("calf_" + s)).normalized()
            out["knee." + s] = signed(thigh, shin, axis("calf_" + s, 0))
            foot = head("ball_" + s) - head("foot_" + s)
            rest_foot = self.rest["ball_" + s].translation - self.rest["foot_" + s].translation
            pitch = lambda v: math.degrees(math.atan2(v.z, math.hypot(v.x, v.y)))
            out["ankle." + s] = pitch(foot) - pitch(rest_foot) + math.degrees(math.atan2(shin.y, -shin.z))

            def basis(n, parent):
                rel = self.rest[parent].to_3x3().inverted() @ self.rest[n].to_3x3()
                return (rel.inverted() @ rot(parent).inverted() @ rot(n)).to_quaternion()

            turn = lambda q, c: math.degrees((2 * math.atan2(c, q.w) + math.pi) % (2 * math.pi) - math.pi)
            q = basis("ball_" + s, "foot_" + s)
            out["toe." + s] = turn(q, q.x)
            q = basis("hand_" + s, "lowerarm_" + s)
            e = q.to_euler("YZX")
            out["wrist_flex." + s], out["wrist_dev." + s] = math.degrees(e.x), math.degrees(e.z)
            out["pronation." + s] = turn(q, q.y)
            for f in ("index", "middle", "ring", "pinky"):
                chain = [head("hand_" + s), head(f + "_01_" + s), head(f + "_02_" + s), head(f + "_03_" + s),
                         head(f + "_03_" + s) + axis(f + "_03_" + s, 1)]
                for k, name in enumerate(("mcp", "pip", "dip"), 1):
                    a = (chain[k] - chain[k - 1]).normalized()
                    b = (chain[k + 1] - chain[k]).normalized()
                    out["%s.%s.%s" % (name, f, s)] = signed(a, b, axis("%s_0%d_%s" % (f, k, s), 0))
        return out


def ranges(contact, N):
    a, b = contact["from"], contact["to"]
    return list(range(a, b + 1)) if a <= b else list(range(a, N)) + list(range(0, b + 1))


def auto_contacts(body, N, speed):
    """For clips without declared contacts (raw retarget): low foot that moves with the belt."""
    out = []
    for s, _ in SIDES:
        low = np.array([c[:, 2].min() for c in body.feet[s]])
        y = np.array([c[:, 1].mean() for c in body.feet[s]])
        on = low < low.min() + 0.015
        if speed:
            on &= np.gradient(y) > 0
        frames = [f for f in range(N) if on[f]]
        runs = []
        for f in frames:
            if runs and f == runs[-1][-1] + 1:
                runs[-1].append(f)
            else:
                runs.append([f])
        out += [{"part": "foot_" + s, "from": r[0], "to": r[-1]} for r in runs]
    return out


def typing_checks(manifest, body, add):
    """Fingertips meet the keys, the wrists stay off the desk, the thighs rest on the seat (from the mesh)."""
    sc, scene = bpy.context.scene, manifest["scene"]
    av = next(o for o in body.meshes if o.name.startswith("AV_Body"))
    jeans = next(o for o in body.meshes if o.name.startswith("AV_Jeans"))
    groups = {g.index: g.name for g in av.vertex_groups}
    dominant = np.array([groups[max((g for g in v.groups if not groups[g.group].startswith("region_")),
                                    key=lambda g: g.weight).group] for v in av.data.vertices])
    # the props as exported: the pads are measured against the keyboard mesh, the legs against desk and chair
    before = set(bpy.data.objects)
    for path in manifest["props"]:
        bpy.ops.import_scene.gltf(filepath=os.path.join(ROOT, path))
    props = {o.name.split(".")[0]: o for o in bpy.data.objects if o not in before and o.type == "MESH"}

    def tree(o):
        M = o.matrix_world
        return BVHTree.FromPolygons([M @ v.co for v in o.data.vertices], [list(p.vertices) for p in o.data.polygons])

    board = tree(props["PROP_computerKeyboard"])
    worst, at = 0.0, None
    for f, bone in manifest["keys"]:
        sc.frame_set(f)
        co = body.eval(av)[0][dominant == bone]
        p = co[co[:, 2].argmin()]
        hit = board.ray_cast(Vector((p[0], p[1], p[2] + 0.1)), Vector((0, 0, -1)))[0]
        err = 999.0 if hit is None else abs(p[2] - hit.z) * 1000        # 999: the pad is beside the keyboard
        if err > worst:
            worst, at = err, "%s f%d" % (bone, f)
    add("keys", worst <= 2, worst_mm=round(float(worst), 2), at=at, presses=len(manifest["keys"]))
    arm = np.isin(dominant, [n + s for s in "lr" for n in ("hand_", "lowerarm_", "lowerarm_twist_01_")])
    clear, seat = 9.0, []
    for f in range(0, manifest["frames"], 4):
        sc.frame_set(f)
        co = body.eval(av)[0][arm]
        over = co[co[:, 1] < scene["keyboard_centre"][1] + 0.12]        # the desk's near edge
        if len(over):
            clear = min(clear, float(over[:, 2].min()) - scene["desk_top"])
        j = body.eval(jeans)[0]
        seat.append(float(j[(j[:, 1] > scene["pelvis_y"] - 0.22) & (j[:, 1] < scene["pelvis_y"] + 0.12), 2].min()))
    add("wrists", clear > 0, above_desk_mm=round(clear * 1000, 1))
    gap = [(v - scene["seat_top"]) * 1000 for v in seat]
    add("seat", min(gap) >= -5 and max(gap) <= 5, gap_mm=[round(min(gap), 2), round(max(gap), 2)])
    sc.frame_set(0)
    hits = {}
    for name in ("PROP_desk", "PROP_chairDesk"):
        solid = tree(props[name])
        for o in body.meshes:
            if not o.name.startswith(("AV_Jeans", "AV_Shoe", "AV_Body", "AV_Tank")):
                continue
            co, polys = body.eval(o)
            over = BVHTree.FromPolygons([Vector(v) for v in co], polys).overlap(solid)
            if name == "PROP_chairDesk":                       # resting on the seat is contact, not penetration
                over = [(i, j) for i, j in over if co[polys[i]][:, 2].mean() > scene["seat_top"] + 0.006]
            if over:
                hits["%s/%s" % (name[5:], o.name.split(".")[0])] = len(over)
    add("props", not hits, intersections=hits)


def check(manifest, rig, skeleton):
    N, fps = manifest["frames"], manifest["fps"]
    speed = manifest["speed_mps"]
    body = Body(rig)
    act = rig.animation_data.action
    results = {}

    def add(name, ok, **info):
        results[name] = dict(pass_=bool(ok), **info)

    skel = json.load(open(skeleton))
    names = [b.name for b in rig.data.bones]
    add("skeleton", manifest["skeleton_hash"] == skel["hash"] == rig.get("av_skeleton_hash")
        and names == [b["name"] for b in skel["bones"]] and len(names) == 63, bones=len(names), hash=skel["hash"])
    add("range", tuple(round(v) for v in act.frame_range) == (0, N), action=[round(v) for v in act.frame_range])

    looped = manifest.get("loop", True)
    K = N if looped else N + 1                               # a one-shot clip has its own last frame
    body.sample(range(N + 1), 2 if N < 100 else 4)
    M = body.M

    # ---- loop closure and seam velocity
    turn = max(math.degrees(M[0][n].to_quaternion().rotation_difference(M[N][n].to_quaternion()).angle) for n in names)
    turn = min(turn, 360 - turn)
    move = max((M[0][n].translation - M[N][n].translation).length for n in names) * 1000
    P = {n: np.array([np.array(M[f][n].translation) for f in range(N)]) for n in names}
    seam = 0.0
    for n in names:
        acc = np.linalg.norm(np.roll(P[n], -1, 0) - 2 * P[n] + np.roll(P[n], 1, 0), axis=1)
        peak = np.linalg.norm(np.roll(P[n], -1, 0) - P[n], axis=1).max()
        if peak > 0.002:
            near = max(acc[1:4].max(), acc[-3:].max())
            seam = max(seam, max(0.0, acc[0] - near) / peak)
    add("loop", turn <= 0.1 and move <= 0.5 and seam <= 0.05, deg=round(turn, 3), mm=round(move, 3),
        seam_velocity_gap=round(seam, 3))
    if not looped:
        results["loop"] = {"pass_": None, "note": "one-shot clip"}

    # ---- contacts
    contacts = manifest["contacts"] or auto_contacts(body, N, speed)

    def pair(s, f):
        """Displacement over one frame of the sole vertices that touch the floor."""
        a, b = body.feet[s][f], body.feet[s][f + 1]
        h = (a[:, 2] + b[:, 2]) / 2
        near = h <= h.min() + 0.002
        return np.median((b - a)[near][:, :2], axis=0)

    moves = [pair(c["part"][-1], f) for c in contacts for f in ranges(c, N)[:-1] if f < N]
    belt = float(np.median([m[1] for m in moves])) * fps if moves else 0.0
    worst, stance = 0.0, 0.0
    for c in contacts:
        total = np.zeros(2)
        for f in ranges(c, N)[:-1]:
            d = pair(c["part"][-1], f) - (0, belt / fps)
            total += d
            worst = max(worst, float(np.linalg.norm(d)) * 1000)
            stance = max(stance, float(np.linalg.norm(total)) * 1000)
    add("sliding", bool(contacts) and worst <= 2 and stance <= 8, per_frame_mm=round(worst, 2),
        per_stance_mm=round(stance, 2))
    # the same limits on single vertices of the sole, each followed while it stays on the floor
    worst, drift = 0.0, 0.0
    for s, _ in SIDES:
        P_ = np.stack(body.feet[s])
        on = P_[:, :, 2] <= 0.002
        frames = list(range(N)) * 2 if looped else list(range(N))
        for v_ in range(P_.shape[1]):
            total = np.zeros(2)
            for f in frames:
                if on[f, v_] and on[f + 1, v_]:
                    d = P_[f + 1, v_, :2] - P_[f, v_, :2] - (0, belt / fps)
                    total += d
                    worst = max(worst, float(np.linalg.norm(d)) * 1000)
                    drift = max(drift, float(np.linalg.norm(total)) * 1000)
                else:
                    total[:] = 0
    add("sole_points", worst <= 2 and drift <= 8, per_frame_mm=round(worst, 2), accumulated_mm=round(drift, 2))
    add("belt_speed", abs(belt - speed) <= 0.02, measured_mps=round(belt, 3), declared=speed)

    on = [body.feet[c["part"][-1]][f][:, 2].min() * 1000 for c in contacts for f in ranges(c, N)]
    anywhere = min(c[:, 2].min() for s in "lr" for c in body.feet[s]) * 1000
    floating = max(min(body.feet[s][f][:, 2].min() for s in "lr") for f in range(N)) * 1000
    add("ground", bool(on) and min(on) >= -2 and max(on) <= 3 and anywhere >= -3 and floating <= 3,
        contact_mm=[round(min(on), 2), round(max(on), 2)] if on else None, lowest_mm=round(float(anywhere), 2),
        unsupported_mm=round(float(floating), 2))

    # ---- joint limits
    series = {}
    for f in range(K):
        for k, v in body.angles(M[f]).items():
            series.setdefault(k, []).append(v)
    used, hard = [], []
    for k, v in series.items():
        key = k.split(".")[0]
        for table, bad in ((USED, used), (HARD, hard)):
            loose = {}
            if table is USED:
                tags = manifest.get("tags", [])
                loose = WALK_USED if "locomotion" in tags else GESTURE_USED if "gesture" in tags else {}
            lo, hi = loose.get(key, table[key])
            if min(v) < lo - 0.05 or max(v) > hi + 0.05:
                bad.append("%s %.0f..%.0f (limit %d..%d)" % (k, min(v), max(v), lo, hi))
    add("joints", not used and not hard, outside_used=used[:8], over_hard=hard[:8], count=len(used))
    results["joints"]["range_deg"] = {k: [round(min(v), 1), round(max(v), 1)] for k, v in series.items()
                                      if k.split(".")[0] in ("knee", "elbow", "shoulder_flex", "hip_flex", "ankle", "toe",
                                                             "spine_yaw", "neck_yaw")}

    # ---- jitter: a single frame far above its neighbourhood, above a floor that ignores a still body
    spikes = []

    def around(acc, f):
        idx = [f + k for k in range(-4, 5) if k]
        return [acc[i % K] for i in idx] if looped else [acc[i] for i in idx if 0 < i < K - 1]

    typing = "typing" in manifest.get("tags", [])
    for n in names:
        if typing and n.split("_")[0] in ("thumb", "index", "middle", "ring", "pinky"):
            continue                                   # a key strike is a one-frame event; checked by "keys" instead
        pos = np.array([np.array(M[f][n].translation) for f in range(K)])
        q = [M[f][n].to_quaternion() for f in range(K)]
        vel = []
        for f in range(K):
            d = q[(f + 1) % K] @ q[f].inverted()
            if d.w < 0:
                d.negate()
            axis, ang = d.to_axis_angle()
            vel.append(np.array(axis) * math.degrees(ang))
        acc_p = np.linalg.norm(np.roll(pos, -1, 0) - 2 * pos + np.roll(pos, 1, 0), axis=1) * 1000
        acc_r = np.linalg.norm(np.array(vel) - np.roll(np.array(vel), 1, 0), axis=1)
        for label, acc, floor in (("pos", acc_p, 6.0), ("rot", acc_r, 4.0)):
            for f in (range(K) if looped else range(1, K - 1)):
                med = np.median(around(acc, f))
                if not (acc[f] > floor and acc[f] > 3 * med):
                    continue
                side = n.split("_")[-1]
                flick = (label == "rot" and n.split("_")[0] in ("foot", "ball") and "locomotion" in manifest.get("tags", [])
                         and acc[f] <= FLICK_ACC and any(q_["part"].endswith("_" + side) and 0 < (f - q_["to"]) % N <= FLICK_FRAMES
                                                         for q_ in contacts))
                if not flick:
                    spikes.append((float(acc[f]), "%s f%d %s %.1f (median %.1f)" % (n, f, label, acc[f], med)))
    spikes.sort(reverse=True)
    add("jitter", not spikes, spikes=len(spikes), worst=[s for _, s in spikes[:5]])

    deepest = max(body.depth, key=lambda x: x[1])
    add("self_collision", deepest[1] <= 3, depth_mm=round(float(deepest[1]), 2), frame=deepest[0])

    # ---- balance, standing clips only (segment masses after de Leva)
    if not speed and "seated" not in manifest.get("tags", []):
        seg = [("head", "head", 6.9), ("pelvis", "spine_01", 11.2), ("spine_01", "spine_03", 16.3),
               ("spine_03", "neck_01", 16.0)]
        for s, _ in SIDES:
            seg += [("upperarm_" + s, "lowerarm_" + s, 2.7), ("lowerarm_" + s, "hand_" + s, 1.6),
                    ("hand_" + s, "middle_01_" + s, 0.6), ("thigh_" + s, "calf_" + s, 14.2),
                    ("calf_" + s, "foot_" + s, 4.3), ("foot_" + s, "ball_" + s, 1.4)]
        margin = float("inf")
        for f in range(N):
            com = sum(((M[f][a].translation + M[f][b].translation) / 2 * m for a, b, m in seg), Vector()) / sum(
                m for _, _, m in seg)
            sole = np.vstack([c[c[:, 2] < 0.006] for c in (body.feet["l"][f], body.feet["r"][f])])
            lo, hi = sole[:, :2].min(0), sole[:, :2].max(0)
            mid, half = (lo + hi) / 2, (hi - lo) / 2 * 0.6
            margin = min(margin, float((half - np.abs(np.array(com[:2]) - mid)).min()) * 1000)
        add("balance", margin >= 0, margin_mm=round(margin, 1))
    if typing:
        typing_checks(manifest, body, add)
    results["garment"] = {"pass_": None, "note": "not applicable yet: placeholder garments, hidden skin culled"}
    results["springs"] = {"pass_": None, "note": "not applicable yet: no spring bones"}
    return results


def open_clip(rig_file, clip_dir):
    bpy.ops.wm.open_mainfile(filepath=rig_file)
    manifest = json.load(open(os.path.join(clip_dir, "manifest.json")))
    with bpy.data.libraries.load(os.path.join(clip_dir, "clip.blend")) as (src, dst):
        dst.actions = [manifest["id"]]
    act = dst.actions[0]
    rig = bpy.data.objects["AV_Rig"]
    rig.animation_data_create()
    rig.animation_data.action = act
    rig.animation_data.action_slot = act.slots[0]
    bpy.context.scene.render.fps = manifest["fps"]
    return manifest, rig


def report(name, results):
    failed = [k for k, v in results.items() if v["pass_"] is False]
    for k, v in results.items():
        tag = {True: "PASS", False: "FAIL", None: "N/A "}[v["pass_"]]
        print("CHECK", tag, k.ljust(15), json.dumps({a: b for a, b in v.items() if a not in ("pass_", "range_deg")}, default=float))
    print("RESULT", name, "FAIL " + ",".join(failed) if failed else "PASS")
    return failed


# ---------------------------------------------------------------- fixtures
def fixture(rig_file, broken, skeleton):
    """A standing clip made by hand: rest pose with knees and elbows just off straight, then one defect."""
    bpy.ops.wm.open_mainfile(filepath=rig_file)
    rig = bpy.data.objects["AV_Rig"]
    N = 30
    rig.animation_data_create()
    act = bpy.data.actions.new("fixture")
    rig.animation_data.action = act
    for p in rig.pose.bones:
        p.rotation_mode = "QUATERNION"
    turn = lambda deg: Quaternion((1, 0, 0), math.radians(deg))
    pose = {}
    for s in "lr":
        pose.update({"thigh_" + s: turn(4), "calf_" + s: turn(8), "foot_" + s: turn(4), "lowerarm_" + s: turn(8)})
    if broken == "collision":                                # the hanging arm driven into the hip
        rest = rig.data.bones["upperarm_l"].matrix_local.to_3x3()
        pose["upperarm_l"] = (rest.inverted() @ Matrix.Rotation(math.radians(55), 3, "Y") @ rest).to_quaternion()
    for n, q in pose.items():
        rig.pose.bones[n].rotation_quaternion = q
    bpy.context.view_layer.update()
    shoe = next(o for o in bpy.data.objects if o.name.startswith("AV_Shoe") and o.name.split(".")[0].endswith("_L"))
    e = shoe.evaluated_get(bpy.context.evaluated_depsgraph_get())
    drop = min((v.co.z for v in e.data.vertices))
    pelvis = rig.pose.bones["pelvis"]
    local = rig.data.bones["pelvis"].matrix_local.to_3x3().inverted()
    for f in range(N + 1):
        off = Vector((0, 0, -drop))
        if broken == "ground":
            off.z -= 0.02
        if broken == "sliding":
            off.x += 0.012 * math.sin(2 * math.pi * f / N)
        pelvis.location = local @ off
        pelvis.keyframe_insert("location", frame=f)
        for p in rig.pose.bones:
            q = pose.get(p.name, Quaternion())
            if broken == "jitter" and p.name == "head" and f == 15:
                q = turn(15)
            if broken == "loop" and p.name == "upperarm_l" and f == N:
                q = turn(5)
            p.rotation_quaternion = q
            p.keyframe_insert("rotation_quaternion", frame=f)
    skel = json.load(open(skeleton))
    manifest = {"id": "fixture", "frames": N, "fps": 30, "speed_mps": 0.0, "skeleton_hash": skel["hash"],
                "contacts": [{"part": "foot_" + s, "from": 0, "to": N} for s in "lr"]}
    return manifest, rig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", nargs="+", default=[])
    ap.add_argument("--rig", default=os.path.join(ROOT, "avatar/work/motion/build/rig.blend"))
    ap.add_argument("--skeleton", default=SKELETON)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    bad = 0
    if a.self_test:
        for broken, expect in ((None, None), ("ground", "ground"), ("sliding", "sliding"), ("jitter", "jitter"),
                               ("loop", "loop"), ("collision", "self_collision")):
            failed = report("fixture:%s" % (broken or "clean"), check(*fixture(os.path.abspath(a.rig), broken, a.skeleton), a.skeleton))
            ok = not failed if expect is None else expect in failed
            print("SELFTEST", broken or "clean", "ok" if ok else "WRONG")
            bad += not ok
    for d in a.clip:
        d = os.path.abspath(d)
        manifest, rig = open_clip(os.path.abspath(a.rig), d)
        results = check(manifest, rig, a.skeleton)
        bad += bool(report(manifest["id"], results))
        if a.write:
            manifest["checks"] = {k: {("pass" if x == "pass_" else x): y for x, y in v.items()} for k, v in results.items()}
            with open(os.path.join(d, "manifest.json"), "w") as f:
                json.dump(manifest, f, indent=1, default=float)
                f.write("\n")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
