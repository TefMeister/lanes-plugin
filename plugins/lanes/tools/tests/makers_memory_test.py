"""makers_memory_test.py - the free local AI makers leave this PC enough memory (tools/makers/scripts/_memory.py, F-552).

2026-12-23: a batch of pictures claimed 28.7 GB on a 32 GB PC; 2 GB was left and other windows' work was stopped. A
pretend ComfyUI and a pretend memory reading; the real comfy_gen.py runs against them. Exit 0 = pass."""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "makers", "scripts")
T = tempfile.mkdtemp(prefix="lanes-makers-mem-")
ROOM, NOTE = os.path.join(T, "room.txt"), os.path.join(T, "note.json")
os.environ.update(LANES_MAKERS_ROOM=ROOM, LANES_MAKERS_NOTE=NOTE)
for k in ("LANES_MAKERS_START_GB", "LANES_MAKERS_LOW_GB"):
    os.environ.pop(k, None)
sys.path.insert(0, SCRIPTS)
import _memory  # noqa: E402

fails, ASKED, DONE_AFTER = 0, [], [2]


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


RUNNING, SENT = [], []


class H(http.server.BaseHTTPRequestHandler):
    looks = 0

    def answer(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/queue":
            return self.answer({"queue_running": [[1, i, {}, {}, []] for i in RUNNING], "queue_pending": []})
        if self.path.startswith("/history"):
            H.looks += 1
            if H.looks >= DONE_AFTER[0]:
                return self.answer({"p1": {"status": {}, "outputs": {"7": {"images": [{"subfolder": "", "filename": "a.png"}]}}}})
        self.answer({})

    def do_POST(self):
        SENT.append((self.path, self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()))
        ASKED.append(self.path)
        self.answer({"prompt_id": "p1"})

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["LANES_COMFY_URL"] = "http://127.0.0.1:%d" % srv.server_address[1]


def room(real, left):
    with open(ROOM + ".new", "w") as f:
        f.write("%s %s" % (real, left))
    os.replace(ROOM + ".new", ROOM)


def picture(done_after=2):
    H.looks, DONE_AFTER[0] = 0, done_after
    ASKED.clear()
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "comfy_gen.py"), "a mug", "t", "1"], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


room(13.9, 15.0)
rc, out = picture()
check(rc == _memory.STOPPED and "NOT STARTED" in out and "/prompt" not in ASKED, "15 GB left: no picture is started")
check(os.name != "nt" or "GB " in out.split("Holding the most:")[-1], "and it says what holds the memory")
room(18, 30)
rc, out = picture()
check(rc == 0 and "OUT" in out, "30 GB left: the picture is made")
room(6, 11)
rc, out = picture()
check(rc == 0 and "OUT" in out, "the next one, with the model already loaded, needs only a little")
room(18, 30)
threading.Timer(1.5, room, (2.5, 4.0)).start()
RUNNING[:] = ["p1"]
rc, out = picture(done_after=99)
check(rc == _memory.STOPPED and "STOPPED for memory" in out, "memory runs out while it works: it stops")
check(ASKED[-3:] == ["/queue", "/interrupt", "/free"], "and our job leaves ComfyUI's queue and its models are given back (%s)" % ASKED)
check('"clear"' not in str(SENT) and ("/queue", '{"delete": ["p1"]}') in SENT, "... never the whole queue: other jobs stay (F-619)")
room(18, 30)
threading.Timer(1.5, room, (2.5, 4.0)).start()
RUNNING[:] = ["somebody-elses"]
rc, out = picture(done_after=99)
check(rc == _memory.STOPPED and "/interrupt" not in ASKED, "somebody else's job that is being made is not stopped (%s)" % ASKED)
RUNNING.clear()

# one maker at a time
room(18, 30)
busy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
with open(NOTE, "w") as f:
    json.dump({"maker": "TRELLIS.2", "what": "", "pid": busy.pid, "at": time.time(), "busy": True}, f)
t0 = time.time()
g = _memory.begin("ComfyUI", os.environ["LANES_COMFY_URL"], "pictures")
check(time.time() - t0 >= 2, "a second maker waits for the first to finish")
g.end()
busy.wait()
ASKED.clear()
_memory.begin("TRELLIS.2").end()
check(ASKED == ["/free"], "an idle ComfyUI gives its memory back before TRELLIS.2 loads")
real, left = (os.environ.pop("LANES_MAKERS_ROOM"), _memory.room())[1]
check(0 < real <= left or left >= 0.1, "this PC's own memory is read (%.1f GB free, %.1f GB with the page file)" % (real, left))
for f in ("comfy_gen.py", "comfy_img2img.py", "comfy_sfx.py", "trellis2_make.py", "make_pictures.py"):
    with open(os.path.join(SCRIPTS, f), encoding="utf-8") as h:
        src = h.read()
    compile(src, f, "exec")
    check("_memory" in src, f + " goes through the guard")
sys.exit(1 if fails else 0)
