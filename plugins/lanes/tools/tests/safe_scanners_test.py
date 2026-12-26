"""safe_scanners_test.py - what the many scanners said when we looked decides what happens later (2026-12-26).

Somebody else's tool that a scanner names waits for the person's yes; our own installs; on a user's PC the alarm is
"scanners name it that did not when we tried it", not a guess we already saw. No network. Exit 0 = pass."""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
W = tempfile.mkdtemp(prefix="lanes-scanners-test-")
os.environ.update(LANES_STATE_DIR=os.path.join(W, "state"), LANES_CONFIG=os.path.join(W, "lanes.conf"),
                  LANES_KNOWN_GOOD=os.path.join(W, "list.json"), LANES_SAFE_FAKE=os.path.join(W, "fake.json"),
                  LANES_HOLDING=os.path.join(W, "holding"))
sys.path.insert(0, os.path.dirname(HERE))
import safe_checks as C  # noqa: E402
import safe_get as G  # noqa: E402
import safe_list as L  # noqa: E402
import safe_scanners as S  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += not ok


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def answer(*bad, clean=60):
    res = {n: {"category": "malicious", "result": "Guess." + n} for n in bad}
    res.update({"Good%d" % i: {"category": "undetected", "result": None} for i in range(clean)})
    return {"data": {"attributes": {"last_analysis_stats": {"malicious": len(bad), "undetected": clean}, "last_analysis_results": res}}}


# ---- on a user's PC: what is new since we looked ----
check(C.read_virustotal(answer())[0] == C.CLEAN, "nobody names it: fine")
check(C.read_virustotal(answer("A", "B", "C"))[0] == C.BAD, "three scanners name a file we saw clean: refused")
state, words = C.read_virustotal(answer("A", "B", "C"), known=("a", "B", "C"))
check(state == C.CLEAN and "as when we tried it" in words, "the same three that named it when we tried it: not an alarm, and said so")
state, words = C.read_virustotal(answer("A", "B", "C", "D", "E", "F"), known=("A", "B", "C"))
check(state == C.BAD and "3 of them new" in words, "three NEW scanners on top of the known ones: refused, and it says they are new")
check(C.read_virustotal(answer("A", "B", "C", "D"), known=("A", "B", "C"))[0] == C.CLEAN, "one new scanner alone is not an alarm")
check(C.read_virustotal({"data": {"attributes": {}}})[0] == C.UNKNOWN, "no opinion stays 'unknown', never 'fine'")

# ---- the list remembers who named what ----
DATA = b"a ready-made tool"
SHA = hashlib.sha256(DATA).hexdigest()
theirs = {"id": "DL-001", "kind": "release", "source": "maker/tool", "version": "v1", "files": {"tool.zip": SHA},
          "listed": "2026-12-26", "tried": "in use on the Build PC",
          "scanners": {"date": "2026-12-26", "of": 74, "files": {SHA: ["Elastic: malicious (moderate confidence)"]}}}
mine = dict(theirs, id="DL-002", source="us/app", tried="our own app, built and used here")
clean = dict(theirs, id="DL-003", source="maker/clean", scanners={"date": "2026-12-26", "of": 74, "files": {SHA: []}})
check(L.flagged_by(theirs) == ["Elastic"] and L.flagged_by(theirs, SHA) == ["Elastic"] and L.flagged_by(clean) == []
      and L.flagged_by({"id": "x"}) == [], "who named a download is read from the list; nobody asked = nobody named")
check(L.ours(mine) and not L.ours(theirs), "our own things are told from other people's")

# ---- the door ----
put(os.path.join(W, "lanes.conf"), "safe_downloads = on\n")
put(os.path.join(W, "fake.json"), {"scan": "clean", "signatures": {}})
put(os.path.join(W, "list.json"), {"next_id": 4, "entries": [theirs, mine, clean]})
src = os.path.join(W, "served", "tool.zip")
os.makedirs(os.path.dirname(src))
with open(src, "wb") as f:
    f.write(DATA)
into = os.path.join(W, "into")
os.makedirs(into)


def door(entry):
    try:
        return "", G._file(src, "tool.zip", SHA, entry, into, entry["source"])
    except G.Refused as e:
        return e.color, str(e)


color, said = door(theirs)
check(color == G.YELLOW and "Elastic" in said and "allow flagged:DL-001" in said and not os.path.exists(os.path.join(into, "tool.zip")),
      "somebody else's tool a scanner names does not install by itself: it waits for the person's yes, and says who names it")
G.allow("flagged:DL-001", "yes, install it")
color, got = door(theirs)
check(color == "" and os.path.exists(got), "with the person's yes for exactly that one it goes in")
os.remove(got)
color, got = door(mine)
check(color == "" and os.path.exists(got), "our own app that scanners name installs as usual")
os.remove(got)
color, got = door(clean)
check(color == "" and os.path.exists(got), "a tool nobody names installs as usual")

# ---- the maker's side ----
rows = S.fingerprints({"entries": [theirs, {"id": "DL-009", "kind": "git", "source": "a/b", "commit": "c" * 40},
                                   {"id": "DL-010", "kind": "url", "source": "https://x/y.zip", "sha256": "d" * 64}]})
check([r[0] for r in rows] == ["DL-001", "DL-010"], "only what is one file with a fingerprint is asked about; source code is not")
row = S.read_answer(answer("Bkav"))
check(row == {"state": "seen", "of": 61, "names": ["Bkav: Guess.Bkav"]}, "an answer is kept with the scanners' own words")
check(S.read_answer({"data": {"attributes": {"last_analysis_stats": {}}}})["state"] == "waiting",
      "a file whose scanners have not finished is 'waiting', never 'nobody names it'")

shutil.rmtree(W, ignore_errors=True)
print("safe_scanners_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
