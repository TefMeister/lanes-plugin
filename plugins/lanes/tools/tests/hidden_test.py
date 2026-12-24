"""hidden_test.py - the flags hidden.py gives a child, and window-scan.py's verdicts (0.125.1). No window is opened."""
import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import hidden  # noqa: E402

spec = importlib.util.spec_from_file_location("window_scan", os.path.join(TOOLS, "window-scan.py"))
ws = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ws)
failed = 0
n = 0


def check(what, cond):
    global failed, n
    n += 1
    if not cond:
        failed += 1
        print("FAIL", what)


if os.name == "nt":
    real = hidden.has_console
    hidden.has_console = lambda: False
    check("no console: the child gets a hidden one", hidden.flags({})["creationflags"] & hidden.NO_WINDOW)
    f = hidden.flags({"creationflags": hidden.DETACHED | hidden.NEW_GROUP})["creationflags"]
    check("DETACHED is swapped for a hidden console", not f & hidden.DETACHED and f & hidden.NO_WINDOW and f & hidden.NEW_GROUP)
    check("a console asked for on purpose is left alone",
          hidden.flags({"creationflags": hidden.NEW_CONSOLE})["creationflags"] == hidden.NEW_CONSOLE)
    check("visible=True is left alone and never reaches subprocess", hidden.flags({"visible": True}) == {})
    hidden.has_console = lambda: True
    check("with a console the child shares it, as before", "creationflags" not in hidden.flags({}))
    f = hidden.flags({"creationflags": hidden.DETACHED})["creationflags"]
    check("DETACHED is swapped even with a console", f == hidden.NO_WINDOW)
    hidden.has_console = real
    check("this test (a console program) has a console", hidden.has_console())
check("python_exe is never pythonw when python.exe is there",
      os.path.basename(hidden.python_exe()).lower() != "pythonw.exe" or not os.path.isfile(
          os.path.join(os.path.dirname(sys.executable), "python.exe")))

with tempfile.TemporaryDirectory() as d:
    def scan(src, name="tool.py"):
        p = os.path.join(d, name)
        open(p, "w", encoding="utf-8").write(src)
        return ws.scan_file(p)
    check("subprocess.run is caught", scan("import subprocess\nsubprocess.run(['git'])\n"))
    check("a multi-line Popen is caught", scan("import subprocess\nsubprocess.Popen(\n  ['x'],\n  cwd='.')\n"))
    check("an alias is caught", scan("import subprocess as sp\nsp.check_output(['x'])\n"))
    check("from subprocess import run is caught", scan("from subprocess import run\nrun(['x'])\n"))
    check("os.system is caught", scan("import os\nos.system('x')\n"))
    check("hidden.run passes", not scan("import hidden\nhidden.run(['git'])\n"))
    check("subprocess.DEVNULL alone passes", not scan("import subprocess\nx = subprocess.DEVNULL\n"))
    check("a marked line passes", not scan("import os\nos.startfile(x)  # window-ok: the game\n"))
check("the plugin itself is clean", not ws.scan(os.path.dirname(TOOLS)))
# F-526 (0.138.1): a time limit that holds, also for the children of the program that was started
if os.name == "nt":
    import subprocess
    import time
    sleeper = "import time; print('child', flush=True); time.sleep(9)"
    outer = "import subprocess, sys; print('begun', flush=True); subprocess.run([sys.executable, '-c', %r])" % sleeper
    t0 = time.time()
    try:
        hidden.run([sys.executable, "-c", outer], capture_output=True, text=True, timeout=2)
        check("the limit is reached", False)
    except subprocess.TimeoutExpired as e:
        took = time.time() - t0
        check("a 9 s child under a 2 s limit: back in time (%.1f s)" % took, took < 5)
        check("and what was printed before the limit is handed over", "begun" in (e.stdout or "") and "child" in (e.stdout or ""))
    r = hidden.run([sys.executable, "-c", "import sys; d = sys.stdin.read(); print(d.upper()); sys.stderr.write('e'); sys.exit(3)"],
                   input="hé", capture_output=True, text=True, encoding="utf-8", timeout=20, env=dict(os.environ, PYTHONUTF8="1"))
    check("input, output, errors and the exit code come through", (r.returncode, r.stdout, r.stderr) == (3, "HÉ\n", "e"))
    check("bytes stay bytes", hidden.run([sys.executable, "-c", "print(1)"], capture_output=True, timeout=20).stdout.strip() == b"1")
    leaver = ("import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(6)']); print('done')")
    t0 = time.time()
    r = hidden.run([sys.executable, "-c", leaver], capture_output=True, text=True, timeout=20)
    check("a helper left running on purpose keeps nobody waiting", r.stdout.strip() == "done" and time.time() - t0 < 4)
    try:
        hidden.run([sys.executable, "-c", "raise SystemExit(2)"], timeout=20, check=True)
        check("check=True still raises", False)
    except subprocess.CalledProcessError as e:
        check("check=True still raises", e.returncode == 2)
print("hidden_test: %d of %d checks pass" % (n - failed, n))
sys.exit(1 if failed else 0)
