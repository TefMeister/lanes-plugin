#!/usr/bin/env python3
"""git_address.py - GitHub's private e-mail address on the person's saved work, and the way back (F-624).

    python git_address.py set        this PC's git signs with GitHub's private address (<number>+<login>@users.noreply...)
                                     from now on; the address that was there is kept on this PC first
    python git_address.py restore    the address that was there comes back (uninstall.py runs this)
    python git_address.py status     which of the two it is, without ever printing the person's own address

An address somebody set by hand after us is theirs: `restore` leaves it alone. The old address is kept in Lanes' own
state folder on this PC and goes nowhere else.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")
KEPT = os.path.join(STATE_DIR, "git-address-before.json")
PRIVATE = "@users.noreply.github.com"


def git(*args):
    r = hidden.run(["git", "config", "--global"] + list(args), capture_output=True, text=True, encoding="utf-8", timeout=20)
    return r.returncode, r.stdout.strip()


def kept():
    try:
        with open(KEPT, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def private_address():
    if os.environ.get("LANES_FAKE_GH_ADDRESS"):
        return os.environ["LANES_FAKE_GH_ADDRESS"]
    r = hidden.run(["gh", "api", "user", "--jq", '"\\(.id)+\\(.login)%s"' % PRIVATE], capture_output=True, text=True, timeout=60)
    return r.stdout.strip().strip('"')


def set_private():
    new = private_address()
    if not new.endswith(PRIVATE):
        print("GitHub did not give its private address (is it signed in on this PC?); nothing changed.")
        return 1
    _, old = git("--get", "user.email")
    if old != new:
        if not kept():                      # the first time only: a second run must not write our own over the person's
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(KEPT, "w", encoding="utf-8") as f:
                json.dump({"before": old, "set": new}, f)
        rc, _ = git("user.email", new)
        if rc:
            print("git did not take the address; nothing changed.")
            return 1
    print("Your saved work is signed with GitHub's private address from now on. What was there before is kept on this PC "
          "and comes back when Lanes is uninstalled.")
    return 0


def restore():
    k = kept()
    if not k:
        print("git's address was never changed by Lanes; nothing to put back.")
        return 0
    _, now = git("--get", "user.email")
    if now == k.get("set"):
        rc, _ = git("user.email", k["before"]) if k.get("before") else git("--unset", "user.email")
        if rc:
            print("git did not take the old address back.")
            return 1
        print("git's address is what it was before Lanes.")
    else:
        print("git's address was changed again after Lanes set it, so it was left as it is.")
    os.remove(KEPT)
    return 0


def main(a):
    if a == ["set"]:
        return set_private()
    if a == ["restore"]:
        return restore()
    if a == ["status"]:
        k = kept()
        _, now = git("--get", "user.email")
        print("GitHub's private address" if now.endswith(PRIVATE) else "an address of your own" if now else "none set")
        print("the one before Lanes is kept" if k else "Lanes has not changed it")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
