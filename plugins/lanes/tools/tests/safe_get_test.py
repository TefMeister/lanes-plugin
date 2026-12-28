#!/usr/bin/env python3
"""safe_get_test.py - the two download checks refuse what they must (0.140.0). No network: a JSON file stands in for
GitHub, local files and a local git repo for the downloads, LANES_SAFE_FAKE for the scanner's answer.

`--virus` also feeds the standard harmless virus test file (EICAR, put together here at run time, inside a zip) to this
PC's real scanner. Windows may show an alert about it: expected, so it is not part of the ordinary run."""
import hashlib
import http.server
import io
import threading
import json
import os
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
W = tempfile.mkdtemp(prefix="lanes-safe-test-")
os.environ.update(LANES_STATE_DIR=os.path.join(W, "state"), LANES_CONFIG=os.path.join(W, "lanes.conf"),
                  LANES_KNOWN_GOOD=os.path.join(W, "list.json"), LANES_SAFE_FAKE=os.path.join(W, "fake.json"),
                  LANES_SAFE_RELEASES=os.path.join(W, "gh.json"))
sys.path.insert(0, TOOLS)
import safe_checks as C  # noqa: E402
import safe_get as G  # noqa: E402
import safe_list as L  # noqa: E402
import safe_record as R  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    print(("  ok   " if ok else "FAIL: ") + what)
    bad += not ok


def put(path, data):
    with open(path, "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def refused(fn, *a):
    try:
        fn(*a)
        return "", ""
    except G.Refused as e:
        return e.color, e.why


def sha(b):
    return hashlib.sha256(b).hexdigest()


GOOD, SWAPPED = b"the tool we tried", b"the tool somebody swapped"
put(os.path.join(W, "lanes.conf"), "safe_downloads = on\n")
tool = os.path.join(W, "served", "tool.zip")
os.makedirs(os.path.dirname(tool))
open(tool, "wb").write(GOOD)


def gh(digest=None, name="tool.zip", tag="v1"):
    a = {"name": name, "browser_download_url": tool}
    if digest:
        a["digest"] = "sha256:" + digest
    other = {"name": "extra.exe", "browser_download_url": tool}
    put(os.environ["LANES_SAFE_RELEASES"], {"maker/tool/releases/tags/" + tag: {"tag_name": tag, "assets": [a, other]}})


def git(*a, cwd=None):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=", *a],
                          cwd=cwd, capture_output=True, text=True).stdout.strip()


src = os.path.join(W, "src-repo")
git("init", "-q", "-b", "main", src)
git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=src)
put(os.path.join(src, "a.txt"), "one")
git("add", "a.txt", cwd=src)
git("commit", "-q", "-m", "one", cwd=src)
first = git("rev-parse", "HEAD", cwd=src)
put(os.path.join(src, "a.txt"), "two, by somebody else")
git("commit", "-q", "-a", "-m", "two", cwd=src)
second = git("rev-parse", "HEAD", cwd=src)

entries = [
    {"id": "DL-001", "kind": "release", "source": "maker/tool", "version": "v1", "files": {"tool.zip": sha(GOOD)},
     "listed": "2026-12-25", "tried": "test"},
    {"id": "DL-002", "kind": "git", "source": "maker/src", "commit": first, "url": src, "listed": "2026-12-25", "tried": "test"},
    {"id": "DL-003", "kind": "release", "source": "maker/turned", "version": "v1", "files": {"tool.zip": sha(GOOD)},
     "listed": "2026-12-25", "tried": "test", "bad": "it steals passwords"},
    {"id": "DL-004", "kind": "winget", "source": "Maker.Program", "version": "1.2", "listed": "2026-12-25", "tried": "test"},
    {"id": "DL-005", "kind": "url", "source": "file:" + tool.replace("\\", "/"), "sha256": sha(GOOD), "listed": "2026-12-25", "tried": "test"},
    {"id": "DL-006", "kind": "uvx", "source": "linker", "version": "2.0", "before": "2026-12-18T00:00:00Z",
     "listed": "2026-12-25", "tried": "test"}]
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 7, "entries": entries})
scan = lambda s="clean", **k: put(os.environ["LANES_SAFE_FAKE"], dict({"scan": s}, **k))  # noqa: E731
scan()
gh(sha(GOOD))
into = os.path.join(W, "in")


def nothing_left():
    left = [f for _, _, fs in os.walk(into) for f in fs] if os.path.isdir(into) else []
    return not left and not [d for d in (os.listdir(into) if os.path.isdir(into) else []) if d.startswith(G.WAITING)]


print("check 1: is it the one we tried")
rel = G.release("maker/tool")
check([a["name"] for a in rel["assets"]] == ["tool.zip"], "a file our list does not know is not even offered")
p = G.take("maker/tool", "tool.zip", into)
check(open(p, "rb").read() == GOOD, "the file we tried goes in")
check([g["id"] for g in G._read("got.json", [])] == ["DL-001"], "it is written down as got here")
os.remove(p)
open(tool, "wb").write(SWAPPED)
c, why = refused(G.take, "maker/tool", "tool.zip", into)
check(c == "RED" and "not the file we tried" in why and nothing_left(), "a swapped file is refused and nothing of it stays")
gh(sha(SWAPPED))
c, why = refused(G.take, "maker/tool", "tool.zip", into)
check(c == "RED" and "another file" in why, "GitHub naming another fingerprint is refused before the download")
gh()
c, why = refused(G.url_file, entries[4]["source"], into)
check(c == "RED" and nothing_left(), "a swapped plain download is refused")
open(tool, "wb").write(GOOD)
check(refused(G.take, "maker/unknown", "tool.zip", into)[0] == "YELLOW", "something not on the list waits (yellow)")
check(refused(G.take, "maker/tool", "extra.exe", into)[0] == "YELLOW", "another file of a listed release waits (yellow)")
c, why = refused(G.release, "maker/turned")
check(c == "RED" and "steals passwords" in why, "a listed tool that turned bad is refused, saying why")

print("check 1: source code")
d = os.path.join(W, "clone")
check(G.git_at("maker/src", d) == first and open(os.path.join(d, "a.txt")).read() == "one",
      "the listed commit comes in, not the newer one")
check(not [n for n in os.listdir(W) if n.startswith(G.WAITING)], "no waiting folder is left beside it")
entries[1]["commit"] = "0" * 40
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 7, "entries": entries})
try:
    G.git_at("maker/src", os.path.join(W, "clone2"))
    check(False, "a commit that is not there must not pass")
except RuntimeError:
    check(not os.path.exists(os.path.join(W, "clone2")), "a commit that is not there: nothing goes in")
entries[1]["commit"] = second
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 7, "entries": entries})
check(G.git_at("maker/src", d) == second and open(os.path.join(d, "a.txt")).read().startswith("two"),
      "an older copy moves to a newly listed commit")
entries[1]["commit"] = first
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 7, "entries": entries})
git("fetch", "-q", "--unshallow", src, "main", cwd=d)
check(G.git_at("maker/src", d) == second, "a copy already past the listed commit is never set back")
real_two, looked = G.check_two, []
G.check_two = lambda path, *a, **k: looked.append(os.path.abspath(path)) or real_two(path, *a, **k)
G.git_at("maker/src", d)
check(os.path.abspath(d) in looked, "and that newer copy itself is looked at too, not only the listed one (0.140.2)")


def says(color):
    def two(path, what, *a, **k):
        raise G.Refused(color, what, "found in what was unpacked")
    return two


real = G.need, G._pip, G.L.lock_file, G.L.lock_packages
lock = os.path.join(W, "lock.txt")
put(lock, "nothing==1.0 --hash=sha256:%s\n" % ("0" * 64))
G.need, G._pip = lambda *a: {"id": "DL-009", "kind": "pip", "source": "set"}, lambda *a, **k: ""
G.L.lock_file, G.L.lock_packages = lambda e: lock, lambda f: []
for color, stays in (("RED", False), ("YELLOW", True)):
    env_dir = os.path.join(W, "env-" + color)
    os.makedirs(os.path.join(env_dir, "Scripts"))
    put(os.path.join(env_dir, "pyvenv.cfg"), "home = x")
    G.check_two = says(color)
    c, _ = refused(G.pip_venv, os.path.join(env_dir, "Scripts", "python.exe"), "set")
    check(c == color and os.path.isdir(env_dir) == stays, "a Python set with something found in it is %s (%s)" % ("left for the person to decide" if stays else "removed", color))
G.need, G._pip, G.L.lock_file, G.L.lock_packages = real
G.check_two = real_two

print("check 2: does this PC see anything wrong")
scan("bad")
c, why = refused(G.take, "maker/tool", "tool.zip", into)
check(c == "RED" and nothing_left(), "what the scanner calls a virus is refused though it is on our list")
c, _ = refused(G.git_at, "maker/src", os.path.join(W, "clone3"))
check(c == "RED" and not os.path.exists(os.path.join(W, "clone3")), "the same for source code")
scan("unknown")
c, _ = refused(G.take, "maker/tool", "tool.zip", into)
check(c == "YELLOW" and nothing_left(), "a scanner that could not run is never taken for a clean answer")
G.allow("scanner", "go on without a scanner")
G.take("maker/tool", "tool.zip", into)
check(os.path.isfile(os.path.join(into, "tool.zip")), "with the person's yes it goes on without one")
put(os.path.join(W, "lanes.conf"), "safe_downloads = off\n")
scan("bad")
check(refused(G.take, "maker/tool", "tool.zip", into)[0] == "", "switched off: this PC's own check rests")
open(tool, "wb").write(SWAPPED)
check(refused(G.take, "maker/tool", "tool.zip", into)[0] == "RED", "switched off: the fingerprint must still fit")
open(tool, "wb").write(GOOD)
put(os.path.join(W, "lanes.conf"), "safe_downloads = on\n")
scan()

print("the rest")
entries[0]["bad"] = "its maker's account was taken over"
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 7, "entries": entries})
out = G.bad_here()
check(len(out) == 1 and "DL-001" in out[0] and "taken over" in out[0], "a thing got here that turned bad is named")
check(G.uvx("linker") == ["uvx", "--exclude-newer", "2026-12-18T00:00:00Z", "linker@2.0"], "uvx runs the listed version")
check([G.is_newer(*x) for x in (("v2", "v1"), ("v1", "v2"), ("v1", "v1"), ("v1", ""))] == [True, False, False, True],
      "never offers a step back")
import quiet_install as Q  # noqa: E402
it = {"package": "maker.program"}
check(Q.listed(it) == "" and it["version"] == "1.2", "a Windows program gets the listed version")
check("not the one on our list" in Q.listed({"package": "Maker.Program", "version": "1.3"}), "another version waits")
check("not on our list" in Q.listed({"package": "Some.Thing"}), "a program not on the list waits")
G.allow("winget:Some.Thing@4", "yes, that one")
it = {"package": "Some.Thing"}
check(Q.listed(it) == "" and it["version"] == "4", "the person's yes lets in exactly the version they were told about")
check(Q.listed({"package": "Some.Thing", "version": "5"}) != "", "and no other")

print("0.141.3: a catalogue that is busy, GitHub that has had enough, a history that was replaced")
SHOWS = "Found Some Thing [Some.Thing]\nVersion: 4\nPublisher: Some Maker\nRelease Date: 2026-01-02\n"
WG = os.environ["LANES_SAFE_WINGET"] = os.path.join(W, "winget.json")
for answers, what, color, word, why in (
        ([[1, ""], [0, SHOWS]], "winget:Some.Thing", "YELLOW", "Some Maker", "an empty answer is asked again"),
        ([[1, ""]], "winget:Some.Thing", "YELLOW", "could not look", "no answer at all is never 'no such program'"),
        ([[-1978335212, "none"]], "winget:No.Such", "RED", "no such program", "a program that is not there is a no"),
        ([[0, SHOWS]], "winget:Some.Thing@4", "YELLOW", "Some Maker", "look takes a version too"),
        ([[2316632084, "none"]], "winget:Some.Thing@9", "RED", "version 9", "and says when that version is not there")):
    put(WG, answers)
    c, lines, key = G.look(what)
    check(c == color and word in " ".join(lines), "F-655: %s: %s" % (why, lines))
    check(bool(key) == (word == "Some Maker") and (not key or key == "winget:some.thing@4"), "F-655: and what may be allowed")
del os.environ["LANES_SAFE_WINGET"]

import urllib.error  # noqa: E402
gh_was, open_was, run_was = os.environ.pop("LANES_SAFE_RELEASES"), G.urllib.request.urlopen, G.hidden.run


def had_enough(req, **k):
    raise urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded", {}, None)


def no_gh(*a, **k):
    raise FileNotFoundError(2, "no such file")


G.urllib.request.urlopen = had_enough
G.hidden.run = lambda a, **k: subprocess.CompletedProcess(a, 0, json.dumps({"tag_name": "v9", "asked": a[2]}), "")
import gu  # noqa: E402
check(gu.latest_release("maker/tool") == {"tag_name": "v9", "asked": "repos/maker/tool/releases/latest"},
      "F-652: the tool check asks with the sign-in once the open door has had enough")
G.hidden.run = no_gh
try:
    gu.latest_release("maker/tool")
    said_403 = ""
except urllib.error.HTTPError as e:
    said_403 = str(e)
check("rate limit" in said_403, "F-652: without the gh program it says what GitHub said: " + said_403)
os.environ["LANES_SAFE_RELEASES"], G.urllib.request.urlopen, G.hidden.run = gh_was, open_was, run_was

OURS, NEWEST = "a" * 40, "b" * 40
e = {"id": "DL-077", "kind": "git", "source": "maker/moved", "commit": OURS}
page = {"maker/moved": {"default_branch": "main"},
        "maker/moved/commits/main": {"sha": NEWEST, "commit": {"committer": {"date": "2026-01-02T00:00:00Z"}}},
        "maker/moved/commits/" + OURS: {"sha": OURS}, "maker/moved/compare/%s...%s" % (OURS, NEWEST[:12]): {"ahead_by": 3}}
put(gh_was, page)
check("->" in R.newer(e) and "REPLACED" not in R.newer(e), "F-654: an ordinary newer version is just newer")
page.pop("maker/moved/compare/%s...%s" % (OURS, NEWEST[:12]))
put(gh_was, page)
check("REPLACED THE HISTORY" in R.newer(e), "F-654: a newest version that shares no past with ours is named as that")
page.pop("maker/moved/commits/" + OURS)
put(gh_was, page)
check("GONE" in R.newer(e), "F-654: and so is a version GitHub no longer has")
real_run = G.run


def not_ours(cmd, *a, **k):
    if "fetch" in cmd:
        raise RuntimeError("fatal: remote error: upload-pack: not our ref " + OURS)
    return real_run(cmd, *a, **k)


G.run = not_ours
c, why = refused(G.git_get, "https://example.invalid/x.git", OURS, os.path.join(W, "gone"))
G.run = real_run
check(c == "YELLOW" and "no longer keeps the version we tried" in why, "F-654: getting it then says so in plain words")

print("keeping the list")
for age, words in ((2, "too young is refused"), (9, "a week old may go on")):
    import time
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - age * 86400))
    try:
        R.old_enough(stamp, "x", [])
        ok = age >= G.WAIT_DAYS
    except SystemExit:
        ok = age < G.WAIT_DAYS
    check(ok, words)
real = os.path.join(TOOLS, "known-good.json")
os.environ["LANES_KNOWN_GOOD"] = real
check(L.lint() == [], "the list Lanes ships is whole")
ids = [e["id"] for e in L.load()["entries"]]
check(len(ids) == len(set(ids)), "every entry has a number of its own")
for f in sorted(os.listdir(L.LOCKS)):
    if f.endswith(".txt") and f != "build.txt":     # the .NET list is looked at in last_doors_test.py
        check(not L.lock_problems(os.path.join(L.LOCKS, f)), "every part in %s has a fingerprint" % f)
import makers  # noqa: E402
import ours  # noqa: E402
import outside  # noqa: E402
import setup_run  # noqa: E402
for t in list(ours.TOOLS.values()) + list(outside.TOOLS.values()):
    if t["kind"] == "link":
        continue                        # only its page is named, nothing is fetched
    if t["kind"] in ("winget", "7z"):   # 0.143.0: a catalogue program, an archive from its maker's own address
        src = t["winget"] if t["kind"] == "winget" else t["url"]
        e = L.find("winget" if t["kind"] == "winget" else "url", src)
        check(bool(e) and (t["kind"] == "7z" or bool(e.get("pc_wide"))) and (t["kind"] == "winget" or bool(e.get("sha256"))),
              "%s is on the list, with what its way of getting it needs" % src.rsplit("/", 1)[-1])
        continue
    k = "release" if t["kind"] in ("app", "setup", "zip") else "git"
    e = L.find(k, t["repo"])
    check(bool(e) and (k == "git" or not t.get("asset") or any(n.endswith(t["asset"]) for n in e["files"])),
          "%s is on the list" % t["repo"])
    if t.get("lock"):
        check(bool(L.find("pip", t["lock"])), "its parts too")
for _, pkg in setup_run.WINGET:
    check(bool(L.find("winget", pkg)), "%s is on the list" % pkg)
for _, name, _ in setup_run.PIP:
    check(bool(L.find("pip", name)), "%s is on the list" % name)
for url in [u for m in makers.MODELS.values() for u, _ in m] + [setup_run.REALESRGAN_ZIP]:
    check(bool(L.find("url", url)), "%s is on the list" % url.rsplit("/", 1)[-1])

if "--virus" in sys.argv:
    print("the standard harmless virus test file, for this PC's real scanner")
    del os.environ["LANES_SAFE_FAKE"]
    v = os.path.join(W, "virus")
    os.makedirs(v)
    eicar = "X5O!P%@AP[4" + "\\PZX54(P^)7CC)7}$" + "EICAR-STANDARD-" + "ANTIVIRUS-TEST-FILE!" + "$H+H*"
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as z:
        z.writestr("inside/readme.com", eicar)
    buf = made.getvalue()                       # kept in memory: Windows locks the file as soon as it is looked at
    with open(os.path.join(v, "tool.zip"), "wb") as f:
        f.write(buf)
    state, words = C.scan(os.path.join(v, "tool.zip"))
    check(state == C.BAD, "the scanner finds it inside a zip: " + words)
    try:
        open(os.path.join(v, "tool.zip"), "rb").read()
        print("  note Windows did not lock the file by itself")
    except OSError as e:
        check(C.held_back(e), "a file Windows locked is known for what it is, not taken for a broken download")
    check(C.Amsi().bad(eicar.encode(), "readme.com"), "the other door (AMSI) finds it too")

    class Page(http.server.BaseHTTPRequestHandler):         # a download the way a real one comes in
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(buf)

        def log_message(self, *a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    entries[0].pop("bad")
    entries[0]["files"]["tool.zip"] = sha(buf)
    os.environ["LANES_KNOWN_GOOD"] = os.path.join(W, "list.json")
    put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 7, "entries": entries})
    tool = "http://127.0.0.1:%d/tool.zip" % server.server_port
    gh()
    G._write("allowed.json", {})
    os.remove(os.path.join(into, "tool.zip"))
    c, why = refused(G.take, "maker/tool", "tool.zip", into)
    check(c == "RED" and nothing_left(), "a download with it inside is refused, even with the right fingerprint: " + why)

import safe_checks as SC  # noqa: E402
# F-709: a file named the Git Bash way (/d/...) was "taken away by the antivirus"; one that is not there is only not there
one_dir = tempfile.mkdtemp(prefix="lanes-look-")
with open(os.path.join(one_dir, "a.txt"), "w", encoding="utf-8") as f:
    f.write("x")
color, lines, key = G.look("file:" + os.path.join(one_dir, "not-here.zip"))
check(color == G.YELLOW and key is None and "no such file" in lines[-1] and "antivirus" not in " ".join(lines),
      "a file that is not there: said so, the scanner is not blamed (%s)" % lines[-1][:60])
if os.name == "nt":
    bash_way = "/" + one_dir[0].lower() + one_dir[2:].replace("\\", "/") + "/a.txt"
    color, lines, key = G.look("file:" + bash_way)
    check(key == "sha256:" + sha(b"x"), "a file named the Git Bash way is found")
    check(SC.windows_path("/usr/share/x") == "/usr/share/x" and SC.windows_path("D:/a") == "D:/a", "... other paths stay as they are")
G.rmtree(one_dir)
G.rmtree(W)
if os.name == "nt":
    one_dir = tempfile.mkdtemp(prefix="lanes-sig-")
    with open(os.path.join(one_dir, "a.exe"), "wb") as f:
        f.write(b"MZ nothing")
    real_run = SC.hidden.run
    SC.hidden.run = lambda a, **k: subprocess.CompletedProcess(a, 1, "", "PowerShell is broken")
    fake_was = os.environ.pop("LANES_SAFE_FAKE", None)
    try:
        check(SC.signatures(one_dir)[0] == SC.UNKNOWN, "no answer about the signatures is 'could not be checked', not 'fine'")
    finally:
        SC.hidden.run = real_run
        if fake_was is not None:
            os.environ["LANES_SAFE_FAKE"] = fake_was
    G.rmtree(one_dir)
print("safe_get_test: %s" % ("all right" if not bad else "%d wrong" % bad))
sys.exit(1 if bad else 0)
