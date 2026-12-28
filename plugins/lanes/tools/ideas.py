#!/usr/bin/env python3
"""ideas.py - the ideas inbox: catch every idea, file it, and put it in front of the project it is for.

    ideas.py check                          session-start check: prints a notice ONLY when ideas wait
    ideas.py waiting                        print the unfiled lines in DUMP.md, verbatim
    ideas.py issues                         print the open issues on the ideas repo (the second channel)
    ideas.py clear --from inbox/<file>.md   remove from DUMP.md exactly the lines that file holds
    ideas.py sync  [--commit] [repo ...]    copy undecided ideas into <repo>/ideas/fresh/
    ideas.py list  <repo>                   numbered list of a project's fresh ideas
    ideas.py pick  <repo> <n,n,...|none>    keep those numbers, drop the rest, log the decision
    ideas.py done  <repo> <file-stem>       move a chosen idea to ideas/done/ once it is built

HOW IT FITS TOGETHER (0.23.0)
  The person writes ideas as they come - a line in DUMP.md typed on a phone, or an issue - in the form
  `[project; part] the idea`. Filing them needs judgement (which page, which heading, how feasible), so
  a SESSION files them, by the /lanes:ideas command. This tool does every part that needs no judgement:
  it notices that something is waiting (the session-start hook runs `check`), prints it word for word,
  clears DUMP.md safely once the words are saved, and later copies filed ideas into each project's own
  repo so the next session on that project opens with them as a numbered list.

THE SAFETY RULE IN `clear`
  A line leaves DUMP.md only if the same line is already in an inbox/ file. So clearing can never lose an
  idea: either it was copied verbatim first, or it stays where it is. A line typed on the phone WHILE a
  session is filing is not in that inbox file, so it survives the clear - the same reason inboxes are
  drained by explicit list and never by pattern (PROTOCOL.md section 2).

WHERE THINGS ARE (lanes.conf, then environment, then flags)
  ideas       = the ideas repo clone            ($LANES_IDEAS, --ideas)
  root        = the folder holding your clones  ($LANES_ROOT,  --root)
  board       = the board repo                  ($LANES_BOARD)       - used to expand `*` in repos.tsv
  ideas_skip  = projects never offered ideas, space-separated (frozen or archived repos)
  display_name= who "chosen by" names           (see display-name.py)

  The ideas repo holds: DUMP.md, inbox/ (verbatim, never edited), pages/ (or games/) with one
  <page>.md per project, decisions.md, and repos.tsv saying which project repo each page feeds.
  template-ideas/ in the plugin is a ready-made one.

Read-only except: `clear` edits DUMP.md, `sync` writes <repo>/ideas/, `pick`/`done` write ideas/ and
decisions.md. Only `sync --commit` commits. Every other write is left for the session to commit.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import gitsave  # noqa: E402
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

# ---- settings (named numbers, one place) --------------------------------------------------------
MARKER = "<!-- write below this line -->"   # DUMP.md: everything below this is waiting to be filed
TAG_LOOKAHEAD_LINES = 4                     # an idea's tag line sits within this many lines of its heading
MAX_ISSUES = 50                             # open issues read per check
TAG_PREVIEW_CHARS = 150                     # how much of a tag line `list` prints
IDEAS_DIR, FRESH, CHOSEN, DONE, DECIDED = "ideas", "fresh", "chosen", "done", "decided.md"
PAGE_DIR_NAMES = ("pages", "games")         # the first that exists in the ideas repo is used
SHARED_PAGE_NOTE = "  (every-project reminder, not new)"
PAUSED_RE = re.compile(r"^[ \t]*\u23f8\ufe0f?[ \t]*\*\*PAUSED", re.M)  # a line starting "⏸️ **PAUSED"
TODAY = datetime.date.today().isoformat()

README = """# Ideas for this project

Filled automatically from the ideas repo by the lanes plugin (`tools/ideas.py sync`). At the start of
every session on this project the session shows `fresh/` as a numbered list; the answer is the numbers
to keep.

| Folder | Holds |
| --- | --- |
| `fresh/` | ideas nobody has decided on yet |
| `chosen/` | ideas that were picked; they become board rows when work on them starts |
| `done/` | chosen ideas that have been built |
| `decided.md` | one line per decision, so a dropped idea is never offered again |

A dropped idea is deleted here but never lost: the original words stay in the ideas repo's `inbox/`.
"""


# ---- config -------------------------------------------------------------------------------------
def conf_candidates():
    if os.environ.get("LANES_CONFIG"):
        return [os.environ["LANES_CONFIG"]]
    return [os.path.expanduser("~/.claude/lanes.conf"), os.path.expanduser("~/.config/lanes/lanes.conf")]


def conf_get(key):
    pat = re.compile(r"^\s*" + re.escape(key) + r"\s*=\s*(.*?)\s*(?:\s#.*)?$")
    for path in conf_candidates():
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = pat.match(line.rstrip("\r\n"))
                if m and not line.lstrip().startswith("#"):
                    return m.group(1).strip().strip('"').strip("'")
    return ""


def setting(flag_value, env, key):
    return flag_value or os.environ.get(env, "") or conf_get(key)


def display_name():
    return conf_get("display_name") or "User"


# ---- small helpers ------------------------------------------------------------------------------
def slug(text):
    text = re.sub(r"[`*~_]", "", text).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:70].rstrip("-")


def read(p):
    return p.read_text(encoding="utf-8")


def write(p, text):
    p.write_text(text, encoding="utf-8", newline="\n")


def pages_dir(ideas):
    override = conf_get("ideas_pages")
    if override:
        return ideas / override
    for name in PAGE_DIR_NAMES:
        if (ideas / name).is_dir():
            return ideas / name
    return ideas / PAGE_DIR_NAMES[0]


def web_url(ideas):
    """https URL of the ideas repo if it is on GitHub, else ''."""
    try:
        url = hidden.run(["git", "-C", str(ideas), "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    return f"https://github.com/{m.group(1)}" if m else ""


def gh_repo(ideas):
    u = web_url(ideas)
    return u.split("github.com/", 1)[1] if u else ""


# ---- DUMP.md ------------------------------------------------------------------------------------
def dump_split(dump_text):
    """(head, waiting_lines). head ends with the marker line. With no marker, the whole file is
    'waiting' only for bracket lines - a false alarm is recoverable, a missed idea is not."""
    lines = dump_text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == MARKER:
            return lines[:i + 1], lines[i + 1:]
    return None, [l for l in lines if re.match(r"^\s*\[[^\]]+\]", l)]


def is_idea_line(line):
    s = line.strip()
    return bool(s) and not s.startswith("<!--")


def waiting_lines(ideas):
    dump = ideas / "DUMP.md"
    if not dump.is_file():
        return []
    return [l for l in dump_split(read(dump))[1] if is_idea_line(l)]


def open_issues(ideas):
    repo = gh_repo(ideas)
    if not repo:
        return []
    try:
        out = hidden.run(["gh", "issue", "list", "--repo", repo, "--state", "open", "--limit",
                              str(MAX_ISSUES), "--json", "number,title"],
                             capture_output=True, text=True, timeout=20)
        return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


STALE_GIT_LOCK_S = 3600
HOLD_WAIT_S = 5                 # another window saving there: read the copy as it is rather than wait
PULL_TIMEOUT_S = 20             # the start-up hook that runs this gets 30 s


def cmd_check(a, ctx):
    """Silent unless something waits. Never fails: a hook that errors gets switched off."""
    ideas = ctx["ideas"]
    if not ideas or not (ideas / ".git").exists():
        return
    # 0.103.0 (Run 5 A5): a pull cut off half-way left a lock file, every later pull failed, and this check stayed
    # silent for 21 h, so phone ideas sat unseen. A lock file over an hour old is left over (no git step takes that
    # long): it goes. A pull that still fails is said, never silent.
    import time
    for lock in list((ideas / ".git").glob("*.lock")) + list((ideas / ".git" / "refs").rglob("*.lock")):
        try:
            if time.time() - lock.stat().st_mtime > STALE_GIT_LOCK_S:
                lock.unlink()
                print(f"IDEAS CHECK: removed a left-over git lock file ({lock.name}) from the ideas repo copy; "
                      "a download had been cut off half-way.")
        except OSError:
            pass
    # an ideas repo kept on this PC only (no branch on GitHub to follow) has nothing to download: no warning
    up = hidden.run(["git", "-C", str(ideas), "rev-parse", "--abbrev-ref", "@{u}"], capture_output=True, text=True)
    try:
        if up.returncode != 0:
            raise FileNotFoundError
        r = hidden.run(["git", "-C", str(ideas), "pull", "--ff-only", "--quiet"],
                           capture_output=True, text=True, timeout=PULL_TIMEOUT_S)
        failed = r.returncode != 0
        errs = (r.stderr or "").strip().splitlines()
        why = (next((l for l in errs if l.lower().startswith(("fatal", "error"))), errs[0] if errs else "no reason given")
               .replace("fatal: ", "").replace("error: ", ""))[:160]
    except subprocess.TimeoutExpired:
        failed, why = True, "it took longer than %d s" % PULL_TIMEOUT_S
    except FileNotFoundError:
        failed, why = False, ""
    if failed:
        print("IDEAS CHECK: could NOT download the ideas repo (%s), so ideas typed on the phone since the last "
              "download may be waiting unseen. Say so in one line; run /lanes:ideas when it downloads again." % why)
    n_dump, n_iss = len(waiting_lines(ideas)), (0 if a.no_issues else len(open_issues(ideas)))
    if not n_dump and not n_iss:
        return
    parts = ([f"{n_dump} line(s) in DUMP.md"] if n_dump else []) + ([f"{n_iss} open issue(s)"] if n_iss else [])
    print(f"UNFILED IDEAS WAITING in the ideas repo: {', '.join(parts)}.")
    print("""These are the person's own words, and filing them is what stops an idea being lost.
FILE THEM FIRST, before the rest of this session's work, by following /lanes:ideas - unless the
person has asked for something time-critical, in which case do that first and file straight after.
Say in one plain line at the start that you are filing them. Filing is clerical work: it needs no
stronger model than the one running. Never settle or drop an idea yourself - only the person does.""")


def cmd_waiting(a, ctx):
    lines = waiting_lines(ctx["ideas"])
    if not lines:
        print("DUMP.md: nothing waiting.")
        return
    print(f"DUMP.md: {len(lines)} line(s) waiting, verbatim:")
    for line in lines:
        print(line)


def cmd_issues(a, ctx):
    iss = open_issues(ctx["ideas"])
    if not iss:
        print("no open issues (or no GitHub access from here).")
    for i in iss:
        print(f"#{i['number']}\t{i['title']}")


def cmd_clear(a, ctx):
    ideas = ctx["ideas"]
    src = Path(a.src)
    if not src.is_absolute():
        src = ideas / src
    if not src.is_file() or src.parent.name != "inbox":
        sys.exit(f"ideas.py: --from must be a file in the ideas repo's inbox/ folder, got {src}")
    saved = {l.strip() for l in read(src).splitlines() if l.strip()}
    dump = ideas / "DUMP.md"
    head, rest = dump_split(read(dump))
    if head is None:
        sys.exit("ideas.py: DUMP.md has no '" + MARKER + "' line; clear it by hand, carefully")
    kept, cleared = [], 0
    for line in rest:
        if is_idea_line(line) and line.strip() in saved:
            cleared += 1
        else:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    write(dump, "\n".join(head + [""] + kept).rstrip("\n") + "\n")
    left = [l for l in kept if is_idea_line(l)]
    print(f"DUMP.md: cleared {cleared} line(s) saved in {src.name}; {len(left)} still waiting.")
    for line in left:
        print(f"  still waiting: {line}")


# ---- pages and repos.tsv ------------------------------------------------------------------------
def read_map(ideas):
    out, f = {}, ideas / "repos.tsv"
    if not f.is_file():
        return out
    for line in read(f).splitlines():
        if line.strip() and not line.startswith("#") and "\t" in line:
            page, repos = line.split("\t", 1)
            out[page.strip()] = [] if repos.strip() == "-" else repos.split()
    return out


def parse_page(path):
    """The ideas on one page, in page order: a '### ' heading followed within a few lines by a
    tag line starting with '`['. A heading with no tag line is a sub-heading, not an idea."""
    lines = read(path).splitlines()
    ideas = []
    for i, line in enumerate(lines):
        if not line.startswith("### "):
            continue
        tags = next((l for l in lines[i + 1:i + 1 + TAG_LOOKAHEAD_LINES] if l.startswith("`[")), None)
        if tags is None:
            continue
        end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith(("### ", "## "))), len(lines))
        ideas.append({"title": re.sub(r"~~", "", line[4:]).strip(), "tags": tags,
                      "body": "\n".join(lines[i + 1:end]).strip(),
                      "decided": bool(re.match(r"`\[(settled|killed)\]`", tags)),
                      "killed": tags.startswith("`[killed]`")})
    return ideas


def killed_stems(ideas):
    """the names of every idea a page calls killed (0.138.1, F-522): a copy that waits in a project is not offered"""
    out = set()
    if ideas and pages_dir(ideas).is_dir():
        for pf in pages_dir(ideas).glob("*.md"):
            out |= {f"{pf.stem}--{slug(i['title'])}" for i in parse_page(pf) if i["killed"]}
    return out


def is_paused(board, repo):
    f = board / "status" / f"{repo}.md" if board else None
    return bool(f and f.is_file() and PAUSED_RE.search(read(f)))


def every_active_project(ctx):
    """`*` in repos.tsv: every project with a board file, a clone in the root, and no pause line."""
    board, root = ctx["board"], ctx["root"]
    if not board or not (board / "status").is_dir():
        return []
    skip = set(conf_get("ideas_skip").split())
    repos = sorted(p.stem for p in (board / "status").glob("*.md"))
    return [r for r in repos if r not in skip and (root / r).is_dir() and not is_paused(board, r)]


# ---- the project side ---------------------------------------------------------------------------
def decided_ids(d):
    f = d / DECIDED
    return set(re.findall(r"`([^`]+)`", read(f))) if f.is_file() else set()


def known_ids(d):
    ids = decided_ids(d)
    for sub in (FRESH, CHOSEN, DONE):
        if (d / sub).is_dir():
            ids |= {p.stem for p in (d / sub).glob("*.md")}
    return ids


def fresh_list(d, ideas=None):
    files = list((d / FRESH).glob("*.md")) if (d / FRESH).is_dir() else []
    if files and ideas:
        dead = killed_stems(ideas)
        files = [p for p in files if p.stem not in dead]

    def order(p):
        m = re.search(r"^Order: (\d+)", read(p), re.M)
        return (int(m.group(1)) if m else 10 ** 9, p.stem)
    return sorted(files, key=order)


def hands_over():
    """0.113.3: with the Keeper extra on, the PC that builds never uploads a project, it hands it over (two-PC rule).
    `sync --commit` pushed condemned-2-vr straight from the Developer PC on 2026-11-12. True on the side that builds:
    keeper_role = developer on two PCs, or one PC (keeper_mode = this_pc), where the hand-over uploads in the
    background. The Keeper PC itself, and a PC without the extra, still push."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import features
        if not features.is_on("keeper"):
            return False
    except Exception:  # noqa: BLE001 - features.py missing: the extra is off
        return False
    if (conf_get("keeper_mode") or "other_pc").lower() == "this_pc":
        return True
    return (conf_get("keeper_role") or "developer").lower() == "developer"


def git_commit(repo_path, msg):
    g = ["git", "-C", str(repo_path)]
    hidden.run(g + ["add", "--", IDEAS_DIR], check=True)
    # 0.141.1 (F-627): the ideas folder by name, or what another window had staged here was committed and uploaded with it
    if hidden.run(g + ["diff", "--cached", "--quiet", "--", IDEAS_DIR]).returncode == 0:
        return
    c = hidden.run(g + ["commit", "-q", "-m", f"{msg}\n\nLane: ideas", "--", IDEAS_DIR], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
    if c.returncode != 0:
        print(f"  NOT SAVED {repo_path.name} ({((c.stderr + c.stdout).strip().splitlines() or ['git commit failed'])[-1][:160]})")
        return
    if hands_over():
        parcel = os.path.join(os.path.dirname(os.path.abspath(__file__)), "parcel.py")
        r = hidden.run([sys.executable, parcel, "send", repo_path.name], capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           env=dict(os.environ, PARCEL_ROOT=str(repo_path.parent)))
        said = (r.stdout + r.stderr).strip().splitlines()
        print(f"  {'handed over' if r.returncode == 0 else 'HAND-OVER FAILED'} {repo_path.name}"
              + (f" ({said[-1]})" if said and r.returncode else ""))
        return
    with gitsave.hold(str(repo_path)):               # 0.135.2 (F-071): never leaves the copy half way through a rebase
        ok = not gitsave.send(str(repo_path))
    print(f"  {'pushed' if ok else 'PUSH FAILED'} {repo_path.name}"
          + ("" if ok else " (the copy is left as it was before the download; its new step waits for the next save)"))


def pull_project(repo_path):
    """0.135.2 (F-071, 2026-11-13): sync wrote fresh ideas into a copy six steps behind GitHub, where another PC had
    already filed them; the push's rebase then clashed. The project copy is brought level first (quietly; a copy that
    cannot be brought level is read as it is)."""
    g = ["git", "-C", str(repo_path)]
    if os.environ.get("LANES_IDEAS_NO_PULL") or not (repo_path / ".git").exists():
        return
    try:
        if hidden.run(g + ["rev-parse", "--abbrev-ref", "@{u}"], capture_output=True, text=True).returncode != 0:
            return
        with gitsave.hold(str(repo_path), wait_s=HOLD_WAIT_S):
            if not gitsave.rebase_open(str(repo_path)):
                gitsave.level(str(repo_path), timeout=PULL_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        pass


def pull_ideas(ideas):
    """Bring the ideas copy up to GitHub before reading it (0.107.0). `sync` and `list` read the copy named by
    `ideas =`, which on a PC may be a second clone that no session works in: an idea filed and pushed from another
    copy was then reported as "nothing new" and never reached the project's list (home PC, 2026-11-08, two ideas).
    Quiet when it works or when the copy follows nothing on GitHub; one line when the download fails."""
    if not ideas or not (ideas / ".git").exists() or os.environ.get("LANES_IDEAS_NO_PULL"):
        return
    try:
        if hidden.run(["git", "-C", str(ideas), "rev-parse", "--abbrev-ref", "@{u}"],
                          capture_output=True, text=True).returncode != 0:
            if hidden.run(["git", "-C", str(ideas), "remote"], capture_output=True, text=True).stdout.strip():
                print("ideas.py: the ideas copy follows no branch on GitHub, so it is read as it is on this PC "
                      "(F-098: an idea filed elsewhere may be missing)")
            return
        r = hidden.run(["git", "-C", str(ideas), "pull", "--ff-only", "--quiet"],
                           capture_output=True, text=True, timeout=PULL_TIMEOUT_S)
        ok = r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        print("ideas.py: could not download the ideas repo first, so this reads the copy as it was on this PC "
              "(an idea filed elsewhere since may be missing).")


def _killed_by_page(ideas):
    return {pf.stem: [(f"{pf.stem}--{slug(i['title'])}", i["title"]) for i in parse_page(pf) if i["killed"]]
            for pf in pages_dir(ideas).glob("*.md")} if pages_dir(ideas).is_dir() else {}


def note_decided(d, lines):
    with open(d / DECIDED, "a", encoding="utf-8", newline="\n") as f:
        if f.tell() == 0:
            f.write("# Decisions on this project's ideas\n\nOne line per idea, so nothing is offered twice.\n\n")
        f.write("\n".join(lines) + "\n")


def left_unsaved(repo_path):
    """an earlier filing was cut off here: its changes in the ideas folder stand in no saved step (F-677)"""
    if not (repo_path / ".git").exists() or not (repo_path / IDEAS_DIR).is_dir():
        return False
    try:
        r = hidden.run(["git", "-C", str(repo_path), "status", "--porcelain", "--", IDEAS_DIR], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=PULL_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and bool(r.stdout.strip())


def sync_one(a, repo_path, ideas_for_it, dead):
    """One project's share of a sync, saved before the next project is touched. F-677 (2026-12-26): every project was
    changed first and saved at the very end, so a run that was cut off left 25 projects with changes in no saved step.
    F-522 (2026-12-23): the copy of an idea that is killed on its page goes, with a line in decided.md, so it is never
    copied again. True when there was something to do."""
    d, repo = repo_path / IDEAS_DIR, repo_path.name

    def news():
        known = known_ids(d)
        return [x for x in ideas_for_it if x["stem"] not in known]

    def killed():
        return [f for f in sorted((d / FRESH).glob("*.md")) if f.stem in dead] if (d / FRESH).is_dir() else []

    left = a.commit and left_unsaved(repo_path)
    if not left and not news() and not killed():
        return False
    if a.commit:
        pull_project(repo_path)          # 0.135.2 (F-071): what another PC filed meanwhile is known after this
    new, gone = news(), killed()
    for f in gone:
        f.unlink()
        note_decided(d, [f"- {TODAY} killed `{f.stem}` - {dead[f.stem]} (the ideas page says killed)"])
    for x in new:
        (d / FRESH).mkdir(parents=True, exist_ok=True)
        if not (d / "README.md").is_file():
            write(d / "README.md", README)
        write(d / FRESH / f"{x['stem']}.md",
              f"# {x['title']}\n\nOrder: {x['order']}\nFrom: the ideas repo, {x['where']}, copied {TODAY}\n"
              + ("Shared: yes\n" if x["shared"] else "") + f"\n{x['body']}\n")
    if new:
        print(f"{repo}: {len(new)} new idea(s) -> ideas/fresh/", flush=True)
    if gone:
        print(f"{repo}: {len(gone)} killed idea(s) taken off its list: {'; '.join(dead[f.stem] for f in gone)}", flush=True)
    if left:
        print(f"{repo}: changes an earlier filing left unsaved are saved now", flush=True)
    if a.commit and (new or gone or left):
        git_commit(repo_path, "ideas: " + ", ".join(
            ([f"{len(new)} fresh from the ideas repo"] if new else [])
            + ([f"{len(gone)} killed idea(s) taken off the list"] if gone else [])
            + (["what an earlier filing left unsaved"] if left else [])))
    return bool(new or gone or left)


def cmd_sync(a, ctx):
    ideas, root = ctx["ideas"], ctx["root"]
    pull_ideas(ideas)
    pdir, url = pages_dir(ideas), web_url(ideas)
    wanted, todo, everyone = set(a.repos), {}, None
    for page_no, (page, targets) in enumerate(read_map(ideas).items()):
        pf = pdir / f"{page}.md"
        if not targets or not pf.is_file():
            continue
        shared = targets == ["*"]
        if shared:
            everyone = everyone if everyone is not None else every_active_project(ctx)
            targets = everyone
        where = f"`{pf.parent.name}/{page}.md`" + (f" (<{url}/blob/main/{pf.parent.name}/{page}.md>)" if url else "")
        for n, idea in enumerate(parse_page(pf)):
            if idea["decided"]:
                continue
            one = {"stem": f"{page}--{slug(idea['title'])}", "title": idea["title"], "body": idea["body"],
                   "order": page_no * 1000 + n, "where": where, "shared": shared}
            for repo in targets:
                todo.setdefault(repo, []).append(one)
    dead = {stem: title for titles in _killed_by_page(ideas).values() for stem, title in titles}
    has_dead = {f.parents[2].name for f in root.glob(f"*/{IDEAS_DIR}/{FRESH}/*.md") if f.stem in dead}
    did = False
    for repo in sorted(set(todo) | has_dead | wanted):
        if (wanted and repo not in wanted) or not (root / repo).is_dir():
            continue
        did = sync_one(a, root / repo, todo.get(repo, []), dead) or did
    if not did:
        print("ideas.py sync: nothing new")
    elif not a.commit:
        print("ideas.py sync: written, NOT saved: the same with --commit saves it")


def cmd_list(a, ctx):
    d = ctx["root"] / a.repo / IDEAS_DIR
    files = fresh_list(d, ctx["ideas"])
    if not files:
        print(f"{a.repo}: no fresh ideas waiting.")
        return
    # 2026-09-26 (user feedback): ideas for EVERY project are not new ideas and must not be presented as if they were. They are
    # reminders: each project answers them once, for itself, and every other project keeps its own copy until its own
    # session answers. (pick already works that way; the wording did not say so.)
    shared = sum(1 for p in files if re.search(r"^Shared: yes", read(p), re.M))
    own = len(files) - shared
    parts = ([f"{own} new for this project"] if own else []) + \
        ([f"{shared} every-project reminder(s) not yet answered HERE (other projects keep theirs until they answer)"] if shared else [])
    print(f"{a.repo}: {'; '.join(parts)}. Answer with the numbers to keep; the rest are dropped for {a.repo} only.")
    for i, p in enumerate(files, 1):
        text = read(p)
        title = text.splitlines()[0].lstrip("# ").strip()
        tags = next((l for l in text.splitlines() if l.startswith("`[")), "")
        note = SHARED_PAGE_NOTE if re.search(r"^Shared: yes", text, re.M) else ""
        print(f"  {i:>2}. {title}{note}\n      {tags[:TAG_PREVIEW_CHARS]}")


def cmd_pick(a, ctx):
    d = ctx["root"] / a.repo / IDEAS_DIR
    files = fresh_list(d, ctx["ideas"])
    raw = a.numbers.strip().lower()
    keep = set() if raw == "none" else {int(x) for x in re.split(r"[ ,]+", raw) if x}
    bad = sorted(n for n in keep if not 1 <= n <= len(files))
    if bad:
        sys.exit(f"ideas.py: no idea numbered {bad}; there are {len(files)}")
    (d / CHOSEN).mkdir(parents=True, exist_ok=True)
    who, log, mlog = display_name(), [], []
    for i, p in enumerate(files, 1):
        title = read(p).splitlines()[0].lstrip("# ").strip()
        if i in keep:
            write(p, read(p) + f"\nChosen by {who}: {TODAY}\n")
            p.rename(d / CHOSEN / p.name)
            verdict = "chosen"
        else:
            p.unlink()
            verdict = "dropped"
        log.append(f"- {TODAY} {verdict} `{p.stem}` - {title}")
        mlog.append((p.stem, title, verdict))
        print(f"  {i:>2}. {verdict.upper():8} {title}")
    note_decided(d, log)
    record_decisions(ctx, a.repo, mlog, who)


def record_decisions(ctx, repo, mlog, who):
    ideas = ctx["ideas"]
    mapping, pdir = read_map(ideas), pages_dir(ideas)
    lines = [f"\n## {TODAY} - picks for `{repo}` (numbered list at session start)\n"]
    for stem, title, verdict in mlog:
        page = stem.split("--", 1)[0]
        lines.append(f"- **{verdict}** for `{repo}`: *{title}* (`{pdir.name}/{page}.md`)")
        if mapping.get(page) == [repo]:       # an idea for this project alone: its tag follows the pick
            set_tag(pdir / f"{page}.md", title, "settled" if verdict == "chosen" else "killed",
                    f"{'picked' if verdict == 'chosen' else 'not picked'} by {who} {TODAY}")
    with open(ideas / "decisions.md", "a", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"ideas repo: decisions.md updated; commit and push {ideas}")


def set_tag(page_file, title, new, note):
    lines = read(page_file).splitlines()
    for i, line in enumerate(lines):
        if line.startswith("### ") and re.sub(r"~~", "", line[4:]).strip() == title:
            for j in range(i + 1, min(i + 1 + TAG_LOOKAHEAD_LINES, len(lines))):
                if lines[j].startswith("`["):
                    lines[j] = re.sub(r"^`\[[a-z]+\]`", f"`[{new}]` - *{note}*", lines[j], count=1)
                    write(page_file, "\n".join(lines) + "\n")
                    return


def cmd_done(a, ctx):
    d = ctx["root"] / a.repo / IDEAS_DIR
    src = d / CHOSEN / f"{a.stem}.md"
    if not src.is_file():
        sys.exit(f"ideas.py: {src} not found")
    (d / DONE).mkdir(parents=True, exist_ok=True)
    write(src, read(src) + f"Built: {TODAY}\n")
    src.rename(d / DONE / src.name)
    with open(d / DECIDED, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"- {TODAY} done `{a.stem}`\n")
    print(f"moved to ideas/done/: {a.stem}")


# ---- main ---------------------------------------------------------------------------------------
def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ideas", help="the ideas repo clone (default: lanes.conf `ideas`)")
    ap.add_argument("--root", help="the folder holding the project clones (default: lanes.conf `root`)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check"); s.add_argument("--no-issues", action="store_true")
    sub.add_parser("waiting")
    sub.add_parser("issues")
    s = sub.add_parser("clear"); s.add_argument("--from", dest="src", required=True)
    s = sub.add_parser("sync"); s.add_argument("--commit", action="store_true"); s.add_argument("repos", nargs="*")
    s = sub.add_parser("list"); s.add_argument("repo")
    s = sub.add_parser("pick"); s.add_argument("repo"); s.add_argument("numbers")
    s = sub.add_parser("done"); s.add_argument("repo"); s.add_argument("stem")
    a = ap.parse_args()

    ideas = setting(a.ideas, "LANES_IDEAS", "ideas")
    root = setting(a.root, "LANES_ROOT", "root")
    board = os.environ.get("LANES_BOARD", "") or conf_get("board")
    ctx = {"ideas": Path(ideas) if ideas else None, "root": Path(root) if root else Path.cwd(),
           "board": Path(board) if board else None}

    if a.cmd == "check":
        try:
            cmd_check(a, ctx)
        except Exception:        # a session-start check must never be the reason a session errors
            pass
        return
    if not ctx["ideas"] or not ctx["ideas"].is_dir():
        sys.exit("ideas.py: no ideas repo configured. Add `ideas = /path/to/your-ideas-repo` to "
                 "~/.claude/lanes.conf (template-ideas/ in the plugin is a ready-made one).")
    if a.cmd in ("clear", "sync", "pick", "done"):     # filing: two at once would file twice (0.103.0)
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import clash
            # F-663: the lock is held while this runs, not to the end of the window: an /lm kept every other window from
            # filing for three hours. A typed /lanes:ideas holds it for its whole round and gives it back itself.
            clash.step("ideas", while_running=True)
        except ImportError:
            pass
    {"waiting": cmd_waiting, "issues": cmd_issues, "clear": cmd_clear, "sync": cmd_sync,
     "list": cmd_list, "pick": cmd_pick, "done": cmd_done}[a.cmd](a, ctx)


if __name__ == "__main__":
    main()
