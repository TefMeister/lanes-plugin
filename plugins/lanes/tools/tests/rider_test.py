"""rider_test.py - the BeG0nE rider must never die on one bad recording (2026-11-04: twice in one evening on the home PC,
a Ghost Hand log the game still held open killed the loop, and a whole headset run went uncollected). Checks: a held
file is left for a later pass and moved once free; a recording is filed once, never twice; a pass that throws does not
end the loop; a recording whose header says game=? is named after the collector's open run, never "?".
Nothing of a real game; everything in a temp folder. Exit 0 = pass."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(os.path.dirname(HERE))
fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def main():
    t = tempfile.mkdtemp(prefix="rider-test-")
    os.environ["LANES_CONFIG"] = os.path.join(t, "lanes.conf")
    os.environ["LANES_STATE_DIR"] = os.path.join(t, "state")
    os.environ["LANES_GD_DIR"] = os.path.join(t, "shelves")
    os.environ["LANES_BEGONE"] = os.path.join(t, "begone-home")
    open(os.environ["LANES_CONFIG"], "w").write("machine_name = TESTPC\n")
    sys.path.insert(0, os.path.join(PLUGIN, "begone"))
    import rider as R
    R.say = lambda msg: said.append(msg)
    said = []

    # 1. a recording the game still holds open: Windows refuses the move; the rider leaves it and lives
    logs = os.path.join(t, "logs")
    os.makedirs(logs)
    p = os.path.join(logs, "ghosthand_2026-11-04.ghl")
    open(p, "w").write("game=?\npid=lua\n" + "x" * 500)
    held = open(p, "r")                      # Python opens without delete-sharing, as the game's own handle does
    calls = []
    R.file_one = lambda tool, path, game=None: calls.append((path, game)) or "filed"
    tool = {"name": "Ghost Hand BeG0nE", "short": "ghost-hand"}
    announced, filed = {p}, set()
    if os.name == "nt":
        R.file_ended([(tool, p, "pretend-game-vr")], announced, filed)
        check(os.path.isfile(p), "a held file stays where it is (not lost, not half-moved)")
        check(p in filed, "a held file is remembered as filed")
        check(any("still held open" in s for s in said), "the rider says the file is still held")
        R.file_ended([(tool, p, "pretend-game-vr")], announced, filed)
        check(len(calls) == 1, f"a held file is filed once, not again on the next pass (filed {len(calls)} times)")
    else:
        print("skip held-file checks: only Windows refuses to move an open file")
    held.close()
    R.file_ended([(tool, p, "pretend-game-vr")], announced, filed)
    check(not os.path.exists(p) and os.path.isfile(os.path.join(logs, "done", os.path.basename(p))),
          "once free, the file is moved into done\\")
    check(p not in filed and p not in announced, "a moved file is forgotten")
    check(len(calls) == 1, f"filed exactly once in all ({len(calls)})")

    # 2. a filer that throws is reported, and the file is still put away
    q = os.path.join(logs, "ghosthand_2026-11-05.ghl")
    open(q, "w").write("game=x\n")

    def boom(*a, **k):
        raise RuntimeError("filer broke")
    R.file_one = boom
    R.file_ended([(tool, q, "x")], set(), set())
    check(any("could not file" in s for s in said) and not os.path.exists(q), "a filer that throws does not stop the rest")

    # 3. a pass that throws does not end the loop (with a test-only mutex, so a real rider on this PC is not in the way)
    R.ONE_RIDER_MUTEX = f"Local\\BeG0nE-rider-test-{os.getpid()}"
    passes = []

    def bad_pass(*a):
        passes.append(1)
        if len(passes) == 1:
            raise PermissionError("[WinError 32] the file is used by another process")
        raise KeyboardInterrupt              # the second pass ends the test
    R.one_pass, R.POLL_S = bad_pass, 0
    R.PID_FILE = os.path.join(t, "ride.pid")
    real_feature_on, R.feature_on = R.feature_on, lambda name: False
    R.write_state = lambda **k: None
    try:
        R.run()
    except KeyboardInterrupt:
        pass
    check(len(passes) == 2, "after a pass throws, the rider runs the next one")
    check(any("one pass failed, carrying on" in s for s in said), "the failed pass is written to the rider's log")

    # F-692 (0.143.1): a long filing goes on beside the looking; the rider "stopped" for minutes when a game closed
    import threading
    go_on, order = threading.Event(), []
    R.file_one = lambda *a, **k: order.append("filing") or go_on.wait(20) or "filed"
    R.save_reports = lambda now, filed_now: order.append("saved")
    r1 = os.path.join(logs, "long_run.ghl")
    open(r1, "w").write("game=x\n")
    announced, filed, began = set(), set(), __import__("time").time()
    R.file_beside([(tool, r1, "x")], announced, filed, began)
    R.file_beside([(tool, r1, "x")], announced, filed, began)
    check(__import__("time").time() - began < 5 and R.filing(), "a filing that takes minutes does not hold the rider")
    check(order == ["filing"], "... and the same log is not filed twice meanwhile")
    go_on.set()
    R._filing[0].join(20)
    check(order == ["filing", "saved"] and not os.path.exists(r1) and not R.filing(), "it is put away and saved when it is done")

    # F-628 (0.141.1): when nobody can say whether a feature is on, the two that upload and delete count as off
    R.feature_on, asked = real_feature_on, []

    def no_answer(*a, **k):
        asked.append(a)
        raise OSError("no such program")
    real_run, R.hidden.run = R.hidden.run, no_answer
    R._feature_cache.clear()
    check(not R.feature_on("begone_autosave") and not R.feature_on("begone_video_tidy"), "no answer: nothing is uploaded, no video deleted")
    check(R.feature_on("collector") and len(asked) == 3, "... the harmless ones go on as before")
    import autosave as A
    perm = ["READ"]
    A._git = lambda repo, *a, **k: (0, "https://github.com/some/one.git\n")
    A.hidden.run = lambda *a, **k: type("R", (), {"stdout": perm[0] + "\n"})()
    check("somebody else's" in A._not_ours("x"), "reports are never saved into a copy of somebody else's project")
    perm[0] = ""
    check("did not say" in A._not_ours("x"), "... nor when GitHub does not answer")
    perm[0] = "ADMIN"
    check(A._not_ours("x") == "" and "some/one" in A._asked, "... in our own they are")
    R.hidden.run = real_run
    R._feature_cache.clear()

    # 4. game=? is named after the collector's open run, never "?"
    runs = [{"game": "visceral-re8-vr", "exe": "re8.exe"}]
    check(R.game_of({"game": "visceral-re8-vr"}) == "visceral-re8-vr", "a header's game is kept")
    check(R.game_of({"game": "?"}, ["re8.exe"], runs) == "visceral-re8-vr", "game=? takes the open run's game")
    check(R.game_of({}, [], runs) == "visceral-re8-vr", "no game= and one open run: that run's game")
    check(R.game_of({"game": "?"}, [], []) == R.UNKNOWN_GAME, "nothing to go by: unknown-game, not ?")
    two = runs + [{"game": "the-darkness-vr", "exe": "darkness.exe"}]
    check(R.game_of({"game": "?"}, [], two) == R.UNKNOWN_GAME, "two open runs and no clue: unknown-game, no guess")
    check(R.game_of({"game": "?"}, ["darkness.exe"], two) == "the-darkness-vr", "two open runs: the VR one wins")
    check("?" not in R.UNKNOWN_GAME, "the fallback name is a valid folder name")

    # 5. one rider per PC (0.116.x: two riders on the Developer PC each started OBS; the second start crashed it and
    # every "OBS has crashed!" box played the Windows error sound at Silent Hill 2's cutscene starts)
    check(R.is_rider_cmd(["pythonw.exe", r"C:\x\begone\rider.py", "run"]), "a rider loop's command line is seen")
    check(R.is_rider_cmd(["python", "/x/camera-jitter/ride-along/ride.py", "run"]), "the old ride.py loop too")
    check(not R.is_rider_cmd(["python", r"C:\x\begone\rider.py", "status"]), "rider.py status is not a rider")
    check(not R.is_rider_cmd(["python", r"C:\x\tools\obs-rec.py", "run"]), "another program's run is not a rider")
    if os.name == "nt":
        import subprocess
        import time
        check(not R.take_the_one_rider_lock(), "a second rider in the same PC cannot take the lock the first holds")
        said.clear(); passes.clear()
        R.run()                                      # returns at once: the lock is held (by section 3's run)
        check(not passes, "a second rider does not ride")
        check(any("another rider already runs" in s for s in said), "and says so in the rider's log")
        other = R.ONE_RIDER_MUTEX + "-child"
        code = ("import sys,time; sys.path.insert(0, sys.argv[1]); import rider as R; "
                "print('held' if R.take_the_one_rider_lock(sys.argv[2]) else 'refused', flush=True); time.sleep(3)")
        child = subprocess.Popen([sys.executable, "-c", code, os.path.join(PLUGIN, "begone"), other],
                                 stdout=subprocess.PIPE, text=True, env=os.environ.copy())
        first = child.stdout.readline().strip()
        check(first == "held", f"a rider in another process takes the lock ({first})")
        check(not R.take_the_one_rider_lock(other), "while it runs, this process cannot take it")
        child.wait(timeout=20)
        time.sleep(0.3)
        check(R.take_the_one_rider_lock(other), "once that rider has ended, the lock is free (a killed rider never blocks)")

    # F-400 (0.137.1): another program that needs OBS pauses the automatic recording; the pause runs out by itself
    import time as _time
    R.REC_PAUSE = os.path.join(t, "state", "begone-record-off.json")
    R.record_wanted = lambda: True
    R.recording_now = lambda: False
    R.exe_of = lambda pid: "game.exe"
    started = []
    R.rec = lambda *args: started.append(args) or (True, "recording")
    line = R.record_off(30, "PCVR Performance Optimizer")
    check("PCVR Performance Optimizer" in line, "F-400: a pause is taken and says who asked: " + line)
    said.clear()
    check(not R.start_recording({"pid": "1"}, "pretend-game-vr") and not started,
          "F-400: while paused, a game start does not open OBS")
    check(any("paused until" in s and "PCVR Performance Optimizer" in s for s in said), "F-400: ... and the log says why")
    check(R.record_paused(now=_time.time() + 31 * 60) is None and not os.path.isfile(R.REC_PAUSE),
          "F-400: a pause nobody ended runs out by itself and its file goes")
    R.record_off(100000)
    with open(R.REC_PAUSE, encoding="utf-8") as f:
        import json as _json
        left_min = (_json.load(f)["until"] - _time.time()) / 60
    check(left_min <= R.REC_PAUSE_MAX_MIN + 1, "F-400: a pause is never longer than the limit (%d min)" % left_min)
    check("back on" in R.record_on() and R.start_recording({"pid": "1"}, "pretend-game-vr") and len(started) == 1,
          "F-400: record-on ends it and the next game start records again")

    print("rider_test: " + ("all passed" if not fails else f"{fails} failed"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
