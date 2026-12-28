#!/usr/bin/env python3
"""safe_checks.py - the second of the two download checks: does this PC see anything wrong with it? (0.140.0, 2026-12-25)

Asked for by the maintainer, 2026-12-25: "some sort of a double security check on everything we download ... that works
for every user". The first check (safe_list.py: is it exactly the file we tried?) is about WHO; this one is about WHAT.
safe_get.py asks both and nothing is unpacked, built or run until both agree. Nothing here needs an account.

    scan(path)            this PC's virus scanner on a file or a folder
    signatures(path)      the makers' signatures on every program in it: a broken one means it was changed afterwards
    known_bad(packages)   osv.dev, the public list of packages reported as malicious (sends names and versions only)
    virustotal(sha256)    about 70 scanners' opinion, only with the extra `virustotal` on and the person's own key
                          (sends the file's fingerprint, never the file)

Each answers (state, words): state is CLEAN, BAD or UNKNOWN. UNKNOWN is said out loud and never passes for CLEAN.

THE SCANNER. Windows Defender's own command, with -DisableRemediation: that flag also makes it look inside archives and
ignore folders the person told Defender to skip. Its exit code is 2 both for "found something" and for "could not run",
so the words decide. Another antivirus in charge: AMSI, the door Windows gives every antivirus, file by file.
Tests set LANES_SAFE_FAKE (a JSON file: {"scan": "clean|bad|unknown", "bad_packages": [...], "signatures": {...}}).
"""
import ctypes
import errno
import glob
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)

CLEAN, BAD, UNKNOWN = "clean", "bad", "unknown"

# ---- settings (named numbers, one place) ----------------------------------------------------------
SCAN_TIMEOUT_S = 1800           # a folder of several GB
NET_TIMEOUT_S = 30
AMSI_PIECE = 16 << 20           # AMSI reads memory, not files: this much at a time
AMSI_OVERLAP = 1 << 16          # pieces overlap, so nothing hides on the seam
AMSI_BAD = 32768                # AMSI_RESULT_DETECTED
SIG_BATCH = 200                 # programs per PowerShell call
VT_BAD_AT = 3                   # this many of VirusTotal's scanners must agree (one alone is often a false alarm)
PROGRAMS = (".exe", ".dll", ".msi", ".sys", ".ocx", ".pyd")
ERROR_VIRUS_INFECTED = (225, 226)   # Windows' answer when the antivirus holds a file back


def held_back(e):
    """is this OSError the antivirus keeping a file from us? Python's own open() says only "invalid argument" for it"""
    return getattr(e, "winerror", None) in ERROR_VIRUS_INFECTED or (
        os.name == "nt" and e.errno == errno.EINVAL and bool(e.filename) and os.path.exists(e.filename))
OSV_URL = "https://api.osv.dev/v1/querybatch"
VT_URL = "https://www.virustotal.com/api/v3/files/"
KEY_FILE = "virustotal-key.txt"


def state_dir():
    return os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes")


def fake():
    path = os.environ.get("LANES_SAFE_FAKE")
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def files_under(path):
    if os.path.isfile(path):
        return [path]
    return [os.path.join(d, f) for d, _, fs in os.walk(path) for f in fs]


# ---- the virus scanner ----------------------------------------------------------------------------
def defender():
    """Defender's command-line scanner, the newest one Windows keeps, or None"""
    data = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
    newest = sorted(glob.glob(os.path.join(data, "Microsoft", "Windows Defender", "Platform", "*", "MpCmdRun.exe")),
                    key=lambda p: [int(x) for x in re.findall(r"\d+", os.path.basename(os.path.dirname(p)))])
    plain = os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe")
    return newest[-1] if newest else (plain if os.path.isfile(plain) else None)


def read_defender(code, words):
    """(state, words) from Defender's exit code and what it printed; its code 2 alone proves nothing"""
    said = " ".join(words.split())
    if re.search(r"found \d+ threat", said, re.I) or re.search(r"^\s*Threat\s*:", words, re.I | re.M):
        names = re.findall(r"^\s*Threat\s*:\s*(\S.*?)\s*$", words, re.I | re.M)
        return BAD, "the virus scanner found " + (", ".join(sorted(set(names))[:3]) or "something in it")
    if code == 0 and "skipped" not in said.lower():
        return CLEAN, "Windows' virus scanner found nothing"
    return UNKNOWN, "Windows' virus scanner could not check it"


def scan_defender(path):
    exe = defender()
    if not exe:
        return UNKNOWN, "no Windows virus scanner here"
    try:
        r = hidden.run([exe, "-Scan", "-ScanType", "3", "-File", os.path.abspath(path), "-DisableRemediation"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SCAN_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        return UNKNOWN, "Windows' virus scanner did not finish (%s)" % e.__class__.__name__
    return read_defender(r.returncode, (r.stdout or "") + "\n" + (r.stderr or ""))


class Amsi:
    """The antivirus that is in charge on this PC, whoever made it, through Windows' own door for it"""

    def __init__(self):
        self.dll = ctypes.windll.LoadLibrary("amsi.dll")
        self.dll.AmsiScanBuffer.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_wchar_p,
                                            ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        self.ctx = ctypes.c_void_p()
        if self.dll.AmsiInitialize(ctypes.c_wchar_p("Lanes"), ctypes.byref(self.ctx)) != 0:
            raise OSError("AMSI would not start")

    def bad(self, data, name):
        """True, False, or None when no antivirus answered"""
        out = ctypes.c_int(0)
        if self.dll.AmsiScanBuffer(self.ctx, data, len(data), name, None, ctypes.byref(out)) != 0:
            return None
        return out.value >= AMSI_BAD

    def stream_bad(self, f, name):
        tail = b""
        while True:
            piece = f.read(AMSI_PIECE)
            if not piece:
                return False
            b = self.bad(tail + piece, name)
            if b or b is None:
                return b
            tail = piece[-AMSI_OVERLAP:]


def scan_amsi(path):
    try:
        amsi = Amsi()
        for f in files_under(path):
            name = os.path.basename(f)
            with open(f, "rb") as h:
                b = amsi.stream_bad(h, name)
            if b is False and zipfile.is_zipfile(f):
                with zipfile.ZipFile(f) as z:
                    for m in z.infolist():
                        with z.open(m) as h:
                            b = amsi.stream_bad(h, m.filename)
                        if b or b is None:
                            name = m.filename
                            break
            if b is None:
                return UNKNOWN, "no antivirus answered"
            if b:
                return BAD, "the antivirus on this PC found something in " + name
        return CLEAN, "the antivirus on this PC found nothing"
    except (OSError, AttributeError, zipfile.BadZipFile, RuntimeError) as e:
        if getattr(e, "winerror", None) in ERROR_VIRUS_INFECTED:
            return BAD, "the antivirus on this PC holds it back"
        return UNKNOWN, "the antivirus on this PC could not be asked"


def windows_path(path):
    """F-709: Git Bash writes D:\\x as /d/x, which Windows programs read as a folder "d" on the current drive"""
    m = re.match(r"^/(?:mnt/|cygdrive/)?([A-Za-z])(/.*)?$", path or "") if os.name == "nt" else None
    return m.group(1).upper() + ":" + (m.group(2) or "/") if m else path


def scan(path):
    f = fake()
    if f is not None:
        s = f.get("scan", CLEAN)
        return s, "(test) the scanner says " + s
    if not os.path.exists(path):
        return BAD, "it was taken away the moment it landed: the antivirus on this PC removed it"
    if os.name != "nt":
        return UNKNOWN, "no virus scanner is known for this kind of PC"
    state, words = scan_defender(path)
    if state == UNKNOWN:
        state2, words2 = scan_amsi(path)
        if state2 != UNKNOWN:
            return state2, words2
    if state == CLEAN and not os.path.exists(path):
        return BAD, "the antivirus on this PC removed it"
    return state, words


# ---- the makers' signatures -----------------------------------------------------------------------
PS_SIGS = ("$ErrorActionPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
           "$l=[Console]::In.ReadToEnd() | ConvertFrom-Json; foreach ($p in $l) { $s=Get-AuthenticodeSignature "
           "-LiteralPath $p; $c=''; if ($s.SignerCertificate) { $c=$s.SignerCertificate.GetNameInfo('SimpleName',$false) }; "
           "[pscustomobject]@{p=$p; s=[string]$s.Status; c=$c} | ConvertTo-Json -Compress }")


def read_signatures(path):
    """{program: (status, who signed it)} for every program under path; {} when there is none, None when not readable"""
    f = fake()
    if f is not None:
        return {k: tuple(v) for k, v in (f.get("signatures") or {}).items()}
    programs = [p for p in files_under(path) if p.lower().endswith(PROGRAMS)]
    out = {}
    if os.name != "nt":
        return out
    for i in range(0, len(programs), SIG_BATCH):
        batch = programs[i:i + SIG_BATCH]
        try:
            r = hidden.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_SIGS],
                           input=json.dumps(batch), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=SCAN_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired):
            return None
        for line in r.stdout.splitlines():
            try:
                d = json.loads(line)
                out[d["p"]] = (d["s"], d["c"])
            except (ValueError, KeyError, TypeError):
                continue
    if len(out) < len(programs):        # PowerShell failed or skipped some: that is not "nothing wrong" (0.140.2)
        return None
    return out


def signatures(path, signer=None):
    """Most small tools carry no signature, so none is no alarm. A signature that no longer fits is; so is another
    signer than the one on our list (`signer`)."""
    sigs = read_signatures(path)
    if sigs is None:
        return UNKNOWN, "the makers' signatures could not be read"
    broken = [os.path.basename(p) for p, (s, _) in sigs.items() if s == "HashMismatch"]
    if broken:
        return BAD, "changed after its maker signed it: " + ", ".join(broken[:3])
    if signer:
        who = {c for s, c in sigs.values() if s == "Valid"}
        if signer not in who:
            return BAD, "it should be signed by %s and is %s" % (
                signer, "signed by " + ", ".join(sorted(who)[:2]) if who else "not signed")
        return CLEAN, "signed by " + signer
    return CLEAN, ("%d signed program(s), none changed since" % sum(1 for s, _ in sigs.values() if s == "Valid")
                   if any(s == "Valid" for s, _ in sigs.values()) else "no maker's signature to check")


# ---- known bad packages ---------------------------------------------------------------------------
def known_bad(packages, ecosystem="PyPI"):
    """packages: [(name, version)]. osv.dev marks a package reported as malicious with an id starting MAL-."""
    f = fake()
    if f is not None:
        hit = [n for n, _ in packages if n in (f.get("bad_packages") or [])]
        return (BAD, "reported as malicious: " + ", ".join(hit)) if hit else (CLEAN, "(test) no package is reported")
    if not packages:
        return CLEAN, "no packages to look up"
    q = {"queries": [dict({"package": {"name": n, "ecosystem": ecosystem}}, **({"version": v} if v else {}))
                     for n, v in packages]}
    req = urllib.request.Request(OSV_URL, data=json.dumps(q).encode(), headers={"Content-Type": "application/json",
                                                                               "User-Agent": "lanes-plugin"})
    try:
        with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as r:
            res = json.load(r).get("results") or []
    except (OSError, ValueError):
        return UNKNOWN, "the public list of bad packages did not answer"
    if len(res) != len(packages):
        return UNKNOWN, "the public list of bad packages gave half an answer"
    hit = [packages[i][0] for i, x in enumerate(res)
           if any(str(v.get("id", "")).startswith("MAL-") for v in (x or {}).get("vulns") or [])]
    if hit:
        return BAD, "reported as malicious: " + ", ".join(hit[:5])
    return CLEAN, "none of its %d package(s) is on the public list of bad ones" % len(packages)


# ---- VirusTotal, optional -------------------------------------------------------------------------
def virustotal_key():
    try:
        with open(os.path.join(state_dir(), KEY_FILE), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def read_virustotal(answer, known=()):
    """`known`: the scanners that named this very file when it was put on our list, and that we looked at then. What
    counts here is what is NEW since: VT_BAD_AT scanners that did not name it before and do now (2026-12-26: small
    new programs, our own among them, are named by a few pattern-guessing scanners from their first day)."""
    attrs = ((answer or {}).get("data") or {}).get("attributes") or {}
    stats = attrs.get("last_analysis_stats") or {}
    total = sum(int(v or 0) for v in stats.values())
    if not total:
        return UNKNOWN, "VirusTotal has no opinion on it"
    results = attrs.get("last_analysis_results") or {}
    now = {k for k, v in results.items() if (v or {}).get("category") == "malicious"}
    bad = len(now) if results else int(stats.get("malicious") or 0)
    old = {k.lower() for k in known}
    new = sorted(k for k in now if k.lower() not in old) if results else []
    fresh = len(new) if results else max(0, bad - len(old))
    if fresh >= VT_BAD_AT:
        return BAD, "%d of VirusTotal's %d scanners call it bad%s" % (
            bad, total, (", %d of them new since we tried it (%s)" % (fresh, ", ".join(new[:4]))) if old else "")
    if bad and old:
        return CLEAN, "VirusTotal: %d of %d scanners object, as when we tried it (%d new)" % (bad, total, fresh)
    return CLEAN, "VirusTotal: %d of %d scanners object" % (bad, total)


def virustotal(sha, known=()):
    """An extra opinion: UNKNOWN (never seen there, no key, too many questions today) holds nothing up."""
    key = virustotal_key()
    if not key:
        return UNKNOWN, "no VirusTotal key on this PC"
    req = urllib.request.Request(VT_URL + sha, headers={"x-apikey": key, "User-Agent": "lanes-plugin"})
    try:
        with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as r:
            return read_virustotal(json.load(r), known)
    except urllib.error.HTTPError as e:
        return UNKNOWN, ("VirusTotal has never seen it" if e.code == 404 else "VirusTotal did not answer (%d)" % e.code)
    except (OSError, ValueError):
        return UNKNOWN, "VirusTotal did not answer"
