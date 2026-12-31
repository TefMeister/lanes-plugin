"""gu_updates_test.py - tools/gu_updates.py (0.127.0, issue #25): winget's table and pip's list read into items, held
and pinned updates left out with their reasons, a program's major jump marked. No network, no installer."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "gu_updates.py")
failed = 0


def check(what, ok):
    global failed
    print(("ok    " if ok else "FAIL  ") + what)
    failed += not ok


d = tempfile.mkdtemp()
# F-787 (0.145.2): a maker who only publishes test versions was "no releases" on the watch list for ever
sys.path.insert(0, os.path.join(HERE, ".."))
os.environ.pop("LANES_GU_FAKE_RELEASES", None)
os.environ.pop("LANES_GU_NO_NET", None)
os.environ["LANES_SAFE_RELEASES"] = os.path.join(d, "github.json")
with open(os.environ["LANES_SAFE_RELEASES"], "w", encoding="utf-8") as f:
    json.dump({"a/tests-only/releases/latest": None, "a/tests-only/releases?per_page=10": [
        {"tag_name": "v0.1", "published_at": "2026-12-01T00:00:00Z", "prerelease": True},
        {"tag_name": "v0.3", "published_at": "2026-12-30T00:00:00Z", "prerelease": True},
        {"tag_name": "v0.4", "published_at": None, "draft": True}],
        "a/normal/releases/latest": {"tag_name": "v2", "published_at": "2026-12-01T00:00:00Z"}}, f)
import gu as GU  # noqa: E402
rel = GU.latest_release("a/tests-only")
check("F-787: only test versions: the newest of them is found, a draft never", rel.get("tag_name") == "v0.3" and rel.get("only_tests"))
check("F-787: a full version is still the one that counts", GU.latest_release("a/normal") .get("tag_name") == "v2")
check("F-787: no release at all stays nothing", GU.latest_release("a/none") == {})
os.environ.pop("LANES_SAFE_RELEASES")
winget = os.path.join(d, "winget.txt")
with open(winget, "w", encoding="utf-8") as f:
    f.write("Name                 Id                     Version        Available Source\n"
            "--------------------------------------------------------------------------\n"
            "OBS Studio           OBSProject.OBSStudio   32.2.2         33.0.3    winget\n"
            "Zoom Workplace       Zoom.Zoom.EXE          7.2.1 (48556)  7.2.5     winget\n"
            "Ubisoft Connect      Ubisoft.Connect        < 175.2.0      175.2.1   winget\n"
            "Telegram Desktop     Telegram.TelegramDesk  5.9.0          6.3.1     winget\n"
            "Ubisoft Game Launch  Ubisoft.Launch         < 175.3.0      175.3.0   winget\n"
            "Meta Quest Link      Meta.Oculus            1.103.0        1.115.0   winget\n"
            "5 upgrades available.\n\n"
            "2 package(s) have version numbers that cannot be determined. Use --include-unknown to see all results.\n")
pip = os.path.join(d, "pip.json")
json.dump([{"name": "pycparser", "version": "2.22", "latest_version": "3.12"},
           {"name": "psutil", "version": "6.1.1", "latest_version": "7.2.2"},
           {"name": "httpx", "version": "0.28.1", "latest_version": "0.29.0"},
           {"name": "angr", "version": "9.3.3", "latest_version": "10.0.0"},
           {"name": "pyvex", "version": "9.3.3", "latest_version": "10.0.0"},
           {"name": "cle", "version": "9.3.3", "latest_version": "10.0.0"},
           {"name": "archinfo", "version": "9.3.3", "latest_version": "10.0.0"},
           {"name": "arpy", "version": "1.1", "latest_version": "2.0"},
           {"name": "bitstring", "version": "4.2", "latest_version": "5.0.0"},
           {"name": "mpkg", "version": "1.0", "latest_version": "2.0"},
           {"name": "claripy", "version": "9.3.3", "latest_version": "9.3.7"}], open(pip, "w"))
# 0.131.1: what pip's own dry run says each offered package moves (the Workshop, 2026-12-07)
dry = os.path.join(d, "dry.json")
json.dump({"angr": {"install": [{"name": "angr", "version": "10.0.0", "requires": ["pyvex==10.0.0", "cle==10.0.0"]},
                                {"name": "pyvex", "version": "10.0.0", "requires": ["bitstring<5", "archinfo==10.0.0"]},
                                {"name": "cle", "version": "10.0.0", "requires": ["arpy==1.1", "archinfo==10.0.0"]},
                                {"name": "archinfo", "version": "10.0.0", "requires": []}]},
           "mpkg": {"install": [{"name": "mpkg", "version": "2.0", "requires": ["psutil>=7"]},
                                {"name": "psutil", "version": "7.2.2", "requires": []}]},
           "claripy": {"error": "ERROR: Cannot install claripy==9.3.7 because these package versions have conflicting dependencies."}},
          open(dry, "w"))
pins = os.path.join(d, "pins.json")
json.dump({"psutil": ["x64dbg_automate (requires psutil<7.0.0,>=6.1.1)"], "pyvex": ["angr (requires pyvex==9.3.3)"],
           "cle": ["angr (requires cle==9.3.3)"],
           "archinfo": ["angr (requires archinfo==9.3.3)", "cle (requires archinfo==9.3.3)"],
           "arpy": ["cle (requires arpy<2)"]},
          open(pins, "w"))
conf = os.path.join(d, "lanes.conf")
with open(conf, "w") as f:
    f.write("gu_hold = pip:pycparser>=3.12 | breaks angr 9.3.3\n")
env = dict(os.environ, LANES_GU_FAKE_WINGET=winget, LANES_GU_FAKE_PIP=pip, LANES_GU_FAKE_PINS=pins, LANES_GU_FAKE_DRYRUN=dry,
           LANES_CONFIG=conf, LANES_STATE_DIR=os.path.join(d, "state"))
out = subprocess.run([sys.executable, TOOL, "list", "--json"], capture_output=True, text=True, env=env).stdout
items = {i["item"]: i for i in json.loads(out or "[]")}
check("five programs read from winget's table, the footer is not one", sum(k.startswith("winget:") for k in items) == 6)
check("a version with a build number in brackets is cleaned", "winget:Zoom.Zoom.EXE:7.2.1:7.2.5" in items)
check("a version written '< 175.2.0' is cleaned", "winget:Ubisoft.Connect:175.2.0:175.2.1" in items)
check("a program's major jump is build-critical",
      items.get("winget:OBSProject.OBSStudio:32.2.2:33.0.3", {}).get("verdict") == "BUILD-CRITICAL")
check("a held update is HELD with its reason",
      items.get("pip:pycparser:2.22:3.12", {}).get("verdict") == "HELD"
      and "angr" in items["pip:pycparser:2.22:3.12"]["why"])
check("a pinned package is PINNED, naming the pin",
      items.get("pip:psutil:6.1.1:7.2.2", {}).get("verdict") == "PINNED"
      and "x64dbg_automate" in items["pip:psutil:6.1.1:7.2.2"]["why"])
check("an ordinary bump is offered as low risk", items.get("pip:httpx:0.28.1:0.29.0", {}).get("verdict") == "low")
text = subprocess.run([sys.executable, TOOL, "list"], capture_output=True, text=True, env=env).stdout
check("0.130.0: a major jump of a program nothing of ours uses is low, and says so",
      items.get("winget:Telegram.TelegramDesk:5.9.0:6.3.1", {}).get("verdict") == "low"
      and "major" in items["winget:Telegram.TelegramDesk:5.9.0:6.3.1"]["why"])
check("0.130.0: an unknown installed version that equals the new one is not offered",
      items.get("winget:Ubisoft.Launch:175.3.0:175.3.0", {}).get("verdict") == "UNKNOWN")
check("0.130.0: a helper pinned only by an offered package comes along with it",
      items.get("pip:pyvex:9.3.3:10.0.0", {}).get("verdict") == "WITH")
check("0.131.1: what pip's dry run moves with an offered package comes along with it, steps deep (cle, archinfo)",
      all(items.get("pip:%s" % k, {}).get("verdict") == "WITH" and "10.0.0" in items["pip:%s" % k]["why"]
          for k in ("pyvex:9.3.3:10.0.0", "cle:9.3.3:10.0.0", "archinfo:9.3.3:10.0.0")))
check("0.131.1: a pinned package the dry run does not move stays kept back (arpy: cle 10 keeps it)",
      items.get("pip:arpy:1.1:2.0", {}).get("verdict") == "PINNED")
check("0.131.1: an update that would move a package something else pins is kept back, naming both (psutil 7)",
      items.get("pip:mpkg:1.0:2.0", {}).get("verdict") == "PINNED"
      and "psutil to 7.2.2" in items["pip:mpkg:1.0:2.0"]["why"] and "x64dbg_automate" in items["pip:mpkg:1.0:2.0"]["why"])
check("0.131.1: an update pip refuses is kept back with pip's reason",
      items.get("pip:claripy:9.3.3:9.3.7", {}).get("verdict") == "PINNED"
      and "pip refuses" in items["pip:claripy:9.3.3:9.3.7"]["why"])
check("0.131.1: an offered package an offered family cannot go with says so (bitstring 5 and pyvex 10)",
      items.get("pip:bitstring:4.2:5.0.0", {}).get("verdict") in ("BUILD-CRITICAL", "low")
      and "not together with angr" in items["pip:bitstring:4.2:5.0.0"]["why"])
check("0.131.0: the Quest's own PC program is build-critical, like Virtual Desktop",
      items.get("winget:Meta.Oculus:1.103.0:1.115.0", {}).get("verdict") == "BUILD-CRITICAL")
check("the plain list says what is offered and what is kept back",
      "Updates to offer (8)" in text and "Held back by gu_hold" in text and "Kept back by a pin" in text)
# F-049 (Workshop 2026-11-21): Git and uv could not be updated: Claude Code's own shell and a connector held them open.
# They are listed as "close every Claude Code window first", never ticked inside a session.
winget2 = os.path.join(d, "winget2.txt")
with open(winget2, "w", encoding="utf-8") as f:
    f.write("Name    Id             Version  Available Source\n"
            "------------------------------------------------\n"
            "Git     Git.Git        2.47.0   2.48.1    winget\n"
            "uv      astral-sh.uv   0.5.1    0.6.0     winget\n"
            "2 upgrades available.\n")
env2 = dict(env, LANES_GU_FAKE_WINGET=winget2, LANES_GU_FAKE_PIP=os.path.join(d, "nopip.json"))
json.dump([], open(env2["LANES_GU_FAKE_PIP"], "w"))
items2 = {i["item"]: i for i in json.loads(subprocess.run([sys.executable, TOOL, "list", "--json"], capture_output=True,
                                                          text=True, env=env2).stdout or "[]")}
check("F-049: Git and uv are not offered inside a session, they wait for every Claude window to be closed",
      all(i.get("verdict") == "CLOSE-FIRST" and "close every Claude Code window" in i.get("why", "")
          for i in items2.values()) and len(items2) == 2)
text2 = subprocess.run([sys.executable, TOOL, "list"], capture_output=True, text=True, env=env2).stdout
check("F-049: the plain list puts them in their own part, with how", "Updates to offer (0)" in text2
      and "winget upgrade --id Git.Git" in text2)
print("gu_updates_test.py: " + ("all passed" if not failed else "%d FAILED" % failed))
sys.exit(1 if failed else 0)
