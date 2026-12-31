#!/usr/bin/env python3
"""strain.py - the heat watch: did a game push a part of this PC to its limit? (0.145.0, 2026-12-31)

Asked for by the maintainer, 2026-12-31: "show this as a fault that needs priority fixing, if anything puts excess strain
on any of the pc components", after The Darkness had held the processor at 95 to 100 degrees since November. The
collector had written every one of those readings down and nothing ever judged them.

    python strain.py run <folder or temperature.csv>    judge one run, part by part
    python strain.py stored [<game>] [--all]            judge the runs on the Gold Digger shelves: one line per game
                                                        (--all: one line per run that was strained)
    python strain.py now                                the newest reading of each part, and its limit
    python strain.py remind                             the lines of a session's start (nothing when all is well)
    python strain.py file                               what the collector starts when a game has closed: files the
                                                        priority fault, renews it, or counts a clean run after a fix
    python strain.py forget <run>                       takes one run out of the watch's own notes (its date and time,
                                                        2026-12-31_10-25-12), with a dated line left in their place

WHAT HAPPENS WITH A STRAINED RUN: one open fault per game and part, on the game's own board, marked as a priority, so it is
picked before that game's other work and said at every session's start. Later runs renew one line on it, at most once a
day. A strained run after a fix was written opens the same fault again. Three runs in a row of five minutes or more under
the limit, after a fix, close it ("measured"); a fault found in the real headset counts real-headset runs only. A PC with no board only gets the line at the start.

WHAT COUNTS AS STRAINED: a part that spends a real share of the run near its own limit. One short peak never counts.
    processor             within 5 degrees of its own limit (the heat program reports the distance per core)
    graphics card         within 5 degrees of its own limit (NVIDIA's own tool reports it; else 88)
    graphics card memory  100 degrees or more
    memory sticks         80 degrees or more
    a drive               at the warning temperature the drive itself reports
each for SHARE_PCT of the run or more (a drive: from the second reading on). A run under MIN_RUN_S is not judged. A part
with no reading is "not measured", never "fine".

NOT THE GAME'S FAULT: when other programs kept OTHERS_PCT of the processor or more busy during the run (a build, an AI job, a
second game), its heat is written down and said once or twice, but not filed on the game. Found by going back over the
stored runs (2026-12-31): in 11 of the 12 hot runs of otherwise cool games whose load is known, the game used 12 to 20 % of the
processor and the whole PC 47 to 94 %.

It only reads and reports. It never touches fans, power limits or clock speeds. On or off: `heat_watch` (features.py).
The numbers can be changed in lanes.conf: strain_share_pct, strain_cpu_margin_c, strain_gpu_margin_c,
strain_gpu_memory_c, strain_memory_c.
"""
import csv
import glob
import io
import json
import os
import re
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "begone"))
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window

# ---- settings (named numbers, one place) ----------------------------------------------------------
FEATURE = "heat_watch"
SHARE_PCT = 10              # this share of the run near the limit = strained
MIN_RUN_S = 120             # a shorter run is not judged
CLEAN_RUN_S = 300           # a run this long under the limit counts as a clean one after a fix
OTHERS_PCT = 25             # other programs used this much of the whole processor: the heat is not the game's alone
SAY_OTHERS_DAYS = 2         # ... which is said at the start this long
CLEAN_RUNS = 3              # this many clean runs in a row after a fix close the fault
NOTES_KEPT = 500            # the watch's own notes: the newest this many
RETRY_DAYS = 14             # a filing that could not be saved is tried again this long
SAY_DAYS = 14               # with no board: a strained run is said at the start this long
SAY_FAULTS = 5              # priority faults named at a start
CPU_LIMIT_C = 100           # a processor that does not report its own limit
CPU_MARGIN_C = 5
GPU_LIMIT_C = 88            # a graphics card that does not report its own limit
GPU_MARGIN_C = 5
GPU_MEMORY_C = 100
MEMORY_C = 80
DRIVE_READINGS = 2          # one odd reading of a drive is a hiccup of the sensor
LOWEST_C, HIGHEST_C = 1, 130    # outside this a reading is a sensor that does not answer
LIVE_WINDOW_S = 120         # the live look: a part near its limit for LIVE_SHARE_PCT of this long
LIVE_SHARE_PCT = 80
LIVE_ENOUGH = 0.75          # ... and the readings cover at least this much of the window
TAIL_BYTES = 1048576        # the live look reads the end of the logger's file only

SAMPLES_ENOUGH = 10         # fewer looks at the load than this say nothing about who used it
NOW_S = 60                  # `now`: the newest line within this long
ASK_CARD_S = 5              # the graphics card's own tool gets this long to answer
LOWEST_CARD_LIMIT_C = 60    # a limit under this is a tool that answered nonsense
FAULT_S = 180               # filing includes saving to GitHub
DAY_S = 86400
OFFER = "heat-program"
HARDER = ("monitor", "pretend", "real")    # what a game is played on, the lightest work first
PLAYED_ON = {"monitor": "on the monitor", "pretend": "on the pretend headset", "real": "in the headset"}

PARTS = {"cpu": "the processor", "gpu": "the graphics card", "gpu-memory": "the graphics card's memory",
         "memory": "a memory stick", "drive": "a drive"}
STRAINED, FINE, UNKNOWN, SHORT = "strained", "fine", "not measured", "too short to judge"
CPU_ID = re.compile(r"^/(?:intel|amd)cpu/\d+/temperature/\d+$")
GPU_ID = re.compile(r"^/gpu-(?:nvidia|amd)/[^/]+/temperature/\d+$")
MEMORY_ID = re.compile(r"^/memory/dimm/\d+/temperature/\d+$")
DRIVE_ID = re.compile(r"^(/(?:nvme|ssd|hdd)/\d+)/temperature/\d+$")
TIME_FORMATS = ("%m/%d/%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d.%m.%Y %H:%M:%S")


def conf(key, default):
    try:
        import begone_common as bc
        v = bc.read_conf().get(key)
        return float(v) if v not in (None, "") else default
    except Exception:  # noqa: BLE001 - no settings file, or not a number: the number above
        return default


def is_on():
    try:
        import features
        return features.is_on(FEATURE)
    except Exception:  # noqa: BLE001
        return True


# ---- reading the heat program's table ----------------------------------------------------------------
def columns(ids, names):
    """which column says what: {"cpu": {"distance": [...], "heat": [...]}, "gpu": [...], ...}"""
    c = {"distance": [], "cpu": [], "gpu": [], "gpu-memory": [], "memory": [], "drives": {}}
    for i, (sid, name) in enumerate(zip(ids, names)):
        sid, name = sid.strip().strip('"'), name.strip().strip('"')
        if CPU_ID.match(sid):
            if "Distance to TjMax" in name:
                c["distance"].append(i)
            elif "Average" not in name:
                c["cpu"].append(i)
        elif GPU_ID.match(sid):
            if name == "GPU Core":
                c["gpu"].append(i)
            elif name in ("GPU Memory Junction", "GPU Memory"):
                c["gpu-memory"].append(i)
        elif MEMORY_ID.match(sid) and name.startswith("DIMM"):
            c["memory"].append(i)
        else:
            m = DRIVE_ID.match(sid)
            if m:
                d = c["drives"].setdefault(m.group(1), {})
                if name.startswith("Warning"):
                    d["warning"] = i
                elif name.startswith("Critical"):
                    d["critical"] = i
                elif "heat" not in d:                        # the first one: "Composite Temperature" / "Temperature"
                    d["heat"] = i
    return c


def number(row, i, lowest=LOWEST_C):
    try:
        v = float(row[i])
    except (ValueError, IndexError):
        return None
    return v if lowest <= v <= HIGHEST_C else None


def when(text):
    text = text.strip().strip('"')
    for fmt in TIME_FORMATS:
        try:
            return time.mktime(time.strptime(text, fmt))
        except ValueError:
            continue
    return None


class Tally:
    """one part over a run: how many readings, how many near the limit, the highest"""

    def __init__(self, limit=None):
        self.n = self.near = 0
        self.top, self.limit, self.limits = None, limit, []

    def add(self, heat, near):
        self.n += 1
        self.near += bool(near)
        if heat is not None and (self.top is None or heat > self.top):
            self.top = heat

    def share(self):
        return 100.0 * self.near / self.n if self.n else 0.0


def tally(rows, gpu_limit=None):
    """rows: an iterator over the table, its two heading rows first. -> ({part: Tally}, seconds covered)"""
    ids, names = next(rows, None), next(rows, None)
    if not ids or not names:
        return {}, 0
    c = columns(ids, names)
    cpu_margin = conf("strain_cpu_margin_c", CPU_MARGIN_C)
    gpu_margin = conf("strain_gpu_margin_c", GPU_MARGIN_C)
    gpu_limit = gpu_limit or GPU_LIMIT_C
    hot = {"gpu": gpu_limit - gpu_margin, "gpu-memory": conf("strain_gpu_memory_c", GPU_MEMORY_C),
           "memory": conf("strain_memory_c", MEMORY_C)}
    out, first, last = {}, None, None
    for row in rows:
        if len(row) != len(ids):
            continue                                     # cut off, or a table with other columns
        at = when(row[0])
        if at is not None:
            first, last = first or at, at
        gaps = [g for g in (number(row, i, lowest=0) for i in c["distance"]) if g is not None]
        heats = [h for h in (number(row, i) for i in c["cpu"]) if h is not None]
        if gaps or heats:
            top = max(heats) if heats else None
            t = out.setdefault("cpu", Tally(CPU_LIMIT_C))
            if gaps and top is not None:
                t.limits.append(top + min(gaps))          # two sensors read a moment apart: right on average only
            t.add(top, min(gaps) <= cpu_margin if gaps else top >= CPU_LIMIT_C - cpu_margin)
        for part in ("gpu", "gpu-memory", "memory"):
            got = [h for h in (number(row, i) for i in c[part]) if h is not None]
            if got:
                out.setdefault(part, Tally(gpu_limit if part == "gpu" else hot[part])).add(max(got), max(got) >= hot[part])
        for d in c["drives"].values():
            heat = number(row, d["heat"]) if "heat" in d else None
            warn = number(row, d["warning"]) if "warning" in d else None
            if heat is not None and warn is not None:     # a drive that names no limit of its own is not judged
                out.setdefault("drive", Tally(warn)).add(heat, heat >= warn)
    if "cpu" in out and out["cpu"].limits:
        out["cpu"].limit = statistics.median(out["cpu"].limits)
    return out, (last - first) if first is not None else 0


def verdicts(tallies, seconds):
    """-> {part: {"state", "share", "highest", "limit"}} for every part, also the ones with no reading"""
    need = conf("strain_share_pct", SHARE_PCT)
    out = {}
    for part in PARTS:
        t = tallies.get(part)
        if not t or not t.n:
            out[part] = {"state": UNKNOWN}
            continue
        near = t.near >= DRIVE_READINGS if part == "drive" else t.share() >= need
        out[part] = {"state": SHORT if seconds < MIN_RUN_S else STRAINED if near else FINE,
                     "share": round(t.share()), "highest": round(t.top) if t.top is not None else None,
                     "limit": round(t.limit) if t.limit else None}
    return out


def open_table(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        yield from csv.reader(f)


def samples_tally(path, gpu_limit=None):
    """the graphics card from the collector's own samples.tsv: what is left on a PC without the heat program"""
    hot = (gpu_limit or GPU_LIMIT_C) - conf("strain_gpu_margin_c", GPU_MARGIN_C)
    t, first, last, head = Tally(gpu_limit or GPU_LIMIT_C), None, None, []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                cells = line.rstrip("\n").split("\t")
                if line.startswith("#"):
                    head = [c.strip("# ") for c in cells]
                    continue
                row = dict(zip(head, cells))
                try:
                    at, heat = float(row["t"]), float(row["gpu_temp_c"])
                except (KeyError, ValueError):
                    continue
                first, last = at if first is None else first, at
                t.add(heat, heat >= hot)
    except OSError:
        pass
    return ({"gpu": t} if t.n else {}), (last - first) if first is not None else 0


def other_load(folder):
    """how much of the whole processor the OTHER programs used during the run, in percent, from the collector's samples
    (None = not known). The game's own number counts one core as 100, the PC's counts all of them together as 100."""
    game, whole, head = [], [], []
    try:
        with open(os.path.join(folder, "samples.tsv"), encoding="utf-8", errors="replace") as f:
            for line in f:
                cells = line.rstrip("\n").split("\t")
                if line.startswith("#"):
                    head = [c.strip("# ") for c in cells]
                    continue
                row = dict(zip(head, cells))
                try:
                    pair = float(row["cpu_pct"]), float(row["sys_cpu_pct"])
                except (KeyError, ValueError):
                    continue
                game.append(pair[0])
                whole.append(pair[1])
    except OSError:
        return None
    if len(whole) < SAMPLES_ENOUGH:
        return None
    return max(0, round(statistics.mean(whole) - statistics.mean(game) / (os.cpu_count() or 1)))


def judge(folder, gpu_limit=None):
    """one run's folder (temperature.csv, samples.tsv) or one temperature.csv -> (verdicts, seconds covered)"""
    table = folder if folder.lower().endswith(".csv") else os.path.join(folder, "temperature.csv")
    tallies, seconds = tally(open_table(table), gpu_limit) if os.path.isfile(table) else ({}, 0)
    samples = os.path.join(folder, "samples.tsv") if not folder.lower().endswith(".csv") else ""
    if "gpu" not in tallies and samples and os.path.isfile(samples):
        extra, secs = samples_tally(samples, gpu_limit)
        tallies.update(extra)
        seconds = seconds or secs
    return verdicts(tallies, seconds), seconds


def words(part, v, seconds=None):
    """one part's verdict in plain words"""
    name = PARTS[part]
    if v["state"] == UNKNOWN:
        return "%s: not measured" % name
    heat = "highest %s degrees%s" % (v["highest"], (", limit %s" % v["limit"]) if v.get("limit") else "")
    if v["state"] == STRAINED:
        return "%s was at its heat limit for %d %% of the run (%s%s)" % (
            name, v["share"], heat, ", %d minutes" % round(seconds / 60) if seconds else "")
    return "%s: %s (%s, %d %% of the time near the limit)" % (name, v["state"], heat, v["share"])


# ---- the live look -------------------------------------------------------------------------------------
def recent_logs(now, within):
    """the tables written in the last `within` seconds, oldest first. Several, not only the newest: the program can start a new
    one every half minute, and over the run of 2026-12-27 the newest alone was too short to say anything in 92 of 140 looks"""
    try:
        import collector
        pattern = collector.conf("temp_log_glob", collector.TEMP_LOG_GLOB) or collector.TEMP_LOG_GLOB
        files = []
        for day in {time.strftime("%Y-%m-%d", time.localtime(t)) for t in (now, now - within)}:
            files += glob.glob(pattern.replace("LibreHardwareMonitorLog-*", "LibreHardwareMonitorLog-%s*" % day))
    except (OSError, ValueError, ImportError):
        return []
    fresh = []
    for p in set(files):
        try:
            at = os.path.getmtime(p)
        except OSError:                                  # gone between the listing and the look
            continue
        if at >= now - within:
            fresh.append((at, p))
    return [p for _, p in sorted(fresh)]


def recent_rows(paths, since):
    """the rows of several tables as one: the newest one's headings, then the rows of every table with the same columns"""
    tables = []
    for p in paths:
        try:
            rows = tail_rows(p, since)
            ids, names = next(rows, None), next(rows, None)
        except OSError:
            continue
        if ids and names:
            tables.append((ids, names, rows))
    if tables:
        yield tables[-1][0]
        yield tables[-1][1]
        for ids, _, rows in tables:
            if ids == tables[-1][0]:
                yield from rows


def tail_rows(path, since):
    """the table's two heading rows, then its rows from `since` on, read from the end of the file"""
    with open(path, "rb") as f:
        head = [f.readline(), f.readline()]
        size = os.path.getsize(path)
        body_at = f.tell()
        f.seek(max(body_at, size - TAIL_BYTES))
        body = f.read()
    if body_at < size - TAIL_BYTES:
        body = body[body.find(b"\n") + 1:]                # the first row is cut in half
    rows = csv.reader(io.StringIO(b"".join(head + [body]).decode("utf-8", "replace")))
    for i, row in enumerate(rows):
        if i < 2:
            yield row
        elif row and (when(row[0]) or 0) >= since:
            yield row


def live(now=None, path=None, gpu_limit=None):
    """the last LIVE_WINDOW_S: {part: verdict} for the parts that sat near their limit all that time; None when nothing can
    be read (no heat program, no new line)"""
    now = now or time.time()
    paths = [path] if path else recent_logs(now, LIVE_WINDOW_S)
    if not paths:
        return None
    try:
        tallies, seconds = tally(recent_rows(paths, now - LIVE_WINDOW_S), gpu_limit)
    except OSError:
        return None
    if seconds < LIVE_WINDOW_S * LIVE_ENOUGH:
        return None
    return {p: {"name": PARTS[p], "state": STRAINED, "share": round(t.share()), "highest": round(t.top), "limit": round(t.limit or 0) or None}
            for p, t in tallies.items() if t.n and t.top is not None and t.share() >= LIVE_SHARE_PCT}


def reading(now=None, path=None):
    """the newest line of the heat program: {part: (degrees, limit)}, or {} when there is none"""
    now = now or time.time()
    paths = [path] if path else recent_logs(now, NOW_S)
    if not paths:
        return {}
    try:
        tallies, _ = tally(recent_rows(paths, now - NOW_S), None)
    except OSError:
        return {}
    return {p: (round(t.top), round(t.limit or 0)) for p, t in tallies.items() if t.top is not None}


def card_limit():
    """the graphics card's own limit in degrees, from NVIDIA's tool; None when it does not say. In a question of its own: an
    older driver does not know the second word and refuses the whole line."""
    try:
        import collector
        if not collector._nvsmi:
            return None
        r = hidden.run([collector._nvsmi, "--query-gpu=temperature.gpu,temperature.gpu.tlimit",
                        "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=ASK_CARD_S)
        heat, left = (float(x) for x in r.stdout.strip().splitlines()[0].split(",")[:2])
        limit = round(heat + left)
        return limit if LOWEST_CARD_LIMIT_C <= limit <= HIGHEST_C else None
    except Exception:  # noqa: BLE001 - no NVIDIA card, an old driver: the usual limit is used
        return None


# ---- after a game has closed ----------------------------------------------------------------------------
def home():
    return os.path.join(os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes"),
                        "strain")


def notes():
    try:
        with open(os.path.join(home(), "notes.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def keep(rows):
    os.makedirs(home(), exist_ok=True)
    tmp = os.path.join(home(), "notes.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows[-NOTES_KEPT:], f, indent=0)
    os.replace(tmp, os.path.join(home(), "notes.json"))


def hand_in(card):
    """what the collector calls when a run has ended: the run waits in a small file, and a separate hidden program files it,
    so saving to the board never holds the collector up"""
    d = os.path.join(home(), "waiting")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "%s-%s.json" % (card["run"], re.sub(r"[^\w-]", "", card["project"]))), "w",
              encoding="utf-8") as f:
        json.dump(card, f)
    hidden.background([hidden.python_exe(), os.path.abspath(__file__), "file"])


def started_from(exe_path):
    """the last two folders the game was started from: which build it was, without a login or a drive in it"""
    folder = os.path.dirname(exe_path or "").replace("\\", "/")
    mine = os.path.expanduser("~").replace("\\", "/")
    if folder.lower().startswith(mine.lower()):
        folder = "~" + folder[len(mine):]
    return "/".join([p for p in folder.split("/") if p and not p.endswith(":")][-2:])


def board_of(project):
    """(the board's folder, the fault list's module) when this project has a place on it, else (None, None)"""
    try:
        import faults
        import featureid
        b = faults.board([])
        if faults.is_on() and b and os.path.isfile(faults.path_of(b)) and os.path.isfile(featureid.status_path(b, project)):
            return b, faults
    except Exception:  # noqa: BLE001 - no board on this PC
        pass
    return None, None


def fault(*args):
    """one word to the fault list; its answer, or an error that keeps the run waiting for the next try"""
    r = hidden.run([hidden.python_exe(), os.path.join(HERE, "faults.py")] + list(args), capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=FAULT_S)
    if r.returncode != 0:
        raise RuntimeError("faults.py %s: %s" % (args[0], ((r.stdout or "") + (r.stderr or "")).strip()[-200:]))
    return r.stdout or ""


def earlier(game, part, run):
    """the same game's stored runs, in one sentence"""
    judged, hot = 0, []
    try:
        for _, stamp, p in stored(game):
            if stamp >= run[:19]:
                continue
            v, secs = judge(p)
            if secs >= MIN_RUN_S and v[part]["state"] != UNKNOWN:
                judged += 1
                if v[part]["state"] == STRAINED:
                    hot.append((v[part]["share"], stamp[:10]))
    except Exception:  # noqa: BLE001 - no shelves on this PC
        return ""
    if not judged:
        return ""
    return " Earlier runs of this game: %d of %d too%s." % (len(hot), judged, ", worst %d %% on %s" % max(hot) if hot else "")


def one_line(card, part, v):
    return "%s; run of %s, %s, started from %s" % (
        words(part, v, card["seconds"]), card["run"][:16].replace("_", " "), PLAYED_ON[card.get("on") or "real"],
        card.get("from") or "?")


def take(card):
    """one closed run: every part's verdict goes where it belongs. What it did, one line each."""
    project, run, did, rows = card["project"], card["run"], [], notes()
    b, F = board_of(project)
    for part, v in card["parts"].items():
        if any(r["run"] == run and r["project"] == project and r["part"] == part for r in rows):
            continue
        key = "strain:" + part
        group, _, fid = F.find_priority(F.load(b), project, key) if b else (None, None, "")
        same = [r for r in rows if r["project"] == project and r["part"] == part]
        note = {"run": run, "project": project, "part": part, "state": v["state"], "share": v.get("share"),
                "highest": v.get("highest"), "on": card.get("on") or "real", "fault": fid}
        if v["state"] == STRAINED and part == "cpu" and (card.get("others") or 0) >= OTHERS_PCT:
            note["others"] = card["others"]
            note["fault"] = ""
            did.append("not filed: %s, but other programs used %d %% of the processor meanwhile" % (
                one_line(card, part, v), card["others"]))
        elif v["state"] == STRAINED:
            text = one_line(card, part, v)
            if b and not group:
                fid = fault("add", project, text + "." + earlier(card["game"], part, run) + " Look for what keeps it busy "
                            "(PROTOCOL 63); until then keep this game's test runs short and close it in between",
                            "--priority", key).split()[0]
                did.append("%s filed: %s" % (fid, text))
            elif group == "written":
                fault("reopen", fid, text)
                did.append("%s open again: %s" % (fid, text))
            elif group and not any(r["state"] == STRAINED and r["fault"] and r["run"][:10] == run[:10] for r in same):
                fault("seen", fid, text)
                did.append("%s seen again: %s" % (fid, text))
            note["fault"] = fid
        elif v["state"] == FINE and group == "written" and card["seconds"] >= CLEAN_RUN_S:
            hot = [r for r in same if r["state"] == STRAINED and r["fault"]]
            if hot and HARDER.index(note["on"]) < HARDER.index(hot[-1]["on"]):
                continue                                  # found in the headset: a lighter run proves nothing
            clean = [r for r in same if r["state"] == FINE and r["fault"] == fid and (not hot or r["run"] > hot[-1]["run"])]
            if len(clean) + 1 >= CLEAN_RUNS:
                fault("fixed", fid, "measured: %d runs in a row of %d minutes or more under the limit, the last one %s" % (
                    CLEAN_RUNS, CLEAN_RUN_S // 60, run[:16].replace("_", " ")))
                did.append("%s closed: measured cool %d times" % (fid, CLEAN_RUNS))
            else:
                did.append("%s: cool run %d of %d after the fix" % (fid, len(clean) + 1, CLEAN_RUNS))
        else:
            continue
        rows.append(note)
        keep(rows)
    return did


def cmd_file():
    """every run that waits, oldest first; one that cannot be saved now stays for the next game's close"""
    bad = 0
    for p in sorted(glob.glob(os.path.join(home(), "waiting", "*.json"))):
        try:
            with open(p, encoding="utf-8") as f:
                card = json.load(f)
            for line in take(card):
                print("strain: " + line)
        except (OSError, ValueError, KeyError, RuntimeError) as e:
            bad = 1
            print("strain: %s waits for the next try (%s)" % (os.path.basename(p), e))
            if time.time() - os.path.getmtime(p) < RETRY_DAYS * DAY_S:
                continue
        except Exception as e:  # noqa: BLE001 - a git call that ran out of time is a next try too
            bad = 1
            print("strain: %s waits for the next try (%s)" % (os.path.basename(p), type(e).__name__))
            continue
        os.remove(p)
    return bad


def cmd_forget(run):
    rows = notes()
    left = [r for r in rows if r["run"] != run]
    if len(left) == len(rows):
        print("strain: no run %s in the notes" % run)
        return 1
    keep(left)
    with open(os.path.join(home(), "taken-out.txt"), "a", encoding="utf-8") as f:
        f.write("%s  %s: %d note(s) taken out\n" % (time.strftime("%Y-%m-%d"), run, len(rows) - len(left)))
    print("strain: %s taken out (%d note(s)); a fault it filed stays: faults.py gone F-NNN" % (run, len(rows) - len(left)))
    return 0


# ---- the start of a session -------------------------------------------------------------------------------
def heat_program():
    """is the heat program known on this PC (it runs, or its folder of tables is there)?"""
    try:
        import collector
        return collector.temp_logger_used() or collector.temp_logger_running(time.time())
    except Exception:  # noqa: BLE001
        return True                                       # cannot tell: no offer


def runs_seen():
    try:
        import collector
        return bool(collector.read_ledger(n=1))
    except Exception:  # noqa: BLE001
        return False


def reminders(now=None):
    """the lines of a session's start"""
    out, listed = [], set()
    try:
        import faults
        b = faults.board([])
        rows = faults.urgent(b) if b and faults.is_on() and os.path.isfile(faults.path_of(b)) else []
    except Exception:  # noqa: BLE001
        rows = []
    if rows:
        listed = {who for _, who, _ in rows}
        more = " (and %d more: faults.py urgent)" % (len(rows) - SAY_FAULTS) if len(rows) > SAY_FAULTS else ""
        out.append("🔥 PRIORITY FAULTS (lanes plugin): say them at the top of your first reply, in plain words; on that game they "
                   "go before any other work, and until one is fixed its test runs stay short with the game closed in "
                   "between: " + " | ".join("%s %s: %s" % r for r in rows[:SAY_FAULTS]) + more)
    since = time.strftime("%Y-%m-%d", time.localtime((now or time.time()) - SAY_DAYS * DAY_S))
    last = {}
    for r in notes():
        last[(r["project"], r["part"])] = r
    loose = ["%s: %s was at its heat limit for %s %% of the run of %s" % (p, PARTS[part], r["share"], r["run"][:10])
             for (p, part), r in sorted(last.items())
             if r["state"] == STRAINED and not r.get("fault") and not r.get("others") and p not in listed and r["run"][:10] >= since]
    lately = time.strftime("%Y-%m-%d", time.localtime((now or time.time()) - SAY_OTHERS_DAYS * DAY_S))
    beside = ["%s (run of %s, %s %% of it at the limit; the other programs used %s %% of the processor)" % (
        p, r["run"][:10], r["share"], r["others"]) for (p, _), r in sorted(last.items())
        if r["state"] == STRAINED and r.get("others") and r["run"][:10] >= lately]
    if beside:
        out.append("🌡️ THE PROCESSOR RAN HOT WHILE OTHER WORK RAN BESIDE A GAME (lanes plugin, heat watch): say it in one plain line in your "
                   "first reply: heavy work (a build, an AI job) and a game together are what heated it, so better one after the "
                   "other: " + " | ".join(beside[:SAY_FAULTS]) + ". Not filed on the game.")
    if loose:
        out.append("🔥 A GAME RAN THIS PC HOT (lanes plugin, heat watch): say it at the top of your first reply: " + " | ".join(
            loose[:SAY_FAULTS]) + ". There is no work board for it here, so nothing was filed.")
    try:
        import offers
        asked = OFFER in offers.load()
    except Exception:  # noqa: BLE001
        asked = True
    if not asked and runs_seen() and not heat_program():
        out.append('HEAT PROGRAM (lanes plugin), offer it ONCE, in one or two plain sentences: the heat watch looks after every '
                   'game run whether a part of this PC gets too hot, and on this PC it can only see the graphics card. The free, '
                   'open-source LibreHardwareMonitor reads the processor, the memory and the drives too. It needs a small Windows '
                   'driver (PawnIO), so Windows asks for a Yes click. Ask with AskUserQuestion: "Get it" / "No thanks". Yes: python '
                   '"%s" get heat_program, then read out what it says to do. After either answer: python "%s" made %s <yes|no>, so '
                   'it is not asked again.' % (os.path.join(HERE, "outside.py"), os.path.join(HERE, "offers.py"), OFFER))
    return out


# ---- the shelves ---------------------------------------------------------------------------------------
def stored(game="", root=None):
    """every stored run with a temperature table: (game, run stamp, path)"""
    if not root:
        import gd
        root = gd.root()
    for p in sorted(glob.glob(os.path.join(root, game or "*", "performance", "*temperature*.csv"))):
        m = re.match(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})", os.path.basename(p))
        yield os.path.basename(os.path.dirname(os.path.dirname(p))), m.group(1) if m else os.path.basename(p), p


def cmd_stored(game, every):
    per = {}
    for g, run, p in stored(game):
        v, secs = judge(p)
        s = per.setdefault(g, {"runs": 0, "judged": 0, "parts": {}})
        s["runs"] += 1
        if secs < MIN_RUN_S:
            continue
        s["judged"] += 1
        for part, r in v.items():
            if r["state"] == STRAINED:
                s["parts"].setdefault(part, []).append(run)
                if every:
                    print("  %s %s  %s" % (g, run, words(part, r, secs)))
    for g in sorted(per, key=lambda g: -sum(len(x) for x in per[g]["parts"].values())):
        s = per[g]
        print("%s: %d run(s), %d judged: %s" % (g, s["runs"], s["judged"], "; ".join(
            "%s strained in %d (last %s)" % (PARTS[p], len(r), r[-1][:10]) for p, r in s["parts"].items()) or "none strained"))
    return 0


def main(argv):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    a = [x for x in argv if not x.startswith("--")]
    if not a:
        print(__doc__)
        return 0
    if a[0] == "run" and len(a) > 1:
        v, secs = judge(a[1])
        print("%d minutes of readings" % round(secs / 60))
        for part in PARTS:
            print("  " + words(part, v[part], secs))
        others = other_load(a[1])
        if others is not None:
            print("  the other programs used %d %% of the processor meanwhile" % others)
        return 0
    if a[0] == "stored":
        return cmd_stored(a[1] if len(a) > 1 else "", "--all" in argv)
    if a[0] == "now":
        got = reading()
        if not got:
            print("no heat program is writing on this PC: only the graphics card can be read (nvidia-smi)")
            return 1
        for part, (heat, limit) in got.items():
            print("%s: %d degrees (limit %d)" % (PARTS[part], heat, limit))
        return 0
    if a[0] == "forget" and len(a) > 1:
        return cmd_forget(a[1])
    if a[0] in ("remind", "file") and not is_on():
        return 0
    if a[0] == "remind":
        for line in reminders():
            print(line)
        return 0
    if a[0] == "file":
        return cmd_file()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
