#!/usr/bin/env python3
"""keeper.py - the Keeper: one session builds, the Keeper keeps GitHub right (0.108.0, 2026-11-11).

Asked for by the maintainer: the PC that builds "can work on mods uninterrupted", while the Keeper is "responsible
only for maintaining the neatness and correctness of github" and does all the uploading; then: "this needs to go
into lanes as a two pc option or a 1 pc option - where opening one session works on modding and another ones are
being opened and closed when needed". On or off: `keeper` (features.py). PROTOCOL section 47, docs/TWO-PCS.md.

THE SETTINGS (lanes.conf)
    keeper       = on
    keeper_mode  = other_pc | this_pc     other_pc: the Keeper is another PC (the doorman, parcels through the
                                          synced transfer folder). this_pc: one PC; uploads run in the background and
                                          a Keeper SESSION is opened on this PC only while there is a job for it.
    keeper_role  = developer | keeper     which side THIS PC is (other_pc only; a this_pc PC is both)

THE SESSION THAT BUILDS (the developer side)
    python keeper.py brief            session start: is the Keeper there (said loudly when it is OFF), which of the
                                      Keeper's regular jobs are due (with the exact thing to type), what was refused
    python keeper.py ask "<job>" [--project <name>]
                                      put a job in the Keeper's queue and make sure a Keeper session is open; prints
                                      the session's name so this session can message it
    python keeper.py close            this_pc only: politely close the Keeper sessions this tool opened (they are idle)
                                      (0.124.0: a Keeper window closes by itself when its round is done, through the
                                      Stop hook; `keeper_autoclose = off` keeps it open)
    python keeper.py due              the regular jobs that are due (exit 1 when any is)

THE KEEPER (a session on the Keeper PC, or the Keeper session on this PC): /lanes:keeper runs these
    python keeper.py round [--mark]   the work list: queued jobs, what was uploaded since the last round (with each
                                      hand-over's note), regular jobs due. --mark: this round is done, and each game's
                                      front-page sentence goes onto its own page (standing.py, 0.138.0). One round at a
                                      time: another window's round running stops it with exit 3 (0.112.0)
    python keeper.py wanted [--pull]  one line: how many things wait for a round (what the doorman asks before
                                      it starts a round by itself)
    python keeper.py finish <file>    a queued job is done (moved to queue/done, saved)
    python keeper.py tofault <file>   0.135.0: a queued job that needs code (a Keeper writes none) becomes a Lanes fault
                                      for /lanes:fixround and leaves the queue (so the hourly wake stops); the round
                                      does this by itself for jobs whose Project is lanes-plugin
    python keeper.py done <job>       a regular job was done today (the reminders stop until it is due again)
    python keeper.py jobs             the regular jobs, when each was last done, when it is due
    python keeper.py jobs add <name> <every days> "<what to type>" "<what it is>"
    python keeper.py developer "<name>"   two PCs, on the Keeper PC: open a window named <name> on the Developer PC (its
                                      doorman, `doorman_peer` here) for a job only that PC can do; message it the job by
                                      that name, and close it with `doorman.py close <pid>` when it reports done (0.113.0)

WHERE: `<board>/keeper/` when lanes.conf names a board repo (both PCs read it; every change is committed and
pushed, only its own files staged), else the Lanes state folder. jobs.tsv = the regular jobs, done.tsv = when each
was done (append-only), queue/ = jobs handed over by the session that builds (create-only; done/ when finished).

Tests set LANES_CONFIG and LANES_STATE_DIR.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import gitsave  # noqa: E402
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import doorman as D  # noqa: E402
import interval  # noqa: E402  every N days, or once a month (0.125.2)
import parcel as P  # noqa: E402

STATE_FILE = os.path.join(D.STATE_DIR, "keeper-state.json")
LOCAL_SESSION_NAME = "Keeper"
def default_jobs():
    """The regular jobs a new jobs list starts with; the full scan's interval is lanes.conf `fullscan_every =`."""
    e = interval.fullscan_every()
    return [("fullscan", str(e), "/lanes:fullscan",
             "the %s check-up of everything on GitHub and on this PC" % interval.habit(e))]
GIT_TIMEOUT_S = 120
STANDING_TIMEOUT_S = 300   # every game page looked at, a few of them pushed
ROUND_SHOWS_DAYS = 14


def conf():
    return D.conf()


def mode():
    return conf().get("keeper_mode", "other_pc").strip().lower()


def role():
    return "both" if mode() == "this_pc" else conf().get("keeper_role", "developer").strip().lower()


def state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(D.STATE_DIR, exist_ok=True)
    with open(STATE_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(STATE_FILE + ".tmp", STATE_FILE)


# ----- the Keeper's folder (on the board when there is one) -----
def board():
    b = conf().get("board", "")
    b = D.expand(b) if b else ""
    return b if b and os.path.isdir(os.path.join(b, ".git")) else ""


def home():
    d = os.path.join(board() or D.STATE_DIR, "keeper")
    os.makedirs(os.path.join(d, "queue", "done"), exist_ok=True)
    return d


def tool(name, *args, timeout=None):
    """0.135.6 (F-347, F-348, F-352, F-354): run one of Lanes' own Python helpers and read what it prints as UTF-8.
    The four calls below read it with Windows' default (cp1252), so an emoji in a fault row (byte 0x8f) killed the
    reader thread with a UnicodeDecodeError traceback and the helper's lines were lost or garbled. The child is told
    to write UTF-8 too (PYTHONIOENCODING), and a byte that still does not fit becomes a replacement mark, never a
    traceback."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return hidden.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), name)] + list(args),
                      capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)


def git(args):
    """0.135.2 (F-066): a git step cut off by its time limit (drive D: 100% busy, a fetch of 2 s took 1 min 44 s) said so
    in a Python traceback and ended the round; now one plain line, and the round carries on with what this PC has"""
    import subprocess
    try:
        return hidden.run(["git", "-C", board()] + args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=GIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        print("keeper: `git %s` took over %d s (the disk or the network is slow right now); carrying on with what this "
              "PC has, and the next round tries again" % (args[0] if args else "", GIT_TIMEOUT_S))
        return subprocess.CompletedProcess(args, 124, "", "timed out")


def refresh():
    if board():
        with gitsave.hold(board()):
            if gitsave.mend(board())[0]:
                gitsave.level(board())


def keep(paths, message):
    """save the Keeper's own files on the board: only these paths, then level with GitHub, then pushed"""
    if not board():
        return
    # 0.119.0: an ask from the Developer PC was committed and never reached GitHub (SH2, 2026-11-15): a plain
    # `pull --rebase` refuses while other sessions' edits sit unsaved in the same clone, so the push after it was
    # refused too, both silently. Now the other edits are stashed round the pull, the push is tried again, and a
    # failure is said. 0.138.1 (F-527): through gitsave.py, one window at a time.
    state, why = gitsave.save(board(), paths, message)
    if state == "refused":
        print("keeper: NOT saved (%s)" % why)
    if state == "kept":
        print("keeper: saved on this PC but NOT uploaded to GitHub: %s (`git -C %s push` by hand; the other PC cannot"
              " see it until then)" % (why, board()))
    return state in ("pushed", "same")


# ----- the regular jobs -----
def jobs_file():
    return os.path.join(home(), "jobs.tsv")


def read_jobs():
    path = jobs_file()
    if not os.path.isfile(path):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("# job\tevery (days)\twhat to type\twhat it is\n")
            for row in default_jobs():
                f.write("%s\t%s\t%s\t%s\n" % row)
        keep([path], "Keeper: the regular jobs list")
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t")
            every = parts[1].strip().lower() if len(parts) >= 4 else ""
            if len(parts) >= 4 and not line.startswith("#") and (every.isdigit() or every in ("month", "monthly")):
                out.append({"name": parts[0].strip(), "every": interval.parse(every), "type": parts[2].strip(),
                            "what": parts[3].strip()})
    return out


def last_done():
    out = {}
    try:
        with open(os.path.join(home(), "done.tsv"), encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 2 and not line.startswith("#"):
                    out[parts[0]] = max(out.get(parts[0], ""), parts[1])
    except OSError:
        pass
    return out


def first_seen(name, today):
    """The day this PC first met a regular job that was never done (kept in keeper-state.json).

    0.121.1 (Workshop, 2026-11-21): a job never done counted as due at once, so a brand-new install was told on day
    one, in every window, that the weekly full scan was due. A never-done job's clock now starts the day it is first
    seen, so the first reminder comes one interval after setup."""
    st = state()
    seen = st.setdefault("jobs_first_seen", {})
    if name not in seen:
        seen[name] = today.isoformat()
        save_state(st)
    try:
        return datetime.strptime(seen[name], "%Y-%m-%d").date()
    except ValueError:
        return today


def today_date():
    t = os.environ.get("LANES_TEST_TODAY")   # tests only
    return datetime.strptime(t, "%Y-%m-%d").date() if t else date.today()


def due_jobs(today=None):
    today = today or today_date()
    done, out = last_done(), []
    for j in read_jobs():
        last = done.get(j["name"], "")
        start = datetime.strptime(last, "%Y-%m-%d").date() if last else first_seen(j["name"], today)
        late = interval.late_by(start, j["every"], today)
        if late is not None:
            out.append(dict(j, last=last, late=late))
    return out


def due_lines():
    where = "In a Keeper session" if mode() == "this_pc" else "On the Keeper PC"
    lines = []
    for j in due_jobs():
        when = "never done" if not j["last"] else ("due today" if j["late"] == 0 else "%d day(s) late" % j["late"])
        lines.append("KEEPER JOB DUE (%s): %s. %s type:  %s   Say this in your first reply with exactly that "
                     "command, and again every session until it is done (the person asked to be reminded until "
                     "then)." % (when, j["what"], where, j["type"]))
    return lines


def cmd_due():
    refresh()
    lines = due_lines()
    print("\n".join(lines) if lines else "no regular Keeper job is due")
    return 1 if lines else 0


def cmd_done(name):
    refresh()
    if name not in [j["name"] for j in read_jobs()]:
        print("keeper: no regular job is called %s (see `keeper.py jobs`)" % name)
        return 1
    path = os.path.join(home(), "done.tsv")
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write("%s\t%s\t%s\n" % (name, date.today().isoformat(), conf().get("machine_name", "")))
    keep([path], "Keeper: %s done %s" % (name, date.today().isoformat()))
    print("keeper: %s marked done today; the reminders stop until it is due again" % name)
    return 0


def cmd_jobs(args):
    refresh()
    if args[:1] == ["add"] and len(args) >= 5 and (args[2].isdigit() or args[2].lower() in ("month", "monthly")):
        read_jobs()
        with open(jobs_file(), "a", encoding="utf-8", newline="\n") as f:
            f.write("%s\t%s\t%s\t%s\n" % (args[1], args[2], args[3], args[4]))
        keep([jobs_file()], "Keeper: regular job %s added" % args[1])
    done = last_done()
    for j in read_jobs():
        print("  %-14s %-15s last done %-10s   type: %-18s %s" % (
            j["name"], interval.words(j["every"]), done.get(j["name"], "never"), j["type"], j["what"]))
    return 0


# ----- the link (the session that builds, at its start) -----
def link_lines():
    if mode() != "other_pc" or role() != "developer":
        return []
    st = state()
    r = D.call("/status")
    if not r.get("ok"):
        if not st.get("off_since"):
            st["off_since"] = time.strftime("%Y-%m-%d %H:%M")
            save_state(st)
        return ["THE KEEPER PC IS OFF or cannot be reached (first noticed %s). Tell the person so in ONE line at the "
                "top of your first reply (it is normally always on). Carry on with the work: hand-overs wait in the "
                "transfer folder and nothing is lost." % st["off_since"]]
    lines = []
    if st.pop("off_since", None):
        save_state(st)
        lines.append("The Keeper PC is back.")
    if not r.get("sessions"):
        o = D.call("/open", {"name": ""})
        lines.append("The Keeper PC had no Claude session open; one was opened (%s)." % (o.get("name") or "unnamed")
                     if o.get("ok") else "The Keeper PC is there but a session could not be opened: %s" % o.get("error"))
    if r.get("parcels_waiting"):
        lines.append("The Keeper PC has %d hand-over(s) not uploaded yet." % r["parcels_waiting"])
    return lines


def cmd_brief():
    refresh()
    lines = link_lines()
    if role() in ("developer", "both"):
        lines += due_lines()
        # 0.135.0: the Lanes fix round is never started by itself; the person is reminded at every start until then
        tools = os.path.dirname(os.path.abspath(__file__))
        try:
            r = tool("faults.py", "remind", timeout=30)
            if (r.stdout or "").strip():
                lines.append(r.stdout.strip() + ". Say this in your first reply, every session until it is done "
                             "(Tefa 2026-12-10: \"keep reminding me that it need doing, instead of doing it "
                             "automatically\").")
        except Exception:  # noqa: BLE001
            pass
        f = P.folders()
        for _, r in P.labels(f["receipts"]):
            if r.get("status") == P.REFUSED and os.path.isfile(os.path.join(f["outbox"], r["id"] + ".json")):
                lines.append("A HAND-OVER WAS REFUSED: %s: %s. Put it right (usually pull, then `parcel.py send` "
                             "again); never force it." % (r["repo"], r.get("why", "?")))
    if lines:
        print("KEEPER (lanes, %s):\n  " % ("one PC" if mode() == "this_pc" else "two PCs") + "\n  ".join(lines))
    return 0


# ----- jobs handed to the Keeper session -----
def keeper_session_name():
    return LOCAL_SESSION_NAME if mode() == "this_pc" else D.clean_name(conf().get("doorman_name", D.DEFAULT_NAME))


def reach_local_keeper():
    """0.135.7 (F-020, F-271): one PC. The asker was told to message the session named "Keeper", which no session
    could reach ("No agent named 'Keeper' is reachable"; and an account can list two of that name), while typing the
    round into the window the doorman's way worked. So the ask does that itself: types the round into the Keeper
    window Lanes opened, or opens one that starts with it. (rc, what happened)"""
    mine = [s for s in D.list_sessions() if s["by_doorman"] and s["name"].startswith(LOCAL_SESSION_NAME)]
    if mine:
        pid = mine[0]["pid"]
        p = hidden.run([sys.executable, os.path.abspath(D.__file__), "_type", str(pid), "round"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
        if p.returncode == 0:
            return 0, "typed the Keeper's round into its window (pid %d)" % pid
        return 1, ('could not type into the Keeper window (pid %d): %s; type %s in the window titled "%s"'
                   % (pid, ((p.stdout or "") + (p.stderr or "")).strip()[-120:], D.ROUND_TEXT, mine[0]["name"]))
    o = D.open_session(LOCAL_SESSION_NAME, first=D.ROUND_TEXT, background=True)
    if not o.get("ok"):
        return 1, "a Keeper window could not be opened: %s" % o.get("error")
    return 0, "opened a Keeper window that starts with its round (pid %s, on the taskbar)" % o.get("pid")


def cmd_ask(args):
    project = ""
    if "--project" in args:
        i = args.index("--project")
        project = " ".join(args[i + 1:i + 2])
        args = args[:i] + args[i + 2:]
    job = " ".join(args).strip()
    if not job:
        print("keeper: say what the job is")
        return 2
    refresh()
    slug = re.sub(r"[^a-z0-9]+", "-", job.lower())[:50].strip("-") or "job"
    path = os.path.join(home(), "queue", "%s-%s.md" % (time.strftime("%Y-%m-%d-%H%M%S"), slug))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# A job for the Keeper\n\nAsked: %s by %s\nProject: %s\n\n%s\n" % (
            time.strftime("%Y-%m-%d %H:%M"), conf().get("machine_name", "the session that builds"),
            project or "-", job))
    keep([path], "Keeper queue: " + job[:60])
    name = keeper_session_name()
    if mode() == "this_pc":
        rc, how = reach_local_keeper()
        print("keeper: job queued (%s); %s." % (os.path.basename(path), how))
        return rc
    else:
        r = D.call("/status")
        if not r.get("ok"):
            print("keeper: the job is queued (%s); the Keeper PC is not reachable now, it will find it at its next "
                  "round" % os.path.basename(path))
            return 1
        if not r.get("sessions"):
            D.call("/open", {"name": ""})
    print('keeper: job queued (%s). Now message the session named "%s": "a job is in the Keeper\'s queue; run '
          '/lanes:keeper".' % (os.path.basename(path), name))
    return 0


def cmd_finish(name):
    refresh()
    src = os.path.join(home(), "queue", os.path.basename(name))
    if not os.path.isfile(src):
        print("keeper: no such queued job: " + os.path.basename(name))
        return 1
    dst = os.path.join(home(), "queue", "done", os.path.basename(name))
    os.replace(src, dst)
    keep([src, dst], "Keeper: done, " + os.path.basename(name))
    print("keeper: %s finished" % os.path.basename(name))
    return 0


KEEPER_WORK_RE = re.compile(r"front[- ]page|\bINDEX(\.json)?\b|\bthe index\b|activity (line|log)|ACTIVITY\.md",
                            re.I)


def is_code_job(text):
    """0.135.0: a job only a building session can do (the Keeper writes no code): Lanes work. 0.135.14 (F-370): a job
    that asks for the front page, the index or the activity log is the Keeper's own work, also when its project is
    Lanes (a release note: 'refresh the front-page row, the index and one activity line' became a fault, and the front
    page stood a version behind); it says "Lanes work" itself when it really wants code."""
    if re.search(r"\bLanes work\b", text):
        return True
    body = "\n".join(l for l in text.splitlines() if not re.match(r"^(#|Asked:|Project:|Raised:)", l))
    if KEEPER_WORK_RE.search(body):
        return False
    return bool(re.search(r"^Project:\s*lanes(-plugin)?\s*$", text, re.M))


def cmd_tofault(name, quiet=False):
    """0.135.0 (Tefa 2026-12-10): three Lanes jobs from 2026-11-11 to 11-15 sat in the queue for a month; a Keeper may
    not write code, so they never left, and every hour the doorman woke a new Keeper window for them. A code job
    becomes a Lanes fault (faults.py), which /lanes:fixround works, and leaves the queue."""
    src = os.path.join(home(), "queue", os.path.basename(name))
    if not os.path.isfile(src):
        print("keeper: no such queued job: " + os.path.basename(name))
        return 1
    with open(src, encoding="utf-8") as f:
        text = f.read()
    body = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("# ")
            and not re.match(r"^(Asked|Project|Raised):", l)]
    asked = re.search(r"^Asked:\s*(\S+)", text, re.M)
    what = "Keeper job of %s, moved to the fix queue (a Keeper writes no code): %s (the whole job: keeper/queue/done/%s)" % (
        asked.group(1) if asked else "?", re.sub(r"^#+\s*", "", " ".join(body))[:400], os.path.basename(src))
    r = tool("faults.py", "add", "lanes", what)
    if r.returncode != 0:
        print("keeper: could not file it as a fault: " + (r.stdout + r.stderr).strip()[-200:])
        return 1
    m = re.search(r"\bF-\d+\b", r.stdout or "")
    fid = m.group(0) if m else "?"
    dst = os.path.join(home(), "queue", "done", os.path.basename(src))
    os.replace(src, dst)
    keep([src, dst], "Keeper: %s became fault %s" % (os.path.basename(src), fid))
    print("keeper: %s is now Lanes fault %s (waits for /lanes:fixround)" % (os.path.basename(src), fid))
    return 0


ROUND_LOCK = os.path.join(D.STATE_DIR, "keeper-round.lock")
ROUND_LOCK_MIN = 60          # a round cut off (window closed) frees itself after this long
MIN_S = 60                      # seconds in a minute


def round_running():
    """the round lock held by ANOTHER session, fresh, as a dict; else None. 0.112.0: on 2026-11-11 two Keeper windows
    ran a round at the same time on the Keeper PC; one front-page edit failed because the other had made it, and its
    `--mark` still ran."""
    try:
        with open(ROUND_LOCK, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    me = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if time.time() - float(d.get("at", 0)) >= ROUND_LOCK_MIN * MIN_S or (me and d.get("session") == me):
        return None
    return d


def take_round_lock():
    os.makedirs(D.STATE_DIR, exist_ok=True)
    with open(ROUND_LOCK + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"session": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "since": time.strftime("%H:%M"),
                   "at": time.time()}, f)
    os.replace(ROUND_LOCK + ".tmp", ROUND_LOCK)


def front_pages():
    """The pages that sum up every project (the profile README and INDEX.json beside `frontpage =`), as gu.py finds
    them; an empty list when the account has none (0.126.0, issue #15)."""
    fp = expand_conf_path(D.conf().get("frontpage", ""))
    if not fp:
        return []
    folder = fp if os.path.isdir(fp) else os.path.dirname(fp)
    return [p for p in (os.path.join(folder, "README.md"), os.path.join(folder, "INDEX.json")) if os.path.isfile(p)]


def expand_conf_path(p):
    return os.path.expandvars(os.path.expanduser(p.strip())) if p and p.strip() else ""


def cmd_round(mark):
    other = round_running()
    if other:
        print("ANOTHER KEEPER ROUND IS RUNNING in another window (since %s, session %s). This window does nothing "
              "this time: that round covers the same work, and two at once trip over each other's front-page edits. "
              "Say so in one line and stop. (A round that was cut off frees itself %d minutes after it started.)"
              % (other.get("since", "?"), (other.get("session") or "?")[:8], ROUND_LOCK_MIN))
        return 3
    if mark:
        try:
            os.remove(ROUND_LOCK)
        except OSError:
            pass
    else:
        take_round_lock()
    refresh()
    st = state()
    since = st.get("last_round", "")
    print("THE KEEPER'S ROUND (%s%s)" % ("one PC" if mode() == "this_pc" else "two PCs",
                                         ", last round " + since if since else ", first round"))
    queue = sorted(n for n in os.listdir(os.path.join(home(), "queue")) if n.endswith(".md"))
    if not mark:
        for n in list(queue):                     # 0.135.0: code jobs go to the Lanes fix queue by themselves
            with open(os.path.join(home(), "queue", n), encoding="utf-8") as f:
                code = is_code_job(f.read())
            if code and cmd_tofault(n) == 0:
                queue.remove(n)
    print("\n1. Jobs handed over (%d):" % len(queue))
    for n in queue:
        with open(os.path.join(home(), "queue", n), encoding="utf-8") as f:
            body = [l.strip() for l in f.read().splitlines() if l.strip() and not l.startswith("#")]
        print("   - %s\n       %s" % (n, "\n       ".join(body[:6])))
    f = P.folders()
    cutoff = time.time() - ROUND_SHOWS_DAYS * 86400
    ups = [r for p, r in P.labels(f["receipts"]) if r.get("status") == P.ON_GITHUB and r.get("when", "") > since
           and os.path.getmtime(p) > cutoff]
    print("\n2. Uploaded since the last round (%d):" % len(ups))
    for r in ups:
        print("   - %s, %d step(s), %s" % (r["repo"], r.get("steps", 0), r.get("when", "")[:16]))
        print("       moved forward: " + (r.get("note") or "(no note: nothing to say on the front page)"))
        for s in r.get("subjects", [])[:4]:
            print("       . " + s)
    if ups and not front_pages():
        # 0.126.0 (issue #15): an account with no profile page and no INDEX.json has nothing to refresh; say so
        print("   No front page on this account (no `frontpage =` in lanes.conf with a README.md or INDEX.json beside "
              "it): nothing to refresh there. Check the uploads, then mark the round.")
    refused = [r for _, r in P.labels(f["receipts"]) if r.get("status") == P.REFUSED
               and os.path.isfile(os.path.join(f["outbox"], r["id"] + ".json"))]
    print("\n3. Refused hand-overs still waiting for the session that builds (%d):" % len(refused))
    for r in refused:
        print("   - %s: %s" % (r["repo"], r.get("why", "?")))
    due = due_jobs()
    print("\n4. Regular jobs due (%d):" % len(due))
    for j in due:
        print("   - %s: type %s  (%s)" % (j["name"], j["type"], j["what"]))
    if not mark:
        # 0.135.0 (Tefa 2026-12-10, "a system that actually does anything about it"): the round checks written fixes
        # by evidence and counts every pile; both run here, nothing for the window to decide
        tools = os.path.dirname(os.path.abspath(__file__))
        print("\n5. Faults: written fixes with no sign of the fault for two weeks are checked and closed:")
        r = tool("faults.py", "check", "--close")
        print("   " + "\n   ".join(((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-6:] or ["(nothing)"]))
        r = tool("faults.py", "remind")
        if (r.stdout or "").strip():
            print("   " + r.stdout.strip() + "   (say it in the report; never start the fix round yourself)")
        print("\n6. Piles over their limit (say them in the report, one line each):")
        r = tool("piles.py", "--slow", timeout=400)
        print("   " + "\n   ".join(((r.stdout or "").strip().splitlines()[1:]) or ["(none)"]))
    if mark:
        st["last_round"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_state(st)
        round_finished()
        print("\nround marked done.")
        copy_standing()
    return 0


def copy_standing():
    """0.138.0 (F-556): each game's sentence on the front page also goes onto the game's own page (standing.py). Here,
    in the step every round ends with, so it cannot be forgotten; whatever happens, the round stays marked done."""
    import features
    if not front_pages() or not features.is_on("standing"):
        return
    try:
        r = tool("standing.py", "sync", timeout=STANDING_TIMEOUT_S)
        print(((r.stdout or "") + (r.stderr or "")).strip() or "where it stands: standing.py said nothing (run it by hand)")
    except (OSError, subprocess.TimeoutExpired) as e:
        print("where it stands: the games' own pages were NOT brought level (%s): run `standing.py sync`" % e)


def round_finished():
    """0.135.2 (F-019, Workshop 2026-11-24): the doorman's "a round was asked for" (count 1) outlived the round, so the
    next hand-over (count 1 again) counted as already asked for an hour and woke nothing. A round done clears it."""
    try:
        dst = D.read_state()
        if dst.pop("round_asked", None) is not None:
            D.write_state(dst)
    except Exception:  # noqa: BLE001 - the round is done either way
        pass


def wanted(pull=False):
    """what waits for a round: queued jobs + uploads that carry a front-page sentence since the last round"""
    if pull:
        refresh()
    since = state().get("last_round", "")
    jobs = [n for n in os.listdir(os.path.join(home(), "queue")) if n.endswith(".md")]
    f = P.folders()
    cutoff = time.time() - ROUND_SHOWS_DAYS * 86400
    notes = [r for p, r in P.labels(f["receipts"]) if r.get("status") == P.ON_GITHUB and r.get("when", "") > since
             and r.get("note") and os.path.getmtime(p) > cutoff]
    return len(jobs), len(notes)


def cmd_wanted(pull):
    if round_running():                                            # the doorman must not start a second one
        print("0  (a Keeper round is running now)")
        return 0
    jobs, notes = wanted(pull)
    print("%d  (%d queued job(s), %d upload(s) with a sentence for the front page)" % (jobs + notes, jobs, notes))
    return 0


def cmd_developer(name):
    """0.113.0, asked for by the person 2026-11-11: "if you need developer pc to do stuff, please open a new window just
    for that". The doorman serves on the Developer PC too (`doorman.py install` there, `doorman_allow` = this PC);
    `doorman_peer` here names it. The window gets only a name: the job goes to it as a message, never typed in."""
    if role() != "keeper":
        print("keeper: only the Keeper PC opens windows on the Developer PC")
        return 1
    name = D.clean_name(name) or "Keeper job"
    r = D.call("/open", {"name": name})
    if not r.get("ok"):
        print("keeper: could not open a window on the Developer PC: %s" % r.get("error", "?"))
        return 1
    print("keeper: opened '%s' on the Developer PC (pid %s). Message it the job by that name; when it reports done, "
          "close it: doorman.py close %s" % (r.get("name") or name, r.get("pid"), r.get("pid")))
    return 0


def cmd_close():
    if mode() != "this_pc":
        print("keeper: only the one-PC mode closes Keeper sessions from here; on two PCs use doorman.py close <pid>")
        return 1
    mine = [s for s in D.list_sessions() if s["by_doorman"] and s["name"].startswith(LOCAL_SESSION_NAME)]
    worst = 0
    for s in mine:
        r = D.close_session(s["pid"])
        print("keeper: %s %s" % (s["name"], "closed" if r.get("ok") else "NOT closed: " + r.get("error", "?")))
        worst = max(worst, 0 if r.get("ok") else 1)
    if not mine:
        print("keeper: no Keeper session is open")
    return worst


# 0.124.0, asked for by the person 2026-11-24 (two Keeper windows left open after one hand-over): "with these, once they
# are done, i need you to close them too automatically". On one PC a Keeper window that Lanes opened closes by itself when
# its reply ends and its round is done, or when another window has the round (it only said so and stopped). It stays open
# while its own round is not marked done, or when its reply ends with a question. A window a person opened is never
# closed. The Stop hook asks (hooks/session-hand.py); `keeper_autoclose = off` keeps the windows open.
def round_lock_holder():
    """the session id holding a fresh round lock, or '' (whoever it is)"""
    try:
        with open(ROUND_LOCK, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return ""
    if time.time() - float(d.get("at", 0)) >= ROUND_LOCK_MIN * MIN_S:
        return ""
    return d.get("session") or ""


def autoclose(session_id, last_text, pid=None):
    """Stop hook: the line to show ('' = nothing to say); starts the close when it is safe"""
    if mode().split("#")[0].strip() != "this_pc":
        return ""
    if conf().get("keeper_autoclose", "on").split("#")[0].strip().lower() in ("off", "no", "0", "false"):
        return ""
    opened = D.read_state().get("opened", {})
    if not any((v.get("name") or "").startswith(LOCAL_SESSION_NAME) for v in opened.values()):
        return ""                                                  # no Keeper window was opened by Lanes: nothing to do
    import handon
    pid = pid or handon.own_session_pid()
    mine = opened.get(str(pid)) if pid else None
    if not mine or not (mine.get("name") or "").startswith(LOCAL_SESSION_NAME):
        return ""                                                  # not a Keeper window Lanes opened
    if session_id and round_lock_holder() == session_id:
        return "🔒 Keeper: this window stays open: its round is not marked done yet."
    if handon.ends_with_question(last_text or ""):
        return "🔒 Keeper: this window stays open: its reply ends with a question for you."
    if os.environ.get("KEEPER_TEST_NO_CLOSE"):
        return "🔒 Keeper: would close now (test)."
    hidden.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "handon.py"), "_exit",
                      str(pid)], creationflags=D.CREATE_NO_WINDOW if os.name == "nt" else 0, close_fds=True)
    return "🔒 Keeper: the round is done; this window closes by itself."


def main(argv):
    verb = argv[0] if argv else ""
    if verb == "brief":
        return cmd_brief()
    if verb == "due":
        return cmd_due()
    if verb == "done" and len(argv) > 1:
        return cmd_done(argv[1])
    if verb == "jobs":
        return cmd_jobs(argv[1:])
    if verb == "ask":
        return cmd_ask(argv[1:])
    if verb == "finish" and len(argv) > 1:
        return cmd_finish(argv[1])
    if verb == "tofault" and len(argv) > 1:
        refresh()
        return cmd_tofault(argv[1])
    if verb == "round":
        return cmd_round("--mark" in argv)
    if verb == "wanted":
        return cmd_wanted("--pull" in argv)
    if verb == "close":
        return cmd_close()
    if verb == "developer" and len(argv) > 1:
        return cmd_developer(" ".join(argv[1:]))
    if verb == "mode":
        print("%s (%s)" % (mode(), role()))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    sys.exit(main(sys.argv[1:]))
