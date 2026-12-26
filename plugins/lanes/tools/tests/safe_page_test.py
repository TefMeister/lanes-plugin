"""safe_page_test.py - the "What Lanes downloads" page says only what the list says (2026-12-26).

A check that was not done reads "not yet", a flagged file gets its own warning part, a download with no plain words
stops the page, and a page older than the list is caught. Exit 0 = pass."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import safe_list as L  # noqa: E402
import safe_page as P  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += not ok


def entry(i, kind, source, **more):
    return dict({"id": "DL-%03d" % i, "kind": kind, "source": source, "listed": "2026-12-25", "tried": "in use on the Build PC"}, **more)


plain = {"entries": [
    entry(1, "winget", "Git.Git", version="2.56.1"),
    entry(2, "release", "elliotttate/uevr-mcp", version="v1.0.0", sandbox={"date": "2026-12-27", "words": "left 3 files, reached for nothing", "files": ["c" * 64]},
          files={"t.zip": "c" * 64}, scanners={"date": "2026-12-27", "of": 70, "files": {"c" * 64: []}}),
    entry(3, "hf", "hexgrad/Kokoro-82M", commit="a" * 40),
    entry(4, "release", "TefMeister/vr-bench", version="v0.1.3"),
]}
page = P.build(plain)
row = {r.split(" | ")[0].strip("| "): r for r in page.splitlines() if r.startswith("| DL-")}
check(len(row) == 4, "every download on the list has its row")
check("| NOT YET (a release waits for it) | not asked: no single file" in row["DL-001"] and "not asked yet" in row["DL-004"] + P.scanner_words(dict(plain["entries"][3], files={"a": "d" * 64})),
      "a check that was not done reads 'not yet' or 'not asked', never blank")
check("2026-12-27: left 3 files" in row["DL-002"] and "none of 70" in row["DL-002"], "a Sandbox run and the scanners' answer are shown with their day")
check("cannot run" in row["DL-003"], "model files that are only numbers are not sent to the Sandbox, and the row says why")
check("Named by some virus scanners" not in page, "no warning part when nothing is flagged")
check(page.index("DL-001") < page.index("The AI makers") < page.index("DL-003") < page.index("Our own apps") < page.index("DL-004"),
      "tools, AI makers and our own apps stand apart")
check("never asks you to switch your virus scanner off" in page and "What none of this can promise" in page, "the limits and the no-exceptions rule are on the page")

plain["entries"][1]["scanners"] = {"date": "2026-12-27", "of": 70, "files": {"c" * 64: ["Bkav: W32.Guess", "Elastic: malicious"]}}
plain["entries"][1]["flag_note"] = "It puts its own file into the running game; that is its job."
page = P.build(plain)
check("## Named by some virus scanners" in page and "**2 of 70 name it** (Bkav, Elastic)" in page and "Bkav: W32.Guess" in page
      and "that is its job" in page and "never install by themselves" in page and "Our own apps. These install as usual" not in page,
      "somebody else's flagged file gets the warning part, the scanners' own words, and waits for a yes")
plain["entries"][3].update(tried="our own app, built and used here", files={"v.zip": "e" * 64},
                           scanners={"date": "2026-12-27", "of": 70, "files": {"e" * 64: ["Malwarebytes: MachineLearning/Anomalous"]}})
page = P.build(plain)
check("Our own apps. These install as usual" in page and "Malwarebytes: MachineLearning/Anomalous" in page,
      "our own flagged app is named just as plainly, and said to install as usual")

plain["entries"].append(entry(5, "git", "somebody/brand-new-tool", commit="b" * 40))
check(P.nameless(plain) == ["DL-005"], "a download nobody wrote plain words for is named, so it cannot reach the page nameless")

check(P.nameless() == [], "every download on the real list has its plain words")
real = P.build()
check(real.count("\n| DL-") == len(L.load()["entries"]), "the real page has a row for every entry of the real list")
try:
    with open(P.PAGE, encoding="utf-8") as f:
        check(f.read() == real, "the page in the plugin is the one the list makes today")
except OSError:
    check(False, "the page in the plugin is the one the list makes today")

print("safe_page_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
