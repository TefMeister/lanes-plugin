#!/usr/bin/env python3
"""doorman.py - open, list and politely close Claude sessions, on the other PC or on this one (0.108.0, 2026-11-11).

Asked for by the maintainer: "i need you to be able to open and close sessions" on the other PC, so the PC that
does the building is always linked to the PC that keeps GitHub (the Keeper, tools/keeper.py). A remote-desktop
program only gives a picture and a mouse; this is the proper door. With the Keeper on the SAME PC (`keeper_mode =
this_pc`) the same verbs are used with --local, and nothing listens on any network. On or off: `keeper`.

ON THE PC THAT IS REACHED (the Keeper), once:
    python doorman.py install          start the doorman at every logon (a Startup shortcut, no admin), start it now,
                                       and print the ONE firewall command that needs an administrator window
    python doorman.py serve            run the doorman in this window (what the Startup shortcut runs, hidden)
    python doorman.py uninstall        take the Startup shortcut away and stop the doorman

FROM THE OTHER PC (the Developer PC):
    python doorman.py status           is the doorman there, which PC is it, how many Claude sessions are open
    python doorman.py list             the open Claude sessions: process number, when started, the name it was given
    python doorman.py open [name]      open a Claude window from the terminal shortcut, named <name> (default from conf)
    python doorman.py close <pid>      type /exit into that session and wait until it is gone; NEVER kills
    python doorman.py ensure           status; when no session is open there, open one. One line. For session start.
    python doorman.py receive          have the other PC take the waiting parcels NOW (it also looks by itself)
  Add --local to list / open / close to act on THIS PC without the network (how the tool is tested).

SETTINGS (~/.claude/lanes.conf; nothing secret, nothing goes to GitHub):
    doorman_port     = 47600                     both PCs
    doorman_bind     = <this PC's private-link address>          server; default: the first 100.x address found
    doorman_allow    = <address>[, <address>]    server: the ONLY callers answered (the other PC's private-link address)
    doorman_shortcut = <path to the terminal .lnk>               server; default: Lanes.lnk on the Desktop
    doorman_name     = Keeper link               server: the name new windows get
    doorman_minimized = off                      server: on = a window it opens is minimised once it appears (0.113.0).
                                                 Off by default since 0.131.0 (Tefa, 2026-12-07: "session windows just
                                                 need to open normally and minimize into the task bar")
    doorman_peer     = <address>                 client: where the other PC's doorman is
    parcel_watch     = 60                        server: look for parcels every so many seconds and take them
                                                 (tools/parcel.py receive: check, upload, receipt). 0 or absent = off.
                                                 A plain program does this; no Claude session is needed or used.

SAFETY
  - It answers only the addresses in doorman_allow, and listens only on the private link (the link itself proves who
    the caller is, so there is no password to leak). The firewall rule narrows it once more. A request that comes
    from a web page is refused, also from an address on the list (0.141.2).
  - Five fixed verbs. It cannot run a command it is handed: `open` starts the one configured shortcut, `close`
    types the fixed text /exit into a process that must be claude.exe, `receive` runs the one program parcel.py
    (beside this file) with the one word receive.
  - `close` is polite: Claude Code runs its own end steps on /exit. A session that does not leave is reported, not
    killed. Ask it to save first (a message), close it when it is idle.
"""
import ctypes
import ctypes.wintypes as W
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HOME = os.path.expanduser("~")
CONF = os.environ.get("LANES_CONFIG") or os.path.join(HOME, ".claude", "lanes.conf")
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(HOME, ".claude", "lanes")
STATE = os.path.join(STATE_DIR, "doorman-state.json")
LOG = os.path.join(STATE_DIR, "doorman.log")
FIREWALL_RULE = "Lanes doorman - private link only"
SESSION_EXE = "claude.exe"
TERMINAL_PROGRAMS = {"windowsterminal.exe", "openconsole.exe", "conhost.exe", "cmd.exe", "powershell.exe",
                     "pwsh.exe", "wt.exe"}
ANCESTORS_LOOKED_AT = 6
DEFAULT_PORT = 47600
DEFAULT_NAME = "Keeper link"
PRIVATE_LINK_PREFIX = "100."            # the private link's addresses (100.64.0.0/10)
PRIVATE_LINK_RANGE = "100.64.0.0/10"
EXIT_TEXT = "/exit"
ROUND_TEXT = "/lanes:keeper"             # the only other text ever typed: the Keeper's round
TYPED = {"exit": EXIT_TEXT, "round": ROUND_TEXT}
WAKE_QUEUE_EVERY_S = 300.0              # how often the board is looked at for a queued job
WAKE_AGAIN_S = 3600.0                   # a round asked for and still not done is asked for again after this
# 0.124.0 (2026-11-24: one hand-over of two projects opened two Keeper windows in the same second): one wake at a time,
# and a window asked for a round a moment ago is not asked again while it is still starting (its round lists everything)
WAKE_LOCK_S = 120.0                     # a wake lock older than this was left by a wake that died: taken over
ASK_SETTLE_S = 120.0                    # a round asked for this recently is not typed in again
OPEN_WAIT_S = 30.0                      # how long a new session may take to appear
RECEIVE_WAIT_S = 900.0                  # a big parcel's upload may take this long
CLOSE_WAIT_S = 60.0                     # how long /exit (with its end steps) may take
SETTLE_S = 5.0                          # a new session's short-lived helpers are gone by then
TYPE_PAUSE_S = 0.4                      # between the text and Enter, so it is not taken for a paste
HTTP_TIMEOUT_S = 8.0
STARTUP_LNK = "Lanes doorman.lnk"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


# ----- settings, log, state -----
def conf():
    out = {}
    try:
        with open(CONF, encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def expand(p):
    return os.path.normpath(os.path.expandvars(os.path.expanduser(p)))


def log(msg):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"opened": {}}


def write_state(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE)


def port():
    try:
        return int(conf().get("doorman_port", DEFAULT_PORT))
    except ValueError:
        return DEFAULT_PORT


# ----- sessions on this PC -----
class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                ("szExeFile", W.WCHAR * 260)]


def processes():
    """every process on the PC: {pid: (parent pid, program name in small letters)}"""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = W.HANDLE
    snap = k.CreateToolhelp32Snapshot(0x2, 0)                             # TH32CS_SNAPPROCESS
    out, e = {}, PROCESSENTRY32W()
    e.dwSize = ctypes.sizeof(e)
    ok = k.Process32FirstW(W.HANDLE(snap), ctypes.byref(e))
    while ok:
        out[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile.lower())
        ok = k.Process32NextW(W.HANDLE(snap), ctypes.byref(e))
    k.CloseHandle(W.HANDLE(snap))
    return out


def session_pids():
    """Claude Code sessions that sit in a terminal window. The Claude DESKTOP APP is also called claude.exe and runs
    eight or so helpers of that name (found 2026-11-11: 10 "sessions" listed with 2 windows open); those are not
    sessions and must never be typed into. A session is a claude.exe whose nearest ancestor that is a terminal
    program or another claude.exe is a TERMINAL program."""
    procs = processes()
    found = []
    for pid, (parent, name) in procs.items():
        if name != SESSION_EXE:
            continue
        seen = 0
        while parent in procs and seen < ANCESTORS_LOOKED_AT:
            up_parent, up_name = procs[parent]
            if up_name == SESSION_EXE:
                break                                                     # a helper of the app, or of a session
            if up_name in TERMINAL_PROGRAMS:
                found.append(pid)
                break
            parent, seen = up_parent, seen + 1
    return sorted(found)


def started_at(pid):
    """when a process started, as 'YYYY-MM-DD HH:MM', or '' when it cannot be read"""
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)                # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    made, a, b, c = W.FILETIME(), W.FILETIME(), W.FILETIME(), W.FILETIME()
    ok = k.GetProcessTimes(h, ctypes.byref(made), ctypes.byref(a), ctypes.byref(b), ctypes.byref(c))
    k.CloseHandle(h)
    if not ok:
        return ""
    ticks = (made.dwHighDateTime << 32) | made.dwLowDateTime          # 100 ns steps since 1601
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ticks / 1e7 - 11644473600))


def list_sessions():
    st = read_state()
    live = session_pids()
    opened = {k: v for k, v in st.get("opened", {}).items() if int(k) in live}
    if opened != st.get("opened"):
        st["opened"] = opened
        write_state(st)
    return [{"pid": p, "started": started_at(p), "name": opened.get(str(p), {}).get("name", ""),
             "by_doorman": str(p) in opened} for p in live]


# ----- open -----
TERMINAL_CLASSES = ("CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass")   # Windows Terminal, the old console
MINIMIZE_WAIT_S = 10          # how long a new terminal window gets to appear before it is minimised
SW_SHOWMINNOACTIVE = 7


def terminal_windows():
    """the top-level terminal windows on this PC, shown or hidden in the tray, as a set of window handles"""
    if os.name != "nt":
        return set()
    u = ctypes.WinDLL("user32", use_last_error=True)
    found = set()
    proc = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    def each(hwnd, _):
        buf = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(hwnd, buf, 64)
        # a hidden plain console is a helper's, never a window to touch (showing it minimised would bring it out)
        if buf.value == TERMINAL_CLASSES[0] or (buf.value in TERMINAL_CLASSES and u.IsWindowVisible(hwnd)):
            found.add(int(hwnd))
        return True
    u.EnumWindows(proc(each), 0)
    return found


def minimize_new(before, background=False, front=0):
    """0.113.0, asked for by the person 2026-11-11: a window Lanes opens by itself starts out of the way. Starting the
    terminal "minimized" does not work (it came up visible, tried 2026-11-11), so the NEW terminal window is minimised
    once it is there; with the terminal's tray switch on it then sits by the clock. Returns how many were minimised.
    background (0.134.0): the Keeper's wake window, whatever doorman_minimized says: minimised on the taskbar at once
    (polled every 0.1 s, so it is in front for a moment at most) and the window that was in front before (`front`, the
    game in the headset) is given the front back."""
    # 0.131.0: off unless switched on (Tefa, 2026-12-07: new windows started out of sight, by the clock, and he had
    # no overview of them)
    if os.name != "nt" or (not background and conf().get("doorman_minimized", "off").strip().lower()
                           not in ("on", "yes", "1", "true")):
        return 0
    u = ctypes.WinDLL("user32", use_last_error=True)
    deadline = time.time() + MINIMIZE_WAIT_S
    while time.time() < deadline:
        new = terminal_windows() - before
        if new:
            for h in new:
                u.ShowWindow(W.HWND(h), SW_SHOWMINNOACTIVE)
            if background and front and u.IsWindow(W.HWND(front)):
                u.SetForegroundWindow(W.HWND(front))
            return len(new)
        time.sleep(0.1 if background else 0.5)
    return 0                  # it opened as a tab in a window that was already there: nothing new to minimise


def read_shortcut(path):
    """target, arguments and start folder of a .lnk (Windows Script Host, the way Windows itself reads it)"""
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:DOORMAN_LNK);"
          "@{target=$s.TargetPath;args=$s.Arguments;dir=$s.WorkingDirectory}|ConvertTo-Json -Compress")
    env = dict(os.environ, DOORMAN_LNK=path)
    out = hidden.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, env=env,
                         creationflags=CREATE_NO_WINDOW).stdout.strip()
    return json.loads(out) if out else {}


def clean_name(name):
    return re.sub(r"[^A-Za-z0-9 _-]", "", name or "").strip()[:40]


KEEPER_DIR = os.path.join(HOME, "Lanes-Keeper")


def keeper_folder():
    """0.126.0 (issue #24): the folder a Keeper window opens in when there is no terminal icon to copy. It is marked
    trusted in Claude Code's own settings (~/.claude.json, hasTrustDialogAccepted), so no question waits in a
    minimised window. Only that one folder's entry is touched, and never over somebody else's change (trust_folder.py)."""
    folder = expand(conf().get("keeper_dir", KEEPER_DIR))
    os.makedirs(folder, exist_ok=True)
    import trust_folder
    trust_folder.trust(os.path.join(HOME, ".claude.json"), folder)   # False: the question may show once
    return folder


def name_args(name):
    """the new window's name; reachable from the phone app and claude.ai only when that extra is on (F-630: it always
    was, also for somebody who had said no to it)"""
    try:
        import features
        reach = features.is_on("remote_control")
    except Exception:  # noqa: BLE001 - when in doubt, not reachable
        reach = False
    return '%s "%s"' % ("--remote-control" if reach else "--name", name)


def open_session(name="", first="", background=False):
    """first: only ROUND_TEXT (the Keeper's round) or a hand-on pointer to a prompt file Lanes wrote (0.118.0,
    handon.first_allowed) is ever passed on as the new window's first message; anything else is dropped.
    background (0.134.0): open it behind what is in front, minimised on the taskbar (the Keeper's wake)."""
    if first != ROUND_TEXT:
        try:
            import handon
            first = first if handon.first_allowed(first) else ""
        except Exception:  # noqa: BLE001 - when in doubt, nothing is passed on
            first = ""
    c = conf()
    lnk = expand(c.get("doorman_shortcut", os.path.join(HOME, "Desktop", "Lanes.lnk")))
    if os.path.isfile(lnk):
        sc = read_shortcut(lnk)
    else:
        # 0.121.0: a one-PC install never made the Desktop shortcut, so the Keeper's wake opened nothing (Workshop PC,
        # one-PC test O3/O4). Without one, Windows Terminal is started directly in the home folder.
        wt = os.path.join(os.environ.get("LOCALAPPDATA", os.path.join(HOME, "AppData", "Local")),
                          "Microsoft", "WindowsApps", "wt.exe")
        if not os.path.isfile(wt):
            return {"ok": False, "error": "no terminal shortcut at the configured place (doorman_shortcut in "
                                          "lanes.conf), and no Windows Terminal to open instead"}
        # 0.126.0 (issue #24): never the home folder, which Claude Code does not keep trusted, so the window sat at
        # "Do you trust this folder?" with nobody there: a folder of Lanes' own, marked trusted once
        folder = keeper_folder()
        sc = {"target": wt, "args": '-d "%s" claude' % folder, "dir": folder}
    name = clean_name(name) or clean_name(c.get("doorman_name", DEFAULT_NAME))
    before = set(session_pids())
    windows_before = terminal_windows()
    front = ctypes.WinDLL("user32").GetForegroundWindow() if (background and os.name == "nt") else 0
    target, args = sc.get("target", ""), (sc.get("args", "") or "").strip()
    named = False
    taken = {v.get("name") for k, v in read_state().get("opened", {}).items() if int(k) in before}
    base, n = name, 1
    while name in taken:                                  # two windows never share a name
        n += 1
        name = "%s %d" % (base, n)
    m = re.search(r"(^|\s)claude(\s.*)?$", args)
    if target.lower().endswith("wt.exe") and m and name:
        # the same terminal profile and folder as the icon; only Claude's own part gets the name: any name the icon
        # carries (--remote-control "<name>") is replaced by this window's own
        head = args[:m.start()].strip()
        tail = re.sub(r'\s(?:--remote-control|--name|-n)(?=\s|$)(\s+("[^"]*"|[^-\s]\S*))?', "", m.group(2) or "")
        import connectors                                  # F-519: only what this project's list names, when it has one
        loads = connectors.for_first_message(first, ROUND_TEXT)
        cmd = '"%s" %s claude%s%s %s' % (target, head, tail, " " + loads if loads else "", name_args(name))
        if first:
            cmd += ' "%s"' % first
        hidden.Popen(cmd, cwd=sc.get("dir") or None, creationflags=DETACHED_PROCESS)
        connectors.forget_later(loads)                     # F-625: the list can hold a key; gone once it is read
        named = True
        if background:
            minimize_new(windows_before, True, front)
    else:
        os.startfile(lnk)                                 # an icon of another shape: start it exactly as it is  # window-ok: a Claude window icon, meant to be seen
    deadline = time.time() + OPEN_WAIT_S
    while time.time() < deadline:
        new = sorted(set(session_pids()) - before)
        if new:
            # a starting session shows short-lived helper processes too: wait, then take the one that stayed,
            # the earliest started when more than one did
            time.sleep(SETTLE_S)
            stayed = sorted(set(session_pids()) - before, key=lambda p: (started_at(p), p))
            if not stayed:
                continue
            pid = stayed[0]
            st = read_state()
            st.setdefault("opened", {})[str(pid)] = {"name": name if named else "", "at": time.strftime("%Y-%m-%d %H:%M")}
            write_state(st)
            minimised = minimize_new(windows_before, background, front)   # not `hidden`: the module of that name
            log("opened pid %d name %r%s" % (pid, name if named else "", ", minimised" if minimised else ""))
            return {"ok": True, "pid": pid, "name": name if named else "", "named": named,
                    "minimized": bool(minimised)}
        time.sleep(0.5)
    log("open: no new session appeared")
    return {"ok": False, "error": "the shortcut was started but no new Claude session appeared in %d s" % OPEN_WAIT_S}


# ----- close: type /exit into the session's own console -----
class KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [("bKeyDown", W.BOOL), ("wRepeatCount", W.WORD), ("wVirtualKeyCode", W.WORD),
                ("wVirtualScanCode", W.WORD), ("UnicodeChar", W.WCHAR), ("dwControlKeyState", W.DWORD)]


class INPUT_RECORD(ctypes.Structure):
    _fields_ = [("EventType", W.WORD), ("Event", KEY_EVENT_RECORD)]


def type_into(pid, text, enter=True):
    """type text (then Enter) into the console a process sits in. Run in a process of its own: it leaves its console."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = W.HANDLE
    k.FreeConsole()
    if not k.AttachConsole(pid):
        return "could not reach that session's console (error %d)" % ctypes.get_last_error()
    h = k.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)        # read+write, shared, open existing
    if h in (None, W.HANDLE(-1).value):
        return "could not open that console's input (error %d)" % ctypes.get_last_error()

    def send(chars, vk=0):
        recs = (INPUT_RECORD * (2 * len(chars)))()
        for i, ch in enumerate(chars):
            for j, down in enumerate((True, False)):
                r = recs[2 * i + j]
                r.EventType = 1                                           # KEY_EVENT
                r.Event.bKeyDown, r.Event.wRepeatCount = down, 1
                r.Event.wVirtualKeyCode, r.Event.UnicodeChar = vk, ch
        done = W.DWORD()
        return bool(k.WriteConsoleInputW(h, recs, len(recs), ctypes.byref(done))) and done.value == len(recs)

    ok = send(text)
    if ok and enter:
        time.sleep(TYPE_PAUSE_S)
        ok = send("\r", vk=0x0D)
    k.CloseHandle(h)
    k.FreeConsole()
    return "" if ok else "the keys were not taken"


def close_session(pid):
    if pid == os.getpid() or pid not in session_pids():
        return {"ok": False, "error": "process %d is not an open Claude session on this PC" % pid}
    p = hidden.run([sys.executable, os.path.abspath(__file__), "_type", str(pid)], capture_output=True, text=True,
                       creationflags=CREATE_NO_WINDOW)
    problem = (p.stdout + p.stderr).strip()
    if p.returncode != 0:
        log("close %d: %s" % (pid, problem))
        return {"ok": False, "error": problem or "could not type into that session"}
    deadline = time.time() + CLOSE_WAIT_S
    while time.time() < deadline:
        if pid not in session_pids():
            log("closed pid %d" % pid)
            return {"ok": True, "pid": pid, "closed": True}
        time.sleep(0.5)
    log("close %d: still running" % pid)
    return {"ok": False, "pid": pid, "closed": False,
            "error": "/exit was typed but the session is still there after %d s (busy, or waiting for an answer); not killed" % CLOSE_WAIT_S}


# ----- parcels: the Keeper takes what the Developer PC handed over -----
PARCEL_LOCK = threading.Lock()


def parcels_waiting():
    """how many parcels sit in the outbox without a final answer"""
    t = conf().get("transfer", "")
    box = os.path.join(expand(t), "parcels") if t else ""
    if not box or not os.path.isdir(os.path.join(box, "outbox")):
        return 0
    n = 0
    for name in os.listdir(os.path.join(box, "outbox")):
        if name.endswith(".json"):
            try:
                with open(os.path.join(box, "receipts", name), encoding="utf-8") as f:
                    if json.load(f).get("status") == "refused":
                        continue                                          # answered; the sender sends a new one
            except (OSError, ValueError):
                pass
            n += 1
    return n


def receive_parcels():
    """run parcel.py receive (one at a time) and hand back what it printed"""
    tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), "parcel.py")
    if not os.path.isfile(tool):
        return {"ok": False, "error": "parcel.py is not beside the doorman"}
    with PARCEL_LOCK:
        py = os.path.join(os.path.dirname(sys.executable), "python.exe")
        p = hidden.run([py if os.path.isfile(py) else sys.executable, tool, "receive"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=RECEIVE_WAIT_S,
                           creationflags=CREATE_NO_WINDOW)
    lines = [l for l in (p.stdout + p.stderr).splitlines() if l.strip()]
    for l in lines:
        log(l)
    return {"ok": p.returncode == 0, "lines": lines[-20:], "waiting": parcels_waiting()}


def watch_parcels():
    try:
        every = float(conf().get("parcel_watch", 0) or 0)
    except ValueError:
        every = 0
    if every <= 0:
        return
    log("watching for parcels every %d s" % every)
    if wake_on():
        log("a hand-over with a sentence or a queued job starts the Keeper's round by itself")
    looked = 0.0
    while True:
        time.sleep(every)
        try:
            took = False
            if parcels_waiting():
                receive_parcels()
                took = True
            board_due = time.time() - looked > WAKE_QUEUE_EVERY_S
            if took or board_due:
                if board_due:
                    looked = time.time()
                wake_keeper(pull=board_due)
        except Exception as e:                                             # the watcher must outlive one bad parcel
            log("parcel watcher: %r" % (e,))


# ----- the wake: a hand-over with a front-page sentence, or a queued job, starts the Keeper's round by itself -----
def wake_on():
    c = conf()

    def on(key, default):
        return c.get(key, default).strip().lower() in ("on", "yes", "true", "1")
    mode = c.get("keeper_mode", "other_pc").split("#")[0].strip()
    # two PCs: the Keeper PC's doorman wakes; one PC (0.120.0): the background upload wakes a Keeper window here
    return (on("keeper", "off") and on("keeper_wake", "on")
            and ((mode == "other_pc" and c.get("keeper_role", "developer").strip() == "keeper") or mode == "this_pc"))


def round_wanted(pull=False):
    """how many things wait for a round (keeper.py wanted): queued jobs + uploads with a sentence since the last round"""
    tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keeper.py")
    if not os.path.isfile(tool):
        return 0
    py = os.path.join(os.path.dirname(sys.executable), "python.exe")
    p = hidden.run([py if os.path.isfile(py) else sys.executable, tool, "wanted"] + (["--pull"] if pull else []),
                       capture_output=True, text=True, timeout=RECEIVE_WAIT_S, creationflags=CREATE_NO_WINDOW)
    first = (p.stdout or "").split()
    return int(first[0]) if first and first[0].isdigit() else 0


def should_ask(count, asked, now):
    """ask for a round? Nothing waits: no. Never asked, more waits than when asked, or asked long ago: yes."""
    if count <= 0:
        return False
    if not asked:
        return True
    return count > asked.get("count", 0) or now - asked.get("at", 0) > WAKE_AGAIN_S


def wake_lock_path():
    return os.path.join(STATE_DIR, "keeper-wake.lock")


def take_wake_lock():
    """True when this process may wake the Keeper now (no other wake is running). 0.124.0: each project's background
    upload wakes the Keeper when it ends; two ending in the same second each opened a window."""
    path = wake_lock_path()
    os.makedirs(STATE_DIR, exist_ok=True)
    try:
        if time.time() - os.path.getmtime(path) > WAKE_LOCK_S:
            os.remove(path)
    except OSError:
        pass
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return False
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True


def drop_wake_lock():
    try:
        os.remove(wake_lock_path())
    except OSError:
        pass


def wake_keeper(pull=False):
    """when a round is wanted: type the round into the window the doorman opened, or open one that starts with it.
    A window opened by hand is never typed into: a person may be typing there. One wake at a time (0.124.0)."""
    if not wake_on():
        return {"ok": True, "asked": False, "why": "off"}
    if not take_wake_lock():
        return {"ok": True, "asked": False, "why": "another wake is running"}
    try:
        return wake_locked(pull)
    finally:
        drop_wake_lock()


def wake_locked(pull):
    try:                                                           # the full scan goes first (0.110.0): no round beside it
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import scan_priority
        if scan_priority.holding_line():
            return {"ok": True, "asked": False, "why": "the full scan is running"}
    except Exception:  # noqa: BLE001
        pass
    count = round_wanted(pull)
    st = read_state()
    if count <= 0:
        if st.pop("round_asked", None) is not None:
            write_state(st)
        return {"ok": True, "asked": False, "count": 0}
    if not should_ask(count, st.get("round_asked"), time.time()):
        return {"ok": True, "asked": False, "count": count}
    mine = [s for s in list_sessions() if s["by_doorman"]]
    asked = st.get("round_asked") or {}
    if mine and asked and time.time() - asked.get("at", 0) < ASK_SETTLE_S:
        # 0.124.0: the window was asked a moment ago and may still be starting; its round lists what came since
        return {"ok": True, "asked": False, "count": count, "why": "a round was asked for a moment ago"}
    if mine:
        p = hidden.run([sys.executable, os.path.abspath(__file__), "_type", str(mine[0]["pid"]), "round"],
                           capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        ok, how = p.returncode == 0, "typed the round into pid %d" % mine[0]["pid"]
        if not ok:
            how = "could not type the round into pid %d: %s" % (mine[0]["pid"], (p.stdout + p.stderr).strip())
    else:
        one_pc = conf().get("keeper_mode", "other_pc").split("#")[0].strip() == "this_pc"
        # 0.134.0: behind the game, on the taskbar (Tefa 2026-12-10, in the headset: "the keeper window has to open
        # on the background, or even the taskbar")
        r = open_session("Keeper" if one_pc else "", first=ROUND_TEXT, background=True)   # keeper.LOCAL_SESSION_NAME
        ok = bool(r.get("ok"))
        how = "opened pid %s with the round" % r.get("pid") if ok else "could not open a window: %s" % r.get("error")
    log("wake: %d thing(s) wait for a round; %s" % (count, how))
    if ok:
        st = read_state()
        st["round_asked"] = {"at": time.time(), "count": count}
        write_state(st)
    return {"ok": ok, "asked": ok, "count": count, "how": how}


# ----- the doorman itself -----
def machine():
    c = conf()
    return {"machine": c.get("machine_name", ""), "role": c.get("role", "")}


def own_private_address():
    c = conf().get("doorman_bind", "")
    if c:
        return c
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if info[4][0].startswith(PRIVATE_LINK_PREFIX):
                return info[4][0]
    except OSError:
        pass
    return ""


BODY_MAX = 65536                        # its own requests are a few dozen characters


class Door(BaseHTTPRequestHandler):
    server_version = "doorman"

    def log_message(self, *a):
        pass

    def answer(self, code, body):
        data = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def from_a_program(self, who):
        """F-630: the right PC is not enough. A web page open in a browser there can send requests too, and the address
        is then on the list. A browser always says where a request comes from (Origin, Referer, Sec-Fetch-Site) and
        cannot send application/json to another place without asking first; the other PC's doorman.py does neither."""
        page = [h for h in ("Origin", "Referer", "Sec-Fetch-Site") if self.headers.get(h)]
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if not page and (self.command != "POST" or kind == "application/json"):
            return True
        log("REFUSED a request that comes from a web page or is not the doorman's own (%s), caller %s"
            % (", ".join(page) or "wrong kind", who))
        self.answer(403, {"ok": False, "error": "only the other PC's doorman is answered, never a web page"})
        return False

    def allowed(self):
        allow = [a.strip() for a in conf().get("doorman_allow", "").split(",") if a.strip()]
        who = self.client_address[0]
        if who in allow:
            return self.from_a_program(who)
        log("REFUSED a caller that is not on the list: " + who)
        self.answer(403, {"ok": False, "error": "not on the doorman's list"})
        return False

    def do_GET(self):
        if not self.allowed():
            return
        if self.path == "/status":
            self.answer(200, dict(machine(), ok=True, sessions=len(session_pids()),
                                  parcels_waiting=parcels_waiting()))
        elif self.path == "/list":
            self.answer(200, {"ok": True, "sessions": list_sessions()})
        else:
            self.answer(404, {"ok": False, "error": "unknown"})

    def do_POST(self):
        if not self.allowed():
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size) or b"{}") if 0 <= size <= BODY_MAX else {}
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        if self.path == "/open":
            self.answer(200, open_session(str(body.get("name", ""))))
        elif self.path == "/receive":
            self.answer(200, receive_parcels())
        elif self.path == "/close":
            try:
                self.answer(200, close_session(int(body.get("pid"))))
            except (TypeError, ValueError):
                self.answer(400, {"ok": False, "error": "close needs a process number"})
        else:
            self.answer(404, {"ok": False, "error": "unknown"})


def serve():
    hidden.ensure_console()             # 0.125.1: an old Startup shortcut (pythonw) hands over to a hidden console
    addr = own_private_address()
    if not addr:
        print("doorman: this PC has no private-link address (100.x); set doorman_bind in lanes.conf")
        return 1
    if not conf().get("doorman_allow"):
        print("doorman: doorman_allow is not set in lanes.conf; it would answer nobody")
        return 1
    try:
        srv = ThreadingHTTPServer((addr, port()), Door)
    except OSError as e:
        print("doorman: could not listen (%s); is one already running?" % e)
        return 1
    log("listening on the private link, port %d" % port())
    threading.Thread(target=watch_parcels, daemon=True).start()
    print("doorman: listening on the private link, port %d" % port())
    srv.serve_forever()


# ----- install on the PC that is reached -----
def startup_lnk():
    return os.path.join(os.environ.get("APPDATA", HOME), "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
                        STARTUP_LNK)


def pythonw():
    cand = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return cand if os.path.isfile(cand) else sys.executable


def install():
    lnk, me = startup_lnk(), os.path.abspath(__file__)
    # 0.125.1: the shortcut runs hidden.py launch, which starts the doorman under a hidden console
    if not hidden.startup_shortcut(lnk, me, ["serve"], "Lanes doorman"):
        print("doorman: could not make the Startup shortcut")
        return 1
    hidden.background([me, "serve"])
    print("doorman: starts at every logon from now on, and is started now.")
    have = hidden.run(["netsh", "advfirewall", "firewall", "show", "rule", "name=" + FIREWALL_RULE],
                          capture_output=True, creationflags=CREATE_NO_WINDOW).returncode == 0
    if have:
        print("The firewall rule is in already; nothing else to do.")
        return 0
    print("ONE step needs an administrator window (it lets the other PC through the firewall, private link only):")
    print('  netsh advfirewall firewall add rule name="%s" dir=in action=allow '
          'protocol=TCP localport=%d remoteip=%s' % (FIREWALL_RULE, port(), PRIVATE_LINK_RANGE))
    return 0


def uninstall():
    try:
        os.remove(startup_lnk())
    except OSError:
        pass
    # only python programs are looked at, so the search never matches (and stops) the program doing the searching
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and "
          "$_.CommandLine -like '*doorman.py*serve*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    hidden.run(["powershell", "-NoProfile", "-Command", ps], creationflags=CREATE_NO_WINDOW)
    print("doorman: Startup shortcut removed and the doorman stopped. The firewall rule stays until removed by hand.")
    return 0


# ----- the caller's side -----
def call(path, body=None):
    peer = conf().get("doorman_peer", "")
    if not peer:
        return {"ok": False, "error": "doorman_peer is not set in lanes.conf (the other PC's private-link address)"}
    url = "http://%s:%d%s" % (peer, port(), path)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    wait = HTTP_TIMEOUT_S + {"/open": OPEN_WAIT_S + SETTLE_S, "/close": CLOSE_WAIT_S,
                             "/receive": RECEIVE_WAIT_S}.get(path, 0)
    try:
        with urllib.request.urlopen(req, timeout=wait) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except ValueError:
            return {"ok": False, "error": "the doorman answered %d" % e.code}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "unreachable": True, "error": "the other PC's doorman did not answer (%s)" %
                getattr(e, "reason", e)}


def show_list(r):
    if not r.get("ok"):
        print("doorman: " + r.get("error", "failed"))
        return 1
    if not r["sessions"]:
        print("no Claude session is open there")
    for s in r["sessions"]:
        print("  pid %-6d started %s  %s" % (s["pid"], s["started"] or "?", s["name"] or "(opened by hand)"))
    return 0


def main(argv):
    local = "--local" in argv
    argv = [a for a in argv if a != "--local"]
    verb = argv[0] if argv else ""
    if verb == "_type":                                   # the helper close_session starts; not for people
        problem = type_into(int(argv[1]), TYPED.get(argv[2] if len(argv) > 2 else "exit", EXIT_TEXT))
        if problem:
            print(problem)
        return 1 if problem else 0
    if verb == "serve":
        return serve() or 0
    if verb == "install":
        return install()
    if verb == "uninstall":
        return uninstall()
    if verb == "status":
        r = call("/status")
        if not r.get("ok"):
            print("doorman: " + r.get("error", "failed"))
            return 1
        print("doorman: %s (%s) is there, %d Claude session(s) open" % (r.get("machine"), r.get("role"), r["sessions"]))
        return 0
    if verb == "list":
        return show_list({"ok": True, "sessions": list_sessions()} if local else call("/list"))
    if verb == "open":
        name = " ".join(argv[1:])
        r = open_session(name) if local else call("/open", {"name": name})
        print("doorman: opened a session, pid %d%s" % (r["pid"], ", named '%s'" % r["name"] if r.get("name") else "")
              if r.get("ok") else "doorman: " + r.get("error", "failed"))
        return 0 if r.get("ok") else 1
    if verb == "close" and len(argv) > 1 and argv[1].isdigit():
        r = close_session(int(argv[1])) if local else call("/close", {"pid": int(argv[1])})
        # 0.119.0: without --local the OTHER PC is asked; its "not an open Claude session" read as a refusal here
        where = "this PC" if local else "the other PC (add --local for a window on this PC)"
        print("doorman: session %s closed on %s" % (argv[1], where) if r.get("ok")
              else "doorman: asked %s: %s" % (where, r.get("error", "failed")))
        return 0 if r.get("ok") else 1
    if verb == "receive":
        r = call("/receive", {})
        print("\n".join(r.get("lines") or [r.get("error", "nothing came back")]))
        return 0 if r.get("ok") else 1
    if verb == "ensure":
        r = call("/status")
        if not r.get("ok"):
            print("LINK: the other PC is not reachable (%s). Carry on; hand-overs wait." % r.get("error", "?"))
            return 1
        own = [s for s in call("/list").get("sessions", []) if s.get("by_doorman")]
        if own:
            print("LINK: %s is there, its link window is open (%d session(s) in all)." % (r.get("machine"), r["sessions"]))
            return 0
        o = call("/open", {"name": ""})
        print("LINK: %s had no link window open; opened one (pid %s)." % (r.get("machine"), o.get("pid")) if o.get("ok")
              else "LINK: %s is there but a session could not be opened (%s)." % (r.get("machine"), o.get("error")))
        return 0 if o.get("ok") else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
