"""git-queue.py -- one git save at a time per GitHub repo on this PC (0.106.0, 2026-11-06; per repo since 0.138.1).

Why: several /pd sessions may now run at once on one PC (hooks/pd-guard.py, `pd_parallel`), each on its own game,
but they share the clones of the shared repos (the board, staging, the front page). Two sessions running `git add` /
`git commit` / `git pull` in one clone at the same moment fight over git's index lock, or one commit sweeps in what
the other had just staged. Tefa, 2026-11-06: everything goes into the game's own folder first "and then gets uploaded
to github one after another". This is the "one after another".

0.138.1 (F-524, fix round 2026-12-24): one queue for the whole PC made windows wait for each other while they saved
different repos (253 saving commands on 2026-12-23, half of them waited 26 s or more). Now the queue is per GitHub
repo, whatever the clone, and is the same one Lanes' own tools take (tools/gitsave.py holds the queue itself). What a
command writes to is read from the command (`cd`, `git -C`, the folder it runs in); a repo that cannot be told (a
variable, a loop) still waits for everybody. Only git's own subcommand counts: `git log --grep=push` and a look at a
folder inside .git no longer wait.

Wired two ways:
  PreToolUse  (Bash, PowerShell; run by tool-guards.py): a command that writes with git (add, commit, push, pull,
              rebase, merge, stash, reset, checkout, switch, cherry-pick, am, rm, mv, restore) waits until no other
              session on this PC holds that repo (up to WAIT_S), then holds it. Reads (status, log, diff, fetch) pass.
  PostToolUse (Bash, PowerShell; hooks.json): the session that held it gives it back, and is told when a long command
              kept others out (LONG_HOLD_S): `gitsave.py save` holds the queue only round the save itself.
A hold older than gitsave.HOLD_MAX_S counts as left over (a window closed mid-command) and is taken over. After WAIT_S
the command goes ahead anyway, with a note: a slow queue must never stop work. Only when the extra `git_queue` is on.
Never fails closed: bad input or any exception -> exit 0, silent.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import gitsave  # noqa: E402

WAIT_S = float(os.environ.get("LANES_GIT_QUEUE_WAIT_S", "75"))   # tool-guards.py has 90 s for every guard together
POLL_S = 0.5
LONG_HOLD_S = 30
WRITES = {"add", "commit", "push", "pull", "rebase", "merge", "stash", "reset", "checkout", "switch", "cherry-pick",
          "am", "rm", "mv", "restore"}
VALUE_OPTIONS = {"-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}   # each eats a word
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n\s*\2(?=\n|$)", re.S)
SHELL_READS = re.compile(r"\b(?:bash|sh|zsh)\b[^\n;|&]*$")       # `bash <<EOF`: that text IS commands
WORD = re.compile(r"""(?:"(?:\\.|[^"\\])*"|'[^']*'|\\.|[^\s"'\\])+""")
VARIABLE = re.compile(r"\$\{?(?:env:)?(\w+)\}?", re.I)


def strip_texts(cmd):
    """the command without the texts it feeds to other programs"""
    def one(m):
        line_start = cmd.rfind("\n", 0, m.start()) + 1
        return m.group(0) if SHELL_READS.search(cmd[line_start:m.start()]) else m.group(3)
    cmd = HEREDOC.sub(one, cmd)
    return re.sub(r"@'\r?\n.*?\r?\n'@|@\"\r?\n.*?\r?\n\"@", "''", cmd, flags=re.S)       # PowerShell's here-strings


def pieces(cmd):
    """the simple commands of a line, split at ; & | newline and brackets, quotes respected"""
    out, cur, quote, i = [], "", "", 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            if c == "\\" and quote == '"' and i + 1 < len(cmd):
                cur += cmd[i:i + 2]
                i += 2
                continue
            quote = "" if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c in ";|&\n(){}" and not (c == "{" and cur.endswith("$")) and not (c == "}" and "${" in cur[-40:]):
            out.append(cur)
            cur, i = "", i + 1
            continue
        cur += c
        i += 1
    return out + [cur]


def plain(word, names):
    """a word without its quotes, known variables filled in; None when a part of it cannot be told"""
    if not word.startswith("'"):
        unknown = []

        def fill(m):
            v = names.get(m.group(1).lower())
            if v is None:
                unknown.append(m.group(1))
            return v or ""
        word = VARIABLE.sub(fill, word)
        if unknown or "`" in word or "$(" in word:
            return None
    word = re.sub(r"[\"']", "", word)
    if word == "~" or word.startswith("~/") or word.startswith("~\\"):
        word = os.path.expanduser("~") + word[1:]
    m = re.match(r"^/([a-zA-Z])(/.*)?$", word)
    return "%s:%s" % (m.group(1), m.group(2) or "/") if m and os.name == "nt" else word


def repos_written(cmd, cwd):
    """the queue names of the GitHub repos this command saves to (gitsave.ANY for one that cannot be told)"""
    names = {"home": os.path.expanduser("~"), "userprofile": os.path.expanduser("~"), "pwd": cwd}
    here, keys = cwd, set()
    for piece in pieces(strip_texts(cmd)):
        words = WORD.findall(piece)
        while words and (words[0] in ("then", "do", "else", "if", "while", "!", "time", "rtk", "exec", "command")
                         or re.match(r"^\$?\w+=", words[0])):
            m = re.match(r"^\$?(\w+)=(.*)$", words.pop(0), re.S)
            if m:
                names[m.group(1).lower()] = plain(m.group(2), names)
        if len(words) > 2 and re.match(r"^\$\w+$", words[0]) and words[1] == "=":      # PowerShell: $r = "..."
            names[words[0][1:].lower()] = plain(words[2], names)
            continue
        if not words:
            continue
        if words[0] == "for" and len(words) > 1:
            names[words[1].lower()] = None                       # a loop's name stands for many
        prog = os.path.basename(re.sub(r"[\"']", "", words[0]).replace("\\", "/")).lower()
        if prog in ("cd", "pushd", "set-location", "sl"):
            to = [w for w in words[1:] if not w.startswith("-") or w == "-"]
            to = plain(to[0], names) if to else os.path.expanduser("~")
            here = None if to in (None, "-") or (here is None and not os.path.isabs(to)) else os.path.join(here or "", to)
            continue
        if prog not in ("git", "git.exe"):
            continue
        at, i = here, 1
        while i < len(words) and words[i].startswith("-"):
            if words[i] == "-C" and i + 1 < len(words):
                to = plain(words[i + 1], names)
                at = None if to is None or (at is None and not os.path.isabs(to)) else os.path.join(at or "", to)
                i += 2
            else:
                i += 2 if words[i] in VALUE_OPTIONS else 1
        sub = words[i] if i < len(words) else ""
        if sub not in WRITES or (sub == "stash" and words[i + 1:i + 2] in (["list"], ["show"])):
            continue
        keys.add(gitsave.key_of(at) if at else gitsave.ANY)
    return keys


def note(event, text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", "replace"))
    except Exception:
        return 0
    if not gitsave.queue_on():
        return 0
    event = data.get("hook_event_name", "")
    sid = data.get("session_id", "") or "unknown"
    if event == "PostToolUse":
        held = gitsave.held_since(sid)
        gitsave.give_back(session=sid)
        if held and time.time() - held >= LONG_HOLD_S:
            note("PostToolUse", "GIT QUEUE: that command held the queue for %.0f s, so other windows could not save. "
                                "Keep git saves apart from long work, or save with: python \"%s\" save <repo> -m "
                                "\"<message>\" -- <paths> (it holds the queue only round the save)."
                 % (time.time() - held, os.path.join(os.path.dirname(HERE), "tools", "gitsave.py").replace("\\", "/")))
        return 0
    if event != "PreToolUse":
        return 0
    keys = repos_written(str((data.get("tool_input") or {}).get("command") or ""), data.get("cwd") or os.getcwd())
    if not keys:
        return 0
    cmd = str(data["tool_input"]["command"])
    start = time.time()
    while not gitsave.try_take(sorted(keys), session=sid, command=cmd):
        if time.time() - start > WAIT_S:
            note("PreToolUse", "GIT QUEUE: another session on this PC held the git queue for over %d s; this command went "
                               "ahead anyway. If git says a lock file exists, wait a moment and run it again." % WAIT_S)
            return 0
        time.sleep(POLL_S)
    waited = time.time() - start
    if waited >= 2:
        note("PreToolUse", "GIT QUEUE: waited %.0f s for another session's save to the same repo to finish." % waited)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        sys.exit(0)
