r"""rider.py - the BeG0nE rider (Lanes 0.62.0): sits in the background, and the moment a VR session ends it files
every recording any BeG0nE tool made, turning millions of numbers into a short report. Idle, it costs one folder
look every few seconds and one process look every PROCESS_LOOK_EVERY_S.

    python rider.py start | stop | status
    python rider.py run                     the loop itself, in the foreground
    python rider.py install | uninstall     start with Windows for this user (Startup folder; no admin) / undo that
    python rider.py file <log> [--game <project>]    file one recording by hand
    python rider.py record-off [--minutes N] [--by "<who>"]   no automatic recording for a while (another
                                            program needs OBS for itself); runs out by itself (default 2 h)
    python rider.py record-on               automatic recording again, now

Was BeG0nE's camera-jitter/ride-along/ride.py, which knew one tool. This one reads every tool.json beside it, so a
new tool is filed without touching this file. Where reports go: begone_common.home(); raw recordings are read from
%LOCALAPPDATA%\BeG0nE\<log dir>\ and moved to done\ there (they stay on the PC that made them).

RECORDING IN TANDEM (0.76.0, `begone_record = yes` in lanes.conf): the moment a log starts growing, the rider
starts tools/obs-rec.py on that game's window (and the OpenXR Simulator's preview, which obs-rec adds by itself),
unless something else is recording already. When the log ends it stops the recording first, then files, so the
report is cut at its jittery seconds straight away (camera-jitter/frames.py). Only the game's own windows are
recorded, never the screen.
0.80.0 (the maintainer: "please have BeG0nE tools automatically log everything and automatically start video
recording whenever we actually launch games in either openxr simulator or in vr"): ANY tool's log starts the
recording, not only the jitter log, and one recording covers the whole session: it stops when no tool's log is
growing any more. A log whose header names no process (the Lua recorders write pid=lua) is matched to the windowed
program that has an OpenXR / OpenVR dll loaded.
0.90.0: once an hour while nothing records, the videos nothing needs any more are taken off (video_tidy.py; its
frames and reports stay). Only with `begone_video_tidy` on.

HOW IT KNOWS A VR SESSION IS ON, three ways (the 'never one method' rule): a recording growing in a tool's log
folder (the only one that produces data); SteamVR running; a windowed process with an OpenXR/OpenVR dll loaded.
lanes-next (2026-11-04): the ALWAYS-ON COLLECTOR rides here too (collector.py): every launch of a project game, flat
or VR, with or without a session, is collected while it runs and shelved for Gold Digger when it closes. With
`collector` on (features.py). `start` also restarts a running rider whose code is older than the files on disk, so
a plugin update reaches the rider without anyone remembering to.
0.116.x: ONE RIDER PER PC. Two ran at once on the Developer PC (the Startup entry's `run` never looked; a session
start's `start` only knew the pid file), both started OBS for the same game, the second start crashed it, and every
"OBS has crashed!" box played the Windows error sound at Silent Hill 2's cutscene starts. Now a rider takes a named
mutex or leaves, `start` / `stop` act on every rider process from any folder, and every recording decision is logged.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../tools"))
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import begone_common as bc  # noqa: E402
import collector  # noqa: E402
import autosave  # noqa: E402

STATE =os.path.join(bc.LOCAL, "ride-state.json")
PID_FILE = os.path.join(bc.LOCAL, "ride.pid")          # the same file the old ride.py used, so one stops the other
RIDE_LOG = os.path.join(bc.LOCAL, "ride.log")
POLL_S = 5                      # how often the rider looks
SETTLE_S = 10                   # a recording that has not grown for this long is a finished session
PROCESS_LOOK_EVERY_S = 15       # how often the (dearer) process check runs
FILE_TIMEOUT_S = 600            # one filing may take this long (a two-hour session is a big log)
MIN_LOG_BYTES = 200             # a recording smaller than this never got past its header
MOVE_TRIES = 3                  # a recording the game still holds is tried this often per pass ...
MOVE_WAIT_S = 2                 # ... this far apart, then left for the next pass (2026-11-04: it killed the rider twice)
UNKNOWN_GAME = "unknown-game"   # the folder name when no game can be told: never "?" (not allowed in a Windows name)
UNKNOWN_WAIT_S = 20             # 0.134.0: a new log whose game is not known yet waits this long for the Collector
STARTUP_CMD = os.path.join(os.path.expandvars("%APPDATA%"), r"Microsoft\Windows\Start Menu\Programs\Startup",
                           "BeG0nE-rider.cmd")     # before 0.125.1: a .cmd opened a cmd window at every logon
STARTUP_LNK = os.path.join(os.path.dirname(STARTUP_CMD), "BeG0nE rider.lnk")   # 0.125.1: a shortcut, no window
OLD_STARTUP_CMD = os.path.join(os.path.dirname(STARTUP_CMD), "BeG0nE-jitter-rider.cmd")
STEAMVR_EXES = ("vrserver.exe", "vrcompositor.exe", "vrmonitor.exe")
VR_DLLS = ("openxr_loader.dll", "openvr_api.dll")
DETACHED_PROCESS = 0x00000008
REC_TOOL = os.path.join(os.path.dirname(HERE), "tools", "obs-rec.py")
REC_LABEL = "begone"            # recordings the rider makes are named begone_<date>_<time>.mp4
REC_TIMEOUT_S = 90              # obs-rec may have to start OBS first
REC_STATE = os.path.join(os.path.expandvars("%LOCALAPPDATA%"), "obs-rec-state.json")
TIDY_EVERY_S = 3600             # how often the videos nothing needs are taken off (video_tidy.py, 0.90.0)
TIDY_FIRST_S = 300              # the first tidy this long after the rider starts
FEATURES = os.path.join(os.path.dirname(HERE), "tools", "features.py")
SAVE_RETRY_S = 600              # reports left unsaved (git busy, offline) are tried again this often (autosave.py)
ONE_RIDER_MUTEX = "Local\\BeG0nE-rider"   # every copy of the rider, whichever folder it runs from, takes this one
ERROR_ALREADY_EXISTS = 183


def say(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        os.makedirs(bc.LOCAL, exist_ok=True)
        with open(RIDE_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


# ----- VR signals -----
def windowed_pids():
    import ctypes.wintypes as W
    u = ctypes.windll.user32
    pids = set()

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(h, _):
        if u.IsWindowVisible(h):
            pid = W.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            pids.add(pid.value)
        return True
    u.EnumWindows(cb, 0)
    pids.discard(os.getpid())
    return pids


def vr_processes():
    try:
        import psutil
    except ImportError:
        return False, []
    steam, loaded = False, []
    try:
        wp = windowed_pids()
    except Exception:
        wp = set()
    for p in bc.programs(psutil, ["pid", "name"]):
        name = (p.info["name"] or "").lower()
        if name in STEAMVR_EXES:
            steam = True
        if p.info["pid"] in wp:
            try:
                for m in p.memory_maps():
                    if os.path.basename(m.path).lower() in VR_DLLS:
                        loaded.append(p.info["name"]); break
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                pass
    return steam, loaded


# ----- recordings -----
def recordings():
    """(tool, path, size, mtime) for every recording waiting in any tool's log folder."""
    out = []
    for t in bc.tools():
        d, ext = bc.log_dir(t), t.get("log_ext")
        if not d or not ext or not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            p = os.path.join(d, f)
            if f.endswith(ext) and os.path.isfile(p):
                out.append((t, p, os.path.getsize(p), os.path.getmtime(p)))
    return out


def log_head(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            first = f.readline()
        return dict(kv.split("=", 1) for kv in first.split()[1:] if "=" in kv)
    except OSError:
        return {}


def log_ended(path):
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 16))
            return b"#end" in f.read()
    except OSError:
        return False


def file_one(t, path, game=None):
    """Run the tool's filer on one recording; returns its one-line verdict."""
    cmd = [sys.executable, os.path.join(t["dir"], t["filer"]), "file", path, "--home", bc.tool_home(t)]
    if game:
        cmd += ["--game", game]
    r = hidden.run(cmd, capture_output=True, text=True, timeout=FILE_TIMEOUT_S,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "filer failed")
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "filed"


# ----- recording in tandem -----
def record_wanted():
    # "on" too since 0.90.0: features.py writes on/off, setup writes yes/no
    return bc.read_conf().get("begone_record", "").lower() in ("yes", "on", "true", "1") and os.path.isfile(REC_TOOL)


# F-400 (0.137.1): the automatic recording opened OBS at every game start, so another program that records with OBS
# (PCVR Performance Optimizer's video recorder, 2026-12-12) found OBS taken and the setting had to be switched off
# by hand for each run. Now that program (or a person) asks for a pause: one small file with an end time, so a
# pause that nobody ends runs out by itself and the recording never stays off for good.
REC_PAUSE = os.path.join(os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes"),
                         "begone-record-off.json")
REC_PAUSE_DEFAULT_MIN = 120
REC_PAUSE_MAX_MIN = 720


def record_paused(now=None):
    """(who asked, until when as text) while a pause holds, else None; a pause that has run out is removed"""
    try:
        with open(REC_PAUSE, encoding="utf-8") as f:
            d = json.load(f)
        until = float(d.get("until", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if until <= (now if now is not None else time.time()):
        try:
            os.remove(REC_PAUSE)
        except OSError:
            pass
        return None
    return str(d.get("by") or "someone"), time.strftime("%H:%M", time.localtime(until))


def record_off(minutes=REC_PAUSE_DEFAULT_MIN, by=""):
    minutes = max(1, min(int(minutes), REC_PAUSE_MAX_MIN))
    os.makedirs(os.path.dirname(REC_PAUSE), exist_ok=True)
    with open(REC_PAUSE, "w", encoding="utf-8") as f:
        json.dump({"until": time.time() + minutes * 60, "by": by or "a person"}, f)
    who, until = record_paused()
    return f"BeG0nE: no automatic recording until {until} (asked by {who}); `rider.py record-on` ends it sooner."


def record_on():
    try:
        os.remove(REC_PAUSE)
    except OSError:
        return "BeG0nE: automatic recording was not paused."
    return "BeG0nE: automatic recording is back on."


def recording_now():
    try:
        with open(REC_STATE, encoding="utf-8") as f:
            return bool(json.load(f).get("recording"))
    except (OSError, ValueError):
        return False


def exe_of(pid):
    try:
        import psutil
        return psutil.Process(int(pid)).name()
    except Exception:
        return None


def rec(*args):
    r = hidden.run([sys.executable, REC_TOOL, *args], capture_output=True, text=True, timeout=REC_TIMEOUT_S,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = (r.stdout or r.stderr or "").strip().splitlines()
    return r.returncode == 0, (out[-1] if out else "")


def start_recording(head, game, vr_exes=()):
    """True when the rider started a recording for this session (and so must stop it)"""
    # every way out says why in ride.log (0.116.x: "the rider's log says why it started or did not start OBS")
    if not record_wanted():
        say("not recording: begone_record is off in lanes.conf (or obs-rec.py is missing)")
        return False
    paused = record_paused()
    if paused:
        say("not recording: paused until %s (asked by %s), so OBS is left to that program" % (paused[1], paused[0]))
        return False
    if recording_now():
        say("not recording: OBS is already recording (obs-rec-state.json), so OBS is not started again")
        return False
    pid = head.get("pid", "")
    exe = exe_of(pid) if str(pid).isdigit() else None
    if not exe and vr_exes:
        exe = vr_exes[0]          # the Lua recorders write pid=lua: the windowed program with a VR dll loaded
    if not exe:
        say("not recording: could not tell which program is logging")
        return False
    try:
        ok, line = rec("start", exe, REC_LABEL, "--game", game, "--by", "rider")
    except Exception as e:
        ok, line = False, str(e)
    say(("started OBS: " + line) if ok else "could not record: " + line)
    return ok


def stop_recording():
    try:
        ok, line = rec("stop", "--by", "rider")     # only its own video, never a clip the person asked for (F-670)
        rec("done", "--by", "rider")
        say("recording stopped: " + line)
    except Exception as e:
        say(f"could not stop the recording: {e}")


_feature_cache = {}


ONLY_ON_A_YES = ("begone_autosave", "begone_video_tidy")   # they upload and delete: off when nobody can say (0.141.1, F-628)


def feature_on(name, every_s=60):
    """features.py is-on <name>, asked at most once a minute (the rider runs for days; lanes.conf can change)"""
    now = time.time()
    at, val = _feature_cache.get(name, (0, True))
    if now - at < every_s:
        return val
    try:
        r = hidden.run([sys.executable, FEATURES, "is-on", name], capture_output=True, timeout=REC_TIMEOUT_S,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        val = r.returncode == 0
    except Exception:
        val = name not in ONLY_ON_A_YES   # never switch another feature off because the check itself failed
    _feature_cache[name] = (now, val)
    return val


def collect(now, loaded):
    """the always-on collector's turn, when `collector` is on; its errors never stop the rider"""
    if not feature_on("collector"):
        return []
    try:
        return collector.tick(now, loaded)
    except Exception as e:
        say(f"collector: {e}")
        return []


def tidy_videos():
    """take off the recordings nothing needs any more, when `begone_video_tidy` is on (0.90.0)"""
    try:
        if not feature_on("begone_video_tidy"):
            return
        import video_tidy
        for g, name, size, why in video_tidy.tidy():
            say(f"video taken off: {g} {name} ({size // 1048576} MB, {why}); its frames stay")
    except Exception as e:  # tidying must never stop the rider
        say(f"could not tidy the videos: {e}")


def write_state(**kw):
    os.makedirs(bc.LOCAL, exist_ok=True)
    kw["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    kw["home"] = "set" if bc.home() != bc.DEFAULT_HOME else "default"
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(kw, f, indent=1)


def put_away(p, tries=MOVE_TRIES, wait_s=MOVE_WAIT_S):
    """move a filed recording into done\\; True when moved. A file the game still holds open (Windows refuses the move)
    is tried a few times, then left where it is for the next pass: it never stops the rider."""
    done = os.path.join(os.path.dirname(p), "done")
    for i in range(tries):
        try:
            os.makedirs(done, exist_ok=True)
            shutil.move(p, os.path.join(done, os.path.basename(p)))
            return True
        except FileNotFoundError:
            return True                 # already gone: nothing left to put away
        except OSError:
            if i + 1 < tries:
                time.sleep(wait_s)
    return False


# F-692 (0.143.1): on 2026-12-26 a game closed after 1 h 45 min and the next one started 5 s later. Filing a log that long
# takes minutes, and the rider did nothing else meanwhile: no sign of life, no card, no video for the new game, and the
# checker called it dead. Filing and uploading go on beside the looking now, one at a time.
_filing = [None]


def filing():
    return bool(_filing[0] and _filing[0].is_alive())


def file_beside(ended, announced, filed, now):
    """start filing what ended (and saving the reports) in the background; what ends meanwhile is taken by a later pass"""
    if filing() or not (ended or save_due(now)):
        return

    def work():
        try:
            file_ended(ended, announced, filed)
            save_reports(now, bool(ended))
        except Exception as e:      # the rider rides on, whatever happens in here
            say(f"filing failed, carrying on: {type(e).__name__}: {e}")
    _filing[0] = threading.Thread(target=work, name="filing", daemon=True)
    _filing[0].start()


def file_ended(ended, announced, filed):
    """file each finished recording once, then put it away. `filed` holds the ones filed but not yet moved (the game
    held them), so a later pass only retries the move and never files the same recording twice."""
    for t, p, game in ended:
        if p not in filed:
            try:
                say(f"FILED {t['name']}: {file_one(t, p, game)}")
            except Exception as e:  # one bad recording must not stop the rider
                say(f"could not file {os.path.basename(p)}: {e}")
            filed.add(p)
        if put_away(p):
            filed.discard(p)
            announced.discard(p)
        else:
            say(f"{os.path.basename(p)} is still held open (the game may still have it): moved on a later pass")


_last_save = [0.0]


def save_due(now):
    return now - _last_save[0] >= SAVE_RETRY_S


def save_reports(now, filed_now):
    """put the filed reports on GitHub, when `begone_autosave` is on (0.101.0): right after a filing, and every
    SAVE_RETRY_S in case an earlier try found git busy or no network. Silent when there is nothing new."""
    if not filed_now and not save_due(now):
        return
    _last_save[0] = now
    if not feature_on("begone_autosave"):
        return
    try:
        line = autosave.save(bc.home(), [t["folder"] for t in bc.tools()])
    except Exception as e:
        line = f"autosave: {e}"
    if line:
        say(line)


def game_of(head, loaded=(), runs=None):
    """the game a recording belongs to: its header's game=, else the collector's one open run whose program has the
    VR dll loaded (the Lua recorders on the simulator write game=?), else UNKNOWN_GAME. Never "?" (2026-11-04)."""
    g = (head.get("game") or "").strip()
    if g and g != "?":
        return g
    if runs is None:
        try:
            runs = list(collector._runs.values())
        except Exception:
            runs = []
    names = {n.lower() for n in loaded}
    hits = {r.get("game") for r in runs if r.get("game") and (not names or (r.get("exe") or "").lower() in names)}
    return hits.pop() if len(hits) == 1 else UNKNOWN_GAME


_one_rider = None                  # the Windows mutex this rider holds while it runs (kept so it is not let go)


def take_the_one_rider_lock(name=None):
    """True when this process is now THE rider on this PC. 0.116.x (Developer PC, 2026-11-13/14): two riders ran at
    once, one from the Startup entry (`rider.py run`, which never looked) and one from a session start, both starting
    OBS for the same game; the second start crashed OBS ("OBS has crashed!", 19 times on Silent Hill 2) and every
    crash box played the Windows error sound. A named mutex is let go by Windows when its process ends, so a rider
    that was killed never blocks the next one."""
    global _one_rider
    if os.name != "nt":
        return True
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    h = k.CreateMutexW(None, False, name or ONE_RIDER_MUTEX)
    if not h:
        return True                     # no mutex to be had: carry on as before rather than not ride at all
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        k.CloseHandle(ctypes.c_void_p(h))
        return False
    _one_rider = h
    return True


def run():
    hidden.ensure_console()             # 0.125.1: started with no console, it starts again under a hidden one
    os.makedirs(bc.LOCAL, exist_ok=True)
    if not take_the_one_rider_lock():
        say(f"rider (pid {os.getpid()}) not started: another rider already runs on this PC (pid in {PID_FILE}); "
            "one rider per PC, so OBS is never started twice")
        return
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))
    say(f"rider up (pid {os.getpid()}, {HERE}): " + ", ".join(t["name"] for t in bc.tools() if t.get("log_dir")))
    if feature_on("collector"):
        try:
            collector.recover()     # runs a stopped rider left open: adopted if the game still runs, else 'lost'
        except Exception as e:
            say(f"collector: could not recover earlier runs: {e}")
    last_proc_look, steam, loaded, announced = 0, False, [], set()
    last_tidy = time.time() - TIDY_EVERY_S + TIDY_FIRST_S
    rec_on = False                  # the rider started the recording that is running now (one per session)
    filed = set()                   # filed, but the game still held the file: only the move is retried
    while True:
        try:
            last_proc_look, steam, loaded, rec_on, last_tidy = one_pass(
                last_proc_look, steam, loaded, rec_on, last_tidy, announced, filed)
        except Exception as e:      # whatever goes wrong in one pass, the rider lives on to the next (2026-11-04)
            say(f"rider: one pass failed, carrying on: {type(e).__name__}: {e}")
        time.sleep(POLL_S)


def one_pass(last_proc_look, steam, loaded, rec_on, last_tidy, announced, filed):
    """one look: find recordings, start/stop the video, collect, file what ended, write the state"""
    now = time.time()
    if now - last_proc_look >= PROCESS_LOOK_EVERY_S:
        steam, loaded = vr_processes()
        last_proc_look = now
    live, ended = [], []
    for t, p, size, mtime in recordings():
        head = log_head(p)
        game = game_of(head, loaded)
        young = game == UNKNOWN_GAME and now - os.path.getctime(p) < UNKNOWN_WAIT_S
        if p not in announced and size >= MIN_LOG_BYTES and not young:
            say(f"VR SESSION: {game} is recording for {t['name']}"); announced.add(p)
            if not rec_on and start_recording(head, game, loaded):   # 0.80.0: any tool's log starts it
                rec_on = True
        if size < MIN_LOG_BYTES and now - mtime > SETTLE_S:
            try:
                os.remove(p)                # never got going
            except OSError:
                pass                        # still held: gone on a later pass
            continue
        if log_ended(p) or now - mtime > SETTLE_S:
            ended.append((t, p, game))
        else:
            live.append(f"{game} ({t['short']})")
    if rec_on and not live:
        stop_recording(); rec_on = False    # the session is over: stopped first, so the filing can cut it
    collecting = collect(now, loaded)
    if not rec_on and not live and not ended and not collecting and not filing() and now - last_tidy >= TIDY_EVERY_S:
        tidy_videos(); last_tidy = now
    file_beside(ended, announced, filed, now)
    write_state(vr=bool(live or steam or loaded), recording=live, steamvr=steam, vr_dll_in=loaded,
                collecting=collecting, filing=filing(), code=HERE)
    return last_proc_look, steam, loaded, rec_on, last_tidy


# ----- start / stop -----
def running():
    """(pid, command line) of the rider running now, this one or the old ride.py; (None, '') if none."""
    try:
        with open(PID_FILE) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return None, ""
    try:
        import psutil
        cmd = " ".join(psutil.Process(pid).cmdline())
        return (pid, cmd) if ("rider.py" in cmd or "ride.py" in cmd) else (None, "")
    except Exception:
        return None, ""


def is_rider_cmd(argv):
    """True for the command line of a running rider loop, any copy: `... rider.py run` (or the old `ride.py run`)."""
    names = [os.path.basename(a).lower() for a in argv]
    return any(n in ("rider.py", "ride.py") for n in names) and "run" in [a.lower() for a in argv]


def riders():
    """(pid, command line) of EVERY rider loop running on this PC, from any folder, not only the one in the pid file
    (0.116.x: the Startup entry's rider was never written down when a session start had already written its own)."""
    try:
        import psutil
    except ImportError:
        pid, cmd = running()
        return [(pid, cmd)] if pid else []
    found = []
    for p in bc.programs(psutil, ["pid", "name", "cmdline"]):
        try:
            argv = p.info["cmdline"] or []
            if p.info["pid"] != os.getpid() and "python" in (p.info["name"] or "").lower() and is_rider_cmd(argv):
                found.append((p.info["pid"], " ".join(argv)))
        except Exception:
            continue
    return found


def is_this(cmd):
    return os.path.normcase(os.path.abspath(__file__)) in os.path.normcase(cmd)


def code_newer_than(pid):
    """True when a rider file on disk changed after the running rider started (a plugin update landed)"""
    try:
        import psutil
        started = psutil.Process(pid).create_time()
    except Exception:
        return False
    newest = 0
    for name in os.listdir(HERE):
        if name.endswith(".py"):
            newest = max(newest, os.path.getmtime(os.path.join(HERE, name)))
    return newest > started + 2


def start():
    all_riders = riders()
    pid, cmd = all_riders[0] if len(all_riders) == 1 else (None, "")
    if pid and is_this(cmd) and not code_newer_than(pid):
        print("already running"); return True
    if all_riders:
        # an older rider (another plugin version, newer code on disk, or ride.py), or more than one of them
        stop()
        time.sleep(1.0)                 # Windows lets go of the dead rider's mutex
    os.makedirs(bc.LOCAL, exist_ok=True)
    move_startup_entry()
    # 0.125.1: python.exe under a hidden console (never pythonw / DETACHED): everything the rider starts shares it,
    # so no filer, ffmpeg cut or git push can open a window of its own
    hidden.background([os.path.abspath(__file__), "run"])
    for _ in range(10):
        time.sleep(0.5)
        pid, cmd = running()
        if pid and is_this(cmd):
            print("rider started"); return True
    print("rider did not start; see " + RIDE_LOG)
    return False


def stop():
    pids = {pid for pid, _ in riders()}
    pid, _ = running()
    if pid:
        pids.add(pid)
    if not pids:
        print("not running"); return
    for pid in sorted(pids):            # every copy, not only the one the pid file names (0.116.x)
        hidden.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    if len(pids) > 1:
        print(f"stopped {len(pids)} riders (pids {', '.join(map(str, sorted(pids)))}); one per PC is the rule")
    try:
        os.remove(PID_FILE)
    except OSError:
        pass
    print("rider stopped")


def status():
    pid, cmd = running()
    print("rider:", (f"running (pid {pid})" + ("" if is_this(cmd) else ", an OLDER copy")) if pid else "not running")
    many = riders()
    if len(many) > 1:
        print(f"!! {len(many)} riders are running (pids {', '.join(str(p) for p, _ in many)}): each would start OBS; "
              "`rider.py start` stops them all and starts one")
    try:
        with open(STATE, encoding="utf-8") as f:
            st = json.load(f)
        print("VR now:", "YES" if st.get("vr") else "no", "| recording:", st.get("recording") or "none",
              "| SteamVR:", "up" if st.get("steamvr") else "down", "| at", st.get("at"))
        print("collecting:", ", ".join(st.get("collecting") or []) or "nothing")
        if st.get("filing"):
            print("filing the reports of a run that ended (a long run takes minutes)")
    except (OSError, ValueError):
        print("no state yet")
    print("starts with Windows:", "yes" if os.path.exists(STARTUP_LNK) or os.path.exists(STARTUP_CMD) else "no")


def move_startup_entry(force=False):
    """0.125.1: the Startup entry is a shortcut that starts the rider with no window; an old .cmd is replaced"""
    old = [p for p in (STARTUP_CMD, OLD_STARTUP_CMD) if os.path.exists(p)]
    if not (force or old):
        return os.path.exists(STARTUP_LNK)
    ok = hidden.startup_shortcut(STARTUP_LNK, os.path.abspath(__file__), ["run"], "BeG0nE rider")
    if ok:
        for p in old:
            try:
                os.remove(p)
            except OSError:
                pass
    return ok


def install():
    print("starts with Windows:", "yes" if move_startup_entry(force=True) else "NO (the shortcut could not be made)")
    start()


def uninstall():
    for p in (STARTUP_LNK, STARTUP_CMD, OLD_STARTUP_CMD):
        try:
            os.remove(p)
        except OSError:
            pass
    stop()
    print("startup entry removed")


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else ""
    if cmd == "run": run()
    elif cmd == "start": sys.exit(0 if start() else 1)
    elif cmd == "stop": stop()
    elif cmd == "status": status()
    elif cmd == "install": install()
    elif cmd == "uninstall": uninstall()
    elif cmd == "record-off":
        print(record_off(a[a.index("--minutes") + 1] if "--minutes" in a else REC_PAUSE_DEFAULT_MIN,
                         a[a.index("--by") + 1] if "--by" in a else ""))
    elif cmd == "record-on": print(record_on())
    elif cmd == "file" and len(a) >= 2:
        ext = os.path.splitext(a[1])[1]
        t = next((t for t in bc.tools() if t.get("log_ext") == ext), None)
        if not t:
            sys.exit(f"no tool records {ext} files")
        print(file_one(t, a[1], a[a.index("--game") + 1] if "--game" in a else None))
    else:
        sys.exit(__doc__)
