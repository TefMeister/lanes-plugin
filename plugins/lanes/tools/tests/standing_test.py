#!/usr/bin/env python3
"""standing_test.py - the front page's "where it stands" sentence reaches the game's own page, and Out of Date sees a
page that tells an old story (F-556, 2026-12-23). A pretend GitHub (bare repos) in a temp folder; needs git; nothing
goes over the network. Exit 0 = pass."""
import datetime
import os
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
T = tempfile.mkdtemp(prefix="standing-")
CONF = os.path.join(T, "lanes.conf")
os.environ.update(LANES_CONFIG=CONF, LANES_STATE_DIR=os.path.join(T, "state"),
                  GIT_CONFIG_GLOBAL=os.path.join(T, "gitconfig"), GIT_CONFIG_SYSTEM=os.devnull)
sys.path.insert(0, TOOLS)
fails = 0
TODAY = datetime.date(2026, 12, 23)
OWNER = "someone"


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def g(cwd, *args, when=None):
    env = dict(os.environ)
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, env=env)
    if r.returncode:
        raise RuntimeError("git %s: %s" % (" ".join(args), r.stderr.decode("utf-8", "replace")))
    return r.stdout.decode("utf-8", "replace")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(text.encode("utf-8"))


def repo(name, files, when="2026-12-01T12:00:00"):
    """a bare repo on the pretend GitHub plus a clone of it in the clone root"""
    bare = os.path.join(T, "github.com", OWNER, name + ".git").replace("\\", "/")
    os.makedirs(bare)
    g(bare, "init", "-q", "--bare", "-b", "main")
    clone = os.path.join(T, "root", name)
    g(T, "clone", "-q", bare, clone)
    for rel, text in files.items():
        write(os.path.join(clone, *rel.split("/")), text)
    g(clone, "add", "-A")
    g(clone, "commit", "-q", "-m", "start", when=when)
    g(clone, "push", "-q", "-u", "origin", "HEAD:main")
    g(clone, "remote", "set-head", "origin", "main")
    return clone, bare


def on_github(bare, rel="README.md"):
    return subprocess.run(["git", "-C", bare, "show", "main:" + rel], capture_output=True).stdout.decode("utf-8")


def row(name, link, sentence, date="12-23"):
    return "| **%s** (2005) | Engine | %s | %s | [%s](https://github.com/%s/%s) |" % (name, sentence, date, link, OWNER, link)


def profile(*rows, tools=()):
    return "\n".join(["# Hello", "", "## Games", "", "| Game | Engine | Where it stands | Updated | Repo |",
                      "| --- | --- | --- | --- | --- |", *rows, "", "## Tools", "",
                      "| Tool | What it does | Where it stands | Updated | Repo |", "| --- | --- | --- | --- | --- |",
                      *tools, ""])


def main():
    write(os.path.join(T, "gitconfig"), "[user]\n\tname = t\n\temail = t@example.invalid\n[core]\n\tautocrlf = false\n"
                                        "[init]\n\tdefaultBranch = main\n")
    import standing as S

    # 1. the rows: only the game tables, only a row of its own, the date in full, the icon off
    text = profile(row("Heading Game", "heading-vr", "🥽 Guns are racked by hand (build 9)."),
                   row("Old Year", "oldyear-vr", "🔍 Early work", "12-30"),
                   row("Undated", "undated-vr", "📦 Closed", "—"),
                   "| **Folder** | Engine | 🔧 part | 12-23 | [x](https://github.com/someone/big/tree/main/part) |",
                   tools=[row("A Tool", "a-tool", "🔧 v2 is out")])
    rows = {r.repo: r for r in S.rows(text, OWNER, TODAY)}
    check(sorted(rows) == ["heading-vr", "oldyear-vr"], "rows: games with a date and a repo of their own: %s" % sorted(rows))
    check(rows["heading-vr"].sentence == "Guns are racked by hand (build 9)." and str(rows["heading-vr"].date) == "2026-12-23",
          "a row's icon is taken off and its date is whole")
    check(str(rows["oldyear-vr"].date) == "2025-12-30", "a date later than today is last year's")

    # 2. where the sentence goes on a page
    r = rows["heading-vr"]
    line = "**Newest (2026-12-23):** Guns are racked by hand (build 9)."
    page = "# G\n\nIntro.\n\n## Where it stands (2026-12-20)\n\n- by hand\n\n## Folders\n"
    new = S.updated(page, r)
    check(new.index("## Where it stands") < new.index(line) < new.index("- by hand") < new.index("## Folders"),
          "under the page's own heading, above what a person wrote there")
    check(new.replace("\n".join(S.block(r)) + "\n\n", "") == page, "nothing else on the page changes")
    check(S.updated(new, r) == new, "the same sentence again changes nothing")
    later = S.Row("heading-vr", "Reloads work too.", datetime.date(2026, 12, 25), False)
    check(S.updated(new, later).count("**Newest") == 1 and "Reloads work too." in S.updated(new, later),
          "a newer sentence takes the old one's place")
    para = "# G\n\n**Where it stands (2026-12-20): on hold.** First the other one,\nthen this.\n\n| a | b |\n"
    new = S.updated(para, r)
    check(new.index("then this.") < new.index(line) < new.index("| a | b |"), "a 'where it stands' paragraph stays whole")
    plain = "G\n\n\n\nWhere it stands (2026-12-20)\n\n\nText.\n"
    check(S.updated(plain, r).index("stands (2026-12-20)\n\n\n" + S.block(r)[0]) > 0, "a plain title without # counts too")
    none = "# G\n\nIntro.\n\n```\n## not a heading\n```\n\n## Folders\n\nx\n"
    new = S.updated(none, r)
    check(new.index("```\n\n## Where it stands") < new.index(line) < new.index("## Folders"),
          "a page without the part gets one, above its first real heading")
    bare = "# G\n\nWhat it is,\nin two lines.\n\n| a | b |\n| --- | --- |\n\nCredits: everybody.\n"
    new = S.updated(bare, r)
    check(new.index("in two lines.\n\n## Where it stands") < new.index(line) < new.index("| a | b |"),
          "a page with no headings gets it after its first paragraph, not under the credits")
    check(line in S.updated("# G", r) and line in S.updated("# G\n\nOnly this", r), "a page of one or two lines works too")
    check("\r\n" in S.updated(page.replace("\n", "\r\n"), r) and "\n\n" not in S.updated(page.replace("\n", "\r\n"), r),
          "Windows line ends stay Windows line ends")
    pr = S.Row("paused-vr", "Paused: another maker's VR mod is out", datetime.date(2026, 12, 12), True)
    says = "# G\n\n> ### ⏸️ Paused (2026-12-12)\n>\n> Use that one.\n\n## Folders\n"
    check(S.updated(says, pr) == says, "a paused game whose page says so is left alone")
    check(S.updated(S.updated(page, r), S.Row("heading-vr", "Paused for now.", TODAY, True)).count("Newest") == 0,
          "a game that is paused later does not keep its old 'Newest' line")
    check("⏸️ Paused: another maker's VR mod is out (2026-12-12)" in S.updated("# G\n\n## Folders\n", pr),
          "a paused game whose page does not say so gets the line")

    # 3. the copy itself, on a pretend GitHub; the clone it goes through is a working copy with somebody's edits in it
    prof, prof_bare = repo("profile", {"README.md": profile(
        row("Heading Game", "heading-vr", "🥽 Guns are racked by hand (build 9)."),
        row("Paused Game", "paused-vr", "⏸ Paused: another maker's VR mod is out", "12-12"),
        row("Essay", "essay-vr", "🥽 " + "very long " * 90),
        row("No Clone", "noclone-vr", "🥽 fine"), row("Kept Out", "skipped-vr", "🥽 fine"))})
    clone, bare = repo("heading-vr", {"README.md": page, "big/asset.bin": "x" * 5000, "src/a.txt": "1"})
    _, paused_bare = repo("paused-vr", {"README.md": says, "mod/README.md": "# mod\n\nStatus: work goes on\n"})
    _, essay_bare = repo("essay-vr", {"README.md": page})
    _, skipped_bare = repo("skipped-vr", {"README.md": page})
    write(CONF, "texts = %s\ntexts_owner = %s\nfrontpage = %s\nstanding = on\nstanding_skip = skipped-vr\n"
          % (os.path.join(T, "root").replace("\\", "/"), OWNER, prof.replace("\\", "/")))
    write(os.path.join(clone, "src", "a.txt"), "somebody's unsaved work")
    write(os.path.join(clone, "new.txt"), "never added")
    before = g(clone, "status", "--porcelain")
    head = g(clone, "rev-parse", "HEAD")
    done = {n: what for n, what in S.sync([], today=TODAY, dry=True)}
    check(on_github(bare) == page and "would" in done.get("heading-vr", ""), "--dry says what it would do and does nothing")
    done = {n: what for n, what in S.sync([], today=TODAY)}
    check(line in on_github(bare), "the sentence is on the game's own page on GitHub: %s" % done.get("heading-vr"))
    check(g(clone, "status", "--porcelain") == before and g(clone, "rev-parse", "HEAD") == head,
          "the working copy it went through is untouched: same branch, same unsaved files")
    check(len(g(clone, "worktree", "list").splitlines()) == 1, "no spare folder is left behind")
    check(sorted(g(bare, "ls-tree", "-r", "--name-only", "main").split()) == ["README.md", "big/asset.bin", "src/a.txt"],
          "every other file is still there")
    check(g(bare, "show", "--stat", "--format=", "main").count("|") == 1, "the commit touches the one page")
    check(on_github(paused_bare) == says and on_github(skipped_bare) == page, "paused and skipped projects: no change")
    check(on_github(essay_bare) == page and "characters" in done.get("essay-vr", ""), "an essay is not copied: %s" % done.get("essay-vr"))
    check("no copy" in done.get("noclone-vr", ""), "a project with no copy on this PC is named")
    n = g(bare, "rev-list", "--count", "main")
    S.sync([], today=TODAY)
    check(g(bare, "rev-list", "--count", "main") == n, "a second run makes no commit")

    # 4. somebody pushed in between: it is built again on top of theirs, never forced
    other = os.path.join(T, "other")
    g(T, "clone", "-q", bare, other)
    write(os.path.join(other, "src", "b.txt"), "theirs")
    g(other, "add", "-A")
    g(other, "commit", "-q", "-m", "theirs")
    write(os.path.join(prof, "README.md"), profile(row("Heading Game", "heading-vr", "🥽 Reloads work too.")))
    g(prof, "commit", "-qam", "row")
    g(prof, "push", "-q")
    real, once = S.commit_page, []

    def late(*a):
        if not once:
            once.append(1)
            g(other, "push", "-q")
        return real(*a)
    S.commit_page = late
    done = {n: what for n, what in S.sync(["heading-vr"], today=TODAY)}
    S.commit_page = real
    check("Reloads work too." in on_github(bare) and on_github(bare, "src/b.txt") == "theirs",
          "a push that came in between is kept, and the sentence still lands: %s" % done)

    # 5. a hook that refuses (the privacy guard) is not gone round
    hooks = os.path.join(T, "hooks")
    write(os.path.join(hooks, "pre-commit"), "#!/bin/sh\necho 'refused: a login name'\nexit 1\n")
    os.chmod(os.path.join(hooks, "pre-commit"), 0o755)
    g(T, "config", "--global", "core.hooksPath", hooks.replace("\\", "/"))
    write(os.path.join(prof, "README.md"), profile(row("Heading Game", "heading-vr", "🥽 A third thing.")))
    g(prof, "-c", "core.hooksPath=" + os.devnull, "commit", "-qam", "row 2")
    g(prof, "push", "-q")
    done = {n: what for n, what in S.sync(["heading-vr"], today=TODAY)}
    g(T, "config", "--global", "--unset", "core.hooksPath")
    check("A third thing." not in on_github(bare) and "refused" in done.get("heading-vr", ""),
          "a commit hook's no is a no: %s" % done.get("heading-vr"))
    check(len(g(clone, "worktree", "list").splitlines()) == 1, "and nothing is left behind after a refusal")

    # 6. Out of Date: a page that tells an old story
    old = "# G\n\n## Where it stands (2026-11-20)\n\nOld.\n"
    c, _ = repo("stale-vr", {"README.md": old}, when="2026-11-20T12:00:00")
    for i in range(3):
        write(os.path.join(c, "src", "f%d.txt" % i), "x")
        g(c, "add", "-A")
        g(c, "commit", "-q", "-m", "step %d" % i, when="2026-12-1%dT12:00:00" % i)
    g(c, "push", "-q")
    live = S.Row("stale-vr", "Works.", TODAY, False)
    f = S.flags(live, c, TODAY, copied=False)
    check(any("2026-11-20" in x for x in f), "a dated part a month behind the work is said: %s" % f)
    check(not S.flags(S.Row("stale-vr", "Works.", TODAY, False), c, datetime.date(2026, 11, 25), copied=False),
          "a few days behind is not")
    c2, _ = repo("silent-vr", {"README.md": "# G\n\nIntro.\n"})
    check(any("never says" in x for x in S.flags(S.Row("silent-vr", "Works.", TODAY, False), c2, TODAY, copied=False)),
          "a page that never says where the game stands is said")
    f = S.flags(S.Row("silent-vr", "Paused for now.", TODAY, True), c2, TODAY, copied=False)
    check(any("paused" in x for x in f), "a paused game whose page does not say so is said: %s" % f)
    f = S.flags(pr, os.path.join(T, "root", "paused-vr"), TODAY, copied=False)
    check(any(x.startswith("mod/README.md") for x in f) and not any(x.startswith("README.md") for x in f),
          "its inner mod page is read too: %s" % f)
    f = S.flags(S.Row("heading-vr", "Something newer.", TODAY, False), clone, TODAY, copied=True)
    check(any("front page" in x for x in f), "a page whose copied sentence is behind the front page is said: %s" % f)

    # 7. the end of a Keeper's round starts the copy by itself, only with the extra on, and never fails the round
    import keeper as K
    calls = []

    def told(name, *args, timeout=None):
        calls.append((name,) + args)
        raise subprocess.TimeoutExpired(name, timeout)
    K.tool = told
    K.copy_standing()
    check(calls == [("standing.py", "sync")], "a finished round starts the copy, and a copy that hangs is only said: %s" % calls)
    write(CONF, "texts_owner = %s\nfrontpage = %s\nstanding = off\n" % (OWNER, prof.replace("\\", "/")))
    K.copy_standing()
    check(len(calls) == 1, "with the extra off nothing is copied")

    print("standing_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
    return 1 if fails else 0


def forget(func, path, _):
    os.chmod(path, stat.S_IWRITE)
    func(path)


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(T, onerror=forget)
    sys.exit(code)
