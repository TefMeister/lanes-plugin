"""Cut the object out of a picture with a real cut-out model, BiRefNet (MIT licence), for the 3D step (Lanes 0.137.0, skills/game-assets): a colour cut-out cannot tell a white mug from a white backdrop, nor a chrome can's
reflections from a dark one; BiRefNet recognises the object itself. TRELLIS.2's own hook for it is switched off in
this version (pipeline.rembg_model = None), so this runs as its own step and hands trellis2_batch.py a see-through
picture, which it uses as it is.
Run with the trellis2 Python (it has torch; Lanes adds timm with --no-deps for this):
  <makers_dir>/trellis2/venv/Scripts/python.exe cutout_birefnet.py <in.png> <out.png> [more pairs ...] [--threshold 0.5]
Writes a square picture: the object cropped, padded with a margin, the background transparent (white underneath).
The model (ZhengPeng7/BiRefNet, MIT, ~0.45 GB) lies in <makers_dir>/trellis2/birefnet: `makers.py get cutout` fetches it, at
exactly the version on Lanes' list and looked over, because it brings code of its own that runs here. This script fetches
nothing (0.140.2: before, it ran whatever its maker had online that day)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _where  # noqa: E402
os.environ.setdefault("HF_HOME", os.path.join(_where.TRELLIS2, ".hf"))
import numpy as np
import torch
from PIL import Image
from torchvision import transforms
from transformers import AutoModelForImageSegmentation

args = sys.argv[1:]
TH = 0.5
if "--threshold" in args:
    i = args.index("--threshold"); TH = float(args[i + 1]); del args[i:i + 2]
pairs = list(zip(args[0::2], args[1::2]))
torch.set_float32_matmul_precision("high")
MODEL = os.environ.get("LANES_CUTOUT_MODEL") or os.path.join(_where.TRELLIS2, "birefnet")
if not os.path.isfile(os.path.join(MODEL, "model.safetensors")):
    sys.exit("the cut-out model is not here yet: run Lanes' tools/makers.py get cutout")
model = AutoModelForImageSegmentation.from_pretrained(MODEL, trust_remote_code=True, local_files_only=True)
model.to("cuda").eval().half()
tf = transforms.Compose([transforms.Resize((1024, 1024)), transforms.ToTensor(),
                         transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])
for src, dst in pairs:
    im = Image.open(src).convert("RGB")
    with torch.no_grad():
        pred = model(tf(im).unsqueeze(0).to("cuda").half())[-1].sigmoid().float().cpu()[0, 0]
    mask = np.asarray(transforms.functional.to_pil_image(pred).resize(im.size)) / 255.0
    obj = mask >= TH
    ys, xs = np.nonzero(obj)
    if not len(ys):
        print("EMPTY", src, flush=True)
        continue
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    rgb = np.asarray(im).copy()
    rgb[~obj] = 255
    alpha = (obj * 255).astype(np.uint8)
    rgba = np.dstack([rgb, alpha])[y0:y1, x0:x1]
    side = int(max(rgba.shape[:2]) * 1.12)
    out = Image.new("RGBA", (side, side), (255, 255, 255, 0))
    out.paste(Image.fromarray(rgba, "RGBA"), ((side - rgba.shape[1]) // 2, (side - rgba.shape[0]) // 2))
    out.resize((1024, 1024), Image.LANCZOS).save(dst)
    print("OK", f"object {obj.mean():.0%} of the picture", "->", dst, flush=True)
