"""livecheck_test.py - tools/livecheck.py (0.127.0, issue #23): the decision step fed made-up observations. A healthy
run prints one ENGAGED line and a DONE line; each fault prints its FAIL line once; a recovery says so once."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import livecheck as L  # noqa: E402

failed = 0


def check(what, ok):
    global failed
    print(("ok    " if ok else "FAIL  ") + what)
    failed += not ok


def run(steps):
    st, lines = L.new_state(), []
    for t, obs in steps:
        base = {"started": 0, "alive": True, "rider_ok": True, "collector_ok": True, "log_ok": True, "dialogs": [],
                "hung": False, "ended": None}
        base.update(obs)
        lines += L.step(st, base, t)
    return lines


healthy = run([(3, {}), (6, {}), (9, {}), (99, {"alive": False, "ended": {"ended": "closed", "seconds": 99,
                                                                         "logs": ["a.log"], "shelved": True}})])
check("a healthy run says ENGAGED once, then DONE, and nothing else",
      healthy == ["ENGAGED ok: rider, Collector and the game's log all working",
                  "DONE: closed after 99 s, 1 log(s) kept, shelved"])
crash = run([(3, {"log_ok": False, "collector_ok": False}), (20, {"log_ok": False, "collector_ok": True}),
             (31, {"log_ok": False, "dialogs": [(22708, "Error", ".NET assemblies not found")]}),
             (40, {"log_ok": False, "dialogs": [(22708, "Error", ".NET assemblies not found")]}),
             (99, {"alive": False, "log_ok": False, "ended": {"ended": "crashed", "exit_code": "0xC0000005",
                                                            "seconds": 99, "logs": []}})])
check("the Interstate '76 crash: the box named once with its text",
      sum("DIALOG FAIL pid 22708" in l and ".NET assemblies not found" in l for l in crash) == 1)
check("the log not written is said once, only after the grace time",
      sum(l.startswith("LOG FAIL") for l in crash) == 1)
check("a Collector late by a few seconds is not a fault", not any(l.startswith("COLLECTOR FAIL") for l in crash))
check("F-811: a crash in play is a CRASH FAIL line with its code, never a DONE line",
      "CRASH FAIL: THE GAME CRASHED, it did not quit: 0xC0000005 after 99 s, 0 log(s) kept" in crash
      and not any(l.startswith("DONE") for l in crash))
check("no ENGAGED while the log is not written", not any(l.startswith("ENGAGED") for l in crash))
rider = run([(3, {"rider_ok": False}), (6, {"rider_ok": False}), (9, {"rider_ok": True})])
check("0.134.0: a rider missing in the first seconds (its stamp lags while a game starts) is no FAIL",
      not any(l.startswith("RIDER FAIL") for l in rider))
slow = run([(t, {"rider_ok": t >= 60, "collector_ok": t >= 60}) for t in range(3, 100, 3)])
check("F-515: a rider and Collector that show after a minute (a heavy start) are no FAIL", slow == [
    "ENGAGED ok: rider, Collector and the game's log all working"])
late = run([(t, {"collector_ok": False}) for t in range(3, 100, 3)])
check("... and a Collector that never shows still is, once", sum(l.startswith("COLLECTOR FAIL") for l in late) == 1)
rider = run([(76, {"rider_ok": False}), (79, {"rider_ok": False}), (82, {"rider_ok": False}), (85, {"rider_ok": True})])
check("a rider still missing after its time is said once (three looks in a row), and its return too",
      [l.split(":")[0] for l in rider] == ["RIDER FAIL", "RIDER ok", "ENGAGED ok"])
blip = run([(31, {"rider_ok": False}), (34, {"rider_ok": True}), (37, {"collector_ok": False}), (40, {})])
check("0.134.0: one missed look is never a FAIL", not any("FAIL" in l for l in blip))
hung = run([(3, {"hung": True}), (8, {"hung": True}), (14, {"hung": True}), (20, {"hung": False})])
check("a window not answering for 10 s is a hang, said once; its recovery too",
      [l for l in hung if l.startswith("HUNG")] == [
          "HUNG FAIL: the game's window has not answered for 10 s and the game is doing nothing",
          "HUNG ok: the game's window answers again"])
vr = run([(3, {"hung": True, "busy": True}), (8, {"hung": True, "busy": True}), (14, {"hung": True, "busy": True}),
          (30, {"hung": True, "busy": True})])
check("0.134.0: a quiet window while the game works (UEVR's flat window) is one note, never a FAIL",
      [l.split(":")[0] for l in vr if l.startswith("HUNG")] == ["HUNG note"])
stop = run([(3, {"hung": True, "busy": True}), (6, {"hung": True}), (12, {"hung": True}), (17, {"hung": True})])
check("... and a game that then stops working is a hang after 10 s",
      [l.split(":")[0] for l in stop if l.startswith("HUNG")] == ["HUNG note", "HUNG FAIL"])
quit_ = run([(3, {"has_window": True}), (40, {"has_window": False}),
             (43, {"has_window": False, "dialogs": [(500, "Windows crash reporter", "the game crashed")]}),
             (60, {"alive": False, "ended": {"ended": "crashed", "exit_code": "0xC0000005", "seconds": 60, "logs": []}})])
check("0.134.0: a crash box after the window closed (a quit) is a note, not a FAIL",
      any(l.startswith("DIALOG note pid 500") for l in quit_) and not any(l.startswith("DIALOG FAIL") for l in quit_))
check("... and the end says it closed first, then crashed on the way out",
      any(l.startswith("DONE: closed, then crashed on the way out") for l in quit_))
play = run([(3, {"has_window": True}), (20, {"has_window": True, "dialogs": [(9, "Windows crash reporter", "x")]})])
check("a crash box while the window is still there stays a FAIL", any(l.startswith("DIALOG FAIL pid 9") for l in play))
on_off = run([(t, {"hung": t % 2 == 0, "busy": True}) for t in range(3, 60)])
check("F-669: a window that goes quiet and answers in turn while the game works: one line in the whole run",
      [l.split(":")[0] for l in on_off if l.startswith("HUNG")] == ["HUNG note"])
short = run([(3, {"hung": True}), (6, {"hung": False})])
check("a 3-second stall (loading) is not a hang", not any(l.startswith("HUNG") for l in short))
nolog = run([(3, {"log_ok": None})])
check("no log places known: no LOG line, ENGAGED without the log",
      nolog == ["ENGAGED ok: rider, Collector all working"])

# 0.130.0: a card that left the waiting list was filed, and a launcher's child is found by project and time
import types  # noqa: E402
fake = types.ModuleType("collector")
fake.pending = lambda: [("C:/x/sh2/2026-12-03_16-51-42", {"pid": 999, "project": "sh2", "projects": ["sh2"],
                                                          "start": "2026-12-03_16-51-42", "end": ""})]
fake.read_ledger = lambda n=200, game=None: [{"stamp": "2026-12-03_16-51-42", "ended": "crashed", "seconds": "561",
                                              "shelved": "yes"}]
sys.modules["collector"] = fake
import time as _t  # noqa: E402
since = _t.mktime(_t.strptime("2026-12-03_16-51-40", "%Y-%m-%d_%H-%M-%S"))
c = L.collector_card([123], "sh2", since)
check("a launcher's game is found by project and start time when its pid was never seen",
      c is not None and c["_folder"] == "2026-12-03_16-51-42")
check("an older card of the project is not taken", L.collector_card([123], "sh2", since + 3600) is None)
f = L.filed_card("2026-12-03_16-51-42")
check("a filed card is read back from the ledger", f and f["ended"] == "crashed" and f["shelved"] and f["filed"])
done = run([(3, {}), (40, {"alive": False, "ended": dict(f, logs=[])})])
check("a filed run ends with DONE, never 'no Collector card'",
      any(l.startswith("CRASH FAIL: THE GAME CRASHED, it did not quit: after 561 s") for l in done) and not any("no Collector" in l for l in done))
# 0.131.0: the filed run's real log count (the Workshop, 2026-12-05: "0 log(s) kept" while two mod logs were shelved)
fake.read_ledger = lambda n=200, game=None: [{"stamp": "2026-12-03_16-51-42", "ended": "closed", "seconds": "91",
                                              "shelved": "yes", "logs": "2"}]
done = run([(3, {}), (40, {"alive": False, "ended": L.filed_card("2026-12-03_16-51-42")})])
check("a filed run with two kept logs says 2", any(l == "DONE: closed after 91 s, 2 log(s) kept, shelved" for l in done))
fake.read_ledger = lambda n=200, game=None: [{"stamp": "2026-12-03_16-51-42", "ended": "closed", "seconds": "91",
                                              "shelved": "yes"}]
done = run([(3, {}), (40, {"alive": False, "ended": L.filed_card("2026-12-03_16-51-42")})])
check("a ledger row from before the count says no number, never a made-up 0",
      any(l == "DONE: closed after 91 s, shelved" for l in done))
# 0.133.0: the player's health (Silent Hill 2, 2026-12-10: killed during a measurement, and nothing said so)
hurt = run([(3, {"player": {"health": 100, "before": 0, "died": False}}),
            (6, {"player": {"health": 100, "before": 0, "died": False}}),
            (9, {"player": {"health": 82, "before": 100, "died": False}}),
            (12, {}),
            (15, {"player": {"health": 64, "before": 82, "died": False}}),
            (18, {"player": {"health": 0, "before": 10, "died": True}}),
            (21, {"player": {"health": 0, "before": 10, "died": True}}),
            (24, {"player": {"health": 100, "before": 0, "died": False}})])
check("the first health seen is not a fault", not any("PLAYER" in l for l in hurt[:1]))
check("every drop is said once, with what it was",
      [l for l in hurt if "being hurt" in l] == ["PLAYER FAIL: the player is being hurt: health 82 (was 100)",
                                                 "PLAYER FAIL: the player is being hurt: health 64 (was 82)"])
check("the death is said once, in capitals", sum("THE PLAYER DIED (health 0)" in l for l in hurt) == 1)
check("a new life after it is said", hurt[-1] == "PLAYER ok: health 100")
check("a game with no player.json says nothing about the player", not any("PLAYER" in l for l in healthy))
first_hit = run([(3, {}), (30, {"player": {"health": 82, "before": 100, "died": False}})])
check("a hit that is the first line the watcher sees is still said (compared with the line's own 'was')",
      "PLAYER FAIL: the player is being hurt: health 82 (was 100)" in first_hit)
first_load = run([(3, {"player": {"health": 100, "before": 0, "died": False}})])
check("a run's opening line (health 100, was 0) is no fault and no news", not any("PLAYER" in l for l in first_load))
# F-360 (2026-12-11): The Darkness started from a numbered test copy (build-test-b084) got "LOG FAIL: not written since
# launch" because only the installed copy's log folder was watched; the running program's own folder is watched too
import tempfile  # noqa: E402
_d = tempfile.mkdtemp()
_inst, _test = os.path.join(_d, "build-home-xr"), os.path.join(_d, "build-test-b084")
for _f in (_inst, _test):
    os.makedirs(os.path.join(_f, "logs"))
_src = [os.path.join(_inst, "logs", "recomp_*.log").replace("\\", "/")]
_start = _t.time()
open(os.path.join(_test, "logs", "recomp_001.log"), "w").write("running\n")
_places = L.with_running_copy(_src, os.path.join(_test, "recomp.exe"))
check("a numbered test copy's own log counts as the game's log (F-360)", L.log_written(_places, _start))
check("the installed copy's log place is still watched", _src[0] in _places)
check("no running program: the places stay as they were", L.with_running_copy(_src, "") == _src)

# 0.135.14 (F-361): the game's own "in play" line wakes the session; not in play in time = STUCK
_r = run([(10, {"ready": False, "ready_within_s": 300}), (40, {"ready": True, "ready_line": "alive: frame 9, pawn yes",
                                                                "ready_within_s": 300}), (50, {"ready": True})])
check("F-361: READY is said once, the moment the game's in-play line comes",
      sum(l.startswith("READY ok: the game is in play") for l in _r) == 1)
_r = run([(10, {"ready": False, "ready_within_s": 300}), (310, {"ready": False, "ready_within_s": 300}),
          (320, {"ready": False, "ready_within_s": 300})])
check("F-361: not in play 300 s after the launch is one STUCK FAIL", sum(l.startswith("STUCK FAIL") for l in _r) == 1)
check("F-361: a game with no ready line is never STUCK", not any("STUCK" in l for l in run([(400, {})])))
# 0.135.14 (F-368): a quit so fast no look saw the window close; a fail-fast code, no dump, no box, no hang
_r = run([(3, {"has_window": True}), (282, {"alive": False, "ended": {"ended": "crashed", "exit_code": "0xC0000409",
                                                                     "seconds": 282, "crashes": [], "logs": ["l"]}})])
check("F-368: a crash code with no dump, no box and no hang is not called a plain crash",
      any(l.startswith("DONE: ended with a crash code but left no crash dump") for l in _r))
_r = run([(3, {}), (99, {"alive": False, "ended": {"ended": "crashed", "exit_code": "0xC0000005", "seconds": 99,
                                                   "crashes": ["game.dmp"], "logs": []}})])
check("F-368: a crash that left a dump is still a crash", any(l.startswith("CRASH FAIL: THE GAME CRASHED") for l in _r))
_q = run([(3, {"has_window": True}), (60, {"alive": False, "quit_asked": True, "has_window": None,
                                            "ended": {"ended": "crashed", "exit_code": "0xC0000005", "seconds": 60,
                                                      "crashes": ["reframework_crash.dmp"], "logs": []}})])
check("F-439: a crash on the way out after the session asked the game to quit is a quit, even with a dump",
      any(l.startswith("DONE: closed by its own quit, then crashed on the way out") for l in _q))
_qc = run([(3, {}), (60, {"alive": False, "ended": {"ended": "quit, crashed on the way out", "exit_code": "0xC0000005",
                                                     "seconds": 60, "filed": True}})])
check("F-805: the Collector's own word for a quit that crashed on the way out is a DONE, not a crash",
      any(l.startswith("DONE: closed by its own quit, then crashed on the way out") for l in _qc))
import tempfile as _tf
import time
import io as _io
import contextlib as _cl
import player_signs as _PS
_real_find = _PS.find
for _cfg, _want in ((None, "it has no player.json in its routes folder"),
                    ({"project": "some-game", "_file": os.path.join(os.path.expanduser("~"), "routes", "some-game", "player.json")},
                     "its player.json (~/routes/some-game/player.json) has no \"ready\" line")):
    _PS.find = lambda project=None, _c=_cfg, **_k: _c
    _buf = _io.StringIO()
    with _cl.redirect_stdout(_buf):
        _rc = L.wait_ready("some-game")
    _said = _buf.getvalue()
    check("F-818: with no ready sign it says CANNOT TELL, that it did NOT wait, and how to wait instead (%s)" % _want[:34],
          _rc == 2 and "WAIT-READY CANNOT TELL" in _said and _want in _said and "did NOT wait" in _said
          and "state_o_matic.py" in _said and "nothing to wait for" not in _said)
_PS.find = _real_find
os.environ["LANES_STATE_DIR"] = _tf.mkdtemp(prefix="lc-quit-")
_t0 = time.time() - 5
L.quitting("some-game")
check("F-439: quitting is seen for a run started before it", L.quit_asked("some-game", _t0))
check("F-439: ... and not for a run started after it", not L.quit_asked("some-game", time.time() + 60))
print("livecheck_test.py: " + ("all passed" if not failed else "%d FAILED" % failed))
sys.exit(1 if failed else 0)
