#!/usr/bin/env python3
"""gentle.py - heavy background work steps aside for what is live on this PC (F-523, 0.138.1).

2026-12-23: the test set and the repo sweep ran beside a game that was being tested, at normal priority, and kept the
processor at 75-99% for over half an hour. Now every heavy script starts with one line:

    "$PY" "<tools>/gentle.py" shell $$            in a bash script, before its work
    import gentle; gentle.start("the tool check")  in a Python tool

which (1) waits while a game runs on this PC, at most WAIT_MAX_S, saying so once: a running game is being measured
(the collector notes its frame times), and work beside it spoils the numbers; (2) then puts the script below normal
priority, or at idle priority when the game is still running. Everything the script starts inherits it.
LANES_GENTLE=1 (set by the first script for the ones it starts) skips both: a test set waits once, not per test.
LANES_GENTLE_WAIT_S changes the longest wait (0 = never wait).

The test sets and the release wait until the game is CLOSED (F-824, 0.146.3): on 2027-01-01 the ten minutes were over
before the game was, and six tests at a time took the processor to its heat limit beside somebody in the headset. Idle
priority does not help there: it still uses everything the game leaves, and heat is counted over all of it. They look again
between two tests, for a game that starts on the way. After GIVE_UP_S they say no, and a release publishes nothing.
LANES_GENTLE_WAIT_S=0 runs them beside the game on purpose.

    gentle.py shell <bash's own number, $$>    step aside, for the bash script that calls it (exit 0 always)
    gentle.py shell $$ "<what>" --until-closed  the same, but wait until the game is closed (exit 3: it never was)
    gentle.py hold "<what>"                     on the way: wait while a game runs (exit 3: it never closed)
    gentle.py now                              what it would do at this moment
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

WAIT_MAX_S = 600
GIVE_UP_S = 24 * 3600                    # a game left open for a day: the work says no instead of waiting for ever
LOOK_EVERY_S = 10
BELOW_NORMAL, IDLE = 0x4000, 0x40        # Windows' priority classes; a child inherits either of these two
SET_AND_ASK = 0x0200 | 0x1000            # what is asked for when a program is opened: change it, look at it
NICE = {BELOW_NORMAL: 10, IDLE: 19}      # the same two steps elsewhere


def game():
    """the game running on this PC, "" when there is none (or it cannot be told)"""
    try:
        import letgo
        return letgo.game_running() or ""
    except Exception:  # noqa: BLE001 - never a reason not to start
        return ""


def lower(pid, step):
    """put a program at below-normal or idle priority; never raises one that is lower already. True when it is there"""
    if os.name != "nt":
        try:
            if os.getpriority(os.PRIO_PROCESS, pid) < NICE[step]:
                os.setpriority(os.PRIO_PROCESS, pid, NICE[step])
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(SET_AND_ASK, False, int(pid))
    if not h:
        return False
    h = ctypes.c_void_p(h)
    try:
        return k.GetPriorityClass(h) == IDLE or bool(k.SetPriorityClass(h, step))
    finally:
        k.CloseHandle(h)


def windows_pid(shell_pid):
    """Git Bash counts its programs its own way; the number Windows uses is in /proc/<n>/winpid"""
    if os.name != "nt":
        return int(shell_pid)
    import hidden
    r = hidden.run(["cat", "/proc/%d/winpid" % int(shell_pid)], capture_output=True, text=True, timeout=10,
                   env=dict(os.environ, MSYS2_ARG_CONV_EXCL="*"))
    return int(r.stdout.strip())


def wait_for_game(what, wait_s=None, look=game, every_s=LOOK_EVERY_S):
    """wait while a game runs, at most wait_s; the game still running at the end, or \"\" """
    if wait_s is None:
        try:
            wait_s = float(os.environ.get("LANES_GENTLE_WAIT_S", WAIT_MAX_S))
        except ValueError:
            wait_s = WAIT_MAX_S
    on = look()
    if not on or wait_s <= 0:
        return on
    print("gentle: %s is running, so %s waits for it to close, %.0f minutes at most (its speed is being measured)."
          % (on, what, max(1, wait_s / 60)), file=sys.stderr, flush=True)
    end = time.time() + wait_s
    while on and time.time() < end:
        time.sleep(min(every_s, max(0.01, end - time.time())))
        on = look()
    return on


def seconds(name, otherwise):
    """a number of seconds from the environment"""
    try:
        return float(os.environ.get(name, otherwise))
    except ValueError:
        return otherwise


def until_closed(what, look=game):
    """wait until no game runs; True when the work may go on, False when the game was still there after GIVE_UP_S"""
    if seconds("LANES_GENTLE_WAIT_S", 1) <= 0:
        return True
    on = look()
    if not on:
        return True
    print("gentle: %s is running, so %s waits until it is closed (heavy work beside a game overheats the processor). "
          "To run it beside the game on purpose: LANES_GENTLE_WAIT_S=0." % (on, what), file=sys.stderr, flush=True)
    end, every_s = time.time() + seconds("LANES_GENTLE_GIVE_UP_S", GIVE_UP_S), seconds("LANES_GENTLE_LOOK_S", LOOK_EVERY_S)
    while on and time.time() < end:
        time.sleep(every_s)
        on = look()
    print("gentle: %s" % ("%s still runs, %s does not go on." % (on, what) if on else "the game is closed, %s goes on." % what),
          file=sys.stderr, flush=True)
    return not on


def start(what="this work", pid=None):
    """step aside; everything started from here on does the same and does not wait again"""
    if os.environ.get("LANES_GENTLE"):
        return
    try:
        still = wait_for_game(what)
        lower(pid or os.getpid(), IDLE if still else BELOW_NORMAL)
    except Exception:  # noqa: BLE001 - stepping aside must never stop the work
        pass
    os.environ["LANES_GENTLE"] = "1"


def main(argv):
    closed = "--until-closed" in argv
    argv = [a for a in argv if a != "--until-closed"]
    if argv[:1] == ["hold"]:
        return 0 if until_closed(argv[1] if len(argv) > 1 else "this work") else 3
    if len(argv) >= 2 and argv[0] == "shell":
        if closed and not os.environ.get("LANES_GENTLE") and not until_closed(argv[2] if len(argv) > 2 else "this work"):
            return 3
        try:
            pid = windows_pid(argv[1])
        except Exception:  # noqa: BLE001
            return 0
        start(argv[2] if len(argv) > 2 else "this work", pid)
        return 0
    if argv[:1] == ["now"]:
        on = game()
        print("gentle: %s" % ("%s is running: heavy work would wait, then run at idle priority" % on if on
                              else "no game running: heavy work would start now, below normal priority"))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
