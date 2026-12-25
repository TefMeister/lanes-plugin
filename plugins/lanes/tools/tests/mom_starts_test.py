"""mom_starts_test.py - a menu route made by somebody else starts nothing unasked, keys never land in another window, and
the recorder's keys are its own only in the game's window (F-629). No game, no key pressed. Exit 0 = pass."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MOM = os.path.join(os.path.dirname(HERE), "menu-o-matic")
sys.path.insert(0, MOM)
if os.name != "nt":
    print("mom_starts_test: Windows only, skipped")
    sys.exit(0)
T = tempfile.mkdtemp(prefix="mom-starts-")
os.environ["LANES_STATE_DIR"] = os.path.join(T, "state")
import mom_record as C  # noqa: E402
import mom_route as R  # noqa: E402
import mom_run as M  # noqa: E402
import mom_window as W  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


def route(name, *starts):
    r = R.new_route("A Game", "no such window title 8841", name)
    r["steps"] = [{"launch": s} for s in starts]
    p = os.path.join(T, name + ".json")
    R.save(r, p)
    return p


def tool(*args):
    return subprocess.run([sys.executable, os.path.join(MOM, "menu_o_matic.py")] + list(args), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


# nothing here can really start: the file named does not exist, and the tool must stop before it even looks
ghost = os.path.join(T, "somebody elses program.exe")
p = route("shared", ghost)
r = tool("run", p)
line = json.loads(r.stdout.splitlines()[-1])
check(r.returncode == M.EXIT_ASK and line["event"] == "ask" and line["would_start"] == [ghost],
      "a route that starts a program nobody approved here: stopped, and it says what it would start")
ok = route("steam", "steam://rungameid/1238080")
check(M.not_allowed(R.load(ok)) == [], "a Steam game by its number needs no question")
for s in ("steam://install/12", "steam://openurl/http://x.example", "https://x.example/a.exe", "steam://run/12//-evil/", "cmd.exe",
          "steam://rungameid/12\nx"):
    check(M.not_allowed({"steps": [{"launch": s}]}) == [s.strip()], "asked about: %s" % s.splitlines()[0])
two = tool("run", ok, p)
check(two.returncode == M.EXIT_ASK and "launched" not in two.stdout, "a chain of routes is looked at whole before the first one starts")
check(tool("allow", p).returncode == 0 and M.not_allowed(R.load(p)) == [], "after the person's yes it may start")
p2 = route("shared-2", ghost, os.path.join(T, "another.exe"))
check(M.not_allowed(R.load(p2)) == [os.path.join(T, "another.exe")], "a route with one more program asks about that one")
own = route("own")
tool("add", own, "--launch", os.path.join(T, "my game.lnk"))
check(M.not_allowed(R.load(own)) == [], "a start written down on this PC is this PC's own")

# held keys: another window comes to the front in the middle
sent = []
W._send = lambda scan, ext, up: sent.append(("up" if up else "down", scan))
W.is_open = lambda h: True
W._done = lambda h, mouse=False: None
front = {"game": True, "back": True}


def ready(h, mouse=False):
    front["game"] = front["game"] or front["back"]
    return front["game"]


W._ready = ready
W.in_front = lambda h: front["game"]
W.hold(["w"], 0.12, 1)
check([s[0] for s in sent] == ["down", "up"], "a hold that is not disturbed: down once, up once")


def lose_it(after):
    n = {"left": after}

    def look(_h):
        n["left"] -= 1
        if n["left"] == 0:
            front["game"] = False
        return front["game"]
    return look


sent.clear()
W.in_front = lose_it(2)
W.hold(["w"], 0.3, 1)
check([s[0] for s in sent] == ["down", "up", "down", "up"], "the window is lost: the key goes up at once, and down again when the game is back")
sent.clear()
front.update(game=True, back=False)
W.in_front = lose_it(2)
try:
    W.hold(["w", "a"], 5.0, 1)
    said = ""
except W.NotInFront as e:
    said = str(e)
check("let go" in said and [s[0] for s in sent] == ["down", "down", "up", "up"], "the game does not come back: every key is up and it says so")
sent.clear()
front.update(game=True, back=False)
W.in_front = lose_it(3)
try:
    C.play([[0.0, "w", 1], [2.0, "enter", 1], [0.1, "enter", 0]], 1)
    said = ""
except W.NotInFront as e:
    said = str(e)
check("stopped" in said and [s[0] for s in sent] == ["down", "up"], "a recording being played stops too, with nothing left held")
W.KEY_MODE = "post"
front["game"] = False
check(W.wait_in_front(1, 0.1) == 0.0, "keys posted to the game's own window need no window in front")

check(W.control_key(True, True) == (True, True), "the recorder's key in the game's window: counted, and kept from the game")
check(W.control_key(True, False) == (False, False), "End typed in another program while the game is open: left to that program")
check(W.control_key(False, False) == (True, False), "no game open yet: Home starts the recording, and still works where it was typed")

print("mom_starts_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
