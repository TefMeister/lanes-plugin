"""offers.py - every offer Lanes makes is made ONCE, on the first setup or on the first update that brings it (0.75.0,
2026-10-17, user-directed: "any offer has to be one time only on both install and also future updates on lanes
plugin").

    python offers.py should <name>            exit 0 and print "offer" when <name> has never been offered on this PC;
                                              exit 3 and say when it was, and the answer, when it has
    python offers.py made <name> <answer>     record that <name> was offered and what the person said (yes / no / ...)
    python offers.py list [--json]            every offer this plugin knows, and whether this PC has had it

Whatever the answer was, a recorded offer is never made again by setup or update. The person can still ask for the
thing by name any time (the command that offers it says how). The record lives in ~/.claude/lanes/offers.json
(LANES_STATE_DIR moves it, for tests).
"""
import json
import os
import sys
from datetime import datetime

HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("LANES_STATE_DIR") or os.path.join(HOME, ".claude", "lanes")
STATE = os.path.join(STATE_DIR, "offers.json")

# name: (version that brought it, what it is, in plain words)
KNOWN = {
    "thanks": ("0.75.0", "star and follow, on GitHub, the people whose tools and findings your work uses"),
    "shortcut": ("0.53.0", "a desktop shortcut named Lanes that opens Claude Code in the plugin's look"),
    "openxr-sim": ("0.73.0", "the OpenXR Simulator, a pretend headset (with VR Bench since 0.74.0)"),
    "begone-record": ("0.76.0", "record the game window by itself whenever BeG0nE logs a headset session, so every "
                      "jitter can be seen frame by frame"),
    "estate": ("0.78.0", "set up a new GitHub account the Lanes way: the board, ideas, staging, builds and session-logs "
               "repos, a copy for each kind of session, and a repo per project with its folders (tools/estate.py)"),
    "unlock-all": ("0.81.0", "look for a developer mode, cheat or file that unlocks every weapon and item before modding "
                   "a game, so nobody has to play through it first (tools/unlock.py)"),
    "remote-control": ("0.87.0", "start every Claude Code session with Remote Control on, so it can be reached from the "
                       "phone app, claude.ai/code or the other PC (tools/remote-control.py)"),
    "video-tidy": ("0.90.0", "take each BeG0nE test video off the PC once nothing needs it; the cut frames and reports "
                   "stay (begone/video_tidy.py)"),
    "outside-tools": ("0.92.0", "other people's tools for flat-to-VR work, each from its maker's GitHub: a headset-view "
                      "recorder, an in-headset frame-rate graph, frame-inspection connectors and more (tools/outside.py)"),
    "ai-makers": ("0.136.0", "free local AI makers on your own graphics card: pictures from text (ComfyUI + FLUX), a "
                  "picture into a 3D model (TRELLIS.2), voices (Kokoro, Chatterbox) and sound effects "
                  "(Stable Audio 3); no sign-in, no credits, nothing refused (tools/makers.py)"),
    "our-tools": ("0.93.0", "our own apps and libraries from TefMeister's GitHub: Window View, Hand Poser, CubeKit, the "
                  "RE toolkit, the game control profiles, the cross-engine library and more (tools/ours.py)"),
    "heat-program": ("0.145.0", "the free program that reads how hot the processor, the memory and the drives get "
                     "(LibreHardwareMonitor), so the heat watch can judge every game run (tools/outside.py get heat_program)"),
    "github-email": ("0.96.0", "keep your e-mail address private on GitHub: two switches on GitHub's e-mail settings page, "
                     "and git set to sign your work with GitHub's private no-reply address"),
    "superpowers": ("0.77.0", "the superpowers skills plugin (obra): ways of working Claude follows, such as planning before "
                    "building, debugging step by step and checking work before calling it done"),
}


def load():
    try:
        with open(STATE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(d):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(d, f, indent=1, sort_keys=True)
    os.replace(tmp, STATE)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    d = load()
    if cmd == "should" and len(rest) == 1:
        rec = d.get(rest[0])
        if rec:
            print(f"already offered on {rec.get('at', '?')[:10]} (answer: {rec.get('answer', '?')}); not offered again")
            return 3
        print("offer")
        return 0
    if cmd == "made" and len(rest) == 2:
        d[rest[0]] = {"answer": rest[1], "at": datetime.now().isoformat(timespec="seconds")}
        save(d)
        print(f"noted: {rest[0]} was offered (answer: {rest[1]}); it will not be offered again")
        return 0
    if cmd == "list":
        rows = [{"name": n, "since": v, "what": w, "offered": n in d,
                 "answer": d.get(n, {}).get("answer"), "at": d.get(n, {}).get("at")}
                for n, (v, w) in KNOWN.items()]
        rows += [{"name": n, "since": None, "what": None, "offered": True, "answer": r.get("answer"), "at": r.get("at")}
                 for n, r in d.items() if n not in KNOWN]
        if "--json" in rest:
            print(json.dumps(rows, indent=1))
        else:
            for r in rows:
                state = f"offered {str(r['at'])[:10]}, answer {r['answer']}" if r["offered"] else "not offered yet"
                print(f"{r['name']:<12} {state}" + (f"  - {r['what']}" if r["what"] else ""))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
