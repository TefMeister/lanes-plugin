"""project-guard.py -- one session edits a game's files at a time on this PC, whatever kind of session it is (0.106.1).

Why (2026-11-06, home PC): two sessions worked The Darkness at once, an ordinary one and a /pd-style one, with no
claim held (only /pd, /lm and /ms take the live claim), both building in the one source folder; the second copied
its build over the first's b016 program. Nothing warned. With several /pd sessions allowed at once (0.106.0) this
gap matters more.

How: the first time a session WRITES a file inside a project's folder (any path with a folder named like a project
of the games record: its clone in any lane root, its builds folder ...), it holds that project on this PC, quietly.
Another session that then writes into the same project is refused with one line naming the holder. Reads never are.
The hold ends when its session ends, or HOLD_H hours after its last write (a window closed without its end steps).
The person takes it over by typing "take over <project>" (their word, never the model's).
0.119.1: releasing a lane claim on a project ends its hold too (`project-guard.py release-project <project>`,
called by lane-claim.sh): a /pd that had saved and released RE4 still blocked the next /pd for its whole window
(Developer PC, 2026-11-20: the claim said NONE, the guard said taken).

Wired: PreToolUse Write|Edit|MultiEdit|NotebookEdit (via tool-guards.py), UserPromptSubmit (via prompt-guards.py,
for "take over"), SessionEnd (hooks.json). Shell commands are read only for a `git commit` inside a held project
(0.135.10, F-088): a build or copy is fuzzy to tell from text, a commit is not. Only with the extra `project_guard` on. Never fails closed.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))

STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
HOLD_DIR = os.path.join(STATE_DIR, "projects-held")
HOLD_H = 3
REFRESH_S = 60          # the hold's "last write" time is rewritten at most once a minute
SECONDS_PER_MINUTE = 60  # for the refusal's "last edit N min ago"
EDITS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def conf(key):
    path = os.environ.get("LANES_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "lanes.conf")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return ""
    found = re.findall(r"^\s*" + re.escape(key) + r"\s*=\s*(.*?)\s*(?:\s#.*)?$", text, re.M)
    return found[-1].strip().strip('"') if found else ""


def projects():
    """every project name in the games record (games.tsv)"""
    rec = os.environ.get("LANES_GAMES_RECORD") or conf("games_record")
    try:
        with open(os.path.join(rec, "games.tsv"), encoding="utf-8") as f:
            return {ln.split("\t")[0].strip().lower() for ln in f if ln.strip() and not ln.startswith("#")}
    except OSError:
        return set()


def project_of(path, names):
    for seg in re.split(r"[\\/]+", path or ""):
        if seg.lower() in names:
            return seg.lower()
    return None


def hold_file(project):
    return os.path.join(HOLD_DIR, project + ".json")


def read_hold(project):
    try:
        with open(hold_file(project), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def own_window_pid():
    """the Claude window this hook runs under (0 when it cannot be told)"""
    try:
        import doorman
        live, procs = set(doorman.session_pids()), doorman.processes()
    except Exception:  # noqa: BLE001
        return 0
    pid, seen = os.getpid(), 0
    while pid in procs and seen < 12:
        if pid in live:
            return pid
        pid, seen = procs[pid][0], seen + 1
    return 0


def window_gone(h):
    """0.130.0: a hold whose Claude window has closed is free at once (2026-12-02/03: finished windows kept their
    games for hours, and a closed one for up to HOLD_H). Only when the hold names its window and the PC can be read."""
    pid = (h or {}).get("pid")
    if not pid or os.name != "nt":
        return False
    try:
        import doorman
        return int(pid) not in doorman.session_pids()
    except Exception:  # noqa: BLE001
        return False


def write_hold(project, sid, since=None, pid=None, claim=None):
    old = read_hold(project) or {}
    if claim is None and old.get("session") == sid:
        claim = old.get("claim")            # a claimed game stays claimed when its window writes on
    try:
        os.makedirs(HOLD_DIR, exist_ok=True)
        now = time.time()
        with open(hold_file(project), "w", encoding="utf-8") as f:
            json.dump({"session": sid, "since": since or now, "last": now,
                       "since_iso": time.strftime("%Y-%m-%d %H:%M", time.localtime(since or now)),
                       "pid": pid if pid is not None else own_window_pid(), "claim": claim or ""}, f)
    except OSError:
        pass


def release_session(sid):
    try:
        names = os.listdir(HOLD_DIR)
    except OSError:
        return
    for n in names:
        h = read_hold(n[:-5]) if n.endswith(".json") else None
        if h and h.get("session") == sid:
            try:
                os.remove(os.path.join(HOLD_DIR, n))
            except OSError:
                pass


def release_project(project):
    """the lane claim on this project was given back: whoever held it is done with it"""
    try:
        os.remove(hold_file(project.strip().lower()))
        return True
    except OSError:
        return False


# F-538 (2026-12-23, 0.138.1): the live claim stopped a second /pd or /lm on a game, never another kind of window: a
# research window changed Fallout's board row and its saved prompt while /pd fallout held the claim. A game's board page
# and its saved prompt belong to the window that claimed it; another window leaves a NEW file in the game's inbox.
BOARD_FILE = re.compile(r"(?:^|[\\/])([^\\/]+)[\\/](?:status|next)[\\/]([^\\/\s\"']+)\.md\b", re.I)


def claimed_by_other(project, sid):
    """the hold of another open window that CLAIMED this game (lane-claim.sh take), else None"""
    h = read_hold(project)
    if h and h.get("claim") and h.get("session") != sid and time.time() - h.get("last", 0) < HOLD_H * 3600 \
            and not window_gone(h):
        return h
    return None


def board_game(path):
    """the game whose board page or saved prompt this path is (in any copy of the board), else None"""
    board = os.path.basename((conf("board") or "").rstrip("/\\")).lower()
    m = BOARD_FILE.search(path or "")
    return m.group(2).lower() if m and board and m.group(1).lower() == board else None


def say_claimed(project, h):
    sys.stderr.write(
        "PROJECT GUARD: %s is claimed by another window on this PC (%s, since %s), so its board page and its saved "
        "prompt are that window's to write. Nothing is lost: put what you wanted to add in a NEW file, "
        "<%s's folder>/modding-notes/inbox/%s-<lane>-<slug>.md; that window is told about it when it gives the claim "
        "back and folds it in. Say so in your reply. (The person can type \"take over %s\".)\n"
        % (project, h["claim"], h.get("since_iso", "?"), project, time.strftime("%Y-%m-%d"), project))
    return 2


def left_in_inbox(project, since):
    """files other windows left in this game's inbox folders since `since`"""
    root, found = os.path.expanduser(conf("root")), []
    for d, dirs, names in os.walk(os.path.join(root, project)) if root else []:
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "build", "builds")]
        if os.path.basename(d) == "inbox":
            found += [n for n in names if n.endswith(".md") and n.lower() != "readme.md"
                      and os.path.getmtime(os.path.join(d, n)) >= since]
    return sorted(found)


def on_edit(data, sid):
    tin = data.get("tool_input") or {}
    path = tin.get("file_path") or tin.get("notebook_path") or ""
    game = board_game(path)
    if game:
        h = claimed_by_other(game, sid)
        return say_claimed(game, h) if h else 0
    if "inbox" in re.split(r"[\\/]+", path.lower())[:-1] and not os.path.exists(path):
        return 0                            # a new note for another window: always welcome, and it holds nothing
    names = projects()
    project = project_of(path, names) if names else None
    if not project:
        return 0
    now = time.time()
    h = read_hold(project)
    if h and h.get("session") != sid and now - h.get("last", 0) < HOLD_H * 3600 and not window_gone(h):
        mins = int((now - h.get("last", 0)) / SECONDS_PER_MINUTE)
        sys.stderr.write(
            "PROJECT GUARD: another session on this PC is working on %s (since %s, last edit %d min ago). Two "
            "sessions editing one game overwrite each other's files (The Darkness b016, 2026-11-06). Work on another "
            "game, or ask the person: typing \"take over %s\" hands it to this session.\n"
            % (project, h.get("since_iso", "?"), mins, project))
        return 2
    if not h or h.get("session") != sid:
        write_hold(project, sid)
    elif now - h.get("last", 0) > REFRESH_S or not h.get("pid"):
        write_hold(project, sid, since=h.get("since"))
    return 0


# F-088 (2026-11-25): a /pd changed four files with a script while another session held the project; only its next
# Edit was stopped. A shell `git commit` inside a held project is checked as well: the moment the two sessions' work
# would collide. A commit never TAKES a hold (the Keeper and save steps commit in many repos).
COMMIT_RE = re.compile(r"\bgit\b(?:\s+-C\s+(\"[^\"]+\"|'[^']+'|\S+))?(?:\s+-c\s+\S+)*\s+commit\b")
CD_RE = re.compile(r"^\s*(?:cd|Set-Location|pushd)\s+(\"[^\"]+\"|'[^']+'|\S+)", re.I)
SEGMENTS = re.compile(r"&&|\|\||;|\n")


def commit_dirs(command, cwd):
    """The folder of every `git commit` in a shell command (following `cd` and `git -C`)."""
    here, out = cwd or "", []
    for seg in SEGMENTS.split(command or ""):
        m = CD_RE.match(seg)
        if m:
            target = m.group(1).strip("\"'")
            here = target if re.match(r"^([A-Za-z]:|/|\\\\|~)", target) else os.path.join(here, target)
            continue
        c = COMMIT_RE.search(seg)
        if c:
            d = (c.group(1) or "").strip("\"'")
            out.append(d if d and re.match(r"^([A-Za-z]:|/|\\\\|~)", d) else os.path.join(here, d) if d else here)
    return out


def on_shell(data, sid):
    tin = data.get("tool_input") or {}
    dirs = commit_dirs(tin.get("command", ""), data.get("cwd", ""))
    if not dirs:
        return 0
    board = os.path.basename((conf("board") or "").rstrip("/\\")).lower()
    if board and any(os.path.basename(d.rstrip("/\\")).lower() == board for d in dirs):
        for seg in SEGMENTS.split(tin.get("command") or ""):
            if re.search(r"\bgit\b.*\b(add|commit)\b", seg):
                for m in re.finditer(r"(?:^|[\s\"'/\\])(?:status|next)[/\\]([^\s\"'/\\]+)\.md\b", seg):
                    h = claimed_by_other(m.group(1).lower(), sid)
                    if h:
                        return say_claimed(m.group(1).lower(), h)
    names = projects()
    now = time.time()
    for d in dirs:
        project = project_of(d, names) if names else None
        if not project:
            continue
        h = read_hold(project)
        if h and h.get("session") != sid and now - h.get("last", 0) < HOLD_H * 3600 and not window_gone(h):
            sys.stderr.write(
                "PROJECT GUARD: another session on this PC is working on %s (since %s). This commit would put this "
                "window's changes (made by a script, which the guard cannot see) on top of that session's work. Leave "
                "it to that session, or ask the person: typing \"take over %s\" hands it to this session.\n"
                % (project, h.get("since_iso", "?"), project))
            return 2
    return 0


# 0.118.2 (2026-11-19, Developer PC): another session's message that QUOTED "take over atomic-fork-vr" handed the
# project to the session that only received it, locking out the one working on it. What another session (or a paste)
# brought in is not the person's word: those blocks are cut out before "take over" is looked for.
NOT_THE_PERSON = re.compile(r"<(cross-session-message|pasted_content)\b.*?(?:</\1>|\Z)", re.S | re.I)
TAKE_OVER = re.compile(r"\btake over\b([^\n.,;:!?]*)", re.I)
WORDS_LOOKED_AT = 6


def spoken(prompt):
    return NOT_THE_PERSON.sub(" ", prompt or "")


def project_named(rest, names):
    """The project the words after "take over" name, typed as Tefa types it: "atomic fork vr", "Atomic-Fork",
    "the darkness" (0.118.2: only the first word was read, so "atomic fork vr" matched nothing and said nothing)."""
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9._]+", rest)][:WORDS_LOOKED_AT]
    for start in ([0, 1] if words[:1] == ["the"] else [0]):
        for end in range(len(words), start, -1):
            cand = "-".join(words[start:end])
            for name in (cand, cand + "-vr", "the-" + cand, "the-" + cand + "-vr"):
                if name in names:
                    return name
    return None


def on_prompt(data, sid):
    m = TAKE_OVER.search(spoken(data.get("prompt")))
    if not m or not m.group(1).strip():
        return 0
    project = project_named(m.group(1), projects())
    if not project:
        note = ("PROJECT GUARD: \"take over\" was heard, but \"%s\" names no project in this PC's games record, so "
                "nothing was handed over. Tell the person, and ask for the project's name as the list writes it "
                "(for example atomic-fork-vr)." % m.group(1).strip()[:60])
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": note}}))
        return 0
    old = read_hold(project)
    write_hold(project, sid)
    note = "PROJECT GUARD: this session now holds %s on this PC (the person said \"take over\")." % project
    if old and old.get("session") != sid:
        note += " The session that held it may still be open: tell the person it should stop editing %s." % project
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": note}}))
    return 0


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "claim-project":
        # called by lane-claim.sh when a claim is taken: the window that runs it holds the game from now on
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        project = sys.argv[2].strip().lower()
        h = read_hold(project)
        if sid and h and h.get("session") != sid and time.time() - h.get("last", 0) < HOLD_H * 3600 and not window_gone(h):
            print("project guard: another open window is still writing in %s (last edit %d min ago); its hold stays "
                  "until it ends, or the person types \"take over %s\"."
                  % (project, int((time.time() - h.get("last", 0)) / SECONDS_PER_MINUTE), project))
        elif sid:
            write_hold(project, sid, claim=sys.argv[3].strip() or "claim")
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "release-project":
        project = sys.argv[2].strip().lower()
        h = read_hold(project) or {}
        if release_project(project):
            print("project guard: the hold on %s on this PC ended with the claim." % project)
            notes = left_in_inbox(project, h.get("since", 0)) if h.get("claim") else []
            if notes:
                print("project guard: other windows left %d note(s) for %s while it was claimed; fold them in before you "
                      "end: %s" % (len(notes), project, ", ".join(notes)))
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "held":
        # 0.131.0, for lane-claim.sh's report: exit 0 = an open Claude window on this PC holds the project, 1 = none
        # does (no hold, an old one, or its window has closed), 2 = cannot tell (this PC's windows cannot be read)
        h = read_hold(sys.argv[2].strip().lower())
        if h and time.time() - h.get("last", 0) < HOLD_H * 3600 and not window_gone(h):
            return 0
        if os.name != "nt" and not os.environ.get("LANES_PG_ANY_OS"):
            return 2
        return 1
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", "replace"))
    except Exception:
        return 0
    try:
        import features
        if not features.is_on("project_guard"):
            return 0
    except Exception:
        pass
    event = data.get("hook_event_name", "")
    sid = data.get("session_id", "") or "unknown"
    if event == "SessionEnd":
        release_session(sid)
        return 0
    if event == "UserPromptSubmit":
        return on_prompt(data, sid)
    if event == "PreToolUse" and data.get("tool_name") in EDITS:
        return on_edit(data, sid)
    if event == "PreToolUse" and data.get("tool_name") in ("Bash", "PowerShell"):
        return on_shell(data, sid)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        sys.exit(0)
