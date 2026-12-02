"""gr_checkin_test.py - tools/gr_checkin.py (0.127.0, issue #25): GitHub links read from a project's research notes,
the last pass's date from its INDEX.md, moved and quiet sources told apart. No network (LANES_GR_FAKE)."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "gr_checkin.py")
failed = 0


def check(what, ok):
    global failed
    print(("ok    " if ok else "FAIL  ") + what)
    failed += not ok


d = tempfile.mkdtemp()
proj = os.path.join(d, "game-vr")
os.makedirs(os.path.join(proj, "external-research"))
os.makedirs(os.path.join(proj, "engine-research"))
with open(os.path.join(proj, "external-research", "INDEX.md"), "w", encoding="utf-8") as f:
    f.write("# research\n\n_Previous: **Last `/gr` pass: 2026-11-20 (sweep) - CHECK-IN.** x_\n"
            "_Previous: **Last `/gr` pass: 2026-11-01 (sweep) - FULL.** y_\n"
            "See https://github.com/someone/vr-tool and https://github.com/orgs/skipme/x\n")
with open(os.path.join(proj, "engine-research", "notes.md"), "w", encoding="utf-8") as f:
    f.write("Built on github.com/other/quiet-lib.git and https://github.com/someone/vr-tool again.\n")
fake = os.path.join(d, "fake.json")
json.dump({"someone/vr-tool": {"commits": [{"commit": {"committer": {"date": "2026-11-25T10:00:00Z"},
                                                       "message": "fix the hands\n\nmore"}}],
                               "release": {"published_at": "2026-11-26T00:00:00Z", "tag_name": "v2"}},
           "other/quiet-lib": {"commits": [], "release": {"published_at": "2026-10-01T00:00:00Z", "tag_name": "v1"}}},
          open(fake, "w"))
env = dict(os.environ, LANES_GR_FAKE=fake)
out = subprocess.run([sys.executable, TOOL, proj], capture_output=True, text=True, env=env).stdout
check("both research folders are read, a repo named twice counts once, an orgs/ link is not a repo",
      "2 GitHub source(s)" in out)
check("the newest last pass is the date it checks from", "since the last pass (2026-11-20)" in out)
check("a source that moved is named with its newest commit and release",
      "MOVED  someone/vr-tool: 1+ commit(s), newest 2026-11-25 fix the hands; release 2026-11-26 v2" in out)
check("an old release is not news", "quiet-lib" not in out and "1 did not move." in out)
js = json.loads(subprocess.run([sys.executable, TOOL, proj, "--since", "2026-11-27", "--json"], capture_output=True,
                               text=True, env=env).stdout)
check("--since overrides the index's date", js["since"] == "2026-11-27")
os.remove(os.path.join(proj, "external-research", "INDEX.md"))
r = subprocess.run([sys.executable, TOOL, proj], capture_output=True, text=True, env=env)
check("no date anywhere: it says so and asks for --since (exit 2)", r.returncode == 2 and "--since" in r.stdout)
print("gr_checkin_test.py: " + ("all passed" if not failed else "%d FAILED" % failed))
sys.exit(1 if failed else 0)
