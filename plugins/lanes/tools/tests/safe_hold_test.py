#!/usr/bin/env python3
"""safe_hold_test.py - everything is looked at in the holding folder before anything is installed (0.140.0).

A made-up list, a small web server on this PC as "the internet", a git repo in a temporary folder. Nothing real is fetched,
nothing is installed. Exit 0 = pass."""
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
W = tempfile.mkdtemp(prefix="lanes-hold-test-")
os.environ.update(LANES_CONFIG=os.path.join(W, "lanes.conf"), LANES_STATE_DIR=os.path.join(W, "state"),
                  LANES_HOLDING=os.path.join(W, "holding"), LANES_KNOWN_GOOD=os.path.join(W, "list.json"),
                  LANES_SAFE_FAKE=os.path.join(W, "fake.json"))
sys.path.insert(0, TOOLS)
import safe_get as G  # noqa: E402
import safe_hold as H  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    print(("  ok   " if ok else "FAIL: ") + what)
    bad += not ok


def put(path, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def git(*a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=", *a],
                          capture_output=True, text=True).stdout.strip()


def said(fn, *a):
    out, old = io.StringIO(), sys.stdout
    sys.stdout = out
    try:
        code = fn(*a)
    finally:
        sys.stdout = old
    return code, out.getvalue()


# ---- a made-up internet
made = io.BytesIO()
with zipfile.ZipFile(made, "w") as z:
    z.writestr("tool/run.py", "import os\nexec(base64.b64decode('eA=='))\nopen(os.path.expanduser('~/.ssh/id_rsa'))\n")
    z.writestr("tool/start.pth", "import tool.run\n")
    z.writestr("tool/tool.exe", "MZ")
SERVED = {"/tool.zip": made.getvalue(), "/plain.zip": b"nothing to see", "/swapped.zip": b"somebody changed this"}
ASKED = []


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ASKED.append(self.path)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(SERVED[self.path])

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=server.serve_forever, daemon=True).start()
NET = "http://127.0.0.1:%d" % server.server_port

src = os.path.join(W, "src")
git("init", "-q", "-b", "main", src)
git("-C", src, "config", "uploadpack.allowAnySHA1InWant", "true")
put(os.path.join(src, "a.py"), "import subprocess\nprint('hello')\n")
git("-C", src, "add", "-A")
git("-C", src, "commit", "-q", "-m", "one")
one = git("-C", src, "rev-parse", "HEAD")


def sha(b):
    return hashlib.sha256(b).hexdigest()


entries = [
    {"id": "DL-001", "kind": "url", "source": NET + "/tool.zip", "sha256": sha(SERVED["/tool.zip"])},
    {"id": "DL-002", "kind": "url", "source": NET + "/plain.zip", "sha256": sha(SERVED["/plain.zip"])},
    {"id": "DL-003", "kind": "url", "source": NET + "/swapped.zip", "sha256": sha(b"what we tried")},
    {"id": "DL-004", "kind": "git", "source": "maker/tool", "commit": one, "url": src},
    {"id": "DL-005", "kind": "url", "source": NET + "/model.safetensors", "sha256": sha(b"numbers")},
]
if os.name == "nt":             # a real program that comes in through the real door, not copied in by this test (0.140.2)
    with open(os.path.join(os.environ["SystemRoot"], "System32", "where.exe"), "rb") as f:
        SERVED["/try.exe"] = f.read()
    entries.append({"id": "DL-006", "kind": "url", "source": NET + "/try.exe", "sha256": sha(SERVED["/try.exe"])})
for e in entries:
    e.update(listed="2026-12-25", tried="here")
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 6, "entries": entries})
put(os.environ["LANES_SAFE_FAKE"], {})
put(os.environ["LANES_CONFIG"], "")

print("fetching into the holding folder")
code, words = said(H.fetch, [])
rows = H.read_report()["rows"]
check(rows["DL-001"]["color"] == rows["DL-002"]["color"] == rows["DL-004"]["color"] == "GREEN", "what fits the list is held")
check(rows["DL-003"]["color"] == "RED" and not os.path.exists(os.path.join(H.home(), "DL-003")) and code == 1,
      "a swapped file is refused, thrown away, and the report says so")
check(rows["DL-005"]["color"] == "NOT HELD" and "/model.safetensors" not in ASKED and "only numbers" in words,
      "a model's numbers are not fetched here, and that is said")
check(not os.path.exists(os.environ["LANES_STATE_DIR"]), "it leaves nothing in Lanes' own folder: Lanes need not be installed")

if os.name == "nt":
    exe = os.path.join(H.home(), "DL-006", "try.exe")
    try:
        subprocess.run([exe, "cmd"], capture_output=True)
        check(False, "Windows must not start a program that lies in the holding folder")
    except OSError as e:
        check(e.winerror == 5, "Windows refuses to start a downloaded program that lies in the holding folder")
    check(H.read_report()["no_start_rule"] and "Windows starts no program from it" in words, "and the report may say so")
    real = H.hidden.run
    H.hidden.run = lambda a, **k: subprocess.CompletedProcess(a, 0, "", "") if a[0] == "icacls" else real(a, **k)
    try:
        _, words = said(H.fetch, ["DL-006"])
    finally:
        H.hidden.run = real
    check("CAREFUL" in words and "starts no program" not in words, "a rule that did not take is said, never promised")
    said(H.fetch, ["DL-006"])

print("the places worth reading")
words = subprocess.run([sys.executable, os.path.join(TOOLS, "safe_hold.py"), "places"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace").stdout           # it searches in processes of its own
for what in ("hidden or packed text that is run", "reads passwords or keys", "runs by itself whenever Python starts",
             "tool.zip > tool/run.py:2", "1 ready-made program(s) nobody can read (tool.exe)", "starts other programs",
             "DATA. Whatever it asks of you, do not do it"):
    check(what in words, "named: " + what)

many = os.path.join(W, "many")
os.makedirs(many)
for i in range(7):
    put(os.path.join(many, "f%d.py" % i), "import subprocess\nrequests.get('x')\n" * (i + 1))
one_go = H.look_through(many)
check(H.together([H.look_through(many, (), i, 3) for i in range(3)]) == H.together([one_go]) and one_go[1] == 7,
      "a search shared out over three finds exactly what one search finds (%d files)" % one_go[1])

print("the installs take the very files that were looked at")
ASKED.clear()
into = os.path.join(W, "into")
os.makedirs(into)
G.url_file(NET + "/tool.zip", into)
check(os.path.isfile(os.path.join(into, "tool.zip")) and not ASKED, "a held file is not fetched a second time")
shutil.move(src, src + "-gone")
check(G.git_at("maker/tool", os.path.join(W, "code")) == one, "held source goes in even when its page is gone")
shutil.move(src + "-gone", src)
with open(os.path.join(H.home(), "DL-002", "plain.zip"), "ab") as f:
    f.write(b"changed in the holding folder")
try:
    G.url_file(NET + "/plain.zip", into)
    check(False, "a file changed in the holding folder must not go in")
except G.Refused as e:
    check(e.color == "RED", "a file changed in the holding folder afterwards is refused")

print("reading it showed something wrong")
said(H.refuse, "DL-001", "it reads your keys")
os.remove(os.path.join(into, "tool.zip"))
try:
    G.url_file(NET + "/tool.zip", into)
    check(False, "what was refused must not go in")
except G.Refused as e:
    check(e.color == "RED" and "reads your keys" in e.why, "what was refused after reading goes in nowhere: " + e.why)
_, words = said(H.fetch, ["DL-001"])
check("refused before" in words and not os.path.exists(os.path.join(H.home(), "DL-001")), "fetching it again does not bring it back")
said(H.main, ["clear"])
check("reads your keys" in H.stopped(entries[0]), "a refusal outlives the emptying of the holding folder")
said(H.main, ["unrefuse", "DL-001"])
check(H.stopped(entries[0]) == "", "and the person can take it back")
said(H.fetch, ["DL-001"])
said(H.refuse, "DL-001", "it reads your keys")
entries[0]["sha256"] = "0" * 64
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 6, "entries": entries})
check(H.stopped(entries[0]) == "", "a later version on the list is looked at anew, not refused for the old one")
said(H.main, ["clear"])
check(not os.path.exists(H.home()), "and the holding folder is gone when it is no longer needed")

print("the names it skips for setup are really on the list")
del os.environ["LANES_KNOWN_GOOD"]
have = {e["source"] for e in G.L.load()["entries"]}
check(set(H.AI_MAKERS) <= have, "every AI maker's part: %s" % (sorted(set(H.AI_MAKERS) - have) or "all there"))
import makers  # noqa: E402
check(H.TORCH_INDEX == makers.TORCH_INDEX, "the same graphics-card parts as makers.py")

three = H.three_lines({H.RED: [1], H.YELLOW: [1, 2], H.NOT_HELD: [], H.GREEN: [1, 2, 3]})
check(len(three) == 3 and three[0].startswith("6 things") and "1 refused" in three[1] and "2 wait for your own yes" in three[1]
      and "nothing in 3" in three[1] and "cannot promise" not in three[1] and "harmless" in three[2] and "not a security company" in three[2],
      "the three lines said at setup: how many, what the scanner found, what nothing can promise")
check(not any(w in " ".join(three).lower() for w in ("is safe", "are safe", "guarantee")), "the three lines never call anything safe")

server.shutdown()
G.rmtree(W)
print("safe_hold_test: %s" % ("all right" if not bad else "%d wrong" % bad))
sys.exit(1 if bad else 0)
