"""Text -> picture with FLUX.1 schnell in the local ComfyUI (Lanes 0.136.0, free local AI makers).
Usage: python comfy_gen.py "<prompt>" [prefix] [seed] [width=1344] [height=768]
About 5 s a picture once the model is loaded (about a minute the first time). Pictures land in ComfyUI's output folder.
FLUX schnell ignores "no text": made-up lettering may appear on objects."""
import json, sys, time, urllib.request, random
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _memory  # noqa: E402
import _where  # noqa: E402

HOST = _where.comfy_url()
prompt = sys.argv[1]
prefix = sys.argv[2] if len(sys.argv) > 2 else "picture"
seed = int(sys.argv[3]) if len(sys.argv) > 3 else random.randint(0, 2**31)
w = int(sys.argv[4]) if len(sys.argv) > 4 else 1344
h = int(sys.argv[5]) if len(sys.argv) > 5 else 768

wf = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _where.model("flux1-schnell-fp8.safetensors")}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
    "3": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}},
    "4": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
    "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
          "latent_image": ["4", 0], "seed": seed, "steps": 4, "cfg": 1.0,
          "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
    "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
    "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": prefix}},
}
guard = _memory.begin("ComfyUI", HOST, "pictures")
resp = json.load(urllib.request.urlopen(urllib.request.Request(
    HOST + "/prompt", data=json.dumps({"prompt": wf}).encode(), headers={"Content-Type": "application/json"})))
if "prompt_id" not in resp:
    print("REFUSED", json.dumps(resp)[:2000]); sys.exit(1)
pid = resp["prompt_id"]; t0 = time.time()
guard.ours.append(pid)
while True:
    hist = json.load(urllib.request.urlopen(f"{HOST}/history/{pid}"))
    if pid in hist:
        st = hist[pid].get("status", {})
        if st.get("status_str") == "error":
            print("ERROR", json.dumps(st)[:2000]); sys.exit(1)
        for node in hist[pid]["outputs"].values():
            for im in node.get("images", []):
                print("OUT", im["subfolder"], im["filename"], f"{time.time()-t0:.1f}s seed={seed}")
        guard.end()
        break
    guard.look()
    if time.time() - t0 > 600:
        print("TIMEOUT"); sys.exit(1)
    time.sleep(1)
