"""faults_test.py - the fault list that does something, and the piles count (0.135.0, 2026-12-10).

In a temp folder: a pretend board (a git repo) with FAULTS.md in the old shape (unnumbered rows in the four groups),
a game board with a prefix. Checks: `number` gives every row its F-NNN and an owner; `add lanes` files into the fix
queue and the reminder counts it; `add <project>` puts a [PD] row with a new feature ID on that board; `written` moves
a row to the written group with today's date; `check` closes a written fix only after CHECK_DAYS with no newer row
naming it; `fixed` and `gone` move rows to FIXED; the Keeper's `tofault` turns a code job into a Lanes fault and empties
the queue; piles.py names the piles over their limits. Nothing is pushed. Exit 0 = pass."""
import os
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta

T = tempfile.mkdtemp(prefix="faults-")
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
B = os.path.join(T, "board")
ROOT = os.path.join(T, "root")
fails = 0
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass
OLD = (date.today() - timedelta(days=30)).isoformat()
NEW = date.today().isoformat()

FAULTS = """# Faults

Rules here.

## OPEN

### 🔴 Lanes and our tools: not fixed yet

- OPEN 2026-12-01, Build PC, Lanes: **the doorman forgets a thing.**

### 🟡 Lanes and our tools: a fix is written

- OPEN 2026-11-20, Build PC: **an old fault.** FIX WRITTEN %s (Lanes 0.120.0, tests pass).
- OPEN 2026-12-09, Build PC: **a new fault.** FIX WRITTEN %s (Lanes 0.134.0).

### 🎮 The game mods' own working parts

- 2026-12-05, Build PC, Game X: **the gun jams.**

### ⚪ Not ours

- 2026-12-01: **the other maker's tool hangs** (not ours).

## FIXED

- FIXED 2026-11-01 something old.
""" % (OLD, NEW)

BOARD = """## Game X

OPEN (2026-12-10):
  [VR USER] `[ID GX-001]` wear b012.

## Log
"""


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def sh(args, env=None):
    p = subprocess.run(args, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def read(*parts):
    with open(os.path.join(B, *parts), encoding="utf-8") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


write(os.path.join(B, "FAULTS.md"), FAULTS)
write(os.path.join(B, "status", "game-x.md"), BOARD)
write(os.path.join(B, "feature-ids.md"), "# Feature IDs\n\n## Game X (GX) <!-- game-x -->\n- GX-001 the reload\n")
write(os.path.join(B, "keeper", "queue", "2026-11-11-224001-lanes-test.md"),
      "# A job for the Keeper\n\nAsked: 2026-11-11 22:40 by PC2\nProject: lanes-plugin\n\nLanes work: test two saves.\n")
os.makedirs(os.path.join(B, "keeper", "queue", "done"), exist_ok=True)
write(os.path.join(ROOT, "game-x", "inbox", "2026-11-01-old-note.md"), "old\n")
write(os.path.join(ROOT, "game-x", "inbox", "README.md"), "readme\n")
write(os.path.join(ROOT, "mod-ideas", "inbox", "2026-09-01-idea.md"), "a record, never drained\n")
conf = os.path.join(T, "lanes.conf")
write(conf, "faults = on\nfeature_ids = on\nkeeper = on\nkeeper_mode = this_pc\ndisplay_name = Tefa\n"
            "release_public = %s\nboard = %s\nroot = %s\n" % (ROOT.replace("\\", "/"), B.replace("\\", "/"), ROOT.replace("\\", "/")))
ENV = dict(os.environ, LANES_CONFIG=conf, LANES_CONF=conf, LANES_STATE_DIR=os.path.join(T, "state"),
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid")
for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
    sh(["git", "-C", B, "-c", "core.autocrlf=false"] + a, env=ENV)


def f(args):
    return sh([sys.executable, os.path.join(TOOLS, "faults.py")] + args + ["--board", B, "--no-push"], env=ENV)


# 1. number the old rows
rc, out = f(["number"])
text = read("FAULTS.md")
check(rc == 0 and "5 row(s) numbered" in out, "number gives the five open rows their numbers (%s)" % out[-80:])
check("- `F-001` lanes · OPEN 2026-12-01" in text, "a 🔴 row is a Lanes fault")
check("`F-004` games · 2026-12-05" in text or "`F-004` game-x" in text, "a 🎮 row keeps its game group")
check("`F-005` outside ·" in text, "a ⚪ row is not ours")
check("🟡 written %s" % OLD in text, "a written row carries the date its fix was written")
check("### 🔴 Lanes: waiting for a fix round" in text and "- FIXED 2026-11-01 something old." in text,
      "the new group titles, and FIXED kept")

# 2. the reminder
rc, out = f(["remind"])
check("1 fault(s) wait for a fix round" in out and "/lanes:fixround" in out, "the reminder counts the Lanes queue")
# F-772 (0.145.2): the start of a session says today's number, not the one of an earlier session
import shutil  # noqa: E402
rc, out = sh([shutil.which("bash"), os.path.join(os.path.dirname(TOOLS), "hooks", "faults-rule").replace("\\", "/")], env=ENV)
check("1 fault(s) wait for a fix round" in out and "Say this in your first reply" in out, "a session's start counts them fresh (F-772)")
rc, out = sh([sys.executable, os.path.join(TOOLS, "keeper.py"), "brief"], env=ENV)
check("wait for a fix round" not in out, "... and the Keeper's text, which may be a kept one, gives no number of its own (F-772)")
# F-618: a PC that only uses Lanes is told what happens there: the makers get it; one that was sent is not said again
_c = open(conf, encoding="utf-8").read()
write(conf, "\n".join(l for l in _c.split("\n") if not l.startswith("release_public")))
rc, out = f(["remind"])
check("1 fault(s) in Lanes" in out and "GitHub issue on your yes" in out and "releases" not in out and "Tefa" not in out,
      "without the release copy the reminder promises no fixing and no release (%s)" % out[:90])
_book = read("FAULTS.md")
_n = [l.split("`")[1] for l in _book.split("### 🟡")[0].split("\n") if l.startswith("- `F-")][0]
f(["wait", _n, "sent to the makers: issue 12"])
rc, out = f(["remind"])
check(out == "", "... and one that was sent is not reminded of again (%s)" % out[:60])
write(os.path.join(B, "FAULTS.md"), _book)
write(conf, _c)

# 3. add lanes / add a project
rc, out = f(["add", "lanes", "the light line says something wrong"])
check(rc == 0 and out.splitlines()[0] == "F-006", "add lanes gives the next number (%s)" % out[:40])
rc, out = f(["remind"])
check("2 fault(s)" in out, "... and the reminder counts it")
rc, out = f(["add", "game-x", "the pistol's slide sticks"])
board = read("status", "game-x.md")
check(rc == 0 and "[PD] `[ID GX-002]` 🐞 FAULT F-007: the pistol's slide sticks" in board,
      "a game's fault goes straight onto its board as a [PD] row with a new feature ID")
check("`F-007` game-x ·" in read("FAULTS.md") and "as GX-002" in read("FAULTS.md"),
      "... and the fault list points at it")
rc, out = f(["wait", "F-006", "a run with the headset"])
check(rc == 0 and "⏳ waits for (%s): a run with the headset" % NEW in read("FAULTS.md").split("### 🟡")[0],
      "wait marks a queue row with what it waits for, and it stays in the queue")
rc, out = f(["wait", "F-006", "Tefa's word"])
q = read("FAULTS.md").split("### 🟡")[0]
check(q.count("⏳ waits for") == 1 and "Tefa's word" in q, "... said again, the marker is replaced, not doubled")
rc, out = f(["note", "F-006", "Tefa: their own repo"])
q = read("FAULTS.md").split("### 🟡")[0]
check(rc == 0 and "⏳ waits for" not in q and "📝 %s: Tefa: their own repo" % NEW in q,
      "note puts the answer on the row, dated, and ends the wait")
rc, out = f(["add", "no-such-game", "x"])
check(rc == 2, "an owner with no board is refused")

# 4. written, check, fixed, gone
rc, out = f(["written", "F-006", "Lanes 0.135.0: the line fixed"])
text = read("FAULTS.md")
check(rc == 0 and "- `F-006` lanes · 🟡 written %s (Lanes 0.135.0: the line fixed)" % NEW in text,
      "written moves a row to the written group with today's date")
rc, out = f(["check"])
check("1 written fix(es) due" in out and "an old fault" in out and "a new fault" not in out,
      "check: only the fix older than the evidence time is due (%s)" % out[-90:])
rc, out = f(["check", "--close"])
text = read("FAULTS.md")
fixed = text.split("## FIXED")[1]
check("an old fault" in fixed and "checked by evidence" in fixed, "check --close moves it to FIXED, saying how")
check("a new fault" in text.split("## FIXED")[0], "the young fix stays")

rc, out = f(["fixed", "F-001", "seen working in a real run"])
check(rc == 0 and "seen working in a real run" in read("FAULTS.md").split("## FIXED")[1], "fixed moves a row to FIXED")
rc, out = f(["written", "F-007", "b013"])
check("FAULT F-007" in read("status", "game-x.md"), "a fix that is only written leaves the game's row open")
rc, out = f(["add", "game-x", "the holster is too high"])
_f = out.splitlines()[0]
rc, out = f(["fixed", _f, "seen in the headset, b014"])
check(rc == 0 and "FAULT %s:" % _f not in read("status", "game-x.md") and "FAULT F-007" in read("status", "game-x.md")
      and "seen in the headset, b014" in read("status", "closed", "game-x.md"),
      "a game's fault that is fixed takes its own row off the game's board, and only that one (F-583)")
rc, out = f(["gone", "F-005", "not ours: reported to its maker"])
check(rc == 0 and "CLOSED" in read("FAULTS.md").split("## FIXED")[1], "gone closes a row without a fix")
rc, out = f(["fixed", "F-999", "x"])
check(rc == 1, "an unknown number is refused")

# 4a. F-694: a game's fault first written, then fixed, takes its board row off too; F-702: a fix that did not hold
_c = open(conf, encoding="utf-8").read()
rc, out = f(["fixed", "F-007", "worn, b015"])
check(rc == 0 and "FAULT F-007" not in read("status", "game-x.md") and "worn, b015" in read("status", "closed", "game-x.md"),
      "a game's fault that was written first and is fixed now takes its board row off (F-694)")
rc, out = f(["reopen", "F-007", "the slide sticks again in b016"])
_open = read("FAULTS.md").split("## FIXED")[0]
check(rc == 0 and "- `F-007` game-x · 🔁 open again %s: the slide sticks again in b016" % NEW in _open
      and "`F-007`" not in read("FAULTS.md").split("## FIXED")[1], "reopen takes a closed fault out of FIXED, same number (F-702)")
check("FAULT F-007: still there: the slide sticks again in b016" in read("status", "game-x.md"), "... back on its game's board")
rc, out = f(["reopen", "F-007", "again"])
check(rc == 1 and "open already" in out, "... and an open one is not opened twice")
rc, out = f(["reopen", "F-006", "the line is wrong after a restart"])
_queue = read("FAULTS.md").split("### 🟡")[0]
check(rc == 0 and "`F-006` lanes · 🔁 open again" in _queue and "🟡 written" not in _queue,
      "a written Lanes fix that did not hold goes back to the fix queue")
rc, out = f(["fixed", "F-006", "seen right after a restart"])
check(rc == 0 and f(["reopen", "F-999", "x"])[0] == 1, "it closes as usual, and an unknown number is refused")

# 4b. a row that says it is not fixed is never closed by the check (one was, on the real list, 2026-12-10)
sys.path.insert(0, TOOLS)
import faults as FMOD  # noqa: E402
_book = FMOD.load(B)
_book.rows["written"].append("- `F-090` lanes · 🟡 written %s (from the old list) · (re-test, not fixed yet): a fault nobody fixed" % OLD)
FMOD.store(B, _book)
rc, out = f(["check", "--close"])
check("a fault nobody fixed" in read("FAULTS.md").split("## FIXED")[0], "a row that says it is not fixed is never closed by the check")

# 4c. F-496 (0.137.6): a written fix that waits for a run nobody has done yet is not proved by silence
_book = FMOD.load(B)
for _i, _words in enumerate(("test passes here, to be seen on the Workshop's next job", "built, to be worn",
                             "not yet re-tried by a stranger", "not run yet", "seen working only with its next game run")):
    _book.rows["written"].append("- `F-09%d` lanes · 🟡 written %s (%s) · a run-only fault %d" % (_i + 1, OLD, _words, _i))
FMOD.store(B, _book)
rc, out = f(["check", "--close"])
_open = read("FAULTS.md").split("## FIXED")[0]
check(all("a run-only fault %d" % _i in _open for _i in range(5)),
      "a fix that waits for a run (to be seen, to be worn, not run yet ...) is never closed by silence")
check("waits for a run" in out, "the check lists them as waiting for a run (%s)" % out[-120:])

# 4d. F-768 (0.145.1): only what is said about the FIX keeps it on the list, not the fault's own old words
_book = FMOD.load(B)
_book.rows["written"] += [
    "- `F-101` lanes · 🟡 written %s (Lanes 0.1.0: done, its test passes) · read from the code, not tried: an old-words fault" % OLD,
    "- `F-102` lanes · 🟡 written %s (Lanes 0.1.0: done) · a noted fault · 📝 %s: not run yet on the Workshop" % (OLD, NEW),
    "- `F-103` lanes · 🟡 written %s (from the old list) · not seen since: an old-list fault" % OLD]
FMOD.store(B, _book)
rc, out = f(["check", "--close"])
_open, _shut = read("FAULTS.md").split("## FIXED")
check("an old-words fault" in _shut, "a fix whose old fault text says 'not tried' closes after the quiet weeks (F-768)")
check("a noted fault" in _open, "a note written since that says 'not run yet' keeps it (F-768)")
check("an old-list fault" in _open, "a row from the old list is still read whole (F-768)")
# F-768, second half: the fault's own board row is found whatever tag it carries by now
def own_fault(gate, words):
    fault = f(["add", "game-x", words])[1].splitlines()[0]
    board = read("status", "game-x.md")
    line = next(l for l in board.split("\n") if "FAULT %s:" % fault in l)
    write(os.path.join(B, "status", "game-x.md"), board.replace(line, line.replace("[PD]", "[%s]" % gate, 1)))
    return fault, line.split("[ID ")[1].split("]")[0]


_f, _id = own_fault("VR CLAUDE", "the lamp flickers")
rc, out = f(["fixed", _f, "seen on the pretend headset"])
check(rc == 0 and "FAULT %s:" % _f not in read("status", "game-x.md"), "a fault row that moved on to [VR CLAUDE] goes too (F-768)")
_f, _id = own_fault("VR USER", "the door is too loud")
rc, out = f(["fixed", _f, "measured"])
check("FAULT %s:" % _f in read("status", "game-x.md") and "STILL ON THE BOARD: [VR USER] %s" % _id in out,
      "one that waits for the person stays, and says how it closes (%s)" % out[-150:])
_f, _id = own_fault("VR USER", "the boat rocks")
rc, out = f(["fixed", _f, "worn", "--quote", "the boat is fine now"])
check("FAULT %s:" % _f not in read("status", "game-x.md") and "the boat is fine now" in read("status", "closed", "game-x.md"),
      "... and goes on their words (F-768)")

# 4e. F-767 (0.145.1): the four ways a written fix that IS proven leaves the list
_f, _id = own_fault("VR USER", "the torch is dim")
f(["written", _f, "b020: brighter; not worn by Tefa"])
rc, out = sh([sys.executable, os.path.join(TOOLS, "featureid.py"), "close", "game-x", _id, "--quote", "the torch is great", "--board", B, "--no-push"], env=ENV)
_open, _shut = read("FAULTS.md").split("## FIXED")
check(rc == 0 and "%s fixed with it" % _f in out and "`%s`" % _f in _shut and "the torch is great" in _shut and "`%s`" % _f not in _open,
      "the person's word on a feature closes the written fault behind it (F-767; %s)" % out[-120:])
check(not sh(["git", "-C", B, "status", "--porcelain"], env=ENV)[1], "... in one save, nothing left behind")
_tests = os.path.join(T, "tests")
write(os.path.join(_tests, "lamp_test.py"), "# F-111: the lamp\ncheck(ok, 'the door shuts (F-112)')\nrow = '- `F-113` lanes'\n# F-114\n")
_book = FMOD.load(B)
_book.rows["written"] += ["- `F-11%d` lanes · 🟡 written %s (%s) · fault eleven-%d" % (n, NEW, w, n) for n, w in (
    (1, "Lanes 0.1.0"), (2, "Lanes 0.1.0"), (3, "Lanes 0.1.0"), (4, "Lanes 0.1.0: not yet met with a real game"))]
FMOD.store(B, _book)
rc, out = f(["proven", "0.2.0", "--tests", _tests])
_open, _shut = read("FAULTS.md").split("## FIXED")
check("its own test passes on Lanes 0.2.0: lamp_test.py" in _shut and all("eleven-%d" % n in _shut for n in (1, 2)),
      "a release proves the fixes its tests name (F-767; %s)" % out[-80:])
check(all("eleven-%d" % n in _open for n in (3, 4)), "... never one a test only uses as a made-up row, or that waits for a run")
with open(os.path.join(TOOLS, "release.sh"), encoding="utf-8") as _f:
    check('faults.py" proven "$VERSION"' in _f.read(), "release.sh runs that once a version is out for everybody (F-767)")
_book = FMOD.load(B)
_book.rows["written"].append("- `F-120` lanes · 🟡 written %s (Lanes 0.1.0) · the slow start" % OLD)
_book.rows["queue"].append("- `F-121` lanes · %s: slow again, F-120 did not hold" % NEW)
FMOD.store(B, _book)
rc, out = f(["check", "--close"])
check("the slow start" in read("FAULTS.md").split("## FIXED")[0] and "goes-on F-120 F-121" in out, "a fix an open fault names stays, and says how it leaves (F-767)")
rc, out = f(["goes-on", "F-120", "F-121"])
check(rc == 0 and "goes on as F-121" in read("FAULTS.md").split("## FIXED")[1], "... it goes on as the newer one (F-767)")
f(["fixed", "F-121", "x"])

# 5. the Keeper's code job becomes a Lanes fault
rc, out = sh([sys.executable, os.path.join(TOOLS, "keeper.py"), "tofault", "2026-11-11-224001-lanes-test.md"], env=ENV)
check(rc == 0 and "is now Lanes fault F-" in out, "a Keeper code job becomes a Lanes fault (%s)" % out[-90:])
check(not os.path.exists(os.path.join(B, "keeper", "queue", "2026-11-11-224001-lanes-test.md"))
      and os.path.exists(os.path.join(B, "keeper", "queue", "done", "2026-11-11-224001-lanes-test.md")),
      "... and leaves the queue, so the hourly wake stops")
check("Keeper job of 2026-11-11" in read("FAULTS.md") and "Lanes work: test two saves" in read("FAULTS.md"),
      "... with its words in the fault")

# 6. piles
sys.path.insert(0, TOOLS)
os.environ.update(LANES_CONFIG=conf, LANES_CONF=conf)
import piles  # noqa: E402
rows = piles.report(B, ROOT, everything=True)
text = "\n".join(l for _, l in rows)
over = "\n".join(l for o, l in rows if o)
check("Lanes faults waiting for a fix round: 1" in over, "piles: the Lanes queue is over its limit (%s)" % over[:80])
check("game-x 1" in over and "mod-ideas" not in text, "piles: an old inbox note counts, a permanent record does not")
check("Keeper jobs older than a day: 0" in text, "piles: the emptied Keeper queue is no pile")
check("for a game run" in text and "not yet seen working: " in text, "piles: the written fixes say what they wait for (F-767; %s)" % text.split("not yet seen working")[1][:120])

print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
