"""Renders the assembled avatar, both outfits, in the still pose "relaxed"
(avatar/data/poses/relaxed.json).

  avatar/scripts/blender.sh --python avatar/scripts/render_sheet.py -- [--dir avatar/work/assembly]
                                                                     [--pose NAME | --action ID --frame N] [--views a,b]

Needs avatar.blend and avatar_tshirt.blend from build.py. Writes renders/<outfit>_<view>_{studio,alpha}.png and, from
the studio set, sheet.png (one row of full views and one of busts per outfit)."""
import argparse, json, sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import studio
from build import AV, VIEWS, WORK
from wardrobe import write_png

BLENDS = {"default": "avatar.blend", "tshirt": "avatar_tshirt.blend"}
FULL, BUST = ("front", "34", "profile", "back"), ("bust_front", "bust_34")


def pixels(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    return a.reshape(h, w, 4)[..., :3]                  # rows bottom-up, as write_png takes them


def still(data):
    """Put AV_Rig in a still pose from avatar/data/poses (no action); the cor_* drivers follow."""
    rig = bpy.data.objects["AV_Rig"]
    assert data["skeleton_hash"] == rig["av_skeleton_hash"], "pose made for another skeleton"
    rig.animation_data.action = None
    for b in rig.pose.bones:
        b.matrix_basis = Matrix.Identity(4)
    for name, q in data["rotations"].items():
        rig.pose.bones[name].matrix_basis = Quaternion(q).to_matrix().to_4x4()
    rig.pose.bones["pelvis"].location = data["pelvis_location"]
    bpy.context.view_layer.update()


def shoot(outfit, a, folder):
    bpy.ops.wm.open_mainfile(filepath=str(Path(a.dir).resolve() / BLENDS[outfit]))
    scene = bpy.context.scene
    if a.action:
        rig = bpy.data.objects["AV_Rig"]
        rig.animation_data.action = bpy.data.actions[a.action]
        rig.animation_data.action_slot = bpy.data.actions[a.action].slots[0]
        scene.frame_set(a.frame)
    else:
        still(json.loads((AV / "data" / "poses" / (a.pose + ".json")).read_text()))
    scene.eevee.taa_render_samples = 48
    for view in a.views.split(","):
        scene.camera = bpy.data.objects["AV_Cam_" + view]
        scene.render.resolution_x, scene.render.resolution_y = VIEWS[view][3]
        studio.aim(scene.camera)
        for kind, transparent in (("studio", False), ("alpha", True)):
            scene.render.film_transparent = transparent
            scene.render.image_settings.file_format = "PNG"
            scene.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
            scene.render.filepath = str(folder / ("%s_%s_%s.png" % (outfit, view, kind)))
            bpy.ops.render.render(write_still=True)


def sheet(folder, out, views):
    strips = []
    for outfit in BLENDS:
        for group in (FULL, BUST):
            row = [pixels(folder / ("%s_%s_studio.png" % (outfit, v))) for v in group if v in views]
            if row:
                strips.append(np.concatenate(row, 1))
    width = max(s.shape[1] for s in strips)
    canvas = []
    for s in strips:
        c = np.empty((s.shape[0], width, 3), np.float32)
        c[:] = strips[0][0, 0]
        x = (width - s.shape[1]) // 2
        c[:, x:x + s.shape[1]] = s
        canvas.append(c)
    write_png(out, np.concatenate(canvas[::-1], 0) * 255)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(WORK / "assembly"))
    ap.add_argument("--pose", default="relaxed", help="still pose in avatar/data/poses")
    ap.add_argument("--action", help="a clip instead of the still pose")
    ap.add_argument("--frame", type=int, default=0)
    ap.add_argument("--views", default=",".join(VIEWS))
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    folder = Path(a.dir).resolve() / "renders"
    folder.mkdir(parents=True, exist_ok=True)
    for outfit in BLENDS:
        shoot(outfit, a, folder)
    sheet(folder, Path(a.dir).resolve() / "sheet.png", a.views.split(","))


if __name__ == "__main__":
    main()
