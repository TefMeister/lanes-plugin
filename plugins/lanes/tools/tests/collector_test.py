"""collector_test.py - the always-on collector (lanes-next, 2026-11-04) with a pretend game: a small Python program
standing in a pretend game folder, found by the collector, sampled while it runs, and shelved for Gold Digger when it
closes. Nothing of a real game; everything in a temp folder. Exit 0 = pass."""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(os.path.dirname(HERE))
fails = 0


def check(ok, what):
    global fails
    print(("  ok    " if ok else "FAIL: ") + what)
    fails += not ok


def main():
    try:
        import psutil  # noqa: F401
    except ImportError:
        print("collector: skipped (no psutil on this PC)")
        return 0
    t = tempfile.mkdtemp()
    game_dir = os.path.join(t, "Pretend Game")
    os.makedirs(game_dir)
    shelves = os.path.join(t, "shelves")
    conf = os.path.join(t, "lanes.conf")
    # a name of its own per run: with a plain "game.exe", another window's test running at the same moment was
    # picked up as this one's game (Build PC 2026-11-22, three runs found where two were started)
    GAME_EXE = "game-%d.exe" % os.getpid()
    with open(conf, "w", encoding="utf-8") as f:
        f.write(f"machine_name = TESTPC\ngame_dir.pretend-game-vr = {game_dir}\ngame_exe.pretend-game-vr = {GAME_EXE}\n"
                f"collect_skip = skipped-game\ncollect_unknown = no\nclash_guard = on\n")   # never a real game running beside the test
    os.environ["LANES_CONFIG"] = conf
    os.environ["LANES_GD_DIR"] = shelves
    os.environ["LANES_STATE_DIR"] = os.path.join(t, "state")
    os.environ["LANES_COLLECTOR_DIR"] = os.path.join(t, "staging")
    os.environ["LANES_BEGONE"] = os.path.join(t, "begone-home")
    sys.path.insert(0, os.path.join(PLUGIN, "begone"))
    import collector as C
    C.MIN_RUN_S = 0                      # the pretend game runs seconds, not minutes
    C.DISCOVER_EVERY_S = 0
    C.SAMPLE_EVERY_S = 0
    C._nvsmi = None                      # no nvidia-smi calls: about a second each, which skews the timing below

    # the pretend game: a copy of python standing in the game folder, writing a log while it runs
    exe = os.path.join(game_dir, GAME_EXE)
    import shutil
    shutil.copy2(sys.executable, exe)
    for n in os.listdir(os.path.dirname(sys.executable)):        # python's dlls beside it, so the copy starts
        if n.lower().endswith((".dll", ".zip")) or n.lower().startswith("python3"):
            try:
                shutil.copy2(os.path.join(os.path.dirname(sys.executable), n), game_dir)
            except OSError:
                pass
    def until(want, limit=20.0, step=0.1):
        """look (one tick each time) until it is so; F-644: fixed waits of 0.3 to 0.6 s failed on a busy PC"""
        end = time.time() + limit
        while True:
            live = C.tick(time.time())
            if want() or time.time() > end:
                return live
            time.sleep(step)

    # it also drops a crash dump beside itself before it ends (the way REFramework writes reframework_crash.dmp)
    script = ("import time,sys,os\nopen(sys.argv[1],'a').write('the game started\\n')\n"
              "time.sleep(float(sys.argv[2]))\nopen(sys.argv[1],'a').write('the game ended\\n')\n"
              "open(os.path.join(os.path.dirname(sys.argv[1]),'pretend_crash.dmp'),'wb').write(b'MDMP' + b'0' * 64)\n")
    log = os.path.join(game_dir, "game.log")
    env = dict(os.environ, PYTHONHOME=os.path.dirname(sys.executable))   # the copy finds python's own library (-E keeps it from the user's PYTHONPATH)
    p = subprocess.Popen([exe, "-c", script, log, "8"], cwd=game_dir, creationflags=0x08000000, env=env,
                         stderr=subprocess.PIPE)
    try:
        end = time.time() + 20
        while not os.path.isfile(log) and p.poll() is None and time.time() < end:
            time.sleep(0.05)
        check(p.poll() is None, "the pretend game starts" + ("" if p.poll() is None else f": {p.stderr.read()[:200]}"))
        games = C.games(force=True)
        check("pretend-game-vr" in games and games["pretend-game-vr"]["where"] == game_dir,
              "the pretend game is on this PC's list, from game_dir in lanes.conf")
        live = until(lambda: C._runs)
        check(any("pretend-game-vr" in x for x in live), f"collecting starts when the game runs: {live}")
        run = next(iter(C._runs.values()), None)
        check(run is not None and run["exe"].lower() == GAME_EXE and run["project"] == "pretend-game-vr",
              "the run names the program and the project")
        # F-339: a game started by hand holds the one-game lock while it runs, tied to its own process
        sys.path.insert(0, os.path.join(PLUGIN, "tools"))
        import clash as CL
        held = [r for r in CL.local_locks() if r["job"] == "live" and r["project"] == "pretend-game-vr"]
        check(held and held[0].get("by") == "collector" and held[0].get("session") == "tool-%d" % p.pid,
              "a game started by hand holds 'a game session' while it runs (F-339): %s" % held)
        samples = os.path.join(run["folder"], "samples.tsv")

        def sampled():
            if not os.path.isfile(samples):
                return []
            with open(samples, encoding="utf-8") as fh:
                return [l for l in fh if not l.startswith("#")]
        until(lambda: len(sampled()) >= 2 or p.poll() is not None, step=0.5)
        rows = sampled()
        check(len(rows) >= 2, f"samples are written while it runs ({len(rows)} rows)")
        check(rows and rows[0].count("\t") == len(C.SAMPLE_COLS) - 1, "a sample row has every column")
        p.wait(timeout=20)
        live = until(lambda: not C._runs)
        check(not live and not C._runs, "the run ends when the game closes")
        check(not [r for r in CL.local_locks() if r["job"] == "live"], "and gives it back when the game closes (F-339)")
        # shelved for Gold Digger
        sys.path.insert(0, os.path.join(PLUGIN, "tools"))
        import gd
        rows = gd.index("pretend-game-vr")
        shelves_used = {r["shelf"] for r in rows}
        check("runs" in shelves_used, f"run.json is on the 'runs' shelf ({sorted(shelves_used)})")
        check("performance" in shelves_used, "samples and events are on the 'performance' shelf")
        check("logs" in shelves_used, "the log the game wrote during the run is on the 'logs' shelf")
        card = next((r for r in rows if r["shelf"] == "runs"), None)
        data = json.load(open(os.path.join(gd.game_dir("pretend-game-vr"), card["item"]), encoding="utf-8")) if card else {}
        check(data.get("ended") == "crashed" and data.get("samples", 0) >= 2 and data.get("pc") == "TESTPC",
              f"the run card says how it ended (a dump in the game folder = crashed) and who collected it: "
              f"{data.get('ended')}, {data.get('samples')} samples")
        check("game.log" in " ".join(data.get("logs", [])), "the run card lists the copied log")
        check(data.get("crashes") == ["pretend_crash.dmp"] and "crashes" in shelves_used,
              f"the dump is on the 'crashes' shelf and named on the card: {data.get('crashes')}")
        check(not os.path.isdir(run["folder"]), "the local staging copy is gone once shelved")
        ledger = C.read_ledger()
        check(ledger and ledger[-1]["shelved"] == "yes" and ledger[-1]["ended"] == "crashed", "the ledger has the run")
        # F-805 (0.146.1): a crash after the session said it was asking the game to quit is written as that, not 'crashed'
        _sd = os.path.join(os.path.dirname(game_dir), "state-f805")
        os.makedirs(os.path.join(_sd, "livecheck"), exist_ok=True)
        _old = os.environ.get("LANES_STATE_DIR")
        os.environ["LANES_STATE_DIR"] = _sd
        _t0 = time.time() - 100
        check(C.ended_word("crashed", "pretend-game-vr", _t0) == "crashed", "F-805: no quit was asked: a crash stays a crash")
        open(os.path.join(_sd, "livecheck", "quit-pretend-game-vr.txt"), "w").write("%.0f\n" % (_t0 - 500))
        check(C.ended_word("crashed", "pretend-game-vr", _t0) == "crashed", "F-805: a quit asked in an EARLIER run does not count")
        open(os.path.join(_sd, "livecheck", "quit-pretend-game-vr.txt"), "w").write("%.0f\n" % (_t0 + 50))
        check(C.ended_word("crashed", "pretend-game-vr", _t0) == C.QUIT_CRASH and C.ended_word("closed", "pretend-game-vr", _t0) == "closed"
              and C.ended_word("crashed", "pretend-game-vr@extra", _t0) == C.QUIT_CRASH,
              "F-805: a crash after the quit was asked is 'quit, crashed on the way out'; a clean close stays 'closed'")
        if _old is None:
            os.environ.pop("LANES_STATE_DIR", None)
        else:
            os.environ["LANES_STATE_DIR"] = _old
        # a run shorter than MIN_RUN_S is a bounce: noted, not shelved
        C.MIN_RUN_S = 3600
        p2 = subprocess.Popen([exe, "-c", "input()"], cwd=game_dir, creationflags=0x08000000,
                              env=env, stdin=subprocess.PIPE)        # it runs until it was seen, then a line ends it
        until(lambda: C._runs)
        p2.communicate(b"\n", timeout=20)
        until(lambda: not C._runs)
        before = len(rows)
        check(len(gd.index("pretend-game-vr")) == before and C.read_ledger()[-1]["ended"] == "brief",
              "a launcher bounce is noted in the ledger and not shelved")
        # 2026-11-05: two copies of the game starting in the same second get a folder each (GZDoom VR on the home PC
        # put a launcher and the game into one folder), and a program running before the helper watched it says so
        C.MIN_RUN_S = 0
        twins = [subprocess.Popen([exe, "-c", "input()"], cwd=game_dir, creationflags=0x08000000,
                                  env=env, stdin=subprocess.PIPE) for _ in range(2)]
        for _ in range(100):                     # both must be up before the first look: it is about one second's look
            if all(q.poll() is None and any(q.pid == x.pid for x in psutil.process_iter()) for q in twins):
                break
            time.sleep(0.05)
        until(lambda: len(C._runs) == 2)
        folders = [r["folder"] for r in C._runs.values()]
        check(len(folders) == 2 and len(set(folders)) == 2, f"two copies found in one second get two folders: {folders}")
        for r in C._runs.values():
            r["_start_ts"] -= 200            # as if the program had run 200 s before the helper began watching it
        for q in twins:
            q.communicate(b"\n", timeout=20)
        until(lambda: not C._runs)
        cards = [json.load(open(os.path.join(gd.game_dir("pretend-game-vr"), r["item"]), encoding="utf-8"))
                 for r in gd.index("pretend-game-vr") if r["shelf"] == "runs"]
        late = [c for c in cards if c.get("seconds", 0) >= 200]
        check(len(late) == 2 and all(c.get("watched_s", 999) < 60 and any("watched for" in n for n in c["notes"])
                                     for c in late),
              f"a card watched only part of its program's life says so: "
              f"{[(c.get('seconds'), c.get('watched_s'), c.get('notes')) for c in late]}")
        # 0.130.0: a game's own starter (Silent Hill 2's SHProto.exe) and the game it starts give ONE card
        starter = ("import subprocess,sys,time\nc=subprocess.Popen([sys.executable,'-c','import time; time.sleep(8)'],"
                   "creationflags=0x08000000)\nc.wait()\n")
        sp = subprocess.Popen([exe, "-c", starter], cwd=game_dir, creationflags=0x08000000, env=env)
        seen_kid = 0
        for _ in range(60):                       # a busy PC (the release's whole suite) needs more looks
            time.sleep(0.25)
            C.tick(time.time())
            seen_kid = max(seen_kid, sum(any("started through" in n for n in r.get("notes", []))
                                         for r in C._runs.values()))
            if seen_kid:
                break
        check(seen_kid == 1, "the starter's child is marked as started through it")
        sp.wait(timeout=30)
        for _ in range(30):
            time.sleep(0.3)
            C.tick(time.time())
            if not C._runs:
                break
        led = C.read_ledger("pretend-game-vr", n=10)
        check(sum(r.get("ended") == "starter" for r in led) == 1, "the starter's card is folded into the game's, "
                                                                  "one 'starter' line in the ledger")
        # F-615: a program closed and the game got its number between two looks: it is found under its own name
        class Old:                               # what psutil still remembers under that number
            def __init__(self, q):
                self.pid, self.info = q.pid, {"pid": q.pid, "name": "notepad.exe", "exe": "C:\\x\\notepad.exe", "create_time": 1.0}

            def is_running(self):
                return False
        p3 = subprocess.Popen([exe, "-c", "input()"], cwd=game_dir, creationflags=0x08000000, env=env, stdin=subprocess.PIPE)
        real_iter = psutil.process_iter
        psutil.process_iter = lambda attrs=None, ad_value=None: iter([Old(p3)])
        try:
            until(lambda: C._runs, limit=10)
            check([r["exe"].lower() for r in C._runs.values()] == [GAME_EXE],
                  "a game that got a closed program's number is collected (F-615)")
        finally:
            psutil.process_iter = real_iter
            p3.communicate(b"\n", timeout=20)
        until(lambda: not C._runs)
        # the skip list and the not-a-game list
        check("skipped-game" in C.skip_list(), "collect_skip is read from lanes.conf")
        check("vrserver.exe" in C.NOT_GAMES and "python.exe" in C.NOT_GAMES, "the VR runtime and python are never games")
    finally:
        try:
            p.kill()
        except Exception:
            pass
        shutil.rmtree(t, ignore_errors=True)
    print(f"collector: {'all passed' if not fails else str(fails) + ' failed'}")
    # 0.135.4 (F-091): a program with its VR loader built in shows only the runtime's library: that is VR too
    class _M:
        def __init__(self, path):
            self.path = path

    class _P:
        def memory_maps(self):
            return [_M("C:/Games/cemu/Cemu.exe"), _M("C:/sim/openxr_simulator.dll")]
    check(C.has_vr_dll(_P()), "a program showing only a headset runtime's library counts as a VR program")
    real = C.has_session_dll
    C.has_session_dll = lambda pid: True
    run = {"_vr_seen": False, "vr": False, "vr_dll": False, "pid": 1}
    check(C.vr_from_runtime(run, 1000.0) and run["vr"] and run["vr_dll"], "... and its run is labelled VR, not flat")
    C.has_session_dll = lambda pid: False
    run = {"_vr_seen": False, "vr": False, "vr_dll": False, "pid": 1}
    check(not C.vr_from_runtime(run, 1000.0) and not run["vr"], "no runtime library in it: still flat")
    C.has_session_dll = real
    # F-128 (2026-11-05): The Darkness runs its program from a build folder beside the game files, and every run card
    # since listed no logs: the collector looked only in the game's folder. It now also looks beside the program that ran.
    t2 = tempfile.mkdtemp()
    try:
        where, build = os.path.join(t2, "game-files"), os.path.join(t2, "build-test-b082")
        os.makedirs(where)
        os.makedirs(os.path.join(build, "logs"))
        open(os.path.join(build, "logs", "recomp_001.log"), "w").write("started\n")
        real_games = C.games
        C.games = lambda *a, **k: {"pretend-game-vr": {"where": where}}
        run = {"project": "pretend-game-vr", "game": "pretend-game-vr", "exe_path": os.path.join(build, "recomp.exe"),
               "_start_ts": time.time() - 30, "folder": os.path.join(t2, "card"), "notes": [], "logs": [],
               "logs_skipped": []}
        try:
            C.copy_logs(run, time.time())
        finally:
            C.games = real_games
        check(any("recomp_001.log" in x for x in run["logs"]),
              f"a log beside the program that ran (a build folder outside the game's folder) is kept: {run['logs']}")
    finally:
        shutil.rmtree(t2, ignore_errors=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
