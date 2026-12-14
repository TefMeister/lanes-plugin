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
check("transformers==4.57.1" in out, "TRELLIS.2's install does not pin transformers 4.57.1")
code, out = run("get", "voices")
check("--no-deps chatterbox-tts" in out and "uninstall" in out, "voices: Chatterbox not installed without its pins")

# 5. the shipped scripts carry no PC's drive letters or home folders
sdir = os.path.join(TOOLS, "makers", "scripts")
for f in os.listdir(sdir):
    if f.endswith(".py"):
        body = open(os.path.join(sdir, f), encoding="utf-8").read()
        for bad in ("D:\\", "D:/", "C:\\Users", "/c/Users", "D-drive"):
            check(bad not in body, f"scripts/{f} has a fixed path ({bad})")

if fails:
    print("makers_test: FAILED\n  " + "\n  ".join(fails))
    sys.exit(1)
print(f"makers_test: all passed ({len(makers.TOOLS)} makers)")
