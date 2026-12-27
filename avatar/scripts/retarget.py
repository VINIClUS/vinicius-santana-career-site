"""Retarget a library motion onto AV_Rig, apply the corrections of a clip recipe and write the clip.

  avatar/scripts/blender.sh --python avatar/scripts/retarget.py -- --clip walk_relaxed_inplace [--rig rig.blend]
  ... -- --clip walk_relaxed_inplace --raw      untouched retarget into avatar/work (must FAIL motion_check.py)
  ... -- --clip idle_relaxed --preview          also render side and front strips (avatar/work/motion/preview; the side strip also goes to the library)

Needs the rig.blend written by rig.py. What the walk takes from the source clip: pelvis, chest and head
rotation, arm swing and elbow, and the height arc of the swing foot (all rescaled; pelvis yaw mirrored, roll
advanced). What the recipe defines itself: foot pitch (PITCH), toe bend, knee curve (KNEE), pelvis sway and height,
finger curl. The idle takes small torso, head and arm deviations from the source; pose, breathing, weight shift,
legs and fingers are the recipe's."""
import argparse, hashlib, io, json, math, os, sys, urllib.request, zipfile
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
AV = os.path.join(ROOT, "avatar")
WORK = os.path.join(AV, "work/motion")
FPS = 30
rad = math.radians
X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))
SIDES = (("l", 1), ("r", -1))
FINGERS = ("thumb", "index", "middle", "ring", "pinky")
# relaxed hand, degrees of flexion at the three joints
CURL = {"thumb": (6, 12, 10), "index": (12, 22, 13), "middle": (15, 27, 16), "ring": (18, 31, 18), "pinky": (21, 33, 19)}

CLIPS = {
    "walk_capture": dict(kind="capture", source="style100", action="Neutral_FW", frames=40, speed=0.0,
                         tags=["locomotion", "capture"], phase0="left heel strike", arm_clear=4.0625,
                         tune=dict(h_thr=0.025, v_thr=0.425, dz=0.0, ease=0.8188, start_l=1, end_l=0, start_r=1, end_r=0, x_l=-0.0037, y_l=0.0062, x_r=0.0075, y_r=0.0025, reach=1.0, lift=0.0029)),
    "typing_seated": dict(kind="typing", source="quaternius_ual1", action="Sitting_Idle_Loop", frames=240, speed=0.0,
                          cycles=2, tags=["typing", "seated"], phase0="hands on the home row"),
    "wave_right": dict(kind="wave", source="quaternius_ual1", action="Idle_Loop", frames=75, speed=0.0, loop=False,
                       tags=["gesture", "greeting", "standing"], phase0="idle frame 0"),
    "walk_mocap_trial": dict(kind="mocap_walk", source="style100", action="Neutral_FW", frames=34, speed=1.2,
                             trial=True, tags=["locomotion"], phase0="left_heel_strike", half_width=0.052,
                             arm_mean=1.0, arm_pp=32.0, sway_pp=0.038, bob=0.040, min_knee=7.0, stance=21.0, foot_back=0.012, bob_advance=2.5, heel_lead=2.0, retract=0.6, swing_drop=0.25),
    "walk_relaxed_inplace": dict(kind="walk", source="quaternius_ual1", action="Walk_Loop", frames=34, speed=1.2,
                                 tags=["locomotion", "relaxed"], phase0="left heel strike"),
    "idle_relaxed": dict(kind="idle", source="quaternius_ual1", action="Idle_Loop", frames=240, speed=0.0,
                         cycles=3, tags=["idle", "relaxed", "standing"], phase0="start of inhale"),
}


def smooth(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def curve(keys, t):
    """Cubic Hermite through (time, value) keys; monotone slopes, so no overshoot."""
    xs = [k[0] for k in keys]
    ys = [k[1] for k in keys]
    if t <= xs[0]:
        return ys[0]
    if t >= xs[-1]:
        return ys[-1]
    i = max(j for j in range(len(xs)) if xs[j] <= t)
    d = [(ys[j + 1] - ys[j]) / (xs[j + 1] - xs[j]) for j in range(len(xs) - 1)]

    def slope(j):
        if j == 0:
            return d[0]
        if j == len(xs) - 1:
            return d[-1]
        return 0.0 if d[j - 1] * d[j] <= 0 else 2 / (1 / d[j - 1] + 1 / d[j])

    h = xs[i + 1] - xs[i]
    u = (t - xs[i]) / h
    u2, u3 = u * u, u * u * u
    return ((2 * u3 - 3 * u2 + 1) * ys[i] + (u3 - 2 * u2 + u) * h * slope(i)
            + (-2 * u3 + 3 * u2) * ys[i + 1] + (u3 - u2) * h * slope(i + 1))


def frame_of(y, x):
    """Rotation whose columns are bone X, Y, Z, from the bone direction and the wanted flexion axis."""
    y = y.normalized()
    x = (x - y * x.dot(y)).normalized()
    return Matrix((x, y, x.cross(y))).transposed()


def rot(axis, deg):
    return Matrix.Rotation(rad(deg), 3, axis)


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


class RemoteFile(io.RawIOBase):
    """Seekable view of a URL through HTTP range requests."""

    def __init__(self, url):
        self.url, self.pos = url, 0
        self.size = int(self._get(0, 0).headers["Content-Range"].rsplit("/", 1)[1])

    def _get(self, a, b):
        h = {"User-Agent": "generic-client", "Range": "bytes=%d-%d" % (a, b)}
        return urllib.request.urlopen(urllib.request.Request(self.url, headers=h), timeout=300)

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset + (0, self.pos, self.size)[whence]
        return self.pos

    def readinto(self, buf):
        n = min(len(buf), self.size - self.pos)
        if n <= 0:
            return 0
        data = self._get(self.pos, self.pos + n - 1).read()
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)


def fetch(src):
    d = os.path.join(WORK, "src", src["id"])
    os.makedirs(d, exist_ok=True)
    for name, f in src["files"].items():
        p = os.path.join(d, name)
        if not os.path.exists(p):
            if "member" in f:                                  # one file out of a large remote zip
                z = zipfile.ZipFile(io.BufferedReader(RemoteFile(f["url"]), 1 << 18))
                data = z.read(f["member"])
            else:
                req = urllib.request.Request(f["url"], headers={"User-Agent": "generic-client"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
            with open(p, "wb") as out:
                out.write(data)
        if sha256(p) != f["sha256"]:
            raise SystemExit("retarget: %s does not match its sha256" % p)
    return d


class Source:
    """The library clip, sampled at any fractional frame, as world rotation deltas from its rest pose."""

    def __init__(self, src, action):
        d = fetch(src)
        before, acts = set(bpy.data.objects), set(bpy.data.actions)
        bpy.ops.import_scene.gltf(filepath=os.path.join(d, next(n for n in src["files"] if n.endswith(".gltf"))))
        self.new = [o for o in bpy.data.objects if o not in before]
        self.obj = next(o for o in self.new if o.type == "ARMATURE")
        self.actions = [a for a in bpy.data.actions if a not in acts]
        act = next(a for a in self.actions if a.name.split(".")[0] in (action, action + "_" + self.obj.name)
                   or a.name == action)
        ad = self.obj.animation_data
        for t in list(ad.nla_tracks):
            ad.nla_tracks.remove(t)
        for b in self.obj.pose.bones:
            b.matrix_basis.identity()
        ad.action = act
        if act.slots:
            ad.action_slot = act.slots[0]
        f0, f1 = act.frame_range
        self.f0, self.n = f0, round(f1 - f0)
        self.map = src["bones"]
        missing = [v for v in self.map.values() if v not in self.obj.data.bones]
        if missing:
            raise SystemExit("retarget: source lacks bones %s" % missing)
        self.world = self.obj.matrix_world.copy()
        self.rest = {n: (self.world @ self.obj.data.bones[s].matrix_local).to_3x3().normalized()
                     for n, s in self.map.items()}
        self.rest_pos = {n: self.world @ self.obj.data.bones[s].head_local for n, s in self.map.items()}
        self.cache = {}

    def at(self, t):
        t = round(t % self.n, 4)
        if t not in self.cache:
            f = self.f0 + t
            bpy.context.scene.frame_set(int(math.floor(f)), subframe=f - math.floor(f))
            out = {}
            for n, s in self.map.items():
                m = self.world @ self.obj.pose.bones[s].matrix
                out[n] = (m.to_3x3().normalized(), m.translation.copy())
            self.cache[t] = out
        return self.cache[t]

    def delta(self, t, n):
        return self.at(t)[n][0] @ self.rest[n].inverted()

    def pos(self, t, n):
        return self.at(t)[n][1]

    def remove(self):
        self.obj.animation_data.action = None
        for o in self.new:
            bpy.data.objects.remove(o)
        for a in self.actions:
            bpy.data.actions.remove(a)


class Bvh:
    """A BVH file as global joint rotations and positions, metres, Z up, facing -Y at zero heading."""

    AXES = np.array(((1.0, 0, 0), (0, 0, -1), (0, 1, 0)))       # BVH is Y up, facing +Z

    def __init__(self, path):
        text = open(path).read()
        head, motion = text.split("MOTION", 1)
        self.names, parent, offset, channels, stack = [], [], [], [], []
        words = head.split()
        i, end_site = 0, False
        while i < len(words):
            w = words[i]
            if w in ("ROOT", "JOINT"):
                self.names.append(words[i + 1])
                parent.append(stack[-1] if stack else -1)
                offset.append(None)
                channels.append([])
                i += 1
            elif w == "End":
                end_site = True
            elif w == "{":
                stack.append(-2 if end_site else len(self.names) - 1)
                end_site = False
            elif w == "}":
                stack.pop()
            elif w == "OFFSET":
                if stack[-1] >= 0:
                    offset[stack[-1]] = [float(v) for v in words[i + 1:i + 4]]
                i += 3
            elif w == "CHANNELS":
                k = int(words[i + 1])
                channels[stack[-1]] = words[i + 2:i + 2 + k]
                i += 1 + k
            i += 1
        lines = motion.strip().split("\n")
        self.dt = float(lines[1].split()[-1])
        data = np.array([ln.split() for ln in lines[2:]], float)
        N, J = len(data), len(self.names)
        G = np.zeros((N, J, 3, 3))
        P = np.zeros((N, J, 3))
        rest = np.zeros((J, 3))
        col = 0
        for j in range(J):
            R = np.tile(np.eye(3), (N, 1, 1))
            pos = np.zeros((N, 3))
            for ch in channels[j]:
                v = data[:, col]
                col += 1
                axis = "XYZ".index(ch[0])
                if ch.endswith("position"):
                    pos[:, axis] = v
                    continue
                c, s_ = np.cos(np.radians(v)), np.sin(np.radians(v))
                M = np.tile(np.eye(3), (N, 1, 1))
                a, b = (axis + 1) % 3, (axis + 2) % 3
                M[:, a, a], M[:, b, b], M[:, b, a], M[:, a, b] = c, c, s_, -s_
                R = R @ M
            p = parent[j]
            if p < 0:
                G[:, j], P[:, j] = R, pos + offset[j]
            else:
                G[:, j] = G[:, p] @ R
                P[:, j] = P[:, p] + G[:, p] @ offset[j]
                rest[j] = rest[p] + offset[j]
        A = self.AXES
        self.G = A @ G @ A.T
        self.P = P @ A.T * 0.01
        self.rest = rest @ A.T * 0.01
        self.index = {n: j for j, n in enumerate(self.names)}


def yaw_matrix(a):
    return np.array(((math.cos(a), -math.sin(a), 0), (math.sin(a), math.cos(a), 0), (0, 0, 1)))


def gait_cycles(bvh, frames):
    """Every left-heel-strike to left-heel-strike cycle in the range, best first."""
    ix = bvh.index
    P = bvh.P
    across = P[:, ix["LeftHip"]] - P[:, ix["RightHip"]]
    heading = np.unwrap(np.arctan2(across[:, 1], across[:, 0]))
    box = np.ones(61) / 61
    slow = np.convolve(np.pad(heading, 30, "edge"), box, "valid")
    fwd = np.stack([np.sin(slow), -np.cos(slow)], 1)
    ahead = ((P[:, ix["LeftAnkle"], :2] - P[:, ix["Hips"], :2]) * fwd).sum(1)
    lo, hi = frames
    strikes = [f for f in range(lo + 20, hi - 20) if ahead[f] == ahead[f - 20:f + 21].max() and ahead[f] > 0.15]
    out = []
    for a, b in zip(strikes, strikes[1:]):
        if not 50 <= b - a <= 90:
            continue
        travel = P[b, ix["Hips"], :2] - P[a, ix["Hips"], :2]
        speed = float(np.linalg.norm(travel)) / ((b - a) * bvh.dt)
        turn = math.degrees(abs(heading[b] - heading[a]))
        rel = np.swapaxes(bvh.G[a], 1, 2) @ bvh.G[b]
        closure = math.degrees(float(np.arccos(np.clip((np.trace(rel, axis1=1, axis2=2) - 1) / 2, -1, 1)).mean()))
        swerve = math.degrees(math.acos(max(-1, min(1, float(travel @ fwd[a:b].mean(0)) / (np.linalg.norm(travel) + 1e-9)))))
        score = closure + 0.5 * turn + 0.2 * swerve + 25 * max(0.0, 1.1 - speed)
        out.append(dict(start=a, end=b, speed=round(speed, 3), turn=round(turn, 1), closure=round(closure, 2),
                        swerve=round(swerve, 1), score=round(float(score), 2)))
    return sorted(out, key=lambda c: c["score"])


class CycleSource:
    """One gait cycle of a BVH capture as a loop: heading and travel removed, the seam error spread over it.
    Same reading interface as Source."""

    def __init__(self, src):
        d = fetch(src)
        bvh = Bvh(os.path.join(d, next(n for n in src["files"] if n.endswith(".bvh"))))
        self.cycles = gait_cycles(bvh, src["frames"])
        best = self.cycles[0]
        a, b = best["start"], best["end"]
        self.n, self.fps, self.picked = b - a, 1 / bvh.dt, best
        ix = bvh.index
        self.map = src["bones"]
        travel = bvh.P[b, ix["Hips"], :2] - bvh.P[a, ix["Hips"], :2]
        base = math.atan2(travel[0], -travel[1])                        # travel direction becomes -Y
        across = bvh.P[a:b + 1, ix["LeftHip"]] - bvh.P[a:b + 1, ix["RightHip"]]
        yaw = np.unwrap(np.arctan2(across[:, 1], across[:, 0]))
        drift = (yaw[-1] - yaw[0]) * (np.linspace(0, 1, self.n + 1) - 0.5)
        root = bvh.P[a:b + 1, ix["Hips"]]
        line = root[0, :2] + np.linspace(0, 1, self.n + 1)[:, None] * travel
        self.rest = {n: Matrix.Identity(3) for n in self.map}
        self.rest_pos = {n: Vector(bvh.rest[ix[s]]) for n, s in self.map.items()}
        self.rot, self.loc = {}, {}
        for n, s in self.map.items():
            turned = np.stack([yaw_matrix(-(base + drift[k])) @ bvh.G[a + k, ix[s]] for k in range(self.n + 1)])
            qs = [Matrix(m).to_quaternion() for m in turned]
            err = qs[0] @ qs[-1].inverted()
            if err.w < 0:
                err.negate()
            self.rot[n] = [Quaternion().slerp(err, k / self.n) @ q for k, q in enumerate(qs)]
            p = bvh.P[a:b + 1, ix[s]].copy()
            p[:, :2] -= line
            p = np.stack([yaw_matrix(-(base + drift[k])) @ p[k] for k in range(self.n + 1)])
            self.loc[n] = p + np.linspace(0, 1, self.n + 1)[:, None] * (p[0] - p[-1])
            self.world_xy = None
        # feet in the capture's own world, for finding when they stand on the ground
        self.ground = {s: {part: bvh.P[a - 3:b + 4, ix[side + part]] for part in ("Ankle", "Toe")}
                       for s, side in (("l", "Left"), ("r", "Right"))}

    def _k(self, t):
        t %= self.n
        k = int(math.floor(t))
        return k, t - k

    def delta(self, t, n):
        k, u = self._k(t)
        return self.rot[n][k].slerp(self.rot[n][k + 1], u).to_matrix()

    def pos(self, t, n):
        k, u = self._k(t)
        return Vector(self.loc[n][k] * (1 - u) + self.loc[n][k + 1] * u)

    def on_ground(self, t, s):
        """The foot stands: its ankle or its toe is all but still in the capture."""
        k = int(round(t % self.n)) + 3
        for part in ("Ankle", "Toe"):
            p = self.ground[s][part]
            if np.linalg.norm(p[k + 2, :2] - p[k - 2, :2]) * self.fps / 4 < 0.22 and p[k, 2] < p[:, 2].min() + 0.05:
                return True
        return False

    def remove(self):
        pass


class Rig:
    def __init__(self, obj):
        self.obj = obj
        self.bones = obj.data.bones
        self.order = [b.name for b in self.bones]
        self.parent = {b.name: (b.parent.name if b.parent else None) for b in self.bones}
        self.T = {b.name: b.matrix_local.to_3x3().normalized() for b in self.bones}      # rest orientation
        self.H = {b.name: b.head_local.copy() for b in self.bones}
        self.rel = {n: (self.T[p].inverted() @ self.T[n] if p else self.T[n]) for n, p in self.parent.items()}

    def length(self, a, b):
        return (self.H[b] - self.H[a]).length

    def axis(self, n, i):
        return self.T[n].col[i].copy()


def solve_frame(rig, G_in, basis_in):
    """Global orientation of every bone from the ones given; the rest keep their rest relation to the parent."""
    G, basis = {}, {}
    for n in rig.order:
        p = rig.parent[n]
        base = (G[p] @ rig.rel[n]) if p else rig.rel[n]
        if n in G_in:
            G[n] = G_in[n]
            basis[n] = base.inverted() @ G_in[n]
        else:
            basis[n] = basis_in.get(n, Matrix.Identity(3))
            G[n] = base @ basis[n]
    return G, basis


def twist_of(m):
    """Angle of the turn about the bone's own axis (swing-twist decomposition)."""
    q = m.to_quaternion()
    a = 2 * math.atan2(q.y, q.w)
    return (a + math.pi) % (2 * math.pi) - math.pi


# ---------------------------------------------------------------- upper body, shared by walk and idle
def euler_series(source, times, bone):
    out, prev = [], None
    for t in times:
        e = source.delta(t, bone).to_euler("XYZ", prev) if prev else source.delta(t, bone).to_euler("XYZ")
        prev = e
        out.append([e.x, e.y, e.z])
    return np.degrees(np.array(out))


def shaped(series, mean, pp):
    """Keep the source curve, set its mean and its peak-to-peak range."""
    d = series - series.mean()
    r = np.ptp(series)
    return mean + (d * (pp / r) if r > 1e-3 else d * 0)


def arm_angles(source, times, s, side):
    """Source upper arm flexion and abduction in the chest's frame, and elbow flexion, degrees."""
    fl, ab, el = [], [], []
    for t in times:
        inv = source.delta(t, "spine_03").inverted()
        u = (source.pos(t, "lowerarm_" + s) - source.pos(t, "upperarm_" + s)).normalized()
        w = (source.pos(t, "hand_" + s) - source.pos(t, "lowerarm_" + s)).normalized()
        v = inv @ u
        fl.append(math.degrees(math.atan2(-v.y, -v.z)))
        ab.append(math.degrees(math.asin(max(-1, min(1, side * v.x)))))
        el.append(math.degrees(u.angle(w)))
    return np.array(fl), np.array(ab), np.array(el)


def arm_globals(rig, G, D_chest, s, side, flex, abduct, elbow, wrist, curl_open):
    a, f = rad(abduct), rad(flex)
    u = Vector((side * math.sin(a), -math.cos(a) * math.sin(f), -math.cos(a) * math.cos(f)))
    hinge = u.cross(Vector((0, -1, 0))).normalized()
    hinge = Matrix.Rotation(rad(-side * 8), 3, u) @ hinge                 # slight internal turn of the humerus
    fore = Matrix.Rotation(rad(elbow), 3, hinge) @ u
    up, low = "upperarm_" + s, "lowerarm_" + s
    G[up] = D_chest @ frame_of(u, hinge)
    G[low] = D_chest @ frame_of(fore, hinge)
    G["hand_" + s] = G[low] @ rig.rel["hand_" + s] @ rot("X", wrist)


def finger_basis(rig, s, curl_open, close=0.6):
    """Finger rotations: the CURL table (less curl_open), and the rest pose's splay closed towards the middle finger."""
    out = {}
    hand = rig.H["hand_" + s]
    flat = (rig.H["index_01_" + s] - hand).cross(rig.H["pinky_01_" + s] - hand).normalized()   # across the palm
    middle = rig.axis("middle_01_" + s, 1)
    for name in FINGERS:
        chain = ["hand_" + s] + ["%s_%02d_%s" % (name, k, s) for k in (1, 2, 3)]
        for k in (1, 2, 3):
            n, p = chain[k], chain[k - 1]
            d, dp, ax = rig.axis(n, 1), rig.axis(p, 1), rig.axis(n, 0)
            rest_bend = 0.0 if name == "thumb" or k == 1 else math.degrees(math.atan2(ax.dot(dp.cross(d)), dp.dot(d)))
            out[n] = rot("X", CURL[name][k - 1] - rest_bend - (0 if name == "thumb" else curl_open))
            if k == 1 and name not in ("thumb", "middle"):
                a, m = d - flat * d.dot(flat), middle - flat * middle.dot(flat)
                splay = math.atan2(flat.dot(m.cross(a)), m.dot(a))
                T = rig.T[n].to_3x3()
                out[n] = T.inverted() @ Matrix.Rotation(-close * splay, 3, flat) @ T @ out[n]
    return out


def twist_bones(rig, G, basis):
    """Upper arm and thigh twist bones cancel the axial turn; the forearm one takes 55% of the hand's."""
    _, b = solve_frame(rig, G, basis)
    extra = {}
    for s, _side in SIDES:
        for n in ("upperarm_", "thigh_"):
            extra[n + "twist_01_" + s] = rot("Y", -math.degrees(twist_of(b[n + s])))
        extra["lowerarm_twist_01_" + s] = rot("Y", 0.55 * math.degrees(twist_of(b["hand_" + s])))
    return extra


# ---------------------------------------------------------------- legs
class Foot:
    """Shoe vertices of one foot, posed by ankle pitch and toe extension exactly as the two bones skin them."""

    def __init__(self, rig, s, side, toe_out):
        o = next(o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("AV_Shoe")
                 and o.name.split(".")[0].endswith("_" + s.upper()))
        co = np.array([v.co for v in o.data.vertices])
        gi = {g.index: g.name for g in o.vertex_groups}
        wb = np.zeros(len(co))
        for v in o.data.vertices:
            for g in v.groups:
                if gi[g.group] == "ball_" + s:
                    wb[v.index] = g.weight
        self.A0, self.B0 = np.array(rig.H["foot_" + s]), np.array(rig.H["ball_" + s])
        self.co, self.wb = co, wb[:, None]
        d = self.B0 - self.A0
        self.turn = rot("Z", side * toe_out - math.degrees(math.atan2(d[0], -d[1])))
        self.lat = self.turn @ -X                                   # +turn about it lifts the toe

    def orient(self, pitch, toe):
        Df = Matrix.Rotation(rad(pitch), 3, self.lat) @ self.turn
        Db = Matrix.Rotation(rad(pitch + toe), 3, self.lat) @ self.turn
        return Df, Db

    def points(self, pitch, toe):
        """Shoe vertices relative to the ankle."""
        Df, Db = self.orient(pitch, toe)
        f, b = np.array(Df), np.array(Db)
        pf = (self.co - self.A0) @ f.T
        pb = (self.B0 - self.A0) @ f.T + (self.co - self.B0) @ b.T
        return pf * (1 - self.wb) + pb * self.wb

    def ground(self, pitch, toe):
        return float(-self.points(pitch, toe)[:, 2].min())          # ankle height that puts the sole on z = 0


def two_bone(hip, ankle, a, b, forward):
    d = ankle - hip
    L = min(d.length, (a + b) * 0.99995)
    u = d.normalized()
    p = (forward - u * forward.dot(u)).normalized()
    c = max(-1, min(1, (a * a + L * L - b * b) / (2 * a * L)))
    knee = hip + (u * c + p * math.sqrt(1 - c * c)) * a
    n = u.cross(p).normalized()
    return knee, n


def leg_globals(rig, G, s, side, hip, ankle, foot, pitch, toe):
    knee, n = two_bone(hip, ankle, rig.length("thigh_" + s, "calf_" + s), rig.length("calf_" + s, "foot_" + s),
                       rot("Z", side * 5) @ Vector((0, -1, 0)))
    G["thigh_" + s] = frame_of(knee - hip, n)
    G["calf_" + s] = frame_of(ankle - knee, -n)
    Df, Db = foot.orient(pitch, toe)
    G["foot_" + s] = Df @ rig.T["foot_" + s]
    G["ball_" + s] = Db @ rig.T["ball_" + s]


WALK_WRIST, WALK_CURL = 8.0, 12.0      # wrist flexion and extra finger curl of the swinging hands, degrees
WALK = dict(bend=3, lift=0.4, knee_w=0.9, back=0.006, bob=40, low=1, bob_w=0.1, reach=6.5, dorsi=5)

# ankle pitch of the foot over one cycle (toe up positive): one periodic curve, so nothing kinks at the events
PITCH = [(0, 19), (2, 10), (4, 2), (5.5, 0), (9, 0), (10.7, -8), (12.3, -19), (14, -25), (17, -34), (19.5, -60), (21.7, -62), (23.3, -60), (27, -35), (30, -7), (32.5, 16)]


def pitch_at(t, period=34):
    keys = [(k + d * period, v) for d in (-1, 0, 1) for k, v in PITCH]
    # rounded corners: a short Gaussian window over the keyed curve
    ws = [(o / 2, math.exp(-((o / 2) ** 2) / 2)) for o in range(-4, 5)]
    return sum(w * curve(keys, t % period + o) for o, w in ws) / sum(w for _, w in ws)


# knee flexion of the leading leg over one step: loading wave, soft extension through mid stance
KNEE = [(0, 2), (4, 5), (10, -3), (13, 0), (17, 8)]


def smooth_pelvis(rig, N, legs, start):
    bend_w, lift_w = WALK["bend"], WALK["lift"]
    """Pelvis height per frame (one period per step), least squares: the leading knee follows KNEE, no knee has
    a corner, no leg is asked to reach past 8 degrees of flexion. legs[side][frame] = (hip offset, ankle, sway, foot pitch).
    Ankle dorsiflexion (shin lean plus foot pitch) is held under 11 degrees."""
    half = N // 2
    y0 = rig.H["pelvis"].y
    a = rig.length("thigh_l", "calf_l")
    b = rig.length("calf_l", "foot_l")
    off = np.array([[tuple(k[0]) for k in leg] for leg in legs])
    ank = np.array([[tuple(k[1]) for k in leg] for leg in legs])
    sway = np.array([[k[2] for k in leg] for leg in legs])
    pitch = np.array([[k[3] for k in leg] for leg in legs])
    reach = math.sqrt(a * a + b * b + 2 * a * b * math.cos(rad(WALK["reach"])))
    target = np.array([curve(KNEE, f % half) for f in range(N)])
    lead = np.array([(f % N < half, f % N >= half) for f in range(N)]).T

    def residual(z):
        zz = np.tile(z, 2)
        d = off + np.stack([sway, np.full_like(sway, y0), np.tile(zz, (2, 1))], 2) - ank
        L = np.linalg.norm(d, axis=2)
        flex = np.degrees(np.arccos(np.clip((L * L - a * a - b * b) / (2 * a * b), -1, 1)))
        behind = np.arctan2(d[..., 1] * -1, d[..., 2])                  # d runs ankle -> hip
        inner = np.arccos(np.clip((b * b + L * L - a * a) / (2 * b * L), -1, 1))
        dorsi = pitch + np.degrees(behind + inner)
        bend = np.roll(flex, -1, 1) - 2 * flex + np.roll(flex, 1, 1)
        lift = (np.roll(z, -1) - 2 * z + np.roll(z, 1)) * 1000
        return np.concatenate([((flex - target) * lead).ravel() * WALK["knee_w"], bend.ravel() * bend_w, lift * lift_w,
                               np.maximum(L - reach, 0).ravel() * 20000,
                               np.maximum(dorsi - WALK["dorsi"], 0).ravel() * 4,
                               # the rise and fall of the trunk: lowest just after each strike, highest at mid stance
                               ((z - z.mean()) * 1000 + WALK["bob"] / 2 * np.cos(2 * math.pi * (np.arange(half) - WALK["low"])
                                                                                / half)) * WALK["bob_w"]])

    # the height is a mean plus three harmonics of the step, so the trunk cannot shake whatever the body is
    t = np.arange(half) * 2 * math.pi / half
    basis = np.stack([np.ones(half)] + [f(k * t) for k in (1, 2, 3) for f in (np.cos, np.sin)], 1)
    c = np.zeros(basis.shape[1])
    c[0] = start
    damping = 1.0
    for _ in range(80):
        r = residual(basis @ c)
        J = np.stack([(residual(basis @ (c + 1e-5 * e)) - r) / 1e-5 for e in np.eye(len(c))], 1)
        step = np.linalg.solve(J.T @ J + damping * 1e2 * np.eye(len(c)), -J.T @ r)
        if np.sum(residual(basis @ (c + step)) ** 2) < np.sum(r ** 2):
            c, damping = c + step, damping / 3
        else:
            damping *= 4
    z = basis @ c
    return np.tile(z, 2)


def walk_feet(rig, source, s0, feet, speed, frames):
    """Left ankle path over one cycle (belt moves +Y): rolling stance, then the source's swing arc."""
    foot = feet["l"]
    v = speed / FPS
    toe_off = 21.08

    def pose(t):
        pitch = pitch_at(t)
        return pitch, 34 * math.tanh(max(-pitch, 0) / 34)

    # no-slip rolling, frame by frame: the sole vertices touching the floor move exactly with the belt
    def step(a, b):
        pa, pb = foot.points(*pose(a)), foot.points(*pose(b))
        pa[:, 2] += foot.ground(*pose(a))
        pb[:, 2] += foot.ground(*pose(b))
        h = (pa[:, 2] + pb[:, 2]) / 2
        near = h <= h.min() + 0.002
        return np.array((0.0, v * (b - a))) - np.median((pb - pa)[near][:, :2], axis=0)

    ts = np.array(list(range(22)) + [toe_off])
    path = np.cumsum([(0.0, 0.0)] + [step(a, b) for a, b in zip(ts[:-1], ts[1:])], axis=0)
    path[:, 0] -= path[:, 0].mean()                # sideways: the foot rolls along its toed-out axis
    x, y = path[:, 0], path[:, 1]

    z0, z1 = foot.ground(*pose(toe_off)), foot.ground(*pose(0))
    y0, y1 = y[-1], y[0]
    m0, m1 = (y[21] - y[19]) / 2, y[1] - y[0]
    n0 = (foot.ground(*pose(toe_off)) - foot.ground(*pose(toe_off - 1.5))) / 1.5
    n1 = foot.ground(*pose(1)) - foot.ground(*pose(0))
    T = frames - toe_off
    # height arc of the source's swing, normalised to 0 at both ends and 1 at its peak
    rel = [source.pos(s0 + f * source.n / frames, "foot_l").z for f in np.linspace(toe_off, frames, 40)]
    arc = np.array(rel) - np.linspace(rel[0], rel[-1], 40)
    arc = np.clip(arc / arc.max(), 0, None)

    def hermite(u, p0, p1, v0, v1):
        u2, u3 = u * u, u * u * u
        return ((2 * u3 - 3 * u2 + 1) * p0 + (u3 - 2 * u2 + u) * T * v0 + (-2 * u3 + 3 * u2) * p1
                + (u3 - u2) * T * v1)

    def quintic(u, p0, p1, v0, v1):
        """Hermite with zero acceleration at both ends: lands and leaves without a jolt."""
        u3, u4, u5 = u ** 3, u ** 4, u ** 5
        return (p0 * (1 - 10 * u3 + 15 * u4 - 6 * u5) + p1 * (10 * u3 - 15 * u4 + 6 * u5)
                + T * v0 * (u - 6 * u3 + 8 * u4 - 3 * u5) + T * v1 * (-4 * u3 + 7 * u4 - 3 * u5))

    def swing(t, lift):
        u = (t - toe_off) / T
        a = float(np.interp(u, np.linspace(0, 1, 40), arc))
        yy = quintic(u, y0, y1, 0.75 * m0, 0.75 * m1)
        zz = hermite(u, z0, z1, n0, n1) + lift * a * math.sin(math.pi * u)
        pitch = pitch_at(t)
        return yy, zz, pitch, pose(toe_off)[1] * (1 - smooth(u / 0.5))

    def side_shift(t):
        u = (t - toe_off) / T
        return hermite(u, x[-1], x[0], (x[21] - x[19]) / 2, x[1] - x[0])

    lift = 0.02
    while lift < 0.25:                      # smallest arc that clears the floor by 18 mm in mid swing
        clear = min(swing(t, lift)[1] - foot.ground(*swing(t, lift)[2:])
                    for t in np.linspace(toe_off + 0.3 * T, toe_off + 0.7 * T, 12))
        if clear >= 0.018:
            break
        lift += 0.004

    def at(t):
        t %= frames
        if t <= toe_off:
            pitch, toe = pose(t)
            return float(np.interp(t, ts, y)), foot.ground(pitch, toe), pitch, toe, float(np.interp(t, ts, x))
        yy, zz, pitch, toe = swing(t, lift)
        u = (t - toe_off) / T
        low = foot.ground(pitch, toe) + 0.012 * math.sin(math.pi * u)
        k = 0.012 * math.sin(math.pi * u)                        # soft maximum: no kink where the floor takes over
        return yy, (zz + low + math.sqrt((zz - low) ** 2 + k * k)) / 2, pitch, toe, side_shift(t)
    return at


# ---------------------------------------------------------------- walk
def build_walk(rig, source, c):
    N = c["frames"]
    ahead = [source.pos(t, "foot_l").y - source.pos(t, "pelvis").y for t in range(source.n)]
    s0 = float(np.argmin(ahead)) + 1.0                    # left heel strike: just after the foot is furthest forward
    times = [s0 + f * source.n / N for f in range(N)]
    feet = {s: Foot(rig, s, side, 7) for s, side in SIDES}
    path = walk_feet(rig, source, s0, feet, c["speed"], N)

    E = {n: euler_series(source, times, n) for n in ("pelvis", "spine_03", "head")}
    # The library clip turns hips and chest together and drops the hip late. Gait needs them opposed (left hip
    # forward at left heel strike) and the swing side lowest just after toe-off: mirror the yaw, advance the roll.
    pel = np.stack([shaped(E["pelvis"][:, 0], 2.0, 2.0), np.roll(shaped(E["pelvis"][:, 1], 0.0, 9.0), -9),
                    -shaped(E["pelvis"][:, 2], 0.0, 9.0)], 1)
    chest = np.stack([shaped(E["spine_03"][:, 0], 1.0, 2.0), shaped(E["spine_03"][:, 1], 0.0, 2.5),
                      shaped(E["spine_03"][:, 2], 0.0, 13.0)], 1)
    head = np.stack([shaped(E["head"][:, 0], 1.0, 1.5), shaped(E["head"][:, 1], 0.0, 1.0),
                     0.14 * chest[:, 2]], 1)
    arms = {}
    for s, side in SIDES:
        fl, ab, el = arm_angles(source, times, s, side)
        k = 1.0 if s == "l" else 0.9
        arms[s] = (shaped(fl, 1.0, 32.0 * k), shaped(ab, 11.0 if s == "l" else 12.0, 3.0),
                   shaped(el, 20.0 if s == "l" else 19.5, 10.0 * k))

    sway = [0.0175 * math.sin(2 * math.pi * (f - 2) / N) for f in range(N)]
    hip0 = {s: rig.H["thigh_" + s] - rig.H["pelvis"] for s, _ in SIDES}

    def euler(v):
        return (Matrix.Rotation(rad(v[2]), 3, "Z") @ Matrix.Rotation(rad(v[1]), 3, "Y")
                @ Matrix.Rotation(rad(v[0]), 3, "X"))

    def ankle(s, side, f, shift):
        yy, zz, pitch, toe, xx = path(f if s == "l" else f - N / 2)
        return Vector((side * (0.052 + xx), rig.H["pelvis"].y + yy + shift, zz)), pitch, toe

    half = N // 2
    # the belt offset that keeps both legs within reach with the pelvis highest
    shift0 = -float(np.mean([path(f)[0] for f in np.linspace(0, 21, 22)]))

    def allowed(shift):
        best = 9.0
        for f in range(N):
            for s, side in SIDES:
                a, b = rig.length("thigh_" + s, "calf_" + s), rig.length("calf_" + s, "foot_" + s)
                L = math.sqrt(a * a + b * b + 2 * a * b * math.cos(rad(10)))
                A, _, _ = ankle(s, side, f, shift)
                off = euler(pel[f]) @ hip0[s]
                dx, dy = sway[f] + off.x - A.x, rig.H["pelvis"].y + off.y - A.y
                best = min(best, A.z + math.sqrt(max(L * L - dx * dx - dy * dy, 0.01)) - off.z)
        return best

    shift = max(np.arange(shift0 - 0.12, shift0 + 0.12, 0.006), key=allowed) - WALK["back"]
    heights = smooth_pelvis(rig, N, [[(euler(pel[f]) @ hip0[s], ankle(s, side, f, shift)[0], sway[f],
                                       ankle(s, side, f, shift)[1])
                                      for f in range(N)] for s, side in SIDES], allowed(shift))

    frames, knees = [], {"l": [], "r": []}
    for f in range(N):
        G, basis = {}, {}
        D = euler(pel[f])
        G["pelvis"] = D @ rig.T["pelvis"]
        for n, w in (("spine_01", 1 / 3), ("spine_02", 2 / 3), ("spine_03", 1.0)):
            G[n] = euler(pel[f] * (1 - w) + chest[f] * w) @ rig.T[n]
        for n, w in (("neck_01", 0.4), ("neck_02", 0.7), ("head", 1.0)):
            G[n] = euler(chest[f] * (1 - w) + head[f] * w) @ rig.T[n]
        Dc = euler(chest[f])
        for s, side in SIDES:
            G["clavicle_" + s] = Dc @ rig.T["clavicle_" + s]
            fl, ab, el = arms[s]
            arm_globals(rig, G, Dc, s, side, fl[f], ab[f], el[f], WALK_WRIST, 0)
            basis.update(finger_basis(rig, s, -WALK_CURL))
        P = Vector((sway[f], rig.H["pelvis"].y, heights[f]))
        for s, side in SIDES:
            A, pitch, toe = ankle(s, side, f, shift)
            leg_globals(rig, G, s, side, P + D @ hip0[s], A, feet[s], pitch, toe)
        basis.update(twist_bones(rig, G, basis))
        frames.append((solve_frame(rig, G, basis)[1], P))
    contacts = [{"part": "foot_l", "from": 0, "to": 21}, {"part": "foot_r", "from": 17, "to": 4}]
    notes = {"source_phase_frame": s0, "pelvis_height_mm": round(float(np.mean(heights)) * 1000, 1),
             "bob_mm": round(float(np.ptp(heights)) * 1000, 1)}
    return frames, contacts, notes


# ---------------------------------------------------------------- walk from motion capture
def build_mocap_walk(rig, source, c):
    """A captured cycle as it is: foot pitch, toe bend, ankle path, pelvis height, sway and rotation, torso and
    arm swing, both sides separately. IK only keeps the soles on the belt; the stride and a few ranges are scaled."""
    N = c["frames"]
    times = [f * source.n / N for f in range(N)]
    feet = {s: Foot(rig, s, side, 7) for s, side in SIDES}
    v = c["speed"] / FPS

    def leg(pos, s):
        return (pos["thigh_" + s] - pos["calf_" + s]).length + (pos["calf_" + s] - pos["foot_" + s]).length

    leg_scale = leg(rig.H, "l") / leg(source.rest_pos, "l")
    captured_speed = source.picked["speed"]
    # fore-aft scale that turns the captured stride into speed x duration of the clip
    stride_scale = (c["speed"] * N / FPS) / (captured_speed * source.n / source.fps)

    def pitch_of(t, bone):
        d = source.delta(t, bone) @ Vector((0, -1, 0))
        return math.degrees(math.atan2(d.z, math.hypot(d.x, d.y)))

    def foot_angles(f, s):
        t = f * source.n / N
        if s in events:                                  # layered: the heel leaves the ground earlier than captured
            phase = (f - events[s][0]) % N
            t += c.get("heel_lead", 0.0) * smooth((phase - 9) / 5) * (1 - smooth((phase - 16) / 5)) * source.n / N
        pitch = pitch_of(t, "foot_" + s)
        toe = max(0.0, pitch_of(t, "ball_" + s) - pitch)
        if pitch > 0:
            pitch *= c.get("strike_scale", 1.0)
        return pitch, toe

    def captured(f, s):
        t = f * source.n / N
        a, p = source.pos(t, "foot_" + s), source.pos(t, "pelvis")
        return np.array((a.x, (a.y - p.y) * stride_scale, a.z * leg_scale))

    # events, in output frames: a strike is the ankle furthest ahead, toe-off the last frame the foot still stands
    events = {}
    for s, _ in SIDES:
        fine = np.arange(0, N, 0.25)
        strike = float(fine[np.argmin([captured(f, s)[1] for f in fine])]) + c.get("strike_delay", 0.0)
        off = strike + 0.45 * N
        while off < strike + 0.75 * N and source.on_ground((off + 0.25) * source.n / N, s):
            off += 0.25
        events[s] = (strike, strike + c["stance"] if c.get("stance") else off)

    def euler(e):
        return (Matrix.Rotation(rad(e[2]), 3, "Z") @ Matrix.Rotation(rad(e[1]), 3, "Y")
                @ Matrix.Rotation(rad(e[0]), 3, "X"))

    hip0 = {s: rig.H["thigh_" + s] - rig.H["pelvis"] for s, _ in SIDES}
    pel = euler_series(source, times, "pelvis")
    pel[:, 1:] -= pel[:, 1:].mean(0)

    paths = {}
    for s, side in SIDES:
        foot, (strike, off) = feet[s], events[s]
        # the captured ankle keeps its distance from the hip joint, which the two skeletons place differently
        hip_y = float(np.mean([(euler(pel[f]) @ hip0[s]).y - (source.pos(t, "thigh_" + s).y - source.pos(t, "pelvis").y)
                               * leg_scale for f, t in enumerate(times)]))

        def world(f, foot=foot, s=s):
            pitch, toe = foot_angles(f, s)
            pts = foot.points(pitch, toe)
            pts[:, 2] += foot.ground(pitch, toe)
            return pts

        ts = np.linspace(strike, off, int(math.ceil(off - strike)) + 1)
        path = [np.zeros(2)]
        for a, b in zip(ts[:-1], ts[1:]):                   # no slip: what touches the floor moves with the belt
            pa, pb = world(a), world(b)
            h = (pa[:, 2] + pb[:, 2]) / 2
            near = h <= h.min() + 0.002
            path.append(path[-1] + np.array((0.0, v * (b - a))) - np.median((pb - pa)[near][:, :2], axis=0))
        path = np.array(path)
        cap = np.array([captured(f, s) for f in ts])
        x_shift = side * c["half_width"] - float(path[:, 0].mean())
        y_shift = float((cap[:, 1] - path[:, 1]).mean()) + hip_y + c.get("foot_back", 0.0)
        path += (x_shift, y_shift)
        x_capture_mean = float(cap[:, 0].mean())

        def ground_at(f, foot=foot, s=s):
            return foot.ground(*foot_angles(f, s))

        def joins(f, off_cap=captured(off, s), on_cap=captured(strike + N, s), path=path, strike=strike,
                  off=off, hip_y=hip_y, side=side, mean=x_capture_mean, ground_at=ground_at):
            """Offsets that make the captured swing start and end exactly on the stance path."""
            start = np.array((path[-1, 0] - (off_cap[0] - mean + side * c["half_width"]),
                              path[-1, 1] - off_cap[1] - hip_y, ground_at(off) - off_cap[2]))
            end = np.array((path[0, 0] - (on_cap[0] - mean + side * c["half_width"]),
                            path[0, 1] - on_cap[1] - hip_y, ground_at(strike) - on_cap[2]))
            u = (f - off) / (strike + N - off)
            return start + (end - start) * smooth(u)

        def joined(f, s=s, side=side, mean=x_capture_mean, joins=joins, hip_y=hip_y):
            cap = captured(f, s)
            return np.array((cap[0] - mean + side * c["half_width"], cap[1] + hip_y, cap[2])) + joins(f)

        def at(f, s=s, joined=joined, side=side, strike=strike, off=off, ts=ts, path=path, mean=x_capture_mean,
               joins=joins, ground_at=ground_at, hip_y=hip_y):
            f = (f - strike) % N + strike
            pitch, toe = foot_angles(f, s)
            if f <= off:
                return (float(np.interp(f, ts, path[:, 0])), float(np.interp(f, ts, path[:, 1])),
                        ground_at(f), pitch, toe)
            cap = captured(f, s)
            x, y, z = np.array((cap[0] - mean + side * c["half_width"], cap[1] + hip_y, cap[2])) + joins(f)
            T = strike + N - off
            u = (f - off) / T
            # arrive at and leave the floor moving with the belt (swing-leg retraction), in the first and last frames
            out, back = v - (joined(off + 0.5) - joined(off))[1] * 2, v - (joined(strike + N) - joined(strike + N - 0.5))[1] * 2
            y += c["retract"] * T * (out * u * (1 - u) ** 7 + back * (u ** 8 - u ** 7))
            low = ground_at(f) + 0.012 * math.sin(math.pi * u)
            k = 0.012 * math.sin(math.pi * u)                # soft maximum with the floor clearance
            z = low + (z - low) * (1 - c["swing_drop"] * math.sin(math.pi * u) ** 2)
            return x, y, (z + low + math.sqrt((z - low) ** 2 + k * k)) / 2, pitch, toe
        paths[s] = at

    E = {n: euler_series(source, times, n) for n in ("pelvis", "spine_03", "head")}
    for n in E:
        E[n][:, 1:] -= E[n][:, 1:].mean(0)                   # no net lean to a side or turn away from travel
    chest, head = E["spine_03"], E["head"]
    arms = {}
    for s, side in SIDES:
        fl, ab, el = arm_angles(source, times, s, side)
        k = 1.0 if s == "l" else 0.9
        arms[s] = (shaped(fl, c["arm_mean"], c["arm_pp"] * k), shaped(ab, 11.0 if s == "l" else 12.0, 3.0),
                   shaped(el, 22.0 if s == "l" else 21.0, 15.0 * k))

    cap_x = np.array([source.pos(t, "pelvis").x for t in times])
    sway = shaped(cap_x, 0.0, c["sway_pp"])
    cap_z = np.array([source.pos(t, "pelvis").z for t in times]) * leg_scale
    cap_z = (cap_z + np.interp((np.arange(N) + N / 2) % N, np.arange(N), cap_z, period=N)) / 2    # same both steps
    cap_z = np.interp((np.arange(N) + c["bob_advance"]) % N, np.arange(N), cap_z, period=N)
    bob = shaped(cap_z, 0.0, c["bob"] if c.get("bob") else float(np.ptp(cap_z)))
    # the pelvis keeps the captured shape, as high as the legs allow
    height = 9.0
    for f in range(N):
        for s, side in SIDES:
            a, b = rig.length("thigh_" + s, "calf_" + s), rig.length("calf_" + s, "foot_" + s)
            L = math.sqrt(a * a + b * b + 2 * a * b * math.cos(rad(c["min_knee"])))
            x, y, z, _, _ = paths[s](f)
            off = euler(pel[f]) @ hip0[s]
            dx, dy = sway[f] + off.x - x, off.y - y
            height = min(height, z + math.sqrt(max(L * L - dx * dx - dy * dy, 0.01)) - off.z - bob[f])
    heights = height + bob

    frames, knees = [], {"l": [], "r": []}
    for f in range(N):
        G, basis = {}, {}
        D = euler(pel[f])
        G["pelvis"] = D @ rig.T["pelvis"]
        for n, w in (("spine_01", 1 / 3), ("spine_02", 2 / 3), ("spine_03", 1.0)):
            G[n] = euler(pel[f] * (1 - w) + chest[f] * w) @ rig.T[n]
        for n, w in (("neck_01", 0.4), ("neck_02", 0.7), ("head", 1.0)):
            G[n] = euler(chest[f] * (1 - w) + head[f] * w) @ rig.T[n]
        Dc = euler(chest[f])
        for s, side in SIDES:
            G["clavicle_" + s] = Dc @ rig.T["clavicle_" + s]
            fl, ab, el = arms[s]
            arm_globals(rig, G, Dc, s, side, fl[f], ab[f], el[f], 4, 0)
            basis.update(finger_basis(rig, s, 0))
        P = Vector((sway[f], rig.H["pelvis"].y, heights[f]))
        for s, side in SIDES:
            x, y, z, pitch, toe = paths[s](f)
            thigh, shin = rig.length("thigh_" + s, "calf_" + s), rig.length("calf_" + s, "foot_" + s)
            d = (Vector((x, rig.H["pelvis"].y + y, z)) - P - D @ hip0[s]).length
            knees[s].append(math.degrees(math.acos(max(-1, min(1, (d * d - thigh ** 2 - shin ** 2) / (2 * thigh * shin))))))
            leg_globals(rig, G, s, side, P + D @ hip0[s], Vector((x, rig.H["pelvis"].y + y, z)), feet[s], pitch, toe)
        basis.update(twist_bones(rig, G, basis))
        frames.append((solve_frame(rig, G, basis)[1], P))
    contacts = [{"part": "foot_" + s, "from": int(math.ceil(events[s][0])) % N, "to": int(events[s][1]) % N}
                for s, _ in SIDES]
    notes = {"capture_cycle": source.picked, "stride_scale": round(stride_scale, 3),
             "events": {s: [round(e % N, 2) for e in events[s]] for s in events},
             "knee": {s: [round(k, 1) for k in v] for s, v in knees.items()},
             "pelvis_height_mm": round(float(np.mean(heights)) * 1000, 1),
             "bob_mm": round(float(np.ptp(heights)) * 1000, 1)}
    return frames, contacts, notes


# ---------------------------------------------------------------- the captured walk at its own speed
def capture_fk(rig, source, c):
    """The capture on AV_Rig by rotations alone: limbs take the captured bone directions, trunk, head and feet the
    captured turns from the T-pose. Only the sizes are the rig's. Returns per frame (G, pelvis position) and the scale."""
    N = c["frames"]
    A = {}
    for s, _ in SIDES:
        for a, b in (("upperarm", "lowerarm"), ("lowerarm", "hand"), ("thigh", "calf"), ("calf", "foot")):
            n, m = "%s_%s" % (a, s), "%s_%s" % (b, s)
            to = (rig.H[m] - rig.H[n]).normalized()
            frm = (source.rest_pos[m] - source.rest_pos[n]).normalized()
            A[n] = frm.rotation_difference(to).inverted().to_matrix()
        A["hand_" + s] = A["lowerarm_" + s]

    def leg(pos):
        return (pos["thigh_l"] - pos["calf_l"]).length + (pos["calf_l"] - pos["foot_l"]).length

    scale = leg(rig.H) / leg(source.rest_pos)
    times = [f * source.n / N for f in range(N)]
    hips = np.array([source.pos(t, "pelvis") for t in times]) * scale
    centre = np.array((hips[:, 0].mean(), hips[:, 1].mean() - rig.H["pelvis"].y, 0.0))     # in place: a constant only
    out = []
    for f, t in enumerate(times):
        G = {n: source.delta(t, n) @ A.get(n, Matrix.Identity(3)) @ rig.T[n] for n in source.map}
        out.append((G, Vector(hips[f] - centre)))
    return out, scale


def build_capture(rig, source, c):
    """capture_fk plus the least that makes the feet hold the floor: one pelvis height offset, and leg IK that moves
    each ankle to a no-slip stance. The correction in swing is blended between stances; foot rotation, trunk, arms and
    timing stay as captured."""
    N = c["frames"]
    fk, scale = capture_fk(rig, source, c)
    for G, _ in fk:                        # this body is wider than the actor's: a constant outward turn clears it
        for s, side in SIDES:
            out = Matrix.Rotation(rad(-side * c.get("arm_clear", 0.0)), 3,
                                  (G["spine_03"] @ rig.T["spine_03"].inverted()) @ Vector((0, 1, 0)))
            for n in ("upperarm_", "lowerarm_", "hand_"):
                G[n + s] = out @ G[n + s]
    speed = source.picked["speed"] * scale
    c["speed"] = round(speed, 3)
    v = c["speed"] / FPS
    tune = c.get("tune", {})
    feet = {s: Foot(rig, s, side, 0) for s, side in SIDES}
    offset = {}
    for n in rig.order:
        p = rig.parent[n]
        if p:
            offset[n] = rig.T[p].to_3x3().inverted() @ (rig.H[n] - rig.H[p])

    ankles, hips, knees, soles, G_full = {"l": [], "r": []}, {"l": [], "r": []}, {"l": [], "r": []}, {"l": [], "r": []}, []
    for G, P in fk:
        full = solve_frame(rig, G, {})[0]
        pos = {"pelvis": P}
        for n in rig.order:
            par = rig.parent[n]
            if par in pos:
                pos[n] = pos[par] + full[par] @ offset[n]
        G_full.append(full)
        for s, _ in SIDES:
            foot = feet[s]
            Df = np.array(full["foot_" + s] @ rig.T["foot_" + s].inverted())
            Db = np.array(full["ball_" + s] @ rig.T["ball_" + s].inverted())
            pf = (foot.co - foot.A0) @ Df.T
            pb = (foot.B0 - foot.A0) @ Df.T + (foot.co - foot.B0) @ Db.T
            soles[s].append(pf * (1 - foot.wb) + pb * foot.wb)            # shoe vertices about the ankle
            ankles[s].append(np.array(pos["foot_" + s]))
            knees[s].append(pos["calf_" + s])
            hips[s].append(pos["thigh_" + s])
    ankles = {s: np.array(a) for s, a in ankles.items()}
    low = {s: np.array([-p[:, 2].min() for p in soles[s]]) for s in "lr"}     # ankle height that puts the sole down

    # contact: the lowest sole point is near the floor and moves with the belt
    contact = {}
    for s, _ in SIDES:
        height = ankles[s][:, 2] - low[s]
        floor = np.percentile(height, 25)
        slip = np.zeros(N)
        for f in range(N):
            world = [ankles[s][(f + d) % N] + soles[s][(f + d) % N] for d in (-1, 1)]
            near = soles[s][f][:, 2] <= soles[s][f][:, 2].min() + 0.004
            step = np.median((world[1] - world[0])[near], axis=0) / 2
            slip[f] = math.hypot(step[0], step[1] - v)
        on = (height < floor + tune.get("h_thr", 0.025)) & (slip * FPS < tune.get("v_thr", 0.35))
        for f in range(N):                                             # close one-frame holes
            on[f] = on[f] or (on[(f - 1) % N] and on[(f + 1) % N])
        runs = []
        for f in range(N):
            if on[f] and not on[(f - 1) % N]:
                e = f
                while on[(e + 1) % N] and e - f < N - 2:
                    e += 1
                runs.append((e - f, f, e))
        _, a, b = max(runs)
        a += int(tune.get("start_" + s, 0))
        b += int(tune.get("end_" + s, 0))
        contact[s] = (a % N, a % N + (b - a) % N)

    # one height offset for the whole clip: the median of what the stance soles are off the floor
    off = [ankles[s][f % N, 2] - low[s][f % N] for s in "lr" for f in range(contact[s][0], contact[s][1] + 1)]
    captured_ankles = ankles
    dz = median = -float(np.median(off))
    for attempt in range(2):
        ankles = {s: a + (0.0, 0.0, dz) for s, a in captured_ankles.items()}
        wanted = {}
        for s, _ in SIDES:
            a, b = contact[s]
            path = [np.zeros(2)]
            clash = []                      # frames where the vertices on the floor move further apart than xy can fix
            for f in range(a, b):                                    # no slip: what touches the floor moves with the belt
                pa, pb = soles[s][f % N], soles[s][(f + 1) % N]
                h = (pa[:, 2] - pa[:, 2].min() + pb[:, 2] - pb[:, 2].min()) / 2
                move = (pb - pa)[h <= h.min() + 0.002]
                move = np.median(move[:, :2], axis=0)                     # what the sole as a whole does
                each = (pb - pa)[np.maximum(pa[:, 2] - pa[:, 2].min(), pb[:, 2] - pb[:, 2].min()) < 0.002][:, :2]
                if len(each):                                              # and no single vertex on the floor slides
                    lo, hi = each.max(0) - 0.0018, each.min(0) + 0.0018
                    if (lo > hi).any() or (np.abs(np.clip(move, lo, hi) - move) > 0.0018).any():
                        clash.append(f % N)                 # keep the whole sole's motion, the vertices come up
                    else:
                        move = np.clip(move, lo, hi)
                path.append(path[-1] + np.array((0.0, v)) - move)
            path = np.array(path)
            fkxy = np.array([ankles[s][f % N, :2] for f in range(a, b + 1)])
            path += (fkxy - path).mean(0) + (tune.get("x_" + s, 0.0), tune.get("y_" + s, 0.0))
            C = np.full((N, 3), np.nan)
            for k, f in enumerate(range(a, b + 1)):
                i = f % N
                C[i, :2] = path[k] - ankles[s][i, :2]
                C[i, 2] = low[s][i] - ankles[s][i, 2]
            # swing: carry the offset from toe-off to the next contact, velocity kept at both ends
            c0, c1 = C[b % N], C[a % N]
            m0, m1 = c0 - C[(b - 1) % N], C[(a + 1) % N] - c1
            T = a + N - b
            ease = tune.get("ease", 0.5)
            for k in range(1, T):
                u = k / T
                u2, u3 = u * u, u * u * u
                C[(b + k) % N] = ((2 * u3 - 3 * u2 + 1) * c0 + (u3 - 2 * u2 + u) * T * m0 * ease
                                  + (-2 * u3 + 3 * u2) * c1 + (u3 - u2) * T * m1 * ease)
            want = ankles[s] + C
            k = 0.004                                                      # soft floor: no sole under the ground
            floor = low[s]
            want[:, 2] = (want[:, 2] + floor + np.sqrt((want[:, 2] - floor) ** 2 + np.where(
                (np.arange(N) - a) % N <= b - a, 0.0, k * k))) / 2
            for f in clash:                  # those come up by a hair instead, out of the floor's reach
                for d, w in ((-1, 0.4), (0, 1.0), (1, 1.0), (2, 0.4)):
                    i = (f + d) % N
                    want[i, 2] = max(want[i, 2], floor[i] + w * tune.get("lift", 0.0015))
            wanted[s] = want
        if attempt == 0:          # no stance ankle may be out of the leg's reach: lower the pelvis as far as that needs
            for s in "lr":
                reach = (rig.length("thigh_" + s, "calf_" + s) + rig.length("calf_" + s, "foot_" + s)) * 0.9998
                for f in range(contact[s][0], contact[s][1] + 1):
                    i = f % N
                    across = math.hypot(*(wanted[s][i, :2] - np.array(hips[s][i])[:2]))
                    dz = min(dz, wanted[s][i, 2] + math.sqrt(max(reach ** 2 - across ** 2, 0.01)) - hips[s][i].z)
            # how much of that drop to take: the rest is a sole a few mm short of the floor at the ends of stance
            dz = median + tune.get("reach", 1.0) * (dz - median) + tune.get("dz", 0.0)

    frames, dev_knee, dev_hip, moved = [], [], [], []
    for f, (G0, P0) in enumerate(fk):
        G = dict(G0)
        P = P0 + Vector((0, 0, dz))
        for s, _ in SIDES:
            full = G_full[f]
            hip = hips[s][f] + Vector((0, 0, dz))
            knee0 = knees[s][f] + Vector((0, 0, dz))
            ankle0 = Vector(ankles[s][f])
            ankle = Vector(wanted[s][f])
            upper, lower = rig.length("thigh_" + s, "calf_" + s), rig.length("calf_" + s, "foot_" + s)
            line = (ankle0 - knee0) + (knee0 - hip)
            bend = (knee0 - hip) - line * ((knee0 - hip).dot(line) / line.length_squared)
            bend += Vector((0, -0.004, 0))                    # a straight captured leg still has a front
            bend = line.rotation_difference(ankle - hip) @ bend
            r = (ankle - hip).length / (upper + lower)
            r0, r1 = 0.990, 0.9995               # ease into full extension: a clamped leg locks straight and then snaps
            if r > r0:
                ankle = hip + (ankle - hip) * ((r0 + (r1 - r0) * math.tanh((r - r0) / (r1 - r0))) / r)
            knee, _ = two_bone(hip, ankle, upper, lower, bend)                  # bends the way it was captured
            ankle = knee + (ankle - knee).normalized() * lower
            d0, d1 = (knee0 - hip).normalized(), (knee - hip).normalized()
            s0, s1 = (ankle0 - knee0).normalized(), (ankle - knee).normalized()
            G["thigh_" + s] = d0.rotation_difference(d1).to_matrix() @ full["thigh_" + s]      # twist kept
            G["calf_" + s] = s0.rotation_difference(s1).to_matrix() @ full["calf_" + s]
            dev_knee.append(math.degrees(d1.angle(s1) - d0.angle(s0)))
            dev_hip.append(math.degrees(d0.angle(d1)))
            moved.append((ankle - ankle0).length * 1000)
        basis = {}
        for s, _ in SIDES:
            basis.update(finger_basis(rig, s, -WALK_CURL))
        basis.update(twist_bones(rig, G, basis))
        frames.append((solve_frame(rig, G, basis)[1], P))
    contacts = [{"part": "foot_" + s, "from": contact[s][0] % N, "to": contact[s][1] % N} for s, _ in SIDES]
    notes = {"capture_cycle": source.picked, "leg_scale": round(scale, 4), "speed_mps": c["speed"],
             "stride_mm": round(c["speed"] * N / FPS * 1000), "pelvis_offset_mm": round(dz * 1000, 1),
             "arm_clear_deg": c.get("arm_clear", 0.0),
             "ankle_moved_mm": {"mean": round(float(np.mean(moved)), 1), "max": round(float(np.max(moved)), 1)},
             "knee_change_deg": {"rms": round(float(np.sqrt(np.mean(np.square(dev_knee)))), 2),
                                 "max": round(float(np.max(np.abs(dev_knee))), 1)},
             "thigh_change_deg": {"rms": round(float(np.sqrt(np.mean(np.square(dev_hip)))), 2),
                                  "max": round(float(np.max(dev_hip)), 1)}}
    return frames, contacts, notes


# ---------------------------------------------------------------- idle
def build_idle(rig, source, c, overlay=None, out_frames=0):
    """overlay(f, G, basis, chest) turns the loop into a one-shot: the body holds idle frame 0 and it changes what it needs."""
    N = c["frames"]
    times = [f * source.n * c["cycles"] / N for f in range(N)]
    feet = {s: Foot(rig, s, side, 8 if s == "l" else 10) for s, side in SIDES}

    def soft(v):
        """Low-pass of a looping series: the library idle has a velocity jump at its own seam."""
        spec = np.fft.rfft(v, axis=0)
        spec[3 * c["cycles"] + 1:] = 0
        return np.fft.irfft(spec, len(v), axis=0)

    def dev(bone, gain, limit):
        e = soft(euler_series(source, times, bone))
        d = (e - e.mean(0)) * gain
        k = min(1.0, limit / max(np.abs(d).max(), 1e-6))
        return d * k

    tor = {n: dev(n, 0.4, 0.8) for n in ("pelvis", "spine_03", "head")}
    arms = {}
    for s, side in SIDES:
        fl, ab, el = arm_angles(source, times, s, side)
        arms[s] = [np.clip((soft(v) - v.mean()) * 0.5, -m, m) for v, m in ((fl, 2), (ab, 1), (el, 3))]

    def breath(f):
        p = (f % (N / 2)) / (N / 2)                       # two breaths: in 40%, out 50%, pause 10%
        return smooth(p / 0.4) if p < 0.4 else 1 - smooth((p - 0.4) / 0.5)

    def shift(f):
        return smooth((f - 55) / 30) - smooth((f - 165) / 34)

    def wave(f, harmonic, phase=0.0):
        return math.sin(2 * math.pi * harmonic * f / N + phase)

    def euler(x, y, z):
        return Matrix.Rotation(rad(z), 3, "Z") @ Matrix.Rotation(rad(y), 3, "Y") @ Matrix.Rotation(rad(x), 3, "X")

    hip0 = {s: rig.H["thigh_" + s] - rig.H["pelvis"] for s, _ in SIDES}
    FREE_AHEAD = 0.075          # the free (right) foot sits a little forward, so its knee stays soft, not bent
    A = {s: Vector((side * (0.15 if s == "l" else 0.185), rig.H["foot_" + s].y - (FREE_AHEAD if s == "r" else 0), feet[s].ground(0, 0))) for s, side in SIDES}

    def pelvis_xy_rot(f):
        w = shift(f)
        rx, ry, rz = tor["pelvis"][f]
        return 0.030 * w, euler(rx, ry - 2.7 * w, rz)

    def reach(f, s):
        x, D = pelvis_xy_rot(f)
        a, b = rig.length("thigh_" + s, "calf_" + s), rig.length("calf_" + s, "foot_" + s)
        L = math.sqrt(a * a + b * b + 2 * a * b * math.cos(rad(4)))
        off = D @ hip0[s]
        dx, dy = x + off.x - A[s].x, rig.H["pelvis"].y + off.y - A[s].y
        return A[s].z + math.sqrt(L * L - dx * dx - dy * dy) - off.z

    base = min(reach(0, s) for s in "lr")
    loaded = min(reach(110, "l"), base)                   # weight on the left leg, which stays nearly straight
    frames = []
    for step in range(out_frames or N):
        f = 0 if overlay else step
        G, basis = {}, {}
        b, w = breath(f), shift(f)
        x, D = pelvis_xy_rot(f)
        if overlay:
            x += overlay.shift(step)
        P = Vector((x, rig.H["pelvis"].y, base + (loaded - base) * w - 0.001 * (1 - b)))
        G["pelvis"] = D @ rig.T["pelvis"]
        cx, cy, cz = tor["spine_03"][f]
        chest = (cx - 1.5 * b, cy + 1.0 * w, cz)
        px, py, pz = D.to_euler("XYZ")
        pelv = tuple(math.degrees(v) for v in (px, py, pz))
        for n, k in (("spine_01", 1 / 3), ("spine_02", 2 / 3), ("spine_03", 1.0)):
            G[n] = euler(*[p * (1 - k) + q * k for p, q in zip(pelv, chest)]) @ rig.T[n]
        hx, hy, hz = tor["head"][f]
        head = (hx + 1.0 * wave(f, 2, 1.0), hy + 0.8 * wave(f, 1, 2.1), hz + 2.2 * wave(f, 1) + 0.7 * wave(f, 3, 0.6))
        for n, k in (("neck_01", 0.4), ("neck_02", 0.7), ("head", 1.0)):
            G[n] = euler(*[p * (1 - k) + q * k for p, q in zip(chest, head)]) @ rig.T[n]
        Dc = euler(*chest)
        for s, side in SIDES:
            G["clavicle_" + s] = Dc @ rot(rig.axis("clavicle_" + s, 0), 1.5 * b) @ rig.T["clavicle_" + s]
            dfl, dab, del_ = arms[s]
            late = breath(f - 6)
            flex, ab, el = (2, 11, 16) if s == "l" else (3.5, 12, 19)
            arm_globals(rig, G, Dc, s, side, flex + dfl[f], ab + dab[f] + 0.6 * late, el + del_[f] + 1.0 * late, 5, 0)
            basis.update(finger_basis(rig, s, 2.5 * breath(f - 9)))
            leg_globals(rig, G, s, side, P + D @ hip0[s], A[s], feet[s], 0, 0)
        if overlay:
            overlay(step, G, basis, Dc)
        basis.update(twist_bones(rig, G, basis))
        frames.append((solve_frame(rig, G, basis)[1], P))
    contacts = [{"part": "foot_" + s, "from": 0, "to": N} for s, _ in SIDES]
    return frames, contacts, {"pelvis_height_mm": round(base * 1000, 1)}


# ---------------------------------------------------------------- wave, over the idle's first frame
class Wave:
    """Right hand greeting (sheet order 11): small dip, arm up and out, three swings from the elbow, back down."""

    PERIOD = 13                                              # 2.3 Hz
    START, SWINGS_END, END = 22, 61, 75

    def __init__(self, rig):
        self.rig = rig

    def up(self, f):
        return smooth((f - 8) / 14) - smooth((f - 57) / 18)

    def shift(self, f):
        return 0.012 * (smooth((f - 4) / 18) - smooth((f - 55) / 20))       # weight to the left foot

    def swing(self, f):
        """Lateral angle of the forearm's swing, -1..1, each swing 15% smaller than the one before."""
        u = (f - self.START) / self.PERIOD
        if not 0 <= u <= 3:
            return 0.0
        return 0.85 ** int(min(u, 2.999)) * math.sin(2 * math.pi * u)

    def __call__(self, f, G, basis, chest):
        rig, w = self.rig, self.up(f)
        dip = math.sin(math.pi * min(max((f - 3) / 10, 0), 1)) ** 2
        look = smooth((f - 3) / 6) - smooth((f - 60) / 15)
        G["head"] = Matrix.Rotation(rad(-4 * look), 3, "Y") @ Matrix.Rotation(rad(-2 * look), 3, "X") @ G["head"]
        G["clavicle_r"] = Matrix.Rotation(rad(-7 * dip), 3, "Y") @ G["clavicle_r"]      # the hand dips before it rises
        _, rest = solve_frame(rig, G, basis)                 # the idle pose, as local rotations

        arm = ("clavicle_r", "upperarm_r", "lowerarm_r", "hand_r")
        side = -1
        tilt = 6 + 14 * self.swing(f)                        # forearm from the vertical, outwards positive
        u = Vector((side * 0.85, -0.30, -0.40)).normalized()
        fore = Vector((side * math.sin(rad(tilt)), -0.16, math.cos(rad(tilt)))).normalized()
        hinge = u.cross(fore).normalized()
        hand_tilt = tilt + 12 * self.swing(f - 2)            # the wrist trails two frames
        y = Vector((side * math.sin(rad(hand_tilt)), -0.10, math.cos(rad(hand_tilt)))).normalized()
        H = rig.H["hand_r"]
        flat = (rig.H["index_01_r"] - H).cross(rig.H["pinky_01_r"] - H).normalized()       # out of the right palm
        y0 = rig.axis("hand_r", 1)

        def frame(a, palm):
            z = (palm - a * palm.dot(a)).normalized()
            return Matrix((a, z, a.cross(z))).transposed()

        turn = frame(y, Vector((0, -1, 0))) @ frame(y0, flat).transposed()                 # palm to the viewer
        high = dict(G)
        high["clavicle_r"] = chest @ Matrix.Rotation(rad(10), 3, "Y") @ rig.T["clavicle_r"]
        high["upperarm_r"] = chest @ frame_of(u, hinge)
        high["lowerarm_r"] = chest @ frame_of(fore, hinge)
        high["hand_r"] = chest @ turn @ rig.T["hand_r"]
        _, raised = solve_frame(rig, high, basis)
        fingers = finger_basis(rig, "r", 9)

        def mix(a, b, t):
            return a.to_quaternion().slerp(b.to_quaternion(), t).to_matrix()

        for n in arm:
            basis[n] = mix(rest[n], raised[n], w)
            G.pop(n, None)
        for n, m in fingers.items():
            basis[n] = mix(basis[n], m, w)


def build_wave(rig, source, c):
    wave = Wave(rig)
    frames, contacts, notes = build_idle(rig, source, CLIPS["idle_relaxed"], wave, Wave.END + 1)
    contacts = [dict(part, to=Wave.END) for part in contacts]
    notes.update(authored="arm, head and weight keys over idle frame 0: no capture or library wave fits the sheet",
                 morphs={"smile": [[0, 0.0], [8, 0.0], [16, 0.35], [62, 0.35], [75, 0.0]]})
    return frames, contacts, notes


def build_typing(rig, source, c):
    import importlib.util
    sys.dont_write_bytecode = True                                     # no __pycache__ in the library
    spec = importlib.util.spec_from_file_location("typing_clip", os.path.join(AV, "motion/typing_clip.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    frames, contacts, notes, keys, scene = mod.build(sys.modules[__name__], rig, source, c)
    c["manifest_extra"] = {"keys": keys, "scene": scene,
                           "props": ["avatar/motion/typing_seated/props.glb"],
                           "props_source": {"name": "Kenney Furniture Pack: chairDesk, desk, computerKeyboard",
                                            "url": "https://opengameart.org/content/furniture-kit", "licence": "CC0-1.0",
                                            "licence_text": "avatar/motion/props/Kenney-License.txt",
                                            "archive_sha256": "68afa4e6dc8a53942379fb47f1e84ec735d46b77bb1c1ceb968e245693dde067"}}
    c["load_props"] = lambda: mod.load_props(scene)
    return frames, contacts, notes


# ---------------------------------------------------------------- raw retarget, no corrections
def build_raw(rig, source):
    A = {}
    for s, _ in SIDES:
        pairs = [("upperarm", "lowerarm"), ("lowerarm", "hand"), ("thigh", "calf"), ("calf", "foot"),
                 ("hand", "middle_01")]
        for f in FINGERS:
            pairs += [(f + "_01", f + "_02"), (f + "_02", f + "_03")]
        for a, b in pairs:
            n, m = "%s_%s" % (a, s), "%s_%s" % (b, s)
            to = (rig.H[m] - rig.H[n]).normalized()
            frm = (source.rest_pos[m] - source.rest_pos[n]).normalized()
            A[n] = frm.rotation_difference(to).inverted().to_matrix()
        for f in FINGERS:
            A["%s_03_%s" % (f, s)] = A["%s_02_%s" % (f, s)]

    def leg(h, k, a):
        return (h - k).length + (k - a).length

    scale = leg(rig.H["thigh_l"], rig.H["calf_l"], rig.H["foot_l"]) / leg(
        source.rest_pos["thigh_l"], source.rest_pos["calf_l"], source.rest_pos["foot_l"])
    frames = []
    for f in range(source.n):
        G = {n: source.delta(f, n) @ A.get(n, Matrix.Identity(3)) @ rig.T[n] for n in source.map}
        P = rig.H["pelvis"] + (source.pos(f, "pelvis") - source.rest_pos["pelvis"]) * scale
        frames.append((solve_frame(rig, G, {})[1], P))
    return frames, [], {"leg_scale": round(scale, 3)}


# ---------------------------------------------------------------- write
def reduce_keys(values, tol):
    """Indices of the frames that keep linear interpolation of every column within tol (Ramer-Douglas-Peucker).
    A channel that never moves keeps its two ends."""
    n = len(values) - 1
    if np.ptp(values, axis=0).max() <= tol:
        return np.array((0, n))
    ends = 5                                       # every frame next to the seam, or the loop's velocity jumps
    keep = set(range(ends)) | set(range(n - ends + 1, n + 1))
    stack = [(ends - 1, n - ends + 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        u = np.linspace(0, 1, b - a + 1)[:, None]
        err = np.abs(values[a:b + 1] - (values[a] * (1 - u) + values[b] * u)).max(1)
        k = int(err.argmax())
        if err[k] > tol:
            keep.add(a + k)
            stack += [(a, a + k), (a + k, b)]
    return np.array(sorted(keep))


LEG_BONES = ("pelvis", "thigh", "calf", "foot", "ball")       # tighter: their errors show as a sliding sole


def write_action(rig, name, frames, loop=True, reduce=False):
    """Keys on a slotted Action. A loop gets keys 0..N with key N equal to key 0; a one-shot keeps its frames."""
    obj = rig.obj
    obj.animation_data_create()
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    obj.animation_data.action = act
    N = len(frames) if loop else len(frames) - 1
    times = np.arange(N + 1, dtype=np.float32)

    def fcurves(path, group, values, tol):
        at = reduce_keys(values, tol) if reduce else np.arange(N + 1)
        for index in range(values.shape[1]):
            fcurve(path, index, group, times[at], values[at, index])

    def fcurve(path, index, group, at, values):
        fc = act.fcurve_ensure_for_datablock(obj, path, index=index, group_name=group)
        fc.keyframe_points.add(len(at))
        fc.keyframe_points.foreach_set("co", np.stack([at, values.astype(np.float32)], 1).ravel())
        for k in fc.keyframe_points:
            k.interpolation = "LINEAR"
        fc.update()

    for n in rig.order:
        if n == "root":
            continue
        obj.pose.bones[n].rotation_mode = "QUATERNION"
        qs, prev = [], None
        for basis, _ in frames:
            q = basis[n].to_quaternion()
            if prev and prev.dot(q) < 0:
                q.negate()
            prev = q
            qs.append(q)
        if loop:
            last = qs[0].copy()
            if prev.dot(last) < 0:
                last.negate()
            qs.append(last)
        q = np.array(qs)
        fcurves('pose.bones["%s"].rotation_quaternion' % n, n, q,
                8e-5 if n.split("_")[0] in LEG_BONES else 4e-4)
    inv = rig.T["pelvis"].inverted()
    loc = np.array([inv @ (P - rig.H["pelvis"]) for _, P in frames])
    if loop:
        loc = np.vstack([loc, loc[0]])
    fcurves('pose.bones["pelvis"].location', "pelvis", loc, 5e-5)
    act.use_frame_range = True
    act.frame_start, act.frame_end = 0, N
    act.use_cyclic = loop
    sc = bpy.context.scene
    sc.render.fps, sc.frame_start, sc.frame_end = FPS, 0, N
    return act


def export_glb(path, objects, sparse=False):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objects:
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_yup=True,
                              export_animations=True, export_animation_mode="ACTIONS", export_force_sampling=not sparse,
                              export_anim_slide_to_zero=True, export_optimize_animation_size=True,
                              export_optimize_animation_keep_anim_armature=False, export_def_bones=False,
                              export_morph=True, export_morph_normal=False, export_morph_tangent=False)


MODIFIED = {
    "walk": "retargeted and retimed; legs, feet, pelvis height and sway, fingers and the added layers are defined by "
            "the recipe in retarget.py, not taken from the source",
    "idle": "retargeted; the source's small torso and arm motion, smoothed and scaled, under authored breath and "
            "weight shift",
    "mocap_walk": "retargeted and retimed to 1.2 m/s; feet placed by IK for contact, heel lift and swing adjusted",
    "wave": "only the idle's first pose comes from the source; arm, head and weight keys are authored in retarget.py",
    "capture": "one captured cycle at its own cadence, scaled by leg length; one pelvis height offset and leg IK for "
               "foot contact; upper arms turned out by a constant few degrees to clear the torso; relaxed fingers added",
    "typing": "only the small torso and head motion comes from the source; sitting pose, arms and fingers are built by "
              "typing_clip.py",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", required=True, choices=sorted(CLIPS))
    ap.add_argument("--rig", default=os.path.join(WORK, "build/rig.blend"))
    ap.add_argument("--raw", action="store_true")
    ap.add_argument("--preview", action="store_true")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    c = CLIPS[a.clip]
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.rig))
    sc = bpy.context.scene
    sc.render.fps = FPS
    rig = Rig(bpy.data.objects["AV_Rig"])
    src = json.load(open(os.path.join(AV, "motion/maps/%s.json" % c["source"])))
    source = CycleSource(src) if "frames" in src else Source(src, c["action"])
    if a.raw:
        frames, contacts, notes = build_raw(rig, source)
    else:
        frames, contacts, notes = {"walk": build_walk, "mocap_walk": build_mocap_walk, "idle": build_idle, "wave": build_wave, "typing": build_typing, "capture": build_capture}[c["kind"]](rig, source, c)
    source.remove()

    clip_id = a.clip + ("_raw" if a.raw else "")
    scratch = a.raw or c.get("trial", False)
    out = os.path.join(WORK, "build", clip_id) if scratch else os.path.join(AV, "motion", clip_id)
    reduce = not c["speed"] and not a.raw               # still clips are long and smooth: drop redundant keys
    loop = c.get("loop", True)
    write_action(rig, clip_id, frames, loop=loop, reduce=reduce)
    skel = rig.obj["av_skeleton_hash"]
    manifest = {
        "id": clip_id, "version": 1, "skeleton": "AV_Rig@1", "skeleton_hash": skel, "fps": FPS,
        "frames": len(frames) - (0 if loop else 1), "loop": loop, "root_motion": False, "speed_mps": c["speed"], "tags": c["tags"],
        "source": {"name": "%s: %s" % (src["name"], c["action"]), "url": src["url"],
                   "files": src["files"], "licence": src["licence"], "licence_text": src["licence_text"],
                   "attribution": src["attribution"], "modified": MODIFIED[c["kind"]]},
        "contacts": contacts, "phase0": c["phase0"], "secondary": "none", "props": [], "notes": notes, "checks": {},
    }
    manifest.update(c.get("manifest_extra", {}))
    props = c["load_props"]() if c.get("load_props") else []
    if props:
        os.makedirs(out, exist_ok=True)
        export_glb(os.path.join(out, "props.glb"), props)
    if a.preview:
        preview(clip_id, c, None if scratch else out)
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render and o.name.startswith("AV_")]
    if c["kind"] == "idle" and not a.raw:
        export_glb(os.path.join(WORK, "build/avatar.glb"), [rig.obj] + meshes, reduce)
    save_clip(rig.obj, manifest, out, sparse=reduce)
    print("CLIP", json.dumps({"id": clip_id, "frames": len(frames), "notes": notes,
                              "glb_kb": round(os.path.getsize(os.path.join(out, "clip.glb")) / 1024, 1)}))


def save_clip(rig_obj, manifest, out, sparse=False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    """Library entry: manifest.json, clip.blend and clip.glb holding only the skeleton and this action.
    Strips everything else from the open file."""
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
        f.write("\n")
    for o in list(bpy.data.objects):
        if o != rig_obj:
            bpy.data.objects.remove(o)
    for act in list(bpy.data.actions):
        if act.name != manifest["id"]:
            bpy.data.actions.remove(act)
    import rig as av_rig                                  # corrective weights of this clip, baked for export
    weights = av_rig.corrective_weights(rig_obj, manifest["frames"])
    if weights:
        manifest["morphs"] = weights
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump(manifest, f, indent=1)
            f.write("\n")
    export_glb(os.path.join(out, "clip.glb"), [rig_obj], sparse)
    bpy.ops.outliner.orphans_purge(do_recursive=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, "clip.blend"), compress=True, copy=True)


# ---------------------------------------------------------------- preview
def preview(clip_id, c, library):
    """Side and front strips over a floor whose stripes travel at belt speed."""
    sys.path.insert(0, os.path.join(AV, "scripts"))
    import studio
    sc = bpy.context.scene
    studio.setup(sc, samples=16)
    made = []

    def plane(name, w, l, y, z, grey):
        me = bpy.data.meshes.new(name)
        me.from_pydata([(-w, y - l, z), (w, y - l, z), (w, y + l, z), (-w, y + l, z)], [], [(0, 1, 2, 3)])
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (grey, grey, grey, 1)
        me.materials.append(m)
        o = bpy.data.objects.new(name, me)
        sc.collection.objects.link(o)
        made.append(o)
        return o

    plane("pv_floor", 0.6, 2.0, 0, -0.002, 0.16)
    stripes = [plane("pv_s%d" % i, 0.6, 0.02, 0, -0.001, 0.45) for i in range(14)]
    cam = bpy.data.objects.new("pv_cam", bpy.data.cameras.new("pv_cam"))
    sc.collection.objects.link(cam)
    made.append(cam)
    sc.camera = cam
    cam.data.type = "ORTHO"

    def shot(path, frame, az, el, size, scale):
        sc.frame_set(frame)
        for i, o in enumerate(stripes):
            o.location.y = ((i * 0.3 + frame * c["speed"] / FPS) % 4.2) - 2.1
        d = Vector((math.sin(rad(az)) * math.cos(rad(el)), -math.cos(rad(az)) * math.cos(rad(el)), math.sin(rad(el))))
        cam.location = Vector((0, 0, 0.93)) + d * 6
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        cam.data.ortho_scale = scale
        sc.render.resolution_x, sc.render.resolution_y = size
        studio.aim(cam)
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True)

    tmp = os.path.join(WORK, "preview/_" + clip_id)
    os.makedirs(tmp, exist_ok=True)
    picks = [0, 4, 10, 14, 17, 21, 27, 33] if c["kind"].endswith("walk") else [0, 30, 60, 85, 110, 150, 185, 215]
    if c["kind"] == "wave":
        picks = [0, 9, 15, 22, 25, 32, 51, 75]
    W, H = 680 if c["kind"] == "wave" else 480, 960
    for name, az in (("side", 90), ("front", 0), ("three", 35)):
        tiles = []
        for f in picks:
            p = os.path.join(tmp, "%s_%03d.png" % (name, f))
            shot(p, f, az, 4, (W, H), 1.95)
            img = bpy.data.images.load(p)
            px = np.empty(W * H * 4, np.float32)
            img.pixels.foreach_get(px)
            tiles.append(px.reshape(H, W, 4))
            bpy.data.images.remove(img)
        strip = np.concatenate(tiles, 1)
        out = bpy.data.images.new("strip", strip.shape[1], strip.shape[0], alpha=True)
        out.pixels.foreach_set(strip.ravel())
        out.filepath_raw = os.path.join(WORK, "preview/%s_%s.png" % (clip_id, name))
        out.file_format = "PNG"
        out.save()
        if name == "side" and library:
            os.makedirs(library, exist_ok=True)
            out.scale(strip.shape[1] // 4, strip.shape[0] // 4)
            out.filepath_raw = os.path.join(library, "preview.png")
            out.save()
        bpy.data.images.remove(out)
    for o in made:
        bpy.data.objects.remove(o)
    lamps = [o for o in bpy.data.objects if o.type == "LIGHT"]
    for o in lamps:
        bpy.data.objects.remove(o)


if __name__ == "__main__":
    main()
