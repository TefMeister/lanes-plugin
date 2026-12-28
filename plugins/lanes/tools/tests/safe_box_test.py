"""safe_box_test.py - the Sandbox report names what changed, takes Windows' own doings away, and never calls a failed
run fine (2026-12-26).

No Sandbox is opened here: the notes a run would bring back are written by hand into this test's own folder. The run
with a real Sandbox is `safe_box.py try tests/safe_box_probe --run probe.cmd`. Exit 0 = pass."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
W = tempfile.mkdtemp(prefix="box-")
os.environ["LANES_BOX"] = os.path.join(W, "home")
import safe_box as B  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += not ok


def notes(name, before, after, events, files_before, files_after, watchers=None, ran=None):
    run = os.path.join(W, "home", name)
    os.makedirs(os.path.join(run, "out"))
    blank = {"processes": [], "services": [], "drivers": [], "tasks": [], "startup": [], "firewall": [], "hosts": "A"}
    for tag, part, files in (("before", before, files_before), ("after", after, files_after)):
        with open(os.path.join(run, "out", tag + ".json"), "w", encoding="utf-8") as f:
            json.dump(dict(blank, **part), f)
        with open(os.path.join(run, "out", tag + "-files.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(files))
    with open(os.path.join(run, "out", "run.json"), "w", encoding="utf-8") as f:
        json.dump({"ran": ran or {"started": True, "ended": True, "code": 0}, "events": events,
                   "watchers": watchers or {"processes": True, "names": True, "addresses": True}}, f)
    with open(os.path.join(run, "asked.json"), "w", encoding="utf-8") as f:
        json.dump({"thing": name, "run": "thing.exe", "seconds": 60, "when": "2026-12-26T12:00:00"}, f)
    return run


def said(run):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = B.report(run)
    return code, out.getvalue()


OWN_NOISE = r"C:\Windows\System32\svchost.exe|svchost -k netsvcs|C:\Windows\System32\services.exe"
quiet = notes("quiet", {}, {"processes": ["svchost.exe|c"]}, {"started": [OWN_NOISE], "names": ["time.windows.com"], "addresses": []},
              ["c:\\windows\\a.dll"], ["c:\\windows\\a.dll", "c:\\windows\\prefetch\\x.pf"])
with open(B.quiet_file(), "w", encoding="utf-8") as f:
    json.dump(B.findings(quiet), f)

bad = notes("thing",
            {"startup": ["HKCU:\\...\\Run|OneDrive|x"], "tasks": ["\\Old|a"]},
            {"startup": ["HKCU:\\...\\Run|OneDrive|x", "HKCU:\\...\\Run|Evil|c:\\programdata\\evil.exe"],
             "tasks": ["\\Old|a", "\\EvilTask|c:\\programdata\\evil.exe"], "services": ["evilsvc|Auto|c:\\evil.sys"],
             "processes": ["svchost.exe|c", "evil.exe|c:\\programdata\\evil.exe"], "hosts": "B"},
            {"started": [OWN_NOISE, r"C:\ProgramData\evil.exe|evil.exe --quiet|C:\Windows\System32\cmd.exe"],
             "names": ["time.windows.com", "evil.example"], "addresses": ["203.0.113.7:443|evil.exe", "127.0.0.1:80|x"]},
            ["c:\\windows\\a.dll"],
            ["c:\\windows\\a.dll", "c:\\windows\\prefetch\\x.pf", "c:\\programdata\\evil.exe", "c:\\programdata\\note.txt",
             "c:\\box\\out\\before.json"])
code, text = said(bad)
check(code == 0, "a run that came back is reported")
check("Evil|c:\\programdata\\evil.exe" in text, "a new line in Windows' start-up is named")
check("EvilTask" in text and "evilsvc" in text, "a new planned task and a new service are named")
check("evil.example" in text and "203.0.113.7:443" in text, "the name it looked up and the address it tried are named")
check("hosts file was changed" in text, "a changed hosts file is said")
check("c:\\programdata\\evil.exe" in text and "Files it left in all: 2 (1 that can run)" in text, "its files are counted, the ones that can run listed")
check("OneDrive" not in text and "\\Old" not in text, "what was there before is not blamed on it")
check("time.windows.com" not in text and "svchost -k" not in text and "x.pf" not in text, "Windows' own doings from the quiet run are taken away")
check("127.0.0.1" not in text and "c:\\box\\" not in text, "the PC talking to itself and our own notes folder are left out")
check("does not show that it is harmless" in text, "the report never says harmless")

blind = notes("blind", {}, {}, {"started": [], "names": [], "addresses": []}, [], [], watchers={"processes": True, "names": False, "addresses": False})
code, text = said(blind)
check("did not switch on" in text and "names" in text and "addresses" in text, "a recorder that did not switch on is said, not passed over")

never = notes("never", {}, {}, {"started": [], "names": [], "addresses": []}, [], [], ran={"started": False, "ended": False, "error": "not found"})
code, text = said(never)
check("did NOT start" in text, "a thing that never started is said, not shown as a clean run")

empty = os.path.join(W, "home", "nothing")
os.makedirs(os.path.join(empty, "out"))
code, text = said(empty)
check(code == 2 and "FAILED" in text and "Nothing can be said" in text, "a Sandbox that brought no notes back is a failed run, never a clean one")

cfg = B.config(r"C:\runs\r1", r"C:\things\t")
check("<Networking>Disable</Networking>" in cfg and "<ClipboardRedirection>Disable</ClipboardRedirection>" in cfg
      and "<VGpu>Disable</VGpu>" in cfg, "the Sandbox gets no internet, no clipboard, no graphics card")
check(cfg.count("<ReadOnly>true</ReadOnly>") == 2 and cfg.count("<ReadOnly>false</ReadOnly>") == 1
      and r"C:\runs\r1\out</HostFolder><SandboxFolder>C:\box\out</SandboxFolder><ReadOnly>false" in cfg,
      "the thing and the watcher are read-only; only the notes folder can be written")

check("LogonCommand" not in cfg, "nothing is started by a login: the Sandbox has no window and no desktop (wsb exec runs the watcher)")

# --- the run in one line, as it goes on the list and the page
words = open(os.path.join(bad, "words.txt"), encoding="utf-8").read()
check("START-UP" in words and "HOSTS" in words and "left 2 files (1 that can run)" in words, "the one line says start-up, hosts file and files: " + words[:80])
check(not any(w in words.lower() for w in ("harmless", "clean", "safe", "fine")), "the one line never gives a verdict")
blind_words = open(os.path.join(blind, "words.txt"), encoding="utf-8").read()
check("blind for" in blind_words, "a recorder that was off is in the one line too")

# --- wsb's answers are data; a start that fails is a failed run, and only our own Sandbox is ever stopped
calls = []


def fake_wsb(args, limit):
    calls.append(args)
    if args[0] == "list":
        return True, {"WindowsSandboxEnvironments": [{"Id": "other-box"}] if fake_wsb.other else []}
    if args[0] == "start":
        return fake_wsb.start
    return True, {"ExitCode": 0}


fake_wsb.other, fake_wsb.start = True, (True, {"Id": "ours"})
real = B.wsb, B.wsb_exe, B.SANDBOX_EXE
B.wsb, B.wsb_exe, B.SANDBOX_EXE = fake_wsb, (lambda: "wsb.exe"), sys.executable
run = B.prepare("", "", 1)
try:
    B.go(run, 1)
    refused = False
except SystemExit:
    refused = True
check(refused and not any(c[0] in ("start", "stop") for c in calls), "with somebody else's Sandbox open nothing is started and nothing is stopped")
fake_wsb.other, fake_wsb.start = False, (True, {"Id": "ours"})
real_free, waits = B.free_gb, []
B.free_gb, B.MEMORY_WAIT_S, B.MEMORY_LOOK_S = (lambda: waits.append(1) or 2.0), 0.2, 0.1
del calls[:]
try:
    B.go(run, 1)
    refused = ""
except SystemExit as e:
    refused = str(e)
check("2.0 GB of memory is free" in refused and len(waits) > 1 and not any(c[0] == "start" for c in calls),
      "F-707: too little free memory: it waits, then opens nothing and says why")
B.free_gb, real_game = (lambda: 7.0), B.game_running
B.game_running = lambda: True
try:
    B.room_for_it()
    beside = "opened"
except SystemExit:
    beside = "waited"
B.game_running = lambda: False
check(beside == "waited" and B.room_for_it() is None, "F-707: 7 GB is enough with nothing running, not beside a game")
B.game_running = real_game
check(real_free() is None or real_free() > 0, "F-707: this PC's free memory can be read")
B.free_gb = lambda: 12.0
fake_wsb.other, fake_wsb.start = False, (False, "no")
del calls[:]
check(B.go(run, 1) is False and said(run)[0] == 2 and not any(c[0] == "stop" for c in calls), "a Sandbox that did not start is a failed run")
fake_wsb.start = (True, {"Id": "ours"})
del calls[:]
B.go(run, 1)
check(["stop", "--id", "ours"] in calls and [c for c in calls if c[0] == "exec"][0][-1] == "System",
      "the watcher runs as Windows itself, and our own Sandbox is closed by its number afterwards")
B.wsb, B.wsb_exe, B.SANDBOX_EXE = real

B.free_gb = real_free
# --- F-714: the command as it was typed, and a block said as a block
check(B.as_meant("setup.exe C:/Program Files/Git/VERYSILENT /NORESTART") == "setup.exe /VERYSILENT /NORESTART", "Git Bash's folder is taken off a switch")
check(B.as_meant("C:/Program Files/Git/S") == "/S" and B.as_meant('"C:\\Git Tools\\a.exe" /S') == '"C:\\Git Tools\\a.exe" /S', "... and off nothing else")
check(B.as_meant("cd x64 & regsvr32 /s %CD%\\a.dll") == "cd x64 & regsvr32 /s !CD!\\a.dll" and B.as_meant("a %cd%\\b") == "a %cd%\\b",
      "%CD% behind a cd names the new folder")
late = B.prepare("", "cd x & a %CD%", 1)
check(json.load(open(os.path.join(late, "kit", "job.json")))["late"] is True, "... and the watcher is told")
check("was not allowed to start" in B.how_it_went({"ended": True, "code": 4551}, {}) and
      B.how_it_went({"ended": True, "code": 0}, {}) == "ended by itself (code 0)", "a program Windows blocked did not 'end by itself'")

# --- the rule for the list: a ready-made download needs a run about the very files it lists
import safe_list as L  # noqa: E402
import safe_record as R  # noqa: E402
h1, h2 = "a" * 64, "b" * 64
rel = {"id": "DL-001", "kind": "release", "source": "x/y", "files": {"a.zip": h1}}
check(L.needs_box(rel) and L.needs_box({"kind": "url", "source": "https://x/a.zip", "sha256": h1})
      and not L.needs_box({"kind": "url", "source": "https://x/m.safetensors", "sha256": h1})
      and not L.needs_box({"kind": "url", "source": "https://x/m.pth", "sha256": h1})
      and L.needs_box({"kind": "winget", "source": "A.B"}) and not L.needs_box({"kind": "git", "source": "a/b"}),
      "a release, a single file and a catalogue program need a run; a file of numbers and source we build do not")
cat = {"id": "DL-002", "kind": "winget", "source": "A.B", "version": "2", "sandbox": {"date": "2026-12-26", "version": "1"}}
check(not L.boxed(cat) and L.boxed(dict(cat, version="1")), "a catalogue program's run counts for the version it was about, no other")
check(R.manifest_word("  InstallerType: wix\n    Silent: /quiet /norestart\n", "Silent") == "/quiet /norestart"
      and R.manifest_word("x: 1", "Silent") == "", "the installer's own quiet switch is read from winget's notes")
check(not L.boxed(rel) and L.unboxed({"entries": [rel]}) == ["DL-001"], "no run on file: named")
rel["sandbox"] = {"date": "2026-12-26", "words": "w", "files": [h1]}
check(L.boxed(rel) and L.unboxed({"entries": [rel]}) == [], "a run about these files: fine")
rel["files"] = {"a.zip": h2}
check(not L.boxed(rel), "a new version's files are not covered by the old version's run")

import zipfile  # noqa: E402
evil = os.path.join(W, "evil.zip")
with zipfile.ZipFile(evil, "w") as z:
    z.writestr("../outside.txt", "x")
try:
    R.unpack(evil, os.path.join(W, "unpacked"))
    escaped = True
except SystemExit:
    escaped = False
check(not escaped and not os.path.exists(os.path.join(W, "outside.txt")), "a zip with a path outside its own folder is not unpacked")

shutil.rmtree(W, ignore_errors=True)
print("safe_box_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
