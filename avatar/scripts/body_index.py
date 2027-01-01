"""The frozen index lists of the body (avatar/docs/BODY.md): subdivided faces, region masks, hidden skin, landmarks,
UVs. Made once (`body.py -- --freeze`) into avatar/data/body_index.npz and only read after that: a change here is a
new major body version. Pure numpy."""
import hashlib
import os

import numpy as np

import body_measure as bm
import neck_ring
from mpfb_np import MIRROR, N_BODY, ROOT, WEIGHTS, branch, joints

DATA_DIR = os.environ.get("AV_BODY_DATA") or os.path.join(ROOT, "avatar/data")     # test builds use their own folder
PATH = os.path.join(DATA_DIR, "body_index.npz")
CONTRACT = os.path.join(DATA_DIR, "body_contract.json")
VERSION = "2.1.0"
SIDED = ("shoulder", "upperarm", "elbow", "forearm", "hand", "thigh", "knee", "shin", "foot")
REGIONS = ["neck", "chest", "back", "abdomen", "pelvis"] + [r + s for r in SIDED for s in ("_L", "_R")] + ["head"]
# cuff heights (m from the floor) for an inseam of 0.872 m; scale by inseam / 0.872
CUFFS = dict(jean_hem=0.025, ankle=0.090, mid_calf=0.330, knee=0.502, short=0.620, low_waist=1.000, natural_waist=1.130)
CHECKED = dict(axilla_front=8100, nipple=8486, navel=4121, hip_side=11023, crotch=4372, patella=11250, heel=12453)


def along(co, a, b):
    """Parameter and distance of each skin vertex against the segment a-b."""
    d = b - a
    t = (co[:N_BODY] - a) @ d / (d @ d)
    return t, np.linalg.norm(co[:N_BODY] - a - np.clip(t, 0, 1)[:, None] * d, axis=1)


def joint_bands(co):
    """Skin vertices where the cage gets one more level: elbow, knee, armpit, groin, knuckles."""
    J = joints(co)
    p = co[:N_BODY]
    w = np.zeros(N_BODY, bool)
    for side, m in ((".L", 1), (".R", -1)):
        arm = branch("upperarm01" + side)[:N_BODY] > 0.4
        leg = (branch("upperleg01" + side)[:N_BODY] > 0.4) & (p[:, 0] * m > 0)
        S, E, H, K = (J[n + side][0] for n in ("upperarm01", "lowerarm01", "upperleg01", "lowerleg01"))
        w |= arm & (np.linalg.norm(p - E, axis=1) < 0.062)
        w |= leg & (np.abs(p[:, 2] - K[2]) < 0.050)
        w |= np.linalg.norm(p - S - (-0.030 * m, 0.0, -0.075), axis=1) < 0.060
        q = (p - (m * 0.065, -0.045, H[2] - 0.045)) / (0.055, 0.050, 0.050)
        w |= (q * q).sum(1) < 1
        for f in range(1, 6):
            h = J["finger%d-%d%s" % (f, 2 if f == 1 else 1, side)][0]
            w |= np.linalg.norm(p - h, axis=1) < 0.015
    return w


def sub_faces(co, faces):
    """Indices into `faces` (skin faces): head and neck top plus the joint bands, mirrored."""
    band = joint_bands(co)
    band |= band[MIRROR[:N_BODY]]
    head = co[:N_BODY, 2] > 1.49
    sel = {i for i, f in enumerate(faces) if all(head[v] for v in f) or sum(band[v] for v in f) >= 3}
    cap = np.isin(regions(co), (REGIONS.index("shoulder_L"), REGIONS.index("shoulder_R")))     # bare skin next to the tank
    caps = {i for i, f in enumerate(faces) if any(cap[v] for v in f)} - sel
    sel |= caps
    edges = {}
    for i, f in enumerate(faces):
        for a, b in zip(f, list(f[1:]) + [f[0]]):
            edges.setdefault(frozenset((a, b)), []).append(i)
    near = [{j for a, b in zip(f, list(f[1:]) + [f[0]]) for j in edges[frozenset((a, b))] if j != i} for i, f in enumerate(faces)]
    capv = {v for i in caps for v in faces[i]}
    sel |= {i for i, f in enumerate(faces) if len(near[i] & sel) >= 3 and capv & set(f)}     # no single holes by a cap
    key = {tuple(sorted(f)): i for i, f in enumerate(faces)}
    sel |= {key[tuple(sorted(int(MIRROR[v]) for v in faces[i]))] for i in list(sel)}
    return np.array(sorted(sel))


def regions(co):
    """One region per skin vertex (index into REGIONS)."""
    J = joints(co)
    p = co[:N_BODY]
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    crotch = co[CHECKED["crotch"], 2]
    out = np.full(N_BODY, -1)
    idx = {n: i for i, n in enumerate(REGIONS)}
    torso = np.where(z > 1.20, np.where(y < 0.0, idx["chest"], idx["back"]),
                     np.where(z > 1.02, np.where(y < 0.0, idx["abdomen"], idx["back"]), idx["pelvis"]))
    out[:] = torso
    for side, m in (("_L", 1), ("_R", -1)):
        s = "." + side[1]
        S, E, W, H, K, A = (J[n + s][0] for n in ("upperarm01", "lowerarm01", "wrist", "upperleg01", "lowerleg01",
                                                    "foot"))
        mine = x * m >= 0
        leg = mine & (z < crotch + 0.005)
        out[leg] = idx["thigh" + side]
        out[leg & (z < K[2] + 0.07)] = idx["knee" + side]
        out[leg & (z < K[2] - 0.07)] = idx["shin" + side]
        out[leg & (z < A[2] + 0.02)] = idx["foot" + side]
        arm = branch("upperarm01" + s)[:N_BODY] > 0.5
        t, _ = along(co, S, W)
        sh = ~arm & mine & (np.linalg.norm(p - S, axis=1) < 0.11) & (z > S[2] - 0.05)
        out[sh | (arm & (t < 0.16))] = idx["shoulder" + side]
        te = np.linalg.norm(E - S) / np.linalg.norm(W - S)
        out[arm & (t >= 0.16)] = idx["upperarm" + side]
        out[arm & (t >= te - 0.11)] = idx["elbow" + side]
        out[arm & (t >= te + 0.11)] = idx["forearm" + side]
        out[branch("wrist" + s)[:N_BODY] > 0.5] = idx["hand" + side]
    neck = (z > 1.455) & (np.hypot(x, y + 0.005) < 0.085)
    out[neck] = idx["neck"]
    out[neck_ring.head_owned(co)[:N_BODY]] = idx["head"]
    return out


def landmarks(co):
    """{name: vertex id}, left side; the right side is MIRROR[id]."""
    J = joints(co)
    p = co[:N_BODY]
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    S, E, W = (J[n + ".L"][0] for n in ("upperarm01", "lowerarm01", "wrist"))
    A = J["foot.L"][0]
    mid = np.flatnonzero(np.abs(x) < 0.002)
    pick = lambda ids, score: int(ids[np.argmax(score[ids])])
    out = dict(CHECKED)
    out["c7"] = pick(mid[y[mid] > 0.0], -np.abs(z - 1.500))
    out["notch"] = pick(mid[y[mid] < -0.02], -np.abs(z - 1.450))
    out["acromion"] = pick(np.flatnonzero((np.abs(x - S[0]) < 0.014) & (np.abs(y - S[1]) < 0.028)), z)
    out["elbow_tip"] = pick(np.flatnonzero(np.linalg.norm(p - E, axis=1) < 0.060), y)
    little = J["finger5-1.L"][0] - J["finger2-1.L"][0]
    out["ulna"] = pick(np.flatnonzero((np.linalg.norm(p - W, axis=1) < 0.045) & (np.abs((p - W) @ (W - E)) < 0.004)),
                       (p - W) @ little)
    out["outer_ankle"] = pick(np.flatnonzero((np.abs(z - A[2]) < 0.015) & (np.abs(y - A[1]) < 0.035) & (x > 0)), x)
    return out


def measurements(co, faces, lm):
    m = bm.measure(co, faces, joints(co))
    d = lambda a, b: float(1000 * np.linalg.norm(co[a] - co[b]))
    W = joints(co)["wrist.L"][0]
    m["back_length_c7_waist"] = round(1000 * co[lm["c7"], 2] - m["waist_z"], 1)
    m["arm_c7_acromion_wrist"] = round(d(lm["c7"], lm["acromion"]) +
                                       float(1000 * np.linalg.norm(co[lm["acromion"]] - W)), 1)
    m["crotch_depth"] = round(m["waist_z"] - m["crotch_z"], 1)
    m["inseam"] = m["crotch_z"]
    return m


def digest(*arrays):
    h = hashlib.sha256()
    for a in arrays:
        h.update(np.ascontiguousarray(a).tobytes())
    return h.hexdigest()[:16]


def contract(co, faces, index, owned, shipped):
    """The body contract of this build. `coords` covers only what the body owns, so a head change does not alter it."""
    lm = {n: int(i) for n, i in zip(index["landmark_names"], index["landmark_ids"])}
    m = measurements(co, faces, lm)
    return dict(
        body_version=VERSION,
        hash_topology=digest(np.concatenate(faces).astype(np.int32), index["sub_faces"].astype(np.int32),
                             np.round(index["uv"], 5).astype(np.float32)),
        hash_index=digest(index["regions"], index["hidden"], index["landmark_ids"].astype(np.int32), index["ring_own"],
                          index["ring_free"]),
        hash_weights=digest(np.round(np.stack(list(top4(skin_weights(co)).values()), 1) * 1e3).astype(np.int16)),
        hash_coords=digest(np.round(owned[:N_BODY][~index["ring_own"][:N_BODY]] * 1e4).astype(np.int32)),
        hash_joined=digest(np.round(shipped * 1e4).astype(np.int32)),     # the AV_Body mesh as saved, head included
        neck_widening=dict(target_z_w=neck_ring.TARGET, stiffness=neck_ring.STIFF, depth=neck_ring.DEPTH,
                           jaw_line_y_z=neck_ring.JAW_LINE, nape_line_y_z=neck_ring.NAPE_LINE, side_top=neck_ring.SIDE_TOP),
        neck_ring=dict(ring_y=neck_ring.RING_Y, ring_z=neck_ring.RING_Z, reach=neck_ring.REACH, half_width=neck_ring.HALF_W),
        counts=dict(mpfb_vertices=19158, skin_vertices=N_BODY, skin_faces=len(index["skin_faces"]),
                    subdivided_faces=len(index["sub_faces"]), hidden_vertices=int(index["hidden"].sum())),
        landmarks_left={n: [i, [round(float(v) * 1000, 1) for v in co[i]]] for n, i in lm.items()},
        right_side="hm08.mirror of the left id",
        measurements_mm=m,
        cuff_heights_m={k: round(v * m["inseam"] / 872, 3) for k, v in CUFFS.items()},
        regions=list(REGIONS))


def skin_weights(co):
    """The weights that ship, from MPFB's default ones: pelvis, metacarpal and second limb bones are folded into their
    parents (as the 63-bone rig will do), then the hips and hands are smoothed where plain linear skinning folds faces,
    keeping at most four bones per vertex (what glTF takes). {bone: per-vertex weight}"""
    W = {b: w[:N_BODY].copy() for b, w in WEIGHTS.items() if w[:N_BODY].any()}
    into = {"spine05": ["pelvis.L", "pelvis.R", "root"]}
    for s in (".L", ".R"):
        into["wrist" + s] = ["metacarpal%d%s" % (i, s) for i in range(1, 5)]
        into["upperleg01" + s] = ["upperleg02" + s]        # split again at the end
        into["lowerleg01" + s] = ["lowerleg02" + s]
    for to, sources in into.items():
        for b in sources:
            if b in W:
                W[to] = W.get(to, 0) + W.pop(b)
    J = joints(co)
    p = np.c_[np.abs(co[:N_BODY, 0]), co[:N_BODY, 1], co[:N_BODY, 2]]
    faces = np.load(PATH)["skin_faces"]
    e = np.unique(np.sort(np.concatenate([faces[:, [i, (i + 1) % 4]] for i in range(4)]), 1), axis=0)
    deg = np.maximum(np.bincount(e.ravel(), minlength=N_BODY), 1)[:, None]
    names = list(W)
    M = np.stack([W[b] for b in names], 1)
    M /= np.maximum(M.sum(1), 1e-9)[:, None]
    hands = (branch("wrist.L") + branch("wrist.R"))[:N_BODY] > 0.5
    hips = np.linalg.norm(p - J["upperleg01.L"][0], axis=1) < 0.23
    armpit = np.linalg.norm(p - (0.20, -0.02, J["upperarm01.L"][0][2] - 0.11), axis=1) < 0.065
    for mask, iters, rounds in ((hips, 5, 30), (hands, 10, 10), (armpit, 5, 12)):
        for _ in range(rounds):
            for _ in range(iters):
                acc = np.zeros_like(M)
                np.add.at(acc, e[:, 0], M[e[:, 1]])
                np.add.at(acc, e[:, 1], M[e[:, 0]])
                M[mask] = 0.5 * M[mask] + 0.5 * (acc / deg)[mask]
            M = np.stack(list(top4({i: M[:, i] for i in range(M.shape[1])}).values()), 1)
    out = {b: M[:, i] for i, b in enumerate(names)}
    # give the thigh back its two bones in MPFB's proportion: the 63-bone rig takes the thigh from upperleg02 and the
    # twist bone from upperleg01, so the merged weight alone would put the whole thigh on the twist bone
    for s_ in (".L", ".R"):
        one, two = (WEIGHTS["upperleg0%d%s" % (i, s_)][:N_BODY] for i in (1, 2))
        num, den = two.copy(), one + two
        for _ in range(60):                             # spread the ratio to where smoothing carried the weight
            for v in (num, den):
                acc = np.zeros(N_BODY)
                np.add.at(acc, e[:, 0], v[e[:, 1]])
                np.add.at(acc, e[:, 1], v[e[:, 0]])
                v[:] = 0.5 * v + 0.5 * acc / deg[:, 0]
        ratio = np.where(den > 1e-9, num / np.maximum(den, 1e-9), 0.0)
        total = out["upperleg01" + s_]
        out["upperleg01" + s_], out["upperleg02" + s_] = total * (1 - ratio), total * ratio
        # where the split would cost another bone its place among the four, the larger half takes the whole weight
        full_ = (np.stack(list(out.values()), 1) > 0).sum(1) > 4
        out["upperleg01" + s_] = np.where(full_, total * (ratio < 0.5), out["upperleg01" + s_])
        out["upperleg02" + s_] = np.where(full_, total * (ratio >= 0.5), out["upperleg02" + s_])
    return top4(out)


def top4(W):
    """The weights as they ship: the four largest per vertex, renormalised (what glTF takes)."""
    names = list(W)
    M = np.stack([W[b] for b in names], 1)
    drop = np.argsort(-M, axis=1)[:, 4:]
    np.put_along_axis(M, drop, 0.0, axis=1)
    M /= np.maximum(M.sum(1), 1e-9)[:, None]
    return {b: M[:, i] for i, b in enumerate(names)}
