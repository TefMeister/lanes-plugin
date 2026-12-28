#!/usr/bin/env python3
"""letgo.py - a session that has finished lets go of everything it holds on this PC, by itself (0.133.0).

Why: Tefa, 2026-12-10: "can every session let go of the game once a run is finished, not hold any claim or still
working on it status, when a prompt is created for another session, or when you open a new session yourself and the
old one stays open. i get this frequently, that a new session cannot start work because another session is still
working on things, when it is not". The same morning a window that had said "safe to close" still held the
one-game-at-a-time lock (taken when /lm was typed, kept until the window closes) and its hold on the game's files,
and the next window's /lm was refused. A window that stays open after its work is the normal case, not a rare one.

    python letgo.py [--quiet]                   give back what THIS window holds: its clash-guard locks (the game
                                                lock of /lm and /ms, a sweep's lock ...) and its holds on projects' files
    python letgo.py <project ...> [--quiet]     only those projects' holds, whoever wrote them; what this window holds on
                                                other projects stays, and the game lock too while there is such a hold
    python letgo.py --what                      only say what this window holds

What stays: the game lock while a game of ours is still running (the run is not over), a lock whose own program is
still running (a release in the background, F-733), and anything another window holds. Nothing here touches the board on GitHub: a LIVE claim is given back by `lane-claim.sh release`, which calls
this. Called by `lane-claim.sh release`, by the end-of-session lines (`parcel.py light`, `handover.py close`) and by
/lanes:next. If the session works on, it takes its holds again the usual way (the first edit; the next /lm).
"this window" = the session id Claude Code gives its tools (CLAUDE_CODE_SESSION_ID) or its window's process.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "begone"))

STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
HOLD_DIR = os.path.join(STATE_DIR, "projects-held")
GAME_JOB = "live"       # the clash guard's one-game-at-a-time lock


def me():
    """(session id, window pid): either may be empty / 0 when it cannot be told"""
    import clash
    sid = os.environ.get("LANES_LETGO_SESSION") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    try:
        pid = int(os.environ.get("LANES_LETGO_WINDOW") or clash.own_window_pid() or 0)
    except ValueError:
        pid = 0
    return sid, pid


def mine(rec, sid, pid, window_key):
    """is this lock or hold this window's? by session id, else by the window's process"""
    if sid and rec.get("session") == sid:
        return True
    w = str(rec.get(window_key, "")).strip()
    return bool(pid and w.isdigit() and int(w) == pid)


def game_running():
    """the name of a running program that lives in one of our games' folders, or '' (tests: LANES_LETGO_GAME)"""
    if os.environ.get("LANES_LETGO_GAME") is not None:
        return os.environ["LANES_LETGO_GAME"]
    try:
        import collector
        import psutil
        folders = [os.path.normcase(v["where"]) for v in collector.games(force=True).values() if v.get("where")]
        for p in psutil.process_iter(["name", "exe"]):
            path = os.path.normcase(p.info.get("exe") or "")
            if path and any(path.startswith(f) for f in folders):
                return p.info.get("name") or "a game"
    except Exception:  # noqa: BLE001 - cannot tell: say nothing runs, the lock is this window's own to give back
        pass
    return ""


def holds():
    out = []
    try:
        names = sorted(os.listdir(HOLD_DIR))
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json"):
            continue
        try:
            with open(os.path.join(HOLD_DIR, n), encoding="utf-8") as f:
                h = json.load(f)
        except (OSError, ValueError):
            continue
        h["project"] = n[:-5]
        out.append(h)
    return out


def letgo(projects=(), only_say=False):
    """Returns (released lines, kept lines)."""
    import clash
    sid, pid = me()
    done, kept = [], []
    running = None
    c = clash.FL.conf()
    wanted = {p.strip().lower() for p in projects}
    # F-572 (2026-12-25): releasing one project's claim gave back every hold of the window, also the one on the game it was
    # still working on, and another window could take that game. With names, only what belongs to those names goes.
    others = [h for h in holds() if mine(h, sid, pid, "pid") and h["project"].lower() not in wanted] if wanted else []
    for rec in clash.local_locks():
        if not mine(rec, sid, pid, "window"):
            continue
        name, project = rec.get("job", ""), rec.get("project", clash.ALL)
        if wanted and project.lower() not in wanted and (name != GAME_JOB or project != clash.ALL or others):
            continue
        if rec.get("pid") and clash.program_runs(rec):      # F-733: a release still at work behind this window
            kept.append("the lock '%s' stays: its program is still running and gives it back itself" % name)
            continue
        if name == GAME_JOB:
            running = game_running() if running is None else running
            if running:
                kept.append("the game lock stays: %s is still running" % running)
                continue
        if only_say:
            done.append("holds the lock '%s'%s" % (name, "" if project == clash.ALL else " on " + project))
            continue
        ok, _said = clash.release(c, name, project)
        if ok:
            done.append("the lock '%s'%s" % (name, "" if project == clash.ALL else " on " + project))
    for h in holds():
        if not (h["project"].lower() in wanted if wanted else mine(h, sid, pid, "pid")):
            continue
        if only_say:
            done.append("holds the files of %s" % h["project"])
            continue
        try:
            os.remove(os.path.join(HOLD_DIR, h["project"] + ".json"))
            done.append("the hold on %s" % h["project"])
        except OSError:
            pass
    return done, kept


def main(argv):
    quiet, what = "--quiet" in argv, "--what" in argv
    projects = [a for a in argv if not a.startswith("--")]
    try:
        done, kept = letgo(projects, only_say=what)
    except Exception as e:  # noqa: BLE001 - an end step must never fail the command that called it
        if not quiet:
            print("letgo: could not look (%s); nothing changed" % e)
        return 0
    if what:
        print("letgo: this window " + ("; ".join(done) if done else "holds nothing") + ("; " + "; ".join(kept) if kept else ""))
        return 0
    if done and not quiet:
        print("letgo: this window let go of " + ", ".join(done) + ".")
    for k in kept:
        print("letgo: " + k + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
