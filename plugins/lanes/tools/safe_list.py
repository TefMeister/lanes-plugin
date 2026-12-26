#!/usr/bin/env python3
"""safe_list.py - the first of the two download checks: is it exactly the one we tried? (0.140.0, 2026-12-25)

known-good.json, shipped inside Lanes, holds one entry per thing Lanes fetches: a number (DL-001 ..., never used again),
where it comes from, the version, and what pins it down: a file's fingerprint (SHA-256), a source commit, or a lock
file with the fingerprint of every Python package it brings along. A hijacked maker's account can put another file under
the same name; it cannot make that file fit the fingerprint written here. Lanes itself is signed (release_sign.py), so
whoever wants to change this list needs the key as well.

ENTRY {"id", "kind", "source", "version", ... , "listed", "tried"}
  kind      release  a GitHub release:  version = its tag, files = {name: sha256}
            git      source code:       commit = the full commit
            url      one file:          source = its address, sha256
            pip      Python packages:   lock = a file in tools/locks
            winget   the Windows catalogue: version (the catalogue checks its own fingerprint)
                     pc_wide = it is installed for the whole PC: the no-click installer may do it (quiet_install.py)
            hf       a model on Hugging Face: commit = the revision
            uvx      a Python tool run by uvx: version, before = no part of it younger than this
            plugin   a Claude Code plugin from Anthropic's own marketplace (they check it; nothing is pinned)
  tried     in plain words who used it and since when; "checked, not used yet" when nobody did
  signer    (optional) who must have signed its programs
  loads     (optional, hf) names its model files ask for that safe_model.py does not know and somebody looked up; it never
            excuses one that starts programs, reaches files or the internet
  bad       (optional) why it must not be used any more: refused, and named at session start where it was got
Tests set LANES_KNOWN_GOOD (another list).
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
LOCKS = os.path.join(HERE, "locks")
KINDS = ("release", "git", "url", "pip", "winget", "hf", "uvx", "plugin")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")

NUMBERS_ONLY = (".safetensors",)     # a file of numbers: it cannot run, so no Sandbox run
# an AI model in a format that can carry orders: nothing to start in a Sandbox either; safe_model.py looks into it
MODEL_FILES = (".pth", ".pt", ".ckpt", ".bin", ".onnx", ".gguf", ".npz", ".npy")


def path():
    return os.environ.get("LANES_KNOWN_GOOD") or os.path.join(HERE, "known-good.json")


def load():
    with open(path(), encoding="utf-8") as f:
        return json.load(f)


def save(data):
    tmp = path() + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path())


def find(kind, source, data=None):
    want = source.lower()
    for e in (data or load())["entries"]:
        if e["kind"] == kind and e["source"].lower() == want:
            return e
    return None


def lock_file(entry):
    return os.path.join(LOCKS, entry["lock"])


LOCK_LINE = re.compile(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?(?:==([^\s;\\]+)| @ (https://\S+))[^\S\n]*(?:;([^\\\n]+))?", re.M)


def lock_lines(file):
    """[(name, version, marker)] of a lock file; a package fetched by its address has that address as version, and a
    package may stand there more than once, each for other versions of Python (the marker says which)"""
    with open(file, encoding="utf-8") as f:
        return [(m.group(1), m.group(2) or m.group(3), (m.group(4) or "").strip()) for m in LOCK_LINE.finditer(f.read())]


def lock_packages(file):
    """[(name, version)] as the public list of bad packages knows them (no +cu128, nothing fetched by address)"""
    return [(n, v.split("+")[0]) for n, v, _ in lock_lines(file) if not v.startswith("https:")]


def lock_problems(file):
    """a lock line without a fingerprint would let anything in under that name"""
    with open(file, encoding="utf-8") as f:
        text = re.sub(r"\\\r?\n", " ", f.read())
    out = []
    for line in text.splitlines():
        line = line.split(" #")[0].strip()
        if not line or line.startswith(("#", "--")):
            continue
        if ("==" not in line and " @ https://" not in line) or "--hash=sha256:" not in line:
            out.append(line[:60])
    return out


def ours(e):
    """made by whoever makes Lanes (safe_record.py `ours` writes these words): we have the source and built it"""
    return str(e.get("tried", "")).startswith("our own")


def flagged_by(e, sha=None):
    """the scanners that named this download when we asked about it (safe_scanners.py), as plain names; for one
    file of it, or for all. [] = none did, or nobody asked yet"""
    files = ((e or {}).get("scanners") or {}).get("files") or {}
    rows = files.get(sha, []) if sha else [n for names in files.values() for n in names]
    return sorted({str(n).split(":")[0].strip() for n in rows})


def entry_files(e):
    """{file name: fingerprint} of an entry's single files ({} when it has none: a commit, a catalogue program, a lock)"""
    if e.get("files"):
        return dict(e["files"])
    if e.get("kind") == "url" and e.get("sha256"):
        return {e["source"].rsplit("/", 1)[-1].split("?")[0]: e["sha256"]}
    return {}


def needs_box(e):
    """a ready-made file that can run, or holds things that can: listed only with a Windows Sandbox run on file.
    So does a program from Windows' catalogue (its installer is fetched without installing, safe_record.py sandbox).
    Not needed: files that are only numbers (the AI models). Not done: what is built from source here (read instead)."""
    if e.get("kind") in ("release", "winget"):
        return True
    return e.get("kind") == "url" and not e.get("source", "").lower().endswith(NUMBERS_ONLY + MODEL_FILES)


def boxed(e):
    """True when the Sandbox run on file is about the very files the entry lists now"""
    s = e.get("sandbox") or {}
    if e.get("kind") == "winget":               # the catalogue names the installer; the run is about one version
        return bool(s.get("date")) and s.get("version") == e.get("version")
    return bool(s.get("date")) and sorted(s.get("files") or []) == sorted(entry_files(e).values())


def unboxed(data=None):
    """the ready-made downloads with no Sandbox run on file ([] = none): a release is refused while there is one"""
    return [e["id"] for e in (data or load())["entries"] if needs_box(e) and not boxed(e)]


def new_id(data):
    n = int(data.get("next_id", 1))
    data["next_id"] = n + 1
    return "DL-%03d" % n


def lint(data=None):
    """what is wrong with the list ([] = nothing): a number used twice, an entry that pins nothing down"""
    data = data or load()
    out, seen, places = [], set(), set()
    for e in data["entries"]:
        i = e.get("id", "?")
        if not re.match(r"^DL-\d{3,}$", i) or i in seen:
            out.append(i + ": no number of its own")
        seen.add(i)
        if int(re.sub(r"\D", "", i) or 0) >= int(data.get("next_id", 1)):
            out.append(i + ": next_id is not past it")
        k = e.get("kind")
        if k not in KINDS:
            out.append("%s: unknown kind %s" % (i, k))
            continue
        if (k, e.get("source", "").lower()) in places:
            out.append("%s: %s is listed twice" % (i, e.get("source")))
        places.add((k, e.get("source", "").lower()))
        for field in ("source", "listed", "tried"):
            if not e.get(field):
                out.append("%s: no %s" % (i, field))
        if k == "release" and (not e.get("version") or not e.get("files")
                               or not all(SHA256.match(v) for v in e["files"].values())):
            out.append(i + ": a release needs its version and every file's fingerprint")
        if k in ("git", "hf") and not COMMIT.match(e.get("commit", "")):
            out.append(i + ": needs the full commit")
        if k == "url" and not SHA256.match(e.get("sha256", "")):
            out.append(i + ": needs the file's fingerprint")
        if k in ("winget", "uvx") and not e.get("version"):
            out.append(i + ": needs a version")
        if k == "uvx" and not e.get("before"):
            out.append(i + ": needs the date its parts are held at")
        if k == "pip":
            f = lock_file(e) if e.get("lock") else ""
            if not os.path.isfile(f):
                out.append(i + ": its lock file is missing")
            else:
                out += ["%s: no fingerprint for %s" % (i, x) for x in lock_problems(f)]
    return out
