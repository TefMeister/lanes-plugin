"""strain_test.py - the heat watch (0.145.0, 2026-12-31). In a temp folder: made-up tables in the heat program's own shape, a
pretend board (a git repo) with one game on it. Checks: a run at the limit is strained, one short peak is not, a short run is
not judged and a missing sensor is "not measured"; a strained run files ONE priority fault at the top of the game's board,
later runs renew one line, at most once a day; a strained run after a fix opens the same fault again; three cool runs in a row
close it, of the same kind (headset or monitor) only; silence never closes it; a game with no board is only said; the start
lines; the live look and the live checker's line; the collector's hand-in. Nothing is pushed, no real sensor is needed.
Exit 0 = pass."""
import json
import os
import subprocess
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="strain-")
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
B = os.path.join(T, "board")
fails = 0
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

IDS = ["", "/intelcpu/0/temperature/0", "/intelcpu/0/temperature/1", "/gpu-nvidia/0/temperature/0",
       "/gpu-nvidia/0/temperature/3", "/memory/dimm/0/temperature/0", "/nvme/0/temperature/0", "/nvme/0/temperature/8"]
NAMES = ["Time", "P-Core #1", "P-Core #1 Distance to TjMax", "GPU Core", "GPU Memory Junction", "DIMM #1",
         "Composite Temperature", "Warning Temperature"]


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += not ok


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def table(path, heats, start=None, gpu=60, junction=70, dimm=45, drive=50, names=None):
    """one line every 2 seconds; `heats` = the hottest core, line by line (its limit is 100)"""
    start = start or time.time() - 2 * len(heats)
    out = [",".join(IDS), ",".join('"%s"' % n for n in (names or NAMES))]
    for i, h in enumerate(heats):
        at = time.strftime("%m/%d/%Y %H:%M:%S", time.localtime(start + 2 * i))
        out.append(",".join(str(x) for x in ('"%s"' % at, h, 100 - h, gpu, junction, dimm, drive, 82)))
    write(path, "\n".join(out) + "\n")
    return path


def read(*parts):
    with open(os.path.join(B, *parts), encoding="utf-8") as f:
        return f.read()


write(os.path.join(B, "FAULTS.md"), "# Faults\n\n## OPEN\n\n## FIXED\n")
write(os.path.join(B, "status", "game-x.md"), "## Game X\n\nOPEN (2026-12-10):\n  [PD] `[ID GX-001]` other work.\n\n## Log\n")
write(os.path.join(B, "feature-ids.md"), "# Feature IDs\n\n## Game X (GX) <!-- game-x -->\n- GX-001 other work\n")
conf = os.path.join(T, "lanes.conf")
logs = os.path.join(T, "logs", "LibreHardwareMonitorLog-*.csv")
write(conf, "faults = on\nfeature_ids = on\nheat_watch = on\ndisplay_name = Tefa\nmachine_name = TESTPC\nboard = %s\n"
            "temp_log_glob = %s\n" % (B.replace("\\", "/"), logs.replace("\\", "/")))
os.environ.update(LANES_CONFIG=conf, LANES_CONF=conf, LANES_STATE_DIR=os.path.join(T, "state"),
                  LANES_GD_DIR=os.path.join(T, "shelves"), LANES_COLLECTOR_DIR=os.path.join(T, "staging"),
                  LANES_BEGONE=os.path.join(T, "begone"), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                  GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
    subprocess.run(["git", "-C", B, "-c", "core.autocrlf=false"] + a, capture_output=True)
sys.path[:0] = [TOOLS, os.path.join(os.path.dirname(TOOLS), "begone")]
import collector as C  # noqa: E402
import livecheck as L  # noqa: E402
import strain as S  # noqa: E402

real_fault = S.fault
S.fault = lambda *a: real_fault(*a, "--board", B, "--no-push")

# 1. the judge
v, secs = S.judge(table(os.path.join(T, "hot.csv"), [97] * 100 + [80] * 100))
check(v["cpu"]["state"] == S.STRAINED and v["cpu"]["share"] == 50, "half the run at the limit is strained (%s)" % v["cpu"])
check(v["cpu"]["limit"] == 100, "the processor's own limit is read from its distance to it")
check(all(v[p]["state"] == S.FINE for p in ("gpu", "gpu-memory", "memory", "drive")), "the cool parts are fine")
check(S.judge(table(os.path.join(T, "peak.csv"), [80] * 190 + [100] * 10))[0]["cpu"]["state"] == S.FINE,
      "a short peak at the limit is not strain")
check(S.judge(table(os.path.join(T, "short.csv"), [100] * 30))[0]["cpu"]["state"] == S.SHORT, "a one-minute run is not judged")
check(S.judge(table(os.path.join(T, "card.csv"), [60] * 200, gpu=84))[0]["gpu"]["state"] == S.STRAINED,
      "a card at 84 is near the usual limit of 88")
check(S.judge(table(os.path.join(T, "card.csv"), [60] * 200, gpu=84), gpu_limit=95)[0]["gpu"]["state"] == S.FINE,
      "... and is fine on a card whose own limit is 95")
check(S.judge(table(os.path.join(T, "drive.csv"), [60] * 200, drive=83))[0]["drive"]["state"] == S.STRAINED,
      "a drive at the warning temperature it reports itself is strained")
v, _ = S.judge(T)
check(all(x["state"] == S.UNKNOWN for x in v.values()), "a run with no readings is 'not measured', never 'fine'")
run = os.path.join(T, "no-program")
write(os.path.join(run, "samples.tsv"), "# t\tgpu_temp_c\n" + "".join("%d\t86\n" % (i * 5) for i in range(60)))
v, _ = S.judge(run)
check(v["gpu"]["state"] == S.STRAINED and v["cpu"]["state"] == S.UNKNOWN,
      "without the heat program the graphics card is still judged from the collector's own samples")


# 2. filing
def card(stamp, heat=None, on="real", project="game-x", seconds=400):
    hot = heat is not None
    return {"run": stamp, "game": project, "project": project, "seconds": seconds, "on": on, "from": "game/build-1",
            "parts": {"cpu": {"state": S.STRAINED if hot else S.FINE, "share": heat or 0, "highest": 99 if hot else 80,
                              "limit": 100}, "gpu": {"state": S.FINE, "share": 0, "highest": 60, "limit": 88}}}


did = S.take(card("2026-12-20_10-00-00", 60))
text, board = read("FAULTS.md"), read("status", "game-x.md")
fid = did[0].split()[0] if did else "?"
check(len(did) == 1 and "`F-001` game-x · 🔥 PRIORITY (strain:cpu) ·" in text, "a strained run files a priority fault (%s)" % did)
check("60 %" in text and "game/build-1" in text, "it says how long, and which folder the game was started from")
first = board[board.index("OPEN ("):].split("\n")[1]
check("[PD]" in first and "⭐ 🔥 PRIORITY FAULT F-001" in first and "[ID GX-" in first,
      "it stands at the top of the game's board, starred, with an ID of its own")
check(S.take(card("2026-12-20_10-00-00", 60)) == [], "the same run twice is filed once")
check(S.take(card("2026-12-20_18-00-00", 60)) == [] and read("FAULTS.md") == text, "a second run the same day changes nothing")
S.take(card("2026-12-21_10-00-00", 70))
S.take(card("2026-12-22_10-00-00", 75))
text = read("FAULTS.md")
check(text.count("🔥 PRIORITY") == 1 and text.count("👀 seen again") == 1 and "seen again 2 times" in text and "75 %" in text
      and "70 %" not in text, "later days renew one line on the same fault")
check(S.take(card("2026-12-22_12-00-00")) == [], "a cool run before any fix proves nothing and is not counted")
lines = S.reminders()
check(len(lines) == 1 and "PRIORITY FAULTS" in lines[0] and "F-001 game-x" in lines[0], "the session's start names it")

# 3. after a fix
real_fault("written", fid, "build-2", "--board", B, "--no-push")
check(S.reminders() == [], "with a fix written it is no longer said at the start")
check("cool run 1 of 3" in " ".join(S.take(card("2026-12-23_10-00-00"))), "the first cool run after the fix is counted")
check(S.take(card("2026-12-23_11-00-00", on="monitor")) == [] and S.take(card("2026-12-23_11-10-00", on="pretend")) == [],
      "a cool run on the monitor or the pretend headset proves nothing for a fault found in the real one")
check(S.take(card("2026-12-23_11-30-00", seconds=200)) == [], "a run under five minutes is not counted")
did = S.take(card("2026-12-23_12-00-00", 40))
text = read("FAULTS.md")
check("open again" in " ".join(did) and "🔁 open again" in text and text.count("`F-001` game-x") == 1,
      "a strained run after the fix opens the same number again")
check("⭐ 🔥 PRIORITY FAULT F-001" in read("status", "game-x.md"), "... with its star on the board")
check(any("F-001" in x for x in S.reminders()), "... and the start says it again")
real_fault("written", fid, "build-3", "--board", B, "--no-push")
old = read("FAULTS.md").replace("🟡 written " + time.strftime("%Y-%m-%d"), "🟡 written 2026-01-01")
write(os.path.join(B, "FAULTS.md"), old)
real_fault("check", "--close", "--board", B, "--no-push")
check("- `F-001`" in read("FAULTS.md"), "two silent weeks do not close a heat fault")
for i, day in enumerate(("24", "25", "26")):
    did = S.take(card("2026-12-%s_10-00-00" % day))
text = read("FAULTS.md")
check("closed: measured cool 3 times" in " ".join(did) and "- FIXED" in text and "measured: 3 runs in a row" in text,
      "three cool runs in a row close it (%s)" % did)
check("FAULT F-001" not in read("status", "game-x.md"), "... and its board row goes with it")
S.take(card("2026-12-27_10-00-00", 50))
check("`F-002` game-x · 🔥 PRIORITY" in read("FAULTS.md"), "strain that comes back after the close is a new fault")

# 4. a game with no board, the offer, the notes
S.take(card(time.strftime("%Y-%m-%d_%H-%M-%S"), 33, project="unknown-game"))
lines = S.reminders()
check(any("unknown-game" in x and "33 %" in x for x in lines) and "unknown-game" not in read("FAULTS.md"),
      "a game with no board is said at the start, nothing is filed")
S.runs_seen, S.heat_program = (lambda: True), (lambda: False)
check(any("HEAT PROGRAM" in x for x in S.reminders()), "a PC with runs and no heat program gets the offer")
subprocess.run([sys.executable, os.path.join(TOOLS, "offers.py"), "made", S.OFFER, "no"], capture_output=True)
check(not any("HEAT PROGRAM" in x for x in S.reminders()), "... once, whatever the answer was")
n = len(S.notes())
check(S.cmd_forget("2026-12-27_10-00-00") == 0 and len(S.notes()) == n - 1 and
      os.path.isfile(os.path.join(S.home(), "taken-out.txt")), "one run can be taken out of the notes, and that is written down")
S.keep([{"run": "r%04d" % i} for i in range(S.NOTES_KEPT + 50)])
check(len(S.notes()) == S.NOTES_KEPT, "the notes keep a fixed number of rows")

# 4b. heat from other work beside the game is not the game's fault
def samples(folder, game, whole):
    write(os.path.join(folder, "samples.tsv"), "# t\tcpu_pct\tsys_cpu_pct\n" + "".join(
        "%d\t%s\t%s\n" % (i * 5, game * os.cpu_count(), whole) for i in range(30)))
    return folder


check(S.other_load(samples(os.path.join(T, "busy"), 17, 80)) == 63, "what the other programs used is the PC's load less the game's")
check(S.other_load(samples(os.path.join(T, "alone"), 17, 30)) == 13 and S.other_load(T) is None, "... and unknown without samples")
S.keep([])
before = read("FAULTS.md")
today = time.strftime("%Y-%m-%d")
did = S.take(dict(card(today + "_01-00-00", 30), others=63))
check(read("FAULTS.md") == before and "not filed" in " ".join(did), "a hot run beside other heavy work is not filed on the game")
lines = S.reminders()
check(any("OTHER WORK RAN BESIDE" in x and "63 %" in x for x in lines) and not any("A GAME RAN THIS PC HOT" in x for x in lines),
      "... it is said for what it is")
check(not any("OTHER WORK" in x for x in S.reminders(time.time() + 4 * 86400)), "... for two days, not for ever")
check("seen again" in " ".join(S.take(dict(card(today + "_02-00-00", 30), others=10))), "a little work beside it changes nothing")

# 5. a filing that fails waits for the next try
S.keep([])
waiting = os.path.join(S.home(), "waiting", "2026-12-28_10-00-00-game-x.json")
write(waiting, json.dumps(card("2026-12-28_10-00-00", 50)))
good = S.fault


def broken(*a):
    raise RuntimeError("no internet")


S.fault = broken
check(S.cmd_file() == 1 and os.path.isfile(waiting), "a filing that cannot be saved stays in line")
S.fault = good
check(S.cmd_file() == 0 and not os.path.isfile(waiting), "... and goes through at the next try")

# 6. live
now = time.time()
hot = table(os.path.join(T, "live.csv"), [80] * 200 + [97] * 65, start=now - 530)
cool = table(os.path.join(T, "live-cool.csv"), [97] * 200 + [80] * 65, start=now - 530)
got = S.live(now, hot)
check(got and list(got) == ["cpu"] and got["cpu"]["limit"] == 100, "two minutes at the limit are seen live (%s)" % got)
check(S.live(now, cool) == {}, "a processor that has cooled down is not")
check(S.live(now + 600, hot) is None, "old lines are no reading")


def small(name, heats, start, names=None):
    """one of the logger's own tables, last written when its last line was"""
    p = table(logs.replace("*", time.strftime("%Y-%m-%d", time.localtime(start)) + name), heats, start=start, names=names)
    os.utime(p, (start + 2 * len(heats),) * 2)
    return p


made = [small("-%d" % (i + 1), [97] * 15, now - 150 + 30 * i) for i in range(5)]
check(S.live(now, made[-1]) is None, "one table of half a minute is too short to say anything")
got = S.live(now)
check(got and got["cpu"]["share"] == 100, "... the tables of the last two minutes are read as one (%s)" % got)
check(S.reading(now).get("cpu") == (97, 100), "`now` finds its line in them too")
for p in made:
    os.remove(p)
day = small("", [97] * 75, now - 150)
check(os.path.basename(day).count("-") == 3 and bool(S.live(now)), "one table a day, with no number in its name, is found as well")
os.remove(day)
check(S.live(now) is None and S.reading(now) == {}, "no table at all is no reading")
st = L.new_state()
obs = {"started": now - 300, "alive": True, "rider_ok": True, "collector_ok": True, "log_ok": True, "heat": got}
said = L.step(st, dict(obs), now) + L.step(st, dict(obs), now + 15) + L.step(st, dict(obs, heat={}), now + 30)
check(sum(x.startswith("HEAT FAIL: the processor") for x in said) == 1, "the live checker says it once per run")
check(not any("HEAT" in x for x in L.step(L.new_state(), dict(obs, heat=None), now)), "no reading, no line")

# 7. the collector's part
handed = []
S.hand_in = handed.append
folder = os.path.join(T, "staging", "game-x", "2026-12-29_10-00-00")
table(os.path.join(folder, "temperature.csv"), [97] * 200)
crun = {"folder": folder, "game": "game-x", "project": "game-x", "vr": True, "missing": [], "gpu_limit_c": 88, "_start_ts": now - 400,
        "exe_path": os.path.join(os.path.expanduser("~"), "games", "x", "x.exe")}
hot = C.judge_heat(crun)
check(crun["strain"]["cpu"]["state"] == S.STRAINED and hot and hot["project"] == "game-x", "the verdict goes on the run's card")
check(hot["on"] == "real" and crun["headset"] == "real", "a headset run of an unknown kind counts as the real one")
C._headset[77] = "pretend"
check(C.judge_heat(dict(crun, pid=77))["on"] == "pretend", "a run on the pretend headset is known as one")
check(C.judge_heat(dict(crun, vr=False))["on"] == "monitor", "... and one on the monitor too")
check(hot["from"] == "games/x" and os.path.basename(os.path.expanduser("~")) not in hot["from"],
      "the folder it was started from carries no login (%s)" % hot["from"])
with open(os.path.join(folder, "events.tsv"), encoding="utf-8") as f:
    check("HOT" in f.read(), "and a line goes into its events")
C.hand_heat_in(hot)
check(len(handed) == 1, "and the run is handed in")
write(conf, open(conf, encoding="utf-8").read().replace("heat_watch = on", "heat_watch = off"))
check(C.judge_heat(crun) is None, "with the extra off nothing is judged")
print("strain: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
