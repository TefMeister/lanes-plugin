#!/usr/bin/env python3
"""gu_guard.py - /lanes:gu's update safety: test-build our work before keeping an update (0.83.0, 2026-10-23).

Asked for by the maintainer: "is there a way to make our work VS Build Tools future proof? and any other program or
tool we use for that matter?", then "yes please on the safety test before an update ... is there any way to filter it
to things that can actually break things and not simple win-zip". So:

  1. RISK. Every update the run is about to offer is sorted: BUILD-CRITICAL (a compiler, the build tools, Python
     itself, the debugger, Blender, a major jump of a Python package; plus anything in `critical =`) or "no known
     risk" (an archiver, a viewer, a minor library bump). Only the critical ones get the test build; the rest are
     installed as before.
  2. BEFORE. Writes down the version each ticked critical update replaces, and runs every `build_check =` once: the
     known-good result to compare with.
  3. AFTER. Once one critical update is installed, runs the checks again. A check that passed before and fails now
     means that update broke our work: it says so, and `putback` returns the old version. One update at a time, so
     the culprit is never in doubt.

    python gu_guard.py checks                          the build checks this PC has
    python gu_guard.py risk <item>...                  sort updates: winget:<Id>  or  pip:<name>:<have>:<new>
    python gu_guard.py before <item>...                note the versions they replace, run the checks (baseline)
    python gu_guard.py after                           run the checks again; exit 1 if one that passed now fails
    python gu_guard.py putback <item>                  install the version noted by `before` again

A build check (lanes.conf, may repeat):  build_check = <name> | <folder, or -> | <command>
The command runs in the folder (Git's bash for a command starting `bash `). Built-in probes instead of a command:
  @msvc     Visual Studio's C++ compiler builds a tiny 64-bit and 32-bit program
  @blender  the newest Blender starts in the background with its add-ons and runs Python
  @pip      `pip check`: no installed package pins another out of range
Choose checks that only build and test: never one that installs into a game folder.
Extra build-critical names (may repeat):  critical = <part of a winget Id or pip name> | <what it could break>
Updates known to break, never offered (may repeat):  gu_hold = pip:<name>[>=|>|==<version>] | <why>  (0.127.0)
Every Python MCP server in ~/.claude.json is import-tested as a check of its own ("imports: <name>"), and every helper
this PC starts itself is really started, asked for its tools and ended ("answers: <name>", F-653), unless
`gu_imports = off` (0.127.0).
State: <state dir>/gu_guard.json. Tests set LANES_CONFIG, LANES_STATE_DIR and LANES_GUARD_FAKE_VERSIONS (JSON
{"winget:Id": "1.0"}), so no real installer is ever asked.
"""
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gu import conf_values, pair  # noqa: E402  (one reader of lanes.conf, not two)

STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
STATE_FILE = os.path.join(STATE_DIR, "gu_guard.json")
CHECK_TIMEOUT_S = 900        # a whole add-on with its self-tests builds in a few minutes on a slow PC
VERSION_TIMEOUT_S = 60
TAIL_LINES = 8               # of a failing check's output, kept to show what broke

# What can break a build, by part of the winget Id (case-insensitive). Everything else is "no known risk".
CRITICAL_WINGET = [
    ("llvm-mingw", "the compiler our add-ons are built with: a new version moves its folder and changes every build"),
    ("visualstudio.", "Visual Studio's build tools: the C++ compiler for Visual Studio-built add-ons and apps"),
    ("buildtools", "Visual Studio's build tools: the C++ compiler for Visual Studio-built add-ons and apps"),
    ("cmake", "CMake, which sets up C++ builds"),
    ("ninja", "Ninja, the build runner"),
    ("python.python", "Python itself: every tool and MCP server runs on it, and its packages may need reinstalling"),
    ("x64dbg", "the debugger and its MCP helper"),
    ("blender", "Blender: add-ons, the Blender MCP and our export scripts can break on a new version"),
    ("rustlang", "the Rust compiler"),
    ("dotnet.sdk", "the .NET SDK, which builds C# tools"),
    ("obsproject", "OBS: the working-video recorder and its guard script are made for one version"),
    ("git.git", "Git: every save, hand-over and claim goes through it"),
    ("virtualdesktop", "Virtual Desktop: the headset stream every VR test runs through"),
    ("valve.steamvr", "SteamVR: some games' VR runs through it"),
    ("meta.oculus", "the Quest's own PC program (Meta Quest Link): the headset's drivers; on a VR modding PC an update is ticked on purpose (0.131.0)"),
    ("nvidia", "the graphics driver or its tools: frame rates and the frame-capture tools depend on it"),
]
LOW_RISK = "no known risk"


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)


# ---- sorting updates ------------------------------------------------------------------------------------------

def parse_item(item):
    """'winget:Id[:have:new]' or 'pip:name[:have:new]' -> (kind, name, have, new). 0.127.0: winget items may carry
    their versions too (gu_updates.py writes them), so a program's major jump is judged like a package's."""
    kind, _, rest = item.partition(":")
    name, _, vers = rest.partition(":")
    have, _, new = vers.partition(":")
    return kind, name, have or None, new or None


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4])


def held(item):
    """(True, why) when lanes.conf holds this update back: `gu_hold = pip:pycparser>=3.12 | breaks angr 9.3.3`
    (0.127.0, issue #25: an update known to break was offered on every run). The part before `|` is kind:name and
    an optional >=, > or == version; with no version every update of that package is held."""
    kind, name, _, new = parse_item(item)
    for value in conf_values("gu_hold"):
        spec, why = pair(value)
        m = re.match(r"^(\w+):([^<>=!\s]+)\s*(>=|>|==)?\s*([\w.]+)?$", (spec or "").strip())
        if not m or m.group(1).lower() != kind.lower() or m.group(2).lower() != name.lower():
            continue
        op, ver = m.group(3), m.group(4)
        if not op or not new:
            return True, why or "held in lanes.conf (gu_hold)"
        a, b = version_tuple(new), version_tuple(ver)
        if (op == ">=" and a >= b) or (op == ">" and a > b) or (op == "==" and a == b):
            return True, why or "held in lanes.conf (gu_hold)"
    return False, ""


def major(version):
    m = re.match(r"\d+", version or "")
    return int(m.group()) if m else None


def risk(item):
    """(True, why) for a build-critical update, (False, LOW_RISK) for the rest."""
    kind, name, have, new = parse_item(item)
    low = name.lower()
    for value in conf_values("critical"):
        part, why = pair(value)
        if part and part.lower() in low:
            return True, why or "named build-critical in lanes.conf"
    if kind == "winget":
        for part, why in CRITICAL_WINGET:
            if part in low:
                return True, why
    if kind == "pip" and major(have) is not None and major(new) is not None and major(new) > major(have):
        return True, f"a major version ({have} -> {new}): it may remove what our tools and MCP servers use"
    if kind == "winget" and major(have) is not None and major(new) is not None and major(new) > major(have) \
            and major(have) < 1000:   # a date-like version (Teams 24295 -> 26304) is not a major jump
        # 0.127.0 (issue #25): OBS 32 -> 33 was rated "no known risk" while an OBS guard script was in use (OBS is
        # on the list above now). 0.130.0: a program nothing of ours uses (Telegram, Epic Online Services) is not
        # build-critical for a major jump; it says so and stays low.
        return False, f"a major version ({have} -> {new}); nothing of ours is known to use it"
    return False, LOW_RISK


# ---- versions -------------------------------------------------------------------------------------------------

def fake_versions():
    path = os.environ.get("LANES_GUARD_FAKE_VERSIONS")
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def current_version(item):
    kind, name, _, _ = parse_item(item)
    fake = fake_versions()
    if fake is not None:
        return fake.get(f"{kind}:{name}")
    if kind == "pip":
        r = hidden.run([sys.executable, "-c", f"import importlib.metadata as m; print(m.version({name!r}))"],
                           capture_output=True, text=True, timeout=VERSION_TIMEOUT_S)
        return (r.stdout.strip() or None) if r.returncode == 0 else None
    if kind == "winget":
        r = hidden.run(["winget", "list", "--id", name, "--exact", "--disable-interactivity",
                            "--accept-source-agreements"], capture_output=True, text=True, timeout=VERSION_TIMEOUT_S,
                           encoding="utf-8", errors="replace")
        for line in r.stdout.splitlines():
            words = line.split()
            if name in words:
                after = words[words.index(name) + 1:]
                return after[0] if after else None
    return None


def putback_command(item, version):
    kind, name, _, _ = parse_item(item)
    if kind == "pip":
        prints = (load_state().get("prints") or {}).get(item) or []        # noted by `before` (F-631)
        return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "safe_parts.py"), "back",
                f"pip:{name}=={version}", ",".join(prints)]
    return ["winget", "install", "--id", name, "--exact", "--version", version, "--force",
            "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"]


# ---- the build checks -----------------------------------------------------------------------------------------

def git_bash():
    """Git's own bash (on Windows `bash` on the PATH may be WSL's, which cannot see these paths)."""
    if os.name != "nt":
        return shutil.which("bash") or "bash"
    git = shutil.which("git")
    if git:
        root = os.path.dirname(os.path.dirname(os.path.realpath(git)))
        for cand in (os.path.join(root, "bin", "bash.exe"), os.path.join(root, "usr", "bin", "bash.exe")):
            if os.path.isfile(cand):
                return cand
    return "bash"


# These fetch their own parts when they start, and keep them apart from what is updated here: never started for a test.
FETCHERS = ("npx", "npm", "pnpm", "yarn", "bun", "bunx", "deno", "uv", "uvx", "pipx", "docker", "podman", "cmd")
ANSWER_LIMIT_S = 45          # a helper that has not named its tools by then does not answer
CLOSE_LIMIT_S = 8


def local_servers():
    """(name, [command, ...], env) for every helper (MCP server) this PC starts itself, from Claude Code's settings
    (~/.claude.json, top level and per project). F-653: since the stand-ins (standin.py) every helper looks like the same
    small script there; what it really starts stands behind the "--"."""
    path = os.environ.get("LANES_CLAUDE_JSON") or os.path.join(os.path.expanduser("~"), ".claude.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    blocks = [data.get("mcpServers") or {}] + [(v or {}).get("mcpServers") or {}
                                                for v in (data.get("projects") or {}).values()]
    out, seen = [], set()
    for block in blocks:
        for name, srv in block.items():
            argv = [str((srv or {}).get("command") or "")] + [str(a) for a in (srv or {}).get("args") or []]
            if any(os.path.basename(a.replace("\\", "/")).lower() == "standin.py" for a in argv) and "--" in argv:
                argv = argv[argv.index("--") + 1:]
            if argv and argv[0] and (name, tuple(argv)) not in seen:
                seen.add((name, tuple(argv)))
                out.append((name, argv, dict((srv or {}).get("env") or {})))
    return out


def exe_name(cmd):
    return os.path.splitext(os.path.basename(cmd.replace("\\", "/")).lower())[0]


def python_servers():
    """(name, python, script) for every helper that is a Python script. 0.127.0 (issue #25): an import test of these
    caught two silent breaks `pip check` missed."""
    out = []
    for name, argv, _ in local_servers():
        script = next((a for a in argv[1:] if a.lower().endswith(".py") and os.path.isfile(a)), "")
        if script and exe_name(argv[0]).startswith("py"):
            out.append((name, argv[0], script))
    return out


def tools_of(argv, env):
    """(how many tools the helper names, what went wrong): the real helper is started, asked, and ended again (F-653: an
    import test reads the first lines of a script; this is the only thing that shows it works)"""
    import queue
    import threading
    said, err = queue.Queue(), []
    try:
        p = hidden.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace", env=dict(os.environ, **{k: str(v) for k, v in env.items()}))
    except OSError as e:
        return 0, "does not start: %s" % e
    threading.Thread(target=lambda: [said.put(x) for x in p.stdout], daemon=True).start()
    threading.Thread(target=lambda: err.extend(p.stderr), daemon=True).start()

    def ask(number, method, params=None):
        line = {"jsonrpc": "2.0", "method": method}
        line.update({"id": number} if number else {}, **({"params": params} if params is not None else {}))
        p.stdin.write(json.dumps(line) + "\n")
        p.stdin.flush()
        end = time.monotonic() + ANSWER_LIMIT_S
        while number and time.monotonic() < end:
            try:
                got = json.loads(said.get(timeout=0.5))
            except queue.Empty:
                if p.poll() is not None and said.empty():
                    break
                continue
            except ValueError:
                continue
            if isinstance(got, dict) and got.get("id") == number:
                return got.get("result") or {}
        return {}
    count = 0
    try:
        if ask(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "lanes-update-check", "version": "1"}}):
            ask(None, "notifications/initialized")
            count = len(ask(2, "tools/list").get("tools") or [])
    except OSError:
        pass
    try:
        p.stdin.close()
        p.wait(CLOSE_LIMIT_S)
    except (OSError, subprocess.TimeoutExpired):
        hidden.end_tree(p) if os.name == "nt" else p.kill()
    return count, "" if count else (("".join(err).strip().splitlines() or ["it named no tools"])[-1])[:300]


def script_imports(script):
    """the top-level modules a script imports (absolute imports only; its own folder's modules left out)"""
    import ast
    try:
        tree = ast.parse(open(script, encoding="utf-8", errors="replace").read())
    except (OSError, SyntaxError, ValueError):
        return []
    here = os.path.dirname(script)
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            mods.add(node.module.split(".")[0])
    return sorted(m for m in mods if not os.path.exists(os.path.join(here, m + ".py"))
                  and not os.path.isdir(os.path.join(here, m)))


def checks():
    out = []
    for value in conf_values("build_check"):
        parts = [p.strip() for p in value.split("|", 2)]
        if len(parts) == 3 and parts[0] and parts[2]:
            out.append({"name": parts[0], "folder": None if parts[1] in ("", "-") else parts[1], "command": parts[2]})
    # 0.127.0 (issue #25): every Python MCP server is import-tested before and after, unless `gu_imports = off`
    if (conf_values("gu_imports") or ["on"])[-1].lower() not in ("off", "no", "false", "0"):
        for name, python, script in python_servers():
            out.append({"name": "imports: " + name, "folder": None, "command": "@imports",
                        "python": python, "script": script})
        for name, argv, env in local_servers():
            if exe_name(argv[0]) not in FETCHERS:
                out.append({"name": "answers: " + name, "folder": None, "command": "@answers", "argv": argv, "env": env})
    return out


def probe_msvc(tmp):
    vswhere = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                           "Microsoft Visual Studio", "Installer", "vswhere.exe")
    if not os.path.isfile(vswhere):
        return 1, "vswhere.exe not found: Visual Studio's build tools are not installed"
    r = hidden.run([vswhere, "-latest", "-products", "*", "-property", "installationPath"],
                       capture_output=True, text=True, timeout=VERSION_TIMEOUT_S)
    root = r.stdout.strip().splitlines()[0] if r.stdout.strip() else ""
    src = os.path.join(tmp, "hello.c")
    with open(src, "w") as f:
        f.write("#include <stdio.h>\nint main(void){puts(\"ok\");return 0;}\n")
    lines = []
    for bat in ("vcvars64.bat", "vcvars32.bat"):
        vc = os.path.join(root, "VC", "Auxiliary", "Build", bat)
        if not os.path.isfile(vc):
            return 1, f"{bat} not found under {root or 'no Visual Studio'}"
        exe = os.path.join(tmp, bat.replace(".bat", ".exe"))
        r = hidden.run(f'call "{vc}" >nul && cl /nologo "{src}" /Fe"{exe}" /Fo"{tmp}\\\\" && "{exe}"',
                           shell=True, capture_output=True, text=True, timeout=CHECK_TIMEOUT_S, cwd=tmp)
        lines.append(f"{bat}: exit {r.returncode}")
        if r.returncode != 0 or "ok" not in r.stdout:
            return 1, (r.stdout + r.stderr)[-2000:]
    return 0, "; ".join(lines)


def probe_blender(tmp):
    found = sorted(glob.glob(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                          "Blender Foundation", "Blender *", "blender.exe")))
    if not found:
        return 1, "no Blender found"
    r = hidden.run([found[-1], "-b", "--python-exit-code", "1", "--python-expr",
                        "import bpy, addon_utils; print('BLENDER_OK', bpy.app.version_string)"],
                       capture_output=True, text=True, timeout=CHECK_TIMEOUT_S, cwd=tmp, encoding="utf-8",
                       errors="replace")
    return (0 if r.returncode == 0 and "BLENDER_OK" in r.stdout else 1), (r.stdout + r.stderr)[-2000:]


def run_check(c):
    started, count = datetime.datetime.now(), None
    tmp = tempfile.mkdtemp(prefix="gu_guard_")
    try:
        cmd = c["command"]
        if cmd == "@msvc":
            code, text = probe_msvc(tmp)
        elif cmd == "@blender":
            code, text = probe_blender(tmp)
        elif cmd == "@imports":
            mods = script_imports(c["script"])
            bad = []
            for m in mods:
                r = hidden.run([c["python"], "-c", "import " + m], capture_output=True, text=True,
                               timeout=CHECK_TIMEOUT_S, encoding="utf-8", errors="replace")
                if r.returncode != 0:
                    bad.append("%s: %s" % (m, ((r.stderr or "").strip().splitlines() or ["failed"])[-1]))
            code, text = (1 if bad else 0), ("\n".join(bad) if bad else "imports %d module(s)" % len(mods))
        elif cmd == "@answers":
            count, why = tools_of(c["argv"], c["env"])
            code, text = (0, "names %d tool(s)" % count) if count else (1, why)
        elif cmd == "@pip":
            r = hidden.run([sys.executable, "-m", "pip", "check"], capture_output=True, text=True,
                               timeout=CHECK_TIMEOUT_S)
            code, text = r.returncode, r.stdout + r.stderr
        else:
            folder = c["folder"] or tmp
            if not os.path.isdir(folder):
                return {"ok": False, "secs": 0, "tail": [f"folder not found: {folder}"]}
            argv = [git_bash(), "-c", cmd] if cmd.startswith("bash ") else None   # else cmd.exe / sh runs it
            first, _, args = cmd.partition(" ")
            if argv is None and os.path.isfile(os.path.join(folder, first)):     # cmd.exe did not find build.bat
                cmd = f'"{os.path.join(folder, first)}" {args}'.strip()          # in its own folder (live, 2026-10-23)
            r = hidden.run(argv or cmd, shell=argv is None, capture_output=True, text=True, cwd=folder,
                               timeout=CHECK_TIMEOUT_S, encoding="utf-8", errors="replace")
            code, text = r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        code, text = 1, f"took longer than {CHECK_TIMEOUT_S} s"
    except OSError as e:
        code, text = 1, str(e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    secs = round((datetime.datetime.now() - started).total_seconds(), 1)
    out = {"ok": code == 0, "secs": secs, "tail": [l for l in text.strip().splitlines() if l.strip()][-TAIL_LINES:]}
    return out if count is None else dict(out, count=count)


def worse(old, new):
    """did this check get worse? It built before and fails now, or a helper names fewer tools than before (F-653)"""
    if not old.get("ok"):
        return False
    return not new.get("ok") or (new.get("count") is not None and new["count"] < (old.get("count") or 0))


def run_all():
    results = {}
    for c in checks():
        res = run_check(c)
        results[c["name"]] = res
        print(f"   {c['name']}: {'builds' if res['ok'] else 'FAILS'} ({res['secs']} s)")
        if not res["ok"]:
            for line in res["tail"]:
                print(f"      {line}")
    return results


# ---- commands -------------------------------------------------------------------------------------------------

def cmd_checks():
    cs = checks()
    if not cs:
        print("No build checks on this PC (build_check = <name> | <folder> | <command> in lanes.conf).")
    for c in cs:
        print(f"   {c['name']}: {c['command']}" + (f"  (in {c['folder']})" if c["folder"] else ""))
    return 0


def cmd_risk(items):
    for item in items:
        hold, hold_why = held(item)
        if hold:
            print(f"HELD\t{item}\t{hold_why} (gu_hold in lanes.conf: not offered)")
            continue
        crit, why = risk(item)
        print(f"{'BUILD-CRITICAL' if crit else 'low'}\t{item}\t{why}")
    return 0


def cmd_before(items):
    state = {"when": now(), "versions": {}, "prints": {}, "baseline": {}}
    for item in items:
        state["versions"][item] = current_version(item)
        if item.startswith("pip:") and state["versions"][item] and fake_versions() is None:
            import safe_parts
            state["prints"][item] = safe_parts.wheel_prints(parse_item(item)[1], state["versions"][item])
        print(f"   {item}: now {state['versions'][item] or 'version not found (cannot be put back by itself)'}")
    if not checks():
        print("No build checks set: nothing to compare with. Add build_check lines to lanes.conf.")
    print("Known-good build, before updating:")
    state["baseline"] = run_all()
    save_state(state)
    already = [n for n, r in state["baseline"].items() if not r["ok"]]
    if already:
        print("Already failing before any update (they cannot judge it): " + ", ".join(already))
    return 0


def cmd_after():
    state = load_state()
    if not state.get("baseline"):
        if state.get("when") and not checks():
            # 0.135.1 (F-050): "before" was run on a PC with no build checks; "run before first" sent the person in a
            # circle. Nothing was compared, so nothing can have broken.
            print("No build checks are set on this PC, so there was nothing to compare before and after: the update is "
                  "kept. (Add build_check lines to lanes.conf to have updates test-built.)")
            return 0
        print("No baseline: run `gu_guard.py before <item>...` before installing.")
        return 2
    print("After the update:")
    results = run_all()
    broke = [n for n, r in results.items() if worse(state["baseline"].get(n, {}), r)]
    # 0.135.2 (F-106, 2026-11-11): the Game Bridge build failed once right after the Blender update and passed on the
    # very next run with nothing changed, so a safe update was called BROKEN. A check that broke is run once more.
    by_name = {c["name"]: c for c in checks()}
    for n in list(broke):
        again = run_check(by_name[n]) if n in by_name else {"ok": False}
        if again["ok"] and not worse(state["baseline"].get(n, {}), again):
            broke.remove(n)
            results[n] = again
            print(f"   {n}: failed once, then built on a second run with nothing changed: a check that fails now and"
                  " then, not the update")
    fixed = [n for n, r in results.items() if r["ok"] and not state["baseline"].get(n, {}).get("ok", True)]
    state["after"] = {"when": now(), "results": results}
    save_state(state)
    if fixed:
        print("Builds now that failed before: " + ", ".join(fixed))
    # 0.126.0 (issue #1): name only what moved since `before` and was not already proved safe by an earlier `after`.
    kept = state.setdefault("kept", [])
    moved = [i for i, v in state.get("versions", {}).items() if v and current_version(i) != v]
    if broke:
        print("BROKEN BY THE UPDATE: " + ", ".join(broke) + ". Put it back: gu_guard.py putback <item>")
        suspects = [i for i in moved if i not in kept] or [i for i, v in state.get("versions", {}).items()
                                                          if v and i not in kept]
        for item in suspects:
            print(f"   {item}: back to {state['versions'][item]}")
        if kept:
            print("   (already proved safe by an earlier check, so not suspected: " + ", ".join(kept) + ")")
        return 1
    kept.extend(i for i in moved if i not in kept)
    save_state(state)
    print("SAFE: every check that built before still builds.")
    return 0


def cmd_putback(item):
    version = load_state().get("versions", {}).get(item)
    if not version:
        print(f"No version noted for {item}; it cannot be put back by itself. Say so to the person.")
        return 2
    argv = putback_command(item, version)
    if fake_versions() is not None:
        print("would run: " + " ".join(argv))
        return 0
    if argv[0] == "winget":                     # 0.110.0: no Yes click when the quiet-install task is set up
        try:
            import quiet_install
            if quiet_install.ready()[0]:
                argv = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "quiet_install.py"),
                        "run", "winget:%s@%s" % (parse_item(item)[1], version), "--force"]
        except Exception:  # noqa: BLE001 - the ordinary way still works
            pass
    print(f"Putting {item} back to {version} ...")
    r = hidden.run(argv, capture_output=True, text=True, timeout=CHECK_TIMEOUT_S, encoding="utf-8",
                       errors="replace")
    have = installed_versions(item)
    ok, line = put_back_said(version, have)
    print(line + ("" if ok else "; the installer said: " + (r.stdout + r.stderr).strip()[-600:]))
    return 0 if ok else 1


def installed_versions(item):
    """every version Windows lists for a program (Blender keeps one folder per version, side by side), else the one"""
    kind, name, _, _ = parse_item(item)
    if kind != "winget" or fake_versions() is not None:
        v = current_version(item)
        return v if isinstance(v, list) else ([v] if v else [])
    r = hidden.run(["winget", "list", "--id", name, "--exact", "--disable-interactivity", "--accept-source-agreements"],
                   capture_output=True, text=True, timeout=VERSION_TIMEOUT_S, encoding="utf-8", errors="replace")
    out = []
    for line in r.stdout.splitlines():
        words = line.split()
        if name in words and words.index(name) + 1 < len(words):
            out.append(words[words.index(name) + 1])
    return out


def put_back_said(version, have):
    """0.135.2 (F-105, Blender 5.2.3 -> 5.3.0): the old version was installed beside the new one, the check read only
    the first line winget listed and said "NOT put back". Put back = the old version is among those installed."""
    if version in have:
        others = [v for v in have if v != version]
        return True, ("   now %s: put back" % version + (" (the newer %s stays installed beside it; remove it in "
                                                           "Windows Settings > Apps if it is in the way)" % ", ".join(others)
                                                           if others else ""))
    return False, "   now %s: NOT put back" % (", ".join(have) or "?")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "checks":
        return cmd_checks()
    if cmd == "risk" and rest:
        return cmd_risk(rest)
    if cmd == "before":
        return cmd_before(rest)
    if cmd == "after":
        return cmd_after()
    if cmd == "putback" and len(rest) == 1:
        return cmd_putback(rest[0])
    print(__doc__)
    return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
