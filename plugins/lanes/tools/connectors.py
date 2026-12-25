#!/usr/bin/env python3
"""connectors.py - what each Claude window loads, and a word when memory runs short (F-519, 0.138.1).

Every Claude window starts its own copy of every connector (MCP server) set up on the PC, also the ones its job never
uses. Measured on the Build PC, 2026-12-23: 12 connectors, about 33 programs and 0.75 GB a window; nine windows held
about 9 GB. Two things here:

  * a list per project, for the windows Lanes opens itself (/lanes:next, full auto, the Keeper's round):
        connectors_<project> = game-bridge, x64dbg        only these are loaded in a window for that project
        connectors_keeper = none                          the Keeper's window loads none
    No line = every connector, as before. A window you open yourself always has them all. In a window with a list,
    another connector is one `claude` away: open an ordinary window.
  * a line at the start of a window when less than low_memory_gb (4) of real memory is free; low_memory_gb = 0 = never.

    connectors.py brief             the memory line, or nothing
    connectors.py show [project]    what this PC has, and what a window for that project would load
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(HOME, ".claude", "lanes")
CLAUDE_JSON = os.environ.get("LANES_CLAUDE_JSON") or os.path.join(HOME, ".claude.json")
LOW_GB = 4.0
READ_BY_S = 120.0         # a window has read its list by then: the file, which can hold keys, goes away again
WINDOW_GB = 1.0           # what one more window takes with every connector loaded (measured 2026-12-23)


def conf():
    """every `key = value` of lanes.conf as written"""
    path = os.environ.get("LANES_CONFIG") or os.path.join(HOME, ".claude", "lanes.conf")
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"\s*([\w.-]+)\s*=\s*(.*?)\s*(?:\s#.*)?$", line)
                if m:
                    out[m.group(1).lower()] = m.group(2).strip().strip('"')
    except OSError:
        pass
    return out


def have():
    """{name: how it is started} of the connectors set up for this person on this PC"""
    try:
        with open(CLAUDE_JSON, encoding="utf-8") as f:
            return json.load(f).get("mcpServers") or {}
    except (OSError, ValueError):
        return {}


def wanted(project):
    """the names on the project's list; None = no list, so everything"""
    line = conf().get("connectors_" + (project or "").lower())
    if not project or line is None or line.lower() in ("", "all"):
        return None
    return [] if line.lower() == "none" else [n for n in re.split(r"[,\s]+", line) if n]


def project_of(text):
    """the project a hand-on prompt is about: the one with a list that its first lines name first"""
    head = "\n".join((text or "").splitlines()[:15]).lower()
    names = [k[len("connectors_"):] for k in conf() if k.startswith("connectors_")]
    found = sorted((head.index(n), -len(n), n) for n in names if n in head)
    return found[0][2] if found else ""


def window_args(project):
    """what is added to `claude` so that a window for this project loads only its list ("" = everything)"""
    names = wanted(project)
    if names is None:
        return ""
    all_, args = have(), "--strict-mcp-config"
    chosen = {n: all_[n] for n in names if n in all_}
    if names and not chosen:
        return ""                                  # a list that names nothing this PC has: better everything than none
    if chosen:
        # the same details ~/.claude.json holds, in the same private folder; written anew for every window
        folder = os.path.join(STATE_DIR, "connectors")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, re.sub(r"[^\w.-]", "_", project) + ".json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": chosen}, f)
        args = '--mcp-config "%s" %s' % (path, args)
    return args


def forget(path=""):
    """take a window's list away once it has been read (F-625: a connector's key stands in it as plain text); without a
    path, every one old enough"""
    folder = os.path.join(STATE_DIR, "connectors")
    try:
        found = [path] if path else [os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".json")]
    except OSError:
        return
    for p in found:
        try:
            if path or time.time() - os.path.getmtime(p) > READ_BY_S:
                os.remove(p)
        except OSError:
            pass


def forget_later(args, seconds=READ_BY_S):
    """the window started with these args reads its list in its first seconds: take the file away after that, unseen"""
    m = re.search(r'--mcp-config "([^"]+)"', args or "")
    if m:
        import hidden
        hidden.Popen([sys.executable, os.path.abspath(__file__), "forget", m.group(1), str(seconds)],
                     creationflags=0x00000008 if os.name == "nt" else 0)          # detached: it outlives this program


def for_first_message(first, round_text=""):
    """window_args for the window that will get this first message (the Keeper's round, or a hand-on prompt)"""
    try:
        if first and first == round_text:
            return window_args("keeper")
        if not first:
            return ""
        import handon
        with open(handon.first_message_path(first), encoding="utf-8", errors="replace") as f:
            return window_args(project_of(f.read()))
    except Exception:  # noqa: BLE001 - a window that opens with everything is always right
        return ""


def free_gb():
    """real memory free, GB (None = cannot be told)"""
    if os.environ.get("LANES_FREE_GB"):
        return float(os.environ["LANES_FREE_GB"])
    try:
        if os.name != "nt":
            with open("/proc/meminfo", encoding="ascii") as f:
                return int(re.search(r"MemAvailable:\s+(\d+)", f.read()).group(1)) / 2**20
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e")]
        s = Status(size=ctypes.sizeof(Status))
        return s.free / 2**30 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
    except Exception:  # noqa: BLE001
        return None


def windows():
    try:
        import doorman
        return len(doorman.session_pids())
    except Exception:  # noqa: BLE001
        return 0


def brief():
    forget()                          # lists that earlier windows have read by now
    try:
        low = float(conf().get("low_memory_gb", LOW_GB))
    except ValueError:
        low = LOW_GB
    free = free_gb()
    if not low or free is None or free >= low:
        return ""
    n = windows()
    return ("MEMORY: only %.1f GB of this PC's memory is free%s. Each Claude window takes about %.0f GB with its "
            "connectors; say in the first reply that closing a finished window (or a maker such as ComfyUI) helps, and "
            "start nothing heavy until it is freed (F-519)."
            % (free, " with %d Claude windows open" % n if n else "", WINDOW_GB))


def main(argv):
    try:
        import lanes_common
        lanes_common.utf8_console()
    except ImportError:
        pass
    if argv[:1] == ["brief"]:
        line = brief()
        if line:
            print(line)
        return 0
    if argv[:1] == ["show"]:
        print("connectors on this PC: %s" % (", ".join(sorted(have())) or "none"))
        for k, v in sorted(conf().items()):
            if k.startswith("connectors_") and (len(argv) < 2 or k == "connectors_" + argv[1].lower()):
                missing = [n for n in wanted(k[len("connectors_"):]) or [] if n not in have()]
                print("%s: %s%s" % (k[len("connectors_"):], v, " (not on this PC: %s)" % ", ".join(missing) if missing else ""))
        return 0
    if argv[:1] == ["forget"] and len(argv) > 1:              # started by forget_later; only ever a list of our own
        path = os.path.abspath(argv[1])
        if os.path.dirname(path) != os.path.abspath(os.path.join(STATE_DIR, "connectors")):
            return 2
        time.sleep(min(600.0, float(argv[2])) if len(argv) > 2 else 0)
        forget(path)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
