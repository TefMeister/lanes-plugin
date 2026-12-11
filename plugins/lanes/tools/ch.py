#!/usr/bin/env python3
"""ch.py - Code health: a full re-read of our own tools, looking for what can be tidied without breaking anything
(0.89.0, 2026-10-27).

Asked for by the maintainer, 2026-10-27, after the first hand-run pass over BeG0nE, the o-matiC tools and Lanes:
"it's been months of adding stuff and maybe a complete re-read of the code is in order, but at the same time i hope
this is not going to break things that actually work right now, so please save a working copy of everything", then
"if this is useful to do on a more regular basis, please make a slash command /ch for Code health and also add this
slash command to the /fullscan function". /lanes:ch follows this tool; PROTOCOL section 37.

    python ch.py repos                 the repos it looks after (lanes.conf `ch_repo =`, else every `ours =`)
    python ch.py backup                the working copy, BEFORE any change: a `pre-ch-<date>` tag in every repo,
                                       pushed to GitHub, and a bundle of each repo's full history in the backup
                                       folder (lanes.conf `ch_backup =`, else ~/Lanes code health backups;
                                       never the synced transfer folder, 0.135.1)
    python ch.py scan [--json]         the read-only look, in plain words: possible errors, code with no caller left
                                       anywhere (tests and docs count as callers), settings that are named but never
                                       used, twin copies that drifted apart, and leftovers taking space on this PC
    python ch.py done                  stamp the run (for the weekly full scan's report)

WHAT THE FIRST PASS TAUGHT (2026-10-27), built in so the next one does not repeat it
  - "Unused" from a checker is a lead, not a verdict: a helper only the tests call (changed_region) was removed and
    put back the same hour. So a name is reported as having no caller only when it appears ONCE in the whole repo,
    counting tests, docs and command files.
  - A setting that is named but never read can be a safety limit that was planned and never wired in (VR Bench's
    STAGE_TIMEOUT_S): that is a job for a board row, never something to delete.
  - Two copies of one script drift: BeG0nE's Village grip had a 2026-10-24 fix the Lanes copy never got. The twins
    check (shared with /lanes:gu) reads the display name and "the maintainer" as the same word, since the Lanes copy
    is rewritten that way on purpose.

Python checks use ruff and vulture when installed (`pip install ruff vulture`); without them the scan says so and
carries on. Never edits code: the session decides, from the scan and the Inspector's notes, what to change.
Tests set LANES_CONFIG, LANES_STATE_DIR and LANES_CH_TODAY.
"""
import datetime
import glob
import json
import os
import re
import subprocess
import sys

import gu
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
STATE_FILE = os.path.join(STATE_DIR, "ch.json")
TOOL_TIMEOUT_S = 300          # one ruff or vulture run over one repo
GIT_TIMEOUT_S = 120           # a tag push or a bundle of one repo
VERSION_ASK_TIMEOUT_S = 30    # asking whether ruff or vulture is installed
GREP_TIMEOUT_S = 60           # counting one name across a repo
VULTURE_CONFIDENCE = 60       # vulture's own scale; below this it guesses too much
KEEP_PLUGIN_VERSIONS = 2      # newest cached plugin versions that are never called leftovers
# Errors and leftovers only; style rules (quote style, % formatting) are not health.
RUFF_RULES = "F401,F541,F811,F821,F841,E9,F63,F7,B006,UP020"
RUFF_SKIP = "archive,old-text-banner"
VULTURE_SKIP = "*/tests/*,*test_*,*/archive/*,*/old-*/*"
SETTINGS_FILE_HINT = re.compile(r"(settings|_settings|conf|config)\.py$")
NAME_IN_HIT = re.compile(r"unused (function|variable|class|method|property|import) '([^']+)'")
STRUCT_FIELD = re.compile(r"unused attribute '(b[A-Z]|cb[A-Z]|dw[A-Z]|w[A-Z])")  # ctypes structure fields


def today():
    fake = os.environ.get("LANES_CH_TODAY")
    return datetime.date.fromisoformat(fake) if fake else datetime.date.today()


def repos():
    own = gu.conf_values("ch_repo") or gu.conf_values("ours")
    return [r for r in own if os.path.isdir(os.path.join(r, ".git"))]


def backup_dir():
    own = gu.conf_values("ch_backup")
    if own:
        return own[-1]
    # 0.135.1 (F-016): never the transfer folder: it is a synced cloud folder (MEGA, nearly full in 2026-11), and every
    # backup bundle and old Lanes copy would upload there
    return os.path.join(os.path.expanduser("~"), "Lanes code health backups")


CORRECTIONS_TIMEOUT_S = 600     # the corrections check over every clone on the PC (F-362: 131 clones on the Workshop)


def run(cmd, cwd=None, timeout=TOOL_TIMEOUT_S):
    try:
        p = hidden.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout)
        return p.returncode, p.stdout + p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def has_module(name):
    return run([sys.executable, "-m", name, "--version"], timeout=VERSION_ASK_TIMEOUT_S)[0] == 0


# ---- backup ---------------------------------------------------------------------------------------------------

def backup():
    tag = "pre-ch-" + today().isoformat()
    dest = os.path.join(backup_dir(), tag)
    os.makedirs(dest, exist_ok=True)
    lines, bad = [], 0
    for r in repos():
        name = os.path.basename(r.rstrip("/\\"))
        rc, out = run(["git", "-C", r, "tag", "-a", tag, "-m", "Working copy before a code health pass"],
                      timeout=GIT_TIMEOUT_S)
        made = rc == 0 or "already exists" in out
        pushed = run(["git", "-C", r, "push", "-q", "origin", tag], timeout=GIT_TIMEOUT_S)[0] == 0 if made else False
        bundled = run(["git", "-C", r, "bundle", "create", os.path.join(dest, name + ".bundle"), "--all"],
                      timeout=GIT_TIMEOUT_S)[0] == 0
        ok = made and pushed and bundled
        bad += not ok
        lines.append(f"  {'ok ' if ok else 'NO '} {name}: tag {'pushed' if pushed else 'NOT pushed'}, "
                     f"bundle {'saved' if bundled else 'NOT saved'}")
    lines.insert(0, f"Working copy {tag}: {len(lines)} repo(s), bundles in {dest}")
    lines.append("Every repo saved." if not bad else f"{bad} repo(s) NOT fully saved: fix that before changing code.")
    return "\n".join(lines), bad == 0


# ---- the scan -------------------------------------------------------------------------------------------------

def ruff_findings(repo):
    rc, out = run([sys.executable, "-m", "ruff", "check", "--select", RUFF_RULES, "--output-format", "concise",
                   "--no-cache", "--extend-exclude", RUFF_SKIP, "."], cwd=repo)
    return [line for line in out.splitlines() if re.match(r"^\S.*:\d+:\d+: [A-Z]+\d+", line)]


def mentions(repo, name, code_only=False):
    """How many times `name` appears as a word in the repo's tracked text files (code, tests, docs, commands).
    code_only leaves out Markdown: a plan that names a setting is not code that reads it."""
    spec = ["--", ".", ":!*.md"] if code_only else []
    rc, out = run(["git", "-C", repo, "grep", "-c", "-w", "-I", "-e", name] + spec, timeout=GREP_TIMEOUT_S)
    return sum(int(line.rsplit(":", 1)[1]) for line in out.splitlines() if line.rsplit(":", 1)[-1].isdigit())


def vulture_findings(repo):
    """(no caller anywhere, settings never read): vulture's leads, kept only when the name appears once."""
    rc, out = run([sys.executable, "-m", "vulture", ".", "--min-confidence", str(VULTURE_CONFIDENCE),
                   "--exclude", VULTURE_SKIP], cwd=repo)
    dead, unread = [], []
    for line in out.splitlines():
        m = NAME_IN_HIT.search(line)
        if not m or STRUCT_FIELD.search(line):
            continue
        is_setting = m.group(1) == "variable" and (m.group(2).isupper() or SETTINGS_FILE_HINT.search(line))
        if mentions(repo, m.group(2), code_only=bool(is_setting)) > 1:
            continue
        (unread if is_setting else dead).append(line.strip())
    return dead, unread


def twins():
    out = []
    for v in gu.conf_values("twin"):
        t = gu.compare_twin(*gu.twin_pair(v))
        if t.get("error") or t["differ"] or t["only_a"] or t["only_b"]:
            out.append(t)
    return out


CLAUDE_PROCESS_WORDS = ("claude", "node")   # Claude Code runs as claude.exe (or under node)


def in_use_by(version_dir):
    """0.127.0 (issue #25): the process numbers in a cached version's `.in_use` folder (Claude Code's own marker) whose
    process is still a Claude window. A number alone misleads: Windows hands old numbers to other programs (a marker
    named 8644, which ShareX had been given since), so the process's name is checked too."""
    marker = os.path.join(version_dir, ".in_use")
    try:
        pids = [n for n in os.listdir(marker) if n.isdigit()]
    except OSError:
        return []
    live = []
    for pid in pids:
        try:
            out = hidden.run(["tasklist", "/FI", "PID eq %s" % pid, "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        name = out.split(",")[0].strip('" \r\n').lower() if out.startswith('"') else ""
        if any(w in name for w in CLAUDE_PROCESS_WORDS):
            live.append(pid)
    return live


def plugin_leftovers():
    """Old cached Lanes versions beyond the newest few, with their size in MB."""
    base = os.path.join(os.path.expanduser("~"), ".claude", "plugins", "cache", "lanes-plugin", "lanes")
    vers = sorted((d for d in glob.glob(os.path.join(base, "*")) if os.path.isdir(d)),
                  key=lambda d: [int(x) if x.isdigit() else 0 for x in os.path.basename(d).split(".")])
    old = vers[:-KEEP_PLUGIN_VERSIONS] if len(vers) > KEEP_PLUGIN_VERSIONS else []
    old = [d for d in old if not in_use_by(d)]   # 0.127.0: a version an open Claude window still runs is not offered
    size = 0
    for d in old:
        for root, _, files in os.walk(d):
            size += sum(os.path.getsize(os.path.join(root, f)) for f in files)
    return [os.path.basename(d) for d in old], round(size / 1e6, 1)


def command_leftovers():
    """Files in ~/.claude/commands that are not commands: temp files of an interrupted copy, old .bak copies."""
    d = os.path.join(os.path.expanduser("~"), ".claude", "commands")
    try:
        return sorted(f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f)) and not f.endswith(".md"))
    except OSError:
        return []


def _json_of(out):
    try:
        return json.loads(out[out.index("{"):])
    except ValueError:
        return None


def rule_reach():
    """0.105.0 (audit P9, 2026-11-06): rule-reach-scan.py had been run by nothing since 0.15.0. A standing rule that
    no always-read file mentions, or whose heading carries no searchable word, never reaches a session. Reads the
    always-loaded rules (lanes.conf `rules_always`) against the full rules (`rules_file`). None when not set."""
    always = [p for p in gu.conf_values("rules_always") if os.path.isfile(p)]
    if not always:
        return None
    cmd = [sys.executable, os.path.join(HERE, "rule-reach-scan.py")]
    for p in always:
        cmd += ["--always", p]
    for p in gu.conf_values("rules_file"):
        if os.path.isfile(p):
            cmd += ["--rules", p]
    _rc, out = run(cmd + ["--json"])
    j = _json_of(out)
    if not j:
        return {"error": "the rule-reach check did not answer"}
    faults = j.get("faults", {})
    fmt = lambda e: f"{e['file']} line {e['line']}: {e['heading'][:70]}"  # noqa: E731
    return {"unreachable": [fmt(e) for e in faults.get("unreachable", [])],
            "unfindable": [fmt(e) for e in faults.get("unfindable", [])]}


def correction_clones():
    """F-362 (2026-12-11, the Workshop: 26 clones looked at of 131 in 7 folders): every clone in every clone root on
    this PC (the board's folder, the lane roots beside it, `root` / `lane_roots`), plus our own repos."""
    roots = []
    try:
        import handover
        roots = handover.roots_from(handover.read_conf())
    except Exception:  # noqa: BLE001 - the old way still works without it
        board = (gu.conf_values("board") or [""])[-1]
        if board:
            roots = [os.path.dirname(board.rstrip("/\\"))]
    clones = []
    for root in roots:
        if os.path.isdir(os.path.join(root, ".git")):
            cands = [root]
        else:
            cands = sorted(glob.glob(os.path.join(root, "*"))) if os.path.isdir(root) else []
        for p in cands:
            if os.path.isdir(os.path.join(p, ".git")) and os.path.normcase(os.path.abspath(p)) not in \
                    {os.path.normcase(os.path.abspath(c)) for c in clones}:
                clones.append(p)
    clones += [r for r in repos() if r not in clones]
    return clones


def read_scanner(rc, out, err, timed_out):
    """F-110 (2026-11-11 'did not answer'; the Workshop found the likely cause 2026-12-11): the answer is read from the
    scanner's own output only (a warning on its error output after the results made the old reader find nothing),
    and a failure says which of three it was. (result, None) or (None, why)."""
    if timed_out:
        return None, f"the corrections check took longer than {CORRECTIONS_TIMEOUT_S} s and was stopped"
    j = None
    if "{" in out:
        try:
            j, _end = json.JSONDecoder().raw_decode(out[out.index("{"):])
        except ValueError:
            j = None
    if isinstance(j, dict):
        return j, None
    tail = (err.strip().splitlines() or [""])[-1][:160]
    if rc not in (0, None):
        return None, f"the corrections check stopped with an error (exit {rc}): {tail or 'no message'}"
    first = (out.strip().splitlines() or [""])[0][:120]
    return None, f"the corrections check gave no result it could read ({first or 'nothing at all'})"


def corrections_live():
    """0.105.0 (audit P9): inbox-correction-scan.py, run by nothing since 0.16.0. A correction whose false sentence
    is still in its target file is a live falsehood. Looks in every clone on this PC (0.135.12, F-362)."""
    clones = correction_clones()
    if not clones:
        return None
    try:
        p = hidden.run([sys.executable, os.path.join(HERE, "inbox-correction-scan.py")] + clones + ["--json"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=CORRECTIONS_TIMEOUT_S)
        j, why = read_scanner(p.returncode, p.stdout or "", p.stderr or "", False)
    except subprocess.TimeoutExpired:
        j, why = read_scanner(None, "", "", True)
    except OSError as e:
        j, why = None, f"the corrections check could not be started ({e})"
    if j is None:
        return {"error": why}
    return {"live": [f"{e.get('repo')}/{e.get('target')}: {e.get('drop', '')}" for e in j.get("live", [])],
            "clones": len(clones)}


def scan():
    tools = {m: has_module(m) for m in ("ruff", "vulture")}
    report = {"date": today().isoformat(), "tools": tools, "repos": {}}
    for r in repos():
        row = {"errors": ruff_findings(r) if tools["ruff"] else None}
        row["no_caller"], row["never_read"] = vulture_findings(r) if tools["vulture"] else (None, None)
        report["repos"][os.path.basename(r.rstrip("/\\"))] = row
    report["twins"] = twins()
    report["old_plugin_versions"], report["old_plugin_mb"] = plugin_leftovers()
    report["command_leftovers"] = command_leftovers()
    report["rules"] = rule_reach()
    report["corrections"] = corrections_live()
    return report


def show(report):
    lines = [f"CODE HEALTH {report['date']}"]
    missing = [m for m, ok in report["tools"].items() if not ok]
    if missing:
        lines.append(f"  (not installed, skipped: {', '.join(missing)}; `pip install {' '.join(missing)}`)")
    for name, row in report["repos"].items():
        lines.append(f"\n== {name}")
        for key, title in (("errors", "possible errors and unused imports (ruff)"),
                           ("no_caller", "no caller left anywhere, tests and docs included"),
                           ("never_read", "settings named but never read: a planned limit never wired in?")):
            items = row[key]
            if items is None:
                continue
            lines.append(f"  {title}: {len(items) or 'none'}")
            lines += ["    " + i for i in items]
    lines.append(f"\n== twin copies that differ: {len(report['twins']) or 'none'}")
    for t in report["twins"]:
        if t.get("error"):
            lines.append(f"  {t['error']}")
            continue
        newer = {"a": "the first (master)", "b": "the second"}.get(t["newer"], "neither clearly")
        lines.append(f"  {t['a']}\n   vs {t['b']}\n   differ: {', '.join(t['differ']) or '-'}; only in first: "
                     f"{len(t['only_a'])}; only in second: {len(t['only_b'])}; newer: {newer}")
    old, mb = report["old_plugin_versions"], report["old_plugin_mb"]
    lines.append(f"\n== on this PC: {len(old)} old cached Lanes version(s), {mb} MB"
                 + (f" ({old[0]} to {old[-1]})" if old else ""))
    cl = report["command_leftovers"]
    lines.append(f"   files in ~/.claude/commands that are not commands: {len(cl) or 'none'}"
                 + (f" ({', '.join(cl)})" if cl else ""))
    rules = report.get("rules")
    if rules is not None:
        if rules.get("error"):
            lines.append(f"\n== standing rules: {rules['error']}")
        else:
            lines.append(f"\n== standing rules that cannot reach a session: {len(rules['unreachable']) or 'none'}")
            lines += ["    " + i for i in rules["unreachable"]]
            lines.append(f"   rule headings with no word a session would search for: "
                         f"{len(rules['unfindable']) or 'none'}")
            lines += ["    " + i for i in rules["unfindable"]]
    corr = report.get("corrections")
    if corr is not None:
        if corr.get("error"):
            lines.append(f"\n== corrections: {corr['error']}")
        else:
            seen = f" ({corr['clones']} clones looked at)" if corr.get("clones") else ""
            lines.append(f"\n== corrections whose false sentence is still there: {len(corr['live']) or 'none'}{seen}")
            lines += ["    " + i for i in corr["live"]]
    return "\n".join(lines)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _clash_step(job, project="all"):
    """hold this tool's job against a clash (clash.step, 0.103.0)"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import clash
    except Exception:  # noqa: BLE001
        return
    clash.step(job, project)


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "scan"
    if cmd in ("backup", "scan"):  # the stamp after a run takes no lock (2026-11-11: it took the lock again right after the full scan gave it back)
        _clash_step("ch")
    if cmd == "repos":
        print("\n".join(repos()) or "No repos: add `ch_repo = <clone>` (or `ours =`) lines to lanes.conf.")
    elif cmd == "backup":
        text, ok = backup()
        print(text)
        return 0 if ok else 1
    elif cmd == "scan":
        report = scan()
        print(json.dumps(report, indent=2) if "--json" in argv else show(report))
    elif cmd == "done":
        os.makedirs(STATE_DIR, exist_ok=True)
        state = load_state()
        state["last_run"] = today().isoformat()
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        print("Code health run stamped " + state["last_run"])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv))
