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
It installs nothing and changes nothing. Tests set LANES_GU_FAKE_WINGET (a file holding `winget upgrade`'s text)
and LANES_GU_FAKE_PIP (a JSON list like `pip list --outdated --format=json`).
"""
import json
import os
import re
import subprocess
import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window
import gu_guard  # noqa: E402

LIST_TIMEOUT_S = 180     # `winget upgrade` asks every source; a slow network takes a while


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
        pinned = pins(name, new) if kind == "pip" else []
        if pinned:
            it.update(verdict="PINNED", why="kept back by " + "; ".join(pinned))
            continue
        crit, why = gu_guard.risk(it["item"])
        it.update(verdict="BUILD-CRITICAL" if crit else "low", why=why)
    # 0.130.0: a helper kept back only by packages that are offered themselves moves with them (angr 10 offered,
    # archinfo / cle / pyvex listed as "kept back by angr", 2026-12-02): it is not held, it comes along
    # 0.131.0: as many steps deep as it goes (the Workshop, 2026-12-05: cle came along with angr, but archinfo and
    # pyvex, kept back by angr AND cle, and arpy, kept back by cle, stayed "kept back": cle was by then WITH, not
    # offered). Repeat until nothing more moves.
    moving = {gu_guard.parse_item(i["item"])[1].lower() for i in items
              if i.get("verdict") in ("BUILD-CRITICAL", "low") and i["item"].startswith("pip:")}
    changed = True
    while changed:
        changed = False
        for it in items:
            if it.get("verdict") != "PINNED":
                continue
            by = {re.sub(r"\s*\(.*$", "", x).strip().lower() for x in it["why"][len("kept back by "):].split(";")}
            if by and by <= moving:
                it.update(verdict="WITH", why="comes along with " + ", ".join(sorted(by)) + " (updated together)")
                moving.add(gu_guard.parse_item(it["item"])[1].lower())
                changed = True
    return items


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
                        ("UNKNOWN", "Installed version unknown to winget (not offered)")):
        rows = [i for i in items if i["verdict"] == word]
        if rows:
            print("%s (%d):" % (title, len(rows)))
            for i in rows:
                print("   %s\t%s" % (i["item"], i["why"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
