"""steam_check.py - is Steam holding a game back with a question nobody can see? (0.126.0, issue #16)

    python steam_check.py [--minutes N]      prints the reason and exits 1 when Steam is waiting, else exits 0

When the same Steam account is playing on another computer, Steam does not start the game: it waits in its own window
on "You are logged in on another computer already playing <game>. Launching here will disconnect the other session"
[Continue] [Cancel]. The game closes again in a second, and a launch only looks failed. Steam's own log says it:
`LaunchApp waiting for user response to KickingOtherSession "<game>"`.

This reads the end of Steam's logs/console_log.txt for that line from the last few minutes and says it in plain words.
It NEVER answers Steam's question: Continue would stop someone's game on the other computer. Menu-o-matiC runs it when
no game window came, and /lm before a Steam launch.
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RECENT_MIN = 10          # a waiting line older than this is an old launch, not this one
TAIL_BYTES = 256 * 1024  # Steam's console log grows all day; only its end matters
WAITING = re.compile(r'^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\].*waiting for user response to KickingOtherSession "([^"]*)"')
ANSWERED = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\].*(?:KickingOtherSession.*(?:accepted|cancel|declin)|"
                      r"LaunchApp.*(?:Cancel|aborted))", re.I)


def console_logs():
    try:
        import games
        roots = games.steam_roots()
    except Exception:  # noqa: BLE001 - no games module or no Steam: the usual places
        roots = [r"C:\Program Files (x86)\Steam", r"C:\Steam"]
    return [p for p in (os.path.join(r, "logs", "console_log.txt") for r in roots) if os.path.isfile(p)]


def waiting(minutes=RECENT_MIN, now=None, paths=None):
    """The game Steam is waiting on (KickingOtherSession) in the last `minutes`, or None."""
    now = time.time() if now is None else now
    found = None
    for path in (paths if paths is not None else console_logs()):
        try:
            with open(path, "rb") as f:
                f.seek(max(0, os.path.getsize(path) - TAIL_BYTES))
                lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        for line in lines:
            m = WAITING.match(line)
            if m:
                when = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                found = m.group(2) if now - when <= minutes * 60 else None
            elif found and ANSWERED.match(line):
                found = None
    return found


def say(game):
    return (f"Steam will not start this game: your Steam account is playing {game} on another computer, and Steam is "
            f"waiting in its own window for an answer. Close {game} there, or answer Steam's question yourself "
            f"(Continue stops the game on the other computer). Lanes never answers it.")


def main(argv):
    minutes = RECENT_MIN
    if "--minutes" in argv:
        minutes = float(argv[argv.index("--minutes") + 1])
    game = waiting(minutes)
    if game is None:
        print("Steam is not waiting on another computer's session")
        return 0
    print(say(game))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
