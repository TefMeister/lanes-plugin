#!/usr/bin/env python3
"""installed.py - which of our own apps each PC has, so one PC knows what the other already has (0.65.0, 2026-10-14).

Why: Hand Freeze was installed and tested on one PC, and the other PC never found out. Its reminder to install it
was still open a day later, and a session there planned work around it as if it were missing. The maintainer asked
for "knowledge sharing" between the PCs so that cannot happen again.

    python installed.py record <app> <release>   note that THIS PC now has <app> at <release> (install tools call it)
    python installed.py scan                     look at this PC, and update its note if anything changed
    python installed.py brief                    scan, then one line per difference with the other PCs; silent if none
    python installed.py list                     every PC's apps, read from GitHub's copy of the board

WHERE: <board>/installed/<PC name>.json, one file per PC, so two PCs can never write the same file. The PC name comes
from machine-name.py (PC1, PC2 or a name the person chose), never the computer's real name. Other PCs' notes are read
from origin/main, after a quick fetch, because a note written elsewhere arrives only through git.

It saves its own note (0.135.2, F-141): one commit of that one file, then uploaded. Until then it never committed,
and on a one-PC setup nothing else did, so every session there ended NOT SAVED for it. Exit 0 always for brief/scan (a start-up check must never be why a session opens with an error).

APPS it can find by itself (scan): Hand Freeze, VR Bench, Window View, Hand Poser, Grip Zones, Holster Zones, Gun
Poser, Animation & Timing. A new app of ours adds one line to APPS.
Tests set LANES_BOARD, LANES_CONFIG, LANES_HANDFREEZE_DIR, LANES_VRBENCH_LAYER_DIR and LANES_INSTALLED_NO_SIM.
"""
import datetime
import json
import os
import subprocess
import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import gitsave  # noqa: E402
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
LOCALAPPDATA = os.environ.get("LOCALAPPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Local"))
FOLDER = "installed"
FETCH_TIMEOUT_S = 8


def handfreeze_found():
    d = os.environ.get("LANES_HANDFREEZE_DIR") or os.path.join(LOCALAPPDATA, "Programs", "HandFreeze")
    if not os.path.isfile(os.path.join(d, "HandFreeze.exe")):
        return None
    try:
        with open(os.path.join(d, "lanes-release.txt"), encoding="utf-8") as f:
            return f.read().strip() or "release unknown"
    except OSError:
        return "release unknown"


def vrbench_found():
    """VR Bench's layer (0.74.0), where its install.ps1 put it"""
    d = os.environ.get("LANES_VRBENCH_LAYER_DIR") or os.path.join(LOCALAPPDATA, "Programs", "VRBench")
    if not any(os.path.isfile(os.path.join(d, f)) for f in ("vrbench_layer.dll", "vrbench_layer32.dll")):
        return None
    try:
        with open(os.path.join(d, "lanes-release.txt"), encoding="utf-8") as f:
            return f.read().strip() or "release unknown"
    except OSError:
        return "release unknown"


def app_found(folder, exe):
    """an app of ours that ours.py (0.93.0) or its own install.ps1 put in %LOCALAPPDATA%\\Programs\\<folder>"""
    def find():
        d = os.path.join(os.environ.get("LANES_OURS_APPS") or os.path.join(LOCALAPPDATA, "Programs"), folder)
        if not os.path.isfile(os.path.join(d, exe)):
            return None
        try:
            with open(os.path.join(d, "lanes-release.txt"), encoding="utf-8") as f:
                return f.read().strip() or "release unknown"
        except OSError:
            return judged_by_hand(folder, os.path.join(d, exe)) or "release unknown"
    return find


def judged_by_hand(folder, program_file):
    """F-495 (0.137.6): an app installed from its own download has no Lanes note; the update check (ours.py) judges
    its release from the program file's date and notes it for this file and size. A changed file = no answer."""
    p = os.path.join(os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes"),
                     "by-hand-releases.json")
    try:
        rec = json.load(open(p, encoding="utf-8")).get(folder) or {}
        st = os.stat(program_file)
        if rec.get("release") and rec.get("mtime") == int(st.st_mtime) and rec.get("size") == st.st_size:
            return rec["release"]
    except (OSError, ValueError, AttributeError):
        pass
    return None


def simulator_found():
    """the OpenXR Simulator: EVERY copy on this PC and which one games are pointed at (0.137.1, F-419: the Workshop's
    note named one old copy while a newer one sat unused on another drive). No folder names: the note goes to GitHub."""
    if os.environ.get("LANES_INSTALLED_NO_SIM"):     # tests: this PC's own copies must not turn up in a fixture
        return None
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("openxr_sim", os.path.join(HERE, "openxr-sim.py"))
        sim = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sim)
        copies, active = sim.find_copies(), sim.active_folder()
    except Exception:  # noqa: BLE001  a start-up check must never fail on this
        return None
    if not copies:
        return None

    def name(c):
        src, tag = sim.marker(c)
        return ("%s %s" % (src, tag)).strip() if tag else "release unknown"
    if len({name(c) for c in copies}) == 1:
        return name(copies[0])      # one copy, or several of the same release: nothing to tell apart
    used = [name(c) for c in copies if sim.same_folder(c, active)]
    return "%d copies: %s; games are pointed at %s" % (
        len(copies), " + ".join(name(c) for c in copies), used[0] if used else "none of them (a real headset)")


# app name -> how to find it on this PC (returns the release, or None when absent)
APPS = {"Hand Freeze": handfreeze_found, "VR Bench": vrbench_found, "OpenXR Simulator": simulator_found,
        "Window View": app_found("WindowView", "WindowView.exe"), "Hand Poser": app_found("HandPoser", "HandPoser.exe"),
        "Grip Zones": app_found("GripZones", "GripZones.exe"),
        "Holster Zones": app_found("HolsterZones", "HolsterZones.exe"),
        "Weapon Poser": app_found("GunPoser", "GunPoser.exe"),   # Gun Poser until 2026-12-08 (F-444)
        "PCVR Performance Optimizer": app_found("TheOptimizer", "TheOptimizer.exe"),
        "Animation & Timing": app_found("AnimTiming", "AnimTiming.exe")}


def conf_files():
    if os.environ.get("LANES_CONFIG"):
        return [os.environ["LANES_CONFIG"]]
    return [os.path.expanduser("~/.claude/lanes.conf"), os.path.expanduser("~/.config/lanes/lanes.conf")]


def board():
    if os.environ.get("LANES_BOARD"):
        return os.environ["LANES_BOARD"]
    for c in conf_files():
        try:
            for line in open(c, encoding="utf-8"):
                k, _, v = line.partition("=")
                if k.strip() == "board" and v.strip():
                    return v.split(" #")[0].strip().strip('"')
        except OSError:
            pass
    return None


def pc_name():
    try:
        r = hidden.run([sys.executable, os.path.join(HERE, "machine-name.py")], capture_output=True, text=True,
                           timeout=FETCH_TIMEOUT_S)
        name = "".join(ch for ch in r.stdout.strip() if ch.isalnum() or ch in "._-")
        return name or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def git(b, *args, timeout=FETCH_TIMEOUT_S):
    try:
        return hidden.run(["git", "-C", b, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def mine_path(b, me):
    return os.path.join(b, FOLDER, me + ".json")


def read_mine(b, me):
    try:
        with open(mine_path(b, me), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_mine(b, me, data):
    os.makedirs(os.path.join(b, FOLDER), exist_ok=True)
    with open(mine_path(b, me), "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    save_note(b, me)


def save_note(b, me):
    """commit this PC's note alone (no other session's edit is swept in), then level with GitHub and upload; quiet when
    it fails (the close-out box still names the file then)"""
    rel = "%s/%s.json" % (FOLDER, me)
    return gitsave.save(b, [rel], "installed: %s app note" % me)[0] == "pushed"


def record(b, me, app, release):
    data = read_mine(b, me)
    if data.get(app, {}).get("release") == release:
        return False
    data[app] = {"release": release, "since": datetime.date.today().isoformat()}
    write_mine(b, me, data)
    return True


# F-495 (0.145.2): an app that got a new name stayed on the note under the old one, "release unknown", for ever
RENAMED = {"Gun Poser": "Weapon Poser", "The Optimizer": "PCVR Performance Optimizer"}


def scan(b, me):
    data, changed = read_mine(b, me), False
    for old in [n for n in data if n in RENAMED]:
        del data[old]
        changed = True
    for app, find in APPS.items():
        rel = find()
        if rel is None and app in data:
            del data[app]
            changed = True
        elif rel is not None and data.get(app, {}).get("release") != rel:
            # keep a known release rather than overwrite it with "release unknown"
            if not (rel == "release unknown" and data.get(app, {}).get("release")):
                data[app] = {"release": rel, "since": datetime.date.today().isoformat()}
                changed = True
    if changed:
        write_mine(b, me, data)
    return changed


def others(b, me):
    """{pc: {app: {...}}} for every OTHER pc, from origin/main (falls back to this disk if there is no remote)."""
    git(b, "fetch", "-q", "--no-write-fetch-head", "origin", "main")
    r = git(b, "rev-parse", "--verify", "-q", "origin/main")
    ref = "origin/main" if r and r.returncode == 0 else "HEAD"
    r = git(b, "ls-tree", "--name-only", f"{ref}:{FOLDER}")
    names = [n for n in (r.stdout.split() if r and r.returncode == 0 else []) if n.endswith(".json")]
    out = {}
    for n in names:
        pc = n[:-5]
        if pc == me:
            continue
        s = git(b, "show", f"{ref}:{FOLDER}/{n}")
        try:
            out[pc] = json.loads(s.stdout) if s and s.returncode == 0 else {}
        except ValueError:
            out[pc] = {}
    return out


def brief(b, me):
    scan(b, me)
    mine = read_mine(b, me)
    lines = []
    for pc, apps in sorted(others(b, me).items()):
        for app, info in sorted(apps.items()):
            if app in RENAMED and RENAMED[app] in apps:
                continue
            app = RENAMED.get(app, app)
            rel = info.get("release", "?")
            have = mine.get(app, {}).get("release")
            if have is None:
                lines.append(f"{pc} has {app} ({rel}, since {info.get('since', '?')}); this PC does not.")
            elif app == "OpenXR Simulator":
                pass    # each PC keeps its own copies; several copies on one PC are flagged below, not compared
            elif have != rel and "unknown" not in (have + rel):
                lines.append(f"{app}: {pc} has {rel}, this PC has {have}.")
    sim = mine.get("OpenXR Simulator", {}).get("release", "")
    if " copies: " in sim:
        print("OPENXR SIMULATOR: this PC has %s. One copy is enough: `openxr-sim.py status` names the folders, "
              "`openxr-sim.py install` brings every copy up to date." % sim)
    if lines:
        print("OUR APPS ON YOUR OTHER PCs (installed.py; their own notes, so trust them over older reminders):")
        for line in lines:
            print("  " + line)
    if scan_note_unsaved(b, me):
        print(f"This PC's app note ({FOLDER}/{me}.json) changed and could not be saved by itself: it goes up with the "
              "board at the end of the session.")


def scan_note_unsaved(b, me):
    r = git(b, "status", "--porcelain", "--", f"{FOLDER}/{me}.json")
    return bool(r and r.stdout.strip())


def main(argv):
    if not argv or argv[0] not in ("record", "scan", "brief", "list"):
        print(__doc__)
        return 1
    b, me = board(), pc_name()
    if not b or not os.path.isdir(b) or not me:
        if argv[0] in ("record", "list"):
            print("No board or no PC name set up, so there is nowhere to keep the note.")
        return 0
    cmd = argv[0]
    if cmd == "record":
        if len(argv) < 3:
            print("record needs an app and a release")
            return 1
        if record(b, me, argv[1], argv[2]):
            print(f"Noted for the other PCs: {me} has {argv[1]} {argv[2]} (saved on the board).")
        return 0
    if cmd == "scan":
        scan(b, me)
        return 0
    if cmd == "brief":
        try:
            brief(b, me)
        except Exception:  # a start-up check stays silent rather than break the session
            pass
        return 0
    allpcs = others(b, me)
    allpcs[me + " (this PC)"] = read_mine(b, me)
    for pc, apps in sorted(allpcs.items()):
        print(pc + ": " + (", ".join(f"{a} {i.get('release', '?')}" for a, i in sorted(apps.items())) or "none"))
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
