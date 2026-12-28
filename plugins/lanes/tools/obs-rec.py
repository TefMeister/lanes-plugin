r"""obs-rec.py - record ONLY a game's window (and only its sound) during a test, with OBS (asked for by the maintainer, 2026-10-07).

    python obs-rec.py start <exe> <label> [--game <project>] [--class <cls>] [--also <exe>[:<cls>|:!<cls>]]
                            [--size WxH|native] [--fps N] [--mbps N]
                                                                start recording that game's window
                                                                (--size native = the screen's real size; --mbps =
                                                                a fixed bitrate instead of OBS's quality preset, which
                                                                smooths fine grain away; 0.119.0)
    python obs-rec.py stop                                      stop; prints the file it wrote
    python obs-rec.py done                                      put your own OBS profile back; close OBS if we opened it
                                                                (a clip and the automatic working video, `--by rider`,
                                                                never stop each other: a clip asked for while the working
                                                                video runs takes over, and that one goes on after its
                                                                `stop`; 0.143.1)
    python obs-rec.py status
    python obs-rec.py check                                     is the game window showing a picture? PICTURE / BLACK
    python obs-rec.py repoint <exe>                             point the capture at that window again, still recording
    python obs-rec.py sim <exe>                                 is the OpenXR Simulator's preview up for that game?

PRIVACY, the reason for the shape: it never captures the screen. The picture comes from a Window Capture of the game's
own window (Windows Graphics Capture: no injection into the game, so it cannot fight our Present hooks), and the sound
from an Application Audio Capture of the game's exe only. Nothing else on the PC can end up in a recording.

It works in its OWN OBS profile and scene collection ("claude-tests"), so your own OBS setup is never changed, and
`done` switches back to whatever was active before. Recording uses the graphics card's encoder (NVENC), 1280x720,
60 fps, OBS's "High Quality, Medium File Size" preset (good quality, medium size), so the game loses
almost nothing. Files go to E:\OBS gameplay videos\<project>\<label>_<date>_<time>.mp4.

TWO WINDOWS AT ONCE (asked for by the maintainer, 2026-10-07): `--also` records a second window (e.g. the OpenXR simulator's preview)
into its OWN file, `<label>_second_<date>.mp4`, started and stopped by the same recording so the two line up. It
uses the Source Record add-on (exeldro/obs-source-record). The add-on only records a source OBS is drawing, so the
second window sits in the game scene but far outside the picture (a hidden scene never draws it: tested 2026-10-07). `:<cls>` picks
that window class, `:!<cls>` any other class (the simulator's preview lives in the game's own process).
`--class` does the same for the main window.

THE SIMULATOR'S PREVIEW, BY ITSELF (0.72.0): without `--also`, `start` records the OpenXR Simulator's preview as the
second file whenever it is up, and if it is not up yet leaves a quiet watcher that adds it the moment it opens (then
restarts the recording so both files begin together). `sim <exe>` says whether it is up. The main window never picks
the preview, even when the preview is the bigger window.

A RECORDING NEVER OUTLIVES ITS GAME (0.126.0, issue #17): the guard stops a recording about 15 s after the game's
process is gone, `stop` with nothing recording drops the state (so a guard mid-restart cannot bring it back), and a
recording that OBS's own guard stopped is never restarted. That OBS-side guard ships beside this file,
`obs-recording-guard.lua`: in OBS, Tools -> Scripts -> + adds it (with OBS fully closed edits to the scene collection
stick); it stops ANY recording when the drive is under 20 GB free or after 180 minutes, both set in that window.

THE CLOCK BESIDE EACH FILE (0.76.0): every saved file gets a small `<file>.json` beside it saying when its first frame
was on the PC's clock (`start_ms`, milliseconds since 1970: the moment OBS confirmed recording, less how long OBS
says it had already run), when it stopped, which game and which window. BeG0nE lines a jitter log up with it by that
clock and cuts the jittery seconds out as frames (begone/camera-jitter/frames.py).

YOUR OWN OBS (0.141.1): when OBS is recording or streaming something you started, or shows its crash box and was not opened
by the recorder, nothing is started, stopped or closed. In the recorder's own scene set every sound but the game's is muted
before a recording starts (F-633, F-634).

THE GUARD (0.77.0): every `start` leaves a quiet guard that looks at OBS every 5 s while it records. If OBS closes,
crashes (its crash boxes are closed for you) or stops recording mid-session, the guard writes when and why into
%LOCALAPPDATA%\obs-rec-breaks.log, which the jitter reports quote, and starts a fresh recording if the game is still
open. After an unclean close OBS asks "Crash Detected" on its next start and never comes up for the recorder;
`start` clears the leftover marks first, and closes an OBS stuck on that question.

Needs: OBS 28+ with its WebSocket server on (Tools -> WebSocket Server Settings; the password is read from OBS's own
config file, never copied anywhere), and `pip install obsws-python`.
"""
import ctypes, ctypes.wintypes as W, json, os, re, sys, time
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

OBS_EXE = r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"
CRASH_TITLE = "OBS Studio Crash Detected"   # the window OBS shows instead of starting, after an unclean close
CRASH_BOXES = (CRASH_TITLE, "OBS has crashed!", "Source Cleanup Error")   # boxes OBS leaves on screen (2026-10-17)
BREAKS_LOG = os.path.join(os.path.expandvars("%LOCALAPPDATA%"), "obs-rec-breaks.log")   # read by BeG0nE's frames.py
GUARD_POLL_S = 5        # how often the guard looks at OBS while it records
GUARD_MISSES = 3        # WebSocket polls in a row without an answer before OBS counts as stopped
GUARD_RESTART_S = 120   # the most a fresh start may take (OBS may have to start first)
# 0.126.0 (issue #17): on 2026-11-24 a recording restarted by the guard outlived its crashed game by 12 hours, wrote
# 50 GB and filled C:. The guard now stops the recording once the game's process is gone, and never restarts one that
# OBS's own recording-guard.lua stopped on purpose (low free space, or too long); that script writes GUARD_MARK.
GUARD_GAME_GONE = 3     # polls in a row without the game's process before the guard stops the recording
GUARD_MARK = os.path.join(os.path.expandvars("%LOCALAPPDATA%"), "obs-recording-guard.stop")
OBS_CFG = os.path.expandvars(r"%APPDATA%\obs-studio\plugin_config\obs-websocket\config.json")
def lanes_conf(key, default=None):
    """A value from lanes.conf ($LANES_CONFIG, else ~/.claude/lanes.conf): `key = value` lines, # comments."""
    path = os.environ.get("LANES_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "lanes.conf")
    try:
        for line in open(path, encoding="utf-8"):
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                k, v = line.split("=", 1)
                if k.strip() == key and v.strip(): return os.path.expandvars(os.path.expanduser(v.strip()))
    except OSError:
        pass
    return default

# Where the recordings go: lanes.conf `recordings = <folder>`, else the synced transfer folder's Videos
# (`transfer = <folder>`, see /lanes:setup), else your Videos folder. One subfolder per project.
_transfer = lanes_conf("transfer")
REC_ROOT = lanes_conf("recordings") or (os.path.join(_transfer, "Videos") if _transfer else
                                        os.path.join(os.path.expanduser("~"), "Videos", "Lanes recordings"))
STATE = os.path.join(os.path.expandvars("%LOCALAPPDATA%"), "obs-rec-state.json")
# One start at a time (0.113.1, 2026-11-12): two game starts overlapped on the Developer PC and two `start`s reset
# OBS's video together; OBS 33.0.1 crashed inside obs_reset_video. A second start waits for the first to finish.
START_LOCK = os.path.join(os.path.expandvars("%LOCALAPPDATA%"), "obs-rec-start.lock")
START_LOCK_WAIT_S = 180     # the most a second start waits for the first (a first start may have to start OBS)
START_LOCK_STALE_S = 300    # a lock this old is left over from a start that was cut off
START_LOCK_POLL_S = 1
PROFILE = COLLECTION = "claude-tests"
SCENE = "Game"
VIDEO_W, VIDEO_H, FPS = 1280, 720, 60   # 60 fps
REC_MBPS = None   # 0.119.0: a fixed bitrate (Mbps) for this recording instead of the preset; set by --mbps


def screen_size():
    """the main screen's real size in pixels, at any display scaling"""
    import ctypes
    u = ctypes.windll.user32
    try:
        u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            u.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass
    return u.GetSystemMetrics(0), u.GetSystemMetrics(1)


def apply_options(a):
    """--size WxH|native, --fps N, --mbps N (Developer PC 2026-11-20: at 1280x720 with the presets the sky's fine
    grain was lost, 0.19 left of 0.83, so the video showed rings the game does not have; native size at a fixed
    60 Mbps kept it, 0.84). Sets the module's settings for this run and returns the arguments without them."""
    global VIDEO_W, VIDEO_H, FPS, REC_MBPS, STARTED_BY
    out, i = [], 0
    while i < len(a):
        k = a[i]
        if k in ("--size", "--fps", "--mbps", "--by") and i + 1 < len(a):
            v = a[i + 1]
            if k == "--size":
                if v.lower() == "native":
                    VIDEO_W, VIDEO_H = screen_size()
                else:
                    w, _, h = v.lower().partition("x")
                    if not (w.isdigit() and h.isdigit()):
                        sys.exit("obs-rec: --size is WIDTHxHEIGHT (e.g. 3440x1440) or native")
                    VIDEO_W, VIDEO_H = int(w), int(h)
            elif k == "--by":
                STARTED_BY = v
            elif k == "--fps":
                if not v.isdigit():
                    sys.exit("obs-rec: --fps is a whole number")
                FPS = int(v)
            else:
                try:
                    REC_MBPS = float(v)
                except ValueError:
                    sys.exit("obs-rec: --mbps is a number (e.g. 60)")
            i += 2
            continue
        out.append(k)
        i += 1
    return out
class NotRecording(SystemExit):
    """OBS took the start and is not recording (its box: "Failed to start recording: Starting the output failed")"""


CONNECT_TRIES, CONNECT_GAP_S = 40, 0.5
STARTED_BY = "hand"          # who asked for the recording: "rider" for the automatic ones, which video_tidy takes off again (F-635)
START_CHECKS, START_CHECK_GAP_S = 10, 0.5   # up to 5 s for the recording to really begin
CLOSE_CHECKS, CLOSE_CHECK_GAP_S = 10, 0.5   # up to 5 s for OBS to close politely (the recording is saved by then)
SIM_TITLE = "OpenXR Simulator"     # the simulator's preview window title starts with this (read from its dll)
SIM_LABEL = "OpenXR Simulator preview"
SIM_WAIT_S, SIM_POLL_S = 900, 2.0   # the watcher looks for the preview every 2 s, for up to 15 min
# elliotttate's OpenXR OBS Mirror (0.92.0): its OBS source shows what the headset is shown, D3D11 and D3D12 alike
MIRROR_KIND = "openxrmirror_capture"
MIRROR_LABEL = "OpenXR headset view (OBS Mirror)"   # starts with "OpenXR": frames.py treats it as the headset view
DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP = 0x00000008, 0x00000200
NO_WINDOW = 0x08000000   # tasklist/taskkill from the windowless guard flashed a console every poll (2026-10-17)
SRC_VIDEO, SRC_AUDIO = "game window", "game sound"
SRC_SECOND, SECOND_FILTER = "second window", "record second window"
SECOND_MIN_SIDE = 160          # smaller is a placeholder (the headset view's 100x100 with no picture), and NVENC refuses it
SECOND_FALLBACK = (1280, 720)  # the second recording's size when only a placeholder showed (the headset view's own size)
SIZE_FILTER = "keep one size"   # F-004: a scaling filter ahead of Source Record, so a size change starts no new file
OFF_CANVAS_X = 50000   # the second window sits in the game scene but far off the picture: drawn, never seen
SR_RECORD_WHILE_RECORDING, SR_OFF = 3, 0          # Source Record's record_mode values
SR_ENCODER = "obs_nvenc_h264_soft"   # 2026-10-17: the _tex one crashed OBS inside Source Record (nvenc_create_base)
SR_SIZE_WAIT_S = 10                   # how long the second window may take to show a picture before it is recorded
BOUNDS_SCALE_INNER = "OBS_BOUNDS_SCALE_INNER"
WGC_METHOD = 2   # Windows Graphics Capture
BLACK_MEAN = 2.0   # source picture darker than this on average = nothing captured
PATH_CHARS = 520   # room for a long exe path (2x MAX_PATH)

def load_state():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}

def save_state(s):
    json.dump(s, open(STATE, "w"), indent=1)

def take_start_lock(path=None, wait_s=None, stale_s=None, poll_s=None):
    """hold the one-start-at-a-time lock; True when held, False when another start kept it past `wait_s`"""
    path = path or START_LOCK
    wait_s = START_LOCK_WAIT_S if wait_s is None else wait_s
    stale_s = START_LOCK_STALE_S if stale_s is None else stale_s
    poll_s = START_LOCK_POLL_S if poll_s is None else poll_s
    deadline = time.time() + wait_s
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w") as f:
                f.write("%d %d\n" % (os.getpid(), int(time.time())))
            return True
        except (FileExistsError, PermissionError) as e:
            # 0.138.1 (F-565): while another start is just deleting the lock, Windows answers "access denied" instead of
            # "it exists"; that is the same as a lock that is there: wait a moment and look again
            if isinstance(e, PermissionError) and time.time() >= deadline and not os.path.exists(path):
                raise                        # not a lock at all: this folder cannot be written
            try:
                if time.time() - os.path.getmtime(path) > stale_s:
                    os.remove(path)          # left over from a start that was cut off
                    continue
            except OSError:
                if time.time() < deadline:
                    time.sleep(min(poll_s, 0.01))
                    continue                 # it went away meanwhile: try again
        if time.time() >= deadline:
            return False
        time.sleep(poll_s)


def free_start_lock(path=None):
    try:
        os.remove(path or START_LOCK)
    except OSError:
        pass


def video_wanted():
    return {"fps_numerator": FPS, "fps_denominator": 1, "base_width": VIDEO_W, "base_height": VIDEO_H,
            "output_width": VIDEO_W, "output_height": VIDEO_H}


def video_differs(cur):
    """does OBS's current video setup (GetVideoSettings) differ from ours? Resetting OBS's video when nothing changes
    is what crashed it (0.113.1): only a real change is sent."""
    want = video_wanted()
    return any(getattr(cur, k, None) != v for k, v in want.items())


def obs_running():
    out = hidden.run(["tasklist", "/fi", "imagename eq obs64.exe", "/nh"], capture_output=True, creationflags=NO_WINDOW, text=True).stdout
    return "obs64.exe" in out.lower()

def connect():
    import obsws_python as obs
    cfg = json.load(open(OBS_CFG))
    if not cfg.get("server_enabled"):
        sys.exit("OBS WebSocket server is off (Tools -> WebSocket Server Settings)")
    last = None
    for _ in range(CONNECT_TRIES):
        try:
            return obs.ReqClient(host="localhost", port=cfg["server_port"], password=cfg.get("server_password", ""), timeout=5)
        except Exception as e:  # OBS still starting
            last = e
            time.sleep(CONNECT_GAP_S)
    sys.exit(f"could not reach OBS: {last}")

def obs_stuck():
    """OBS 31+ asks "OBS Studio Crash Detected" (normal or safe mode?) after an unclean close, and
    --disable-shutdown-check does not stop it; until someone answers, its WebSocket never comes up (2026-10-17)."""
    out = hidden.run(["tasklist", "/v", "/fi", "imagename eq obs64.exe", "/fo", "csv", "/nh"],
                         capture_output=True, creationflags=NO_WINDOW, text=True).stdout
    return CRASH_TITLE.lower() in out.lower()

def clear_crash_marks():
    """with no OBS running, every run marker left in OBS's .sentinel folder is from a run that ended uncleanly"""
    folder = os.path.join(os.path.expandvars("%APPDATA%"), "obs-studio", ".sentinel")
    if obs_running() or not os.path.isdir(folder):
        return
    for name in os.listdir(folder):
        if name.startswith("run_"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass

def obs_pids():
    out = hidden.run(["tasklist", "/fi", "imagename eq obs64.exe", "/fo", "csv", "/nh"], capture_output=True,
                     creationflags=NO_WINDOW, text=True).stdout
    return [int(p) for p in re.findall(r'^"obs64\.exe","(\d+)"', out or "", re.M | re.I)]

def close_ours(state, force=True):
    """0.141.1 (F-633): close the OBS the recorder itself opened, never one the person opened. False when none is ours."""
    pids = obs_pids()
    ours = [p for p in pids if p == state.get("obs_pid")] if state.get("obs_pid") else pids if state.get("we_started_obs") else []
    for p in ours:
        hidden.run(["taskkill"] + (["/f"] if force else []) + ["/pid", str(p)], capture_output=True, creationflags=NO_WINDOW)
    return bool(ours)

def in_use(cl):
    """what the person's own OBS is busy with ("recording", "streaming"), or "" """
    for what, ask in (("recording", cl.get_record_status), ("streaming", cl.get_stream_status)):
        if ask().output_active: return what
    return ""

def ensure_obs(state):
    # only waiting on the crash question, or crashed with its box up (0.113.2: "OBS has crashed!" after the 13:00 crash on
    # 2026-11-12 sat there an hour, and every start in between found an OBS that could not answer): start it again
    if obs_running() and (obs_stuck() or crash_boxes()):
        if not close_ours(state):
            sys.exit("OBS is open and shows its crash box. The recorder did not open it, so it is left alone: answer the box "
                     "(or close OBS), then start again")
        time.sleep(2)
    if not obs_running():
        clear_crash_marks()
        p = hidden.Popen([OBS_EXE, "--minimize-to-tray", "--disable-shutdown-check", "--disable-updater"],
                         cwd=os.path.dirname(OBS_EXE))
        state["we_started_obs"], state["obs_pid"] = True, getattr(p, "pid", None)
        time.sleep(3)
    return connect()

def window_spec(exe, want=None, sim=False, must=True):
    """OBS's 'title:class:exe' string for the biggest visible top-level window of that exe (':' escaped as #3A).
    want: a window class to require, or '!<class>' to require any OTHER class.
    sim: True = only the OpenXR Simulator's preview (title starts with SIM_TITLE); False = never it, so the preview
    (it lives in the game's own process and can be the bigger window) is never taken for the game; None = either.
    must: False = return None instead of stopping when there is no such window."""
    u = ctypes.windll.user32; k = ctypes.windll.kernel32
    found = []
    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(h, _):
        if not u.IsWindowVisible(h): return True
        pid = W.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        hp = k.OpenProcess(0x1000, False, pid.value)
        if not hp: return True
        buf = ctypes.create_unicode_buffer(PATH_CHARS); n = W.DWORD(PATH_CHARS)
        ok = k.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)); k.CloseHandle(hp)
        if ok and os.path.basename(buf.value).lower() == exe.lower():
            t = ctypes.create_unicode_buffer(256); c = ctypes.create_unicode_buffer(256); r = W.RECT()
            u.GetWindowTextW(h, t, 256); u.GetClassNameW(h, c, 256); u.GetClientRect(h, ctypes.byref(r))
            sim_ok = sim is None or t.value.startswith(SIM_TITLE) == sim
            if sim_ok and (want is None or (want.startswith("!") and c.value != want[1:]) or c.value == want):
                found.append((r.right * r.bottom, t.value, c.value))
        return True
    u.EnumWindows(cb, 0)
    if not found:
        if not must: return None
        sys.exit(f"no visible {'simulator preview ' if sim else ''}window for {exe} ({want or 'any class'}): start it first")
    _, title, cls = max(found)
    esc = lambda s: s.replace(":", "#3A")
    return f"{esc(title)}:{esc(cls)}:{exe}"

def rate_settings():
    """with --mbps: record with Simple output's "same as stream" quality at that fixed bitrate (0.119.0); a later run
    without it sets the preset back (the list above it puts "Small" first, these overwrite it)"""
    if not REC_MBPS:
        return []
    return [("SimpleOutput", "StreamEncoder", "nvenc"), ("SimpleOutput", "VBitrate", str(int(REC_MBPS * 1000))),
            ("SimpleOutput", "RecQuality", "Stream")]


def wait_ready(cl):
    """OBS answers 207 'not ready' for a few seconds after it starts."""
    for _ in range(CONNECT_TRIES):
        try:
            return cl.get_profile_list()
        except Exception as e:
            if "207" not in str(e): raise
            time.sleep(CONNECT_GAP_S)
    sys.exit("OBS never became ready")

def ensure_setup(cl, state):
    cur = wait_ready(cl)
    if "prev_profile" not in state:   # remember the user's own setup, never our own (a half-finished run leaves ours active)
        prof = cur.current_profile_name
        coll = cl.get_scene_collection_list().current_scene_collection_name
        state["prev_profile"] = prof if prof != PROFILE else "Untitled"
        state["prev_collection"] = coll if coll != COLLECTION else "Untitled"
    if PROFILE not in cur.profiles:
        cl.create_profile(PROFILE)
    elif cur.current_profile_name != PROFILE:
        cl.set_current_profile(PROFILE)
    cols = cl.get_scene_collection_list()
    if COLLECTION not in cols.scene_collections:
        cl.create_scene_collection(COLLECTION)
    elif cols.current_scene_collection_name != COLLECTION:
        cl.set_current_scene_collection(COLLECTION)
    time.sleep(1)
    for cat, name, val in [("Output", "Mode", "Simple"), ("SimpleOutput", "RecEncoder", "nvenc"),
                           ("SimpleOutput", "RecQuality", "Small"), ("SimpleOutput", "RecFormat2", "hybrid_mp4"),
                           ("Output", "FilenameFormatting", "%CCYY-%MM-%DD_%hh-%mm-%ss")] + rate_settings():
        cl.set_profile_parameter(cat, name, val)
    if video_differs(cl.get_video_settings()):
        cl.set_video_settings(numerator=FPS, denominator=1, base_width=VIDEO_W, base_height=VIDEO_H,
                              out_width=VIDEO_W, out_height=VIDEO_H)
    scenes = [s["sceneName"] for s in cl.get_scene_list().scenes]
    if SCENE not in scenes:
        cl.create_scene(SCENE)
    cl.set_current_program_scene(SCENE)

def point_sources(cl, spec):
    names = [i["inputName"] for i in cl.get_input_list().inputs]
    vid = {"window": spec, "method": WGC_METHOD, "cursor": False, "client_area": True}
    aud = {"window": spec, "priority": 2}   # 2 = match by exe
    if SRC_VIDEO in names:
        cl.set_input_settings(SRC_VIDEO, vid, True)
    else:
        cl.create_input(SCENE, SRC_VIDEO, "window_capture", vid, True)
    if SRC_AUDIO in names:
        cl.set_input_settings(SRC_AUDIO, aud, True)
    else:
        cl.create_input(SCENE, SRC_AUDIO, "wasapi_process_output_capture", aud, True)
    item = cl.get_scene_item_id(SCENE, SRC_VIDEO).scene_item_id
    cl.set_scene_item_transform(SCENE, item, {"boundsType": BOUNDS_SCALE_INNER, "boundsWidth": VIDEO_W,
                                              "boundsHeight": VIDEO_H, "positionX": 0, "positionY": 0})

def mirror_ready(cl):
    """True when OBS has the OpenXR OBS Mirror source loaded (its plugin is installed)"""
    try:
        return MIRROR_KIND in cl.get_input_kind_list(False).input_kinds
    except Exception:
        return False

def point_second(cl, spec, folder, label, kind="window_capture"):
    """The second source: in the game scene but off the picture, + a Source Record filter that writes its own file.
    kind MIRROR_KIND records the headset view instead of a window (spec is then unused). True when it records."""
    names = [i["inputName"] for i in cl.get_input_list().inputs]
    if spec is None and kind == "window_capture":
        if SRC_SECOND in names:
            cl.set_source_filter_settings(SRC_SECOND, SECOND_FILTER, {"record_mode": SR_OFF}, True)
            cl.set_scene_item_enabled(SCENE, cl.get_scene_item_id(SCENE, SRC_SECOND).scene_item_id, False)
        return False
    vid = {"window": spec, "method": WGC_METHOD, "cursor": False, "client_area": True} if kind == "window_capture" else {}
    if SRC_SECOND in names and cl.get_input_settings(SRC_SECOND).input_kind != kind:
        cl.remove_input(SRC_SECOND)     # the second source changes kind (a window <-> the headset view)
        time.sleep(0.5)
        names.remove(SRC_SECOND)
    if SRC_SECOND in names:
        cl.set_input_settings(SRC_SECOND, vid, True)
    else:
        cl.create_input(SCENE, SRC_SECOND, kind, vid, True)
    item = cl.get_scene_item_id(SCENE, SRC_SECOND).scene_item_id
    cl.set_scene_item_transform(SCENE, item, {"positionX": OFF_CANVAS_X, "positionY": 0})
    cl.set_scene_item_enabled(SCENE, item, True)
    # a window capture with no picture yet is 0x0, and Source Record starting NVENC on it divides by zero inside
    # obs-nvenc (crashes 2026-10-17 18:20 and 18:47, both at the simulator window's start): wait for a size first
    # the size filter of an earlier run is off while the source's own size is read (its reading includes filters)
    if SIZE_FILTER in [f["filterName"] for f in cl.get_source_filter_list(SRC_SECOND).filters]:
        cl.set_source_filter_enabled(SRC_SECOND, SIZE_FILTER, False)
    t_end, placeholder = time.time() + SR_SIZE_WAIT_S, None
    while time.time() < t_end:
        tr = cl.get_scene_item_transform(SCENE, item).scene_item_transform
        if tr.get("sourceWidth", 0) >= SECOND_MIN_SIDE and tr.get("sourceHeight", 0) >= SECOND_MIN_SIDE: break
        if kind != "window_capture" and tr.get("sourceWidth", 0) > 0: placeholder = tr
        time.sleep(0.5)
    else:
        if not placeholder:
            print(f"second recording skipped: {SRC_SECOND} showed no picture in {SR_SIZE_WAIT_S} s")
            cl.set_scene_item_enabled(SCENE, item, False)
            return False
        tr = placeholder    # the headset view before its first picture (100x100): recorded at SECOND_FALLBACK
    fix_second_size(cl, tr)
    rec = {"record_mode": SR_RECORD_WHILE_RECORDING, "path": folder, "rec_format": "mp4", "encoder": SR_ENCODER,
           "filename_formatting": f"{label}_second_%CCYY-%MM-%DD_%hh-%mm-%ss"}
    if SECOND_FILTER in [f["filterName"] for f in cl.get_source_filter_list(SRC_SECOND).filters]:
        cl.set_source_filter_settings(SRC_SECOND, SECOND_FILTER, rec, True)
    else:
        cl.create_source_filter(SRC_SECOND, SECOND_FILTER, "source_record_filter", rec)
    return True

def fixed_size(w, h):
    """the size the second recording keeps for its whole run: the source's size at the start, even numbers (NVENC);
    a placeholder size (the headset view shows 100x100 while it has no picture, 2026-12-11) gives SECOND_FALLBACK"""
    w, h = int(w or 0), int(h or 0)
    if w < SECOND_MIN_SIDE or h < SECOND_MIN_SIDE:
        return SECOND_FALLBACK
    return w // 2 * 2, h // 2 * 2


def fix_second_size(cl, tr):
    """F-004 (2026-12-10/11): Source Record restarts its file whenever its source changes size (the headset view at a
    cutscene, a window being sized), losing the seconds in between, and on 2026-12-11 that restart crashed OBS
    ("Cannot set the scaled resolution while the encoder is active", then a crash in end_data_capture_thread). A
    scaling filter AHEAD of Source Record keeps what it is given at one size for the whole recording."""
    w, h = fixed_size(tr.get("sourceWidth", 0), tr.get("sourceHeight", 0))
    want = {"resolution": f"{w}x{h}", "sampling": "bicubic", "undistort": False}
    names = [f["filterName"] for f in cl.get_source_filter_list(SRC_SECOND).filters]
    if SIZE_FILTER in names:
        cl.set_source_filter_settings(SRC_SECOND, SIZE_FILTER, want, True)
    else:
        cl.create_source_filter(SRC_SECOND, SIZE_FILTER, "scale_filter", want)
    cl.set_source_filter_enabled(SRC_SECOND, SIZE_FILTER, True)
    cl.set_source_filter_index(SRC_SECOND, SIZE_FILTER, 0)      # first: Source Record sees the fixed size
    return w, h


def split_target(t):
    exe, _, want = t.partition(":")
    return exe, (want or None)

def only_game_sound(cl):
    """0.141.1 (F-634): a new scene set gets OBS's own microphone and desktop sound by itself on some PCs. Everything in ours
    that can sound is muted but the game's, and looked at again; what cannot be muted stops the start."""
    names = [i["inputName"] for i in cl.get_input_list().inputs]
    special = cl.get_special_inputs()          # OBS's own desktop sound 1-2 and microphones 1-4 (None = not there)
    names += [v for v in (getattr(special, k) for k in special.attrs()) if v]
    muted = []
    for n in dict.fromkeys(names):
        if n == SRC_AUDIO: continue
        try:
            was = cl.get_input_mute(n).input_muted
        except Exception:            # noqa: BLE001 - a picture source: it has no sound to mute
            continue
        if was: continue
        cl.set_input_mute(n, True)
        if not cl.get_input_mute(n).input_muted:
            sys.exit(f"not recording: OBS would also record the sound of {n!r}, and it cannot be muted")
        muted.append(n)
    return muted

def cmd_start(exe, label, project, cls=None, also=None):
    if not take_start_lock():
        print(f"CLASH GUARD: another recorder start has been running for over {START_LOCK_WAIT_S // 60} min, so this "
              "one does not start (two at once crashed OBS on 2026-11-12). Look at OBS, then: obs-rec.py status")
        sys.exit(1)
    try:
        _start(exe, label, project, cls, also)
    finally:
        free_start_lock()


def _start(exe, label, project, cls=None, also=None):
    state = load_state()
    # The clash guard (tools/clash.py, 2026-11-05): OBS records one thing at a time. A second start used to re-point
    # the running recording at another window and folder, so a clip asked for by hand took over the BeG0nE recording.
    # Only while OBS is really up: a "recording" left in the state by a PC that was switched off does not count.
    cur = state.get("recording")
    if cur and obs_running():
        if not of_the_rider(cur) or STARTED_BY == "rider":
            print(f"CLASH GUARD: OBS is already recording {cur.get('exe', '?')} ({cur.get('label', '?')}, since "
                  f"{cur.get('since', '?')}), so a second recording does not start. Stop that one first: obs-rec.py stop")
            sys.exit(1)
        # F-670 (2026-12-26): a clip the person asked for was refused, and the `stop` after it ended the automatic working
        # video and reported that as the clip. The clip goes first now; the working video goes on after it.
        print("the automatic working video makes room for this clip and goes on after its `stop`")
        end_recording(connect(), state)
        state["resume"] = {k: cur.get(k) for k in ("exe", "label", "project")}
        save_state(state)
    elif state.pop("resume", None):
        save_state(state)
    for last in (False, True):
        cl = ensure_obs(state)
        wait_ready(cl)
        busy = in_use(cl)      # 0.141.1 (F-633): it used to stop the person's own recording and switch their scenes
        if busy:
            print(f"OBS is {busy} something that was started by hand, so nothing is recorded here and it is left alone")
            sys.exit(1)
        ensure_setup(cl, state)
        save_state(state)   # so `done` can put the user's own setup back even if the start fails below
        folder, second = point_all(cl, exe, label, project, cls, also)
        try:
            start_ms = start_recording(cl)
            break
        except NotRecording as e:
            # F-675 (2026-12-26): an OBS open since the morning refused nine starts in a row, each with a box on the
            # person's screen; a fresh one recorded at once. Ours is closed, box and all, and started once more.
            ours = close_ours(state)
            if last or not ours:
                sys.exit(f"{e}" + ("; it was closed, so no box stays on the screen" if ours else
                                   "; it was opened by hand, so it is left alone: answer its box"))
            print("OBS refused to record: it is started afresh, once")
            time.sleep(2)
    again = ["--size", f"{VIDEO_W}x{VIDEO_H}", "--fps", str(FPS)] + (["--mbps", f"{REC_MBPS:g}"] if REC_MBPS else []) + (
        ["--class", cls] if cls else []) + (["--also", also] if also else [])     # how the guard starts it once more
    also = second
    state["recording"] = {"exe": exe, "label": label, "folder": folder, "also": also, "since": time.strftime("%H:%M:%S"),
                          "project": project, "start_ms": start_ms, "by": STARTED_BY, "again": again}
    save_state(state)
    print(f"RECORDING {exe}{' + ' + also if also else ''} -> {folder} ({label})")
    start_guard()
    if not also:
        start_sim_watch(exe)
        print(f"  watching for the OpenXR Simulator preview (up to {SIM_WAIT_S // 60} min): it is added by itself if it opens")


def of_the_rider(rec):
    """is this the automatic working video (BeG0nE's rider started it), not a clip somebody asked for?"""
    return (rec or {}).get("by") == "rider"


def point_all(cl, exe, label, project, cls, also):
    """the folder and what is filmed: the game's window, its sound alone, and the second window; (folder, second's name)"""
    folder = os.path.join(REC_ROOT, project)
    os.makedirs(folder, exist_ok=True)
    cl.set_profile_parameter("SimpleOutput", "FilePath", folder)
    cl.set_profile_parameter("Output", "FilenameFormatting", f"{label}_%CCYY-%MM-%DD_%hh-%mm-%ss")
    point_sources(cl, window_spec(exe, cls))
    sim = None if also else window_spec(exe, sim=True, must=False)   # the simulator preview, if it is up already
    # no simulator preview: the headset view through the OBS Mirror, when that is installed and shows a picture
    mirror = not also and not sim and mirror_ready(cl) and point_second(cl, None, folder, label, kind=MIRROR_KIND)
    if not mirror:
        point_second(cl, window_spec(*split_target(also), sim=None) if also else sim, folder, label)
    muted = only_game_sound(cl)
    if muted: print("  muted, so only the game is heard: " + ", ".join(muted))
    return folder, MIRROR_LABEL if mirror else SIM_LABEL if sim else also

def record_start_ms(cl):
    """when this recording's first frame was, on the PC's clock (ms since 1970): now, less how long OBS has run it"""
    try:
        return int(time.time() * 1000 - (cl.get_record_status().output_duration or 0))
    except Exception:
        return int(time.time() * 1000)

def start_recording(cl):
    """start a fresh recording; returns when its first frame was (record_start_ms)"""
    if cl.get_record_status().output_active:
        write_sidecars(cl.stop_record().output_path, load_state().get("recording", {})); time.sleep(1)
    cl.start_record()
    for _ in range(START_CHECKS):   # OBS can accept the request and never start (seen 2026-10-08 during a driver update)
        time.sleep(START_CHECK_GAP_S)
        if cl.get_record_status().output_active: return record_start_ms(cl)
    raise NotRecording("OBS took the start request but is NOT recording: restart OBS (or the PC after a driver update) and retry")

# ---- The OpenXR Simulator's preview, recorded by itself (asked for by the maintainer, 2026-10-16). The preview opens
# only once the game's headset session starts, often well after the recording began, so `start` leaves a quiet
# watcher behind: when the preview appears it is added as the second window and the recording is restarted, so the
# game file and the "_second" preview file begin together (the path tested 2026-10-07; whether Source Record would
# pick up a window added mid-recording is not known). The first game file (launch to session start) is kept. The
# watcher ends when the recording stops or after SIM_WAIT_S.
def start_sim_watch(exe):
    hidden.background([os.path.abspath(__file__), "simwatch", exe])   # 0.125.1: a hidden console

def cmd_simwatch(exe):
    hidden.ensure_console()             # 0.125.1
    deadline = time.time() + SIM_WAIT_S
    while time.time() < deadline:
        rec = load_state().get("recording")
        if not rec or rec.get("exe", "").lower() != exe.lower() or rec.get("also"): return
        spec = window_spec(exe, sim=True, must=False)
        if spec:
            cl = connect()
            point_second(cl, spec, rec["folder"], rec["label"])
            start_ms = start_recording(cl)
            state = load_state()
            state["recording"]["start_ms"] = start_ms
            state["recording"]["also"] = SIM_LABEL
            state["recording"]["sim_since"] = time.strftime("%H:%M:%S")
            save_state(state)
            return
        time.sleep(SIM_POLL_S)

# ---- The guard (asked for by the maintainer, 2026-10-17: "can you add some sort of a checker that detects when obs
# stops mid recording?"). That day OBS crashed twice mid-session inside the Source Record add-on, and the crash
# boxes sat on the maintainer's screen while the session went on unrecorded. `start` leaves one guard per recording:
# every GUARD_POLL_S it asks whether OBS is still open, still recording and free of crash boxes. When it is not, the
# guard writes the break into BREAKS_LOG (the jitter reports quote it), closes the crash boxes, and starts a fresh
# recording if the game is still open (that start leaves its own guard). It ends with the recording.
def start_guard():
    hidden.background([os.path.abspath(__file__), "guard"])          # 0.125.1: a hidden console

def crash_boxes():
    """titles of OBS's crash boxes open on the screen right now"""
    u, found = ctypes.windll.user32, []
    def cb(h, _):
        if u.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, buf, 256)
            if buf.value in CRASH_BOXES: found.append(buf.value)
        return True
    u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)(cb), 0)
    return found

def log_break(rec, why, restarted):
    line = (f"{int(time.time() * 1000)}\t{rec.get('project', '')}\t{rec.get('start_ms', 0)}\t{why}\t"
            f"{'restarted' if restarted else 'not restarted'}\n")
    try:
        with open(BREAKS_LOG, "a", encoding="utf-8") as f: f.write(line)
    except OSError:
        pass

def guard_check(misses):
    """(why the recording broke or None, misses): OBS gone, a crash box up, or not recording; a WebSocket that does
    not answer counts only after GUARD_MISSES polls in a row (OBS can be busy for a moment)"""
    boxes = crash_boxes()
    if boxes: return "OBS showed " + " and ".join(f'"{b}"' for b in boxes), 0
    if not obs_running(): return "OBS closed", 0
    try:
        import obsws_python as obs
        cfg = json.load(open(OBS_CFG))
        cl = obs.ReqClient(host="localhost", port=cfg["server_port"], password=cfg.get("server_password", ""), timeout=5)
        try:
            return (None if cl.get_record_status().output_active else "OBS stopped recording"), 0
        finally:
            cl.disconnect()   # one left open each poll piled up in OBS (2026-10-17)
    except Exception:
        misses += 1
        return ("OBS stopped answering" if misses >= GUARD_MISSES else None), misses

def game_running(exe):
    out = hidden.run(["tasklist", "/fi", f"imagename eq {exe}", "/nh", "/fo", "csv"], capture_output=True,
                     creationflags=NO_WINDOW, text=True).stdout
    return exe.lower() in (out or "").lower()

def guard_stopped_it(since_ms):
    """Why OBS's recording-guard.lua stopped a recording after since_ms (its mark: '<unix s> TAB <why>'), else None."""
    try:
        t, _, why = open(GUARD_MARK, encoding="utf-8").read().partition("\t")
        return (why.strip() or "stopped") if int(t) * 1000 >= since_ms else None
    except (OSError, ValueError):
        return None

def drop_recording_state():
    state = load_state(); state.pop("recording", None); state.pop("resume", None); save_state(state)

def cmd_guard():
    hidden.ensure_console()             # 0.125.1
    rec = load_state().get("recording")
    if not rec: return
    mine, misses, gone = rec.get("start_ms"), 0, 0
    while True:
        time.sleep(GUARD_POLL_S)
        rec = load_state().get("recording")
        if not rec or rec.get("start_ms") != mine and not rec.get("sim_since"): return   # stopped, or a newer start
        if rec.get("sim_since"): mine = rec.get("start_ms")   # the simulator watcher restarted it on purpose
        if rec.get("exe"):   # 0.126.0 (issue #17): the game is gone, so nothing is left to record
            gone = 0 if game_running(rec["exe"]) else gone + 1
            if gone >= GUARD_GAME_GONE:
                try:
                    cmd_stop(whoever=True)
                except BaseException:   # noqa: BLE001 - OBS may be gone too; the state still goes
                    pass
                drop_recording_state()
                log_break(rec, "game closed, so the recording was stopped", False)
                return
        why, misses = guard_check(misses)
        if not why: continue
        mark = guard_stopped_it(rec.get("start_ms") or 0)
        if mark and why == "OBS stopped recording":   # stopped on purpose by OBS's recording guard: no restart
            drop_recording_state()
            log_break(rec, "OBS recording guard: " + mark, False)
            return
        if crash_boxes() or not obs_running() or why == "OBS stopped answering":
            if not close_ours(load_state()) and obs_running():   # (closing it clears the boxes too)
                drop_recording_state()
                log_break(rec, why + "; OBS was opened by hand, so it was left alone", False)
                return
            time.sleep(2)
        game_open = window_spec(rec.get("exe", ""), must=False) is not None
        if game_open:
            state = load_state(); state.pop("recording", None); save_state(state)
            r = hidden.run([sys.executable, os.path.abspath(__file__), "start", rec["exe"], rec["label"],
                                "--game", rec.get("project", ""), "--by", rec.get("by") or "hand"] + (rec.get("again") or []), capture_output=True, text=True, timeout=GUARD_RESTART_S)
            log_break(rec, why, r.returncode == 0)
        else:
            state = load_state(); state.pop("recording", None); save_state(state)
            log_break(rec, why, False)
        return

def cmd_sim(exe):
    """Is the OpenXR Simulator's preview up for this game? (what the watcher looks for)"""
    spec = window_spec(exe, sim=True, must=False)
    print(f"SIM PREVIEW {spec}" if spec else f"no simulator preview window for {exe}")

def cmd_check():
    """Is the game window source showing a picture? Prints PICTURE or BLACK with the mean brightness (0-255)."""
    import base64, io
    cl = connect()
    if not cl.get_record_status().output_active:
        print("not recording"); return
    shot = cl.get_source_screenshot(SRC_VIDEO, "png", 64, 36, -1).image_data
    data = base64.b64decode(shot.split(",", 1)[1])
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("L"); px = list(im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata())
        mean = sum(px) / max(1, len(px))
    except ImportError:
        mean = 255.0 if len(data) > 400 else 0.0   # no Pillow: a flat black png compresses to almost nothing
    print(f"{'BLACK' if mean < BLACK_MEAN else 'PICTURE'} {mean:.1f}")

def cmd_repoint(exe):
    """Point the sources at the game's window again, without stopping the recording."""
    cl = connect()
    state = load_state(); rec = state.get("recording", {})
    point_sources(cl, window_spec(exe, None))
    print(f"REPOINTED {exe} (recording {'on' if cl.get_record_status().output_active else 'off'}{', since ' + rec['since'] if rec.get('since') else ''})")

def second_file(rec, after_ms):
    """the newest '_second_' file of this recording, if it was written after `after_ms`"""
    folder = rec.get("folder")
    if not rec.get("also") or not folder or not os.path.isdir(folder): return None
    second = sorted((f for f in os.listdir(folder) if f.startswith(rec["label"] + "_second_") and f.endswith(".mp4")),
                    key=lambda f: os.path.getmtime(os.path.join(folder, f)))
    if second and os.path.getmtime(os.path.join(folder, second[-1])) * 1000 >= after_ms:
        return os.path.join(folder, second[-1])
    return None

def write_sidecars(path, rec, stop_ms=None):
    """<file>.json beside the main file and the second file: when each began and ended, on the PC's clock"""
    if not path or not rec.get("start_ms"): return None
    stop_ms = stop_ms or int(time.time() * 1000)
    time.sleep(2)   # Source Record closes its file a moment after the main one
    second = second_file(rec, rec["start_ms"])
    for f, window in ((path, "game window"), (second, rec.get("also"))):
        if not f: continue
        try:
            json.dump({"start_ms": rec["start_ms"], "stop_ms": stop_ms, "exe": rec.get("exe"), "label": rec.get("label"),
                       "project": rec.get("project"), "window": window, "file": os.path.basename(f),
                       "fps": FPS, "by": rec.get("by") or "hand"}, open(f + ".json", "w"), indent=1)
        except OSError:
            pass
    return second

def not_ours_to_stop(rec):
    """F-670: why this `stop` or `done` leaves the running recording alone, or "" """
    if not rec or of_the_rider(rec) == (STARTED_BY == "rider"):
        return ""
    if of_the_rider(rec):
        return (f"no clip is recording: only the automatic working video is ({rec.get('exe', '?')}, since "
                f"{rec.get('since', '?')}), and it goes on; it ends with the game")
    return f"a clip somebody asked for is recording ({rec.get('exe', '?')}, since {rec.get('since', '?')}), so it goes on"


def end_recording(cl, state):
    """stop what we record, keep its file and what stands beside it; the state goes back without it"""
    stop_ms = int(time.time() * 1000)
    path = cl.stop_record().output_path
    rec = state.pop("recording", {}); save_state(state)
    print(f"SAVED {path}")
    second = write_sidecars(path, rec, stop_ms)
    if rec.get("also"):
        print(f"SAVED {second}" if second else "SECOND FILE MISSING")


def cmd_stop(whoever=False):
    global STARTED_BY
    state = load_state()
    theirs = "" if whoever or not obs_running() else not_ours_to_stop(state.get("recording"))
    if theirs:
        print(theirs); return
    cl = connect()
    if not cl.get_record_status().output_active:
        state.pop("recording", None); save_state(state)   # 0.126.0 (issue #17): asked to stop, so no guard restarts it
        print("not recording"); return
    if not state.get("recording"):
        print("OBS is recording something that was not started here, so it is left alone (stop it in OBS)"); return
    end_recording(cl, state)
    back = None if whoever else state.pop("resume", None)
    save_state(state)
    if back and back.get("exe") and game_running(back["exe"]):
        STARTED_BY = "rider"
        try:
            cmd_start(back["exe"], back.get("label") or "begone", back.get("project") or "")
        except SystemExit as e:
            print(f"the automatic working video could not go on: {e}")

def cmd_done():
    state = load_state()
    theirs = not_ours_to_stop(state.get("recording")) if obs_running() else ""
    if theirs:
        print(theirs); return
    if obs_running():
        cl = connect()
        if not state.get("recording") and in_use(cl):
            print("OBS is busy with something that was started by hand: nothing touched. Run `done` again afterwards"); return
        if cl.get_record_status().output_active:
            stop_ms = int(time.time() * 1000)
            path = cl.stop_record().output_path
            write_sidecars(path, state.get("recording", {}), stop_ms)
            print("SAVED", path)
        if state.get("prev_collection"):
            # Source Record keeps its output open, and OBS then quits with "Source Cleanup Error" while it switches
            # collections (2026-10-17): take the add-on's filter off first
            try: cl.remove_source_filter(SRC_SECOND, SECOND_FILTER); time.sleep(1)
            except Exception: pass
            cl.set_current_scene_collection(state["prev_collection"])
        if state.get("prev_profile"): cl.set_current_profile(state["prev_profile"])
        time.sleep(1)
        if state.get("we_started_obs") and close_ours(state, force=False):
            for _ in range(CLOSE_CHECKS):   # started minimised to the tray, OBS can ignore a polite close
                time.sleep(CLOSE_CHECK_GAP_S)
                if not obs_running(): break
            else:
                close_ours(state)
    print("OBS back to", state.get("prev_profile", "its own profile"))
    try: os.remove(STATE)
    except OSError: pass

def main():
    a = apply_options(sys.argv[1:])
    if not a: sys.exit(__doc__)
    if a[0] == "start" and len(a) >= 3:
        project = a[a.index("--game") + 1] if "--game" in a else os.path.splitext(a[1])[0]
        opt = lambda k: a[a.index(k) + 1] if k in a else None
        cmd_start(a[1], a[2], project, opt("--class"), opt("--also"))
    elif a[0] == "simwatch" and len(a) >= 2: cmd_simwatch(a[1])
    elif a[0] == "guard": cmd_guard()
    elif a[0] == "sim" and len(a) >= 2: cmd_sim(a[1])
    elif a[0] == "stop": cmd_stop()
    elif a[0] == "check": cmd_check()
    elif a[0] == "repoint" and len(a) >= 2: cmd_repoint(a[1])
    elif a[0] == "done": cmd_done()
    elif a[0] == "status": print(json.dumps(load_state(), indent=1))
    else: sys.exit(__doc__)


if __name__ == "__main__":
    main()
