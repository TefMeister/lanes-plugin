#!/usr/bin/env python3
"""quiet_carry.py - carries an ordinary install (one that may ask for a Yes click) to its end, whatever happens to the
session that asked for it (0.141.3, F-656). Used by quiet_install.py; not a command of its own.

Why: on 2026-12-25 an update waited nine minutes for the click. The session's own ten-minute limit then ended
quiet_install.py, and everything it had started with it, in the second Windows was taking the old version off. Windows
put it back, but an install must never depend on how long somebody else is willing to wait.

  * quiet_install.py writes an order and starts this file through a helper that ends at once. So the carrier belongs to
    nobody: ending the session's command, with everything under it, does not reach it.
  * it checks every program against our list again (an order file is only a file), installs them one after the other,
    and writes the answers down. quiet_install.py waits for those answers and prints them.
  * was quiet_install.py ended meanwhile, the next one says what became of it (`leftovers`).
  * an install still open after the limit is most likely sitting at a Yes click nobody is there to give: it is stopped.
    Never while Windows is putting files in place (`at_work`): then it gets more time, and in the end it is left alone.

    quiet_carry.py start <folder>  |  quiet_carry.py carry <folder>
Tests: LANES_QUIET_WINGET (a pretend winget), LANES_QUIET_FAKE_AT_WORK (a file: while it exists, Windows "is at work").
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)
import quiet_install as Q  # noqa: E402

LOOK_S = 0.5                 # how often the answers and the limit are looked at
MORE = 3                     # times the limit an install gets on top while Windows is at work on it
START_S = 30                 # the carrier has to have written its first line by then
OPEN_ELSEWHERE_S = 10        # a note another program has open (the other side, a virus scanner): tried again for this long
AGAIN_S = 0.05
BREAKAWAY = 0x01000000       # out of the job of whoever started us, where that is allowed
SYNCHRONIZE, WAIT_TIMEOUT, ACCESS_DENIED = 0x00100000, 0x102, 5


def base():
    return os.path.join(Q.STATE_DIR, "quiet-direct")


def when_free(do):
    """Windows refuses to replace a file somebody is reading, and to open one a scanner has for itself, for a moment. Until
    0.143.4 the carrier fell over that (an install that ran was called cut off) and an answer could be taken for empty."""
    end = time.monotonic() + OPEN_ELSEWHERE_S
    while True:
        try:
            return do()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(AGAIN_S)


def write(path, data):
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(data, f)
    when_free(lambda: os.replace(path + ".new", path))


def read(path):
    def look():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    try:
        return when_free(look)
    except (OSError, ValueError):
        return None


def born(pid):
    """when this program started (Windows' own number), None when it does not run: a number alone is given out again"""
    import ctypes
    import ctypes.wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = w.HANDLE
    h = k.OpenProcess(0x1000 | SYNCHRONIZE, False, int(pid))      # may ask for its times, may wait for its end
    if not h:
        return None
    try:
        if k.WaitForSingleObject(w.HANDLE(h), 0) != WAIT_TIMEOUT:
            return None
        t = [w.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(w.HANDLE(h), *[ctypes.byref(x) for x in t]):
            return None
        return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
    finally:
        k.CloseHandle(w.HANDLE(h))


def at_work():
    """is Windows putting an install's files in place right now? (its installer holds this lock while it does)"""
    fk = os.environ.get("LANES_QUIET_FAKE_AT_WORK")
    if fk:
        return os.path.exists(fk)
    import ctypes
    import ctypes.wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.restype = w.HANDLE
    h = k.OpenMutexW(SYNCHRONIZE, False, "Global\\_MSIExecute")
    if not h:
        return ctypes.get_last_error() == ACCESS_DENIED
    try:
        if k.WaitForSingleObject(w.HANDLE(h), 0) == WAIT_TIMEOUT:
            return True
        k.ReleaseMutex(w.HANDLE(h))
        return False
    finally:
        k.CloseHandle(w.HANDLE(h))


# ---- the carrier's side ---------------------------------------------------------------------------------------
def install(it, limit_min, log):
    winget = os.environ.get("LANES_QUIET_WINGET") or "winget"
    cmd = [winget, it["action"], "--id", it["package"], "--exact", "--source", "winget", "--silent",
           "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]
    if it.get("version"):
        cmd += ["--version", it["version"]]
    if it.get("force"):
        cmd.append("--force")
    with open(log, "wb") as f:
        try:
            p = hidden.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             creationflags=Q.NO_WINDOW, shell=winget.lower().endswith((".cmd", ".bat")))
        except OSError as e:
            return dict(it, status="error", tail=str(e))
        limit = time.monotonic() + limit_min * Q.MIN_S
        last = limit + MORE * limit_min * Q.MIN_S
        while True:
            try:
                p.wait(LOOK_S)
                break
            except subprocess.TimeoutExpired:
                now = time.monotonic()
                if now < limit or (at_work() and now < last):
                    continue
                if at_work():
                    return dict(it, status="timeout", tail="Windows is still at work on it after %g minutes; left alone, "
                                                           "it goes on by itself" % (limit_min * (1 + MORE)))
                hidden.end_tree(p)
                return dict(it, status="timeout", tail="still running after %g minutes, most likely waiting for a "
                                                       "Yes click nobody was there to give" % limit_min)
    with open(log, encoding="utf-8", errors="replace") as f:
        lines = [x.strip() for x in f.read().splitlines() if re.search(r"[A-Za-z0-9]{3}", x)]
    return dict(it, status="ran", exit=p.returncode, tail=" | ".join(lines[-4:]))


def carry(folder):
    order = read(os.path.join(folder, "order.json")) or {}
    out = []
    for it in order.get("items") or []:
        write(os.path.join(folder, "now.json"), {"pid": os.getpid(), "born": born(os.getpid()), "package": it["package"]})
        why = Q.listed(it)                  # an order is only a file: our list, or the person's yes, decides here too
        out.append(dict(it, status="error", tail=why) if why else
                   install(it, order.get("limit") or Q.DIRECT_LIMIT_MIN, os.path.join(folder, "winget.log")))
    write(os.path.join(folder, "done.json"), out)
    return 0


def start(folder):
    """start the carrier and end: whoever ends the asking program and all below it does not find the carrier there"""
    argv = [hidden.python_exe(), os.path.abspath(__file__), "carry", folder]
    try:
        hidden.background(argv, creationflags=BREAKAWAY)
    except OSError:
        hidden.background(argv)
    return 0


# ---- the asking side ------------------------------------------------------------------------------------------
def alive(folder):
    n = read(os.path.join(folder, "now.json"))
    return bool(n) and n.get("born") is not None and born(n["pid"]) == n["born"]


def hand_over(items, limit_min):
    """the answers of an ordinary install, carried out by a program of its own"""
    if not items:
        return []
    folder = os.path.join(base(), uuid.uuid4().hex)
    os.makedirs(folder)
    write(os.path.join(folder, "order.json"), {"items": items, "limit": limit_min})
    hidden.run([hidden.python_exe(), os.path.abspath(__file__), "start", folder], stdin=subprocess.DEVNULL,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    begun, done = time.monotonic(), os.path.join(folder, "done.json")
    while not os.path.exists(done):
        time.sleep(LOOK_S)
        if not alive(folder) and time.monotonic() - begun > START_S and not os.path.exists(done):
            shutil.rmtree(folder, ignore_errors=True)
            return [dict(it, status="error", tail="the install was cut off; look with `winget list`") for it in items]
    out = read(done)
    if out is None:                     # the folder stays: the next run says what became of them (`leftovers`)
        return [dict(it, status="error", tail="its answer could not be read; look with `winget list`") for it in items]
    shutil.rmtree(folder, ignore_errors=True)
    return out


def leftovers():
    """(lines to say, names still being installed) about orders whose asker was ended before the answer came"""
    said, busy = [], []
    for name in sorted(os.listdir(base())) if os.path.isdir(base()) else []:
        folder = os.path.join(base(), name)
        order, done = read(os.path.join(folder, "order.json")), read(os.path.join(folder, "done.json"))
        names = ", ".join(i.get("package", "?") for i in (order or {}).get("items") or [])
        if done is not None:
            said += ["QUIET INSTALLS: from an earlier run that was cut off: %s %s: %s" % (
                i.get("action"), i.get("package"), Q.verdict(i)[1]) for i in done]
        elif alive(folder):
            busy.append(read(os.path.join(folder, "now.json"))["package"])
            continue
        elif order and time.time() - os.path.getmtime(folder) < START_S:
            busy.append(names)
            continue
        elif names:
            said.append("QUIET INSTALLS: an earlier install was cut off (%s); look with `winget list`" % names)
        shutil.rmtree(folder, ignore_errors=True)
    return said, busy


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in ("start", "carry"):
        sys.exit({"start": start, "carry": carry}[sys.argv[1]](sys.argv[2]))
    print(__doc__)
    sys.exit(2)
