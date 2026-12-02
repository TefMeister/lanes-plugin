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
check("the end names the crash and its code", "DONE: crashed 0xC0000005 after 99 s, 0 log(s) kept" in crash)
check("no ENGAGED while the log is not written", not any(l.startswith("ENGAGED") for l in crash))
rider = run([(3, {"rider_ok": False}), (6, {"rider_ok": False}), (9, {"rider_ok": True})])
check("a rider that is not running is said at once, once, and its return too",
      [l.split(":")[0] for l in rider] == ["RIDER FAIL", "RIDER ok", "ENGAGED ok"])
hung = run([(3, {"hung": True}), (8, {"hung": True}), (14, {"hung": True}), (20, {"hung": False})])
check("a window not answering for 10 s is a hang, said once; its recovery too",
      [l for l in hung if l.startswith("HUNG")] == ["HUNG FAIL: the game's window has not answered for 10 s",
                                                    "HUNG ok: the game's window answers again"])
short = run([(3, {"hung": True}), (6, {"hung": False})])
check("a 3-second stall (loading) is not a hang", not any(l.startswith("HUNG") for l in short))
nolog = run([(3, {"log_ok": None})])
check("no log places known: no LOG line, ENGAGED without the log",
      nolog == ["ENGAGED ok: rider, Collector all working"])
print("livecheck_test.py: " + ("all passed" if not failed else "%d FAILED" % failed))
sys.exit(1 if failed else 0)
