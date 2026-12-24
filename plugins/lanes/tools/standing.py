#!/usr/bin/env python3
"""standing.py - the front page's "where it stands" sentence, copied onto the game's own page (F-556, 2026-12-23).

Asked for by Tefa, 2026-12-23, after a game's page had told the story of its first version for two weeks: "maybe
there is not really a way to link what has been done on all these games to github directly?" There is: the Keeper
already writes one sentence per game into the front page (the profile README beside `frontpage =`). This copies that
sentence into the README of the game's own repo, so it is written once and shows in both places.

    python standing.py sync [<repo> ...] [--dry]    copy each game's sentence onto its own page and push it (all games
                                                    when none is named). --dry: say what would change, change nothing
    python standing.py check                        what Out of Date says about the games' own pages (looks only)

WHAT IT DOES AND DOES NOT:
  * Only tables whose first column is called Game, Project or App, and only a row that has a repo to itself. Tools,
    themes and plugins keep their own pages.
  * It writes ONE marked line and nothing else: under the page's own "Where it stands" part when it has one (what a
    person wrote there stays), else in a new part above the first heading. Edit the front page's row, not the line.
  * A paused game's page is left alone when it says so itself; when it does not, it gets the line.
  * A sentence over LONGEST characters is not copied: that is an essay, and the front page should not carry it either.
  * It goes through a spare folder made from GitHub's newest state, never through a working copy: a session's branch
    and its unsaved files are not touched. The commit runs this PC's own git hooks (the privacy guard), and a refusal
    is a refusal. When somebody pushed in between, it is built again on top of theirs; nothing is ever forced.

Run by `keeper.py round --mark`, so no Keeper round can forget it, and by hand after /lanes:od. Settings in lanes.conf:
standing (the extra, features.py; it pushes to GitHub, so it is asked, never switched on by itself), standing_skip =
<repo> (repeatable), and the ones Out of Date uses: texts, texts_owner, frontpage. Tests: tests/standing_test.py.
"""
import collections
import concurrent.futures
import datetime
import os
import re
import shutil
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import gu  # noqa: E402
import gu_texts  # noqa: E402
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)
import lanes_common  # noqa: E402

LONGEST = 700            # characters: longer than this is not one sentence any more
STALE_DAYS = 14          # a page's own dated part this much older than the work is worth a look
AT_ONCE = 8              # clones fetched side by side (60 repos one after another took over 4 minutes)
GIT_TIMEOUT_S = 90
TRIES = 3                # a push that lost the race is built again on the newest state
MOST_LINES_GONE = 4      # the old marked line; a commit that takes away more than that is not ours to make
PAGE, INNER_PAGE = "README.md", "mod/README.md"
FIRST_COLUMNS = ("game", "project", "app")
COLUMN = "where it stands"
MARK_START = "<!-- where it stands: copied by Lanes from the front page's row; change the row, not this line -->"
MARK_END = "<!-- /where it stands -->"

PART_RE = re.compile(r"^\s{0,3}(#{1,6}\s+)?(\*\*)?where it stands\b", re.I)
PLAIN_TITLE_RE = re.compile(r"^\s{0,3}(\*\*)?where it stands\s*(\([^)]*\))?\s*:?(\*\*)?\s*$", re.I)
DATED_RE = re.compile(r"(?:where it stands|\bstatus|\bupdated)[^\n]{0,12}?(\d{4}-\d\d-\d\d)", re.I)
PAUSED_RE = re.compile(r"⏸|\bpaused\b", re.I)
HEADING_RE = re.compile(r"^#{2,6}\s")
FENCE_RE = re.compile(r"^\s{0,3}(```|~~~)")
ICON_RE = re.compile(r"^[^\w(\"'“*`\[]+")

Row = collections.namedtuple("Row", "repo sentence date paused")


# ---- the front page's rows ---------------------------------------------------------------------------------------

def cells_of(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def rows(text, owner, now):
    """[Row] of the front page's game tables, one per repo; a repo with several rows, or with a row for a folder in
    it, has no one sentence that stands for it and is left out"""
    link = re.compile(r"\]\(https://github\.com/" + re.escape(owner) + r"/([\w.-]+)(/[^)]*)?\)", re.I)
    found, times, column = [], collections.Counter(), None
    for line in text.splitlines():
        if not line.startswith("|"):
            column = None
            continue
        cells = cells_of(line)
        low = [c.lower() for c in cells]
        if COLUMN in low:
            column = low.index(COLUMN) if low[0] in FIRST_COLUMNS else None
            continue
        m = link.search(cells[-1])
        if not m:
            continue
        times[m.group(1).lower()] += 1
        mmdd = next((c for c in cells if re.fullmatch(r"\d\d-\d\d", c)), None)
        when = gu_texts.row_date(mmdd, now) if mmdd else None
        if column is None or column >= len(cells) or m.group(2) or not when:
            continue
        said = cells[column]
        found.append(Row(m.group(1), ICON_RE.sub("", said).strip(), when, bool(PAUSED_RE.search(said))))
    return [r for r in found if times[r.repo.lower()] == 1 and r.sentence]


# ---- the page ----------------------------------------------------------------------------------------------------

def block(row):
    said = (f"**⏸️ {row.sentence.rstrip('.')} ({row.date})**" if row.paused
            else f"**Newest ({row.date}):** {row.sentence}")
    return [MARK_START, said, MARK_END]


def top_of(text):
    """the page before its first real heading below the title"""
    out, fenced = [], False
    for line in text.splitlines():
        fenced ^= bool(FENCE_RE.match(line))
        if not fenced and HEADING_RE.match(line):
            break
        out.append(line)
    return "\n".join(out)


def without_block(lines):
    """the lines with our marked line (and one empty line after it) taken out, and where it was"""
    if MARK_START not in lines or MARK_END not in lines[lines.index(MARK_START):]:
        return lines, None
    a = lines.index(MARK_START)
    b = lines.index(MARK_END, a)
    return lines[:a] + lines[b + 2 if b + 1 < len(lines) and not lines[b + 1].strip() else b + 1:], a


def place(lines):
    """(line number to put it at, the lines to put before it) for a page that has no marked line yet"""
    fenced, first_heading = False, None
    for n, line in enumerate(lines):
        fenced ^= bool(FENCE_RE.match(line))
        if fenced:
            continue
        if first_heading is None and HEADING_RE.match(line):
            first_heading = n
        if not PART_RE.match(line):
            continue
        n += 1
        if not (line.lstrip().startswith("#") or PLAIN_TITLE_RE.match(line)):
            while n < len(lines) and lines[n].strip():       # a paragraph that opens with the words: after it
                n += 1
        while n < len(lines) and not lines[n].strip():
            n += 1
        return n, [] if n and not lines[n - 1].strip() else [""]
    at = first_heading if first_heading is not None else after_intro(lines)
    return at, ([] if at and not lines[at - 1].strip() else [""]) + ["## Where it stands", ""]


def after_intro(lines):
    """the line after the title and the first paragraph: where a page without headings has room for it (at the end
    it sat under the credits)"""
    n = 0
    for _ in ("the title", "the first paragraph"):
        while n < len(lines) and not lines[n].strip():
            n += 1
        while n < len(lines) and lines[n].strip():
            n += 1
    while n < len(lines) and not lines[n].strip():
        n += 1
    return n


def updated(text, row):
    """the page with the row's sentence on it; the same text when nothing needs changing"""
    crlf = "\r\n" in text
    lines = text.replace("\r\n", "\n").split("\n")
    bare, was_at = without_block(lines)
    if row.paused and PAUSED_RE.search(top_of("\n".join(bare))):
        lines = bare
    else:
        at, before = (was_at, []) if was_at is not None else place(bare)
        lines = bare[:at] + before + block(row) + [""] + bare[at:]
    out = "\n".join(lines)
    return out.replace("\n", "\r\n") if crlf else out


# ---- git, through a spare folder ---------------------------------------------------------------------------------

def git(folder, *args):
    r = hidden.run(["git", "-c", "core.autocrlf=false", "-C", folder, *args], capture_output=True, timeout=GIT_TIMEOUT_S)
    return r.returncode, r.stdout, (r.stderr or b"").decode("utf-8", "replace").strip()


def branch_of(clone):
    rc, out, _ = git(clone, "rev-parse", "--abbrev-ref", "origin/HEAD")
    name = out.decode("utf-8", "replace").strip()
    if rc == 0 and name.startswith("origin/") and name != "origin/HEAD":
        return name[len("origin/"):]
    return next((b for b in ("main", "master") if git(clone, "rev-parse", "-q", "--verify", "origin/" + b)[0] == 0), None)


def page_on_github(clone, branch, rel=PAGE):
    rc, out, _ = git(clone, "show", f"origin/{branch}:{rel}")
    return out.decode("utf-8") if rc == 0 else None


def commit_page(clone, branch, text, row):
    """one commit with the page changed, made in a spare folder on GitHub's newest state and pushed. ('', '') when it
    landed, ('again', why) when somebody else pushed first, ('refused', why) otherwise."""
    spare = tempfile.mkdtemp(prefix="lanes-standing-")
    folder = os.path.join(spare, "page")
    try:
        rc, _, err = git(clone, "worktree", "add", "-q", "--no-checkout", "--detach", folder, f"origin/{branch}")
        if rc:
            return "refused", err
        git(folder, "reset", "-q")                          # the list of files, without copying one of them out
        with open(os.path.join(folder, PAGE), "wb") as f:
            f.write(text.encode("utf-8"))
        git(folder, "add", "--", PAGE)
        _, stat, _ = git(folder, "diff", "--cached", "--numstat")
        changed = [s.split("\t") for s in stat.decode("utf-8", "replace").splitlines()]
        if [c[2] for c in changed] != [PAGE] or int(changed[0][1]) > MOST_LINES_GONE:
            return "refused", "the change would be bigger than the one line: %s" % changed[:3]
        rc, out, err = git(folder, "commit", "-q", "-m", f"README: where it stands, from the front page ({row.date})",
                           "-m", f"Lane: /lanes:keeper {row.repo}")
        if rc:
            return "refused", (err or out.decode("utf-8", "replace")).strip()
        rc, _, err = git(folder, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        if rc:
            return ("again" if re.search(r"fetch first|non-fast-forward|cannot lock ref|stale info", err) else "refused"), err
        return "", ""
    finally:
        git(clone, "worktree", "remove", "--force", folder)
        shutil.rmtree(spare, ignore_errors=True)


def short(why):
    return " / ".join(l.strip() for l in why.splitlines() if l.strip())[:200]


def bring_level(row, clone, dry):
    """what happened to one game's page, in a few words"""
    if len(row.sentence) > LONGEST:
        return f"not copied: the front page's sentence is {len(row.sentence)} characters, {LONGEST} is the most"
    for _ in range(TRIES):
        rc, _, err = git(clone, "fetch", "-q", "--no-write-fetch-head", "origin")
        if rc:
            return "refused: GitHub could not be read: " + short(err)
        branch = branch_of(clone)
        text = page_on_github(clone, branch) if branch else None
        if text is None:
            return "no README.md on GitHub"
        new = updated(text, row)
        if new == text:
            return "level"
        if dry:
            return "would be changed"
        what, why = commit_page(clone, branch, new, row)
        if not what:
            return "changed"
        if what == "refused":
            return "refused: " + short(why)
    return "refused: somebody else kept pushing; run it again"


# ---- all of them -------------------------------------------------------------------------------------------------

def front_rows(owner, now):
    page = next((p for p in gu.summary_pages() if p.endswith(".md")), None)      # fetched there first
    return rows(gu_texts.page_text(page), owner, now) if page else []


def setting():
    """(rows to look at, {repo: clone}) from lanes.conf"""
    owner = gu.texts_owner()
    skip = {s.lower() for s in gu.conf_values("standing_skip")}
    todo = [r for r in front_rows(owner, gu.today()) if r.repo.lower() not in skip]
    return todo, gu_texts.clones_by_name(gu.texts_roots(), owner)


def sync(names, today=None, dry=False):
    """[(repo, what happened)] for every game (or the named ones)"""
    if today:
        os.environ["LANES_GU_TODAY"] = today.isoformat()
    todo, clones = setting()
    if names:
        todo = [r for r in todo if r.repo.lower() in {n.lower() for n in names}]

    def one(row):
        clone = clones.get(row.repo.lower())
        if not clone:
            return row.repo, "no copy of it on this PC"
        try:
            return row.repo, bring_level(row, clone, dry)
        except Exception as e:  # noqa: BLE001 - one page's trouble never stops the others
            return row.repo, "refused: " + short(str(e))
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(one, todo))


# ---- what Out of Date says ---------------------------------------------------------------------------------------

def flags(row, clone, now, copied):
    """what is old on a game's own pages. `copied`: the extra is on, so the sentence should be there word for word"""
    out = []
    ref, page = gu_texts.front_page(clone, PAGE)
    if page is None:
        return [f"{PAGE} is not there"]
    _, inner = gu_texts.front_page(clone, INNER_PAGE)
    if row.paused:
        return [f"{name} does not say the game is paused; the front page does"
                for name, text in ((PAGE, page), (INNER_PAGE, inner)) if text and not PAUSED_RE.search(top_of(text))]
    dated = [datetime.date.fromisoformat(d) for d in DATED_RE.findall("\n".join(
        without_block(page.replace("\r\n", "\n").split("\n"))[0]))]
    if dated and (now - max(dated)).days >= STALE_DAYS:
        work = gu_texts.work_since(clone, "", max(dated))
        if len(work) >= gu_texts.ROW_STALE_COMMITS:
            out.append(f"{PAGE} says where it stands as of {max(dated)}, and {len(work)} commits of work landed since")
    if len(row.sentence) > LONGEST:
        out.append(f"the front page's sentence about it is {len(row.sentence)} characters long; {LONGEST} is the most")
    elif MARK_START in page:
        if copied and "\n".join(block(row)) not in page.replace("\r\n", "\n"):
            out.append(f"{PAGE}'s newest line is behind the front page (standing.py sync {row.repo})")
    elif copied:
        out.append(f"{PAGE} does not carry the front page's sentence yet (standing.py sync {row.repo})")
    elif not dated and not any(PART_RE.match(l) for l in page.splitlines()):
        out.append(f"{PAGE} never says where the game stands")
    return out


def check(fetch=False):
    """{repo: [flags]} for every game on the front page. Out of Date has fetched every copy already; on its own the
    check does it (`fetch`)"""
    import features
    todo, clones = setting()
    if fetch:
        with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
            list(pool.map(lambda c: git(c, "fetch", "-q", "--no-write-fetch-head", "origin"), [clones[r.repo.lower()] for r in todo if r.repo.lower() in clones]))
    copied = features.is_on("standing")
    out = {}
    for row in todo:
        clone = clones.get(row.repo.lower())
        found = flags(row, clone, gu.today(), copied) if clone else []
        if found:
            out[row.repo] = found
    return out


def main(argv):
    lanes_common.utf8_console()
    if argv and argv[0] == "sync":
        done = sync([a for a in argv[1:] if not a.startswith("-")], dry="--dry" in argv)
        level = sum(1 for _, what in done if what == "level")
        for name, what in done:
            if what != "level":
                print(f"   {name}: {what}")
        print(f"where it stands: {len(done)} game page(s) looked at, {level} already level with the front page")
        return 1 if any(what.startswith("refused") for _, what in done) else 0
    if argv and argv[0] == "check":
        found = check(fetch=True)
        for name, what in found.items():
            for f in what:
                print(f"   {name}: {f}")
        print(f"where it stands: {len(found)} game page(s) worth a look")
        return 0
    print(__doc__)
    return 0 if not argv or argv[0] in ("-h", "--help") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
