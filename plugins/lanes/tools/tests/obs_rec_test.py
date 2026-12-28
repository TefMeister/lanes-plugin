#!/usr/bin/env python3
"""obs_rec_test.py - obs-rec.py's start guards (0.113.1): OBS's video is reset only when it differs from ours, and only
one recorder start runs at a time. OBS 33.0.1 crashed inside obs_reset_video on 2026-11-12 when two game starts
overlapped and both re-sent the same video settings. No OBS is needed: the client is a stand-in.
    python tools/tests/obs_rec_test.py
"""
import importlib.util
import os
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("obs_rec", os.path.join(HERE, "..", "obs-rec.py"))
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

fails = 0


def check(ok, what):
    global fails
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        fails += 1


# ----- the video settings are sent only when they differ -----
same = SimpleNamespace(**R.video_wanted())
check(not R.video_differs(same), "OBS already at 1280x720, 60 fps: nothing is sent (no video reset)")
check(R.video_differs(SimpleNamespace(**dict(R.video_wanted(), base_width=1920))), "another canvas size is sent")
check(R.video_differs(SimpleNamespace(**dict(R.video_wanted(), fps_numerator=30))), "another frame rate is sent")


class FakeClient:
    def __init__(self, cur):
        self.cur, self.sent = cur, []

    def get_video_settings(self):
        return self.cur

    def set_video_settings(self, **kw):
        self.sent.append(kw)


def video_step(cl):
    """the two lines of ensure_setup that touch the video, as written there"""
    if R.video_differs(cl.get_video_settings()):
        cl.set_video_settings(numerator=R.FPS, denominator=1, base_width=R.VIDEO_W, base_height=R.VIDEO_H,
                              out_width=R.VIDEO_W, out_height=R.VIDEO_H)


src = open(os.path.join(HERE, "..", "obs-rec.py"), encoding="utf-8").read()
check("if video_differs(cl.get_video_settings()):\n        cl.set_video_settings(" in src,
      "ensure_setup asks OBS first and resets the video only on a difference")
cl = FakeClient(same)
video_step(cl)
video_step(cl)
check(cl.sent == [], "two starts in a row on a set-up OBS reset the video zero times")
cl = FakeClient(SimpleNamespace(**dict(R.video_wanted(), base_width=1920)))
video_step(cl)
check(len(cl.sent) == 1 and cl.sent[0]["base_width"] == 1280, "a different OBS is set once, to ours")

# ----- one start at a time -----
T = tempfile.mkdtemp()
lock = os.path.join(T, "start.lock")
check(R.take_start_lock(lock, wait_s=0), "the first start takes the lock")
t0 = time.time()
check(not R.take_start_lock(lock, wait_s=0.5, poll_s=0.1), "a second start does not get it while the first holds it")
check(time.time() - t0 >= 0.4, "the second start waited before giving up")
R.free_start_lock(lock)
check(not os.path.exists(lock), "the first start gives the lock back")

check(R.take_start_lock(lock, wait_s=0), "taken again")
threading.Timer(0.3, R.free_start_lock, args=(lock,)).start()
check(R.take_start_lock(lock, wait_s=3, poll_s=0.05), "a second start waits and goes on once the first is done")
R.free_start_lock(lock)

with open(lock, "w") as f:
    f.write("99999 0\n")
old = time.time() - 1000
os.utime(lock, (old, old))
check(R.take_start_lock(lock, wait_s=0, stale_s=300), "a lock left by a start that was cut off is taken over")
R.free_start_lock(lock)

# F-565 (0.138.1): starts that take and free the lock at the same moment (Windows says "access denied" while a file is
# just being deleted, and the start fell over it)
errors, holders, most = [], [], []


def hammer():
    end = time.time() + 1.0
    while time.time() < end:
        try:
            if R.take_start_lock(lock, wait_s=5, poll_s=0.001):
                holders.append(1)
                most.append(len(holders))
                holders.pop()
                R.free_start_lock(lock)
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))
            return


hammers = [threading.Thread(target=hammer) for _ in range(6)]
[t.start() for t in hammers], [t.join() for t in hammers]
check(not errors, "six starts at once for a second: none falls over the lock (%s)" % (errors[:1] or "%d takes" % len(most)))
check(max(most) == 1, "and never two at a time")

check("if not take_start_lock():" in src and "free_start_lock()" in src.split("def _start", 1)[0],
      "cmd_start holds the lock around the whole start and frees it afterwards")
check('if __name__ == "__main__":' in src, "the tool runs only when started, so it can be tested")

# ----- 0.113.2: a crashed OBS with its box up is closed and started again by the next start -----
ran, popened = [], []
R.obs_running = lambda: not ran           # running until taskkill ran
R.obs_stuck = lambda: False               # not the "Crash Detected" question
R.crash_boxes = lambda: ["OBS has crashed!"]
R.clear_crash_marks = lambda: None
R.connect = lambda: "client"
R.time = SimpleNamespace(sleep=lambda s: None, time=time.time, strftime=time.strftime, localtime=time.localtime)
R.subprocess = SimpleNamespace(run=lambda a, **k: ran.append(a), Popen=lambda a, **k: popened.append(a))
R.hidden = R.subprocess                    # 0.125.1: obs-rec starts programs through hidden.py
real_pids, R.obs_pids = R.obs_pids, lambda: [4242]
st = {"we_started_obs": True, "obs_pid": 4242}
cl = R.ensure_obs(st)
check(any("taskkill" in a[0] and "4242" in a and "/im" not in a for a in ran), "an OBS showing \"OBS has crashed!\" is closed before the start goes on")
check(len(popened) == 1 and st.get("we_started_obs") and cl == "client", "and started fresh, then reached")
ran.clear(); popened.clear()
R.crash_boxes = lambda: []
R.obs_running = lambda: True
R.ensure_obs({})
check(not ran and not popened, "a healthy OBS is left alone")

# ----- 0.141.1 (F-633): the person's own OBS is never closed, stopped or switched -----


def leaves(f, *a):
    try:
        f(*a)
    except SystemExit as e:
        return str(e.code or "exit")
    return ""


R.crash_boxes = lambda: ["OBS has crashed!"]
for whose in ({}, {"we_started_obs": True, "obs_pid": 77}):
    ran.clear(), popened.clear()
    said = leaves(R.ensure_obs, dict(whose))
    check("left alone" in said and not ran and not popened, "a crash box on an OBS the recorder did not open: left alone, and said")
R.crash_boxes = lambda: []
R.subprocess.run = lambda a, **k: SimpleNamespace(stdout='"obs64.exe","4242","Console","1","200 K"\n"obs64.exe","99","Console","1","2 K"\n')
check(real_pids() == [4242, 99], "the running OBS programs are read by number")
R.subprocess.run = lambda a, **k: ran.append(a)


class Obs:
    """an OBS that answers like the real one; what was changed in it is written down"""
    def __init__(self, recording=False, streaming=False, sounds=(), stubborn=()):
        self.recording, self.streaming, self.did = recording, streaming, []
        self.sounds, self.stubborn = dict(sounds), stubborn

    def get_record_status(self):
        return SimpleNamespace(output_active=self.recording, output_duration=0)

    def get_stream_status(self):
        return SimpleNamespace(output_active=self.streaming)

    def stop_record(self):
        self.did.append("stop")
        self.recording = False
        return SimpleNamespace(output_path="")

    def start_record(self):
        self.did.append("start")
        self.recording = True

    def get_input_list(self):
        return SimpleNamespace(inputs=[{"inputName": R.SRC_VIDEO}, {"inputName": R.SRC_AUDIO}])

    def get_special_inputs(self):
        return SimpleNamespace(attrs=lambda: ["desktop1", "mic1", "mic2"], desktop1="Desktop Audio", mic1="Mic/Aux", mic2=None)

    def get_input_mute(self, name):
        if name not in self.sounds:
            raise RuntimeError("no sound in it")
        return SimpleNamespace(input_muted=self.sounds[name])

    def set_input_mute(self, name, on):
        self.did.append("mute " + name)
        if name not in self.stubborn:
            self.sounds[name] = on

    def __getattr__(self, name):          # anything else that would change the person's setup
        return lambda *a, **k: self.did.append(name) or SimpleNamespace()


R.STATE = os.path.join(T, "state.json")
R.save_state({})
R.wait_ready = lambda cl: None
for kind in ("recording", "streaming"):
    theirs = Obs(**{kind: True})
    R.ensure_obs = lambda state: theirs
    check(leaves(R._start, "game.exe", "begone", "g") and not theirs.did, "the person's own %s goes on, nothing is started or switched" % kind)
    R.connect = lambda: theirs
    R.cmd_done()
    check(not theirs.did, "... `done` leaves it alone too")
theirs = Obs(recording=True)
R.cmd_stop()
check(not theirs.did, "... and so does `stop`")
R.save_state({"recording": {"label": "x"}})
R.cmd_stop()
check(theirs.did == ["stop"], "a recording of our own is stopped as before")

# ----- 0.141.1 (F-634): only the game can be heard -----
fresh = Obs(sounds={"Desktop Audio": False, "Mic/Aux": False, R.SRC_AUDIO: False})
check(R.only_game_sound(fresh) == ["Desktop Audio", "Mic/Aux"] and not fresh.sounds[R.SRC_AUDIO], "a microphone and the desktop's sound are muted, the game's is not")
check(R.only_game_sound(fresh) == [] and len(fresh.did) == 2, "... once")
check("cannot be muted" in leaves(R.only_game_sound, Obs(sounds={"Mic/Aux": False}, stubborn=("Mic/Aux",))), "one that stays loud stops the recording")
check(src.index("only_game_sound(cl)\n") < src.index("return folder, MIRROR_LABEL") and src.index(
      "= point_all(cl") < src.index("start_ms = start_recording(cl)\n            break"), "looked at before every recording starts")
check(R.apply_options(["start", "g.exe", "begone", "--by", "rider"]) == ["start", "g.exe", "begone"] and R.STARTED_BY == "rider", "the rider says that it asked")

# ----- 0.143.1 (F-675): an OBS that refuses to record is closed, its box with it, and started afresh once -----
R.STARTED_BY = "hand"


class Refuses(Obs):
    def start_record(self):
        self.did.append("start")


R.START_CHECKS, R.obs_running, R.REC_ROOT = 2, (lambda: True), T
R.ensure_setup = lambda cl, state: None
R.point_all = lambda cl, exe, label, project, cls, also: (T, also)
R.start_guard = lambda: ran.append(["guard"])
R.start_sim_watch = lambda exe: None
R.obs_pids = lambda: [4242]
real_ensure = R.ensure_obs


def with_obs(*lineup, ours=True):
    """each start of OBS gives the next one of the line-up"""
    line, given = list(lineup), []

    def ensure(state):
        given.append(line.pop(0))
        state.update({"we_started_obs": True, "obs_pid": 4242} if ours else {})
        R.connect = lambda: given[-1]
        return given[-1]
    R.ensure_obs = ensure
    ran.clear()
    return given


R.save_state({})
good = Obs()
given = with_obs(Refuses(), good)
check(leaves(R._start, "game.exe", "clip", "g") == "" and len(given) == 2 and good.recording, "the second, fresh OBS records")
check(any("taskkill" in a[0] and "4242" in a for a in ran), "the one that refused is closed, and its box with it")
R.save_state({})
given = with_obs(Refuses(), Refuses(), Obs())
said = leaves(R._start, "game.exe", "clip", "g")
check(len(given) == 2 and "no box stays" in said and sum("taskkill" in a[0] for a in ran) == 2, "refused twice: closed, said, no third try (%s)" % said[-50:])
R.save_state({})
given = with_obs(Refuses(), Obs(), ours=False)
said = leaves(R._start, "game.exe", "clip", "g")
check(len(given) == 1 and "left alone" in said and not any("taskkill" in a[0] for a in ran), "an OBS opened by hand is not closed for it")

# ----- 0.143.1 (F-670): a clip and the automatic working video never end each other -----
R.game_running = lambda exe: True
one = Obs()
with_obs(one, one, one, one)
R.save_state({})
R.STARTED_BY = "rider"
R._start("game.exe", "begone", "g")
R.STARTED_BY = "hand"
one.did.clear()
R.cmd_stop(), R.cmd_done()
check(not one.did and R.load_state()["recording"]["by"] == "rider", "`stop` and `done` by hand leave the working video on")
R.apply_options(["--size", "3440x1440", "--mbps", "40"])
R._start("game.exe", "sky", "g")
rec = R.load_state()["recording"]
check(one.did == ["stop", "start"] and rec["label"] == "sky" and rec["by"] == "hand", "a clip asked for takes over (%s)" % one.did)
check(rec["again"] == ["--size", "3440x1440", "--fps", "60", "--mbps", "40"], "how it was asked for is kept for the guard's restart (%s)" % rec["again"])
R.STARTED_BY = "rider"
one.did.clear()
R.cmd_stop(), R.cmd_done()
check(not one.did and one.recording, "the rider does not end the clip")
R.STARTED_BY = "hand"
R.cmd_stop()
rec = R.load_state()["recording"]
check(one.did == ["stop", "start"] and rec["by"] == "rider" and rec["label"] == "begone", "after the clip the working video goes on")
R.cmd_stop(whoever=True)
check(not one.recording and "recording" not in R.load_state(), "the guard ends whatever runs when the game is gone")
check('(rec.get("again") or [])' in src, "the guard starts it as it was asked for")
R.VIDEO_W, R.VIDEO_H, R.REC_MBPS, R.STARTED_BY = 1280, 720, None, "hand"

# 0.119.0: size, frame rate and a fixed bitrate (Developer PC 2026-11-20, the sky's grain lost at 720p with the presets)
check(R.rate_settings() == [], "no --mbps: the preset stays")
rest = R.apply_options(["start", "game.exe", "sky", "--size", "3440x1440", "--fps", "30", "--mbps", "60", "--game", "g"])
check(rest == ["start", "game.exe", "sky", "--game", "g"], "the new options are taken out, the rest kept")
check((R.VIDEO_W, R.VIDEO_H, R.FPS) == (3440, 1440, 30), "--size and --fps set the video")
check(("SimpleOutput", "VBitrate", "60000") in R.rate_settings() and ("SimpleOutput", "RecQuality", "Stream")
      in R.rate_settings(), "--mbps 60 records at a fixed 60 Mbps")
check(R.video_wanted()["output_width"] == 3440, "and OBS is asked for that size")
R.screen_size = lambda: (2560, 1440)
R.apply_options(["--size", "native"])
check((R.VIDEO_W, R.VIDEO_H) == (2560, 1440), "--size native takes the screen's real size")

print()
# F-004 (2026-12-11): the second recording keeps one size; a placeholder size is never locked (NVENC refused 100x100)
check(getattr(R, "fixed_size", None) is not None and R.fixed_size(1279, 721) == (1278, 720),
      "F-004: the second recording's fixed size is the source's own, even numbers")
check(getattr(R, "fixed_size", None) is not None and R.fixed_size(100, 100) == R.SECOND_FALLBACK,
      "F-004: the headset view's 100x100 placeholder gives the fallback size, never 100x100")
print("obs_rec_test.py: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
