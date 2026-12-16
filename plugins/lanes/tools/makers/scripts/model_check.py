"""Check a 3D model AFTER the 3D maker and BEFORE anything is built on it (Lanes 0.137.0, skills/game-assets).
Found on a rifle (2026-12-16): from the front it looked like one rifle, from above it was two rifles side by side,
because the picture was a 3/4 view. Works on any .glb, from any maker (TRELLIS.2, Meshy, anything else).
Run with the trellis2 Python (it has trimesh): <makers_dir>/trellis2/venv/Scripts/python.exe model_check.py <kind> <glb> ...
kind = longgun | handgun | prop | person. One line per model, PASS or FAIL with the numbers; exit 0 when all passed.
  wide   longgun / handgun: the model's thickness (its smallest side) is too big for its length. A rifle is about as
         thick as a hand (7-15 % of its length); the doubled rifle was 45 %.
  bits   any kind: more than one sizeable separate piece (floating parts, a second copy beside the first)
Measured on points sampled over the surface, on the model's own turned box, so it does not matter which way it lies.
The whole mesh is never split into pieces: on a 32 GB PC that ran the memory out (2026-12-16).
"""
import sys
import numpy as np
import trimesh

WIDE = {"longgun": 0.20, "handgun": 0.30}   # most thickness / length: good rifles 0.07-0.15, the doubled one 0.45
SAMPLES = 40000    # surface points measured
GRID = 80          # the piece grid: the model's length in this many cells
PIECE = 0.08       # a separate piece with this share of the surface points counts as a second part


def load(path):
    s = trimesh.load(path, force="scene")
    meshes = []
    for n in s.graph.nodes_geometry:
        t, g = s.graph.get(n)
        meshes.append(s.geometry[g].copy().apply_transform(t))
    return trimesh.util.concatenate(meshes)


def pieces(points, step):
    """Each separate piece's share of the points: fill a coarse grid (cells of `step`), join touching cells."""
    cells = {}
    for i, c in enumerate(map(tuple, np.floor(points / step).astype(int))):
        cells.setdefault(c, []).append(i)
    around = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]
    seen, groups = set(), []
    for c in cells:
        if c in seen:
            continue
        seen.add(c)
        todo, n = [c], 0
        while todo:
            k = todo.pop()
            n += len(cells[k])
            for d in around:
                q = (k[0] + d[0], k[1] + d[1], k[2] + d[2])
                if q in cells and q not in seen:
                    seen.add(q)
                    todo.append(q)
        groups.append(n / len(points))
    return sorted(groups, reverse=True)


def check(kind, path):
    m = load(path)
    pts, _ = trimesh.sample.sample_surface(m, SAMPLES, seed=1)
    del m
    _, ext = trimesh.bounds.oriented_bounds(pts)
    ext = np.sort(ext)[::-1]
    nums = {"long": round(float(ext[0]), 3), "high": round(float(ext[1]), 3), "thick": round(float(ext[2]), 3),
            "thick/long": round(float(ext[2] / ext[0]), 3)}
    why = []
    if kind in WIDE and ext[2] / ext[0] > WIDE[kind]:
        why.append("wide")
    groups = pieces(pts, ext[0] / GRID)
    nums["pieces"] = sum(1 for g in groups if g >= PIECE)
    if nums["pieces"] > 1:
        why.append("bits")
    return not why, why, nums


if __name__ == "__main__":
    kind, files = sys.argv[1], sys.argv[2:]
    ok_all = True
    for f in files:
        ok, why, nums = check(kind, f)
        ok_all &= ok
        print("%s %s  %s  %s" % ("PASS" if ok else "FAIL", f, ",".join(why) or "-",
                                 " ".join("%s=%s" % kv for kv in nums.items())), flush=True)
    sys.exit(0 if ok_all else 1)
