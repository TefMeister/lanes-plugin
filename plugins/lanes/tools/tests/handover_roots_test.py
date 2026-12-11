"""handover_roots_test.py - the close-out box reads each clone once (0.135.10, F-025). Exit 0 = pass."""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import handover as H  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


# F-025 (Workshop 2026-11-24): the box listed `builds` twice: `builds =` names the repo on its own, and the same repo
# also sits in the clone root, so it was read once per way in
t = tempfile.mkdtemp()
root = os.path.join(t, "github-backups")
for name in ("builds", "game-vr"):
    subprocess.run(["git", "init", "-q", os.path.join(root, name)], check=True)
rows = H.scan_roots(H.roots_from({"root": root, "builds": os.path.join(root, "builds")}))
names = sorted(r["name"] for r in rows)
check(names == ["builds", "game-vr"], "each clone is read once, however many ways lead to it: %s" % names)
print("handover_roots_test.py: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
