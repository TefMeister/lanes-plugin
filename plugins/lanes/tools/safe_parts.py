"""safe_parts.py - the parts a program is built from, through the same two checks as every other download (F-631).

A program that Lanes builds on this PC (the RE Engine connector, Ghidrust) brings parts of its own along: NuGet packages,
Rust crates. Their versions and fingerprints are held by a list (a lock file), and the building tool refuses a part that
is not the listed one. What was missing: that list was not there for the connector, which took "the newest, previews
included", and nothing looked at the parts before a build ran them.

    python safe_parts.py cargo <folder>                    fetch the crates of <folder>/Cargo.lock, look at them; then
                                                           `cargo build --locked --offline` uses those and no others
    python safe_parts.py nuget <project folder> <list>     put our list beside the project, fetch, look; then
                                                           `dotnet build --no-restore`
    python safe_parts.py python <uv> <version> <folder>    a Python that uv fetches (uv knows its fingerprint), looked at
                                                           before it is used the first time

    python safe_parts.py back pip:<name>==<version> [<fingerprints>]    an older version of a Python package, put back

The connector's list belongs to one version of it. When /lanes:gu moves the connector to a newer one, make it anew: delete
packages.lock.json in a scratch copy of its mcp-server folder, `dotnet restore --use-lock-file`, build it, and put the new
list in tools/locks/re-engine-mcp.nuget.json together with the connector's new row on our list.

Look = the public list of packages reported as malicious, then this PC's virus scanner over the fetched files. Exit 0 =
fine; 1 = refused or failed, with the reason; nothing has been built or started then. With safe_downloads off the parts
are still held to the list, only not looked at.
"""
import json
import os
import re
import shutil
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import safe_checks as C  # noqa: E402
import safe_get as G  # noqa: E402

LIST_SAYS = 900                        # packages asked about in one go (osv.dev takes 1,000)
LOCKED = ["-p:RestorePackagesWithLockFile=true", "-p:RestoreLockedMode=true"]


def crates(lock):
    """[(name, version, fingerprint)] of a Cargo.lock: only what comes from the public registry"""
    out = []
    with open(lock, encoding="utf-8") as f:
        for block in f.read().split("[[package]]")[1:]:
            row = dict(re.findall(r'^(name|version|source|checksum) = "([^"]*)"', block, re.M))
            if "crates.io" in row.get("source", ""):
                out.append((row["name"], row["version"], row.get("checksum", "")))
            elif row.get("source"):
                raise G.Refused(G.RED, row["name"], "it does not come from the public Rust registry (%s)" % row["source"][:80])
    return out


def nugets(lock):
    """[(name, version, fingerprint)] of a packages.lock.json"""
    with open(lock, encoding="utf-8") as f:
        deps = json.load(f)["dependencies"]
    return sorted({(n, v["resolved"], v["contentHash"]) for t in deps.values() for n, v in t.items() if v["type"] != "Project"})


def look(what, parts, ecosystem, places):
    """raise Refused, or say in plain words that the parts are fine"""
    if not G.switched_on():
        return "%s: %d parts, held to their fingerprints (this PC's own check is switched off)" % (what, len(parts))
    pairs = sorted({(n, v) for n, v, _ in parts})
    for i in range(0, len(pairs), LIST_SAYS):
        state, words = C.known_bad(pairs[i:i + LIST_SAYS], ecosystem)
        if state == C.BAD:
            raise G.Refused(G.RED, what, words)
        if state == C.UNKNOWN and not G.allowed("packages"):
            raise G.Refused(G.YELLOW, what, words, "packages")
    here = [p for p in places if os.path.exists(p)]
    if len(here) < len(places):
        raise RuntimeError("%s: %d of its %d parts are not where the building tool keeps them, so they could not be looked at"
                           % (what, len(places) - len(here), len(places)))
    w = G.waiting()                    # one folder for the scanner: a copy of each part, and nothing else of the person's
    try:
        for p in here:
            to = os.path.join(w, os.path.basename(os.path.dirname(p)) + "-" + os.path.basename(p))
            (shutil.copytree if os.path.isdir(p) else shutil.copy2)(p, to)
        G.check_two(w, what)
    finally:
        G.rmtree(w)
    return "%s: %d parts, each the listed one, none reported as bad, nothing found by the scanner" % (what, len(parts))


def cargo(folder, env=None):
    parts = crates(os.path.join(folder, "Cargo.lock"))
    G.run(["cargo", "fetch", "--locked"], cwd=folder, env=env)          # cargo checks each fingerprint itself
    home = (env or os.environ).get("CARGO_HOME") or os.path.join(os.path.expanduser("~"), ".cargo")
    cache = os.path.join(home, "registry", "cache")
    names = sorted(os.listdir(cache)) if os.path.isdir(cache) else []
    places = []
    for n, v, _ in parts:
        file = "%s-%s.crate" % (n, v)
        places.append(next((p for p in (os.path.join(cache, d, file) for d in names) if os.path.isfile(p)),
                           os.path.join(cache, file)))
    return look("the crates of " + os.path.basename(os.path.abspath(folder)), parts, "crates.io", places)


def nuget(project, lock):
    shutil.copy2(lock, os.path.join(project, "packages.lock.json"))
    G.run(["dotnet", "restore"] + LOCKED, cwd=project)                  # refuses a part with another fingerprint (NU1403)
    home = os.environ.get("NUGET_PACKAGES") or os.path.join(os.path.expanduser("~"), ".nuget", "packages")
    parts = nugets(lock)
    return look("the packages of " + os.path.basename(os.path.abspath(project)), parts, "NuGet",
                [os.path.join(home, n.lower(), v.lower()) for n, v, _ in parts])


def python(uv, version, folder, env=None):
    env = dict(env or os.environ, UV_PYTHON_INSTALL_DIR=folder)
    G.run([uv, "python", "install", version], env=env)
    G.check_two(folder, "Python " + version)
    return "Python %s, fetched by uv: nothing found" % version


# ---- a package's way back -------------------------------------------------------------------------
def wheel_prints(name, ver):
    """the fingerprints PyPI gives for this version's ready-made files; [] = it has none, or it did not answer"""
    req = urllib.request.Request("https://pypi.org/pypi/%s/%s/json" % (name, ver), headers={"User-Agent": "lanes-plugin"})
    try:
        with urllib.request.urlopen(req, timeout=G.NET_TIMEOUT_S) as r:
            return sorted(u["digests"]["sha256"] for u in json.load(r)["urls"] if u["packagetype"] == "bdist_wheel")
    except (OSError, ValueError, KeyError):
        return []


def pip_back(name, ver, prints=(), py=None):
    """An older version of a package, back into this Python (gu_guard.py putback, F-631: it was a plain pip install).
    `prints`: the fingerprints noted while that version was still in use; only such a file is taken, and it is looked at
    before it goes in."""
    py, prints = py or sys.executable, list(prints) or wheel_prints(name, ver)
    if not prints:
        raise RuntimeError("no fingerprint is known for %s %s, so it was not put back by itself" % (name, ver))
    if G.switched_on():
        state, words = C.known_bad([(name, ver)])
        if state == C.BAD:
            raise G.Refused(G.RED, name, words)
        if state == C.UNKNOWN and not G.allowed("packages"):
            raise G.Refused(G.YELLOW, name, words, "packages")
    w = G.waiting()
    try:
        req, got = os.path.join(w, "lock.txt"), os.path.join(w, "files")
        os.makedirs(got)
        with open(req, "w", encoding="utf-8") as f:
            f.write("%s==%s %s\n" % (name, ver, " ".join("--hash=sha256:" + p for p in prints)))
        G._pip(py, ["download", "-q", "--no-deps", "--require-hashes", "--only-binary", ":all:", "-r", req, "-d", got])
        G.check_two(got, name)
        G._pip(py, ["install", "-q", "--no-deps", "--no-index"] + [os.path.join(got, f) for f in sorted(os.listdir(got))])
    finally:
        G.rmtree(w)
    return "%s %s is back, with the fingerprint it had" % (name, ver)


def main(a):
    if a[:1] == ["cargo"] and len(a) == 2:
        print(cargo(a[1]))
    elif a[:1] == ["nuget"] and len(a) == 3:
        print(nuget(a[1], a[2]))
    elif a[:1] == ["python"] and len(a) == 4:
        print(python(a[1], a[2], a[3]))
    elif a[:1] == ["back"] and len(a) > 1 and a[1].startswith("pip:") and "==" in a[1]:
        name, ver = a[1][4:].split("==", 1)
        print(pip_back(name, ver, [p for p in a[2].split(",") if p] if len(a) > 2 else ()))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(errors="replace")
        sys.exit(main(sys.argv[1:]))
    except (RuntimeError, ValueError, OSError, KeyError) as err:
        print(err)
        sys.exit(1)
