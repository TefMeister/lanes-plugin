"""A slim game version of a heavy model, keeping its look (2026-12-16, Tefa: "make the slim game version of the flame
chopper ... let's keep the best possible model and work on it ourselves after"). The heavy model stays the master,
untouched; this writes a light copy:
  1. a copy of the mesh slimmed to --faces triangles (Blender's Decimate, collapse: the wrapping layout is kept, so
     the paint pictures still fit);
  2. the fine bumps of the heavy model recorded into a new bump picture (a normal map, baked high -> low in Cycles,
     on the graphics card), which the slim copy wears, so it still looks detailed under light;
  3. the colour and metal/roughness pictures shared as they are.
Run with Blender, headless:
  blender -b --factory-startup --python slim_game.py -- <master.glb> <out.glb> [--faces 100000] [--size 4096]"""
import sys
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
FACES = int(argv[argv.index("--faces") + 1]) if "--faces" in argv else 100000
SIZE = int(argv[argv.index("--size") + 1]) if "--size" in argv else 4096

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
for o in meshes:                                  # one object, its transforms applied
    o.select_set(True)
bpy.context.view_layer.objects.active = meshes[0]
if len(meshes) > 1:
    bpy.ops.object.join()
high = bpy.context.view_layer.objects.active
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
n_high = len(high.data.polygons)

low = high.copy()
low.data = high.data.copy()
low.name = "slim"
bpy.context.scene.collection.objects.link(low)
low.data.materials.clear()
for m in high.data.materials:                     # its own material copies (the bump picture is new)
    low.data.materials.append(m.copy())
dec = low.modifiers.new("slim", "DECIMATE")
dec.decimate_type = "COLLAPSE"
dec.ratio = min(1.0, FACES / max(n_high, 1))
dec.use_collapse_triangulate = True
bpy.ops.object.select_all(action="DESELECT")
bpy.context.view_layer.objects.active = low
low.select_set(True)
bpy.ops.object.modifier_apply(modifier="slim")
print(f"slim_game: {n_high} -> {len(low.data.polygons)} faces", flush=True)

# the bump picture: bake the heavy model's shading normals (its shape + its own normal map) onto the slim copy
scn = bpy.context.scene
scn.render.engine = "CYCLES"
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
            for d in prefs.devices:
                d.use = True
            scn.cycles.device = "GPU"
            break
        except TypeError:
            continue
except Exception as e:
    print("GPU not set:", e)
scn.cycles.samples = 1
img = bpy.data.images.new("slim_normal", SIZE, SIZE, alpha=False, float_buffer=False)
img.colorspace_settings.name = "Non-Color"
for mat in low.data.materials:
    nt = mat.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.interpolation = "Linear"
    nt.nodes.active = tex
bpy.ops.object.select_all(action="DESELECT")
high.select_set(True)
low.select_set(True)
bpy.context.view_layer.objects.active = low
size = max(low.dimensions)
bake = scn.render.bake
bake.use_selected_to_active = True
bake.cage_extrusion = size * 0.004
bake.max_ray_distance = size * 0.02
bake.margin = 16
bake.normal_space = "TANGENT"
bpy.ops.object.bake(type="NORMAL")
print("slim_game: bump picture baked", SIZE, flush=True)

# wire the baked bump picture in place of the heavy model's normal map
for mat in low.data.materials:
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    tex = next(n for n in nt.nodes if n.type == "TEX_IMAGE" and n.image == img)
    nm = next((n for n in nt.nodes if n.type == "NORMAL_MAP"), None) or nt.nodes.new("ShaderNodeNormalMap")
    for l in list(nm.inputs["Color"].links):
        nt.links.remove(l)
    nt.links.new(tex.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
img.pack()
bpy.data.objects.remove(high, do_unlink=True)
bpy.ops.object.select_all(action="SELECT")
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB")
print("SAVED", dst, flush=True)
