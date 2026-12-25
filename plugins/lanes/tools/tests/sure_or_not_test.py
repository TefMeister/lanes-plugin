"""sure_or_not_test.py - programs.py, trust_folder.py, the terminal's blink and featureid's quotes (0.141.2, F-619).
Run: python sure_or_not_test.py   (exit 0 = all passed)"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, ".."))
T = tempfile.mkdtemp(prefix="lanes-sure-")
GAME = os.path.join(T, "Some Game")
os.makedirs(GAME)
with open(os.path.join(T, "lanes.conf"), "w", encoding="utf-8") as f:
    f.write("game_dir.some-game-vr = %s\n" % GAME)
os.environ.update(LANES_CONFIG=os.path.join(T, "lanes.conf"), LANES_STATE_DIR=os.path.join(T, "state"),
                  LANES_COLLECTOR_DIR=os.path.join(T, "staging"), LANES_SAID_LOG="")
for k in ("AUTO_UPDATE_TEST_GAMES", "HANDON_TEST_GAMES", "LANES_SWITCH_OFF_SKIP"):
    os.environ.pop(k, None)
sys.path.insert(0, TOOLS)
import auto_update  # noqa: E402
import handon  # noqa: E402
import programs as P  # noqa: E402
import switch_off  # noqa: E402
import trust_folder as TF  # noqa: E402
fails = 0


def check(what, ok):
    global fails
    fails += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + what)


# 1. is a game running: seen without psutil, and "could not look" never counts as "no"
sys.modules["psutil"] = None
now = P.running()
check("the programs on this PC are read without psutil (%s)" % len(now or []), now and any(pid == os.getpid() for pid, _ in now))
real = P.running
P.running = lambda: [(7, os.path.join(GAME, "game.exe")), (8, os.path.join(T, "notepad.exe"))]
check("a program in a game's folder is that game, collector on or off", P.games() == (["some-game-vr"], True))
P.running = lambda: [(8, os.path.join(T, "notepad.exe"))]
check("no such program: sure that none runs", P.games() == ([], True))
P.running = lambda: None
check("a PC that cannot be looked at: not sure", P.games() == ([], False))
check("... so the self-update waits", P.UNKNOWN in auto_update.blockers())
check("... the switch-off waits", P.UNKNOWN in switch_off.game_reasons())
check("... and a window does not close itself", P.UNKNOWN in handon.games_running())
P.running = real

# 2. the settings file Claude Code writes too
s = os.path.join(T, ".claude.json")


def put(data):
    with open(s, "w", encoding="utf-8") as f:
        json.dump(data, f)


def got():
    with open(s, encoding="utf-8") as f:
        return json.load(f)


key = os.path.abspath(GAME).replace("\\", "/")
put({"name": "żółw", "projects": {"x": {"a": 1}}})
times = []


def claude_writes():
    times.append(1)
    if len(times) == 1:
        d = got()
        d["new"] = "written by Claude meanwhile"
        put(d)


check("the folder is marked", TF.trust(s, GAME, claude_writes) and got()["projects"][key]["hasTrustDialogAccepted"])
check("a change made in between is kept, and everything else too",
      got()["new"] == "written by Claude meanwhile" and got()["projects"]["x"] == {"a": 1} and got()["name"] == "żółw")
check("no lock and no leftover file stays", sorted(n for n in os.listdir(T) if n.startswith(".claude")) == [".claude.json"])
put({"projects": {}})
os.mkdir(s + ".lock")
TF.TRIES, TF.WAIT_S = 2, 0.05
check("while Claude Code holds its lock nothing is written", TF.trust(s, GAME) is False and got() == {"projects": {}})
os.utime(s + ".lock", (time.time() - 60,) * 2)
check("a lock left behind does not block for ever", TF.trust(s, GAME) is True)
with open(s, "w") as f:
    f.write("{half")
check("a half-written file is left alone", TF.trust(s, GAME) is False and open(s).read() == "{half")

# 3. the terminal's blink: put in, and taken out again by the uninstaller
if os.name == "nt":
    term = os.path.join(T, "Microsoft", "Windows Terminal")
    os.makedirs(term)
    js = os.path.join(term, "settings.json")
    env = dict(os.environ, LOCALAPPDATA=T)
    for before in ('{\r\n    "profiles": {\r\n        "defaults": {\r\n            "font": 1\r\n        }\r\n    }\r\n}\r\n',
                   '{\r\n    "profiles": {\r\n        "defaults": {}\r\n    }\r\n}\r\n'):
        with open(js, "w", encoding="utf-8", newline="") as f:
            f.write(before)
        for step in ("import taskbar_flash as F; F.bell_to_blink(); print(len(F.ours()))", "import taskbar_flash as F; F.undo()"):
            r = subprocess.run([sys.executable, "-c", step], cwd=TOOLS, env=env, capture_output=True, text=True)
            with open(js, encoding="utf-8", newline="") as f:
                text = f.read()
            if "bell_to_blink" in step:
                check("the line is put in and known as ours", '"bellStyle": "taskbar"' in text and r.stdout.strip() == "1")
                json.loads(text)
        check("undo takes only that line out again",
              json.loads(text) == json.loads(before) and os.listdir(term) == ["settings.json"])
    with open(js, "w", encoding="utf-8") as f:
        f.write('{"profiles": {"defaults": {"bellStyle": "audible"}}}')
    subprocess.run([sys.executable, "-c", "import taskbar_flash as F; F.bell_to_blink(); F.undo()"], cwd=TOOLS, env=env)
    check("a bell the person set is never touched", "audible" in open(js, encoding="utf-8").read())

# 4. words that were not typed here are taken, but say so
import featureid as FID  # noqa: E402
log = os.path.join(T, "talk.jsonl")
with open(log, "w", encoding="utf-8") as f:
    f.write(json.dumps({"type": "user", "origin": {"kind": "human"}, "message": {"content": "GX-001 works great"}}) + "\n")
os.environ["LANES_SAID_LOG"] = log
check("typed words go on the row as they are", FID.heard("works great") == "works great")
check("others are marked", "not found in what was typed" in FID.heard("all of it is done"))

print("\n%s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
