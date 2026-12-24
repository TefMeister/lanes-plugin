#!/usr/bin/env python3
"""scan_priority.py - the full scan goes first: every other session on this PC saves, stops and waits until it has
finished (0.110.0, 2026-11-11, feature `scan_priority`).

The maintainer, 2026-11-11: "add a guard to the fullscan command and all the commands it has in it, to have priority
- so that when a session is already working on something on Keeper pc and Developer pc is modding stuff, then Keeper
pc will save safely what it's working on, but then stop and let the fullscan run until it's finished before starting
work again". And for the other PC: "it should be safe for Developer pc to just queue up saved files for Keeper pc,
without Keeper PC doing anything with them until fullscan has finished."

The clash guard (tools/clash.py) already keeps two scans, or a scan and one of its own parts, from running at once.
It says nothing to a session that is simply at work (writing a tool, a Keeper's round) when the scan starts, and the
scan tidies, saves and publishes the same files. This is that missing half.

    python scan_priority.py status           exit 0 = a full scan (or one of its parts) holds this PC; one line says which
    python scan_priority.py wait [--session <id>]
                                             return when it has ended. Run it as a BACKGROUND command: the session is
                                             called back when it returns, and carries on where it stopped
    python scan_priority.py lift             the PERSON's word: let the other sessions work beside this run after all
    python scan_priority.py done [--session <id>]
                                             the scan's OWN word, once its parts are done and saved (0.116.0): the
                                             hold ends even if the window goes on working
    python scan_priority.py installs start|end [--session <id>]
                                             the scan's ticked installs hold the PC again while they run (0.135.4)
    python scan_priority.py beat <session>   (the hook) the session that runs the scan is alive

HOW IT HOLDS (hooks/scan-priority.py, run with the other tool guards)
  The scan's own session passes, and each of its tool calls is a heartbeat. Any OTHER session on this PC:
  1. at its first tool call after the scan started it is told, once: finish the step you are in, save it, say in one
     line that you wait, start `wait` in the background, do nothing more;
  2. GRACE_MIN minutes later every edit and every command that is not a save is refused until the scan has ended.
  Hand-overs from the other PC wait too: parcel.py answers "not yet" and takes them when the scan has ended, in order.
  The other PC itself is not held: it keeps working and handing over.

WHEN THE SCAN'S WINDOW DIES. Its lock on this PC would last STALE_H hours. Here it counts as ended once the scan's
session has made no tool call for QUIET_MIN minutes, so a crashed scan never freezes the PC for long.

WHEN THE SCAN IS DONE BUT ITS WINDOW WORKS ON (0.116.0, 2026-11-14, Developer PC: the scan's parts were done by
12:15, the window went on to other jobs and every call was a heartbeat, so the PC was held until 16:10). The hold
ends at the scan's own `done` (fullscan step 7), and by itself when its session runs one of the scan's closing steps
(the stamps, the snapshot after, giving the lock back), and at the latest HOLD_MAX_H hours after the run started.

WHICH RUNS HAVE PRIORITY. `scan_priority_jobs = fullscan, gd, gr, sr, od, gu, ch, gs` in lanes.conf (that is the
default: the full scan and every command it runs inside itself, also when one of them is run alone).
`scan_priority_jobs = none`: the work goes first; no scan makes a window wait, only a scan's installs still do.
Tests set LANES_STATE_DIR and LANES_CONFIG. Never fails closed: an error here lets everything through.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
DIR = os.path.join(STATE_DIR, "scan-priority")
BEAT = os.path.join(DIR, "beat.json")
LIFT = os.path.join(DIR, "lift.json")
ENDED = os.path.join(DIR, "ended.json")
DEFAULT_JOBS = ("fullscan", "gd", "gr", "sr", "od", "gu", "ch", "gs")
GRACE_MIN = 10              # how long a working session has to finish its step and save, once told
QUIET_MIN = 45              # the scan's session silent this long = its window died; the hold ends
WAIT_POLL_S = 15            # how often `wait` looks
WAIT_MAX_H = 12             # `wait` gives up after this (the lock itself is stale by then)
HOLD_MAX_H = 6              # a run holds the PC at most this long, however busy its window stays (0.116.0)
INSTALLS = os.path.join(DIR, "installs.json")
INSTALLS_MAX_H = 3          # the scan's installs hold the PC at most this long (a crashed install never freezes it)
REMIND_MIN = 4              # a told session that keeps working is told again this often, until the grace is over


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def priority_jobs(c):
    """0.138.1 (F-518): `scan_priority_jobs = none` = the work goes first: no scan holds anybody, only its installs do
    (the setup choice "Which goes first")"""
    raw = (c or {}).get("scan_priority_jobs", "")
    if raw.strip().lower() in ("none", "no", "off", "work"):
        return set()
    names = [x.strip() for x in raw.split(",") if x.strip()] if raw else list(DEFAULT_JOBS)
    return set(names)


def lock_id(rec):
    """what tells one run from the next: the same job started again later is a new run"""
    return "%s|%s|%s|%s" % (rec.get("job"), rec.get("project"), rec.get("session"), rec.get("since"))


def beat(session, now=None):
    if session:
        _write(BEAT, {"session": session, "at": now or time.time()})


def lift(recs, now=None):
    """the person's word covers every run going on now (F-518: a second lift used to undo the first)"""
    recs = [recs] if isinstance(recs, dict) else list(recs)
    old = [i for i in lifted() if i not in [lock_id(r) for r in recs]][-20:]
    _write(LIFT, {"locks": old + [lock_id(r) for r in recs], "at": now or time.time()})


def lifted():
    d = _read(LIFT)
    return list(d.get("locks", [])) + ([d["lock"]] if d.get("lock") else [])


def end_run(session, c=None):
    """the scan's session says its run is done: every priority lock it holds stops holding the others. Returns how
    many locks that was."""
    import clash
    import fullscan_lock as FL
    if not session:
        return 0
    wanted = priority_jobs(FL.conf() if c is None else c)
    ids = [lock_id(r) for r in clash.local_locks() if r.get("job") in wanted and r.get("session") == session]
    if ids:
        old = [i for i in _read(ENDED).get("locks", []) if i not in ids][-50:]
        _write(ENDED, {"locks": old + ids})
    return len(ids)


def running(session="", c=None, now=None):
    """the lock of the priority run that holds this PC against `session`, or None.
    None when the run is this session's own, was lifted by the person, or its window died. A session that itself holds
    a priority run never waits for another one: two scans waited for each other until the 45-minute limit and every
    other window waited for both (F-518, 2026-12-23). What must not run beside what is the clash guard's job."""
    found = holding(session, c, now)
    if found and session and own_run(session, c):
        found = []
    return found[0] if found else installs_running(session, now or time.time())


def own_run(session, c=None):
    """whether `session` holds a priority run that is not done yet"""
    import clash
    import fullscan_lock as FL
    wanted, ended = priority_jobs(FL.conf() if c is None else c), set(_read(ENDED).get("locks", []))
    return any(r.get("job") in wanted and r.get("session") == session and lock_id(r) not in ended
               and clash.age_h(r.get("when")) < clash.STALE_H for r in clash.local_locks())


def holding(session="", c=None, now=None):
    """every priority run of other sessions that holds this PC now, oldest lock file first"""
    import clash
    import fullscan_lock as FL
    c = FL.conf() if c is None else c
    now = now or time.time()
    wanted = priority_jobs(c)
    let_go = set(lifted())
    found = []
    ended = set(_read(ENDED).get("locks", []))
    b = _read(BEAT)
    for rec in clash.local_locks():
        if rec.get("job") not in wanted or not rec.get("session") or rec["session"].startswith("tool-"):
            continue                                    # a lock with no session belongs to no window: nothing to wait for
        if clash.age_h(rec.get("when")) >= clash.STALE_H:
            continue
        if session and rec["session"] == session:
            continue
        if lock_id(rec) in let_go or lock_id(rec) in ended:
            continue
        started = rec["when"].timestamp() if rec.get("when") else now
        if now - started > HOLD_MAX_H * 3600:
            continue                                    # held long enough: a run never holds the PC all day
        last = b.get("at", 0) if b.get("session") == rec["session"] else 0
        if now - max(started, last) > QUIET_MIN * 60:
            continue                                    # its window died without giving the lock back
        found.append(rec)
    return found


def installs_running(session="", now=None):
    """0.135.4 (F-010, Build PC 2026-11-28): the scan ends its hold at step 7 so others carry on while its questions
    wait, but the ticked installs come after: the compiler was updated under a session that had been let go (its
    headers then failed). `installs start` holds the PC again until `installs end`, at most INSTALLS_MAX_H hours."""
    rec = _read(INSTALLS)
    now = now or time.time()
    if not rec.get("at") or now - rec["at"] > INSTALLS_MAX_H * 3600 or (session and rec.get("session") == session):
        return None
    return {"job": "fullscan-installs", "session": rec.get("session", ""), "when": None, "installs": True}


def is_holder(session, c=None):
    """whether `session` holds a priority run on this PC, however long it has been quiet (its next call is a
    heartbeat again: a scan may sit in one long step for longer than QUIET_MIN)"""
    import clash
    import fullscan_lock as FL
    if not session:
        return False
    wanted = priority_jobs(FL.conf() if c is None else c)
    return any(r.get("job") in wanted and r.get("session") == session and clash.age_h(r.get("when")) < clash.STALE_H
               for r in clash.local_locks())


def label(rec):
    if rec.get("installs"):
        return "the full scan's installs"
    import clash
    j = clash.JOBS.get(rec.get("job"), {})
    since = rec["when"].strftime("%H:%M") if rec.get("when") else "an unknown time"
    return "%s (started %s)" % (j.get("label", rec.get("job")), since)


def holding_line():
    """for programs that are no session (the hand-over receiver, the doorman): one plain line while a priority run
    holds this PC and the extra is on, else "". Never raises."""
    try:
        import features
        if not features.is_on("scan_priority"):
            return ""
        rec = running("")
        return ("%s is running on the Keeper; it takes this when the scan has ended" % label(rec)) if rec else ""
    except Exception:  # noqa: BLE001 - a hand-over must never be lost to an error here
        return ""


def marker_path(session):
    return os.path.join(DIR, "told-%s.json" % re.sub(r"[^\w.-]", "_", session or "none"))


def stage(session, rec, now=None):
    """('tell' | 'remind' | 'grace' | 'hold', minutes left of the grace) for a session that is not the scan's.
    'tell' exactly once per run; 'remind' now and then while the grace lasts; 'hold' once it is over."""
    now = now or time.time()
    path = marker_path(session)
    m = _read(path)
    if m.get("lock") != lock_id(rec):
        _write(path, {"lock": lock_id(rec), "told": now, "reminded": now})
        return "tell", GRACE_MIN
    left = GRACE_MIN - (now - m.get("told", now)) / 60.0
    if left <= 0:
        return "hold", 0
    if now - m.get("reminded", now) >= REMIND_MIN * 60:
        m["reminded"] = now
        _write(path, m)
        return "remind", left
    return "grace", left


def tidy(session):
    """the run ended: forget what this session was told, so the next run tells it afresh"""
    try:
        os.remove(marker_path(session))
    except OSError:
        pass


def main(argv):
    verb = argv[0] if argv else "status"
    session = ""
    if "--session" in argv:
        i = argv.index("--session")
        session = argv[i + 1] if i + 1 < len(argv) else ""
    if verb == "beat":
        beat(argv[1] if len(argv) > 1 else "")
        return 0
    if verb == "status":
        rec = running(session)
        print("SCAN PRIORITY: %s holds this PC; other sessions save and wait." % label(rec) if rec
              else "SCAN PRIORITY: no full scan is running on this PC.")
        return 0 if rec else 1
    if verb == "lift":
        rec = running("")
        if not rec:
            print("SCAN PRIORITY: nothing to lift, no full scan is running on this PC.")
            return 1
        runs = holding("") or [rec]
        lift(runs)
        print("SCAN PRIORITY: lifted for %s. Other sessions may work beside it; the next run holds again."
              % " and ".join(label(r) for r in runs))
        return 0
    if verb == "done":
        n = end_run(session or os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
        print("SCAN PRIORITY: the run is done; the other sessions on this PC carry on." if n
              else "SCAN PRIORITY: this session holds no priority run here; nothing to end.")
        return 0
    if verb == "installs" and len(argv) > 1 and argv[1] in ("start", "end"):
        if argv[1] == "start":
            _write(INSTALLS, {"session": session or os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "at": time.time()})
            print("SCAN PRIORITY: the installs hold this PC until `scan_priority.py installs end`.")
        else:
            try:
                os.remove(INSTALLS)
            except OSError:
                pass
            print("SCAN PRIORITY: the installs are done; the other sessions on this PC carry on.")
        return 0
    if verb == "wait":
        end = time.time() + WAIT_MAX_H * 3600
        waited = False
        while time.time() < end:
            if not running(session):
                tidy(session)
                print("SCAN PRIORITY: the full scan has ended%s. Carry on where you stopped: pull first, the scan may "
                      "have changed and uploaded files." % ("" if waited else " (or none was running)"))
                return 0
            waited = True
            time.sleep(WAIT_POLL_S)
        print("SCAN PRIORITY: still held after %d h; ask the person." % WAIT_MAX_H)
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
