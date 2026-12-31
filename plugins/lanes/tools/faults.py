#!/usr/bin/env python3
"""faults.py - the fault list that does something: every fault gets a number, an owner and a route (0.135.0, 2026-12-10).

Asked for by Tefa, 2026-12-10, after the fault list had grown to 141 rows nobody fixed and 133 "fix written" rows
nobody checked: "we had a system of writing down the faults but not a system that actually does anything about it";
"build a system where all the faults get repaired straight away ... but when it's time to update Lanes with fixes,
keep reminding me that it need doing, instead of doing it automatically". Plan: plans/2026-12-10-nothing-piles-up-plan.md
on the board.

    python faults.py add <owner> "<what is wrong>" [--pc "<PC>"]   a new fault, numbered F-NNN. <owner>:
            lanes        Lanes itself (the plugin, its tools, BeG0nE): waits in the fix queue for /lanes:fixround
            <project>    a game or tool with a board (status/<project>.md): goes STRAIGHT onto that board as a [PD]
                         row with its own feature ID, so the next session on it fixes it as ordinary work
            outside      not ours (another maker's tool, the game itself): watched, worked around
    python faults.py written F-NNN "<how / which version>"   a fix is written: the row waits to be seen working
    python faults.py fixed F-NNN "<how it was checked>"      fixed and checked: the row moves to FIXED
                                                             (--quote "<the person's words>" takes a headset row of it off
                                                             its game's board too, 0.145.1)
    python faults.py goes-on F-OLD F-NEW                     a written fix whose fault came back under a newer number
                                                             leaves the list, the newer one stays (0.145.1)
    python faults.py proven <version>                        run by release.sh: a written Lanes fix that has a test of its
                                                             own is proven by that release and leaves the list (0.145.1)
    python faults.py gone F-NNN "<why>"                      closed without a fix (the build is gone, not wanted)
    python faults.py wait F-NNN "<what it waits for>"        stays in the queue, marked: needs the game, the headset or
                                                             the person (0.135.2); the fix round passes it by
    python faults.py reopen F-NNN "<what was seen>"          a written or closed fault that is still there: back to the
                                                             fix queue, or onto its game's board, same number (0.143.1)
    python faults.py note F-NNN "<what was decided>"         adds a dated line (the person's answer) and ends the wait,
                                                             so the next fix round takes it (0.135.5)
    python faults.py add <owner> "<what>" --priority <key>   a fault that goes first (0.145.0): starred on top of its
            board and named at every session start until a fix is written. <key> says what it is about, so the same thing
            is never filed twice: strain:cpu, strain:gpu ... (the heat watch, strain.py), or `yes`
    python faults.py priority F-NNN <key>                    makes an open fault one of those
    python faults.py seen F-NNN "<what was seen>"            it happened again: one line on the row, renewed, never a pile
    python faults.py urgent                                  the priority faults that still wait for a fix, one per line
    python faults.py list [queue|written|games|outside]      the open rows
    python faults.py count                                   one line: how many in each group
    python faults.py remind                                  the reminder line while Lanes faults wait ('' when none)
    python faults.py check [--close]                         written fixes with no sign of the fault for CHECK_DAYS
                                                             days: listed, or (--close) moved to FIXED as checked
    python faults.py number                                  give every row without a number its F-NNN (migration)

THE RULES IT KEEPS:
  - A Lanes fault is never fixed or released by itself: it waits, and every session start, close-out and Keeper round
    says so in one line until the person types /lanes:fixround (Tefa: "keep reminding me").
  - A fault of a game or tool with a board is that board's work at once ([PD] row, feature ID, pointer back here).
  - A written fix is checked by evidence: a row in the written group CHECK_DAYS days after its fix with no newer row
    naming its number closes as "not seen again". A fault that comes back is a new row that names the old number.
Writes only: FAULTS.md on the board, and status/<project>.md + feature-ids.md for a project's fault (through
featureid.py). Each change is one commit. On or off: `faults` (features.py).
"""
import os
import re
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes_common  # noqa: E402
import doorman as D  # noqa: E402
import featureid as FID  # noqa: E402

FEATURE = "faults"
CHECK_DAYS = 14                        # a written fix with no sign of the fault for this long is checked
# F-496 (0.137.6): words that say a written fix has not been seen working yet, because it needs a run nobody did
WAITS_FOR_RUN_RE = re.compile(r"to be (?:seen|worn|tested|tried|checked)|not (?:yet )?(?:re-?)?(?:tried|tested|run|worn|seen|met)|not yet with"
                              r"|not run yet|untested|seen working only|waits? for (?:a|the|its) (?:next )?(?:run|job|test|"
                              r"tour|game run)|still waits for", re.I)
FILE = "FAULTS.md"
NEW_HEAD = """# Faults

Everything wrong with our tools, Lanes or a project's working parts, one row each, written through faults.py
(never by hand). Started by the first `faults.py add` on this PC.

## OPEN
"""
GROUPS = [("queue", "### 🔴 Lanes: waiting for a fix round (type /lanes:fixround; new rows go at the top)"),
          ("written", "### 🟡 A fix is written: waiting to be seen working"),
          ("games", "### 🎮 Games and tools with a board (each is also a [PD] row on that board)"),
          ("outside", "### ⚪ Not ours (another maker's tool, the game itself): watched, worked around")]
OLD_HEADS = {"🔴": "queue", "🟡": "written", "🎮": "games", "⚪": "outside"}
ROW_RE = re.compile(r"^- `(F-\d+)` (\S+) · ")
WAIT_RE = re.compile(r" ⏳ waits for \(\d{4}-\d{2}-\d{2}\): .*$")
WRITTEN_RE = re.compile(r"🟡 written (\d{4}-\d{2}-\d{2})")
# 0.145.0 (Tefa, 2026-12-31: "show this as a fault that needs priority fixing"): a fault that goes before other work
PRIORITY_RE = re.compile(r"🔥 PRIORITY(?: \(([\w:-]+)\))? · ")
SEEN_RE = re.compile(r" · 👀 seen again (\d+) times?, last (\d{4}-\d{2}-\d{2}): [^·]*")
MEASURED = "strain:"                   # such a fault is closed by measured runs (strain.py), never by silence
DATE_RE = re.compile(r"20\d\d-\d\d-\d\d")
NOTE_RE = re.compile(r" · 📝 (\d{4}-\d{2}-\d{2}): (.*?)(?= · 📝 | · 👀 |$)")


# ----- where things are -----
def board(args):
    if "--board" in args:
        return args[args.index("--board") + 1]
    b = D.conf().get("board", "")
    return D.expand(b) if b else ""


def is_on():
    try:
        import features
        return features.is_on(FEATURE)
    except Exception:  # noqa: BLE001
        return True


# ----- the file -----
class Book:
    """FAULTS.md split into its parts: the head (up to ## OPEN), the groups' rows, and the FIXED part"""

    def __init__(self, text):
        lines = text.split("\n")
        o = lines.index("## OPEN") if "## OPEN" in lines else len(lines)
        f = lines.index("## FIXED") if "## FIXED" in lines else len(lines)
        self.head = lines[:o + 1]
        self.rows = {k: [] for k, _ in GROUPS}
        self.loose = []
        cur = "queue"
        for l in lines[o + 1:f]:
            if l.startswith("### "):
                cur = next((v for k, v in OLD_HEADS.items() if k in l[:8]), cur)
            elif l.startswith("- "):
                self.rows[cur].append(l)
            elif l.strip() and not l.startswith("_"):
                self.loose.append(l)
        self.fixed = lines[f + 1:] if f < len(lines) else []

    def text(self):
        out = list(self.head) + [""]
        for k, title in GROUPS:
            out += [title, ""]
            for r in self.rows[k]:
                out += [r, ""]
        out += ["## FIXED", ""]
        body = self.fixed[:]
        while body and not body[0].strip():
            body = body[1:]
        return "\n".join(out + body)

    def numbers(self):
        n = 0
        for rows in list(self.rows.values()) + [self.fixed]:
            for r in rows:
                for m in re.finditer(r"`F-(\d+)`", r):
                    n = max(n, int(m.group(1)))
        return n

    def find(self, fid):
        for k, rows in self.rows.items():
            for i, r in enumerate(rows):
                m = ROW_RE.match(r)
                if m and m.group(1) == fid:
                    return k, i
        return None, None

    def add_fixed(self, line):
        body = self.fixed[:]
        while body and not body[0].strip():
            body = body[1:]
        self.fixed = ["", line, ""] + body


def path_of(b):
    return os.path.join(b, FILE)


def load(b):
    with open(path_of(b), encoding="utf-8") as f:
        return Book(f.read())


def store(b, book):
    with open(path_of(b), "w", encoding="utf-8", newline="\n") as f:
        f.write(book.text())


def save(b, paths, message, args):
    FID.save(b, paths, message, list(args) + ["--quiet"])     # the answer's first word stays the fault's number


# ----- what a row says -----
def owner(row):
    m = ROW_RE.match(row)
    return m.group(2) if m else ""


def written_on(row):
    m = WRITTEN_RE.search(row)
    if m:
        return m.group(1)
    m = re.search(r"FIX WRITTEN (\d{4}-\d{2}-\d{2})|[Ff]ix(?:ed)? (?:written )?(\d{4}-\d{2}-\d{2})", row)
    if m:
        return m.group(1) or m.group(2)
    dates = DATE_RE.findall(row)
    return max(dates) if dates else ""


def fix_part(row):
    """0.145.1 (F-768): what a written row says about its FIX: the bracket after "written <date>" and the notes added since.
    The old text of the fault ("read from the code, not tried") kept 16 good fixes on the list for ever."""
    m = WRITTEN_RE.search(row)
    rest = row[m.end():].lstrip() if m else ""
    end = rest.find(") · ")
    if not rest.startswith("(") or end < 0 or rest[1:end] == "from the old list":
        return row
    return " · ".join([rest[1:end]] + [said for day, said in NOTE_RE.findall(rest[end:]) if day >= m.group(1)])


def waits_for(row):
    """what a written fix waits for before it leaves the list: 'person', 'workshop', 'run', or 'days' (it closes by itself)"""
    said, who = fix_part(row), re.escape(FID.person())
    if re.search(r"\bnot (?:yet )?worn\b|\buntried by %s\b|\b%s(?:'s)? (?:has not|glance|eyes|word|wears?)\b" % (who, who), said, re.I):
        return "person"
    if not WAITS_FOR_RUN_RE.search(said):
        return "days"
    return "workshop" if re.search(r"\bWorkshop'?s?\b (?:job|next|run)|stranger", said, re.I) else "run"


def priority_key(row):
    """'' when the row is no priority fault, else its key ('yes' when it has none)"""
    m = PRIORITY_RE.search(row)
    return (m.group(1) or "yes") if m else ""


def priority_mark(key):
    return "🔥 PRIORITY%s · " % ("" if key in ("", "yes") else " (%s)" % key)


def find_priority(book, who, key):
    """the open fault of this owner about this same thing: (group, place, F-NNN) or (None, None, '')"""
    for k, rows in book.rows.items():
        for i, r in enumerate(rows):
            if owner(r) == who and priority_key(r) == key:
                return k, i, ROW_RE.match(r).group(1)
    return None, None, ""


def short(row, n=110):
    t = ROW_RE.sub("", row)
    t = re.sub(r"[*`]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[:n - 3].rstrip() + "..."


# ----- the commands -----
def cmd_add(b, who, what, args):
    if not what.strip():
        print("faults: say what is wrong: add <owner> \"<what>\"")
        return 2
    pc = args[args.index("--pc") + 1] if "--pc" in args else (D.conf().get("machine_name") or "")
    key = args[args.index("--priority") + 1] if "--priority" in args[:-1] else ""
    mark = priority_mark(key) if key else ""
    book = load(b)
    if key and key != "yes":                                  # the same thing is never filed twice
        k, _, known = find_priority(book, who, key)
        if k:
            print("faults: %s is about that already" % known)
            return cmd_seen(b, known, what, args)
    fid = "F-%03d" % (book.numbers() + 1)
    stamp = date.today().isoformat()
    touched = [path_of(b)]
    if who in ("lanes", "outside"):
        group = "queue" if who == "lanes" else "outside"
        line = "- `%s` %s · %s%s%s: %s" % (fid, who, mark, stamp, (", " + pc) if pc else "", what.strip())
    else:
        if not os.path.isfile(FID.status_path(b, who)):
            print("faults: no board status/%s.md: the owner is lanes, outside, or a project with a board" % who)
            return 2
        bid = board_row(b, who, fid, what, args)
        touched += [FID.status_path(b, who), os.path.join(b, "feature-ids.md")]
        group = "games"
        line = "- `%s` %s · %s%s%s: %s (on its board%s)" % (fid, who, mark, stamp, (", " + pc) if pc else "",
                                                           what.strip(), (" as " + bid) if bid else "")
    book.rows[group].insert(0, line)
    store(b, book)
    save(b, [p for p in touched if os.path.isfile(p)], "Fault %s (%s): %s" % (fid, who, what.strip()[:70]), args)
    print(fid)
    if who == "lanes":
        print("faults: it waits for /lanes:fixround (the reminder says so until then)")
    return 0


def board_row(b, project, fid, what, args):
    """a [PD] row on the project's board for this fault, with its own feature ID when the game has a prefix"""
    path = FID.status_path(b, project)
    lines = FID.read(path) or []
    at, rows = FID.open_block(lines)
    if at is None:
        return ""
    prefix = FID.prefix_of(b, project, lines)
    bid = FID.add_entry(b, project, prefix, "fault %s: %s" % (fid, what[:60])) if prefix else ""
    row = "  [PD] %s%s FAULT %s: %s (FAULTS.md; done = `faults.py fixed %s \"<how checked>\"`)" % (
        ("`[ID %s]` " % bid) if bid else "", FIRST if "--priority" in args else "🐞", fid, what.strip(), fid)
    lines.insert(at + 1, row)
    if re.search(r"\):\s*none\s*$", lines[at]):
        lines[at] = re.sub(r":\s*none\s*$", ":", lines[at])
    FID.write(path, lines)
    return bid


FIRST = "⭐ 🔥 PRIORITY"                  # on a board: the star makes gate-scan pick it before the game's other work


def cmd_priority(b, fid, key, args):
    """an open fault becomes one that goes first; on a game's board its row moves to the top with a star"""
    book = load(b)
    k, i = book.find(fid)
    if k is None:
        print("faults: no open row %s" % fid)
        return 1
    who = owner(book.rows[k][i])
    body = PRIORITY_RE.sub("", ROW_RE.sub("", book.rows[k][i]))
    book.rows[k][i] = "- `%s` %s · %s%s" % (fid, who, priority_mark(key), body)
    store(b, book)
    touched = [path_of(b)]
    path = FID.status_path(b, who)
    if k == "games" and os.path.isfile(path):                 # with a fix written it waits to be seen, not to be fixed
        lines = FID.read(path) or []
        at, rows = FID.open_block(lines)
        mine = next((r for r in rows if r.gate == "PD" and re.search(r"FAULT %s\b" % re.escape(fid), r.full)), None)
        if mine:
            block = lines[mine.start:mine.end]
            del lines[mine.start:mine.end]
            lines[at + 1:at + 1] = [block[0].replace("🐞 FAULT", FIRST + " FAULT", 1)] + block[1:]
            FID.write(path, lines)
            touched.append(path)
    save(b, touched, "Fault %s goes first (%s)" % (fid, key), args)
    print("faults: %s goes first" % fid)
    return 0


def cmd_seen(b, fid, what, args):
    """the same fault again: how often and the last time, one line that is renewed (a list never grows by itself)"""
    book = load(b)
    k, i = book.find(fid)
    if k is None:
        print("faults: no open row %s" % fid)
        return 1
    row = book.rows[k][i]
    m = SEEN_RE.search(row)
    times = int(m.group(1)) + 1 if m else 1
    book.rows[k][i] = "%s · 👀 seen again %d time%s, last %s: %s" % (
        SEEN_RE.sub("", row), times, "" if times == 1 else "s", date.today().isoformat(), what.strip().replace("·", "-"))
    store(b, book)
    save(b, [path_of(b)], "Fault %s seen again: %s" % (fid, what.strip()[:70]), args)
    print("faults: %s seen again (%d)" % (fid, times))
    return 0


def urgent(b):
    """[(F-NNN, owner, text)] of the priority faults nobody has written a fix for yet"""
    book = load(b)
    return [(ROW_RE.match(r).group(1), owner(r), short(PRIORITY_RE.sub("", r), 170))
            for k in ("queue", "games") for r in book.rows[k] if priority_key(r) and ROW_RE.match(r)]


def move(b, fid, args, how, to):
    book = load(b)
    k, i = book.find(fid)
    if k is None:
        print("faults: no open row %s" % fid)
        return 1
    row = WAIT_RE.sub("", book.rows[k].pop(i))               # a fix written or a close ends the wait
    stamp = date.today().isoformat()
    if to == "written":
        body = WRITTEN_RE.sub("", ROW_RE.sub("", row)).lstrip(" ·")
        book.rows["written"].insert(0, "- `%s` %s · 🟡 written %s (%s) · %s" % (fid, owner(row), stamp, how, body))
        label = "fix written"
    else:
        word = "FIXED" if to == "fixed" else "CLOSED"
        book.add_fixed("- %s %s (%s) %s" % (word, stamp, how, row[2:]))
        label = "fixed" if to == "fixed" else "closed"
    store(b, book)
    touched = [path_of(b)]
    words = args[args.index("--quote") + 1].strip() if "--quote" in args[:-1] else ""
    if to != "written" and k in ("games", "written"):         # F-694: a fix written first left the board row standing
        touched += board_row_off(b, owner(row), fid, "%s: %s%s" % (label, how, " (%s: \"%s\")" % (FID.person(), words) if words else ""),
                                 worded=bool(words))
    save(b, touched, "Fault %s %s: %s" % (fid, label, how[:70]), args)
    print("faults: %s %s%s" % (fid, label, ", its row is off the board too" if len(touched) > 1 else ""))
    if to != "written":
        for r in own_rows(b, owner(row), fid):
            print("  STILL ON THE BOARD: [%s] %s: it closes on %s's words: say it again with --quote \"<their words>\", or "
                  "`featureid.py close %s %s --quote \"...\"`" % (r.tag, " ".join(r.ids()) or r.plain(60), FID.person(), owner(row),
                                                                (r.ids() or ["--row N"])[0]))
    return 0


def own_rows(b, project, fid):
    """this fault's own row(s) on its game's board, whatever tag they carry by now (F-768: a row that had moved on from [PD] to
    [VR CLAUDE], [FLAT] or [VR USER] was never found); a row that only mentions the fault is not one"""
    _, rows = FID.open_block(FID.read(FID.status_path(b, project)) or [])
    return [r for r in rows if re.search(r"FAULT %s\b" % re.escape(fid), r.full)
            and (r.gate == "PD" or "faults.py fixed %s" % fid in r.full)]


def cmd_goes_on(b, old, new, args):
    """0.145.1 (F-767): a written fix whose fault came back under a newer number (before `reopen` there was no other way) could
    never leave the list, because an open row names it"""
    book = load(b)
    if book.find(new)[0] is None:
        print("faults: no open row %s for %s to go on as" % (new, old))
        return 1
    return move(b, old, args, "goes on as %s" % new, "gone")


def proving_tests(folder):
    """{F-NNN: test file} of the faults a test in this folder says it is about: named in a comment, or as "F-NNN:" / "(F-NNN"
    in what a check prints. The made-up rows inside the tests are written with other marks and never count."""
    out = {}
    for name in sorted(os.listdir(folder) if os.path.isdir(folder) else []):
        if not re.search(r"(?:_test\.py|-fixture\.sh|-test\.sh)$", name):
            continue
        with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
            for line in f:
                for fid in re.findall(r"\bF-\d{3,}\b", line):
                    if re.match(r"^\s*#|^[^\"'`]*#", line) or re.search(r"(?:\(|[\"'] ?)%s[:,)]|\(.*\b%s\)" % (fid, fid), line):
                        out.setdefault(fid, name)
    return out


def cmd_proven(b, version, args):
    """0.145.1 (F-767): run by release.sh once a version is out, so every test has just passed: a written Lanes fix that has a
    test of its own is proven and leaves the list; one that waits for a run or for eyes stays"""
    folder = args[args.index("--tests") + 1] if "--tests" in args[:-1] else os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests")
    tests, book, done = proving_tests(folder), load(b), []
    for r in list(book.rows["written"]):
        m = ROW_RE.match(r)
        if m and m.group(2) == "lanes" and m.group(1) in tests and waits_for(r) == "days" and not priority_key(r).startswith(MEASURED) \
                and not re.search(r"not fixed|no fix yet|unfixed", r, re.I):
            book.rows["written"].remove(r)
            book.add_fixed("- FIXED %s (its own test passes on Lanes %s: %s) %s" % (date.today().isoformat(), version, tests[m.group(1)], r[2:]))
            done.append(m.group(1))
    if done:
        store(b, book)
        save(b, [path_of(b)], "Faults: %d proven by their own test on Lanes %s" % (len(done), version), args)
    print("faults: %d written fix(es) proven by their own test%s" % (len(done), ": " + " ".join(done) if done else ""))
    return 0


def of_feature(book, project, bid):
    """the written faults whose row on that game's board carried this feature ID: [(F-NNN, row)]"""
    return [(ROW_RE.match(r).group(1), r) for r in book.rows["written"]
            if owner(r) == project and re.search(r"\(on its board as %s\)" % re.escape(bid), r)]


def close_by_word(b, project, bids, quote, removed=False):
    """0.145.1 (F-767): the person said a feature works: the written fault behind that same number is seen working too. Writes
    the list, saves nothing (it goes in the board's own save): ([files], [lines to say])"""
    if not is_on() or not os.path.isfile(path_of(b)):
        return [], []
    book, said = load(b), []
    for fid, row in [x for bid in dict.fromkeys(bids) for x in of_feature(book, project, bid)]:
        if row not in book.rows["written"]:
            continue
        book.rows["written"].remove(row)
        book.add_fixed("- %s %s (%s: \"%s\") %s" % ("CLOSED" if removed else "FIXED", date.today().isoformat(), FID.person(), quote,
                                                  WAIT_RE.sub("", row)[2:]))
        said.append("  FAULT   %s %s with it" % (fid, "closed" if removed else "fixed"))
    if said:
        store(b, book)
    return ([path_of(b)] if said else []), said


def board_row_off(b, project, fid, how, worded=False):
    """F-583 (2026-12-25): a game's fault closed here left its own [PD] row open on that game's board, so the next session
    set out to fix it again. The files written, [] when there is no such row. A row that waits for the person goes only on
    their words (`worded`)."""
    path = FID.status_path(b, project)
    lines = FID.read(path) or []
    at, rows = FID.open_block(lines)
    theirs = {r.start for r in own_rows(b, project, fid) if worded or r.gate not in FID.LIST_GATES}
    mine = [r for r in rows if r.start in theirs]
    if not mine:
        return []
    for r in sorted(mine, key=lambda r: -r.start):
        del lines[r.start:r.end]
    if not FID.open_block(lines)[1]:
        lines[at] = re.sub(r"\):.*$", "): none", lines[at])
    FID.write(path, lines)
    cpath = os.path.join(b, "status", "closed", project + ".md")
    closed = FID.read(cpath) or ["# Closed board rows: %s" % project, "", "Rows taken off the OPEN block, newest first, "
                                 "each with what closed it.", ""]
    at = min(4, len(closed))
    closed[at:at] = ["- ✅ %s %s (by faults.py): \"%s\". The row: %s" % (date.today().isoformat(), fid, how, r.full) for r in mine]
    FID.write(cpath, closed)
    return [path, cpath]


def cmd_reopen(b, fid, what, args):
    """F-702 (2026-12-27): a fix that did not hold could only be a new row, so one fault got two numbers and the old one
    closed by itself after two weeks. The same number goes back to where it is worked, with what was seen."""
    book = load(b)
    k, i = book.find(fid)
    if k in ("queue", "games", "outside"):
        print("faults: %s is open already" % fid)
        return 1
    if k == "written":
        row = book.rows["written"].pop(i)
    else:
        at = next((n for n, l in enumerate(book.fixed) if re.match(r"^- (?:FIXED|CLOSED) .*?`%s` \S+ · " % fid, l)), None)
        if at is None:
            print("faults: no row %s" % fid)
            return 1
        row = "- " + book.fixed.pop(at)[2:]
        row = "- " + row[row.index("`%s`" % fid):]
    who = owner(row)
    body = WAIT_RE.sub("", ROW_RE.sub("", row)).replace("🟡 written ", "an earlier fix, ", 1)
    line = "- `%s` %s · 🔁 open again %s: %s · %s" % (fid, who, date.today().isoformat(), what.strip(), body)
    group = "outside" if who == "outside" else "games" if os.path.isfile(FID.status_path(b, who)) else "queue"
    touched = [path_of(b)]
    if group == "games":
        on = FID.open_block(FID.read(FID.status_path(b, who)) or [])[1]
        if not any(re.search(r"FAULT %s\b" % re.escape(fid), r.full) for r in on):
            board_row(b, who, fid, "still there: " + what.strip(), args + (["--priority", "yes"] if priority_key(row) else []))
            touched += [FID.status_path(b, who), os.path.join(b, "feature-ids.md")]
    book.rows[group].insert(0, line)
    store(b, book)
    save(b, [p for p in touched if os.path.isfile(p)], "Fault %s open again: %s" % (fid, what[:70]), args)
    print("faults: %s is open again (%s)" % (fid, "on its board" if group == "games" else "in the fix queue"
                                              if group == "queue" else "not ours"))
    return 0


def cmd_wait(b, fid, what, args):
    """0.135.2: a queue row that needs the game, the headset or the person keeps its place and says what it waits for
    (one marker at the row's end, replaced when said again), so the next fix round passes it by."""
    book = load(b)
    k, i = book.find(fid)
    if k != "queue":
        print("faults: %s is not in the fix queue" % fid if k else "faults: no open row %s" % fid)
        return 1
    row = WAIT_RE.sub("", book.rows[k][i])
    book.rows[k][i] = "%s ⏳ waits for (%s): %s" % (row, date.today().isoformat(), what.strip())
    store(b, book)
    save(b, [path_of(b)], "Fault %s waits: %s" % (fid, what[:70]), args)
    print("faults: %s waits (%s)" % (fid, what.strip()[:80]))
    return 0


def cmd_note(b, fid, what, args):
    """0.135.5: the person answered what a row waited for: their words go on the row, dated, and the ⏳ marker goes, so
    the next fix round works it"""
    book = load(b)
    k, i = book.find(fid)
    if k is None:
        print("faults: no open row %s" % fid)
        return 1
    book.rows[k][i] = "%s · 📝 %s: %s" % (WAIT_RE.sub("", book.rows[k][i]), date.today().isoformat(), what.strip())
    store(b, book)
    save(b, [path_of(b)], "Fault %s: %s" % (fid, what[:70]), args)
    print("faults: %s noted%s" % (fid, " (no longer waiting)" if k == "queue" else ""))
    return 0


def counts(b):
    book = load(b)
    c = {k: len(v) for k, v in book.rows.items()}
    c["written_for"] = {}
    for r in book.rows["written"]:
        c["written_for"][waits_for(r)] = c["written_for"].get(waits_for(r), 0) + 1
    c["lanes_waiting"] = sum(1 for r in book.rows["queue"] if owner(r) in ("lanes", ""))
    return c


def remind_line(b):
    try:
        c = counts(b)
    except (OSError, ValueError):
        return ""
    n = c["queue"]
    if not D.conf().get("release_public", "").strip():
        # F-618 (2026-12-25): a PC that only uses Lanes was promised fixes and a release; there a fault goes to the makers
        n = sum(1 for r in load(b).rows["queue"] if not WAIT_RE.search(r))
        return ("🛠️ %d fault(s) in Lanes written down on this PC and not sent to its makers yet: type  /lanes:fixround  and "
                "Claude shows you the text, then sends it as a GitHub issue on your yes" % n) if n else ""
    if not n:
        return ""
    return ("🛠️ Lanes: %d fault(s) wait for a fix round: type  /lanes:fixround  when it suits (Claude fixes, tests and "
            "releases them while you do your job)" % n)


def due_for_check(row, today=None):
    d = written_on(row)
    if not d:
        return False
    try:
        age = ((today or date.today()) - datetime.strptime(d, "%Y-%m-%d").date()).days
    except ValueError:
        return False
    return age >= CHECK_DAYS


def cmd_check(b, args):
    book = load(b)
    close = "--close" in args
    later = [(ROW_RE.match(r).group(1), r) for k in ("queue", "games") for r in book.rows[k] if ROW_RE.match(r)]
    due, runs, named = [], [], []
    for r in book.rows["written"]:
        m = ROW_RE.match(r)
        fid = m.group(1) if m else ""
        # never a row that says it is not fixed (2026-12-10: one such row was closed by the first check)
        if re.search(r"not fixed|no fix yet|unfixed", r, re.I):
            continue
        if priority_key(r).startswith(MEASURED):               # silence proves nothing about heat: strain.py counts runs
            continue
        by = [n for n, l in later if fid and re.search(r"\b%s\b" % re.escape(fid), l)]
        if due_for_check(r) and by:
            named.append((fid, by[0]))
        elif due_for_check(r):
            # F-496 (0.137.6): silence proves a fix only when the fault would show by itself in ordinary use; a fix
            # that waits for a run nobody has done yet (a headset tour, a stranger's job) is listed, never closed
            # F-768: only what is said about the fix counts; a row still open for a test on its game's board waits for it too
            (runs if waits_for(r) != "days" or [x for x in own_rows(b, owner(r), fid) if x.gate != "PD"] else due).append(r)
    for r in due:
        print("  %s  %s" % ("CHECKED" if close else "due", short(r, 120)))
    for r in runs:
        print("  waits for a run  %s" % short(r, 120))
    for old, new in named:
        print("  named by the open %s: %s  (the same fault come back? `faults.py goes-on %s %s`)" % (new, old, old, new))
    if close and due:
        stamp = date.today().isoformat()
        off = []
        for r in due:
            m = ROW_RE.match(r)
            if m:                                             # F-694: its row on the game's board goes with it
                off += board_row_off(b, m.group(2), m.group(1), "checked by evidence")
            book.rows["written"].remove(r)
            book.add_fixed("- FIXED %s (checked by evidence: no sign of it for %d days after the fix of %s; a fault "
                           "that comes back is a new row naming this one) %s" % (stamp, CHECK_DAYS, written_on(r), r[2:]))
        store(b, book)
        save(b, [path_of(b)] + sorted(set(off)), "Faults: %d written fix(es) checked by evidence (%d days, no sign)" % (
            len(due), CHECK_DAYS), args)
    print("faults: %d written fix(es) %s" % (len(due), "checked and moved to FIXED" if close else "due for the check")
          + ("; %d wait for a run (not closed by silence)" % len(runs) if runs else ""))
    return 0


def cmd_list(b, which):
    book = load(b)
    for k, title in GROUPS:
        if which and k != which:
            continue
        print("%s (%d)" % (title.lstrip("# "), len(book.rows[k])))
        for r in book.rows[k]:
            m = ROW_RE.match(r)
            print("  %-6s %-14s %s" % (m.group(1) if m else "-", (owner(r) or "-")[:14], short(r)))
    return 0


def cmd_number(b, args):
    """give every open row without a number its F-NNN and an owner word (lanes / project / outside)"""
    book = load(b)
    n = book.numbers()
    known = set(FID.projects(b))
    done = 0
    for k, rows in book.rows.items():
        for i, r in enumerate(rows):
            if ROW_RE.match(r):
                continue
            n += 1
            who = guess_owner(r, k, known)
            body = r[2:]
            if k == "written":
                d = written_on(r)
                body = "🟡 written %s (%s) · %s" % (d or "?", "from the old list", body)
            rows[i] = "- `F-%03d` %s · %s" % (n, who, body)
            done += 1
    store(b, book)
    save(b, [path_of(b)], "Faults: %d row(s) numbered" % done, args)
    print("faults: %d row(s) numbered (up to F-%03d)" % (done, n))
    return 0


GAME_WORDS = [("visceral-re8-vr", r"Village|visceral-re8|\bRE8\b|Ethan"), ("silent-hill-2-remake-vr", r"Silent Hill|\bSH2\b"),
              ("the-darkness-vr", r"Darkness|\bdk_"), ("visceral-re2-vr", r"\bRE2\b|visceral-re2"),
              ("visceral-re3-vr", r"\bRE3\b"), ("visceral-re4-vr", r"\bRE4\b"), ("hard-reset-vr", r"Hard Reset"),
              ("prototype-vr", r"Prototype"), ("mad-max-vr", r"Mad Max"), ("ashes-2063-weapons", r"Ashes"),
              ("it-never-gets-old-vr", r"Fallout|TTW|fnv-mcp"), ("hand-poser-vr", r"Hand Poser"),
              ("window-view-vr", r"Window View"), ("blood-fresh-supply-vr-3d-guns", r"\bBlood\b")]


def guess_owner(row, group, known):
    head = row[:300]
    if group == "outside":
        return "outside"
    if group == "games":
        for p, pat in GAME_WORDS:
            if re.search(pat, head) and p in known:
                return p
        return "games"
    return "lanes"


def main(argv):
    lanes_common.utf8_console()
    args = argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    b = board(args)
    if b and os.path.isdir(b) and not os.path.isfile(path_of(b)) and args[0] == "add":
        # F-381 (0.136.3): a fresh PC's first fault starts the list, instead of a refusal a newcomer cannot act on
        with open(path_of(b), "w", encoding="utf-8", newline="\n") as f:
            f.write(Book(NEW_HEAD).text())
        print("faults: started the fault list (%s on the board)" % FILE)
    if not b or not os.path.isfile(path_of(b)):
        if args[0] == "remind":
            return 0
        if not b or not os.path.isdir(b):
            print("faults: this PC has no work board yet, so there is nowhere to write faults. Run /lanes:setup "
                  "(it makes the board), or put `board = <folder>` in lanes.conf")
        else:
            print("faults: no faults written down yet: the list starts with the first `faults.py add`")
        return 2
    if not is_on():
        if args[0] != "remind":
            print("faults: the faults extra is off on this PC (`features.py on %s`)" % FEATURE)
        return 3
    pos = [a for i, a in enumerate(args)
           if not a.startswith("--") and not (i and args[i - 1] in ("--board", "--pc", "--priority", "--quote", "--tests"))]
    cmd = pos[0]
    if cmd == "remind":
        line = remind_line(b)
        if line:
            print(line)
        return 0
    if cmd == "count":
        c = counts(b)
        print("faults: %d waiting for a Lanes fix round · %d fix(es) written, to be seen working · %d on game and tool "
              "boards · %d not ours" % (c["queue"], c["written"], c["games"], c["outside"]))
        return 0
    if cmd == "list":
        return cmd_list(b, pos[1] if len(pos) > 1 else "")
    if cmd == "urgent":
        for fid, who, text in urgent(b):
            print("%s %s: %s" % (fid, who, text))
        return 0
    # 0.138.1 (F-527): reading, numbering and saving in one turn, on GitHub's newest list: two windows filing at the
    # same moment no longer take the same number
    if cmd == "check":
        return FID.in_turn(b, args, lambda: cmd_check(b, args)) if "--close" in args else cmd_check(b, args)
    if cmd == "number":
        return FID.in_turn(b, args, lambda: cmd_number(b, args))
    if cmd == "add" and len(pos) >= 3:
        return FID.in_turn(b, args, lambda: cmd_add(b, pos[1], pos[2], args))
    if cmd == "note" and len(pos) >= 3 and re.match(r"^F-\d+$", pos[1]):
        return FID.in_turn(b, args, lambda: cmd_note(b, pos[1], pos[2], args))
    if cmd == "seen" and len(pos) >= 3 and re.match(r"^F-\d+$", pos[1]):
        return FID.in_turn(b, args, lambda: cmd_seen(b, pos[1], pos[2], args))
    if cmd == "priority" and len(pos) >= 3 and re.match(r"^F-\d+$", pos[1]) and re.match(r"^[\w:-]+$", pos[2]):
        return FID.in_turn(b, args, lambda: cmd_priority(b, pos[1], pos[2], args))
    if cmd == "wait" and len(pos) >= 3 and re.match(r"^F-\d+$", pos[1]):
        return FID.in_turn(b, args, lambda: cmd_wait(b, pos[1], pos[2], args))
    if cmd == "reopen" and len(pos) >= 3 and re.match(r"^F-\d+$", pos[1]):
        return FID.in_turn(b, args, lambda: cmd_reopen(b, pos[1], pos[2], args))
    if cmd == "goes-on" and len(pos) >= 3 and all(re.match(r"^F-\d+$", x) for x in pos[1:3]):
        return FID.in_turn(b, args, lambda: cmd_goes_on(b, pos[1], pos[2], args))
    if cmd == "proven" and len(pos) >= 2:
        return FID.in_turn(b, args, lambda: cmd_proven(b, pos[1], args))
    if cmd in ("written", "fixed", "gone") and len(pos) >= 3 and re.match(r"^F-\d+$", pos[1]):
        return FID.in_turn(b, args, lambda: move(b, pos[1], args, pos[2], cmd))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
