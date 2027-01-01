"""typing_seated (sheet order 12): a seated body over Sitting_Idle_Loop's small motion, arms by two-bone IK, one finger
per key from a seeded text table. Chair, desk and keyboard are Kenney CC0 models (avatar/motion/props).
Imported by avatar/scripts/retarget.py, which passes itself as R."""
import math, os, random
import bpy
import numpy as np
from mathutils import Matrix, Vector

PROPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "props")
SEAT, DESK, KEYTOP = 0.460, 0.725, 0.745
LONG = ("index", "middle", "ring", "pinky")
PIP, DIP = 34.0, 16.0                     # neutral curl of the middle and end joints
NEUTRAL = {"index": 24, "middle": 16, "ring": 14, "pinky": 18}     # knuckle curl with the hand at rest
HAND_YAW, WRIST_LOW = 8.0, 0.0212      # hand against forearm, degrees; wrist below the neutral-curl height, m
HOME_X = {"index": 0.044, "middle": 0.064, "ring": 0.083, "pinky": 0.102}    # home row, from the middle line
DESK_SHIFT = 0.10                          # towards the left hand, so the drawer unit clears the knees
POLE = Vector((0.22, 0.6, -0.55))         # where the elbow points (right arm; x mirrored)
HOVER = 0.004                             # resting fingertips above the keys
N_KEYS_SEED = 7
HAND_EXT = 6.0                             # hand rising to the knuckles, degrees: they sit level with the wrist or above
RIGHT_BACK = 0.015                         # the right hand rests a little nearer the body than the left
FOOT_AHEAD = 0.07                          # the left foot is further forward
THUMB_IN = 0.011                           # thumb tips this far inside the keyboard's front edge
BLINKS = (27, 96, 170, 224)
GLANCES = ((52, 74), (150, 171), (206, 222))          # eyes and head up to the screen


def key_table(N):
    """[(press frame, side, finger, row, column)]: bursts of 5-9 keys at about 4.5 keys/s, pauses of 8-15 frames, one
    reading pause of 35, a space every 5-6 keys and one Enter. Fixed seed."""
    rng = random.Random(N_KEYS_SEED)
    out, f, since_space, read_done = [], 12, 0, False
    next_space = rng.randint(4, 5)
    while f < N - 30:
        for _ in range(rng.randint(5, 9)):
            if f >= N - 30:
                break
            if since_space >= next_space:
                out.append((f, rng.choice("lr"), "thumb", 0, 0))
                since_space, next_space = 0, rng.randint(4, 5)
            else:
                while True:                               # never the same finger twice running
                    s, finger = rng.choice("lr"), rng.choice(LONG)
                    if not out or (s, finger) != out[-1][1:3]:
                        break
                row = rng.choice((-1, 0, 0, 1))           # -1 nearer the body, 1 farther
                col = rng.choice((0, 0, 1)) if finger == "index" else 0
                out.append((f, s, finger, row, col))
                since_space += 1
            f += rng.choice((6, 7, 7))
        if not read_done and f > N * 0.45:
            f, read_done = f + 35, True
        else:
            f += rng.randint(8, 15)
    out.append((N - 20, "r", "pinky", 0, 2))              # Enter
    return out


class Hands:
    """Forward kinematics of hand and fingers, and the finger pads measured on the body mesh."""

    def __init__(self, R, rig):
        self.R, self.rig = R, rig
        body = next(o for o in bpy.data.objects if o.name.split(".")[0] == "AV_Body")
        names = {g.index: g.name for g in body.vertex_groups}
        owner = {}
        for v in body.data.vertices:
            gs = [(g.weight, names[g.group]) for g in v.groups if not names[g.group].startswith("region_")]
            if gs:
                owner.setdefault(max(gs)[1], []).append(np.array(v.co))
        self.pads, self.flat = {}, {}
        for s in "lr":
            H = rig.H["hand_" + s]
            flat = (rig.H["index_01_" + s] - H).cross(rig.H["pinky_01_" + s] - H).normalized()
            self.flat[s] = -flat if s == "l" else flat                        # out of the palm, at rest
            for finger in R.FINGERS:
                n = "%s_03_%s" % (finger, s)
                Ti = rig.T[n].to_3x3().inverted()
                local = [Ti @ (Vector(co) - rig.H[n]) for co in owner[n]]
                far = max(p.y for p in local)
                distal = [p for p in local if p.y > 0.45 * far]
                out = Ti @ self.flat[s]
                self.pads[n] = max(distal, key=lambda p: p.dot(out))

    def finger(self, s, name, curl, spread, pip=PIP, dip=DIP):
        """Local rotations of one finger: curl of its three joints in degrees, spread about the palm normal."""
        rig, R = self.rig, self.R
        out = {}
        chain = ["hand_" + s] + ["%s_%02d_%s" % (name, k, s) for k in (1, 2, 3)]
        angles = (curl, pip, dip) if name != "thumb" else (curl, 14.0, 10.0)
        for k in (1, 2, 3):
            n, p = chain[k], chain[k - 1]
            d, dp, ax = rig.axis(n, 1), rig.axis(p, 1), rig.axis(n, 0)
            rest = 0.0 if name == "thumb" or k == 1 else math.degrees(math.atan2(ax.dot(dp.cross(d)), dp.dot(d)))
            m = R.rot("X", angles[k - 1] - rest)
            if k == 1:
                T = rig.T[n].to_3x3()
                m = T.inverted() @ Matrix.Rotation(math.radians(spread), 3, self.flat[s]) @ T @ m
            out[n] = m
        return out

    def tip(self, s, name, G_hand, wrist, rots):
        rig = self.rig
        parent, G, pos = "hand_" + s, G_hand, wrist
        for k in (1, 2, 3):
            n = "%s_%02d_%s" % (name, k, s)
            pos = pos + G @ (rig.T[parent].to_3x3().inverted() @ (rig.H[n] - rig.H[parent]))
            G, parent = G @ rig.rel[n] @ rots[n], n
        return pos + G @ self.pads[parent]

    def reach(self, s, name, G_hand, wrist, x, z, pip, start=(15.0, 0.0)):
        """curl and spread of the knuckle that put the pad at (x, z); x None leaves the spread alone."""
        curl, spread = start
        for _ in range(40):
            t = self.tip(s, name, G_hand, wrist, self.finger(s, name, curl, spread, pip))
            tc = self.tip(s, name, G_hand, wrist, self.finger(s, name, curl + 1, spread, pip))
            if x is None:
                dz = tc.z - t.z
                if abs(dz) < 1e-6:
                    break
                curl += max(-12.0, min(12.0, (z - t.z) / dz))
                continue
            ts = self.tip(s, name, G_hand, wrist, self.finger(s, name, curl, spread + 1, pip))
            J = np.array(((tc.x - t.x, ts.x - t.x), (tc.z - t.z, ts.z - t.z)))
            d = np.linalg.lstsq(J, np.array((x - t.x, z - t.z)), rcond=1e-4)[0]
            curl += float(np.clip(d[0], -12, 12))
            spread = float(np.clip(spread + np.clip(d[1], -6, 6), -16, 16))
        if x is not None and abs(self.tip(s, name, G_hand, wrist, self.finger(s, name, curl, spread, pip)).z - z) > 5e-4:
            curl = self.reach(s, name, G_hand, wrist, None, z, pip, (curl, spread))[0]      # the height matters most
        lo, hi = (-25.0, 75.0) if name != "thumb" else (-30.0, 60.0)
        return min(max(curl, lo), hi), spread


def pulse(f, t, before, after, hold=0):
    """0 -> 1 over `before` frames ending at t, held `hold`, back to 0 over `after`."""
    def ease(u):
        u = min(max(u, 0.0), 1.0)
        return u * u * (3 - 2 * u)
    if f <= t:
        return ease((f - (t - before)) / before)
    return 1 - ease((f - t - hold) / after)


def build(R, rig, source, c):
    N = c["frames"]
    table = key_table(N)
    hands = Hands(R, rig)
    feet = {s: R.Foot(rig, s, side, 6) for s, side in R.SIDES}
    times = [f * source.n * c["cycles"] / N for f in range(N)]

    def soft(v):
        spec = np.fft.rfft(v, axis=0)
        spec[3 * c["cycles"] + 1:] = 0
        return np.fft.irfft(spec, len(v), axis=0)

    def small(bone, gain, limit):
        e = soft(R.euler_series(source, times, bone))
        d = (e - e.mean(0)) * gain
        return d * min(1.0, limit / max(np.abs(d).max(), 1e-6))

    dev = {n: small(n, 0.3, 0.6) for n in ("spine_03", "head")}
    offset = {}                                              # bone head in its parent's frame
    for n in rig.order:
        p = rig.parent[n]
        if p:
            offset[n] = rig.T[p].to_3x3().inverted() @ (rig.H[n] - rig.H[p])

    def euler(x, y=0.0, z=0.0):
        return (Matrix.Rotation(math.radians(z), 3, "Z") @ Matrix.Rotation(math.radians(y), 3, "Y")
                @ Matrix.Rotation(math.radians(x), 3, "X"))

    def positions(G, P):
        pos = {"pelvis": P}
        for n in rig.order:
            p = rig.parent[n]
            if p in pos:
                pos[n] = pos[p] + G[p] @ offset[n]
        return pos

    reading = 0.0
    gaps = [(b[0] - a[0], a[0], b[0]) for a, b in zip(table, table[1:])]
    _, read_from, read_to = max(gaps)

    def torso(f, pz):
        """Trunk, head and legs; returns G, basis, pelvis position, chest rotation."""
        G, basis = {}, {}
        breath = (1 - math.cos(2 * math.pi * 3 * f / N)) / 2
        def up(t):                                           # looking at the screen: the reading pause and glances
            v = R.smooth((t - read_from - 4) / 10) - R.smooth((t - read_to + 12) / 10)
            return max([v] + [R.smooth((t - a_) / 7) - R.smooth((t - b_) / 9) for a_, b_ in GLANCES])

        lean = R.smooth((f - read_from) / 14) - R.smooth((f - read_to + 8) / 16)       # in to read, back to type
        sway = math.sin(2 * math.pi * 2 * f / N + 0.7), math.sin(2 * math.pi * 3 * f / N + 2.0)
        chest = (5.0 + 8.0 * lean - 1.5 * breath + dev["spine_03"][f][0], 0.5 * sway[0] + dev["spine_03"][f][1],
                 0.8 * sway[1] + dev["spine_03"][f][2])
        head = (15.0 - 8.0 * up(f) + 0.3 * chest[0] + dev["head"][f][0], 1.0 * sway[1] + dev["head"][f][1],
                3.5 + 1.2 * sway[0] + dev["head"][f][2])
        eyes = -7.0 * (up(f + 3) - up(f))                    # the eyes go first
        P = Vector((0.0, rig.H["pelvis"].y, pz))
        G["pelvis"] = euler(-2.0) @ rig.T["pelvis"]
        for n, k in (("spine_01", 1 / 3), ("spine_02", 2 / 3), ("spine_03", 1.0)):
            G[n] = euler(-2.0 * (1 - k) + chest[0] * k, chest[1] * k, chest[2] * k) @ rig.T[n]
        Dc = euler(*chest)
        for n, k in (("neck_01", 0.4), ("neck_02", 0.7), ("head", 1.0)):
            G[n] = euler(*[a * (1 - k) + b * k for a, b in zip(chest, head)]) @ rig.T[n]
        for s, side in R.SIDES:
            G["clavicle_" + s] = Dc @ rig.T["clavicle_" + s]
            G["eye_" + s] = euler(eyes) @ G["head"] @ rig.rel["eye_" + s]
            hip = P + euler(-2.0) @ (rig.H["thigh_" + s] - rig.H["pelvis"])
            shin = rig.length("calf_" + s, "foot_" + s)
            thigh = rig.length("thigh_" + s, "calf_" + s)
            ankle = Vector((side * 0.13, hip.y - thigh + 0.05 - (FOOT_AHEAD if s == "l" else 0.0), feet[s].ground(0, 0)))
            R.leg_globals(rig, G, s, side, hip, ankle, feet[s], 0, 0)
        return G, basis, P, Dc

    def pose(G, basis):
        full = R.solve_frame(rig, G, basis)[1]
        for n, m in full.items():
            pb = rig.obj.pose.bones[n]
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = m.to_quaternion()
        return full

    # pelvis height: the lowest point of thighs and buttocks rests on the seat
    jeans = next(o for o in bpy.data.objects if o.name.startswith("AV_Jeans"))
    pz = 0.56
    for _ in range(3):
        G, basis, P, _ = torso(0, pz)
        full = pose(G, basis)
        rig.obj.pose.bones["pelvis"].location = rig.T["pelvis"].inverted() @ (P - rig.H["pelvis"])
        bpy.context.view_layer.update()
        e = jeans.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = e.to_mesh()
        low = min(v.co.z for v in me.vertices if -0.22 < v.co.y - P.y < 0.12)
        e.to_mesh_clear()
        pz += (SEAT - 0.002) - low
    for pb in rig.obj.pose.bones:
        pb.matrix_basis.identity()

    def hand_frame(s, side, ext, roll=0.0, yaw_deg=14.0):
        yaw, up = math.radians(yaw_deg), math.radians(ext)
        y = Vector((-side * math.sin(yaw) * math.cos(up), -math.cos(yaw) * math.cos(up), math.sin(up)))
        palm = Matrix.Rotation(math.radians(side * roll), 3, y) @ Vector((0.0, 0.0, -1.0))
        y0 = rig.axis("hand_" + s, 1)

        def frame(a, p):
            z = (p - a * p.dot(a)).normalized()
            return Matrix((a, z, a.cross(z))).transposed()
        return frame(y, palm) @ frame(y0, hands.flat[s]).transposed() @ rig.T["hand_" + s].to_3x3()

    # home position of each hand: index pads 45 mm from the middle line, the four pads hovering over the keys
    G, basis, P, _ = torso(0, pz)
    pos = positions(R.solve_frame(rig, G, basis)[0], P)
    home_wrist, G_hand, home = {}, {}, {}
    for s, side in R.SIDES:
        a = rig.length("upperarm_" + s, "lowerarm_" + s)
        b = rig.length("lowerarm_" + s, "hand_" + s)
        shoulder = pos["upperarm_" + s]
        yaw = 14.0
        for _ in range(3):                                   # the hand follows the forearm, 8 degrees short of it
            def level(roll):                                 # the pads of the neutral curls at one height
                g = hand_frame(s, side, HAND_EXT, roll, yaw)
                z = [hands.tip(s, f, g, Vector((0, 0, 0)), hands.finger(s, f, k, 0)).z for f, k in NEUTRAL.items()]
                return float(np.ptp(z))
            G_hand[s] = hand_frame(s, side, HAND_EXT, min(np.arange(-24, 25, 2.0), key=level), yaw)
            tips = {f: hands.tip(s, f, G_hand[s], Vector((0, 0, 0)), hands.finger(s, f, k, 0))
                    for f, k in NEUTRAL.items()}
            z = KEYTOP + HOVER - WRIST_LOW - float(np.mean([t.z for t in tips.values()]))
            x = side * 0.045 - tips["index"].x
            L2 = a * a + b * b + 2 * a * b * math.cos(math.radians(98))        # elbow 98 degrees
            ahead = math.sqrt(max(L2 - (z - shoulder.z) ** 2 - (x - shoulder.x) ** 2, 0.02))
            home_wrist[s] = Vector((x, shoulder.y - ahead, z))
            elbow, _ = R.two_bone(shoulder, home_wrist[s], a, b, Vector((side * POLE.x, POLE.y, POLE.z)))
            fore = home_wrist[s] - elbow
            yaw = math.degrees(math.atan2(-side * fore.x, -fore.y)) + HAND_YAW
    y_common = (home_wrist["l"].y + home_wrist["r"].y) / 2
    for s, side in R.SIDES:
        home_wrist[s].y = y_common + (RIGHT_BACK if s == "r" else 0.0)
        for f in LONG:
            start = hands.reach(s, f, G_hand[s], home_wrist[s], side * HOME_X[f], KEYTOP + HOVER, PIP)
            home[s, f] = (hands.tip(s, f, G_hand[s], home_wrist[s], hands.finger(s, f, *start)), start[0], start[1])
        thumb = hands.reach(s, "thumb", G_hand[s], home_wrist[s], None, KEYTOP + HOVER, PIP)
        home[s, "thumb"] = (hands.tip(s, "thumb", G_hand[s], home_wrist[s], hands.finger(s, "thumb", *thumb)), thumb[0], 0.0)

    ROW_DY, ROW_PIP = 0.017, {-1: 20.0, 0: PIP, 1: 8.0}

    def key_offset(finger, row, col, side):
        if finger == "thumb":
            return Vector((0, 0, 0))
        dx = {0: 0.0, 1: -side * 0.019, 2: side * 0.022}[col]             # index inner column, Enter outward
        return Vector((dx, -row * ROW_DY, 0))

    frames, keys = [], []
    last = {}
    for f in range(N):
        G, basis, P, Dc = torso(f, pz)
        shoulders = positions(R.solve_frame(rig, G, basis)[0], P)
        for s, side in R.SIDES:
            shift = Vector((0, 0, 0))
            for t, hs, finger, row, col in table:
                if hs == s and finger != "thumb":
                    shift += key_offset(finger, row, col, side) * 0.6 * pulse(f, t, 7, 10, 3)
            if shift.length > 0.020:
                shift *= 0.020 / shift.length
            wrist = home_wrist[s] + shift
            a, b = rig.length("upperarm_" + s, "lowerarm_" + s), rig.length("lowerarm_" + s, "hand_" + s)
            shoulder = shoulders["upperarm_" + s]
            elbow, _ = R.two_bone(shoulder, wrist, a, b, Vector((side * POLE.x, POLE.y, POLE.z)))
            u, w = (elbow - shoulder).normalized(), (wrist - elbow).normalized()
            hinge = u.cross(w).normalized()
            roll = sum(4.0 * pulse(f, t, 8, 12, 2) * (1 if finger in ("ring", "pinky") else -1)
                       for t, hs, finger, row, col in table if hs == s and finger != "thumb")
            roll = max(-4.5, min(4.5, roll)) + 1.0 * math.sin(2 * math.pi * 4 * f / N + side)
            rolled = Matrix.Rotation(math.radians(roll), 3, G_hand[s] @ Vector((0, 1, 0))) @ G_hand[s]
            G["upperarm_" + s] = R.frame_of(u, hinge)
            low = R.frame_of(w, hinge)
            # the forearm bone takes its share of the pronation, the wrist only flexes
            rel = (low @ rig.rel["hand_" + s]).inverted() @ rolled
            turn = R.twist_of(rel)
            G["lowerarm_" + s] = low @ Matrix.Rotation(turn * 0.45, 3, "Y")
            G["hand_" + s] = rolled
            # neighbours of a striking finger follow by 30%
            lift = {finger: 0.0 for finger in R.FINGERS}
            press = {finger: 0.0 for finger in R.FINGERS}
            goal = {finger: home[s, finger][0].copy() for finger in R.FINGERS}
            pips = {finger: PIP for finger in R.FINGERS}
            for t, hs, finger, row, col in table:
                if hs != s:
                    continue
                reach = pulse(f, t - 2, 5, 7, 5)
                goal[finger] += (home[s, finger][0] * 0 + key_offset(finger, row, col, side)) * reach
                pips[finger] += (ROW_PIP[row] - PIP) * reach
                lift[finger] += 0.010 * pulse(f, t - 2, 2, 2)
                press[finger] = max(press[finger], pulse(f, t, 2, 3, 3))
            for i, finger in enumerate(LONG):
                near = [LONG[j] for j in (i - 1, i + 1) if 0 <= j < len(LONG)]
                follow = 0.3 * max(lift[n] for n in near) if not press[finger] and not lift[finger] else 0.0
                z = KEYTOP + (HOVER + lift[finger] + follow) * (1 - press[finger]) + 0.0006 * press[finger]      # the skin under the pad sits lower than the pad point
                x = goal[finger].x + shift.x * press[finger] * 0      # the key stays where it is
                curl, spread = hands.reach(s, finger, rolled, wrist, x, z, pips[finger],
                                           last.get((s, finger), home[s, finger][1:]))
                last[s, finger] = (curl, spread)
                basis.update(hands.finger(s, finger, curl, spread, pips[finger]))
            z = KEYTOP + (HOVER + lift["thumb"]) * (1 - press["thumb"])
            curl, spread = hands.reach(s, "thumb", rolled, wrist, None, z, PIP,
                                       last.get((s, "thumb"), (home[s, "thumb"][1], 0.0)))
            last[s, "thumb"] = (curl, spread)
            basis.update(hands.finger(s, "thumb", curl, spread))
        basis.update(R.twist_bones(rig, G, basis))
        frames.append((R.solve_frame(rig, G, basis)[1], P))
    for t, s, finger, row, col in table:
        keys.append([t, "%s_03_%s" % (finger, s)])
    contacts = [{"part": "foot_" + s, "from": 0, "to": N} for s, _ in R.SIDES]
    mid = (home[("l", "index")][0] + home[("r", "index")][0]) / 2
    scene = {"seat_top": SEAT, "desk_top": DESK, "key_top": KEYTOP, "pelvis_y": rig.H["pelvis"].y,
             "keyboard_centre": [0.0, round(float(mid.y), 4)],
             "keyboard_front": round(float(sum(home[(s, "thumb")][0].y for s in "lr") / 2) + THUMB_IN, 4)}
    face = []
    for f in range(N):
        shut = max({-1: 0.55, 0: 1.0, 1: 0.8, 2: 0.4, 3: 0.12}.get(f - b_, 0.0) for b_ in BLINKS)
        face.append({"eyeBlinkLeft": shut, "eyeBlinkRight": shut})
    notes = {"face": face, "spaces": sum(k[2] == "thumb" for k in table), "pelvis_height_mm": round(pz * 1000, 1), "keys": len(keys), "reading_pause": [read_from, read_to],
             "scene": scene, "table_seed": N_KEYS_SEED}
    return frames, contacts, notes, keys, scene


# ---------------------------------------------------------------- props
def load_props(scene):
    """Kenney chair, desk and keyboard placed around the seated character (metres, Z up)."""
    made = []

    def load(name):
        before = set(bpy.data.objects)
        bpy.ops.wm.obj_import(filepath=os.path.join(PROPS, name + ".obj"))
        o = next(o for o in bpy.data.objects if o not in before)
        o.data.transform(o.matrix_world)
        o.matrix_world = Matrix.Identity(4)
        o.name = "PROP_" + name
        made.append(o)
        co = np.array([v.co for v in o.data.vertices])
        return o, co

    def place(o, co, scale, centre_x, centre_y, z0):
        lo, hi = co.min(0), co.max(0)
        for v in o.data.vertices:
            v.co = Vector(((v.co.x - (lo[0] + hi[0]) / 2) * scale[0] + centre_x,
                           (v.co.y - (lo[1] + hi[1]) / 2) * scale[1] + centre_y, (v.co.z - lo[2]) * scale[2] + z0))

    chair, co = load("chairDesk")
    for m in chair.data.materials:            # dark grey: the kit's orange reads as skin behind his arms
        grey = {"carpet": 0.035, "metalMedium": 0.12}[m.name.split(".")[0]]
        m.diffuse_color = (grey, grey, grey * 1.08, 1)
        b = m.node_tree.nodes.get("Principled BSDF")
        b.inputs["Base Color"].default_value = m.diffuse_color
        b.inputs["Roughness"].default_value = 0.75
    # seat top: the highest large upward face in the lower two thirds of the chair
    seat = max((p for p in chair.data.polygons if p.normal.z > 0.9 and p.center.z < co[:, 2].max() * 0.66),
               key=lambda p: (round(p.area, 1), p.center.z)).center.z - co[:, 2].min()
    k = scene["seat_top"] / seat
    place(chair, co, (-k, -k, k), 0.0,       # turned round: the back is behind him
          scene["pelvis_y"] - 0.02, 0.0)
    ky = scene["keyboard_centre"][1]
    desk, co = load("desk")
    size = co.max(0) - co.min(0)
    kz = scene["desk_top"] / size[2]
    depth = size[1] * kz
    place(desk, co, (kz, kz, kz), DESK_SHIFT, ky + 0.12 - depth / 2, 0.0)
    for v in desk.data.vertices:                  # the model's top is 115 mm deep: thinned from below, the knees fit
        if 0.58 < v.co.z < 0.65:
            v.co.z = 0.655
    board, co = load("computerKeyboard")
    size = co.max(0) - co.min(0)
    place(board, co, (0.44 / size[0], 0.20 / size[1], (scene["key_top"] - scene["desk_top"]) / size[2]), 0.0,
          scene["keyboard_front"] - 0.10, scene["desk_top"])
    for v in board.data.vertices:                 # the model is a wedge: level its key plate at the key height
        if v.co.z > scene["desk_top"] + 0.001:
            v.co.z = scene["key_top"]
    return made
