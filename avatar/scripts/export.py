"""Exports an assembled avatar (build.py) as one GLB with its clips. The .blend is only read.

  avatar/scripts/blender.sh --python avatar/scripts/export.py -- BLEND [--out FILE.glb] [--images AUTO|WEBP]

On the copy in memory: the corrective and face shape keys are sampled on every frame of every clip (bake_keys),
the skin hidden by the Mask modifier is deleted (shape keys and weights stay), and every mesh is triangulated here,
so that the exporter does not choose the diagonals. AUTO keeps the images as they are (PNG)."""
import argparse, json, sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

MOTION = Path(__file__).resolve().parents[1] / "motion"
# quads by the fixed diagonal 0-2, as the .blend is drawn; n-gons by ear clipping, which leaves no sliver outside
QUADS, NGONS = "FIXED", "EAR_CLIP"


def rest(rig):
    rig.animation_data.action = None
    for b in rig.pose.bones:
        b.matrix_basis = Matrix.Identity(4)


def bake_keys(scene, rig, meshes):
    """glTF has no drivers and knows nothing of the manifests: sample every shape key that moves (the driven cor_* and
    blink in-betweens, and the face tracks of the clip manifests) on every frame of every clip, into one NLA track per
    clip on the rig and on each mesh; same name, so glTF merges them. Keys a clip leaves alone keep the calm face."""
    clips = sorted((a for a in bpy.data.actions if (MOTION / a.name / "manifest.json").exists()), key=lambda a: a.name)
    assert clips, "no library clip among the actions"
    faces = {a.name: {k: v for k, v in json.loads((MOTION / a.name / "manifest.json").read_text()).get("morphs", {}).items()
                      if not k.startswith("cor_")} for a in clips}          # cor_* come from the drivers, as posed
    moving = {}                                   # mesh -> names of the keys to animate
    for o in meshes:
        sk = o.data.shape_keys
        if not sk:
            continue
        driven = {d.data_path.split('"')[1] for d in sk.animation_data.drivers} if sk.animation_data else set()
        tracked = {k for f in faces.values() for k in f}
        names = [k.name for k in sk.key_blocks[1:]             # and the calm face's: a clip zeroes what it omits
                 if k.name in driven | tracked or k.value]
        if names:
            moving[o] = names
    calm = {(o, n): o.data.shape_keys.key_blocks[n].value for o, names in moving.items() for n in names}
    for o in moving:                              # a track may not fight a driver
        sk = o.data.shape_keys
        cor = {n for n in moving[o] if n.startswith("cor_")}
        if sk.animation_data:
            for d in list(sk.animation_data.drivers):
                name = d.data_path.split('"')[1]
                if name in faces_all(faces) and name not in cor:
                    sk.animation_data.drivers.remove(d)
    rig.animation_data_create()
    values = {}                                   # (clip, mesh, key) -> [(frame, value)]
    for a in clips:
        rest(rig)
        rig.animation_data.action = a
        rig.animation_data.action_slot = a.slots[0]
        for frame in range(int(a.frame_range[0]), int(a.frame_range[1]) + 1):
            scene.frame_set(frame)
            for o, names in moving.items():
                for n in names:
                    if not n.startswith("cor_") and n in faces_all(faces):
                        track = faces[a.name].get(n)
                        o.data.shape_keys.key_blocks[n].value = track[frame][1] if track else calm[o, n]
            bpy.context.view_layer.update()
            depsgraph = bpy.context.evaluated_depsgraph_get()
            for o, names in moving.items():
                keys = o.data.shape_keys.evaluated_get(depsgraph).key_blocks
                for n in names:
                    values.setdefault((a.name, o.name, n), []).append((frame, keys[n].value))
    rest(rig)
    for o in moving:
        sk = o.data.shape_keys
        if sk.animation_data:
            for d in list(sk.animation_data.drivers):
                sk.animation_data.drivers.remove(d)
    for a in clips:
        start = int(a.frame_range[0])
        track = rig.animation_data.nla_tracks.new()
        track.name = a.name
        track.strips.new(a.name, start, a).action_slot = a.slots[0]
        for o, names in moving.items():
            sk = o.data.shape_keys
            data = sk.animation_data_create()
            for n in names:
                for frame, v in values[a.name, o.name, n]:
                    sk.key_blocks[n].value = v
                    sk.key_blocks[n].keyframe_insert("value", frame=frame)
            action, slot = data.action, data.action_slot
            action.name = "%s__%s" % (a.name, o.name)
            data.action = None
            track = data.nla_tracks.new()
            track.name = a.name
            track.strips.new(a.name, start, action).action_slot = slot
    for (o, n), v in calm.items():
        o.data.shape_keys.key_blocks[n].value = 0.0 if n.startswith("cor_") else v
    return [a.name for a in clips]


def faces_all(faces):
    return {k for f in faces.values() for k in f}


def delete_masked(o):
    """Apply the Mask modifiers by hand: applying them for real is not possible on a mesh with shape keys."""
    gone = 0
    for m in [m for m in o.modifiers if m.type == "MASK"]:
        group = o.vertex_groups[m.vertex_group].index
        bm = bmesh.new()
        bm.from_mesh(o.data)
        deform = bm.verts.layers.deform.active
        verts = [v for v in bm.verts if (v[deform].get(group, 0.0) > m.threshold) == m.invert_vertex_group]
        gone += len(verts)
        bmesh.ops.delete(bm, geom=verts, context="VERTS")
        bm.to_mesh(o.data)
        bm.free()
        o.modifiers.remove(m)
    return gone


def triangulate(o):
    """Triangles with the source's shading: the n-gons left by the partial subdivision have collinear points, their
    triangles are slivers, and normals recomputed from slivers point anywhere (a dark triangle on the upper arm). So
    each corner gets back the normal it had on the source face."""
    me = o.data
    normal = {(p.index, me.loops[i].vertex_index): me.corner_normals[i].vector.copy() for p in me.polygons
              for i in p.loop_indices}
    bm = bmesh.new()
    bm.from_mesh(me)
    source = bm.faces.layers.int.new("av_source_face")
    for i, f in enumerate(bm.faces):
        f[source] = i
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method=QUADS, ngon_method=NGONS)
    bm.to_mesh(me)
    bm.free()
    face = me.attributes["av_source_face"].data
    me.normals_split_custom_set([normal[face[p.index].value, me.loops[i].vertex_index]
                                 for p in me.polygons for i in p.loop_indices])
    me.attributes.remove(me.attributes["av_source_face"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--out")
    ap.add_argument("--images", default="AUTO", choices=("AUTO", "WEBP"))
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    blend = Path(a.blend).resolve()
    out = Path(a.out).resolve() if a.out else blend.with_suffix(".glb")
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    rig = bpy.data.objects["AV_Rig"]
    meshes = [o for o in scene.objects if o.type == "MESH" and o.name.startswith("AV_") and not o.hide_render]
    clips = bake_keys(scene, rig, meshes)
    hidden = sum(delete_masked(o) for o in meshes)
    for o in meshes:
        triangulate(o)
    bpy.ops.object.select_all(action="DESELECT")
    for o in [rig] + meshes:
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.export_scene.gltf(filepath=str(out), export_format="GLB", use_selection=True, export_yup=True,
                              export_animations=True, export_animation_mode="NLA_TRACKS", export_force_sampling=True,
                              export_anim_slide_to_zero=True, export_optimize_animation_size=True,
                              export_def_bones=False, export_morph=True, export_morph_normal=False,
                              export_morph_tangent=False, export_image_format=a.images)
    print("EXPORT %s clips %s hidden_verts %d MB %.1f" % (out.name, clips, hidden, out.stat().st_size / 2**20))


if __name__ == "__main__":
    main()
