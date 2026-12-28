"""letgo_test.py - tools/letgo.py (0.133.0): a finished session gives back what it holds on this PC, and only that.

The fault it stops (2026-12-10): a window that had said "safe to close" still held the one-game-at-a-time lock and its
hold on the game's files, and the next window's /lm was refused. Run: python letgo_test.py   (exit 0 = all passed)
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "letgo.py")
fails = 0


def check(what, ok):
    global fails
    fails += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + what)


def world():
    """a state folder with: this window's game lock and hold, another window's sweep lock and hold"""
    t = tempfile.mkdtemp(prefix="lanes-letgo-")
    state = os.path.join(t, "state")
    os.makedirs(os.path.join(state, "clash"))
    os.makedirs(os.path.join(state, "projects-held"))
    with open(os.path.join(t, "lanes.conf"), "w", encoding="utf-8") as f:
        f.write("clash_guard = on\n")

    def lock(job, session, window):
        with open(os.path.join(state, "clash", job + ".lock"), "w", encoding="utf-8") as f:
            f.write("machine = PC1\nsince = 2026-12-10 10:25 +0200\njob = %s\nproject = all\nsession = %s\n%s"
                    % (job, session, ("window = %d\n" % window) if window else ""))

    def hold(project, session, pid):
        with open(os.path.join(state, "projects-held", project + ".json"), "w", encoding="utf-8") as f:
            json.dump({"session": session, "since": 1, "last": 2, "since_iso": "2026-12-10 09:54", "pid": pid}, f)

    lock("live", "mine", 0)                 # as the hook wrote it on 2026-12-10: no window recorded, the session only
    lock("ideas", "", 111)                  # a tool of this window: known by the window only
    lock("gs", "theirs", 222)
    hold("silent-hill-2-remake-vr", "mine", 111)
    hold("visceral-re8-vr", "theirs", 222)
    hold("the-darkness-vr", "someone-gone", 333)
    return t, state


def run(t, state, args=(), game=""):
    env = dict(os.environ, LANES_STATE_DIR=state, LANES_CONFIG=os.path.join(t, "lanes.conf"), LANES_LETGO_SESSION="mine",
               LANES_LETGO_WINDOW="111", LANES_LETGO_GAME=game, LANES_CLASH_WINDOW="111")
    r = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, env=env)
    return r.returncode, r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace")


def left(state):
    return (sorted(os.listdir(os.path.join(state, "clash"))), sorted(os.listdir(os.path.join(state, "projects-held"))))


t, state = world()
code, out = run(t, state, ["--what"])
check("--what names this window's locks and hold and changes nothing",
      code == 0 and "live" in out and "ideas" in out and "silent-hill-2-remake-vr" in out and len(left(state)[0]) == 3)
code, out = run(t, state)
locks, held = left(state)
check("its own game lock (known by session) and tool lock (known by window) are given back", locks == ["gs.lock"])
check("its own hold is given back, other windows' holds stay",
      held == ["the-darkness-vr.json", "visceral-re8-vr.json"])
check("it says what it let go of, in one line", code == 0 and out.count("let go of") == 1 and "gs" not in out)
code, out = run(t, state)
check("a second run finds nothing and says nothing", code == 0 and out.strip() == "")

t, state = world()
code, out = run(t, state, game="SHProto-Win64-Shipping.exe")
locks, held = left(state)
check("with a game still running the game lock stays, and it says why",
      "live.lock" in locks and "still running" in out and "ideas.lock" not in locks)
check("the hold on the files still goes (the first edit takes it again)", "silent-hill-2-remake-vr.json" not in held)

t, state = world()
code, out = run(t, state, ["the-darkness-vr"])
check("a named project's hold goes whoever wrote it (the claim on it was released)",
      "the-darkness-vr.json" not in left(state)[1] and "visceral-re8-vr.json" in left(state)[1])
check("... and what this window holds on ANOTHER project stays, its game lock too (F-572)",
      "silent-hill-2-remake-vr.json" in left(state)[1] and {"live.lock", "ideas.lock"} <= set(left(state)[0]))
code, out = run(t, state, ["silent-hill-2-remake-vr"])
check("the last project of this window takes the game lock with it",
      "silent-hill-2-remake-vr.json" not in left(state)[1] and "live.lock" not in left(state)[0])

# F-733 (2026-12-28): the close-out gave back the release lock while release.sh still ran behind the same window
def program_lock(state, pid):
    with open(os.path.join(state, "clash", "release.lock"), "w", encoding="utf-8") as f:
        f.write("machine = PC1\nsince = 2026-12-28 12:00 +0200\njob = release\nproject = all\nsession = mine\n"
                "window = 111\npid = %d\n" % pid)


t, state = world()
program_lock(state, os.getpid())
code, out = run(t, state)
check("a lock whose own program still runs stays, and it says why (F-733)",
      "release.lock" in left(state)[0] and "still running" in out and "ideas.lock" not in left(state)[0])
gone = subprocess.Popen([sys.executable, "-c", "pass"])
gone.wait()
t, state = world()
program_lock(state, gone.pid)
code, out = run(t, state)
check("once that program has ended the lock is given back like any other", "release.lock" not in left(state)[0])

print("\n%s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
