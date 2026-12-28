#!/usr/bin/env python3
"""game_wait.py - another window has a game: wait until it is done and its game is closed, then start by yourself
(lanes-next, 2026-12-28, extra `game_wait`).

Asked for by the maintainer, 2026-12-28: "another session is working on the darkness - can we make this automatic, that
you recognize, maybe by pc usage, that something else is working on a game right now, seek out the session that is
doing it, and hold off until it finishes and closes the game, then automatically start the task?" The same day, to
building it in for every game: "yes please". And: "another session must be able to start the game once a session working on
something closes the game with no intention of starting it again [...] and don't have to wait until everything is saved".

    python game_wait.py who  [project]                    who has a game on this PC (exit 0 = nobody, 1 = somebody)
    python game_wait.py wait [project] [--quiet-min N]    ends once nobody has had one for N minutes (3; or
                                                          game_wait_min in lanes.conf) and this session holds the
                                                          one-game lock. Exit 0 = start; 1 = gave up; 3 = window closed
    python game_wait.py done [project]                    this session has closed its game for the last time: whoever
                                                          waits may start now, while this one still writes and saves

project = the game THIS session is for: its own running game is never waited for.

`wait` is started as a BACKGROUND command: its end wakes the session, which then starts its own game work. Waiting costs
no AI usage. A typed /lm or /ms is sent here by hooks/clash-guard.py instead of being refused.

Four signs, all of this PC only (nothing is asked of GitHub):
  1. the one-game lock (clash.py, job "live"), or VR Bench or a menu route at work;
  2. a program out of one of our games' folders runs (programs.py);
  3. a window works on another game as /lm or /ms (the project guard's hold). That is the sign between two builds, when
     the game is closed for some minutes but the session is not done. A window that has closed does not count, nor one
     that has been idle for IDLE_MIN: it finished and forgot to say so;
  4. all quiet for some minutes in a row: a rebuild and restart is not the end. Not needed when the window that had the
     game said `done`: then it starts at once.
A `done` is undone by itself when that session or that game takes the one-game lock again (clash.take).
`who` and `wait` only look: no key, no window, no message to anybody.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import clash  # noqa: E402

HOLD_DIR = os.path.join(clash.STATE_DIR, "projects-held")
WINDOWS_DIR = os.environ.get("LANES_WINDOWS_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "sessions")
LOOK_S = float(os.environ.get("LANES_GAME_WAIT_LOOK_S") or 10)
QUIET_MIN = 3.0             # quiet this long in a row = finished
IDLE_MIN = 30               # a window idle this long has finished its game work, even if it never said so
GIVE_UP_H = 24              # nobody waits for ever: the session is told, and asks the person
SETTLE_S = float(os.environ.get("LANES_GAME_WAIT_SETTLE_S") or 2)   # two waiting windows: whoever wrote the lock last has it
START, GAVE_UP, CLOSED = 0, 1, 3


def windows():
    """[{pid, session, name, idle_min}] of the Claude windows open on this PC (Claude Code writes one small file each).
    A file that cannot be read is left out: the lock still guards."""
    out, live = [], clash.live_windows()
    try:
        files = [f for f in os.listdir(WINDOWS_DIR) if f.endswith(".json")]
    except OSError:
        return out
    for f in files:
        try:
            with open(os.path.join(WINDOWS_DIR, f), encoding="utf-8") as h:
                d = json.load(h)
            pid = int(d["pid"])
            idle = 0.0
            if d.get("status") == "idle":
                idle = max(0.0, time.time() - float(d.get("statusUpdatedAt") or d.get("updatedAt") or 0) / 1000) / 60
            if live is None or pid in live:
                out.append({"pid": pid, "session": d.get("sessionId", ""), "name": d.get("name", ""), "idle_min": idle})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def window_of(open_windows, session, pid):
    for w in open_windows:
        if (session and w["session"] == session) or (pid and w["pid"] == pid):
            return w
    return None


def number(text):
    return int(text) if str(text).strip().isdigit() else 0


def called(w):
    return "" if not w or not w["name"] else " in the window \"%s\"" % w["name"]


def holds():
    """[(project, record)] of the games a window is on as /lm or /ms"""
    out = []
    try:
        files = sorted(os.listdir(HOLD_DIR))
    except OSError:
        return out
    for f in files:
        try:
            with open(os.path.join(HOLD_DIR, f), encoding="utf-8") as h:
                rec = json.load(h)
            if f.endswith(".json") and rec.get("claim") in ("/lm", "/ms"):
                out.append((f[:-len(".json")], rec))
        except (OSError, ValueError, AttributeError):
            continue
    return out


def look_done():
    """{project: session} of the games whose window said it closed them for the last time"""
    out = {}
    try:
        for f in os.listdir(clash.DONE_DIR):
            with open(os.path.join(clash.DONE_DIR, f), encoding="utf-8") as h:
                out[f[:-len(".json")]] = json.load(h).get("session", "")
    except (OSError, ValueError, AttributeError):
        pass
    return out


def say_done(c, project, session):
    """(ok, line): this session is finished with its game (not with its work)"""
    names = [project] if project else [p for p, rec in holds() if session and rec.get("session") == session]
    if not session or not names:
        return False, "say which game: game_wait.py done <project>"
    held = dict(holds())
    for name in names:
        if held.get(name, {}).get("session", session) != session:
            return False, "%s belongs to another window; only that window can say it is done with it" % name
    os.makedirs(clash.DONE_DIR, exist_ok=True)
    for name in names:
        with open(os.path.join(clash.DONE_DIR, name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"session": session, "when": clash.now_text()}, f)
    for rec in clash.local_locks():
        if rec["job"] == "live" and rec.get("session") == session:
            clash.release(c, "live", rec["project"], local_only=True)
    own = set().union(*[own_names(n) for n in names])
    still = [g for g in running_games() if g.lower() in own]
    return True, "DONE with the game: %s. A waiting window may start%s. To start it again, take the game first: clash.py take live %s" % (
        ", ".join(names), " as soon as it is closed (it still runs)" if still else " now", names[0])


def running_games():
    """names of our games that run now; [] when nobody could look (the lock still guards)"""
    if os.environ.get("LANES_GAME_WAIT_GAMES") is not None:       # tests only: "a,b"
        return [g for g in os.environ["LANES_GAME_WAIT_GAMES"].split(",") if g]
    import programs
    return programs.games()[0]


def own_names(project):
    """the project's own name and its game's title, as programs.py would say it"""
    names = {project.lower()}
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "begone"))
        import collector
        names.add(str(collector.games()[project].get("title") or project).lower())
    except Exception:  # noqa: BLE001 - no such game listed: its name is all there is
        pass
    return names


def others(c, project="", session=""):
    """[text] of everybody else who has a game on this PC now, in plain words; [] = nobody"""
    return look(c, project, session)[0]


def look(c, project="", session=""):
    """([text], {project}) of everybody else who has a game on this PC now"""
    open_windows, held, over, found, said = windows(), holds(), look_done(), [], set()
    mine = {p for p, rec in held if session and rec.get("session") == session} | ({project} if project else set())
    for rec in clash.local_locks():
        if session and rec["job"] == "live" and rec.get("session") == session and rec["project"] != clash.ALL:
            mine.add(rec["project"])            # this session's own game, running from before
    for rec in clash.blockers(c, "live", project or clash.ALL, session, []):
        if rec.get("by") == "collector" and rec["project"] in mine:
            continue
        w = window_of(open_windows, rec.get("session", ""), number(rec.get("window", "")))
        games = {rec["project"]} if rec["project"] not in ("", clash.ALL) else {
            p for p, h in held if w and h.get("session") == w["session"]}
        for p, h in held:                       # a program's lock (the collector's, VR Bench's) names no window
            if w is None and p in games:
                w = window_of(open_windows, h.get("session", ""), number(h.get("pid", "")))
        said |= games
        found.append("%s%s since %s" % (", ".join(sorted(games)) or clash.JOBS[rec["job"]]["label"], called(w),
                                        rec["when"].strftime("%H:%M") if rec["when"] else "an unknown time"))
    for name, rec in held:
        if name in mine or name in said or (over.get(name) and over[name] == rec.get("session")):
            continue
        w = window_of(open_windows, rec.get("session", ""), number(rec.get("pid", "")))
        if w is None or w["idle_min"] >= IDLE_MIN:
            continue
        said.add(name)
        found.append("%s%s (%s, not finished yet)" % (name, called(w), rec["claim"]))
    known = set().union(*[own_names(p) for p in mine | said]) if mine | said else set()
    return found + ["the game %s is running" % g for g in running_games() if g.lower() not in known], said


def quiet_minutes(c, argv):
    for text in ([argv[argv.index("--quiet-min") + 1]] if "--quiet-min" in argv[:-1] else []) + [str(c.get("game_wait_min", ""))]:
        if re.fullmatch(r"\d+(\.\d+)?", text.strip()):
            return float(text)
    return QUIET_MIN


def take_lock(c, project, session):
    """(it is ours, line). Written, then read again: two windows that waited for the same game end at the same moment,
    and there is one lock file, so whoever wrote it last has the game and the other waits on."""
    import features
    if not features.is_on("clash_guard"):
        return True, "no lock is kept (the extra No clashes is off)"
    ok, line = clash.take(c, "live", project or clash.ALL, session)
    if not ok:
        return False, line
    time.sleep(SETTLE_S)
    if any(r["job"] == "live" and r.get("session", "") == session for r in clash.local_locks()):
        return True, line
    return False, "another waiting window was first"


def wait(c, project, session, quiet_s):
    me, began, quiet_since, said, had = clash.own_window_pid(), time.time(), None, None, set()

    def say(text):
        print("%s %s" % (time.strftime("%H:%M"), text), flush=True)
    while True:
        live = clash.live_windows() if me else None
        if live is not None and me not in live:
            return CLOSED       # nobody is left to start anything
        if time.time() - began > GIVE_UP_H * 3600:
            say("GAVE UP after %d hours: %s. Ask the person what to do." % (GIVE_UP_H, "; ".join(said or ["still not free"])))
            return GAVE_UP
        try:
            busy, games = look(c, project, session)
        except Exception as e:  # noqa: BLE001 - one look that failed is not "free"
            busy, games = ["could not look (%s)" % type(e).__name__], set()
        if busy:
            quiet_since, had = None, games
            if busy != said:
                say("WAITING for " + "; ".join(busy))
                said = busy
        else:
            quiet_since = quiet_since or time.time()
            finished = had and had <= set(look_done())      # they said so: a rebuild is ruled out
            if finished or time.time() - quiet_since >= quiet_s:
                ok, line = take_lock(c, project, session)
                if ok:
                    say("FREE: nobody has a game on this PC, and this session holds the game now. Carry on with the "
                        "command that waited, without asking.")
                    return START
                say("NOT YET: " + line)
                quiet_since, said, had = None, None, set()
        time.sleep(LOOK_S)


def hook_text(command, who):
    """what a session is told whose typed /lm or /ms came while another window has a game"""
    tool = "python \"%s\"" % os.path.join(HERE, "game_wait.py").replace("\\", "/")
    return ("THE PC IS BUSY WITH ANOTHER GAME: %s. So /%s waits; it is not refused. Do this: (1) Find out which project the "
            "command is for. If the running game IS that game and no other window works on it (the person started it by "
            "hand), do not wait: `python \"%s\" take live <project>` and go on as usual. (2) Otherwise say in one plain "
            "line who has the PC and that you start by yourself when it is free. (3) Start this as a BACKGROUND command: "
            "`%s wait <project>`, and tell that window in ONE message (SendMessage) that you wait, and that `%s done "
            "<its project>`, run right after it closes its game for the last time and before it saves, lets you start at "
            "once; it may ignore it. (4) Do only what needs no game (the claim, the notes, desk work); start no game, press no "
            "key, touch no headset. (5) When the background command ends with FREE, carry on with /%s by yourself, without "
            "asking%s. Never end the other window's game, and never use \"force\" yourself: that is the person's word."
            % ("; ".join(who), command, os.path.join(HERE, "clash.py").replace("\\", "/"), tool, tool, command,
               " (the person starts the game in /ms: tell them the PC is free)" if command == "ms" else ""))


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    words = [a for i, a in enumerate(argv[1:], 1) if not a.startswith("--") and argv[i - 1] != "--quiet-min"]
    if not words or words[0] not in ("who", "wait", "done"):
        print(__doc__)
        return 2
    c, session = clash.FL.conf(), os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    project = words[1] if len(words) > 1 else ""
    if words[0] == "who":
        busy = others(c, project, session)
        print("BUSY: " + "; ".join(busy) if busy else "FREE: nobody has a game on this PC")
        return 1 if busy else 0
    if words[0] == "done":
        ok, line = say_done(c, project, session)
        print(line)
        return 0 if ok else 1
    return wait(c, project, session, 60 * quiet_minutes(c, argv))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
