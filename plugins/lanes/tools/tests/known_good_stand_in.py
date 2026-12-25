"""known_good_stand_in.py - a made-up list of tried downloads for the tests (0.140.0), so a test's own release files can
pass or fail the two download checks without the real list, the network or this PC's scanner.

    python known_good_stand_in.py <folder> <kind> <source> <version> [<file>=<path or sha256>] ...    adds one entry
The folder then holds list.json and fake.json: point LANES_KNOWN_GOOD and LANES_SAFE_FAKE at them (use() does both)."""
import hashlib
import json
import os
import sys


def add(folder, kind, source, version, files=None, scan="clean"):
    path = os.path.join(folder, "list.json")
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except OSError:
        d = {"next_id": 1, "entries": []}
    d["entries"] = [e for e in d["entries"] if (e["kind"], e["source"]) != (kind, source)]
    e = {"id": "DL-%03d" % d["next_id"], "kind": kind, "source": source, "version": version, "listed": "2026-12-25",
         "tried": "a test"}
    if files:
        e["files"] = {n: sha(v) for n, v in files.items()}
    d["entries"].append(e)
    d["next_id"] += 1
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f)
    with open(os.path.join(folder, "fake.json"), "w", encoding="utf-8") as f:
        json.dump({"scan": scan}, f)


def sha(v):
    if not os.path.isfile(v):
        return v
    with open(v, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def use(folder):
    os.environ["LANES_KNOWN_GOOD"] = os.path.join(folder, "list.json")
    os.environ["LANES_SAFE_FAKE"] = os.path.join(folder, "fake.json")


if __name__ == "__main__":
    a = sys.argv[1:]
    add(a[0], a[1], a[2], a[3], dict(x.split("=", 1) for x in a[4:]))
