"""keeper_test.py - the Keeper: hand-overs, the background upload of the one-PC mode, the regular jobs, the queue,
and which processes count as sessions (0.108.0, 2026-11-11).

In a temp folder: a pretend GitHub (bare repos), a clone root for the session that builds, one for the Keeper, a
pretend transfer folder and a board. Nothing listens on a network and no window is opened. Exit 0 = pass."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="keeper-")
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
PARCEL = os.path.join(TOOLS, "parcel.py")
KEEPER = os.path.join(TOOLS, "keeper.py")
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def sh(args, cwd=None, env=None):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def git(args, cwd):
    return sh(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"] + args, cwd)


def p(*parts):
    return os.path.join(T, *parts).replace("\\", "/")


def side(name, **settings):
    """a pretend PC: its own lanes.conf and state folder; returns the environment its tools run in"""
    conf = p(name + ".conf")
    with open(conf, "w", encoding="utf-8") as f:
        f.write("".join("%s = %s\n" % kv for kv in settings.items()))
    return dict(os.environ, LANES_CONFIG=conf, LANES_STATE_DIR=p("state-" + name), LANES_CONF=conf)


def tool(script, args, env):
    return sh([sys.executable, script] + args, env=env)


def commit(repo, text, msg):
    with open(os.path.join(repo, "a.txt"), "a", encoding="utf-8") as f:
        f.write(text + "\n")
    git(["commit", "-q", "-am", msg], repo)


def hub_steps(name="proj"):
    return int(git(["rev-list", "--count", "main"], p(name + ".git"))[1] or 0)


# ----- the pretend world -----
for d in ("dev", "keeper", "transfer", "one"):
    os.makedirs(p(d))
for repo_name in ("proj", "solo", "board"):
    git(["init", "-q", "--bare", "-b", "main", p(repo_name + ".git")], T)
git(["clone", "-q", p("proj.git"), p("dev", "proj")], T)
git(["checkout", "-q", "-b", "main"], p("dev", "proj"))
open(p("dev", "proj", "a.txt"), "w").write("one\n")
git(["add", "a.txt"], p("dev", "proj"))
git(["commit", "-q", "-m", "first"], p("dev", "proj"))
git(["push", "-q", "-u", "origin", "main"], p("dev", "proj"))
git(["clone", "-q", p("proj.git"), p("keeper", "proj")], T)
git(["clone", "-q", p("board.git"), p("board")], T)
git(["checkout", "-q", "-b", "main"], p("board"))
open(p("board", "README.md"), "w").write("board\n")
git(["add", "README.md"], p("board"))
git(["commit", "-q", "-m", "board"], p("board"))
git(["push", "-q", "-u", "origin", "main"], p("board"))

DEV = side("dev", machine_name="A", root=p("dev"), transfer=p("transfer"), keeper_mode="other_pc",
           keeper_role="developer", board=p("board"), doorman_peer="127.0.0.1", doorman_port="1")
KEEP = side("keeper", machine_name="B", root=p("nowhere"), parcel_root=p("keeper"), transfer=p("transfer"),
            keeper_mode="other_pc", keeper_role="keeper")

# ----- two PCs: hand-overs -----
rc, out = tool(PARCEL, ["send", "proj"], DEV)
check(rc == 0 and "no saved step" in out, "nothing to hand over when everything is on GitHub")

commit(p("dev", "proj"), "two", "second step")
commit(p("dev", "proj"), "three", "third step")
rc, out = tool(PARCEL, ["send", "proj", "--note", "the menu opens in the headset"], DEV)
check(rc == 0 and "2 step(s)" in out, "two saved steps are sealed into one parcel")
rc, out = tool(PARCEL, ["send", "proj"], DEV)
check("already handed over" in out, "the same steps are not handed over twice")
rc, out = tool(PARCEL, ["light"], DEV)
check("waiting for the Keeper: proj" in out, "the light line says what waits for the Keeper")
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 0 and "on GitHub" in out and hub_steps() == 3, "the Keeper checks, uploads and answers (parcel_root, not root)")
receipts = [json.load(open(os.path.join(p("transfer", "parcels", "receipts"), n), encoding="utf-8"))
            for n in os.listdir(p("transfer", "parcels", "receipts"))]
check(receipts and receipts[0].get("note") == "the menu opens in the headset", "the note travels to the receipt")
rc, out = tool(PARCEL, ["light"], DEV)
check(rc == 0 and "everything this PC saved is on GitHub" in out, "the light line is plain once it is uploaded")

# the Keeper has a step the other side has not got: refused, never forced
open(p("keeper", "proj", "k.txt"), "w").write("k\n")
git(["add", "k.txt"], p("keeper", "proj"))
git(["commit", "-q", "-m", "the Keeper's own step"], p("keeper", "proj"))
git(["push", "-q"], p("keeper", "proj"))
commit(p("dev", "proj"), "four", "fourth step")
tool(PARCEL, ["send", "proj"], DEV)
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 1 and "refused" in out and "pull there and hand over again" in out, "a parcel that does not fit is refused with the reason")
rc, out = tool(PARCEL, ["light"], DEV)
check(rc == 1 and "REFUSED" in out, "the light line shows a refusal in red and fails")
git(["pull", "-q", "--rebase"], p("dev", "proj"))
tool(PARCEL, ["send", "proj"], DEV)
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 0 and hub_steps() == 5, "after a pull it is handed over again and uploaded")

# a parcel that has not fully arrived is left alone
commit(p("dev", "proj"), "five", "fifth step")
tool(PARCEL, ["send", "proj"], DEV)
bundle = [os.path.join(p("transfer", "parcels", "outbox"), n) for n in os.listdir(p("transfer", "parcels", "outbox"))
          if n.endswith(".bundle")][0]
whole = open(bundle, "rb").read()
open(bundle, "wb").write(whole[:100])
rc, out = tool(PARCEL, ["receive"], KEEP)
check("still arriving" in out and hub_steps() == 5, "a half-synced parcel is not opened")
open(bundle, "wb").write(whole)

# an upload stopped by a check: the Keeper's copy goes back, the reason travels, a repaired one goes through
hook = p("keeper", "proj", ".git", "hooks", "pre-push")
open(hook, "w", newline="\n").write("#!/bin/sh\necho 'privacy guard: refused (test)' >&2\nexit 1\n")
os.chmod(hook, os.stat(hook).st_mode | stat.S_IEXEC)
before = git(["rev-parse", "HEAD"], p("keeper", "proj"))[1]
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 1 and "privacy guard: refused" in out, "an upload a check refuses is reported with the check's words")
check(git(["rev-parse", "HEAD"], p("keeper", "proj"))[1] == before, "and the Keeper's copy is back where it was")
os.remove(hook)
tool(PARCEL, ["send", "proj"], DEV)
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 0 and hub_steps() == 6 and not os.listdir(p("transfer", "parcels", "outbox")),
      "once repaired it is sent again and the outbox is empty")

# ----- 0.116.0: a brand-new project's first steps (2026-11-14: holster-zones-vr "on no branch that follows GitHub") --
git(["init", "-q", "--bare", "-b", "main", p("fresh.git")], T)
git(["init", "-q", "-b", "main", p("dev", "fresh")], T)
git(["remote", "add", "origin", p("fresh.git")], p("dev", "fresh"))
open(p("dev", "fresh", "a.txt"), "w").write("one\n")
git(["add", "a.txt"], p("dev", "fresh"))
git(["commit", "-q", "-m", "first"], p("dev", "fresh"))
commit(p("dev", "fresh"), "two", "second")
rc, out = tool(PARCEL, ["light"], DEV)
check(rc == 1 and "not handed over: fresh (new on GitHub)" in out, "a new project's steps show as not handed over")
rc, out = tool(PARCEL, ["send", "fresh", "--note", "a new helper"], DEV)
check(rc == 0 and "(new on GitHub) handed over, 2 step(s)" in out, "a new project is handed over, every step")
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 0 and hub_steps("fresh") == 2 and os.path.isdir(p("keeper", "fresh", ".git")),
      "the Keeper makes its copy from the parcel and uploads it")
rc, out = tool(PARCEL, ["light"], DEV)
check(rc == 0 and "everything this PC saved is on GitHub" in out, "the new project follows GitHub afterwards")
commit(p("dev", "fresh"), "three", "third")
rc, out = tool(PARCEL, ["send", "fresh"], DEV)
check(rc == 0 and "1 step(s)" in out and "new on GitHub" not in out, "its next step goes as an ordinary parcel")
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 0 and hub_steps("fresh") == 3, "and is uploaded")
git(["init", "-q", "-b", "main", p("dev", "ghost")], T)
git(["remote", "add", "origin", p("ghost.git")], p("dev", "ghost"))   # never made on GitHub
open(p("dev", "ghost", "a.txt"), "w").write("one\n")
git(["add", "a.txt"], p("dev", "ghost"))
git(["commit", "-q", "-m", "first"], p("dev", "ghost"))
tool(PARCEL, ["send", "ghost"], DEV)
rc, out = tool(PARCEL, ["receive"], KEEP)
check(rc == 1 and "make the repo there first" in out and not os.path.isdir(p("keeper", "ghost")),
      "a new project GitHub has not got is refused with the reason, and the Keeper keeps no copy")
check(not os.path.isdir(p("ghost.git")), "the Keeper never creates a repo on GitHub")
shutil.rmtree(p("dev", "ghost"), ignore_errors=True)
for n in os.listdir(p("transfer", "parcels", "outbox")):
    if n.startswith("ghost__"):
        os.remove(os.path.join(p("transfer", "parcels", "outbox"), n))

# ----- one PC: the upload runs in the background from the working copy -----
git(["clone", "-q", p("solo.git"), p("one", "solo")], T)
git(["checkout", "-q", "-b", "main"], p("one", "solo"))
open(p("one", "solo", "a.txt"), "w").write("one\n")
git(["add", "a.txt"], p("one", "solo"))
git(["commit", "-q", "-m", "first"], p("one", "solo"))
git(["push", "-q", "-u", "origin", "main"], p("one", "solo"))
ONE = side("one", machine_name="A", root=p("one"), keeper_mode="this_pc")
commit(p("one", "solo"), "two", "second step")
rc, out = tool(PARCEL, ["send", "solo", "--note", "a note"], ONE)
check(rc == 0 and "in the background" in out, "one PC: the hand-over returns at once")
deadline = time.time() + 30
while time.time() < deadline and hub_steps("solo") < 2:
    time.sleep(0.5)
check(hub_steps("solo") == 2, "one PC: the background upload reaches GitHub")
deadline = time.time() + 30      # the upload writes its receipt just after the push; one second was too short on a busy PC
while True:
    rc, out = tool(PARCEL, ["light"], ONE)
    if "everything this PC saved is on GitHub" in out or time.time() > deadline:
        break
    time.sleep(0.5)
check(rc == 0 and "everything this PC saved is on GitHub" in out, "one PC: the light line is plain afterwards")
check(not os.path.isdir(p("transfer", "parcels", "outbox")) or not os.listdir(p("transfer", "parcels", "outbox")),
      "one PC: nothing was written to a transfer folder")

# ----- the regular jobs: reminded until done -----
rc, out = tool(KEEPER, ["due"], DEV)
check(rc == 0 and "KEEPER JOB DUE" not in out,
      "a fresh install is not told on day one that the weekly job is due (Workshop 2026-11-21)")
from datetime import date as _date, timedelta as _td
rc, out = tool(KEEPER, ["due"], dict(DEV, LANES_TEST_TODAY=(_date.today() + _td(days=6)).isoformat()))
check(rc == 0, "nor on day six")
DAY7 = dict(DEV, LANES_TEST_TODAY=(_date.today() + _td(days=7)).isoformat())
rc, out = tool(KEEPER, ["due"], DAY7)
check(rc == 1 and "KEEPER JOB DUE" in out and "/lanes:fullscan" in out and "every session until it is done" in out,
      "a regular job never done is due one interval after it was first seen, with the exact thing to type")
rc, out = tool(KEEPER, ["due"], DAY7)
check(rc == 1, "and it is due again at the next start (it does not stop by being said)")
rc, out = tool(KEEPER, ["done", "fullscan"], KEEP if False else DEV)
rc, out = tool(KEEPER, ["due"], DEV)
check(rc == 0, "once the Keeper marks it done the reminder stops")
check("jobs.tsv" in git(["ls-tree", "-r", "--name-only", "main"], p("board.git"))[1], "the jobs list is saved on the board")

# ----- a job for the Keeper session: queued even when the Keeper cannot be reached -----
rc, out = tool(KEEPER, ["ask", "refresh the front page row of proj", "--project", "proj"], DEV)
check(rc == 1 and "job is queued" in out and "not reachable" in out, "a job is queued when the Keeper PC is off")
check(any("refresh-the-front-page" in n for n in git(["ls-tree", "-r", "--name-only", "main"], p("board.git"))[1].split()),
      "an ask reaches GitHub by itself")
# 0.119.0: another session's unsaved edit in the same clone made the pull refuse and the push with it (2026-11-15)
open(p("board", "README.md"), "a").write("someone else's unsaved line\n")
git(["clone", "-q", p("board.git"), p("board-other")], T)
open(p("board-other", "other.txt"), "w").write("x\n")
git(["add", "other.txt"], p("board-other"))
git(["commit", "-q", "-m", "the other PC"], p("board-other"))
git(["push", "-q"], p("board-other"))
rc, out = tool(KEEPER, ["ask", "a second job while the clone has unsaved edits"], DEV)
check(any("a-second-job" in n for n in git(["ls-tree", "-r", "--name-only", "main"], p("board.git"))[1].split())
      and "NOT uploaded" not in out, "an ask reaches GitHub even with other unsaved edits and a newer GitHub")
check("someone else's unsaved line" in open(p("board", "README.md")).read(), "the other session's unsaved edit is kept")
for n in os.listdir(p("board", "keeper", "queue")):
    if "a-second-job" in n:
        tool(KEEPER, ["finish", n], DEV)
rc, out = tool(KEEPER, ["round"], DEV)
check("refresh the front page row of proj" in out and "Uploaded since the last round" in out, "the round lists the queued job")
check("the menu opens in the headset" in out, "the round shows each upload's note")
check("No front page on this account" in out, "no front page: the round says there is nothing to refresh (issue #15, F-271)")
os.makedirs(p("fp"), exist_ok=True)
open(p("fp", "README.md"), "w").write("| projects |\n")
with open(DEV["LANES_CONFIG"], "a", encoding="utf-8") as f:
    f.write("frontpage = %s\n" % p("fp", "README.md"))
rc, fp_out = tool(KEEPER, ["round"], DEV)
check("No front page" not in fp_out and "Uploaded since the last round" in fp_out,
      "with a front page, the round does not say there is none")
with open(DEV["LANES_CONFIG"], encoding="utf-8") as f:
    kept = [l for l in f if not l.startswith("frontpage =")]
with open(DEV["LANES_CONFIG"], "w", encoding="utf-8") as f:
    f.writelines(kept)
rc, out = tool(KEEPER, ["wanted"], DEV)
check(rc == 0 and "1 queued job(s)" in out and "0 upload(s)" not in out and not out.startswith("0"),
      "what waits for a round is counted: the queued job and the uploads with a sentence")
queued = [n for n in os.listdir(p("board", "keeper", "queue")) if n.endswith(".md")]
rc, out = tool(KEEPER, ["finish", queued[0]], DEV)
check(rc == 0 and os.path.isfile(p("board", "keeper", "queue", "done", queued[0])), "a finished job leaves the queue")
rc, out = tool(KEEPER, ["brief"], DEV)
check("THE KEEPER PC IS OFF" in out and "ONE line" in out, "session start says loudly when the Keeper PC is off")
rc, out = tool(KEEPER, ["brief"], KEEP)
check(out == "", "the Keeper's own side prints nothing at its start")
tool(KEEPER, ["round", "--mark"], DEV)
rc, out = tool(KEEPER, ["wanted"], DEV)
check(rc == 0 and out.startswith("0"), "after a round nothing waits")

# ----- one round at a time (0.112.0): two Keeper windows ran a round together on 2026-11-11 -----
A = dict(DEV, CLAUDE_CODE_SESSION_ID="window-a")
B = dict(DEV, CLAUDE_CODE_SESSION_ID="window-b")
rc, out = tool(KEEPER, ["round"], A)
check(rc == 0 and "THE KEEPER'S ROUND" in out, "one round at a time: the first window's round runs")
rc, out = tool(KEEPER, ["round"], B)
check(rc == 3 and "ANOTHER KEEPER ROUND IS RUNNING" in out and "window-a"[:8] in out,
      "a second window's round is stopped and told who runs one")
rc, out = tool(KEEPER, ["round", "--mark"], B)
check(rc == 3, "the second window cannot mark the other's round done")
rc, out = tool(KEEPER, ["wanted"], B)
check(out.startswith("0") and "running now" in out, "while a round runs, the doorman is told nothing waits")
rc, out = tool(KEEPER, ["round"], A)
check(rc == 0, "the same window may look at its round again")
rc, out = tool(KEEPER, ["round", "--mark"], A)
check(rc == 0 and "marked done" in out, "the first window marks its round done")
rc, out = tool(KEEPER, ["round"], B)
check(rc == 0 and "THE KEEPER'S ROUND" in out, "after it, the other window's round runs")
lock = p("state-dev", "keeper-round.lock")
with open(lock, encoding="utf-8") as f:
    d = json.load(f)
d["at"] = time.time() - 61 * 60
with open(lock, "w", encoding="utf-8") as f:
    json.dump(d, f)
rc, out = tool(KEEPER, ["round"], A)
check(rc == 0, "a round cut off an hour ago no longer stops a new one")
tool(KEEPER, ["round", "--mark"], A)

# ----- 0.113.0: the Keeper opens a window of its own on the Developer PC -----
rc, out = tool(KEEPER, ["developer", "Keeper job"], DEV)
check(rc == 1 and "only the Keeper PC" in out, "the Developer PC cannot open a Keeper window on itself")
rc, out = tool(KEEPER, ["developer", "Keeper job"], KEEP)
check(rc == 1 and "could not open a window on the Developer PC" in out and "doorman_peer" in out,
      "with no doorman_peer the Keeper says why it cannot open the window, and opens nothing")

# ----- which processes are sessions -----
os.environ["LANES_STATE_DIR"] = p("state-unit")
sys.path.insert(0, TOOLS)
import doorman as D  # noqa: E402

D.processes = lambda: {
    10: (1, "explorer.exe"), 20: (10, "windowsterminal.exe"), 21: (20, "claude.exe"),          # a terminal session
    30: (10, "claude.exe"), 31: (30, "claude.exe"), 32: (30, "claude.exe"),                    # the desktop app
    40: (20, "cmd.exe"), 41: (40, "claude.exe"), 42: (41, "claude.exe"),                       # via cmd, plus a helper
}
check(D.session_pids() == [21, 41], "only terminal sessions count: not the desktop app, not a session's helper")
check(D.clean_name('Keeper; "link" & more') == "Keeper link  more", "a window's name cannot carry command characters")

# ----- the wake (0.109.0): a round is started by the doorman itself, never typed into a window opened by hand -----
check(not D.should_ask(0, None, 100.0), "nothing waits: no round is asked for")
check(D.should_ask(1, None, 100.0), "something waits and nothing was asked: a round is asked for")
check(not D.should_ask(1, {"at": 90.0, "count": 1}, 100.0), "a round already asked for is not asked for twice")
check(D.should_ask(2, {"at": 90.0, "count": 1}, 100.0), "more arrived since: asked again")
check(D.should_ask(1, {"at": 0.0, "count": 1}, D.WAKE_AGAIN_S + 1.0), "asked long ago and still waiting: asked again")
check(sorted(D.TYPED.values()) == ["/exit", "/lanes:keeper"], "only two fixed texts can ever be typed into a session")

KEEPER_CONF = {"keeper": "on", "keeper_mode": "other_pc", "keeper_role": "keeper"}
D.conf = lambda: dict(KEEPER_CONF)
check(D.wake_on(), "the wake is on for the Keeper PC")
D.conf = lambda: dict(KEEPER_CONF, keeper_role="developer")
check(not D.wake_on(), "and off on the PC that builds")
D.conf = lambda: dict(KEEPER_CONF, keeper_wake="off")
check(not D.wake_on(), "and off when keeper_wake = off")
D.conf = lambda: {"keeper": "on", "keeper_mode": "this_pc   # one PC"}
check(D.wake_on(), "one PC (0.120.0): the wake is on there too, a comment after the setting allowed")
D.conf = lambda: {"keeper": "on", "keeper_mode": "this_pc", "keeper_wake": "off"}
check(not D.wake_on(), "one PC: and off when keeper_wake = off")
D.conf = lambda: {"keeper_mode": "this_pc"}
check(not D.wake_on(), "one PC: and off when the keeper extra is off")
D.conf = lambda: dict(KEEPER_CONF)

waiting, opened, typed, sessions = [2], [], [], []
D.round_wanted = lambda pull=False: waiting[0]
D.list_sessions = lambda: list(sessions)
bg = []
D.open_session = lambda name="", first="", background=False: (opened.append(first), bg.append(background), {"ok": True, "pid": 77})[2]


class Ran:
    returncode, stdout, stderr = 0, "", ""


D.hidden.run = lambda args, **kw: (typed.append(args[-3:]), Ran())[1]   # 0.130.0: doorman starts programs through hidden.py
r = D.wake_keeper()
check(r.get("asked") and opened == ["/lanes:keeper"] and not typed, "no link window: one is opened that starts with the round")
check(bg == [True], "0.134.0: the wake opens its window in the background, on the taskbar, behind the game")
r = D.wake_keeper()
check(not r.get("asked") and len(opened) == 1, "the same waiting work does not open a second window")
sessions[:] = [{"pid": 5, "by_doorman": False, "name": ""}, {"pid": 77, "by_doorman": True, "name": "Keeper link"}]
waiting[0] = 3
r = D.wake_keeper()
check(not r.get("asked") and not typed, "0.124.0: a window asked a moment ago is not asked again while it starts")
st = D.read_state()
st["round_asked"]["at"] = time.time() - D.ASK_SETTLE_S - 1
D.write_state(st)
r = D.wake_keeper()
check(r.get("asked") and typed == [["_type", "77", "round"]] and len(opened) == 1,
      "a link window is open: the round is typed into it, never into the window opened by hand")
waiting[0] = 0
r = D.wake_keeper()
check(not r.get("asked") and "round_asked" not in D.read_state(), "the round done: the doorman forgets it asked")
st = D.read_state()
st["round_asked"] = {"at": time.time(), "count": 1}
D.write_state(st)
__import__("keeper").round_finished()
check(D.should_ask(1, D.read_state().get("round_asked"), time.time()),
      "0.135.2 (F-019): a round marked done clears the ask, so the next hand-over within the hour wakes the Keeper")

names = []
D.conf = lambda: {"keeper": "on", "keeper_mode": "this_pc"}
D.open_session = lambda name="", first="", background=False: (names.append((name, first)), {"ok": True, "pid": 88})[1]
sessions[:] = [{"pid": 5, "by_doorman": False, "name": ""}]
waiting[0] = 1
D.write_state({})
r = D.wake_keeper()
check(r.get("asked") and names == [("Keeper", "/lanes:keeper")],
      "one PC: news opens a window named Keeper that starts with the round, never the window opened by hand")
D.conf = lambda: dict(KEEPER_CONF)

# ----- 0.124.0: one wake at a time (two uploads ending in the same second opened two Keeper windows) -----
opened[:] = []
D.open_session = lambda name="", first="", background=False: (opened.append(first), {"ok": True, "pid": 99})[1]
sessions[:] = []
D.write_state({})
waiting[0] = 4
check(D.take_wake_lock(), "the first wake takes the lock")
r = D.wake_keeper()
check(not r.get("asked") and not opened and r.get("why") == "another wake is running",
      "a second wake while the first runs opens nothing")
D.drop_wake_lock()
r = D.wake_keeper()
check(r.get("asked") and opened == ["/lanes:keeper"] and not os.path.exists(D.wake_lock_path()),
      "the lock gone, the wake opens one window and lets the lock go")
with open(D.wake_lock_path(), "w") as f:
    f.write("1")
old = time.time() - D.WAKE_LOCK_S - 5
os.utime(D.wake_lock_path(), (old, old))
check(D.take_wake_lock(), "a lock left by a wake that died is taken over")
D.drop_wake_lock()

# ----- 0.124.0: a Keeper window Lanes opened closes itself when its round is done -----
import keeper as K  # noqa: E402
os.environ["KEEPER_TEST_NO_CLOSE"] = "1"
K.conf = lambda: {"keeper": "on", "keeper_mode": "this_pc"}
D.write_state({"opened": {"77": {"name": "Keeper", "at": "x"}, "55": {"name": "Next job", "at": "x"}}})
if os.path.exists(K.ROUND_LOCK):
    os.remove(K.ROUND_LOCK)
check("would close now" in K.autoclose("s1", "Round done: two uploads on GitHub.", pid=77),
      "its round marked done: the Keeper window closes")
check(K.autoclose("s1", "done", pid=5) == "", "a window a person opened is never closed")
check(K.autoclose("s1", "done", pid=55) == "", "a window Lanes opened for another job is not the Keeper's to close")
with open(K.ROUND_LOCK, "w", encoding="utf-8") as f:
    json.dump({"session": "s1", "since": "19:32", "at": time.time()}, f)
check("not marked done" in K.autoclose("s1", "half way", pid=77), "its own round not marked done: it stays open")
check("would close now" in K.autoclose("s2", "ANOTHER KEEPER ROUND IS RUNNING; stopping.", pid=77),
      "another window has the round (this one only said so): it closes")
os.remove(K.ROUND_LOCK)
check("question" in K.autoclose("s1", "Publish the front page now?", pid=77), "a reply that ends with a question keeps it open")
K.conf = lambda: {"keeper": "on", "keeper_mode": "this_pc", "keeper_autoclose": "off"}
check(K.autoclose("s1", "done", pid=77) == "", "keeper_autoclose = off: it stays open")
K.conf = lambda: {"keeper": "on", "keeper_mode": "other_pc", "keeper_role": "keeper"}
check(K.autoclose("s1", "done", pid=77) == "", "two PCs: the Keeper window is the link and stays open")

# 0.135.2 (F-066): a git step cut off by its time limit is one plain line, never a traceback
import subprocess as _sp  # noqa: E402
_real_run = K.hidden.run


def _slow(*a, **k):
    raise _sp.TimeoutExpired(a[0] if a else "git", k.get("timeout", 1))


K.hidden.run = _slow
import io as _io, contextlib as _cl  # noqa: E401,E402
_buf = _io.StringIO()
try:
    with _cl.redirect_stdout(_buf):
        _r = K.git(["pull", "-q", "--rebase"])
    check(_r.returncode == 124 and "carrying on" in _buf.getvalue(),
          "a git step cut off by its time limit says so in one line and the round goes on")
except _sp.TimeoutExpired:
    check(False, "a git step cut off by its time limit says so in one line and the round goes on")
finally:
    K.hidden.run = _real_run

# 0.135.6 (F-347, F-348, F-352, F-354): a helper that prints an emoji (UTF-8 byte 0x8f) is read whole, never a
# UnicodeDecodeError traceback from a reader thread
_probe = os.path.join(T, "emoji_probe.py")
with open(_probe, "w", encoding="utf-8") as _f:
    _f.write("import sys\nsys.stdout.buffer.write('\\U0001f534 Lanes: 3 faults wait\\n'.encode('utf-8'))\n")
_buf = _io.StringIO()
_err = _io.StringIO()
_stub = K.hidden.run
K.hidden.run = lambda *a, **k: _sp.run(*a, **K.hidden.flags(k))  # an earlier check left a stub here
try:
    with _cl.redirect_stdout(_buf), _cl.redirect_stderr(_err):
        _r = K.tool(os.path.relpath(_probe, TOOLS))
    check("\U0001f534 Lanes: 3 faults wait" in (_r.stdout or "") and "UnicodeDecodeError" not in _err.getvalue(),
          "a helper's UTF-8 output (an emoji in a fault row) reaches the Keeper whole")
except Exception as _e:  # noqa: BLE001
    check(False, "a helper's UTF-8 output (an emoji in a fault row) reaches the Keeper whole (%s)" % _e)
finally:
    K.hidden.run = _stub

# 0.135.7 (F-020, F-271): one PC, the ask wakes the Keeper window itself; nobody is told to message a session by name
_saved = (D.list_sessions, D.open_session, K.hidden.run)
_typed, _opened = [], []


class _Done:
    returncode, stdout, stderr = 0, "", ""


D.list_sessions = lambda: [{"pid": 4242, "name": "Keeper", "by_doorman": True, "started": 0}]
K.hidden.run = lambda args, **kw: (_typed.append(args[-3:]), _Done())[1]
_rc, _how = K.reach_local_keeper()
check(_rc == 0 and _typed == [["_type", "4242", "round"]] and "typed" in _how,
      "one PC: an ask types the round into the Keeper window Lanes opened")
D.list_sessions = lambda: []
D.open_session = lambda name="", first="", background=False: (_opened.append((name, first, background)),
                                                               {"ok": True, "pid": 77})[1]
_rc, _how = K.reach_local_keeper()
check(_rc == 0 and _opened == [("Keeper", D.ROUND_TEXT, True)],
      "one PC: with no Keeper window, the ask opens one that starts with its round, on the taskbar")
check("message the session" not in _how, "and nobody is told to message a session by name")
D.list_sessions, D.open_session, K.hidden.run = _saved

print()

# 0.135.14 (F-370): a release note asking for the front page is the Keeper's own job; a code job still goes to the faults
sys.path.insert(0, TOOLS)
import keeper as _K  # noqa: E402
_rel = ("# Lanes 0.135.12 released\nAsked: 2026-12-11\nProject: lanes-plugin\n\nLanes 0.135.12 released: fix round "
        "batch 10 (F-070). Refresh the front-page Lanes row, the index and one activity line.\n")
check(not _K.is_code_job(_rel), "F-370: a release note asking for the front page, index and activity stays a Keeper job")
check(_K.is_code_job("# x\nProject: lanes-plugin\n\nThe doorman's wake skips a queued job.\n"),
      "a Lanes job with no front-page request still goes to the fix queue")
check(_K.is_code_job("# x\nProject: lanes-plugin\n\nLanes work: the front-page writer crashes.\n"),
      "a job that says Lanes work is code, whatever else it names")
print("keeper_test.py: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
