"""connectors_test.py - per-project connector lists and the low-memory line (tools/connectors.py, F-519). Exit 0 = pass."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
T = tempfile.mkdtemp(prefix="lanes-connectors-")
CONF, CJ, STATE = (os.path.join(T, n) for n in ("lanes.conf", "claude.json", "state"))
os.environ.update(LANES_CONFIG=CONF, LANES_CLAUDE_JSON=CJ, LANES_STATE_DIR=STATE, LANES_FREE_GB="9")
with open(CJ, "w") as f:
    json.dump({"mcpServers": {"fnv": {"command": "a"}, "x64dbg": {"command": "b"}, "gimp": {"command": "c"}}}, f)
with open(CONF, "w") as f:
    f.write("connectors_the-darkness-vr = x64dbg, not-here   # a note\nconnectors_keeper = none\nconnectors_all-game = all\n"
            "connectors_ghost-vr = nothing-we-have\n")
sys.path.insert(0, TOOLS)
import connectors as C  # noqa: E402
import handon  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


check(C.window_args("hard-reset-vr") == "" and C.window_args("") == "", "no list: everything is loaded, as before")
check(C.window_args("all-game") == "", "`all` is everything too")
a = C.window_args("the-darkness-vr")
path = a.split('"')[1]
with open(path, encoding="utf-8") as f:
    check(list(json.load(f)["mcpServers"]) == ["x64dbg"], "a list: only its connectors are in the file")
check(a.startswith("--mcp-config ") and a.endswith("--strict-mcp-config"), "and the window is told to load nothing else (%s)" % a)
check(C.window_args("keeper") == "--strict-mcp-config", "`none`: no connector at all")
check(C.window_args("ghost-vr") == "", "a list that names nothing this PC has: better everything than nothing")
hdir = handon.HANDON_DIR
os.makedirs(hdir)
p = os.path.join(hdir, "20261224-090000-darkness.md")
with open(p, "w") as f:
    f.write("# Next job: the-darkness-vr\n\nthe text\n")
check("x64dbg" not in C.for_first_message(handon.first_message(p)) and "the-darkness-vr.json" in C.for_first_message(handon.first_message(p)),
      "the window for a hand-on prompt gets its project's list")
check(C.for_first_message("the round", "the round") == "--strict-mcp-config", "the Keeper's window gets the Keeper's")
check(C.for_first_message("anything else") == "" and C.for_first_message("") == "", "any other window loads everything")
check(C.brief() == "", "9 GB free: nothing is said")
os.environ["LANES_FREE_GB"] = "2.5"
check("only 2.5 GB" in C.brief(), "2.5 GB free: one line at the start (%s)" % C.brief()[:90])
with open(CONF, "a") as f:
    f.write("low_memory_gb = 0\n")
check(C.brief() == "", "low_memory_gb = 0: never")
del os.environ["LANES_FREE_GB"]
check((C.free_gb() or 0) > 0, "this PC's own memory is read (%.1f GB free)" % C.free_gb())
with open(os.path.join(TOOLS, "doorman.py"), encoding="utf-8") as f:
    src = f.read()
check("connectors.for_first_message(first, ROUND_TEXT)" in src, "doorman asks for them")
help_ = subprocess.run("claude --help", shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
check(not help_ or "--strict-mcp-config" in help_, "Claude Code still knows the two switches")
sys.exit(1 if fails else 0)
