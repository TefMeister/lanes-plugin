#!/usr/bin/env python3
"""livecheck.py - a quiet watcher beside every /lm run: says at once when the game, the Collector or the logs are not
working (0.127.0, lanes-plugin issue #23; plan claude-memory plans/2026-12-02-live-checker-plan.md).

Why: on the Workshop PC (2026-12-01) an Interstate '76 run crashed after 99 s with a ".NET assemblies not found" box
on screen and its own log never written. The Collector recorded all of it, but nothing said so while the run was up.

    python livecheck.py watch <project> [--pid N] [--exe NAME] [--wait 60] [--every 3]
    python livecheck.py quitting <project>     the close step says it is asking the game to quit, so a crash on the
                                     way out after it reads as a quit, not a crash in play (F-439, 0.136.3)
    python livecheck.py wait-ready <project> [--timeout S] [--whole]   exit 0 the moment the game is in play (its
                                     player.json "ready" line), 1 when it is not in time (F-361, 0.135.14),
                                     2 = CANNOT TELL (no "ready" line): it did not wait, wait by another sign (F-818)

/lm starts it the moment it launches the game, under Claude Code's Monitor tool (each printed line is one event). It
finds the game's process the way the Collector does (a program under the project's game folder, or --exe / --pid; a
console wrapper's child too), then prints ONE line only when something changes, so a healthy run stays quiet:

    LIVE 14:12:34 ARMED ok: game pid 22708 (+1 more), watching the rider, the Collector and 2 log place(s)
    LIVE 14:12:52 DIALOG FAIL pid 22708 "Error": .NET assemblies not found          (a Windows box on the game)
    LIVE 14:13:10 HUNG FAIL: the game's window has not answered for 10 s
    LIVE 14:12:40 RIDER FAIL: the BeG0nE rider is not running, so this run's logs and reports are not being kept
    LIVE 14:13:04 COLLECTOR FAIL: the Collector has not started a card for this run after 30 s
    LIVE 14:13:04 LOG FAIL: the game's own log has not been written since launch (<place>)
    LIVE 14:12:58 ENGAGED ok: rider, Collector and the game's log all working
    LIVE 14:13:20 READY ok: the game is in play (its log: "alive: ... pawn yes")    (0.135.14, player.json "ready")
    LIVE 14:17:12 STUCK FAIL: the game is not in play 300 s after the launch       (F-361: never wait on a start
                                                                                    script's end notice instead)
    LIVE 14:13:30 PLAYER FAIL: the player is being hurt: health 82 (was 100)       (0.133.0, routes/<game>/player.json)
    LIVE 14:13:53 PLAYER FAIL: THE PLAYER DIED (health 0): stop measuring, nothing after this counts
    LIVE 14:14:02 HEAT FAIL: the processor has sat at its heat limit for 2 minutes (98 degrees, limit 100): close the
                             game and let the PC cool                              (0.145.0, strain.py; once per run)
    LIVE 14:14:13 DONE: closed after 99 s, 1 log(s) kept, shelved
    LIVE 14:14:13 CRASH FAIL: THE GAME CRASHED, it did not quit: 0xC0000005 after 99 s, 0 log(s) kept, shelved
                                                                    (F-811: a crash in play is never a DONE line)

It never presses keys, takes focus, attaches to the game or writes anything but its own lines. On or off: `livecheck`
(features.py, on by default). Tests drive `step()` with made-up observations.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "begone"))

CHECK_EVERY_S = 3          # one look at everything
FIRST_WAIT_S = 60          # how long to wait for the game's process after arming
GRACE_S = 30               # the rider, the Collector and the log each get this long after the start
SLOW_SHOW_S = 75           # F-515 (0.138.1): the rider and the Collector may show this late in a heavy start (seen: 60 s)
HUNG_S = 10                # the Collector's own hang threshold (HUNG_MIN_S)
RIDER_FRESH_S = 30         # the rider writes its state every 5 s; older than this = not running
ADOPT_AFTER_S = 5          # no NEW process after this long: take one already running (armed after the launch)
END_WAIT_S = 25            # after the game ends, how long to wait for the Collector's last word on the card
DIALOG_CLASS = "#32770"    # a Windows dialog box (MessageBox, error box)
READY_WITHIN_S = 300       # F-361: a game with a "ready" line in player.json that is not in play by then = STUCK
HEAT_EVERY_S = 15          # 0.145.0: how often the heat program's newest lines are read
BUSY_CPU_S = 0.3           # 0.134.0: the game used at least this much CPU time between two looks = it is working


# ---- the decision step (pure: tested with made-up observations) ------------------------------------------------

def new_state():
    return {"said": {}, "hung_since": None, "engaged": False, "done": False, "health": None, "died": False,
            "had_window": False, "window_gone": False, "ready": False}


def step(state, obs, now):
    """One look. `obs`: started (epoch), alive (bool), rider_ok, collector_ok, log_ok (True / False / None = no log
    places known), dialogs [(pid, title, text)], hung (bool), ended (dict or None, when the game is gone and the
    Collector's card is read). Returns the lines to print (only changes)."""
    out = []
    said = state["said"]
    age = now - obs["started"]

    def say(key, value, line):
        if said.get(key) != value:
            said[key] = value
            out.append(line)

    # 0.134.0: has the game's window gone? (a quit closes the window first; a crash box after that is a crash on the
    # way out, not in play)
    if obs.get("has_window"):
        state["had_window"] = True
    elif state["had_window"] and obs.get("has_window") is False:
        state["window_gone"] = True
    for pid, title, text in obs.get("dialogs", []):
        if state["window_gone"] and title == "Windows crash reporter":
            say("dialog:%s:%s" % (pid, title), "note", "DIALOG note pid %s: Windows reports a crash AFTER the game's "
                "window closed (a crash on the way out of a quit, not in play)" % pid)
            continue
        say("dialog:%s:%s" % (pid, title), "FAIL", 'DIALOG FAIL pid %s "%s"%s' % (pid, title, (": " + text) if text else ""))
    if obs.get("hung") and obs.get("busy"):
        # 0.134.0 (FAULTS 2026-12-10): Silent Hill 2 under UEVR: the flat window went quiet while the game drew every
        # frame; "HUNG FAIL" came over and over. Working = not hung; said once, as a note.
        # F-669 (0.143.1): once per RUN. With "answers again" after it, the pair came every few seconds, and each line
        # wakes the session.
        state["hung_since"] = None
        say("hung-note", "busy", "HUNG note: the game's window does not answer, but the game is working (normal under a VR "
                                 "layer or during a heavy load); not counted as a hang, and not said again")
        if said.get("hung") == "FAIL":
            say("hung", "ok", "HUNG ok: the game is working again")
    elif obs.get("hung"):
        state["hung_since"] = state["hung_since"] or now
        if now - state["hung_since"] >= HUNG_S:
            say("hung", "FAIL", "HUNG FAIL: the game's window has not answered for %d s and the game is doing nothing"
                % HUNG_S)
    else:
        state["hung_since"] = None
        if said.get("hung") == "FAIL":
            say("hung", "ok", "HUNG ok: the game's window answers again")
    for key, ok, fail_line in (
            ("rider", obs.get("rider_ok"), "RIDER FAIL: the BeG0nE rider is not running, so this run's logs and "
                                           "reports are not being kept (start it: begone/rider.py start)"),
            ("collector", obs.get("collector_ok"), "COLLECTOR FAIL: the Collector has not started a card for this run "
                                                   "after %d s" % SLOW_SHOW_S),
            ("log", obs.get("log_ok"), "LOG FAIL: the game's own log has not been written since launch")):
        if ok is None:
            continue
        miss = state.setdefault("miss", {})
        if ok:
            miss[key] = 0
            if said.get(key) == "FAIL":
                say(key, "ok", "%s ok: working now" % key.upper())
        else:
            miss[key] = miss.get(key, 0) + 1
            # 0.134.0 (FAULTS 2026-12-10): "RIDER FAIL" and "COLLECTOR FAIL" for the first minute of every run, with
            # both running: the rider too waits out the grace time, and one missed look is never a FAIL
            # F-515 (0.138.1): "FAIL" and then "working now" 15 to 30 s later, in both starts of 2026-12-22: these two
            # get SLOW_SHOW_S and three looks; the game's own log keeps the shorter time
            wait_s, looks = (GRACE_S, 2) if key == "log" else (SLOW_SHOW_S, 3)
            if age >= wait_s and miss[key] >= looks:
                say(key, "FAIL", fail_line)
    # 0.133.0: the player (obs["player"]: {"health", "before", "died"} from player_signs.py, or None when the game has
    # no player.json). Every drop is said (a run being measured is spoiled by the first hit), a death once, in capitals.
    pl = obs.get("player")
    if pl:
        h, died = pl.get("health"), bool(pl.get("died"))
        # the watcher reads the log only from the moment it was armed, so the FIRST line it sees may already be a
        # hit: then the line's own "was" value is what the health is compared with
        was = state["health"] if state["health"] is not None else pl.get("before")
        if died and not state["died"]:
            out.append("PLAYER FAIL: THE PLAYER DIED%s: stop measuring, nothing after this counts"
                       % ((" (health %s)" % h) if h is not None else ""))
        elif not died and h is not None and was is not None and h < was:
            out.append("PLAYER FAIL: the player is being hurt: health %s (was %s)" % (h, was))
        elif not died and (state["died"] or (h is not None and state["health"] is not None and h > state["health"])):
            out.append("PLAYER ok: %s" % ("alive again" if state["died"] and h is None else "health %s" % h))
        state["died"] = died
        if h is not None:
            state["health"] = h
    # 0.145.0 (Tefa, 2026-12-31): a part of the PC at its heat limit for two minutes on end (obs["heat"]: strain.live()).
    # Said once per part and run: what to do about it is to close the game.
    for part, v in (obs.get("heat") or {}).items():
        say("heat:" + part, "FAIL", "HEAT FAIL: %s has sat at its heat limit for 2 minutes (%s degrees, limit %s): close the "
            "game and let the PC cool (and see what else is working beside it), unless this run is there to measure exactly that"
            % (v.get("name") or part, v.get("highest"), v.get("limit") or "?"))
    # 0.135.14 (F-361, 2026-12-11: a session sat 20 minutes on a start script's end notice while the game had been in
    # play for 18): the game's own "in play" line wakes the session; no such line in time is a STUCK
    if obs.get("ready") and not state["ready"]:
        state["ready"] = True
        said.pop("stuck", None)
        out.append("READY ok: the game is in play%s" % (' (its log: "%s")' % obs["ready_line"][-90:]
                                                         if obs.get("ready_line") else ""))
    elif obs.get("ready") is False and not state["ready"] and obs.get("ready_within_s") and \
            age >= obs["ready_within_s"] and obs.get("alive", True):
        say("stuck", "FAIL", "STUCK FAIL: the game is not in play %d s after the launch (look at it: a box, a menu, a "
                             "shader compile?)" % obs["ready_within_s"])
    if not state["engaged"] and obs.get("rider_ok") and obs.get("collector_ok") and obs.get("log_ok") is not False:
        state["engaged"] = True
        out.append("ENGAGED ok: rider, Collector%s all working" % (" and the game's log" if obs.get("log_ok") else ""))
    end = obs.get("ended")
    if end and not state["done"]:
        state["done"] = True
        how = end.get("ended") or "ended"
        crash_in_play = False
        if how == "quit, crashed on the way out" or (how == "crashed" and obs.get("quit_asked")):     # the Collector's own word (F-805)
            # F-439 (0.136.3): the session asked the game to quit (`livecheck.py quitting`), and it crashed on the way
            # out (Village under REFramework writes a dump at every window close): a quit, not a crash in play
            how = ("closed by its own quit, then crashed on the way out (a quit, not a crash in play; a crash dump "
                   "was written while it shut down),")
        elif how == "crashed" and state["window_gone"]:
            how = "closed, then crashed on the way out (the window closed first: a quit, not a crash in play),"
        elif how == "crashed" and end.get("crashes") == [] and not state["said"].get("hung") == "FAIL" and \
                not any(v == "FAIL" for k, v in state["said"].items() if k.startswith("dialog:")):
            # 0.135.14 (F-368): the game quit so fast that no look saw its window close (the pretend headset's own
            # close fault ends every quit in a fail-fast code): no dump, no box, no hang = most likely that
            how = ("ended with a crash code but left no crash dump, no box and no hang (most likely a quit that "
                   "crashed on the way out; the game's log says for sure),")
        elif how == "crashed":
            crash_in_play = True
        code = end.get("exit_code")
        n = end.get("logs_n")
        if n is None and end.get("logs") is not None:
            n = len(end.get("logs") or [])
        # F-811 (0.146.1): a crash in play was said as "DONE: crashed", which reads like a clean end to a session
        # that waits for DONE. It is a FAIL line of its own; the run is over all the same.
        out.append("%s%s%s after %s s%s%s" % (
            "CRASH FAIL: THE GAME CRASHED, it did not quit:" if crash_in_play else "DONE: ", "" if crash_in_play else how,
            (" " + str(code)) if code not in ("", None, 0, "0") and how != "closed" else "",
            end.get("seconds", "?"), ", %s log(s) kept" % n if n is not None else "",
            ", shelved" if end.get("shelved") else ""))
    return out


# ---- the real PC ------------------------------------------------------------------------------------------------

def game_folders(project):
    try:
        import collector
        g = collector.games(force=True)
    except Exception:  # noqa: BLE001 - no Collector: only --exe / --pid can find the game
        return []
    return [v["where"] for k, v in g.items() if k == project or v.get("alias_of") == project]


def find_game(project, exe, armed_at, older_too=False):
    """the game's processes started since arming (and their children); `older_too` takes ones already running
    (2026-12-03, Silent Hill 2: its own launcher returns only once the game is up, so a checker armed after it found
    nothing new and the whole run went unwatched)"""
    import psutil
    folders = game_folders(project)
    pids = []
    for p in psutil.process_iter(["pid", "name", "exe", "create_time"]):
        info = p.info
        if not older_too and (info.get("create_time") or 0) < armed_at - 5:
            continue
        name, path = (info.get("name") or "").lower(), info.get("exe") or ""
        if (exe and name == exe.lower()) or any(path and os.path.normcase(path).startswith(os.path.normcase(f))
                                                for f in folders):
            pids.append(info["pid"])
            try:
                pids += [c.pid for c in p.children(recursive=True)]
            except Exception:  # noqa: BLE001
                pass
    return sorted(set(pids))


def alive(pids):
    import psutil
    return [p for p in pids if psutil.pid_exists(p)]


def rider_ok():
    import begone_common as bc
    try:
        with open(os.path.join(bc.LOCAL, "ride-state.json"), encoding="utf-8") as f:
            at = json.load(f).get("at", "")
        return time.time() - time.mktime(time.strptime(at, "%Y-%m-%d %H:%M:%S")) <= RIDER_FRESH_S
    except (OSError, ValueError, TypeError):
        return False


def collector_card(pids, project=None, since=None):
    """the Collector's card for this run while it is still waiting to be shelved: by pid, else (a launcher's child
    the checker never saw) the newest card of the project started since arming"""
    try:
        import collector
        mine = None
        for folder, r in collector.pending():
            if r.get("pid") in pids:
                return dict(r, _folder=os.path.basename(folder))
            if project and since and project in (r.get("projects") or [r.get("project")]) and not r.get("end"):
                try:
                    t = time.mktime(time.strptime(r.get("start", ""), "%Y-%m-%d_%H-%M-%S"))
                except (ValueError, TypeError):
                    continue
                if t >= since - 10:
                    mine = dict(r, _folder=os.path.basename(folder))
        return mine
    except Exception:  # noqa: BLE001
        pass
    return None


def filed_card(stamp_):
    """a card that left the waiting list was filed: its line in the Collector's ledger (2026-12-03: the checker
    said "COLLECTOR FAIL" and "no Collector card" on 5 of 6 runs the Collector had recorded, because it only looked
    at waiting cards and the Collector files the run the moment the game's window shuts)"""
    try:
        import collector
        for row in reversed(collector.read_ledger(n=200)):
            if row.get("stamp") == stamp_:
                # 0.131.0: the count from the ledger's "logs" column; a row from before it has none, and then no
                # count is said (it was a made-up 0)
                n = row.get("logs")
                return {"ended": row.get("ended") or "ended", "seconds": row.get("seconds", "?"), "logs": None,
                        "logs_n": int(n) if (n or "").strip().isdigit() else None,
                        "shelved": row.get("shelved") == "yes", "filed": True}
    except Exception:  # noqa: BLE001
        pass
    return None


def log_places(project):
    try:
        import gd
        return [g for g, _ in gd.sources(project, gd.pc_name())]
    except Exception:  # noqa: BLE001
        return []


def with_running_copy(places, exe_path):
    """The log places, plus each one moved onto the running program's own folder: a game started from a numbered test
    copy (The Darkness build-test-b084) writes its log there, not in the installed copy the places name (F-360,
    2026-12-11: "LOG FAIL" while the game was logging fine). The tail of each place (its last one to three parts:
    `logs/darknessrecomp_*.log`) is looked for beside the program."""
    run_dir = os.path.dirname(exe_path or "")
    if not run_dir:
        return list(places)
    out = list(places)
    for g in places:
        parts = g.replace("\\", "/").split("/")
        for k in (1, 2, 3):
            if len(parts) > k:
                cand = "/".join([run_dir.replace("\\", "/")] + parts[-k:])
                if cand not in out:
                    out.append(cand)
    return out


def exe_of(pids):
    try:
        import psutil
        for p in pids:
            try:
                return psutil.Process(p).exe()
            except Exception:  # noqa: BLE001
                continue
    except ImportError:
        pass
    return ""


def log_written(places, since):
    import gd
    for g in places:
        for f in gd.expand(g):
            try:
                if os.path.getmtime(f) >= since - 2:
                    return True
            except OSError:
                pass
    return False


def dialogs_of(pids):
    """visible Windows dialog boxes (#32770) of the game's processes: [(pid, title, text)]"""
    if os.name != "nt":
        return []
    import ctypes
    import ctypes.wintypes as W
    u = ctypes.windll.user32
    found = []

    def text_of(h):
        buf = ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(h, buf, 512)
        return buf.value

    def cls_of(h):
        buf = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(h, buf, 64)
        return buf.value

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def top(h, _):
        if u.IsWindowVisible(h) and cls_of(h) == DIALOG_CLASS:
            p = W.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value in pids:
                parts = []

                @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
                def child(c, _):
                    if cls_of(c) == "Static" and text_of(c).strip():
                        parts.append(text_of(c).strip())
                    return True
                u.EnumChildWindows(h, child, 0)
                found.append((p.value, text_of(h), " ".join(parts)[:300]))
        return True
    u.EnumWindows(top, 0)
    return found


def crash_reporter(pids):
    import psutil
    out = []
    for p in psutil.process_iter(["name", "cmdline"]):
        if (p.info.get("name") or "").lower() == "werfault.exe":
            cmd = " ".join(p.info.get("cmdline") or [])
            for pid in pids:
                if "-p %d" % pid in cmd:
                    out.append((pid, "Windows crash reporter", "the game crashed and Windows is reporting it"))
    return out


def cpu_seconds(pids):
    """the game's CPU time so far (user + system), or None"""
    try:
        import psutil
        t = 0.0
        for p in pids:
            c = psutil.Process(p).cpu_times()
            t += c.user + c.system
        return t
    except Exception:  # noqa: BLE001
        return None


def has_window(pids):
    """True when the game shows a window, False when it has none, None when it cannot be read"""
    try:
        import collector
        return any(collector.window_state(pid)[2] for pid in pids)
    except Exception:  # noqa: BLE001
        return None


def hung_now(pids):
    try:
        import collector
        for pid in pids:
            _, answering, _ = collector.window_state(pid)
            if answering == "0":
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def heat_now(card):
    """the parts of this PC that sat at their heat limit for the last two minutes, or None (nothing to read, or off)"""
    try:
        import strain
        return strain.live(gpu_limit=(card or {}).get("gpu_limit_c") or None) if strain.is_on() else None
    except Exception:  # noqa: BLE001
        return None


def stamp():
    return time.strftime("%H:%M:%S")


def emit(line):
    print("LIVE %s %s" % (stamp(), line), flush=True)


def watch(project, pid=None, exe="", wait_s=FIRST_WAIT_S, every_s=CHECK_EVERY_S):
    try:
        import features
        if not features.is_on("livecheck"):
            print("livecheck is switched off (features.py on livecheck)")
            return 0
    except Exception:  # noqa: BLE001
        pass
    armed = time.time()
    pids = [pid] if pid else []
    older = False
    while not pids and time.time() - armed < wait_s:
        pids = find_game(project, exe, armed)
        if not pids and time.time() - armed >= ADOPT_AFTER_S:
            pids = find_game(project, exe, armed, older_too=True)
            older = bool(pids)
        if not pids:
            time.sleep(1)
    if not pids:
        emit("ARMED FAIL: no process of %s within %d s (did it start? give --exe <program name> if it runs from "
             "outside its game folder)" % (project, wait_s))
        return 1
    places = with_running_copy(log_places(project), exe_of(pids))
    started = armed
    if older:
        try:
            import psutil
            started = min(psutil.Process(p).create_time() for p in pids if psutil.pid_exists(p))
        except Exception:  # noqa: BLE001
            pass
    emit("ARMED ok: game pid %d%s%s, watching the rider, the Collector and %s" % (
        pids[0], " (+%d more)" % (len(pids) - 1) if len(pids) > 1 else "",
        " (already running since %s)" % time.strftime("%H:%M:%S", time.localtime(started)) if older else "",
        ("%d log place(s)" % len(places)) if places else "no log places (Gold Digger has no SOURCES for %s here)"
        % project))
    state = new_state()
    player_cfg, player_at = None, 0        # 0.133.0: the game's player.json, and how far its log has been read
    try:
        import player_signs
        player_cfg = player_signs.find(project=project)
        if player_cfg:
            player_at = player_signs.read(player_cfg)["size"]     # only what is written from now on counts
            emit("PLAYER ok: watching the player's health (%s)" % os.path.basename(player_signs.log_path(player_cfg)))
            # F-686: armed again on a game that is in play already, it called the game stuck: the "in play" line stood in
            # the log before this watch began
            line = player_signs.ready_before(player_cfg, player_at) if older else ""
            if line:
                state["ready"] = True
                emit('READY ok: the game was in play already (its log: "%s")' % line[-90:])
    except Exception:  # noqa: BLE001
        player_cfg = None
    heat_next = started + 120              # its first look: once the last two minutes are all this run's
    gone_at = None
    cpu_was = None       # 0.134.0: the game's CPU time at the last look (working = it moved)
    seen = None          # the folder name of the last card seen: when it leaves the waiting list, it was filed
    while True:
        now = time.time()
        live = alive(pids)
        pids = sorted(set(pids) | set(find_game(project, exe, armed))) if live else pids
        card = collector_card(pids, project, started)
        if card:
            seen = card.get("_folder") or seen
        elif seen:
            card = filed_card(seen) or {"ended": "filed", "seconds": round(now - started), "logs": None, "filed": True}
        obs = {"started": started, "alive": bool(live), "rider_ok": rider_ok(), "collector_ok": card is not None,
               "log_ok": log_written(places, started) if places else None,
               "dialogs": (dialogs_of(set(live)) + crash_reporter(live)) if live else [],
               "hung": hung_now(live) if live else False, "ended": None,
               "has_window": has_window(live) if live else None,
               "quit_asked": quit_asked(project, started)}
        cpu = cpu_seconds(live) if live else None
        obs["busy"] = cpu is not None and cpu_was is not None and cpu - cpu_was >= BUSY_CPU_S
        cpu_was = cpu
        if live and now >= heat_next:
            heat_next = now + HEAT_EVERY_S
            obs["heat"] = heat_now(card)
        if player_cfg and live:
            try:
                sign = player_signs.read(player_cfg, player_at)
                if sign["size"] < player_at:           # the log started again (a relaunch): read it from its top
                    sign = player_signs.read(player_cfg, 0)
                player_at = sign["size"]
                if sign["line"]:
                    obs["player"] = sign
                if sign.get("ready") is not None:      # F-361: the game's own "in play" line
                    obs["ready"], obs["ready_line"] = sign["ready"] or state["ready"], sign.get("ready_line", "")
                    obs["ready_within_s"] = float(player_cfg.get("ready_within_s") or READY_WITHIN_S)
            except Exception:  # noqa: BLE001
                pass
        if not live:
            gone_at = gone_at or now
            if (card and (card.get("end") or card.get("filed"))) or now - gone_at >= END_WAIT_S:
                obs["ended"] = card or {"ended": "ended (no Collector card)", "seconds": round(now - started)}
        for line in step(state, obs, now):
            emit(line)
        if state["done"]:
            return 0
        time.sleep(every_s)


def wait_ready(project, timeout_s=None, whole=False, every_s=2.0):
    """F-361: wait until the game's own "in play" line (player.json "ready") is written, then exit 0; exit 1 when it
    does not come in time (its ready_within_s, or --timeout), 2 when the game has no "ready" line. For a start script
    that opens windows of its own: run this in the background and go on when it ends, never on the script's end."""
    import player_signs
    cfg = player_signs.find(project=project)
    if not cfg or not cfg.get("ready"):
        # F-818 (0.146.2): "nothing to wait for" read as "go on", and a session went on before the game was up. It
        # cannot tell, and says how to wait instead and where the ready sign would go.
        where = ("its player.json (%s) has no \"ready\" line" % tilde(cfg["_file"]) if cfg and cfg.get("_file")
                 else "it has no player.json in its routes folder")
        print("WAIT-READY CANNOT TELL: %s: %s, so this did NOT wait and the game may not be up yet. Wait by another sign: "
              "the live checker's READY or ENGAGED line, or State-o-matiC's verdict (python \"%s\" watch) until it says "
              "gameplay or menu. To make this work next time, add a \"ready\" line (a piece of the game's own log line "
              "that only comes once it is in play) to that player.json."
              % (project, where, os.path.join(os.path.dirname(os.path.abspath(__file__)), "menu-o-matic", "state_o_matic.py").replace("\\", "/")))
        return 2
    limit = float(timeout_s or cfg.get("ready_within_s") or READY_WITHIN_S)
    start = 0 if whole else player_signs.read(cfg)["size"]
    t0 = time.time()
    while time.time() - t0 < limit:
        sign = player_signs.read(cfg, start)
        if sign["size"] < start:
            start = 0
            continue
        if sign.get("ready"):
            print("READY: %s is in play after %d s (its log: \"%s\")" % (project, time.time() - t0,
                                                                         sign.get("ready_line", "")[-90:]))
            return 0
        time.sleep(every_s)
    print("STUCK: %s is not in play after %d s: look at the game (a box, a menu, a shader compile?)" % (project, limit))
    return 1


def tilde(path):
    home = os.path.expanduser("~")
    return ("~" + path[len(home):] if os.path.normcase(path).startswith(os.path.normcase(home)) else path).replace("\\", "/")


def quit_file(project):
    return os.path.join(os.environ.get("LANES_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "lanes"),
                        "livecheck", "quit-%s.txt" % "".join(c for c in project if c.isalnum() or c in "-_"))


def quitting(project):
    """F-439 (0.136.3): the session's close step says it asked the game to quit, so a crash on the way out after it
    is reported as a quit. Call it just before the game's own quit (a close script, the window's close, a menu)."""
    path = quit_file(project)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("%.0f\n" % time.time())
    print("livecheck: noted that %s is being asked to quit" % project)
    return 0


def quit_asked(project, started):
    try:
        with open(quit_file(project), encoding="utf-8") as f:
            return float(f.read().strip() or 0) >= started
    except (OSError, ValueError):
        return False


def main(argv):
    if len(argv) >= 2 and argv[0] == "quitting":
        return quitting(argv[1])
    if len(argv) >= 2 and argv[0] == "wait-ready":
        t = argv[argv.index("--timeout") + 1] if "--timeout" in argv else None
        return wait_ready(argv[1], float(t) if t else None, whole="--whole" in argv)
    if len(argv) < 2 or argv[0] != "watch":
        print(__doc__)
        return 0 if not argv or argv[0] in ("-h", "--help") else 2

    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default
    try:
        sys.stdout.reconfigure(line_buffering=True, errors="replace")
    except (AttributeError, ValueError):
        pass
    return watch(argv[1], pid=int(opt("--pid")) if opt("--pid") else None, exe=opt("--exe", ""),
                 wait_s=float(opt("--wait", FIRST_WAIT_S)), every_s=float(opt("--every", CHECK_EVERY_S)))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
