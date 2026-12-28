#!/usr/bin/env python3
"""safe_box.py - try a download inside Windows Sandbox and say what it did there (2026-12-26).

Asked for by the maintainer, 2026-12-25 ("yes for everything", idea 20) and 2026-12-26: a tool goes on the list of tried
downloads only after "we have actually looked through [it] and had it in the windows sandbox with virus scans and all that".

Windows Sandbox is Microsoft's own throwaway Windows inside Windows: it starts empty and everything in it is gone when
it closes. This opens one with NO internet, no clipboard, no shared graphics card, microphone, camera or printer. It gets
three folders: the thing to try (read-only), our watcher (read-only) and one folder it may write its notes to.

It is opened, used and closed through Windows' own Sandbox command (wsb.exe: start, exec, stop), so NO window opens on
the desktop and nothing has to be ended by force. The thing runs as Windows itself (System) with no desktop, the way
Lanes' no-click installer runs an install. (The first build opened the Sandbox window with a settings file: on the
Build PC that window lost its connection after about 100 s both times, and ending it by force left two Sandbox
machines behind that only a restart removed.)

    python safe_box.py ready                              is Windows Sandbox there, and is a quiet run on file?
    python safe_box.py quiet                              a run with nothing in it: what a fresh Sandbox does by itself
    python safe_box.py try <file or folder> --run "<command>" [--seconds 60]
                                                          the command runs inside, in the folder of the thing
    python safe_box.py report [<run folder>]              the last report again
                                                          (--free-gb N with quiet or try: how much memory has to be free)

MEMORY (0.143.1, F-707): a Sandbox takes 3 to 4 GB. On 2026-12-26 one was opened beside a game and four Claude windows, the PC ran
short and the run was cut off with a Sandbox left open. It waits for enough free memory now (FREE_GB, beside a running game FREE_GB_GAME), and
gives up when that does not come.
PROGRAMS WITHOUT A KNOWN SIGNATURE (0.143.1, F-714): the fresh Windows in there blocks them (Smart App Control, code 4551), so the
trial showed nothing. It is switched off in there first, the way Microsoft's own page says; the person's Windows is not touched.

WHAT IT SHOWS: the programs it started, what it wrote into Windows' start-up, services, drivers, planned tasks, the
firewall and the hosts file, the files it left, the internet names it looked up and the addresses it tried.
WHAT IT DOES NOT SHOW: that a thing is harmless. A program can notice a sandbox and behave; with no internet a
downloader never shows its second half; Windows' virus scanner does not run inside (safe_checks.py scans outside); it
sees only the minutes it watched; and with no desktop inside, a program that waits for a click just sits there. The report says so every time. What comes back in the notes folder is read as data.
"""
import datetime
import json
import os
import re
import shutil
import sys
import time
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program

# ---- settings (named numbers, one place) ----------------------------------------------------------
SETTLE_S = 45                   # a fresh Sandbox is busy with itself for a while
AFTER_S = 15                    # what the thing started may still be working
RUN_S = 60                      # how long the thing itself is watched, unless --seconds says so
BOOT_LIMIT_S = 600              # no notes after this (beyond the watching time): the run failed
LISTED = 25                     # lines per heading in the report
FREE_GB, FREE_GB_GAME = 6, 9    # free memory before one is opened: the Sandbox's own 3 to 4 GB and room to breathe; beside a game more
MEMORY_WAIT_S, MEMORY_LOOK_S = 600, 15    # how long it waits for that, and how often it looks
BLOCKED = 4551                  # Windows' own code: "an Application Control policy has blocked this file"
NOT_ALLOWED = "was not allowed to start (code %d: Windows blocks programs without a signature it knows)" % BLOCKED
START_LIMIT_S = 180             # wsb start answers in a few seconds; longer than this is a failed start
STOP_LIMIT_S = 120
SANDBOX_EXE = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "WindowsSandbox.exe")
WATCH_COMMAND = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\\box\\kit\\%s"
RUNS = ("exe", "dll", "sys", "msi", "bat", "cmd", "ps1", "vbs", "js", "scr", "com", "lnk", "pyd", "ocx")
HERE = os.path.dirname(os.path.abspath(__file__))
WATCHER = "safe_box_watch.ps1"
OWN = ("c:\\box\\",)            # our own three folders inside
TWICE = ("c:\\" + "users\\all users\\", "c:\\documents and settings\\")   # Windows' second names for folders already listed
LISTS = ("\\before-files.txt", "\\after-files.txt")   # the watcher's own two file lists, written inside first
HEADINGS = (("processes", "Still running at the end"), ("startup", "Starts with Windows now"),
            ("services", "Services"), ("drivers", "Drivers"), ("tasks", "Planned tasks"), ("firewall", "Firewall rules"))


def home():
    return os.environ.get("LANES_BOX") or os.path.join(os.path.expanduser("~"), ".claude", "lanes-box")


def quiet_file():
    return os.path.join(home(), "quiet.json")


def config(run_dir, thing):
    def folder(host, inside, read_only):
        return ("<MappedFolder><HostFolder>%s</HostFolder><SandboxFolder>C:\\box\\%s</SandboxFolder>"
                "<ReadOnly>%s</ReadOnly></MappedFolder>" % (host, inside, "true" if read_only else "false"))
    return ("<Configuration>"
            "<Networking>Disable</Networking><VGpu>Disable</VGpu><ClipboardRedirection>Disable</ClipboardRedirection>"
            "<AudioInput>Disable</AudioInput><VideoInput>Disable</VideoInput><PrinterRedirection>Disable</PrinterRedirection>"
            "<MappedFolders>%s%s%s</MappedFolders>"
            "</Configuration>" % (folder(thing, "in", True), folder(os.path.join(run_dir, "kit"), "kit", True),
                                  folder(os.path.join(run_dir, "out"), "out", False)))


def free_gb():
    """this PC's free memory; None when it cannot be asked"""
    if os.name != "nt":
        return None
    import ctypes

    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "page", "page_free", "virtual", "virtual_free", "more")]
    m = Memory(length=ctypes.sizeof(Memory))
    return m.free / 2 ** 30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None


def game_running():
    """does the run recorder (begone/rider.py) see one of the person's games running right now?"""
    state = read_json(os.path.join(os.environ.get("LOCALAPPDATA", ""), "BeG0nE", "ride-state.json")) or {}
    try:
        fresh = time.time() - time.mktime(time.strptime(state.get("at", ""), "%Y-%m-%d %H:%M:%S")) < MEMORY_WAIT_S
    except (ValueError, TypeError, OverflowError):
        return False
    return fresh and bool(state.get("collecting"))


def room_for_it(asked=None):
    """waits until enough memory is free; ends the run in plain words when that does not come (F-707)"""
    end, said = time.time() + MEMORY_WAIT_S, False
    while True:
        have, need = free_gb(), asked or (FREE_GB_GAME if game_running() else FREE_GB)
        if have is None or have >= need:
            return
        if time.time() >= end:
            raise SystemExit("no Sandbox opened: %.1f GB of memory is free and %g GB is wanted, so the PC would run short. Close a "
                             "game or a window, then try again (--free-gb N asks for less)" % (have, need))
        if not said:
            print("waiting for memory: %.1f GB is free, %g GB is wanted (up to %d minutes)" % (have, need, MEMORY_WAIT_S // 60),
                  flush=True)
            said = True
        time.sleep(MEMORY_LOOK_S)


GIT_FOLDER = re.compile(r"[A-Za-z]:[\\/](?:[^\\/:\"'|&<>]+[\\/])*?Git[\\/](?=[A-Za-z?])")


def as_meant(command):
    """The command as it was typed (F-714). Git Bash turns a /SWITCH into a path inside its own folder on the way here; there
    is no Git in a fresh Sandbox, so that folder never belongs there. And cmd fills %CD% in before the line runs, so
    behind a `cd` it names the old folder: !CD! is filled in when it is reached (the watcher starts cmd with /v:on)."""
    command = GIT_FOLDER.sub("/", command or "")
    if re.search(r"(?:^|[&|(\s])(?:cd|chdir|pushd)\s", command, re.I):
        command = re.sub(r"%CD%", "!CD!", command, flags=re.I)
    return command


def prepare(thing, command, seconds):
    """the run's own folder: kit (watcher + job), out (notes), and the thing copied to `in` when it is one file"""
    command = as_meant(command)
    run_dir = os.path.join(home(), datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S"))
    while os.path.exists(run_dir):
        run_dir += "b"
    for part in ("kit", "out", "in"):
        os.makedirs(os.path.join(run_dir, part))
    shutil.copy2(os.path.join(HERE, WATCHER), os.path.join(run_dir, "kit", WATCHER))
    inside = os.path.join(run_dir, "in")
    if thing and os.path.isfile(thing):
        shutil.copy2(thing, inside)
    elif thing:
        inside = os.path.abspath(thing)
    with open(os.path.join(run_dir, "kit", "job.json"), "w", encoding="utf-8") as f:
        json.dump({"run": command or "", "seconds": seconds, "settle": SETTLE_S, "after": AFTER_S,
                   "late": "!CD!" in command}, f)
    with open(os.path.join(run_dir, "box.wsb"), "w", encoding="utf-8") as f:
        f.write(config(run_dir, inside))
    with open(os.path.join(run_dir, "asked.json"), "w", encoding="utf-8") as f:
        json.dump({"thing": os.path.basename(os.path.abspath(thing)) if thing else "", "run": command or "",
                   "seconds": seconds, "when": datetime.datetime.now().isoformat(timespec="seconds")}, f)
    return run_dir


def wsb_exe():
    """Windows' own Sandbox command; it comes with the Sandbox on Windows 11 24H2 and newer"""
    found = shutil.which("wsb")
    if found:
        return found
    there = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", "wsb.exe")
    return there if os.path.exists(there) else ""


def wsb(args, limit):
    """one wsb command; (worked, its answer as data or its words)"""
    try:
        r = hidden.run([wsb_exe()] + args + ["--raw"], capture_output=True, text=True, timeout=limit)
    except Exception as e:  # a time limit or a start that failed: said, never passed over
        return False, "%s: %s" % (type(e).__name__, e)
    text = (r.stdout or "").strip()
    try:
        return r.returncode == 0, json.loads(text) if text else {}
    except ValueError:
        return False, (text or (r.stderr or "").strip())[:300]


def open_sandboxes():
    ok, got = wsb(["list"], STOP_LIMIT_S)
    if not ok or not isinstance(got, dict):
        return []
    return [str(e.get("Id")) for e in got.get("WindowsSandboxEnvironments") or [] if isinstance(e, dict)]


def close_sandbox(box):
    """only ever the Sandbox this run opened, by its own number, the Sandbox's own way; True when it is really gone"""
    wsb(["stop", "--id", box], STOP_LIMIT_S)
    return box not in open_sandboxes()


def note(run_dir, name, text):
    with open(os.path.join(run_dir, name), "w", encoding="utf-8") as f:
        f.write(text)


def go(run_dir, seconds, need=None):
    if not os.path.exists(SANDBOX_EXE):
        raise SystemExit("Windows Sandbox is not on this PC (Windows Pro, the feature 'Windows Sandbox', then a restart)")
    if not wsb_exe():
        raise SystemExit("this Windows has the Sandbox but not its command (wsb.exe, Windows 11 24H2 and newer): update Windows")
    if open_sandboxes():
        raise SystemExit("a Windows Sandbox is open already; this never touches one it did not open. Close it, then try again")
    room_for_it(need)
    ok, got = wsb(["start", "--config", open(os.path.join(run_dir, "box.wsb"), encoding="utf-8").read()], START_LIMIT_S)
    box = str(got.get("Id") or "") if ok and isinstance(got, dict) else ""
    if not box:
        note(run_dir, "start-error.txt", "the Sandbox did not start: %s" % (got,))
        return False
    note(run_dir, "box-id.txt", box)
    try:
        ok, got = wsb(["exec", "--id", box, "-c", WATCH_COMMAND % WATCHER, "-r", "System"],
                      SETTLE_S + seconds + AFTER_S + BOOT_LIMIT_S)
        if not ok:
            note(run_dir, "start-error.txt", "the watcher did not run to its end: %s" % (got,))
    finally:
        if not close_sandbox(box):
            print("CAREFUL: the Sandbox %s is still open after its stop; `wsb stop --id %s` closes it" % (box, box))
    return os.path.exists(os.path.join(run_dir, "out", "done.txt"))


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def read_lines(path):
    """dir's own output: the console's code page, so read it loosely; names are data, never run"""
    try:
        with open(path, encoding="mbcs" if os.name == "nt" else "utf-8", errors="replace") as f:
            return {line.strip().lower() for line in f if line.strip()}
    except OSError:
        return set()


def as_list(v):
    return [v] if isinstance(v, str) else list(v or [])


def findings(run_dir):
    """what changed between the two looks, as plain lists; None when the notes are not there"""
    out = os.path.join(run_dir, "out")
    before, after, run = (read_json(os.path.join(out, n)) for n in ("before.json", "after.json", "run.json"))
    if not (before and after and run):
        return None
    got = {"ran": run.get("ran") or {}, "watchers": run.get("watchers") or {}, "windows": run.get("windows", ""),
           "app_control": run.get("app_control", "")}
    for key, _ in HEADINGS:
        got[key] = sorted(set(as_list(after.get(key))) - set(as_list(before.get(key))))
        got[key + "_gone"] = sorted(set(as_list(before.get(key))) - set(as_list(after.get(key))))
    got["hosts_changed"] = before.get("hosts") != after.get("hosts")
    files = read_lines(os.path.join(out, "after-files.txt")) - read_lines(os.path.join(out, "before-files.txt"))
    got["files"] = sorted(f for f in files if not f.startswith(OWN + TWICE) and not f.endswith(LISTS))
    ev = run.get("events") or {}
    got["started"] = sorted(set(as_list(ev.get("started"))))
    got["names"] = sorted(set(as_list(ev.get("names"))))
    got["addresses"] = sorted(a for a in set(as_list(ev.get("addresses"))) if not a.startswith(("127.", "::1", "0.0.0.0")))
    return got


def program(line):
    return line.split("|", 1)[0].strip().lower()


def less_quiet(got, quiet):
    """take away what a fresh Sandbox does with nothing in it (the quiet run)"""
    if not quiet:
        return got
    out = dict(got)
    for key in [k for k, _ in HEADINGS] + ["files", "names", "addresses"]:
        out[key] = [x for x in got.get(key, []) if x not in set(quiet.get(key, []))]
    known = {program(x) for x in quiet.get("started", [])}
    out["started"] = [x for x in got.get("started", []) if program(x) not in known]
    return out


def can_run(path):
    return path.rsplit(".", 1)[-1] in RUNS if "." in os.path.basename(path) else False


def show(title, rows):
    if not rows:
        return
    print("\n%s (%d):" % (title, len(rows)))
    for row in rows[:LISTED]:
        print("   " + row[:220])
    if len(rows) > LISTED:
        print("   ... and %d more (the run folder has them all)" % (len(rows) - LISTED))


def how_it_went(ran, asked):
    if ran.get("ended"):
        return NOT_ALLOWED if ran.get("code") == BLOCKED else "ended by itself (code %s)" % ran.get("code")
    return "was still running after %s s" % asked.get("seconds") if ran.get("started") else "did NOT start"


def one_line(seen, got, asked):
    """the whole run in one line, for the list of tried downloads and the page; counts only, never a verdict"""
    ran, parts = got["ran"], []
    if asked.get("run"):
        parts.append(how_it_went(ran, asked))
    else:
        parts.append("nothing in it to start: its files were looked at")
    parts.append("started %d programs" % len(seen["started"]))
    for key, title in HEADINGS[2:]:
        if seen[key]:
            parts.append("%d new: %s" % (len(seen[key]), title.lower()))
    if seen["startup"]:
        parts.append("WRITES ITSELF INTO WINDOWS' START-UP (%d)" % len(seen["startup"]))
    if got["hosts_changed"]:
        parts.append("CHANGED THE HOSTS FILE")
    parts.append("looked up %d internet names, tried %d addresses" % (len(seen["names"]), len(seen["addresses"])))
    parts.append("left %d files (%d that can run)" % (len(seen["files"]), len([f for f in seen["files"] if can_run(f)])))
    blind = [n for n in ("processes", "names", "addresses") if not got["watchers"].get(n)]
    if blind:
        parts.append("blind for: " + ", ".join(blind))
    return "; ".join(parts)


def report(run_dir):
    got = findings(run_dir)
    asked = read_json(os.path.join(run_dir, "asked.json")) or {}
    if got is None:
        why = "no notes came back"
        for err in (os.path.join(run_dir, "out", "error.txt"), os.path.join(run_dir, "start-error.txt")):
            if os.path.exists(err):
                why = open(err, encoding="utf-8-sig").read().strip()
                break
        print("THE SANDBOX RUN FAILED: %s. Nothing can be said about the thing." % why)
        return 2
    quiet = read_json(quiet_file())
    seen = less_quiet(got, quiet)
    ran = got["ran"]
    print("WINDOWS SANDBOX, %s: %s" % (asked.get("when", "?"), asked.get("thing") or "nothing in it (the quiet run)"))
    if asked.get("run"):
        print("   ran: %s   -> %s%s" % (asked["run"], how_it_went(ran, asked), ": %s" % ran["error"] if ran.get("error") else ""))
        if got["app_control"] == "still on":
            print("   careful: Windows' app control could not be switched off in there, so a program without a known signature is blocked")
        print("   as Windows itself (System), with no desktop: the way Lanes' no-click installer runs an install")
    off = [name for name, word in (("processes", "programs started"), ("names", "internet names"), ("addresses", "addresses tried"))
           if not got["watchers"].get(name)]
    if off:
        print("   careful: these recorders did not switch on, so their part is blind: " + ", ".join(off))
    if not quiet:
        print("   no quiet run on file (safe_box.py quiet): Windows' own doings are still in the lists below")
    show("Programs it started", ["%s   <- %s" % (a.split("|")[0] + "  " + (a.split("|") + ["", ""])[1], (a.split("|") + ["", "", ""])[2])
                                for a in seen["started"]])
    for key, title in HEADINGS:
        show(title + ", new", seen[key])
    if got["hosts_changed"]:
        print("\nThe hosts file was changed (it can send a web name to another address)")
    show("Internet names it looked up (no internet inside, so nothing was reached)", seen["names"])
    show("Addresses it tried", seen["addresses"])
    print("\n(With no internet inside, an address a program tries by number is often NOT recorded: Windows gives up before"
          "\n the recorder sees it. The names it asks for are, and so is every command line above.)")
    programs = [f for f in seen["files"] if can_run(f)]
    show("Files it left that can run", programs)
    print("\nFiles it left in all: %d (%d that can run)" % (len(seen["files"]), len(programs)))
    print("\nThis shows what it did in these minutes, in a Windows with no internet. It does not show that it is harmless:"
          "\na program can notice a sandbox and behave, and the virus scanner does not run in there (it ran outside).")
    with open(os.path.join(run_dir, "seen.json"), "w", encoding="utf-8") as f:
        json.dump(seen, f, indent=1)
    note(run_dir, "words.txt", one_line(seen, got, asked))
    return 0


def last_run():
    runs = sorted(d for d in os.listdir(home()) if os.path.isdir(os.path.join(home(), d))) if os.path.isdir(home()) else []
    if not runs:
        raise SystemExit("no Sandbox run on file")
    return os.path.join(home(), runs[-1])


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    what, rest, need = argv[0], argv[1:], None
    if "--free-gb" in rest:
        at = rest.index("--free-gb")
        need = float(rest[at + 1])
        rest = rest[:at] + rest[at + 2:]
    if what == "ready":
        there = os.path.exists(SANDBOX_EXE) and bool(wsb_exe())
        print("Windows Sandbox: %s. Quiet run on file: %s" % ("there" if there else "NOT on this PC (or without its command, wsb.exe)",
                                                              "yes" if os.path.exists(quiet_file()) else "no (safe_box.py quiet)"))
        return 0 if there else 1
    if what == "report":
        return report(rest[0] if rest else last_run())
    if what == "quiet":
        run_dir = prepare("", "", RUN_S)
        if not go(run_dir, RUN_S, need):
            print("the Sandbox did not come back with its notes; look at " + run_dir)
            return 2
        got = findings(run_dir)
        if got is None:
            return report(run_dir)
        os.makedirs(home(), exist_ok=True)
        with open(quiet_file(), "w", encoding="utf-8") as f:
            json.dump(got, f)
        print("the quiet run is on file: %d programs, %d files, %d names of Windows' own are taken away from now on"
              % (len(got["started"]), len(got["files"]), len(got["names"])))
        return 0
    if what == "try":
        if not rest:
            raise SystemExit("try what? a file or a folder")
        thing, command, seconds = rest[0], "", RUN_S
        if "--run" in rest:
            command = rest[rest.index("--run") + 1]
        if "--seconds" in rest:
            seconds = int(rest[rest.index("--seconds") + 1])
        if not os.path.exists(thing):
            raise SystemExit("%s is not there" % thing)
        run_dir = prepare(thing, command, seconds)
        if not go(run_dir, seconds, need):
            print("the Sandbox did not come back with its notes; look at " + run_dir)
            return 2
        return report(run_dir)
    raise SystemExit("unknown: %s (ready, quiet, try, report)" % what)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
