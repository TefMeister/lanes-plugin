"""gitsave.py - the one safe way a Lanes tool saves into a clone that several windows share (0.138.1, 2026-12-24).

Why (fix round, F-502 F-524 F-525 F-527 F-562): on 2026-12-23 four windows saved to the shared notes at once. Two took
the same fault number, a pull stopped half way, and the next tools committed on top of the half-done pull and said only
"committed but NOT pushed". Each tool had its own add / commit / pull / push, and the git queue (hooks/git-queue.py)
saw only git typed by a session, never git run inside a tool. Now:

  * hold(repo): the git queue, shared with the hook. One queue per GitHub repo, whatever the clone (six clones on one
    PC upload to the same notes, so they must take turns; two different repos need not). Unknown repo = everybody.
  * mend(repo): what a save cut off half way left behind. A finished pull whose folder stayed (HEAD on a branch, no
    autostash) is cleared; a lock file older than leftovers' limit is removed when no git runs on this PC; a real
    half-done pull is NOT touched: the caller is told and must not commit on top.
  * level(repo): fetch + rebase instead of `git pull`. `git pull` reads .git/FETCH_HEAD, which every other fetch in
    the same clone also writes: "Cannot rebase onto multiple branches" (proven 2026-12-24: 9 of 22 pulls failed beside
    other fetches, 0 of 16 this way). A clash is undone (rebase --abort), never left open.
  * save(repo, paths, message): hold, mend, commit only these paths, level, push (tried PUSH_TRIES times).
  * whole(repo, work): hold, mend, level FIRST, then work() reads, changes and calls save(), so a number given out
    (F-NNN) comes from the newest list. When another PC still got in between, our own step is taken back and work()
    runs once more on top of theirs (never when a file held somebody's unsaved edits before: then it stays, and says so).

    python gitsave.py save <repo> -m "<message>" -- <path> [<path> ...]    the same for a session's own save
    python gitsave.py run <repo> -- <command ...>                          a script of ours that saves by itself
    python gitsave.py mend <repo>                                          look, and clear what is safe to clear

<repo> is a folder, or a repo's name: the board (`board =` in lanes.conf) or a clone under `root =` / `builds =`.
"""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import git_leftovers as GL  # noqa: E402
import hidden  # noqa: E402

GIT_TIMEOUT_S = 90
PUSH_TRIES = 4
PUSH_WAIT_S = 1.5          # between tries: another PC pushed first
HOLD_MAX_S = 120           # a hold by a session's command: a denied or interrupted one never gives it back
TOOL_HOLD_MAX_S = 300      # a hold by a tool: its program still runs, or it is dropped at once
WAIT_S = 75
POLL_S = 0.25
MUTEX_STALE_S = 10         # the queue file is only ever open for a few milliseconds
JUDGE_AFTER_S = 30         # a pull's folder younger than this may be a pull that is running right now
UNREACHABLE = "GitHub could not be reached"
ANY = "*"                  # a hold on every repo: a command whose repo could not be told
INSIDE_ENV = "LANES_GIT_HOLD"   # repos the program that started us already holds, "\n" between them


def state_dir():
    return os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")


def queue_file():
    return os.path.join(state_dir(), "git-queue.json")


def git(repo, *args, timeout=GIT_TIMEOUT_S, index=None):
    """index: another staging list than the copy's own (a file's full path)"""
    try:
        return hidden.run(["git", "-C", repo] + list(args), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, env=dict(os.environ, GIT_INDEX_FILE=index) if index else None)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "git %s took over %d s" % (args[0], timeout))
    except OSError as e:
        return subprocess.CompletedProcess(args, 127, "", str(e))


# ----- whose queue -----
def url_key(url):
    """github.com/owner/name for any way of writing the address; a local path in one spelling"""
    u = (url or "").strip().replace("\\", "/")
    m = re.match(r"^(?:[a-z+]+://)?(?:[^@/]+@)?([\w.-]+\.[a-z]{2,})(?::\d+)?[:/](.+)$", u, re.I)
    if m:
        u = m.group(1) + "/" + m.group(2)
    return re.sub(r"\.git$", "", u.rstrip("/")).lower()


def config_url(repo):
    """origin's address, read from the config file: the hook asks this for every command, and starting git costs more"""
    gd = GL.git_dir(repo)
    if not gd:
        return ""
    common = gd
    try:
        with open(os.path.join(gd, "commondir"), encoding="utf-8") as f:       # a worktree: the config is the main one's
            common = os.path.normpath(os.path.join(gd, f.read().strip()))
    except OSError:
        pass
    url, inside = "", False
    try:
        with open(os.path.join(common, "config"), encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if s.startswith("["):
                    inside = s.replace(" ", "").lower() == '[remote"origin"]'
                elif inside and re.match(r"url\s*=", s):
                    url = s.split("=", 1)[1].strip()
    except OSError:
        pass
    return url or common


def top_of(folder):
    """the clone a folder is in, or ''"""
    p = os.path.abspath(folder)
    while True:
        if os.path.exists(os.path.join(p, ".git")):
            return p
        up = os.path.dirname(p)
        if up == p:
            return ""
        p = up


def place(repo):
    """0.145.1 (F-755): the folder of a repo given by its name, as the other tools take it: the board, a clone under the
    clone folder, the builds store. A path stays what it is; "" when nothing on this PC has that name."""
    folder = os.path.expanduser(repo)
    bare = bool(re.fullmatch(r"[\w.-]+", repo)) and repo not in (".", "..")
    if not bare:
        return folder if os.path.isdir(folder) else ""
    # F-810 (0.146.1): a bare name is looked up by NAME first. Until then a folder of that name under wherever the
    # command was typed won: `save claude-memory` from the clone folder and `save TefMeister` from the home folder each
    # found an old second copy there and said "nothing changed" while the real one had changes.
    import doorman
    conf = doorman.conf()
    if repo in ("board", "builds") and conf.get(repo) and top_of(doorman.expand(conf[repo])):
        return doorman.expand(conf[repo])            # what every Lanes text calls them, whatever the folder's name
    named = [doorman.expand(conf[k]) for k in ("board", "builds") if conf.get(k)]
    named += [os.path.join(doorman.expand(conf.get("root") or "~/github-backups"), repo)]
    by_name = next((p for p in named if os.path.basename(p.rstrip("/\\")).lower() == repo.lower() and top_of(p)
                    and os.path.isdir(p)), "")
    if by_name:
        if os.path.isdir(folder) and top_of(folder) and not os.path.samefile(top_of(folder), top_of(by_name)):
            print("gitsave: '%s' is taken as the copy Lanes works in (%s), not the other copy of that name in this folder"
                  % (repo, tilde(by_name)))
        return by_name
    return folder if os.path.isdir(folder) else ""


def key_of(folder):
    top = top_of(folder) if folder and os.path.isdir(folder) else ""
    return url_key(config_url(top)) if top else ANY


# ----- the queue -----
@contextlib.contextmanager
def _mutex():
    """the few milliseconds in which the queue file is read and written. Windows answers PermissionError while another
    program is just deleting the file: that means "taken", not "broken" (the same trap as F-565)."""
    path = queue_file() + ".lock"
    os.makedirs(state_dir(), exist_ok=True)
    end = time.time() + MUTEX_STALE_S
    fd = None
    while fd is None:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            try:
                if time.time() - os.path.getmtime(path) > MUTEX_STALE_S:
                    os.remove(path)
                    continue
            except OSError:
                pass
            if time.time() > end:
                break                    # never stop work for a queue that cannot be read
            time.sleep(0.01)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)
            for _ in range(50):
                try:
                    os.remove(path)
                    break
                except FileNotFoundError:
                    break
                except OSError:
                    time.sleep(0.01)


def pid_alive(pid):
    try:
        import clash
        return clash.pid_alive(int(pid))
    except Exception:  # noqa: BLE001
        return True


def _read():
    try:
        with open(queue_file(), encoding="utf-8") as f:
            d = json.load(f)
        holds = d.get("holds", [])
        return [h for h in holds if isinstance(h, dict)]
    except Exception:  # noqa: BLE001 - none yet, or the old one-hold file: nobody holds it
        return []


def _write(holds):
    if not holds:
        for _ in range(50):
            try:
                os.remove(queue_file())
                return
            except FileNotFoundError:
                return
            except OSError:
                time.sleep(0.01)
    tmp = "%s.%d.tmp" % (queue_file(), os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"holds": holds}, f)
    for _ in range(50):
        try:
            os.replace(tmp, queue_file())
            return
        except PermissionError:
            time.sleep(0.01)


def _live(h, now):
    age = now - h.get("since", 0)
    if h.get("pid"):
        return age < TOOL_HOLD_MAX_S and pid_alive(h["pid"])
    return age < HOLD_MAX_S


def _meet(a, b):
    return ANY in a or ANY in b or bool(set(a) & set(b))


def try_take(keys, session="", pid=0, command=""):
    """all of these repos, or none. A session's command passes its session, a tool its pid as well. True when held."""
    now = time.time()
    with _mutex():
        holds = [h for h in _read() if _live(h, now)]
        for h in holds:
            if not _meet(h.get("keys", [ANY]), keys):
                continue
            mine = session and h.get("session") == session
            if mine and not h.get("pid"):
                if pid:
                    return "inside"      # the command this tool was started by holds it already
                continue                 # the same session's next command: its old hold is replaced below
            return ""
        if not pid:
            holds = [h for h in holds if h.get("pid") or h.get("session") != session]
        holds.append({"session": session, "pid": pid, "keys": sorted(keys), "since": now, "command": command[:120]})
        _write(holds)
        return "held"


def give_back(session="", pid=0):
    with _mutex():
        holds = _read()
        left = [h for h in holds if not (h.get("pid") == pid if pid else
                                         (not h.get("pid") and h.get("session") == session))]
        if len(left) != len(holds):
            _write(left)


def held_since(session):
    """when this session's own command took the queue, or 0"""
    return max([h.get("since", 0) for h in _read() if not h.get("pid") and h.get("session") == session] or [0])


def queue_on():
    try:
        import features
        return features.is_on("git_queue")
    except Exception:  # noqa: BLE001
        return True


@contextlib.contextmanager
def hold(repo, wait_s=WAIT_S):
    """this tool's turn on repo's GitHub copy. After wait_s it goes ahead anyway: a slow queue never stops work.
    Always on: the switch `git_queue` is about the commands a session types (hooks/git-queue.py), and two of our own
    tools in one clone at once is never right."""
    k = key_of(repo)
    inside = [x for x in os.environ.get(INSIDE_ENV, "").split("\n") if x]
    if k in inside or ANY in inside:
        yield
        return
    session, pid = os.environ.get("CLAUDE_CODE_SESSION_ID", ""), os.getpid()
    end, got = time.time() + wait_s, ""
    while not got:
        got = try_take([k], session, pid, os.path.basename(sys.argv[0] or "tool"))
        if got or time.time() > end:
            break
        time.sleep(POLL_S)
    before = os.environ.get(INSIDE_ENV)
    os.environ[INSIDE_ENV] = "\n".join(inside + [k])
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(INSIDE_ENV, None)
        else:
            os.environ[INSIDE_ENV] = before
        if got == "held":
            give_back(pid=pid)


# ----- a clone somebody was cut off in -----
GIT_PROGRAMS = "Get-Process git -ErrorAction SilentlyContinue"


def git_since(t, programs=GIT_PROGRAMS):
    """True when a git that started before time t still runs on this PC (it may own what was made at t), or it cannot
    be told. A git started later cannot: on a busy PC some git always runs, and the lock would never go.
    F-823 (0.146.2): a git that ENDED between being listed and being asked its start time was written as 0, "started
    long ago", so on a PC where other windows were saving an old lock was sometimes kept. One that is gone owns
    nothing and is left out; 0 is only for a git that still runs and will not say when it started."""
    if os.name != "nt":
        return hidden.run(["pgrep", "-x", "git"], capture_output=True).returncode == 0
    ps = ("@(" + programs + " | ForEach-Object { $p = $_; try { "
          "([DateTimeOffset]$p.StartTime).ToUnixTimeSeconds() } catch { "
          "if (Get-Process -Id $p.Id -ErrorAction SilentlyContinue) { 0 } } }) -join ' '; 'ok'")
    try:
        r = hidden.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                       errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError):
        return True
    words = (r.stdout or "").split()
    return "ok" not in words or any(int(w) <= t + 1 for w in words if w.isdigit())


def old_locks(gd):
    """git's lock files in this clone that are older than any git command takes"""
    found, places = [], [gd]
    common = os.path.join(gd, "commondir")
    if os.path.isfile(common):
        with open(common, encoding="utf-8") as f:
            places.append(os.path.normpath(os.path.join(gd, f.read().strip())))
    for place in places:
        paths = [os.path.join(place, n) for n in os.listdir(place) if n.endswith(".lock")]
        for d, _, names in os.walk(os.path.join(place, "refs")):
            paths += [os.path.join(d, n) for n in names if n.endswith(".lock")]
        for p in paths:
            try:
                t = os.path.getmtime(p)
            except OSError:
                continue
            if time.time() - t >= GL.LOCK_MIN_AGE_S:
                found.append((p, t))
    return found


def rebase_open(repo):
    gd = GL.git_dir(repo)
    for name in ("rebase-merge", "rebase-apply"):
        if gd and os.path.isdir(os.path.join(gd, name)):
            return os.path.join(gd, name)
    return ""


def newest(folder):
    try:
        return max([os.path.getmtime(folder)] + [os.path.getmtime(os.path.join(folder, n)) for n in os.listdir(folder)])
    except OSError:
        return 0.0


def mend(repo):
    """(fit to commit in, [what was cleared or is wrong]). Call it while holding the queue: a rebase another window
    is in the middle of must not be judged here."""
    said, gd = [], GL.git_dir(repo)
    if not gd:
        return False, ["not a git clone"]
    locks = old_locks(gd)
    if locks and not git_since(max(t for _, t in locks)):
        gone = 0
        for p, _ in locks:
            try:
                os.remove(p)
                gone += 1
            except OSError:
                pass
        if gone:
            said.append("cleared %d lock file(s) a cut-off save had left behind" % gone)
    end = time.time() + JUDGE_AFTER_S
    while rebase_open(repo) and time.time() < end and time.time() - newest(rebase_open(repo)) < JUDGE_AFTER_S:
        time.sleep(1)                               # perhaps a pull that is running this very moment: let it end
    left = rebase_open(repo)
    if left:
        on_branch = git(repo, "symbolic-ref", "-q", "HEAD").returncode == 0
        # git's own order at the end of a pull: put HEAD back on the branch, put stashed edits back, remove the folder.
        # On a branch with no stash waiting, all that is missing is the last step (seen 2026-12-23 12:53).
        if on_branch and not os.path.exists(os.path.join(left, "autostash")):
            if git(repo, "rebase", "--quit").returncode == 0 and not rebase_open(repo):
                said.append("cleared the folder of a pull that had finished")
        if rebase_open(repo):
            said.append("a pull stopped half way in this copy: `git -C <copy> status` shows it; `rebase --continue` or "
                        "`rebase --abort` ends it")
            return False, said
    if os.path.isfile(os.path.join(gd, "MERGE_HEAD")):
        return False, said + ["a merge stopped half way in this copy: finish it or `git merge --abort`"]
    wrong = back_on_branch(repo)
    if wrong.startswith("put back"):
        said.append(wrong)
    elif wrong:
        return False, said + [wrong]
    return True, said


def back_on_branch(repo):
    """0.145.1 (F-785): an aborted pull left the board on no branch; four saves were committed there, called saved, and
    never reached GitHub. "" = on a branch; "put back on ..." = the steps made there follow the branch, so it takes them
    (no file changes); else what is wrong."""
    if git(repo, "symbolic-ref", "-q", "HEAD").returncode == 0 or git(repo, "rev-parse", "-q", "--verify", "HEAD").returncode:
        return ""
    r = git(repo, "for-each-ref", "--format=%(refname:short) %(upstream:short)", "refs/heads")
    follows = [l.split()[0] for l in r.stdout.splitlines() if len(l.split()) > 1]
    for name in sorted(follows, key=lambda n: n not in ("main", "master")):
        if git(repo, "merge-base", "--is-ancestor", name, "HEAD").returncode == 0 and \
                git(repo, "branch", "-f", name, "HEAD").returncode == 0 and \
                git(repo, "symbolic-ref", "HEAD", "refs/heads/" + name).returncode == 0:
            return "put back on its branch (%s): an aborted pull had left this copy on none" % name
    return "this copy stands on no branch, so nothing saved here would reach GitHub: `git -C <copy> switch main` first"


# ----- saving -----
def upstream(repo):
    r = git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    return r.stdout.strip() if r.returncode == 0 else ""


def level(repo, timeout=GIT_TIMEOUT_S):
    """bring the clone up to GitHub: "" when it is, else what stopped it ("clash" = the same lines changed there)"""
    up = upstream(repo)
    if not up:
        return ""                                  # follows nothing on GitHub: nothing to level with
    r = git(repo, "fetch", "-q", "--no-write-fetch-head", up.split("/", 1)[0], timeout=timeout)
    if r.returncode != 0:
        return UNREACHABLE
    if git(repo, "merge-base", "--is-ancestor", "@{u}", "HEAD").returncode == 0:
        return ""                                  # nothing new there: no rebase, no stash, no touched files
    r = git(repo, "rebase", "-q", "--autostash", "@{u}")
    if r.returncode == 0:
        return ""
    if rebase_open(repo):
        git(repo, "rebase", "--abort")
        return "clash"
    return "the copy could not be brought level: %s" % (r.stderr.strip().splitlines() or ["?"])[-1][:160]


def may_run_bit(repo, rel):
    """does the staging list say of one of these files that it may be run (or no longer), unlike the newest step?"""
    for line in git(repo, "diff", "--cached", "--raw", "--no-renames", "--", *rel).stdout.splitlines():
        old, new = line.lstrip(":").split()[:2]
        if new != "000000" and (old == "100755") != (new == "100755"):
            return True
    return False


def commit_as_staged(repo, rel, message):
    """0.141.1 (F-593): Windows keeps no may-run bit on the file itself, so `git commit -- <paths>`, which reads the files again,
    lost the one set with `git update-index --chmod=+x` and left it behind as a staged change (release.sh then stopped).
    Commits what the staging list says of these paths, and nothing else that stands in it: from a copy of the list."""
    where = git(repo, "rev-parse", "--path-format=absolute", "--git-path", "index").stdout.strip()
    fd, copy = tempfile.mkstemp(prefix="lanes-index-", dir=os.path.dirname(where))
    os.close(fd)
    try:
        shutil.copyfile(where, copy)
        staged = git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z").stdout.split("\0")
        ours = set(git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z", "--", *rel).stdout.split("\0"))
        others = [p for p in staged if p and p not in ours]
        for n in range(0, len(others), 100):
            r = git(repo, "--literal-pathspecs", "reset", "-q", "--", *others[n:n + 100], index=copy)
            if r.returncode != 0:
                return r
        return git(repo, "commit", "-q", "-m", message, index=copy)
    finally:
        for left in (copy, copy + ".lock"):
            if os.path.exists(left):
                os.remove(left)


def tilde(path):
    home = os.path.expanduser("~")
    p = os.path.abspath(path)
    return ("~" + p[len(home):]).replace("\\", "/") if os.path.normcase(p).startswith(os.path.normcase(home)) else p.replace("\\", "/")


NOISE_RE = re.compile(r"^(?:warning: |hint: )|LF will be replaced by CRLF|CRLF will be replaced by LF", re.I)


def reason(proc, what):
    """F-809 (0.146.1): why git refused, in its own most telling line. The last line was taken, and after a save of 20
    new files that was git's line-ending warning, so the real reason was never shown. A `fatal:` or `error:` line
    first, else the last line that is no warning; with warnings only, that is said, with git's exit code."""
    lines = [l.strip() for l in (proc.stderr + "\n" + proc.stdout).splitlines() if l.strip()]
    telling = [l for l in lines if re.match(r"(?:fatal|error): ", l)] or [l for l in lines if not NOISE_RE.search(l)]
    if telling:
        return telling[-1][:200]
    return "%s and gave no reason (exit code %s%s): run it again, or `git commit` by hand in that copy to see" % (
        what, proc.returncode, ", only %d line-ending warning(s)" % len(lines) if lines else "")


def commit(repo, paths, message):
    """"done", "same" (nothing to save) or what git said"""
    rel = [os.path.relpath(p, repo).replace("\\", "/") if os.path.isabs(p) else p for p in paths]
    a = git(repo, "add", "-A", "--", *rel)
    if a.returncode != 0:
        return reason(a, "git add failed")
    if git(repo, "diff", "--cached", "--quiet", "--", *rel).returncode == 0:
        return "same"
    c = commit_as_staged(repo, rel, message) if may_run_bit(repo, rel) else git(repo, "commit", "-q", "-m", message, "--", *rel)
    return "done" if c.returncode == 0 else reason(c, "git commit failed")


def send(repo):
    """level and push: "" when GitHub has it, else why not"""
    if not upstream(repo):
        return ""
    why = ""
    for n in range(PUSH_TRIES):
        why = level(repo)
        if why == "clash":
            return why
        if not why:
            p = git(repo, "push", "-q")
            if p.returncode == 0:
                return ""
            why = (p.stderr.strip().splitlines() or ["the push was refused"])[-1][:160]
        if why == UNREACHABLE and n:
            return why                             # looked twice: no network is not a race, waiting does not help
        time.sleep(PUSH_WAIT_S * (n + 1) if n + 1 < PUSH_TRIES else 0)
    return why


class Again(Exception):
    """raised inside whole(): our step was taken back, make it again on the newer copy"""


class NotFit(Exception):
    """whole(): this copy must not be committed in; the text says why"""


_turn = {}        # inside whole(): {"dirty": files with unsaved edits before work() began, "redo": may it run again}


def dirty_files(repo):
    r = git(repo, "-c", "core.quotepath=false", "status", "--porcelain", "-uall")
    return {line[3:].strip('"') for line in r.stdout.splitlines()}


def take_back(repo, paths):
    """undo our own newest step, files too: True when it could be done without touching anybody else's edits"""
    rel = [os.path.relpath(p, repo).replace("\\", "/") if os.path.isabs(p) else p for p in paths]
    if _turn.get("dirty") is None or any(r in _turn["dirty"] for r in rel):
        return False
    git(repo, "reset", "-q", "--soft", "HEAD~1")
    git(repo, "reset", "-q", "--", *rel)
    for r in rel:
        if git(repo, "cat-file", "-e", "HEAD:" + r).returncode == 0:
            git(repo, "checkout", "-q", "HEAD", "--", r)
        elif os.path.isfile(os.path.join(repo, r)):
            os.remove(os.path.join(repo, r))
    return True


def save(repo, paths, message, push=True):
    """(state, why): "pushed", "committed" (push=False), "same", "kept" (committed, not on GitHub: why) or "refused"
    (nothing committed: why)"""
    with hold(repo):
        fit, said = mend(repo)
        if not fit:
            return "refused", said[-1]
        how = commit(repo, paths, message)
        if how == "same" and not (push and upstream(repo) and git(repo, "rev-list", "--count", "@{u}..HEAD").stdout.strip()
                                  not in ("", "0")):      # 0.145.2: saves an earlier --no-push left here go up with this one
            return "same", ""
        if how not in ("done", "same"):
            return "refused", how
        if not push or not upstream(repo):             # F-785: "pushed" is said only when GitHub has it
            return "committed", ""
        why = send(repo)
        if why == "clash":
            if _turn.get("redo") and take_back(repo, paths):
                raise Again()
            why = "somebody changed the same lines on GitHub: git -C <copy> pull --rebase, and keep both"
        return ("kept", why) if why else ("pushed", "")


def whole(repo, work, push=True):
    """work() from reading to saving in one turn, on GitHub's newest. Returns what work() returns."""
    with hold(repo):
        for attempt in range(2):
            fit, said = mend(repo)
            if not fit:
                raise NotFit(said[-1])
            if push:
                level(repo)                        # no network: carry on with what this PC has
            _turn.update(dirty=dirty_files(repo), redo=attempt == 0)
            try:
                return work()
            except Again:
                continue
            finally:
                _turn.clear()


def main(argv):
    try:
        import lanes_common
        lanes_common.utf8_console()
    except ImportError:
        pass
    if len(argv) >= 2 and argv[0] in ("mend", "run", "save"):
        at = place(argv[1])
        if not at or not top_of(at):
            print("gitsave: no copy of %s on this PC (give its folder, or its name under the clone folder)" % argv[1])
            return 1
        argv = [argv[0], at] + argv[2:]
    if len(argv) >= 2 and argv[0] == "mend":
        with hold(argv[1]):
            fit, said = mend(argv[1])
        print("gitsave: %s%s" % ("fit to save in" if fit else "NOT fit to save in", ": " + "; ".join(said) if said else ""))
        return 0 if fit else 1
    if len(argv) >= 4 and argv[0] == "run" and argv[2] == "--":
        with hold(argv[1]):
            return hidden.run(argv[3:]).returncode
    if len(argv) >= 6 and argv[0] == "save" and argv[2] == "-m" and argv[4] == "--":
        state, why = save(argv[1], argv[5:], argv[3])
        print({"pushed": "gitsave: saved and pushed", "committed": "gitsave: committed (this copy follows nothing on GitHub)", "same": "gitsave: nothing changed, nothing to save",
               "kept": "gitsave: committed on this PC, NOT on GitHub yet (%s)" % why,
               "refused": "gitsave: NOT saved (%s)" % why}.get(state, state))
        return 0 if state in ("pushed", "same", "committed") else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
