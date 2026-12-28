#!/usr/bin/env python3
"""quiet_install.py - install and update PC programs with no Windows "Yes" click, so a full scan never hangs on one
(0.110.0, 2026-11-11, feature `quiet_installs`). Windows only.

The maintainer, 2026-11-11: "is there any way to bypass the uac prompts, because many times i cannot actually be
present to click yes on them myself and that just leaves things hanging while fullscan is running", then: "building
a one time windows task with admin rights that Lanes uses for installs, that sounds like a solution".

    python quiet_install.py setup              ONE Yes click, once per PC: makes the protected folder and the task
    python quiet_install.py status             is it set up, and is its runner the one this Lanes ships (exit 0 = ready)
    python quiet_install.py probe              start the task with an empty order: proves it runs with admin rights
    python quiet_install.py run winget:<Id>[@<version>] ... [--upgrade] [--force] [--wait <minutes>]
                                               install (or --upgrade) each program; one line each; exit 1 if any failed
                                               ALWAYS start `run` in the background: a program may wait up to
                                               DIRECT_LIMIT_MIN minutes for a Yes click, longer than a command may take
    python quiet_install.py uninstall          take the task and its folder away (one Yes click)

HOW IT WORKS
  setup starts tools/quiet-install/setup.ps1 with administrator rights. That makes a folder in ProgramData that only
  administrators can change, copies tools/quiet-install/runner.ps1 and the maker's public key into it, and registers a
  Windows task that runs that copy as Windows itself, started by hand only. From then on `run` writes a small order into
  the folder's queue, starts the task (no Yes click) and reads the answer.

WHAT THE TASK CAN DO (0.141.0, F-640): install or upgrade a program that stands on OUR list of tried downloads, marked
  there `pc_wide`, at exactly the listed version. The list goes along with every order, and the task believes it only
  with the maker's signature under it (the same one every Lanes version carries). It builds the command line itself; an
  order cannot carry a program, a path or a switch. It runs as SYSTEM, not as the person: a task with the person's name
  and the highest rights starts with the person's own settings, which any program of theirs can change, and that was a
  way to administrator rights. What is left: a program already running under this login can have one of those listed
  programs installed at that version without a Yes click.

WHAT GOES IN AS THE PERSON, with no administrator rights: everything else. A program for one person only needs no click
  anyway. One that is not on the list but that the person said yes to, or one with --force, is installed the ordinary
  way, so Windows asks.

WHEN IT IS NOT SET UP (or the extra is off, or the runner changed with a Lanes update and setup has not been run
  again): `run` installs the ordinary way (carried by quiet_carry.py, so that ending this program never cuts an install
  in half, F-656), but never waits for ever: an install still running after DIRECT_LIMIT_MIN
  minutes is most likely sitting at a Yes click nobody is there to give, so it is stopped, marked SKIPPED and listed
  at the end for the person. A program whose maker offers only their own installer (not in the catalogue) is not
  handled here at all: say so and list it.

WHICH VERSION (0.140.0): the one on our list of tried downloads (safe_get.py), not simply the newest; another version, or
  a program that is not on the list, waits for the person's yes (safe_get.py look, then allow). winget itself checks
  the file against the catalogue's fingerprint, and Windows' scanner looks at it as it lands.

RUST (F-104, 0.137.3): an upgrade of Rustlang.Rustup on a PC that has rustup is done by rustup itself (self update,
  then update --no-self-update), hidden, as the user, never by its winget installer (it hung 16 minutes once). rustup
  always fetches the newest, so it is asked first what that is, and goes on only when our list or the person's yes names
  exactly that (F-632, 0.141.0).

Tests set LANES_QUIET_ROOT (the folder), LANES_QUIET_FAKE (run the runner directly, no task), LANES_QUIET_WINGET and,
with LANES_QUIET_FAKE only, LANES_QUIET_PROOF (a folder with a signed stand-in list).
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
TASK = "Lanes quiet install"
FOLDER = "LanesQuietInstall"
RUNNER_SRC = os.path.join(HERE, "quiet-install", "runner.ps1")
SETUP_PS1 = os.path.join(HERE, "quiet-install", "setup.ps1")
SIGNERS = os.path.join(HERE, "release-signers")
MANIFEST = os.path.join(os.path.dirname(HERE), ".claude-plugin", "release.manifest")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_-]{1,99}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,39}$")
MAX_ITEMS = 40
DEFAULT_WAIT_MIN = 45        # how long `run` waits for the task's answer, per order
DIRECT_LIMIT_MIN = 15        # without the task: an install still running after this is taken for a waiting Yes click
POLL_S = 2
MIN_S = 60                   # seconds in a minute
RUST_CHECK_S = 90            # rustup's own question to its server what is new
NUDGE_AFTER_S = 60           # an order still in the queue this long after the start: start the task again
SAID_CHARS = 200             # how much of an installer's or a tool's own words is passed on in one line
SETUP_WAIT_S = 300           # how long setup waits for the Yes click and the few seconds of work after it
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# winget's own "nothing to do" answers: the program is there already, or no newer version exists
# F-056 (2026-12-11): winget run as administrator refuses a program installed for this user only ("not permitted from
# an administrator context on packages installed within the user scope"); such a program needs no Yes click, so it is
# done again the ordinary way, as the user (LLVM-MinGW: 34 s that way, 2026-12-11)
WINGET_USER_SCOPE = {-1978335107, 2316632189}
# asked for an upgrade, the task (which sees only programs installed for the whole PC) finds none: it is this person's own
WINGET_NOT_HERE = {-1978335212, 2316632084}
# F-715 (2026-12-27): an update of a program that says it is installed for this person only, whose maker offers no installer
# for one person ("No applicable installer found", DLSS Swapper): the listed version is installed over the old one instead
WINGET_NO_SUCH_INSTALLER = {-1978335216, 2316632080}
WINGET_NOTHING_TO_DO = {-1978335189: "already up to date", -1978335135: "already installed",
                        2316632107: "already up to date", 2316632161: "already installed"}


def root():
    return os.environ.get("LANES_QUIET_ROOT") or os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), FOLDER)


def system_exe(*parts):
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", *parts)


POWERSHELL = system_exe("WindowsPowerShell", "v1.0", "powershell.exe")


def sha256(path):
    """the file's fingerprint, the same whether git checked it out with Windows or Unix line ends"""
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return ""


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def feature_on():
    try:
        import features
        return features.is_on("quiet_installs")
    except Exception:  # noqa: BLE001
        return False


def fake():
    return bool(os.environ.get("LANES_QUIET_FAKE"))


def task_exists():
    if fake():
        return os.path.isfile(os.path.join(root(), "runner.ps1"))
    p = hidden.run([system_exe("schtasks.exe"), "/Query", "/TN", TASK], capture_output=True, text=True,
                       creationflags=NO_WINDOW)
    return p.returncode == 0


def ready():
    """(ready, one plain line)"""
    if os.name != "nt":
        return False, "quiet installs are for Windows only"
    if not feature_on():
        return False, "the extra quiet_installs is off"
    info = read_json(os.path.join(root(), "installed.json"))
    if not info or not task_exists():
        return False, "not set up on this PC yet: quiet_install.py setup (one Yes click, once)"
    # what the task really uses: its own copies of the runner and the maker's key
    if sha256(os.path.join(root(), "runner.ps1")) != sha256(RUNNER_SRC) \
            or sha256(os.path.join(root(), "release-signers")) != sha256(stand_in("release-signers", SIGNERS)):
        return False, ("this Lanes version ships a newer runner than the one set up on this PC: "
                       "quiet_install.py setup again (one Yes click)")
    return True, "ready: the whole-PC programs on our list of tried downloads need no Yes click"


# ----- setup / uninstall: the one Yes click -----
def elevated_setup(extra):
    """run setup.ps1 with administrator rights and hand back its report"""
    os.makedirs(STATE_DIR, exist_ok=True)
    report = os.path.join(STATE_DIR, "quiet-install-setup.json")
    try:
        os.remove(report)
    except OSError:
        pass
    args = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", SETUP_PS1, "-Root", root(), "-Report", report] + extra
    if fake():                                    # tests: no rights are asked for; setup.ps1 itself refuses to go on
        p = hidden.run([POWERSHELL] + args, capture_output=True, text=True, creationflags=NO_WINDOW)
        return read_json(report) or {"ok": False, "error": (p.stdout + p.stderr).strip()[:SAID_CHARS]}
    # Start-Process joins the list with spaces and quotes nothing: a path or name with a space is quoted here
    quoted = ", ".join("'%s'" % (('"%s"' % a) if " " in a else a).replace("'", "''") for a in args)
    cmd = "Start-Process -FilePath '%s' -ArgumentList %s -Verb RunAs -WindowStyle Hidden -Wait" % (POWERSHELL, quoted)
    try:
        p = hidden.run([POWERSHELL, "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                           timeout=SETUP_WAIT_S, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "nobody clicked Yes within %d minutes" % (SETUP_WAIT_S // MIN_S)}
    r = read_json(report)
    if r:
        return r
    said = (p.stdout + p.stderr).strip()
    if "canceled" in said.lower() or "cancelled" in said.lower():
        return {"ok": False, "error": "the Yes click was answered with No"}
    return {"ok": False, "error": said[:SAID_CHARS] or "setup wrote no report"}


def who():
    domain, user = os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")
    return ("%s\\%s" % (domain, user)) if domain and user else user


def setup():
    if os.name != "nt":
        print("QUIET INSTALLS: Windows only.")
        return 1
    r = elevated_setup(["-Source", RUNNER_SRC, "-Signers", SIGNERS, "-User", who(), "-TaskName", TASK])
    if not r.get("ok"):
        print("QUIET INSTALLS: not set up: %s" % r.get("error", "?"))
        return 1
    ok, line = ready()
    print("QUIET INSTALLS: set up. %s" % (line if ok or feature_on() else
                                          "Switch the extra on to use it: features.py on quiet_installs"))
    return 0


def uninstall():
    r = elevated_setup(["-Remove", "-TaskName", TASK])
    print("QUIET INSTALLS: taken off this PC." if r.get("ok") else "QUIET INSTALLS: not removed: %s" % r.get("error", "?"))
    return 0 if r.get("ok") else 1


# ----- orders -----
def parse_item(text, action, force):
    """'winget:Id' or 'winget:Id@1.2.3' -> the order's item, or None when it is not a catalogue id"""
    m = re.match(r"^(?:winget:)?([^@]+)(?:@(.+))?$", text.strip())
    if not m or not ID_RE.match(m.group(1)) or (m.group(2) and not VERSION_RE.match(m.group(2))):
        return None
    item = {"action": action, "package": m.group(1)}
    if m.group(2):
        item["version"] = m.group(2)
    if force and action == "install":
        item["force"] = True
    return item


def listed(it):
    """Puts the version our list names on the item; says why when it may not go in by itself ('' = it may)."""
    import safe_get
    name, want = it["package"], it.get("version")
    try:
        ours = safe_get.winget(name)
    except safe_get.Refused as e:
        return e.why
    if want in (None, ours) and ours:
        it["version"] = ours
        return ""
    if not safe_get.switched_on():
        return ""
    yes = safe_get.allowed_version("winget", name)
    if yes and want in (None, yes):
        it["version"] = yes
        return ""
    how = ("Look first: safe_get.py look winget:%s. Then ask the person; with their yes: safe_get.py allow "
           "\"winget:%s@%s\" --quote \"<their words>\"" % (name, name, want or "<version>"))
    if ours:
        return "version %s is not the one on our list of tried downloads (%s). %s" % (want, ours, how)
    return "it is not on our list of tried downloads. %s" % how


def for_the_task(it):
    """may the task do this one: a whole-PC program on our list, at the listed version, and nothing forced?"""
    import safe_list
    e = safe_list.find("winget", it["package"]) or {}
    return bool(e.get("pc_wide")) and not e.get("bad") and e.get("version") == it.get("version") and not it.get("force")


def stand_in(name, real):
    """the tests' own signed files, only while the runner is started without the task"""
    d = os.environ.get("LANES_QUIET_PROOF") if fake() else ""
    return os.path.join(d, name) if d else real


def proof():
    """our list, the signed list of every file of this Lanes version and its signature: the task believes nothing less.
    (Before a release the list may already be newer than the signature; the task then keeps to the last one it took.)"""
    out = {}
    for name, p in (("list", stand_in("known-good.json", os.path.join(HERE, "known-good.json"))),
                    ("manifest", stand_in("release.manifest", MANIFEST)),
                    ("sig", stand_in("release.manifest.sig", MANIFEST + ".sig"))):
        try:
            with open(p, "rb") as f:
                out[name] = base64.b64encode(f.read().replace(b"\r\n", b"\n")).decode("ascii")
        except OSError:
            return None
    return out


IN_USE_EXES = {   # programs whose running processes hold their install folder (0.127.0); the id's last part is tried too
    "astral-sh.uv": ("uv.exe", "uvx.exe"), "git.git": ("git.exe", "bash.exe", "sh.exe"),
    "obsproject.obsstudio": ("obs64.exe",), "python.python": ("python.exe", "pythonw.exe"),
    "blenderfoundation.blender": ("blender.exe",),
    "rustlang.rustup": ("rustup.exe", "cargo.exe", "rustc.exe"),
}

# F-104 (2026-12-18): Rust's winget installer, run on a PC that already has Rust, starts rustup-init, which sat 16
# minutes on "Updating existing toolchain" in a visible window with no question and could not be stopped (2026-11-11).
# Rust lives in this user's own folder (~/.cargo), so an upgrade needs no Yes click: rustup does it itself, hidden,
# with its own non-interactive steps. The first install (no rustup yet) still goes by winget.
RUSTUP_STEPS = (["self", "update"], ["update", "--no-self-update"])


def rustup_exe():
    """this user's rustup, or None (tests: LANES_QI_RUSTUP, '' = none)"""
    forced = os.environ.get("LANES_QI_RUSTUP")
    if forced is not None:
        return forced or None
    import shutil
    mine = os.path.join(os.path.expanduser("~"), ".cargo", "bin", "rustup.exe")
    return shutil.which("rustup") or (mine if os.path.isfile(mine) else None)


def rust_news(exe):
    """(the rustup version an upgrade would end at, or "", and what else it would bring) as rustup says it"""
    try:
        p = hidden.run([exe, "check"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=RUST_CHECK_S, creationflags=NO_WINDOW, shell=exe.lower().endswith((".cmd", ".bat")))
    except (OSError, subprocess.SubprocessError):
        return "", []
    newest, brings = "", []
    for line in (p.stdout or "").splitlines():
        m = re.match(r"^(\S+) - (up to date|update available)\s*:\s*(\S+)(?:.*->\s*(\S+))?", line.strip(), re.I)
        if m and m.group(1).lower() == "rustup":
            newest = m.group(4) or m.group(3)
        if m and m.group(4):
            brings.append("%s %s" % (m.group(1), m.group(4)))
    return newest, brings


def rust_may(exe):
    """F-632: '' when rustup may go on, 'nothing' when there is nothing new, else why it waits for the person"""
    import safe_get
    newest, brings = rust_news(exe)
    if newest and not brings:
        return "nothing"
    if not safe_get.switched_on():
        return ""
    if not newest:
        return "rustup did not say which versions it would fetch, so nothing was fetched"
    key = "Rustlang.Rustup"
    try:
        listed_now = safe_get.winget(key)
    except safe_get.Refused as e:
        return e.why
    what = "+".join([newest] + [b.rsplit(" ", 1)[1] for b in brings if not b.lower().startswith("rustup ")])
    if safe_get.allowed_version("winget", key) == what or (what == newest == listed_now):
        return ""
    return ("rustup always fetches the newest, and this would bring %s, which is not on our list of tried downloads. Ask "
            "the person; with their yes: safe_get.py allow \"winget:%s@%s\" --quote \"<their words>\""
            % (" and ".join(brings), key, what))


def run_rustup(it, exe, limit_min=DIRECT_LIMIT_MIN):
    """Rust brought up to date by rustup itself: one answer like the runner's"""
    said_all = []
    for step in RUSTUP_STEPS:
        try:
            p = hidden.Popen([exe] + step, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
                             shell=exe.lower().endswith((".cmd", ".bat")))
        except OSError as e:
            return dict(it, status="error", tail=str(e))
        try:
            said, _ = p.communicate(timeout=limit_min * MIN_S)
        except subprocess.TimeoutExpired:
            hidden.run([system_exe("taskkill.exe"), "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                       creationflags=NO_WINDOW)
            return dict(it, status="timeout", tail="rustup %s still running after %g minutes" % (" ".join(step), limit_min))
        said_all += [l.strip() for l in (said or "").splitlines() if re.search(r"[A-Za-z0-9]{3}", l)]
        if p.returncode != 0:
            return dict(it, status="ran", exit=p.returncode, tail=" | ".join(said_all[-4:]))
    return dict(it, status="ran", exit=0, tail=" | ".join(said_all[-4:]))


def in_use(package):
    """the program's own processes now running, or [] (tests: LANES_QI_FAKE_RUNNING, comma-separated exe names)"""
    key = package.lower()
    names = next((v for k, v in IN_USE_EXES.items() if key == k or key.startswith(k + ".")),
                 (key.split(".")[-1] + ".exe",))
    fake_running = os.environ.get("LANES_QI_FAKE_RUNNING")
    if fake_running is not None:
        running = {n.strip().lower() for n in fake_running.split(",") if n.strip()}
    elif fake():
        return []
    else:
        try:
            out = hidden.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        running = {line.split(",")[0].strip('"').lower() for line in out.splitlines() if line.startswith('"')}
    return [n for n in names if n.lower() in running]


def start_task():
    if fake():
        args = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(root(), "runner.ps1"),
                "-TestRoot", root()]
        if os.environ.get("LANES_QUIET_WINGET"):
            args += ["-TestWinget", os.environ["LANES_QUIET_WINGET"]]
        hidden.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        return True, ""
    p = hidden.run([system_exe("schtasks.exe"), "/Run", "/TN", TASK], capture_output=True, text=True,
                       creationflags=NO_WINDOW)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


def order(items, wait_min=DEFAULT_WAIT_MIN):
    """hand one order to the task and wait for its answer: (answer dict or None, error line)"""
    rid = uuid.uuid4().hex
    queue, results = os.path.join(root(), "queue"), os.path.join(root(), "results")
    path = os.path.join(queue, rid + ".json")
    try:
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump({"id": rid, "items": items, "proof": proof()}, f)
        os.replace(path + ".part", path)
    except OSError as e:
        return None, "could not write the order: %s" % e
    ok, said = start_task()
    if not ok:
        try:
            os.remove(path)
        except OSError:
            pass
        return None, "the task could not be started: %s" % said[:SAID_CHARS]
    end = time.time() + wait_min * MIN_S
    answer_path = os.path.join(results, rid + ".json")
    nudged = time.time()
    while time.time() < end:
        if os.path.isfile(answer_path):
            return read_json(answer_path), ""
        if os.path.isfile(path) and time.time() - nudged > NUDGE_AFTER_S:
            start_task()                 # the task was busy with an earlier order and has ended since: start it again
            nudged = time.time()
        time.sleep(POLL_S)
    return None, "no answer after %d minutes (the order stays queued; the task's log is in its folder)" % wait_min


def verdict(one):
    """(ok, plain words) for one item of an answer"""
    status, code = one.get("status"), one.get("exit")
    if status == "ran" and code == 0:
        return True, "done"
    if status == "ran" and code in WINGET_NOTHING_TO_DO:
        return True, WINGET_NOTHING_TO_DO[code]
    if status == "ran":
        return False, "the installer answered %s: %s" % (code, (one.get("tail") or "").strip()[:SAID_CHARS])
    if status == "timeout":
        return False, "SKIPPED: %s" % one.get("tail", "it took too long")
    return False, "%s: %s" % (status or "no answer", (one.get("tail") or "").strip()[:SAID_CHARS])


def run_direct(items, limit_min=DIRECT_LIMIT_MIN):
    """without the task: the ordinary way, but an install that sits at a Yes click is stopped, never waited on. A program
    of its own carries it out, so ending this one does not cut an install in half (quiet_carry.py, F-656)"""
    import quiet_carry
    return quiet_carry.hand_over(items, limit_min)


def run(argv):
    action = "upgrade" if "--upgrade" in argv else "install"
    force = "--force" in argv
    wait_min = DEFAULT_WAIT_MIN
    limit_min = DIRECT_LIMIT_MIN
    names = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--wait", "--limit") and i + 1 < len(argv):
            try:
                if a == "--wait":
                    wait_min = float(argv[i + 1])
                else:
                    limit_min = float(argv[i + 1])
            except ValueError:
                pass
            i += 1
        elif not a.startswith("--"):
            names.append(a)
        i += 1
    items, bad = [], []
    for n in names:
        it = parse_item(n, action, force)
        (items if it else bad).append(it or n)
    import quiet_carry
    said, busy = quiet_carry.leftovers()
    for line in said:
        print(line)
    if busy:
        print("QUIET INSTALLS: an earlier install is still going (%s). Nothing new is started beside it; ask again when it "
              "is done." % ", ".join(busy))
        return 1
    for n in bad:
        print("QUIET INSTALLS: %s is not a catalogue id (winget:<Id> or winget:<Id>@<version>); left out." % n)
    # 0.127.0 (issue #25): a program whose own processes are running cannot be replaced ("Access is denied" after the
    # try: uv while other sessions' MCP servers ran under uvx; Git while every session uses Git Bash): left out, saying so
    for it in list(items):
        running = in_use(it["package"])
        if running:
            print("QUIET INSTALLS: %s left out: %s is running (other sessions use it); try again when they are closed."
                  % (it["package"], ", ".join(running)))
            items.remove(it)
    waits = []    # 0.140.0: only the version on our list of tried downloads, or one the person said yes to
    own = []      # F-104: programs that bring themselves up to date (Rust), done as the user, hidden
    for it in list(items):
        if it["action"] == "upgrade" and it["package"].lower() == "rustlang.rustup" and not it.get("version"):
            exe = rustup_exe()
            if exe:
                items.remove(it)
                why = rust_may(exe)
                if why == "nothing":
                    own.append(dict(it, status="ran", exit=next(iter(WINGET_NOTHING_TO_DO))))
                elif why:
                    waits.append(it["package"])
                    print("YELLOW: %s was not updated: %s." % (it["package"], why))
                else:
                    own.append(run_rustup(it, exe, limit_min))
    for it in list(items):
        why = listed(it)
        if why:
            waits.append(it["package"])
            items.remove(it)
            print("YELLOW: %s was not installed: %s." % (it["package"], why))
    if waits and not items and not own:
        return 1
    if (not items and not own) or len(items) > MAX_ITEMS:
        print("QUIET INSTALLS: nothing to install." if not items else "QUIET INSTALLS: at most %d at a time." % MAX_ITEMS)
        return 1 if bad or items else 0
    ok, why = ready()
    answers, how = [], []
    mine = [it for it in items if not for_the_task(it)]       # these go in as the person, set up or not
    if not ok and len(mine) < len(items):
        print("QUIET INSTALLS: %s. Installing the ordinary way; anything that waits for a Yes click is skipped." % why)
        mine = items
    theirs = [it for it in items if it not in mine]
    if theirs:
        answer, err = order(theirs, wait_min)
        if answer is None or answer.get("error"):
            print("QUIET INSTALLS: %s" % (err or answer.get("error")))
            return 1
        answers = answer.get("items") or []
        how.append("no Yes click")
        again = [a for a in answers if a.get("status") == "refused" or (a.get("status") == "ran" and (
            a.get("exit") in WINGET_USER_SCOPE or (a.get("action") == "upgrade" and a.get("exit") in WINGET_NOT_HERE)))]
        for a in again:
            print("QUIET INSTALLS: %s goes in the ordinary way: %s." % (a.get("package", "?"), (
                a.get("tail") if a.get("status") == "refused" else "it is installed for this person only")))
        answers = [a for a in answers if a not in again]
        mine += [{k: a[k] for k in ("action", "package", "version") if a.get(k)} for a in again]
    if mine:
        got = run_direct(mine, limit_min)
        over = [a for a in got if a.get("action") == "upgrade" and a.get("status") == "ran" and a.get("exit") in WINGET_NO_SUCH_INSTALLER]
        for a in over:
            print("QUIET INSTALLS: %s: its maker offers no update for one person's own copy, so the listed version is installed "
                  "over the old one (Windows may ask for a Yes click)." % a.get("package", "?"))
        if over:
            got = [a for a in got if a not in over] + run_direct(
                [dict({k: a[k] for k in ("package", "version") if a.get(k)}, action="install", force=True) for a in over], limit_min)
        answers += got
        how.append("%d as the user" % len(mine) if theirs else "the ordinary way")
    how = "; ".join(how) or "by the program itself"
    if own:
        answers = own + answers
        how += "; Rust by rustup itself" if items else ""
    worst, skipped = 1 if waits else 0, []
    for one in answers:
        good, words = verdict(one)
        print("%s %s %s: %s" % ("ok  " if good else "FAIL", one.get("action"), one.get("package"), words))
        if not good:
            worst = 1
            if one.get("status") == "timeout":
                skipped.append(one.get("package"))
    if skipped:
        print("FOR THE PERSON: these were skipped and still want installing by hand: %s" % ", ".join(skipped))
    print("QUIET INSTALLS: %d of %d done (%s)." % (sum(1 for o in answers if verdict(o)[0]), len(answers), how))
    return worst


def probe():
    ok, why = ready()
    if not ok:
        print("QUIET INSTALLS: %s" % why)
        return 1
    answer, err = order([], 2)
    if answer is None:
        print("QUIET INSTALLS: the task did not answer: %s" % err)
        return 1
    good = bool(answer.get("elevated") and answer.get("as_windows")) or fake()
    print("QUIET INSTALLS: the task answered%s; winget %s; %s."
          % (" as Windows itself" if answer.get("as_windows") else " WITHOUT Windows' own rights",
             answer.get("winget") or "not found",
             ("it holds the signed list of Lanes " + answer["list"]) if answer.get("list")
             else "it has no signed list yet, so it installs nothing"))
    return 0 if good and (answer.get("winget") or fake()) else 1


def main(argv):
    verb = argv[0] if argv else "status"
    if verb == "setup":
        return setup()
    if verb == "uninstall":
        return uninstall()
    if verb == "status":
        ok, line = ready()
        print("QUIET INSTALLS: %s" % line)
        import quiet_carry
        said, busy = quiet_carry.leftovers()
        for line in said + ["QUIET INSTALLS: still installing: %s" % n for n in busy]:
            print(line)
        return 0 if ok else 1
    if verb == "probe":
        return probe()
    if verb == "run":
        return run(argv[1:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
