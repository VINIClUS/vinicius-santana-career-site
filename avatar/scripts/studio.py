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
# share of each lamp's specular: the fill laid a grey wedge over the eyes and the key a wide grey disc on the iris
SPECULAR = {"ST_fill": 0.0, "ST_key": 0.12}
# specular-only point of light from the key's side: the single catchlight in the eyes (too weak to mark anything else)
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
        o = bpy.data.objects.get(name)
        if o is None:
            light = bpy.data.lights.new(name, "SUN")
            light.energy, light.angle, light.color = energy, math.radians(soft), colour
            light.shadow_maximum_resolution = 0.0004
            o = bpy.data.objects.new(name, light)
            bpy.context.scene.collection.objects.link(o)
        o.data.specular_factor = SPECULAR.get(name, 1.0)
        if name == CATCH[0]:
            o.data.diffuse_factor = o.data.volume_factor = o.data.transmission_factor = 0.0
            o.data.use_shadow = False
        o.rotation_euler = (basis @ Vector(direction)).to_track_quat("Z", "Y").to_euler()
