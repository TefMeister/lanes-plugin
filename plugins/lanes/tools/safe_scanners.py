#!/usr/bin/env python3
"""safe_scanners.py - what about 70 virus scanners say of every file on our list, written down beside it (2026-12-26).

For whoever makes Lanes, not for its users. Asked for by the maintainer, 2026-12-26: only what "we have actually looked
through ... with virus scans and all that" is shipped, "keeping in mind that some of these tools the virus scans still
flag as suspicious", and it has to stay "as painless and automated to install for users" as possible.

    python safe_scanners.py ask [DL-number ...] [--upload]   ask VirusTotal about every file fingerprint on the list
                                                             (--upload: a file it never saw is sent up from the
                                                             holding folder; only public downloads are on the list)
    python safe_scanners.py write                            put the answers on the list (known-good.json)
    python safe_scanners.py show                             what is on file, and what is still open

It needs the maker's own free VirusTotal key (virustotal-key.txt in Lanes' small folder, never in a repo) and sends a
fingerprint, never a file, unless --upload is given. The free key allows 4 questions a minute: a round over the list
takes minutes, and what was answered is kept, so a round that was cut off goes on where it stopped.

WHAT THE ANSWER IS USED FOR
  - the page "What Lanes downloads" shows it for every file (safe_page.py);
  - somebody else's ready-made tool that a scanner names never installs by itself: it waits for the person's own yes,
    at the end of setup with the other things that need them (safe_get.py);
  - our own apps install as always: we have their source and built them, and the page says who names them;
  - on a user's PC with the extra `virustotal` on, a file is refused when VT_BAD_AT scanners name it that did NOT name
    it when we looked (safe_checks.py): "something changed since we tried it" is the alarm, not a pattern guess we saw.
Only files with a fingerprint of their own can be asked about (releases, single files). Source code, Python parts,
Windows' catalogue programs and model files have other checks; the page says "not asked" for those, never "fine".
"""
import datetime
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import safe_checks as C  # noqa: E402
import safe_list as L  # noqa: E402

GAP_S = 16                      # the free key: 4 questions a minute
SMALL = 32 << 20                # larger files go up through an address VirusTotal hands out first
LARGEST = 650 << 20             # VirusTotal takes nothing larger
UPLOAD_TIMEOUT_S = 900
FILE_URL = "https://www.virustotal.com/api/v3/files"
STATE = "scanners-answers.json"
NO_KEY = (401, 403)


def state_file():
    return os.path.join(C.state_dir(), STATE)


def answers():
    try:
        with open(state_file(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def keep(done):
    os.makedirs(C.state_dir(), exist_ok=True)
    with open(state_file() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(done, f, indent=1)
    os.replace(state_file() + ".tmp", state_file())


def fingerprints(data=None, only=()):
    """(entry id, source, file name, sha256) for everything on the list that is one file with a fingerprint"""
    out = []
    for e in (data or L.load())["entries"]:
        if only and e["id"] not in only:
            continue
        for name, sha in (e.get("files") or {}).items():
            out.append((e["id"], e["source"], name, sha))
        if e.get("sha256"):
            out.append((e["id"], e["source"], e["source"].rsplit("/", 1)[-1], e["sha256"]))
    return out


def read_answer(answer):
    """the row kept for one file, from VirusTotal's own answer"""
    a = (answer.get("data") or {}).get("attributes") or {}
    stats = a.get("last_analysis_stats") or {}
    total = sum(int(v or 0) for v in stats.values())
    if not total:
        return {"state": "waiting"}             # it is there, but its scanners have not finished
    res = a.get("last_analysis_results") or {}
    names = sorted("%s: %s" % (k, v.get("result")) for k, v in res.items() if (v or {}).get("category") == "malicious")
    return {"state": "seen", "of": total, "names": names}


def call(url, key, data=None, headers=None, timeout=C.NET_TIMEOUT_S):
    req = urllib.request.Request(url, data=data, headers=dict({"x-apikey": key, "User-Agent": "lanes-plugin"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def held_files():
    """{sha256: path} of what lies in the holding folder"""
    try:
        import safe_hold
        root = safe_hold.home()
    except Exception:  # noqa: BLE001
        return {}
    found = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            try:
                if os.path.getsize(p) > LARGEST:
                    continue
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for piece in iter(lambda: fh.read(1 << 20), b""):
                        h.update(piece)
                found[h.hexdigest()] = p
            except OSError:
                continue
    return found


def send_up(path, name, key):
    url = FILE_URL
    if os.path.getsize(path) > SMALL:
        url = call(FILE_URL + "/upload_url", key)["data"]
        time.sleep(GAP_S)
    edge = uuid.uuid4().hex
    with open(path, "rb") as fh:
        body = (("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
                 "Content-Type: application/octet-stream\r\n\r\n" % (edge, name)).encode() + fh.read()
                + ("\r\n--%s--\r\n" % edge).encode())
    call(url, key, body, {"Content-Type": "multipart/form-data; boundary=" + edge}, UPLOAD_TIMEOUT_S)


def ask(only=(), upload=False):
    key = C.virustotal_key()
    if not key:
        print("no VirusTotal key on this PC (virustotal-key.txt in Lanes' small folder)")
        return 1
    done, want = answers(), fingerprints(only=only)
    held = held_files() if upload else {}
    for did, source, name, sha in want:
        row = done.get(sha) or {}
        if row.get("state") == "seen":
            continue
        try:
            row = read_answer(call(FILE_URL + "/" + sha, key))
        except urllib.error.HTTPError as e:
            if e.code in NO_KEY:
                print("VirusTotal refused the key (%d)" % e.code)
                return 1
            row = {"state": "never seen" if e.code == 404 else "no answer", "code": e.code}
        except (OSError, ValueError):
            row = {"state": "no answer"}
        if row["state"] == "never seen" and sha in held and not name.lower().endswith((".safetensors", ".gguf")):
            time.sleep(GAP_S)
            try:
                send_up(held[sha], name, key)
                row = {"state": "waiting", "sent": True}
            except (OSError, ValueError, KeyError) as e:
                row = {"state": "never seen", "upload": "failed: %s" % str(e)[:80]}
        row.update(id=did, source=source, file=name, asked=datetime.date.today().isoformat())
        done[sha] = row
        keep(done)
        print("%s  %-52s %s%s" % (did, name[:52], row["state"],
                                  (": %d of %d" % (len(row["names"]), row["of"])) if row["state"] == "seen" else ""), flush=True)
        time.sleep(GAP_S)
    left = [w for w in want if (done.get(w[3]) or {}).get("state") != "seen"]
    print("%d of %d files have their answer%s" % (len(want) - len(left), len(want),
                                                  "; run it again later for the rest" if left else ""))
    return 0


def write():
    """the answers go onto the list: per entry the day, how many scanners, and per file who named it"""
    import safe_record                      # the list's one writer at a time lives there
    done, n = answers(), 0
    with safe_record.one_writer():
        data = L.load()
        for e in data["entries"]:
            rows = {sha: done[sha] for _, _, _, sha in fingerprints({"entries": [e]}) if (done.get(sha) or {}).get("state") == "seen"}
            if not rows:
                continue
            e["scanners"] = {"date": max(r.get("asked", "") for r in rows.values()),
                             "of": max(r["of"] for r in rows.values()),
                             "files": {sha: r["names"] for sha, r in rows.items()}}
            n += 1
        L.save(data)
    print("%d entries carry the scanners' answer now; then: python safe_page.py write" % n)
    return 0


def show():
    done, want = answers(), fingerprints()
    for did, source, name, sha in want:
        r = done.get(sha) or {"state": "not asked"}
        print("%s  %-52s %s" % (did, name[:52], ("%d of %d: %s" % (len(r["names"]), r["of"], ", ".join(r["names"])[:120]))
                                if r["state"] == "seen" else r["state"]))
    return 0


def main(a):
    what = a[0] if a else ""
    if what == "ask":
        return ask(tuple(x for x in a[1:] if x.startswith("DL-")), "--upload" in a)
    if what == "write":
        return write()
    if what == "show":
        return show()
    print(__doc__)
    return 0 if what in ("-h", "--help") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
