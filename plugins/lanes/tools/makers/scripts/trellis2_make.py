"""Picture -> textured 3D model with TRELLIS.2 (FP8), run directly, without ComfyUI (Lanes 0.136.0).
TRELLIS.2 officially needs 24 GB of graphics memory; this runs it on 16 GB GeForce 50-series cards with community-rebuilt parts.
Usage: <makers_dir>/trellis2/venv/Scripts/python.exe -u trellis2_make.py <picture> <out.glb> [seed] [faces] [pipeline_type]
Run the picture through prep_square.py first (white background, square).
pipeline_type: 512 | 1024 | 1024_cascade (default). Prints where it is every 60 s if a step stalls."""
import faulthandler, sys, os, time
faulthandler.dump_traceback_later(120, repeat=True, file=sys.stderr)
os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"
os.environ["ATTN_BACKEND"] = "xformers"
os.environ["SPARSE_ATTN_BACKEND"] = "xformers"
os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
HERE = os.path.dirname(os.path.abspath(__file__))
T2 = os.path.join(os.path.dirname(HERE), "trellis2")
sys.path.insert(0, os.path.join(T2, "ComfyUI"))
sys.path.insert(0, os.path.join(T2, "ComfyUI", "custom_nodes", "ComfyUI-Trellis2"))

src, dst = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
os.chdir(os.path.join(T2, "ComfyUI"))   # its code finds the model folders from here
seed = int(sys.argv[3]) if len(sys.argv) > 3 else 42
faces = int(sys.argv[4]) if len(sys.argv) > 4 else 200000
ptype = sys.argv[5] if len(sys.argv) > 5 else "1024_cascade"

sys.path.insert(0, HERE)
import _memory
guard = _memory.begin("TRELLIS.2").watch()      # one maker at a time, and it stops before the PC runs out of memory

import torch
from PIL import Image
from trellis2.pipelines import Trellis2ImageTo3DPipeline
import o_voxel

class Bar:
    def update(self, n=1):
        print(f"  step done at {time.time()-t0:.0f}s", flush=True)

t0 = time.time()
p = Trellis2ImageTo3DPipeline.from_pretrained(os.path.join(T2, "ComfyUI", "models", "visualbruno", "TRELLIS.2-4B-FP8"),
                                              keep_models_loaded=False, use_fp8=True, use_reconviagen=False,
                                              isPixal3D=False, isPixal3DMV=False)
p.low_vram = True
p.cuda()
print("model ready", flush=True)
img = Image.open(src)
if img.mode != "RGBA":
    # cut away the white background (prep_square.py makes it pure white): white areas touching the edge
    import numpy as np
    from scipy import ndimage
    rgb = np.array(img.convert("RGB")).astype(int)
    white = (rgb.min(axis=2) >= 245)
    lab, _ = ndimage.label(white)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    bg = np.isin(lab, list(edge))
    alpha = np.where(bg, 0, 255).astype(np.uint8)
    alpha = ndimage.binary_erosion(alpha > 0, iterations=1).astype(np.uint8) * 255  # trim the white fringe
    img = Image.fromarray(np.dstack([rgb.astype(np.uint8), alpha]), "RGBA")
    img.save(os.path.splitext(dst)[0] + "_input.png")
mesh = p.run(img, seed=seed, preprocess_image=True, pipeline_type=ptype, pbar=Bar(), sampler="euler", use_tiled=False)[0]
print(f"shape+colour done {time.time()-t0:.0f}s, peak VRAM {torch.cuda.max_memory_allocated()/2**30:.1f} GB", flush=True)
# mesh.simplify not in this fork; to_glb decimates
glb = o_voxel.postprocess.to_glb(vertices=mesh.vertices, faces=mesh.faces, attr_volume=mesh.attrs,
                                 coords=mesh.coords, attr_layout=mesh.layout, voxel_size=mesh.voxel_size,
                                 aabb=[[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]], decimation_target=faces,
                                 texture_size=2048, remesh=True, remesh_band=1, remesh_project=0, verbose=False)
glb.export(dst, extension_webp=False)
print(f"SAVED {dst} in {time.time()-t0:.0f}s", flush=True)
guard.end()
faulthandler.cancel_dump_traceback_later()
