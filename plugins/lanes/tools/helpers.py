"""helpers.py - how many background helpers (subagents) Lanes may run at the same time on this PC (0.126.0, issue #18).

    python helpers.py            prints the number in force, e.g. "3"
    python helpers.py set <N>    writes `max_helpers = N` into lanes.conf (1-8)

Usage limits differ a lot between accounts and plans, and background helpers use the limit up quickly. When usage runs
out mid-run the work stops where it is: notes written but not saved, parts of a /fullscan never reached, locks still
held. So the person chooses the number once (/lanes:setup asks), and every command that may start helpers (/gr, /sr,
/pd, /lm's reader, /fullscan) reads it: with that many running, the next helper waits until one reports back.
"""
import os
import sys

DEFAULT = 3
MOST = 8
CONF = os.environ.get("LANES_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "lanes.conf")


def get():
    try:
        with open(CONF, encoding="utf-8") as f:
            for line in f:
                k, _, v = line.split("#", 1)[0].partition("=")
                if k.strip() == "max_helpers" and v.strip().isdigit():
                    return max(1, min(MOST, int(v.strip())))
    except OSError:
        pass
    return DEFAULT


def set_value(n):
    lines = []
    try:
        with open(CONF, encoding="utf-8") as f:
            lines = [l for l in f.read().splitlines() if l.split("=", 1)[0].strip() != "max_helpers"]
    except OSError:
        os.makedirs(os.path.dirname(CONF), exist_ok=True)
    lines.append(f"max_helpers = {n}   # background helpers at once (helpers.py)")
    with open(CONF, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def main(argv):
    if argv[:1] == ["set"] and len(argv) > 1 and argv[1].isdigit() and 1 <= int(argv[1]) <= MOST:
        set_value(int(argv[1]))
        print(f"max_helpers = {argv[1]}: at most {argv[1]} background helper(s) at once")
        return 0
    if argv:
        print(__doc__)
        return 2
    print(get())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
