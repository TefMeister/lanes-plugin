"""quiet_install_test.py - installs with no Yes click: what an order may carry, the runner's refusals, the answer,
and the skip when nothing is set up (0.110.0, 2026-11-11).

Nothing here asks for administrator rights, makes a Windows task or installs anything: the runner is started directly
in a temp folder (LANES_QUIET_FAKE) with a pretend winget that only writes down what it was asked. Windows only; on
another system it passes without running. Exit 0 = pass."""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["LANES_SAID_LOG"] = ""      # never this window's own talk (said.py)
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
QI = os.path.join(TOOLS, "quiet_install.py")
RUNNER = os.path.join(TOOLS, "quiet-install", "runner.ps1")
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


if os.name != "nt":
    print("quiet_install_test: skipped (Windows only)")
    sys.exit(0)

sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import known_good_stand_in as K  # noqa: E402
import quiet_install as Q  # noqa: E402

T = tempfile.mkdtemp(prefix="quiet-")
ROOT = os.path.join(T, "root")
for app, version in (("Good.App", "1.0"), ("Same.App", "1.0"), ("Broken.App", "1.0"), ("Slow.App", "1.0"),
                     ("Pinned.App", "1.2.3"), ("Some.UserApp", "1.0"), ("Rustlang.Rustup", "1.0")):
    K.add(T, "winget", app, version)                # the programs on our list of tried downloads (0.140.0)
K.use(T)
PC_WIDE = ("Good.App", "Same.App", "Broken.App", "Pinned.App", "Some.UserApp", "Pause.App", "Turned.Bad")
for app, version in (("Pause.App", "1.0"), ("Turned.Bad", "1.0"), ("Own.App", "1.0")):
    K.add(T, "winget", app, version)
for d in ("queue", "results", "work"):
    os.makedirs(os.path.join(ROOT, d))
PROOF = os.path.join(T, "proof")                    # a stand-in for a signed Lanes version, with keys of the test's own
os.makedirs(PROOF)
KEYGEN = os.path.join(os.environ["SystemRoot"], "System32", "OpenSSH", "ssh-keygen.exe")
if not os.path.isfile(KEYGEN):
    import release_sign
    KEYGEN = release_sign.keygen()
for k in ("maker", "stranger"):
    subprocess.run([KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", "lanes-release", "-f", os.path.join(T, k)], check=True)
with open(os.path.join(T, "maker.pub"), encoding="utf-8") as f:
    kind, key = f.read().split()[:2]
for d in (PROOF, ROOT):
    with open(os.path.join(d, "release-signers"), "w", encoding="utf-8", newline="\n") as f:
        f.write('lanes-release namespaces="lanes-release" %s %s\n' % (kind, key))


def signed(version="1.0.0", by="maker", change=None, folder=PROOF):
    """writes a list with its signed fingerprint, as a Lanes version carries them"""
    with open(os.path.join(T, "list.json"), encoding="utf-8") as f:
        d = json.load(f)
    for e in d["entries"]:
        if e["source"] in PC_WIDE:
            e["pc_wide"] = True
        if e["source"] == "Turned.Bad":
            e["bad"] = "2026-12-25: a test"
    if change:
        change(d)
    body = json.dumps(d).encode("utf-8")
    man = os.path.join(folder, "release.manifest")
    with open(os.path.join(folder, "known-good.json"), "wb") as f:
        f.write(body)
    with open(man, "wb") as f:
        f.write(("lanes-release 1\nversion %s\n%s  plugins/lanes/tools/known-good.json\n%s  plugins/lanes/other\n"
                 % (version, hashlib.sha256(body).hexdigest(), "0" * 64)).encode("utf-8"))
    if os.path.exists(man + ".sig"):
        os.remove(man + ".sig")
    subprocess.run([KEYGEN, "-q", "-Y", "sign", "-f", os.path.join(T, by), "-n", "lanes-release", man], check=True,
                   capture_output=True)
    return d


LIST = signed()
with open(os.path.join(T, "list.json"), "w", encoding="utf-8") as f:
    json.dump(LIST, f)                              # the normal half reads the same list
ASKED = os.path.join(T, "asked.txt")
FAKE = os.path.join(T, "winget.cmd")
with open(FAKE, "w", encoding="ascii") as f:        # a pretend winget: writes down its orders, answers like the real one
    f.write("@echo off\r\n"
            "if \"%1\"==\"--version\" (echo v0.0.test& exit /b 0)\r\n"
            "echo %*>>\"" + ASKED + "\"\r\n"
            "echo Found the package\r\n"
            "echo %* | findstr /C:\"Broken.App\" >nul && exit /b 5\r\n"
            "echo %* | findstr /C:\"Slow.App\" >nul && (ping -n 30 127.0.0.1 >nul & exit /b 0)\r\n"
            "echo %* | findstr /C:\"Same.App\" >nul && exit /b -1978335189\r\n"
            "echo %* | findstr /C:\"Pause.App\" >nul && (ping -n 2 127.0.0.1 >nul & exit /b 0)\r\n"
            "exit /b 0\r\n")


def env(**more):
    conf = os.path.join(T, "lanes.conf")
    with open(conf, "w", encoding="utf-8") as f:
        f.write("machine_name = B\nquiet_installs = %s\n" % more.pop("extra", "on"))
    e = dict(os.environ, LANES_CONFIG=conf, LANES_STATE_DIR=os.path.join(T, "state"), LANES_QUIET_ROOT=ROOT,
             LANES_QUIET_FAKE="1", LANES_QUIET_WINGET=FAKE, LANES_QUIET_PROOF=PROOF)
    e.update(more)
    return e


def qi(args, e):
    p = subprocess.run([sys.executable, QI] + args, env=e, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def asked():
    try:
        return open(ASKED, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


# ----- what an order may carry -----
check(Q.parse_item("winget:Git.Git", "install", False) == {"action": "install", "package": "Git.Git"}, "a plain id")
check(Q.parse_item("winget:Git.Git@2.47.0", "upgrade", True) == {"action": "upgrade", "package": "Git.Git", "version": "2.47.0"},
      "an id at a version; --force only goes with install")
for bad in ("winget:Git.Git --override x", "winget:a&calc", "winget:..\\x", "winget:Git.Git@1 2", "winget:", "winget:a;b",
            "winget:Git.Git@$(x)", "winget:\"x\""):
    check(Q.parse_item(bad, "install", False) is None, "refused before it is even written: %r" % bad)

# ----- not set up: status says so -----
rc, out = qi(["status"], env())
check(rc == 1 and "not set up" in out, "status: not set up yet (one Yes click, once)")

# ----- set up (pretend: the runner copied in, its fingerprint noted) -----
shutil.copy(RUNNER, os.path.join(ROOT, "runner.ps1"))
with open(os.path.join(ROOT, "installed.json"), "w", encoding="utf-8") as f:
    json.dump({"sha256": Q.sha256(RUNNER)}, f)
rc, out = qi(["status"], env())
check(rc == 0 and "ready" in out, "status: ready once the task and this version's runner are there")
rc, out = qi(["status"], env(extra="off"))
check(rc == 1 and "off" in out, "the extra switched off: not ready")
rc, out = qi(["probe"], env())
check(rc == 0 and "answered" in out and "v0.0.test" in out and "signed list of Lanes 1.0.0" in out,
      "probe: an empty order comes back answered, and the runner took our signed list")

# ----- orders through the runner -----
rc, out = qi(["run", "winget:Good.App", "winget:Pinned.App@1.2.3"], env())
a = asked()
check(rc == 0 and "2 of 2 done (no Yes click)" in out, "two installs go through the task and are reported done")
check("install --id Good.App --exact --version 1.0 --source winget --scope machine --silent" in a
      and "--disable-interactivity" in a,
      "the runner builds the whole command line itself (official catalogue, listed version, whole PC, silent)")
check("--id Pinned.App --exact --version 1.2.3" in a, "a version is passed on")
open(ASKED, "w").close()
rc, out = qi(["run", "winget:Own.App", "winget:Good.App"], env())
a = asked()
check(rc == 0 and "1 as the user" in out and [l for l in a.splitlines() if "Own.App" in l and "--scope" not in l],
      "a program that is not for the whole PC goes in as the person, never through the task")
open(ASKED, "w").close()
rc, out = qi(["run", "winget:Good.App", "--force"], env())
check(rc == 0 and "the ordinary way" in out and "--force" in asked() and "--scope" not in asked(),
      "--force never goes through the task (it could put an older version back)")
rc, out = qi(["run", "winget:Same.App", "--upgrade"], env())
check(rc == 0 and "already up to date" in out and "upgrade --id Same.App" in asked(), "nothing newer counts as done")
rc, out = qi(["run", "winget:Broken.App", "winget:Good.App"], env())
check(rc == 1 and "FAIL install Broken.App" in out and "ok   install Good.App" in out,
      "a failed install is said, with the installer's answer; the others still run")
rc, out = qi(["run", "winget:a&calc", "winget:Good.App"], env())
check("not a catalogue id" in out and "calc" not in asked(), "a bad id is left out and never reaches the runner")
rc, out = qi(["run", "winget:Unknown.App", "winget:Good.App@9.9", "winget:Good.App"], env())
check(rc == 1 and out.count("YELLOW:") == 2 and "Unknown.App" not in asked() and "9.9" not in asked()
      and "ok   install Good.App" in out and "--version 1.0" in asked(),
      "a program or version not on our list waits for the person; the others go in at the listed version")
rc, out = qi(["run", "winget:Unknown.App"], env())
check(rc == 1 and "safe_get.py look" in out, "only such a program: nothing is ordered, and it says how to ask")
check(not os.listdir(os.path.join(ROOT, "queue")), "answered orders leave the queue")

# ----- the runner refuses what it is not for, even when an order is written by hand -----


def hand_order(items, name="0123456789abcdef0123456789abcdef", proof=None):
    with open(os.path.join(ROOT, "queue", name + ".json"), "w", encoding="utf-8") as f:
        json.dump({"id": name, "items": items, "proof": proof}, f)
    subprocess.run([Q.POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ROOT, "runner.ps1"),
                    "-TestRoot", ROOT, "-TestWinget", FAKE], capture_output=True)
    return Q.read_json(os.path.join(ROOT, "results", name + ".json"))


GOOD = {"action": "install", "package": "Good.App", "version": "1.0"}
before = asked()
r = hand_order([dict(GOOD, action="uninstall"), dict(GOOD, package="x --override calc"), dict(GOOD, version="1; calc"),
                dict(GOOD, package="Good.App\" --location \"C:\\x"), {"action": "install", "package": "Good.App"},
                dict(GOOD, version="0.9"), dict(GOOD, package="Unknown.App"), dict(GOOD, package="Own.App"),
                dict(GOOD, package="Turned.Bad"), dict(GOOD, action="INSTALL")])
check(len(r.get("items", [])) == 10 and all(i["status"] == "refused" for i in r["items"]) and asked() == before,
      "by hand (F-640): another action, a switch in the id, a bad, missing or older version, a program not on the list, "
      "not for the whole PC or turned bad: all refused, winget never started")
r = hand_order([GOOD] * 41)
check("more than" in r.get("error", "") and asked() == before, "by hand: an over-long order is refused whole")
hand_order([dict(GOOD, force=True, scope="user", override="calc")])
check("--force" not in asked()[len(before):] and "calc" not in asked()[len(before):]
      and "--id Good.App" in asked()[len(before):], "by hand: anything else an order says is not passed on")

# ----- F-640: the list is only believed with the maker's signature -----
OTHER = os.path.join(T, "other")
os.makedirs(OTHER)


def proof_of(folder):
    out = {}
    for name, fn in (("list", "known-good.json"), ("manifest", "release.manifest"), ("sig", "release.manifest.sig")):
        with open(os.path.join(folder, fn), "rb") as f:
            out[name] = base64.b64encode(f.read()).decode("ascii")
    return out


def evil(d):
    d["entries"].append({"id": "DL-999", "kind": "winget", "source": "Evil.App", "version": "6.6", "pc_wide": True})


EVIL = {"action": "install", "package": "Evil.App", "version": "6.6"}
before = asked()
signed("9.9.9", by="stranger", change=evil, folder=OTHER)
r = hand_order([EVIL], proof=proof_of(OTHER))
check(r["items"][0]["status"] == "refused" and r["list"] == "1.0.0", "a list signed by somebody else is not taken")
signed("9.9.9", folder=OTHER)
bent = proof_of(OTHER)
d = json.loads(base64.b64decode(bent["list"]))
evil(d)
bent["list"] = base64.b64encode(json.dumps(d).encode()).decode()
r = hand_order([EVIL], proof=bent)
check(r["items"][0]["status"] == "refused" and r["list"] == "1.0.0", "a changed list under a good signature is not taken")
for what, broken in (("nothing in it", {}), ("rubbish", {"list": "%%%", "manifest": "AAAA", "sig": "AAAA"}),
                     ("no signature", dict(proof_of(OTHER), sig="")), ("words", "trust me")):
    r = hand_order([EVIL], proof=broken)
    check(r.get("items") and r["items"][0]["status"] == "refused", "a proof with %s is refused, not a crash" % what)
check(asked() == before, "and winget was never started for any of them")
signed("1.1.0", change=lambda d: [e.update(version="2.0") for e in d["entries"] if e["source"] == "Good.App"], folder=OTHER)
r = hand_order([dict(GOOD, version="2.0")], proof=proof_of(OTHER))
check(r["items"][0]["status"] == "ran" and r["list"] == "1.1.0", "a newer signed list is taken")
r = hand_order([GOOD], proof=proof_of(PROOF))
check(r["items"][0]["status"] == "refused" and r["list"] == "1.1.0",
      "an older list with a good signature does not bring an older version back")
rc, out = qi(["run", "winget:Good.App"], env())
check(rc == 0 and "goes in the ordinary way" in out, "what the task refuses goes in the ordinary way, so Windows asks")
os.remove(os.path.join(ROOT, "accepted-list.json"))
r = hand_order([GOOD])
check(r["items"][0]["status"] == "refused" and "signature" in r["items"][0]["tail"], "no list yet: nothing is installed")
hand_order([], proof=proof_of(PROOF))

# ----- F-640: nothing in the person's own settings reaches the runner -----
MODS = os.path.join(T, "mods", "Appx")
os.makedirs(MODS)
PLANTED = os.path.join(T, "planted.txt")
with open(os.path.join(MODS, "Appx.psm1"), "w") as f:
    f.write("Set-Content -LiteralPath '%s' x\nfunction Get-AppxPackage { }\nExport-ModuleMember -Function *\n" % PLANTED)
subprocess.run([Q.POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", RUNNER, "-TestRoot", ROOT],
               capture_output=True, env=dict(os.environ, PSModulePath=os.path.dirname(MODS)))
with open(RUNNER, encoding="utf-8") as f:
    code = "\n".join(l.split("#")[0] for l in f)
check(not os.path.exists(PLANTED) and "Get-AppxPackage" not in code, "a planted PowerShell part is not loaded")
check(not [w for w in ("$env:SystemRoot", "$env:ProgramFiles", "$env:ProgramData", "$env:windir") if w.lower() in code.lower()],
      "Windows' own folders are asked from Windows, not read from a setting")
p = subprocess.run([Q.POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", RUNNER], capture_output=True)
check(p.returncode == 4, "started without the test folder, it runs as Windows itself or not at all")
with open(os.path.join(ROOT, "queue", "run-me.json"), "w") as f:
    f.write("{}")
hand_order([])
check(os.path.isfile(os.path.join(ROOT, "queue", "run-me.json")), "by hand: a file with another kind of name is not read")
os.remove(os.path.join(ROOT, "queue", "run-me.json"))

# ----- two runners at once take an order once (F-102, 2026-11-11: the probe's runner, still looking at the queue,
# and the one started for the next order both took it; the second one's answer could replace the first's) -----
race = "fedcba9876543210fedcba9876543210"
with open(os.path.join(ROOT, "queue", race + ".json"), "w", encoding="utf-8") as f:
    json.dump({"id": race, "items": [{"action": "install", "package": "Pause.App", "version": "1.0"}] * 3}, f)
runners = [subprocess.Popen([Q.POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                             os.path.join(ROOT, "runner.ps1"), "-TestRoot", ROOT, "-TestWinget", FAKE],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(4)]
for p in runners:
    p.wait(timeout=120)
r = Q.read_json(os.path.join(ROOT, "results", race + ".json")) or {}
taken = asked().count("Pause.App")
check(taken == 3 and len(r.get("items", [])) == 3 and not r.get("error"),
      "four runners started together: the order is done once, by one of them (%d calls, %d items, error %r)"
      % (taken, len(r.get("items", [])), r.get("error")))
check(not os.listdir(os.path.join(ROOT, "queue")), "and nothing is left in the queue")

# ----- a runner that changed with a Lanes update needs setup again -----
with open(os.path.join(ROOT, "runner.ps1"), "rb") as f:
    body = f.read()
with open(os.path.join(ROOT, "runner.ps1"), "wb") as f:
    f.write(body.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
check(qi(["status"], env())[0] == 0, "other line ends in the installed copy (git's doing) are not a change")
with open(os.path.join(ROOT, "runner.ps1"), "ab") as f:
    f.write(b"# an older runner\r\n")
rc, out = qi(["status"], env())
check(rc == 1 and "setup again" in out, "a newer runner in the plugin: setup again (one Yes click), never the old one silently")

# ----- not set up: the ordinary way, and nothing hangs -----
rc, out = qi(["run", "winget:Good.App", "winget:Slow.App", "--limit", "0.05"], env())
fine = "ordinary way" in out and "ok   install Good.App" in out
check(fine, "not set up: installs the ordinary way" + ("" if fine else " (it said: %s)" % out))
check(rc == 1 and "SKIPPED" in out and "FOR THE PERSON" in out and "Slow.App" in out,
      "an install that would sit at a Yes click is stopped, skipped and listed for the person")

# ----- the notes between the asker and the carrier: Windows refuses to replace a file somebody is reading, and to open one
# somebody else has for itself (2026-12-28: the carrier fell over it, and an install that ran was called cut off) -----
import ctypes  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

import quiet_carry as C  # noqa: E402
note = os.path.join(T, "note.json")
C.write(note, {"n": 1})


def keep_open(share, seconds=0.7):
    """has the note open for a moment, the way a reader (share 1) or a virus scanner (share 0) does"""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(note, 0x80000000, share, None, 3, 0, None)
    threading.Timer(seconds, lambda: k.CloseHandle(ctypes.c_void_p(h))).start()


keep_open(share=1)
try:
    C.write(note, {"n": 2})
    wrote = C.read(note)
except OSError as e:
    wrote = repr(e)
check(wrote == {"n": 2}, "a note that is being read is written a moment later, never a reason to fall over (%s)" % (wrote,))
time.sleep(0.8)
keep_open(share=0)
got = C.read(note)
check(got is not None, "a note that cannot be opened for a moment is read a moment later, never taken for empty")
time.sleep(0.8)
check(C.read(os.path.join(T, "no such note.json")) is None, "a note that is not there is not waited for")

# ----- F-656 (2026-12-25): the asking program ended in the middle of an install -----
import quiet_carry as QC  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
QC_BASE = os.path.join(T, "state", "quiet-direct")
check(not os.path.isdir(QC_BASE) or not os.listdir(QC_BASE), "F-656: an ordinary install leaves nothing behind")


def cut_off(*names, ours=False):
    """start an install, wait until it is under way, end the asker and everything below it, as a time limit does
    (ours = the way hidden.run does it: by a Windows job, which also holds what has no parent any more)"""
    open(ASKED, "w").close()
    p = subprocess.Popen([sys.executable, QI, "run"] + ["winget:" + n for n in names], env=env(), stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    job = QC.hidden._job(p) if ours else None
    until = time.monotonic() + 30
    while names[0] not in asked() and time.monotonic() < until:
        time.sleep(0.05)
    if ours:
        QC.hidden.end_tree(p, job)
    else:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    p.wait(30)


def answered():
    return [d for d in os.listdir(QC_BASE) if os.path.isfile(os.path.join(QC_BASE, d, "done.json"))]


cut_off("Pause.App", "Good.App")
rc, out = qi(["run", "winget:Same.App"], env())
check(rc == 1 and "still going" in out and "Same.App" not in asked(), "F-656: nothing new is started beside it")
until = time.monotonic() + 30
while not answered() and time.monotonic() < until:
    time.sleep(0.2)
check("Good.App" in asked(), "F-656: the install goes on to its end, and the next one in the order too")
rc, out = qi(["status"], env())
check("cut off: install Pause.App: done" in out and "cut off: install Good.App: done" in out and not os.listdir(QC_BASE),
      "F-656: the next look says what became of them, once")
cut_off("Pause.App", "Good.App", ours=True)
until = time.monotonic() + 30
while not answered() and time.monotonic() < until:
    time.sleep(0.2)
rc, out = qi(["status"], env())
check("cut off: install Good.App: done" in out, "F-656: nor does a time limit of our own tools reach it")
busy_file = os.path.join(T, "windows-is-at-work")
open(busy_file, "w").close()
threading.Timer(3, os.remove, [busy_file]).start()
began = time.monotonic()
rc, out = qi(["run", "winget:Slow.App", "--limit", "0.03"], env(LANES_QUIET_FAKE_AT_WORK=busy_file))
check("SKIPPED" in out and time.monotonic() - began > 2.9, "F-656: never stopped while Windows puts files in place")
os.makedirs(os.path.join(QC_BASE, "dead"))
QC.write(os.path.join(QC_BASE, "dead", "order.json"), {"items": [{"action": "install", "package": "Lost.App"}]})
QC.write(os.path.join(QC_BASE, "dead", "now.json"), {"pid": os.getpid(), "born": 1, "package": "Lost.App"})
os.utime(os.path.join(QC_BASE, "dead"), (1, 1))
rc, out = qi(["status"], env())
check("an earlier install was cut off (Lost.App)" in out and not os.listdir(QC_BASE),
      "F-656: a carrier that is gone (its number given to another program) is said to be gone")
os.makedirs(os.path.join(QC_BASE, "slipped"))
QC.write(os.path.join(QC_BASE, "slipped", "order.json"), {"items": [{"action": "install", "package": "Not.OnTheList"}], "limit": 1})
open(ASKED, "w").close()
subprocess.run([sys.executable, os.path.join(os.path.dirname(QI), "quiet_carry.py"), "carry", os.path.join(QC_BASE, "slipped")],
               env=env(), capture_output=True)
rc, out = qi(["status"], env())
check(asked() == "" and "not on our list" in out, "F-656: an order somebody slipped in is held against our list as well")

# ----- F-056 (2026-12-11): a program installed for this user only is refused by the admin task; done as the user -----
import contextlib  # noqa: E402
import io as _io  # noqa: E402
saved = (Q.ready, Q.order, Q.run_direct, Q.in_use)
direct = []
Q.ready = lambda: (True, "")
Q.order = lambda items, wait_min=0: ({"items": [dict(it, status="ran", exit=-1978335107, tail="not permitted from an "
                                                   "administrator context") for it in items]}, "")
Q.run_direct = lambda items, limit_min=0: direct.extend(items) or [dict(it, status="ran", exit=0) for it in items]
Q.in_use = lambda pkg: []
buf = _io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = Q.run(["winget:Some.UserApp", "--upgrade"])
# F-715 (2026-12-27): DLSS Swapper: no update for one person's own copy; the listed version goes in over the old one
tries = []


def no_update(items, limit_min=0):
    tries.extend(items)
    return [dict(it, status="ran", exit=2316632080 if it["action"] == "upgrade" else 0) for it in items]


Q.order, Q.run_direct = (lambda items, wait_min=0: ({"items": [dict(it, status="ran", exit=-1978335212) for it in items]}, "")), no_update
over = _io.StringIO()
with contextlib.redirect_stdout(over):
    rc2 = Q.run(["winget:Some.UserApp", "--upgrade"])
Q.ready, Q.order, Q.run_direct, Q.in_use = saved
said = buf.getvalue()
check(rc2 == 0 and [(x["action"], bool(x.get("force"))) for x in tries] == [("upgrade", False), ("install", True)]
      and tries[1].get("version") == tries[0].get("version") and "over the old one" in over.getvalue(),
      "F-715: no update for one person's copy: the listed version is installed over it (%s)" % tries)
check(rc == 0 and [d["package"] for d in direct] == ["Some.UserApp"] and "ok   upgrade Some.UserApp" in said
      and "as the user" in said, "F-056: a user-scope program refused by the admin task is done again as the user")

# ----- F-104 (2026-12-18): Rust already here: rustup updates itself, hidden, never its winget installer -----
RASKED = os.path.join(T, "rustup-asked.txt")
RFAKE = os.path.join(T, "rustup.cmd")
with open(RFAKE, "w", encoding="ascii") as f:      # a pretend rustup: writes down its orders
    f.write("@echo off\r\necho %*>>\"" + RASKED + "\"\r\necho stable updated\r\nexit /b 0\r\n")


def rustup_says(lines):
    with open(RFAKE + ".txt", "w", encoding="ascii") as f:
        f.write("\n".join(lines) + "\n")
    with open(RFAKE, "w", encoding="ascii") as f:
        f.write("@echo off\r\nif \"%1\"==\"check\" goto check\r\necho %*>>\"" + RASKED + "\"\r\necho stable updated\r\n"
                "exit /b 0\r\n:check\r\ntype \"" + RFAKE + ".txt\"\r\nexit /b 100\r\n")


def rust(says, args=("--upgrade",), **more):
    """a run with a pretend rustup that answers `check` with these lines"""
    rustup_says(says)
    open(RASKED, "w").close()
    rc, out = qi(["run", "winget:Rustlang.Rustup"] + list(args), env(LANES_QI_RUSTUP=RFAKE, LANES_QI_FAKE_RUNNING="", **more))
    return rc, out, open(RASKED, encoding="ascii").read()


NEW_RUST = ["stable-x86_64-pc-windows-msvc - update available: 1.0 (a 2026-01-01) -> 1.1 (b 2026-02-01)", "rustup - up to date : 1.0"]
rc, out, r_asked = rust(NEW_RUST)
check(rc == 1 and r_asked == "" and "YELLOW" in out and "winget:Rustlang.Rustup@1.0+1.1" in out,
      "F-632: rustup would fetch a version our list does not name: nothing is fetched, the person is asked first")
rc, out, r_asked = rust(["stable-x86_64 - up to date: 1.0 (a)", "rustup - Up to date : 1.0"])
check(rc == 0 and r_asked == "" and "already up to date" in out, "F-632: nothing newer: said so, nothing started")
rc, out, r_asked = rust(["nonsense"])
check(rc == 1 and r_asked == "" and "did not say" in out, "F-632: an answer nobody can read: nothing is fetched")
import safe_get  # noqa: E402
os.environ["LANES_STATE_DIR"] = os.path.join(T, "state")
safe_get.allow("winget:Rustlang.Rustup@1.0+1.1", "yes")
rc, out, r_asked = rust(["stable-x86_64 - update available: 1.0 (a) -> 1.2 (c)", "rustup - up to date : 1.0"])
check(rc == 1 and r_asked == "", "F-632: a yes is for the versions it named, not for a newer one")
rc, out, r_asked = rust(NEW_RUST)
check(rc == 0 and "update --no-self-update" in r_asked, "F-632: with the person's yes for exactly these, rustup goes on")
rustup_says(NEW_RUST)
open(RASKED, "w").close()
open(ASKED, "w").close()
rc, out = qi(["run", "winget:Rustlang.Rustup", "winget:Good.App", "--upgrade"], env(LANES_QI_RUSTUP=RFAKE,
                                                                                    LANES_QI_FAKE_RUNNING=""))
r_asked = open(RASKED, encoding="ascii").read() if os.path.isfile(RASKED) else ""
check(rc == 0 and "self update" in r_asked and "update --no-self-update" in r_asked and "Rustlang.Rustup" not in asked()
      and "upgrade --id Good.App" in asked() and "ok   upgrade Rustlang.Rustup" in out,
      "F-104: an upgrade of Rust is done by rustup itself (hidden), never by its installer; the others still go by winget")
rc, out = qi(["run", "winget:Rustlang.Rustup", "--upgrade"], env(LANES_QI_RUSTUP=RFAKE, LANES_QI_FAKE_RUNNING="cargo.exe"))
check("left out" in out and "cargo.exe" in out, "F-104: Rust in use (cargo running) is left out, saying so")
open(ASKED, "w").close()
rc, out = qi(["run", "winget:Rustlang.Rustup"], env(LANES_QI_RUSTUP="", LANES_QI_FAKE_RUNNING=""))
check("install --id Rustlang.Rustup" in asked(), "F-104: no Rust on the PC yet: the first install still goes by winget")

shutil.rmtree(T, ignore_errors=True)
print("quiet_install_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
