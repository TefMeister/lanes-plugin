"""makers_test.py - the free local AI makers (0.136.0): the list, the warnings, the links, the scripts, a dry install.

Runs makers.py in its fake mode (LANES_MAKERS_FAKE=1: every step said, none done) in a throwaway folder."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import hidden  # noqa: E402

fails = []


def check(cond, what):
    if not cond:
        fails.append(what)


tmp = tempfile.mkdtemp(prefix="lanes-makers-")
env = dict(os.environ, LANES_MAKERS_DIR=os.path.join(tmp, "makers"), LANES_MAKERS_FAKE="1",
           LANES_MAKERS_GPU="NVIDIA GeForce 5080,16303,12.0", LANES_CONFIG=os.path.join(tmp, "lanes.conf"),
           PYTHONIOENCODING="utf-8")
open(env["LANES_CONFIG"], "w").close()


def run(*args):
    r = hidden.run([sys.executable, os.path.join(TOOLS, "makers.py")] + list(args), env=env, capture_output=True,
                   text=True, encoding="utf-8", errors="replace", timeout=120)
    return r.returncode, r.stdout + r.stderr


import makers  # noqa: E402

# 1. every maker says what it is, who made it, links to it, and warns
for name, t in makers.TOOLS.items():
    for field in ("label", "makers", "links", "what", "warning", "gb", "needs", "vram_gb"):
        check(field in t, f"{name}: no {field}")
    check(all(l.startswith("https://") for l in t["links"]), f"{name}: a link that is not https")
    for need in t["needs"]:
        check(need in makers.TOOLS, f"{name}: needs unknown {need}")
check("24 GB" in makers.TOOLS["trellis2"]["warning"], "TRELLIS.2's warning does not say 24 GB")
check("MakitaToki" in makers.TOOLS["trellis2"]["makers"], "TRELLIS.2 does not credit MakitaToki")
check(any("trellis2-blackwell-wheels" in l for l in makers.TOOLS["trellis2"]["links"]), "no link to the rebuilt parts")
check("hunyuan3d" not in makers.TOOLS, "Hunyuan3D is offered again: it was taken out for its licence (2026-12-14)")

# 2. each is an extra, with its warning in what setup shows
import features  # noqa: E402
for name in makers.TOOLS:
    f = features.FEATURES.get(makers.feature_name(name))
    check(f is not None, f"{name}: not an extra")
    if f:
        check(f["set"] == "makers" and "Warning:" in f["what"], f"{name}: extra without its set or warning")

# 3. list --json and check
code, out = run("list", "--json")
check(code == 0, "list --json failed")
try:
    rows = json.loads(out[out.index("["):])
    check({r["name"] for r in rows} == set(makers.TOOLS), "list --json does not list every maker")
except ValueError:
    fails.append("list --json is not JSON")
code, out = run("check")
check(code == 0 and "GeForce 5080" in out and "rebuilt parts" in out, "check does not name the card and the rebuilt parts")

# 4. a dry install of each says its steps and does nothing
for name in makers.TOOLS:
    code, out = run("get", name)
    check(code == 0, f"get {name} (fake) failed: {out[-300:]}")
    check("would" in out, f"get {name} (fake) said no steps")
check(not os.path.exists(os.path.join(tmp, "makers", "trellis2")), "the fake install made folders")
code, out = run("get", "trellis2")
check("GeForce 50-series parts" in out and "tiled" in out, "TRELLIS.2's install does not fetch the rebuilt parts or patch")
lock = open(os.path.join(TOOLS, "locks", "trellis2.txt"), encoding="utf-8").read()
check("tools/locks/trellis2.txt" in out and "\ntransformers==4.57.1 " in lock,
      "TRELLIS.2's install does not pin transformers 4.57.1")
code, out = run("get", "voices")
lock = open(os.path.join(TOOLS, "locks", "voices.txt"), encoding="utf-8").read()
check("tools/locks/voices.txt" in out and "\nchatterbox-tts==" in lock and "\ntorch==2.7.0" in lock and "\nkernels==" not in lock,
      "voices: not the set that works (Chatterbox beside torch 2.7, without `kernels`)")
with open(os.path.join(TOOLS, "makers", "scripts", "say.py"), encoding="utf-8") as f:
    say = f.read()
check("hexgrad/Kokoro-82M" in out and "ResembleAI/chatterbox" in out and "from_pretrained" not in say and "HF_HUB_OFFLINE" in say,
      "voices: the models come in with the install at the listed version; the script itself fetches nothing")

# 5. the shipped scripts carry no PC's drive letters or home folders
sdir = os.path.join(TOOLS, "makers", "scripts")
for f in os.listdir(sdir):
    if f.endswith(".py"):
        body = open(os.path.join(sdir, f), encoding="utf-8").read()
        for bad in ("D:\\", "D:/", "C:\\Users", "/c/Users", "D-drive"):
            check(bad not in body, f"scripts/{f} has a fixed path ({bad})")

# 5b. they are COPIED out of Lanes, so none may lean on a file that stays behind; and none runs a stranger's code unpinned (0.140.2)
import ast  # noqa: E402
import re  # noqa: E402
stays = {f[:-3] for f in os.listdir(TOOLS) if f.endswith(".py")}
for f in sorted(os.listdir(sdir)):
    if f.endswith(".py"):
        body = open(os.path.join(sdir, f), encoding="utf-8").read()
        named = {n.split(".")[0] for x in ast.walk(ast.parse(body)) if isinstance(x, (ast.Import, ast.ImportFrom))
                 for n in ([a.name for a in x.names] if isinstance(x, ast.Import) else [x.module or ""])}
        check(not (named & stays - {g[:-3] for g in os.listdir(sdir)}), f"scripts/{f} needs {sorted(named & stays)}, which is not copied with it")
        for m in re.finditer(r"trust_remote_code=True", body):
            check("local_files_only=True" in body[m.end():m.end() + 40], f"scripts/{f} runs a model's own code from the internet")

# 6. the side-view rule (0.137.0): its skill, its four scripts, and pic_check judging three made-up pictures
for f in ("pic_check.py", "model_check.py", "flat_start.py", "comfy_img2img.py", "make_pictures.py", "erase_parts.py", "clean_glb.py", "prep_alpha.py", "split_glb.py", "cutout_birefnet.py", "swap_paint.py", "slim_game.py"):
    check(os.path.exists(os.path.join(sdir, f)), f"scripts/{f} missing (the side-view rule)")
skill = os.path.join(os.path.dirname(TOOLS), "skills", "game-assets", "SKILL.md")
check(os.path.exists(skill) and "side view" in open(skill, encoding="utf-8").read(), "skills/game-assets missing")
try:
    import numpy as np
    import cv2  # noqa: F401  (pic_check needs OpenCV; the trellis2 Python has it, a bare Python may not)
    from PIL import Image, ImageFilter
    rng = np.random.default_rng(1)

    def picture(w, h, blur=0):
        a = np.full((768, 1344, 3), 255, np.uint8)
        y, x = (768 - h) // 2, (1344 - w) // 2
        a[y:y + h, x:x + w] = rng.integers(20, 120, (h, w, 3), dtype=np.uint8)   # a detailed dark object
        im = Image.fromarray(a)
        p = os.path.join(tmp, f"pic_{w}_{h}_{blur}.png")
        (im.filter(ImageFilter.GaussianBlur(blur)) if blur else im).save(p)
        return p
    flat, fat, soft = picture(1100, 300), picture(700, 400), picture(1100, 300, blur=12)
    r = hidden.run([sys.executable, os.path.join(sdir, "pic_check.py"), "longgun", flat, fat, soft],
                   capture_output=True, text=True, env=env)
    lines = r.stdout.splitlines()
    check(len(lines) == 3 and lines[0].startswith("PASS"), "pic_check fails a flat, sharp, long gun: " + r.stdout[-300:])
    check(len(lines) == 3 and lines[1].startswith("FAIL") and "thick" in lines[1], "pic_check passes a fat gun")
    check(len(lines) == 3 and lines[2].startswith("FAIL") and "soft" in lines[2], "pic_check passes a blurred one")
except ImportError:
    print("makers_test: OpenCV not in this Python, pic_check's run skipped")

if fails:
    print("makers_test: FAILED\n  " + "\n  ".join(fails))
    sys.exit(1)
print(f"makers_test: all passed ({len(makers.TOOLS)} makers)")
