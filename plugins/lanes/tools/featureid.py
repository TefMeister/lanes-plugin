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
Writes only: status/<project>.md, status/closed/<project>.md, feature-ids.md, test-queue/<date>-headset-list.txt, and
the Keeper's jobs list (setup). Each change is one commit; `git revert` puts it back.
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
        self.text = " ".join(l.strip() for l in lines)

    @property
    def end(self):
        return self.start + len(self.lines)

    def ids(self, open_only=True):
        return [m.group(1) for m in ID_RE.finditer(self.text) if not (open_only and m.group(2))]

    def build(self):
        nums = [int(n) for n in BUILD_RE.findall(self.text)]
        return max(nums) if nums else None

    def key(self):
        return hashlib.sha1(self.lines[0].strip().encode("utf-8")).hexdigest()[:8]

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
    git = ["git", "-C", b]
    rel = [os.path.relpath(p, b).replace("\\", "/") for p in paths]
    hidden.run(git + ["add", "--"] + rel, capture_output=True)
    if hidden.run(git + ["commit", "-q", "-m", message, "--"] + rel, capture_output=True).returncode != 0:
        return
    if "--no-push" in args:
        print("featureid: committed (not pushed: --no-push)")
        return
    for _ in range(2):
        hidden.run(git + ["pull", "-q", "--rebase", "--autostash"], capture_output=True)
        if hidden.run(git + ["push", "-q"], capture_output=True).returncode == 0:
            print("featureid: saved and pushed")
            return
    print("featureid: committed but NOT pushed (git -C <board> push by hand)")


# ----- closing -----
def tick(row, fid):
    """put the ✅ on one ID of a row; True when every ID on the row is ticked"""
    for k, l in enumerate(row.lines):
        new = re.sub(r"\[ID %s\]" % re.escape(fid), "[ID %s ✅]" % fid, l)
        if new != l:
            row.lines[k] = new
            break
    row.text = " ".join(l.strip() for l in row.lines)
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
        new.append("- ✅ %s %s %s, %s: \"%s\". The row: %s" % (stamp, fid, how, person(), quote, row.text))
    head = 4 if len(closed) >= 4 else len(closed)
    closed[head:head] = new
    write(cpath, closed)
    save(b, [path, cpath], "Board %s: %s closed on %s's word (\"%s\")%s" % (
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
    fid = add_entry(b, project, prefix, what)
    save(b, [os.path.join(b, "feature-ids.md")], "Feature IDs: %s %s" % (fid, what[:60]), args)
    print(fid)
    return 0


def cmd_weekly(b, args):
    sdir = os.path.join(b, "status")
    stamp = date.today().isoformat()
    out = ["# Headset tests waiting, %s" % stamp, "",
           "Put an x between the brackets of each test that is done: [x]. Leave the others. Save, then tell Claude",
           "\"headset list ticked\". Each line starts with its feature ID; the part in { } at the end is how Claude finds",
           "the row again (leave it as it is). Nothing closes without your x.", ""]
    n = 0
    for name in sorted(os.listdir(sdir) if os.path.isdir(sdir) else []):
        if not name.endswith(".md") or name.startswith("_"):
            continue
        project = name[:-3]
        at, rows = open_block(read(os.path.join(sdir, name)) or [])
        mine = [r for r in rows if r.gate in LIST_GATES]
        if not mine:
            continue
        out += ["", "## %s" % project]
        for r in mine:
            ids = " + ".join(r.ids()) or "(no ID)"
            out.append("[ ] %-17s %s   {%s#%s}" % (ids, r.plain(150), project, r.key()))
            n += 1
    qdir = os.path.join(b, "test-queue")
    path = os.path.join(qdir, "%s-headset-list.txt" % stamp)
    write(path, out + [""])
    save(b, [path], "Headset tick list %s (%d tests)" % (stamp, n), args)
    print("featureid: %d tests in the list: %s" % (n, path))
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
            status |= cmd_close(b, project, None, args + ["--quote", quote], row_no=hit[0])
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
    pos = [a for i, a in enumerate(args) if not a.startswith("--") and not (i and args[i - 1] in ("--quote", "--board", "--row"))]
    cmd = pos[0]
    if cmd == "weekly" and pos[1:2] == ["done"]:
        return hidden.run([sys.executable, keeper_tool(), "done", JOB[0]]).returncode
    if cmd == "weekly":
        return cmd_weekly(b, args)
    if cmd == "setup":
        return cmd_setup(b)
    if cmd == "ticks" and len(pos) >= 2:
        return cmd_ticks(b, pos[1], args)
    if len(pos) < 2:
        print(__doc__)
        return 2
    project = pos[1]
    if cmd == "show":
        return cmd_show(b, project, pos[2] if len(pos) > 2 else None)
    if cmd == "tag":
        return cmd_tag(b, project, pos[2:], args)
    if cmd == "prefix" and len(pos) >= 3:
        return cmd_prefix(b, project, pos[2], pos[3] if len(pos) > 3 else "", args)
    if cmd == "new" and len(pos) >= 3:
        return cmd_new(b, project, pos[2], args)
    if cmd == "close":
        row_no = int(args[args.index("--row") + 1]) if "--row" in args else None
        fid = next((p for p in pos[2:] if re.match(r"^[A-Z0-9]+-\d+$", p)), None)
        if not fid and row_no is None:
            print("featureid: close <project> <ID> --quote \"...\" (or --row N)")
            return 2
        return cmd_close(b, project, fid, args, row_no)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
