"""A memory guard for the free local AI makers (Lanes 0.138.1, F-552).

2026-12-23: ComfyUI claimed 28.7 GB for a batch of pictures on a 32 GB PC with nine windows open. Free memory went from
13.9 GB to 2 GB inside a minute and other windows' work was stopped. So each script that loads a model:
  1. begin(): one maker at a time on this PC; an idle ComfyUI is asked to give its memory back before another maker
     loads; and it does not start with too little left (START_GB), saying what holds the memory;
  2. look(), every second while it works: under LOW_GB OUR jobs leave ComfyUI's queue, the models are given back and it
     stops. Jobs somebody else put there stay (0.141.2, F-619: the whole queue was cleared, the person's own jobs too).
"Left" is counted with the page file, the way Windows counts it when a program asks for memory.
LANES_MAKERS_START_GB / LANES_MAKERS_LOW_GB change the two limits (0 = off). Exit code STOPPED = stopped for memory.
Tests: LANES_MAKERS_ROOM names a file with "<real> <left>" in it, read instead of the PC's memory; LANES_MAKERS_NOTE.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

START_GB = {"pictures": 20.0, "TRELLIS.2": 14.0, "sounds": 10.0}      # what each claims when it loads, and some to spare
AGAIN_GB = 8.0          # ComfyUI used for the same in the last minutes has its model loaded: the next one needs little
LOADED_S = 600          # how long it counts as loaded
LOW_GB = 6.0            # stop under this much left with the page file ...
LOW_REAL_GB = 2.0       # ... or this much real memory
WAIT_S = 900            # how long one maker waits for another to finish
STOPPED = 4
NOTE = os.environ.get("LANES_MAKERS_NOTE") or os.path.join(tempfile.gettempdir(), "lanes-maker.json")   # who is at work


def room():
    """(real memory free, memory left with the page file), GB; (999, 999) where it cannot be told"""
    if os.environ.get("LANES_MAKERS_ROOM"):
        with open(os.environ["LANES_MAKERS_ROOM"], encoding="ascii") as f:
            real, left = f.read().split()
        return float(real), float(left)
    if os.name != "nt":
        try:
            with open("/proc/meminfo", encoding="ascii") as f:
                m = {k: int(v.split()[0]) / 2**20 for k, v in (line.split(":", 1) for line in f)}
            return m["MemAvailable"], m["MemAvailable"] + m.get("SwapFree", 0)
        except (OSError, KeyError, ValueError):
            return 999.0, 999.0
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "total_page", "free_page", "total_v", "free_v", "ext")]
    s = Status(size=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
        return 999.0, 999.0
    return s.free / 2**30, s.free_page / 2**30


def limit(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def holders():
    """the three programs that claim the most memory, in words"""
    if os.name != "nt":
        return ""
    ask = ("Get-Process | Group-Object ProcessName | ForEach-Object { '{0:N1} GB {1} ({2})' -f "
           "(($_.Group | Measure-Object PrivateMemorySize64 -Sum).Sum / 1GB), $_.Name, $_.Count } | "
           "Sort-Object { [double]($_ -split ' ')[0] } -Descending | Select-Object -First 3")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True, timeout=20,
                           creationflags=0x08000000)     # window-ok: no window, output captured
        return ", ".join(line.strip() for line in r.stdout.splitlines() if line.strip())
    except (OSError, subprocess.SubprocessError):
        return ""


def alive(pid):
    if os.name != "nt":
        return os.path.exists("/proc/%d" % pid)
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, int(pid))
    if not h:
        return False
    code = ctypes.c_ulong()
    k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
    k.CloseHandle(ctypes.c_void_p(h))
    return code.value == 259                             # still running


def _note():
    try:
        with open(NOTE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write(maker, what, busy):
    try:
        with open(NOTE + ".new", "w", encoding="utf-8") as f:
            json.dump({"maker": maker, "what": what, "pid": os.getpid(), "at": time.time(), "busy": busy}, f)
        os.replace(NOTE + ".new", NOTE)
    except OSError:
        pass


def post(url, path, body):
    urllib.request.urlopen(urllib.request.Request(url + path, data=json.dumps(body).encode(),
                                                  headers={"Content-Type": "application/json"}), timeout=10).read()


def running_ids(url):
    """the numbers of the jobs ComfyUI works on right now"""
    try:
        with urllib.request.urlopen(url + "/queue", timeout=5) as r:
            return [str(j[1]) for j in json.load(r).get("queue_running", [])]
    except (OSError, ValueError, LookupError, TypeError):
        return []


def let_go(url, ours=()):
    """ask ComfyUI to give its models' memory back; ours: our own jobs, taken out of its queue first, and stopped when one
    of them is what it works on"""
    ask = [("/queue", {"delete": list(ours)})] if ours else []
    ask += [("/interrupt", {"prompt_id": i}) for i in running_ids(url) if i in ours] if ours else []
    for path, body in ask + [("/free", {"unload_models": True, "free_memory": True})]:
        try:
            post(url, path, body)
        except (OSError, ValueError):
            pass


def comfy_idle():
    """the address of a ComfyUI that is open with nothing to do, else \"\" """
    for url in ([os.environ["LANES_COMFY_URL"].rstrip("/")] if os.environ.get("LANES_COMFY_URL") else
                ["http://127.0.0.1:8188", "http://127.0.0.1:8000"]):
        try:
            with urllib.request.urlopen(url + "/queue", timeout=2) as r:
                q = json.load(r)
            return "" if q.get("queue_running") or q.get("queue_pending") else url
        except (OSError, ValueError):
            continue
    return ""


class Guard:
    def __init__(self, maker, url, what):
        self.maker, self.url, self.what, self.least = maker, url, what, 999.0
        self.ours = []                        # the numbers ComfyUI gave our jobs

    def look(self):
        """call it about once a second while the maker works"""
        real, left = room()
        self.least = min(self.least, left)
        low = limit("LANES_MAKERS_LOW_GB", LOW_GB)
        if low and (left < low or real < min(low, LOW_REAL_GB)):
            if self.url:
                let_go(self.url, self.ours)
            print("STOPPED for memory: %.1f GB left with the page file (%.1f GB real). %s was stopped and gives its memory "
                  "back; close something and start again." % (left, real, self.maker), flush=True)
            _write(self.maker, "", False)
            if threading.current_thread() is not threading.main_thread():
                os._exit(STOPPED)
            sys.exit(STOPPED)

    def watch(self):
        """for a maker that works inside this very program: look() from a thread of its own"""
        def run():
            while True:
                self.look()
                time.sleep(1)
        threading.Thread(target=run, daemon=True).start()
        return self

    def end(self):
        _write(self.maker, self.what, False)


def begin(maker, url="", what="", wait_s=WAIT_S):
    """what: pictures or sounds, for ComfyUI, which does both. One maker at a time, and only with room for it; the Guard to look() with"""
    end, said = time.time() + wait_s, False
    while True:
        n = _note()
        if not n.get("busy") or n.get("maker") == maker or not alive(n.get("pid") or 0):
            break
        if time.time() >= end:
            print("STOPPED: %s is still at work on this PC; one maker at a time." % n["maker"], flush=True)
            sys.exit(STOPPED)
        if not said:
            print("waiting: %s is at work; one maker at a time on a PC" % n["maker"], flush=True)
            said = True
        time.sleep(2)
    if maker != "ComfyUI":
        idle = comfy_idle()
        if idle:
            let_go(idle)
            time.sleep(2)
    need = START_GB.get(what or maker, 10.0)
    if maker == "ComfyUI" and n.get("maker") == maker and n.get("what") == what and time.time() - n.get("at", 0) < LOADED_S:
        need = AGAIN_GB
    need = limit("LANES_MAKERS_START_GB", need)
    left = room()[1]
    if left < need:
        print("NOT STARTED: %s needs about %.0f GB left with the page file, and there is %.1f GB. Holding the most: %s. "
              "Close something and start again." % (what and "%s for %s" % (maker, what) or maker, need, left, holders() or "not known"), flush=True)
        sys.exit(STOPPED)
    _write(maker, what, True)
    return Guard(maker, url, what)
