"""parcel_sides_test.py - a step saved in a side root (<root>-pd) is handed over and counted (0.135.2, F-065, F-083).

2026-11-18 and 2026-11-26, Build PC: a /pd session saved its step in github-backups-pd; `parcel.py send <project>`
answered "no saved step that is not on GitHub already" and the light line said everything was on GitHub. In a temp
folder: a pretend GitHub (bare repo), the main copy level with it, the -pd copy one step ahead. Checks: light names the
-pd copy as saved but not handed over; send hands that copy over and the background upload pushes from it. Exit 0 =
pass."""
import os
import subprocess
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="parcel-sides-")
HERE = os.path.dirname(os.path.abspath(__file__))
PARCEL = os.path.join(os.path.dirname(HERE), "parcel.py")
fails = 0
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid", LANES_STATE_DIR=os.path.join(T, "state"))


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


def sh(args, cwd=None, env=ENV):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


root, side, bare = os.path.join(T, "gb"), os.path.join(T, "gb-pd"), os.path.join(T, "proj.git")
os.makedirs(root)
os.makedirs(side)
sh(["git", "init", "-q", "--bare", "-b", "main", bare])
sh(["git", "clone", "-q", bare, os.path.join(root, "proj")])
sh(["git", "-C", os.path.join(root, "proj"), "commit", "-q", "--allow-empty", "-m", "start"])
sh(["git", "-C", os.path.join(root, "proj"), "push", "-q", "-u", "origin", "main"])
sh(["git", "clone", "-q", bare, os.path.join(side, "proj")])
sh(["git", "-C", os.path.join(side, "proj"), "commit", "-q", "--allow-empty", "-m", "a /pd step"])
conf = os.path.join(T, "lanes.conf")
with open(conf, "w", encoding="utf-8") as fh:
    fh.write("root = %s\nkeeper_mode = this_pc\n" % root.replace("\\", "/"))
env = dict(ENV, LANES_CONFIG=conf)

rc, out = sh([sys.executable, PARCEL, "light"], env=env)
check("proj (in gb-pd)" in out and "saved but not handed over" in out,
      "light names the side root's step as saved but not handed over (%s)" % out.splitlines()[0][:120])
rc, out = sh([sys.executable, PARCEL, "send", "proj"], env=env)
check(rc == 0 and "handed over, 1 step" in out, "send finds the step in the side root (%s)" % out[:120])
for _ in range(60):
    _, n = sh(["git", "--git-dir", bare, "rev-list", "--count", "main"])
    if n.strip() == "2":
        break
    time.sleep(0.5)
check(n.strip() == "2", "the background upload pushed the side root's step to GitHub")
print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
