"""last_doors_test.py - the parts a build brings along, a package's way back, what the holding folder's report says, and git's
old address (F-624, F-631, F-646, F-647). No network and no real git settings: the building tools are stand-ins and the
"home" is a scratch folder. Exit 0 = pass."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
W = tempfile.mkdtemp(prefix="lanes-last-doors-")
os.environ.update(LANES_STATE_DIR=os.path.join(W, "state"), LANES_CONFIG=os.path.join(W, "lanes.conf"),
                  LANES_SAFE_FAKE=os.path.join(W, "fake.json"), NUGET_PACKAGES=os.path.join(W, "nuget"),
                  CARGO_HOME=os.path.join(W, "cargo"), LANES_KNOWN_GOOD=os.path.join(W, "list.json"))
os.makedirs(os.environ["LANES_STATE_DIR"])
sys.path.insert(0, TOOLS)
import gu_guard  # noqa: E402
import safe_get as G  # noqa: E402
import safe_hold as H  # noqa: E402
import safe_parts as P  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def fake(scan="clean", bad=()):
    put(os.environ["LANES_SAFE_FAKE"], {"scan": scan, "bad_packages": list(bad)})


def refused(fn):
    try:
        fn()
        return ""
    except (RuntimeError, OSError) as e:
        return str(e)


ran = []
G.run = lambda cmd, cwd=None, env=None: ran.append([str(c) for c in cmd]) or ""
fake()

# ---- Rust crates
proj = os.path.join(W, "proj")
row = '[[package]]\nname = "%s"\nversion = "1.0"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\nchecksum = "ab"\n\n'
put(os.path.join(proj, "Cargo.lock"), 'version = 4\n\n[[package]]\nname = "own"\nversion = "0.1"\n\n' + row % "one" + row % "two")
cache = os.path.join(W, "cargo", "registry", "cache", "index.crates.io-1")
put(os.path.join(cache, "one-1.0.crate"), "x")
check("could not be looked at" in refused(lambda: P.cargo(proj)), "a crate that is not where cargo keeps it: said, never passed over")
put(os.path.join(cache, "two-1.0.crate"), "x")
check("2 parts" in P.cargo(proj) and ran[-1] == ["cargo", "fetch", "--locked"], "all there and clean: fine, fetched by its own list")
fake(bad=["two"])
check("malicious" in refused(lambda: P.cargo(proj)), "a crate reported as malicious stops it")
fake(scan="bad")
check("RED" in refused(lambda: P.cargo(proj)), "a find by the virus scanner stops it")
fake()
put(os.path.join(proj, "Cargo.lock"), '[[package]]\nname = "odd"\nversion = "1"\nsource = "git+https://example.org/odd#1"\n')
check("public Rust registry" in refused(lambda: P.cargo(proj)), "a crate from somewhere else is not taken")

# ---- .NET packages, with the list we ship
lock = os.path.join(TOOLS, "locks", "re-engine-mcp.nuget.json")
parts = P.nugets(lock)
check(len(parts) > 20 and all(len(h) > 60 for _, _, h in parts), "our list holds %d packages, each with a fingerprint" % len(parts))
with open(lock, encoding="utf-8") as f:
    direct = {n: v["requested"] for n, v in json.load(f)["dependencies"]["net10.0"].items() if v["type"] == "Direct"}
check(direct == {"ModelContextProtocol": "[*-*, )", "Microsoft.Extensions.Hosting": "[*, )"}, "it answers what the connector's own file asks for")
for n, v, _ in parts:
    put(os.path.join(W, "nuget", n.lower(), v.lower(), "a.dll"), "x")
mcp = os.path.join(W, "mcp-server")
os.makedirs(mcp)
check("%d parts" % len(parts) in P.nuget(mcp, lock), "all there and clean: fine")
check(ran[-1] == ["dotnet", "restore"] + P.LOCKED and os.path.isfile(os.path.join(mcp, "packages.lock.json")), "fetched with our list beside it, and held to it")
fake(bad=["ModelContextProtocol"])
check("malicious" in refused(lambda: P.nuget(mcp, lock)), "a package reported as malicious stops it")
fake()


def text(name):
    with open(os.path.join(TOOLS, name), encoding="utf-8") as f:
        return f.read()


em, sr, mk = text("engine-mcp.py"), text("setup_run.py"), text("makers.py")
check(em.index("safe_parts.nuget(") < em.index('"--no-restore", "mcp-server"'), "the connector is built after that, from those parts only")
check(sr.index('"safe_parts.py"), "cargo"') < sr.index('"--locked", "--offline"'), "Ghidrust too")
check(mk.index("safe_parts.python(") < mk.index('"venv", "--python", "3.11"'), "SkinTokens' Python is looked at before it runs")

# ---- the Python uv fetches
del ran[:]
put(os.path.join(W, "py", "python.exe"), "x")
check("nothing found" in P.python("uv", "3.11", os.path.join(W, "py")) and ran == [["uv", "python", "install", "3.11"]], "fetched, then looked at")
fake(scan="bad")
check("RED" in refused(lambda: P.python("uv", "3.11", os.path.join(W, "py"))), "and refused when the scanner finds something")
fake()

# ---- the way back to an older package
wrote = {}


def pip(py, args, env=None):
    ran.append(args)
    if args[0] == "download":
        with open(args[args.index("-r") + 1], encoding="utf-8") as f:
            wrote["list"] = f.read()
        put(os.path.join(args[args.index("-d") + 1], "thing-1.0-py3-none-any.whl"), "x")
    return ""


G._pip = pip
del ran[:]
check("is back" in P.pip_back("thing", "1.0", ["ab" * 32]) and "--hash=sha256:" + "ab" * 32 in wrote["list"] and "--require-hashes" in ran[0]
      and "--no-index" in ran[1], "an older version comes back only as the file whose fingerprint was noted")
del ran[:]
fake(bad=["thing"])
check("malicious" in refused(lambda: P.pip_back("thing", "1.0", ["ab" * 32])) and not ran, "not when it has been reported since")
fake()
P.wheel_prints = lambda n, v: []
check("no fingerprint" in refused(lambda: P.pip_back("thing", "1.0")) and not ran, "without a fingerprint it is not done by itself")
gu_guard.save_state({"versions": {"pip:thing": "1.0"}, "prints": {"pip:thing": ["cd" * 32]}})
cmd = gu_guard.putback_command("pip:thing", "1.0")
check(cmd[1].endswith("safe_parts.py") and cmd[2:] == ["back", "pip:thing==1.0", "cd" * 32], "gu_guard puts a package back this way, with what it noted")

# ---- the holding folder's report
out = io.StringIO()
with contextlib.redirect_stdout(out):
    H.show_places({"id": "DL-001", "source": "maker/tool", "version": "1", "files": {}}, {}, {}, 0, [])
    H.show_places({"id": "DL-002", "source": "maker/text", "version": "1", "files": {}}, {}, {}, 4, [])
a, b = out.getvalue().split("== DL-002")
check("nothing here could be searched" in a and "none of the places" not in a, "0 readable files: it says that nothing could be searched")
check("none of the places we look for" in b, "4 readable files and nothing in them: as before")
kinds = [("DL-001", "release", "a/b"), ("DL-002", "winget", "Git.Git"), ("DL-003", "uvx", "blender-link"), ("DL-004", "plugin", "skills")]
put(os.environ["LANES_KNOWN_GOOD"], {"next_id": 5, "entries": [{"id": i, "kind": k, "source": s, "listed": "2026-12-25", "tried": "t"} for i, k, s in kinds]})
H.read_report = lambda: {"no_start_rule": True, "rows": {i: {"id": i, "source": s, "color": H.GREEN, "words": "", "files": {}} for i, _, s in kinds}}
out = io.StringIO()
with contextlib.redirect_stdout(out):
    H.report()
said = out.getvalue()
check("1 by a fingerprint of ours" in said and "1 by their version in Windows" in said
      and re.search(r"2 with NO fingerprint.*blender-link, skills", said), "the report says what each is held by")

# ---- git's address: a home folder of its own
home = os.path.join(W, "home")
os.makedirs(home)
env = dict(os.environ, HOME=home, USERPROFILE=home, GIT_CONFIG_GLOBAL=os.path.join(home, ".gitconfig"),
           LANES_FAKE_GH_ADDRESS="1+someone@users.noreply.github.com")


def address(*a):
    return subprocess.run([sys.executable, os.path.join(TOOLS, "git_address.py")] + list(a), capture_output=True, text=True, env=env)


def now(new=None):
    r = subprocess.run(["git", "config", "--global"] + (["user.email", new] if new else ["--get", "user.email"]), capture_output=True, text=True, env=env)
    return r.stdout.strip()


mine = "me@example.invalid"
now(mine)
r = address("set")
check(now().startswith("1+someone@") and mine not in r.stdout, "GitHub's private address is set, the old one never printed")
address("set")
check(address("restore").returncode == 0 and now() == mine, "also after a second set, the person's own comes back")
address("set")
now("other@example.invalid")
address("restore")
check(now() == "other@example.invalid", "an address set by hand since then is left alone")
subprocess.run(["git", "config", "--global", "--unset", "user.email"], env=env)
address("set")
address("restore")
check(now() == "", "none before: none after")
un = text("uninstall.py")
check(un.index('"git_address.py"), "restore"') < un.index('step("state folder emptied"'), "uninstall puts it back before the kept one goes")

print("last_doors_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
