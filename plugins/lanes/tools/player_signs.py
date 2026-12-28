#!/usr/bin/env python3
"""player_signs.py - is the player alive? Read from a line the game or its mod writes into a log (0.133.0).

Why: Tefa, 2026-12-10: "keep an eye on James health or there has to be some indicator that tells you when player
dies, otherwise a lot of time and usage gets wasted". In Silent Hill 2 the player was killed during a long still
measurement; ten seconds later State-o-matiC said "menu or loading screen" and the live checker said nothing, while
the mod's own log had `watch: health 0 (was 10)`. A picture cannot tell a death screen from a menu in every game; a
log line can.

A game says how in ONE small file in its routes folder, `routes/<game>/player.json`:

    {"project": "silent-hill-2-remake-vr",          the Lanes project (the live checker finds the file by it)
     "window": "SILENT HILL 2",                      part of the window title (State-o-matiC finds the file by it)
     "log": "%APPDATA%/UnrealVRMod/SHProto-Win64-Shipping/log.txt",    environment names and ~ are filled in
     "health": "watch: health (\\d+) \\(was (\\d+)\\)",   a line with the health now (group 1) [and before (group 2)]
     "died": "optional: a line that means the player died",
     "alive": "optional: a line that means the player is back (a load, a respawn)",
     "paused": "optional: a line that means the game is paused or a menu is up (0.136.0)",
     "resumed": "optional: a line that means it is back in play",
     "ready": "optional: a line that means the game is IN PLAY (0.135.14, F-361): the live checker says READY",
     "ready_within_s": 300}                         optional: not in play this long after the launch = STUCK

    python player_signs.py show <project or game folder name>      what the log says right now, one JSON line

`read()` looks at the END of the log (the last TAIL_BYTES) and reports the newest sign: health, died or not, the
line itself. Used by tools/livecheck.py (a PLAYER line the moment health drops or the player dies) and by
State-o-matiC (the verdict "died"). Reads only; no game is touched.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TAIL_BYTES = 400_000        # how much of the log's end is read (a long run's log can be tens of MB)
FILE_NAME = "player.json"


def routes_folders():
    """the routes folder of lanes.conf (`routes = <folder>`) and the copies State-o-matiC also looks at"""
    try:
        sys.path.insert(0, os.path.join(HERE, "menu-o-matic"))
        import state_o_matic as S
        root = S.routes_folder()
        return list(S.routes_copies(root)) if root and os.path.isdir(root) else []
    except Exception:  # noqa: BLE001
        return []


def find(project=None, window=None, game=None, folders=None):
    """the newest player.json that names this project, this window, or sits in this game's folder; or None"""
    found = []
    want_w = (window or "").lower()
    for folder in (folders if folders is not None else routes_folders()):
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            p = os.path.join(folder, name, FILE_NAME)
            if not os.path.isfile(p):
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    cfg = json.load(f)
            except (OSError, ValueError):
                continue
            w = (cfg.get("window") or "").lower()
            if (game and name == game) or (project and cfg.get("project") == project) or (
                    want_w and w and (w in want_w or want_w in w)):
                cfg["_file"] = p
                found.append((os.path.getmtime(p), p, cfg))
    return max(found, key=lambda x: x[:2])[2] if found else None


def log_path(cfg):
    return os.path.normpath(os.path.expanduser(os.path.expandvars(cfg.get("log", ""))))


def tail(path, start=0):
    """the log's text from `start` (or its last TAIL_BYTES when that is less), and the file's size"""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(start if start <= size else 0, size - TAIL_BYTES, 0))
            return f.read().decode("utf-8", errors="replace"), size
    except OSError:
        return "", 0


def judge(cfg, text):
    """The newest sign in this text: {"health": N or None, "before": M or None, "died": bool, "line": str,
    "paused": True / False / None, "paused_line": str}.
    Died = the newest health line reads 0, or a `died` line came after the last health above 0 and no `alive` line
    came after it. No sign at all: health None, died False.
    Paused (0.136.0) = the newest of the `paused` / `resumed` lines is a `paused` one; None when neither is in the
    text (so a game whose mod repeats the sign every few seconds is the only kind that is never None for long).
    Why: Silent Hill 2, 2026-12-10: a timing tool's own Enter opened the pause menu and five minutes of frame times
    were taken of a paused game; Tefa: "State-o-matic is for this sort of things exactly!"."""
    out = {"health": None, "before": None, "died": False, "line": "", "paused": None, "paused_line": "",
           "ready": None, "ready_line": ""}
    pats = {k: re.compile(cfg[k]) for k in ("health", "died", "alive", "paused", "resumed", "ready") if cfg.get(k)}
    if "ready" in pats:
        out["ready"] = False
    for line in text.splitlines():
        if "ready" in pats and not out["ready"] and pats["ready"].search(line):
            out["ready"], out["ready_line"] = True, line.strip()
        if "paused" in pats and pats["paused"].search(line):
            out["paused"], out["paused_line"] = True, line.strip()
        elif "resumed" in pats and pats["resumed"].search(line):
            out["paused"], out["paused_line"] = False, line.strip()
        m = pats["health"].search(line) if "health" in pats else None
        if m:
            try:
                out["health"] = int(float(m.group(1)))
                out["before"] = int(float(m.group(2))) if m.lastindex and m.lastindex >= 2 else out["before"]
            except (ValueError, IndexError):
                continue
            out["died"] = out["health"] <= 0
            out["line"] = line.strip()
            continue
        if "died" in pats and pats["died"].search(line):
            out["died"], out["line"] = True, line.strip()
        elif "alive" in pats and pats["alive"].search(line):
            out["died"], out["line"] = False, line.strip()
    return out


def read(cfg, start=0):
    """judge() over the log's end; also the log's size (pass it back as `start` to read only what came since)"""
    text, size = tail(log_path(cfg), start)
    sign = judge(cfg, text)
    sign["size"] = size
    return sign


def ready_before(cfg, end=None):
    """the first "in play" line of this log up to byte `end`, or "" (F-686); read line by line, a log can be big"""
    if not cfg.get("ready"):
        return ""
    want, at = re.compile(cfg["ready"]), 0
    try:
        with open(log_path(cfg), "rb") as f:
            for raw in f:
                at += len(raw)
                if end is not None and at > end:
                    break
                line = raw.decode("utf-8", errors="replace")
                if want.search(line):
                    return line.strip()
    except OSError:
        pass
    return ""


def main(argv):
    if len(argv) == 2 and argv[0] == "show":
        cfg = find(project=argv[1]) or find(game=argv[1])
        if not cfg:
            print(json.dumps({"error": "no %s names '%s' in the routes folder" % (FILE_NAME, argv[1])}))
            return 1
        sign = read(cfg)
        sign["file"] = cfg["_file"]
        print(json.dumps(sign))
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
