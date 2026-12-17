#!/usr/bin/env python3
"""od_false_alarms_test.py - the four false alarms of the 2026-12-14 Out of Date scan stay gone (F-447, 0.137.1):
a paused row naming another maker's version, clean-up commits counted as work, "not released yet" said about another
project, and a script outside the add-on's zip counted against its download. Everything in a temp folder; needs git.
Exit 0 = pass."""
import datetime
import os
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["LANES_GU_NO_NET"] = "1"
fails = 0


def check(ok, what):
    global fails
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def g(repo, *args):
    subprocess.run(["git", "-C", repo] + list(args), check=True, capture_output=True)


def commit(repo, name, text, subject, when=None):
    path = os.path.join(repo, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(text + "\n")
    g(repo, "add", "-A")
    env = dict(os.environ)
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    subprocess.run(["git", "-C", repo, "commit", "-q", "-m", subject], check=True, capture_output=True, env=env)


def new_repo(root, name):
    repo = os.path.join(root, name)
    os.makedirs(repo)
    for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
              ["config", "core.autocrlf", "false"]):
        g(repo, *a)
    return repo


def main():
    import gu_texts as T
    import od
    t = tempfile.mkdtemp(prefix="od-test-")

    # 1. "not released yet" about ANOTHER project is no claim about this one
    page = ("# App\n\nWorks with our [Silent Hill 2 VR project](https://github.com/someone/silent-hill-2-remake-vr);\n"
            "it is not released yet, so for now use the test build.\n")
    check(not T.says_unreleased(page, "the-app"), "a line about another project's release is not read as ours")
    check(T.says_unreleased("# App\n\nNothing here is released yet, not released yet.\n", "the-app"),
          "a page that says it of itself is still caught")
    check(T.says_unreleased("See [the app](https://github.com/someone/the-app): not released yet.\n", "the-app"),
          "a link to the page's own repo does not excuse it")

    # 2. clean-up commits are not work; real commits are
    repo = new_repo(t, "scope")
    commit(repo, "src/a.txt", "1", "start", "2026-10-01T12:00:00")
    commit(repo, "src/a.txt", "2", "Privacy: the home PC's login and home-folder paths taken out", "2026-10-25T12:00:00")
    commit(repo, "src/a.txt", "3", "Commit IDs pointing into repos whose history was cleaned (2026-10-25) now name the new commits",
           "2026-10-26T12:00:00")
    commit(repo, "src/a.txt", "4", "Privacy: the home PC is named in plain words", "2026-10-28T12:00:00")
    commit(repo, "src/a.txt", "5", "the scope draws its reticle in both eyes", "2026-10-29T12:00:00")
    work = T.work_since(repo, "", datetime.date(2026, 10, 14))
    check([s for s, _ in work] == ["the scope draws its reticle in both eyes"],
          "three clean-up commits and one real one since the row's date: one commit of work (%d found)" % len(work))

    # 3. a paused row names someone else's version
    owner = "someone"
    readme = os.path.join(t, "README.md")
    row = ("| **Old Game** (2005) | Engine | %s | 12-12 | [old-game-vr](https://github.com/someone/old-game-vr) |\n")
    with open(readme, "w", encoding="utf-8") as f:
        f.write(row % "⏸ Paused: another maker's VR port is out (0.1.0)")
    rels = {"old-game-vr": {"tagName": "v0.3.0"}}
    out = T.summary_pages([readme], {}, rels, datetime.date(2026, 12, 14), owner)
    check(not out.get("old-game-vr"), "a paused row naming another maker's 0.1.0 is not 'behind our v0.3.0': %s" % out)
    with open(readme, "w", encoding="utf-8") as f:
        f.write(row % "🔧 0.1.0: the first build that shows the game in the headset")
    out = T.summary_pages([readme], {}, rels, datetime.date(2026, 12, 14), owner)
    check(any("older version" in x for x in out.get("old-game-vr", [])), "a live row naming our old 0.1.0 is still caught")

    # 4. a script outside the add-on's zip does not count against the download; one inside it does
    kit = new_repo(t, "kit")
    os.makedirs(os.path.join(kit, "dist"))
    with open(os.path.join(kit, "panels.py"), "w") as f:
        f.write("x = 1\n")
    with open(os.path.join(kit, "forge.py"), "w") as f:
        f.write("y = 1\n")
    with zipfile.ZipFile(os.path.join(kit, "dist", "kit-0.20.0.zip"), "w") as z:
        z.write(os.path.join(kit, "panels.py"), "panels.py")
    g(kit, "add", "-A")
    g(kit, "commit", "-q", "-m", "0.20.0")
    g(kit, "tag", "v0.20.0")
    commit(kit, "forge.py", "y = 2", "Forge: drawn lines no longer come out dotted")
    got = od.code_changes_since(kit, "v0.20.0", "HEAD")
    check(got == (0, ""), "a change to a script that is not in the zip leaves the download current: %s" % (got,))
    commit(kit, "panels.py", "x = 2", "Panels: a new button")
    got = od.code_changes_since(kit, "v0.20.0", "HEAD")
    check(got == (1, "Panels: a new button"), "a change to a file that IS in the zip counts: %s" % (got,))
    plain = new_repo(t, "plain")
    commit(plain, "app.py", "a = 1", "start")
    g(plain, "tag", "v1.0.0")
    commit(plain, "app.py", "a = 2", "a real change")
    check(od.code_changes_since(plain, "v1.0.0", "HEAD") == (1, "a real change"),
          "a repo that keeps no zip is judged as before")

    print("od_false_alarms_test: " + ("all passed" if not fails else f"{fails} failed"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
