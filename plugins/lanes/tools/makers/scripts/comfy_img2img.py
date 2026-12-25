"""Picture -> picture with FLUX.1 schnell in the local ComfyUI, keeping the start picture's layout (Lanes 0.137.0).
For the side-view rule (skills/game-assets): start from a flat side view (a game's own sprite through flat_start.py, a
sketch, an outline) so the angle and the parts stay right, and let FLUX add the detail.
Usage: python comfy_img2img.py <start.png> "<prompt>" [prefix] [seed] [strength=0.85]
strength 0..1: how much FLUX may change. With schnell's 4 steps, 0.75 and below only recolours a blurred start
(pic_check.py calls it "soft"); about 0.85 makes a sharp new picture that loosely keeps the layout. Size the start
picture first (multiples of 16; 1344x768 for long guns). Prints "OUT <subfolder> <file> ..." like comfy_gen.py."""
import json, os, sys, time, uuid, random, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _memory  # noqa: E402
import _where  # noqa: E402

HOST = _where.comfy_url()
start, prompt = sys.argv[1], sys.argv[2]
prefix = sys.argv[3] if len(sys.argv) > 3 else "redraw"
seed = int(sys.argv[4]) if len(sys.argv) > 4 else random.randint(0, 2**31)
strength = float(sys.argv[5]) if len(sys.argv) > 5 else 0.85

# the start picture into ComfyUI's input folder (multipart by hand: no extra packages needed)
b = uuid.uuid4().hex
name = "redraw_" + uuid.uuid4().hex[:8] + ".png"
body = (f"--{b}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\nContent-Type: image/png\r\n\r\n"
        ).encode() + open(start, "rb").read() + (
        f"\r\n--{b}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{b}--\r\n").encode()
up = json.load(urllib.request.urlopen(urllib.request.Request(
    HOST + "/upload/image", data=body, headers={"Content-Type": "multipart/form-data; boundary=" + b})))
img = (up.get("subfolder") + "/" if up.get("subfolder") else "") + up["name"]

wf = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _where.model("flux1-schnell-fp8.safetensors")}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
    "3": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}},
    "4": {"class_type": "LoadImage", "inputs": {"image": img}},
    "8": {"class_type": "VAEEncode", "inputs": {"pixels": ["4", 0], "vae": ["1", 2]}},
    "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0],
          "latent_image": ["8", 0], "seed": seed, "steps": 4, "cfg": 1.0,
          "sampler_name": "euler", "scheduler": "simple", "denoise": strength}},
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
                print("OUT", im["subfolder"], im["filename"], f"{time.time()-t0:.1f}s seed={seed} strength={strength}")
        guard.end()
        break
    guard.look()
    if time.time() - t0 > 600:
        print("TIMEOUT"); sys.exit(1)
    time.sleep(1)
