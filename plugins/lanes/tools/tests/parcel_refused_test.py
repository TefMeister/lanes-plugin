"""parcel_refused_test.py - a refused hand-over whose work reached GitHub another way is put away (0.143.1; F-697, F-704,
F-708).

2026-12-26, Build PC: a step was refused (GitHub had newer ones), its own window pulled, which gave the step a new number,
and pushed it. The refusal went on being printed at every session start for two days. In a temp folder: a pretend GitHub
(bare repo), two copies. Checks: refused and really missing stays said; the same change under a new number, and the same
step itself, are answered "on GitHub" and put away; a merge that carries more is not passed over. Exit 0 = pass."""
import json
import os
import subprocess
import sys
import tempfile

T = tempfile.mkdtemp(prefix="parcel-refused-")
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
PARCEL = os.path.join(TOOLS, "parcel.py")
fails = 0
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass
STATE = os.path.join(T, "state")
CONF = os.path.join(T, "lanes.conf")
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid", LANES_STATE_DIR=STATE, LANES_CONFIG=CONF, LANES_CONF=CONF)
ROOT, OTHER, BARE = os.path.join(T, "gb"), os.path.join(T, "other"), os.path.join(T, "proj.git")
MINE = os.path.join(ROOT, "proj")
os.makedirs(ROOT)
with open(CONF, "w", encoding="utf-8") as fh:
    fh.write("root = %s\nkeeper_mode = this_pc\nkeeper = on\n" % ROOT.replace("\\", "/"))


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


def sh(*args):
    p = subprocess.run(args, env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def step(repo, name, text):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
        f.write(text)
    sh("git", "-C", repo, "add", name)
    sh("git", "-C", repo, "commit", "-q", "-m", name)
    return sh("git", "-C", repo, "rev-parse", "HEAD")[1]


def refused(pid, tip):
    """a hand-over of this step that was answered "refused", as the background upload leaves it"""
    d = {"id": pid, "repo": "proj", "branch": "main", "tip": tip, "steps": 1, "sent": "2026-12-26 06:52:00",
         "path": MINE, "direct": True, "from": ""}
    for kind, more in (("outbox", {}), ("receipts", {"status": "refused", "why": "non-fast-forward", "when": "2026-12-26"})):
        folder = os.path.join(STATE, "parcels", kind)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, pid + ".json"), "w", encoding="utf-8") as f:
            json.dump(dict(d, **more), f)


def receipt(pid):
    with open(os.path.join(STATE, "parcels", "receipts", pid + ".json"), encoding="utf-8") as f:
        return json.load(f)


def waits(pid):
    return os.path.isfile(os.path.join(STATE, "parcels", "outbox", pid + ".json"))


sh("git", "init", "-q", "--bare", "-b", "main", BARE)
sh("git", "clone", "-q", BARE, MINE)
step(MINE, "start.txt", "start\n")
sh("git", "-C", MINE, "push", "-q", "-u", "origin", "main")
sh("git", "clone", "-q", BARE, OTHER)

step(OTHER, "theirs.txt", "theirs\n")
sh("git", "-C", OTHER, "push", "-q")
old = step(MINE, "ideas.txt", "seven ideas\n")
refused("one", old)
rc, out = sh(sys.executable, PARCEL, "status")
check(rc == 1 and "REFUSED" in out and waits("one"), "refused and really missing on GitHub: it is said (%s)" % out[:90])

sh("git", "-C", MINE, "pull", "-q", "--rebase")
sh("git", "-C", MINE, "push", "-q")
new = sh("git", "-C", MINE, "rev-parse", "HEAD")[1]
rc, out = sh(sys.executable, PARCEL, "status")
check(new != old and rc == 0 and "REFUSED" not in out, "pulled and pushed under a new number: no longer said (%s)" % out[:90])
check(not waits("one") and receipt("one")["status"] == "on GitHub", "... answered and put away")

tip = step(MINE, "more.txt", "more\n")
refused("two", tip)
sh("git", "-C", MINE, "push", "-q")
rc, out = sh(sys.executable, os.path.join(TOOLS, "keeper.py"), "brief")
check("WAS REFUSED" not in out and not waits("two"), "the same step on GitHub: the start lines are quiet too (%s)" % out[:90])

sh("git", "-C", MINE, "checkout", "-q", "-b", "side", "HEAD~1")
step(MINE, "side.txt", "side\n")
sh("git", "-C", MINE, "checkout", "-q", "main")
sh("git", "-C", MINE, "merge", "-q", "--no-ff", "--no-commit", "side")
merged = step(MINE, "only-in-the-merge.txt", "x\n")
sh("git", "-C", OTHER, "pull", "-q")
step(OTHER, "side.txt", "side\n")
sh("git", "-C", OTHER, "push", "-q")
refused("three", merged)
rc, out = sh(sys.executable, os.path.join(TOOLS, "keeper.py"), "brief")
check("WAS REFUSED" in out and waits("three"), "a merge that carries more than GitHub has is still said")
print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
