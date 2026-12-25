#!/usr/bin/env python3
"""privacy_look_test.py - is a repo public, asked often enough (F-626, 0.141.1), and which files a gh command sends. A made-up
GitHub answer; nothing leaves this PC."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LANES = os.path.dirname(os.path.dirname(HERE))
T = tempfile.mkdtemp(prefix="privacy-look-")
os.environ["LANES_STATE_DIR"], os.environ["LANES_CONFIG"] = os.path.join(T, "state"), os.path.join(T, "none.conf")
sys.path.insert(0, os.path.join(LANES, "tools"))
bad = 0


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(LANES, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(what, ok):
    global bad
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + what)


P, H = load("pg", "tools/privacy-guard.py"), load("ph", "hooks/privacy-hook.py")
R = os.path.join(T, "r")
subprocess.run(["git", "init", "-q", R])
subprocess.run(["git", "-C", R, "remote", "add", "origin", "https://github.com/a/b.git"])
answer, asked, real = ["private"], [], P.hidden.run


def run(cmd, **kw):
    if cmd[0] != "gh":
        return real(cmd, **kw)
    asked.append(1)
    return subprocess.CompletedProcess(cmd, 0 if answer[0] else 1, (answer[0] or "") + "\n", "")


P.hidden.run = run


def age(hours):
    subprocess.run(["git", "-C", R, "config", "lanes.visibilityAt", str(int(time.time() - hours * 3600))])


check("asked once, then remembered", P.visibility(R) == "private" and P.visibility(R) == "private" and len(asked) == 1)
answer[0] = "public"
check("within the day a commit goes by the last answer", P.visibility(R) == "private")
check("a push asks again: made public is seen at once", P.visibility(R, fresh=True) == "public" and P.visibility(R) == "public")
answer[0] = "private"
age(25)
check("after a day it is asked again", P.visibility(R) == "private")
answer[0] = ""
age(1)
check("GitHub silent: a push goes by an answer of today", P.visibility(R, fresh=True) == "private")
age(25)
check("... never by an old one (the strict rules then)", P.visibility(R, fresh=True) == "unknown")
check("... a commit still does, its push asks again", P.visibility(R) == "private")
subprocess.run(["git", "-C", R, "config", "--unset", "lanes.visibilityAt"])
answer[0] = "public"
check("an answer from before 0.141.1 (no date) is asked again", P.visibility(R) == "public")
subprocess.run(["git", "-C", R, "remote", "set-url", "origin", "https://example.org/x.git"])
check("not on GitHub: what was set by hand counts", P.visibility(R) == "public")
check("the push check asks afresh", "visibility(fresh=True)" in open(os.path.join(LANES, "tools", "privacy-guard.py"), encoding="utf-8").read())
check("a repo's own other hooks are handed over to", {"pre-merge-commit", "applypatch-msg", "post-receive"} <= set(P.HOOK_NAMES))

for n in ("my notes.md", "leak.md", "build 1.zip"):
    with open(os.path.join(T, n), "w") as f:
        f.write("x")
for cmd, want in (("gh issue create --body-file 'my notes.md'", {"my notes.md"}), ('gh issue create -F "leak.md"', {"leak.md"}),
                  ('gh api x -F "body=@my notes.md"', {"my notes.md"}), ("gh release upload v1 leak.md#Label", {"leak.md"}),
                  ('gh release upload v1 "build 1.zip#The build"', {"build 1.zip"}), ("gh release upload v1 *.md", {"my notes.md", "leak.md"}),
                  ('gh issue create -t "a title" -b "leak.md is gone"', {"leak.md"}), ("gh issue create -t 'no file here'", set())):
    got = {os.path.basename(p) for p in H.named_files(cmd, T)}
    check("files read for: " + cmd, got == want)
full = os.path.join(T, "my notes.md").replace("\\", "/")
check("a path with spaces is checked as its bare name", H.without_file_paths('gh issue create -F "%s"' % full, T) == 'gh issue create -F "my notes.md"')
print("privacy_look_test: %s" % ("all right" if not bad else "%d wrong" % bad))
sys.exit(1 if bad else 0)
