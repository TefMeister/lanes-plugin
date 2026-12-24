"""git_leftovers.py - what a save cut off half-way leaves inside a clone, in plain words.

Two-PC test 4 (2026-11-01, "close a window mid-save"): the save light already called such a clone NOT SAVED, but only
as "1 change not committed", which hides the two leftovers that trip the next session up:
  * git's lock file (.git/index.lock): every later commit fails with "Unable to create index.lock: File exists";
  * a pull stopped half-way (an open rebase or merge): a session that just commits there commits into the middle of it.
Used by handover.py's per-clone state; reads files only, never runs git, never changes anything.
"""
import os
import time

LOCK_MIN_AGE_S = 120   # a lock younger than this may belong to a git that is running right now (another session)


def git_dir(repo):
    """The clone's git folder: .git, or the folder a worktree's .git file points at. None if there is none."""
    dot = os.path.join(repo, ".git")
    if os.path.isdir(dot):
        return dot
    try:
        with open(dot, encoding="utf-8") as f:
            line = f.readline().strip()
    except OSError:
        return None
    if not line.startswith("gitdir:"):
        return None
    path = line[len("gitdir:"):].strip()
    return path if os.path.isabs(path) else os.path.normpath(os.path.join(repo, path))


def common_dir(gd):
    """the folder the refs live in: the git folder itself, or the main clone's for a worktree"""
    try:
        with open(os.path.join(gd, "commondir"), encoding="utf-8") as f:
            return os.path.normpath(os.path.join(gd, f.read().strip()))
    except OSError:
        return gd


def local_branches(repo):
    """the names of this clone's branches, read from its files (0.138.1, F-553: the close-out box started git 487 times
    for this alone); None when they are kept in a way this cannot read"""
    gd = git_dir(repo)
    if not gd:
        return None
    common, found = common_dir(gd), set()
    if os.path.isdir(os.path.join(common, "reftable")):
        return None
    top = os.path.join(common, "refs", "heads")
    for d, _, names in os.walk(top):
        for n in names:
            if not n.endswith(".lock"):
                found.add(os.path.relpath(os.path.join(d, n), top).replace(os.sep, "/"))
    try:
        with open(os.path.join(common, "packed-refs"), encoding="utf-8", errors="replace") as f:
            for line in f:
                ref = line.strip().partition(" ")[2]
                if ref.startswith("refs/heads/"):
                    found.add(ref[len("refs/heads/"):])
    except FileNotFoundError:
        pass
    except OSError:
        return None
    return sorted(found)


def stash_count(repo):
    """how many stashes this clone keeps (its stash log, one line each)"""
    gd = git_dir(repo)
    try:
        with open(os.path.join(common_dir(gd), "logs", "refs", "stash"), "rb") as f:
            return sum(1 for line in f if line.strip())
    except (OSError, TypeError):
        return 0


def head_log(repo, since):
    """what moved this clone's HEAD since `since` (unix time), newest first: [(new commit, unix time, what)]"""
    gd = git_dir(repo)
    try:
        path = os.path.join(gd, "logs", "HEAD")
        if os.path.getmtime(path) < since:
            return []                               # nothing moved here since: most copies, most of the time
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except (OSError, TypeError):
        return []
    out = []
    for line in reversed(lines):
        who, _, what = line.partition("\t")
        words = who.split()
        if len(words) < 4 or not words[-2].isdigit():
            continue
        if int(words[-2]) < since:
            break
        out.append((words[1], int(words[-2]), what))
    return out


def leftovers(repo, now=None):
    """One plain line naming what a cut-off save left behind, or ''."""
    gd = git_dir(repo)
    if not gd:
        return ""
    found = []
    lock = os.path.join(gd, "index.lock")
    try:
        if (now or time.time()) - os.path.getmtime(lock) >= LOCK_MIN_AGE_S:
            found.append("git's lock file was left behind by a cut-off save (delete .git/index.lock once no git "
                         "is running there)")
    except OSError:
        pass
    if os.path.isdir(os.path.join(gd, "rebase-merge")) or os.path.isdir(os.path.join(gd, "rebase-apply")):
        found.append("a pull was cut off half-way (finish it with git rebase --continue, or undo it with "
                     "git rebase --abort, before anything else)")
    elif os.path.isfile(os.path.join(gd, "MERGE_HEAD")):
        found.append("a merge was cut off half-way (finish it, or undo it with git merge --abort, before anything "
                     "else)")
    return "; ".join(found)
