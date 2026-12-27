"""The interface between head and body (avatar/docs/BODY.md). Pure numpy.

The head owns every vertex on or above the ring, a fixed surface z = ring_z(y): 1.540 m under the chin, 1.560 m at the
nape. Those vertices are exactly the head's coordinates, whatever the body is. Below the ring the body's neck is bent
to meet the head with a bilaplacian displacement that dies out at REACH, so the two never show a step.
"""
import os

import numpy as np

N_BODY = 13380
RING_Y, RING_Z = (-0.090, -0.040), (1.540, 1.560)
REACH = 1.440           # the body below this height never moves
HALF_W = 0.13           # the ring is inside |x| < HALF_W; shoulders are always body
INDEX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../data/body_index.npz")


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
