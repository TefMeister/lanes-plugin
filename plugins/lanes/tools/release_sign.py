#!/usr/bin/env python3
"""release_sign.py - every Lanes version is signed, and an update is checked BEFORE it goes in (0.140.0, 2026-12-25).

Asked for by the maintainer, 2026-12-25: "some sort of a double security check on everything we download ... for every
user ... whenever downloading, installing or updating something". Lanes updates itself, so whoever got into its GitHub
page could otherwise send anything to everybody. The key that signs is never on GitHub: with the page alone, nobody can
make a version that passes.

  THE MAKER'S SIDE (release.sh does these)
    python release_sign.py key                    make the everyday key and the spare one, once, and write their public
                                                  halves into tools/release-signers (that file ships)
    python release_sign.py sign <repo folder>     write and sign the list of every file of the committed version
    python release_sign.py verify-ref <repo folder> <ref>      does this commit carry a good signature
  THE USER'S SIDE (auto_update.py does these, from the copy that is ALREADY on the PC, with that copy's signers)
    before()    the new version as it lies on GitHub, fetched but not installed: signed, whole, nothing extra?
    after()     the copy that was installed: still exactly the signed one?

WHAT IS SIGNED: the SHA-256 of every file under plugins/lanes, and of the marketplace.json that says where the plugin
lies. A changed, missing or extra file fails, and so does a link in place of a file. Line ends do not count (git changes
them on Windows). The two files that hold the list and its signature lie in plugins/lanes/.claude-plugin/.

THE KEYS lie in ~/.ssh (`release_key =` in lanes.conf names another place). The spare is for the day the everyday one is
lost or stolen: it is moved off this PC, and because its public half ships in every version, one version signed with it
reaches everybody and can bring new keys. Without any key left, every user has to install Lanes anew by hand.
A first install cannot be checked this way (nothing of ours is there yet to check it): AUDIT.md is for that.
"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = "plugins/lanes"
MARKET = ".claude-plugin/marketplace.json"
MANIFEST = PLUGIN + "/.claude-plugin/release.manifest"
SIG = MANIFEST + ".sig"
SIGNERS = os.path.join(HERE, "release-signers")
WHO = "lanes-release"           # the name in the signers file, and what the signature is for
HEAD_LINE = "lanes-release 1"
GOOD, BAD, UNKNOWN = "good", "bad", "unknown"

# ---- settings (named numbers, one place) ----------------------------------------------------------
TIMEOUT_S = 120
SHOW = 3                        # how many wrong files are named
# what Claude Code and Python themselves put into an installed copy
OWN_MARKS = (".orphaned_at", ".in_use")
OWN_FOLDERS = ("__pycache__",)


def sha(data):
    if b"\0" not in data[:8192]:                # text: line ends do not count
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def lf(data):
    return data.replace(b"\r\n", b"\n")


# ---- reading a version ----------------------------------------------------------------------------
def git(repo, *a, data=None):
    r = hidden.run(["git", "-C", repo, *a], input=data, capture_output=True, timeout=TIMEOUT_S)
    if r.returncode:
        raise RuntimeError("git %s: %s" % (a[0], r.stderr.decode("utf-8", "replace").strip()[-200:]))
    return r.stdout


def from_git(repo, ref):
    """{path: bytes} of the version at a commit, read from git itself, so nothing is unpacked onto the disk"""
    rows = []
    for row in git(repo, "ls-tree", "-r", "-z", ref, "--", PLUGIN, MARKET).split(b"\0"):
        if row:
            meta, path = row.split(b"\t", 1)
            mode, kind, oid = meta.split()
            if kind != b"blob" or mode == b"120000":
                raise ValueError("%s is not an ordinary file" % path.decode("utf-8", "replace"))
            rows.append((path.decode("utf-8"), oid))
    out, raw, at = {}, git(repo, "cat-file", "--batch", data=b"\n".join(o for _, o in rows) + b"\n"), 0
    for path, _ in rows:
        end = raw.index(b"\n", at)
        size = int(raw[at:end].split()[2])
        out[path] = raw[end + 1:end + 1 + size]
        at = end + 1 + size + 1
    return out


def from_folder(plugin_dir):
    """{path: bytes} of an installed copy"""
    out = {}
    for d, dirs, files in os.walk(plugin_dir):
        dirs[:] = [x for x in dirs if x not in OWN_FOLDERS and x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, plugin_dir).replace("\\", "/")
            if rel in OWN_MARKS or rel.split("/")[0] in OWN_MARKS:
                continue
            with open(p, "rb") as h:
                out[PLUGIN + "/" + rel] = h.read()
    return out


# ---- the list and its signature -------------------------------------------------------------------
def keygen():
    """An ssh-keygen that can sign (OpenSSH 8.2 or newer). Git for Windows brings one; Windows' own may be older."""
    tries = []
    found = shutil.which("git")
    if found and os.name == "nt":
        top = os.path.dirname(os.path.dirname(os.path.realpath(found)))
        tries += [os.path.join(top, "usr", "bin", "ssh-keygen.exe"),
                  os.path.join(os.path.dirname(top), "usr", "bin", "ssh-keygen.exe")]
    if os.name == "nt":
        tries += [os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Git", "usr", "bin", "ssh-keygen.exe")]
    tries += [shutil.which("ssh-keygen") or "",
              os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "OpenSSH", "ssh-keygen.exe")]
    return next((t for t in tries if t and os.path.isfile(t)), None)


def make_list(files):
    version = json.loads(files[PLUGIN + "/.claude-plugin/plugin.json"].decode("utf-8"))["version"]
    rows = ["%s  %s" % (sha(b), p) for p, b in sorted(files.items()) if p not in (MANIFEST, SIG)]
    return ("%s\nversion %s\n%s\n" % (HEAD_LINE, version, "\n".join(rows))).encode("utf-8")


def read_list(data):
    lines = lf(data).decode("utf-8").splitlines()
    if len(lines) < 3 or lines[0] != HEAD_LINE or not lines[1].startswith("version "):
        raise ValueError("the list of files is not one of ours")
    return lines[1][8:], {p: h for h, p in (x.split("  ", 1) for x in lines[2:] if x)}


def signature_ok(data, sig, signers):
    """(GOOD | BAD | UNKNOWN, words)"""
    exe = keygen()
    if not exe:
        return UNKNOWN, "this PC has no ssh-keygen to check the signature with (Git for Windows brings one)"
    if not os.path.isfile(signers):
        return UNKNOWN, "this copy of Lanes does not know the maker's key"
    w = tempfile.mkdtemp(prefix="lanes-sign-")
    try:
        s = os.path.join(w, "sig")
        with open(s, "wb") as f:
            f.write(lf(sig))
        clean = os.path.join(w, "signers")
        with open(signers, "rb") as f, open(clean, "wb") as o:
            o.write(lf(f.read()))
        r = hidden.run([exe, "-Y", "verify", "-f", clean, "-I", WHO, "-n", WHO, "-s", s], input=lf(data),
                       capture_output=True, timeout=TIMEOUT_S)
        if r.returncode == 0:
            return GOOD, "signed by the maker of Lanes"
        said = (r.stdout + r.stderr).decode("utf-8", "replace").strip()
        if re.search(r"unknown option|illegal option|usage:", said, re.I):
            return UNKNOWN, "the ssh-keygen on this PC is too old to check a signature"
        return BAD, "its signature is not the maker's"
    finally:
        shutil.rmtree(w, ignore_errors=True)


def judge(files, signers=SIGNERS, version=None, market=True):
    """Is this version exactly what the maker signed? (state, words). market: the marketplace.json is part of it."""
    data, sig = files.get(MANIFEST), files.get(SIG)
    if not data or not sig:
        return BAD, "it is not signed"
    state, words = signature_ok(data, sig, signers)
    if state != GOOD:
        return state, words
    try:
        signed_version, want = read_list(data)
    except ValueError as e:
        return BAD, str(e)
    if not market:
        want.pop(MARKET, None)
    have = {p: sha(b) for p, b in files.items() if p not in (MANIFEST, SIG) and (market or p != MARKET)}
    wrong = sorted([p for p in want if have.get(p) != want[p]] + [p for p in have if p not in want])
    if wrong:
        return BAD, "%d file(s) are not the ones the maker signed: %s" % (len(wrong), ", ".join(wrong[:SHOW]))
    if version and version != signed_version:
        return BAD, "it is signed as %s, not as %s" % (signed_version, version)
    return GOOD, "%s, all %d files as signed" % (words, len(have))


# ---- the user's side ------------------------------------------------------------------------------
def before(clone, ref, version, signers=SIGNERS):
    """the new version as fetched from GitHub, before anything of it is installed"""
    try:
        return judge(from_git(clone, ref), signers, version)
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        return UNKNOWN, "it could not be read (%s)" % str(e)[:200]


def after(installed, clone, version, signers=SIGNERS):
    """the copy that was installed, and the clone it came from (its marketplace.json can carry hooks of its own)"""
    try:
        state, words = judge(from_folder(installed), signers, version, market=False)
        return (state, words) if state != GOOD else judge(from_git(clone, "HEAD"), signers, version)
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        return UNKNOWN, "it could not be read (%s)" % str(e)[:200]


# ---- the maker's side -----------------------------------------------------------------------------
def key_path():
    conf = os.environ.get("LANES_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "lanes.conf")
    try:
        with open(conf, encoding="utf-8") as f:
            m = re.search(r"^\s*release_key\s*=\s*([^#\n]+)", f.read(), re.M)
        if m:
            return os.path.expanduser(m.group(1).strip())
    except OSError:
        pass
    return os.path.join(os.path.expanduser("~"), ".ssh", WHO)


def make_keys(signers=SIGNERS):
    first = key_path()
    if os.path.exists(first) or os.path.isfile(signers):
        raise RuntimeError("there is a key already; a new one would lock every user out of updates")
    os.makedirs(os.path.dirname(first), exist_ok=True)
    lines = []
    for p in (first, first + "-spare"):
        r = hidden.run([keygen(), "-q", "-t", "ed25519", "-N", "", "-C", WHO, "-f", p], capture_output=True, text=True,
                       timeout=TIMEOUT_S)
        if r.returncode:
            raise RuntimeError((r.stderr or r.stdout).strip()[-200:])
        with open(p + ".pub", encoding="utf-8") as f:
            kind, key = f.read().split()[:2]
        lines.append('%s namespaces="%s" %s %s' % (WHO, WHO, kind, key))
    with open(signers, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def sign(repo, signers=SIGNERS):
    """write the list for the committed version and sign it; the caller commits the two files"""
    data = make_list(from_git(repo, "HEAD"))
    w = tempfile.mkdtemp(prefix="lanes-sign-")
    try:
        p = os.path.join(w, "list")
        with open(p, "wb") as f:
            f.write(data)
        r = hidden.run([keygen(), "-q", "-Y", "sign", "-f", key_path(), "-n", WHO, p], capture_output=True, text=True,
                       timeout=TIMEOUT_S)
        if r.returncode:
            raise RuntimeError("signing failed: " + (r.stderr or r.stdout).strip()[-200:])
        with open(p + ".sig", "rb") as f:
            sig = f.read()
    finally:
        shutil.rmtree(w, ignore_errors=True)
    state, words = signature_ok(data, sig, signers)
    if state != GOOD:
        raise RuntimeError("the key on this PC is not one of those in release-signers: " + words)
    for rel, b in ((MANIFEST, data), (SIG, lf(sig))):
        with open(os.path.join(repo, *rel.split("/")), "wb") as f:
            f.write(b)
    return read_list(data)[0]


def main(a):
    try:
        if a[:1] == ["key"]:
            make_keys()
            print("the everyday key: %s. The spare: the same name with -spare; move it off this PC." % key_path())
            return 0
        if a[:1] == ["have-key"]:
            return 0 if os.path.isfile(key_path()) and os.path.isfile(SIGNERS) else 1
        if a[:1] == ["sign"] and len(a) > 1:
            print("signed: Lanes %s" % sign(a[1]))
            return 0
        if a[:1] == ["verify-ref"] and len(a) > 2:
            state, words = judge(from_git(a[1], a[2]))
            print("%s: %s" % (state.upper(), words))
            return 0 if state == GOOD else 1
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        print(e)
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
