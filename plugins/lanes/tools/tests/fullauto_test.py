"""fullauto_test.py - /fullauto's run list (0.129.0, 2026-12-03).

In a temp folder: a pretend board with four projects and a saved next prompt for one. Checks the names are matched to
projects (and an unclear one refused with its candidates), the games come one after the other, a game can be left with
its reason, the hand-on prompt is long and filled (handon.py's own check), a run cut off half way is said once at session
start, and the summary has one line per game. No game is launched and no window is opened. Exit 0 = pass."""
import json
import os
import subprocess
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="fullauto-")
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
FA = os.path.join(TOOLS, "fullauto.py")
B = os.path.join(T, "board")
STATE = os.path.join(T, "state")
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def fa(args, conf=None):
    c = conf or CONF
    p = subprocess.run([sys.executable, FA] + args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=dict(os.environ, LANES_CONFIG=c, LANES_CONF=c, LANES_STATE_DIR=STATE))
    return p.returncode, (p.stdout + p.stderr).strip()


os.makedirs(os.path.join(B, "status"))
os.makedirs(os.path.join(B, "next"))
for name in ("the-darkness-vr", "hard-reset-vr", "visceral-re2-vr", "visceral-re3-vr"):
    with open(os.path.join(B, "status", name + ".md"), "w", encoding="utf-8") as f:
        f.write("## %s\n\nOPEN (2026-12-01):\n  [PD] something\n" % name)
with open(os.path.join(B, "next", "hard-reset-vr.md"), "w", encoding="utf-8") as f:
    f.write("# next\n\n## Next session\n\nMODEL: OPUS. GATE: FLAT.\n> Run the shotgun test on the pretend headset.\n\n"
            "## Earlier prompts\n\nold stuff\n")
CONF = os.path.join(T, "lanes.conf")
with open(CONF, "w", encoding="utf-8") as f:
    f.write("fullauto = on\nboard = %s\n" % B.replace("\\", "/"))
OFF = os.path.join(T, "off.conf")
with open(OFF, "w", encoding="utf-8") as f:
    f.write("fullauto = off\nboard = %s\n" % B.replace("\\", "/"))

rc, out = fa(["start", "darkness"], OFF)
check(rc == 3 and "off" in out, "switched off: /fullauto says so and starts nothing")
rc, out = fa(["brief"], OFF)
check(rc == 0 and out == "", "switched off: the session-start line stays silent")

rc, out = fa(["start", "visceral"])
check(rc == 2 and "visceral-re2-vr" in out and "visceral-re3-vr" in out, "an unclear name is refused with its candidates")

rc, out = fa(["start", "darkness,", "hard", "reset"])
check(rc == 0 and "the-darkness-vr, hard-reset-vr" in out, "names matched, in the order given (%s)" % out[:80])
rc, out = fa(["start", "re2"])
check(rc == 2 and "already going" in out, "a second run is refused while one is going")

rc, out = fa(["next"])
check(rc == 0 and out == "NEXT the-darkness-vr", "next gives the first game")
rc, out = fa(["next"])
check(out.startswith("RUNNING the-darkness-vr"), "asked again while it runs, next says it is still running")

rc, out = fa(["stop", "the-darkness-vr", "held by another window"])
check(rc == 0 and "next: hard-reset-vr" in out, "a game can be left with its reason; the next one is named")
rc, out = fa(["next"])
check(out == "NEXT hard-reset-vr", "the run goes on with the next game")

rc, path = fa(["prompt", "hard-reset-vr"])
with open(path.splitlines()[-1], encoding="utf-8") as f:
    prompt = f.read()
check("shotgun test on the pretend headset" in prompt and "game 2 of 2" in prompt and
      "the-darkness-vr stopped (held by another window)" in prompt and "lanes:fullauto" in prompt,
      "the hand-on prompt carries the saved next prompt, the order, the earlier game and the first step")
sys.path.insert(0, TOOLS)
import handon  # noqa: E402
check(handon.prompt_faults(prompt) == [],
      "the prompt passes handon.py's own check (long enough, no unfilled line, the new-window rule): %s"
      % handon.prompt_faults(prompt))
check("~~the-darkness-vr~~ (stopped)" in prompt and "**hard-reset-vr (this window)**" in prompt,
      "the prompt's chain strikes off the earlier game and names this window's (0.146.0)")

# a run cut off: the running game is old
q = json.load(open(os.path.join(STATE, "fullauto-queue.json"), encoding="utf-8"))
q["games"][1]["started"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 10 * 3600))
json.dump(q, open(os.path.join(STATE, "fullauto-queue.json"), "w", encoding="utf-8"))
rc, out = fa(["brief"])
check("stopped half way, at hard-reset-vr" in out and "--continue" in out, "a run cut off half way is said at session start")
rc, out = fa(["brief"])
check(out == "", "... once, not at every start")

rc, out = fa(["done", "hard-reset-vr", "shotgun pump fixed", "--waits", "wear b012"])
check(rc == 0 and "last game" in out, "the last game done: the summary is next")
rc, out = fa(["next"])
check(rc == 1 and "ALL DONE" in out, "next says all done")
rc, out = fa(["summary"])
check("the-darkness-vr: left: held by another window" in out and
      "hard-reset-vr: shotgun pump fixed; waits for you: wear b012" in out, "one line per game at the end")
rc, out = fa(["start", "re2"])
check(rc == 0, "after the summary a new run can start")

# 0.130.0: the earlier run is kept, short names by first letters, the person's notes
runs = os.path.join(STATE, "fullauto-runs")
check(os.path.isdir(runs) and len(os.listdir(runs)) >= 1, "a new start keeps the earlier run in fullauto-runs/")
rc, out = fa(["start", "hr", "--replace"])
check(rc == 0 and "hard-reset-vr" in out, "'hr' finds hard-reset-vr by its first letters")
fa(["next"])
rc, out = fa(["note", "hard reset", "please focus on the shotgun"])
check(rc == 0 and "noted for hard-reset-vr" in out, "a note for the running game is kept")
rc, out = fa(["notes", "hard-reset-vr"])
check("please focus on the shotgun" in out, "the working window reads the note")
rc, out = fa(["notes", "hard-reset-vr"])
check(out == "", "a note is read once")
rc, out = fa(["status"])
check("note " in out and "shotgun" in out, "status shows the notes")

print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
