"""ch_corrections_test.py - Code health's corrections check (F-110, F-362; 2026-12-11, from the Workshop's run).
F-110: a warning on the scanner's error output after its results made the old reader see nothing ("did not answer");
the answer is now read from its normal output only, and a failure says which of three it was. F-362: it looked only
in the board's own folder; now in every clone root (the lane roots beside it too). Temp folders only. Exit 0 = pass."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
fails = 0


def check(ok, what):
    global fails
    print(("  ok    " if ok else "FAIL: ") + what)
    fails += not ok


def main():
    t = tempfile.mkdtemp()
    live = os.path.join(t, "gb")
    for root, names in ((live, ["claude-memory", "game-a"]), (live + "-pd", ["game-b"]), (live + "-gr", ["game-c"])):
        for n in names:
            os.makedirs(os.path.join(root, n, ".git"))
    conf = os.path.join(t, "lanes.conf")
    with open(conf, "w", encoding="utf-8") as f:
        f.write(f"board = {os.path.join(live, 'claude-memory')}\n")
    os.environ["LANES_CONFIG"] = conf
    import ch
    if not hasattr(ch, "read_scanner"):
        check(False, "ch.read_scanner exists (the scanner's answer read from its own output)")
        print(f"ch_corrections_test: {fails} FAILED")
        return 1
    j, why = ch.read_scanner(0, '{"live": []}\n', "DeprecationWarning: something {odd}\n", False)
    check(j == {"live": []} and why is None, "F-110: a warning on the error output after the results still reads")
    j, why = ch.read_scanner(0, 'scanning 26 clones\n{"live": [{"repo": "a"}]}', "", False)
    check(j and j["live"][0]["repo"] == "a", "a line before the results is passed over")
    j, why = ch.read_scanner(None, "", "", True)
    check(j is None and "longer than" in why, f"F-110: a run over the time limit says so ({why})")
    j, why = ch.read_scanner(1, "", "Traceback ...\nKeyError: 'x'\n", False)
    check(j is None and "exit 1" in why and "KeyError" in why, f"F-110: a crash says so, with its last line ({why})")
    j, why = ch.read_scanner(0, "nothing useful\n", "", False)
    check(j is None and "no result it could read" in why, f"F-110: unreadable output says so ({why})")
    clones = {os.path.basename(c) for c in ch.correction_clones()}
    check({"claude-memory", "game-a", "game-b", "game-c"} <= clones,
          f"F-362: the clones of the lane roots beside the board are looked at too ({sorted(clones)})")
    print("ch_corrections_test: %s" % ("all passed" if not fails else f"{fails} FAILED"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
