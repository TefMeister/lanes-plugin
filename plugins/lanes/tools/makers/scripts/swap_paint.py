"""Put a repainted model's paint onto the ORIGINAL model, so the shape stays exactly as it was (Lanes 0.137.0, skills/game-assets; Tefa: "can
things be repainted without the model losing any of its shape?"). Meshy's repaint rescales and recentres the model and
changes the mesh slightly (the chopper: 5 % bigger, 26 triangles fewer, up to 0.5 % moved), but with "keep original
UV" its paint pictures still fit the original's own wrapping layout. This copies the repainted model's paint pictures
(colour, metal/roughness, normal, every image the material uses) into the original model's material and writes the
original mesh, untouched, with the new paint.
Run with Blender, headless:
  blender -b --factory-startup --python swap_paint.py -- <original.glb> <repainted.glb> <out.glb>
Check the result by eye: if the layouts did not match, the paint lands in the wrong places (then bake instead)."""
import sys
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
orig_path, paint_path, out_path = argv[:3]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=orig_path)
orig = [o for o in bpy.context.scene.objects if o.type == "MESH"]
for o in orig:
    o["keep"] = True
bpy.ops.import_scene.gltf(filepath=paint_path)
paint = [o for o in bpy.context.scene.objects if o.type == "MESH" and "keep" not in o]


def images_by_socket(mat):
    """{(node bl_idname of the consumer, input name): image} for every image node feeding a shader input."""
    out = {}
    for link in mat.node_tree.links:
        n = link.from_node
        if n.type == "TEX_IMAGE" and n.image:
            out[(link.to_node.bl_idname, link.to_socket.name)] = n.image
        elif n.type in ("SEPARATE_COLOR", "SEPRGB", "NORMAL_MAP"):
            for l2 in mat.node_tree.links:
                if l2.to_node == n and l2.from_node.type == "TEX_IMAGE" and l2.from_node.image:
                    out[(n.bl_idname, l2.to_socket.name)] = l2.from_node.image
    return out


src = images_by_socket(paint[0].active_material)
dst_mat = orig[0].active_material
swapped = 0
for link in list(dst_mat.node_tree.links):
    n = link.from_node
    if n.type == "TEX_IMAGE":
        key = (link.to_node.bl_idname, link.to_socket.name)
        if key in src:
            n.image = src[key]
            swapped += 1
for n in dst_mat.node_tree.nodes:      # images behind Separate Color / Normal Map nodes
    if n.type in ("SEPARATE_COLOR", "SEPRGB", "NORMAL_MAP"):
        for l2 in dst_mat.node_tree.links:
            if l2.to_node == n and l2.from_node.type == "TEX_IMAGE":
                key = (n.bl_idname, l2.to_socket.name)
                if key in src and l2.from_node.image != src[key]:
                    l2.from_node.image = src[key]
                    swapped += 1
print(f"swap_paint: {swapped} paint picture(s) moved onto the original; images: "
      + ", ".join(f"{k[1]}->{v.name} {v.size[0]}x{v.size[1]}" for k, v in src.items()), flush=True)
for o in paint:
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.object.select_all(action="SELECT")
bpy.ops.export_scene.gltf(filepath=out_path, export_format="GLB")
print("SAVED", out_path, flush=True)
