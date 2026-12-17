"""parcel_note_only_test.py - `send <project> --note` with nothing left to upload still hands the sentence to the
Keeper (0.137.2, F-469).

2026-12-17, Build PC: a /pd session had pushed its steps itself; `parcel.py send <project> --note "..."` answered
"no saved step that is not on GitHub already" and dropped the front-page sentence, so the close-out box kept asking
for a hand-over that could not be made. In a temp folder: a pretend GitHub (bare repo) and a copy level with it.
Checks: send with a note says the note was handed over and leaves an "on GitHub" receipt carrying the note (what the
Keeper reads); send without a note still says nothing to do and leaves no receipt. Exit 0 = pass."""
import glob
import json
import os
import subprocess
import sys
import tempfile

T = tempfile.mkdtemp(prefix="parcel-note-")
HERE = os.path.dirname(os.path.abspath(__file__))
PARCEL = os.path.join(os.path.dirname(HERE), "parcel.py")
fails = 0
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass
STATE = os.path.join(T, "state")
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid", LANES_STATE_DIR=STATE, PARCEL_NO_WAKE="1")


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


def sh(args, cwd=None, env=ENV):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def receipts():
    out = []
    for p in glob.glob(os.path.join(STATE, "**", "receipts", "*.json"), recursive=True):
        with open(p, encoding="utf-8") as fh:
            out.append(json.load(fh))
    return out


root, bare = os.path.join(T, "gb"), os.path.join(T, "proj.git")
os.makedirs(root)
sh(["git", "init", "-q", "--bare", "-b", "main", bare])
sh(["git", "clone", "-q", bare, os.path.join(root, "proj")])
sh(["git", "-C", os.path.join(root, "proj"), "commit", "-q", "--allow-empty", "-m", "start"])
sh(["git", "-C", os.path.join(root, "proj"), "push", "-q", "-u", "origin", "main"])
conf = os.path.join(T, "lanes.conf")
with open(conf, "w", encoding="utf-8") as fh:
    fh.write("root = %s\nkeeper_mode = this_pc\n" % root.replace("\\", "/"))
env = dict(ENV, LANES_CONFIG=conf)

rc, out = sh([sys.executable, PARCEL, "send", "proj"], env=env)
check(rc == 0 and "no saved step" in out and not receipts(), "no note, nothing to upload: nothing to do (%s)" % out[:100])
rc, out = sh([sys.executable, PARCEL, "send", "proj", "--note", "The proj thing works now."], env=env)
r = [x for x in receipts() if x.get("repo") == "proj"]
check(rc == 0 and "note" in out.lower() and "handed" in out.lower(), "a note with nothing to upload is handed over (%s)" % out[:120])
check(len(r) == 1 and r[0].get("status") == "on GitHub" and r[0].get("note") == "The proj thing works now.",
      "an 'on GitHub' receipt carries the note for the Keeper (%s)" % (r[0] if r else "none"))
rc, out = sh([sys.executable, PARCEL, "send", "proj", "--note", "The proj thing works now."], env=env)
check(len([x for x in receipts() if x.get("repo") == "proj"]) == 1, "the same note twice is handed over once (%s)" % out[:100])
print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
