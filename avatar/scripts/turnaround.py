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
BACKGROUND_SRGB = (0x5A, 0x57, 0x5C)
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


def make_area_light(name, azimuth_deg, height, distance, energy, size):
    light_data = bpy.data.lights.new(name, type="AREA")
    light_data.energy = energy
    light_data.shape = "SQUARE"
    light_data.size = size
    light = bpy.data.objects.new(name, light_data)
    bpy.context.scene.collection.objects.link(light)
    d = direction_from_azimuth(azimuth_deg)
    light.location = Vector((d.x * distance, d.y * distance, height))
    light.rotation_euler = look_at_rotation(light.location, (0.0, 0.0, 1.0))
    return light


def setup_three_point_light():
    # Soft key, fill and rim; fixed in the world so the camera moves past them.
    make_area_light("TA_Key", 35.0, 2.6, 4.0, 220.0, 2.5)
    make_area_light("TA_Fill", -60.0, 1.4, 4.5, 70.0, 3.5)
    make_area_light("TA_Rim", 150.0, 2.7, 3.5, 180.0, 1.5)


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


def setup_world(scene):
    if scene.world is None:
        scene.world = bpy.data.worlds.new("TA_World")
    world = scene.world
    if world.node_tree is None:
        world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    r, g, b = (srgb_to_linear(c / 255.0) for c in BACKGROUND_SRGB)
    bg.inputs["Color"].default_value = (r, g, b, 1.0)
    bg.inputs["Strength"].default_value = 1.0


def configure_render(scene, args):
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = args.size
    scene.render.resolution_y = args.size
    scene.render.resolution_percentage = 100
    scene.eevee.taa_render_samples = 64
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if args.transparent else "RGB"
    scene.render.film_transparent = bool(args.transparent)


def render_view(scene, name, out_dir):
    azimuth, framing_kind = VIEWS[name]
    fr = FRAMING[framing_kind]
    target = Vector((0.0, 0.0, fr["target_z"]))
    location = target + direction_from_azimuth(azimuth) * fr["distance"]
    cam = make_camera(f"TA_Cam_{name}", tuple(location), tuple(target))
    scene.camera = cam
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
    setup_world(scene)
    if args.mode == "clay":
        apply_clay_materials(scene)
    setup_three_point_light()
    report_bounds()

    for name in args.view_list:
        render_view(scene, name, args.out)
    print(f"[turnaround] done: {len(args.view_list)} views, mode={args.mode}, "
          f"transparent={args.transparent}, size={args.size}", flush=True)


if __name__ == "__main__":
    main()
