#!/usr/bin/env python3
"""featureid.py - feature IDs on board rows: give them out, close a feature on the person's word, the weekly tick list
(0.128.0, 2026-12-03).

Asked for by Tefa, 2026-11-18: "is there a way to attach some sort of a number or identity to a row on the board so that
there is no doubt that if something in the newer build gets done, then however many builds ago an early version of this
feature gets removed too?"; widened 2026-11-29: "the feature id-s as a feature for all modding work". Plan
`plans/2026-12-01-feature-ids-plan.md` on the board, Tefa's yes 2026-12-03.

A feature ID is `[ID <PREFIX>-<NNN>]` on a board row, right after its gate tag:
    [VR USER] `[ID DRK-022]` WEAR PORT b068 ...
Every row that tests the same feature carries the same ID, whatever the build; a row testing two features carries
both. Numbers are never reused. The list of IDs and what each is lives in the board's feature-ids.md, one heading per
game: `## The Darkness (DRK) <!-- the-darkness-vr -->`.

    python featureid.py prefix <project> <PREFIX> ["<title>"]   give a game its prefix (once)
    python featureid.py new <project> "<what the feature is>"      the next free ID, written to feature-ids.md
                        [--row "<what is to do>" [--gate "VR USER"]]   ... and its board row with it (a [PD] row unless
                                                                       --gate says another); without --row it says that
                                                                       the row is still to be written (F-819)
    python featureid.py tag <project>                              open rows with no ID, each with a suggested ID
    python featureid.py tag <project> 3=DRK-015 5=new ...          write those IDs onto rows 3 and 5
    python featureid.py show <project> [<ID>]                      the open rows with IDs (or one ID's rows)
    python featureid.py close <project> <ID> --quote "<words>"     the feature is done: its newest test row closes,
                                                                   every OLDER test row with that ID is crossed off
            [--row N]   close only open row N (from `show`) and the rows older than it with its IDs
    python featureid.py weekly                                     write the headset tick list (all games)
    python featureid.py ticks <list.txt> [--quote "<words>"]       close every row ticked with an x in that list
    python featureid.py weekly done                                the list was gone over: the reminder stops
    python featureid.py setup                                      add the weekly list to the regular jobs
    python featureid.py tidy [<project> ... | --recent]            the board tidy a save runs (0.134.0): rows that
                                                                   look answered, too many tests on one game, rows
                                                                   with no ID; rebuilds the live headset list.
                                                                   Exit 1 when a named project needs tidying
    python featureid.py hold <project> "<why>"                     a game on hold: its tests leave the list (they
            [--row N]   only open row N (or 3,5 or 34-60)          stay on the board, nothing is closed)
    python featureid.py unhold <project> [--row N]                 back on the list
    python featureid.py remove <project> <ID> --quote "<words>"    the feature leaves the project (0.139.0): its rows come
                                                                   off the board, its line off the test list before
                                                                   shipping, a dated note stays (shiptest.py)

Common options: --no-push (commit only), --no-commit (write the files only), --board <path>.

THE RULES IT KEEPS (Tefa, 2026-11-18, PREFERENCES "HEADSET ROWS COME OFF THE BOARD ONLY ON TEFA'S WORD"):
  - Nothing closes without the person's words (`--quote`, kept with the closed row). Silence closes nothing.
  - Only test rows close ([VR USER], [VR CLAUDE], [USER], [FLAT]). A [PD] row with the same ID is work, not a test:
    it stays, and the answer names it.
  - "Older" = a lower build number (b061 < b068) when both rows name one; otherwise lower on the board (boards are
    written newest first). A row with two IDs gets a tick on the closed one and leaves the board only when all its
    IDs are ticked.
  - A closed row leaves the OPEN block and goes, whole and dated, to status/closed/<project>.md (outside the files the
    gate board reads), newest first.
THE LIST STAYS SHORT (Tefa, 2026-12-10, after a list of 425 lines of which 47 were real: "we need a system where this
sort of a huge list cannot happen"):
  - One line per feature: only the NEWEST test row of each ID is listed; its older rows close with it anyway.
  - A game on hold (a `⏸️ HOLD:` or `⏸️ PAUSED` line above its OPEN line, written by `hold`) and a row on hold
    (`⏸️ HOLD (...)` in it) are left out and counted at the bottom; they stay on the board.
  - `tidy` runs at every save (the close-out and the light line): a row that reads as answered in the person's own
    words, more than CAP tests on one game, or a test row with no ID is named, and the live list
    test-queue/headset-list.txt is rebuilt, so the list is never older than the last save.
Writes only: status/<project>.md, status/closed/<project>.md, feature-ids.md, test-queue/<date>-headset-list.txt,
test-queue/headset-list.txt (the live list), and the Keeper's jobs list (setup). Each change is one commit; `git revert` puts it back.
On or off: `feature_ids`.
"""
import hashlib
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes_common  # noqa: E402
import doorman as D  # noqa: E402
import gitsave  # noqa: E402
import hidden  # noqa: E402  the one way Lanes starts a program (0.125.1)

FEATURE = "feature_ids"
TEST_GATES = ("VR USER", "VR CLAUDE", "USER", "FLAT")
LIST_GATES = ("VR USER", "USER")       # what the weekly tick list holds: the tests a person does
ID_RE = re.compile(r"`?\[ID ([A-Z0-9]+-\d+)( ✅)?\]`?")
OPEN_RE = re.compile(r"^OPEN\s*\(\d{4}-\d{2}-\d{2}.*\):")
HEAD_RE = re.compile(r"^## (.+?) \(([A-Z0-9]+)\)(?:\s*<!--\s*([^>]*?)\s*-->)?\s*$")
ENTRY_RE = re.compile(r"^- ([A-Z0-9]+)-(\d+)\b")
BUILD_RE = re.compile(r"\bb(\d{2,4})\b")
KEY_RE = re.compile(r"\{([a-z0-9][a-z0-9._-]*)#([0-9a-f]{8})\}\s*$")
CAP = 8                                # more headset tests than this on one game: the tidy says trim it (0.134.0)
GAME_HOLD_RE = re.compile(r"^\s*(?:⏸️?)?\s*\**\s*(?:ON )?(?:HOLD|PAUSED)\b\s*\**\s*[:(—-]?\s*(.*)$", re.I)
ROW_HOLD_RE = re.compile(r"⏸️ ?HOLD\b|\[HOLD\]")
# a row that reads as already answered (the person's words in it, or a word that says so): the tidy names it
ANSWER_RE = re.compile(r"\b(?:ANSWERED|MOVED ON|REPLACED by|PARKED by|Ticked done|DONE ON [A-Z]+'S WORD|"
                       r"this was done already)\b|^\W*✅|\bWORN\b[^.\n]{0,90}?\b%s\s*:\s*[\"*_]")
ASKS_RE = re.compile(r"❓|\bquestion for\b|\bfor %s\s*:|\bwaits? for (?:%s's|your|a|the) (?:yes|word|answer|decision)\b"
                     r"|^\W*(?:may|shall|should|do|does|keep|leave|want)\b[^.?]{0,120}\?"
                     # F-773 again (0.146.1): 'A YES IS ASKED FOR: THE PLAN ...', 'needs Tefa's yes', 'for Tefa's yes'
                     r"|\b(?:a|your|%s's) (?:yes|word|decision) is (?:asked for|needed|wanted)\b"
                     r"|\b(?:needs?|asks? for|for) (?:%s's|your) (?:yes|word|decision)\b")
# F-773 again (0.146.1): a test row that says nothing is built, or whose headline only asks what the game does (one trial
# start for research), is no built feature waiting for its test. A word of a build in the row makes it a test again.
NOTHING_BUILT_RE = re.compile(r"\bnothing (?:of (?:it|this) )?(?:is |was |has been )?built\b|\bnot built yet\b", re.I)
ONLY_ASKS_RE = re.compile(r"^\W*(?:[A-Za-z][A-Za-z ]{0,30}:\s*)?(?:does|do|is|are|can|will|what|which|how)\b[^.?]{0,140}\?", re.I)
BUILT_WORD_RE = re.compile(r"\b(?:built|installed|wear|worn|b\d{2,4}|build \d+)\b", re.I)
LIVE = "headset-list.txt"
JOB = ("headsetlist", "7", "the weekly headset list",
       "the weekly headset tick list: every test waiting for you, one line each with its feature ID; put an x on "
       "the ones that are done")


# ----- where things are -----
def board(args):
    if "--board" in args:
        return args[args.index("--board") + 1]
    b = D.conf().get("board", "")
    return D.expand(b) if b else ""


def person():
    return D.conf().get("display_name", "").strip() or "User"


def is_on():
    r = hidden.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "features.py"),
                        "is-on", FEATURE], capture_output=True)
    return r.returncode == 0


def status_path(b, project):
    return os.path.join(b, "status", project + ".md")


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().split("\n")
    except OSError:
        return None


def write(path, lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))


# ----- the board's OPEN block -----
class Row:
    def __init__(self, start, lines):
        self.start, self.lines = start, lines
        first = lines[0][3:]
        self.tag = first.split("]", 1)[0].strip()
        self.gate = " ".join(self.tag.upper().split()[:2]) if self.tag.upper().startswith("VR ") else \
            self.tag.upper().split()[0] if self.tag else ""

    @property
    def text(self):
        # F-481 (0.137.4): a row is its own first line: its ID tags, build and words are read there, always. A line
        # under it (a wrapped tail, or an old "*(closed ...)*" row left in the block) never adds open IDs: before,
        # the read used the first line but the stay-check after a tick read every line, so a fully ticked row "still
        # had" the IDs of the closed row glued under it and could never close.
        return self.lines[0].strip()

    @property
    def full(self):
        return " ".join(l.strip() for l in self.lines)

    @property
    def end(self):
        return self.start + len(self.lines)

    def ids(self, open_only=True):
        return [m.group(1) for m in ID_RE.finditer(self.text) if not (open_only and m.group(2))]

    def build(self):
        nums = [int(n) for n in BUILD_RE.findall(self.text)]
        return max(nums) if nums else None

    @property
    def asks(self):
        """0.145.1 (F-773): a [USER] row that puts a question to the person (a design that waits for a yes) is no test: nothing
        was built yet"""
        return self.gate == "USER" and bool(re.search(ASKS_RE.pattern.replace("%s", re.escape(person())), self.plain(320), re.I))

    @property
    def research(self):
        """F-773 again (0.146.1): a test row with nothing built behind it: it says so, or its headline only asks what the
        game does and no word of a build stands in the row"""
        if self.gate not in TEST_GATES:
            return False
        t = self.plain(100000)
        return bool(NOTHING_BUILT_RE.search(t)) or bool(ONLY_ASKS_RE.search(t) and not BUILT_WORD_RE.search(t))

    def key(self):
        # 0.134.0: a hold written into the row never changes its key (a ticked list from before the hold still finds it)
        first = re.sub(r" ?⏸️ ?HOLD(?: \([^)]*\))?:", "", self.lines[0], count=1)
        return hashlib.sha1(first.strip().encode("utf-8")).hexdigest()[:8]

    def plain(self, width=170):
        t = ID_RE.sub("", self.text.split("]", 1)[1] if "]" in self.text else self.text)
        t = re.sub(r"[*`]", "", t)
        t = re.sub(r"\s+", " ", t).strip()
        return t if len(t) <= width else t[:width - 3].rstrip() + "..."


def open_block(lines):
    """(index of the OPEN line, [Row, ...]); rows run to the first blank line or line at the left edge"""
    at = next((i for i, l in enumerate(lines) if OPEN_RE.match(l)), None)
    if at is None:
        return None, []
    rows, i = [], at + 1
    while i < len(lines):
        l = lines[i]
        if l.startswith("  ["):
            rows.append(Row(i, [l]))
        elif l.startswith(" ") and l.strip():
            if rows:
                rows[-1].lines.append(l)
            # else: a note or comment under the OPEN line, before the first row (Mad Max's and Prototype's boards,
            # 2026-12-05: `show` listed nothing and `close` found no row); skipped, never the end of the block (0.131.0)
        else:
            break
        i += 1
    return at, rows


def older(a, b, order):
    """is row b older than row a? builds first, then place on the board (newest first)"""
    ba, bb = a.build(), b.build()
    if ba is not None and bb is not None and ba != bb:
        return bb < ba
    return order.index(b) > order.index(a)


# ----- feature-ids.md -----
def registry(b):
    return read(os.path.join(b, "feature-ids.md")) or ["# Feature IDs on board rows", "",
                                                        "One heading per game; numbers are never reused.", ""]


def prefix_of(b, project, lines=None):
    reg = registry(b)
    for l in reg:
        m = HEAD_RE.match(l)
        if m and m.group(3) and m.group(3).strip() == project:
            return m.group(2)
    lines = lines if lines is not None else (read(status_path(b, project)) or [])
    counts = {}
    for l in lines:
        for m in ID_RE.finditer(l):
            p = m.group(1).rsplit("-", 1)[0]
            counts[p] = counts.get(p, 0) + 1
    return max(counts, key=counts.get) if counts else ""


def next_number(b, prefix):
    top = 0
    for l in registry(b):
        m = ENTRY_RE.match(l)
        if m and m.group(1) == prefix:
            top = max(top, int(m.group(2)))
    sdir = os.path.join(b, "status")
    for name in (os.listdir(sdir) if os.path.isdir(sdir) else []):
        if not name.endswith(".md"):
            continue
        for l in read(os.path.join(sdir, name)) or []:
            for m in ID_RE.finditer(l):
                p, n = m.group(1).rsplit("-", 1)
                if p == prefix:
                    top = max(top, int(n))
    return "%s-%03d" % (prefix, top + 1)


def add_entry(b, project, prefix, what):
    reg = registry(b)
    new_id = next_number(b, prefix)
    entry = "- %s %s (%s)" % (new_id, what.strip(), date.today().isoformat())
    last = [i for i, l in enumerate(reg) if re.match(r"^- %s-\d+\b" % re.escape(prefix), l)]
    head = None
    for i, l in enumerate(reg):
        m = HEAD_RE.match(l)
        if m and m.group(2) == prefix:
            head = i
    if last:
        reg.insert(last[-1] + 1, entry)
    elif head is None:
        reg += ["", "## %s (%s) <!-- %s -->" % (project, prefix, project), entry]
    else:
        j = head + 1
        while j < len(reg) and not reg[j].startswith("## "):
            j += 1
        while j > head + 1 and not reg[j - 1].strip():
            j -= 1
        reg.insert(j, entry)
    write(os.path.join(b, "feature-ids.md"), reg)
    return new_id


def entries(b, prefix):
    """{ID: what} for every line of that prefix in feature-ids.md, under whatever heading (0.129.1: the real list's
    headings are plain game names, so a heading's prefix cannot be relied on)"""
    out = {}
    for l in registry(b):
        e = re.match(r"^- (%s-\d+) (.*)$" % re.escape(prefix), l)
        if e:
            out[e.group(1)] = e.group(2)
    return out


# ----- saving -----
def save(b, paths, message, args):
    if "--no-commit" in args:
        return
    # 0.138.1 (F-527): through gitsave.py: one window at a time, never on top of a half-done pull
    state, why = gitsave.save(b, paths, message, push="--no-push" not in args)
    if state in ("kept", "refused"):
        print("featureid: %s (%s)" % ("committed on this PC but NOT pushed" if state == "kept" else "NOT saved", why))
    elif "--quiet" not in args and state != "same":
        print("featureid: " + ("saved and pushed" if state == "pushed" else "committed (not pushed: --no-push)" if "--no-push" in args
                                 else "committed on this PC (the board follows nothing on GitHub)"))


def in_turn(b, args, work):
    """a command that reads, changes and saves the board, in one turn on GitHub's newest (gitsave.whole)"""
    if "--no-commit" in args or not os.path.exists(os.path.join(b, ".git")):
        return work()
    try:
        return gitsave.whole(b, work, push="--no-push" not in args)
    except gitsave.NotFit as e:
        print("featureid: nothing was changed: %s" % e)
        return 4


# ----- closing -----
def heard(quote):
    """0.141.2 (F-619): words that were not typed in this window are taken (they may come from another window or a ticked
    list) but say so, on the screen and on the closed row, so a yes nobody gave can be found and undone"""
    import said
    if said.said(quote) is not False:
        return quote
    print("featureid: NOTE: these words were not typed in this window. If %s did not say them, undo this." % person())
    return "%s [%s]" % (quote, said.NOTE)


def tick(row, fid):
    """put the ✅ on one ID of a row; True when every ID on the row is ticked"""
    row.lines[0] = re.sub(r"\[ID %s\]" % re.escape(fid), "[ID %s ✅]" % fid, row.lines[0], count=1)
    return not row.ids(open_only=True)


def close_rows(b, project, lines, rows, picks, quote, label, args):
    """picks: [(row, ID, how)] from `rows` (the open block of `lines`); writes the board and the closed file, returns
    the lines of the answer"""
    path = status_path(b, project)
    gone, said = [], []
    for row, fid, how in picks:
        done = tick(row, fid)
        if done:
            gone.append((row, how, fid))
            said.append("  CLOSED  %s %s: %s" % (fid, how, row.plain(110)))
        else:
            said.append("  TICKED  %s on a row that still has %s open (stays): %s" % (
                fid, ", ".join(row.ids()), row.plain(90)))
    out = lines[:]
    for row in sorted(rows, key=lambda r: -r.start):
        if any(row is g[0] for g in gone):
            del out[row.start:row.end]
        else:
            out[row.start:row.end] = row.lines
    at2, left = open_block(out)
    if at2 is not None and not left:
        out[at2] = re.sub(r"\):.*$", "): none", out[at2])
    write(path, out)
    cpath = os.path.join(b, "status", "closed", project + ".md")
    closed = read(cpath) or ["# Closed board rows: %s" % project, "",
                             "Rows taken off the OPEN block by featureid.py, newest first, each with the words "
                             "that closed it.", ""]
    stamp = date.today().isoformat()
    new = []
    for row, how, fid in gone:
        new.append("- ✅ %s %s %s, %s: \"%s\". The row: %s" % (stamp, fid, how, person(), quote, row.full))
    head = 4 if len(closed) >= 4 else len(closed)
    closed[head:head] = new
    write(cpath, closed)
    live, _, changed = write_live(b, args, commit=False)      # the live list goes in the same commit (0.134.0)
    import faults                                             # F-767: the fault behind that number is seen working with it
    listed, more = faults.close_by_word(b, project, [f for _, f, _ in picks if f], quote, removed=any("removed" in h for _, _, h in picks))
    said += more
    save(b, [path, cpath] + ([live] if changed else []) + listed, "Board %s: %s closed on %s's word (\"%s\")%s" % (
        project, label, person(), quote[:80], "" if not gone else ", %d row(s) off" % len(gone)), args)
    return said


def picks_for(rows, fid, start=None):
    """the test rows a close of fid takes: the newest (or `start`) and every older one with that ID"""
    tests = [r for r in rows if r.gate in TEST_GATES and fid in r.ids()]
    if not tests:
        return []
    first = start if start is not None else max(
        tests, key=lambda r: ((r.build() if r.build() is not None else -1), -rows.index(r)))
    out = [(first, fid, "(done)")] if fid in first.ids() else []
    out += [(r, fid, "(older row of the same feature, crossed off)") for r in tests
            if r is not first and older(first, r, rows)]
    return out


def cmd_close(b, project, fid, args, row_no=None):
    quote = args[args.index("--quote") + 1].strip() if "--quote" in args and args.index("--quote") + 1 < len(args) \
        else ""
    if not quote:
        print("featureid: refused: a row closes only on %s's words (--quote \"...\"); silence closes nothing"
              % person())
        return 2
    if "--from-list" not in args:         # an x in the person's own list is their word already
        quote = heard(quote)
    lines = read(status_path(b, project))
    if lines is None:
        print("featureid: no board file status/%s.md" % project)
        return 2
    at, rows = open_block(lines)
    if row_no is not None:
        if not 1 <= row_no <= len(rows):
            print("featureid: there is no open row %d (see `show %s`)" % (row_no, project))
            return 2
        start = rows[row_no - 1]
        ids = [fid] if fid else start.ids()
        picks = []
        for i in ids:
            picks += [p for p in picks_for(rows, i, start) if not any(p[0] is q[0] and p[1] == q[1] for q in picks)]
        if not ids:
            picks = [(start, None, "(done)")]
    else:
        picks = picks_for(rows, fid)
    if not picks:
        print("featureid: no open test row of %s carries %s" % (project, fid))
        return 1
    if picks[0][1] is None:      # a row with no ID at all: it goes as it is
        picks = [(picks[0][0], "(no ID)", "(done)")]
    said = close_rows(b, project, lines, rows, picks, quote, fid or "row %d" % row_no, args)
    print("\n".join(said))
    work = [r for r in rows if r.gate not in TEST_GATES and any(i in r.ids() for _, i, _ in picks)]
    for r in work:
        print("  STILL OPEN (work, not a test: never closed by a test's done): [%s] %s" % (r.tag, r.plain(100)))
    return 0


# ----- the other commands -----
def cmd_show(b, project, fid=None):
    lines = read(status_path(b, project)) or []
    at, rows = open_block(lines)
    for n, r in enumerate(rows, 1):
        if fid and fid not in r.ids(open_only=False):
            continue
        ids = " ".join(r.ids()) or "(no ID)"
        print("%3d  %-22s [%s] %s" % (n, ids, r.tag, r.plain(110)))
    return 0


def words(t):
    return {w for w in re.findall(r"[a-z]{4,}", t.lower())} - {"with", "that", "this", "from", "after", "before",
                                                                "build", "port", "wear", "tefa", "headset", "test"}


def cmd_tag(b, project, assigns, args):
    path = status_path(b, project)
    lines = read(path) or []
    at, rows = open_block(lines)
    prefix = prefix_of(b, project, lines)
    if not assigns:
        known = entries(b, prefix) if prefix else {}
        n_none = 0
        for n, r in enumerate(rows, 1):
            if r.ids(open_only=False):
                continue
            n_none += 1
            bare = re.search(r"\b(%s-\d{3,})\b" % re.escape(prefix), r.text) if prefix else None
            if bare:
                print("%3d  suggest %-9s [%s] %s   (named in the row)" % (n, bare.group(1), r.tag, r.plain(100)))
                continue
            best, score = "new", 0.0
            w = words(r.text)
            for fid, what in known.items():
                o = words(what)
                s = len(w & o) / float(len(o) or 1)
                if s > score:
                    best, score = fid, s
            print("%3d  suggest %-9s [%s] %s" % (n, best if score >= 0.34 else "new", r.tag, r.plain(110)))
        if not n_none:
            print("featureid: every open row of %s has an ID" % project)
        elif not prefix:
            print("featureid: %s has no prefix yet: `featureid.py prefix %s <PREFIX>` first" % (project, project))
        return 0
    if not prefix:
        print("featureid: %s has no prefix yet: `featureid.py prefix %s <PREFIX>` first" % (project, project))
        return 2
    touched = [path]
    for a in assigns:
        n, _, fid = a.partition("=")
        r = rows[int(n) - 1]
        if fid == "new":
            fid = add_entry(b, project, prefix, r.plain(70))
            touched.append(os.path.join(b, "feature-ids.md"))
        lines[r.start] = lines[r.start].replace("]", "] `[ID %s]`" % fid, 1)
        print("  row %s: %s" % (n, fid))
    write(path, lines)
    save(b, sorted(set(touched)), "Board %s: feature IDs on %d row(s)" % (project, len(assigns)), args)
    return 0


def cmd_prefix(b, project, prefix, title, args):
    prefix = prefix.upper()
    if not re.match(r"^[A-Z0-9]{2,6}$", prefix):
        print("featureid: a prefix is 2 to 6 capital letters or digits")
        return 2
    reg = registry(b)
    for l in reg:
        m = HEAD_RE.match(l)
        if m and m.group(2) == prefix and (m.group(3) or "").strip() not in ("", project):
            print("featureid: %s is already %s's prefix" % (prefix, m.group(3)))
            return 2
        if m and m.group(2) == prefix:
            print("featureid: %s already has prefix %s" % (project, prefix))
            return 0
    reg += ["", "## %s (%s) <!-- %s -->" % (title or project, prefix, project)]
    write(os.path.join(b, "feature-ids.md"), reg)
    save(b, [os.path.join(b, "feature-ids.md")], "Feature IDs: %s gets prefix %s" % (project, prefix), args)
    print("featureid: %s = %s" % (project, prefix))
    return 0


def cmd_new(b, project, what, args):
    prefix = prefix_of(b, project)
    if not prefix:
        print("featureid: %s has no prefix yet: `featureid.py prefix %s <PREFIX>` first" % (project, project))
        return 2
    # F-819 (0.146.2): `new` gave a number and wrote no board row, without a word that the row was still to be written,
    # so a number could stay without one. `--row "<text>"` writes it (a [PD] row, or `--gate "VR USER"`); without it
    # the tool says what is still to do. The ID stays the LAST line printed (scripts read it there).
    text = args[args.index("--row") + 1].strip() if "--row" in args and args.index("--row") + 1 < len(args) else ""
    gate = (args[args.index("--gate") + 1].strip().upper() if "--gate" in args and args.index("--gate") + 1 < len(args) else "PD")
    if gate not in TEST_GATES + ("PD",):
        print("featureid: --gate is one of PD, USER, FLAT, VR CLAUDE, VR USER")
        return 2
    path = status_path(b, project)
    lines = read(path) or []
    at = open_block(lines)[0] if text else None
    if text and at is None:
        print("featureid: %s's board has no OPEN block to put the row in; nothing written" % project)
        return 2
    fid = add_entry(b, project, prefix, what)
    paths = [os.path.join(b, "feature-ids.md")]
    if text:
        lines.insert(at + 1, "  [%s] `[ID %s]` %s" % (gate, fid, text))
        if re.search(r"\):\s*none\b.*$", lines[at]):
            lines[at] = re.sub(r":\s*none\b.*$", ":", lines[at])
        write(path, lines)
        paths.append(path)
    save(b, paths, "Feature IDs: %s %s" % (fid, what[:60]), args)
    if text:
        print("featureid: %s's board has its row: [%s] %s" % (project, gate, text[:80]))
    else:
        print("featureid: %s is in feature-ids.md only: NO BOARD ROW carries it yet. Write the row now (`  [PD] `[ID %s]` "
              "<what is to do>` in %s's OPEN block), or let the tool: featureid.py new ... --row \"<what is to do>\" next time."
              % (fid, fid, project))
    print(fid)
    return 0


def game_hold(lines, at):
    """the reason a game is on hold (a HOLD / PAUSED line above its OPEN line), or None"""
    for l in lines[:at] if at is not None else []:
        m = GAME_HOLD_RE.match(l)
        if m and (l.lstrip().startswith("⏸") or "HOLD" in l.upper()[:12]):
            return re.sub(r"[\u23f8\ufe0f*]", "", l).strip() or "on hold"
    return None


def newest_rows(rows):
    """{ID: the newest open test row carrying it}, the same choice `close` makes"""
    out = {}
    for r in rows:
        if r.gate not in TEST_GATES:
            continue
        for i in r.ids():
            cur = out.get(i)
            if cur is None or older(r, cur, rows):
                out[i] = r
    return out


def projects(b):
    sdir = os.path.join(b, "status")
    return [n[:-3] for n in sorted(os.listdir(sdir) if os.path.isdir(sdir) else [])
            if n.endswith(".md") and not n.startswith("_")]


def listing(b, project):
    """what the list shows for one game: (shown rows, older copies left out, rows on hold, the game's hold reason)"""
    lines = read(status_path(b, project)) or []
    at, rows = open_block(lines)
    why = game_hold(lines, at)
    mine = [r for r in rows if r.gate in LIST_GATES and not r.asks]
    if why:
        return [], 0, len(mine), why
    newest = newest_rows(rows)
    shown, copies, held = [], 0, 0
    for r in mine:
        ids = r.ids()
        if ROW_HOLD_RE.search(r.lines[0]):
            held += 1
        elif ids and not any(newest.get(i) is r for i in ids):
            copies += 1
        else:
            shown.append(r)
    return shown, copies, held, None


def list_lines(b, title):
    out = [title, "",
           "Put an x between the brackets of each test that is done: [x]. Leave the others. Save, then tell Claude",
           "\"headset list ticked\". Each line starts with its feature ID; the part in { } at the end is how Claude finds",
           "the row again (leave it as it is). Nothing closes without your x.",
           "One line per feature: the newest build's test. Its older rows close with it.", ""]
    n, copies, held, games, asked = 0, 0, 0, [], []
    for project in projects(b):
        shown, c, h, why = listing(b, project)
        copies += c
        held += h
        if not why:
            asked += ["  ?  %-17s %s" % (" + ".join(r.ids()) or project, r.plain(150)) for r in
                      open_block(read(status_path(b, project)) or [])[1] if r.asks and not ROW_HOLD_RE.search(r.lines[0])]
        if why and h:
            games.append("  %-30s %3d test(s)   %s" % (project, h, why[:90]))
        if not shown:
            continue
        out += ["", "## %s" % project]
        for r in shown:
            ids = " + ".join(r.ids()) or "(no ID)"
            out.append("[ ] %-17s %s   {%s#%s}" % (ids, r.plain(150), project, r.key()))
            n += 1
    if asked:
        out += ["", "## Questions for you (nothing to test or tick: tell Claude the answer)"] + asked
    out += ["", "-" * 80, "Left out: %d older copies of a listed feature, %d test(s) on hold." % (copies, held)]
    if games:
        out += ["Games on hold (`featureid.py unhold <game>` puts one back):"] + games
    return out + [""], n


def write_live(b, args, quiet=False, commit=True):
    """rebuild test-queue/headset-list.txt; written (and saved) only when a test came or went, never for the date"""
    path = os.path.join(b, "test-queue", LIVE)
    out, n = list_lines(b, "# Headset tests waiting (the live list, rebuilt %s)" % date.today().isoformat())
    old = read(path) or []
    if old[1:] == out[1:]:
        return path, n, False
    write(path, out)
    if commit:
        save(b, [path], "Headset list: %d test(s) waiting" % n, args + (["--quiet"] if quiet else []))
    return path, n, True


def cmd_weekly(b, args):
    stamp = date.today().isoformat()
    out, n = list_lines(b, "# Headset tests waiting, %s" % stamp)
    qdir = os.path.join(b, "test-queue")
    path = os.path.join(qdir, "%s-headset-list.txt" % stamp)
    write(path, out)
    write(os.path.join(qdir, LIVE), ["# Headset tests waiting (the live list, rebuilt %s)" % stamp] + out[1:])
    save(b, [path, os.path.join(qdir, LIVE)], "Headset tick list %s (%d tests)" % (stamp, n), args)
    print("featureid: %d tests in the list: %s" % (n, path))
    return 0


def tidy_notes(b, project):
    """what one board needs before a save is done: [line, ...] (empty = tidy), and the game's hold reason"""
    answer = re.compile(ANSWER_RE.pattern % re.escape(person()), re.M)
    shown, copies, held, why = listing(b, project)
    notes = []
    for r in shown:
        head = r.text.split("]", 1)[1] if "]" in r.text else r.text
        head = ID_RE.sub("", head)[:320]
        if answer.search(head):
            notes.append("READS AS ANSWERED: %s %s  -> close it with the words (`close %s <ID> --quote ...`) or write "
                         "what is still open" % (" ".join(r.ids()) or "(no ID)", r.plain(80), project))
        if not r.ids():
            notes.append("NO ID: %s  -> `tag %s`" % (r.plain(80), project))
    if len(shown) > CAP:
        notes.append("%d HEADSET TESTS (more than %d): close what was answered, put what waits on a later build on "
                     "hold (`hold %s --row N \"<why>\"`)" % (len(shown), CAP, project))
    return notes, len(shown), why


def recent_projects(b, hours=12):
    """the games whose board changed in the last `hours` (what a session that is saving has worked on)"""
    r = hidden.run(["git", "-C", b, "log", "--since=%d hours ago" % hours, "--name-only", "--format=", "--",
                    "status"], capture_output=True, text=True)
    names = set()
    for l in (r.stdout or "").splitlines():
        m = re.match(r"^status/([^/]+)\.md$", l.strip())
        if m and not m.group(1).startswith("_"):
            names.add(m.group(1))
    return sorted(n for n in names if os.path.isfile(status_path(b, n)))


def save_reasons(b=None, hours=12):
    """why a save is not done yet (0.134.0): [(kind, [projects], how many, the words for it), ...], empty = nothing to do.
    Kinds: answered, no_id, many (the headset list), inbox, test_list. Rebuilds the live list too. Never raises."""
    try:
        b = b or board([])
        if not b or not is_on():
            return []
        recent = recent_projects(b, hours)
        notes = {p: tidy_notes(b, p)[0] for p in recent}
        need = [p for p in recent if notes[p]]
        write_live(b, [], quiet=True)
        out = []
        if need:
            words = "headset list: %d board(s) to tidy: %s (`featureid.py tidy %s`)" % (
                len(need), ", ".join(need), " ".join(need))
            for kind, mark in (("answered", "READS AS ANSWERED"), ("no_id", "NO ID"), ("many", " HEADSET TESTS (")):
                hits = {p: [n for n in notes[p] if mark in n[:40]] for p in need}
                hits = {p: n for p, n in hits.items() if n}
                if hits:
                    count = sum(int(n[0].split()[0]) if kind == "many" else len(n) for n in hits.values())
                    out.append((kind, sorted(hits), count, words))
                    words = ""        # one line for the headset list, however many reasons it has
        # 0.135.0: an inbox note older than a week in a repo this save worked on is drained before the save is done
        try:
            import piles
            old = piles.inboxes(piles.clone_root())
        except Exception:  # noqa: BLE001
            old = {}
        drain = [p for p in recent if old.get(p)]
        if drain:
            out.append(("inbox", drain, sum(old[p] for p in drain), "inbox notes older than a week to drain: %s"
                        % ", ".join("%s (%d)" % (p, old[p]) for p in drain)))
        # 0.139.0: a feature built or finished in this save has its line on the test list before shipping
        import shiptest
        short = shiptest.save_need(b, recent)
        if short:
            out.append(("test_list", [p for p, _ in short], sum(n for _, n in short), shiptest.save_note(b, recent, short)[1]))
        return out
    except Exception:  # noqa: BLE001 - a check that cannot run never stops a save
        return []


def save_words(reasons):
    """([projects], one line to print or "") from save_reasons()"""
    parts = [words for _kind, _names, _n, words in reasons if words]
    if not parts:
        return [], ""
    return sorted({p for _kind, names, _n, _words in reasons for p in names}), "; ".join(parts) + " - before this save is done"


def save_check(b=None, hours=12):
    """for the close-out box and the light line (0.134.0): (games to tidy [names], one line to print or "")"""
    return save_words(save_reasons(b, hours))


# what each reason is called in the close-out box's headline, one and more of it, and what to do about it
HEADLINE = {"answered": ("%d ANSWERED TEST STILL OPEN", "%d ANSWERED TESTS STILL OPEN", "CLOSE IT", "CLOSE THEM"),
            "no_id": ("%d HEADSET TEST WITH NO ID", "%d HEADSET TESTS WITH NO ID", "GIVE IT ONE", "GIVE THEM ONE"),
            "many": ("%d HEADSET TEST", "%d HEADSET TESTS", "", "CLOSE OR HOLD SOME"),
            "inbox": ("%d OLD INBOX NOTE", "%d OLD INBOX NOTES", "WORK IT IN", "WORK THEM IN"),
            "test_list": ("%d FEATURE WITH NO LINE ON THE TEST LIST", "%d FEATURES WITH NO LINE ON THE TEST LIST", "WRITE IT",
                          "WRITE THEM")}


def save_headline(reasons):
    """F-735 (2026-12-28): the box said "HEADSET BOARD TO TIDY: CLOSE WHAT WAS ANSWERED" for every reason, also when only
    the test list was short. The headline names what is really missing; '' = nothing."""
    said, todo = [], ""
    for kind, names, n, _words in reasons:
        one, more, do_one, do_more = HEADLINE[kind]
        text = (one if n == 1 else more) % n
        if kind == "many":
            text += " ON %d BOARD%s" % (len(names), "" if len(names) == 1 else "S")
        said.append(text)
        todo = do_one if n == 1 else do_more
    if not said:
        return ""
    return "%s: %s, THEN END" % (", ".join(said), todo if len(said) == 1 else "SEE THE BOARDS ROW")


def cmd_tidy(b, names, args):
    """the board tidy a save runs: name what needs a hand, rebuild the live list"""
    named = bool(names)
    if "--recent" in args:
        names, named = recent_projects(b), True
    need = 0
    for project in names or projects(b):
        if not os.path.isfile(status_path(b, project)):
            continue
        notes, n, why = tidy_notes(b, project)
        if notes:
            need += 1
            print("  %s:" % project)
            print("\n".join("    " + x for x in notes))
        elif named:
            print("  %s: tidy (%d headset test(s)%s)" % (project, n, ", on hold" if why else ""))
    path, n, changed = write_live(b, args, quiet=True)
    print("featureid: the live headset list holds %d test(s)%s" % (n, " (rebuilt)" if changed else ""))
    if need:
        print("featureid: %d board(s) to tidy before this save is done" % need)
    return 1 if need and named else 0


def cmd_hold(b, project, args, on):
    path = status_path(b, project)
    lines = read(path)
    if lines is None:
        print("featureid: no board file status/%s.md" % project)
        return 2
    at, rows = open_block(lines)
    if at is None:
        print("featureid: %s has no OPEN block" % project)
        return 2
    pos = [a for i, a in enumerate(args) if not a.startswith("--") and args[i - 1] not in ("--row", "--board")]
    why = (pos[2] if len(pos) > 2 else "").strip()
    stamp = date.today().isoformat()
    if "--row" in args:
        nums = set()
        for part in args[args.index("--row") + 1].split(","):      # 7 / 3,5 / 34-60
            lo, _, hi = part.partition("-")
            nums.update(range(int(lo), int(hi or lo) + 1))
        bad = [n for n in nums if not 1 <= n <= len(rows)]
        if bad:
            print("featureid: there is no open row %s (see `show %s`)" % (bad[0], project))
            return 2
        done = 0
        for n in sorted(nums):
            r = rows[n - 1]
            first = lines[r.start]
            if on:
                if ROW_HOLD_RE.search(first):
                    continue
                tag_end = first.index("]") + 1
                m = re.match(r"(\s*`?\[ID [^\]]+\]`?)+", first[tag_end:])
                cut = tag_end + (m.end() if m else 0)
                lines[r.start] = first[:cut] + " ⏸️ HOLD (%s, %s):" % (why or "waits", stamp) + first[cut:]
            else:
                lines[r.start] = re.sub(r" ?⏸️ ?HOLD(?: \([^)]*\))?:?|\[HOLD\] ?", "", first, count=1)
            done += lines[r.start] != first
        if not done:
            print("featureid: nothing to change (already %s)" % ("on hold" if on else "on the list"))
            return 0
        label = "%d row(s) %s" % (done, "on hold" if on else "back on the list")
    else:
        have = [k for k in range(at) if GAME_HOLD_RE.match(lines[k]) and
                (lines[k].lstrip().startswith("⏸") or "HOLD" in lines[k].upper()[:12])]
        if on:
            if have:
                print("featureid: %s is already on hold: %s" % (project, lines[have[0]].strip()))
                return 0
            if not why:
                print("featureid: say why: hold %s \"<why>\"" % project)
                return 2
            lines[at:at] = ["⏸️ HOLD: %s (%s)" % (why, stamp), ""]
        else:
            if not have:
                print("featureid: %s is not on hold" % project)
                return 0
            for k in sorted(have, reverse=True):
                del lines[k]
                if k < len(lines) and not lines[k].strip() and k and not lines[k - 1].strip():
                    del lines[k]
        label = "on hold" if on else "back on the list"
    write(path, lines)
    live, _, changed = write_live(b, args, commit=False)
    save(b, [path] + ([live] if changed else []),
         "Board %s: %s%s" % (project, label, (": " + why[:80]) if on and why else ""), args)
    print("featureid: %s %s" % (project, label))
    return 0


def cmd_ticks(b, listfile, args):
    quote = args[args.index("--quote") + 1] if "--quote" in args else \
        "ticked x in the headset list %s" % os.path.basename(listfile)[:10]
    ticked = {}
    for l in read(listfile) or []:
        m = KEY_RE.search(l)
        if m and re.match(r"^\s*\[\s*[xX]\s*\]", l):
            ticked.setdefault(m.group(1), []).append(m.group(2))
    if not ticked:
        print("featureid: no line in that list has an x")
        return 1
    status = 0
    for project, keys in ticked.items():
        for key in keys:
            lines = read(status_path(b, project)) or []
            at, rows = open_block(lines)
            hit = [n for n, r in enumerate(rows, 1) if r.key() == key]
            if not hit:
                print("  %s: a ticked row is no longer on the board (closed already?) {%s}" % (project, key))
                continue
            status |= cmd_close(b, project, None, args + ["--quote", quote] + ([] if "--quote" in args else ["--from-list"]),
                                row_no=hit[0])
    return status


def keeper_tool():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "keeper.py")


def cmd_setup(b):
    jobs = os.path.join(b, "keeper", "jobs.tsv")
    have = any(l.split("\t")[0] == JOB[0] for l in (read(jobs) or []))
    if have:
        print("featureid: the weekly headset list is already a regular job")
        return 0
    r = hidden.run([sys.executable, keeper_tool(), "jobs", "add"] + list(JOB), capture_output=True, text=True)
    print("featureid: the weekly headset list is now a regular job (every 7 days)" if r.returncode == 0
          else "featureid: could not add the regular job: " + (r.stdout + r.stderr).strip()[-200:])
    return r.returncode


def main(argv):
    lanes_common.utf8_console()
    args = argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if not is_on():
        print("featureid: the feature IDs extra is off on this PC (`features.py on %s` switches it on)" % FEATURE)
        return 3
    b = board(args)
    if not b or not os.path.isdir(os.path.join(b, "status")):
        print("featureid: no board (lanes.conf `board =`, or --board <path>)")
        return 2
    pos = [a for i, a in enumerate(args) if not a.startswith("--") and not (i and args[i - 1] in ("--quote", "--board", "--row", "--gate"))]
    if not pos:
        print(__doc__)
        return 2
    cmd = pos[0]
    if cmd == "weekly" and pos[1:2] == ["done"]:
        return hidden.run([sys.executable, keeper_tool(), "done", JOB[0]]).returncode
    if cmd == "weekly":
        return cmd_weekly(b, args)
    if cmd == "setup":
        return cmd_setup(b)
    if cmd == "ticks" and len(pos) >= 2:
        return in_turn(b, args, lambda: cmd_ticks(b, pos[1], args))
    if cmd == "tidy":
        return cmd_tidy(b, pos[1:], args)
    if len(pos) < 2:
        print(__doc__)
        return 2
    project = pos[1]
    if cmd == "remove" and len(pos) >= 3:
        quote = args[args.index("--quote") + 1].strip() if "--quote" in args and args.index("--quote") + 1 < len(args) else ""
        if not quote:
            print("featureid: refused: a feature leaves only on %s's words (--quote \"...\")" % person())
            return 2
        import shiptest
        quote = heard(quote)
        return in_turn(b, args, lambda: shiptest.remove_feature(b, project, pos[2], quote, args))
    if cmd in ("hold", "unhold"):
        return in_turn(b, args, lambda: cmd_hold(b, project, args, cmd == "hold"))
    if cmd == "show":
        return cmd_show(b, project, pos[2] if len(pos) > 2 else None)
    if cmd == "tag":
        return in_turn(b, args, lambda: cmd_tag(b, project, pos[2:], args))
    if cmd == "prefix" and len(pos) >= 3:
        return in_turn(b, args, lambda: cmd_prefix(b, project, pos[2], pos[3] if len(pos) > 3 else "", args))
    if cmd == "new" and len(pos) >= 3:
        return in_turn(b, args, lambda: cmd_new(b, project, pos[2], args))
    if cmd == "close":
        row_no = int(args[args.index("--row") + 1]) if "--row" in args else None
        fid = next((p for p in pos[2:] if re.match(r"^[A-Z0-9]+-\d+$", p)), None)
        if not fid and row_no is None:
            print("featureid: close <project> <ID> --quote \"...\" (or --row N)")
            return 2
        return in_turn(b, args, lambda: cmd_close(b, project, fid, args, row_no))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
