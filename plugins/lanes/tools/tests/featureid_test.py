"""featureid_test.py - feature IDs on board rows (0.128.0, 2026-12-03).

In a temp folder: a pretend board (a git repo with status/ and feature-ids.md) holding three builds of one feature, a
work row with the same ID, a row with two IDs and a row with none. Checks: a close needs the person's words; the newest
test row closes and every older one with the ID is crossed off into status/closed/; the work row stays; a two-ID row is
only ticked; new hands out the next number; tag writes IDs; the weekly list carries the IDs and its ticks close rows;
the gate board prints the IDs first; 0.134.0: one line per feature, games and rows on hold left out, the tidy, the
live list. Nothing is pushed. Exit 0 = pass."""
import os
import re
import subprocess
import sys
import tempfile

T = tempfile.mkdtemp(prefix="featureid-")
os.environ["LANES_SAID_LOG"] = ""      # never this window's own talk (said.py)
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
FID = os.path.join(TOOLS, "featureid.py")
B = os.path.join(T, "board")
fails = 0

BOARD = """## 1. Game X

OPEN (2026-12-01):
  [VR USER] `[ID GX-001]` WEAR PORT b012: the reload by hand, newest.
      a wrapped second line of the newest row.
  [PD] `[ID GX-001]` the other guns' moving parts (work, not a test).
  [VR USER] `[ID GX-002]` `[ID GX-001]` WEAR PORT b011: the wheel and the reload.
  [VR USER] `[ID GX-001]` WEAR PORT b010: the reload, first try.
  [FLAT] `[ID GX-003]` run b012 on the pretend headset.
  [VR USER] a row nobody gave an ID, b009.

### Log
- 2026-12-01 something happened.
"""

REG = """# Feature IDs

## Game X (GX) <!-- game-x -->
- GX-001 the reload by hand
- GX-002 the weapon wheel
- GX-003 the pretend headset run
"""


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def sh(args, env=None, cwd=None):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def git(args):
    return sh(["git", "-C", B, "-c", "core.autocrlf=false"] + args)


def fid(args):
    return sh([sys.executable, FID] + args + ["--board", B, "--no-push"], env=ENV)


def read(*parts):
    with open(os.path.join(B, *parts), encoding="utf-8") as f:
        return f.read()


def setup():
    os.makedirs(os.path.join(B, "status"))
    with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(BOARD)
    with open(os.path.join(B, "feature-ids.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(REG)
    git(["init", "-q"])
    git(["add", "-A"])
    git(["commit", "-q", "-m", "start"])


conf = os.path.join(T, "lanes.conf")
with open(conf, "w", encoding="utf-8") as f:
    f.write("feature_ids = on\ndisplay_name = Tefa\nboard = %s\n" % B.replace("\\", "/"))
ENV = dict(os.environ, LANES_CONFIG=conf, LANES_CONF=conf, LANES_STATE_DIR=os.path.join(T, "state"),
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid")
setup()

# 1. off means off
off = os.path.join(T, "off.conf")
with open(off, "w", encoding="utf-8") as f:
    f.write("feature_ids = off\n")
rc, out = sh([sys.executable, FID, "show", "game-x", "--board", B], env=dict(ENV, LANES_CONFIG=off, LANES_CONF=off))
check(rc == 3 and "off" in out, "the extra switched off: the tool says so and does nothing")

# 2. show lists the rows with their IDs
rc, out = fid(["show", "game-x"])
check(rc == 0 and "GX-002 GX-001" in out and "(no ID)" in out, "show lists every open row with its IDs")

# 3. no words, no close
rc, out = fid(["close", "game-x", "GX-001"])
check(rc == 2 and "silence closes nothing" in out, "a close with no --quote is refused")
check("b012" in read("status", "game-x.md"), "... and the board is untouched")

# 4. the close
rc, out = fid(["close", "game-x", "GX-001", "--quote", "GX-001 done, the reload works"])
board = read("status", "game-x.md")
closed = read("status", "closed", "game-x.md")
check(rc == 0, "close GX-001 runs (%s)" % out.replace("\n", " | ")[:200])
check("reload by hand, newest" not in board and "wrapped second line" not in board, "the newest test row left the board, wrapped line too")
check("b010" not in board, "the older b010 row of the same feature was crossed off")
check("other guns' moving parts" in board and "STILL OPEN (work" in out, "the [PD] work row with that ID stays, and is named")
check("[ID GX-002]" in board and "[ID GX-001 ✅]" in board and "b011" in board,
      "the two-ID row is ticked on GX-001 and stays for GX-002")
check("GX-003" in board and "a row nobody gave an ID" in board, "rows of other features stay")
check("### Log" in board and board.index("### Log") > board.index("b011"), "the log below the block is untouched")
check('Tefa: "GX-001 done, the reload works"' in closed and "(done)" in closed and "crossed off" in closed,
      "status/closed/ keeps both rows with the words that closed them")
rc2, log = git(["log", "--oneline", "-1"])
check("closed on Tefa's word" in log, "one commit says whose word closed it")

# 5. the second ID closes the two-ID row
rc, out = fid(["close", "game-x", "GX-002", "--quote", "wheel done"])
board = read("status", "game-x.md")
check(rc == 0 and "b011" not in board, "closing GX-002 too takes the two-ID row off")

# 6. new: the next number, never reused
rc, out = fid(["new", "game-x", "the hand wall"])
check(rc == 0 and out.strip().splitlines()[-1] == "GX-004", "new gives the next free number (GX-004)")
check("- GX-004 the hand wall" in read("feature-ids.md"), "... and writes it under the game's heading")
# F-819 (0.146.2): a new ID says that its board row is still to be written, or writes it
_r = subprocess.run([sys.executable, FID, "new", "game-x", "said and rowed", "--board", B, "--no-commit"], capture_output=True, text=True, encoding="utf-8", env=ENV)
check(_r.stdout.strip().splitlines()[-1] == "GX-005" and "NO BOARD ROW carries it yet" in _r.stdout and "[ID GX-005]" not in read("status/game-x.md"),
      "F-819: new without --row says the board row is still to be written (and the ID stays the last line)")
_r = subprocess.run([sys.executable, FID, "new", "game-x", "rowed by the tool", "--row", "build the wall grab", "--board", B, "--no-commit"], capture_output=True, text=True, encoding="utf-8", env=ENV)
check(_r.stdout.strip().splitlines()[-1] == "GX-006" and "  [PD] `[ID GX-006]` build the wall grab" in read("status/game-x.md") and "NO BOARD ROW" not in _r.stdout,
      "F-819: new --row writes the [PD] row with the ID onto the board")
_r = subprocess.run([sys.executable, FID, "new", "game-x", "a test row", "--row", "wear it: the wall", "--gate", "vr user", "--board", B, "--no-commit"], capture_output=True, text=True, encoding="utf-8", env=ENV)
check("  [VR USER] `[ID GX-007]` wear it: the wall" in read("status/game-x.md"), "F-819: --gate gives the row another tag")
_sx = [l for l in read("status/game-x.md").splitlines() if "GX-006" not in l and "GX-007" not in l]
with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as _f:
    _f.write("\n".join(_sx) + "\n")
_fi = [l for l in read("feature-ids.md").splitlines() if not re.match(r"- GX-00[567] ", l)]
with open(os.path.join(B, "feature-ids.md"), "w", encoding="utf-8", newline="\n") as _f:
    _f.write("\n".join(_fi) + "\n")

# 7. tag: suggestion, then writing
rc, out = fid(["tag", "game-x"])
check(rc == 0 and "a row nobody gave an ID" in out and "suggest" in out, "tag lists the row with no ID")
n = [l.split()[0] for l in out.splitlines() if "nobody gave" in l][0]
rc, out = fid(["tag", "game-x", "%s=new" % n])
board = read("status", "game-x.md")
check(rc == 0 and "[VR USER] `[ID GX-005]` a row nobody gave" in board, "tag N=new writes a new ID right after the gate tag")

# 8. the weekly list and its ticks
rc, out = fid(["weekly"])
lst = [os.path.join(B, "test-queue", f) for f in os.listdir(os.path.join(B, "test-queue"))][0]
with open(lst, encoding="utf-8") as f:
    text = f.read()
check(rc == 0 and "GX-005" in text and "{game-x#" in text, "the weekly list holds each test with its ID and its key")
check("GX-003" not in text, "... only the tests a person does ([VR USER], [USER]), not a [FLAT] run")
with open(lst, "w", encoding="utf-8") as f:
    f.write(text.replace("[ ] GX-005", "[x] GX-005"))
rc, out = fid(["ticks", lst])
board = read("status", "game-x.md")
check(rc == 0 and "a row nobody gave" not in board, "a ticked line closes its row")
check("GX-003" in board, "an unticked row stays")

# 9. a block emptied by closes says none
rc, out = fid(["close", "game-x", "GX-003", "--quote", "ran fine"])
board = read("status", "game-x.md")
check("[PD]" in board and "OPEN (2026-12-01): none" not in board, "a block with a row left keeps its date line")

# 9b. 0.129.1: a plain-name heading holding another game's IDs, and a row naming its ID bare
with open(os.path.join(B, "feature-ids.md"), "a", encoding="utf-8", newline="\n") as f:
    f.write("\n## Another Game\n- AG-001 not this game's\n")
with open(os.path.join(B, "status", "game-x.md"), encoding="utf-8") as f:
    body = f.read()
body = body.replace("OPEN (2026-12-01):\n", "OPEN (2026-12-01):\n  [VR USER] GX-002 (named bare) the wheel again, b013.\n", 1)
with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write(body)
rc, out = fid(["tag", "game-x"])
check("suggest GX-002" in out and "named in the row" in out, "a row that names its ID bare is given that ID")
check("AG-001" not in out, "suggestions never come from another game's IDs")
rc, out = fid(["new", "game-x", "after a foreign heading"])
reg = read("feature-ids.md")
check(out.strip().splitlines()[-1] == "GX-006" and reg.index("GX-006") < reg.index("## Another Game"),
      "a new ID goes after the game's last ID, not under the last heading")

# 10. prefix
rc, out = fid(["prefix", "game-y", "GY", "Game Y"])
check(rc == 0 and "## Game Y (GY) <!-- game-y -->" in read("feature-ids.md"), "prefix gives a new game its heading")
rc, out = fid(["prefix", "game-z", "GY"])
check(rc == 2, "a prefix already taken by another game is refused")

# 11. the gate board puts the IDs first
gate = os.path.join(TOOLS, "gate-scan.sh")
with open(os.path.join(B, "status", "game-x.md"), "a", encoding="utf-8") as f:
    f.write("")
git(["branch", "-M", "main"])
git(["update-ref", "refs/remotes/origin/main", "HEAD"])
rc, out = sh(["bash", gate, B], env=dict(ENV, LANES_NO_FETCH="1"))
row = [l for l in out.splitlines() if "moving parts" in l]
check(bool(row) and row[0].split("moving parts")[0].find("GX-001") >= 0 and "[ID" not in row[0],
      "gate-scan prints the ID at the front of the row, not inside it (%s)" % (row[0].strip()[:90] if row else out[-200:]))

# F-816 (0.146.2): the board's row loop starts no helper program per row (five per row made 900 rows take 2 min 32 s
# on Windows, holding the save queue of whoever ran it beside a save); the one allowed is the old-shell fallback
with open(gate, encoding="utf-8") as f:
    _loop = f.read().split("while IFS= read -r row; do", 1)[1].split("done < <(printf", 1)[0]
check(len([l for l in _loop.splitlines() if "$(" in l.replace("$((", "") and not l.strip().startswith("#")]) == 1,
      "F-816: the gate board's row loop runs no helper program per row (%d line(s) that do)" % len([l for l in _loop.splitlines() if "$(" in l.replace("$((", "") and not l.strip().startswith("#")]))
with open(os.path.join(B, "status", "game-x.md"), encoding="utf-8") as f:
    _gx = f.read()
_extra = "  [vr user @home] `[ID GX-001 \u2705]` `[ID GX-777]` the speed check row, second ID open\n"
with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write(re.sub(r"(?m)^(OPEN \([^\n]*\n)", lambda m: m.group(1) + _extra, _gx, count=1))
git(["add", "status/game-x.md"]); git(["commit", "-q", "-m", "a row with a ticked and an open ID"]); git(["update-ref", "refs/remotes/origin/main", "HEAD"])
rc, out = sh(["bash", gate, B], env=dict(ENV, LANES_NO_FETCH="1"))
row = [l for l in out.splitlines() if "the speed check row" in l]
check(bool(row) and "GX-777 the speed check row" in row[0] and "GX-001" not in row[0] and "[ID" not in row[0] and "`" not in row[0],
      "F-816: a small-letter two-word tag, a ticked ID dropped, the open one in front: as before (%s)" % (row[0].strip()[:90] if row else out[-300:]))
with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write(_gx)
git(["add", "status/game-x.md"]); git(["commit", "-q", "-m", "back"]); git(["update-ref", "refs/remotes/origin/main", "HEAD"])

# 0.131.0: a note line under the OPEN line, before the first row, is not the end of the block (Mad Max and Prototype,
# 2026-12-05: `show` listed nothing and `close` found no row)
sys.path.insert(0, os.path.dirname(HERE))
import featureid as FIDMOD  # noqa: E402
_at, _rows = FIDMOD.open_block(["OPEN (2026-12-05):", "  <!-- a note from an earlier session -->",
                                "  Build PC: the game sits in another folder", "  [VR USER] [ID MM-003] wear it",
                                "  [FLAT] watch it", "", "## more"])
check(_at == 0 and [r.tag for r in _rows] == ["VR USER", "FLAT"] and _rows[0].ids() == ["MM-003"],
      "notes before the first row are skipped, and the rows after them are read (%s)" % [r.tag for r in _rows])

# 0.134.0: the list stays short (Tefa 2026-12-10: 425 lines, 47 real). A fresh board for it.
B2 = os.path.join(T, "board2")
os.makedirs(os.path.join(B2, "status"))
LONG = "\n".join("  [VR USER] `[ID GY-%03d]` WEAR b0%02d: feature %d." % (k, 20 + k, k) for k in range(10, 20))
with open(os.path.join(B2, "status", "game-y.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("## Game Y\n\nOPEN (2026-12-10):\n"
            "  [VR USER] `[ID GY-001]` WEAR b015: the reload, newest.\n"
            "  [VR USER] `[ID GY-001]` WEAR b014: the reload, older.\n"
            "  [VR USER] `[ID GY-001]` WEAR b013: the reload, oldest.\n"
            "  [VR USER] `[ID GY-002]` (ANSWERED 2026-12-09: the cause was the game's own) the legs.\n"
            "  [VR USER] `[ID GY-003]` b012 WORN 2026-12-09, Tefa: \"the doors are great\".\n"
            "  [VR USER] a row with no ID.\n" + LONG + "\n\n## Log\n")
with open(os.path.join(B2, "status", "game-z.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("## Game Z\n\n\u23f8\ufe0f **PAUSED 2026-11-04 \u2014 Tefa's decision.**\n\nOPEN (2026-11-04):\n"
            "  [VR USER] `[ID GZ-001]` WEAR b003: never worn.\n\n")
with open(os.path.join(B2, "feature-ids.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("# Feature IDs\n\n## Game Y (GY) <!-- game-y -->\n- GY-001 x\n")
sh(["git", "-C", B2, "init", "-q"])
sh(["git", "-C", B2, "add", "-A"])
sh(["git", "-C", B2, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "start"])


def fid2(args):
    return sh([sys.executable, FID] + args + ["--board", B2, "--no-push"], env=ENV)


def read2(*parts):
    with open(os.path.join(B2, *parts), encoding="utf-8") as f:
        return f.read()


rc, out = fid2(["weekly"])
wk = [f for f in os.listdir(os.path.join(B2, "test-queue")) if f != "headset-list.txt"][0]
text = read2("test-queue", wk)
check(rc == 0 and text.count("GY-001") == 1 and "the reload, newest" in text and "oldest" not in text,
      "one line per feature: only the newest row of GY-001 is listed")
check("GZ-001" not in text and "game-z" in text and "PAUSED" in text,
      "a paused game's tests are left out and named at the bottom")
check("2 older copies" in text, "the older copies are counted at the bottom (%s)" % [l for l in text.splitlines() if "Left out" in l])
check(os.path.isfile(os.path.join(B2, "test-queue", "headset-list.txt")), "weekly also writes the live list")

rc, out = fid2(["tidy", "game-y"])
check(rc == 1, "tidy exits 1 when a named board needs a hand (%s)" % out[-120:])
check("READS AS ANSWERED" in out and "the legs" in out, "an ANSWERED row is named")
check("the doors are great" in out or out.count("READS AS ANSWERED") >= 2, "a WORN row with the person's words is named")
check("NO ID" in out and "more than 8" in out, "a row with no ID and more than 8 tests are named")
rc, out = fid2(["tidy", "game-z"])
check(rc == 0 and "on hold" in out, "a paused game is tidy (%s)" % out[-120:])

rc, out = fid2(["hold", "game-y", "--row", "7", "waits for the next build"])
board = read2("status", "game-y.md")
check(rc == 0 and "\u23f8\ufe0f HOLD (waits for the next build" in board and "`[ID GY-010]` \u23f8" in board,
      "hold --row puts the row on hold after its ID")
live = read2("test-queue", "headset-list.txt")
check("GY-010" not in live and "GY-011" in live, "... and the live list loses it at once")
rc, out = fid2(["unhold", "game-y", "--row", "7"])
check("HOLD" not in read2("status", "game-y.md").split("OPEN")[1].split("## Log")[0], "unhold --row takes it off again")
rc, out = fid2(["hold", "game-y", "--row", "8-9,11", "a range"])
check(rc == 0 and read2("status", "game-y.md").count("HOLD (a range") == 3, "hold --row takes a list and a range")
fid2(["unhold", "game-y", "--row", "1-16"])
rc, out = fid2(["hold", "game-y", "RE-style restart from zero"])
board = read2("status", "game-y.md")
check(rc == 0 and board.index("\u23f8\ufe0f HOLD: RE-style restart") < board.index("OPEN (") and "GY-001" not in read2("test-queue", "headset-list.txt"),
      "hold puts the whole game on hold above its OPEN line, and the live list drops it")
rc, out = fid2(["hold", "game-y"])
check(rc == 0 and "already on hold" in out, "a second hold says so")
rc, out = fid2(["unhold", "game-y"])
check(rc == 0 and "HOLD:" not in read2("status", "game-y.md") and "GY-001" in read2("test-queue", "headset-list.txt"),
      "unhold puts the game back on the list")
rc, out = fid2(["close", "game-y", "GY-001", "--quote", "reload works"])
rc2, log = sh(["git", "-C", B2, "show", "--stat", "--oneline", "HEAD"])
check("headset-list.txt" in log and "closed on Tefa's word" in log, "a close rebuilds the live list in the same commit")

rc, out = fid2(["tidy", "--recent"])
check(rc == 1 and "game-y:" in out and "game-z" not in out.split("featureid:")[0].replace("game-z: tidy", ""),
      "tidy --recent looks at the boards changed lately and names what needs a hand (%s)" % out[:120].replace("\n", " | "))

_a = FIDMOD.Row(0, ["  [VR USER] `[ID GY-001]` WEAR b015: the reload."])
_b = FIDMOD.Row(0, ["  [VR USER] `[ID GY-001]` \u23f8\ufe0f HOLD (waits, 2026-12-10): WEAR b015: the reload."])
check(_a.key() == _b.key(), "a hold never changes a row's key (a list ticked before the hold still finds the row)")

# F-481 (0.137.4): a fully ticked row with an old "*(closed ...)*" row glued under it closes, by its row number
B3 = os.path.join(T, "board3")
os.makedirs(os.path.join(B3, "status"))
with open(os.path.join(B3, "status", "game-w.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("## 1. Game W\n\nOPEN (2026-12-18):\n"
            "  [USER] `[ID GW-001 \u2705]` `[ID GW-002 \u2705]` WEAR b035: the wear report, sorted.\n"
            "  *(closed 2026-11-28: answered; the hands are `[ID GW-002]`)* [VR USER] `[ID GW-005]` `[ID GW-003]` WEAR b034.\n"
            "  [PD] `[ID GW-003]` the work row.\n\n### Log\n")
with open(os.path.join(B3, "feature-ids.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("# Feature IDs\n\n## Game W (GW) <!-- game-w -->\n- GW-001 a\n- GW-002 b\n- GW-003 c\n- GW-005 d\n")
for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
    sh(["git", "-C", B3, "-c", "core.autocrlf=false"] + a)
rc, out = sh([sys.executable, FID, "close", "game-w", "--row", "1", "--quote", "all done", "--board", B3, "--no-push"],
             env=ENV)
with open(os.path.join(B3, "status", "game-w.md"), encoding="utf-8") as f:
    b3 = f.read()
check(rc == 0 and "CLOSED" in out and "WEAR b035" not in b3 and "the work row" in b3,
      "a fully ticked row closes even with an old closed row under it (%s)" % out[:140].replace("\n", " | "))

# F-773 (0.145.1): a [USER] row that asks something is a question, not a headset test
for words, want in (("**THE PLAN WAITS FOR TEFA'S YES**: the trees", True), ("\u2753 FOR TEFA: leave the armor, or fuller?", True),
                    ("**MAY THE REPO GO PUBLIC?** (asked)", True), ("**THE FLAT COUNTER, a question for Tefa:** off?", True),
                    ("**LOOK AT THE GLOVES TOGETHER** (built)", False), ("wear b012: does the reload feel right?", False)):
    check(FIDMOD.Row(0, ["  [USER] `[ID GW-007]` " + words]).asks is want, "F-773: %s = %s" % (words[:40].encode("ascii", "ignore").decode(), "a question" if want else "a test"))
check(not FIDMOD.Row(0, ["  [VR USER] `[ID GW-007]` waits for Tefa's yes"]).asks, "F-773: a [VR USER] row is always a test")
# F-773 again (0.146.1): more ways of asking, and a research row with nothing built is no finished feature
for words, want in (("**A YES IS ASKED FOR: THE PLAN FOR REDUX IN THE HEADSET** (written 2026-12-31, nothing of it built)", True),
                    ("**THE NEW HOLSTER PLAN** needs Tefa's yes before a line is written", True),
                    ("**THE GLOVES**: look at them together, b014", False)):
    check(FIDMOD.Row(0, ["  [USER] `[ID GW-007]` " + words]).asks is want, "F-773 again: %s = %s" % (words[:40], "a question" if want else "a test"))
for gate, words, want in (("FLAT", "**ONE START: DOES REDUX TAKE A NEW RULE WRITTEN AS TEXT?** (prepared 2026-12-31): start it, look at the lamp", True),
                          ("USER", "**THE PLAN** (written, nothing of it built): one yes", True),
                          ("FLAT", "**DOES THE KNIFE HIT NOW?** b041 installed: swing at the crate", False),
                          ("VR USER", "wear b036: the reload", False),
                          ("PD", "**DOES THE GAME KEEP ITS OWN TWO-EYE DRAWING?** read the frame routine", False)):
    check(FIDMOD.Row(0, ["  [%s] `[ID GW-007]` %s" % (gate, words)]).research is want, "F-773 again: [%s] %s = %s" % (gate, words[:34], "nothing built" if want else "a built test or work"))
sys.path.insert(0, os.path.dirname(FID))
import shiptest as SHIPMOD
_rows = [FIDMOD.Row(0, ["  [USER] `[ID GW-008]` **A YES IS ASKED FOR: THE PLAN** (nothing of it built)"]),
         FIDMOD.Row(1, ["  [FLAT] `[ID GW-008]` **ONE START: DOES THE GAME TAKE A NEW RULE?** (prepared): start it once"]),
         FIDMOD.Row(2, ["  [FLAT] `[ID GW-009]` b041 installed: swing at the crate"])]
check(SHIPMOD.state_of(_rows, "GW-008") == "work" and SHIPMOD.state_of(_rows, "GW-009") == "test",
      "F-773 again: a plan that waits and one research start are work, not 'built, a test waits'; a real test still is")
with open(os.path.join(B3, "status", "game-w.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("## 1. Game W\n\nOPEN (2026-12-31):\n  [USER] `[ID GW-001]` **THE PLAN WAITS FOR TEFA'S YES**\n"
            "  [VR USER] `[ID GW-002]` wear b036\n\n### Log\n")
rc, out = sh([sys.executable, FID, "weekly", "--board", B3, "--no-push"], env=ENV)
with open(os.path.join(B3, "test-queue", "headset-list.txt"), encoding="utf-8") as f:
    b3 = f.read()
check("[ ] GW-002" in b3 and "[ ] GW-001" not in b3 and "Questions for you" in b3 and "?  GW-001" in b3,
      "F-773: the list keeps the question apart, without a box to tick")

print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
