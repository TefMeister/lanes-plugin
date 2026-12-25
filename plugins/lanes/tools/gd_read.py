"""gd_read.py - Gold Digger's reading helpers, moved out of gd.py unchanged (0.127.0, issue #25: gd.py had passed the
800-line soft limit). Folding repeated lines, reading tables (numeric time columns and wall-clock stamps), naming a shelf
item's kind, and the lines of a copy that no earlier copy had. Nothing here reads lanes.conf or the shelves themselves;
gd.py imports these names, so every caller of gd.py is unchanged.
"""
import os
import re

MAX_FOLD_LINE = 400                # longer lines are cut in the folded view
# Bare hex addresses too ("Game Module Addr: 7ff6160b0000"): 6+ hex digits with at least one digit among them, so a
# plain word such as "facade" stays. Without this, --against called 925 lines of a Village log "new" that were only
# addresses moved by the next launch (2026-11-05, dev PC).
NUMBERS = re.compile(r"0x[0-9a-fA-F]+|\b(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{6,}\b|\d+(?:\.\d+)?")
def shape(line):
    """A line with its numbers blanked, so "frame 1201 took 16.6 ms" and "frame 1202 took 16.9 ms" fold together."""
    return NUMBERS.sub("#", line.strip())


def fold_lines(lines):
    groups, order = {}, []
    for n, line in enumerate(lines, 1):
        s = shape(line)
        if not s:
            continue
        g = groups.get(s)
        if g is None:
            groups[s] = g = {"first": n, "last": n, "count": 0, "text": line.rstrip()[:MAX_FOLD_LINE]}
            order.append(s)
        g["count"] += 1
        g["last"] = n
    return groups, order


def read_lines(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "replace").splitlines()


TIME_COLUMNS = ("uptime_s", "t", "seconds", "time_s", "elapsed_s")
TABLE_STEP_S = 60
TABLE_OFF = 0.4          # a minute is worth showing when a column's minute value is 40% off the run's usual
TABLE_MIN_ABS = 1.0      # ... and off by at least this much (so 0 -> 0.4 stutters is not news)


# 2026-12-02 (Workshop): a hardware monitor's log (LibreHardwareMonitor, the collector's temperature.csv) is a table too, in its own
# shape: a first row of sensor paths with an empty first cell, the names in the second row, and a `Time` column of
# wall-clock stamps (12/01/2026 14:25:52). Read as text, every row was "new" (its stamp differs), and those rows were
# most of the 2026-12-02 full scan's digest.
CLOCK_FORMATS = ("%m/%d/%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")


def clock_seconds(values):
    """wall-clock stamps as seconds since the first one (None where a value is no stamp), or None when the column
    holds no stamps. Month/day order is decided once per file: a slash date whose second number is over 12 is m/d,
    whose first is over 12 is d/m; m/d otherwise (LibreHardwareMonitor's own order)."""
    import datetime
    vals = [v.strip().strip('"') for v in values]
    fmts = list(CLOCK_FORMATS)
    if not any(re.match(r"\d\d?/(1[3-9]|2\d|3[01])/", v) for v in vals) and \
            any(re.match(r"(1[3-9]|2\d|3[01])/\d\d?/", v) for v in vals):
        fmts.remove("%d/%m/%Y %H:%M:%S")
        fmts.insert(0, "%d/%m/%Y %H:%M:%S")
    for fmt in fmts:
        out = []
        for v in vals:
            try:
                out.append(datetime.datetime.strptime(v, fmt))
            except ValueError:
                out.append(None)
        first = next((s for s in out if s is not None), None)
        if first is not None and sum(s is not None for s in out) >= len(out) // 2:
            return [(s - first).total_seconds() if s is not None else None for s in out]
    return None


def read_table(lines):
    """(header, rows) when the text is a table of numbers with a time column; else None."""
    body = [ln for ln in lines if ln.strip()]
    if len(body) < 5:
        return None
    sep = "\t" if body[0].count("\t") >= 3 else ("," if body[0].count(",") >= 3 else None)
    if not sep:
        return None
    head = [h.strip().strip('"').lstrip("#").strip() for h in body[0].split(sep)]
    data = body[1:]
    if head[0] == "" and data and data[0].split(sep)[0].strip().strip('"').lower() == "time":
        head = [h.strip().strip('"') for h in data[0].split(sep)]      # a hardware monitor's log: names in row 2
        data = data[1:]
    tcol = next((i for i, h in enumerate(head) if h in TIME_COLUMNS), None)
    clock = None
    if tcol is None:
        tcol = next((i for i, h in enumerate(head) if h.lower() == "time"), None)
        if tcol is None:
            return None
        clock = clock_seconds([(ln.split(sep) + [""] * (tcol + 1))[tcol] for ln in data])
        if clock is None:
            return None
    rows = []
    for n, ln in enumerate(data):
        p = ln.split(sep)
        vals = []
        for v in p[:len(head)]:
            try:
                vals.append(float(v))
            except ValueError:
                vals.append(None)
        if clock is not None and len(vals) > tcol:
            vals[tcol] = clock[n]
        if len(vals) > tcol and vals[tcol] is not None:
            rows.append(vals)
    return (head, tcol, rows) if len(rows) >= 5 else None


def table_summary(head, tcol, rows):
    def med(v):
        v = sorted(v)
        return v[len(v) // 2] if v else None
    minutes = {}
    for r in rows:
        minutes.setdefault(int(r[tcol] // TABLE_STEP_S), []).append(r)
    cols = [i for i in range(len(head)) if i != tcol and sum(1 for r in rows if i < len(r) and r[i] is not None) >= len(rows) // 2]
    per = {m: {i: med([r[i] for r in rs if i < len(r) and r[i] is not None]) for i in cols} for m, rs in minutes.items()}
    usual = {i: med([per[m][i] for m in per if per[m][i] is not None]) for i in cols}
    print(f"# a table: {len(rows)} rows, {len(minutes)} minute(s), {len(cols)} number column(s); usual = the median minute")
    print("# usual: " + "  ".join(f"{head[i]}={usual[i]:g}" for i in cols if usual[i] is not None))
    shown = 0
    for m in sorted(per):
        off = []
        for i in cols:
            v, u = per[m][i], usual[i]
            if v is None or u is None or abs(v - u) < TABLE_MIN_ABS:
                continue
            if abs(v - u) > TABLE_OFF * max(abs(u), TABLE_MIN_ABS):
                off.append(f"{head[i]} {v:g} (usual {u:g})")
        if off:
            shown += 1
            print(f"! minute {m:3d}: " + "; ".join(off[:8]) + (f"; +{len(off) - 8} more" if len(off) > 8 else ""))
    if not shown:
        print("# every minute stayed near the usual values")
    return 0


STAMP = re.compile(r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_[^_]+_(?:\d+_)?")   # (n_ = two copies in one second)
INNER_STAMP = re.compile(r"\d{4}-\d\d-\d\d(?:[-_]\d\d-?\d\d(?:-?\d\d)?)?|\d{8}[-_]\d{6}")


def shelved_order(row):
    """oldest first: the shelving second, then the copy's number within that second (2_, 3_ ...). The id cannot break
    a tie: its tail is the contents' hash, so three copies in one second came back in a random order (2026-11-05)."""
    m = re.match(r"^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_[^_]+_(\d+)_", os.path.basename(row["item"]))
    return row["when"], int(m.group(1)) if m else 1


ROTATED = re.compile(r"[_.]\d+(?:\.\d+)*(?=\.(?:log|txt|dmp|mdmp)$)|(?<=\.log)\.\d+$", re.I)


def item_kind(item):
    """what kind of file a shelf item is: its name without the shelving stamp and dates, so copies group together.
    0.112.0: numbers that only count (a log's rotation and build number, `darknessrecomp_024.9.log`; a dump's process
    number, `game.exe.15088.dmp`; `x.log.3`) go too: 221 rotated Darkness logs were 221 kinds, never compared."""
    name = re.sub(r"(?<=dmp)\.txt$", "", os.path.basename(item), flags=re.I)      # a dump's record is that dump (F-625)
    return ROTATED.sub("#", INNER_STAMP.sub("#", STAMP.sub("", name)))


def new_lines(path, seen):
    """(lines of this copy no earlier copy had, is it a table); `seen` grows. A table's news is its bad minutes."""
    import contextlib
    import io
    import gd_dump
    if gd_dump.is_dump(path):     # 0.112.0: its crash record, never its raw memory; a dump read like a table: in full
        new = []
        for ln in gd_dump.summary(path):
            s = shape(ln)
            if s not in seen:
                seen.add(s)
                new.append(ln.strip())
        return (new if any(ln.startswith("crash") or ln.startswith("not a") for ln in new) else []), True
    try:
        lines = read_lines(path)
    except OSError:
        return [], False
    table = read_table(lines)
    if table:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            table_summary(*table)
        return [ln for ln in buf.getvalue().splitlines() if ln.startswith("!")], True
    new = []
    for ln in lines:
        s = shape(ln)
        if s and s not in seen:
            seen.add(s)
            new.append(ln.strip()[:MAX_FOLD_LINE])
    return new, False
