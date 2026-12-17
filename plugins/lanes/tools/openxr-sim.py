#!/usr/bin/env python3
"""openxr-sim.py - download the OpenXR Simulator, a headset you do not need to own (0.73.0, 2026-10-16, asked for by
the maintainer: "an option to download elliotttate openxr simulator, if it's not already, on the first install or the
next update").

The OpenXR Simulator is an OpenXR runtime that shows a VR game's two eyes in a desktop window, with the head and the
controllers moved by mouse, keyboard or small command files. With it, VR work can be built and checked on a PC with no
headset plugged in. Two public sources, both free:

  original  https://github.com/elliotttate/OpenXR-Simulator   by elliotttate, who wrote it (64-bit games)
  fork      https://github.com/webhead2oo9/OpenXR-Simulator   webhead2oo9's fork: adds a 32-bit runtime for 32-bit
            games, command files for the controllers' poses, trigger and A button, screenshots, and a helper for
            Claude Code (an MCP server)

    python openxr-sim.py status [--json]          on this PC or not, where, which release, and whether a newer one is out
    python openxr-sim.py install [--fork] [--bench] [--to FOLDER]
                                                  download the newest release into FOLDER (default: the folder it is
                                                  already in, else %LOCALAPPDATA%\\Programs\\OpenXR-Simulator); the same
                                                  command updates it. --bench (0.74.0) then installs VR Bench too
                                                  (tools/vrbench/vrbench.py install), the layer that plays a VR game
                                                  for you through the simulator; `status --json` carries its status
    python openxr-sim.py decline                  remember that the person said no, so the offer is not repeated

Exit 0 = done or nothing to do, 1 = could not (the reason is printed), 2 = not applicable here (not Windows).

WHAT INSTALL DOES, AND DOES NOT
  Fetches the newest release from GitHub's API (no sign-in), downloads its zip into a fresh temporary folder, checks
  it against the release's own SHA-256 file when there is one, and unpacks it into the folder. It does NOT switch the
  simulator on: that would change which runtime EVERY OpenXR game on the PC uses. To use it for one game, point that
  game's mod at the simulator's json (for example a runtime_json setting); to use it for every game, run the
  "Activate Simulator" script in its folder (Windows asks for approval), and "Deactivate Simulator" to go back to the
  headset. It refuses to update while a game has the simulator loaded, because Windows will not replace it then.

FINDING A COPY: the folder named by `openxr_sim =` in lanes.conf, the default folder, and any OpenXR runtime registered
in Windows whose file name is openxr_simulator*.json. EVERY copy found is reported, and `install` without --to updates
every one, each from its own source (0.105.2): name the copy your games use in `openxr_sim =`, or it may go unseen.
`-h` / `--help` anywhere prints this and changes nothing. The release is read from lanes-release.txt beside it (written by
install); a copy installed by hand has no release on record and is reported as "release unknown".

Tests set LANES_OPENXRSIM_DIR (the default folder), LANES_OPENXRSIM_OFFLINE=1 (status without asking GitHub), LANES_OPENXRSIM_RELEASE (a JSON file standing in for GitHub's
answer), LANES_OPENXRSIM_NOREG=1 (skip the registry), LANES_STATE_DIR and LANES_CONFIG, so no network is needed.
"""
import glob
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

SOURCES = {"original": "elliotttate/OpenXR-Simulator", "fork": "webhead2oo9/OpenXR-Simulator"}
NET_TIMEOUT_S = 60
HOME = os.path.expanduser("~")
LOCALAPPDATA = os.environ.get("LOCALAPPDATA", os.path.join(HOME, "AppData", "Local"))
DEFAULT_DIR = os.environ.get("LANES_OPENXRSIM_DIR") or os.path.join(LOCALAPPDATA, "Programs", "OpenXR-Simulator")
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(HOME, ".claude", "lanes")
STATE_FILE = os.path.join(STATE_DIR, "openxr-sim-state.json")
MARKER = "lanes-release.txt"           # "<source> <tag>"
DLL64, DLL32 = "openxr_simulator.dll", "openxr_simulator-32.dll"


def conf_files():
    if os.environ.get("LANES_CONFIG"):
        return [os.environ["LANES_CONFIG"]]
    return [os.path.join(HOME, ".claude", "lanes.conf"), os.path.join(HOME, ".config", "lanes", "lanes.conf")]


def conf_folder():
    for c in conf_files():
        try:
            for line in open(c, encoding="utf-8"):
                k, _, v = line.partition("=")
                if k.strip() == "openxr_sim" and v.strip():
                    return os.path.expandvars(v.split(" #")[0].strip().strip('"'))
        except OSError:
            pass
    return None


def registered_folders():
    """folders of OpenXR runtimes registered in Windows whose json is the simulator's"""
    if os.environ.get("LANES_OPENXRSIM_NOREG") or sys.platform != "win32":
        return []
    import winreg
    out = []
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                k = winreg.OpenKey(hive, r"SOFTWARE\Khronos\OpenXR\1\AvailableRuntimes", 0, winreg.KEY_READ | view)
            except OSError:
                continue
            i = 0
            while True:
                try:
                    name = winreg.EnumValue(k, i)[0]
                except OSError:
                    break
                i += 1
                if os.path.basename(name).lower().startswith("openxr_simulator") and os.path.isfile(name):
                    out.append(os.path.dirname(name))
    return out


# F-419 (0.137.1): the Workshop had an old copy where Lanes looks and a newer one on D: that nothing pointed at; games
# ran the old one and one froze after a frame (2026-12-12). So: which copy every game is pointed at is read from
# Windows, and a quick look a few folders deep on every drive finds copies nothing points at.
SEARCH_BUDGET_S = 3.0      # the look for stray copies never takes longer than this
SEARCH_DEPTH = 3           # ... and never goes deeper than this many folders below a drive
SEARCH_KEEP_H = 24         # ... and its answer is kept this long
SEARCH_SKIP = {"windows", "$recycle.bin", "system volume information", "programdata", "node_modules", ".git",
               "steamapps", "winsxs"}


def active_folder():
    """the folder of the simulator every OpenXR game on this PC is pointed at now (the XR_RUNTIME_JSON setting, else
    Windows' active runtime), or None when games are pointed at a real headset's runtime"""
    names = [os.environ.get("LANES_OPENXRSIM_ACTIVE") or os.environ.get("XR_RUNTIME_JSON") or ""]
    if not os.environ.get("LANES_OPENXRSIM_NOREG") and sys.platform == "win32":
        import winreg
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Khronos\OpenXR\1", 0,
                               winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
            names.append(str(winreg.QueryValueEx(k, "ActiveRuntime")[0]))
        except OSError:
            pass
    for name in names:
        if name and os.path.basename(name).lower().startswith("openxr_simulator") and os.path.isfile(name):
            return os.path.normpath(os.path.dirname(name))
    return None


def search_roots():
    named = os.environ.get("LANES_OPENXRSIM_SEARCH")
    if named is not None:
        return [r for r in named.split(os.pathsep) if r]
    if os.environ.get("LANES_OPENXRSIM_NOREG") or sys.platform != "win32":
        return []
    return [f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.isdir(f"{c}:\\")]


def stray_folders():
    """folders holding the simulator that nothing names: a quick look a few folders deep, kept for a day"""
    import time
    roots = search_roots()
    st = load_state()
    kept = st.get("strays") or {}
    if kept.get("roots") == roots and time.time() - float(kept.get("at", 0)) < SEARCH_KEEP_H * 3600:
        return [d for d in kept.get("found", []) if os.path.isfile(os.path.join(d, DLL64)) and ".before-" not in d]
    end, found, level = time.time() + SEARCH_BUDGET_S, [], list(roots)
    for _depth in range(SEARCH_DEPTH + 1):
        nxt = []
        for d in level:
            if time.time() > end:
                break
            try:
                with os.scandir(d) as it:
                    for e in it:
                        if e.name.lower() == DLL64:
                            found.append(os.path.normpath(d))
                        elif (e.is_dir(follow_symlinks=False) and e.name.lower() not in SEARCH_SKIP
                              and ".before-" not in e.name):      # install's own kept copy of the release before
                            nxt.append(e.path)
            except OSError:
                continue
        level = nxt
    if roots:
        try:
            st["strays"] = {"at": time.time(), "roots": roots, "found": found}
            save_state(st)
        except OSError:
            pass
    return found


def find_copies():
    """every folder holding the simulator on this PC, the lanes.conf one first (0.105.2, 2026-11-06: the home PC had
    two copies, the one its games use and the default one; only the default one was reported and updated, so the copy
    in use stayed old without a word). 0.137.1: also the copy games are pointed at, and copies nothing points at."""
    out = []
    for d in [conf_folder(), DEFAULT_DIR] + registered_folders() + [active_folder()] + stray_folders():
        if d and os.path.isfile(os.path.join(d, DLL64)):
            d = os.path.normpath(d)
            if os.path.normcase(d) not in [os.path.normcase(x) for x in out]:
                out.append(d)
    return out


def find_copy():
    """the main folder holding the simulator on this PC, or None"""
    copies = find_copies()
    return copies[0] if copies else None


def source_of(folder):
    """where a copy came from: its release note, else the original (both now ship a 32-bit runtime, so it cannot be
    told from the files)"""
    src, _ = marker(folder)
    return src or "original"


def marker(folder):
    """(source, tag), or (None, "") for a copy installed by hand"""
    try:
        with open(os.path.join(folder, MARKER), encoding="utf-8") as f:
            src, _, tag = f.read().strip().partition(" ")
            return (src if src in SOURCES else None), tag
    except OSError:
        return None, ""


def latest_release(source):
    fake = os.environ.get("LANES_OPENXRSIM_RELEASE")
    if fake:
        with open(fake, encoding="utf-8") as f:
            return json.load(f)[source]
    url = f"https://api.github.com/repos/{SOURCES[source]}/releases/latest"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "lanes-plugin"})
    with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as r:
        return json.load(r)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f)


def same_folder(a, b):
    return bool(a and b) and os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def status(as_json):
    copies = find_copies()
    active = active_folder()
    folder = copies[0] if copies else None
    src, have = marker(folder) if folder else (None, "")
    latest, err, tags = "", None, {}
    if not os.environ.get("LANES_OPENXRSIM_OFFLINE"):     # the setup scan only asks whether it is there
        for s in {source_of(c) for c in copies} | {source_of(folder) if folder else "original"}:
            try:
                tags[s] = latest_release(s).get("tag_name", "")
            except Exception as e:      # network down, rate limit: say so, never guess
                err = str(e)
        latest = tags.get(source_of(folder) if folder else "original", "")
    rows = []
    for c in copies:
        c_src, c_have = marker(c)
        c_latest = tags.get(source_of(c), "")
        rows.append({"folder": c, "source": c_src, "release": c_have or None, "in_use": same_folder(c, active),
                     "newer": bool(c_latest) and c_have != c_latest, "latest_release": c_latest or None})
    # A copy put in by hand has no release note, so its age cannot be read. It used to count as up to date, and the dev
    # PC sat on 1.5.x for months while 1.6.0 added the frame checks a real headset makes (2026-11-06: Silent Hill 2's
    # "Early" frames were black in the headset and fine in the simulator). Unknown now counts as maybe out of date: a
    # Lanes install of the newest release is harmless if it was current, and notes the release from then on.
    unknown = bool(folder) and not have
    newer = any(r["newer"] for r in rows)
    st = load_state()
    info = {"installed": folder is not None, "folder": folder, "source": src, "release": have or None,
            "release_unknown": unknown, "copies": rows, "active": active,
            "has_32bit": bool(folder) and os.path.isfile(os.path.join(folder, DLL32)),
            "latest_release": latest or None, "newer": newer, "declined": bool(st.get("declined")), "error": err,
            "bench": bench_status() if as_json else None}
    if as_json:
        print(json.dumps(info))
        return 0
    if not folder:
        print("OpenXR Simulator: not on this PC." + (f" Newest release ({SOURCES['original']}): {latest}." if latest else ""))
    else:
        bits = "64-bit and 32-bit games" if info["has_32bit"] else "64-bit games only"
        rel = f"{src} {have}" if have else "release unknown (installed by hand)"
        print(f"OpenXR Simulator: on this PC ({rel}; for {bits}).")
        if len(rows) > 1:
            print(f"{len(rows)} copies on this PC; 'openxr-sim.py install' updates every one:")
            for r in rows:
                print("  %s: %s%s%s" % (r["folder"], r["release"] or "release unknown",
                                        ", newer out: %s" % r["latest_release"] if r["newer"] else "",
                                        "  <- every game is pointed at this one" if r["in_use"] else ""))
            used = [r for r in rows if r["in_use"]]
            if used and (used[0]["newer"] or not used[0]["release"]) and any(
                    r["release"] and not r["newer"] for r in rows if not r["in_use"]):
                print("!! Games are pointed at an OLDER copy while a newer one sits unused: "
                      "'openxr-sim.py install' brings every copy up to date.")
        elif newer and unknown:
            print(f"Its release cannot be read, so it may be old. The newest is {latest}: "
                  "'openxr-sim.py install' puts it in and keeps this copy beside it.")
        elif newer:
            print(f"A newer release is out: {latest}.")
    if err:
        print(f"Could not reach GitHub: {err}")
    return 0


VRBENCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vrbench", "vrbench.py")


def bench_status():
    """VR Bench's own status (0.74.0): the layer that plays a VR game for you through this simulator"""
    try:
        r = hidden.run([sys.executable, VRBENCH, "status", "--json"], capture_output=True, text=True,
                           timeout=NET_TIMEOUT_S)
        return json.loads(r.stdout)
    except Exception as e:
        return {"installed": False, "error": str(e)}


def bench_install():
    print("Now VR Bench, which plays a VR game for you through the simulator:")
    sys.stdout.flush()
    return hidden.run([sys.executable, VRBENCH, "install"]).returncode


def dll_in_use(folder):
    for name in (DLL64, DLL32):
        p = os.path.join(folder, name)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r+b"):     # Windows refuses to open a loaded dll for writing
                pass
        except PermissionError:
            return True
        except OSError:
            pass
    return False


def safe_extract(zpath, out_dir):
    with zipfile.ZipFile(zpath) as z:
        names = [m.filename.replace("\\", "/") for m in z.infolist()]
        tops = {n.split("/")[0] for n in names if n.strip("/")}
        strip = len(tops) == 1 and all("/" in n for n in names if n.strip("/"))   # one top folder: unpack its contents
        for m, name in zip(z.infolist(), names):
            parts = [p for p in name.split("/") if p]
            if strip:
                parts = parts[1:]
            if not parts or name.endswith("/") or ".." in parts or ":" in name:   # ":" = a drive letter escapes the folder
                continue
            dest = os.path.join(out_dir, *parts)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(m) as i, open(dest, "wb") as o:
                shutil.copyfileobj(i, o)


def fetch(url, dest):
    if url.startswith("file:") or os.path.isfile(url):          # tests hand a local file
        shutil.copyfile(url.replace("file:", ""), dest)
        return
    req = urllib.request.Request(url, headers={"User-Agent": "lanes-plugin"})
    with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as r, open(dest, "wb") as o:
        shutil.copyfileobj(r, o)


def install(source, to):
    if sys.platform != "win32" and not os.environ.get("LANES_OPENXRSIM_RELEASE"):
        print("The OpenXR Simulator is for Windows; nothing to do here.")
        return 2
    folder = os.path.normpath(to) if to else (find_copy() or DEFAULT_DIR)
    if os.path.isdir(folder) and dll_in_use(folder):
        print("A game has the simulator loaded right now. Close the game, then run this again.")
        return 1
    try:
        rel = latest_release(source)
    except Exception as e:
        print(f"Could not reach GitHub: {e}")
        return 1
    tag = rel.get("tag_name", "")
    assets = rel.get("assets", [])
    zips = [a for a in assets if a.get("name", "").lower().endswith(".zip")]
    if not zips:
        print(f"The newest release ({tag}) has no zip to download.")
        return 1
    work = tempfile.mkdtemp(prefix="openxr-sim-")
    try:
        zpath = os.path.join(work, zips[0]["name"])
        fetch(zips[0]["browser_download_url"], zpath)
        sums = [a for a in assets if a.get("name", "").lower() == zips[0]["name"].lower() + ".sha256"]
        if sums:
            spath = zpath + ".sha256"
            fetch(sums[0]["browser_download_url"], spath)
            want = open(spath, encoding="utf-8").read().split()[0].lower()
            got = hashlib.sha256(open(zpath, "rb").read()).hexdigest()
            if want != got:
                print(f"The download does not match the release's SHA-256 file ({got[:12]} against {want[:12]}); "
                      "nothing was installed.")
                return 1
        out_dir = os.path.join(work, "unzipped")
        safe_extract(zpath, out_dir)
        if not glob.glob(os.path.join(out_dir, "**", DLL64), recursive=True):
            print(f"The release zip has no {DLL64}; nothing was installed.")
            return 1
        kept = None
        if os.path.isfile(os.path.join(folder, DLL64)):
            # keep the copy being replaced (2026-11-06): a new release that breaks a game can be put back by hand
            kept = f"{folder}.before-{tag or 'update'}"
            shutil.rmtree(kept, ignore_errors=True)
            shutil.copytree(folder, kept)
        os.makedirs(folder, exist_ok=True)
        for d, _, fs in os.walk(out_dir):
            rel_d = os.path.relpath(d, out_dir)
            for f in fs:
                dest_dir = os.path.join(folder, rel_d) if rel_d != "." else folder
                os.makedirs(dest_dir, exist_ok=True)
                shutil.copyfile(os.path.join(d, f), os.path.join(dest_dir, f))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    with open(os.path.join(folder, MARKER), "w", encoding="utf-8") as f:
        f.write(f"{source} {tag}\n")
    st = load_state()
    st.update({"installed": True, "declined": False})
    save_state(st)
    bits = "64-bit and 32-bit games" if os.path.isfile(os.path.join(folder, DLL32)) else "64-bit games only"
    print(f"OpenXR Simulator {tag} ({SOURCES[source]}, for {bits}) is in {folder}.")
    if kept:
        print(f"The copy it replaced is kept in {kept}.")
    print("It is NOT switched on. For one game: point that game's mod at its json. For every game: run "
          "'Activate Simulator' in that folder (and 'Deactivate Simulator' to go back to the headset).")
    if bits.endswith("only"):
        print("32-bit games need webhead2oo9's fork: python openxr-sim.py install --fork")
    return 0


def decline():
    st = load_state()
    st["declined"] = True
    save_state(st)
    print("Noted: the OpenXR Simulator will not be offered again. `/lanes:setup` still lists it.")
    return 0


KNOWN_FLAGS = {"status": {"--json"}, "install": {"--fork", "--bench", "--to"}, "decline": set()}


def main():
    args = sys.argv[1:]
    if any(a in ("-h", "--help", "help", "/?") for a in args):
        # 0.105.2 (2026-11-06): `install --help` used to RUN the install (it replaced the home PC's simulator). A help
        # request prints help and changes nothing.
        print(__doc__)
        return 0
    if not args or args[0] not in KNOWN_FLAGS:
        print(__doc__)
        return 1
    flags = [a for a in args[1:] if a.startswith("-")]
    unknown = [a for a in flags if a not in KNOWN_FLAGS[args[0]]]
    if unknown:
        print("Not a choice of '%s': %s. Nothing was changed.\n" % (args[0], " ".join(unknown)))
        print(__doc__)
        return 1
    if args[0] == "status":
        return status("--json" in args)
    if args[0] == "decline":
        return decline()
    to = args[args.index("--to") + 1] if "--to" in args and args.index("--to") + 1 < len(args) else None
    if to:
        rc = install("fork" if "--fork" in args else "original", to)
    else:
        # every copy on the PC, each from its own source unless --fork names one (0.105.2)
        copies = find_copies() or [None]
        rc = 0
        for c in copies:
            src = "fork" if "--fork" in args else (source_of(c) if c else "original")
            rc = max(rc, install(src, c))
    if rc == 0 and "--bench" in args:
        rc = bench_install()
    return rc


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
