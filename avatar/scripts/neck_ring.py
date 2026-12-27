"""The interface between head and body (avatar/docs/BODY.md). Pure numpy.

The head owns every vertex on or above the ring, a fixed surface z = ring_z(y): 1.540 m under the chin, 1.560 m at the
nape. After join() those vertices are exactly the head's coordinates, whatever the body is (widen() then moves the neck
skin on both sides of the ring). Below the ring the body's neck is bent
to meet the head with a bilaplacian displacement that dies out at REACH, so the two never show a step.
"""
import os

import numpy as np

N_BODY = 13380
RING_Y, RING_Z = (-0.090, -0.040), (1.540, 1.560)
REACH = 1.440           # the body below this height never moves
HALF_W = 0.13           # the ring is inside |x| < HALF_W; shoulders are always body
INDEX = os.path.join(os.environ.get("AV_BODY_DATA") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "../data"),
                     "body_index.npz")


def ring_z(y):
    return np.interp(y, RING_Y, RING_Z)


def head_owned(head):
    """Per-vertex mask, from the frozen head's own coordinates (so it does not depend on the body)."""
    return (head[:, 2] >= ring_z(head[:, 1])) & (np.abs(head[:, 0]) < HALF_W)


def compute_masks(head):
    """(head-owned over all vertices, free-to-bend over the skin), from a head. Frozen into body_index.npz."""
    own = head_owned(head)
    free = ~own[:N_BODY] & (head[:N_BODY, 2] > REACH) & (np.abs(head[:N_BODY, 0]) < 0.11)
    return own, free


def masks(head):
    """The frozen ring: the stored vertex lists, so that a new head shape cannot move the seam."""
    if os.path.exists(INDEX):
        z = np.load(INDEX)
        if "ring_own" in z.files:
            return z["ring_own"], z["ring_free"]
    return compute_masks(head)


# The upper neck is widened after the join, across the ring: head-owned neck skin moves too, and nothing on the face,
# ears or scalp does. The weight (fraction added to |x|; depth grows by DEPTH times it, about AXIS_Y) is ONE smooth
# field: a bilaplacian fit, held at zero on the locked skin (so it leaves it with zero slope, no crease) and pulled
# softly towards TARGET low on the neck.
AXIS_Y, DEPTH = -0.03, 0.66
JAW_LINE = ((-0.12, -0.06, 0.0), (1.560, 1.578, 1.612))     # locked from this height up, in front (y, z)
NAPE_LINE = ((0.0, 0.02, 0.05), (1.596, 1.592, 1.600))      # ... behind, on the midline: the nape hairline
SIDE_TOP = 1.622                                            # ... behind, off the midline (below ears and hair)
LOCK_LOW, LOCK_X = 1.500, 0.090                             # locked below this height and outside this half width
TARGET = ((1.530, 1.575), (0.118, 0.129))                   # pulled-to widening per z, for |x| < 0.068
TARGET_Z, TARGET_X, STIFF = (1.520, 1.578), 0.075, 0.087    # where the pull acts, and its strength


def _smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def neck_weight(joined, mouth_inside, ears, faces):
    """Widening fraction per skin vertex. Frozen into body_index.npz, so that a new head shape does not change who moves."""
    if os.path.exists(INDEX):
        z = np.load(INDEX)
        if "neck_w" in z.files:
            return z["neck_w"]
    x, y, z = np.abs(joined[:N_BODY, 0]), joined[:N_BODY, 1], joined[:N_BODY, 2]
    behind = np.interp(y, *NAPE_LINE)
    behind += (SIDE_TOP - behind) * _smooth(0.030, 0.052, x)
    lock = (z >= np.where(y <= 0, np.interp(y, *JAW_LINE), behind)) | (z < LOCK_LOW) | (x > LOCK_X)
    lock[mouth_inside] = True
    lock[ears[ears < N_BODY]] = True
    free = np.flatnonzero(~lock)
    adj = [set() for _ in range(N_BODY)]
    for f in faces:
        for a, b in zip(f, list(f[1:]) + [f[0]]):
            if a < N_BODY and b < N_BODY:
                adj[a].add(b); adj[b].add(a)
    rows = sorted(set(free.tolist()) | {j for i in free for j in adj[i]})
    col = {v: k for k, v in enumerate(free.tolist())}
    L = np.zeros((len(rows), len(free)))
    for r, i in enumerate(rows):
        if i in col:
            L[r, col[i]] += 1
        for j in adj[i]:
            if j in col:
                L[r, col[j]] -= 1 / len(adj[i])
    pull = STIFF * ((z[free] >= TARGET_Z[0]) & (z[free] <= TARGET_Z[1]) & (x[free] < TARGET_X))
    want = np.interp(z[free], *TARGET) * _smooth(0.090, 0.068, x[free])
    w = np.zeros(N_BODY)
    w[free] = np.linalg.solve(L.T @ L + np.diag(pull + 1e-10), pull * want)
    w = np.maximum(w, 0)
    w[w < 1e-5] = 0
    return w


def widen(co, w):
    """Apply the neck widening; helpers other than joint cubes follow the nearest skin."""
    from mpfb_np import RIG, cube
    d = np.zeros((len(co), 3))
    d[:N_BODY, 0] = co[:N_BODY, 0] * w
    d[:N_BODY, 1] = (co[:N_BODY, 1] - AXIS_Y) * w * DEPTH
    joint = {i for b in RIG for end in ("head", "tail") if RIG[b][end]["strategy"] == "CUBE" for i in cube(b, end)}
    ids = np.array([i for i in range(N_BODY, len(co)) if i not in joint])
    ids = ids[(co[ids, 2] > 1.44) & (co[ids, 2] < 1.66)]
    for a in range(0, len(ids), 256):
        i = ids[a:a + 256]
        d[i] = d[((co[i][:, None] - co[None, :N_BODY]) ** 2).sum(2).argmin(1)]
    return co + d


def solve(d, free, faces):
    """Bilaplacian fill of the displacement d (skin vertices) on the vertices flagged free; the others stay."""
    adj = [set() for _ in range(N_BODY)]
    for f in faces:
        for a, b in zip(f, list(f[1:]) + [f[0]]):
            if a < N_BODY and b < N_BODY:
                adj[a].add(b); adj[b].add(a)
    ids = np.flatnonzero(free)
    rows = set(ids.tolist())                        # equations: free vertices and their neighbours
    rows |= {j for i in ids for j in adj[i]}
    rows = sorted(rows)
    cols = sorted(set(rows) | {j for i in rows for j in adj[i]})
    col = {v: k for k, v in enumerate(cols)}
    L = np.zeros((len(rows), len(cols)))
    for r, i in enumerate(rows):
        L[r, col[i]] = 1
        for j in adj[i]:
            L[r, col[j]] -= 1 / len(adj[i])
    unknown = np.array([col[i] for i in ids])
    known = d[cols].copy()
    known[unknown] = 0
    A, rhs = L[:, unknown], -L @ known
    out = d.copy()
    out[ids] = np.linalg.solve(A.T @ A + 1e-9 * np.eye(len(ids)), A.T @ rhs)
    return out


def join(body, head, faces):
    own, free = masks(head)
    d = np.where(own[:N_BODY, None], head[:N_BODY] - body[:N_BODY], 0.0)
    d = solve(d, free, faces)
    out = body.copy()
    out[:N_BODY] += d
    out[own] = head[own]                            # head skin, eyes, teeth, tongue and head joint cubes
    return out
