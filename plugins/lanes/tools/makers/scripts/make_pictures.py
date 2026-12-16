"""Make many pictures of one thing with the side-view prompt, check them all, show only what passed (Lanes 0.137.0,
skills/game-assets: "describe the parts in order", "make many, keep few").
Usage: python make_pictures.py <folder> <name> <kind> "<what, one single ...>" "<parts in order, with counts>"
                               "<materials and colours>" [--count 10] [--seed 1]
kind = longgun | handgun | prop | person. ComfyUI must be open. Writes <folder>/<name>/<name>_<n>.png (+ recipe),
<name>_sheet.png (every picture, failed ones marked), <name>_passed.png (the passed ones, numbered as in the folder)
and <name>_checks.txt; frees ComfyUI's memory at the end. A picture already there is kept and only checked again.
Then look at the passed ones (count the parts) and pick."""
import json, os, shutil, subprocess, sys, time, urllib.request
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _where  # noqa: E402
# pic_check needs OpenCV: the trellis2 Python has it
CHECK_PY = os.path.join(_where.TRELLIS2, "venv", "Scripts", "python.exe")
CHECK_PY = CHECK_PY if os.path.exists(CHECK_PY) else sys.executable
CAMERA = {
    "longgun": ("video game weapon concept art, seen exactly from the side, flat profile view, orthographic, the camera "
                "level with the weapon, the muzzle pointing right, the whole weapon visible with space around it, plain "
                "white background, even studio lighting", 1344, 768),
    "handgun": ("video game weapon concept art, seen exactly from the side, flat profile view, orthographic, the camera "
                "level with the weapon, the muzzle pointing right, the whole weapon visible with space around it, plain "
                "white background, even studio lighting", 1024, 1024),
    "person": ("video game character, full body standing in A-pose with arms slightly away from the body, empty hands, "
               "front view, the whole figure in frame from head to feet, plain white background, soft even lighting, "
               "no shadow on the floor", 1024, 1024),
    "prop": ("video game prop, one single object standing on its own, seen from the front and slightly above, the whole "
             "object in frame with space around it, plain white background, soft even lighting, no shadow on the floor",
             1024, 1024),
}

args = [a for a in sys.argv[1:]]
opt = {}
for k in ("--count", "--seed"):
    if k in args:
        i = args.index(k); opt[k] = int(args[i + 1]); del args[i:i + 2]
folder, name, kind, what, parts, looks = args[:6]
count, seed0 = opt.get("--count", 10), opt.get("--seed", 1)
cam, W, H = CAMERA[kind]
prompt = f"{what}, one solid connected object, every part firmly attached to the body, {parts}, {looks}, {cam}"   # "connected": Tefa 2026-12-16, a stray dot by a grip
out = os.path.join(folder, name)
os.makedirs(out, exist_ok=True)


def find(fn):
    for root in (os.path.expandvars(os.path.join("%LOCALAPPDATA%", "Comfy-Desktop")),
                 os.path.join(os.path.expanduser("~"), "Documents", "ComfyUI")):
        for r, _, fs in os.walk(root):
            if fn in fs:
                return os.path.join(r, fn)


made = []
for i in range(count):
    seed = seed0 + i
    dst = os.path.join(out, f"{name}_{i + 1}.png")
    if os.path.exists(dst):          # made before: kept, only checked again (a re-run is a re-check)
        made.append(dst); continue
    r = subprocess.run([sys.executable, os.path.join(HERE, "comfy_gen.py"), prompt, "mp_" + name, str(seed), str(W), str(H)],
                       capture_output=True, text=True).stdout
    line = [l for l in r.splitlines() if l.startswith("OUT")]
    if not line:
        print("picture failed", seed, r[-300:], flush=True); continue
    fn = [w for w in line[0].split() if w.endswith(".png")][0]
    dst = os.path.join(out, f"{name}_{i + 1}.png")
    shutil.copy(find(fn), dst)
    with open(dst[:-4] + ".recipe.json", "w", encoding="utf-8") as f:
        json.dump({"made_by": "ComfyUI FLUX.1 schnell fp8", "tool": "make_pictures.py / comfy_gen.py", "prompt": prompt,
                   "seed": seed, "steps": 4, "width": W, "height": H, "kind": kind, "date": time.strftime("%Y-%m-%d")},
                  f, indent=1)
    made.append(dst)
    print(f"{i + 1}/{count}", flush=True)

try:     # free the picture maker's memory: the 3D step after this needs it (a 32 GB PC runs out otherwise)
    urllib.request.urlopen(urllib.request.Request(_where.comfy_url() + "/free", headers={"Content-Type": "application/json"},
                                                  data=b'{"unload_models":true,"free_memory":true}'), timeout=10)
except (Exception, SystemExit):   # ComfyUI already closed: nothing to free
    pass

r = subprocess.run([CHECK_PY, os.path.join(HERE, "pic_check.py"), kind] + made, capture_output=True, text=True)
checks = r.stdout.strip().splitlines()
open(os.path.join(out, name + "_checks.txt"), "w", encoding="utf-8").write(prompt + "\n\n" + "\n".join(checks) + "\n")
verdict = {f: next((l for l in checks if l[5:].startswith(f + "  ")), "FAIL ? ?") for f in made}   # paths may hold spaces
passed = {f for f, l in verdict.items() if l.startswith("PASS")}


def sheet(files, path, mark):
    tw = 512 if W <= H else int(512 * W / H)
    cols = 4 if W <= H else 3
    rows = max(1, (len(files) + cols - 1) // cols)
    im = Image.new("RGB", (tw * cols, (512 + 34) * rows), (25, 25, 25))
    d = ImageDraw.Draw(im)
    for k, f in enumerate(files):
        x, y = (k % cols) * tw, (k // cols) * (512 + 34)
        pic = Image.open(f).convert("RGB").resize((tw, 512))
        ok = f in passed
        if mark and not ok:
            pic = Image.blend(pic, Image.new("RGB", pic.size, (40, 0, 0)), 0.55)
        im.paste(pic, (x, y + 34))
        n = os.path.basename(f)[len(name) + 1:-4]
        why = "" if ok else "  " + verdict[f][5 + len(f):].split()[0]
        d.text((x + 10, y + 8), n + why, fill=(120, 255, 120) if ok else (255, 110, 110))
    im.save(path)


sheet(made, os.path.join(out, name + "_sheet.png"), True)
good = [f for f in made if f in passed]
if good:
    sheet(good, os.path.join(out, name + "_passed.png"), False)
print(f"PASSED {len(good)} of {len(made)}: " + " ".join(os.path.basename(f)[len(name) + 1:-4] for f in good), flush=True)
print("SHEET", os.path.join(out, name + "_passed.png" if good else name + "_sheet.png"), flush=True)
