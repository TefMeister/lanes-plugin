"""gentle_test.py - heavy background work steps aside for a running game (tools/gentle.py, F-523). Exit 0 = pass."""
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
os.environ.pop("LANES_GENTLE", None)
import gentle  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


t0 = time.time()
check(gentle.wait_for_game("the test", 5, look=lambda: "") == "" and time.time() - t0 < 1, "no game: no wait")
left = [3]


def closing():
    left[0] -= 1
    return "game.exe" if left[0] > 0 else ""


check(gentle.wait_for_game("the test", 5, look=closing, every_s=0.05) == "", "a game that closes: the work goes on then")
t0 = time.time()
check(gentle.wait_for_game("the test", 0.3, look=lambda: "game.exe", every_s=0.05) == "game.exe" and time.time() - t0 < 2,
      "a game that stays: the wait ends, and it is known the game still runs")
check(gentle.wait_for_game("the test", 0, look=lambda: "game.exe") == "game.exe", "a wait of 0 never waits")

SHOW = ("import ctypes, os; k = ctypes.windll.kernel32; print(hex(k.GetPriorityClass(ctypes.c_void_p(-1))))"
        if os.name == "nt" else "import os; print(os.getpriority(os.PRIO_PROCESS, 0))")
LOW = {"0x4000", "0x40"} if os.name == "nt" else {str(n) for n in range(10, 20)}
env = dict(os.environ, LANES_GENTLE_WAIT_S="0")
py = "import sys, subprocess; sys.path.insert(0, %r); import gentle; gentle.start('t'); sys.stdout.flush(); " \
     "subprocess.run([sys.executable, '-c', %r])" % (TOOLS, SHOW)
out = subprocess.run([sys.executable, "-c", py], capture_output=True, text=True, env=env).stdout.strip()
check(out in LOW, "a Python tool: what it starts runs below normal priority (%s)" % out)
bash = os.environ.get("BASH") or shutil.which("bash")
if bash and "system32" not in bash.lower():
    script = '"%s" "%s" shell $$ "the test"; "%s" -c "%s"' % (
        sys.executable.replace("\\", "/"), os.path.join(TOOLS, "gentle.py").replace("\\", "/"),
        sys.executable.replace("\\", "/"), SHOW)
    r = subprocess.run([bash, "-c", script], capture_output=True, text=True, env=env)
    check(r.stdout.strip() in LOW, "a bash script: what it starts runs below normal priority (%s %s)" % (r.stdout.strip(), r.stderr[-200:]))
# F-824 (2026-01-01): after ten minutes the release's test set went on beside Silent Hill 2 and took the processor to its
# heat limit. The test sets and the release now wait until the game is closed, at the start and between two tests.
GENTLE = os.path.join(TOOLS, "gentle.py")


def ask(*args, **more):
    e = dict(os.environ, LANES_GENTLE_LOOK_S="0.1", **more)
    e.pop("LANES_GENTLE_WAIT_S", None) if "LANES_GENTLE_WAIT_S" not in more else None
    t = time.time()
    r = subprocess.run([sys.executable, GENTLE, *args], capture_output=True, text=True, env=e)
    return r.returncode, r.stderr, time.time() - t


rc, said, _ = ask("hold", "the test set", LANES_LETGO_GAME="")
check(rc == 0 and not said.strip(), "hold, no game: goes on at once, without a word (%s %s)" % (rc, said[-200:]))
rc, said, took = ask("hold", "the test set", LANES_LETGO_GAME="game.exe", LANES_GENTLE_GIVE_UP_S="1", LANES_GENTLE="1")
check(rc == 3 and took >= 1 and "game.exe" in said,
      "hold, a game that stays: waits (also inside a set that already stepped aside), then says no (%s, %.1f s)" % (rc, took))
rc, said, took = ask("hold", "the test set", LANES_LETGO_GAME="game.exe", LANES_GENTLE_WAIT_S="0")
check(rc == 0, "hold: LANES_GENTLE_WAIT_S=0 goes on beside the game, on purpose (%s)" % rc)
if bash and "system32" not in bash.lower():
    for more, want in (({"LANES_GENTLE_GIVE_UP_S": "1"}, "3"), ({"LANES_GENTLE_WAIT_S": "0"}, "0")):
        e = dict(os.environ, LANES_LETGO_GAME="game.exe", LANES_GENTLE_LOOK_S="0.1", **more)
        r = subprocess.run([bash, "-c", '"%s" "%s" shell $$ "the release" --until-closed; echo $?' % (
            sys.executable.replace("\\", "/"), GENTLE.replace("\\", "/"))], capture_output=True, text=True, env=e)
        check(r.stdout.strip() == want, "a release with a game that stays: %s (%s)" % (want, r.stdout.strip() + r.stderr[-200:]))
for f in ("tests/smoke-test.sh", "tests/hooks-test.sh", "release.sh"):
    with open(os.path.join(TOOLS, f), encoding="utf-8") as h:
        text = h.read()
    if "step-aside.sh" in text:
        with open(os.path.join(HERE, "step-aside.sh"), encoding="utf-8") as h:
            text += h.read()
    check("--until-closed" in text, f + " waits until the game is closed, not ten minutes")
    check('" hold "' in text, f + " looks again on the way")

# F-839: a test set whose runner was stopped ends at once; it waited half an hour for each test that would never come
if bash and "system32" not in bash.lower():
    with open(os.path.join(HERE, "smoke-test.sh"), encoding="utf-8") as h:
        text = h.read()
    part = text[text.index("run_test() {"):text.index("run_all < /dev/null &")]
    script = ("RUNS=$(mktemp -d); RUN_WAIT_S=20; held() { :; }; sleep 0 & RUN_ALL=$!; wait $RUN_ALL\n" + part +
              "\nrun_test never_test.py; echo rc=$?; echo 0 > \"$RUNS/done_test.py.rc\"; echo fine > \"$RUNS/done_test.py.txt\"; "
              "run_test done_test.py; echo rc=$?; rm -rf \"$RUNS\"")
    t0 = time.time()
    r = subprocess.run([bash, "-c", script], capture_output=True, text=True)
    check("rc=1" in r.stdout and time.time() - t0 < 10, "the runner is gone: a test without a result fails at once (%.1f s)" % (time.time() - t0))
    check("fine\nrc=0" in r.stdout.replace("\r", ""), "... and one that had finished still counts")
for f in ("tests/smoke-test.sh", "tests/hooks-test.sh", "gs-scan.sh", "release.sh"):
    with open(os.path.join(TOOLS, f), encoding="utf-8") as h:
        text = h.read()
    if "step-aside.sh" in text:
        with open(os.path.join(HERE, "step-aside.sh"), encoding="utf-8") as h:
            text += h.read()
    check(re.search(r'"(\$GENTLE|.*gentle\.py)" shell \$\$', text) and "export LANES_GENTLE=1" in text, f + " steps aside")
sys.exit(1 if fails else 0)
