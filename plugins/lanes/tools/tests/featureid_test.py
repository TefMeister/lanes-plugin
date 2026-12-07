"""featureid_test.py - feature IDs on board rows (0.128.0, 2026-12-03).

In a temp folder: a pretend board (a git repo with status/ and feature-ids.md) holding three builds of one feature, a
work row with the same ID, a row with two IDs and a row with none. Checks: a close needs the person's words; the newest
test row closes and every older one with the ID is crossed off into status/closed/; the work row stays; a two-ID row is
only ticked; new hands out the next number; tag writes IDs; the weekly list carries the IDs and its ticks close rows;
the gate board prints the IDs first. Nothing is pushed. Exit 0 = pass."""
import os
import subprocess
import sys
import tempfile

T = tempfile.mkdtemp(prefix="featureid-")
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

# 0.131.0: a note line under the OPEN line, before the first row, is not the end of the block (Mad Max and Prototype,
# 2026-12-05: `show` listed nothing and `close` found no row)
sys.path.insert(0, os.path.dirname(HERE))
import featureid as FIDMOD  # noqa: E402
_at, _rows = FIDMOD.open_block(["OPEN (2026-12-05):", "  <!-- a note from an earlier session -->",
                                "  Build PC: the game sits in another folder", "  [VR USER] [ID MM-003] wear it",
                                "  [FLAT] watch it", "", "## more"])
check(_at == 0 and [r.tag for r in _rows] == ["VR USER", "FLAT"] and _rows[0].ids() == ["MM-003"],
      "notes before the first row are skipped, and the rows after them are read (%s)" % [r.tag for r in _rows])

print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
