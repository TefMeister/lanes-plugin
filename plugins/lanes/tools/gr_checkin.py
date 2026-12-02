#!/usr/bin/env python3
"""gr_checkin.py - the script half of a /gr CHECK-IN pass (0.127.0, issue #25).

A timed full scan on the Workshop PC found the research check-ins mostly the same job three helpers did by hand: ask
GitHub whether the known sources moved since the last pass. Web searches were the slowest part and found nothing.

    python gr_checkin.py <project folder> [--since YYYY-MM-DD] [--json]

reads every GitHub link (owner/repo) in the project's research notes (`external-research/` and `engine-research/`,
at the repo's root), takes the date of the last pass from `external-research/INDEX.md` ("Last `/gr` pass:
YYYY-MM-DD", the newest one) unless --since is given, and asks GitHub, through the gh command, for each repo's commits
and newest release since then. It prints the ones that moved (newest commit and release, with dates) and one line
for the rest. Read only: it writes nothing. A check-in then reads only what moved; a search is still the person's
or the session's call. Tests set LANES_GR_FAKE (JSON {"owner/repo": {"commits": [...], "release": {...}}}).
"""
import concurrent.futures
import json
import os
import re
import subprocess
import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window

LINK = re.compile(r"github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]+)")
LAST_PASS = re.compile(r"Last `?/gr`? pass:\s*\**\s*(\d{4}-\d\d-\d\d)")
NOT_REPOS = {"orgs", "users", "settings", "topics", "search", "marketplace", "sponsors", "features", "about"}
MAX_REPOS = 60          # a research folder with more links than this is cut, oldest-mentioned last
WORKERS = 8
GH_TIMEOUT_S = 40


def notes(folder):
    for sub in ("external-research", "engine-research"):
        top = os.path.join(folder, sub)
        for root, _, files in os.walk(top):
            for f in files:
                if f.lower().endswith((".md", ".txt")):
                    yield os.path.join(root, f)


def repos_in(folder):
    seen = []
    for path in notes(folder):
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for owner, repo in LINK.findall(text):
            repo = re.sub(r"\.git$", "", repo.rstrip("."))
            key = "%s/%s" % (owner, repo)
            if owner.lower() not in NOT_REPOS and key.lower() not in (s.lower() for s in seen):
                seen.append(key)
    return seen[:MAX_REPOS]


def last_pass(folder):
    try:
        text = open(os.path.join(folder, "external-research", "INDEX.md"), encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    dates = LAST_PASS.findall(text)
    return max(dates) if dates else ""


def gh(path):
    try:
        r = hidden.run(["gh", "api", path], capture_output=True, text=True, timeout=GH_TIMEOUT_S, encoding="utf-8",
                       errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)
    if r.returncode != 0:
        return None, ((r.stderr or "").strip().splitlines() or ["gh failed"])[-1][:120]
    try:
        return json.loads(r.stdout or "null"), ""
    except ValueError:
        return None, "not JSON"


def look(repo, since):
    fake = os.environ.get("LANES_GR_FAKE")
    if fake:
        d = json.load(open(fake, encoding="utf-8")).get(repo, {})
        commits, release, err = d.get("commits", []), d.get("release"), d.get("error", "")
    else:
        commits, err = gh("repos/%s/commits?since=%sT00:00:00Z&per_page=3" % (repo, since))
        rel, err2 = gh("repos/%s/releases?per_page=1" % repo)
        release = rel[0] if isinstance(rel, list) and rel else None
        err = err or ""
        commits = commits if isinstance(commits, list) else []
    newest = commits[0] if commits else None
    out = {"repo": repo, "commits": len(commits), "error": err}
    if newest:
        c = newest.get("commit", {})
        out["newest"] = "%s %s" % ((c.get("committer") or {}).get("date", "")[:10],
                                   (c.get("message") or "").splitlines()[0][:100] if c.get("message") else "")
    if release and (release.get("published_at") or "")[:10] >= since:
        out["release"] = "%s %s" % (release.get("published_at", "")[:10], release.get("tag_name", ""))
    return out


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    folder = argv[0]
    since = argv[argv.index("--since") + 1] if "--since" in argv else last_pass(folder)
    if not since:
        print("no date of a last pass in %s/external-research/INDEX.md: give --since YYYY-MM-DD" % os.path.basename(
            os.path.abspath(folder)))
        return 2
    repos = repos_in(folder)
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(lambda r: look(r, since), repos))
    if "--json" in argv:
        print(json.dumps({"since": since, "results": results}, indent=1))
        return 0
    moved = [r for r in results if r.get("commits") or r.get("release")]
    failed = [r for r in results if r.get("error") and not (r.get("commits") or r.get("release"))]
    print("%s: %d GitHub source(s) in its research notes, checked since the last pass (%s)"
          % (os.path.basename(os.path.abspath(folder)), len(repos), since))
    for r in moved:
        print("   MOVED  %s: %s%s" % (r["repo"], ("%d+ commit(s), newest %s" % (r["commits"], r["newest"]))
                                       if r.get("commits") else "no commits",
                                       ("; release %s" % r["release"]) if r.get("release") else ""))
    for r in failed:
        print("   ?      %s: could not ask GitHub (%s)" % (r["repo"], r["error"]))
    print("   %d did not move." % (len(results) - len(moved) - len(failed)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
