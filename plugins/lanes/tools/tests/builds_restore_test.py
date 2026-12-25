#!/usr/bin/env python3
"""builds_restore_test.py - putting a build back never deletes what no build holds (F-638, 0.141.1), and a parcel's label never
reaches another folder (F-639). Temp folders only; GitHub is a stand-in."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace

T = tempfile.mkdtemp(prefix="restore-")
os.environ["LANES_STATE_DIR"], os.environ["LANES_CONFIG"] = os.path.join(T, "state"), os.path.join(T, "lanes.conf")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import builds as B  # noqa: E402
import parcel as P  # noqa: E402

bad = 0


def check(what, ok):
    global bad
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + what)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


def get(path):
    return open(path).read() if os.path.isfile(path) else None


def stops(f, *a):
    try:
        f(*a)
    except SystemExit as e:
        return str(e.code)
    return ""


sha = lambda text: hashlib.sha256(text.encode()).hexdigest()
ROOT, APP = os.path.join(T, "builds"), os.path.join(T, "game")
put(os.path.join(T, "lanes.conf"), "builds = %s\n" % ROOT.replace("\\", "/"))
CONF = "series = 1.0.0\napp = %s\nours = mods\nours = mod.dll\nours =\nskip = *.log\nskip = mods/state/*\n" % APP.replace("\\", "/")
put(os.path.join(ROOT, "g", "PROJECT.conf"), CONF)
OLD = os.path.join(ROOT, "g", "v1.0.0-b001 - first")
put(os.path.join(OLD, "mod.dll"), "one"), put(os.path.join(OLD, "mods", "a.txt"), "a1")
put(os.path.join(OLD, "MANIFEST.sha256"), "%s  mod.dll\n%s  mods/a.txt\n" % (sha("one"), sha("a1")))
for rel, text in (("game.exe", "game"), ("mod.dll", "two"), ("mods/a.txt", "a2"), ("mods/new/b.txt", "b"),
                  ("mods/run.log", "a long log"), ("mods/state/my-settings.json", "hours of tuning")):
    put(os.path.join(APP, rel), text)

conf = B.read_project(ROOT, "g")
check("an empty `ours =` does not mean the whole game folder", conf["ours"] == ["mods", "mod.dll"])
B.builds_root, B.pull, B.remote_slug = lambda: ROOT, lambda root: None, lambda root: "a/b"
B.closest = lambda *a: (1, "b001", 0)
B.vanilla = SimpleNamespace(put_back=lambda *a, **k: ([], []))
ask = SimpleNamespace(project="g", number=1, yes=True, force_missing=False, why="")
B.cmd_restore(ask)
check("the build is back", get(os.path.join(APP, "mod.dll")) == "one" and get(os.path.join(APP, "mods/a.txt")) == "a1")
check("what the newer build added is gone, its empty folder too", not os.path.exists(os.path.join(APP, "mods", "new")))
check("saved settings and logs, which no build holds, are still there", get(os.path.join(APP, "mods/state/my-settings.json")) == "hours of tuning"
      and get(os.path.join(APP, "mods/run.log")) == "a long log")
check("the game itself is untouched", get(os.path.join(APP, "game.exe")) == "game")

for entry in ("..", "../other", "C:/Windows", "/", "mods/../..", "~/x", "."):
    put(os.path.join(ROOT, "g", "PROJECT.conf"), CONF + "ours = %s\n" % entry)
    check("`ours = %s` is refused" % entry, "not a place inside" in stops(B.read_project, ROOT, "g"))
put(os.path.join(ROOT, "g", "PROJECT.conf"), CONF)

BIG = os.path.join(OLD, "big.bin")
put(BIG + B.RELEASE_STUB, "big")
put(os.path.join(OLD, "MANIFEST.sha256"), "%s  mod.dll\n%s  mods/a.txt\n%s  big.bin\n" % (sha("one"), sha("a1"), sha("the big file")))
fetched = ["something else"]
B.hidden = SimpleNamespace(run=lambda cmd, **k: put(BIG, fetched[0]) if cmd[:3] == ["gh", "release", "download"] else None)
check("a big file from GitHub that is not the one saved stops the restore", "stopped" in stops(B.cmd_restore, ask) and not os.path.exists(BIG))
fetched[0] = "the big file"
check("... the right one goes in", not stops(B.cmd_restore, ask) and get(os.path.join(APP, "big.bin")) == "the big file")
put(os.path.join(OLD, "MANIFEST.sha256"), "%s  ../outside.txt\n" % sha("x"))
check("a file list that points outside the game folder is refused", "outside the app folder" in stops(B.cmd_restore, ask))

# ----- F-639: the Keeper side of a hand-over
HOME, BOX = os.path.join(T, "clones"), {k: os.path.join(T, "box", k) for k in ("outbox", "receipts", "done")}
for d in [HOME] + list(BOX.values()):
    os.makedirs(d)
SRC, HUB = os.path.join(T, "src"), os.path.join(T, "hub.git")
g = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null"] + list(a),
                              capture_output=True, text=True).stdout.strip()
g("init", "-q", "-b", "main", SRC), g("init", "-q", "--bare", "-b", "main", HUB), g("-C", SRC, "commit", "-q", "--allow-empty", "-m", "one")
P.root, P.conf, said = lambda: HOME, dict, {}
real_receipt = P.receipt


def receipt(f, d, state, why="", **more):
    said[d["id"]] = (state, why)


P.receipt = receipt


def parcel(pid, repo, branch="main"):
    label = os.path.join(BOX["outbox"], pid + ".json")
    bundle = label[:-5] + ".bundle"
    g("-C", SRC, "bundle", "create", bundle, "main")
    d = {"id": pid, "repo": repo, "branch": branch, "tip": g("-C", SRC, "rev-parse", "main"), "new": True, "remote": HUB,
         "bytes": os.path.getsize(bundle), "sha256": P.sha256(bundle)}
    put(label, json.dumps(d))
    return P.receive_one(label, d, BOX)


put(os.path.join(HOME, "thesis", "years-of-work.txt"), "precious")
parcel("p1", "thesis")
check("a folder of that name that is no project copy is left alone", get(os.path.join(HOME, "thesis", "years-of-work.txt")) == "precious"
      and said["p1"][0] == P.REFUSED)
put(os.path.join(T, "outside", "keep.txt"), "keep")
for n, name in enumerate(("..", "../outside", os.path.join(T, "outside"), "", ".git", "a/b")):
    parcel("q%d" % n, name)
    check("a label naming %r is refused" % (name if len(name) < 20 else "a full path"), said["q%d" % n][0] == P.REFUSED)
check("... and nothing outside was touched", get(os.path.join(T, "outside", "keep.txt")) == "keep")
parcel("p2", "fine-name", "--upload-pack=x")
check("a branch that is really an option is refused", said["p2"][0] == P.REFUSED)
os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0="/dev/null")
check("a new project still arrives", parcel("p3", "brand-new_2.vr") == 0 and said["p3"][0] == P.ON_GITHUB
      and g("--git-dir", HUB, "rev-list", "--count", "main") == "1")
print("builds_restore_test: %s" % ("all right" if not bad else "%d wrong" % bad))
sys.exit(1 if bad else 0)
