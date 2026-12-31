"""shiptest_test.py - the test list before shipping (0.139.0, 2026-12-25).

In a temp folder: a pretend board with a finished feature, one whose test waits, one that is only planned work and a
void one. Checks: what is missing is worked out from the board; an entry needs what to look at and how to break it; an
ID goes on once; seen, skip, start, tick, fail (which files a fault), ready; the save check's line; the upload question.
Nothing is pushed. Exit 0 = pass."""
import json
import os
import subprocess
import sys
import tempfile

T = tempfile.mkdtemp(prefix="shiptest-")
os.environ["LANES_SAID_LOG"] = ""      # never this window's own talk (said.py)
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
GUARD = os.path.join(os.path.dirname(TOOLS), "hooks", "repo-guard.py")
B = os.path.join(T, "board")
fails = 0

BOARD = """## 1. Game X

OPEN (2026-12-01):
  [VR USER] `[ID GX-002]` WEAR b012: the weapon wheel.
  [PD] `[ID GX-003]` the hand wall, still to be built.

### Log
- 2026-12-01 something happened.
"""
REG = """# Feature IDs

## Game X (GX) <!-- game-x -->
- GX-001 the reload by hand
- GX-002 the weapon wheel
- GX-003 the hand wall
- GX-004 VOID (never built)
- GX-005 our own save switcher
"""


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def sh(args, env=None, stdin=None, cwd=None):
    p = subprocess.run(args, env=env, input=stdin, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def git(args):
    return sh(["git", "-C", B, "-c", "core.autocrlf=false"] + args)


def st(*args):
    return sh([sys.executable, os.path.join(TOOLS, "shiptest.py")] + list(args) + ["--board", B, "--no-push"], env=ENV)


def page():
    with open(os.path.join(B, "ship-tests", "game-x.md"), encoding="utf-8") as f:
        return f.read()


os.makedirs(os.path.join(B, "status", "closed"))
for name, text in (("status/game-x.md", BOARD), ("feature-ids.md", REG),
                   ("status/closed/game-x.md", "# Closed\n\n\n\n- 2026-11-30 GX-001 (done)\n- 2026-11-30 GX-005 (done)\n"),
                   ("FAULTS.md", "# Faults\n\n## OPEN\n\n## FIXED\n")):
    with open(os.path.join(B, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
conf = os.path.join(T, "lanes.conf")
with open(conf, "w", encoding="utf-8") as f:
    f.write("feature_ids = on\nship_tests = on\nfaults = on\ndisplay_name = Tefa\nboard = %s\n" % B.replace("\\", "/"))
ENV = dict(os.environ, LANES_CONFIG=conf, LANES_CONF=conf, LANES_STATE_DIR=os.path.join(T, "state"),
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.invalid")
git(["init", "-q"])
git(["add", "-A"])
sh(["git", "-C", B, "commit", "-q", "-m", "start"], env=ENV)

# 1. off means off
off = os.path.join(T, "off.conf")
with open(off, "w", encoding="utf-8") as f:
    f.write("ship_tests = off\n")
rc, out = sh([sys.executable, os.path.join(TOOLS, "shiptest.py"), "missing", "game-x", "--board", B],
             env=dict(ENV, LANES_CONFIG=off, LANES_CONF=off))
check(rc == 3 and "off" in out, "the extra switched off: the tool says so and does nothing")

# 2. missing comes from the board
rc, out = st("missing", "game-x")
check(rc == 1 and "GX-001" in out and "GX-002" in out and "GX-005" in out, "finished and built features are missing")
check("GX-003" not in out, "a feature with only a work row is not built yet: not missing")
check("GX-004" not in out, "a void feature is not missing")

with open(os.path.join(B, "status", "game-x.md"), "a", encoding="utf-8", newline="\n") as f:
    f.write("- `[ID GX-077]` a number nobody entered\n")
rc, out = st("missing", "game-x")
check("GX-077" in out and "not in feature-ids.md" in out, "a number used on the board but never entered is named")
with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write(BOARD)

# 3. add
rc, out = st("add", "game-x", "GX-001", "The reload by hand")
check(rc == 2 and "--look" in out, "an entry with nothing to look at is refused")
rc, out = st("add", "game-x", "GX-001", "The reload by hand", "--look", "the magazine goes in", "--break",
             "let go half way", "--area", "Weapons", "--seen", "robot 2026-12-01 b010: works")
check(rc == 0 and "- [ ] **GX-001** The reload by hand" in page() and "## Weapons" in page(), "add writes the entry")
check("  - Try to break it: let go half way" in page() and "  - So far: robot 2026-12-01" in page(),
      "... with how to break it and who saw it work")
rc, out = st("add", "game-x", "GX-001", "again", "--look", "a", "--break", "b")
check(rc == 1 and "already" in out, "the same feature goes on the list once")
rc, out = st("skip", "game-x", "GX-005", "our own tool")
rc, out = st("add", "game-x", "GX-002", "The wheel", "--look", "it opens", "--break", "open it in a menu", "--area", "Buttons")
check(page().index("## Buttons") < page().index("## Not on this list"), "a new area goes above the left-off part")
check("nobody has tried it yet" in page(), "an entry nobody tried says exactly that")
rc, out = st("missing", "game-x")
check(rc == 0, "with every feature on the list or left off, nothing is missing")

# 4. an everyday test
rc, out = st("seen", "game-x", "GX-002", "robot 2026-12-02 b012: works")
rc, out = st("seen", "game-x", "GX-002", "Tefa 2026-12-03: great")
check("  - So far: robot 2026-12-02 b012: works; Tefa 2026-12-03: great" in page(), "seen adds up, and replaces 'nobody'")

# 5. the big test
rc, out = st("tick", "game-x", "GX-001", "Tefa: fine")
check(rc == 2 and "start" in out, "no tick before the big test is started")
rc, out = st("ready", "game-x")
check(rc == 1 and "never started" in out, "not ready before it")
rc, out = st("start", "game-x", "b020")
check(rc == 0 and "build b020" in page(), "start names the build")
rc, out = st("tick", "game-x", "GX-001", "Tefa: fine")
rc, out = st("ready", "game-x")
check(rc == 1 and "1 of 2" in out, "half ticked is not ready")
rc, out = st("fail", "game-x", "2", "the wheel sticks open")
with open(os.path.join(B, "FAULTS.md"), encoding="utf-8") as f:
    faults = f.read()
check("the wheel sticks open" in faults and "FAILED: the wheel sticks open" in page(), "a fail goes on the fault list")
rc, out = st("tick", "game-x", "GX-002", "Tefa: fixed, fine")
rc, out = st("ready", "game-x")
check(rc == 0 and "all 2 entries ticked on b020" in out, "every entry ticked on that build: ready (%s)" % out[:120])


# 6. the upload question
def guard(cmd, cwd=T):
    return sh([sys.executable, GUARD], env=ENV, stdin=json.dumps({"tool_name": "Bash", "cwd": cwd, "tool_input": {"command": cmd}}))


rc, out = guard("gh release create v1.0.0 -R me/game-x mod.zip")
check(rc == 0 and not out, "a ready mod uploads without a question")
rc, out = st("start", "game-x", "b021")
check("- [x]" not in page(), "a new big test clears every tick")
rc, out = guard("gh release create v1.0.0 -R me/game-x mod.zip")
check("\"ask\"" in out and "2 of 2" in out, "an upload with unticked entries asks first")
rc, out = guard("gh release create v0.1.0 -R me/game-x mod.zip --prerelease")
check(rc == 0 and not out, "a pre-release (a test build) goes through")
rc, out = guard("gh release create v1.0.0 -R me/other-app app.zip")
check(rc == 0 and not out, "a project with no list goes through")
os.makedirs(os.path.join(T, "game-x"))
rc, out = guard("gh release create v1.0.0 mod.zip", cwd=os.path.join(T, "game-x"))
check("\"ask\"" in out, "the project is known from the folder too")

# 7. no line without an ID, and a feature that leaves the mod takes its line along
rc, out = st("add", "game-x", "-", "a line with no ID", "--look", "a", "--break", "b")
check(rc == 2 and "every line carries its feature ID" in out, "a line without an ID is refused")
rc, out = st("add", "game-x", "new", "the torch in the hand", "--look", "it lights", "--break", "drop it", "--area", "Hands")
check(rc == 0 and "**GX-007** the torch in the hand" in page(), "`new` gives it the next ID")
with open(os.path.join(B, "feature-ids.md"), encoding="utf-8") as f:
    check("- GX-007 the torch in the hand" in f.read(), "... which is in the ID list too")


def fid(*args):
    return sh([sys.executable, os.path.join(TOOLS, "featureid.py")] + list(args) + ["--board", B, "--no-push"], env=ENV)


rc, out = fid("remove", "game-x", "GX-002")
check(rc == 2 and "GX-002" in page(), "a feature leaves only on the person's words")
rc, out = fid("remove", "game-x", "GX-002", "--quote", "no wheel after all")
with open(os.path.join(B, "status", "game-x.md"), encoding="utf-8") as f:
    board = f.read()
check(rc == 0 and "**GX-002**" not in page() and "The wheel" not in page(), "its line is off the test list (%s)" % out[:100])
check("- GX-002: removed from the project" in page() and "no wheel after all" in page(), "... with a dated note")
check("[ID GX-002" not in board and "GX-003" in board, "its board row is gone, the others stay")
check("STILL NAMED in status/game-x.md" in out, "... and the fault row that still speaks of it is named")
rc, out = st("missing", "game-x")
check(rc == 0, "a removed feature is never missing (%s)" % out[:120])
rc, log = git(["status", "--short"])
check(not log.strip(), "everything is in the commit (%s)" % log[:120])

bulk = os.path.join(T, "bulk.txt")
with open(bulk, "w", encoding="utf-8") as f:
    f.write("> Filled backwards.\n## Doors\nGX-009 | A door | it opens | push it twice | nobody\n")
rc, out = st("fill", "game-x", bulk)
check(rc == 1 and "GX-009 is not in feature-ids.md" in out and "Doors" not in page(), "fill writes nothing while a line is wrong")
with open(bulk, "w", encoding="utf-8") as f:
    f.write("> Filled backwards.\n## Doors\nnew | A door | it opens | push it twice | nobody has tried it yet\n")
rc, out = st("fill", "game-x", bulk)
check(rc == 0 and "**GX-008** A door" in page() and "Filled backwards." in page(), "fill writes the lines and gives new IDs")

# 8. the save check names a game with a feature that has no line
with open(os.path.join(B, "feature-ids.md"), "a", encoding="utf-8", newline="\n") as f:
    f.write("- GX-009 the lamp\n")
code = ("import sys; sys.path.insert(0, %r); import shiptest; print(shiptest.save_note(%r, ['game-x']))" % (TOOLS, B))
rc, out = sh([sys.executable, "-c", code], env=ENV)
check("game-x" not in out, "F-776: an idea that only has a number is not called finished (%s)" % out[:120])
with open(os.path.join(B, "status", "game-x.md"), encoding="utf-8") as f:
    _was = f.read()
_at = _was.index("  [")
with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write(_was[:_at] + "  [USER] `[ID GX-009]` **THE LAMP: the plan waits for Tefa's yes.**\n" + _was[_at:])
rc, out = sh([sys.executable, "-c", code], env=ENV)
check("game-x" not in out, "F-773: a row that waits for a yes to a plan is not 'built, a test waits' (%s)" % out[:120])
with open(os.path.join(B, "status", "game-x.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write(_was)
_builds = os.path.join(T, "builds", "game-x", "GX-009")
os.makedirs(_builds)
with open(conf, "a", encoding="utf-8") as f:
    f.write("builds = %s\n" % os.path.join(T, "builds").replace("\\", "/"))
rc, out = sh([sys.executable, "-c", code], env=ENV)
check("game-x (1)" in out, "the save check names the game (%s)" % out[:160])
# F-735 (2026-12-28, the Workshop): only this list was short, and the box's headline said "CLOSE WHAT WAS ANSWERED"
code = ("import sys; sys.path.insert(0, %r); import featureid as F; F.recent_projects = lambda b, h=12: ['game-x']; "
        "r = F.save_reasons(%r); print(F.save_headline(r)); print(F.save_words(r)[0]); "
        "print(F.save_headline([('answered', ['a', 'b'], 3, '')])); print(F.save_headline([('no_id', ['a'], 1, ''), "
        "('inbox', ['c'], 2, '')])); print(F.save_headline([('many', ['a'], 9, '')])); print(repr(F.save_headline([])))" % (TOOLS, B))
rc, out = sh([sys.executable, "-c", code], env=ENV)
said = (out.splitlines() + [""] * 6)[:6]
check(said[0] == "1 FEATURE WITH NO LINE ON THE TEST LIST: WRITE IT, THEN END" and said[1] == "['game-x']",
      "F-735: a short test list is named in the headline, not answered tests (%s)" % said[0])
check(said[2] == "3 ANSWERED TESTS STILL OPEN: CLOSE THEM, THEN END", "F-735: answered tests are (%s)" % said[2])
check(said[3] == "1 HEADSET TEST WITH NO ID, 2 OLD INBOX NOTES: SEE THE BOARDS ROW, THEN END",
      "F-735: two reasons are both named (%s)" % said[3])
check("9 HEADSET TESTS ON 1 BOARD" in said[4] and said[5] == "''", "F-735: too many tests on a board; nothing to do = no headline (%s)" % said[4:])
rc, out = st("skip", "game-x", "all", "an app, not a mod")
rc, out = st("missing", "game-x")
check(rc == 0 and "No test list for this project: an app" in page(), "a project can be left without a list, with why")

print("shiptest_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
