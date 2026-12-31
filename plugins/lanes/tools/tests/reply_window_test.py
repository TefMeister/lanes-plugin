"""reply_window_test.py - F-734 (2026-12-28): a game's start file made in ANY session is measured in a window before a person
is asked to try it. The window-first rule stood only in /lm, /ms, /lanes:menu and /lanes:bench, so a start file made in an
ordinary session opened its game full screen at 3440 wide and nobody had looked. Exit 0 = pass."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(os.path.dirname(os.path.dirname(HERE)), "hooks", "reply-check.py")
T = tempfile.mkdtemp(prefix="reply-window-")
conf = os.path.join(T, "lanes.conf")
with open(conf, "w", encoding="utf-8") as f:
    f.write("reply_check = on\n")
ENV = dict(os.environ, LANES_CONFIG=conf, LANES_STATE_DIR=os.path.join(T, "state"))
spec = importlib.util.spec_from_file_location("reply_check", HOOK)
RC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RC)
fails = 0
n = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


def tool(name, **inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


def reply(text, *calls, session=None):
    """what the hook hands back for a reply after these tool calls"""
    global n
    n += 1
    path = os.path.join(T, "talk%d.jsonl" % n)
    with open(path, "w", encoding="utf-8") as f:
        for c in calls:
            f.write(json.dumps(c) + "\n")
    r = subprocess.run([sys.executable, HOOK], capture_output=True, text=True, encoding="utf-8", env=ENV,
                       input=json.dumps({"session_id": session or "s%d" % n, "last_assistant_message": text, "transcript_path": path}))
    return r.stdout


BAT = tool("Write", file_path="D:/Games/Old Car Game/Start in VR.bat", content="start \"\" game.exe --windowed\r\n")
LINK = tool("PowerShell", command="$s = (New-Object -ComObject WScript.Shell).CreateShortcut(\"$d/Car VR.lnk\"); $s.TargetPath = 'D:/G/car.exe'; $s.Save()")
MEASURED = tool("Bash", command="python menu_o_matic.py windowcheck 'Old Car Game'")
TRY = "The start file is ready. Please start the game with it and tell me what you see."

out = reply(TRY, BAT)
check("windowcheck" in out and "Start in VR.bat" in out, "a start file for a game, never measured, and you are asked to try it: handed back")
check("windowcheck" in reply("Double-click the new shortcut on your Desktop to play the game.", LINK), "a Desktop shortcut counts the same")
check(reply(TRY, BAT, MEASURED) == "", "measured in this session: nothing to say")
check("windowcheck" in reply(TRY, MEASURED, BAT), "... but a measurement from before the start file was made does not count")
check(reply("The start file is written; the next session tries it.", BAT) == "", "nobody is asked to try it: nothing to say")
check(reply(TRY) == "", "no start file made here: nothing to say")
check(reply("Start the game and look at the menu. Not measured yet: it may open full screen.", BAT) == "", "said plainly that it was not measured: enough")
check(reply(TRY, tool("Write", file_path="D:/tools/build.bat", content="cl /O2 mod.cpp\r\n")) == "", "a build script is no start file")
# F-792 (0.145.2): the compiler's setup file and a scratch script that calls it are no start files of a game
VC = 'call "C:/VS/vcvars64.bat"\r\ncl /nologo /O2 probe.cpp /Fe:probe.exe\r\nprobe.exe\r\n'
check(reply(TRY, tool("Write", file_path="D:/mod/cc.bat", content=VC)) == "", "F-792: a script that only compiles and runs its own probe")
check(reply(TRY, tool("Bash", command="printf 'call vcvars64.bat\\ncl /c a.cpp\\ngame.exe' > cc.bat && cmd //c cc.bat")) == "", "F-792: ... made in a command too")
check(reply(TRY, tool("Write", file_path="C:/Users/x/AppData/Local/Temp/s/scratchpad/run.bat", content="D:/g/game.exe -w")) == "", "F-792: a file in the scratch folder")
check("windowcheck" in reply(TRY, tool("Write", file_path="D:/mod/Build and play.bat", content=VC + 'start "" "D:/g/game.exe"\r\n')), "F-792: ... but one that builds and then starts the game still counts")
check(reply("Run the tests.", tool("Write", file_path="D:/x/run.cmd", content="python.exe tests.py")) == "", "nor is a script that runs Python")
first, again = reply(TRY, BAT, session="same"), reply(TRY, BAT, session="same")
check("windowcheck" in first and again == "", "said once per start file, not at every reply")

print("reply_window_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
