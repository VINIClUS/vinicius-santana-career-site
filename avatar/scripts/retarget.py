"""Retarget a library motion onto AV_Rig, apply the corrections of a clip recipe and write the clip.

  avatar/scripts/blender.sh --python avatar/scripts/retarget.py -- --clip walk_relaxed_inplace [--rig rig.blend]
  ... -- --clip walk_relaxed_inplace --raw      untouched retarget into avatar/work (must FAIL motion_check.py)
  ... -- --clip idle_relaxed --preview          also render side and front strips (avatar/work/motion/preview; the side strip also goes to the library)

Needs the rig.blend written by rig.py. What the walk takes from the source clip: pelvis, chest and head
rotation, arm swing and elbow, and the height arc of the swing foot (all rescaled; pelvis yaw mirrored, roll
advanced). What the recipe defines itself: foot pitch (PITCH), toe bend, knee curve (KNEE), pelvis sway and height,
finger curl. The idle takes small torso, head and arm deviations from the source; pose, breathing, weight shift,
legs and fingers are the recipe's."""
import argparse, hashlib, json, math, os, sys, urllib.request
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


def fetch(src):
    d = os.path.join(WORK, "src", src["id"])
    os.makedirs(d, exist_ok=True)
    for name, f in src["files"].items():
        p = os.path.join(d, name)
        if not os.path.exists(p):
            req = urllib.request.Request(f["url"], headers={"User-Agent": "generic-client"})
            with urllib.request.urlopen(req, timeout=120) as r, open(p, "wb") as out:
                out.write(r.read())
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


def finger_basis(rig, s, curl_open):
    out = {}
    for name in FINGERS:
        chain = ["hand_" + s] + ["%s_%02d_%s" % (name, k, s) for k in (1, 2, 3)]
        for k in (1, 2, 3):
            n, p = chain[k], chain[k - 1]
            d, dp, ax = rig.axis(n, 1), rig.axis(p, 1), rig.axis(n, 0)
            rest_bend = 0.0 if name == "thumb" or k == 1 else math.degrees(math.atan2(ax.dot(dp.cross(d)), dp.dot(d)))
            out[n] = rot("X", CURL[name][k - 1] - rest_bend - curl_open)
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


# ankle pitch of the foot over one cycle (toe up positive): one periodic curve, so nothing kinks at the events
PITCH = [(0, 19), (2, 10), (4, 2), (5.5, 0), (9, 0), (10.7, -5), (12.3, -14), (14, -25), (17, -42), (19.5, -53),
         (21.7, -62), (23.3, -60), (27, -35), (30, -7), (32.5, 16)]


def pitch_at(t, period=34):
    keys = [(k + d * period, v) for d in (-1, 0, 1) for k, v in PITCH]
    # rounded corners: a short Gaussian window over the keyed curve
    ws = [(o / 2, math.exp(-((o / 2) ** 2) / 2)) for o in range(-4, 5)]
    return sum(w * curve(keys, t % period + o) for o, w in ws) / sum(w for _, w in ws)


# knee flexion of the leading leg over one step: loading wave, soft extension through mid stance
KNEE = [(0, 8), (4, 17), (10, 9), (13, 9), (17, 12)]


def smooth_pelvis(rig, N, legs, start):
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
    reach = math.sqrt(a * a + b * b + 2 * a * b * math.cos(rad(8)))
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
        return np.concatenate([((flex - target) * lead).ravel() * 0.9, bend.ravel() * 3.5, lift * 0.4,
                               np.maximum(L - reach, 0).ravel() * 20000,
                               np.maximum(dorsi - 11, 0).ravel() * 4])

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
                   shaped(el, 22.0 if s == "l" else 21.0, 15.0 * k))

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

    shift = max(np.arange(shift0 - 0.12, shift0 + 0.12, 0.006), key=allowed) - 0.018
    heights = smooth_pelvis(rig, N, [[(euler(pel[f]) @ hip0[s], ankle(s, side, f, shift)[0], sway[f],
                                       ankle(s, side, f, shift)[1])
                                      for f in range(N)] for s, side in SIDES], allowed(shift))

    frames = []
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
            A, pitch, toe = ankle(s, side, f, shift)
            leg_globals(rig, G, s, side, P + D @ hip0[s], A, feet[s], pitch, toe)
        basis.update(twist_bones(rig, G, basis))
        frames.append((solve_frame(rig, G, basis)[1], P))
    contacts = [{"part": "foot_l", "from": 0, "to": 21}, {"part": "foot_r", "from": 17, "to": 4}]
    notes = {"source_phase_frame": s0, "pelvis_height_mm": round(float(np.mean(heights)) * 1000, 1),
             "bob_mm": round(float(np.ptp(heights)) * 1000, 1)}
    return frames, contacts, notes


# ---------------------------------------------------------------- idle
def build_idle(rig, source, c):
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
    A = {s: Vector((side * 0.15, rig.H["foot_" + s].y, feet[s].ground(0, 0))) for s, side in SIDES}

    def pelvis_xy_rot(f):
        w = shift(f)
        rx, ry, rz = tor["pelvis"][f]
        return 0.030 * w, euler(rx, ry - 3.5 * w, rz)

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
    for f in range(N):
        G, basis = {}, {}
        b, w = breath(f), shift(f)
        x, D = pelvis_xy_rot(f)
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
        basis.update(twist_bones(rig, G, basis))
        frames.append((solve_frame(rig, G, basis)[1], P))
    contacts = [{"part": "foot_" + s, "from": 0, "to": N} for s, _ in SIDES]
    return frames, contacts, {"pelvis_height_mm": round(base * 1000, 1)}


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
def write_action(rig, name, frames, loop=True):
    """Keys on a slotted Action. A loop gets keys 0..N with key N equal to key 0; a one-shot keeps its frames."""
    obj = rig.obj
    obj.animation_data_create()
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    obj.animation_data.action = act
    N = len(frames) if loop else len(frames) - 1
    times = np.arange(N + 1, dtype=np.float32)

    def fcurve(path, index, group, values):
        fc = act.fcurve_ensure_for_datablock(obj, path, index=index, group_name=group)
        fc.keyframe_points.add(N + 1)
        fc.keyframe_points.foreach_set("co", np.stack([times, values.astype(np.float32)], 1).ravel())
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
        for i in range(4):
            fcurve('pose.bones["%s"].rotation_quaternion' % n, i, n, q[:, i])
    inv = rig.T["pelvis"].inverted()
    loc = np.array([inv @ (P - rig.H["pelvis"]) for _, P in frames])
    if loop:
        loc = np.vstack([loc, loc[0]])
    for i in range(3):
        fcurve('pose.bones["pelvis"].location', i, "pelvis", loc[:, i])
    act.use_frame_range = True
    act.frame_start, act.frame_end = 0, N
    act.use_cyclic = loop
    sc = bpy.context.scene
    sc.render.fps, sc.frame_start, sc.frame_end = FPS, 0, N
    return act


def export_glb(path, objects):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objects:
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_yup=True,
                              export_animations=True, export_animation_mode="ACTIONS", export_force_sampling=True,
                              export_anim_slide_to_zero=True, export_optimize_animation_size=True,
                              export_optimize_animation_keep_anim_armature=False, export_def_bones=False,
                              export_morph=True, export_morph_normal=False, export_morph_tangent=False)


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
    source = Source(src, c["action"])
    if a.raw:
        frames, contacts, notes = build_raw(rig, source)
    else:
        frames, contacts, notes = {"walk": build_walk, "idle": build_idle}[c["kind"]](rig, source, c)
    source.remove()

    clip_id = a.clip + ("_raw" if a.raw else "")
    out = os.path.join(WORK, "build", clip_id) if a.raw else os.path.join(AV, "motion", clip_id)
    write_action(rig, clip_id, frames)
    skel = rig.obj["av_skeleton_hash"]
    manifest = {
        "id": clip_id, "version": 1, "skeleton": "AV_Rig@1", "skeleton_hash": skel, "fps": FPS,
        "frames": len(frames), "loop": True, "root_motion": False, "speed_mps": c["speed"], "tags": c["tags"],
        "source": {"name": "%s: %s" % (src["name"], c["action"]), "url": src["url"],
                   "files": src["files"], "licence": src["licence"], "licence_text": src["licence_text"],
                   "attribution": src["attribution"], "modified": "retargeted and retimed; legs, feet, pelvis height and sway, fingers and "
                              "the added layers are defined by the recipe in retarget.py, not taken from the source"},
        "contacts": contacts, "phase0": c["phase0"], "secondary": "none", "props": [], "notes": notes, "checks": {},
    }
    if a.preview:
        preview(clip_id, c, None if a.raw else os.path.join(AV, "motion", clip_id))
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render and o.name.startswith("AV_")]
    if c["kind"] == "idle" and not a.raw:
        export_glb(os.path.join(WORK, "build/avatar.glb"), [rig.obj] + meshes)
    save_clip(rig.obj, manifest, out)
    print("CLIP", json.dumps({"id": clip_id, "frames": len(frames), "notes": notes,
                              "glb_kb": round(os.path.getsize(os.path.join(out, "clip.glb")) / 1024, 1)}))


def save_clip(rig_obj, manifest, out):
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
    export_glb(os.path.join(out, "clip.glb"), [rig_obj])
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
    picks = [0, 4, 10, 14, 17, 21, 27, 33] if c["kind"] == "walk" else [0, 30, 60, 85, 110, 150, 185, 215]
    for name, az in (("side", 90), ("front", 0), ("three", 35)):
        tiles = []
        for f in picks:
            p = os.path.join(tmp, "%s_%03d.png" % (name, f))
            shot(p, f, az, 4, (240, 480), 1.95)
            img = bpy.data.images.load(p)
            px = np.empty(240 * 480 * 4, np.float32)
            img.pixels.foreach_get(px)
            tiles.append(px.reshape(480, 240, 4))
            bpy.data.images.remove(img)
        strip = np.concatenate(tiles, 1)
        out = bpy.data.images.new("strip", strip.shape[1], strip.shape[0], alpha=True)
        out.pixels.foreach_set(strip.ravel())
        out.filepath_raw = os.path.join(WORK, "preview/%s_%s.png" % (clip_id, name))
        out.file_format = "PNG"
        out.save()
        if name == "side" and library:
            os.makedirs(library, exist_ok=True)
            out.scale(strip.shape[1] // 2, strip.shape[0] // 2)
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
