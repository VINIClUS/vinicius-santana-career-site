"""Bake the hair atlas from temporary strand geometry. No downloaded textures.

    avatar/scripts/blender.sh --python avatar/scripts/hair_bake.py

Strands are laid flat, already in atlas layout, U (image x) running from root to tip, and photographed straight
down. On a flat plane the world normal is the tangent-space normal, so no cage or selected-to-active bake is
needed. Writes avatar/textures/hair_color.png (RGBA, alpha for the cards), hair_normal.png, hair_orm.png.

Atlas, 2048 x 2048, v measured from the bottom as in Blender UVs:
    v 0.25 .. 1.00   six lock strips of 256 px            (opaque)
    v 0.125 .. 0.25  one strip for the base shell          (opaque)
    v 0.00 .. 0.125  eight card tiles of 256 x 256 px      (alpha)
"""
import argparse
import math
import os
import struct
import sys
import tempfile
import zlib

import bpy
import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
while not os.path.isdir(os.path.join(ROOT, "avatar", "scripts")) and os.path.dirname(ROOT) != ROOT:
    ROOT = os.path.dirname(ROOT)

N = 2048
SEED = 23
BASE_RGB = (0x2C, 0x22, 0x1B)          # the hair colour (lit front renders about #2E211A in the studio)
ROOT_GAIN, TIP_GAIN = 0.76, 1.20       # brightness at the root and at the tip
TIP_WARM = (1.03, 1.0, 0.96)           # tint multiplier at the tip
STRAND_VAR = 0.13                      # per-strand brightness spread
AO_IN_COLOUR = 0.45                    # how much of the baked AO is multiplied into the colour
NORMAL_STRENGTH = 0.75
ROUGH_LO, ROUGH_HI = 0.58, 0.70
LOCK_STRIPS = [(256 * (2 + i), 256) for i in range(6)]     # (bottom px, height px)
BASE_STRIP = (256, 256)
SKIN_FADE = (0x80, 0x5A, 0x48)         # skin showing between very short hair: end of the shell and stubble only
SKIN_BASE, SKIN_STUBBLE = 0.22, 0.18    # most lean towards it (under 25 %)
BASE_FADE = 0.75                       # U where the base strip starts to lean towards the skin
BASE_BREAK = 0.87                      # U where it starts to break up into threads
CARD_TILES = 8                                             # along the bottom row, 256 px each


# ---------------------------------------------------------------- strand geometry

def tube(V, F, A, pts, radii, rnd, u):
    """Half tube lying on the plane: pts (n,3), radius per point; attributes (random, along) per vertex."""
    k = 5
    base = len(V)
    for i, (p, r) in enumerate(zip(pts, radii)):
        t = pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]
        side = np.array([-t[1], t[0], 0.0])
        side /= np.linalg.norm(side) + 1e-9
        for j in range(k):
            a = math.pi * j / (k - 1)
            V.append(p + side * (math.cos(a) * r) + np.array([0, 0, math.sin(a) * r * 0.9]))
            A.append((rnd, u[i]))
    for i in range(len(pts) - 1):
        for j in range(k - 1):
            a = base + i * k + j
            F.append((a, a + k, a + k + 1, a + 1))


def strip_strands(V, F, A, rng, y0, h, clumps, per_clump, radius=(1.6, 3.4)):
    """Opaque strip: clumps of strands running the whole width, gathering and parting on the way."""
    n = 48
    x = np.linspace(-24, N + 24, n)
    s = np.clip(x / N, 0, 1)
    for c in range(clumps):
        centre = y0 + h * (c + 0.5 + rng.uniform(-.3, .3)) / clumps
        phase, amp = rng.uniform(0, 6.28), rng.uniform(5, 13)
        lift = rng.uniform(2, 20)
        for _ in range(per_clump):
            off = rng.normal(0, h / clumps * 0.34)
            gather = 1.0 - 0.45 * s ** 2
            y = centre + off * gather + amp * np.sin(phase + s * rng.uniform(3.0, 4.2)) + 2.0 * np.sin(
                rng.uniform(0, 6.28) + s * 14)
            z = lift + rng.uniform(-4, 6) - (off / (h / clumps)) ** 2 * 8
            r = rng.uniform(*radius) * (1.0 - 0.45 * s ** 3)
            tube(V, F, A, np.stack([x, y, np.full(n, z)], 1), r, rng.random(), s)


SPARSE = {0: 150, 1: 120}          # the hem tiles: strands they had when they were dense


def card_strands(V, F, A, rng, x0, kind, count=None):
    """Card tile: dense at the root (left), strands of uneven length thinning to points."""
    # 0 stubble, 1 short, 2 medium (taper cards), 3-5 lock ends (gathering to a point), 6 flyaways, 7 forehead edge
    had = count
    count, spread, long = [(38, 112, .98), (70, 112, .98), (100, 112, .97), (55, 80, .98),
                           (38, 70, .96), (46, 96, .9), (9, 30, .98), (112, 116, .95)][kind]
    count = had or count
    kind = 2 if kind == 7 else kind
    gather = 0.06 if kind < 3 else 0.55
    n = 24
    for i in range(count):
        length = long * (rng.uniform([0.25, 0.35, 0.45][kind], 1.0) if kind < 3 else rng.uniform(0.55, 1.0) ** 0.6) * 256
        s = np.linspace(0, 1, n)
        off = rng.uniform(-1, 1) * spread
        if kind >= 6:
            off *= 0.4
        bend = rng.uniform(-14, 14) + (26 if kind >= 6 else 6) * math.sin(kind)
        start = rng.uniform(0, 46) if kind < 6 else 0.0      # ragged root, never a straight edge
        x = x0 + 2 + start + s * min(length, 250 - start)
        y = 128 + off * (1.0 - gather * s ** 1.5) + bend * s ** 2 + 3 * np.sin(rng.uniform(0, 6.28) + s * 7)
        z = rng.uniform(2, 16)
        r = rng.uniform(1.7, 3.0) * (1.0 - 0.75 * s ** 2.2)
        if kind < 3:
            r = r * 0.72                                             # fine hem hair: density does the fading
        if kind >= 6:
            r = r * 0.9
        tube(V, F, A, np.stack([x, y, np.full(n, z)], 1), r, rng.random(), s * length / 256)


def plane(V, F, A, x0, y0, x1, y1, rnd, z=-1.0):
    base = len(V)
    for x, y, u in ((x0, y0, 0), (x1, y0, 1), (x1, y1, 1), (x0, y1, 0)):
        V.append(np.array([x, y, z], float))
        A.append((rnd, u))
    F.append((base, base + 1, base + 2, base + 3))


# ---------------------------------------------------------------- photography

def render_passes(meshes):
    """meshes: list of (V, F, A). Returns normal (N,N,4) and data (N,N,4) as floats, row 0 = bottom."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    V, F, A = [], [], []
    for v, f, a in meshes:
        o = len(V)
        V += v
        A += a
        F += [tuple(i + o for i in face) for face in f]
    me = bpy.data.meshes.new("strands")
    me.from_pydata([tuple(p / N) for p in V], [], F)
    me.update()
    for p in me.polygons:
        p.use_smooth = True
    attr = me.attributes.new("data", "FLOAT_COLOR", "POINT")
    z = np.array([p[2] for p in V])
    data = np.stack([np.clip((z + 2) / 30, 0, 1), [a[0] for a in A], [a[1] for a in A], np.ones(len(V))], 1)
    attr.data.foreach_set("color", data.astype(np.float32).ravel())
    ob = bpy.data.objects.new("strands", me)
    sc.collection.objects.link(ob)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.type, cam.data.ortho_scale = "ORTHO", 1.0
    cam.location = (0.5, 0.5, 2.0)
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.engine = "BLENDER_EEVEE"
    sc.eevee.taa_render_samples = 16
    sc.render.film_transparent = True
    sc.render.resolution_x = sc.render.resolution_y = N
    sc.view_settings.view_transform = "Raw"
    sc.render.dither_intensity = 0.0
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"

    mat = bpy.data.materials.new("m")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    half = nt.nodes.new("ShaderNodeVectorMath")
    half.operation = "MULTIPLY_ADD"
    half.inputs[1].default_value = half.inputs[2].default_value = (0.5, 0.5, 0.5)
    nt.links.new(geo.outputs["Normal"], half.inputs[0])
    col = nt.nodes.new("ShaderNodeAttribute")
    col.attribute_name = "data"
    me.materials.append(mat)

    result = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, source in enumerate((half.outputs[0], col.outputs["Color"])):
            nt.links.new(source, em.inputs["Color"])
            sc.render.filepath = os.path.join(tmp, "p%d.png" % i)
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(sc.render.filepath)
            img.colorspace_settings.name = "Non-Color"
            img.alpha_mode = "CHANNEL_PACKED"
            a = np.empty(N * N * 4, np.float32)
            img.pixels.foreach_get(a)
            result.append(a.reshape(N, N, 4))
            bpy.data.images.remove(img)
    return result


# ---------------------------------------------------------------- image work

def blur(a, r, passes=2):
    for _ in range(passes):
        for axis in (0, 1):
            pad = [(0, 0)] * a.ndim
            pad[axis] = (r + 1, r)
            c = np.cumsum(np.pad(a, pad, mode="edge"), axis=axis, dtype=np.float64)
            n = a.shape[axis]
            idx = np.arange(n)
            a = (np.take(c, idx + 2 * r + 1, axis) - np.take(c, idx, axis)) / (2 * r + 1)
    return a.astype(np.float32)


def dilate(rgb, alpha):
    """Spread colour under the transparent texels, so that mip levels do not pick up black."""
    out = rgb.copy()
    w = (alpha > 0.5).astype(np.float32)
    for r in (2, 6, 18, 64):
        num, den = blur(out * w[..., None], r, 1), blur(w, r, 1)
        fill = (w < 0.5) & (den > 1e-4)
        out[fill] = (num[fill] / den[fill][:, None])
        w = np.where(fill, 1.0, w)
    out[w < 0.5] = np.array(BASE_RGB, np.float32) / 255
    return out


def write_png(path, a):
    """a: (h, w, c) uint8, row 0 = top. Per-row filter choice, so that the files stay small."""
    h, w, c = a.shape
    x = a.astype(np.int16)
    left = np.zeros_like(x)
    left[:, 1:] = x[:, :-1]
    up = np.zeros_like(x)
    up[1:] = x[:-1]
    ul = np.zeros_like(x)
    ul[1:, 1:] = x[:-1, :-1]
    p = left + up - ul
    pa, pb, pc = abs(p - left), abs(p - up), abs(p - ul)
    paeth = np.where((pa <= pb) & (pa <= pc), left, np.where(pb <= pc, up, ul))
    cand = [((x - f) & 255).astype(np.uint8) for f in (0 * x, left, up, (left + up) >> 1, paeth)]
    score = np.stack([np.abs(f.astype(np.int8).astype(np.int32)).sum((1, 2)) for f in cand])
    best = score.argmin(0)
    raw = b"".join(bytes([best[y]]) + cand[best[y]][y].tobytes() for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    head = struct.pack(">IIBBBBB", w, h, 8, {1: 0, 3: 2, 4: 6}[c], 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def quantise(a, step):
    return (np.clip(np.round(a * 255 / step) * step, 0, 255)).astype(np.uint8)


def bake(out):
    rng = np.random.default_rng(SEED)
    parts = []
    for y0, h in LOCK_STRIPS + [BASE_STRIP]:
        V, F, A = [], [], []
        plane(V, F, A, -20, y0, N + 20, y0 + h, 0.5)
        strip_strands(V, F, A, rng, y0 + 6, h - 12, clumps=8, per_clump=26,
                      radius=(1.1, 3.3) if y0 == BASE_STRIP[0] else (1.6, 3.4))     # shell: 1 to 3, no ropes
        parts.append((V, F, A))
    for k in range(CARD_TILES):
        V, F, A = [], [], []
        if k in SPARSE:                                          # own generator; the shared one draws what it used to,
            card_strands(V, F, A, np.random.default_rng(100 + k), 256 * k, k)
            card_strands([], [], [], rng, 256 * k, k, count=SPARSE[k])           # so the later tiles do not change
        else:
            card_strands(V, F, A, rng, 256 * k, k)
        parts.append((V, F, A))
    normal, data = render_passes(parts)

    alpha = normal[..., 3].copy()
    opaque = np.zeros((N, N), bool)
    opaque[BASE_STRIP[0]:] = True
    alpha[opaque] = 1.0
    height = data[..., 0] * (data[..., 3] > 0.5)
    ao = np.clip(1.0 + 2.6 * (height - blur(height, 7)) + 0.9 * (height - blur(height, 28)), 0.45, 1.0)
    ao = np.where(alpha > 0.02, ao, 1.0)
    ao[:BASE_STRIP[0]] = np.maximum(ao[:BASE_STRIP[0]], 0.86)         # deep AO on fine cards reads as black dashes
    strip = slice(BASE_STRIP[0], BASE_STRIP[0] + BASE_STRIP[1])        # shell: its grooves read as black slivers in a web
    ao[strip] = ao[strip].mean() + (ao[strip] - ao[strip].mean()) * 0.25    # viewer (AO in colour and ORM); same mean
    rnd, along = data[..., 1], data[..., 2]
    # strands keep their own values; only alpha-weighted so that card edges stay clean
    rnd = np.where(normal[..., 3] > 0.3, rnd, 0.5)
    u_img = np.broadcast_to((np.arange(N) / N)[None, :], (N, N)).astype(np.float32).copy()
    tiles = (np.arange(N) % 256 / 256).astype(np.float32)
    u_img[:BASE_STRIP[0]] = tiles[None, :]
    along = np.where(normal[..., 3] > 0.3, along, u_img)
    along[:BASE_STRIP[0]] = 0.80 + 0.20 * along[:BASE_STRIP[0]]       # card roots match what they lie on
    along[:BASE_STRIP[0], 256:768] -= 0.22                  # taper cards (tiles 1, 2) lie on a darker part of the shell
    fade = np.clip((tiles - 0.01) / 0.2, 0, 1)
    alpha[:BASE_STRIP[0]] *= 0.25 + 0.75 * fade[None, :]

    base = np.array(BASE_RGB, np.float32) / 255
    t = np.clip(along, 0, 1)[..., None]
    gain = ROOT_GAIN + (TIP_GAIN - ROOT_GAIN) * t ** 1.4
    tint = 1.0 + (np.array(TIP_WARM, np.float32) - 1.0) * t
    colour = base * gain * tint * (1.0 + STRAND_VAR * (rnd[..., None] * 2 - 1))
    colour *= (1.0 - AO_IN_COLOUR * (1.0 - blur(ao, 1, 1)))[..., None]
    colour *= base.mean() / (colour[opaque].mean() + 1e-6)      # the average stays the colour asked for
    skin = np.array(SKIN_FADE, np.float32) / 255
    x = (np.arange(N) / N).astype(np.float32)
    y0, h = BASE_STRIP
    # base strip: past BASE_FADE each thread of the strip stops at its own length
    noise = blur(rng.random((h, 1), np.float32), 3, 1)                 # threads about 2 mm wide
    noise = np.clip((noise - noise.mean()) / (noise.std() * 3.0) + 0.5, 0, 1)
    end = BASE_BREAK + (1.0 - BASE_BREAK) * noise
    alpha[y0:y0 + h] = (x[None, :] < end).astype(np.float32)
    k = np.clip((x - BASE_FADE) / (1.0 - BASE_FADE), 0, 1)
    colour[y0:y0 + h] += (skin - colour[y0:y0 + h]) * (SKIN_BASE * k)[None, :, None]
    # only the stubble tile shows skin between its strands: on every tile it would repeat as a band per card row
    colour[:y0, :256] += (skin - colour[:y0, :256]) * (SKIN_STUBBLE * np.clip(tiles[:256] / 0.8, 0, 1))[None, :, None]
    colour = dilate(np.clip(colour, 0, 1), alpha)

    n = normal[..., :3] * 2 - 1
    n[normal[..., 3] < 0.5] = (0, 0, 1)
    n = blur(n, 1, 1)
    n[..., :2] *= NORMAL_STRENGTH
    n[BASE_STRIP[0]:BASE_STRIP[0] + BASE_STRIP[1], :, :2] *= 0.5 / NORMAL_STRENGTH      # quieter shell
    n /= np.linalg.norm(n, axis=2, keepdims=True) + 1e-9

    rough = np.clip(ROUGH_HI - (ROUGH_HI - ROUGH_LO) * blur(height, 3) * 1.6 + 0.04 * (rnd - 0.5), ROUGH_LO, ROUGH_HI)
    orm = np.stack([blur(ao, 2, 1), rough, np.zeros_like(rough)], 2)
    orm = (orm[0::2, 0::2] + orm[1::2, 0::2] + orm[0::2, 1::2] + orm[1::2, 1::2]) / 4

    os.makedirs(out, exist_ok=True)
    cut = np.clip(alpha * 1.15, 0, 1)                           # keeps thin tips alive in the mips
    rgba = np.dstack([quantise(colour, 3), quantise(cut, 8)])
    write_png(os.path.join(out, "hair_color.png"), rgba[::-1])
    write_png(os.path.join(out, "hair_normal.png"), quantise(n * 0.5 + 0.5, 5)[::-1])
    write_png(os.path.join(out, "hair_orm.png"), quantise(orm, 4)[::-1])
    sizes = {f: os.path.getsize(os.path.join(out, f)) for f in ("hair_color.png", "hair_normal.png", "hair_orm.png")}
    print("STATS bake", sizes, "total", sum(sizes.values()))


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "avatar/textures"))
    bake(ap.parse_args(argv).out)
