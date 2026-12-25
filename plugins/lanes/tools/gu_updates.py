#!/usr/bin/env python3
"""gu_updates.py - the PC's own updates for /lanes:gu, in one list (0.127.0, issue #25).

A timed full scan on the Workshop PC found the tool check half done by hand: winget and pip were listed by hand, a
package another one pins could never move but was offered anyway, and an update known to break was offered every run.

    python gu_updates.py list [--json]

lists every PC program with a newer version (`winget upgrade`) and every Python package with one (`pip list
--outdated`, this Python), each as an item gu_guard.py understands (`winget:<Id>:<have>:<new>`,
`pip:<name>:<have>:<new>`) with its verdict:
    BUILD-CRITICAL / low   from gu_guard.py's risk rules (a major jump of a program counts too)
    HELD                   `gu_hold =` in lanes.conf says it breaks something: not offered
    PINNED                 another installed package requires a version the new one is not: it could never be
                           installed without breaking that package, so it is left out, naming the pin
    CLOSE-FIRST            Git and uv: Claude Code keeps them open, so they are updated by hand with every Claude
                           window closed (F-049); the line says how
    WITH                   0.131.1: pip's own dry run of an offered package moves it too (to the version named):
                           it goes up with that package's tick, never on its own
An offered Python package is tried with `pip install --dry-run --report` (nothing is installed): if pip refuses, or the
packages it would move break a pin something else holds, it is kept back and the reason named; a package another
offered one cannot go with is marked "not together with ...".
It installs nothing and changes nothing. Tests set LANES_GU_FAKE_WINGET (a file holding `winget upgrade`'s text),
LANES_GU_FAKE_PIP (a JSON list like `pip list --outdated --format=json`), LANES_GU_FAKE_PINS and
LANES_GU_FAKE_DRYRUN ({name: {"install": [{"name", "version", "requires": [...]}]} or {"error": "..."}}).
"""
import json
import os
import re
import subprocess
import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window
import gu_guard  # noqa: E402

# F-049 (Workshop 2026-11-21): programs Claude Code itself keeps open (its shell runs Git; the connectors run through
# uv). Their update fails inside a session, so they are listed with how to do it after closing every Claude window.
IN_USE_BY_CLAUDE = {"git.git": "Git", "astral-sh.uv": "uv"}
CLOSE_FIRST = ("close every Claude Code window first (Claude's own shell and its connectors keep %s open, so the "
               "update cannot replace it), then in a plain terminal: winget upgrade --id %s")
LIST_TIMEOUT_S = 180     # `winget upgrade` asks every source; a slow network takes a while
DRYRUN_TIMEOUT_S = 240   # one `pip install --dry-run` resolves a whole family (angr: a dozen packages)


def winget_text():
    fake = os.environ.get("LANES_GU_FAKE_WINGET")
    if fake:
        return open(fake, encoding="utf-8").read()
    try:
        r = hidden.run(["winget", "upgrade", "--accept-source-agreements", "--disable-interactivity"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=LIST_TIMEOUT_S)
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def winget_rows(text):
    """(name, id, have, new) from winget's table: columns found from the header's positions."""
    lines = text.replace("\r", "").split("\n")
    head = next((i for i, l in enumerate(lines) if re.search(r"\bId\b", l) and re.search(r"\bVersion\b", l)
                 and re.search(r"\bAvailable\b", l)), None)
    if head is None:
        return []
    h = lines[head]
    cols = [h.index("Id"), h.index("Version"), h.index("Available")]
    src = h.find("Source")
    out = []
    for line in lines[head + 1:]:
        if not line.strip() or set(line.strip()) <= set("-") or len(line) < cols[2]:
            continue
        if re.match(r"^\d+ upgrades? available", line.strip()) or "require explicit targeting" in line or \
                "cannot be determined" in line or "--include-unknown" in line:
            break
        name = line[:cols[0]].strip()
        pid = line[cols[0]:cols[1]].split()[0] if line[cols[0]:cols[1]].split() else ""
        have = line[cols[1]:cols[2]].strip()
        new = (line[cols[2]:src] if src > cols[2] else line[cols[2]:]).strip().split(" ")[0]
        have = re.sub(r"\s*\(.*?\)\s*$", "", re.sub(r"^[<>]\s*", "", have)).replace(" ", "")
        if pid and new and re.match(r"^[\w+-]+(\.[\w+-]+)+$", pid):
            out.append((name, pid, have, new))
    return out


def pip_rows():
    fake = os.environ.get("LANES_GU_FAKE_PIP")
    if fake:
        data = json.load(open(fake, encoding="utf-8"))
    else:
        try:
            r = hidden.run([sys.executable, "-m", "pip", "list", "--outdated", "--format=json",
                            "--disable-pip-version-check"], capture_output=True, text=True, timeout=LIST_TIMEOUT_S)
            data = json.loads(r.stdout or "[]")
        except (OSError, subprocess.SubprocessError, ValueError):
            data = []
    return [(d["name"], d.get("version", ""), d.get("latest_version", "")) for d in data if d.get("name")]


def pins(name, new):
    """the installed packages whose requirements leave `new` of `name` out, as 'pkg (requires name<spec>)'"""
    if os.environ.get("LANES_GU_FAKE_PINS"):
        table = json.load(open(os.environ["LANES_GU_FAKE_PINS"], encoding="utf-8"))
        return table.get(name.lower(), [])
    try:
        import importlib.metadata as md
        try:
            from packaging.requirements import Requirement
        except ImportError:
            from pip._vendor.packaging.requirements import Requirement
    except ImportError:
        return []
    want = re.sub(r"[-_.]+", "-", name).lower()
    out = []
    for dist in md.distributions():
        for line in dist.requires or []:
            try:
                req = Requirement(line)
            except Exception:  # noqa: BLE001 - an odd requirement line is skipped, not fatal
                continue
            if re.sub(r"[-_.]+", "-", req.name).lower() != want or not str(req.specifier):
                continue
            if req.marker is not None:
                try:
                    if not req.marker.evaluate({"extra": ""}):
                        continue
                except Exception:  # noqa: BLE001
                    continue
            if not req.specifier.contains(new, prereleases=True):
                out.append("%s (requires %s%s)" % (dist.metadata["Name"], req.name, req.specifier))
    return out


def norm(name):
    return re.sub(r"[-_.]+", "-", (name or "").strip()).lower()


def dry_run(name, new):
    """(ok, {norm name: (version, [requires_dist])} of what pip would install or change, error text). Nothing is
    installed: `pip install --dry-run --report`. Ready-built packages only (0.140.1): for any other kind pip runs the
    package's own setup code already while it looks."""
    fake = os.environ.get("LANES_GU_FAKE_DRYRUN")
    if fake:
        table = json.load(open(fake, encoding="utf-8"))
        r = table.get(norm(name)) or table.get(name) or {"install": [{"name": name, "version": new, "requires": []}]}
        if r.get("error"):
            return False, {}, r["error"]
        return True, {norm(x["name"]): (x["version"], x.get("requires") or []) for x in r.get("install", [])}, ""
    import tempfile
    fd, report = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        r = hidden.run([sys.executable, "-m", "pip", "install", "--dry-run", "--only-binary", ":all:", "--quiet", "--disable-pip-version-check",
                        "--report", report, "%s==%s" % (name, new)], capture_output=True, text=True,
                       timeout=DRYRUN_TIMEOUT_S)
        if r.returncode != 0:
            err = [l for l in (r.stderr or "").splitlines() if l.strip()]
            return False, {}, (err[-1] if err else "pip refused (exit %d)" % r.returncode)[:200]
        data = json.load(open(report, encoding="utf-8"))
        out = {}
        for x in data.get("install", []):
            md = x.get("metadata") or {}
            if md.get("name"):
                out[norm(md["name"])] = (md.get("version", ""), md.get("requires_dist") or [])
        return True, out, ""
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return False, {}, "the dry run could not run (%s)" % type(e).__name__
    finally:
        try:
            os.remove(report)
        except OSError:
            pass


def requirement(line):
    try:
        from packaging.requirements import Requirement
    except ImportError:
        try:
            from pip._vendor.packaging.requirements import Requirement
        except ImportError:
            return None
    try:
        req = Requirement(line)
        if req.marker is not None and not req.marker.evaluate({"extra": ""}):
            return None
        return req
    except Exception:  # noqa: BLE001 - an odd line is skipped
        return None


def group_by_dry_run(items):
    """0.131.1 (the Workshop, 2026-12-07): "comes along" was decided from the pins alone, never asking what the NEW
    version of the offered package needs. pip said angr 10.0.8 moves z3-solver to 5.4.1.0 (not 5.5.0.0) and psutil to
    7.2.2 (breaking x64dbg_automate), keeps arpy at 1.1.1, and refuses claripy 9.3.7 and bitstring 5. Now each offered
    package is dry-run and what it really moves decides."""
    pip_items = {norm(gu_guard.parse_item(i["item"])[1]): i for i in items if i["item"].startswith("pip:")}
    offered = [k for k, i in pip_items.items() if i.get("verdict") in ("BUILD-CRITICAL", "low")]
    groups = {}
    for k in offered:
        it = pip_items[k]
        _, name, _, new = gu_guard.parse_item(it["item"])
        ok, moves, err = dry_run(name, new)
        if not ok:
            it.update(verdict="PINNED", why="pip refuses to install it: " + err)
            continue
        moves.pop(k, None)
        moving = set(moves) | {k}
        broken = []
        for m, (v, _) in sorted(moves.items()):
            held_by = [x for x in pins(m, v) if norm(re.sub(r"\s*\(.*$", "", x)) not in moving]
            if held_by:
                broken.append("%s to %s, which %s" % (m, v, "; ".join(held_by)))
        if broken:
            it.update(verdict="PINNED", why="kept back: it would also move " + " and ".join(broken))
            continue
        groups[k] = (name, moves)
    for k, (name, moves) in groups.items():
        for m, (v, _) in moves.items():
            other = pip_items.get(m)
            if other is None or other.get("verdict") in ("HELD", "UNKNOWN") or m in groups:
                continue
            other.update(verdict="WITH", why="comes along with %s, to %s (pip's dry run; updated together)" % (name, v))
    # an offered package one of the groups cannot go with (bitstring 5 beside pyvex 10.0.8's bitstring<5)
    for k, (name, moves) in groups.items():
        for m, (v, reqs) in moves.items():
            for line in reqs:
                req = requirement(line)
                if not req or not str(req.specifier):
                    continue
                y = pip_items.get(norm(req.name))
                if y is None or norm(req.name) in moves or y.get("verdict") not in ("BUILD-CRITICAL", "low"):
                    continue
                ynew = gu_guard.parse_item(y["item"])[3]
                if not req.specifier.contains(ynew, prereleases=True):
                    note = "not together with %s (%s %s needs %s%s)" % (name, m, v, req.name, req.specifier)
                    if note not in y["why"]:
                        y["why"] = y["why"] + "; " + note
    # a pin left from the old one-step guess that no dry run moves stays kept back (arpy: cle 10 keeps it at 1.1.1)
    return items


def on_our_list(kind, name, new):
    """is this version one we tried (safe_list.py, 0.140.0)? A tick on one that is not is the person's own yes"""
    import safe_list
    have = set()
    for e in safe_list.load()["entries"]:
        if e.get("bad"):
            continue
        if kind == "winget" and e["kind"] == "winget" and e["source"].lower() == name.lower():
            have.add(e["version"])
        if kind == "pip" and e["kind"] == "pip":
            have.update(v for n, v in safe_list.lock_packages(safe_list.lock_file(e)) if norm(n) == norm(name))
    if new in have:
        return "on our list of tried downloads"
    return "NOT on our list yet (we tried %s)" % ", ".join(sorted(have)) if have else "not on our list of tried downloads"


def collect():
    items = []
    for name, pid, have, new in winget_rows(winget_text()):
        items.append({"item": "winget:%s:%s:%s" % (pid, have, new), "name": name})
    for name, have, new in pip_rows():
        items.append({"item": "pip:%s:%s:%s" % (name, have, new), "name": name})
    for it in items:
        hold, why = gu_guard.held(it["item"])
        if hold:
            it.update(verdict="HELD", why=why)
            continue
        kind_, _, have_, new_ = gu_guard.parse_item(it["item"])
        if kind_ == "winget" and have_ and have_ == new_:
            # 0.130.0: winget writes an installed version it cannot read as "< 175.2.0.13423"; with the "<" gone it
            # looked like an update to the same version (Ubisoft Connect on the Workshop, 2026-12-02)
            it.update(verdict="UNKNOWN", why="winget cannot read the installed version, so this is not a known update")
            continue
        kind, name, _, new = gu_guard.parse_item(it["item"])
        if kind == "winget" and name.lower() in IN_USE_BY_CLAUDE:
            it.update(verdict="CLOSE-FIRST", why=CLOSE_FIRST % (IN_USE_BY_CLAUDE[name.lower()], name))
            continue
        pinned = pins(name, new) if kind == "pip" else []
        if pinned:
            it.update(verdict="PINNED", why="kept back by " + "; ".join(pinned))
            continue
        crit, why = gu_guard.risk(it["item"])
        it.update(verdict="BUILD-CRITICAL" if crit else "low", why=why + "; " + on_our_list(kind, name, new))
    return group_by_dry_run(items)


def main(argv):
    if not argv or argv[0] != "list":
        print(__doc__)
        return 0 if argv[:1] in ([], ["-h"], ["--help"]) else 2
    items = collect()
    if "--json" in argv:
        print(json.dumps(items, indent=1))
        return 0
    offer = [i for i in items if i["verdict"] in ("BUILD-CRITICAL", "low")]
    print("Updates to offer (%d):" % len(offer))
    for i in offer:
        print("   %s\t%s\t%s" % (i["verdict"], i["item"], i["why"]))
    for word, title in (("HELD", "Held back by gu_hold (not offered)"), ("PINNED", "Kept back by a pin (not offered)"),
                        ("WITH", "Updated together with an offered package (no tick of their own)"),
                        ("UNKNOWN", "Installed version unknown to winget (not offered)"),
                        ("CLOSE-FIRST", "Only with every Claude Code window closed (not offered here; say how)")):
        rows = [i for i in items if i["verdict"] == word]
        if rows:
            print("%s (%d):" % (title, len(rows)))
            for i in rows:
                print("   %s\t%s" % (i["item"], i["why"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
