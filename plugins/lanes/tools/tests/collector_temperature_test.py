"""collector_temperature_test.py - the collector's copy of the temperature logger's lines (F-070, F-124, 2026-12-11).

The logger (LibreHardwareMonitor) starts a new small CSV file every half minute or so (56,000 files on the Build PC
by 2026-12-11), so: (1) a file that is gone between the folder listing and the read must not spoil the copy (F-070:
"could not be copied (FileNotFoundError)"); (2) only the files of the run's own days are looked at; (3) the logger
counts as working only while its newest file is fresh (F-124: it crashed and nothing said so). Everything in a temp
folder; nothing of the real logger is touched. Exit 0 = pass."""
import datetime
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(PLUGIN, "begone"))
sys.path.insert(0, os.path.join(PLUGIN, "tools"))
fails = 0


def check(ok, what):
    global fails
    print(("  ok    " if ok else "FAIL: ") + what)
    fails += not ok


def write_log(folder, day, n, start, rows, mtime):
    p = os.path.join(folder, "LibreHardwareMonitorLog-%s-%d.csv" % (day.strftime("%Y-%m-%d"), n))
    with open(p, "w", encoding="utf-8") as f:
        f.write(",/cpu/0/temperature/0\nTime,CPU Package\n")
        for i in range(rows):
            t = start + datetime.timedelta(seconds=2 * i)
            f.write('"%s",%d\n' % (t.strftime("%m/%d/%Y %H:%M:%S"), 50 + i))
    os.utime(p, (mtime, mtime))
    return p


def main():
    t = tempfile.mkdtemp()
    conf = os.path.join(t, "lanes.conf")
    logs = os.path.join(t, "lhm")
    os.makedirs(logs)
    with open(conf, "w", encoding="utf-8") as f:
        f.write("machine_name = TESTPC\ntemp_log_glob = %s\n" % os.path.join(logs, "LibreHardwareMonitorLog-*.csv"))
    os.environ["LANES_CONFIG"] = conf
    import collector as c

    now = time.time()
    start_dt = datetime.datetime.fromtimestamp(now - 59).replace(microsecond=0)   # inside the run
    today = start_dt.date()
    old_day = today - datetime.timedelta(days=40)
    # an old day's file, written "now" (an mtime newer than the run start), must not be opened: only the run's days
    old = write_log(logs, old_day, 1, datetime.datetime.combine(old_day, datetime.time(12)), 5, now)
    write_log(logs, today, 1, start_dt, 10, now - 30)
    write_log(logs, today, 2, start_dt + datetime.timedelta(seconds=20), 10, now - 5)

    run = {"_start_ts": now - 60, "folder": os.path.join(t, "run"), "missing": [], "notes": []}
    os.makedirs(run["folder"])

    # (1) a file listed and then gone (the logger tidying, a virus scanner): before 0.135.12 this raised
    import glob as g
    real = g.glob
    ghost = os.path.join(logs, "LibreHardwareMonitorLog-%s-99.csv" % today.strftime("%Y-%m-%d"))
    g.glob = lambda pattern, *a, **k: real(pattern, *a, **k) + [ghost]
    opened = []
    real_open = open

    def spy_open(path, *a, **k):
        opened.append(os.path.basename(str(path)))
        return real_open(path, *a, **k)

    import builtins
    builtins.open = spy_open
    err = None
    try:
        c.copy_temperatures(run, now)
    except Exception as e:  # noqa: BLE001
        err = e
    finally:
        g.glob = real
        builtins.open = real_open
    check(err is None, "a log file gone between the listing and the read does not stop the copy (%s)"
          % (type(err).__name__ if err else "no error"))
    out = os.path.join(run["folder"], "temperature.csv")
    rows = 0
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            rows = len(f.read().splitlines()) - 2
    check(rows == 20, "the run's lines from both of today's files are copied (%d of 20)" % rows)
    check(os.path.basename(old) not in opened, "a file of another day is not opened (only the run's own days)")

    # (3) is the logger writing? the newest file of today is fresh -> yes; nothing fresh -> no
    if hasattr(c, "temp_log_fresh"):
        check(c.temp_log_fresh(now) is True, "the logger counts as writing while its newest file is fresh")
        check(c.temp_log_fresh(now + 600) is False, "ten minutes with no new line: the logger counts as stopped")
    else:
        check(False, "collector.temp_log_fresh exists (is the logger still writing?)")
    # (4) F-366: files whose name carries a day more than 30 days back are removed; today's and other files stay
    if hasattr(c, "tidy_temp_logs"):
        stray = os.path.join(logs, "notes.csv")
        open(stray, "w").close()
        daily = os.path.join(logs, "LibreHardwareMonitorLog-%s.csv" % old_day.strftime("%Y-%m-%d"))   # one table a day: no number
        open(daily, "w").close()
        gone = c.tidy_temp_logs(now)
        left = sorted(os.listdir(logs))
        check(gone == 2 and os.path.basename(old) not in left and os.path.basename(daily) not in left and len(left) == 3,
              "F-366: the two 40-day-old files go, today's two and a stray file stay (%d gone, %s)" % (gone, left))
    else:
        check(False, "collector.tidy_temp_logs exists (F-366: the logger's files kept 30 days)")
    print("collector_temperature_test: %s" % ("all passed" if not fails else "%d failed" % fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
