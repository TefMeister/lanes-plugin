"""vb_pad - a real Xbox pad drives the VR Bench pretend controllers, so a VR game on the OpenXR Simulator plays like
the flat game (2026-12-08).

Tefa: "i would need to have the movement and shooting of the normal game with the gamepad for this, so i can use
keyboard and mouse for enhanced vr presence later", then "extend that way of doing things into all games, re8 as well".
The keyboard and mouse are never read or touched.

    left stick      -> the left controller's stick (walking)
    right stick x   -> the right controller's stick (the game's own turning)
    right stick y   -> the simulator's head tilts up / down (looking), up to PITCH_LIMIT_DEG
    LT / RT         -> left / right trigger      LB / RB -> left / right grip
    A / B           -> right A / B               X / Y   -> left X / Y
    stick clicks    -> the matching stick click  Start / Back -> left / right menu button
Both hands are held still in front of the head; the gun (right) hand points where the head looks, so shots go to
the middle of the view. The layer must be switched on for the game (`vrbench.py start <game>`); this only writes
the input file and the simulator's head command.

    python vb_pad.py run        drive (stops when the stop file appears or the window closes)
"""
import ctypes
import math
import os
import sys
import time

import vb_input
import vb_settings as S

DEADZONE = 0.12                 # stick travel ignored around the middle (a resting stick drifts a little)
PITCH_LIMIT_DEG = 70.0          # how far the head tilts up or down
PITCH_SPEED_DEG = 110.0         # degrees per second at full stick
RATE_HZ = 60.0
HEAD = (S.DEFAULT_HEAD["x"], S.DEFAULT_HEAD["y"], S.DEFAULT_HEAD["z"])
RIGHT_HAND = (0.17, -0.27, -0.36)    # from the eyes: right, down, forward (metres)
LEFT_HAND = (-0.17, -0.30, -0.33)
HEAD_RESEND_DEG = 0.2           # the head command is written again only when the tilt changed this much
STOP_FILE = os.path.join(S.STATE_DIR, "pad.stop")
PID_FILE = os.path.join(S.STATE_DIR, "pad.pid")


class PadState:
    def __init__(self):
        self.lx = self.ly = self.rx = self.ry = 0.0
        self.lt = self.rt = 0.0
        self.a = self.b = self.x = self.y = False
        self.lb = self.rb = self.ls = self.rs = self.start = self.back = False


# ---- reading the pad (XInput) -----------------------------------------------------------------------------------
class _Gamepad(ctypes.Structure):
    _fields_ = [("wButtons", ctypes.c_ushort), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class _State(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_uint), ("Gamepad", _Gamepad)]


_xinput = None


def _dll():
    global _xinput
    if _xinput is None:
        for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                _xinput = ctypes.WinDLL(name)
                break
            except OSError:
                continue
    return _xinput


def read_pad(index=0):
    """the pad's state now, or None when no pad is connected in that slot"""
    dll = _dll()
    if dll is None:
        return None
    st = _State()
    if dll.XInputGetState(index, ctypes.byref(st)) != 0:
        return None
    g = st.Gamepad
    p = PadState()
    p.lx, p.ly = g.sThumbLX / 32767.0, g.sThumbLY / 32767.0
    p.rx, p.ry = g.sThumbRX / 32767.0, g.sThumbRY / 32767.0
    p.lt, p.rt = g.bLeftTrigger / 255.0, g.bRightTrigger / 255.0
    w = g.wButtons
    p.start, p.back, p.ls, p.rs = bool(w & 0x10), bool(w & 0x20), bool(w & 0x40), bool(w & 0x80)
    p.lb, p.rb = bool(w & 0x100), bool(w & 0x200)
    p.a, p.b, p.x, p.y = bool(w & 0x1000), bool(w & 0x2000), bool(w & 0x4000), bool(w & 0x8000)
    return p


# ---- the mapping (pure: tested in tests/vb_pad_test.py) ---------------------------------------------------------
def _dz(v):
    v = max(-1.0, min(1.0, v))
    if abs(v) <= DEADZONE:
        return 0.0
    return math.copysign((abs(v) - DEADZONE) / (1.0 - DEADZONE), v)


def next_pitch(pitch_deg, ry, dt):
    """the head's new tilt after dt seconds with the right stick at ry (up = look up)"""
    p = pitch_deg + _dz(ry) * PITCH_SPEED_DEG * dt
    return max(-PITCH_LIMIT_DEG, min(PITCH_LIMIT_DEG, p))


def _hand_at(offset, pitch_deg):
    """a point held in front of the eyes, turned with the head's tilt about the eyes"""
    t = math.radians(pitch_deg)
    dx, dy, dz = offset
    y = dy * math.cos(t) - dz * math.sin(t)
    z = dy * math.sin(t) + dz * math.cos(t)
    return (HEAD[0] + dx, HEAD[1] + y, HEAD[2] + z)


def frame(p, pitch_deg):
    """one input frame for the layer from the pad state and the head's tilt"""
    inp = vb_input.Input().mode(poses="set", buttons="set")
    right = vb_input.pose_from_ypr(_hand_at(RIGHT_HAND, pitch_deg), 0.0, pitch_deg)
    left = vb_input.pose_from_ypr(_hand_at(LEFT_HAND, pitch_deg), 0.0, pitch_deg)
    inp.hand(S.HAND_LEFT, grip=left, aim=left, trigger=round(p.lt, 3), squeeze=1.0 if p.lb else 0.0,
             stick=(round(_dz(p.lx), 3), round(_dz(p.ly), 3)), x=p.x, y=p.y, menu=p.start, stick_click=p.ls)
    inp.hand(S.HAND_RIGHT, grip=right, aim=right, trigger=round(p.rt, 3), squeeze=1.0 if p.rb else 0.0,
             stick=(round(_dz(p.rx), 3), 0.0), a=p.a, b=p.b, menu=p.back, stick_click=p.rs)
    return inp


# ---- the loop -----------------------------------------------------------------------------------------------------
def run(rate_hz=RATE_HZ):
    import vb_sim
    os.makedirs(S.STATE_DIR, exist_ok=True)
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))
    pitch, sent_pitch, last = 0.0, None, time.monotonic()
    neutral = PadState()
    try:
        while not os.path.exists(STOP_FILE):
            now = time.monotonic()
            dt, last = min(0.1, now - last), now
            p = read_pad() or neutral
            pitch = next_pitch(pitch, p.ry, dt)
            if sent_pitch is None or abs(pitch - sent_pitch) >= HEAD_RESEND_DEG:
                vb_sim.head(HEAD[0], HEAD[1], HEAD[2], 0.0, pitch)
                sent_pitch = pitch
            try:
                vb_input.write(frame(p, pitch))
            except OSError:
                pass                         # the layer held the file this instant: the next frame writes it
            time.sleep(max(0.0, 1.0 / rate_hz - (time.monotonic() - now)))
    finally:
        try:   # let the runtime's own answers through again (no pretend hands held after the pad stops)
            vb_input.write(vb_input.Input().mode(poses="pass", buttons="pass"))
        except OSError:
            pass
        for f in (PID_FILE, STOP_FILE):
            try:
                os.remove(f)
            except OSError:
                pass


def running_pid():
    try:
        pid = int(open(PID_FILE).read().strip())
    except (OSError, ValueError):
        return None
    try:   # is that process still alive (Windows: OpenProcess + exit code)
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return None
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return pid if code.value == 259 else None
    except Exception:  # noqa: BLE001
        return None


def start():
    if running_pid():
        print("VR Bench pad: already driving.")
        return 0
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import hidden
    hidden.background([os.path.abspath(__file__), "run"])
    for _ in range(30):
        if running_pid():
            break
        time.sleep(0.1)
    pad = read_pad()
    print("VR Bench pad: driving the pretend controllers%s." % ("" if pad else " (no pad found yet: plug one in, it is picked up)"))
    return 0


def stop():
    if not running_pid():
        print("VR Bench pad: not running.")
        return 0
    os.makedirs(S.STATE_DIR, exist_ok=True)
    open(STOP_FILE, "w").close()
    for _ in range(30):
        if not running_pid():
            break
        time.sleep(0.1)
    print("VR Bench pad: stopped; the game gets the runtime's own controllers again.")
    return 0


def status():
    pid = running_pid()
    print("VR Bench pad: %s; pad %s." % ("driving (pid %d)" % pid if pid else "not running",
                                         "connected" if read_pad() else "not found"))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1:2] or ["status"]
    sys.exit({"run": lambda: run() or 0, "start": start, "stop": stop, "status": status}.get(cmd[0], status)())
