#!/usr/bin/env python3
"""privacy-guard.py - refuses a commit that would put this PC's login, a home-folder path, the person's e-mail address
or a never-publish word on GitHub (0.86.0, 2026-10-25).

The maintainer, after finding the home PC's login and a home-folder path in published notes: "please see to it
that these are never added and if possible, make an iron rule in Lanes and in general to not add any of the actual
home pc username or file paths anywhere. only name Tefa is fine". The naming rule had said so since 0.40, and the
release scan (scrub-scan.py) checked the plugin itself, but nothing checked an ordinary commit: 27 repos had collected
the login in notes and old scripts, one by one, written by sessions that could see the rule. A rule a model applies
is behavioural; a git hook is not.

    python privacy-guard.py install       every git repository on this PC checks each commit (machine-wide hooks)
    python privacy-guard.py uninstall     puts the machine-wide hook setting back as it was
    python privacy-guard.py status        installed or not, and what is checked
    python privacy-guard.py staged        (pre-commit) check what is about to be committed; exit 1 = refused
    python privacy-guard.py message FILE  (commit-msg) check the commit message; exit 1 = refused
    python privacy-guard.py push NAME URL  (pre-push, 0.86.1) no personal e-mail on the pushed commits, none of the
                                          words in their messages; also stops old history coming back after a clean-up;
                                          (0.95.0) and the lines every pushed commit adds, as the commit check would
    python privacy-guard.py text [--public] < file   check any text (tests, and the gh-command hook)
    python privacy-guard.py audit [--quick]    (0.95.0) what GitHub already holds: every branch of every clone, and
                                          commits carrying your own e-mail (--quick: authors of the last 2 weeks)
    python privacy-guard.py private-words [add [WORD]]   the PC's own refuse-everywhere list (0.95.0)
    python privacy-guard.py drop-old-tags [--yes]   (0.95.0) old tags from before a history clean-up, still carrying
                                          the old details on this PC, swapped for GitHub's cleaned ones

WHAT IS REFUSED
  Everywhere, private repos too:
  - this PC's login name (unless it is the display name the person chose, lanes.conf display_name);
  - a home-folder path naming anyone but the display name or a placeholder: C:\\Users\\<user>, C:/Users/<user>,
    /c/Users/<user>, /home/<user>, /Users/<user> -- write ~ instead, or look the folder up when the code runs;
  - the e-mail address in this PC's git settings (git config user.email), unless it is a noreply address;
  - every word in ~/.claude/lanes/private-words.txt (0.95.0): the person's real e-mail address, the other PC's
    login, anything else that must never leave the PC. Needed because the usual, safe set-up has git's e-mail set to
    the GitHub noreply address, so the guard never learned the real one: on the dev PC it let it through. That
    list never leaves the PC either; `private-words` shows how many words it holds, `private-words add` adds one.
  In PUBLIC repos (or when the visibility cannot be found) also:
  - every word in ~/.claude/lanes/never-publish.txt (machine names and the like; that list never leaves the PC).
  Private repos may keep machine names: some tools file their records by computer name.
  Only ADDED lines are checked, so an old line elsewhere in a file never blocks an unrelated commit.
  Binary files too (0.99.1): a picture's hidden text (PNG text chunks, JPEG comment/EXIF/XMP) gets every check, since
  Blender writes the .blend file's full path into each render; any other binary (exe, dll, pdb, zip) is searched for
  home paths, the login, e-mail and private words (never-publish words are skipped there: short ones turn up by
  chance in compressed bytes).
  A line holding "privacy-guard:allow" or "scrub-scan:allow" is skipped (deliberate test fixtures).

HOW IT HOOKS IN
  `install` makes ~/.claude/lanes/githooks/ and points git's machine-wide core.hooksPath at it. Every hook there
  first runs this check (pre-commit, commit-msg), then hands over to whatever machine-wide hook folder was set
  before (remembered in .previous, e.g. a push guard), else to the repository's own hook. A repository with its own
  core.hooksPath setting skips machine-wide hooks; `status` lists the ones it can see in the Lanes roots.
"""
import getpass
import json
import os
import re
import subprocess
import sys
import time
import zlib
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
try:
    import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)
except ImportError:    # a hooks-folder copy without hidden.py beside it (git gives hooks a console)
    hidden = subprocess

HOME =os.path.expanduser("~")
STATE = os.environ.get("LANES_STATE_DIR") or os.path.join(HOME, ".claude", "lanes")
HOOKDIR = os.path.join(STATE, "githooks")
NEVER = os.path.join(STATE, "never-publish.txt")
PRIVATE = os.path.join(STATE, "private-words.txt")
AUDIT_SEEN = os.path.join(STATE, "privacy-audit-told.txt")   # commit ids the session-start audit already reported
CONF = os.environ.get("LANES_CONFIG") or os.path.join(HOME, ".claude", "lanes.conf")
HOOK_NAMES = ("pre-commit", "commit-msg", "prepare-commit-msg", "post-commit", "post-checkout", "post-merge",
              "post-rewrite", "pre-rebase", "pre-push", "reference-transaction",
              # 0.141.1 (F-626): a repo's own hooks of these kinds had stopped working (git looks in one folder only)
              "pre-merge-commit", "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-auto-gc", "sendemail-validate",
              "pre-receive", "update", "post-receive", "post-update", "push-to-checkout")
VISIBILITY_KEPT_S = 24 * 3600
ALLOW_MARKS = ("privacy-guard:allow", "scrub-scan:allow")
PLACEHOLDERS = {"user", "username", "you", "yourname", "your-name", "name", "someone", "example", "me", "x", "xx",
                "test", "runner", "ci", "home", "root", "admin", "public", "default", "all users", "default user",
                "%username%", "$user", "$username", "${user}", "${username}", "$env:username", "..."}
# 0.95.0: any letter case (Windows writes c:\users\<user> in many logs), WSL's /mnt/c/Users/, and the old
# Documents and Settings folder; all three let a home path through before
HOME_PATH = re.compile(r"(?:\b[A-Za-z]:(?:\\\\|\\|/)+(?:users|documents and settings)(?:\\\\|\\|/)+"
                       r"|(?<![\w.])/[a-z]/users/|(?<![\w.])/mnt/[a-z]/users/|(?<![\w.])/home/"
                       r"|(?<![\w.~])/Users/)([^\\/\s\"'`<>*|:;,)\]]+)", re.I)
MAX_SHOWN = 12


def conf_value(key):
    try:
        for line in open(CONF, encoding="utf-8"):
            k, _, v = line.partition("=")
            if k.strip() == key:
                return v.split("#")[0].strip()
    except OSError:
        pass
    return ""


def git(*args, cwd=None):
    r = hidden.run(["git"] + list(args), capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    return r.stdout if r.returncode == 0 else ""


def git_lines(*args, cwd=None):
    """(0.107.1) A git command's output one line at a time, never the whole of it in memory. A push of a large repo's
    whole history (a history clean-up, a first push) made `git log -p` print more text than Python could hold: the
    guard crashed with MemoryError and the push was refused for no reason a person could act on."""
    with hidden.Popen(["git"] + list(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=cwd) as proc:
        for raw in proc.stdout:
            yield raw.decode("utf-8", "replace").rstrip("\r\n")


def words(public):
    """(word, why) pairs to refuse, lower-case."""
    display = conf_value("display_name").lower()
    out = []
    for login in {os.environ.get("USERNAME", ""), os.environ.get("USER", ""), safe_getuser()}:
        login = login.strip().lower()
        # 0.126.0 (issue #8): a login that is one word of the chosen display name was published by the person's
        # own choice, so it is allowed as a word; home-folder paths naming it are still refused (check_line)
        if len(login) >= 3 and login != display and login not in display.split() and login not in PLACEHOLDERS:
            out.append((login, "this PC's login name"))
    for email in set(git("config", "--get-all", "user.email").lower().split()
                     + git("config", "--global", "--get-all", "user.email").lower().split()):
        if email and "noreply" not in email:
            out.append((email, "the e-mail address in git's settings"))
    out += [(w.lower(), "a private word (private-words.txt)") for w in list_file(PRIVATE)]
    if public:
        out += [(w.lower(), "a never-publish word") for w in list_file(NEVER)]
    return out


def list_file(path, allowed=False):
    """The words in one of the PC's own lists: one per line, # starts a comment. A line starting with ! is not a
    word but a pattern that is fine to publish even though it holds one (0.96.0): a machine named after its graphics
    card, BOX say, writes "!box[ -]?\\d" so "BOX 5080" still passes. allowed=True returns those patterns instead."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
    except OSError:
        return []
    return [l[1:].strip() for l in lines if l.startswith("!")] if allowed else [l for l in lines if not l.startswith("!")]


_ALLOWED = None


def allowed_patterns():
    """The ! patterns from both lists, compiled once."""
    global _ALLOWED
    if _ALLOWED is None:
        _ALLOWED = []
        for p in list_file(NEVER, True) + list_file(PRIVATE, True):
            try:
                _ALLOWED.append(re.compile(p, re.I))
            except re.error:
                pass
    return _ALLOWED


def safe_getuser():
    try:
        return getpass.getuser()
    except Exception:
        return ""


def has_word(low, w):
    """w appears in low as a word of its own, not inside a longer one (0.95.0): a machine called BOX is in
    "the home PC (BOX)", not in a renderer called "D3D9DrvBOX" in a credit."""
    if w not in low:
        return False
    for p in allowed_patterns():
        low = p.sub(" ", low)
    return re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low) is not None


def check_line(line, ws, display):
    """Reasons this one line may not be published."""
    if any(m in line for m in ALLOW_MARKS):
        return []
    low = line.lower()
    why = [w_why for w, w_why in ws if has_word(low, w)]
    for m in HOME_PATH.finditer(line):
        name = m.group(1).strip().lower()
        if name and name != display and name not in PLACEHOLDERS and not name.startswith(("<", "$", "%", "{")):
            # the KIND only, never any of the text: a refusal is shown on screen, and the screen may be recorded
            # (0.103.0, Run 5 C5: it showed the first letters of the login)
            why.append("a home-folder path")
    return sorted(set(why))


def visibility(cwd=None, fresh=False):
    """public / private / unknown. GitHub's answer is kept for a day in the repository's own git settings; a push always asks
    (0.141.1, F-626: it was kept for ever, so a repo made public later went on under the milder private rules)."""
    kept = dict(re.findall(r"^lanes\.(visibility(?:at)?) (\S+)$", git(
        "config", "--local", "--get-regexp", r"^lanes\.visibility", cwd=cwd), re.M))
    v, at = kept.get("visibility", ""), kept.get("visibilityat", "")
    v = v if v in ("public", "private") else ""
    young = at.isdigit() and 0 <= time.time() - int(at) < VISIBILITY_KEPT_S
    if v and young and not fresh:
        return v
    before = v
    url = git("remote", "get-url", "origin", cwd=cwd).strip()
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url)
    if not m:
        return v or ("private" if not url else "unknown")   # no remote at all: nothing is published from here
    try:
        r = hidden.run(["gh", "repo", "view", m.group(1), "--json", "visibility", "-q", ".visibility"],
                           capture_output=True, text=True, timeout=20)
        v = r.stdout.strip().lower()
    except Exception:
        v = ""
    if v in ("public", "private"):
        git("config", "--local", "lanes.visibility", v, cwd=cwd)
        git("config", "--local", "lanes.visibilityAt", str(int(time.time())), cwd=cwd)
        return v
    # GitHub does not answer: a commit goes by the last answer (its push asks again), a push only by one from today
    return before if before and (young or not fresh) else "unknown"


def report(findings, what):
    if not findings:
        return 0
    sys.stderr.write("\nPRIVACY GUARD (lanes): this %s would put something personal on GitHub.\n" % what)
    for where, why in findings[:MAX_SHOWN]:
        sys.stderr.write("  %s: %s\n" % (where, ", ".join(why)))
    if len(findings) > MAX_SHOWN:
        sys.stderr.write("  ... and %d more\n" % (len(findings) - MAX_SHOWN))
    sys.stderr.write("Fix: write ~ for the home folder (or look it up when the code runs: os.path.expanduser('~'),\n"
                     "$HOME, %USERPROFILE%), name people only by the display name, and leave machine names out.\n"
                     "Then stage the fix and commit again. Never skip this check (no --no-verify).\n\n")
    return 1


BINARY_MAX_BYTES = 64 * 1024 * 1024   # a bigger file is not read (it would not go to GitHub anyway)
BINARY_MIN_STRING = 6                 # printable runs shorter than this are noise
ZIP_MAX_DEPTH = 3                     # zips inside zips (a pk3 inside a release zip) are opened this deep
ZIP_MAGIC = b"PK\x03\x04"
BINARY_SNIFF_BYTES = 8000             # a NUL byte this early means binary (git's own test)
NOISY = "a never-publish word"        # short words turn up by chance inside compressed bytes
HOME_REASON = "a home-folder path"          # inside a program: another maker's build machine (2026-11-05)
JPEG_SOS, JPEG_COM = 0xDA, 0xFE      # JPEG markers: start of the image data; a comment
JPEG_APP_FIRST, JPEG_APP_LAST = 0xE0, 0xEF   # APP0..APP15: EXIF, XMP and the like


def blob_bytes(*args):
    r = hidden.run(["git"] + list(args), capture_output=True)
    return r.stdout if r.returncode == 0 else b""


def binary_texts(data):
    """(texts, exact) for a binary file (0.99.1, release audit 2026-11-02). Blender writes the .blend file's full path,
    home folder included, into every PNG it renders; 19 published progress pictures carried it, and the text checks
    skipped every binary file. PNG: its text chunks. JPEG: its comment and APPn (EXIF, XMP) segments. exact=True: the
    texts are metadata, every check applies. Anything else (exe, dll, pdb, zip...): its printable runs, exact=False,
    so only the checks that cannot fire by chance apply (home paths, login, e-mail, private words)."""
    if len(data) > BINARY_MAX_BYTES:
        return [], True
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        out, i = [], 8
        while i + 8 <= len(data):
            n = int.from_bytes(data[i:i + 4], "big")
            kind, body = data[i + 4:i + 8], data[i + 8:i + 8 + n]
            if kind in (b"tEXt", b"iTXt"):
                out.append(body.replace(b"\0", b" ").decode("utf-8", "replace"))
            elif kind == b"zTXt":
                key, _, rest = body.partition(b"\0")
                try:
                    out.append(key.decode("latin1") + " " + zlib.decompress(rest[1:]).decode("utf-8", "replace"))
                except zlib.error:
                    pass
            i += 12 + n
        return out, True
    if data[:2] == b"\xff\xd8":
        out, i = [], 2
        while i + 4 <= len(data) and data[i] == 0xFF:
            marker, n = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
            if marker == JPEG_SOS:                  # start of the image data: no metadata after it
                break
            if marker == JPEG_COM or JPEG_APP_FIRST <= marker <= JPEG_APP_LAST:
                out += [s.decode("latin1") for s in re.findall(rb"[\x20-\x7e]{%d,}" % BINARY_MIN_STRING,
                                                               data[i + 4:i + 2 + n])]
            i += 2 + n
        return out, True
    return [s.decode("latin1") for s in re.findall(rb"[\x20-\x7e]{%d,}" % BINARY_MIN_STRING, data)], False


def is_binary(data):
    return b"\0" in data[:BINARY_SNIFF_BYTES] or data[:4] == ZIP_MAGIC


def check_member(data, ws, display, depth):
    """One file from inside a zip: a binary (or another zip) goes back through check_binary, text line by line."""
    if is_binary(data):
        return set(check_binary(data, ws, display, depth + 1))
    return {w for line in data.decode("utf-8", "replace").splitlines() for w in check_line(line, ws, display)}


def check_zip(data, ws, display, depth):
    """Every member's name and content of a zip, pk3 or other zip-based file, or None when it will not open. The
    Ashes release zips carried a home path inside a pk3's model file, unseen by the byte search."""
    import io
    import zipfile
    why = set()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                why |= set(check_line(info.filename, ws, display))
                if not info.is_dir() and info.file_size <= BINARY_MAX_BYTES:
                    why |= check_member(z.read(info), ws, display, depth)
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
        return None
    return why


def check_binary(data, ws, display, depth=0):
    if data[:4] == ZIP_MAGIC and depth < ZIP_MAX_DEPTH:
        why = check_zip(data, ws, display, depth)
        if why is not None:
            return sorted(why)
    texts, exact = binary_texts(data)
    why = set()
    for t in texts:
        why |= set(check_line(t, ws, display))
    # A home folder inside a program's strings is its maker's build machine (2026-11-05: NVIDIA's nvngx_dlss.dll
    # carries "/home/<user>/...", REFramework's HexaGen.Runtime.dll "C:\Users\<user>\source\...pdb"; Village
    # and RE3 builds were refused for them). Inside a program only OUR words count: this PC's login, our e-mail and
    # the private words (which hold the other PC's login) are still checked above, so a program built in our own home
    # folder is still refused. Pictures (exact) keep the full check.
    return sorted(w for w in why if exact or not (w.startswith(NOISY) or w.startswith(HOME_REASON)))


def binary_paths(*diff_args):
    """Files a diff adds or changes that git treats as binary ('-' in --numstat)."""
    out = []
    for line in git("diff", "--numstat", "--no-renames", "--diff-filter=AM", *diff_args).splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[0] == "-" and parts[1] == "-":
            out.append(parts[2])
    return out


def cmd_staged():
    public = visibility() != "private"
    ws, display = words(public), conf_value("display_name").lower()
    findings = []
    for name in binary_paths("--cached"):
        why = check_binary(blob_bytes("show", ":" + name), ws, display)
        if why:
            findings.append((name + " (hidden text inside the file)", why))
    for name in git("diff", "--cached", "--name-only", "--diff-filter=AR", "-z").split("\0"):
        if name:
            why = check_line(name, ws, display)
            if why:
                findings.append((name + " (the file's name)", why))
    cur, line_no = "", 0
    for line in git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff").splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            line_no = int(m.group(1)) if m else 0
        elif line.startswith("+"):
            why = check_line(line[1:], ws, display)
            if why:
                findings.append(("%s:%d" % (cur, line_no), why))
            line_no += 1
    return report(findings, "commit")


def cmd_message(path):
    public = visibility() != "private"
    ws, display = words(public), conf_value("display_name").lower()
    findings = []
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return 0
    for i, line in enumerate(text.splitlines(), 1):
        if line.startswith("#"):
            continue
        why = check_line(line, ws, display)
        if why:
            findings.append(("commit message line %d" % i, why))
    return report(findings, "commit message")


def cmd_text(public):
    ws, display = words(public), conf_value("display_name").lower()
    findings = []
    for i, line in enumerate(sys.stdin.read().splitlines(), 1):
        why = check_line(line, ws, display)
        if why:
            findings.append(("line %d" % i, why))
    return report(findings, "text")


ZERO = "0" * 40
NOREPLY = ("users.noreply.github.com", "noreply@github.com", "noreply@anthropic.com")


def mask(email):
    """An e-mail address as the refusal prints it: enough to recognise, not the address itself (the refusal lands in
    terminals and session write-ups)."""
    name, _, domain = email.partition("@")
    return "%s...@%s" % (name[:2], domain) if domain else email[:2] + "..."


def pushed_content(rng, ws, display):
    """(0.95.0) The lines each pushed commit ADDS, and the names of files it adds. The pre-commit check sees only
    ordinary commits: a rebase, cherry-pick or merge, a commit made with --no-verify or before the guard was put
    on, all reach the push unchecked. Every commit is read, not only the end result, because a line added in one
    commit and taken out in the next still goes to GitHub in the history."""
    findings, commit, cur, line_no = [], "", "", 0
    for line in git_lines("log", "-p", "-U0", "--no-color", "--no-ext-diff", "--no-renames", "--format=%x01%H", *rng):
        if line.startswith("\x01"):
            commit = line[1:10]
        elif line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else line[4:]
            why = check_line(cur, ws, display) if cur != "/dev/null" else []
            if why:
                findings.append(("commit %s, %s (the file's name)" % (commit, cur), why))
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            line_no = int(m.group(1)) if m else 0
        elif line.startswith("+"):
            why = check_line(line[1:], ws, display)
            if why:
                findings.append(("commit %s, %s:%d" % (commit, cur, line_no), why))
            line_no += 1
    # binary files each pushed commit adds or changes (0.99.1): their hidden text, as the commit check reads it
    # 0.107.1: each distinct file is opened ONCE. A repo of saved builds holds the same sound or program file in
    # hundreds of commits (22,007 entries, 3,183 distinct files in the one that showed it); opened one by one per
    # commit, a push of its whole history was still reading after 70 minutes. The --raw lines give each file's
    # object name, so a file already read is known without opening it.
    commit, blob_of, seen = "", {}, {}
    for line in git_lines("log", "--raw", "--no-abbrev", "--numstat", "--no-renames", "--diff-filter=AM",
                          "--format=%x01%H", *rng):
        if line.startswith("\x01"):
            commit, blob_of = line[1:], {}
            continue
        if line.startswith(":"):
            meta, _, path = line.partition("\t")
            fields = meta.split()
            if len(fields) >= 4:
                blob_of[path] = fields[3]
            continue
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[0] == "-" and parts[1] == "-":
            blob = blob_of.get(parts[2], "")
            if blob and blob in seen:
                why = seen[blob]
            elif blob:
                why = seen[blob] = check_binary(blob_bytes("cat-file", "blob", blob), ws, display)
            else:   # a name git printed in quotes (odd characters): read it the old way
                why = check_binary(blob_bytes("show", "%s:%s" % (commit, parts[2])), ws, display)
            if why:
                findings.append(("commit %s, %s (hidden text inside the file)" % (commit[:9], parts[2]), why))
    return findings


def cmd_push(remote_url):
    """(pre-push, 0.86.1) Commits about to reach GitHub: no personal e-mail as author or committer, no login or
    never-publish word in a message. Old commits from before a history clean-up all carry the old e-mail, so this is
    also what stops an old copy from pushing the old history back."""
    if "github.com" not in (remote_url or ""):
        return 0
    public = visibility(fresh=True) != "private"
    ws, display = words(public), conf_value("display_name").lower()
    findings, seen = [], set()
    for line in sys.stdin.read().splitlines():
        parts = line.split()
        if len(parts) != 4 or parts[1] == ZERO:
            continue
        local, remote = parts[1], parts[3]
        known = remote != ZERO and hidden.run(["git", "cat-file", "-e", remote + "^{commit}"],
                                                  capture_output=True).returncode == 0
        rng = ["%s..%s" % (remote, local)] if known else [local, "--not", "--remotes"]
        log = git("log", "--format=%H%x00%ae%x00%ce%x00%B%x1e", *rng)
        for rec in log.split("\x1e"):
            f = rec.strip("\n").split("\x00")
            if len(f) < 4 or f[0] in seen:
                continue
            seen.add(f[0])
            why = ["the e-mail address %s as author or committer" % mask(e) for e in sorted({f[1], f[2]})
                   if e and not e.lower().endswith(NOREPLY)]
            for ml in f[3].splitlines():
                why += check_line(ml, ws, display)
            if why:
                findings.append(("commit " + f[0][:9], sorted(set(why))))
        findings += pushed_content(rng, ws, display)
    if findings:
        sys.stderr.write("\nPRIVACY GUARD (lanes): this push would put something personal on GitHub.\n")
        for where, why in findings[:MAX_SHOWN]:
            sys.stderr.write("  %s: %s\n" % (where, ", ".join(why)))
        if len(findings) > MAX_SHOWN:
            sys.stderr.write("  ... and %d more commits\n" % (len(findings) - MAX_SHOWN))
        sys.stderr.write("If this repository's history was cleaned, this copy still holds the old commits: move it onto\n"
                         "the clean history with  git fetch  then  git reset --keep origin/<branch>  (your own edits stay as\n"
                         "they are), and commit again. If it is your own new commit: set git's e-mail to your GitHub\n"
                         "no-reply address (git config --global user.email <id>+<name>@users.noreply.github.com),\n"
                         "then  git commit --amend --reset-author --no-edit. Never skip this check (no --no-verify).\n\n")
        return 1
    return 0


AUDIT_RECENT_DAYS = 14
SHOW_CHUNK = 300   # commit ids per git show call
GITHUB_WEB = "noreply@github.com"   # the committer of an edit made on github.com


def clone_roots():
    """Every Lanes clone root on this PC (the same ones the handover light reads). Falls back to `root` when this
    copy runs from the hooks folder, where the handover tool is not beside it."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        import handover
        return handover.roots_from(handover.read_conf())
    except Exception:
        r = conf_value("root")
        return [r] if r and os.path.isdir(r) else []


def clones(first_root_only=False):
    seen, out = set(), []
    for root in clone_roots()[:1 if first_root_only else None]:
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for n in names:
            p = os.path.join(root, n)
            if os.path.exists(os.path.join(p, ".git")) and os.path.normcase(p) not in seen:
                seen.add(os.path.normcase(p))
                out.append(p)
    return out


def one_per_repo(paths):
    """The first clone of each GitHub repo (the live root comes first): every lane root holds a copy of the same
    repos, and what GitHub holds is read once, not once per copy."""
    seen, out = set(), []
    for p in paths:
        url = git("remote", "get-url", "origin", cwd=p).strip().lower().rstrip("/")
        url = url[:-4] if url.endswith(".git") else url
        if url and url not in seen:
            seen.add(url)
            out.append(p)
    return out


def personal_emails():
    """The addresses that are the person's own: git's settings plus any e-mail in private-words.txt."""
    out = {e for e in git("config", "--global", "--get-all", "user.email").lower().split() if "noreply" not in e}
    out |= {w.lower() for w in list_file(PRIVATE) if "@" in w}
    return out


def audit_authors(repo, refs_args, mails, since=None, skip=()):
    """Commits with one of the person's own addresses as author or committer, among refs_args, leaving out the
    commit ids in skip. Returns (count, newest date, made on github.com?, their ids)."""
    args = ["log", "--format=%H%x00%ae%x00%ce%x00%cs"] + (["--since=%s" % since] if since else []) + refs_args
    n, newest, web, ids = 0, "", False, []
    for line in git(*args, cwd=repo).splitlines():
        f = line.split("\x00")
        if len(f) == 4 and f[0] not in skip and (f[1].lower() in mails or f[2].lower() in mails):
            n += 1
            newest = max(newest, f[3])
            web = web or f[2].lower() == GITHUB_WEB
            ids.append(f[0])
    return n, newest, web, ids


def remote_refs(repo):
    return [r for r in git("for-each-ref", "--format=%(refname)", "refs/remotes/origin", cwd=repo).split()
            if not r.endswith("/HEAD")]


def grep_hits(repo, ref, ws, display):
    """(where, why) for every line on one remote branch that a commit would be refused for."""
    out = []
    for line in git("grep", "-I", "-n", "-i", "-E", audit_prefilter(ws), ref, "--", cwd=repo).splitlines():
        parts = line.split(":", 3)   # ref is origin/<branch>, so: origin/<branch> : path : line : text
        if len(parts) < 4:
            continue
        why = check_line(parts[3], ws, display)
        if why:
            out.append(("%s:%s" % (parts[1], parts[2]), why))
    return out


def cmd_audit(quick):
    """What GitHub holds, checked the way a new commit is (0.95.0). The commit and push checks only see what is
    added from now on; this looks at what is already there, as of the last fetch. A full audit found, on the
    maintainer's account, four side branches of a private repo still holding a home login and the old contact
    e-mail after two clean-ups, and one commit on the public profile repo made on github.com with the real e-mail
    (GitHub's own setting, not anything on the PC). --quick (session start) reads only the authors of the last
    two weeks of commits: fast, no file contents."""
    mails = personal_emails()
    display = conf_value("display_name").lower()
    problems, olds, kept, all_clones = [], [], [], clones(first_root_only=quick)   # quick: the live root holds them all
    seen, told = set(list_file(AUDIT_SEEN)), []   # quick: each commit is told once; the full audit always lists it
    for repo in one_per_repo(all_clones):
        name = os.path.basename(repo)
        remotes = remote_refs(repo)
        if not remotes:
            continue
        public = visibility(repo) != "private"
        if mails:
            n, newest, web, ids = audit_authors(repo, remotes, mails, ("%d.days" % AUDIT_RECENT_DAYS) if quick else None,
                                                seen if quick else ())
            told += ids if quick and public else []
            web_note = " (made on github.com: switch on GitHub's 'Keep my email addresses private')" if web else ""
            if n and public:
                problems.append("%s: %d commit(s) on GitHub carry your own e-mail address, newest %s%s" % (
                    name, n, newest, web_note))
            elif n and not quick:
                # private repos kept their history when the public ones were cleaned (the maintainer's decision)
                kept.append("%s (private): %d older commit(s) carry your e-mail, newest %s%s" % (name, n, newest, web_note))
        if quick:
            continue
        ws = words(public)
        for ref in remotes:
            short = ref[len("refs/remotes/"):]
            hits = grep_hits(repo, short, ws, display)
            for where, why in hits[:3]:
                problems.append("%s %s %s: %s" % (name, short, where, ", ".join(why)))
            if len(hits) > 3:
                problems.append("%s %s: ... and %d more line(s)" % (name, short, len(hits) - 3))
    if mails and not quick:
        by_repo = {}
        for repo in all_clones:
            tags, branches = old_refs(repo, mails)
            if tags or branches:
                e = by_repo.setdefault(os.path.basename(repo), [0, 0, 0])
                e[0] += 1
                e[1] += len(tags)
                e[2] += len(branches)
        for name, (copies, tags, branches) in sorted(by_repo.items()):
            olds.append("%s: old copies from before the history clean-up in %d clone(s) on this PC (%d tag(s), %d"
                        " branch(es)); nothing to save in them. Tags: privacy-guard.py drop-old-tags puts GitHub's"
                        " cleaned ones in their place%s" % (name, copies, tags, branches,
                                                            "; branches: delete them by hand" if branches else ""))
    if told:
        os.makedirs(STATE, exist_ok=True)
        with open(AUDIT_SEEN, "a", encoding="utf-8", newline="\n") as f:
            f.write("".join(i + "\n" for i in told))
    if not quick:
        for k in kept:
            print("  kept on purpose: " + k)
    if not problems and not olds:
        if not quick:
            print("privacy audit: nothing personal found in what GitHub holds (%d clones%s)." % (
                len(all_clones), "" if mails else "; no personal e-mail known yet: add it with private-words add"))
        return 0
    print("PRIVACY AUDIT (lanes): %s" % ("tell the person in plain words, without repeating the details:"
                                         if quick else "what GitHub holds, as of the last fetch:"))
    for p in problems + olds:
        print("  " + p)
    return 1 if problems else 0


def old_refs(repo, mails):
    """(tags, branches) on this clone only whose commits carry the person's e-mail and that GitHub does not hold as
    they are: copies from before a history clean-up, which rewrote every commit id. A tag of the same name on GitHub
    points at the cleaned commit; a branch is old when GitHub holds every one of its changes (git cherry)."""
    remotes = remote_refs(repo)
    if not remotes:
        return [], []
    tags, branches = [], []
    reach = set(git("rev-list", *remotes, cwd=repo).split())
    targets = {}
    for line in git("for-each-ref", "--format=%(refname:short) %(objectname) %(*objectname)", "refs/tags",
                    cwd=repo).splitlines():
        f = line.split()
        if len(f) >= 2 and f[-1] not in reach:
            targets[f[0]] = f[-1]          # the commit a tag points at (peeled when it is an annotated tag)
    if targets:
        bad, commits = set(), sorted(set(targets.values()))
        for i in range(0, len(commits), SHOW_CHUNK):     # a Windows command line holds about 32,000 characters
            for line in git("show", "-s", "--format=%H%x00%ae%x00%ce", *commits[i:i + SHOW_CHUNK],
                            cwd=repo).splitlines():
                f = line.split("\x00")
                if len(f) == 3 and (f[1].lower() in mails or f[2].lower() in mails):
                    bad.add(f[0])
        tags = sorted(t for t, c in targets.items() if c in bad)
    for ref in git("for-each-ref", "--format=%(refname)", "refs/heads", cwd=repo).split():
        if audit_authors(repo, [ref, "--not"] + remotes, mails)[0]:
            b = ref[len("refs/heads/"):]
            up = "refs/remotes/origin/" + b if "refs/remotes/origin/" + b in remotes else "HEAD"
            if not any(l.startswith("+") for l in git("cherry", up, b, cwd=repo).splitlines()):
                branches.append(b)
    return tags, branches


def cmd_drop_old_tags(apply):
    """Replace the tags that are old copies (see old_refs) with GitHub's cleaned tags of the same name. A tag GitHub
    does not have at all is left alone and named, since it may be the only copy of something."""
    mails = personal_emails()
    if not mails:
        print("no personal e-mail known: add it first with private-words add")
        return 2
    total = 0
    for repo in clones():
        tags, _ = old_refs(repo, mails)
        if not tags:
            continue
        on_github = {l.split("refs/tags/")[1].replace("^{}", "") for l in
                     git("ls-remote", "--tags", "origin", cwd=repo).splitlines() if "refs/tags/" in l}
        swap = [t for t in tags if t in on_github]
        keep = [t for t in tags if t not in on_github]
        where = "%s (%s)" % (os.path.basename(repo), os.path.basename(os.path.dirname(repo)))
        if swap and apply:
            git("tag", "-d", *swap, cwd=repo)
            git("fetch", "-q", "--no-write-fetch-head", "origin", *["refs/tags/%s:refs/tags/%s" % (t, t) for t in swap], cwd=repo)
        total += len(swap)
        print("  %s: %d tag(s) %s%s" % (where, len(swap), "replaced" if apply else "to replace",
                                         ("; left alone, not on GitHub: " + ", ".join(keep)) if keep else ""))
    print("%d old tag(s) %s." % (total, "replaced with GitHub's cleaned ones" if apply else
                                 "would be replaced; run again with --yes"))
    return 0


def audit_prefilter(ws):
    """One loose pattern for git grep; every hit is then judged by check_line, the same test a commit gets."""
    parts = [r"users[\\/]", r"/home/", r"documents and settings"] + [re.escape(w) for w, _ in ws]
    return "|".join(parts)


def cmd_private_words(argv):
    """private-words: how many words the PC's own private list holds. private-words add [WORD]: add one (from
    stdin when no word is given, so it stays out of the shell history). The list itself is never printed."""
    if argv[:1] == ["add"]:
        if len(argv) > 1:
            w = argv[1]
        elif sys.stdin.isatty():
            # 0.126.0 (issue #2): typed at a hidden prompt, like a password: no Ctrl+Z, no history, nothing on screen
            import getpass
            w = getpass.getpass("The word to keep off GitHub (for your e-mail: the address your GitHub account uses);"
                                " it stays hidden while you type, then press Enter: ")
        else:
            w = sys.stdin.read()
        w = w.strip()
        if not w or "\n" in w:
            print("give one word or address")
            return 2
        if w.lower() in (x.lower() for x in list_file(PRIVATE)):
            print("already on the private list")
            return 0
        os.makedirs(STATE, exist_ok=True)
        with open(PRIVATE, "a", encoding="utf-8", newline="\n") as f:
            f.write(w + "\n")
        print("added; the private list now holds %d word(s)" % len(list_file(PRIVATE)))
        return 0
    n = len(list_file(PRIVATE))
    print("private list: %d word(s)%s" % (n, "" if n else " - add your real e-mail address: private-words add"))
    return 0


HOOK = """#!/bin/sh
# Lanes privacy guard (tools/privacy-guard.py install): checks a commit, then hands over to the hook that was here
# before (a machine-wide one remembered in .previous, else the repository's own).
name=$(basename "$0")
case "$name" in
  pre-commit) @@PY@@ "@@TOOL@@" staged || exit 1 ;;
  commit-msg) @@PY@@ "@@TOOL@@" message "$1" || exit 1 ;;
  pre-push)
    # the pushed refs arrive on stdin once: keep a copy for the hook that runs after this one
    tmp=$(mktemp 2>/dev/null || echo "${TMPDIR:-/tmp}/lanes-pre-push.$$")
    cat > "$tmp"
    @@PY@@ "@@TOOL@@" push "$2" < "$tmp" || { rm -f "$tmp"; exit 1; }
    exec 3< "$tmp"; rm -f "$tmp"; exec 0<&3 ;;
  post-commit)
    # which Claude Code session made this commit, for the close-out box (handover.py, 2026-11-05): two sessions on
    # one PC committing in the same clone were each shown the other's commits as their own
    if [ -n "${CLAUDE_CODE_SESSION_ID:-}" ]; then
      printf '%s\\t%s\\n' "$CLAUDE_CODE_SESSION_ID" "$(git rev-parse HEAD 2>/dev/null)" \\
        >> "$(dirname "$0")/session-commits.txt" 2>/dev/null
    fi ;;
esac
prev=$(cat "$(dirname "$0")/.previous" 2>/dev/null)
if [ -n "$prev" ] && [ -x "$prev/$name" ]; then exec "$prev/$name" "$@"; fi
gd=$(git rev-parse --git-common-dir 2>/dev/null)
if [ -z "$prev" ] && [ -n "$gd" ] && [ -x "$gd/hooks/$name" ]; then exec "$gd/hooks/$name" "$@"; fi
exit 0
"""


def cmd_install():
    os.makedirs(HOOKDIR, exist_ok=True)
    py = sys.executable.replace("\\", "/")
    # the hooks copy this file next to them, so a plugin update that moves the plugin folder never breaks commits
    here = os.path.join(HOOKDIR, "privacy-guard.py")
    if os.path.abspath(here) != os.path.abspath(__file__):
        with open(__file__, encoding="utf-8") as src, open(here, "w", encoding="utf-8", newline="\n") as dst:
            dst.write(src.read())
        # 0.125.1: and the program starter it uses, so the copy never starts a program with a window
        mine = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hidden.py")
        if os.path.isfile(mine):
            with open(mine, encoding="utf-8") as src, open(os.path.join(HOOKDIR, "hidden.py"), "w",
                                                           encoding="utf-8", newline="\n") as dst:
                dst.write(src.read())
    tool = here.replace("\\", "/")
    for n in HOOK_NAMES:
        p = os.path.join(HOOKDIR, n)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(HOOK.replace("@@PY@@", '"%s"' % py).replace("@@TOOL@@", tool))
        os.chmod(p, 0o755)
    cur = git("config", "--global", "--get", "core.hooksPath").strip()
    mine = HOOKDIR.replace("\\", "/")
    if cur and os.path.normcase(os.path.abspath(os.path.expanduser(cur))) != os.path.normcase(os.path.abspath(HOOKDIR)):
        with open(os.path.join(HOOKDIR, ".previous"), "w", encoding="utf-8", newline="\n") as f:
            f.write(cur.replace("\\", "/"))
    hidden.run(["git", "config", "--global", "core.hooksPath", mine])
    print("privacy guard installed: every commit on this PC is checked.%s"
          % (" (It hands over to the hooks that were set before: %s)" % cur if cur and cur != mine else ""))
    return 0


def cmd_uninstall():
    prev = ""
    try:
        prev = open(os.path.join(HOOKDIR, ".previous"), encoding="utf-8").read().strip()
    except OSError:
        pass
    if prev:
        hidden.run(["git", "config", "--global", "core.hooksPath", prev])
    else:
        hidden.run(["git", "config", "--global", "--unset", "core.hooksPath"])
    print("privacy guard removed; machine-wide hooks are %s again" % (prev or "unset"))
    return 0


def installed():
    cur = git("config", "--global", "--get", "core.hooksPath").strip()
    return bool(cur) and os.path.normcase(os.path.abspath(os.path.expanduser(cur))) == os.path.normcase(
        os.path.abspath(HOOKDIR)) and os.path.isfile(os.path.join(HOOKDIR, "pre-commit"))


def cmd_status(as_json):
    st = {"installed": installed(), "hooks": HOOKDIR, "never_publish_words": len(words(True)) - len(words(False)),
          "checks": ["login", "home-folder paths", "git e-mail", "private words", "never-publish words (public repos)"]}
    if as_json:
        print(json.dumps(st))
    else:
        print("privacy guard: %s" % ("ON, every commit on this PC is checked" if st["installed"] else "NOT installed"))
    return 0 if st["installed"] else 1


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    c = argv[0]
    if c == "staged":
        return cmd_staged()
    if c == "message" and len(argv) > 1:
        return cmd_message(argv[1])
    if c == "push":
        return cmd_push(argv[2] if len(argv) > 2 else (argv[1] if len(argv) > 1 else ""))
    if c == "text":
        return cmd_text("--public" in argv)
    if c == "install":
        return cmd_install()
    if c == "uninstall":
        return cmd_uninstall()
    if c == "status":
        return cmd_status("--json" in argv)
    if c == "audit":
        return cmd_audit("--quick" in argv)
    if c == "private-words":
        return cmd_private_words(argv[1:])
    if c == "drop-old-tags":
        return cmd_drop_old_tags("--yes" in argv)
    print(__doc__)
    return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
