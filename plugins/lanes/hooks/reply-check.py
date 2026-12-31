"""Stop hook: the reply check (0.105.0, 2026-11-06; audit proposals P1 and, with talk-rule, P11).

The 2026-11-06 audit counted promises that lived only in words and had faded: the green tick ("You can quit the
game now", 0 times in 25 home game sessions), and the 🐚 line under the close-out box (missing in about one write-up
in six). Words are remembered or not; this hook reads the reply that just ended and, when one of these is missing,
hands it back with one line saying what to add, so it is added in the same turn:

  1. a close-out box (🔦) with no 🐚 line under it (what is still running, safe to close?);
  2. "you're right" / "you are right" / "you're correct" / "good catch" outside quotes (the talk rule);
  3. the person is running the game for the session (an earlier reply said "keep it running"), and this reply means
     they may quit, close or restart it, with no ✅ line;
  4. the person is holding something for a test (an earlier reply asked them to hold the controllers, a pose ...),
     and this reply neither frees them with ✅ nor says the hold goes on;
  5. this session made a start file or shortcut for a game, never measured the window it opens, and this reply asks the
     person to try it (F-734: one opened its game full screen, 3440 wide). Said once per file.

Never loops: when Claude Code says the stop hook is already active, nothing is handed back (the state is still
updated). Off: the reply_check extra. Any error -> silent, exit 0. State: <state>/reply-state/<session id>.json.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")

QUOTED = re.compile(r"`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”")
RIGHT = re.compile(r"\byou(?:'|’| a)re (?:right|correct)\b|\bgood catch\b", re.I)
# 0.126.0 (issue #22): only the GAME counts here; "leave it running", "close that window" or "let it finish" about a
# Keeper window or a background job no longer ask for a tick
KEEP_RUNNING = re.compile(r"\b(?:keep|leave) the game (?:running|open)\b", re.I)
MAY_CLOSE = re.compile(r"\b(?:quit|close|restart|relaunch) the game\b|\bthe game needs? a restart\b"
                       r"|\byou can (?:quit|close) the game\b", re.I)
# 0.129.2: in /ms Claude closes the game itself for a build swap; a reply saying so needs no "you can quit" tick
CLOSED_BY_ME = re.compile(r"\bI(?:'ve| have)? (?:just )?closed (?:the game|it)\b", re.I)
# the shell line says something still runs, or closing is not safe: no tick line then, it would read as "safe to close"
SHELL_BUSY = re.compile("\U0001F41A[^\n]*(?:still running|still runs|not safe|keep (?:it|this window|the window) open"
                        "|do not close|don't close|leave (?:it|this window) open)", re.I)
HOLD = re.compile(r"\bhold (?:the|your|both) (?:controllers?|gun|trigger|button|grip|head|headset|pose|hands?|arms?)\b"
                  r"|\bkeep holding\b|\bhold (?:it|them|still) (?:there|steady|for)\b|\bcontrollers? up\b", re.I)
# 0.135.1 (F-001): "the public release still holds the lock" read as the person still holding the controllers;
# only "hold" itself (not "holds") with a person's thing after it counts
HOLD_GOES_ON = re.compile(r"\bkeep holding\b|\bstill (?:need you to )?hold\b(?! (?:on to )?(?:the|a|its) (?:release|lock|claim|round))",
                          re.I)
TICK = "✅"


def reply_text(data):
    direct = data.get("last_assistant_message")
    if isinstance(direct, str) and direct.strip():
        return direct
    path = data.get("transcript_path") or ""
    if not path or not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()[-400:]
    parts = []
    for line in reversed(lines):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        kind, msg = rec.get("type"), rec.get("message") or {}
        content = msg.get("content")
        if kind == "assistant" and isinstance(content, list):
            texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
            if texts:
                parts.append("\n".join(texts))
        elif kind == "user":
            if isinstance(content, str):
                break
            if isinstance(content, list) and not all(isinstance(b, dict) and b.get("type") == "tool_result"
                                                     for b in content):
                break
    return "\n".join(reversed(parts))


# 0.119.0 (Tefa 2026-11-16): the hold line is "useful when we in a ms session, but confusing when you drive the game and
# tests". A session started with /lm (or /fullauto) is Claude driving: no hold line asked for there.
CLAUDE_DRIVES = re.compile(r"<command-name>/(?:lanes:)?(?:lm|fullauto)</command-name>")
FREE_LINE = "\u2705 **No test running right now, you don't need to do anything with the controllers.**"


def claude_drives(data):
    path = data.get("transcript_path") or ""
    if not path or not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"user"' in line and CLAUDE_DRIVES.search(line):
                    return True
    except OSError:
        pass
    return False


def talk_rule_on():
    """F-429 (0.136.3): the "you're right" check belongs to the talk rule (features.py talk_rule); a PC that switched
    that rule off is no longer handed it back"""
    try:
        import features
        return features.is_on("talk_rule")
    except Exception:  # noqa: BLE001  a broken settings file must not stop the other checks
        return True


# F-734 (2026-12-28): the window-first rule stood only in the commands that drive a game
START_FILE = re.compile(r"[^\\/\"'\n]*\.(?:bat|cmd|lnk)\b", re.I)
STARTS_PROGRAM = re.compile(r"steam://(?:run|rungameid)/|\.exe\b", re.I)
NOT_A_GAME = re.compile(r"\b(?:python\w*|pwsh|powershell|cmd|git|bash|node|cmake|ninja|msbuild|cl|link|blender|wt)\.exe\b", re.I)
# F-792 (0.145.2): the compiler's own setup file and a scratch script that calls it were taken for a game's start files
BUILDS_CODE = re.compile(r"vcvars|vsdevcmd|\b(?:msbuild|cmake|ninja)\b|(?:^|[\s\"&|])(?:cl|link)(?:\.exe)?\"?\s+[/@-]", re.I | re.M)
STARTS_PLAY = re.compile(r"steam://(?:run|rungameid)/|^\s*@?start\s", re.I | re.M)
SCRATCH = re.compile(r"scratchpad|[\\/]te?mp[\\/]|%te?mp%|\$\{?(?:env:)?te?mp\b", re.I)
WRITTEN_TO = re.compile(r"(?:>|Out-File|Set-Content|Add-Content)[^\n|;]*?([^\s\"'|;>]*\.(?:bat|cmd))\b", re.I)
MAKES_LINK = re.compile(r"CreateShortcut\s*\(|(?:>|Out-File|Set-Content|Add-Content)[^\n|;]*\.(?:bat|cmd)\b", re.I)
ASKS_TO_TRY = re.compile(r"\b(?:start|launch|open|run|play|try|double-click|click)\b[^.\n]{0,80}\b(?:game|shortcut|start file|headset|in vr)\b", re.I)
SAYS_WINDOW = re.compile(r"\bnot (?:been )?measured\b|\bmay open full.?screen\b|\b\d{3,4}\s?[x×]\s?\d{3,4}\b", re.I)


def unmeasured_start_files(path):
    """the start files for a game this session made after its last window measurement, by name"""
    made = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"tool_use"' not in line or not re.search(r"windowcheck|\.(?:bat|cmd|lnk)\b", line, re.I):
                continue
            try:
                content = (json.loads(line).get("message") or {}).get("content") or []
            except (ValueError, AttributeError):
                continue
            for c in content:
                if not isinstance(c, dict) or c.get("type") != "tool_use":
                    continue
                inp = c.get("input") or {}
                command = str(inp.get("command", ""))
                if "windowcheck" in command:
                    made = []
                    continue
                target = str(inp.get("file_path", ""))
                body = command if command else str(inp.get("content") or inp.get("new_string") or "")
                if not (START_FILE.search(target) if target else MAKES_LINK.search(command)):
                    continue
                if not STARTS_PROGRAM.search(NOT_A_GAME.sub(" ", body)):
                    continue
                if BUILDS_CODE.search(body) and not STARTS_PLAY.search(body):
                    continue
                written = target or " ".join(WRITTEN_TO.findall(command))
                if written and SCRATCH.search(written):
                    continue
                name = START_FILE.search(written or command)
                made.append(name.group(0).strip() if name else "a shortcut")
    return list(dict.fromkeys(made))


def window_finding(text, state, data):
    """5. (finding or None); what was said is remembered in the state, so a file is named once"""
    path = data.get("transcript_path") or ""
    if not os.path.isfile(path) or not ASKS_TO_TRY.search(text) or SAYS_WINDOW.search(text):
        return None
    new = [n for n in unmeasured_start_files(path) if n not in state.get("window_said", [])]
    if not new:
        return None
    state["window_said"] = state.get("window_said", []) + new
    return ("This session made a start file for a game (%s) and this reply asks the person to try it, but the window it "
            "opens was never measured. Start it once and run `menu_o_matic.py windowcheck \"<window title>\"` (1280x720; a "
            "windowed flag on the command line is no proof), or say plainly that it is not measured and may open full "
            "screen." % ", ".join(new[:3]))


def findings(text, state, drives=False):
    out = []
    if "\U0001F526" in text and "\U0001F41A" not in text:
        out.append("The write-up has the close-out box but no \U0001F41A line under it: add one line saying what of "
                   "this session is still running and whether the window is safe to close.")
    if RIGHT.search(QUOTED.sub(" ", text)) and talk_rule_on():   # F-429: the talk rule's own switch
        out.append("The reply says \"you're right\" (or \"good catch\"). Check the fact and say what was found "
                   "(\"I checked: ...\"), or \"agreed\" when it really is: add a one-line correction.")
    ticked = TICK in text
    if SHELL_BUSY.search(text):   # 0.126.0 (issue #22): the tick only when closing is safe
        if FREE_LINE in text:
            out.append("The \u2705 line is there while the \U0001F41A line says something still runs, so it reads as "
                       "safe to close when it is not: take the \u2705 line out.")
        return out
    if state.get("game_in_hand") and not ticked and MAY_CLOSE.search(text) and not CLOSED_BY_ME.search(text):
        out.append("The person is running the game for this session and this reply means they may close or restart "
                   "it: add the line ✅ **You can quit the game now.** (or say plainly it must stay open).")
    if state.get("holding") and not drives and not ticked and not HOLD.search(text) and not HOLD_GOES_ON.search(text):
        out.append("The person was asked to hold something for the test and this reply does not free them: add, on "
                   "its own line, " + FREE_LINE + " (or one line saying the hold goes on).")
    return out


def update(state, text):
    if TICK in text:
        state["game_in_hand"] = False
        state["holding"] = False
    if KEEP_RUNNING.search(text):
        state["game_in_hand"] = True
    state["holding"] = bool(HOLD.search(text) or HOLD_GOES_ON.search(text))   # a tick with no new hold frees them
    return state


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", "replace") or "{}")
    except Exception:  # noqa: BLE001
        return 0
    import features
    if not features.is_on("reply_check"):
        return 0
    text = reply_text(data)
    if not text:
        return 0
    session = re.sub(r"[^A-Za-z0-9_-]", "", str(data.get("session_id") or "")) or "no-session"
    path = os.path.join(STATE_DIR, "reply-state", session + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    found = []
    if not data.get("stop_hook_active"):
        found = findings(text, state, claude_drives(data))
        try:
            found += [x for x in (window_finding(text, state, data),) if x]
        except Exception:  # noqa: BLE001 - this look into the talk never costs the other checks
            pass
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(update(dict(state), text), f)
    except OSError:
        pass
    if found:
        sys.stdout.write(json.dumps({"decision": "block", "reason": "Lanes reply check, before this turn ends:\n- "
                                     + "\n- ".join(found)}))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:  # noqa: BLE001
        code = 0
    sys.exit(code)
