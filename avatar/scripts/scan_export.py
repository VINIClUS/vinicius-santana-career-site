"""Exports the body scan used by body_shape.py from the Human Base Meshes bundle (CC0): multires level 2, feet on
the floor, 1.800 m tall.  avatar/scripts/blender.sh <bundle>/human_base_meshes_bundle.blend --python this -- OUT.npz"""
import bpy, sys, numpy as np

o = bpy.data.objects["GEO-body_male_realistic"]
sc = bpy.data.scenes.new("export"); bpy.context.window.scene = sc
p = o.copy(); sc.collection.objects.link(p); p.hide_set(False); p.hide_viewport = False
for m in p.modifiers:
    if m.type == "MULTIRES":
        m.levels = m.render_levels = 2
    else:
        m.show_viewport = False
dg = bpy.context.evaluated_depsgraph_get(); dg.update()
e = p.evaluated_get(dg).to_mesh()
co = np.array([v.co for v in e.vertices]) * np.array(o.scale)
co[:, 2] -= co[:, 2].min()
co *= 1.8 / co[:, 2].max()
assert all(len(f.vertices) == 4 for f in e.polygons)
np.savez(sys.argv[sys.argv.index("--") + 1], v=co, F=np.array([list(f.vertices) for f in e.polygons]))
