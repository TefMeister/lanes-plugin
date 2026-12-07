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
           {"name": "arpy", "version": "1.1", "latest_version": "2.0"}], open(pip, "w"))
pins = os.path.join(d, "pins.json")
json.dump({"psutil": ["x64dbg_automate (requires psutil<7.0.0,>=6.1.1)"], "pyvex": ["angr (requires pyvex==9.3.3)"],
           "cle": ["angr (requires cle==9.3.3)"],
           "archinfo": ["angr (requires archinfo==9.3.3)", "cle (requires archinfo==9.3.3)"],
           "arpy": ["cle (requires arpy<2)"]},
          open(pins, "w"))
conf = os.path.join(d, "lanes.conf")
with open(conf, "w") as f:
    f.write("gu_hold = pip:pycparser>=3.12 | breaks angr 9.3.3\n")
env = dict(os.environ, LANES_GU_FAKE_WINGET=winget, LANES_GU_FAKE_PIP=pip, LANES_GU_FAKE_PINS=pins,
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
check("0.131.0: a helper kept back by one that comes along comes along too, steps deep (archinfo, arpy)",
      all(items.get("pip:%s" % k, {}).get("verdict") == "WITH"
          for k in ("cle:9.3.3:10.0.0", "archinfo:9.3.3:10.0.0", "arpy:1.1:2.0")))
check("0.131.0: the Quest's own PC program is build-critical, like Virtual Desktop",
      items.get("winget:Meta.Oculus:1.103.0:1.115.0", {}).get("verdict") == "BUILD-CRITICAL")
check("the plain list says what is offered and what is kept back",
      "Updates to offer (7)" in text and "Held back by gu_hold" in text and "Kept back by a pin" in text)
print("gu_updates_test.py: " + ("all passed" if not failed else "%d FAILED" % failed))
sys.exit(1 if failed else 0)
