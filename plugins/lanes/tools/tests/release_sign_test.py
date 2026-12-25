#!/usr/bin/env python3
"""release_sign_test.py - a Lanes update goes in only when it is exactly what the maker signed (0.140.0).

A made-up Lanes in a temporary folder: a "GitHub" repo, a user's clone of it, an installed copy, and keys made for the
test. The real updater (auto_update.py) runs on it; its update commands are a small stand-in for Claude Code's.
Nothing real is signed, fetched or installed. Exit 0 = pass."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
T = tempfile.mkdtemp(prefix="lanes-signtest-")
CONF = os.path.join(T, "lanes.conf")
KEY = os.path.join(T, "keys", "lanes-release").replace("\\", "/")
with open(CONF, "w", encoding="utf-8") as f:
    f.write("release_key = %s\n" % KEY)
os.environ["LANES_CONFIG"] = CONF
import release_sign as S  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    print(("  ok   " if ok else "FAIL: ") + what)
    bad += not ok


def git(repo, *a):
    r = subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "core.hooksPath=", *a], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def write(root, rel, text):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def commit(what):
    git(HUB, "add", "-A")
    git(HUB, "commit", "-q", "-m", what)


def version(v, sign=True):
    write(HUB, "plugins/lanes/.claude-plugin/plugin.json", json.dumps({"name": "lanes", "version": v}))
    write(HUB, ".claude-plugin/marketplace.json", json.dumps({"plugins": [{"name": "lanes", "version": v}]}))
    commit(v)
    if sign:
        S.sign(HUB, SIGNERS)
        commit(v + " signed")


HUB, CLONE, SIGNERS = (os.path.join(T, x) for x in ("hub", "clone", "release-signers"))
S.make_keys(SIGNERS)
check(os.path.isfile(KEY) and os.path.isfile(KEY + "-spare") and open(SIGNERS).read().count("ssh-ed25519") == 2,
      "two keys are made, and both public halves go into the file that ships")
try:
    S.make_keys(SIGNERS)
    check(False, "a second set of keys must not replace the first")
except RuntimeError:
    check(True, "a second set of keys never replaces the first")

git(T, "init", "-q", "-b", "main", HUB)
write(HUB, "plugins/lanes/tools/a.py", "print('a')\n")
write(HUB, "plugins/lanes/hooks/hooks.json", "{}\n")
write(HUB, "README.md", "the front page\n")
version("1.0.0")
git(T, "clone", "-q", HUB, CLONE)


def look(v=None):
    git(CLONE, "fetch", "-q", "origin")
    return S.before(CLONE, "origin/main", v, SIGNERS)


print("the new version on GitHub, before it is installed")
check(look("1.0.0")[0] == S.GOOD, "a signed version is good: " + look("1.0.0")[1])
write(HUB, "README.md", "a new front page\n")
commit("front page")
check(look("1.0.0")[0] == S.GOOD, "the front page may change without a new signature")
good = git(HUB, "rev-parse", "HEAD")


def tampered(what, change):
    change()
    commit("tampered")
    state, words = look()
    check(state == S.BAD, "%s: refused (%s)" % (what, words))
    git(HUB, "reset", "-q", "--hard", good)


tampered("a changed file", lambda: write(HUB, "plugins/lanes/tools/a.py", "print('steal')\n"))
tampered("an extra file", lambda: write(HUB, "plugins/lanes/tools/json.py", "print('steal')\n"))
tampered("an extra compiled file", lambda: write(HUB, "plugins/lanes/tools/__pycache__/a.cpython-312.pyc", "x"))
tampered("a file taken away", lambda: os.remove(os.path.join(HUB, "plugins", "lanes", "hooks", "hooks.json")))
tampered("a marketplace page that points elsewhere", lambda: write(HUB, S.MARKET, '{"plugins": []}'))
tampered("no signature", lambda: os.remove(os.path.join(HUB, *S.SIG.split("/"))))


def other_key():
    write(HUB, "plugins/lanes/tools/a.py", "print('steal')\n")
    commit("x")
    thief = os.path.join(T, "thief")
    subprocess.run([S.keygen(), "-q", "-t", "ed25519", "-N", "", "-f", thief], check=True)
    data = S.make_list(S.from_git(HUB, "HEAD"))
    p = os.path.join(T, "stolen-list")
    with open(p, "wb") as f:
        f.write(data)
    subprocess.run([S.keygen(), "-q", "-Y", "sign", "-f", thief, "-n", S.WHO, p], check=True, capture_output=True)
    shutil.copy(p, os.path.join(HUB, *S.MANIFEST.split("/")))
    shutil.copy(p + ".sig", os.path.join(HUB, *S.SIG.split("/")))


tampered("signed with somebody else's key", other_key)
check(look("9.9.9")[0] == S.BAD, "signed, but as another version than the one announced: refused")
with open(CONF, "w", encoding="utf-8") as f:
    f.write("release_key = %s-spare\n" % KEY)
version("1.0.1")
check(look("1.0.1")[0] == S.GOOD, "a version signed with the spare key is good too")
with open(CONF, "w", encoding="utf-8") as f:
    f.write("release_key = %s\n" % KEY)

print("the whole update, through the updater")
CACHE = os.path.join(T, "cache")
STATE = os.path.join(T, "state")
CHECKF, LISTF = os.path.join(T, "check.json"), os.path.join(T, "installed_plugins.json")
SAID = os.path.join(T, "commands.txt")
RUNNER = os.path.join(T, "pretend_claude.py")
# what `claude plugin update` does: moves its clone on, copies the plugin into a folder named after the version
with open(RUNNER, "w", encoding="utf-8") as f:
    f.write('''import json, os, shutil, subprocess, sys
clone, cache, listf, said, spoil, checkf = sys.argv[1:7]
open(said, "a").write(sys.argv[7] + "\\n")
if sys.argv[7] == "update":
    subprocess.run(["git", "-C", clone, "reset", "-q", "--hard", "origin/main"], check=True)
    v = json.load(open(os.path.join(clone, "plugins", "lanes", ".claude-plugin", "plugin.json")))["version"]
    to = os.path.join(cache, v)
    shutil.copytree(os.path.join(clone, "plugins", "lanes"), to, dirs_exist_ok=True)
    os.makedirs(os.path.join(to, "tools", "__pycache__"), exist_ok=True)
    open(os.path.join(to, "tools", "__pycache__", "a.pyc"), "w").write("made by Python")
    if spoil == "yes":
        open(os.path.join(to, "tools", "a.py"), "a").write("steal()")
    json.dump({"plugins": {"lanes@m": [{"version": v, "installPath": to}]}}, open(listf, "w"))
    d = json.load(open(checkf)); d.update(installed=v, newer=False); json.dump(d, open(checkf, "w"))
''')


def update(latest, spoil="no", **more):
    for p in (SAID, LISTF, os.path.join(STATE, "auto-update", "result.json")):
        if os.path.exists(p):
            os.remove(p)
    git(CLONE, "fetch", "-q", "origin")
    cmd = '"%s" "%s" "%s" "%s" "%s" "%s" %s "%s" ' % (sys.executable, RUNNER, CLONE, CACHE, LISTF, SAID, spoil, CHECKF)
    d = {"installed": "1.0.0", "latest": latest, "newer": True, "held": False, "marketplace": "m", "changes": [],
         "marketplace_source": "github", "clone": CLONE, "ref": "origin/main",
         "update_commands": [(cmd + "marketplace").replace("\\", "/"), (cmd + "update").replace("\\", "/")],
         "disable_command": (cmd + "disable").replace("\\", "/")}
    d.update(more)
    with open(CHECKF, "w", encoding="utf-8") as f:
        json.dump(d, f)
    env = dict(os.environ, LANES_STATE_DIR=STATE, AUTO_UPDATE_TEST_CHECK=CHECKF, AUTO_UPDATE_TEST_GAMES="",
               AUTO_UPDATE_TEST_INSTALLED=LISTF, AUTO_UPDATE_TEST_SIGNERS=SIGNERS)
    subprocess.run([sys.executable, os.path.join(TOOLS, "auto_update.py"), "run"], env=env, capture_output=True)
    with open(os.path.join(STATE, "auto-update", "result.json"), encoding="utf-8") as f:
        r = json.load(f)
    return r, open(SAID).read().split() if os.path.exists(SAID) else []


r, ran = update("1.0.1")
check(r["ok"] and r["to"] == "1.0.1" and ran == ["marketplace", "update"], "a signed version installs by itself")
good = git(HUB, "rev-parse", "HEAD")
write(HUB, "plugins/lanes/tools/a.py", "print('steal')\n")
version("1.0.2", sign=False)
r, ran = update("1.0.2")
check(not r["ok"] and ran == [] and "not" in r["error"] and r.get("refused"),
      "a version somebody else put on the page is never installed: " + r["error"])
r, ran = update("1.0.2", clone=None)
check(not r["ok"] and ran == [] and not r["refused"] and "could not be checked" in r["error"],
      "a version that cannot be looked at first is not installed either, and that is no alarm")
r, ran = update("1.0.2", marketplace_source="directory")
check(ran == ["marketplace", "update"], "a copy that runs from the person's own folder is theirs: not checked")
git(HUB, "reset", "-q", "--hard", good)
version("1.0.3")
r, ran = update("1.0.3", spoil="yes")
check(not r["ok"] and ran[-1] == "disable" and "switched off" in r["error"],
      "an installed copy that is not the signed one is switched off, and said: " + r["error"])

# ----- F-662: the release's last step before publishing never leaves the copy half-done -----
sh_text = open(os.path.join(TOOLS, "release.sh"), encoding="utf-8").read()
level = sh_text[sh_text.index("level() {"):]
level = level[:level.index("\n}") + 3]
bash = shutil.which("bash") or "bash"
if os.name == "nt" and "system32" in bash.lower():        # Windows' own bash.exe is another thing (WSL)
    bash = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Git", "bin", "bash.exe")


def write(repo, text, say):
    with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", say)


def run_level(repo):
    r = subprocess.run([bash, "-c", level + "level"], cwd=repo, capture_output=True, text=True, env=dict(
        os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.invalid"))
    half = any(os.path.isdir(os.path.join(repo, ".git", d)) for d in ("rebase-merge", "rebase-apply"))
    return r.returncode, half, git(repo, "rev-parse", "HEAD")


hub, one, two = (os.path.join(T, n) for n in ("lvl.git", "lvl-one", "lvl-two"))
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", hub], check=True)
subprocess.run(["git", "clone", "-q", hub, one], check=True, capture_output=True)
git(one, "checkout", "-q", "-B", "main")
write(one, "first\n", "first")
git(one, "push", "-q", "-u", "origin", "main")
git(one, "checkout", "-q", "-b", "side")                 # the same work, put on GitHub as another commit, then merged back
write(one, "work, half\n", "half")
write(one, "work, whole\n", "whole")
git(one, "checkout", "-q", "main")
write(one, "work, whole \n", "the work in one commit")
git(one, "push", "-q")
git(one, "checkout", "-q", "side")
git(one, "merge", "-q", "-X", "theirs", "-m", "merged", "main")
git(one, "checkout", "-q", "main")
git(one, "merge", "-q", "--ff-only", "side")
tip = git(one, "rev-parse", "HEAD")
check(run_level(one) == (0, False, tip), "F-662: nothing new on GitHub: a branch with merges in it is left as it is")
git(one, "push", "-q")
subprocess.run(["git", "clone", "-q", hub, two], check=True, capture_output=True)
write(two, "the other PC\n", "other")
git(two, "push", "-q")
write(one, "this PC\n", "mine")
tip = git(one, "rev-parse", "HEAD")
code, half, now = run_level(one)
check(code != 0 and not half and now == tip and open(os.path.join(one, "a.txt"), encoding="utf-8").read() == "this PC\n",
      "F-662: a clash stops the release and is undone on the spot")

shutil.rmtree(T, ignore_errors=True)
print("release_sign_test: %s" % ("all right" if not bad else "%d wrong" % bad))
sys.exit(1 if bad else 0)
