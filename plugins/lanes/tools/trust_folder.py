#!/usr/bin/env python3
"""trust_folder.py - mark ONE folder as trusted in Claude Code's own settings file, without losing what Claude Code writes
there at the same moment (0.141.2, F-619; a LIBRARY, used by doorman.py for the Keeper's folder)

~/.claude.json is Claude Code's: every open window writes it. Lanes read it, changed one entry and put the whole file back,
so a change a window made in between was lost. Now: Claude Code's own lock is taken first (the folder `<file>.lock`; one
older than LOCK_OLD_S is a leftover), and right before the swap the file is read again: if it changed, start over.
"""
import json
import os
import time

TRIES = 8
WAIT_S = 0.25
LOCK_OLD_S = 10


def _lock(path):
    lock = path + ".lock"
    for _ in range(TRIES):
        try:
            os.mkdir(lock)
            return lock
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > LOCK_OLD_S:
                    os.rmdir(lock)
                    continue
            except OSError:
                pass
            time.sleep(WAIT_S)
        except OSError:
            return None
    return None


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def trust(settings, folder, before_swap=None):
    """True when the folder is marked now. False: nothing was written (no file yet, or somebody kept writing); then Claude
    Code asks its question once. before_swap is for the test: called between the reading and the writing."""
    key = os.path.abspath(folder).replace("\\", "/")
    if not os.path.isfile(settings):
        return False
    lock = _lock(settings)
    if lock is None:
        return False
    tmp = "%s.lanes-tmp-%d" % (settings, os.getpid())
    try:
        for _ in range(TRIES):
            was = _read(settings)
            data = json.loads(was.decode("utf-8"))
            projects = data.setdefault("projects", {})
            if projects.get(key, {}).get("hasTrustDialogAccepted"):
                return True
            projects.setdefault(key, {})["hasTrustDialogAccepted"] = True
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            if before_swap:
                before_swap()
            if _read(settings) == was:
                os.replace(tmp, settings)
                return True
            time.sleep(WAIT_S)
    except (OSError, ValueError, AttributeError):       # being written, or not what we know: leave it alone
        pass
    finally:
        for drop, p in ((os.remove, tmp), (os.rmdir, lock)):
            try:
                drop(p)
            except OSError:
                pass
    return False
