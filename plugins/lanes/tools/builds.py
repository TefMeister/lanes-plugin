#!/usr/bin/env python3
"""builds.py - keep every build: one numbered, full copy per change, shared through GitHub.

    builds.py init    <project> --app DIR --ours NAME [--ours NAME ...] [--series 0.1.0]
                      [--skip NAME ...] [--local-only PATH ...]
    builds.py snap    <project> "<title>" --note "<what changed and why>" [--feature "<feature>"]
                      [--result "<what was seen>"] [--source DIR [--drop-missing]] [--no-push]
                      [--leave PATTERN ...] [--only-listed]     files that are not this mod's (F-814)
    builds.py result  <project> <N> "<what was seen>"      fill in a result later
    builds.py list    <project> [--feature "<feature>"]
    builds.py features <project>                           every feature folder: how many builds, the newest
    builds.py which   <project>                            which build the app folder holds right now
    builds.py restore <project> <N> [--yes] [--why "..."]  put build N back into the app folder
    builds.py back    <project> <N> "<why>"                the app folder went back to build N ON PURPOSE
    builds.py pause   <project> "<why>" | --off            a project on hold: not checked at session start (0.130.0)
    builds.py check                                        session start: silent unless a folder drifted
    builds.py push                                         send up builds kept on this PC (--no-push, cut off)
    builds.py vanilla <project> PATH [PATH ...] [--fill]   save the app's ORIGINAL file(s) before changing them
    builds.py vanilla-restore <project> [--yes]            take ours out, put the originals back: the plain app

WHY (0.26.0)
  The person asked for it twice: "keep each version saved ... so we can roll back steps", then "a new
  folder for every smallest change made ... with a new mod version number", and last "it also has to
  be pushed on github, so the mod version is always in sync between the dev and home pc". Bisecting a
  regression needs the exact earlier files, and a build that only lives on one PC cannot be tested on
  the other. So every change that goes into the app folder becomes a new numbered folder, never an
  overwrite, and that folder is committed to a private git repo both PCs clone.

WHAT A BUILD IS
  <builds repo>/<project>/v<series>-bNNN - <title>/  holding a full copy of everything of OURS in the
  app folder (the `ours` list in PROJECT.conf - never the app's own files), plus MANIFEST.sha256 and
  CHANGES.md (what changed since the previous build, the note, the result). INDEX.md lists them all.
  Git stores a file that did not change as the same object, so a full copy per build costs only the
  files that actually changed.

TWO KINDS OF FILE NEVER GO TO GITHUB, and both are still listed with their hash in MANIFEST.sha256:
  - `local_only` paths: anything built from the app's own data (an edited game file, a repacked
    texture). Publishing those is publishing the game. They stay in the build folder on this PC; a
    per-build .gitignore keeps them out, and `restore` on the other PC names exactly which are missing.
  - files over BIG_FILE_MB: sent as a release asset on the builds repo instead (GitHub refuses files
    over 100 MB in the tree). A small `<file>.release.txt` stub stays in the folder; `restore` fetches it.

WHERE THINGS ARE
  lanes.conf  builds = <clone of your private builds repo>      ($LANES_BUILDS)
              builds_app.<project> = <app folder on THIS PC>    (overrides PROJECT.conf `app`)
  <builds>/<project>/PROJECT.conf  - series, app, ours, skip, local_only (one value per line, repeatable)

NUMBERS STAY IN STEP BETWEEN PCs: `snap` pulls before it numbers and pushes straight after. If the other
PC pushed the same number in between, the push is refused, the tool pulls again and renumbers its own
build to the next free number, so two PCs can never share a number.

GOING BACK ON PURPOSE (0.32.0)
  Test builds that did not work are taken back out, so the app folder often holds an OLDER build than the
  newest one saved - and `check` used to warn about that at every session start, although nothing was
  wrong (six failed probe builds, b030-b035, made the check ask for b035 back on the PC that made them).
  `back` (or `restore --why`) writes one line to <project>/HELD.txt: "b029 held on purpose while b035 was
  the newest, because ...". `check` stays silent while the app folder holds that build and nothing newer
  than the noted newest has been saved; a build saved AFTER the note is still reported, because that one
  may really be missing on this PC.

ONE FOLDER PER FEATURE + THE ORIGINALS (0.46.0; docs/PROTOCOL.md section 14)
  `snap --feature "Ladder climb"` saves into <project>/Ladder climb/; numbers stay one sequence across folders.
  `vanilla` saves the app's untouched file into <project>/_vanilla/ BEFORE a mod changes it (kept on the PC, only
  the hash list is pushed); `vanilla-restore` gives back the plain app at any time. See builds_vanilla.py.

Nothing is ever deleted by this tool, except that `restore` removes the `ours` items from the app folder
before copying the chosen build in - and it first saves the app folder as a build if it does not match one.
"""
import argparse
import hashlib
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import time

import builds_vanilla as vanilla
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

# ---- settings (named numbers, one place) --------------------------------------------------------
BIG_FILE_MB = 95                       # above this a file goes up as a release asset, not into git
DEFAULT_SERIES = "0.1.0"
TITLE_MAX = 70                         # characters of the title kept in a folder name
TITLE_MIN = 8                          # a title shortened to fit the path limit keeps at least this many
WIN_PATH_MAX = 259                     # Windows' classic path limit (260 with the closing nul), long paths off
HALF_DIR = ".half-builds"              # a cut-off copy is moved here: kept on this PC, never sent up
CHANGES_LIST_MAX = 200                 # files listed per section in CHANGES.md
PUSH_TRIES = 3
RELEASE_STUB = ".release.txt"
HELD_FILE = "HELD.txt"                 # "went back to bN on purpose" notes, newest last
NOT_TESTED = "(not tested yet)"
CHECK_PULL_SECONDS = 15                # `check` at session start gives the pull this long, then goes on


# ---- config -------------------------------------------------------------------------------------
def home_as_tilde(path):
    """A folder under the home folder written as ~ (0.86.0): PROJECT.conf goes to GitHub, and the privacy guard
    (PROTOCOL 34) refuses a home-folder path, which carries the login. Read back with os.path.expanduser."""
    home = os.path.expanduser("~")
    full = os.path.abspath(path) if path else path
    if full and os.path.normcase(full + os.sep).startswith(os.path.normcase(home + os.sep)):
        return "~" + full[len(home):].replace("\\", "/")
    return path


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


def builds_root():
    root = os.environ.get("LANES_BUILDS", "") or conf_get("builds")
    if not root or not os.path.isdir(root):
        sys.exit("builds.py: no builds repo. Clone your private builds repo and set `builds = <path>` in "
                 "~/.claude/lanes.conf.")
    return root


def inside(rel):
    """a name that stays inside the folder it is put behind: not that folder itself, not one above it, no drive"""
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    return bool(parts) and ".." not in parts and ":" not in rel and rel[0] not in "/\\~"


def read_project(root, project):
    path = os.path.join(root, project, "PROJECT.conf")
    if not os.path.isfile(path):
        sys.exit(f"builds.py: {project} has no PROJECT.conf yet - run `builds.py init {project} ...` first.")
    conf = {"series": DEFAULT_SERIES, "app": "", "ours": [], "skip": [], "local_only": []}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = (s.strip() for s in line.partition("="))
            if isinstance(conf.get(key), list):
                if key == "ours" and val and not inside(val):
                    sys.exit(f"builds.py: `ours = {val}` in {project}'s PROJECT.conf is not a place inside the app folder "
                             "(no `..`, no drive, no full path). Nothing was done; name the file or folder itself.")
                if val:                     # 0.141.1 (F-638): an empty `ours =` meant the whole app folder
                    conf[key].append(val)
            elif key in conf:
                conf[key] = val
    conf["app"] = newest_folder(os.path.expanduser(conf_get(f"builds_app.{project}") or conf["app"]))   # 0.86.0: ~
    return conf


def newest_folder(app):
    """0.130.0: `app = <folder>-b*` means the newest numbered folder (The Darkness puts every port in its own
    build-home-xr-bNNN folder and its Desktop icon starts the newest; the check read the old fixed folder and said
    "holds b044, b056 is newer" every session)"""
    if "*" not in app:
        return app
    import glob

    def num(path):
        m = re.search(r"(\d+)\D*$", os.path.basename(path.rstrip("/\\")))
        return int(m.group(1)) if m else -1
    found = [d for d in glob.glob(app) if os.path.isdir(d)]
    return max(found, key=num) if found else app.replace("*", "")


PAUSED_FILE = "PAUSED.txt"


def paused(root, project):
    """0.130.0: a project put on hold (`builds.py pause`) is not checked at session start (RE2 and RE3 were warned
    about every session while both wait to restart from zero after Village, Tefa 2026-11-25)"""
    return os.path.isfile(os.path.join(root, project, PAUSED_FILE))


def cmd_pause(a):
    root = builds_root()
    pull(root)
    path = os.path.join(root, a.project, PAUSED_FILE)
    if a.off:
        if os.path.isfile(path):
            os.remove(path)
            git(root, "add", "-A", "--", a.project)
        print(f"{a.project}: checked again at session start")
        print(f"github: {commit_and_push(root, a.project, f'{a.project}: back from hold')}")
        return
    why = " ".join((a.why or "").split())
    if not why:
        sys.exit("builds.py: say why, in a few plain words")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"# {a.project} is on hold ({time.strftime('%Y-%m-%d')}): {why}\n"
                "# While this file is here, `builds.py check` says nothing about it. `builds.py pause <project> --off`\n")
    print(f"{a.project}: on hold, not checked at session start")
    print(f"github: {commit_and_push(root, a.project, f'{a.project}: on hold')}")


# ---- git ----------------------------------------------------------------------------------------
def git(root, *args, check=True):
    r = hidden.run(["git", "-C", root, *args], capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"builds.py: git {' '.join(args)} failed:\n{r.stderr.strip()}")
    return r


def pull(root):
    """Every command's first pull. A build kept on this PC (`snap --no-push`, or a snap cut off before its push)
    used to block every later pull with "cannot pull with rebase: You have unstaged changes" (2026-11-12, Developer
    PC: Silent Hill 2 b006 local only, two results that could not be written). Now such a build is finished first:
    taken out of the list, the pull done, renumbered if the other PC took its number, listed again, sent up."""
    if os.environ.pop("LANES_BUILDS_TEST_SKIP_FIRST_PULL", ""):   # tests only: act as if the other PC
        return                                                    # pushed between our pull and our push
    clear_leftovers(root)
    pending, other = local_changes(root)
    if other:
        shown = "\n".join(f"  {p}" for p in other[:OTHER_SHOWN])
        more = f"\n  ... and {len(other) - OTHER_SHOWN} more" if len(other) > OTHER_SHOWN else ""
        sys.exit("builds.py: the builds store holds changes that no saved build explains, so it cannot take the "
                 f"other PC's builds:\n{shown}{more}\nLook at them first (git status in the builds store). Wanted: "
                 "commit and push them there. Not wanted: `git stash` there (kept, can be brought back). Then run "
                 "this again.")
    if pending:
        send_pending(root, pending)
    elif has_upstream(root):
        pull_raw(root)


def clear_leftovers(root):
    """F-795 (0.145.2): the builds store is saved by this tool's own git calls, so nothing ever cleared what a cut-off save
    left there: two empty locks of 2026-12-29 made every later pull print "File exists". gitsave.py knows which are safe."""
    try:
        import gitsave
        with gitsave.hold(root):
            for line in gitsave.mend(root)[1]:
                print("builds store: " + line)
    except Exception as e:  # noqa: BLE001  tidying must never stop a build from being kept
        print("builds store: could not look for leftovers (%s)" % str(e)[:120])


def pull_raw(root):
    if has_upstream(root):
        git(root, "pull", "--rebase", "--quiet")


BUILD_DIR_RE = re.compile(r"^v[\w.]+-b\d{3,} - ")
OTHER_SHOWN = 12


def local_changes(root):
    """({project: [build name, ...]}, [other path, ...]) for what the builds store holds that is not committed.

    A pending build is a build folder git does not know yet; its row added to the project's INDEX.md belongs to it.
    A changed tracked file (a row removed or edited, a hand edit) is `other`: it is what stops a pull, and the tool
    never commits what it cannot explain. Other new files (a PROJECT.conf from `init`, HELD.txt) never stop a pull
    and go up with the project's next build, as before."""
    r = git(root, "status", "--porcelain", "-z", "--untracked-files=all", check=False)
    pending, other, index_changed = {}, [], set()
    for entry in r.stdout.split("\0"):
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        parts = path.split("/")
        if code == "??":
            hit = next((i for i, part in enumerate(parts[1:-1], 1) if BUILD_DIR_RE.match(part)), None)
            if hit is not None:
                name = "/".join(parts[1:hit + 1])
                names = pending.setdefault(parts[0], [])
                if name not in names:
                    names.append(name)
            continue
        if code.strip() == "M" and len(parts) == 2 and parts[1] == "INDEX.md":
            index_changed.add(parts[0])
            continue
        other.append(path)
    for project in sorted(index_changed):
        diff = git(root, "diff", "-U0", "--", f"{project}/INDEX.md", check=False).stdout.splitlines()
        removed = [ln for ln in diff if ln.startswith("-") and not ln.startswith("---")]
        added = [ln[1:] for ln in diff if ln.startswith("+") and not ln.startswith("+++")]
        names = pending.get(project, [])
        if removed or not all(any(ln.startswith(f"| {n} |") for n in names) for ln in added):
            other.append(f"{project}/INDEX.md")
    for names in pending.values():
        names.sort(key=lambda n: int(re.search(r"-b(\d{3,}) - ", n).group(1)))
    return pending, other


def changes_field(build_dir, label):
    try:
        with open(os.path.join(build_dir, "CHANGES.md"), encoding="utf-8") as f:
            m = re.search(rf"^- \*\*{re.escape(label)}:\*\* (.*)$", f.read(), re.M)
    except OSError:
        return ""
    return m.group(1).strip() if m else ""


def send_pending(root, pending):
    """Finish every build kept on this PC: its INDEX.md row goes, the pull runs, then each build is moved to a free
    number if needed, listed again and pushed - the same way `snap` handles the other PC saving first."""
    for project in pending:
        if git(root, "ls-files", "--", f"{project}/INDEX.md", check=False).stdout.strip():
            git(root, "checkout", "--", f"{project}/INDEX.md")
        elif os.path.isfile(os.path.join(root, project, "INDEX.md")):
            os.remove(os.path.join(root, project, "INDEX.md"))
    pull_raw(root)
    for project, names in pending.items():
        conf = read_project(root, project)
        for name in names:
            bdir = os.path.join(root, project, name)
            if not os.path.isfile(os.path.join(bdir, "MANIFEST.sha256")):
                set_half_aside(root, project, name)
                continue
            when, note = changes_field(bdir, "When"), changes_field(bdir, "What changed and why")
            result = changes_field(bdir, "Result")
            result = "" if result == NOT_TESTED else result
            name = move_to_free_number(root, project, conf, name)
            name, state = save_build(root, project, conf, name, when, note, result)
            print(f"kept on this PC until now, sent up: {project} {name} (github: {state})")


def set_half_aside(root, project, name):
    """A build folder with no MANIFEST.sha256 is a copy that was cut off (before 0.116.0 such a folder stayed, and the
    next snap pushed it as a build: Village b119, 176 of 322 files). It is moved to HALF_DIR, which git is told to
    ignore: kept on this PC, never sent up, never in the list."""
    target = os.path.join(root, HALF_DIR, project, name)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.exists(target):
        target += time.strftime(" (%Y-%m-%d %H%M%S)")
    shutil.move(os.path.join(root, project, name), target)
    exclude = os.path.join(root, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    have = open(exclude, encoding="utf-8").read() if os.path.isfile(exclude) else ""
    if f"/{HALF_DIR}/" not in have.splitlines():
        with open(exclude, "a", encoding="utf-8", newline="\n") as f:
            f.write(("" if have.endswith("\n") or not have else "\n") + f"/{HALF_DIR}/\n")
    print(f"  NOT sent up: {project} {name} is a cut-off copy (no MANIFEST.sha256); kept aside in {HALF_DIR}/")


def has_upstream(root):
    """False for a brand-new repo whose first push has not happened yet: nothing to pull."""
    return git(root, "rev-parse", "--abbrev-ref", "@{u}", check=False).returncode == 0


def push_now(root):
    args = ["push", "--quiet"] if has_upstream(root) else ["push", "--quiet", "-u", "origin", "HEAD"]
    return git(root, *args, check=False).returncode == 0


def has_remote(root):
    return bool(git(root, "remote", check=False).stdout.strip())


def remote_slug(root):
    url = git(root, "remote", "get-url", "origin", check=False).stdout.strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    return m.group(1) if m else ""


# ---- files --------------------------------------------------------------------------------------
def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_local_only(rel, conf):
    return any(rel == p.rstrip("/") or rel.startswith(p.rstrip("/") + "/") for p in conf["local_only"])


def skipped(name, rel, conf):
    """A file the app writes for itself (logs, saved state) is not part of a build. `skip` takes a file name, or a
    pattern matched against the name or the path inside the app folder: `*.log`, `reframework/data/*/gunreports/*`
    (2026-11-02: Village's check called eight log and state files "a build nobody saved")."""
    return any(name == pat or fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel, pat) for pat in conf["skip"])


def files_of_ours(folder, conf):
    """rel path -> abs path for every file of ours under folder (an app folder or a build folder)."""
    out = {}
    for item in conf["ours"]:
        p = os.path.join(folder, item)
        if os.path.isfile(p):
            out[item.replace("\\", "/")] = p
        elif os.path.isdir(p):
            for r, _, names in os.walk(p):
                for n in names:
                    full = os.path.join(r, n)
                    rel = os.path.relpath(full, folder).replace("\\", "/")
                    if skipped(n, rel, conf):
                        continue
                    out[rel] = full
    return out


def read_manifest(build_dir):
    out = {}
    try:
        with open(os.path.join(build_dir, "MANIFEST.sha256"), encoding="utf-8") as f:
            for line in f:
                h, _, p = line.rstrip("\n").partition("  ")
                if p:
                    out[p] = h
    except OSError:
        pass
    return out


# ---- builds -------------------------------------------------------------------------------------
def version_re(series):
    return re.compile(r"^v" + re.escape(series) + r"-b(\d{3,}) - ")


def builds(root, project, conf):
    """(number, folder) for every build; a build in a feature folder is named "<feature>/<build>"."""
    pdir = os.path.join(root, project)
    vre = version_re(conf["series"])
    out = []
    for n in os.listdir(pdir):
        if (m := vre.match(n)):
            out.append((int(m.group(1)), n))
        elif not n.startswith(("_", ".")) and os.path.isdir(os.path.join(pdir, n)):   # a feature folder
            out.extend((int(m.group(1)), f"{n}/{b}") for b in os.listdir(os.path.join(pdir, n)) if (m := vre.match(b)))
    return sorted(out)


def feature_of(name):
    return name.rpartition("/")[0]


def safe_title(t):
    return re.sub(r"[^\w .,+()-]", "", t).strip()[:TITLE_MAX].strip()


def feature_folder(root, project, feature):
    """the folder name for --feature: an existing feature folder's own spelling when only the letter case differs
    (F-490, 0.137.4: "shadows" beside the folder "Shadows" wrote into that folder on Windows but staged the new
    spelling, so the build's files stayed untracked while it printed 'github: pushed')"""
    want = safe_title(feature) if feature else ""
    if not want:
        return ""
    pdir = os.path.join(root, project)
    try:
        names = os.listdir(pdir)
    except OSError:
        return want
    if want in names:
        return want
    same = [n for n in names if n.casefold() == want.casefold() and os.path.isdir(os.path.join(pdir, n))]
    return same[0] if same else want


def build_name(root, project, conf, num, title, feature, ours):
    """The build's folder name, its title shortened when the longest file would pass Windows' path limit (2026-11-14,
    Village holsters b119: WinError 3 after 176 of 322 files). Refused before anything is copied when even a short
    title cannot fit."""
    head = f"v{conf['series']}-b{num:03d} - "
    folder = feature_folder(root, project, feature)
    feat = f"{folder}/" if folder else ""
    longest = max([len(rel) + len(RELEASE_STUB) for rel in ours] + [len("MANIFEST.sha256")])
    base = len(os.path.abspath(os.path.join(root, project))) + 1 + len(feat) + len(head) + 1
    room = WIN_PATH_MAX - base - longest
    t = safe_title(title)
    if len(t) > room:
        if room < TITLE_MIN:
            worst = max(ours, key=len) if ours else "MANIFEST.sha256"
            sys.exit(f"builds.py: no room for a title: the longest file ({worst}) would pass Windows' path limit of "
                     f"{WIN_PATH_MAX} characters under {project}. Nothing was copied. Use a shorter --feature, or "
                     "a builds store nearer the drive's top folder.")
        t = t[:room].rstrip(" .,+-(")
        print(f"  the title was shortened to fit Windows' path limit: {t!r}")
    return f"{feat}{head}{t}"


def write_ignore_and_stubs(root, project, build_dir, conf, tag_hint):
    """Keep local-only files out of git; send big files to a release asset and leave a stub."""
    ignore, big = [], []
    originals = vanilla.read(root, project)
    for rel, digest in read_manifest(build_dir).items():
        full = os.path.join(build_dir, rel)
        if is_local_only(rel, conf) or originals.get(rel) == digest:   # an untouched app file is never published
            ignore.append(rel)
        elif os.path.isfile(full) and os.path.getsize(full) > BIG_FILE_MB * 1024 * 1024:
            ignore.append(rel)
            big.append(rel)
    with open(os.path.join(build_dir, ".gitignore"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# Kept on this PC only (built from the app's own data), or sent as a release asset (too big).\n")
        f.writelines("/" + re.sub(r"([\[\]*?!#])", r"\\\1", rel) + "\n" for rel in ignore)
    slug = remote_slug(root)
    for rel in big:
        stub = os.path.join(build_dir, rel + RELEASE_STUB)
        if os.path.isfile(stub):
            continue
        digest = sha(os.path.join(build_dir, rel))
        tag = f"{project}-{digest[:12]}"
        where = "(no GitHub remote - kept on this PC only)"
        if slug:
            exists = hidden.run(["gh", "release", "view", tag, "--repo", slug], capture_output=True).returncode == 0
            if not exists:
                r = hidden.run(["gh", "release", "create", tag, os.path.join(build_dir, rel), "--repo", slug,
                                    "--title", f"{project} {os.path.basename(rel)} {digest[:12]}",
                                    "--notes", f"Large file of {tag_hint}; see its folder in the builds repo."],
                                   capture_output=True, text=True)
                if r.returncode:
                    print(f"  WARNING: could not upload {rel} as a release asset: {r.stderr.strip()}")
                    continue
            where = f"release {tag} on {slug}"
        with open(stub, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{digest}  {rel}\n{where}\n")
    return ignore


def write_index_row(root, project, conf, name, when, note, result):
    index = os.path.join(root, project, "INDEX.md")
    if not os.path.isfile(index):
        with open(index, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"# {project} build versions\n\nOne folder per change, oldest first. Each holds a full copy of "
                    "everything of ours that was in the app folder, plus CHANGES.md.\n\n"
                    "| Build | When | What changed | Result |\n| --- | --- | --- | --- |\n")
    cell = lambda s: s.replace("|", "/").replace("\n", " ")
    with open(index, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"| {name} | {when} | {cell(note)} | {cell(result or NOT_TESTED)} |\n")


def commit_and_push(root, project, message):
    git(root, "add", "--", project)
    if not git(root, "status", "--porcelain", "--", project, check=False).stdout.strip():
        return "nothing to commit"
    git(root, "commit", "--quiet", "-m", message)
    if not has_remote(root):
        return "committed (no remote)"
    for _ in range(PUSH_TRIES):
        if push_now(root):
            return "pushed"
        pull_raw(root)
    return "NOT PUSHED - run `git push` in the builds repo"


def move_to_free_number(root, project, conf, name):
    """The build folder is not committed. If its number is taken now, rename it to the next free one."""
    vre = version_re(conf["series"])
    feature, _, base = name.rpartition("/")
    num = int(vre.match(base).group(1))
    taken = [(b, n) for b, n in builds(root, project, conf) if n != name]
    if not any(b == num for b, _ in taken):
        return name
    new_num = max(b for b, _ in taken) + 1
    new_base = vre.sub(f"v{conf['series']}-b{new_num:03d} - ", base)
    new_name = f"{feature}/{new_base}" if feature else new_base
    pdir = os.path.join(root, project)
    os.rename(os.path.join(pdir, name), os.path.join(pdir, new_name))
    changes = os.path.join(pdir, new_name, "CHANGES.md")
    with open(changes, encoding="utf-8") as f:
        text = f.read()
    with open(changes, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace(name, new_name, 1))
    print(f"  the other PC had already used b{num:03d}; this build is now {new_name}")
    return new_name


def save_build(root, project, conf, name, when, note, result, push=True):
    """Add the index row, commit, push. If the push is refused because the other PC saved first, undo
    our commit (keeping the files), take theirs, move ours to a free number, and try again - so the
    shared INDEX.md never has to be merged by hand and no two builds ever share a number."""
    index_rel = f"{project}/INDEX.md"
    for _ in range(PUSH_TRIES):
        write_index_row(root, project, conf, name, when, note, result)
        if not push:
            return name, ("kept on this PC only (--no-push); the next builds.py command that reaches GitHub, or "
                          "`builds.py push`, sends it up")
        kept = local_changes(root)[0].get(project, [])           # read before `add`: staged, they look different
        git(root, "add", "--", project)
        for other in kept:                                       # another build kept on this PC goes up by itself
            if other != name:
                git(root, "reset", "--quiet", "--", f"{project}/{other}")
        git(root, "commit", "--quiet", "-m", f"{project}: {name}")
        if not has_remote(root):
            return name, "committed (no remote)"
        if push_now(root):
            return name, "pushed"
        git(root, "reset", "--quiet", "--mixed", "HEAD~1")
        if git(root, "ls-files", "--", index_rel, check=False).stdout.strip():
            git(root, "checkout", "--", index_rel)
        else:
            os.remove(os.path.join(root, index_rel))
        pull_raw(root)
        name = move_to_free_number(root, project, conf, name)
    return name, "NOT PUSHED - run `git push` in the builds repo"


def carry_from_previous(root, project, prev_name, ours, app=""):
    """A build saved from a folder given with --source holds only what that folder has. Before 0.131.0 every file of
    the previous build that the folder lacked counted as REMOVED, and a later restore took it out of the game
    (prototype-vr b012, 2026-12-05: snapped from a folder holding only d3d9.dll; the restore pulled openxr_loader.dll
    and prototype_vr.ini and the headset could not start). Now such a file comes along from the previous build, or,
    when this PC does not hold that build's copy (a file kept only on the PC that saved it), from the app folder.
    Returns ({rel: full path}, [rels found in neither])."""
    if not prev_name:
        return {}, []
    prev_dir = os.path.join(root, project, prev_name)
    carried, absent = {}, []
    for rel in sorted(set(read_manifest(prev_dir)) - set(ours)):
        for full in (os.path.join(prev_dir, rel), os.path.join(app, rel) if app else ""):
            if full and os.path.isfile(full):
                carried[rel] = full
                break
        else:
            absent.append(rel)
    return carried, absent


NEW_FILES_SHOWN = 15                   # how many files new to a build are named when it is saved


def snapshot(root, project, conf, title, note, result, source, feature="", drop_missing=False, leave=(), only_listed=False):
    if not conf["ours"]:
        sys.exit("builds.py: PROJECT.conf lists nothing under `ours`.")
    src = source or conf["app"]
    if not src or not os.path.isdir(src):
        sys.exit(f"builds.py: app folder not found: {src!r}. Set `builds_app.{project} = <path>` in lanes.conf.")
    pull(root)
    existing = builds(root, project, conf)
    num = existing[-1][0] + 1 if existing else 1
    ours = files_of_ours(src, conf)
    carried = {}
    if source and existing and not drop_missing:
        carried, absent = carry_from_previous(root, project, existing[-1][1], ours, conf.get("app") or "")
        if absent:
            sys.exit("builds.py: the folder given with --source lacks %d file(s) of the previous build that neither this PC's "
                     "copy of that build nor the app folder holds, so they cannot be carried over: %s. Put them in that folder, or add "
                     "--drop-missing if the new build really goes without them." % (len(absent), ", ".join(absent[:5])))
        if carried:
            print("  carried over from the previous build (not in the --source folder): %d file(s)%s"
                  % (len(carried), ": " + ", ".join(sorted(carried)[:5]) if len(carried) <= 5 else ""))
            ours = dict(ours, **carried)
    # F-814 (0.146.1): a folder named under `ours` is taken whole, so another mod's test files put there for one run
    # went into the numbered build. --leave takes files out by name or pattern; --only-listed takes nothing the
    # previous build did not have; and every file new to a build is named when it is saved (below).
    before = read_manifest(os.path.join(root, project, existing[-1][1])) if existing else {}
    left = sorted(r for r in ours if any(fnmatch.fnmatch(os.path.basename(r), pat) or fnmatch.fnmatch(r, pat) for pat in leave))
    if only_listed:
        if not existing:
            sys.exit("builds.py: --only-listed needs a previous build to go by; this would be the first.")
        left = sorted(set(left) | {r for r in ours if r not in before})
    if left:
        ours = {r: f for r, f in ours.items() if r not in left}
        print("  left out of this build (%s): %d file(s): %s" % (
            "--only-listed: not in the previous build" if only_listed else "--leave", len(left),
            ", ".join(left[:NEW_FILES_SHOWN]) + (" ..." if len(left) > NEW_FILES_SHOWN else "")))
        if not ours:
            sys.exit("builds.py: nothing is left to save after leaving those out.")
    name = build_name(root, project, conf, num, title, feature, ours)
    dest = os.path.join(root, project, name)
    # 0.135.2 (F-033, Village b157 2026-11-23: "stopped at 585 of 649 files" right after "shortened to fit"): every
    # real path is measured before anything is copied (a file and its stub; a folder may be 12 characters shorter)
    if os.name == "nt":
        longest = []
        for rel in ours:
            full = os.path.abspath(os.path.join(dest, rel))
            over = max(len(full) + len(RELEASE_STUB) - WIN_PATH_MAX, len(os.path.dirname(full)) - (WIN_PATH_MAX - 12))
            if over > 0:
                longest.append((over, rel))
        if longest:
            over, rel = max(longest)
            sys.exit(f"builds.py: {len(longest)} file(s) would pass Windows' path limit in {name!r}, the worst by {over} "
                     f"character(s): {rel}. Nothing was copied. Use a shorter title or --feature.")
    os.makedirs(dest)
    now = {}
    fail_after = int(os.environ.pop("LANES_BUILDS_TEST_FAIL_AFTER", "0") or 0)   # tests only: a copy cut off
    rel = ""
    try:
        for rel, full in ours.items():
            if fail_after and len(now) >= fail_after:
                raise OSError("test: copy cut off on purpose")
            target = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(full, target)
            now[rel] = sha(target)
    except OSError as e:                     # 2026-11-14: a copy cut off half way stayed and was pushed later
        shutil.rmtree(dest, ignore_errors=True)
        sys.exit(f"builds.py: the copy of {name} stopped at {len(now)} of {len(ours)} files ({e}), at {rel} "
                 f"({len(os.path.abspath(os.path.join(dest, rel)))} characters with the build folder). "
                 "Nothing was kept or sent up; fix the cause and run snap again.")
    with open(os.path.join(dest, "MANIFEST.sha256"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{now[p]}  {p}\n" for p in sorted(now))
    prev_name = existing[-1][1] if existing else ""
    prev = read_manifest(os.path.join(root, project, prev_name)) if prev_name else {}
    added = sorted(set(now) - set(prev))
    removed = sorted(set(prev) - set(now))
    changed = sorted(p for p in set(now) & set(prev) if now[p] != prev[p])
    when = time.strftime("%Y-%m-%d %H:%M")
    ignored = write_ignore_and_stubs(root, project, dest, conf, name)
    lines = [f"# {name}", "", f"- **When:** {when}", f"- **Feature:** {feature_of(name) or '(none)'}",
             f"- **Copied from:** {'the app folder' if not source else 'a folder given with --source'}"
             + (f"; {len(carried)} file(s) it lacked carried over from the previous build" if carried else "")
             + ("; files it lacked dropped on purpose (--drop-missing)" if source and drop_missing else ""),
             f"- **Previous build:** {prev_name or '(first)'}",
             f"- **What changed and why:** {note}", f"- **Result:** {result or NOT_TESTED}",
             f"- **Not on GitHub:** {len(ignored)} file(s), listed in .gitignore (local-only or release asset)", "",
             f"## Files compared with the previous build ({len(now)} files in this build)", ""]
    for label, items in (("Added", added), ("Removed", removed), ("Changed", changed)):
        lines.append(f"**{label}:** {len(items)}")
        lines.extend(f"- `{p}`" for p in items[:CHANGES_LIST_MAX])
        lines.append("")
    with open(os.path.join(dest, "CHANGES.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))
    print(f"saved {name}: {len(now)} files (+{len(added)} -{len(removed)} ~{len(changed)} vs previous)")
    if added and prev_name:
        print("  NEW in this build, %d file(s): %s%s\n  Is each one this mod's own? A file of another mod or a one-run test "
              "file does not belong in the build: `builds.py snap ... --leave <name or pattern>` saves it again without, "
              "or `--only-listed` takes only what the previous build had."
              % (len(added), ", ".join(added[:NEW_FILES_SHOWN]), " ..." if len(added) > NEW_FILES_SHOWN else ""))
    return name, when


def cmd_snap(a):
    root = builds_root()
    conf = read_project(root, a.project)
    name, when = snapshot(root, a.project, conf, a.title, a.note, a.result, a.source, a.feature,
                          drop_missing=a.drop_missing, leave=a.leave or (), only_listed=a.only_listed)
    name, state = save_build(root, a.project, conf, name, when, a.note, a.result, push=not a.no_push)
    print(f"github: {state}  ({name})")


def cmd_result(a):
    root = builds_root()
    conf = read_project(root, a.project)
    pull(root)
    match = [n for b, n in builds(root, a.project, conf) if b == a.number]
    if not match:
        sys.exit(f"builds.py: no build b{a.number:03d} in {a.project}")
    name = match[0]
    path = os.path.join(root, a.project, name, "CHANGES.md")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"^- \*\*Result:\*\* .*$", lambda _: f"- **Result:** {a.text}", text, count=1, flags=re.M)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    index = os.path.join(root, a.project, "INDEX.md")
    with open(index, encoding="utf-8") as f:
        rows = f.read().splitlines()
    cell = a.text.replace("|", "/")
    rows = [re.sub(r"\| [^|]* \|$", lambda _: f"| {cell} |", r) if r.startswith(f"| {name} |") else r for r in rows]
    with open(index, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(rows) + "\n")
    print(f"result recorded for {name}")
    print(f"github: {commit_and_push(root, a.project, f'{a.project}: result for {name}')}")


def cmd_push(_a):
    """Send up every build kept on this PC (0.111.2); with nothing kept, just take the other PC's builds."""
    root = builds_root()
    pending, _ = local_changes(root)
    pull(root)
    if not pending:
        print("nothing kept on this PC: every saved build is on GitHub")


def cmd_list(a):
    root = builds_root()
    conf = read_project(root, a.project)
    want = safe_title(a.feature).casefold() if a.feature else None
    for _, n in builds(root, a.project, conf):
        if want is None or feature_of(n).casefold() == want:
            print(n)


def cmd_features(a):
    root = builds_root()
    conf = read_project(root, a.project)
    groups = {}
    for num, n in builds(root, a.project, conf):
        groups.setdefault(feature_of(n) or "(no feature)", []).append((num, n))
    for feat, items in sorted(groups.items()):
        print(f"{feat}: {len(items)} build(s), newest {items[-1][1].rpartition('/')[2]}")


def app_state(conf):
    return {rel: sha(full) for rel, full in files_of_ours(conf["app"], conf).items()}


def same_text(a, b):
    """F-372 (0.136.3): two copies of a text file that differ only in line endings are the same file (REFramework
    rewrites its config with other line endings, and git may change them in the saved copy). Binary files (a NUL
    byte) and anything unreadable stay different."""
    try:
        with open(a, "rb") as f:
            x = f.read()
        with open(b, "rb") as f:
            y = f.read()
    except OSError:
        return False
    if b"\0" in x or b"\0" in y:
        return False
    return x.replace(b"\r\n", b"\n") == y.replace(b"\r\n", b"\n")


def closest(root, project, conf, state):
    best = None
    app_files = None
    for num, name in reversed(builds(root, project, conf)):
        man = read_manifest(os.path.join(root, project, name))
        man = {p: h for p, h in man.items() if not skipped(p.rsplit("/", 1)[-1], p, conf)}   # older builds kept them
        diff = sorted(p for p in set(man) | set(state) if man.get(p) != state.get(p))
        if diff and any(p in man and p in state for p in diff):
            if app_files is None:
                app_files = files_of_ours(conf["app"], conf)
            diff = [p for p in diff if not (p in man and p in app_files
                                            and same_text(app_files[p], os.path.join(root, project, name, p)))]
        if best is None or len(diff) < len(best[2]):
            best = (num, name, diff)
        if not diff:
            break
    return best


def read_held(root, project):
    """The newest "held on purpose" note as (held, newest_then, line), or None."""
    path = os.path.join(root, project, HELD_FILE)
    if not os.path.isfile(path):
        return None
    last = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^\s*-?\s*b(\d+) held on purpose while b(\d+) was the newest", line)
            if m:
                last = (int(m.group(1)), int(m.group(2)), line.strip())
    return last


def held_covers(root, project, num, newest):
    """True when the app folder holding b<num> while b<newest> exists was noted as deliberate."""
    held = read_held(root, project)
    return bool(held) and held[0] == num and newest <= held[1]


def write_held(root, project, conf, number, why):
    saved = builds(root, project, conf)
    if not any(b == number for b, _ in saved):
        sys.exit(f"builds.py: no build b{number:03d} in {project}")
    why = " ".join(why.split())
    if not why:
        sys.exit("builds.py: say why, in a few plain words - the note is for the next session to read.")
    newest = saved[-1][0]
    path = os.path.join(root, project, HELD_FILE)
    new = not os.path.isfile(path)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        if new:
            f.write(f"# {project}: builds the app folder went back to ON PURPOSE (builds.py back). Newest last.\n"
                    "# While the folder holds the last one here, `check` does not ask for the newer builds.\n\n")
        f.write(f"- b{number:03d} held on purpose while b{newest:03d} was the newest ({time.strftime('%Y-%m-%d')}): {why}\n")
    return commit_and_push(root, project, f"{project}: b{number:03d} held on purpose")


def cmd_back(a):
    root = builds_root()
    conf = read_project(root, a.project)
    pull(root)
    print(f"noted: {a.project} stays on b{a.number:03d} on purpose")
    print(f"github: {write_held(root, a.project, conf, a.number, a.why)}")


def cmd_which(a):
    root = builds_root()
    conf = read_project(root, a.project)
    pull(root)
    state = app_state(conf)
    all_builds = builds(root, a.project, conf)
    best = closest(root, a.project, conf, state)
    if not best:
        print("no builds saved yet")
        return
    num, name, diff = best
    latest = all_builds[-1][1]
    if not diff:
        print(f"the app folder holds {name}")
    else:
        print(f"the app folder matches NO saved build; nearest is {name}, {len(diff)} file(s) differ:")
        for p in diff[:20]:
            print(f"  {p}")
        print("  -> save it with `builds.py snap` before testing, so the result belongs to a number")
    if name != latest:
        if not diff and held_covers(root, a.project, num, all_builds[-1][0]):
            print(f"the newest build is {latest}; staying on {name} was noted as on purpose ({HELD_FILE})")
        else:
            print(f"the newest build is {latest} - `builds.py restore {a.project} {all_builds[-1][0]}` brings it here")


def local_app_keys():
    """Projects whose app folder THIS PC names in lanes.conf (builds_app.*)."""
    out = set()
    for path in conf_candidates():
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"^\s*builds_app\.([^\s=]+)\s*=\s*\S", line)
                if m:
                    out.add(m.group(1))
    return out


DIFF_NAMED = 6      # differing files spelled out in the session-start line


def cmd_check(_a):
    """Session start (0.28.0): silent unless an app folder on this PC drifted from the saved builds.

    Prints project and build names only - never a folder path, machine or person - because this text
    goes straight into a session and from there can reach a note, a commit or a screenshot.
    """
    root = os.environ.get("LANES_BUILDS", "") or conf_get("builds")
    if not root or not os.path.isdir(root):
        return
    if has_upstream(root):
        try:   # a slow or absent network must never hold up or break a session start
            hidden.run(["git", "-C", root, "pull", "--rebase", "--quiet"], capture_output=True,
                           timeout=CHECK_PULL_SECONDS)
        except (subprocess.TimeoutExpired, OSError):
            pass
    named = local_app_keys()
    msgs = []
    pending, other = local_changes(root)
    for project, names in sorted(pending.items()):
        shown = ", ".join(n.rpartition("/")[2].partition(" - ")[0] for n in names)
        msgs.append(f"- {project}: {shown} saved on this PC only, not on GitHub yet: `builds.py push` sends "
                    f"{'them' if len(names) > 1 else 'it'} up (any builds.py command that reaches GitHub also does).")
    if other:
        msgs.append(f"- the builds store holds {len(other)} change(s) no saved build explains, so it cannot take the "
                    "other PC's builds: `builds.py push` names them and says what to do.")
    for project in sorted(os.listdir(root)):
        if not os.path.isfile(os.path.join(root, project, "PROJECT.conf")):
            continue
        if paused(root, project):
            continue
        conf = read_project(root, project)
        if not conf["app"] or not conf["ours"]:
            continue
        if not os.path.isdir(conf["app"]):
            if project in named:
                msgs.append(f"- {project}: the app folder lanes.conf names for it is not there any more.")
            continue            # PROJECT.conf's folder may simply be the other PC's: not this PC's business
        msgs.extend(vanilla.check_lines(root, project, conf["app"]))
        saved = builds(root, project, conf)
        if not saved:
            continue
        state = app_state(conf)
        num, _, diff = closest(root, project, conf, state)
        newest = saved[-1][0]
        if diff:
            # 0.107.0: name the files and the newest build. "15 files differ from the nearest, b090" read as lost
            # work on 2026-11-09 when 14 of the 15 were files the app writes while it runs (frame-time tables, state
            # files) and the build actually in the folder was the newest, b094.
            shown = ", ".join(diff[:DIFF_NAMED]) + (f" and {len(diff) - DIFF_NAMED} more" if len(diff) > DIFF_NAMED else "")
            also = ""
            if newest != num:
                man = read_manifest(os.path.join(root, project, saved[-1][1]))
                man = {q: h for q, h in man.items() if not skipped(q.rsplit("/", 1)[-1], q, conf)}
                n_new = sum(1 for q in set(man) | set(state) if man.get(q) != state.get(q))
                also = f"; {n_new} from the newest, b{newest:03d}"
            msgs.append(f"- {project}: the app folder matches NO saved build ({len(diff)} file(s) differ from "
                        f"the nearest, b{num:03d}{also}): {shown}. A file the app writes by itself while it runs "
                        f"is not a change: add it to the project's skip list (`skip = <name or pattern>` in its "
                        f"PROJECT.conf) and it stops counting. Anything else was swapped or never saved: "
                        f"`builds.py which {project}` lists them; do not test until it is known.")
        elif newest > num and not held_covers(root, project, num, newest):
            msgs.append(f"- {project}: this PC holds b{num:03d}; a newer build, b{newest:03d}, is saved "
                        f"(`builds.py restore {project} {newest}` brings it here, if that is wanted; if staying on "
                        f"b{num:03d} is on purpose, `builds.py back {project} {num} \"<why>\"` says so).")
    if msgs:
        print("BUILDS CHECK - this PC's app folders against the saved builds. Tell the person in plain words:")
        print("\n".join(msgs))


def is_ours(top, conf):
    """a top-level name in the app folder that is one of ours (or inside one of ours)"""
    norm = lambda x: x.replace("\\", "/").strip("/").lower()
    return any(norm(top) == norm(item).split("/")[0] for item in conf["ours"])


def locked_files(app, conf):
    """the files of ours in the app folder that cannot be opened for writing right now"""
    pretend = [x for x in os.environ.get("LANES_BUILDS_TEST_LOCKED", "").split(",") if x]   # tests only
    held = []
    for item in conf["ours"]:
        top = os.path.join(app, item)
        files = [top] if os.path.isfile(top) else [os.path.join(dp, f) for dp, _, fs in os.walk(top) for f in fs]
        for full in files:
            rel = os.path.relpath(full, app).replace("\\", "/")
            try:
                if rel in pretend:
                    raise PermissionError(rel)
                with open(full, "r+b"):
                    pass
            except PermissionError:
                held.append(rel)
            except OSError:
                pass
    return held


def take_out(app, conf):
    """our files out of the app folder, as a build knows them. What `skip` names (logs, saved settings and state) is in no
    build, so it stays where it is (0.141.1, F-638: whole folders were removed, and those files with them, for good)"""
    for full in files_of_ours(app, conf).values():
        os.remove(full)
    for item in conf["ours"]:
        top = os.path.join(app, item)
        for folder, _, _ in sorted(os.walk(top), reverse=True) if os.path.isdir(top) else []:
            if not os.listdir(folder):
                os.rmdir(folder)


def cmd_restore(a):
    root = builds_root()
    conf = read_project(root, a.project)
    pull(root)
    match = [n for b, n in builds(root, a.project, conf) if b == a.number]
    if not match:
        sys.exit(f"builds.py: no build b{a.number:03d} in {a.project}")
    name = match[0]
    bdir = os.path.join(root, a.project, name)
    man = read_manifest(bdir)
    outside = [rel for rel in man if not inside(rel)]
    if outside:
        sys.exit(f"  stopped: this build's file list names a place outside the app folder ({outside[0]}). Nothing was changed.")
    slug = remote_slug(root)
    missing = []
    for rel, digest in man.items():
        full = os.path.join(bdir, rel)
        if os.path.isfile(full):
            continue
        stub = full + RELEASE_STUB
        if os.path.isfile(stub) and slug and a.yes:
            tag = f"{a.project}-{digest[:12]}"
            hidden.run(["gh", "release", "download", tag, "--repo", slug, "--dir", os.path.dirname(full),
                            "--pattern", os.path.basename(rel)], capture_output=True)
            if os.path.isfile(full):
                if sha(full) == digest:
                    continue
                os.remove(full)             # 0.141.1 (F-638): what came from GitHub is compared with the build's own fingerprint
                missing.append(rel + "  (the copy on GitHub is not the file that was saved: its fingerprint differs)")
                continue
        missing.append(rel + ("  (release asset)" if os.path.isfile(stub) else "  (kept on the other PC only)"))
    state = app_state(conf)
    best = closest(root, a.project, conf, state)
    unsaved = bool(state) and (best is None or best[2])
    print(f"restore {name} into {conf['app']}")
    print(f"  {len(man)} files; the app folder now {'matches ' + best[1] if best and not best[2] else 'matches no saved build'}")
    if missing:
        print(f"  {len(missing)} file(s) are not on this PC yet:")
        for m in missing[:30]:
            print(f"    {m}")
    if not a.yes:
        print("  dry run - add --yes to do it" + (" (the current app folder is saved as a build first)" if unsaved else ""))
        return
    if missing and not a.force_missing:
        sys.exit("  stopped: files missing. Copy them into the build folder, or add --force-missing to restore without them.")
    # 0.135.2 (F-030, Mad Max 2026-11-24): the shared PROJECT.conf named the old PC's game folder; restore made that
    # folder and filled it while the game lives elsewhere. A folder that holds nothing but our files is no game folder.
    app = conf["app"]
    if not os.path.isdir(app) or not any(not is_ours(name, conf) for name in os.listdir(app)):
        sys.exit(f"  stopped: {app} holds no game here (missing, or nothing in it but our files). Nothing was changed. "
                 f"Set `builds_app.{a.project} = <the game's folder on this PC>` in lanes.conf.")
    # 0.135.2 (F-018, RE8 2026-11-25): a file still held (the closed game kept by a debugger) stopped the restore half
    # way with a Python error; now every file of ours is tried first and nothing is touched while one is held
    held = locked_files(app, conf)
    if held:
        sys.exit(f"  stopped before changing anything: {len(held)} file(s) are in use ({', '.join(held[:3])}). Close "
                 "the game, its crash reporter and anything attached to it (a debugger), then run restore again.")
    if unsaved:
        note = "Automatic: the app folder matched no saved build, so it was kept before a restore."
        saved, when = snapshot(root, a.project, conf, f"before restoring b{a.number:03d}", note, "", None)
        print(f"  github: {save_build(root, a.project, conf, saved, when, note, '')[1]}")
    take_out(app, conf)
    for rel in man:
        full = os.path.join(bdir, rel)
        if os.path.isfile(full):
            target = os.path.join(conf["app"], rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(full, target)
    done, _ = vanilla.put_back(root, a.project, conf["app"], only_missing=True)
    if done:
        print(f"  {len(done)} original app file(s) put back where no build file replaces them")
    print(f"  done: the app folder holds {name}")
    if a.why:
        print(f"  noted as on purpose: {write_held(root, a.project, conf, a.number, a.why)}")


def ours_hashes(root, project, conf):
    """rel -> every hash that file had in any saved build: a file matching one is ours, not the original."""
    out = {}
    for _, n in builds(root, project, conf):
        for rel, h in read_manifest(os.path.join(root, project, n)).items():
            out.setdefault(rel, set()).add(h)
    return out


def cmd_vanilla(a):
    root = builds_root()
    conf = read_project(root, a.project)
    if not conf["app"] or not os.path.isdir(conf["app"]):
        sys.exit(f"builds.py: app folder not found. Set `builds_app.{a.project} = <path>` in lanes.conf.")
    if not a.paths and not a.fill:
        sys.exit("builds.py: name the file(s) about to be changed, or --fill.")
    pull(root)
    lines, changed = vanilla.save(root, a.project, conf["app"], a.paths, ours_hashes(root, a.project, conf), a.fill)
    print("\n".join(lines) if lines else "  nothing to save")
    if changed:
        print(f"github: {commit_and_push(root, a.project, f'{a.project}: originals saved before a change')} "
              "(the hash list only; the files stay on this PC)")


def cmd_vanilla_restore(a):
    root = builds_root()
    conf = read_project(root, a.project)
    pull(root)
    originals = vanilla.read(root, a.project)
    state = app_state(conf)
    best = closest(root, a.project, conf, state)
    unsaved = bool(state) and (best is None or best[2])
    print(f"back to the plain app: take every file of ours out ({len(state)} now), put {len(originals)} original(s) back")
    if not a.yes:
        print("  dry run - add --yes to do it" + (" (the current app folder is saved as a build first)" if unsaved else ""))
        return
    if unsaved:
        note = "Automatic: the app folder matched no saved build, so it was kept before going back to the plain app."
        saved, when = snapshot(root, a.project, conf, "before vanilla-restore", note, "", None)
        print(f"  github: {save_build(root, a.project, conf, saved, when, note, '')[1]}")
    for item in conf["ours"]:
        p = os.path.join(conf["app"], item)
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.isfile(p):
            os.remove(p)
    done, lacking = vanilla.put_back(root, a.project, conf["app"])
    print(f"  done: files of ours taken out, {len(done)} original(s) put back")
    for rel in lacking:
        print(f"  NOT ON THIS PC: the original of {rel} (repair the app to get it)")


def cmd_init(a):
    root = builds_root()
    pdir = os.path.join(root, a.project)
    os.makedirs(pdir, exist_ok=True)
    path = os.path.join(pdir, "PROJECT.conf")
    if os.path.isfile(path) and not a.force:
        sys.exit(f"builds.py: {path} exists (add --force to rewrite it)")
    lines = [f"# builds.py settings for {a.project}. One value per line; repeat a key to list several.",
             "# `app` is this project's app folder; a PC whose folder differs sets builds_app.<project> in lanes.conf.",
             f"series = {a.series}", f"app = {home_as_tilde(a.app)}"]
    lines += [f"ours = {x}" for x in a.ours] + [f"skip = {x}" for x in a.skip or []]
    lines += ["# Built from the app's own data: kept on the PC, never pushed."]
    lines += [f"local_only = {x}" for x in a.local_only or []]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    conf = read_project(root, a.project)
    adopted = 0
    for _, name in builds(root, a.project, conf):   # builds made by hand before this tool: same format
        write_ignore_and_stubs(root, a.project, os.path.join(pdir, name), conf, name)
        adopted += 1
    print(f"wrote {path}; {adopted} existing build(s) adopted")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("project")
    p.add_argument("--app", required=True)
    p.add_argument("--ours", action="append", required=True)
    p.add_argument("--skip", action="append")
    p.add_argument("--local-only", action="append")
    p.add_argument("--series", default=DEFAULT_SERIES)
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)
    p = sub.add_parser("snap")
    p.add_argument("project")
    p.add_argument("title")
    p.add_argument("--note", required=True)
    p.add_argument("--result", default="")
    p.add_argument("--source")
    p.add_argument("--drop-missing", action="store_true",
                   help="with --source: files the previous build had and the folder lacks are removed, not carried over")
    p.add_argument("--feature", default="", help="save it in this feature's folder, e.g. \"Ladder climb\"")
    p.add_argument("--no-push", action="store_true")
    p.add_argument("--leave", action="append", metavar="PATTERN",
                   help="leave out files by name or path pattern (another mod's test files standing in our folders)")
    p.add_argument("--only-listed", action="store_true",
                   help="take only files the previous build had; anything new is named and left out")
    p.set_defaults(fn=cmd_snap)
    p = sub.add_parser("result")
    p.add_argument("project")
    p.add_argument("number", type=int)
    p.add_argument("text")
    p.set_defaults(fn=cmd_result)
    p = sub.add_parser("list")
    p.add_argument("project")
    p.add_argument("--feature", default="")
    p.set_defaults(fn=cmd_list)
    for name, fn in (("which", cmd_which), ("features", cmd_features)):
        p = sub.add_parser(name)
        p.add_argument("project")
        p.set_defaults(fn=fn)
    p = sub.add_parser("vanilla")
    p.add_argument("project")
    p.add_argument("paths", nargs="*")
    p.add_argument("--fill", action="store_true", help="also save every original the shared list names")
    p.set_defaults(fn=cmd_vanilla)
    p = sub.add_parser("vanilla-restore")
    p.add_argument("project")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_vanilla_restore)
    p = sub.add_parser("check")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("push")
    p.set_defaults(fn=cmd_push)
    p = sub.add_parser("restore")
    p.add_argument("project")
    p.add_argument("number", type=int)
    p.add_argument("--yes", action="store_true")
    p.add_argument("--force-missing", action="store_true")
    p.add_argument("--why", default="", help="going back on purpose: note it, so `check` stops asking")
    p.set_defaults(fn=cmd_restore)
    p = sub.add_parser("pause")
    p.add_argument("project")
    p.add_argument("why", nargs="?", default="")
    p.add_argument("--off", action="store_true")
    p.set_defaults(fn=cmd_pause)
    p = sub.add_parser("back")
    p.add_argument("project")
    p.add_argument("number", type=int)
    p.add_argument("why")
    p.set_defaults(fn=cmd_back)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    main()
