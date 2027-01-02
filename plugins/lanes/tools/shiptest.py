#!/usr/bin/env python3
"""shiptest.py - the test list before shipping: one list per project of everything we changed, what to look at and how
to try to break it (0.139.0, 2026-12-25).

Asked for by Tefa, 2026-12-25: "please retroacivley fill in a log for things to check when the mod is finished and we
run actual tests before shipping it, so we know exactly what we have changed and what to look for and try to break the
mod ourselves, before uploading it anywhere. from now please do this with every mod we make, make it a part of Lanes
... and now after finishing a test or adding a feature, please add the line to the log". Plan:
plans/2026-12-25-ship-test-log-plan.md on the board.

The list is ship-tests/<project>.md on the board: a page to read on GitHub, and this tool's data. One entry per thing
a player can notice, under a heading per area:

    - [ ] **SH2-006, SH2-112** The shotgun's pump and rack by hand
      - Look: the pump follows the hand both ways; no shot until it is home
      - Try to break it: let go half way; put the gun away with the pump open
      - So far: robot 2026-12-24 b178: works; Tefa: not yet

    python shiptest.py add <project> <ID[,ID]> "<what we changed>" --look "..." --break "..." [--area "<heading>"]
                                    [--seen "<who, date, build: result>"]     a new entry (an ID on the list: refused;
                                    `new` for the ID gives the feature its number first)
    python shiptest.py fill <project> <file>                many entries at once, for a project that is already under way:
                                    `## <area>` lines, then `<ID, ID> | <what> | <look> | <break> | <so far>` (the ID may
                                    be `new`), `skip | <ID, ID> | <why>` and `>` lines (a note under the title)
    python shiptest.py seen <project> <ID> "<who, date, build: result>"       a finished test: added to "So far"
    python shiptest.py skip <project> <ID[,ID]> "<why>"                       not for the list (a tool of ours, a dropped
                                    idea). `skip <project> all "<why>"`: this project never gets a list
    python shiptest.py missing [<project> ... | --recent]   built or finished features with no entry. Exit 1 when any
    python shiptest.py draft <project>                      the same, each with all the board says about it: what to
                                                            write the entries from
    python shiptest.py list <project> [--open]              the entries, numbered (--open: not ticked yet)
  The big test before an upload:
    python shiptest.py start <project> <build>              every tick is cleared: the list is gone down on that build
    python shiptest.py tick <project> <ID|line number> "<who: what was seen>"
    python shiptest.py fail <project> <ID|line number> "<what went wrong>"    stays open, and goes on the fault list
    python shiptest.py ready <project>                      exit 0 when every entry is ticked on the started build

Common options: --no-push (commit only), --no-commit (write the files only), --board <path>.

THE RULES IT KEEPS:
  - No entry without a feature ID (Tefa, the same night: "anything that gets logged down systematically must have an ID, so
    that when we for example change the mod and remove a feature, then this line also gets removed from the log"). A line
    written by hand without one counts as missing. `featureid.py remove <project> <ID> --quote "<words>"` takes a feature
    out everywhere at once: its board rows, its line here (or its ID off a shared line), a dated note left behind.
  - "Missing" is worked out from the board, never from memory: a feature ID with an open test row, or with no open row
    left, is built or finished and needs an entry; one with only a [PD] row is not built yet and does not.
  - An entry's "So far" says who saw it work, when and on which build. Built but never run is written as exactly that.
  - The save check (featureid.py save_check: the close-out box and the light line) names the projects a save touched that
    have features with no entry. `gh release create` for a project with unticked entries asks first (hooks/repo-guard.py);
    a --prerelease (a test build) and a --draft pass.
Writes only: ship-tests/<project>.md on the board (and FAULTS.md through faults.py, by `fail`). On or off: `ship_tests`.
"""
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes_common  # noqa: E402
import featureid as F  # noqa: E402
import hidden  # noqa: E402

FEATURE = "ship_tests"
FOLDER = "ship-tests"
ENTRY_RE = re.compile(r"^- \[([ xX])\] (?:\*\*([A-Z0-9, -]+)\*\* )?(.*)$")
SKIP_RE = re.compile(r"^- ([A-Z0-9]+-\d+(?:, [A-Z0-9]+-\d+)*): (.*)$")
SKIP_HEAD = "## Not on this list"
NONE_RE = re.compile(r"^No test list for this project: (.*)$", re.M)
TESTING_RE = re.compile(r"^\*\*The big test is on:\*\* build (\S+), started (\d{4}-\d{2}-\d{2})")
ID_LIST_RE = re.compile(r"^[A-Z0-9]+-\d+(?:,[A-Z0-9]+-\d+)*$")
FIELDS = (("Look", "look"), ("Try to break it", "break"), ("So far", "seen"))
VOID_RE = re.compile(r"^(?:VOID|DROPPED|REMOVED)\b")
VALUE_ARGS = ("--look", "--break", "--area", "--seen", "--board")
HEAD = """# %s: the test list before shipping

Everything we changed, one entry per thing a player can notice. **Look** = what right looks like. **Try to break it** =
how we attack it ourselves before a stranger does. **So far** = who has seen it work, when, on which build. Before an
upload the whole list is gone down on ONE build (`shiptest.py start`), and every box gets its tick on that build.
A finished feature or test adds its line the same day (`shiptest.py add` / `seen`).
"""


# ----- the file -----
class Entry:
    def __init__(self, start, done, ids, what):
        self.start, self.done, self.ids, self.what = start, done, ids, what
        self.end, self.look, self.brk, self.seen, self.area = start + 1, "", "", "", ""


def path_of(b, project):
    return os.path.join(b, FOLDER, project + ".md")


def ids_of(text):
    return [i.strip() for i in (text or "").split(",") if i.strip()]


def entries(lines):
    """[Entry, ...] in the order of the page"""
    out, area = [], ""
    for i, l in enumerate(lines or []):
        if l.startswith("## "):
            area = l[3:].strip()
            continue
        m = ENTRY_RE.match(l)
        if m:
            e = Entry(i, m.group(1) != " ", ids_of(m.group(2)), m.group(3).strip())
            e.area = area
            out.append(e)
        elif out and l.startswith("  - ") and out[-1].end == i:
            for label, key in FIELDS:
                if l.startswith("  - %s: " % label):
                    setattr(out[-1], "brk" if key == "break" else key, l[len("  - %s: " % label):].strip())
            out[-1].end = i + 1
    return out


def skipped(lines):
    """{ID: why} of the "Not on this list" part"""
    out, on = {}, False
    for l in lines or []:
        if l.startswith("## "):
            on = l.strip() == SKIP_HEAD
        m = SKIP_RE.match(l) if on else None
        if m:
            out.update({i: m.group(2) for i in ids_of(m.group(1))})
    return out


def no_list(lines):
    m = NONE_RE.search("\n".join(lines or []))
    return m.group(1) if m else None


def testing(lines):
    """(build, date) of the big test that was started, or None"""
    for l in lines or []:
        m = TESTING_RE.match(l)
        if m:
            return m.group(1), m.group(2)
    return None


def title_of(b, project):
    """the game's plain name from feature-ids.md's heading, or the project's own name"""
    prefix = F.prefix_of(b, project)
    for l in F.registry(b):
        m = F.HEAD_RE.match(l)
        if m and ((m.group(3) or "").strip() == project or (prefix and m.group(2) == prefix)):
            return m.group(1).strip() if m.group(1).strip() != project else project
    return project


def fresh(b, project):
    return (HEAD % title_of(b, project)).split("\n")


def block(ids, what, look, brk, seen, done=False):
    out = ["- [%s] %s%s" % ("x" if done else " ", "**%s** " % ", ".join(ids) if ids else "", what.strip())]
    out.append("  - Look: %s" % (look.strip() or "?"))
    out.append("  - Try to break it: %s" % (brk.strip() or "?"))
    out.append("  - So far: %s" % (seen.strip() or "nobody has tried it yet"))
    return out


def put(lines, area, new):
    """the new lines at the end of that area (a new area goes before the "Not on this list" part)"""
    heads = [i for i, l in enumerate(lines) if l.startswith("## ")]
    at = next((i for i in heads if lines[i][3:].strip().lower() == area.lower()), None)
    if at is None:
        stop = next((i for i in heads if lines[i].strip() == SKIP_HEAD), len(lines))
        before, after = lines[:stop], lines[stop:]
        while before and not before[-1].strip():
            before.pop()
        return before + ["", "## %s" % area] + new + [""] + after
    end = next((i for i in heads if i > at), len(lines))
    while end > at + 1 and not lines[end - 1].strip():
        end -= 1
    return lines[:end] + new + lines[end:]


def find(lines, key):
    """the entry an ID or a line number names, or None"""
    es = entries(lines)
    if key.isdigit():
        return es[int(key) - 1] if 1 <= int(key) <= len(es) else None
    return next((e for e in es if key in e.ids), None)


# ----- what is missing -----
def state_of(rows, fid, traces=None):
    """'work' (only a [PD] row, or a question that waits for a yes: not built yet), 'test' (built, a test row waits), 'done' (no
    open row), 'idea' (no open row and no trace that it was ever worked on). 0.145.1 (F-776, F-773): an idea that only had its
    number counted as finished, and held up the save of a session that had nothing to do with it."""
    mine = [r for r in rows if fid in r.ids(open_only=False)]
    if not mine:
        return "done" if traces is None or re.search(r"\b%s\b" % re.escape(fid), traces) else "idea"
    return "test" if any(r.gate in F.TEST_GATES and not r.asks and not r.research for r in mine) else "work"


def traces_of(b, project, board_text):
    """every text that names a feature once somebody worked on it: the board, its closed rows, its kept builds"""
    texts = [board_text]
    import doorman
    store = os.path.join(doorman.expand(doorman.conf().get("builds") or ""), project)
    if doorman.conf().get("builds") and os.path.isdir(store):
        texts += os.listdir(store) + (F.read(os.path.join(store, "INDEX.md")) or [])
    return "\n".join(texts)


def missing(b, project):
    """[(ID, what, state)] of the features that need an entry and have none"""
    lines = F.read(path_of(b, project))
    if no_list(lines):
        return []
    prefix = F.prefix_of(b, project)
    if not prefix:
        return []
    have = {i for e in entries(lines) for i in e.ids} | set(skipped(lines))
    at, rows = F.open_block(F.read(F.status_path(b, project)) or [])
    out = [("(NO ID)", e.what, "noid") for e in entries(lines) if not e.ids]
    known = F.entries(b, prefix)
    text = "\n".join((F.read(F.status_path(b, project)) or []) +
                     (F.read(os.path.join(b, "status", "closed", project + ".md")) or []))
    out += [(i, "a number on the board that is not in feature-ids.md: enter it there", "unlisted") for i in sorted(
        {m.group(1) for m in F.ID_RE.finditer(text) if m.group(1).startswith(prefix + "-")} - set(known))]
    traces = traces_of(b, project, text)
    for fid, what in known.items():
        if fid in have or VOID_RE.match(what):
            continue
        s = state_of(rows, fid, traces)
        if s not in ("work", "idea"):
            out.append((fid, what, s))
    return out


def save_need(b, recent):
    """[(project, how many features have no line), ...] for the games a save touched. Never raises."""
    try:
        if not on():
            return []
        need = [(p, len(missing(b, p))) for p in recent]
        return [(p, n) for p, n in need if n]
    except Exception:  # noqa: BLE001 - a check that cannot run never stops a save
        return []


def save_note(b, recent, need=None):
    """for featureid.save_reasons: ([projects], "one line" or "") for the games a save touched"""
    need = save_need(b, recent) if need is None else need
    if not need:
        return [], ""
    return [p for p, _ in need], "test list before shipping: %s with no line (`shiptest.py missing %s`)" % (
        ", ".join("%s (%d)" % x for x in need), " ".join(p for p, _ in need))


def unticked(b, project):
    """(open entries, all entries, the started test) or None when the project has no list"""
    lines = F.read(path_of(b, project))
    if lines is None or no_list(lines):
        return None
    es = entries(lines)
    return [e for e in es if not e.done], es, testing(lines)


def on():
    r = hidden.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "features.py"),
                    "is-on", FEATURE], capture_output=True)
    return r.returncode == 0


# ----- the commands -----
def opt(args, name):
    return args[args.index(name) + 1].strip() if name in args and args.index(name) + 1 < len(args) else ""


def store(b, project, lines, message, args, more=()):
    while len(lines) > 1 and not lines[-1].strip() and not lines[-2].strip():
        lines.pop()
    path = path_of(b, project)
    F.write(path, lines)
    F.save(b, [path] + list(more), message, args)


def cmd_add(b, project, id_text, what, args):
    look, brk = opt(args, "--look"), opt(args, "--break")
    if not look or not brk:
        print("shiptest: an entry needs --look (what right looks like) and --break (how to attack it)")
        return 2
    paths = []
    if id_text == "new":
        prefix = F.prefix_of(b, project)
        if not prefix:
            print("shiptest: %s has no ID prefix yet: `featureid.py prefix %s <PREFIX>` first" % (project, project))
            return 2
        id_text = F.add_entry(b, project, prefix, what)
        paths = [os.path.join(b, "feature-ids.md")]
    ids = ids_of(id_text)
    lines = F.read(path_of(b, project)) or fresh(b, project)
    have = {i for e in entries(lines) for i in e.ids}
    twice = [i for i in ids if i in have]
    if twice:
        print("shiptest: %s is on the list already: `seen %s %s \"...\"` adds to it" % (twice[0], project, twice[0]))
        return 1
    lines = put(lines, opt(args, "--area") or "Everything else", block(ids, what, look, brk, opt(args, "--seen")))
    store(b, project, lines, "Test list %s: %s %s" % (project, id_text, what[:80]), args, paths)
    print("shiptest: on the list of %s: %s %s" % (project, id_text, what[:90]))
    return 0


def cmd_fill(b, project, path, args):
    """a list written in one go; nothing is written unless every line of the file is right"""
    page = F.read(path_of(b, project)) or fresh(b, project)
    text = F.read(path)
    if text is None:
        print("shiptest: no file %s" % path)
        return 2
    prefix = F.prefix_of(b, project)
    known = F.entries(b, prefix) if prefix else {}
    have = {i for e in entries(page) for i in e.ids}
    area, new, skips, notes, wrong = "Everything else", [], [], [], []
    for n, l in enumerate(text, 1):
        l = l.strip()
        cells = [c.strip() for c in l.split("|")]
        if l.startswith("## "):
            area = l[3:].strip()
        elif l.startswith(">"):
            notes.append(l[1:].strip())
        elif cells[0] == "skip" and len(cells) == 3:
            skips.append((ids_of(cells[1]), cells[2]))
        elif l and len(cells) == 5 and all(cells):
            new.append((area, ids_of(cells[0]), cells))
        elif l:
            wrong.append("line %d: not `IDs | what | look | break | so far`: %s" % (n, l[:70]))
    seen_ids = set(have) | set(skipped(page))
    for _, ids, cells in new + [(None, i, None) for i, _ in skips]:
        for i in ids:
            if i != "new" and i not in known:
                wrong.append("%s is not in feature-ids.md" % i)
            elif i != "new" and i in seen_ids:
                wrong.append("%s twice" % i)
            seen_ids.add(i)
    if wrong or (any(i == "new" for _, ids, _ in new for i in ids) and not prefix):
        print("shiptest: nothing written:\n  " + "\n  ".join(wrong or ["the project has no ID prefix"]))
        return 1
    for where, ids, cells in new:
        ids = [F.add_entry(b, project, prefix, cells[1]) if i == "new" else i for i in ids]
        page = put(page, where, block(ids, *cells[1:]))
    for ids, why in skips:
        page = put(page, SKIP_HEAD[3:], ["- %s: %s" % (", ".join(ids), why)])
    if notes:
        first = next(i for i, l in enumerate(page) if l.startswith("## "))
        page[first:first] = notes + [""]
    store(b, project, page, "Test list %s: %d entries written" % (project, len(new)), args,
          [os.path.join(b, "feature-ids.md")])
    print("shiptest: %d entries and %d left off on the list of %s" % (len(new), sum(len(i) for i, _ in skips), project))
    return 0


def edit(b, project, key, change, message, args):
    lines = F.read(path_of(b, project))
    e = find(lines, key) if lines else None
    if e is None:
        print("shiptest: %s has no entry %s (`list %s`)" % (project, key, project))
        return 1
    change(e)
    lines[e.start:e.end] = block(e.ids, e.what, e.look, e.brk, e.seen, e.done)
    store(b, project, lines, "Test list %s: %s" % (project, message), args)
    print("shiptest: %s: %s" % (", ".join(e.ids) or "entry " + key, e.seen[-160:]))
    import faults                                    # F-767: a fix waiting to be seen working is named when it is
    if faults.is_on() and os.path.isfile(faults.path_of(b)):
        for fid, row in [x for i in e.ids for x in faults.of_feature(faults.load(b), project, i)]:
            print("  THE FIX OF %s WAITS TO BE SEEN: %s\n  was this it? `faults.py fixed %s \"<who saw what>\"`" % (fid, faults.short(row, 100), fid))
    return 0


def cmd_seen(b, project, key, words, args):
    def change(e):
        e.seen = words if not e.seen or e.seen.startswith("nobody") else e.seen + "; " + words
    return edit(b, project, key, change, "%s seen: %s" % (key, words[:80]), args)


def cmd_tick(b, project, key, words, args, good=True):
    started = testing(F.read(path_of(b, project)))
    if not started:
        print("shiptest: no big test is on for %s: `start %s <build>` first (`seen` notes an everyday test)" % (
            project, project))
        return 2

    def change(e):
        e.done = good
        e.seen = "%s; %s %s, the big test: %s%s" % (e.seen or "-", date.today().isoformat(), started[0],
                                                    "" if good else "FAILED: ", words)
    rc = edit(b, project, key, change, "%s %s on %s" % (key, "ticked" if good else "FAILED", started[0]), args)
    if rc == 0 and not good:
        e = find(F.read(path_of(b, project)), key)
        r = hidden.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "faults.py"), "add",
                        project, "Big test on %s, %s %s: %s" % (started[0], ", ".join(e.ids), e.what[:60], words)] +
                       [a for a in args if a in ("--no-push", "--no-commit")] +
                       (["--board", opt(args, "--board")] if "--board" in args else []),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((r.stdout or r.stderr or "").strip())
    return rc


def cmd_skip(b, project, id_text, why, args):
    lines = F.read(path_of(b, project)) or fresh(b, project)
    if id_text == "all":
        lines = ["# %s" % title_of(b, project), "", "No test list for this project: %s" % why, ""]
    else:
        known = skipped(lines)
        new = [i for i in ids_of(id_text) if i not in known]
        if not new:
            print("shiptest: already left off")
            return 0
        lines = put(lines, SKIP_HEAD[3:], ["- %s: %s" % (", ".join(new), why)])
    store(b, project, lines, "Test list %s: %s left off (%s)" % (project, id_text[:60], why[:60]), args)
    print("shiptest: %s left off the list of %s" % (id_text, project))
    return 0


def cmd_missing(b, names, args):
    names = F.recent_projects(b) if "--recent" in args else names
    names = names or [p for p in F.projects(b) if os.path.isfile(path_of(b, p))]
    total = 0
    for p in names:
        gone = missing(b, p)
        total += len(gone)
        for fid, what, s in gone:
            print("  %-22s %s  %s  [%s]" % (p, fid, what[:110], {
                "test": "built, a test waits", "noid": "a line with no ID: give it one", "unlisted": "unlisted"}.get(s, "finished")))
        if not gone and len(names) < 6:
            print("  %s: nothing missing" % p)
    print("shiptest: %d built or finished feature(s) with no entry" % total)
    return 1 if total else 0


def cmd_draft(b, project):
    lines = F.read(F.status_path(b, project)) or []
    closed = F.read(os.path.join(b, "status", "closed", project + ".md")) or []
    at, rows = F.open_block(lines)
    for fid, what, s in missing(b, project):
        print("%s  %s" % (fid, what))
        for r in [r for r in rows if fid in r.ids(open_only=False)][:2]:
            print("    open [%s] %s" % (r.tag, r.plain(420)))
        for l in [l for l in closed if re.search(r"\b%s\b" % re.escape(fid), l)][:2]:
            print("    closed %s" % l[2:420])
    return 0


def cmd_list(b, project, args):
    lines = F.read(path_of(b, project))
    if lines is None:
        print("shiptest: %s has no list yet (`add` makes it)" % project)
        return 1
    if no_list(lines):
        print("shiptest: no list for %s: %s" % (project, no_list(lines)))
        return 0
    area = ""
    for n, e in enumerate(entries(lines), 1):
        if "--open" in args and e.done:
            continue
        if e.area != area:
            area = e.area
            print("%s" % area)
        print("%4d [%s] %-18s %s" % (n, "x" if e.done else " ", ", ".join(e.ids), e.what[:120]))
    return 0


def remove_feature(b, project, fid, quote, args):
    """a feature leaves the project (`featureid.py remove`): off the board, off this list, marked in feature-ids.md, in one
    commit. The words and the date stay in status/closed/, in feature-ids.md and under "Not on this list"."""
    stamp, touched, said = date.today().isoformat(), [], []
    reg = F.registry(b)
    at = next((i for i, l in enumerate(reg) if re.match(r"^- %s\b" % re.escape(fid), l)), None)
    if at is None:
        print("featureid: %s is not in feature-ids.md" % fid)
        return 1
    if re.match(r"^- %s REMOVED\b" % re.escape(fid), reg[at]):
        print("featureid: %s was removed already: %s" % (fid, reg[at][2:160]))
        return 0
    reg[at] = "- %s REMOVED %s (%s: \"%s\"): %s" % (fid, stamp, F.person(), quote, reg[at][len("- %s " % fid):])
    F.write(os.path.join(b, "feature-ids.md"), reg)
    touched.append(os.path.join(b, "feature-ids.md"))
    lines = F.read(F.status_path(b, project)) or []
    _, rows = F.open_block(lines)
    picks = [(r, fid, "(feature removed)") for r in rows if fid in r.ids()]
    if picks:
        said += F.close_rows(b, project, lines, rows, picks, quote, fid, args + ["--no-commit"])
        touched += [F.status_path(b, project), os.path.join(b, "status", "closed", project + ".md"),
                    os.path.join(b, "test-queue", F.LIVE)]
    lines = F.read(path_of(b, project))
    if lines and not no_list(lines):
        e = find(lines, fid)
        if e is not None and e.ids == [fid]:
            del lines[e.start:e.end]
            said.append("  TEST LIST  %s: the line is off: %s" % (fid, e.what[:90]))
        elif e is not None:
            left = [i for i in e.ids if i != fid]
            lines[e.start:e.end] = block(left, e.what, e.look, e.brk, e.seen, e.done)
            said.append("  TEST LIST  %s is off a line that stays for %s: read it again, it may still speak of it: %s" % (
                fid, ", ".join(left), e.what[:90]))
        if fid not in skipped(lines):
            lines = put(lines, SKIP_HEAD[3:], ["- %s: removed from the project %s (\"%s\")" % (fid, stamp, quote)])
        F.write(path_of(b, project), lines)
        touched.append(path_of(b, project))
    F.save(b, [p for p in touched if os.path.isfile(p)], "Feature removed %s: %s (\"%s\")" % (project, fid, quote[:80]), args)
    print("\n".join(said + ["featureid: %s is out of %s" % (fid, project)]))
    for name in (os.path.join("status", project + ".md"), "FAULTS.md", "NEEDS-YOU.md", os.path.join("next", project + ".md")):
        n = sum(bool(re.search(r"\b%s\b" % re.escape(fid), l)) for l in F.read(os.path.join(b, name)) or [])
        if n:
            print("  STILL NAMED in %s (%d line(s)): take it out there too" % (name.replace(os.sep, "/"), n))
    return 0


def cmd_start(b, project, build, args):
    lines = F.read(path_of(b, project))
    if not lines or not entries(lines):
        print("shiptest: %s has no list to go down" % project)
        return 1
    gone = missing(b, project)
    if gone:
        print("shiptest: first %d feature(s) with no entry get theirs (`missing %s`): a list with holes is not a test" % (
            len(gone), project))
        return 1
    lines = [l for l in lines if not TESTING_RE.match(l)]
    lines = [re.sub(r"^- \[[xX]\] ", "- [ ] ", l) for l in lines]
    first = next(i for i, l in enumerate(lines) if l.startswith("## "))
    lines[first:first] = ["**The big test is on:** build %s, started %s" % (build, date.today().isoformat()), ""]
    store(b, project, lines, "Test list %s: the big test starts on %s" % (project, build), args)
    print("shiptest: %d entries to go down on %s" % (len(entries(lines)), build))
    return 0


def cmd_ready(b, project):
    u = unticked(b, project)
    if u is None:
        print("shiptest: %s has no test list" % project)
        return 1
    left, es, started = u
    gone = missing(b, project)
    if started and not left and es and not gone:
        print("shiptest: %s: all %d entries ticked on %s (started %s): ready" % (project, len(es), *started))
        return 0
    print("shiptest: %s: NOT ready: %s%d of %d entries not ticked%s" % (
        project, "" if started else "the big test was never started; ", len(left), len(es),
        "; %d feature(s) with no entry" % len(gone) if gone else ""))
    return 1


def main(argv):
    lanes_common.utf8_console()
    args = argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if not on():
        print("shiptest: the test list extra is off on this PC (`features.py on %s` switches it on)" % FEATURE)
        return 3
    b = F.board(args)
    if not b or not os.path.isdir(os.path.join(b, "status")):
        print("shiptest: no board (lanes.conf `board =`, or --board <path>)")
        return 2
    pos = [a for i, a in enumerate(args) if not a.startswith("--") and not (i and args[i - 1] in VALUE_ARGS)]
    cmd, n = pos[0] if pos else "", len(pos)
    if cmd == "missing":
        return cmd_missing(b, pos[1:], args)
    if n < 2:
        print(__doc__)
        return 2
    project = pos[1]
    if not os.path.isfile(F.status_path(b, project)):
        print("shiptest: no board file status/%s.md: use the project's own name" % project)
        return 2
    if cmd == "draft":
        return cmd_draft(b, project)
    if cmd == "list":
        return cmd_list(b, project, args)
    if cmd == "ready":
        return cmd_ready(b, project)
    if cmd == "fill" and n == 3:
        return F.in_turn(b, args, lambda: cmd_fill(b, project, pos[2], args))
    if cmd == "start" and n == 3:
        return F.in_turn(b, args, lambda: cmd_start(b, project, pos[2], args))
    if cmd in ("add", "seen", "skip", "tick", "fail") and n == 4:
        key, words = pos[2], pos[3]
        if cmd in ("add", "skip") and key != {"add": "new", "skip": "all"}[cmd] and not ID_LIST_RE.match(key):
            print("shiptest: every line carries its feature ID, like SH2-006 or SH2-006,SH2-112 (`add %s new ...` gives "
                  "it one)" % project)
            return 2
        work = {"add": lambda: cmd_add(b, project, key, words, args),
                "seen": lambda: cmd_seen(b, project, key, words, args),
                "skip": lambda: cmd_skip(b, project, key, words, args),
                "tick": lambda: cmd_tick(b, project, key, words, args),
                "fail": lambda: cmd_tick(b, project, key, words, args, good=False)}[cmd]
        if cmd == "fail":     # faults.py takes its own turn at the board
            return work()
        return F.in_turn(b, args, work)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
