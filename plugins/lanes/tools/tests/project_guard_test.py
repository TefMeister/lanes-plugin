"""project_guard_test.py - one session writes into a game's files at a time (hooks/project-guard.py, 0.106.1).

The fault it stops (2026-11-06, home PC): two sessions worked The Darkness at once with no claim held, and the second
overwrote the first's b016 program. Run: python project_guard_test.py   (exit 0 = all passed)
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "..", "..", "hooks", "project-guard.py")
T = tempfile.mkdtemp(prefix="lanes-project-guard-")
REC = os.path.join(T, "record")
os.makedirs(REC)
with open(os.path.join(REC, "games.tsv"), "w", encoding="utf-8") as f:
    f.write("# project\tstore\tid\ttitle\nthe-darkness-vr\tfolder\t\tThe Darkness\nvisceral-re8-vr\tsteam\t1\tVillage\n")
with open(os.path.join(T, "lanes.conf"), "w", encoding="utf-8") as f:
    f.write("project_guard = on\n")
ENV = dict(os.environ, LANES_STATE_DIR=os.path.join(T, "state"), LANES_GAMES_RECORD=REC,
           LANES_CONFIG=os.path.join(T, "lanes.conf"))
fails = 0


def run(payload):
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(payload).encode(), capture_output=True, env=ENV)
    return r.returncode, r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace")


def edit(sid, path):
    return run({"hook_event_name": "PreToolUse", "tool_name": "Edit", "session_id": sid,
                "tool_input": {"file_path": path}})


def check(what, ok):
    global fails
    fails += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + what)


DARK = "D:/clones/github-backups-pd/the-darkness-vr/src/vr.cpp"
check("session A edits The Darkness: passes and holds it", edit("A", DARK)[0] == 0)
rc, out = edit("B", "E:/builds/the-darkness-vr/b016/game.exe")
check("session B writing into The Darkness's builds is refused", rc == 2 and "the-darkness-vr" in out)
check("session B may work another game", edit("B", "D:/clones/visceral-re8-vr/lua/grip.lua")[0] == 0)
check("a file outside every project passes", edit("C", "D:/clones/claude-memory/status/the-darkness-vr.md")[0] == 0)
check("session A keeps working its own game", edit("A", DARK)[0] == 0)
rc, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "B", "prompt": "please take over the-darkness-vr"})
check("the person's \"take over\" hands it to B", rc == 0 and "now holds the-darkness-vr" in out)
check("now B may edit it", edit("B", DARK)[0] == 0)
check("and A is refused", edit("A", DARK)[0] == 2)
run({"hook_event_name": "SessionEnd", "session_id": "B"})
check("B's end gives back what it held (A may edit again)", edit("A", DARK)[0] == 0)
# 0.119.1: a released lane claim ends the hold (Developer PC, 2026-11-20: a saved, released /pd still blocked the next)
check("A holds The Darkness again", edit("A", DARK)[0] == 0)
check("and B is refused while A holds it", edit("B", DARK)[0] == 2)
r = subprocess.run([sys.executable, HOOK, "release-project", "the-darkness-vr"], capture_output=True, env=ENV)
check("release-project says the hold ended", r.returncode == 0 and b"ended with the claim" in r.stdout)
check("after the claim is released B may edit it", edit("B", DARK)[0] == 0)
r = subprocess.run([sys.executable, HOOK, "release-project", "visceral-re8-vr"], capture_output=True, env=ENV)
check("releasing a project nobody holds is quiet", r.returncode == 0 and not r.stdout.strip())
with open(os.path.join(HERE, "..", "lane-claim.sh"), encoding="utf-8") as f:
    check("lane-claim.sh calls it on a release", "release-project" in f.read())
run({"hook_event_name": "SessionEnd", "session_id": "B"})
# 0.118.2: another session's message quoting "take over" is not the person's word (Developer PC, 2026-11-19)
rc, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "B", "prompt":
               '<cross-session-message from="x">Tefa said "take over the-darkness-vr" to the other window'
               '</cross-session-message>'})
check("a quoted \"take over\" in another session's message hands nothing over", rc == 0 and "holds" not in out)
check("so A keeps it", edit("A", DARK)[0] == 0 and edit("B", DARK)[0] == 2)
rc, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "B",
               "prompt": "<pasted_content>... take over the-darkness-vr ...</pasted_content>"})
check("a pasted \"take over\" hands nothing over", "holds" not in out)
rc, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "B", "prompt": "take over the darkness vr please"})
check("\"the darkness vr\" with spaces is understood", "now holds the-darkness-vr" in out)
rc, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "A", "prompt": "Take over The Darkness"})
check("capitals and no \"-vr\" are understood", "now holds the-darkness-vr" in out)
rc, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "A", "prompt": "take over visceral re8"})
check("\"visceral re8\" finds visceral-re8-vr", "now holds visceral-re8-vr" in out)
rc, out = run({"hook_event_name": "UserPromptSubmit", "session_id": "A", "prompt": "take over the washing"})
check("a \"take over\" naming no project says so", "names no project" in out and "holds" not in out)
run({"hook_event_name": "SessionEnd", "session_id": "A"})
# a hold whose last write is older than HOLD_H counts as left over
hold = os.path.join(T, "state", "projects-held", "the-darkness-vr.json")
with open(hold, "w", encoding="utf-8") as f:
    json.dump({"session": "GONE", "since": 0, "last": time.time() - 4 * 3600, "since_iso": "old"}, f)
check("a hold untouched for over 3 hours does not block", edit("D", DARK)[0] == 0)
# 0.130.0: a fresh hold whose Claude window has closed does not block either
with open(hold, "w", encoding="utf-8") as f:
    json.dump({"session": "CLOSED", "since": time.time(), "last": time.time(), "since_iso": "now", "pid": 4}, f)
if os.name == "nt":
    check("a fresh hold whose window is gone does not block", edit("E", DARK)[0] == 0)
with open(hold, "w", encoding="utf-8") as f:
    json.dump({"session": "LIVE", "since": time.time(), "last": time.time(), "since_iso": "now"}, f)
check("a fresh hold that names no window still blocks", edit("F", DARK)[0] == 2)
# F-088 (2026-11-25): a /pd edited four files with a script while another session held the project; only the next Edit
# was stopped. A shell `git commit` inside a held project is now checked too (the moment work would collide).
def shell(sid, command, cwd="C:/"):
    return run({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": sid, "cwd": cwd,
                "tool_input": {"command": command}})


rc, out = shell("G", 'cd "D:/clones/github-backups-pd/the-darkness-vr" && git add -A && git commit -m "script edits"')
check("a shell commit into a project another session holds is refused", rc == 2 and "the-darkness-vr" in out)
check("... also through git -C", shell("G", 'git -C D:/clones/the-darkness-vr commit -am x')[0] == 2)
check("... and from the window's own folder", shell("G", "git commit -am x", cwd="D:/clones/the-darkness-vr/src")[0] == 2)
check("reading the project's git is never refused", shell("G", "git -C D:/clones/the-darkness-vr log -3")[0] == 0)
check("a commit in another game passes", shell("G", "git -C D:/clones/visceral-re8-vr commit -am y")[0] == 0)
check("the holder's own commit passes", shell("LIVE", "git -C D:/clones/the-darkness-vr commit -am z")[0] == 0)
# F-538 (0.138.1): a claimed game's board page and saved prompt are the claiming window's
run({"hook_event_name": "SessionEnd", "session_id": "LIVE"})
ROOT = os.path.join(T, "clones")
BOARD = os.path.join(ROOT, "claude-memory")
INBOX = os.path.join(ROOT, "visceral-re8-vr", "modding-notes", "inbox")
os.makedirs(INBOX)
os.makedirs(os.path.join(BOARD, "status"))
with open(os.path.join(T, "lanes.conf"), "w", encoding="utf-8") as f:
    f.write("project_guard = on\nboard = %s\nroot = %s\n" % (BOARD, ROOT))
PAGE, PROMPT = (os.path.join(BOARD, d, "visceral-re8-vr.md") for d in ("status", "next"))
run({"hook_event_name": "SessionEnd", "session_id": "B"})


def claim(sid, project="visceral-re8-vr"):
    return subprocess.run([sys.executable, HOOK, "claim-project", project, "/pd"], capture_output=True, text=True,
                          env=dict(ENV, CLAUDE_CODE_SESSION_ID=sid)).stdout


edit("PLAIN", "D:/clones/visceral-re8-vr/lua/grip.lua")
check("a game only written in, not claimed: another window may still write its board page", edit("GR", PAGE)[0] == 0)
check("a claim does not take a game out of another window's hands", "another open window" in claim("PD"))
run({"hook_event_name": "SessionEnd", "session_id": "PLAIN"})
check("a claim is quiet when the game is free", claim("PD") == "")
rc, out = edit("GR", PAGE)
check("claimed: another window's write to its board page is refused, with where to put it", rc == 2 and "inbox" in out)
check("... and to its saved prompt, in any copy of the board",
      edit("GR", PROMPT)[0] == 2 and edit("GR", "E:/other/claude-memory/next/visceral-re8-vr.md")[0] == 2)
check("the claiming window writes both", edit("PD", PAGE)[0] == 0 and edit("PD", PROMPT)[0] == 0)
check("another game's page passes", edit("GR", os.path.join(BOARD, "status", "the-darkness-vr.md"))[0] == 0)
edit("PD", "D:/clones/visceral-re8-vr/lua/grip.lua")
check("the claim lasts when its window writes on", edit("GR", PAGE)[0] == 2)
check("a commit that names the page is refused",
      shell("GR", 'cd "%s" && git add status/visceral-re8-vr.md && git commit -m x' % BOARD.replace("\\", "/"))[0] == 2)
check("a commit of something else on the board passes, also when it reads the page",
      shell("GR", 'cd "%s" && cat status/visceral-re8-vr.md; git add FAULTS.md && git commit -m x' % BOARD.replace("\\", "/"))[0] == 0)
# F-659 (0.143.1): 2026-12-25, 20:54: a claimed game's board page was written from another window, by the shell
GAME = os.path.join(ROOT, "visceral-re8-vr").replace("\\", "/")
BRD = BOARD.replace("\\", "/")
for what, cmd in [
        ("a redirect into the claimed game's board page", 'echo "- row" >> "%s/status/visceral-re8-vr.md"' % BRD),
        ("... behind a cd", 'cd %s && printf "x\\n" > next/visceral-re8-vr.md' % BRD),
        ("sed -i on it", "sed -i 's/a/b/' %s/status/visceral-re8-vr.md" % BRD),
        ("a copy over it", "cp /tmp/new.md %s/status/visceral-re8-vr.md" % BRD),
        ("saving it with Lanes' own tool", 'python ~/tools/gitsave.py save %s -m "x" -- status/visceral-re8-vr.md' % BRD),
        ("a copy into the game's folder", "cp build/a.dll %s/mod/a.dll" % GAME),
        ("tee into it", "make 2>&1 | tee %s/log.txt" % GAME),
        ("deleting in it", "rm -f %s/mod/a.dll" % GAME)]:
    rc, out = shell("GR", cmd)
    check("refused from another window: " + what, rc == 2 and "visceral-re8-vr" in out)
    check("... and passes from the claiming one", shell("PD", cmd)[0] == 0)
rc, out = run({"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "session_id": "GR", "cwd": "C:/",
               "tool_input": {"command": "Set-Content -Path '%s/status/visceral-re8-vr.md' -Value 'x'" % BRD}})
check("refused from another window: PowerShell's Set-Content", rc == 2)
for what, cmd in [
        ("reading it", "cat %s/status/visceral-re8-vr.md | head -5; grep -n 'a > b' %s/mod/x.cpp 2>/dev/null" % (BRD, GAME)),
        ("copying out of it", "cp %s/mod/a.dll ./a.dll" % GAME),
        ("its text put somewhere else", "sed -n 1,5p %s/status/visceral-re8-vr.md > /tmp/x.txt" % BRD),
        ("a copy of it on a scratch folder", "cp -r x C:/Temp/visceral-re8-vr/"),
        ("another game's page", "echo x >> %s/status/the-darkness-vr.md" % BRD),
        ("a new note in its inbox", "echo x > %s/modding-notes/inbox/2026-12-28-gr-shell.md" % GAME),
        ("a commit message that mentions a write", "git commit -m 'sed -i > %s/status/visceral-re8-vr.md'" % BRD)]:
    rc, out = shell("GR", cmd)
    check("passes: " + what, rc == 0 and "PROJECT GUARD" not in out)
inside = "python - <<'E'\nopen('%s/status/visceral-re8-vr.md', 'w').write('x')\nE" % BRD
rc, out = shell("GR", inside)
check("a program that writes from inside: let through, and told who holds the game", rc == 0 and "claimed by another window" in out)
check("... once", "claimed" not in shell("GR", inside)[1])
check("a shell write takes no hold", shell("GR", "echo x > D:/clones/the-darkness-vr/a.txt")[0] == 0 and edit("PD", DARK)[0] == 0)
# F-660 (2026-12-25): a time limit that ran out in one window ended the game another window had started
ENV["LANES_PG_ANY_OS"] = "1"
for cmd in ("timeout 100 python x.py", "cd a && timeout -k 5 100 ./run.sh", "FOO=1 timeout $T make", 'bash -c "timeout 5 x"'):
    rc, out = shell("GR", cmd)
    check("refused: " + cmd, rc == 2 and "time limit" in out)
for cmd in ("grep -rn 'timeout 5 cat' .", "python x.py --timeout 5", "cmd //c timeout /t 5", 'git commit -m "no timeout 5 any more"',
            "curl --connect-timeout 5 http://x"):
    check("passes: " + cmd, shell("GR", cmd)[0] == 0)
note = os.path.join(INBOX, "2026-12-24-gr-new.md")
check("a NEW inbox note is welcome", edit("GR", note)[0] == 0)
with open(note, "w", encoding="utf-8") as f:
    f.write("x")
check("changing one that is there is not", edit("GR", note)[0] == 2)
r = subprocess.run([sys.executable, HOOK, "release-project", "visceral-re8-vr"], capture_output=True, text=True, env=ENV)
check("giving the claim back names the notes left meanwhile", "1 note(s)" in r.stdout and "2026-12-24-gr-new.md" in r.stdout)
check("and the page is free again", edit("GR", PAGE)[0] == 0)
with open(os.path.join(HERE, "..", "lane-claim.sh"), encoding="utf-8") as f:
    check("lane-claim.sh tells it when a claim is taken", "claim-project" in f.read())
check("bad input passes (never fails closed)",
      subprocess.run([sys.executable, HOOK], input=b"not json", capture_output=True, env=ENV).returncode == 0)
sys.exit(1 if fails else 0)
