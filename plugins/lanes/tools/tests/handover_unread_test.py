#!/usr/bin/env python3
"""handover_unread_test.py - a clone nobody could look into is never called SAVED (F-637, 0.141.1). Made-up clones, no git."""
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout

T = tempfile.mkdtemp(prefix="unread-")
os.environ["LANES_STATE_DIR"], os.environ["LANES_CONFIG"] = os.path.join(T, "state"), os.path.join(T, "none.conf")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import handover as H  # noqa: E402
import switch_off as S  # noqa: E402

bad = 0


def check(what, ok):
    global bad
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + what)


looks = {}
NEVER, ONCE, FINE = os.path.join(T, "never"), os.path.join(T, "once"), os.path.join(T, "fine")
DIRTY = os.path.join(T, "dirty")


def state(repo):
    looks[repo] = looks.get(repo, 0) + 1
    if repo == NEVER or (repo == ONCE and looks[repo] == 1):
        return 0, 0, 0, H.UNREAD, "h"
    return (1 if repo == DIRTY else 0), 0, 0, "", "h"


H.repo_state, H.UNREAD_WAITS_S, H.read_conf, H.roots_from = state, (0, 0), dict, lambda conf: [T]
H.repos_in = lambda root: [ONCE, FINE]
rows = H.scan_roots([T])
green, lines, n = H.saved_report([T], rows)
check("busy for a moment: looked at again, and SAVED", green and n == 2 and looks == {ONCE: 2, FINE: 1})
check("... the headline is SAVED", "**SAVED**" in H.headline([T], rows, green) and "NOT" not in H.headline([T], rows, green))

H.repos_in = lambda root: [NEVER, FINE]
looks.clear()
rows = H.scan_roots([T])
green, lines, n = H.saved_report([T], rows)
check("never readable: not green, and looked at three times", not green and looks[NEVER] == 3)
check("... said by name, as UNKNOWN", lines[0].startswith("HANDOVER: UNKNOWN") and "never" in lines[0] and "The other 1 " in lines[0])
check("... the headline too", "**UNKNOWN**" in H.headline([T], rows, green) and "NEVER" in H.headline([T], rows, green))
out = io.StringIO()
with redirect_stdout(out):
    code = H.main(["check"])
check("... and the check's exit code is 2 (could not look)", code == 2 and "UNKNOWN" in out.getvalue())
S.run = lambda cmd: (2, out.getvalue()) if "handover.py" in cmd[1] else (0, "")
os.environ.pop("LANES_SWITCH_OFF_FAKE", None)
why = S.save_reasons()
check("the switch-off waits for it, and says why", len(why) == 1 and "could not" in why[0])

H.repos_in = lambda root: [NEVER, DIRTY]
rows = H.scan_roots([T])
green, lines, n = H.saved_report([T], rows)
check("with unsaved work beside it: NOT SAVED, the unread one still named", "NOT SAVED" in lines[0] and any("never" in x for x in lines[1:])
      and "**NOT SAVED**" in H.headline([T], rows, green) and H.exit_code(green, [T], lines) == 1)
print("handover_unread_test: %s" % ("all right" if not bad else "%d wrong" % bad))
sys.exit(1 if bad else 0)
