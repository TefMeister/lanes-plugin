#!/usr/bin/env python3
"""makers.py - free local AI makers: pictures, 3D models, voices and sound effects made on your own PC (0.136.0).

Tefa, 2026-12-13, after a night of making a rifle for Ashes 2063 with them: "make all these free tools optional in the
Lanes plugin install or update, with description for each and a warning that trellis 2 is not meant to work on anything
under 24GB VRAM, but these parts you installed make it possible, with clear links to everything". Why they exist here:
paid online makers refuse some requests (Meshy refused every gun); these run on the PC's own graphics card, with no
sign-in, no credits and no filter. Each one is an extra in features.py (set "makers"), off until the PC says yes.

    python makers.py list [--json]       every maker: on or off, got or not, size, makers and links
    python makers.py check               this PC's graphics card, its memory and the free disk space, against each maker
    python makers.py get <name>|on       install one (or every one switched on); safe to re-run, it skips what is there
    python makers.py get cutout          the picture cut-out's model again (it comes with trellis2)
    python makers.py where               the folder they live in (makers_dir)

WHERE: `makers_dir =` in lanes.conf, else ~/Lanes AI makers. Pick a drive with room: everything together is about
60 GB. The scripts that drive them are copied to <makers_dir>/scripts; docs/PROTOCOL.md section 56 says how to use them.
Tests: LANES_MAKERS_DIR (the folder), LANES_MAKERS_FAKE=1 (say every step, do none), LANES_MAKERS_GPU="name,MiB,cap"
(stands in for nvidia-smi), LANES_CONFIG.
"""
import datetime
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window
import safe_get  # noqa: E402  the one door every download goes through (0.140.0)

FAKE = os.environ.get("LANES_MAKERS_FAKE") == "1"
HF = "https://huggingface.co/"
GH = "https://github.com/"
STEP_TIMEOUT_S = 2 * 60 * 60
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"   # CUDA 12.8: the first builds with GeForce 50-series kernels
COMFY_SHARED = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Comfy-Desktop",
                            "ComfyUI-Shared", "models")
LINK = "LanesMakers"
# Every part below comes through the one door (safe_get.py, 0.140.0) at the version proven on a 16 GB GeForce 5080 (Build
# PC, 2026-12-13 and 12-21): newer heads of these broke it more than once. The versions stand in known-good.json, the
# Python parts in tools/locks (trellis2, voices, animate), copied from the environments that work.
SM120_RELEASE = "MakitaToki/trellis2-blackwell-wheels"
T1_PORT = "IgorAherne/trellis-stable-projectorz"
T1_PARTS = ("cumm_cu128-0.7.13-cp311-cp311-win_amd64.whl", "spconv_cu128-2.3.8-cp311-cp311-win_amd64.whl",
            "nvdiffrast-0.3.3-cp311-cp311-win_amd64.whl", "diffoctreerast-0.0.0-cp311-cp311-win_amd64.whl",
            "diff_gaussian_rasterization-0.0.0-cp311-cp311-win_amd64.whl", "kaolin-0.17.0-cp311-cp311-win_amd64.whl")
T1_DINO = "https://dl.fbaipublicfiles.com/dinov2/dinov2_vitl14/dinov2_vitl14_reg4_pretrain.pth"
T1_CUTTER = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx"

# name: what it is. `needs` = other makers that must be got first; `gb` = disk space it takes.
TOOLS = {
    "comfyui_flux": {
        "label": "ComfyUI + FLUX.1 schnell: pictures from text",
        "makers": "Comfy Org (ComfyUI), Black Forest Labs (FLUX.1 schnell)",
        "links": [GH + "Comfy-Org/ComfyUI", HF + "black-forest-labs/FLUX.1-schnell",
                  HF + "Comfy-Org/flux1-schnell"],
        "what": "type what you want and get a picture in about 5 seconds, on your own graphics card: concept art, "
                "a gun seen from the side for the 3D maker, a texture idea. No sign-in, no credits, nothing refused. "
                "FLUX.1 schnell's licence (Apache-2.0) lets you use what it makes for anything, selling included",
        "warning": "it draws made-up lettering on objects even when told not to",
        "gb": 20, "needs": [], "vram_gb": 12},
    "trellis2": {
        "label": "TRELLIS.2: a picture into a 3D model with colours",
        "makers": "Microsoft (TRELLIS.2), visualbruno (Windows code and the smaller FP8 model), "
                  "MakitaToki (parts rebuilt for GeForce 50-series cards)",
        "links": [GH + "microsoft/TRELLIS.2", GH + "visualbruno/ComfyUI-Trellis2",
                  HF + "visualbruno/TRELLIS.2-4B-FP8", GH + SM120_RELEASE,
                  HF + "visualbruno/dinov3-vitl16-pretrain-lvd1689m"],
        "what": "turns one picture (best: one object on a white background) into a textured 3D model you can open in "
                "Blender, in about 2 minutes. On the rifle made with it, it beat TRELLIS 1 clearly: "
                "crisp edges, colours, small details. MIT licence: what it makes is yours to use, selling included",
        "warning": "TRELLIS.2 is NOT meant to run on a card with less than 24 GB of graphics memory (Microsoft tested "
                   "it on data-centre cards). Lanes makes it run on 16 GB GeForce 50-series cards with three parts rebuilt "
                   "by MakitaToki for those cards and the smaller FP8 model by visualbruno, proven on a GeForce 5080 "
                   "(about 3 GB used at peak). Other cards get the add-on's own parts: untested. It runs on its own, "
                   "without ComfyUI (inside ComfyUI it stalled without a word)",
        "gb": 20, "needs": [], "vram_gb": 12},
    "trellis1": {
        "label": "TRELLIS 1: a picture into a 3D model, for smaller graphics cards",
        "makers": "Microsoft (TRELLIS), IgorAherne (the Windows version and its ready-made parts), "
                  "Meta (DINOv2, the picture reader), Daniel Gatis (rembg, the background cutter)",
        "links": [GH + "microsoft/TRELLIS", GH + T1_PORT, HF + "microsoft/TRELLIS-image-large",
                  GH + "facebookresearch/dinov2", GH + "danielgatis/rembg"],
        "what": "turns one picture (best: one object on a plain background) into a textured 3D model you can open in "
                "Blender, in a minute or two. The older and lighter of the two 3D makers: its Windows version says it "
                "fits cards with 8 GB of graphics memory, in half precision. MIT licence: what it makes is yours to "
                "use, selling included. Pick ONE of the two: TRELLIS.2 where the card can carry it, this one where "
                "it cannot",
        "warning": "plainer results than TRELLIS.2: on our own guns it came out darker, with bent magazines, and "
                   "TRELLIS.2 beat it clearly. It leans on six ready-made program parts built by the Windows version's "
                   "maker, which nobody can read line by line (the page 'What Lanes downloads' says what the virus "
                   "scanners make of them)",
        "gb": 13, "needs": [], "vram_gb": 8},
    "voices": {
        "label": "Kokoro + Chatterbox: voices from text",
        "makers": "hexgrad (Kokoro), Resemble AI (Chatterbox)",
        "links": [GH + "hexgrad/kokoro", HF + "hexgrad/Kokoro-82M", GH + "resemble-ai/chatterbox"],
        "what": "type a line and hear it spoken, like ElevenLabs but on your PC. Kokoro is small, fast and clear, with "
                "many ready-made voices (Apache-2.0). Chatterbox copies a voice from a short recording and has a dial "
                "for how emotional it sounds (MIT; its voices carry an inaudible watermark)",
        "warning": "only copy a voice whose owner said yes",
        "gb": 8, "needs": [], "vram_gb": 6},
    "stable_audio": {
        "label": "Stable Audio 3: sound effects from text",
        "makers": "Stability AI (Stable Audio 3), Comfy Org (the ComfyUI version)",
        "links": [HF + "Comfy-Org/stable-audio-3", "https://stability.ai/license"],
        "what": "describe a sound (\"a rifle magazine slapped in, metallic clicks\") and get it in a few seconds, inside "
                "ComfyUI, with the model made for sound effects",
        "warning": "Stability AI's community licence: free for hobby use and small businesses, read it before selling",
        "gb": 4, "needs": ["comfyui_flux"], "vram_gb": 6},
    "animate": {
        "label": "SkinTokens + the CMU moves: bones and moves for your models",
        "makers": "VAST-AI-Research (SkinTokens), Carnegie Mellon University (the CMU motion-capture library; BVH "
                  "conversion by Bruce Hahne, mirror una-dinosauria), Tefa (the free-mod-animations scripts)",
        "links": [GH + "VAST-AI-Research/SkinTokens", HF + "VAST-AI/SkinTokens",
                  GH + "una-dinosauria/cmu-mocap", GH + "TefMeister/free-mod-animations"],
        "what": "gives a made model its bones by itself (SkinTokens: about a minute a model, MIT licence), then makes "
                "it move: people take any of 2,548 recorded CMU moves (walk, run, punch ...; free for any use), "
                "animals get a hand-made trot from our beast_walk script, and new looks come without re-rigging. "
                "The scripts (free-mod-animations, MIT) run in Blender",
        "warning": "SkinTokens uses about 14 GB of graphics memory (close ComfyUI first); a weapon fused into a "
                   "model's body bends with its arm, so cut weapons off first. Anything released with CMU moves "
                   "carries their credit line (in free-mod-animations' CREDITS.md)",
        "gb": 14, "needs": [], "vram_gb": 14},
}

MODELS = {   # maker -> (url, subfolder of <makers_dir>/models)
    "comfyui_flux": [(HF + "Comfy-Org/flux1-schnell/resolve/main/flux1-schnell-fp8.safetensors", "checkpoints")],
    "stable_audio": [(HF + "Comfy-Org/stable-audio-3/resolve/main/checkpoints/stable_audio_3_small_sfx.safetensors",
                      "checkpoints"),
                     (HF + "Comfy-Org/stable-audio-3/resolve/main/text_encoders/t5gemma_b_b_ul2.safetensors",
                      "text_encoders")],
}


# ---------------------------------------------------------------- where and what

def conf_path():
    return os.environ.get("LANES_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "lanes.conf")


def conf_value(key):
    try:
        for line in open(conf_path(), encoding="utf-8"):
            k, _, v = line.partition("=")
            if k.strip() == key:
                return v.split(" #")[0].strip().strip('"')
    except OSError:
        pass
    return None


def root():
    return (os.environ.get("LANES_MAKERS_DIR") or conf_value("makers_dir")
            or os.path.join(os.path.expanduser("~"), "Lanes AI makers"))


def feature_name(name):
    return "makers_" + name


def is_on(name):
    import features
    return features.is_on(feature_name(name))


def got_file(name):
    return os.path.join(root(), f"{name}.got")


def got(name):
    try:
        return open(got_file(name), encoding="utf-8").read().strip()
    except OSError:
        return ""


def gpu():
    """(name, memory in MiB, compute capability as a float) of the first NVIDIA card, or None."""
    fake = os.environ.get("LANES_MAKERS_GPU")
    if fake:
        n, m, c = fake.split(",")
        return n.strip(), int(m), float(c)
    try:
        out = hidden.run(["nvidia-smi", "--query-gpu=name,memory.total,compute_cap", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=30).stdout.strip().splitlines()[0]
        n, m, c = [x.strip() for x in out.split(",")]
        return n, int(float(m)), float(c)
    except Exception:
        return None


def free_gb(path):
    p = path
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    try:
        return shutil.disk_usage(p or os.path.expanduser("~")).free / 2**30
    except OSError:
        return 0.0


def rows():
    out = []
    for n, t in TOOLS.items():
        out.append({"name": n, "label": t["label"], "makers": t["makers"], "links": t["links"],
                    "link": t["links"][0], "what": t["what"], "warning": t["warning"], "gb": t["gb"],
                    "needs": t["needs"], "on": is_on(n), "got": got(n)})
    return out


def check():
    g = gpu()
    lines = []
    if not g:
        lines.append("No NVIDIA graphics card found (nvidia-smi did not answer): these makers need one.")
    else:
        n, mib, cap = g
        lines.append(f"Graphics card: {n}, {mib / 1024:.0f} GB, generation {cap}")
        for name, t in TOOLS.items():
            ok = mib / 1024 >= t["vram_gb"] - 0.5
            note = "fits" if ok else f"needs about {t['vram_gb']} GB: likely too small"
            if name == "trellis2":
                if cap >= 12:
                    note += "; GeForce 50-series: the rebuilt parts are used (proven on a GeForce 5080)"
                else:
                    note += "; not GeForce 50-series: the add-on's own parts are used (untested here)"
                if mib / 1024 < 15.5:
                    note += "; for this card TRELLIS 1 is the 3D maker to pick"
            lines.append(f"  {t['label']}: {note}")
    lines.append("Memory: they stop by themselves before this PC runs out (F-552). On a PC with 32 GB or less, also switch "
                 "on \"Disable smart memory management\" in ComfyUI's settings (Server-Config): it then gives its "
                 "memory back after each picture instead of keeping it.")
    lines.append(f"Free space where they go ({root()}): {free_gb(root()):.0f} GB; all of them take about "
                 f"{sum(t['gb'] for t in TOOLS.values())} GB")
    return lines


# ---------------------------------------------------------------- doing

def say(msg, log):
    log.append(msg)
    print("  " + msg, flush=True)


def run(cmd, log, cwd=None, check_ok=True, env=None):
    shown = " ".join(str(c) for c in cmd)
    if FAKE:
        say(f"would run: {shown}", log)
        return ""
    r = hidden.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=STEP_TIMEOUT_S,
                   encoding="utf-8", errors="replace", env=env)
    if check_ok and r.returncode != 0:
        raise RuntimeError(f"{shown[:120]} failed: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout


def download(url, dst, log):
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        say(f"already there: {os.path.basename(dst)}", log)
        return
    if FAKE:
        say(f"would download {url} -> {dst}", log)
        return
    safe_get.url_file(url, os.path.dirname(dst))
    say(f"downloaded {os.path.basename(dst)} ({os.path.getsize(dst) / 2**30:.1f} GB)", log)


def source(repo, dest, log):
    """a project's source at the commit we proved"""
    if FAKE:
        say(f"would fetch {repo} at {safe_get.need('git', repo)['commit'][:9]} -> {dest}", log)
        return
    safe_get.git_at(repo, dest)
    say(f"source: {repo}", log)


def packages(py, name, log, uv=None, env=None):
    """a maker's Python parts, exactly the set that works here (tools/locks/<name>.txt)"""
    if FAKE:
        say(f"would install the {len(safe_get.L.lock_lines(safe_get.L.lock_file(safe_get.need('pip', name))))} parts "
            f"of tools/locks/{name}.txt", log)
        return
    extra = ["--extra-index-url", TORCH_INDEX] + (["--index-strategy", "unsafe-best-match"] if uv else [])
    safe_get.pip_venv(py, name, extra, uv, env)
    say(f"Python parts: {name}", log)


def python312(log):
    """A Python 3.12 to build the own environments with (their parts exist for 3.12)."""
    if FAKE:
        say("would find Python 3.12 (py -3.12), installing it from the Windows catalogue when missing", log)
        return "python3.12"
    for cmd in (["py", "-3.12", "-c", "import sys; print(sys.executable)"],
                ["python", "-c", "import sys; print(sys.executable if sys.version_info[:2] == (3, 12) else '')"]):
        try:
            out = hidden.run(cmd, capture_output=True, text=True, timeout=60).stdout.strip()
            if out:
                return out
        except Exception:
            continue
    run([hidden.python_exe(), os.path.join(HERE, "quiet_install.py"), "run", "winget:Python.Python.3.12"], log)
    out = hidden.run(["py", "-3.12", "-c", "import sys; print(sys.executable)"], capture_output=True, text=True,
                     timeout=60).stdout.strip()
    if not out:
        raise RuntimeError("Python 3.12 could not be found or installed")
    return out


def venv(folder, log):
    py = os.path.join(folder, "venv", "Scripts", "python.exe")
    if not os.path.exists(py):
        run([python312(log), "-m", "venv", os.path.join(folder, "venv")], log)
    return py


def pip(py, args, log):
    run([py, "-m", "pip", "install", "-q"] + list(args), log)


def join_comfy(log):
    """Join <makers_dir>/models/<kind> into ComfyUI's own model folders as LanesMakers (a folder junction)."""
    if not FAKE and not os.path.isdir(COMFY_SHARED):
        say("ComfyUI has not been opened yet: open the ComfyUI app once, click through its first-time setup "
            "(pick NVIDIA), then run this again so it can see the models", log)
        return False
    for kind in ("checkpoints", "text_encoders"):
        target = os.path.join(root(), "models", kind)
        link = os.path.join(COMFY_SHARED, kind, LINK)
        if not FAKE:
            os.makedirs(target, exist_ok=True)
            os.makedirs(os.path.dirname(link), exist_ok=True)
        if os.path.exists(link):
            continue
        run(["cmd", "/c", "mklink", "/J", link, target], log)
    return True


def copy_scripts(log):
    src = os.path.join(HERE, "makers", "scripts")
    dst = os.path.join(root(), "scripts")
    if FAKE:
        say(f"would copy the driving scripts to {dst}", log)
        return
    os.makedirs(dst, exist_ok=True)
    for f in os.listdir(src):
        if f.endswith(".py"):
            shutil.copy2(os.path.join(src, f), os.path.join(dst, f))
    say(f"scripts in {dst}", log)


def get_comfyui_flux(log):
    run([hidden.python_exe(), os.path.join(HERE, "quiet_install.py"), "run", "winget:Comfy.ComfyUI-Desktop"], log)
    for url, kind in MODELS["comfyui_flux"]:
        download(url, os.path.join(root(), "models", kind, url.rsplit("/", 1)[1]), log)
    join_comfy(log)


def get_models_only(name, log):
    for url, kind in MODELS[name]:
        download(url, os.path.join(root(), "models", kind, url.rsplit("/", 1)[1]), log)
    join_comfy(log)


def get_voices(log):
    folder = os.path.join(root(), "voices")
    py = venv(folder, log)
    # Chatterbox pins torch 2.6, which has no GeForce 50-series kernels, and its `kernels` part breaks transformers 5.2:
    # the lock holds the set that works, without both (0.136.0)
    packages(py, "voices", log)
    run([py, "-c", "import kokoro; from chatterbox.tts import ChatterboxTTS; print('ok')"], log)
    # their models too, at the listed versions and looked into: before 0.141.0 the first use fetched whatever was online
    models = os.path.join(folder, "models")
    hf_get(py, "hexgrad/Kokoro-82M", os.path.join(models, "kokoro"), log, files=["config.json", "kokoro-v1_0.pth", "voices/*.pt"])
    hf_get(py, "ResembleAI/chatterbox", os.path.join(models, "chatterbox"), log,
           files=["ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt"])
    say("voices ready, their models with them", log)


def hf_get(py, repo, dest, log, files=None, leave=None):
    """Download a Hugging Face repo (or some of its files) at the listed version, with the environment's own
    huggingface_hub, then have it looked over."""
    pick = (f", allow_patterns={files!r}" if files else "") + (f", ignore_patterns={leave!r}" if leave else "")
    run([py, "-c", f"from huggingface_hub import snapshot_download; snapshot_download(repo_id={repo!r}, "
                   f"revision={safe_get.hf_commit(repo)!r}, local_dir={dest!r}{pick})"], log)
    if not FAKE:
        safe_get.hf_check(repo, dest)


def get_trellis2(log):
    g = gpu()
    if g and g[1] < 23 * 1024:
        say(f"warning: {g[0]} has {g[1] / 1024:.0f} GB; TRELLIS.2 officially needs 24 GB (see the warning above)", log)
    sm120 = bool(g and g[2] >= 12)
    folder = os.path.join(root(), "trellis2")
    py = venv(folder, log)
    packages(py, "trellis2", log)       # transformers 4.57.1 in it: 5.x renamed what TRELLIS.2 reads from DINOv3
    comfy = os.path.join(folder, "ComfyUI")
    nodes = os.path.join(comfy, "custom_nodes", "ComfyUI-Trellis2")
    source("comfyanonymous/ComfyUI", comfy, log)        # TRELLIS.2's code imports its folder_paths
    source("visualbruno/ComfyUI-Trellis2", nodes, log)
    u3d = os.path.join(folder, "utils3d")
    source("EasternJournalist/utils3d", u3d, log)
    run([py, "-m", "pip", "install", "-q", "--no-deps", u3d], log, env=dict(os.environ, **safe_get.build_pins()))
    whl = os.path.join(nodes, "wheels", "Windows", "Torch270")
    own = [os.path.join(whl, f) for f in ("nvdiffrast-0.4.0-cp312-cp312-win_amd64.whl",
                                          "nvdiffrec_render-0.0.0-cp312-cp312-win_amd64.whl")]
    if sm120:
        wdir = os.path.join(folder, "wheels-sm120")
        parts = [n for n in safe_get.need("release", SM120_RELEASE)["files"] if n.endswith(".whl")]
        if FAKE:
            say(f"would download the GeForce 50-series parts from {GH + SM120_RELEASE}: {', '.join(parts)}", log)
            rebuilt = []
        else:
            rel = safe_get.release(SM120_RELEASE)
            rebuilt = [safe_get.take(SM120_RELEASE, n, wdir, rel) for n in parts]
        pip(py, ["--no-deps"] + rebuilt + own, log)
    else:
        pip(py, ["--no-deps"] + [os.path.join(whl, f) for f in ("cumesh-1.0-cp312-cp312-win_amd64.whl",
                                                                 "flex_gemm-0.0.1-cp312-cp312-win_amd64.whl",
                                                                 "o_voxel-0.0.1-cp312-cp312-win_amd64.whl")] + own, log)
    # the rebuilt o_voxel has no tiled mesh function; the add-on imports it unconditionally
    fdg = os.path.join(nodes, "trellis2", "models", "sc_vaes", "fdg_vae.py")
    old = "from o_voxel.convert import flexible_dual_grid_to_mesh, tiled_flexible_dual_grid_to_mesh"
    new = ("from o_voxel.convert import flexible_dual_grid_to_mesh\ntry:\n    from o_voxel.convert import "
           "tiled_flexible_dual_grid_to_mesh  # missing in the GeForce 50-series o_voxel (Lanes 0.136.0)\n"
           "except ImportError:\n    tiled_flexible_dual_grid_to_mesh = None")
    if FAKE:
        say("would make the tiled mesh import optional in the add-on (a copy of the file kept as .orig)", log)
    else:
        body = open(fdg, encoding="utf-8").read()
        if old in body:
            shutil.copy2(fdg, fdg + ".orig")
            open(fdg, "w", encoding="utf-8").write(body.replace(old, new, 1))
    models = os.path.join(comfy, "models")
    hf_get(py, "visualbruno/TRELLIS.2-4B-FP8", os.path.join(models, "visualbruno", "TRELLIS.2-4B-FP8"), log)
    hf_get(py, "visualbruno/dinov3-vitl16-pretrain-lvd1689m",
           os.path.join(models, "facebook", "dinov3-vitl16-pretrain-lvd1689m"), log)
    hf_get(py, "microsoft/TRELLIS-image-large", os.path.join(models, "microsoft", "TRELLIS-image-large"), log,
           files=["ckpts/ss_dec_conv3d_16l8_fp16.*"])
    rv = os.path.join(models, "microsoft", "TRELLIS.2-4B", "reconviagen_pipeline.json")
    if not FAKE and not os.path.exists(rv):
        os.makedirs(os.path.dirname(rv), exist_ok=True)
        shutil.copy2(os.path.join(nodes, "reconviagen_pipeline.json"), rv)
    run([py, "-c", "import torch, triton, cumesh, flex_gemm, o_voxel, nvdiffrast.torch, xformers; print('ok')"], log)
    get_cutout(log, py)
    say("TRELLIS.2 ready: the first model takes about 3 minutes longer once (it tunes itself to the card)", log)


CUTOUT = "ZhengPeng7/BiRefNet"


def get_trellis1(log):
    """TRELLIS 1 (0.142.0): the lighter 3D maker, for cards TRELLIS.2 does not fit. Its Windows version would fetch
    "the newest" PyTorch and, at the first run, the model from a mirror, DINOv2's code from GitHub and the background
    cutter's model: here every one of those comes through the door at a listed version, and the make script points
    the code at the copies on the disk."""
    folder = os.path.join(root(), "trellis1")
    code = os.path.join(folder, "code")
    env = dict(os.environ, UV_CACHE_DIR=os.path.join(folder, ".uv-cache"),
               UV_PYTHON_INSTALL_DIR=os.path.join(folder, ".uv-python"), PYTHONIOENCODING="utf-8")
    uv = uv_exe(log)
    source(T1_PORT, code, log)
    source("IgorAherne/flexicubes-stable-projectorz",
           os.path.join(code, "trellis", "representations", "mesh", "flexicubes"), log)
    source("EasternJournalist/utils3d#trellis1", os.path.join(folder, "utils3d"), log)   # the older state it was written for
    source("facebookresearch/dinov2", os.path.join(folder, "dinov2"), log)
    py = os.path.join(folder, ".venv", "Scripts", "python.exe")
    if not os.path.isfile(py):
        if not FAKE:
            import safe_parts
            say(safe_parts.python(uv, "3.11", env["UV_PYTHON_INSTALL_DIR"], env), log)
        run([uv, "venv", "--python", "3.11", os.path.join(folder, ".venv")], log, cwd=folder, env=env)
    packages(py, "trellis1", log, uv, env)
    # the six ready-made parts lie in the listed source itself (its whl folder), so the commit pins them
    whl = os.path.join(code, "whl")
    run([uv, "pip", "install", "-q", "--no-deps", "--python", py] + [os.path.join(whl, f) for f in T1_PARTS], log, env=env)
    download(T1_DINO, os.path.join(folder, ".torch", "hub", "checkpoints", T1_DINO.rsplit("/", 1)[1]), log)
    download(T1_CUTTER, os.path.join(folder, ".u2net", T1_CUTTER.rsplit("/", 1)[1]), log)
    hf_get(py, "microsoft/TRELLIS-image-large", os.path.join(folder, "models", "TRELLIS-image-large"), log)
    run([py, "-c", "import torch, spconv, kaolin, nvdiffrast, xformers; "
                   "assert torch.cuda.is_available(), 'no CUDA'; print('ok')"], log, cwd=code, env=env)
    say("TRELLIS 1 ready: scripts/trellis1_make.py <picture> <out.glb>", log)


def get_cutout(log, py=None):
    """The model of cutout_birefnet.py. It brings code of its own that runs on this PC, so it comes in at the listed version
    and is looked over in a folder of its own first; only what passed gets the name the script reads (0.140.2)."""
    folder = os.path.join(root(), "trellis2")
    py = py or os.path.join(folder, "venv", "Scripts", "python.exe")
    if not FAKE and not os.path.isfile(py):
        raise RuntimeError("needs %s first: makers.py get trellis2" % TOOLS["trellis2"]["label"])
    new, dest = os.path.join(folder, "birefnet_new"), os.path.join(folder, "birefnet")
    if not FAKE:
        safe_get.rmtree(new)
    try:
        hf_get(py, CUTOUT, new, log, files=["*.py", "*.json", "model.safetensors"])
    except safe_get.Refused:
        safe_get.rmtree(new)
        raise
    if not FAKE:
        safe_get.rmtree(dest)
        os.replace(new, dest)


def uv_exe(log):
    """uv (Astral), which makes SkinTokens' own Python 3.11 inside its folder; installed quietly when missing."""
    found = shutil.which("uv")
    if found or FAKE:
        return found or "uv"
    run([hidden.python_exe(), os.path.join(HERE, "quiet_install.py"), "run", "winget:astral-sh.uv"], log)
    links = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", "uv.exe")
    found = shutil.which("uv") or (links if os.path.isfile(links) else None)
    if not found:
        raise RuntimeError("uv could not be found or installed (winget astral-sh.uv)")
    return found


def get_animate(log):
    """F-446 (0.137.5): the rigging set, exactly as proven from zero on the Build PC on 2026-12-21 (install 4 min,
    the repo's giraffe rigged with 47 bones; a human rigged and given a CMU walk with the public scripts)."""
    folder = os.path.join(root(), "animate")
    st = os.path.join(folder, "SkinTokens")
    env = dict(os.environ, UV_CACHE_DIR=os.path.join(folder, ".uv-cache"),
               UV_PYTHON_INSTALL_DIR=os.path.join(folder, ".uv-python"), HF_HOME=os.path.join(st, ".hf"),
               PYTHONIOENCODING="utf-8")
    uv = uv_exe(log)
    source("VAST-AI-Research/SkinTokens", st, log)
    py = os.path.join(st, ".venv", "Scripts", "python.exe")
    if not os.path.isfile(py):
        if not FAKE:                                     # F-631: looked at before it runs the first time
            import safe_parts
            say(safe_parts.python(uv, "3.11", env["UV_PYTHON_INSTALL_DIR"], env), log)
        run([uv, "venv", "--python", "3.11", os.path.join(st, ".venv")], log, cwd=st, env=env)
    packages(py, "animate", log, uv, env)
    fma = os.path.join(folder, "free-mod-animations")
    source("TefMeister/free-mod-animations", fma, log)
    # flash-attn has no Windows build for the GeForce 50-series: our patch swaps in PyTorch's own attention
    patch = os.path.join(fma, "scripts", "skintokens_windows_patch.py")
    if not FAKE:
        shutil.copy2(patch, os.path.join(st, "skintokens_windows_patch.py"))
    run([py, "skintokens_windows_patch.py"], log, cwd=st, env=env)
    # what its own download.py --model fetches, at the versions we tried
    hf_get(py, "VAST-AI/SkinTokens", st, log, files=["experiments/skin_vae_2_10_32768/last.ckpt",
                                                     "experiments/articulation_xl_quantization_256_token_4/grpo_1400.ckpt"])
    hf_get(py, "Qwen/Qwen3-0.6B", os.path.join(st, "models", "Qwen3-0.6B"), log, leave=["*.bin", "*.safetensors"])
    cmu = os.path.join(folder, "cmu-bvh")
    source("una-dinosauria/cmu-mocap", cmu, log)
    run([py, "-c", "import torch; assert torch.cuda.is_available(), 'no CUDA'; print('ok')"], log, cwd=st, env=env)
    say(f"bones: {st} (demo.py --input <model.glb> --output <rigged.glb> --use_transfer, with HF_HOME={st}\\.hf)", log)
    say(f"moves: {cmu}\\data (2,548 .bvh; frame 1 of each is a T-pose); scripts: {fma}\\scripts", log)


GETTERS = {"animate": get_animate, "comfyui_flux": get_comfyui_flux, "trellis2": get_trellis2, "voices": get_voices,
           "trellis1": get_trellis1,
           "stable_audio": lambda log: get_models_only("stable_audio", log)}


def get(name):
    log = []
    t = TOOLS[name]
    print(f"{t['label']}:", flush=True)
    for need in t["needs"]:
        if not got(need) and not FAKE:
            raise RuntimeError(f"needs {TOOLS[need]['label']} first: makers.py get {need}")
    if not FAKE:
        os.makedirs(root(), exist_ok=True)
    GETTERS[name](log)
    copy_scripts(log)
    if not FAKE:
        open(got_file(name), "w", encoding="utf-8").write(datetime.date.today().isoformat())
    log.append(f"{t['label']}: got")
    return log


def main(a):
    cmd = a[0] if a else "list"
    if cmd == "list":
        r = rows()
        if "--json" in a:
            print(json.dumps(r, indent=1))
        else:
            for x in r:
                print(f"{x['name']:13} {'ON ' if x['on'] else 'off'}  {x['got'] or '-':10} {x['gb']:>3} GB  "
                      f"{x['label']} ({x['makers']}): {x['link']}")
        return 0
    if cmd == "check":
        print("\n".join(check()))
        return 0
    if cmd == "where":
        print(root())
        return 0
    if a[:2] == ["get", "cutout"]:
        log = []
        try:
            get_cutout(log)
            copy_scripts(log)
        except Exception as e:
            print(f"  the picture cut-out: NOT got: {e}")
            return 1
        print("  the picture cut-out: got")
        return 0
    if cmd == "get" and len(a) > 1:
        names = [n for n in TOOLS if is_on(n)] if a[1] == "on" else [a[1]]
        names.sort(key=lambda n: len(TOOLS[n]["needs"]) if n in TOOLS else 0)   # ComfyUI before what needs it
        bad = 0
        for n in names:
            if n not in TOOLS:
                print(f"no maker called {n}; known: {', '.join(TOOLS)}")
                return 2
            try:
                get(n)
                print(f"  {TOOLS[n]['label']}: got")
            except Exception as e:
                print(f"  {TOOLS[n]['label']}: NOT got: {e}")
                bad += 1
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
