"""handon.py -- the fresh-session nudge and the session hand-on (0.118.0, 2026-11-16).

Asked for by the maintainer, 2026-11-16: "tell me to start a new session when a topic or a feature we are working on
has come to an end and it would be wise, because of expense", and "start a new session, type in a lengthy and
accurate prompt for the re3 job and close the re2 one, when it is safe to do so". Plan: claude-memory
keeper/2026-11-16-fresh-session-and-hand-on-plan.md.

A. THE FRESH-SESSION NUDGE (extra `fresh_nudge`). After every reply (the Stop hook session-hand.py) this looks at the
   session: how big it has grown (the tokens the last reply read, or summarised at least once), whether a job has
   JUST ended (this turn saved and handed over: parcel.py send / light, handover.py close, keeper.py round --mark /
   finish, owed.sh done, or the /sp save), and whether anything is still open (a game running, a background task,
   a question to the person). Only then one line is shown: a good moment for a fresh session. Once per job: again
   only after the session has grown by NUDGE_AGAIN_TOKENS more. Never in the middle of a job.

B. THE SESSION HAND-ON (extra `hand_on`, /lanes:next). On the person's yes to a next job:
     handon.py new "<slug>"            -> where to write the next job's prompt, and the outline it must follow
     handon.py start <file> [--name N] -> opens a NEW window whose first message points at that prompt, waits until
                                          the new session has started on it, then asks for this window to close
   The close itself happens in the Stop hook, when this reply has ended, and only when ALL of these hold: everything
   this PC saved is on GitHub (or the light line names only what waits), no game is running, no background task of
   this session is still running, and the reply does not end with a question. Any one failing: the old window stays
   open and says which. The close is the doorman's normal /exit, so the session's own end steps run; never a kill.

C. THE NEW-WINDOW RULE (0.146.0, 2027-01-01). The maintainer, handing the PC over for a night of several jobs: "put in
   the prompt please that when the session gets too long or you change the game, to start it in a new window. also make
   this sort of prompt addition part of Lanes and how we do things going forward". Six windows of that night copied the
   rule into the next prompt by hand. Now the outline `new` prints holds it already filled in, under one fixed heading,
   beside "The work for this window, in order" and "The chain"; `start` refuses a prompt without it, or with its
   sentence reworded. `rule` prints the section, `rule --short` the one line a saved prompt (next/<project>.md) ends
   with, `saved <file or folder>` names each saved prompt that lacks that line.

Other verbs: status (this session's size, read from a transcript), check-close <transcript> (the four checks, for a
person or a test). Tests: tests/handon_test.py. Never fails a hook: errors -> silent.
"""
import json
import os
import re
import sys
import time
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(HOME, ".claude", "lanes")
HANDON_DIR = os.path.join(STATE_DIR, "handon")
NUDGE_STATE = os.path.join(STATE_DIR, "fresh-nudge.json")

NUDGE_TOKENS_DEFAULT = 150000      # a session that reads this much for every reply is worth starting fresh
NUDGE_AGAIN_TOKENS = 100000        # after one nudge, the next only once it has grown this much more
START_WAIT_S = 180.0               # how long the new window gets to start on its prompt
CLOSE_DELAY_S = 4.0                # after the reply ends, before /exit is typed (the input box is back by then)
LIGHT_TIMEOUT_S = 150.0
MIN_PROMPT_CHARS = 400             # a hand-on prompt is long and accurate, never one line
MARK = "LANES HAND-ON"
DETACHED_PROCESS = 0x00000008      # Windows: the child gets no console of its own
CREATE_NO_WINDOW = 0x08000000      # Windows: and no window flashes up
PLACEHOLDER = re.compile(r"(?m)^[#\s]*[^\n<]*<[^<>\n]{3,}>\s*$")      # an outline line still unfilled
ID_RE = r"[0-9]{8}-[0-9]{6}-[a-z0-9-]{1,40}"
FIRST_RE = re.compile(MARK + r" (" + ID_RE + r"): read the hand-on prompt at (.+) in full and carry it out as your job\.")
SAVE_SIGNS = re.compile(r"parcel\.py\"?\s+(?:send|light)|handover\.py\"?\s+close|keeper\.py\"?\s+(?:round\s+--mark|finish)"
                        r"|owed\.sh\"?\s+done")
SAVE_SKILLS = ("sp", "lanes:sp")
BG_STARTED = re.compile(r"^Command running in background with ID: ([A-Za-z0-9]+)", re.M)
BG_ENDED = re.compile(r"<task-id>([A-Za-z0-9]+)</task-id>.*?<status>(\w+)</status>", re.S)
UNSAVED = ("REFUSED", "saved but not handed over", "changes in no saved step")
RULE_HEADING = "## When this window gets long, or the work changes: a new window"
RULE_TEXT = ("When this session gets too long (the conversation has been summarised once, or the replies get slow), or when "
             "the work changes to another game or project, stop at the next safe point, save everything, and start the "
             "next piece in a NEW window with a fresh, long, exact prompt (`/lanes:next`). The new window's prompt "
             "carries this same rule, the whole list of what is still to do, and what the last window must do at the "
             "very end.")
RULE_SHORT = ("**Too long, or another game or project: a new window.** When this session has been summarised once or its "
              "replies get slow, or the work changes to another game or project: save, and hand the rest on to a NEW "
              "window with `/lanes:next`; its prompt carries this rule on.")
RULE_SHORT_KEY = "Too long, or another game or project: a new window."      # what `saved` looks for
WORK_HEADING = "## The work for this window, in order"
CHAIN_HEADING = "## The chain"
NO_CHAIN = "Not part of a chain."
SAVED_TOP = re.compile(r"## Next session\s*\n(.*?)(?=\n## |\Z)", re.S)      # a saved prompt's ready part
OUTLINE = """# Hand-on: <the next job, in a few words>

## The job, in Tefa's words
<quote the yes and what was asked, word for word>

## Decided so far
<every decision that holds for this job, with who decided and when>

## Read first
<the notes, board rows, dossier sections and files to read, by name, before doing anything>

## Builds and what is installed
<the build numbers, what is installed on which PC, what has been worn or tested and what not>

## Do NOT redo
<what the finished job already did or ruled out, so the new session does not repeat it>

%s
<the steps, first to last, lettered; the last one is the save and, when something is left, the hand-on to a new window>

%s
<"%s" in one line; or, when the person ordered several jobs in advance: the whole list in order, what is done struck off, which one this window is, and what the last window does at the very end>

%s
%s

## Gate, model and the first step
<GATE: / MODEL: lines, and the very first thing to do; a question only this job needs is that first step, with what each answer changes>
""" % (WORK_HEADING, CHAIN_HEADING, NO_CHAIN, RULE_HEADING, RULE_TEXT)


# ----- small helpers -----
def conf_value(key, default=""):
    try:
        import features
        v = features.conf_value(key)
        return default if v in (None, "") else v
    except Exception:  # noqa: BLE001
        return default


def is_on(name):
    try:
        import features
        return bool(features.is_on(name))
    except Exception:  # noqa: BLE001
        return False


def read_records(transcript, last=6000):
    if not transcript or not os.path.isfile(transcript):
        return []
    with open(transcript, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()[-last:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def context_tokens(records):
    """what the last reply read: its input, cached or not (0 when unknown)"""
    for r in reversed(records):
        if r.get("type") == "assistant":
            u = (r.get("message") or {}).get("usage") or {}
            n = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                 "cache_creation_input_tokens"))
            if n:
                return n
    return 0


def summarised(records):
    return any(r.get("type") == "system" and r.get("subtype") == "compact_boundary" for r in records)


def is_prompt(r):
    """a message the person typed (not a tool result, not a hook's or the system's note)"""
    if r.get("type") != "user" or r.get("isMeta"):
        return False
    c = (r.get("message") or {}).get("content")
    if isinstance(c, str):
        return not c.startswith("<")
    if isinstance(c, list):
        kinds = {b.get("type") for b in c if isinstance(b, dict)}
        return "text" in kinds and "tool_result" not in kinds
    return False


def last_turn(records):
    for i in range(len(records) - 1, -1, -1):
        if is_prompt(records[i]):
            return records[i + 1:]
    return records


def tool_uses(records):
    for r in records:
        if r.get("type") != "assistant":
            continue
        for b in (r.get("message") or {}).get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                yield b.get("name", ""), b.get("input") or {}


def job_just_ended(turn):
    for name, inp in tool_uses(turn):
        if name in ("Bash", "PowerShell") and SAVE_SIGNS.search(str(inp.get("command", ""))):
            return True
        if name == "Skill" and str(inp.get("skill", "")) in SAVE_SKILLS:
            return True
    return False


def final_text(records):
    for r in reversed(records):
        if r.get("type") == "assistant":
            texts = [b.get("text", "") for b in (r.get("message") or {}).get("content") or []
                     if isinstance(b, dict) and b.get("type") == "text"]
            if any(t.strip() for t in texts):
                return "\n".join(texts)
        elif is_prompt(r):
            return ""
    return ""


def ends_with_question(text):
    return text.rstrip().rstrip("*_`").endswith("?")


def text_of(r):
    c = (r.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    out = []
    for b in c or []:
        if isinstance(b, dict):
            if b.get("type") == "text":
                out.append(b.get("text", ""))
            elif b.get("type") == "tool_result":
                inner = b.get("content")
                out.append(inner if isinstance(inner, str) else
                           " ".join(x.get("text", "") for x in inner or [] if isinstance(x, dict)))
    return "\n".join(out)


def background_running(records):
    """background tasks this session started that have not reported an end. 0.145.1 (F-763), read off 25 real sessions: a
    start stands in the tool's own answer (backgroundTaskId), also for a command that was MOVED to the background; an end
    is a notice in a user record, or in a queued one (attachment, queue-operation) when Claude was mid-turn; a task that
    was stopped writes no notice, only the stop tool's answer. Text that merely quotes such a line starts nothing."""
    started, ended = [], set()
    for r in records:
        kind, answer = r.get("type"), r.get("toolUseResult")
        if kind == "attachment":
            a = r.get("attachment") or {}
            ended |= {tid for tid, _status in BG_ENDED.findall(str(a.get("prompt") or a.get("content") or ""))}
        elif kind == "queue-operation":
            ended |= {tid for tid, _status in BG_ENDED.findall(str(r.get("content") or ""))}
        elif kind == "user" and isinstance(answer, dict):
            if answer.get("backgroundTaskId"):
                started.append(str(answer["backgroundTaskId"]))
            if answer.get("task_id") and str(answer.get("message", "")).startswith("Successfully stopped"):
                ended.add(str(answer["task_id"]))
        elif kind == "user":
            t = text_of(r)
            started += BG_STARTED.findall(t)
            ended |= {tid for tid, _status in BG_ENDED.findall(t)}
    return [t for t in dict.fromkeys(started) if t not in ended]


def games_running():
    if os.environ.get("HANDON_TEST_GAMES") is not None:
        return [g for g in os.environ["HANDON_TEST_GAMES"].split(",") if g]
    import programs
    names, sure = programs.games()
    return names if sure else names + [programs.UNKNOWN]      # not sure keeps the window open (F-619)


def light_line():
    if os.environ.get("HANDON_TEST_LIGHT") is not None:
        return os.environ["HANDON_TEST_LIGHT"]
    try:
        p = hidden.run([sys.executable, os.path.join(HERE, "parcel.py"), "light"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=LIGHT_TIMEOUT_S)
        return (p.stdout or "").strip().splitlines()[-1] if (p.stdout or "").strip() else ""
    except Exception:  # noqa: BLE001
        return "the save check could not be read"


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


# ----- A. the nudge -----
def nudge_mark():
    try:
        return max(20000, int(str(conf_value("fresh_nudge_tokens", NUDGE_TOKENS_DEFAULT)).split()[0]))
    except ValueError:
        return NUDGE_TOKENS_DEFAULT


def nudge(session, records):
    """the one line to show, or '' (the rules in the module text)"""
    tokens, folded = context_tokens(records), summarised(records)
    if tokens < nudge_mark() and not folded:
        return ""
    turn = last_turn(records)
    if not job_just_ended(turn) or ends_with_question(final_text(records)):
        return ""
    if background_running(records) or games_running():
        return ""
    st = load(NUDGE_STATE, {})
    last = st.get(session or "-", {}).get("tokens")
    if last is not None and tokens < last + NUDGE_AGAIN_TOKENS:
        return ""
    st[session or "-"] = {"tokens": tokens, "at": time.strftime("%Y-%m-%d %H:%M")}
    st = dict(list(st.items())[-50:])
    save(NUDGE_STATE, st)
    return ("\U0001F4A1 Good moment for a fresh session: this job is saved, and this window now rereads a very long "
            "history for every reply, so each next step costs more. Say what is next and it can be handed on to a new "
            "window (/lanes:next).")


# ----- B. the hand-on -----
def slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s or "next-job")[:40].strip("-")


def new(text):
    os.makedirs(HANDON_DIR, exist_ok=True)
    path = os.path.join(HANDON_DIR, "%s-%s.md" % (time.strftime("%Y%m%d-%H%M%S"), slug(text)))
    print("Write the next job's prompt here (the Write tool), following the outline, then run handon.py start:")
    print(path)
    print()
    print(OUTLINE)
    return 0


def squeezed(text):
    """every run of spaces and line breaks as one space: a rule wrapped to another width is still the rule"""
    return " ".join((text or "").split())


def has_heading(body, heading):
    return any(line.strip() == heading for line in (body or "").splitlines())


def rule_section():
    return "%s\n%s\n" % (RULE_HEADING, RULE_TEXT)


def prompt_faults(body):
    """why `start` will not open a window on this prompt ([] = it may). 0.146.0: the new-window rule and the work list."""
    why = []
    if len((body or "").strip()) < MIN_PROMPT_CHARS:
        why.append("it is too short: a hand-on prompt is long and exact")
    if PLACEHOLDER.search(body or ""):
        why.append("a line of the outline is still unfilled (<...>)")
    if not has_heading(body, WORK_HEADING):
        why.append('the section "%s" is missing' % WORK_HEADING)
    if not has_heading(body, RULE_HEADING):
        why.append('the section "%s" is missing (`handon.py rule` prints it)' % RULE_HEADING)
    elif squeezed(RULE_TEXT) not in squeezed(body):
        why.append("the new-window rule under its heading is not word for word (`handon.py rule` prints it)")
    return why


def saved_faults(path):
    """the saved prompts (next/<project>.md) under <path> whose "Next session" does not end with the rule's one line"""
    files = [path] if os.path.isfile(path) else sorted(
        os.path.join(path, n) for n in (os.listdir(path) if os.path.isdir(path) else [])
        if n.endswith(".md") and n.lower() != "readme.md")
    out = []
    for p in files:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        m = SAVED_TOP.search(text)
        if RULE_SHORT_KEY not in squeezed(m.group(1) if m else text):
            out.append(p)
    return out


def plain_path(path):
    """0.135.2 (F-035): the first message may reach the new window with the home folder written as ~ or a Git Bash
    drive path (/c/...); both name the same file"""
    path = os.path.expanduser(path or "")
    m = re.match(r"^/([a-zA-Z])/(.*)$", path)
    if m and os.name == "nt":
        path = "%s:/%s" % (m.group(1).upper(), m.group(2))
    return path


def inside_handon_dir(path):
    real, base = os.path.realpath(plain_path(path)), os.path.realpath(HANDON_DIR)
    return os.path.dirname(real) == base and re.fullmatch(ID_RE + r"\.md", os.path.basename(real)) is not None


def first_message(path):
    hid = os.path.basename(path)[:-3]
    return "%s %s: read the hand-on prompt at %s in full and carry it out as your job." % (MARK, hid, path)


def first_allowed(text):
    """the doorman passes a first message on only when it is a hand-on pointer to a file Lanes wrote"""
    m = FIRST_RE.fullmatch(text or "")
    return bool(m) and '"' not in text and ";" not in text and inside_handon_dir(m.group(2)) \
        and os.path.isfile(plain_path(m.group(2))) and os.path.basename(m.group(2))[:-3] == m.group(1)


def first_message_path(text):
    """the prompt file a first message points at ("" when it is no hand-on message)"""
    m = FIRST_RE.fullmatch(text or "")
    return plain_path(m.group(2)) if m and inside_handon_dir(m.group(2)) else ""


# 0.123.0 (2026-11-23, Tefa: "we have to make this automatic", then "yes"): a window started by a hand-on could not edit the game
# it was handed, because the window that wrote the hand-on still held it in the project guard, and only Tefa typing "take over
# <project>" freed it. `start` notes which session handed the job on; when the new window starts on it, every game that session
# held on this PC is handed to the new one.
HOLD_DIR = os.path.join(STATE_DIR, "projects-held")
LAST_HANDED = []                      # the games the last mark_started handed over (the hook says so)


def from_file(hid):
    return os.path.join(HANDON_DIR, hid + ".from.json")


def named_in(project, text):
    """the hand-on prompt names this project (its repo name, or its name without the -vr ending as a word)"""
    t = (text or "").lower()
    short = re.sub(r"-vr$", "", project.lower())
    return project.lower() in t or bool(re.search(r"(?<![a-z0-9-])%s(?![a-z0-9]|-[a-z0-9])" % re.escape(short), t))


def pass_holds(hid, session):
    """the project guard's holds of the session that wrote hand-on <hid> go to <session>, but only for the games the
    prompt names (0.130.0: a Prototype window that handed on to a Hard Reset job lost Prototype too, 2026-12-03; a Village
    window that handed on to a Lanes job lost Village, 2026-11-26). Returns the projects moved."""
    old = load(from_file(hid), {}).get("session", "")
    if not old or not session or old == session:
        return []
    try:
        with open(os.path.join(HANDON_DIR, hid + ".md"), encoding="utf-8", errors="replace") as f:
            body = f.read()
    except OSError:
        body = None                       # no prompt to read: every hold moves, as before 0.130.0
    moved = []
    try:
        names = sorted(os.listdir(HOLD_DIR))
    except OSError:
        return []
    pid = own_session_pid()
    for n in names:
        if not n.endswith(".json"):
            continue
        path = os.path.join(HOLD_DIR, n)
        h = load(path, {})
        if h.get("session") != old:
            continue
        if body is not None and not named_in(n[:-5], body):
            continue
        now = time.time()
        save(path, {"session": session, "since": now, "last": now, "since_iso": time.strftime("%Y-%m-%d %H:%M"),
                    "handed_on_from": old, "pid": pid})
        moved.append(n[:-5])
    return moved


def mark_started(prompt, session):
    """UserPromptSubmit (hooks/handon-started.py): the new session has its hand-on prompt; it gets the old window's games"""
    del LAST_HANDED[:]
    m = FIRST_RE.search(prompt or "")
    if not m or not inside_handon_dir(m.group(2)):
        return False
    save(os.path.join(HANDON_DIR, m.group(1) + ".started"), {"session": session, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    LAST_HANDED.extend(pass_holds(m.group(1), session))
    return True


def own_session_pid():
    try:
        import doorman
        live, procs = set(doorman.session_pids()), doorman.processes()
    except Exception:  # noqa: BLE001
        return 0
    pid, seen, first_claude = os.getpid(), 0, 0
    while pid in procs and seen < 12:
        if pid in live:
            return pid
        if not first_claude and procs[pid][1] == getattr(doorman, "SESSION_EXE", "claude.exe"):
            first_claude = pid
        pid, seen = procs[pid][0], seen + 1
    # 0.130.0: a window opened by the doorman in a terminal the list does not know "could not find itself", so no
    # close request was left and a finished /fullauto window stayed open (2026-12-03): the nearest Claude will do
    return first_claude


def start(path, name=""):
    if not inside_handon_dir(path) or not os.path.isfile(path):
        print("hand-on: the prompt must be a file `handon.py new` made (in the hand-on folder); nothing opened")
        return 2
    with open(path, encoding="utf-8", errors="replace") as f:
        body = f.read()
    why = prompt_faults(body)
    if why:
        print("hand-on: nothing opened, the prompt is not ready: %s. Write it in full first." % "; ".join(why))
        return 2
    import doorman
    hid = os.path.basename(path)[:-3]
    mark = os.path.join(HANDON_DIR, hid + ".started")
    # 0.123.0: who hands the job on (Claude Code gives each session's tools its id), so its games go with the job
    save(from_file(hid), {"session": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    r = doorman.open_session(name or "Next " + hid.split("-", 2)[-1].replace("-", " "), first=first_message(path))
    if not r.get("ok"):
        print("hand-on: no new window: %s. This window stays open." % r.get("error", "it did not start"))
        return 1
    deadline = time.time() + float(os.environ.get("HANDON_START_WAIT_S", START_WAIT_S))
    while time.time() < deadline and not os.path.isfile(mark):
        time.sleep(1.0)
    if not os.path.isfile(mark):
        print("hand-on: a new window opened (%s) but has not started on the prompt within %d s. This window stays "
              "open; look at the new one." % (r.get("name") or "pid %d" % r["pid"], START_WAIT_S))
        return 1
    me = own_session_pid()
    if me:
        save(os.path.join(HANDON_DIR, "close-%d.json" % me), {"id": hid, "new_pid": r["pid"], "new_name": r.get("name", ""),
                                                             "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    print("hand-on: the new window '%s' is up and working on the prompt. %s" % (
        r.get("name") or r["pid"], "This window closes by itself when this reply ends, if it is safe."
        if me else "This window could not find itself, so it stays open: close it by hand."))
    return 0


def close_reasons(records):
    """why the old window must stay open ([] = safe to close)"""
    why = []
    light = light_line()
    if not light or any(u in light for u in UNSAVED):
        why.append("not everything is saved (%s)" % (light or "the save check said nothing"))
    games = games_running()
    if games:
        why.append("a game is still running (%s)" % ", ".join(games))
    bg = background_running(records)
    if bg:
        why.append("a background task is still running (%s)" % ", ".join(bg))
    if ends_with_question(final_text(records)):
        why.append("the reply ends with a question for Tefa")
    return why


def close_if_safe(records, pid=None):
    """Stop hook: a close was asked for this window; close it when safe. Returns the line to show, or ''."""
    pid = pid or own_session_pid()
    req = os.path.join(HANDON_DIR, "close-%d.json" % pid) if pid else ""
    if not req or not os.path.isfile(req):
        return ""
    ask = load(req, {})
    try:
        os.remove(req)                       # asked once: never loops
    except OSError:
        pass
    why = close_reasons(records)
    new_name = ask.get("new_name") or "the new window"
    if why:
        return "\U0001F6AA Hand-on: '%s' is up; this window stays open because %s." % (new_name, "; ".join(why))
    if os.environ.get("HANDON_TEST_NO_CLOSE"):
        return "\U0001F6AA Hand-on: would close now (test)."
    hidden.Popen([sys.executable, os.path.abspath(__file__), "_exit", str(pid)],
                     creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0, close_fds=True)
    return "\U0001F6AA Hand-on: '%s' has the next job; this window is saved and closes now." % new_name


STALE_CLOSE_S = 300   # a close request older than this whose window is still open is said at a session start


def stale_closes(now=None, pids=None):
    """0.119.0: close requests older than STALE_CLOSE_S whose window is still open (nothing said so before)."""
    now = now or time.time()
    out = []
    try:
        names = [n for n in os.listdir(HANDON_DIR) if n.startswith("close-") and n.endswith(".json")]
    except OSError:
        return out
    if names and pids is None:
        import doorman
        pids = doorman.session_pids()
    for n in names:
        path = os.path.join(HANDON_DIR, n)
        try:
            pid = int(n[6:-5])
            age = now - os.path.getmtime(path)
        except (ValueError, OSError):
            continue
        if age < STALE_CLOSE_S:
            continue
        if pid in (pids or []):
            out.append((pid, int(age // 60), load(path, {}).get("new_name", "")))
        else:
            try:
                os.remove(path)          # its window is gone: nothing left to say
            except OSError:
                pass
    return out


def brief():
    lines = ["HAND-ON: window pid %d was asked to close %d min ago (its next job went to '%s') and is still open: "
             "close it with `doorman.py close %d --local` once it is saved, and tell the person in one line." % (
                 pid, mins, name or "a new window", pid) for pid, mins, name in stale_closes()]
    if lines:
        print("\n".join(lines))
    return 0


def exit_later(pid):
    time.sleep(CLOSE_DELAY_S)
    import doorman
    if pid in doorman.session_pids():
        hidden.run([sys.executable, os.path.join(HERE, "doorman.py"), "_type", str(pid)],
                       creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
    return 0


def main(argv):
    verb = argv[0] if argv else ""
    if verb == "new":
        return new(" ".join(argv[1:]))
    if verb == "start" and len(argv) > 1:
        name = ""
        if "--name" in argv:
            i = argv.index("--name")
            name = " ".join(argv[i + 1:i + 2])
            argv = argv[:i] + argv[i + 2:]
        return start(argv[1], name)
    if verb == "brief":
        return brief()
    if verb == "rule":
        print(RULE_SHORT if "--short" in argv else rule_section())
        return 0
    if verb == "saved" and len(argv) > 1:
        lacking = saved_faults(plain_path(argv[1]))
        for p in lacking:
            print("no new-window rule line in its Next session: %s" % os.path.basename(p))
        print("saved prompts: %s" % ("every one ends with the new-window rule" if not lacking else
                                     "%d lack the rule's line (`handon.py rule --short` prints it)" % len(lacking)))
        return 1 if lacking else 0
    if verb == "_exit" and len(argv) > 1:
        return exit_later(int(argv[1]))
    if verb == "status" and len(argv) > 1:
        rec = read_records(argv[1])
        print("read per reply: %d tokens; summarised: %s; mark: %d" % (context_tokens(rec), summarised(rec), nudge_mark()))
        return 0
    if verb == "check-close" and len(argv) > 1:
        why = close_reasons(read_records(argv[1]))
        print("safe to close" if not why else "stays open: " + "; ".join(why))
        return 0 if not why else 1
    print(__doc__.strip().split("\n\n")[0])
    print("usage: handon.py new <slug> | start <file> [--name N] | rule [--short] | saved <file or folder> | "
          "status <transcript> | check-close <transcript>")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
