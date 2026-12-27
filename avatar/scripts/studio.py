"""The one studio for previews: large soft key near the camera, generous fill, thin warm rim, dark neutral
background. Use it from any module's renders so that colours are judged under the same light:

    sys.path.insert(0, <avatar/scripts>); import studio
    studio.setup(scene)                  # engine, view transform, world (once)
    studio.aim(camera); render()         # lamps follow the camera (before every render)

The lamps are suns, so face and full-body framings get the same exposure."""
import bpy, math
from mathutils import Vector

VIEW_TRANSFORM, LOOK, EXPOSURE = "AgX", "AgX - Medium High Contrast", 0.10   # AgX: the filmic curve that keeps peach
BACKGROUND = (0.085, 0.080, 0.084)        # linear: what the camera sees behind the figure
AMBIENT = ((0.66, 0.55, 0.50), 0.32)      # linear colour and strength of the light from all round
# name, direction from the subject in camera axes (right, up, towards camera), energy, softness (deg), colour
LAMPS = (("ST_key", (-0.42, 0.50, 0.76), 2.8, 55, (1.0, 0.955, 0.915)),
         ("ST_fill", (0.72, 0.02, 0.69), 1.0, 110, (0.95, 0.955, 1.0)),
         ("ST_rim", (0.74, 0.34, -0.58), 2.6, 14, (1.0, 0.72, 0.50)))
# share of each lamp's specular: the fill laid a broad grey wedge over the eyes
SPECULAR = {"ST_fill": 0.0}
# The eyes alone (light linking, honoured by EEVEE): they are excluded from ST_key and get a copy of it with little
# specular (the full one mirrored as a wide grey disc on the iris), plus a specular-only point from the key's side,
# the single catchlight. Every other object keeps the whole key.
EYES = "AV_Eye"                           # name prefix of the eyeballs
EYE_KEY = ("ST_key_eye", 0.0)            # name and specular of the eyes' key; all else follows ST_key
CATCH = ("ST_catch", (-0.52, 0.42, 0.74), 0.75, 10, (1.0, 0.97, 0.94))

def setup(scene, samples=64, transparent=False):
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = samples
    scene.eevee.use_raytracing = True                 # contact shade under the jaw, nose and hair
    scene.render.film_transparent = transparent
    scene.view_settings.view_transform = VIEW_TRANSFORM
    scene.view_settings.look = LOOK
    scene.view_settings.exposure = EXPOSURE
    scene.view_settings.gamma = 1.0

    world = scene.world = bpy.data.worlds.new("ST_world")
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    path = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    amb, back = nt.nodes.new("ShaderNodeBackground"), nt.nodes.new("ShaderNodeBackground")
    amb.inputs["Color"].default_value = (*AMBIENT[0], 1.0)
    amb.inputs["Strength"].default_value = AMBIENT[1]
    back.inputs["Color"].default_value = (*BACKGROUND, 1.0)
    nt.links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(amb.outputs["Background"], mix.inputs[1])
    nt.links.new(back.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])


def aim(camera):
    """Create the lamps, or turn them to follow `camera`."""
    bpy.context.view_layer.update()
    basis = camera.matrix_world.to_3x3().normalized()     # columns: right, up, towards the viewer
    for name, direction, energy, soft, colour in LAMPS + (CATCH,):
        o = bpy.data.objects.get(name) or _sun(name, energy, soft, colour)
        o.data.specular_factor = SPECULAR.get(name, 1.0)
        if name == CATCH[0]:
            o.data.diffuse_factor = o.data.volume_factor = o.data.transmission_factor = 0.0
            o.data.use_shadow = False
        o.rotation_euler = (basis @ Vector(direction)).to_track_quat("Z", "Y").to_euler()
    _link_eyes()


def _sun(name, energy, soft, colour):
    light = bpy.data.lights.new(name, "SUN")
    light.energy, light.angle, light.color = energy, math.radians(soft), colour
    light.shadow_maximum_resolution = 0.0004
    o = bpy.data.objects.new(name, light)
    bpy.context.scene.collection.objects.link(o)
    return o


def _receivers(name, objects, state):
    """A light-linking collection holding exactly `objects`, each INCLUDE or EXCLUDE."""
    c = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    for o in list(c.objects):
        c.objects.unlink(o)
    for o in objects:
        c.objects.link(o)
    for item in c.collection_objects:
        item.light_linking.link_state = state
    return c


def _link_eyes():
    """Split the key between the eyes and the rest. In a scene without eyeballs the key is left whole and alone."""
    scene = bpy.context.scene
    key, catch = bpy.data.objects["ST_key"], bpy.data.objects[CATCH[0]]
    eyes = [o for o in scene.objects if o.type == "MESH" and o.name.startswith(EYES)]
    copy = bpy.data.objects.get(EYE_KEY[0])
    if not eyes:
        key.light_linking.receiver_collection = None
        catch.hide_render = catch.hide_viewport = True     # nothing to glint in
        if copy:
            copy.hide_render = copy.hide_viewport = True
        return
    if copy is None:
        copy = _sun(EYE_KEY[0], key.data.energy, math.degrees(key.data.angle), key.data.color)
        # energy, softness and colour stay those of ST_key even when a render changes them after aim()
        for path, index in (("energy", -1), ("angle", -1), ("color", 0), ("color", 1), ("color", 2)):
            d = copy.data.driver_add(path, index).driver
            d.type = "AVERAGE"
            v = d.variables.new()
            v.targets[0].id_type = "LIGHT"
            v.targets[0].id = key.data
            v.targets[0].data_path = path if index < 0 else "%s[%d]" % (path, index)
    copy.rotation_euler = key.rotation_euler
    copy.data.specular_factor = EYE_KEY[1]
    only = _receivers("ST_eyes_only", eyes, "INCLUDE")
    key.light_linking.receiver_collection = _receivers("ST_not_eyes", eyes, "EXCLUDE")
    for o in (copy, catch):
        o.hide_render = o.hide_viewport = False
        o.light_linking.receiver_collection = only
