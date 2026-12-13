"""Headless Blender: import a GLB and render 4 views into one contact sheet.
blender -b -P preview_glb.py -- <in.glb> <out_prefix>"""
import bpy, sys, math, mathutils

argv = sys.argv[sys.argv.index("--") + 1:]
src, out = argv[0], argv[1]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
pts = [o.matrix_world @ mathutils.Vector(c) for o in meshes for c in o.bound_box]
lo = mathutils.Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
hi = mathutils.Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
center, size = (lo + hi) / 2, max(hi - lo)
tris = sum(len(o.data.polygons) for o in meshes)
print(f"INFO meshes={len(meshes)} faces={tris} size={tuple(round(v,3) for v in (hi-lo))}")

scn = bpy.context.scene
try:
    scn.render.engine = "BLENDER_EEVEE_NEXT"
except TypeError:
    scn.render.engine = "BLENDER_EEVEE"
scn.render.resolution_x, scn.render.resolution_y = 800, 600
scn.world = bpy.data.worlds.new("w")
scn.world.use_nodes = True
bg = next(n for n in scn.world.node_tree.nodes if n.type == "BACKGROUND")
bg.inputs[0].default_value = (0.9, 0.9, 0.92, 1)
bg.inputs[1].default_value = 2.2

sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 4.5
sun.rotation_euler = (math.radians(50), 0, math.radians(30))
scn.collection.objects.link(sun)

cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scn.collection.objects.link(cam)
scn.camera = cam
views = {"front_left": (-1, -1, 0.5), "side": (0, -1, 0.1), "back_right": (1, 1, 0.5), "top": (0, -0.2, 1)}
for name, d in views.items():
    v = mathutils.Vector(d).normalized()
    cam.location = center + v * size * 1.25
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    scn.render.filepath = f"{out}_{name}.png"
    bpy.ops.render.render(write_still=True)
