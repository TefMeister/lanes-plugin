"""gentle_test.py - heavy background work steps aside for a running game (tools/gentle.py, F-523). Exit 0 = pass."""
import os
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
for f in ("tests/smoke-test.sh", "tests/hooks-test.sh", "gs-scan.sh", "release.sh"):
    with open(os.path.join(TOOLS, f), encoding="utf-8") as h:
        text = h.read()
    check('gentle.py" shell $$' in text and "export LANES_GENTLE=1" in text, f + " steps aside")
sys.exit(1 if fails else 0)
