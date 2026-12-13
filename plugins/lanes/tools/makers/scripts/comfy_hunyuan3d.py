"""Picture -> 3D shape (no colours) with Hunyuan3D 2.1 inside the local ComfyUI (Lanes 0.136.0).
Licence: Tencent Hunyuan 3D 2.1 Community Licence, which does NOT cover use in the EU, the UK or South Korea.
Run the picture through prep_square.py first (white background, square), or the ends get cropped.
Usage: python comfy_hunyuan3d.py <picture.png> <out_name> [seed] [steps] [resolution]
The .glb lands in ComfyUI-Shared/output/3d/<out_name>_*.glb; the path is printed."""
import json, sys, time, urllib.request, uuid, os, random
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _where  # noqa: E402

HOST = _where.comfy_url()
src, name = sys.argv[1], sys.argv[2]
seed = int(sys.argv[3]) if len(sys.argv) > 3 else random.randint(0, 2**31)
steps = int(sys.argv[4]) if len(sys.argv) > 4 else 30
res = int(sys.argv[5]) if len(sys.argv) > 5 else 256  # voxel grid of the decoded shape

# upload the picture
boundary = uuid.uuid4().hex
data = open(src, "rb").read()
body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{os.path.basename(src)}\"\r\n"
        f"Content-Type: image/png\r\n\r\n").encode() + data + f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{boundary}--\r\n".encode()
req = urllib.request.Request(HOST + "/upload/image", data=body,
                             headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
img_name = json.load(urllib.request.urlopen(req))["name"]

wf = {
    "1": {"class_type": "ImageOnlyCheckpointLoader", "inputs": {"ckpt_name": _where.model("hunyuan_3d_v2.1.safetensors")}},
    "2": {"class_type": "LoadImage", "inputs": {"image": img_name}},
    "3": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 1.0, "sampling": "flow"}},
    "13": {"class_type": "CLIPVisionEncode", "inputs": {"clip_vision": ["1", 1], "image": ["2", 0], "crop": "center"}},
    "6": {"class_type": "Hunyuan3Dv2Conditioning", "inputs": {"clip_vision_output": ["13", 0]}},
    "4": {"class_type": "EmptyLatentHunyuan3Dv2", "inputs": {"resolution": 4096, "batch_size": 1}},
    "7": {"class_type": "KSampler", "inputs": {"model": ["3", 0], "positive": ["6", 0], "negative": ["6", 1],
          "latent_image": ["4", 0], "seed": seed, "steps": steps, "cfg": 5.0,
          "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0}},
    "8": {"class_type": "VAEDecodeHunyuan3D", "inputs": {"samples": ["7", 0], "vae": ["1", 2],
          "num_chunks": 8000, "octree_resolution": res}},
    "9": {"class_type": "VoxelToMesh", "inputs": {"voxel": ["8", 0], "algorithm": "surface net", "threshold": 0.6}},
    "10": {"class_type": "SaveGLB", "inputs": {"mesh": ["9", 0], "filename_prefix": f"3d/{name}"}},
}
req = urllib.request.Request(HOST + "/prompt", data=json.dumps({"prompt": wf}).encode(),
                             headers={"Content-Type": "application/json"})
resp = json.load(urllib.request.urlopen(req))
if "prompt_id" not in resp:
    print("REFUSED", json.dumps(resp)[:2000]); sys.exit(1)
pid = resp["prompt_id"]
t0 = time.time()
while True:
    hist = json.load(urllib.request.urlopen(f"{HOST}/history/{pid}"))
    if pid in hist:
        e = hist[pid]
        if e.get("status", {}).get("status_str") == "error":
            print("ERROR", json.dumps(e["status"])[:3000]); sys.exit(1)
        print("OUT", json.dumps(e["outputs"])[:600], f"{time.time()-t0:.1f}s seed={seed}")
        break
    if time.time() - t0 > 1200:
        print("TIMEOUT"); sys.exit(1)
    time.sleep(2)
