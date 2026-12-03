#!/usr/bin/env python3
"""fullauto.py - /fullauto: named games worked one after the other, unattended, each in its own window
(0.129.0, 2026-12-03).

Asked for by Tefa, 2026-11-19: "we need a slash command for this /fullauto followed by the name or names of the games
i need you to work on by yourself, opening and closing sessions as you see fit." The job, in Tefa's words the same
morning: run each game myself, tidy up the code, do what can be done in the pretend headset, use the tools each and
every time so they get better, use the MCP bridge to see the game from within, go through the mod ideas list, tidy the
board; one game after the other. Plan `plans/2026-12-01-fullauto-plan.md` on the board, Tefa's yes 2026-12-03.

The run is a queue file (`<state>/fullauto-queue.json`). Each game is worked by one window as /lm does it; when the game
is saved, that window writes the next game's hand-on prompt (`prompt`) and opens it with handon.py (the /lanes:next
hand-on), and closes itself once its save is on GitHub. A cut-off run is offered again at the next session start.

    python fullauto.py start <game>[,<game> ...] [--replace]   match the names to projects and write the queue
    python fullauto.py next                                     the next waiting game (marked running), or "all done"
    python fullauto.py done <project> "<what moved>" [--waits "<what waits for the person>"]
    python fullauto.py stop <project> "<why>"                   this game is left; the run goes on with the next one
    python fullauto.py prompt <project>                         write that game's hand-on prompt, print its path
    python fullauto.py status                                   the queue as it stands
    python fullauto.py summary                                  one line per game; ends the run
    python fullauto.py brief                                    session start: a run that stopped half way, once
    python fullauto.py cancel                                   end the run now (the games not started stay as they are)

WHEN A GAME IS LEFT (`stop`, then the next game): it needs the person in the headset or at the PC; the game's next job
is a Fable job; a full scan is running; another window holds the game (its live claim, or the project guard); the
usage limit is close; or the same fault came back three times. Never a reason to stop: a test that failed (that is a
finding: write it down and go on).
On or off: `fullauto`.
"""
import json
import os
import re
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes_common  # noqa: E402
import hidden  # noqa: E402  the one way Lanes starts a program (0.125.1)

FEATURE = "fullauto"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
QUEUE = os.path.join(STATE_DIR, "fullauto-queue.json")
STALE_RUNNING_H = 8        # a game "running" this long with no word from its window: the run was cut off
MIN_PROMPT_CHARS = 400     # handon.py's own floor for a hand-on prompt


def conf_value(key, default=""):
    path = os.environ.get("LANES_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "lanes.conf")
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^\s*%s\s*=\s*(.*?)\s*$" % re.escape(key), line.rstrip("\r\n"))
                if m:
                    return re.sub(r"\s#.*$", "", m.group(1)).strip().strip('"')
    except OSError:
        pass
    return default


def board():
    b = os.environ.get("LANES_BOARD") or conf_value("board")
    return os.path.expanduser(b) if b else ""


def is_on():
    return hidden.run([sys.executable, os.path.join(HERE, "features.py"), "is-on", FEATURE],
                      capture_output=True).returncode == 0


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def load():
    try:
        with open(QUEUE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(q):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(QUEUE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(q, f, indent=1)
    os.replace(QUEUE + ".tmp", QUEUE)


def active(q):
    return bool(q) and not q.get("finished")


# ----- names to projects -----
def projects():
    sdir = os.path.join(board(), "status")
    return sorted(n[:-3] for n in (os.listdir(sdir) if os.path.isdir(sdir) else [])
                  if n.endswith(".md") and not n.startswith("_"))


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def resolve(name, names):
    """exact, then every project whose name holds all the words; one hit or a list of the candidates"""
    if name in names:
        return name, []
    words = [norm(w) for w in re.split(r"[\s_-]+", name) if norm(w)]
    hits = [p for p in names if words and all(w in norm(p) for w in words)]
    if len(hits) > 1:      # "darkness" -> the-darkness-vr over a longer cousin: prefer the shortest that starts the same
        exact = [p for p in hits if norm(p).replace("vr", "") == "".join(words) or norm(p) == "".join(words)]
        if len(exact) == 1:
            return exact[0], []
    return (hits[0], []) if len(hits) == 1 else (None, hits)


def split_games(args):
    text = " ".join(a for a in args if not a.startswith("--"))
    return [g.strip() for g in text.split(",") if g.strip()] if "," in text else [a for a in args if not a.startswith("--")]


# ----- the commands -----
def cmd_start(args):
    q = load()
    if active(q) and "--replace" not in args:
        print("fullauto: a run is already going (%s). `fullauto.py status` shows it; `--replace` starts a new one, "
              "`cancel` ends it." % ", ".join(g["project"] for g in q["games"]))
        return 2
    names = projects()
    if not names:
        print("fullauto: no board with status/ files (lanes.conf `board =`)")
        return 2
    games, bad = [], []
    for g in split_games(args):
        hit, cands = resolve(g, names)
        if hit:
            if hit not in [x["project"] for x in games]:
                games.append({"project": hit, "asked": g, "state": "waiting", "why": "", "moved": "", "waits": "",
                              "started": "", "ended": ""})
        else:
            bad.append("%s (%s)" % (g, ", ".join(cands[:6]) + (" ..." if len(cands) > 6 else "") if cands
                                    else "no project by that name"))
    if bad:
        print("fullauto: could not tell which game: " + "; ".join(bad) + ". Use the project's name, or separate "
              "several-word names with commas.")
        return 2
    if not games:
        print("fullauto: name at least one game")
        return 2
    save({"started": now(), "finished": "", "games": games})
    print("fullauto: %d game(s), in this order: %s" % (len(games), ", ".join(g["project"] for g in games)))
    return 0


def find(q, project):
    for g in q["games"]:
        if g["project"] == project:
            return g
    return None


def cmd_next():
    q = load()
    if not active(q):
        print("fullauto: no run is going")
        return 2
    for g in q["games"]:
        if g["state"] == "running":
            print("RUNNING %s (since %s)" % (g["project"], g["started"]))
            return 0
    for g in q["games"]:
        if g["state"] == "waiting":
            g["state"], g["started"] = "running", now()
            save(q)
            print("NEXT %s" % g["project"])
            return 0
    print("ALL DONE: `fullauto.py summary` for the last word")
    return 1


def cmd_end(project, state, text, waits=""):
    q = load()
    g = find(q, project) if active(q) else None
    if not g:
        print("fullauto: %s is not in the run" % project)
        return 2
    g["state"], g["ended"] = state, now()
    if state == "done":
        g["moved"], g["waits"] = text, waits
    else:
        g["why"] = text
    save(q)
    left = [x["project"] for x in q["games"] if x["state"] == "waiting"]
    print("fullauto: %s %s. %s" % (project, state, ("next: %s" % left[0]) if left else "that was the last game: "
                                   "`fullauto.py summary`"))
    return 0


def next_file(project):
    p = os.path.join(board(), "next", project + ".md")
    try:
        with open(p, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return ""
    m = re.search(r"## Next session\s*\n(.*?)(?=\n## |\Z)", text, re.S)
    return (m.group(1) if m else text).strip()


def cmd_prompt(project):
    q = load()
    if not active(q) or not find(q, project):
        print("fullauto: %s is not in the run" % project)
        return 2
    order = [g["project"] for g in q["games"]]
    before = [g for g in q["games"] if g["state"] in ("done", "stopped")]
    saved = next_file(project)
    lines = [
        "# Hand-on: /fullauto, game %d of %d: %s" % (order.index(project) + 1, len(order), project), "",
        "## The job, in the person's words",
        "A /fullauto run (started %s). The person, 2026-11-19: \"we need a slash command for this /fullauto followed by "
        "the name or names of the games i need you to work on by yourself, opening and closing sessions as you see "
        "fit.\" The job for each game: run the game yourself, tidy up the code, do what can be done in the pretend "
        "headset, use the tools each and every time so they get better, use the live connector (the MCP bridge) to see "
        "the game from within, go through the mod ideas list, tidy the board." % q["started"], "",
        "## Decided so far",
        "- This window is game %d of %d; the order: %s." % (order.index(project) + 1, len(order), ", ".join(order)),
        "- Work the game as /lm does (Claude drives: launch, drive, rebuild, close), on the commands/fullauto.md list.",
        "- A reason to leave the game (headset in person, Fable-only job, a full scan running, another window holds it, "
        "the usage limit close, the same fault three times): `fullauto.py stop %s \"<why>\"`, save, hand on." % project,
    ]
    for g in before:
        lines.append("- Earlier in this run: %s %s (%s)." % (g["project"], g["state"], g["moved"] or g["why"]))
    lines += ["", "## Read first",
              "- `commands/fullauto.md` (this run's steps) and `commands/lm.md` (how a game is driven).",
              "- The board: `status/%s.md`, its OPEN block; the game's ideas list (`ideas.py list`); its KNOWN.md "
              "and the control-profile route." % project]
    if saved:
        lines += ["- The game's saved next-session prompt (`next/%s.md`), as it stood:" % project, "",
                  "\n".join("> " + l for l in saved.splitlines()), ""]
    else:
        lines += ["- The game has no saved next-session prompt: start from its OPEN block."]
    lines += ["", "## Builds and what is installed",
              "As the board's OPEN block and the game's builds list say (`builds.py which %s`); check before launching."
              % project, "",
              "## Do NOT redo",
              "What the board marks done, closed (status/closed/%s.md) or ruled out; the rows another window holds." % project,
              "", "## Gate, model and the first step",
              "GATE: FLAT (the game run by Claude, or the pretend headset). MODEL: the job's own MODEL line; a Fable-only "
              "job on a weaker model is a reason to leave the game. First step: start the skill `lanes:fullauto` with "
              "`--continue` (so every guard knows Claude drives this window); `python \"%s\" next` must say RUNNING "
              "%s; then the claim (`lane-claim.sh check %s`) and the /lm pre-flight." % (
                  os.path.join(HERE, "fullauto.py").replace("\\", "/"), project, project)]
    text = "\n".join(lines) + "\n"
    path = os.path.join(STATE_DIR, "handon", "%s-fullauto-%s.md" % (datetime.now().strftime("%Y%m%d-%H%M%S"),
                                                                     project[:30]))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if len(text) < MIN_PROMPT_CHARS:
        print("fullauto: the prompt came out short (%d characters): fill it in before `handon.py start`" % len(text))
    print(path)
    return 0


def cmd_status():
    q = load()
    if not q:
        print("fullauto: no run has been started on this PC")
        return 1
    print("fullauto run started %s%s" % (q["started"], ", finished %s" % q["finished"] if q.get("finished") else ""))
    for g in q["games"]:
        extra = g["moved"] or g["why"]
        print("  %-8s %-30s %s" % (g["state"], g["project"], extra))
    return 0


def cmd_summary():
    q = load()
    if not q:
        print("fullauto: no run to sum up")
        return 1
    out = ["/fullauto, started %s:" % q["started"]]
    for g in q["games"]:
        if g["state"] == "done":
            out.append("  %s: %s%s" % (g["project"], g["moved"], ("; waits for you: " + g["waits"]) if g["waits"] else ""))
        elif g["state"] == "stopped":
            out.append("  %s: left: %s" % (g["project"], g["why"]))
        else:
            out.append("  %s: not reached (%s)" % (g["project"], g["state"]))
    q["finished"] = q.get("finished") or now()
    q["summary"] = out
    save(q)
    print("\n".join(out))
    return 0


def cmd_brief():
    q = load()
    if not active(q):
        return 0
    if q.get("brief_said") == q["started"]:
        return 0
    running = [g for g in q["games"] if g["state"] == "running"]
    waiting = [g for g in q["games"] if g["state"] == "waiting"]
    cut = False
    for g in running:
        try:
            age = time.time() - time.mktime(time.strptime(g["started"], "%Y-%m-%d %H:%M"))
        except ValueError:
            age = 0
        cut = cut or age > STALE_RUNNING_H * 3600
    if (running and not cut) or not (running or waiting):
        return 0
    q["brief_said"] = q["started"]
    save(q)
    where = running[0]["project"] if running else waiting[0]["project"]
    print("FULLAUTO: a /fullauto run started %s stopped half way, at %s (%d game(s) left). Tell the person in one "
          "line; on their word: /lanes:fullauto --continue (or `fullauto.py cancel`)." % (
              q["started"], where, len(running) + len(waiting)))
    return 0


def cmd_cancel():
    q = load()
    if not active(q):
        print("fullauto: no run is going")
        return 1
    q["finished"] = now()
    for g in q["games"]:
        if g["state"] == "running":
            g["state"], g["why"] = "stopped", "the run was cancelled"
    save(q)
    print("fullauto: the run is ended")
    return 0


def main(argv):
    lanes_common.utf8_console()
    args = argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if args[0] == "brief":
        return cmd_brief() if is_on() else 0
    if not is_on():
        print("fullauto: the /fullauto extra is off on this PC (`features.py on %s` switches it on)" % FEATURE)
        return 3
    cmd, rest = args[0], args[1:]
    if cmd == "start":
        return cmd_start(rest)
    if cmd == "next":
        return cmd_next()
    if cmd == "done" and len(rest) >= 2:
        waits = rest[rest.index("--waits") + 1] if "--waits" in rest else ""
        return cmd_end(rest[0], "done", rest[1], waits)
    if cmd == "stop" and len(rest) >= 2:
        return cmd_end(rest[0], "stopped", rest[1])
    if cmd == "prompt" and rest:
        return cmd_prompt(rest[0])
    if cmd == "status":
        return cmd_status()
    if cmd == "summary":
        return cmd_summary()
    if cmd == "cancel":
        return cmd_cancel()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
