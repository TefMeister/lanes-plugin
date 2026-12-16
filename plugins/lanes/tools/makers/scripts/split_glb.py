"""Split a 3D model made from a parts-apart picture into one file per part (2026-12-16, Tefa: a key and its rope, a
shell box and its shells, a car wheel's tyre / rim / hub cap, made apart in one picture, "putting them in the box will
have to be done by us in blender").
Run with Blender, headless:
  blender -b --factory-startup --python split_glb.py -- <in.glb> <out folder> [--min 0.01]
Pieces are found by corners at the same place (a .glb cuts its surface into patches at every colour-map seam, so
Blender's own "separate by loose parts" sees thousands); a piece under --min (share of all faces, default 1 %) is a
speck and is left out. Writes <out folder>/<name>_part<N>.glb, biggest first, and parts.txt with each part's size and
where it sat (left to right, as in the picture), so the parts can be told apart. Nothing is moved or scaled: the parts
keep their places and sizes from the picture, so they still fit each other."""
import os
import sys
import bpy
import bmesh

argv = sys.argv[sys.argv.index("--") + 1:]
src, outdir = argv[0], argv[1]
MIN = float(argv[argv.index("--min") + 1]) if "--min" in argv else 0.01
ROUND = 5
os.makedirs(outdir, exist_ok=True)
name = os.path.splitext(os.path.basename(src))[0]

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
src_obj = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
total = len(src_obj.data.polygons)

bm = bmesh.new()
bm.from_mesh(src_obj.data)
bm.faces.ensure_lookup_table()
parent = list(range(len(bm.faces)))


def find(a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]
        a = parent[a]
    return a


at = {}
for f in bm.faces:
    for v in f.verts:
        key = tuple(round(c, ROUND) for c in v.co)
        if key in at:
            ra, rb = find(f.index), find(at[key])
            if ra != rb:
                parent[ra] = rb
        else:
            at[key] = f.index
groups = {}
for f in bm.faces:
    groups.setdefault(find(f.index), []).append(f.index)
bm.free()
parts = sorted((g for g in groups.values() if len(g) >= MIN * total), key=len, reverse=True)
lines = []
mw = src_obj.matrix_world
for k, faces in enumerate(parts, 1):
    keep = set(faces)
    bpy.ops.object.select_all(action="DESELECT")
    dup = src_obj.copy()
    dup.data = src_obj.data.copy()
    bpy.context.scene.collection.objects.link(dup)
    b2 = bmesh.new()
    b2.from_mesh(dup.data)
    b2.faces.ensure_lookup_table()
    bmesh.ops.delete(b2, geom=[f for f in b2.faces if f.index not in keep], context="FACES")
    xs = [(mw @ v.co) for v in b2.verts]
    b2.to_mesh(dup.data)
    b2.free()
    lo = [min(p[i] for p in xs) for i in range(3)]
    hi = [max(p[i] for p in xs) for i in range(3)]
    for o in bpy.context.scene.objects:
        o.select_set(o == dup)
    path = os.path.join(outdir, f"{name}_part{k}.glb")
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True)
    bpy.data.objects.remove(dup, do_unlink=True)
    size = [round(hi[i] - lo[i], 3) for i in range(3)]
    centre = [round((hi[i] + lo[i]) / 2, 3) for i in range(3)]
    lines.append((centre[0], f"part{k}: {len(faces) / total:.1%} of the faces, size {size}, centre {centre}"))
    print("SAVED", path, flush=True)
with open(os.path.join(outdir, "parts.txt"), "w", encoding="utf-8") as f:
    f.write(f"{name}: {len(parts)} parts (specks under {MIN:.0%} left out), listed left to right\n")
    f.write("\n".join(l for _, l in sorted(lines)) + "\n")
print(f"split_glb: {len(parts)} parts", flush=True)
