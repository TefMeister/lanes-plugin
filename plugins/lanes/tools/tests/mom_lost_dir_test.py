"""mom_lost_dir_test.py - Menu-o-matiC's "lost" pictures go to a fixed work folder, never into the folder it is run
from (0.137.2, F-473).

2026-12-17, Prototype: run from its own folder, `menu_o_matic.py run` wrote menu-o-matic-lost\\ inside the Lanes code
clone, and the close-out box said NOT SAVED. Checks: with no --lost-dir the folder is under the Lanes state folder
(LANES_STATE_DIR here), absolute, and not under the folder it was started from; a --lost-dir given still wins. Exit 0
= pass."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MOM = os.path.join(os.path.dirname(HERE), "menu-o-matic")
sys.path.insert(0, MOM)
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


state = tempfile.mkdtemp(prefix="mom-state-")
os.environ["LANES_STATE_DIR"] = state
os.chdir(MOM)                                  # started from its own folder, as on 2026-12-17
import argparse  # noqa: E402
import mom_run as M  # noqa: E402

a = argparse.Namespace(lost_dir=None)            # menu_o_matic.py run's default since 0.137.2
lost = M.lost_dir_of(a)
check(os.path.isabs(lost), "the lost folder is a full path (%s)" % lost)
check(os.path.normcase(lost).startswith(os.path.normcase(state)), "it is under the Lanes state folder")
check(not os.path.normcase(lost).startswith(os.path.normcase(MOM)), "it is not inside the folder it was run from")
a = argparse.Namespace(lost_dir=os.path.join(state, "mine"))
check(M.lost_dir_of(a) == os.path.join(state, "mine"), "a --lost-dir given still wins")
print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
