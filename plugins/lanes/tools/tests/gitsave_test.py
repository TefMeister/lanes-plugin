"""gitsave_test.py - the one safe way to save into a clone several windows share (0.138.1, fix round 2026-12-24;
F-502 F-524 F-525 F-527 F-562). Temp repos only, a local folder plays GitHub. Exit 0 = pass."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
HOOK = os.path.join(os.path.dirname(TOOLS), "hooks", "git-queue.py")
T = tempfile.mkdtemp(prefix="gitsave-")
os.environ["LANES_STATE_DIR"] = os.path.join(T, "state")
os.environ["LANES_CONFIG"] = os.path.join(T, "none.conf")
with open(os.environ["LANES_CONFIG"], "w", encoding="utf-8") as f:
    f.write("faults = on\nfeatureid = on\nfeature_ids = on\ngit_queue = on\nmachine_name = PC1\n")
os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
os.environ.pop("LANES_GIT_HOLD", None)
sys.path.insert(0, TOOLS)
import gitsave as G  # noqa: E402

G.PUSH_WAIT_S = 0.05
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


def git(d, *a):
    r = subprocess.run(["git", "-C", d, "-c", "core.hooksPath=/dev/null"] + list(a), capture_output=True, text=True)
    return r.stdout.strip()


def clone(name):
    d = os.path.join(T, name)
    subprocess.run(["git", "clone", "-q", HUB, d], capture_output=True)
    git(d, "config", "user.name", "t"), git(d, "config", "user.email", "t@example.invalid")
    git(d, "config", "core.hooksPath", os.path.join(T, "nohooks"))
    git(d, "config", "core.autocrlf", "false")
    return d


def put(d, name, text):
    with open(os.path.join(d, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def get(d, name):
    with open(os.path.join(d, name), encoding="utf-8") as f:
        return f.read()


HUB = os.path.join(T, "hub.git")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", HUB], capture_output=True)
A = clone("a")
FAULTS = "# Faults\n\n## OPEN\n\n### 🔴 Lanes: q\n\n### 🟡 w\n\n### 🎮 g\n\n### ⚪ o\n\n## FIXED\n"
put(A, "FAULTS.md", FAULTS), put(A, "other.md", "x\n"), os.makedirs(os.path.join(A, "status"))
put(A, "status/demo.md", "## Demo\n")
git(A, "add", "-A"), git(A, "commit", "-qm", "start"), git(A, "push", "-q", "-u", "origin", "HEAD:main")
git(A, "branch", "-q", "-u", "origin/main")
B = clone("b")

# ----- F-527: windows filing at the same moment, from two clones of the same notes
procs = [subprocess.Popen([sys.executable, os.path.join(TOOLS, "faults.py"), "add", "lanes", "window %d" % n, "--board",
                           (A, B)[n % 2]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace") for n in range(6)]
said = [p.communicate(timeout=100)[0] for p in procs]
numbers = [re.search(r"F-\d+", s).group(0) for s in said if re.search(r"F-\d+", s)]
hub = git(A, "fetch", "-q") + subprocess.run(["git", "-C", A, "show", "origin/main:FAULTS.md"], capture_output=True,
                                             text=True, encoding="utf-8").stdout
check(len(set(numbers)) == 6, "six windows filing at once get six different numbers (%s)" % ", ".join(sorted(numbers)))
check(all("window %d" % n in hub for n in range(6)), "and all six rows are on GitHub")
check(not G.rebase_open(A) and not G.rebase_open(B), "and no copy is left half way through a pull")

# ----- another PC saved the same line between our pull and our push: taken back and made again
C = clone("c")
G.level(A)
runs = []


def work():
    text = get(A, "other.md")
    runs.append(text)
    if len(runs) == 1:
        put(C, "other.md", "theirs\n"), git(C, "commit", "-qam", "theirs"), git(C, "push", "-q")
    put(A, "other.md", text + "ours %d\n" % len(runs))
    return G.save(A, [os.path.join(A, "other.md")], "ours")


r = G.whole(A, work)
check(r == ("pushed", "") and len(runs) == 2 and get(A, "other.md") == "theirs\nours 2\n",
      "another PC in between: our step is made again on top of theirs (%s, %d runs)" % (r, len(runs)))

# ... but never when the file held somebody's unsaved edit
G.level(C), put(A, "other.md", get(A, "other.md") + "unsaved by another window\n")
runs.clear()


def work2():
    runs.append(1)
    put(C, "other.md", "theirs again\n"), git(C, "commit", "-qam", "theirs2"), git(C, "push", "-q")
    put(A, "other.md", get(A, "other.md") + "mine\n")
    return G.save(A, [os.path.join(A, "other.md")], "ours again")


r = G.whole(A, work2)
check(r[0] == "kept" and len(runs) == 1 and "unsaved by another window" in get(A, "other.md"),
      "a file with another window's unsaved edit is never thrown back: kept here, and said (%s)" % (r,))
check(not G.rebase_open(A), "and the clash was undone, not left open")
git(A, "fetch", "-q"), git(A, "reset", "-q", "--hard", "origin/main")

# ----- F-527/F-502: what a cut-off save left behind
gd = os.path.join(A, ".git")
left = os.path.join(gd, "rebase-merge")
os.makedirs(left), put(left, "head-name", "refs/heads/main\n"), put(left, "onto", git(A, "rev-parse", "HEAD") + "\n")
put(left, "orig-head", git(A, "rev-parse", "HEAD") + "\n")
old = time.time() - 600
for p in [os.path.join(left, n) for n in os.listdir(left)] + [left]:
    os.utime(p, (old, old))
fit, said = G.mend(A)
check(fit and not os.path.isdir(left), "the folder of a pull that had finished is cleared (%s)" % "; ".join(said))

put(C, "other.md", "c side\n"), G.level(C), git(C, "commit", "-qam", "c side"), git(C, "push", "-q")
put(A, "other.md", "a side\n"), git(A, "commit", "-qam", "a side"), git(A, "fetch", "-q"), git(A, "rebase", "-q", "origin/main")
stuck = G.rebase_open(A)
for p in [os.path.join(stuck, n) for n in os.listdir(stuck)] + [stuck]:
    os.utime(p, (old, old))
head = git(A, "rev-parse", "HEAD")
put(A, "status/demo.md", "## Demo\nnew\n")
r = G.save(A, ["status/demo.md"], "on top")
check(r[0] == "refused" and git(A, "rev-parse", "HEAD") == head, "a real half-done pull: nothing is committed on top (%s)" % r[1][:40])
out = subprocess.run([sys.executable, os.path.join(TOOLS, "faults.py"), "add", "lanes", "lost?", "--board", A],
                     capture_output=True, text=True, encoding="utf-8", errors="replace")
check(out.returncode == 4 and "nothing was changed" in out.stdout and "lost?" not in get(A, "FAULTS.md"),
      "and the fault tool says so instead of writing")
git(A, "rebase", "--abort"), git(A, "reset", "-q", "--hard", "origin/main")

lock, ref = os.path.join(gd, "index.lock"), os.path.join(gd, "refs", "heads", "main.lock")
for p in (lock, ref):
    put(os.path.dirname(p), os.path.basename(p), ""), os.utime(p, (old, old))
real, G.git_since = G.git_since, lambda t: True
G.mend(A)
check(os.path.exists(lock), "an old lock stays while a git from before it still runs")
G.git_since = real
check(isinstance(real(old), bool) and real(time.time() + 60) in (True, False), "the look for a running git answers")
G.git_since = lambda t: False
put(A, "status/demo.md", "## Demo\nafter the lock\n")
r = G.save(A, ["status/demo.md"], "after the lock")
check(r[0] == "pushed" and not os.path.exists(ref), "old locks nobody owns are cleared and the save goes through %s" % (r,))
G.git_since = real
put(gd, "index.lock", "")
G.mend(A)
check(os.path.exists(lock), "a fresh lock is left alone (a git may be running)")
os.remove(lock)

# ----- F-562: pulls beside other fetches
stop = threading.Event()


def fetcher():
    while not stop.is_set():
        subprocess.run(["git", "-C", A, "fetch", "-q"], capture_output=True)


threads = [threading.Thread(target=fetcher) for _ in range(3)]
[t.start() for t in threads]
bad = [w for w in (G.level(A) for _ in range(12)) if w]
stop.set(), [t.join() for t in threads]
check(not bad, "12 times level beside three fetching windows, never refused %s" % bad[:1])

# ----- F-524: the queue
put_url = G.url_key
check(len({put_url(u) for u in ("https://github.com/X/Notes.git", "git" + "@github.com:X/notes.git", "https://t" + "@github.com/x/notes",
                                "ssh://git" + "@github.com/X/Notes.git")}) == 1, "one GitHub repo has one name, however it is written")
check(G.key_of(A) == G.key_of(B) and G.key_of(T) == G.ANY, "two clones of one repo share a queue; no clone = everybody")
check(G.try_take(["r1"], session="A") and not G.try_take(["r1"], session="B"), "the same repo waits")
check(bool(G.try_take(["r2"], session="B")), "another repo does not")
check(not G.try_take([G.ANY], session="C"), "a command whose repo cannot be told waits for everybody")
check(G.try_take(["r1"], session="A", pid=os.getpid()) == "inside", "a tool started by the holding command goes on inside it")
G.give_back(session="A"), G.give_back(session="B")
check(not os.path.exists(G.queue_file()), "given back: nothing left")
with open(G.queue_file(), "w", encoding="utf-8") as f:
    json.dump({"holds": [{"session": "Z", "pid": 0, "keys": ["r1"], "since": time.time() - 999},
                         {"session": "Y", "pid": 999999, "keys": ["r1"], "since": time.time()}]}, f)
check(bool(G.try_take(["r1"], session="A")), "a left-over hold and one of a program that is gone do not count")
G.give_back(session="A")

import importlib.util  # noqa: E402
spec = importlib.util.spec_from_file_location("gq", HOOK)
Q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(Q)
a, b = G.key_of(A), G.ANY
fa = A.replace("\\", "/")
cases = [("git -C '%s' commit -m x" % fa, {a}), ("cd %s && git add a && git push" % fa, {a}), ("git status; git log --grep=push", set()),
         ("ls .git/rebase-merge; git -C %s log -- commit" % fa, set()), ('R="%s"; git -C "$R" push' % fa, {a}),
         ("for r in a b; do git -C $r push; done", {b}), ("cat > x.md <<'EOF'\ngit push\nEOF\nls", set()),
         ("bash <<'EOF'\ngit push\nEOF", {b}), ("grep 'git commit' notes.md", set()), ("git stash list", set()),
         ("rtk git -c a.b=c -C %s merge x" % fa, {a}), ("(cd %s; git commit -m 'a; git push') | tail" % fa, {a}),
         ('$r = "%s"; git -C $r pull' % fa, {a}), ("git -C %s fetch -q" % fa, set())]
for cmd, want in cases:
    got = Q.repos_written(cmd, T)
    check(got == want, "queue: %s" % cmd.replace("\n", "\\n").replace(fa, "<a>")[:70] + ("" if got == want else "  got %s" % got))

r = subprocess.run([sys.executable, os.path.join(TOOLS, "gitsave.py"), "run", A, "--", sys.executable, "-c",
                    "import os,sys; sys.exit(7 if os.environ.get('LANES_GIT_HOLD') else 1)"])
check(r.returncode == 7, "run: a script of ours runs inside the turn, its own exit code comes back")
# ----- F-593 (0.141.1): the may-run bit of a new hook is saved with it, and nobody else's staged file goes along
D = clone("d")
git(D, "config", "core.fileMode", "false")
put(D, "hook", "#!/bin/sh\n"), put(D, "theirs.txt", "half done\n"), put(D, "plain.txt", "x\n")
git(D, "update-index", "--add", "--chmod=+x", "hook"), git(D, "add", "theirs.txt")
r = G.save(D, ["hook", "plain.txt"], "a new hook")
tree = git(D, "ls-tree", "origin/main", "hook", "plain.txt", "theirs.txt")
check(r == ("pushed", "") and "100755 blob" in tree and "\thook" in tree and "\tplain.txt" in tree, "a new hook keeps its may-run bit (%s)" % (r,))
check("theirs.txt" not in tree and git(D, "status", "--porcelain", "--", "hook", "plain.txt", "theirs.txt") == "A  theirs.txt", "another window's staged file stays staged, not saved")
git(D, "update-index", "--chmod=+x", "plain.txt")
r = G.save(D, ["plain.txt"], "the bit alone")
check(r == ("pushed", "") and "100755" in git(D, "ls-tree", "origin/main", "plain.txt"), "the bit alone is a change worth saving")
check(git(D, "status", "--porcelain", "--", "hook", "plain.txt", "theirs.txt") == "A  theirs.txt" and not [n for n in os.listdir(os.path.join(D, ".git")) if n.startswith("lanes-index")],
      "and nothing is left behind")

# ----- F-785 (0.145.1): a copy an aborted pull left on no branch; F-755: a repo by its name
E = clone("e")
git(E, "checkout", "-q", "--detach")
put(E, "other.md", "written on no branch\n")
r = G.save(E, ["other.md"], "on no branch")
check(r == ("pushed", "") and git(E, "symbolic-ref", "--short", "HEAD") == "main" and git(E, "rev-parse", "HEAD") == git(E, "rev-parse", "origin/main"),
      "a copy left on no branch is put back on its branch, and the save reaches GitHub (%s)" % (r,))
git(E, "checkout", "-q", "--detach", "HEAD~1")
put(E, "other.md", "on an older step\n")
r = G.save(E, ["other.md"], "on an older step")
check(r[0] == "refused" and "no branch" in r[1] and "switch main" in r[1], "a copy put on an older step on purpose is not touched, and says so (%s)" % (r,))
git(E, "checkout", "-q", "-f", "main")
put(E, "other.md", "kept on this PC first\n")
check(G.save(E, ["other.md"], "kept here", push=False) == ("committed", ""), "a save asked to stay here stays")
r = G.save(E, ["other.md"], "nothing new")
check(r == ("pushed", "") and git(E, "rev-parse", "HEAD") == git(E, "rev-parse", "origin/main"),
      "... and the next save sends it up, though nothing changed since (it said 'nothing to save', 2026-12-31) (%s)" % (r,))
check(G.save(E, ["other.md"], "nothing at all") == ("same", ""), "with nothing waiting it is still nothing to save")
LONE = os.path.join(T, "lone")
subprocess.run(["git", "init", "-q", "-b", "main", LONE], capture_output=True)
git(LONE, "config", "user.name", "t"), git(LONE, "config", "user.email", "t@example.invalid"), git(LONE, "config", "core.hooksPath", os.path.join(T, "nohooks"))
put(LONE, "a.md", "a\n")
check(G.save(LONE, ["a.md"], "first") == ("committed", ""), "a copy that follows nothing on GitHub never says pushed")
with open(os.environ["LANES_CONFIG"], "a", encoding="utf-8") as f:
    f.write("root = %s\nboard = %s\n" % (T.replace("\\", "/"), A.replace("\\", "/")))
put(E, "other.md", "by its name\n")
r = subprocess.run([sys.executable, os.path.join(TOOLS, "gitsave.py"), "save", "e", "-m", "by name", "--", "other.md"], capture_output=True, text=True)
check(r.returncode == 0 and "saved and pushed" in r.stdout and git(E, "log", "-1", "--format=%s") == "by name", "a repo's name does for its folder (%s)" % r.stdout.strip())
check(G.top_of(G.place("board")) == G.top_of(A), "'board' is the board, whatever its folder is called")
# F-810 (0.146.1): typed where another copy of that name stands, the name still means the copy Lanes works in
STRAY = os.path.join(T, "elsewhere")
os.makedirs(STRAY)
subprocess.run(["git", "clone", "-q", HUB, os.path.join(STRAY, "e")], capture_output=True)
put(E, "other.md", "typed from another folder\n")
r = subprocess.run([sys.executable, os.path.join(TOOLS, "gitsave.py"), "save", "e", "-m", "from elsewhere", "--", "other.md"], capture_output=True, text=True, cwd=STRAY)
check(r.returncode == 0 and "saved and pushed" in r.stdout and "nothing changed" not in r.stdout and git(E, "log", "-1", "--format=%s") == "from elsewhere"
      and "not the other copy" in r.stdout, "F-810: a name typed beside an old second copy still saves the real one, and says so (%s)" % r.stdout.strip()[:160])
check(os.path.samefile(G.place("."), os.getcwd()) and G.place(os.path.join(STRAY, "e")) == os.path.join(STRAY, "e"), "F-810: a path stays a path")
# F-823 (0.146.2): a git that ended while it was being looked at does not count as one that started long ago
if os.name == "nt":
    _gone = "[pscustomobject]@{Id=999999} | Add-Member -PassThru ScriptProperty StartTime { throw 'gone' }"
    check(G.git_since(time.time(), programs=_gone) is False, "F-823: a git program that is gone owns no lock")
    _mute = "[pscustomobject]@{Id=$PID} | Add-Member -PassThru ScriptProperty StartTime { throw 'will not say' }"
    check(G.git_since(time.time(), programs=_mute) is True, "F-823: one that still runs and will not say when it started still counts")
    check(G.git_since(time.time() - 86400 * 365 * 30) in (True, False), "F-823: the real look at this PC's git programs still answers")
# F-809 (0.146.1): the reason for a refusal is git's telling line, never its line-ending warning
_P = subprocess.CompletedProcess
_w = "warning: in the working copy of 'a.cpp', LF will be replaced by CRLF the next time Git touches it"
check(G.reason(_P([], 1, "", "PRIVACY GUARD: a home path in notes.md\n" + _w + "\n"), "git commit failed") == "PRIVACY GUARD: a home path in notes.md",
      "F-809: a hook's words win over a line-ending warning that came after them")
check(G.reason(_P([], 128, "", _w + "\nfatal: Unable to create 'x/.git/index.lock': File exists.\n" + _w), "git commit failed").startswith("fatal: Unable to create"),
      "F-809: a fatal line wins wherever it stands")
_only = G.reason(_P([], 1, "", _w + "\n" + _w), "git commit failed")
check("gave no reason (exit code 1, only 2 line-ending warning(s))" in _only and "LF will be" not in _only, "F-809: warnings only: said so, with the exit code (%s)" % _only[:80])
GUARD = os.path.join(T, "guard-hooks")
os.makedirs(GUARD)
with open(os.path.join(GUARD, "pre-commit"), "w", encoding="utf-8", newline="\n") as f:
    f.write("#!/bin/sh\necho 'GUARD: this line may not go up' >&2\necho \"warning: in the working copy of 'b.md', LF will be replaced by CRLF the next time Git touches it\" >&2\nexit 1\n")
git(E, "config", "core.hooksPath", GUARD.replace("\\", "/"))
put(E, "other.md", "refused by a hook\n")
r = G.save(E, ["other.md"], "refused")
check(r == ("refused", "GUARD: this line may not go up"), "F-809: a real refused save names the hook's reason (%s)" % (r,))
git(E, "config", "core.hooksPath", os.path.join(T, "nohooks"))
git(E, "checkout", "-q", "--", "other.md"); git(E, "reset", "-q")
r = subprocess.run([sys.executable, os.path.join(TOOLS, "gitsave.py"), "save", "nosuch", "-m", "x", "--", "other.md"], capture_output=True, text=True)
check(r.returncode == 1 and "no copy of nosuch" in r.stdout and "name" in r.stdout, "an unknown name says what to give instead")

print("gitsave_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
