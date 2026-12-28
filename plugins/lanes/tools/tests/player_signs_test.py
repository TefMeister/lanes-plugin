"""player_signs_test.py - tools/player_signs.py (0.133.0): the player's health and death read from a log's lines.

The lines are the real ones of 2026-12-10 (Silent Hill 2, the mod's own log), when the player was killed during a
measurement and nothing said so. Run: python player_signs_test.py   (exit 0 = all passed)
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import player_signs as P  # noqa: E402

fails = 0


def check(what, ok):
    global fails
    fails += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + what)


CFG = {"project": "silent-hill-2-remake-vr", "window": "SILENT HILL 2",
       "health": r"watch: health (\d+) \(was (\d+)\)"}
START = "[2026-12-10 11:09:49.669] [UnrealVR] [info] [Plugin] [sh2vr] watch: health 100 (was 0)\n"
HITS = ("[2026-12-10 11:13:30.036] [UnrealVR] [info] [Plugin] [sh2vr] watch: health 82 (was 100)\n"
        "[2026-12-10 11:13:34.151] [UnrealVR] [info] [Plugin] [sh2vr] watch: health 64 (was 82)\n"
        "[2026-12-10 11:13:35.000] [UnrealVR] [info] [Plugin] [sh2vr] alive: frame 88397, 14.2 ms avg\n")
DEATH = "[2026-12-10 11:13:53.799] [UnrealVR] [info] [Plugin] [sh2vr] watch: health 0 (was 10): badly hurt\n"

s = P.judge(CFG, "nothing about the player here\n")
check("a log with no sign: health unknown, not died, no line", s["health"] is None and not s["died"] and s["line"] == "")
s = P.judge(CFG, START)
check("the first line of a run: health 100, alive", s["health"] == 100 and s["before"] == 0 and not s["died"])
s = P.judge(CFG, START + HITS)
check("two hits: the newest health wins, with what it was before", s["health"] == 64 and s["before"] == 82 and not s["died"])
s = P.judge(CFG, START + HITS + DEATH)
check("health 0 is died, and the line is kept", s["died"] and s["health"] == 0 and "health 0" in s["line"])
s = P.judge(CFG, START + HITS + DEATH + START)
check("a new life after it (a load): alive again", not s["died"] and s["health"] == 100)
s = P.judge(dict(CFG, died="GAME OVER", alive="checkpoint loaded"), START + "x GAME OVER x\n")
check("a `died` line counts without a health of 0", s["died"])
s = P.judge(dict(CFG, died="GAME OVER", alive="checkpoint loaded"), START + "x GAME OVER x\ncheckpoint loaded\n")
check("an `alive` line after it takes the death back", not s["died"])

t = tempfile.mkdtemp(prefix="lanes-player-signs-")
routes = os.path.join(t, "routes")
os.makedirs(os.path.join(routes, "silent-hill-2"))
os.makedirs(os.path.join(routes, "other-game"))
log = os.path.join(t, "log.txt")
with open(os.path.join(routes, "silent-hill-2", "player.json"), "w", encoding="utf-8") as f:
    json.dump(dict(CFG, log=log), f)
with open(os.path.join(routes, "other-game", "player.json"), "w", encoding="utf-8") as f:
    f.write("{ not json")
check("found by project", (P.find(project="silent-hill-2-remake-vr", folders=[routes]) or {}).get("window") == "SILENT HILL 2")
check("found by a window title that holds its name", P.find(window="SILENT HILL 2  ", folders=[routes]) is not None)
check("found by the game's folder name", P.find(game="silent-hill-2", folders=[routes]) is not None)
check("another project, or a broken file: not found, no crash",
      P.find(project="nope", folders=[routes]) is None and P.find(game="other-game", folders=[routes]) is None)
cfg = P.find(project="silent-hill-2-remake-vr", folders=[routes])
with open(log, "w", encoding="utf-8") as f:
    f.write(START + HITS)
first = P.read(cfg)
check("read() gives the newest sign and the log's size", first["health"] == 64 and first["size"] == os.path.getsize(log))
with open(log, "a", encoding="utf-8") as f:
    f.write(DEATH)
later = P.read(cfg, first["size"])
check("read() from that size sees only what came since: the death", later["died"] and later["health"] == 0)
check("nothing new since: no line", P.read(cfg, later["size"])["line"] == "")
check("a missing log: no sign, no crash", P.read(dict(CFG, log=os.path.join(t, "gone.txt")))["health"] is None)

# 0.136.0: paused / resumed (a timing tool's own Enter paused Silent Hill 2 and nobody noticed, 2026-12-10)
PCFG = dict(CFG, paused="alive: .*paused yes|menu layer changed: .*true -> false", resumed="alive: .*paused no|menu layer changed: .*false -> true")
check("no paused line in the text: paused is None, not False", P.judge(PCFG, START)["paused"] is None)
check("a game without the two patterns: None", P.judge(CFG, "alive: frame 1, paused yes\n")["paused"] is None)
check("the newest line says paused", P.judge(PCFG, "alive: frame 1, paused no\nalive: frame 2, paused yes\n")["paused"] is True)
check("the newest line says back in play", P.judge(PCFG, "menu layer changed: follows the head true -> false\nmenu layer changed: follows the head false -> true\n")["paused"] is False)
check("paused does not disturb the health sign", P.judge(PCFG, START + HITS + "alive: frame 2, paused yes\n")["health"] == 64)


# 0.135.14 (F-361): the "ready" line
_cfg = {"ready": "alive: .*pawn yes", "health": "watch: health (\\d+)"}
_s = P.judge(_cfg, "alive: frame 1, pawn none\nalive: frame 9, pawn yes, paused no\n")
check("F-361: the in-play line is found", _s["ready"] is True and "frame 9" in _s["ready_line"])
check("F-361: not in play yet = False", P.judge(_cfg, "alive: frame 1, pawn none\n")["ready"] is False)
check("F-361: no ready line in player.json = None", P.judge({"health": "x (\\d+)"}, "x 5\n")["ready"] is None)
# F-686 (0.143.1): a watch armed again on a game in play finds the line that came before it
with open(log, "w", encoding="utf-8") as f:
    f.write("alive: frame 1, pawn none\nalive: frame 9, pawn yes\n" + "x" * 50 + "\n")
    was = f.tell()
    f.write("alive: frame 99, pawn yes\n")
_cfg["log"] = log
check("F-686: the in-play line before the watch began is found", "frame 9," in P.ready_before(_cfg, was))
check("F-686: none before it, none given", P.ready_before(_cfg, 10) == "" and P.ready_before({"log": log}, was) == ""
      and P.ready_before(dict(_cfg, log=log + ".no"), was) == "")
print("\n%s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
