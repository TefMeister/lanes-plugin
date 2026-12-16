"""Take small loose bits off a 3D model (Lanes 0.137.0, skills/game-assets; Tefa on a remade rifle: "there is a stray dot right at the
grip"). A 3D maker often leaves specks floating beside the model; this takes them off the .glb
that is shared, uploaded or built on.
Run with Blender, headless:
  blender -b --factory-startup --python clean_glb.py -- <in.glb> <out.glb> [--keep 0.01]
A separate piece is removed when it holds less than --keep (share of all faces, default 1 %). Pieces are found by
corners at the SAME PLACE, not by the file's own vertex sharing: a .glb splits its surface into thousands of patches at
every colour-map seam, and "separate by loose parts" took 95 % of a rifle away as "loose" (2026-12-16, first try).
Nothing else is changed (no merging, no new vertices), so colours and shading stay exactly as they were."""
import sys
import bpy
import bmesh

argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
KEEP = float(argv[argv.index("--keep") + 1]) if "--keep" in argv else 0.01
ROUND = 5          # corners within 1e-5 model units count as the same place

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
total = sum(len(o.data.polygons) for o in meshes)
for o in meshes:
    bm = bmesh.new()
    bm.from_mesh(o.data)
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
        groups.setdefault(find(f.index), []).append(f)
    gone = []
    for g in sorted(groups.values(), key=len, reverse=True):
        share = len(g) / max(total, 1)
        if share < KEEP:
            gone.extend(g)
        else:
            print(f"kept piece: {share:.1%} of the faces")
    small = sum(1 for g in groups.values() if len(g) / max(total, 1) < KEEP)
    bmesh.ops.delete(bm, geom=gone, context="FACES")
    bm.to_mesh(o.data)
    bm.free()
    print(f"clean_glb {o.name}: {len(groups) - small} piece(s) kept, {small} small loose bit(s) removed "
          f"({len(gone)} faces, {len(gone) / max(total, 1):.2%} of the model)")
bpy.ops.object.select_all(action="SELECT")
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB")
print("SAVED", dst)
