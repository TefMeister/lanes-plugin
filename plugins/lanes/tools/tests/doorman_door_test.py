"""doorman_door_test.py - who the doorman answers, and what a window it opens can be reached by (F-630). Nothing is opened:
the verbs are stand-ins and the door listens on this PC only, on a free port. Exit 0 = pass."""
import http.client
import json
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if os.name != "nt":
    print("doorman_door_test: Windows only, skipped")
    sys.exit(0)
T = tempfile.mkdtemp(prefix="lanes-door-")
CONF = os.path.join(T, "lanes.conf")
os.environ.update(LANES_CONFIG=CONF, LANES_STATE_DIR=os.path.join(T, "state"), LANES_CLAUDE_JSON=os.path.join(T, "c.json"))
os.makedirs(os.environ["LANES_STATE_DIR"])


def conf(text):
    with open(CONF, "w", encoding="utf-8") as f:
        f.write(text)


conf("doorman_allow = 127.0.0.1\n")
sys.path.insert(0, TOOLS)
import doorman as D  # noqa: E402

fails, done = 0, []


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


D.CONF = CONF
D.log = lambda m: done.append("log " + m)
real_open = D.open_session
D.open_session = lambda name="", **k: (done.append("open " + name), {"ok": True})[1]
D.close_session = lambda pid: (done.append("close %d" % pid), {"ok": True})[1]
D.receive_parcels = lambda: (done.append("receive"), {"ok": True})[1]
D.list_sessions = lambda: []
D.session_pids = lambda: []
D.parcels_waiting = lambda: 0
srv = D.ThreadingHTTPServer(("127.0.0.1", 0), D.Door)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def ask(verb, path, headers, body=None):
    del done[:]
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request(verb, path, body=body, headers=headers)
    r = c.getresponse()
    r.read()
    c.close()
    return r.status, [d for d in done if not d.startswith("log ")]


J = {"Content-Type": "application/json"}
check(ask("POST", "/open", J, json.dumps({"name": "Keeper link"})) == (200, ["open Keeper link"]), "the other PC's doorman is answered")
check(ask("GET", "/status", J)[0] == 200, "and its look too")
for what, h in (("a page's own request", dict(J, Origin="https://evil.example")), ("a form on a page", {"Content-Type": "text/plain"}),
                ("a page that hides its address", dict(J, Origin="null")), ("a browser's plain look", {"Sec-Fetch-Site": "cross-site"}),
                ("a link from a page", dict(J, Referer="https://evil.example/x"))):
    check(ask("POST", "/open", h, '{"name": "x"}') == (403, []), "refused, nothing opened: " + what)
check(ask("GET", "/list", {"Sec-Fetch-Site": "same-site"})[0] == 403, "a page cannot read the list of windows either")
check(ask("POST", "/close", J, "[1]") == (400, []), "a request that is no request: refused politely")
check(ask("POST", "/open", J, '{"name": "' + "x" * 70000 + '"}')[1] in ([], ["open "]), "an enormous one is not read")
conf("doorman_allow = 100.99.99.99\n")
check(ask("POST", "/open", J, "{}") == (403, []), "a PC that is not on the list: refused, as before")
srv.shutdown()

# the window's name, and whether it can be reached from the phone app
conf("remote_control = off\n")
check(D.name_args("Keeper") == '--name "Keeper"', "Remote Control off: the window only gets its name")
conf("remote_control = on\n")
check(D.name_args("Keeper") == '--remote-control "Keeper"', "Remote Control on: it can be reached, as before")
started = []


class Gone(Exception):
    pass


def popen(cmd, **k):
    started.append(cmd)
    raise Gone()


D.read_shortcut = lambda p: {"target": r"C:\x\wt.exe", "args": '-p Lanes claude --model opus --remote-control "Old name"', "dir": T}
D.hidden.Popen, D.terminal_windows = popen, lambda: set()
lnk = os.path.join(T, "Lanes.lnk")
open(lnk, "w").close()
for word, want in (("off", '--name "Keeper"'), ("on", '--remote-control "Keeper"')):
    conf("doorman_shortcut = %s\nremote_control = %s\n" % (lnk.replace("\\", "/"), word))
    try:
        real_open("Keeper")
    except Gone:
        pass
    check(started[-1].endswith("claude --model opus " + want) and "Old name" not in started[-1], "remote_control = %s: %s" % (word, started[-1][-60:]))

print("doorman_door_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
