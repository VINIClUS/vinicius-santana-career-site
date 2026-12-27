"""The one studio for previews: large soft key near the camera, generous fill, thin warm rim, dark neutral
background. Use it from any module's renders so that colours are judged under the same light:

    sys.path.insert(0, <avatar/scripts>); import studio
    studio.setup(scene)                  # engine, view transform, world (once)
    studio.aim(camera); render()         # lamps follow the camera (before every render)

The lamps are suns, so face and full-body framings get the same exposure. Eyes and hair get some lamps of their
own (light linking, honoured by EEVEE). One exception to the suns: where there are eyes, a
narrow soft spot on the face, so that the face reads before the shoulders and arms."""
import bpy, math
from mathutils import Vector

VIEW_TRANSFORM, LOOK, EXPOSURE = "AgX", "AgX - Medium High Contrast", 0.10   # AgX: the filmic curve that keeps peach
BACKGROUND = (0.085, 0.080, 0.084)        # linear: what the camera sees behind the figure
AMBIENT = ((0.66, 0.55, 0.50), 0.32)      # linear colour and strength of the light from all round
# name, direction from the subject in camera axes (right, up, towards camera), energy, softness (deg), colour
LAMPS = (("ST_key", (-0.42, 0.50, 0.76), 2.3, 55, (1.0, 0.955, 0.915)),
         ("ST_fill", (0.72, 0.02, 0.69), 1.0, 110, (0.95, 0.955, 1.0)),
         ("ST_rim", (0.74, 0.34, -0.58), 2.6, 14, (1.0, 0.72, 0.50)))
# share of each lamp's specular: the fill laid a broad grey wedge over the eyes
SPECULAR = {"ST_fill": 0.0}
# The eyes alone: they are excluded from ST_key and get a copy of it with little
# specular (the full one mirrored as a wide grey disc on the iris), plus a specular-only point from the key's side,
# the single catchlight. Every other object keeps the whole key.
EYES = "AV_Eye"                           # name prefix of the eyeballs
EYE_KEY = ("ST_key_eye", 0.0)            # name and specular of the eyes' key; all else follows ST_key
CATCH = ("ST_catch", (-0.52, 0.20, 0.74), 0.75, 10, (1.0, 0.97, 0.94))

# Face over shoulders: body and head are one object, so light linking cannot separate them; a narrow cone can.
# It follows the eyes, leaves them to their own lamps, and fades out as the camera goes round to the back.
FACE = ("ST_face", (-0.20, 0.42, 0.89), (1.0, 0.955, 0.915))     # name, direction in camera axes, colour
FACE_POWER = 46.0                         # watts
FACE_DISTANCE = 1.2                       # metres from the middle of the face
FACE_RADIUS = 0.15                        # metres lit at the face; the soft edge starts at the middle
FACE_ABOVE_EYES = 0.025                   # the cone is centred above the eyes: the forehead, not the neck

# The hair alone: the key's full specular broke into streaks along the locks, so the hair gets a copy of the key
# with little of it, one broad specular-only sun from above that lays a soft band over the crown (more of it lifts the whole
# mass out of dark brown), and a weak cool rim of its own in place of the warm one.
HAIR = "AV_Hair"                          # name prefix of the hair meshes
HAIR_KEY = ("ST_key_hair", 0.15)          # name and specular
HAIR_RIM = ("ST_rim_hair", 1.2, (0.75, 0.85, 1.0))      # name, energy, colour; direction and softness of ST_rim
SHEEN = ("ST_sheen", (-0.10, 0.90, 0.42), 1.5, 70, (1.0, 0.93, 0.86))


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
    eyes, hair = ([o for o in bpy.context.scene.objects if o.type == "MESH" and o.name.startswith(prefix)]
                  for prefix in (EYES, HAIR))
    _link(eyes, hair, basis)
    _face_light(eyes, basis)


def _face_light(eyes, basis):
    name, direction, colour = FACE
    lamp = bpy.data.objects.get(name)
    towards = basis @ Vector((0.0, 0.0, 1.0))             # the face looks along -Y
    share = min(max((0.3 - towards.y) / 0.8, 0.0), 1.0)
    if not eyes or share == 0.0:
        if lamp:
            lamp.hide_render = lamp.hide_viewport = True
        return
    if lamp is None:
        data = bpy.data.lights.new(name, "SPOT")
        data.color, data.spot_blend, data.shadow_soft_size = colour, 1.0, 0.15
        data.spot_size = 2.0 * math.atan(FACE_RADIUS / FACE_DISTANCE)
        data.specular_factor = 0.25
        lamp = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(lamp)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    corners = [o.matrix_world @ Vector(c) for o in (e.evaluated_get(depsgraph) for e in eyes) for c in o.bound_box]
    target = sum(corners, Vector()) / len(corners) + Vector((0.0, 0.0, FACE_ABOVE_EYES))
    out = (basis @ Vector(direction)).normalized()
    lamp.location = target + out * FACE_DISTANCE
    lamp.rotation_euler = out.to_track_quat("Z", "Y").to_euler()
    lamp.data.energy = FACE_POWER * share
    lamp.hide_render = lamp.hide_viewport = False
    lamp.light_linking.receiver_collection = _receivers("ST_not_eyes", eyes, "EXCLUDE")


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


def _key_copy(key, name, specular):
    """A lamp that is ST_key for some objects only, with its own share of specular."""
    copy = bpy.data.objects.get(name)
    if copy is None:
        copy = _sun(name, key.data.energy, math.degrees(key.data.angle), key.data.color)
        # energy, softness and colour stay those of ST_key even when a render changes them after aim()
        for path, index in (("energy", -1), ("angle", -1), ("color", 0), ("color", 1), ("color", 2)):
            d = copy.data.driver_add(path, index).driver
            d.type = "AVERAGE"
            v = d.variables.new()
            v.targets[0].id_type = "LIGHT"
            v.targets[0].id = key.data
            v.targets[0].data_path = path if index < 0 else "%s[%d]" % (path, index)
    copy.rotation_euler = key.rotation_euler
    copy.data.specular_factor = specular
    return copy


def _only(lamp, name, objects):
    """Light `objects` alone with `lamp`; with none, switch it off."""
    lamp.hide_render = lamp.hide_viewport = not objects
    lamp.light_linking.receiver_collection = _receivers(name, objects, "INCLUDE") if objects else None


def _link(eyes, hair, basis):
    """Split the key between eyes, hair and the rest, and give the hair its sheen. Without eyes or hair the key
    is left whole and alone."""
    key, catch = bpy.data.objects["ST_key"], bpy.data.objects[CATCH[0]]
    _only(_key_copy(key, *EYE_KEY), "ST_eyes_only", eyes)
    _only(catch, "ST_eyes_only", eyes)
    _only(_key_copy(key, *HAIR_KEY), "ST_hair_only", hair)
    name, direction, energy, soft, colour = SHEEN
    sheen = bpy.data.objects.get(name) or _sun(name, energy, soft, colour)
    sheen.data.energy = energy
    sheen.data.diffuse_factor = sheen.data.volume_factor = sheen.data.transmission_factor = 0.0
    sheen.rotation_euler = (basis @ Vector(direction)).to_track_quat("Z", "Y").to_euler()
    _only(sheen, "ST_hair_only", hair)
    rim = bpy.data.objects["ST_rim"]
    name, energy, colour = HAIR_RIM
    own = bpy.data.objects.get(name) or _sun(name, energy, math.degrees(rim.data.angle), colour)
    own.data.energy = energy
    own.rotation_euler = rim.rotation_euler
    _only(own, "ST_hair_only", hair)
    rim.light_linking.receiver_collection = _receivers("ST_not_hair", hair, "EXCLUDE") if hair else None
    split = eyes + hair
    key.light_linking.receiver_collection = _receivers("ST_not_split", split, "EXCLUDE") if split else None
