#!/usr/bin/env python3
"""safe_get.py - the one door every Lanes download goes through: two checks, both must agree (0.140.0, 2026-12-25).

Asked for by the maintainer, 2026-12-25: "some sort of a double security check on everything we download ... it would
have to be something that works for every user, not just us whenever downloading, installing or updating something".

  1. Is it exactly the one we tried?          safe_list.py + known-good.json: a fingerprint or a source commit
  2. Does this PC see anything wrong with it?  safe_checks.py: the virus scanner, the makers' signatures, the public
                                              list of bad packages, and VirusTotal for whoever switched that on
The file lands in a waiting folder. Nothing is unpacked, built or run until both agree.
  GREEN   both agree: it goes in.
  RED     another file than the one we tried, or something was found: removed, never installed, no way round it.
  YELLOW  not on our list, or a check could not run: never goes in by itself. The person decides: `allow` below.

    python safe_get.py get <what> [--to <folder>]   get something on our list, through both checks. <what>:
                                                 pip:<name>   git:<owner>/<repo>   url:<address>
                                                 release:<owner>/<repo>/<file>
    python safe_get.py words uvx:<tool>          the words that make uvx run exactly the listed version
    python safe_get.py list                      what is on our list, with its numbers
    python safe_get.py got                       what this PC got through this door
    python safe_get.py look <what>               check something that is NOT on our list, install nothing. <what>:
                                                 github:<owner>/<repo>[@<tag or commit>]  pip:<name>[==<version>]
                                                 winget:<id>[@<version>]  file:<a file or folder already here>
    python safe_get.py allow <key> --quote "<the person's own words>"     their yes, for exactly that one thing
    python safe_get.py allow scanner --quote "..."    this PC has no scanner we can ask: go on without one
    python safe_get.py bad-here                  one line per thing got here that has turned bad since (session start)
    python safe_get.py lint                      is the list whole (release.sh asks)
  Keeping the list (the maker of Lanes, /gu):  safe_record.py

For the other tools: release(), take(), git_at(), url_file(), pip_venv(), pip_user(), winget(), hf_commit(),
hf_check(), uvx().
Each raises Refused with plain words. On or off: the extra `safe_downloads` (off: check 2 and the guard on Claude's own
downloads rest; our list still says which version is fetched and what its fingerprint must be).
Tests set LANES_KNOWN_GOOD, LANES_SAFE_FAKE, LANES_SAFE_RELEASES (a JSON file standing in for GitHub), LANES_STATE_DIR.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)
import safe_checks as C  # noqa: E402
import safe_model as M  # noqa: E402
import safe_list as L  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
GH = "https://github.com/"
API = "https://api.github.com/repos/"
GREEN, YELLOW, RED = "GREEN", "YELLOW", "RED"

# ---- settings (named numbers, one place) ----------------------------------------------------------
NET_TIMEOUT_S = 120
WAITING = ".lanes-waiting-"
RUN_TIMEOUT_S = 2 * 60 * 60
WAIT_DAYS = 7                   # a new version is this old before it may go on our list
DATA_ONLY = (".safetensors", ".gguf", ".bvh")    # numbers, not programs: the fingerprint is the whole check
LEFTOVER_H = 24                 # a waiting folder this old was left by a download that was cut off
MOVE_TRIES = 10                 # the scanner may still hold a file it just read
MOVE_WAIT_S = 0.5
QUOTE_MAX = 300


class Refused(RuntimeError):
    """color: YELLOW or RED; key: what `allow` takes (YELLOW only)"""

    def __init__(self, color, what, why, key=None):
        self.color, self.what, self.why, self.key = color, what, why, key
        text = "%s: %s was not installed: %s." % (color, what, why)
        if color == YELLOW and key:
            text += (" Ask the person first; only with their yes: python \"%s\" allow %s --quote \"<their words>\", "
                     "then run this again. Nobody there to ask: skip it and say so at the end."
                     % (os.path.join(HERE, "safe_get.py").replace("\\", "/"), key))
        super().__init__(text)


# ---- what this PC keeps ---------------------------------------------------------------------------
def folder():
    return os.path.join(C.state_dir(), "downloads")     # made when something is written: looking leaves no trace


def _read(name, default):
    try:
        with open(os.path.join(folder(), name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name, data):
    p = os.path.join(folder(), name)
    os.makedirs(folder(), exist_ok=True)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(p + ".tmp", p)


def allowed(key):
    return key in _read("allowed.json", {})


def allow(key, quote):
    a = _read("allowed.json", {})
    a[key] = {"when": time.strftime("%Y-%m-%d %H:%M"), "quote": quote[:QUOTE_MAX]}
    _write("allowed.json", a)


def remember_refusal(number, version, why):
    """kept apart from the holding folder: emptying that must not make a refusal forgotten (0.140.2)"""
    r = _read("refused.json", {})
    r[number] = {"pinned": version, "why": why[:QUOTE_MAX], "when": time.strftime("%Y-%m-%d %H:%M")}
    _write("refused.json", r)


def forget_refusal(number):
    r = _read("refused.json", {})
    if r.pop(number, None) is None:
        return False
    _write("refused.json", r)
    return True


def note(entry, version, where=""):
    """write down that this PC got it, so a thing that turns bad later can be named here"""
    g = [x for x in _read("got.json", []) if x.get("id") != entry["id"]]
    g.append({"id": entry["id"], "source": entry["source"], "version": version, "where": where,
              "when": time.strftime("%Y-%m-%d %H:%M")})
    _write("got.json", g)


def switched_on():
    try:
        import features
        return features.is_on("safe_downloads")
    except Exception:  # noqa: BLE001 - in doubt, check
        return True


def rmtree(path):
    """git keeps read-only files, which Windows will not delete as they are"""
    def again(fn, p, _):
        try:
            os.chmod(p, stat.S_IWRITE)
            fn(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=again)


def waiting(near=None):
    """A folder of its own for one download. `near`: the folder it will end up in, so a file of many GB waits on the
    drive that has room for it and moves in at once."""
    base = near or os.path.join(folder(), "waiting")
    os.makedirs(base, exist_ok=True)
    for n in os.listdir(base):
        old = os.path.join(base, n)
        if n.startswith(WAITING) and time.time() - os.path.getmtime(old) > LEFTOVER_H * 3600:
            rmtree(old)
    return tempfile.mkdtemp(prefix=WAITING, dir=base)


def move_in(src, dest):
    """on one drive (waiting(near=...)), so it is one step: never half a copy"""
    for i in range(MOVE_TRIES):
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            if i == MOVE_TRIES - 1:
                raise
            time.sleep(MOVE_WAIT_S)


# ---- the network ----------------------------------------------------------------------------------
def gh_json(path):
    """GitHub's answer about a repo; through the gh program when the open door has had enough for this hour"""
    fk = os.environ.get("LANES_SAFE_RELEASES")
    if fk:
        with open(fk, encoding="utf-8") as f:
            return json.load(f).get(path)
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json",
                                                      "User-Agent": "lanes-plugin"})
    try:
        with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        try:
            r = hidden.run(["gh", "api", "repos/" + path], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=NET_TIMEOUT_S)
        except OSError:                          # no gh on this PC: say what GitHub said, not that gh is missing
            raise e from None
        if r.returncode:
            raise
        return json.loads(r.stdout)


def fetch(url, dest):
    """download and return the SHA-256 of what came in"""
    h = hashlib.sha256()
    if url.startswith("file:") or os.path.isfile(url):          # tests hand a local file
        shutil.copyfile(url.replace("file:", "", 1), dest)
        return sha_of(dest)
    req = urllib.request.Request(url, headers={"User-Agent": "lanes-plugin"})
    with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as r, open(dest, "wb") as o:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            h.update(b)
            o.write(b)
    return h.hexdigest()


def sha_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---- check 1: our list ----------------------------------------------------------------------------
def entry_of(kind, source, what=None):
    e = L.find(kind, source)
    if e and e.get("bad"):
        raise Refused(RED, what or source, "%s turned bad: %s" % (e["id"], e["bad"]))
    return e


def need(kind, source, what=None):
    e = entry_of(kind, source, what)
    if not e:
        raise Refused(YELLOW, what or source, "it is not on our list of tried downloads yet; a later Lanes version may "
                      "bring it")
    why = held().stopped(e)
    if why:
        raise Refused(RED, what or source, why)
    return e


# ---- check 2: this PC -----------------------------------------------------------------------------
def check_two(path, what, entry=None, packages=None, sha=None):
    """raise Refused, or return the plain words of every check that ran"""
    if not switched_on():
        return ["this PC's own check is switched off (safe_downloads)"]
    said = []
    results = [("scanner", C.scan(path))]
    if results[0][1][0] != C.BAD:
        results.append(("signature", C.signatures(path, (entry or {}).get("signer"))))
        model = M.look(path, (entry or {}).get("loads", ()))        # orders hidden in a model file (0.141.0)
        if model:
            results.append(("model", model))
        if packages:
            results.append(("packages", C.known_bad(packages)))
        if sha and _vt_on():
            state, words = C.virustotal(sha, L.flagged_by(entry, sha))
            if state != C.UNKNOWN:
                results.append(("virustotal", (state, words)))
    for name, (state, words) in results:
        said.append(words)
        if state == C.BAD:
            raise Refused(RED, what, words)
        if state == C.UNKNOWN and not allowed(name):
            raise Refused(YELLOW, what, words, name)
    return said


def _vt_on():
    try:
        import features
        return features.is_on("virustotal")
    except Exception:  # noqa: BLE001
        return False


# ---- the doors ------------------------------------------------------------------------------------
def release(repo):
    """The release our list names, in the shape GitHub gives it, holding only the files our list knows; None when the
    repo is not on the list or its page has nothing. Tools use it where they used to ask for "the latest"."""
    e = entry_of("release", repo)
    if not e:
        return None
    rel = gh_json("%s/releases/tags/%s" % (repo, e["version"]))
    if not rel:
        return None
    return dict(rel, assets=[a for a in rel.get("assets") or [] if a.get("name") in e["files"]])


def _file(url, name, want, entry, dest_dir, what):
    w = waiting(dest_dir)
    try:
        tmp = os.path.join(w, name)
        have = fetch(held().held_file(want) or url, tmp)        # the very file that was looked at, when there is one
        if have != want:
            raise Refused(RED, what, "it is not the file we tried: its fingerprint is %s..., ours is %s... "
                          "(%s). Somebody changed it, or the download broke" % (have[:12], want[:12], entry["id"]))
        if not name.lower().endswith(DATA_ONLY):
            named = L.flagged_by(entry, have)
            if named and not L.ours(entry) and not allowed("flagged:" + entry["id"]):
                raise Refused(YELLOW, what, "%d virus scanner(s) named it when we tried it (%s); the many others and "
                              "Windows' own found nothing. Tools that reach into a running game often look like "
                              "that to a scanner, so it is no proof either way: it waits for your own yes"
                              % (len(named), ", ".join(named[:4])), "flagged:" + entry["id"])
            check_two(tmp, what, entry, sha=have)
        dest = os.path.join(dest_dir, name)
        move_in(tmp, dest)
        return dest
    except OSError as e:
        if C.held_back(e):
            raise Refused(RED, what, "the antivirus on this PC holds it back")
        raise
    finally:
        rmtree(w)


def take(repo, name, dest_dir, rel=None):
    """one file of the listed release, checked twice, in dest_dir; returns its path"""
    e = need("release", repo)
    want = e["files"].get(name)
    if not want:
        raise Refused(YELLOW, name, "it is not on our list of tried downloads")
    rel = rel or release(repo) or {}
    a = next((x for x in rel.get("assets") or [] if x.get("name") == name), None)
    if not a:
        raise RuntimeError("%s %s has no file %s any more" % (repo, e["version"], name))
    said = str(a.get("digest") or "")
    if said.startswith("sha256:") and said[7:].lower() != want:        # GitHub names another file: not even fetched
        raise Refused(RED, name, "GitHub now holds another file under this name than the one we tried (%s)" % e["id"])
    p = _file(a["browser_download_url"], name, want, e, dest_dir, name)
    note(e, e["version"], dest_dir)
    return p


def url_file(url, dest_dir):
    e = need("url", url, url.rsplit("/", 1)[-1])
    p = _file(url, url.rsplit("/", 1)[-1], e["sha256"], e, dest_dir, url.rsplit("/", 1)[-1])
    note(e, e.get("version", ""), dest_dir)
    return p


def run(cmd, cwd=None, env=None):
    r = hidden.run([str(c) for c in cmd], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
                   errors="replace", timeout=RUN_TIMEOUT_S)
    if r.returncode:
        raise RuntimeError(((r.stderr or r.stdout or "").strip().splitlines() or ["failed"])[-1][:300])
    return r.stdout.strip()


def git_get(url, commit, dest):
    """exactly this commit, nothing newer, and proof that this is what lies there now"""
    os.makedirs(dest, exist_ok=True)
    if not os.path.isdir(os.path.join(dest, ".git")):
        run(["git", "init", "-q", dest])
    try:
        run(["git", "-C", dest, "-c", "protocol.version=2", "fetch", "-q", "--depth", "1", url, commit])
    except RuntimeError as e:
        if re.search(r"not our ref|couldn't find remote ref|unadvertised object", str(e), re.I):      # F-654
            raise Refused(YELLOW, url, "its maker no longer keeps the version we tried (%s) on GitHub, so it cannot be got. "
                                       "Nothing newer is taken instead; tell the makers of Lanes" % commit[:12]) from None
        raise
    run(["git", "-C", dest, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", "FETCH_HEAD"])
    have = run(["git", "-C", dest, "rev-parse", "HEAD"])
    if have != commit:
        raise Refused(RED, url, "asked for %s and got %s" % (commit[:12], have[:12]))


def git_at(repo, dest, url=None):
    """The listed commit of a repo in dest; returns the full commit. A copy that is there already moves to it (its own
    changes are never thrown away: git says no and so does this)."""
    e = need("git", repo)
    commit, url = e["commit"], url or e.get("url") or GH + repo + ".git"
    there = os.path.isdir(os.path.join(dest, ".git"))
    if there and _head(dest) == commit:
        note(e, commit, dest)
        return commit
    w = waiting(os.path.dirname(os.path.abspath(dest)))
    try:
        new = os.path.join(w, "src")
        git_get(held().held_git(e) or url, commit, new)
        check_two(new, repo, e)
        if there:
            if _ahead(dest, commit):            # the person's own, newer copy stays, but it is looked at too (0.140.2)
                check_two(dest, repo, e)
                return _head(dest)
            run(["git", "-C", dest, "fetch", "-q", "--depth", "1", new, "HEAD"])
            run(["git", "-C", dest, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", commit])
        else:
            run(["git", "-C", new, "remote", "add", "origin", url])
            if os.path.isdir(dest) and not os.listdir(dest):
                os.rmdir(dest)
            move_in(new, dest)
        note(e, commit, dest)
        return commit
    finally:
        rmtree(w)


def _head(d):
    try:
        return run(["git", "-C", d, "rev-parse", "HEAD"])
    except RuntimeError:
        return ""


def _ahead(d, commit):
    """is the copy there already past the listed commit (a full clone that was kept up to date)?"""
    try:
        run(["git", "-C", d, "merge-base", "--is-ancestor", commit, "HEAD"])
        return True
    except RuntimeError:
        return False


def held():
    """the holding folder (safe_hold.py): what was fetched and looked at before anything was installed"""
    import safe_hold
    return safe_hold


# ---- Python packages ------------------------------------------------------------------------------
def _pip(py, args, env=None):
    return run([py, "-m", "pip", "--disable-pip-version-check"] + args, env=env)


def pip_venv(py, name, extra=(), uv=None, env=None):
    """Everything in a lock file into a tool's OWN Python environment. Ready-made packages only (putting those in runs
    nothing), then the environment is scanned before anything in it is used. `uv`: that program does the work, for an
    environment that has no pip of its own."""
    def install(args, more=None):
        e2 = dict(env or os.environ, **(more or {}))
        if uv:
            return run([uv, "pip", "install", "-q", "--python", py] + args, env=e2)
        return _pip(py, ["install", "-q"] + args, env=e2)
    e = need("pip", name)
    file = L.lock_file(e)
    packages = L.lock_packages(file)
    if switched_on():
        state, words = C.known_bad(packages)
        if state == C.BAD:
            raise Refused(RED, name, words)
        if state == C.UNKNOWN and not allowed("packages"):
            raise Refused(YELLOW, name, words, "packages")
    w = waiting()
    try:
        source = e.get("from_source") or {}         # the few with no ready-made package
        req = os.path.join(w, "lock.txt")
        with open(req, "w", encoding="utf-8") as f:
            f.write(part_of_lock(file, {n for n, _, _ in L.lock_lines(file)} - set(source)))
        args = ["--no-deps", "--require-hashes", "--only-binary", ":all:"]
        here = held().held_wheels(e)
        try:
            if not here:
                raise RuntimeError("nothing held")
            install(args + ["--no-index", "--find-links", here, "-r", req])
        except RuntimeError:                    # another Python than the one it was held for: the same fingerprints hold
            install(args + [*extra, "-r", req])
        home = os.path.dirname(os.path.dirname(py))
        got = [_source_file(u, w, n, e) for n, u in source.items()]
        try:
            check_two(home, name, e)
        except Refused as x:                    # packages are looked at once they are unpacked: what is bad does not stay
            if x.color == RED and os.path.isfile(os.path.join(home, "pyvenv.cfg")):
                rmtree(home)
            raise
        for f in got:                               # building one runs its own code: only after its own check
            check_two(f, name, e)
            install(["--no-deps", f], build_pins())
    finally:
        rmtree(w)
    note(e, e.get("version", ""), home)


def build_pins():
    """what a package is built with is held at one version too"""
    b = os.path.join(L.LOCKS, "build.txt")
    return {"PIP_CONSTRAINT": b, "PIP_BUILD_CONSTRAINT": b, "UV_BUILD_CONSTRAINT": b}


def missing(lines, py=None):
    """The packages of a lock this Python needs and lacks. What is there already is left at the version it has, and a
    line meant for another Python (its marker) is not missing here."""
    code = ("import sys,json,importlib.metadata as m\nfrom pip._vendor.packaging.markers import Marker\no=[]\n"
            "for n,k in json.load(sys.stdin):\n if k and not Marker(k).evaluate(): continue\n try: m.version(n)\n"
            " except m.PackageNotFoundError: o.append(n)\nprint(json.dumps(o))")
    r = hidden.run([py or sys.executable, "-c", code], input=json.dumps([(n, k) for n, _, k in lines]),
                   capture_output=True, text=True, timeout=NET_TIMEOUT_S)
    if r.returncode:
        raise RuntimeError("this Python could not be asked what it has: " + (r.stderr or "").strip()[-200:])
    return set(json.loads(r.stdout))


def part_of_lock(file, names):
    """the lines of a lock file for these packages, each with all its fingerprints"""
    with open(file, encoding="utf-8") as f:
        text = f.read()
    out = []
    for block in re.split(r"(?m)^(?=[A-Za-z0-9])", text):
        m = L.LOCK_LINE.match(block)
        if m and m.group(1) in names:
            out.append(re.sub(r"(?m)^\s*#.*\n?", "", block).rstrip().rstrip("\\") + "\n")
    return "".join(out)


def pip_user(name, py=None):
    """The packages of a lock file this Python lacks, for this user. They land in a waiting folder and are scanned
    there first, because this Python is in use by other tools the moment they are in."""
    py = py or sys.executable
    e = need("pip", name)
    file = L.lock_file(e)
    packages = L.lock_packages(file)
    names = missing(L.lock_lines(file), py)
    if not names:
        return "already there"
    w = waiting()
    try:
        req = os.path.join(w, "lock.txt")
        with open(req, "w", encoding="utf-8") as f:
            f.write(part_of_lock(file, names))
        got = os.path.join(w, "files")
        os.makedirs(got)
        source = [n for n in e.get("from_source") or [] if n in names]      # no ready-made package exists of these
        for n in source:
            u = e["from_source"][n]
            _source_file(u, got, n, e)
        ready = names - set(source)
        if ready:
            with open(req, "w", encoding="utf-8") as f:
                f.write(part_of_lock(file, ready))
            args = ["download", "-q", "--no-deps", "--require-hashes", "--only-binary", ":all:", "-r", req, "-d", got]
            here = held().held_wheels(e)
            try:
                if not here:
                    raise RuntimeError("nothing held")
                _pip(py, args + ["--no-index", "--find-links", here])
            except RuntimeError:                # another Python than the one it was held for: the same fingerprints hold
                _pip(py, args)
        check_two(got, name, e, packages=[p for p in packages if p[0] in names])
        files = [os.path.join(got, f) for f in sorted(os.listdir(got))]
        wheels = [f for f in files if f.endswith(".whl")]
        if wheels:
            _pip(py, ["install", "-q", "--user", "--no-deps", "--no-index", *wheels])
        for f in files:
            if f not in wheels:
                _pip(py, ["install", "-q", "--user", "--no-deps", f], env=dict(os.environ, **build_pins()))
        note(e, ", ".join("%s %s" % p for p in packages if p[0] in names)[:QUOTE_MAX], "this user's Python")
        return "installed: " + ", ".join(sorted(names))
    finally:
        rmtree(w)


def _source_file(u, dest_dir, name, entry):
    dest = os.path.join(dest_dir, u["url"].rsplit("/", 1)[-1])
    if fetch(held().held_file(u["sha256"]) or u["url"], dest) != u["sha256"]:
        raise Refused(RED, name, "it is not the file we tried (%s)" % entry["id"])
    return dest


# ---- the rest -------------------------------------------------------------------------------------
def winget(package):
    """the version our list names for a catalogue program, or None when it is not on it"""
    e = entry_of("winget", package)
    why = (held().stopped(e) or held().same_in_catalogue(e)) if e else ""
    if why:
        raise Refused(RED, package, why)
    return e["version"] if e else None


def hf_commit(repo):
    return need("hf", repo)["commit"]


def hf_check(repo, dest):
    """the scanner's look at what came with a model: everything in it that is more than numbers"""
    e = need("hf", repo)
    for d, dirs, files in os.walk(dest):
        dirs[:] = [x for x in dirs if x != ".cache"]
        for f in files:
            p = os.path.join(d, f)
            if not f.lower().endswith(DATA_ONLY):
                try:
                    check_two(p, repo, e)
                except Refused:
                    if M.wanted(p) and os.path.exists(p):   # the folder is the model's own place already: a file that
                        os.remove(p)                        # did not pass must not lie where a program loads it
                    raise
    note(e, e["commit"], dest)


def allowed_version(kind, name):
    """the version the person said yes to for something that is not on our list, or None"""
    p = ("%s:%s" % (kind, name)).lower()
    return next((k[len(p):].lstrip("@=") for k in _read("allowed.json", {}) if k.lower().startswith((p + "@", p + "=="))),
                None)


def uvx(tool):
    """the words that make uvx run exactly the listed version, with no part of it younger than our list"""
    e = need("uvx", tool)
    return ["uvx", "--exclude-newer", e["before"], "%s@%s" % (tool, e["version"])]


def version_key(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:6])


def is_newer(listed, have):
    """is the listed version newer than the one here? Never offers a step back."""
    if not listed or listed == have:
        return False
    a, b = version_key(listed), version_key(have)
    return not (a and b) or a > b


def bad_here():
    """what this PC got that has turned bad since"""
    bad = {e["id"]: e for e in L.load()["entries"] if e.get("bad")}
    return ["%s %s (%s), got here on %s, turned bad: %s%s" % (
        g["id"], g["source"], g.get("version") or "?", g.get("when", "?")[:10], bad[g["id"]]["bad"],
        ". It lies in " + g["where"] if g.get("where") else "") for g in _read("got.json", []) if g["id"] in bad]


# ---- look: something that is not on our list ------------------------------------------------------
def _age(stamp):
    try:
        t = time.mktime(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))
        return max(0, int((time.time() - t) / 86400))
    except (TypeError, ValueError):
        return None


WINGET_NO_SUCH = {-1978335212, 2316632084}      # winget's own number for "no such program", in every language
WINGET_TRIES, WINGET_PAUSE_S = 4, 2


def winget_show(package, version=""):
    """("found" | "none" | "unknown", what the Windows catalogue says). F-655: it answers one question at a time and comes
    back empty for the others; empty was read as "no such program" and gave a real one a RED."""
    fk = os.environ.get("LANES_SAFE_WINGET")                                   # tests: a JSON list of [exit code, text]
    cmd = ["winget", "show", "--id", package, "-e", "--source", "winget", "--disable-interactivity",
           "--accept-source-agreements"] + (["--version", version] if version else [])
    for n in range(WINGET_TRIES):
        if fk:
            with open(fk, encoding="utf-8") as f:
                answers = json.load(f)
            code, text = answers[min(n, len(answers) - 1)]
        else:
            if n:
                time.sleep(WINGET_PAUSE_S * n)
            try:
                r = hidden.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=NET_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired):
                continue
            code, text = r.returncode, r.stdout or ""
        if re.search(r"^Version:\s*(\S+)", text, re.M):
            return "found", text
        if code in WINGET_NO_SUCH:
            return "none", text
    return "unknown", ""


def look(what):
    """(color, lines, key): GREEN never comes out of here, because it is not on our list"""
    kind, _, rest = what.partition(":")
    lines, key, w = [], None, waiting()
    try:
        if kind == "github":
            repo, _, ref = rest.partition("@")
            info = gh_json(repo)
            if not info:
                raise Refused(RED, rest, "GitHub has no such page")
            c = gh_json("%s/commits/%s" % (repo, ref or info.get("default_branch", "main"))) or {}
            commit = c.get("sha", "")
            age = _age(((c.get("commit") or {}).get("committer") or {}).get("date"))
            lines.append("page made %s days ago, %s stars, last change %s days ago" % (
                _age(info.get("created_at")), info.get("stargazers_count"), age))
            key = "git:%s@%s" % (repo, commit)
            git_get(GH + repo + ".git", commit, os.path.join(w, "src"))
            lines += check_two(os.path.join(w, "src"), repo)
        elif kind == "pip":
            name, _, ver = rest.partition("==")
            req = urllib.request.Request("https://pypi.org/pypi/%s/json" % (name + "/" + ver if ver else name),
                                         headers={"User-Agent": "lanes-plugin"})
            with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as r:
                d = json.load(r)
            ver = d["info"]["version"]
            age = min((_age(u["upload_time"]) or 0 for u in d["urls"]), default=None)
            lines.append("%s %s, put up %s days ago" % (name, ver, age))
            key = "pip:%s==%s" % (name.lower(), ver)
            state, words = C.known_bad([(name, ver)])
            lines.append(words)
            if state == C.BAD:
                raise Refused(RED, rest, words)
            u = next((x for x in d["urls"] if x["packagetype"] == "bdist_wheel"), (d["urls"] or [None])[0])
            if u:
                p = os.path.join(w, u["filename"])
                if fetch(u["url"], p) != u["digests"]["sha256"]:
                    raise Refused(RED, rest, "what came in is not what the page says it is")
                lines += check_two(p, name)
        elif kind == "winget":
            age = None
            rest, _, ver = rest.partition("@")          # the form `allow` asks for is a form `look` takes (F-655)
            state, said = winget_show(rest, ver)
            if state == "none":
                raise Refused(RED, rest, "the Windows catalogue has no such program%s" % (
                    ", or not in version %s" % ver if ver else ""))
            if state == "unknown":
                raise Refused(YELLOW, rest, "the Windows catalogue gave no answer: could not look. Ask again in a minute; "
                                            "until it answers, do not install it")
            m = re.search(r"^Version:\s*(\S+)", said, re.M)
            d = re.search(r"Release Date:\s*(\S+)", said)
            age = _age(d.group(1) + "T00:00:00") if d else None
            pub = re.search(r"^Publisher:\s*(.+)$", said, re.M)
            lines.append("%s %s by %s, out %s days; the catalogue checks its fingerprint itself" % (
                rest, m.group(1), pub.group(1).strip() if pub else "an unnamed maker", age if age is not None else "?"))
            key = "winget:%s@%s" % (rest.lower(), m.group(1))
        elif kind == "file":
            age = None
            rest = C.windows_path(rest)
            if not os.path.exists(rest):
                raise Refused(YELLOW, rest, "there is no such file on this PC, so nothing was looked at. Check where it is")
            key = "sha256:" + sha_of(rest) if os.path.isfile(rest) else None
            lines += check_two(rest, os.path.basename(rest.rstrip("/\\")), sha=key[7:] if key else None)
        else:
            raise ValueError("look at what? github:<owner>/<repo>, pip:<name>, winget:<id> or file:<path>")
        if age is not None and age < WAIT_DAYS:
            lines.append("!! only %d day(s) old: most poisoned versions are caught within a week, so waiting is safer"
                         % age)
        return YELLOW, lines, key
    except Refused as e:
        return e.color, lines + [e.why], e.key
    finally:
        rmtree(w)


# ---- the command line -----------------------------------------------------------------------------
def get(what, to):
    kind, _, rest = what.partition(":")
    if kind == "pip":
        print("%s: %s" % (rest, pip_user(rest)))
        return 0
    if not to:
        raise ValueError("say where it goes: --to <folder>")
    if kind == "git":
        print("%s: %s in %s" % (rest, git_at(rest, to)[:12], to))
    elif kind == "url":
        print(url_file(rest, to))
    elif kind == "release":
        repo, _, name = rest.rpartition("/")
        print(take(repo, name, to))
    else:
        raise ValueError("get what? pip:, git:, url: or release:")
    return 0


def quote_of(a):
    return a[a.index("--quote") + 1].strip() if "--quote" in a and a.index("--quote") + 1 < len(a) else ""


def main(a):
    cmd = a[0] if a else "list"
    if cmd == "list":
        for e in L.load()["entries"]:
            print("%s  %-8s %-48s %-28s %s%s" % (e["id"], e["kind"], e["source"][-48:],
                  (e.get("version") or e.get("commit", "")[:12] or e.get("lock") or "")[:28], e["tried"],
                  "  !! BAD: " + e["bad"] if e.get("bad") else ""))
        return 0
    if cmd == "get" and len(a) > 1:
        return get(a[1], a[a.index("--to") + 1] if "--to" in a and a.index("--to") + 1 < len(a) else "")
    if cmd == "words" and len(a) > 1 and a[1].startswith("uvx:"):
        print(" ".join(uvx(a[1][4:])))
        return 0
    if cmd == "got":
        for g in _read("got.json", []):
            print("%s  %s  %s  %s" % (g["when"], g["id"], g["source"], g.get("version", "")))
        return 0
    if cmd == "look" and len(a) > 1:
        color, lines, key = look(a[1])
        print("%s: %s" % (color, a[1]))
        for x in lines:
            print("  - " + x)
        if color == RED:
            print("Do not install it.")
        elif key:
            print("It is not on our list, so the person decides. Tell them the lines above in plain words. With their "
                  "yes: safe_get.py allow \"%s\" --quote \"<their words>\"" % key)
        return {GREEN: 0, YELLOW: 3, RED: 1}[color]
    if cmd == "allow" and len(a) > 1:
        q = quote_of(a)
        if not q:
            print("allow needs the person's own words: --quote \"...\". Never allow something by yourself.")
            return 2
        import said
        if said.said(q) is False:            # 0.141.2 (F-619): a yes was believed whoever had written it
            print("allow: not noted. Those words were not typed in this window. Ask the person, and quote what they type.")
            return 2
        allow(a[1], q)
        print("noted: %s may go in on the person's word" % a[1])
        return 0
    if cmd == "bad-here":
        out = bad_here()
        print("\n".join(out))
        return 1 if out else 0
    if cmd == "lint":
        out = L.lint()
        print("\n".join(out) or "the list of tried downloads is whole: %d entries" % len(L.load()["entries"]))
        return 1 if out else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        sys.exit(main(sys.argv[1:]))
    except (Refused, RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as err:
        print(err)
        sys.exit(1)
