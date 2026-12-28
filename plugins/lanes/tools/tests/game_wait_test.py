"""game_wait_test.py - tools/game_wait.py (0.144.0): a window that finds another one busy with a game waits, then starts.

In a temp state folder with pretend windows, holds and locks (no real game, no real window is looked at).
Run: python game_wait_test.py   (exit 0 = all passed)
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime

T = tempfile.mkdtemp(prefix="lanes-gamewait-")
STATE, WINDOWS = os.path.join(T, "state"), os.path.join(T, "windows")
for d in (os.path.join(STATE, "clash"), os.path.join(STATE, "game-done"), os.path.join(STATE, "projects-held"), WINDOWS, os.path.join(T, "board", "status")):
    os.makedirs(d)
CONF = os.path.join(T, "lanes.conf")
os.environ.update(LANES_STATE_DIR=STATE, LANES_WINDOWS_DIR=WINDOWS, LANES_CONFIG=CONF, LANES_GAME_WAIT_GAMES=",",      # "," = none (an empty one never reaches a child on Windows)
                 
                  LANES_CLASH_LIVE_WINDOWS="111,222,333", LANES_CLASH_WINDOW="111", LANES_GAME_WAIT_LOOK_S="0.2",
                  LANES_GAME_WAIT_SETTLE_S="0.3", PYTHONIOENCODING="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
HOOK = os.path.join(os.path.dirname(TOOLS), "hooks", "clash-guard.py")
sys.path.insert(0, TOOLS)
import clash  # noqa: E402
import game_wait as G  # noqa: E402

fails = 0
C = {"machine_name": "PC1", "role": "HOME"}


def check(what, ok, more=""):
    global fails
    fails += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + what + ("" if ok else "   <- " + str(more)[:300]))


def conf(wait="on"):
    with open(CONF, "w", encoding="utf-8") as f:
        f.write("machine_name = PC1\nrole = HOME\nclash_guard = on\ngame_wait = %s\n" % wait)


def clear():
    for d in (os.path.join(STATE, "clash"), os.path.join(STATE, "game-done"), os.path.join(STATE, "projects-held"), WINDOWS):
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))


def window(pid, session, name, idle_min=0):
    with open(os.path.join(WINDOWS, "%d.json" % pid), "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "sessionId": session, "name": name, "status": "idle" if idle_min else "busy",
                   "statusUpdatedAt": (time.time() - idle_min * 60) * 1000}, f)


def hold(project, session, pid=0, claim="/lm"):
    with open(os.path.join(STATE, "projects-held", project + ".json"), "w", encoding="utf-8") as f:
        json.dump({"session": session, "since": 1, "last": 2, "pid": pid, "claim": claim}, f)


def lock(session, project="all", by="", window_pid=0):
    with open(os.path.join(STATE, "clash", "live.lock"), "w", encoding="utf-8") as f:
        f.write("machine = PC1\nsince = %s\njob = live\nproject = %s\nsession = %s\n" % (clash.now_text(), project, session)
                + ("window = %d\n" % window_pid if window_pid else "") + ("by = %s\n" % by if by else ""))


def lock_session():
    return next((r.get("session") for r in clash.local_locks() if r["job"] == "live"), None)


def hook(prompt, session="ME", event="UserPromptSubmit"):
    data = {"hook_event_name": event, "session_id": session}
    if event == "PreToolUse":
        data["tool_input"] = {"skill": prompt.lstrip("/")}
    else:
        data["prompt"] = prompt
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(data), capture_output=True, text=True, encoding="utf-8")
    try:
        said = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    except (ValueError, KeyError):
        said = ""
    return r.returncode, said, r.stderr


def who_tests():
    clear()
    window(111, "ME", "my window")
    check("nobody has a game: free", G.others(C, "sh2", "ME") == [], G.others(C, "sh2", "ME"))

    window(222, "THEY", "Darkness port")
    lock("THEY", window_pid=222)
    hold("darkness", "THEY")
    said = G.others(C, "sh2", "ME")
    check("a typed /lm in another window: its game and its window's name, said once",
          len(said) == 1 and "darkness" in said[0] and "Darkness port" in said[0], said)

    lock("tool-%d" % os.getpid(), "darkness", by="collector")
    os.environ["LANES_GAME_WAIT_GAMES"] = "darkness"
    said = G.others(C, "sh2", "ME")
    check("the collector's lock names the window too, and the running game is not said twice",
          len(said) == 1 and "Darkness port" in said[0], said)
    check("the game's own window is not told to wait for itself", G.others(C, "darkness", "THEY") == [], G.others(C, "darkness", "THEY"))
    check("nor when it types the command again, before the project is known", G.others(C, "", "THEY") == [], G.others(C, "", "THEY"))
    os.environ["LANES_GAME_WAIT_GAMES"] = ","

    clear()
    window(222, "THEY", "Darkness port")
    hold("darkness", "THEY")
    check("between two builds (no lock, no game running) the other window still has it",
          any("not finished" in t for t in G.others(C, "sh2", "ME")), G.others(C, "sh2", "ME"))
    window(222, "THEY", "Darkness port", idle_min=45)
    check("a window idle for 45 minutes has finished", G.others(C, "sh2", "ME") == [], G.others(C, "sh2", "ME"))
    window(222, "THEY", "Darkness port", idle_min=5)
    check("one idle for 5 minutes has not", len(G.others(C, "sh2", "ME")) == 1)
    hold("darkness", "THEY", claim="/pd")
    check("a /pd holds no game", G.others(C, "sh2", "ME") == [], G.others(C, "sh2", "ME"))
    clear()
    window(444, "GONE", "closed window")
    hold("darkness", "GONE")
    check("a window that was closed does not count", G.others(C, "sh2", "ME") == [], G.others(C, "sh2", "ME"))
    os.environ["LANES_GAME_WAIT_GAMES"] = "Some Game"
    check("a running game nobody claims is still somebody's", G.others(C, "sh2", "ME") == ["the game Some Game is running"])
    os.environ["LANES_GAME_WAIT_GAMES"] = ","


def hook_tests():
    clear()
    window(111, "ME", "my window")
    window(222, "THEY", "Darkness port")
    lock("THEY", window_pid=222)
    hold("darkness", "THEY")
    code, said, err = hook("/lm sh2")
    check("a typed /lm goes through with the order to wait, naming the window",
          code == 0 and "game_wait.py" in said and "Darkness port" in said and "BACKGROUND" in said, (code, said, err))
    check("and takes nothing away from the other window", lock_session() == "THEY", lock_session())
    code, said, _ = hook("/ms sh2")
    check("/ms too, and it tells the person the PC is free", code == 0 and "tell them the PC is free" in said, said)
    code, said, _ = hook("lanes:lm", event="PreToolUse")
    check("and Claude opening the skill itself", code == 0 and "game_wait.py" in said, said)
    code, said, err = hook("/fullauto sh2")
    check("/fullauto is refused as before", code == 2 and "CLASH GUARD" in err, (code, err))
    conf("off")
    code, said, err = hook("/lm sh2")
    check("switched off: refused with one line, as before", code == 2 and "CLASH GUARD" in err and not said, (code, err))
    conf()
    code, said, _ = hook("/lm force sh2")
    check("\"force\" starts at once", code == 0 and not said and lock_session() == "ME", (code, said, lock_session()))
    clear()
    code, said, _ = hook("/lm sh2")
    check("nobody has a game: the lock is taken and nothing is said", code == 0 and not said and lock_session() == "ME", said)


def wait_tests():
    clear()
    window(111, "ME", "my window")
    window(222, "THEY", "Darkness port")
    lock("THEY", window_pid=222)
    hold("darkness", "THEY")
    done = {}
    t = threading.Thread(target=lambda: done.update(code=G.wait(C, "sh2", "ME", 1.0)))
    t.start()
    time.sleep(0.8)
    check("it waits while the other window has the game", "code" not in done and lock_session() == "THEY", done)
    os.remove(os.path.join(STATE, "clash", "live.lock"))            # closed for a rebuild: the window still has it
    time.sleep(1.8)
    check("a rebuild is not the end", "code" not in done, done)
    os.remove(os.path.join(STATE, "projects-held", "darkness.json"))
    time.sleep(0.5)
    check("quiet, but not long enough yet", "code" not in done, done)
    t.join(10)
    check("then it ends by itself, and this session holds the game", done.get("code") == G.START and lock_session() == "ME",
          (done, lock_session()))

    clear()
    window(111, "ME", "my window")
    window(333, "TOO", "also waiting")
    res = {}
    both = [threading.Thread(target=lambda s=s: res.update({s: G.take_lock(C, "", s)[0]})) for s in ("ME", "TOO")]
    for t in both:
        t.start()
    for t in both:
        t.join()
    check("two windows that waited for the same game: exactly one starts, and it holds the lock",
          sorted(res.values()) == [False, True] and res.get(lock_session()) is True, (res, lock_session()))

    clear()
    lock("THEY", "darkness", window_pid=222)
    os.environ["LANES_CLASH_LIVE_WINDOWS"] = "222"
    check("its own window was closed: it ends without starting anything",
          G.wait(C, "sh2", "ME", 0.1) == G.CLOSED and lock_session() == "THEY")
    os.environ["LANES_CLASH_LIVE_WINDOWS"] = "111,222,333"
    keep, G.GIVE_UP_H = G.GIVE_UP_H, 0.0001
    check("it does not wait for ever", G.wait(C, "sh2", "ME", 0.1) == G.GAVE_UP and lock_session() == "THEY")
    G.GIVE_UP_H = keep
    keep, G.look = G.look, lambda *a: 1 / 0
    t0 = time.time()
    G.GIVE_UP_H = 0.0003
    check("a look that failed is never \"free\"", G.wait(C, "sh2", "ME", 0.1) == G.GAVE_UP and time.time() - t0 > 0.9)
    G.look = keep
    check("the minutes come from the command, then lanes.conf, then 3",
          [G.quiet_minutes(c, a) for c, a in (({}, ["x", "--quiet-min", "7"]), ({"game_wait_min": "5"}, ["x"]), ({"game_wait_min": "soon"}, ["x"]))]
          == [7.0, 5.0, 3.0])


def done_tests():
    clear()
    window(111, "ME", "my window")
    window(222, "THEY", "Darkness port")
    lock("THEY", window_pid=222)
    hold("darkness", "THEY")
    check("only the window that has the game can say it is done with it",
          not G.say_done(C, "darkness", "ME")[0] and lock_session() == "THEY")
    res = {}
    t = threading.Thread(target=lambda: res.update(code=G.wait(C, "sh2", "ME", 60.0)))
    t.start()
    time.sleep(0.6)
    ok, line = G.say_done(C, "", "THEY")
    t.join(5)
    check("the other window says it closed its game for good: the waiting one starts at once, not after the quiet time",
          ok and res.get("code") == G.START and lock_session() == "ME", (line, res, lock_session()))
    check("its hold on the project's files stays (it is still saving)",
          os.path.isfile(os.path.join(STATE, "projects-held", "darkness.json")))
    ok, _ = clash.take(C, "live", "darkness", "THEY")
    check("it cannot take the game back while the next one has it, and it counts as wanting it again",
          not ok and G.look_done() == {}, G.look_done())
    clash.release(C, "live", local_only=True)
    G.say_done(C, "darkness", "THEY")
    clash.take(C, "live", "darkness", "tool-%d" % os.getpid(), by="collector")
    clash.release(C, "live", "darkness", local_only=True)
    check("the game was started again after all: the old \"done\" no longer counts",
          len(G.others(C, "sh2", "ME")) == 1, G.others(C, "sh2", "ME"))


conf()
who_tests()
hook_tests()
wait_tests()
done_tests()
print("game_wait.py: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
