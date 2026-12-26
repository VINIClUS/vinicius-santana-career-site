"""Render fixed-camera turnaround views of the character in the loaded .blend.

Run through the isolated wrapper, never directly:

    avatar/scripts/blender.sh [file.blend] --python avatar/scripts/turnaround.py -- \
        --out DIR --size N --views front,34,profile,34back,back,face_front,face_34,face_profile \
        --mode clay|color --transparent

The .blend is never saved: all changes (cameras, lights, world, clay
materials) live only in the Blender session that renders and exits.

Framing is fixed in metres so runs are comparable: a 1.80 m character faces -Y,
feet at z=0. Full-body cameras use an 85 mm-like lens; face cameras use the same
lens closer in. Azimuth is measured from the -Y (front) direction toward +X, so
34 = 45 deg, profile = 90 deg (character's left side), 34back = 135 deg, back = 180 deg.
"""

import argparse
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import studio

# name -> (azimuth in degrees from -Y toward +X, framing "body" or "face")
VIEWS = {
    "front": (0.0, "body"),
    "34": (45.0, "body"),
    "profile": (90.0, "body"),
    "34back": (135.0, "body"),
    "back": (180.0, "body"),
    "face_front": (0.0, "face"),
    "face_34": (45.0, "face"),
    "face_profile": (90.0, "face"),
}

# Fixed framing: target height and camera distance in metres.
FRAMING = {
    "body": {"target_z": 0.92, "distance": 5.2},
    "face": {"target_z": 1.58, "distance": 1.3},
}

LENS_MM = 85.0
SENSOR_MM = 36.0
CLAY_SRGB = 0.62  # neutral grey, sRGB


def parse_args():
    if "--" not in sys.argv:
        raise SystemExit("turnaround.py: pass arguments after '--'")
    argv = sys.argv[sys.argv.index("--") + 1:]
    p = argparse.ArgumentParser(prog="turnaround.py")
    p.add_argument("--out", required=True, help="output directory (created)")
    p.add_argument("--size", type=int, default=1024, help="square image size in px")
    p.add_argument(
        "--views",
        default="front,34,profile,34back,back,face_front,face_34,face_profile",
        help="comma-separated view names",
    )
    p.add_argument("--mode", choices=["clay", "color"], default="color")
    p.add_argument("--transparent", action="store_true", help="transparent PNG background")
    args = p.parse_args(argv)
    views = [v.strip() for v in args.views.split(",") if v.strip()]
    unknown = [v for v in views if v not in VIEWS]
    if unknown:
        raise SystemExit(f"turnaround.py: unknown views {unknown}; known: {sorted(VIEWS)}")
    args.view_list = views
    return args


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def look_at_rotation(location, target):
    direction = (Vector(target) - Vector(location)).normalized()
    return direction.to_track_quat("-Z", "Y").to_euler()


def direction_from_azimuth(azimuth_deg):
    a = math.radians(azimuth_deg)
    # 0 deg is -Y, 90 deg is +X.
    return Vector((math.sin(a), -math.cos(a), 0.0))


def remove_previous_turnaround_objects():
    for ob in list(bpy.data.objects):
        if ob.name.startswith("TA_"):
            bpy.data.objects.remove(ob, do_unlink=True)


def make_camera(name, location, target):
    cam_data = bpy.data.cameras.new(name)
    cam_data.lens = LENS_MM
    cam_data.sensor_width = SENSOR_MM
    cam_data.sensor_fit = "AUTO"
    cam_data.clip_start = 0.05
    cam_data.clip_end = 100.0
    cam = bpy.data.objects.new(name, cam_data)
    bpy.context.scene.collection.objects.link(cam)
    cam.location = location
    cam.rotation_euler = look_at_rotation(location, target)
    return cam


def hide_original_lights():
    # Original file lights would change the look; hide them for render only.
    for ob in bpy.data.objects:
        if ob.type == "LIGHT" and not ob.name.startswith("TA_"):
            ob.hide_render = True


def apply_clay_materials(scene):
    clay = bpy.data.materials.new("TA_Clay")
    if clay.node_tree is None:
        clay.use_nodes = True
    bsdf = clay.node_tree.nodes.get("Principled BSDF")
    grey = srgb_to_linear(CLAY_SRGB)
    bsdf.inputs["Base Color"].default_value = (grey, grey, grey, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.6
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.hide_render:
            continue
        ob.data.materials.clear()
        ob.data.materials.append(clay)


def configure_render(scene, args):
    studio.setup(scene, transparent=bool(args.transparent))       # shared soft studio
    scene.render.resolution_x = args.size
    scene.render.resolution_y = args.size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if args.transparent else "RGB"


def render_view(scene, name, out_dir):
    azimuth, framing_kind = VIEWS[name]
    fr = FRAMING[framing_kind]
    target = Vector((0.0, 0.0, fr["target_z"]))
    location = target + direction_from_azimuth(azimuth) * fr["distance"]
    cam = make_camera(f"TA_Cam_{name}", tuple(location), tuple(target))
    scene.camera = cam
    studio.aim(cam)
    scene.render.filepath = os.path.join(out_dir, f"{name}.png")
    bpy.ops.render.render(write_still=True)
    print(f"[turnaround] wrote {scene.render.filepath}", flush=True)


def report_bounds():
    lo = Vector((math.inf,) * 3)
    hi = Vector((-math.inf,) * 3)
    found = False
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.hide_render:
            continue
        found = True
        for corner in ob.bound_box:
            w = ob.matrix_world @ Vector(corner)
            lo = Vector(min(a, b) for a, b in zip(lo, w))
            hi = Vector(max(a, b) for a, b in zip(hi, w))
    if found:
        print(f"[turnaround] render bounds z {lo.z:.3f}..{hi.z:.3f} m, "
              f"height {hi.z - lo.z:.3f} m", flush=True)
    else:
        raise SystemExit("turnaround.py: no visible mesh objects to render")


def main():
    args = parse_args()
    os.makedirs(args.out, exist_ok=True)
    scene = bpy.context.scene

    remove_previous_turnaround_objects()
    hide_original_lights()
    configure_render(scene, args)
    if args.mode == "clay":
        apply_clay_materials(scene)
    report_bounds()

    for name in args.view_list:
        render_view(scene, name, args.out)
    print(f"[turnaround] done: {len(args.view_list)} views, mode={args.mode}, "
          f"transparent={args.transparent}, size={args.size}", flush=True)


if __name__ == "__main__":
    main()
