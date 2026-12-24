"""own_state_test.py - a fixture that takes, gives back or closes out must do it in its own folder (0.138.1).

Found 2026-12-24 in the fix round itself: machine-label-fixture.sh ran `lane-claim.sh release` with this PC's real state
folder, so letgo.py gave back the lock of the window that ran the test (the fix round's own), and the next sweep took it
off GitHub too; its `take` left a hold on a game called "demo". Each fixture runs here with a pretend "real" folder that
holds a lock and a hold of the same session: nothing in it may change.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import hidden  # noqa: E402

FIXTURES = ("machine-label-fixture.sh", "claim-dirty-fixture.sh", "compact-fixture.sh")
SESSION = "own-state-test"
FAILED = 0


def check(ok, what):
    global FAILED
    print("  %s  %s" % ("PASS" if ok else "FAIL", what))
    FAILED += 0 if ok else 1


def bash():
    git = shutil.which("git")
    near = os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe") if git else ""
    return near if os.path.isfile(near) else shutil.which("bash")


def pretend_real(folder):
    now = time.strftime("%Y-%m-%d %H:%M +0000", time.gmtime())
    os.makedirs(os.path.join(folder, "clash"))
    os.makedirs(os.path.join(folder, "projects-held"))
    with open(os.path.join(folder, "clash", "gd.lock"), "w", encoding="utf-8", newline="\n") as f:
        f.write("machine = PC1\nsince = %s\njob = gd\nproject = all\nsession = %s\n" % (now, SESSION))
    with open(os.path.join(folder, "projects-held", "mine.json"), "w", encoding="utf-8") as f:
        f.write('{"session": "%s", "since": %d, "last": %d, "pid": 0}' % (SESSION, time.time(), time.time()))


def content(folder):
    return sorted(os.path.join(sub, n) for sub in ("clash", "projects-held") for n in os.listdir(os.path.join(folder, sub)))


def main():
    top = tempfile.mkdtemp(prefix="lanes-own-state-")
    runs = []
    try:
        for name in FIXTURES:
            real = os.path.join(top, name)
            pretend_real(real)
            env = dict(os.environ, LANES_STATE_DIR=real, CLAUDE_CODE_SESSION_ID=SESSION, LANES_LETGO_GAME="")
            runs.append((name, real, hidden.Popen([bash(), os.path.join(HERE, name)], env=env,
                                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
        for name, real, p in runs:
            check(p.wait() == 0, "%s passes with a settings folder that is not this PC's" % name)
            got = content(real)
            check(got == [os.path.join("clash", "gd.lock"), os.path.join("projects-held", "mine.json")],
                  "%s leaves the real folder's locks and holds alone%s" % (name, "" if len(got) == 2 else " (now: %s)" % got))
    finally:
        shutil.rmtree(top, ignore_errors=True)
    print("own_state_test: %s" % ("all passed" if not FAILED else "%d FAILED" % FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
