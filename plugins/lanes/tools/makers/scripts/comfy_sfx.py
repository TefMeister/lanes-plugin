"""Text -> sound effect with Stable Audio 3 in the local ComfyUI (Lanes 0.136.0).
Licence: Stability AI Community Licence (free for hobby use and small businesses; read it before selling).
Usage: python comfy_sfx.py "<what it sounds like>" <name> [seconds=3] [seed] [model=small_sfx|medium]
Saves a .flac under ComfyUI-Shared/output/audio/sfx/, prints its path."""
import json, sys, time, urllib.request, random
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import _memory  # noqa: E402
import _where  # noqa: E402

HOST = _where.comfy_url()
text, name = sys.argv[1], sys.argv[2]
secs = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
seed = int(sys.argv[4]) if len(sys.argv) > 4 else random.randint(0, 2**31)
model = sys.argv[5] if len(sys.argv) > 5 else "small_sfx"

wf = {
    "ck": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": _where.model(f"stable_audio_3_{model}.safetensors")}},
    "te": {"class_type": "CLIPLoader", "inputs": {"clip_name": _where.model("t5gemma_b_b_ul2.safetensors", "CLIPLoader", "clip_name"), "type": "stable_audio", "device": "default"}},
    "pos": {"class_type": "CLIPTextEncode", "inputs": {"text": text, "clip": ["te", 0]}},
    "neg": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["te", 0]}},
    "lat": {"class_type": "EmptyLatentAudio", "inputs": {"seconds": secs, "batch_size": 1}},
    "ks": {"class_type": "KSampler", "inputs": {"model": ["ck", 0], "positive": ["pos", 0], "negative": ["neg", 0],
           "latent_image": ["lat", 0], "seed": seed, "steps": 8, "cfg": 1.0, "sampler_name": "lcm",
           "scheduler": "simple", "denoise": 1.0}},
    "dec": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["ks", 0], "vae": ["ck", 2]}},
    "save": {"class_type": "SaveAudio", "inputs": {"audio": ["dec", 0], "filename_prefix": f"audio/sfx/{name}"}},
}
guard = _memory.begin("ComfyUI", HOST, "sounds")
resp = json.load(urllib.request.urlopen(urllib.request.Request(
    HOST + "/prompt", data=json.dumps({"prompt": wf}).encode(), headers={"Content-Type": "application/json"})))
if "prompt_id" not in resp:
    print("REFUSED", json.dumps(resp)[:2000]); sys.exit(1)
pid = resp["prompt_id"]; t0 = time.time()
guard.ours.append(pid)
while True:
    h = json.load(urllib.request.urlopen(f"{HOST}/history/{pid}"))
    if pid in h:
        st = h[pid].get("status", {})
        if st.get("status_str") == "error":
            print("ERROR", json.dumps(st)[:2500]); sys.exit(1)
        for node in h[pid]["outputs"].values():
            for a in node.get("audio", []):
                print("OUT", a["subfolder"], a["filename"], f"{time.time()-t0:.1f}s seed={seed}")
        guard.end()
        break
    guard.look()
    if time.time() - t0 > 600:
        print("TIMEOUT"); sys.exit(1)
    time.sleep(1)
