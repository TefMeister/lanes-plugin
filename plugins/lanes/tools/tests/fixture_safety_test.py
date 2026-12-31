"""fixture_safety_test.py - no test may go on in the REAL copy when its own temp folder is gone (F-769, 0.145.2).

2026-12-29: a run was cut off by a time limit, its clean-up took the temp folder away while the rest ran on, and
`( cd "$T/seed" && git pull; echo more > more.txt && git add . && git commit ... )` went on in the folder it was started
from: one commit in the real Lanes copy. So in every test script here a `cd` that git work follows must stop the rest when it
fails: `&&` all the way, or `cd ... || exit`. Reads the scripts only. Exit 0 = pass."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WRITES = re.compile(r"\bgit (?:init|add|commit|config|push|pull|checkout|reset|clean|merge|rebase|branch|tag|update-ref)\b")
CD = re.compile(r"(?:^|[\s(;&|{])cd\s+(\"[^\"]*\"|'[^']*'|[^\s;&|)]+)")
fails = 0


def check(ok, what):
    global fails
    print(("ok    " if ok else "FAIL  ") + what)
    fails += not ok


def loose(line):
    """True when git writes on this line after a cd whose failure does not stop it"""
    line = re.sub(r"^\s*#.*|\$\([^()]*\)|\{[^{}]*\}", " ", line)       # comments and closed groups say nothing here
    for m in CD.finditer(line):
        rest = line[m.end():].split(")", 1)[0]
        if re.match(r"\s*\|\|\s*(?:exit|return|\{)", rest):
            continue
        cut = re.search(r";", rest)
        if cut and WRITES.search(rest[cut.end():]):
            return True
    return False


def loose_block(lines, i):
    """True when line i is a cd standing alone with no guard, and git writes before the next cd or the end of the bracket"""
    if not re.match(r"^\s*cd\s+[^&|;]+$", lines[i]) or re.match(r"^\s*cd\s+\"?\$HERE", lines[i]):
        return False
    for before in reversed(lines[max(0, i - 40):i]):            # a bracket that starts with `set -e` stops by itself
        if re.match(r"^\s*set -e", before):
            return False
        if re.match(r"^\s*[()]", before):
            break
    for later in lines[i + 1:i + 40]:
        if re.match(r"^\s*(?:cd\s|\))", later):
            return False
        if WRITES.search(re.sub(r"^\s*#.*", "", later)) and "git -C" not in later:
            return True
    return False


check(loose('( cd "$T/a" && git pull -q; echo more > x && git add . && git commit -q )'), "the line that did it is seen")
check(loose('mkdir -p "$T/a"; cd "$T/a"; git init -q'), "a cd with a plain ; is seen")
check(not loose('( cd "$T/a" && git pull -q && echo more > x && git add . )'), "&& all the way is fine")
check(not loose('cd "$T/a" || exit 2; git init -q'), "a guarded cd is fine")
bad = []
for name in sorted(os.listdir(HERE)):
    if name.endswith(".sh"):
        with open(os.path.join(HERE, name), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        bad += ["%s:%d" % (name, i + 1) for i, l in enumerate(lines) if loose(l) or loose_block(lines, i)]
check(not bad, "no test script can do git work in the folder it was started from (%s)" % (", ".join(bad) or "none"))
sys.exit(1 if fails else 0)
