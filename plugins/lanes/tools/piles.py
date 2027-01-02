#!/usr/bin/env python3
"""piles.py - one count of every to-do list Lanes keeps, each with a limit and the one command that empties it
(0.135.0, 2026-12-10).

Asked for by Tefa, 2026-12-10: "please take a look at how we do anything, is there a similar situation maybe with
something else, that we have acknowledged something, but nothing gets actually done about it and stuff is just piling
up?" Found that day: 141 faults nobody fixed, three Keeper jobs from November that woke a Keeper window every hour,
2,461 run logs Gold Digger never read, inbox notes undrained since November, reminders nobody looked at.

    python piles.py            one line per pile over its limit (nothing when all is in hand); the session start
    python piles.py --all      every pile with its count, over its limit or not
    python piles.py --records  the repos whose inbox is kept for ever, one a line (gs-scan.sh reads it)
    python piles.py --slow     also Gold Digger's unread items (reads every shelf: the Keeper's round, not a start)

The piles and their limits (LIMITS below): the Lanes fault queue (any: the /lanes:fixround reminder), fixes written
and not yet seen working (checked by `faults.py check`), the Keeper's queue (any older than a day: it wakes a window
every hour), the headset list (the live list's length), inbox notes older than INBOX_DAYS in a repo (the next session
on that repo drains them), reminders for a PC older than OWED_DAYS (ask the person: still wanted?), and with --slow
Gold Digger's unread items per game. Repos whose inbox is a permanent record (`inbox_records =` in lanes.conf,
default mod-ideas, abtxxl3k) are left out. Reads only. On or off: `faults` (features.py).
"""
import glob
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanes_common  # noqa: E402
import doorman as D  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
INBOX_DAYS = 7
OWED_DAYS = 14
QUEUE_DAYS = 1
LIMITS = {"written": 40, "headset": 60, "gd_game": 200}
DAY = 86400


def conf():
    return D.conf()


def board():
    b = conf().get("board", "")
    return D.expand(b) if b else ""


def clone_root():
    r = conf().get("root", "") or os.path.join(os.path.expanduser("~"), "github-backups")
    return D.expand(r)


def records():
    raw = conf().get("inbox_records", "mod-ideas, abtxxl3k").split("#")[0]
    return {x.strip() for x in raw.split(",") if x.strip()}


def old_files(paths, days, now=None):
    now = now or time.time()
    out = []
    for p in paths:
        try:
            if now - os.path.getmtime(p) >= days * DAY:
                out.append(p)
        except OSError:
            pass
    return out


def file_age_days(p, now=None):
    """by the date in the file's name when it has one (git checkouts reset the time), else by its time"""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", os.path.basename(p))
    now = now or time.time()
    if m:
        try:
            return (now - time.mktime(time.strptime(m.group(0), "%Y-%m-%d"))) / DAY
        except ValueError:
            pass
    try:
        return (now - os.path.getmtime(p)) / DAY
    except OSError:
        return 0


def inboxes(root, now=None):
    """{repo: number of inbox notes older than INBOX_DAYS}"""
    out = {}
    skip = records()
    for d in sorted(glob.glob(os.path.join(root, "*", "inbox"))):
        repo = os.path.basename(os.path.dirname(d))
        if repo in skip:
            continue
        n = sum(1 for p in glob.glob(os.path.join(d, "*.md"))
                if os.path.basename(p).lower() != "readme.md" and file_age_days(p, now) >= INBOX_DAYS)
        if n:
            out[repo] = n
    return out


def owed_old(b, now=None):
    out = []
    for p in glob.glob(os.path.join(b, "owed", "*", "*.md")):
        if file_age_days(p, now) >= OWED_DAYS:
            out.append("%s: %s" % (os.path.basename(os.path.dirname(p)), os.path.basename(p)[:60]))
    return out


def keeper_queue(b, now=None):
    return [p for p in glob.glob(os.path.join(b, "keeper", "queue", "*.md")) if file_age_days(p, now) >= QUEUE_DAYS]


def headset(b):
    try:
        with open(os.path.join(b, "test-queue", "headset-list.txt"), encoding="utf-8") as f:
            return sum(1 for l in f if l.startswith("[ ]"))
    except OSError:
        return None


def faults(b):
    try:
        import faults as F
        return F.counts(b)
    except Exception:  # noqa: BLE001
        return None


def gold_digger():
    """{game: unread} from gd.py list (slow: it reads every shelf)"""
    try:
        import hidden                  # the one way Lanes starts a program: never a black window
        r = hidden.run([sys.executable, os.path.join(HERE, "gd.py"), "list"], capture_output=True, text=True,
                       timeout=300, encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for l in (r.stdout or "").splitlines():
        m = re.match(r"^(\S+): \d+ item\(s\), (\d+) not read", l)
        if m and int(m.group(2)):
            out[m.group(1)] = int(m.group(2))
    return out


def report(b, root, slow=False, everything=False, now=None):
    """[(over_limit, line)]"""
    rows = []
    f = faults(b)
    if f is not None:
        rows.append((f["queue"] > 0, "Lanes faults waiting for a fix round: %d  -> the person types /lanes:fixround "
                                     "(never started by itself)" % f["queue"]))
        # 0.145.1 (F-767): what the pile waits for, not one number
        parts = ["%d %s" % (f.get("written_for", {}).get(k, 0), words) for k, words in (
            ("person", "wait for your eyes"), ("run", "for a game run"), ("workshop", "for a stranger's PC"),
            ("days", "close by themselves after two quiet weeks")) if f.get("written_for", {}).get(k)]
        rows.append((f["written"] > LIMITS["written"], "fixes written, not yet seen working: %d%s  -> `faults.py check --close` "
                     "(the Keeper's round)" % (f["written"], " (%s)" % ", ".join(parts) if parts else "")))
    q = keeper_queue(b, now)
    rows.append((bool(q), "Keeper jobs older than a day: %d  -> a job that needs code becomes a Lanes fault: "
                          "`keeper.py tofault <file>`" % len(q)))
    h = headset(b)
    if h is not None:
        rows.append((h > LIMITS["headset"], "headset tests waiting: %d  -> `featureid.py tidy`, the person's ticks, "
                                            "`hold` what waits" % h))
    ib = inboxes(root, now)
    rows.append((bool(ib), "inbox notes older than %d days: %s  -> the next session on that repo drains them"
                 % (INBOX_DAYS, ", ".join("%s %d" % kv for kv in ib.items()) or "none")))
    ow = owed_old(b, now)
    rows.append((bool(ow), "reminders older than %d days: %d  -> ask the person once: still wanted? (`owed.sh done`)"
                 % (OWED_DAYS, len(ow))))
    if slow:
        gd = gold_digger()
        big = {k: v for k, v in gd.items() if v > LIMITS["gd_game"]}
        rows.append((bool(big), "run logs Gold Digger has not read: %d in all; over %d: %s  -> `/lanes:gd <game>`"
                     % (sum(gd.values()), LIMITS["gd_game"], ", ".join("%s %d" % kv for kv in big.items()) or "none")))
    return rows if everything else [r for r in rows if r[0]]


def main(argv):
    lanes_common.utf8_console()
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    if "--records" in argv:
        print("\n".join(sorted(records())))
        return 0
    try:
        import features
        if not features.is_on("faults"):
            return 0
    except Exception:  # noqa: BLE001
        pass
    b = board()
    if not b or not os.path.isdir(b):
        return 0
    rows = report(b, clone_root(), slow="--slow" in argv, everything="--all" in argv)
    if not rows:
        if "--all" in argv:
            print("PILES: nothing waits")
        return 0
    print("PILES (lanes: every to-do list with a limit; over the limit = do the step named):")
    for over, line in rows:
        print("  %s %s" % ("⚠️" if over else "  ", line))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
