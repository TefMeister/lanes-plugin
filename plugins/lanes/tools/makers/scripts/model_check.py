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


def open_edges(m):
    """The length of the surface's open edges (edges with a face on one side only, corners at the same place counting
    as one), as a share of the model's size: 0 for a closed surface, more where there are holes or gaps (2026-12-16).
    Corners are matched by position, not by the file's vertex sharing, which is cut at every colour-map seam."""
    keys = np.round(m.vertices, 5)
    _, ids = np.unique(keys, axis=0, return_inverse=True)
    f = ids.reshape(-1)[m.faces] if ids.ndim > 1 else ids[m.faces]
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    e = e[e[:, 0] != e[:, 1]]
    uniq, counts = np.unique(e, axis=0, return_counts=True)
    lone = uniq[counts == 1]
    pos = np.zeros((ids.max() + 1, 3))
    pos[ids.reshape(-1)] = m.vertices
    length = np.linalg.norm(pos[lone[:, 0]] - pos[lone[:, 1]], axis=1).sum()
    # tunnels (genus): TRELLIS.2 closes every surface, so a gap shows as a hole THROUGH the model, not an open edge.
    # Euler: V - E + F = 2 (pieces - tunnels) for closed surfaces. A mug's handle is 1, a bucket's handle 1, a bottle 0.
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    nv = ids.max() + 1
    used = np.unique(f)
    pieces_n, _ = connected_components(coo_matrix((np.ones(len(uniq)), (uniq[:, 0], uniq[:, 1])), shape=(nv, nv)),
                                       directed=False)
    pieces_n -= nv - len(used)                      # vertices no face uses are not pieces
    chi = len(used) - len(uniq) + len(f)
    tunnels = pieces_n - chi / 2
    return float(length / max(m.extents.max(), 1e-9)), int(round(tunnels)), int(pieces_n)


def check(kind, path):
    m = load(path)
    pts, _ = trimesh.sample.sample_surface(m, SAMPLES, seed=1)
    try:
        holes, tunnels, shells = open_edges(m)
    except MemoryError:
        holes, tunnels, shells = -1, -1, -1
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
    nums["open"] = round(holes, 2)       # printed only for now: what counts as "holes" is learned on the 2026-12-16 run
    nums["tunnels"] = tunnels            # holes through the model; compare with what the thing should have
    nums["shells"] = shells              # every separate surface, specks included (pieces counts only sizeable ones)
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
