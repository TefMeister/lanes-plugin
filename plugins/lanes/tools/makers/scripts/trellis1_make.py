"""Picture -> textured 3D model with TRELLIS 1, the lighter 3D maker (Lanes 0.142.0).
For graphics cards TRELLIS.2 does not fit: half precision, about 8 GB of graphics memory.
Usage: <makers_dir>/trellis1/.venv/Scripts/python.exe -u trellis1_make.py <picture> <out.glb> [seed] [simplify] [texture]
A picture with a see-through background is used as it is; any other has its background cut away first.
simplify: how much of the mesh is thrown away, 0-0.98 (default 0.95). texture: 512 / 1024 (default) / 2048.
Nothing is fetched while it runs: the model, the picture reader and the background cutter are the copies Lanes put
on the disk at their listed versions."""
import faulthandler, sys, os, time
faulthandler.dump_traceback_later(180, repeat=True, file=sys.stderr)
HERE = os.path.dirname(os.path.abspath(__file__))
T1 = os.path.join(os.path.dirname(HERE), "trellis1")
os.environ["TORCH_HOME"] = os.path.join(T1, ".torch")
os.environ["U2NET_HOME"] = os.path.join(T1, ".u2net")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["ATTN_BACKEND"] = "xformers"
os.environ["SPCONV_ALGO"] = "native"
sys.path.insert(0, os.path.join(T1, "utils3d"))
sys.path.insert(0, os.path.join(T1, "code"))

src, dst = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
seed = int(sys.argv[3]) if len(sys.argv) > 3 else 42
simplify = float(sys.argv[4]) if len(sys.argv) > 4 else 0.95
texture = int(sys.argv[5]) if len(sys.argv) > 5 else 1024
os.chdir(os.path.join(T1, "code"))

sys.path.insert(0, HERE)
import _memory
guard = _memory.begin("TRELLIS 1").watch()      # one maker at a time, and it stops before the PC runs out of memory

import torch
_hub_load = torch.hub.load


def _local_hub(repo, *a, **k):
    """the code asks GitHub for DINOv2: it gets the listed copy on the disk instead"""
    if isinstance(repo, str) and repo.lower() == "facebookresearch/dinov2":
        k.pop("source", None)
        return _hub_load(os.path.join(T1, "dinov2"), *a, source="local", **k)
    return _hub_load(repo, *a, **k)


torch.hub.load = _local_hub
from PIL import Image
from trellis.pipelines import TrellisImageTo3DPipeline
from trellis.utils import postprocessing_utils

t0 = time.time()
p = TrellisImageTo3DPipeline.from_pretrained(os.path.join(T1, "models", "TRELLIS-image-large"))
p.cuda()
print(f"model ready {time.time()-t0:.0f}s", flush=True)
out = p.run(Image.open(src), seed=seed, formats=["mesh", "gaussian"])
print(f"shape done {time.time()-t0:.0f}s, peak VRAM {torch.cuda.max_memory_allocated()/2**30:.1f} GB", flush=True)
glb = postprocessing_utils.to_glb(out["gaussian"][0], out["mesh"][0], simplify=simplify, texture_size=texture)
glb.export(dst)
print(f"SAVED {dst} in {time.time()-t0:.0f}s", flush=True)
guard.end()
faulthandler.cancel_dump_traceback_later()
