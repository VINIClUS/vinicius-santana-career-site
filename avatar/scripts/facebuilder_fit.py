#!/usr/bin/env python
"""Fit a neutral FaceBuilder head to the private reference photos, headless, offline.

Rebuild, from the repo root. avatar/work/kt/run.sh runs this file under
`bwrap --unshare-net`; the fit refuses to open a photo while a network interface is up.
  avatar/work/kt/run.sh fit --name main --pins avatar/work/kt/pins_final.json \\
      --fixed-focal 4=1000 --fixed-focal 6=1900 --fixed-focal 5=1500
  avatar/work/kt/run.sh export --name main
(stiffer variant: same fit with --name stiff --shape-rigidity 2)

Needs avatar/work/kt/{core,venv}. Writes numbers to avatar/work/kt/fit/<name>/, meshes to
avatar/work/kt/export/<name>/ and every image with photo pixels to ~/Pictures/avatar-refs/fb/.
Image coordinates are top-left origin, after un-mirroring photos 4 and 5.
"""
import argparse
import heapq
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
KT = ROOT / 'avatar/work/kt'
REFS = Path.home() / 'Pictures/avatar-refs'
PRIVATE = REFS / 'fb'
MIRRORED = {'4', '5'}
KEYFRAME = {'4': 1, '5': 2, '6': 3}

sys.path.insert(0, str(KT / 'core/pykeentools_installation/pykeentools'))
import pykeentools as pkt  # noqa: E402

# KeenTools is y-up, +z out of the face; export is z-up, face towards -y.
TO_Z_UP = np.array([[1., 0, 0], [0, 0, 1], [0, -1, 0]])


def require_offline():
    with open('/proc/net/dev') as fh:
        names = [ln.split(':')[0].strip() for ln in fh.readlines()[2:]]
    if any(n != 'lo' for n in names):
        sys.exit('refusing to open photos with network up: use bwrap --unshare-net')


class Camera(pkt.FaceBuilderCameraInputI):
    """Pinhole camera per keyframe; focal in pixels, updated after each solve."""

    def __init__(self):
        super().__init__()
        self.size, self.focal = {}, {}

    def projection(self, k):
        w, h = self.size[k]
        f, near, far = self.focal[k], 0.1, 1000.0
        d = near - far
        return np.array([[f, 0, 0, 0], [0, f, 0, 0],
                         [-w / 2, -h / 2, (near + far) / d, -1],
                         [0, 0, 2 * near * far / d, 0]], dtype=np.float64).T

    def view(self, k):
        return np.eye(4)

    def image_size(self, k):
        return self.size[k]


def load_photo(pid):
    """Top-down RGB uint8, un-mirrored, held in memory only."""
    require_offline()
    img = np.asarray(Image.open(REFS / f'{pid}.png').convert('RGB'))
    return img[:, ::-1].copy() if pid in MIRRORED else img


def core_image(img):
    """Blender-style pixels as the add-on passes them: float RGBA, row 0 at bottom."""
    out = np.ones(img.shape[:2] + (4,), np.float32)
    out[:, :, :3] = img[::-1] / 255.0
    return out


class Fit:
    def __init__(self, photos, rig_shape=None, rig_expr=None, fixed_focal=None):
        self.cam = Camera()
        self.fb = pkt.FaceBuilder(self.cam)
        self.photos = photos
        self.fixed_focal = fixed_focal or {}
        models = self.fb.models_list()
        self.high = 0  # "high poly"
        assert len(models) == 3
        self.fb.select_model(self.high)
        for i in range(len(self.fb.masks())):
            self.fb.set_mask(i, True)
        if rig_shape is not None:
            self.fb.set_shape_rigidity(rig_shape)
        if rig_expr is not None:
            self.fb.set_expressions_rigidity(rig_expr)
        self.img = {p: load_photo(p) for p in photos}

    def configure(self):
        self.fb.set_use_emotions(True)
        self.fb.set_varying_focal_length_estimation()
        for k in self.fb.keyframes():
            pid = next(p for p in self.photos if KEYFRAME[p] == k)
            self.fb.set_focal_length_fixed_at(k, pid in self.fixed_focal)

    def update_focals(self):
        for p in self.photos:
            k = KEYFRAME[p]
            if self.fb.is_key_at(k) and p not in self.fixed_focal:
                self.cam.focal[k] = float(self.fb.focal_length_at(k))

    def solve(self, pid, times=1):
        for _ in range(times):
            self.configure()
            self.fb.solve_for_current_pins(KEYFRAME[pid])
            self.update_focals()

    def auto_align(self):
        for p in self.photos:
            k, img = KEYFRAME[p], self.img[p]
            h, w = img.shape[:2]
            self.cam.size[k] = (w, h)
            self.cam.focal[k] = self.fixed_focal.get(p, 1.4 * max(w, h))
            self.fb.set_centered_geo_keyframe(k)
            self.configure()
            data = core_image(img)
            faces = self.fb.detect_faces(data, 1.0)
            if not faces:
                sys.exit(f'no face detected in photo {p}')
            face = max(faces, key=lambda f: abs((f.xy_max[0] - f.xy_min[0]) *
                                                (f.xy_max[1] - f.xy_min[1])))
            if not self.fb.detect_face_pose(k, face):
                sys.exit(f'no face pose for photo {p}')
            self.fb.remove_pins(k)
            self.fb.add_preset_pins_and_solve(k)
            self.update_focals()
            print(f'photo {p}: faces={len(faces)} preset pins={self.fb.pins_count(k)} '
                  f'focal={self.cam.focal[k]:.0f}px')
        for _ in range(3):
            for p in self.photos:
                self.solve(p)

    def vertices(self, pid=None):
        """Posed-expression vertices for a photo, or neutral identity if pid is None."""
        if pid is None:
            return np.array(self.fb.applied_args_vertices(), dtype=np.float64)
        return np.array(self.fb.applied_args_model_vertices_at(KEYFRAME[pid]),
                        dtype=np.float64)

    def project(self, pid, pts):
        """Object points -> (top-down pixels, camera-space depth)."""
        k = KEYFRAME[pid]
        model = np.array(self.fb.model_mat(k), dtype=np.float64)
        hom = np.c_[pts, np.ones(len(pts))]
        clip = hom @ (self.cam.projection(k) @ model).T
        xy = clip[:, :2] / clip[:, 3:4]
        xy[:, 1] = self.cam.size[k][1] - xy[:, 1]
        return xy, clip[:, 3]

    def add_manual(self, pid, vertex, x, y):
        """Drag the surface point at `vertex` to image position (x, y)."""
        k = KEYFRAME[pid]
        h = self.cam.size[k][1]
        verts = self.vertices(pid)
        start = self.project(pid, verts[[vertex]])[0][0]
        # Silhouette vertices miss the ray cast: step inwards until one hits.
        angles = np.linspace(0, 2 * np.pi, 16, endpoint=False)
        offsets = [np.zeros(2)] + [r * np.array([np.cos(a), np.sin(a)])
                                   for r in (2, 4, 6, 9) for a in angles]
        for off in offsets:
            sx, sy = start + off
            if self.fb.add_pin(k, (float(sx), float(h - sy))) is None:
                continue
            index = self.fb.pins_count(k) - 1
            point = self.fb.pin(k, index).surface_point
            ids = list(point.geo_point_idxs)
            hit = np.array(point.barycentric_coordinates) @ verts[ids]
            if np.linalg.norm(hit - verts[vertex]) < 0.12:  # ~1.3 cm
                self.fb.move_pin(k, index, (float(x + off[0]), float(h - y - off[1])))
                return True
            self.fb.remove_pin(k, index)
        print(f'  photo {pid}: vertex {vertex} not pinnable (hidden)')
        return False

    def residuals(self, pid):
        """(projected, pinned) positions in pixels, row 0 at bottom, and errors."""
        pins = self.fb.projected_pins(KEYFRAME[pid])
        pts = np.array([np.array(p.object_point) for p in pins])
        proj = self.project(pid, pts)[0]
        proj[:, 1] = self.cam.size[KEYFRAME[pid]][1] - proj[:, 1]
        target = np.array([np.array(p.img_pos) for p in pins])
        return proj, target, np.linalg.norm(proj - target, axis=1)

    def faces(self):
        me = self.fb.applied_args_model().mesh(0)
        return [[me.face_point(i, j) for j in range(me.face_size(i))]
                for i in range(me.faces_count())]


def overlay(fit, pid, faces, out_path, scale=None):
    h_img = fit.img[pid].shape[0]
    """Wireframe of front-facing polygons plus pins, cropped to the head."""
    verts = fit.vertices(pid)
    xy, depth = fit.project(pid, verts)
    lo, hi = xy.min(0), xy.max(0)
    pad = 0.04 * (hi - lo).max()
    x0, y0 = np.maximum(lo - pad, 0).astype(int)
    h, w = fit.img[pid].shape[:2]
    x1, y1 = np.minimum(hi + pad, [w, h]).astype(int)
    s = scale or 1024 / max(x1 - x0, y1 - y0)
    base = Image.fromarray(fit.img[pid][y0:y1, x0:x1]).resize(
        (int((x1 - x0) * s), int((y1 - y0) * s)), Image.LANCZOS)
    draw = ImageDraw.Draw(base, 'RGBA')
    p = (xy - [x0, y0]) * s
    for f in faces[::1]:
        a, b, c = p[f[0]], p[f[1]], p[f[2]]
        if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < 0:
            draw.line([tuple(p[i]) for i in f + f[:1]], fill=(0, 255, 170, 60))
    proj, target, _ = fit.residuals(pid)
    for a, b in zip(proj, target):
        a = (np.array([a[0], h_img - a[1]]) - [x0, y0]) * s
        b = (np.array([b[0], h_img - b[1]]) - [x0, y0]) * s
        draw.line([tuple(a), tuple(b)], fill=(255, 0, 0, 255), width=2)
        draw.ellipse([*(b - 3), *(b + 3)], outline=(255, 255, 0, 255))
    base.save(out_path)
    return {'crop': [int(x0), int(y0)], 'scale': float(s)}


def run_fit(args):
    photos = args.photos.split(',')
    focal = {k: float(v) for k, v in (s.split('=') for s in args.fixed_focal)}
    fit = Fit(photos, args.shape_rigidity, args.expression_rigidity, focal)
    fit.auto_align()
    pins = json.loads(Path(args.pins).read_text()) if args.pins else {}
    for p in photos:
        added = sum(fit.add_manual(p, *row) for row in pins.get(p, []))
        if added:
            print(f'photo {p}: {added} manual pins')
            fit.solve(p)
    for _ in range(args.rounds):
        for p in photos:
            fit.solve(p)

    out = KT / 'fit' / args.name
    out.mkdir(parents=True, exist_ok=True)
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    faces = fit.faces()
    stats = {}
    for p in photos:
        _, _, err = fit.residuals(p)
        k = KEYFRAME[p]
        h, w = fit.img[p].shape[:2]
        verts = fit.vertices(p)
        _, depth = fit.project(p, verts)
        stats[p] = {
            'pins': int(len(err)), 'rms_px': float(np.sqrt((err ** 2).mean())),
            'max_px': float(err.max()), 'focal_px': fit.cam.focal[k],
            'focal_35mm_equiv': fit.cam.focal[k] * 36 / max(w, h),
            'px_per_model_unit': float(fit.cam.focal[k] / depth.mean()),
        }
        stats[p].update(overlay(fit, p, faces, PRIVATE / f'ov_{args.name}_{p}.png'))
    print(json.dumps(stats, indent=1))
    (out / 'stats.json').write_text(json.dumps(stats, indent=1))
    np.savez(out / 'fit.npz', neutral=fit.vertices(),
             **{f'posed_{p}': fit.vertices(p) for p in photos},
             **{f'px_{p}': fit.project(p, fit.vertices(p))[0] for p in photos},
             **{f'depth_{p}': fit.project(p, fit.vertices(p))[1] for p in photos})
    (out / 'faces.json').write_text(json.dumps(faces))
    (out / 'serial.txt').write_text(fit.fb.serialize())

# Vertex indices on FaceBuilder 2026.4.0 "high poly" (18024 points). R/L are the
# subject's own right and left (left = +X).
LANDMARKS = {
    'glabella': 1330, 'nasion': 5384, 'nose_tip': 5722, 'subnasale': 5406,
    'upper_lip_top': 8887, 'stomion': 9805, 'lower_lip_bottom': 8882,
    'sublabiale': 9249, 'pogonion': 8352, 'gnathion': 9317, 'menton': 9331,
    'brow_inner_R': 3, 'brow_inner_L': 7, 'brow_outer_R': 3054, 'brow_outer_L': 3277,
    'eye_outer_R': 4276, 'eye_outer_L': 4275, 'eye_inner_R': 10150, 'eye_inner_L': 10036,
    'eyelid_up_R': 1857, 'eyelid_up_L': 1892, 'eyelid_low_R': 4394, 'eyelid_low_L': 4366,
    'nose_wing_R': 5701, 'nose_wing_L': 5089, 'mouth_corner_R': 7848, 'mouth_corner_L': 8645,
    'zygion_R': 608, 'zygion_L': 3620, 'gonion_R': 7545, 'gonion_L': 8232,
    'ear_top_R': 10598, 'ear_top_L': 11407, 'ear_lobe_R': 10638, 'ear_lobe_L': 11873,
    'ear_back_R': 11430, 'ear_back_L': 12829, 'ear_out_R': 11381, 'ear_out_L': 11725,
}
# Vertical distances used to set the scale, in mm (+-3).
KNOWN_VERTICAL = [
    ('brow_lower', 'subnasale', 57.5), ('subnasale', 'menton', 77.5),
    ('subnasale', 'upper_lip_top', 15.0), ('upper_lip_top', 'stomion', 7.0),
    ('stomion', 'lower_lip_bottom', 13.0), ('lower_lip_bottom', 'menton', 40.0),
]


def path_length(verts, faces, start, goal):
    """Shortest path over edges and quad diagonals."""
    links = {}
    for f in faces:
        for i, a in enumerate(f):
            for b in f[i + 1:]:
                links.setdefault(a, set()).add(b)
                links.setdefault(b, set()).add(a)
    queue, seen = [(0.0, start)], set()
    while queue:
        dist, v = heapq.heappop(queue)
        if v == goal:
            return dist
        if v not in seen:
            seen.add(v)
            for n in links[v]:
                heapq.heappush(queue, (dist + float(np.linalg.norm(verts[n] - verts[v])), n))
    raise ValueError('no path')


def landmarks(verts):
    """Named points on z-up vertices, including the derived lower brow edge."""
    out = {name: verts[i] for name, i in LANDMARKS.items()}
    for side, sign in (('R', -1), ('L', 1)):
        near = np.array([sign * 0.30, -0.955, 0.455])  # model units
        i = int(np.argmin(np.linalg.norm(verts - near, axis=1)))
        out[f'brow_lower_{side}'] = verts[i]
    out['brow_lower'] = (out['brow_lower_R'] + out['brow_lower_L']) / 2
    return out


def run_export(args):
    src = KT / 'fit' / args.name
    verts = np.load(src / 'fit.npz')['neutral'] @ TO_Z_UP
    faces = json.loads((src / 'faces.json').read_text())
    # Outward winding: a closed-ish surface should enclose positive volume.
    vol = sum(np.dot(verts[f[0]], np.cross(verts[f[i]], verts[f[i + 1]]))
              for f in faces for i in range(1, len(f) - 1))
    if vol < 0:
        faces = [f[::-1] for f in faces]
    lm = landmarks(verts)
    mm = [known / abs(lm[a][2] - lm[b][2]) for a, b, known in KNOWN_VERTICAL]
    mm_per_unit = float(args.mm_per_unit or np.median(mm))
    origin = (lm['eye_outer_R'] + lm['eye_outer_L'] + lm['eye_inner_R'] + lm['eye_inner_L']) / 4
    origin[0] = 0.0
    k = mm_per_unit / 1000
    verts = (verts - origin) * k
    lm = {n: (p - origin) * k for n, p in lm.items()}

    def dist(a, b, axis=None):
        d = lm[a] - lm[b]
        return float(1000 * (np.linalg.norm(d) if axis is None else abs(d[axis])))

    checks = {f'{a}..{b}': [round(dist(a, b, 2), 1), known] for a, b, known in KNOWN_VERTICAL}
    for side in 'RL':
        checks[f'gonion_below_stomion_{side}'] = [
            round(float(1000 * (lm['stomion'][2] - lm[f'gonion_{side}'][2])), 1), 16.0]
        checks[f'jaw_edge_gonion_menton_{side}'] = [round(1000 * path_length(
            verts, faces, LANDMARKS[f'gonion_{side}'], LANDMARKS['menton']), 1), 120.0]
    sizes = {n: round(dist(a, b), 1) for n, a, b in (
        ('interpupil_approx', 'eyelid_up_R', 'eyelid_up_L'),
        ('outer_eye_span', 'eye_outer_R', 'eye_outer_L'),
        ('nose_width', 'nose_wing_R', 'nose_wing_L'),
        ('mouth_width', 'mouth_corner_R', 'mouth_corner_L'),
        ('bizygomatic', 'zygion_R', 'zygion_L'), ('bigonial', 'gonion_R', 'gonion_L'),
        ('nasion_menton', 'nasion', 'menton'), ('ear_height_R', 'ear_top_R', 'ear_lobe_R'),
        ('ear_height_L', 'ear_top_L', 'ear_lobe_L'))}
    sizes['nose_projection'] = round(dist('nose_tip', 'subnasale', 1), 1)
    sizes['head_width_over_ears'] = round(dist('ear_out_R', 'ear_out_L', 0), 1)

    out = KT / 'export' / args.name
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f'head_{args.name}.obj', 'w') as fh:
        fh.write('# metres, Z up, facing -Y. Blender import: forward_axis=Y, up_axis=Z\n')
        fh.writelines('v %.6f %.6f %.6f\n' % tuple(v) for v in verts)
        fh.writelines('f ' + ' '.join(str(i + 1) for i in f) + '\n' for f in faces)
    sizes_arr = np.array([len(f) for f in faces])
    np.savez(out / f'head_{args.name}.npz', vertices=verts,
             face_vertices=np.concatenate(faces), face_sizes=sizes_arr,
             landmark_names=np.array(list(lm)), landmark_points=np.array(list(lm.values())))
    report = {'mm_per_unit': mm_per_unit, 'scale_votes_mm_per_unit': [round(float(x), 1) for x in mm],
              'vertices': len(verts), 'faces': len(faces),
              'checks_mm_measured_known': checks, 'sizes_mm': sizes,
              'landmarks_m': {n: [round(float(c), 5) for c in p] for n, p in lm.items()}}
    (out / 'landmarks.json').write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != 'landmarks_m'}))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    f = sub.add_parser('fit')
    f.add_argument('--photos', default='4,6,5')
    f.add_argument('--name', default='all')
    f.add_argument('--pins', help='json {photo: [[vertex, x, y], ...]}')
    f.add_argument('--rounds', type=int, default=3)
    f.add_argument('--shape-rigidity', type=float)
    f.add_argument('--expression-rigidity', type=float)
    f.add_argument('--fixed-focal', action='append', default=[], metavar='PHOTO=PX')
    f.set_defaults(func=run_fit)
    e = sub.add_parser('export')
    e.add_argument('--name', default='main')
    e.add_argument('--mm-per-unit', type=float, help='default: median of the known distances')
    e.set_defaults(func=run_export)
    a = ap.parse_args()
    a.func(a)
