#!/usr/bin/env python3
"""safe_page.py - the page anybody can read: what Lanes downloads, in which version, and what was done to check it (2026-12-26).

Asked for by the maintainer, 2026-12-26: "make the user experience free of, or at least minimize the worry that they
might be downloading something harmful". The page (DOWNLOADS.md, beside the plugin's README) is made from the list of
tried downloads (known-good.json) and never written by hand, so it cannot say more than was done.

    python safe_page.py write      make the page again from the list
    python safe_page.py check      exit 1 when the page is not what the list says, or a download has no plain words
                                   for what it is for (release.sh asks; a new download needs its line in FOR below)
    python safe_page.py show       print it

What a line can say comes from the list alone: the version or fingerprint it is locked to, the day it was listed, how
it was tried, and, once they exist, the Sandbox run (`sandbox`) and the many-scanner answer (`scanners`). A check that
was not done reads "not yet", never a blank that could pass for fine.
"""
import os
import sys
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import safe_list as L  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(os.path.dirname(HERE), "DOWNLOADS.md")
GH, HF = "https://github.com/", "https://huggingface.co/"
FOR_MAX = 150                   # letters of "what it is for" in a row of the table
FLAGGED_AT = 1                  # this many scanners naming a file puts it under "flagged" on the page

# Plain words for what a download is for, where our own catalogues (outside.py, ours.py) have none. Keyed by the
# list's `source`. `check` fails for a download with no words, so a new entry cannot reach the page nameless.
FOR = {
    "elliotttate/uevr-mcp": "lets Claude read and steer a running Unreal Engine game through UEVR",
    "elliotttate/OpenXR-Simulator": "a pretend VR headset, so a VR mod can be tried with no headset on",
    "webhead2oo9/OpenXR-Simulator": "the original pretend VR headset the one above is built on",
    "dariushoule/x64dbg-skills": "teaches Claude to use the x64dbg debugger",
    "praydog/re-engine-mcp": "lets Claude read a running RE Engine game (the Resident Evil games)",
    "oofz/Ghidrust": "reads a game's program file so Claude can find its way round in it",
    "EasternJournalist/utils3d": "3D helper code the TRELLIS.2 model maker needs",
    "VAST-AI-Research/SkinTokens": "puts bones into a 3D model so it can be animated",
    "comfyanonymous/ComfyUI": "code the TRELLIS.2 model maker borrows from ComfyUI",
    "visualbruno/ComfyUI-Trellis2": "TRELLIS.2 made to run on Windows",
    "mcp-for-blender": "lets Claude work in Blender",
    "GitHub.cli": "GitHub's own program for saving work to GitHub",
    "astral-sh.uv": "installs Python parts, quickly and exactly as listed",
    "Git.Git": "Git, which keeps every version of the work",
    "7zip.7zip": "7-Zip, opens and makes archives",
    "Rustlang.Rustup": "the Rust compiler's installer, for the tools written in Rust",
    "Kitware.CMake": "CMake, prepares C++ code for building",
    "DEVCOM.Lua": "Lua, the script language many mods use",
    "x64dbg.x64dbg": "x64dbg, a debugger: looks into a running game",
    "ViGEm.ViGEmBus": "a Windows driver for a pretend gamepad, so Claude can press a game's buttons",
    "GIMP.GIMP.3": "GIMP, the picture editor",
    "LibreHardwareMonitor/LibreHardwareMonitor": "LibreHardwareMonitor, reads how hot the parts of the PC get; the heat watch uses it",
    "namazso.PawnIO": "PawnIO, a Windows driver signed by Microsoft's process, through which LibreHardwareMonitor asks the processor",
    "beeradmoore.dlss-swapper": "DLSS Swapper, swaps a game's DLSS file for a newer or older one; only when you tick it",
    "BlenderFoundation.Blender": "Blender, the 3D program",
    "Gyan.FFmpeg": "FFmpeg, converts video and sound",
    "MartinStorsjo.LLVM-MinGW.UCRT": "a C++ compiler, builds the mods",
    "Microsoft.PIX": "PIX, Microsoft's tool for looking at what a game draws",
    "OBSProject.OBSStudio": "OBS Studio, records the screen",
    "Python.Python.3.12": "Python 3.12, which the AI makers run on",
    "Comfy.ComfyUI-Desktop": "ComfyUI, the program the picture and sound makers run in",
    "Microsoft.DotNet.SDK.10": "Microsoft's .NET kit, builds some of the helper tools",
    "python-base": "small Python parts Lanes' own tools use (reading programs, pictures, windows)",
    "obsws": "the Python part that talks to OBS Studio",
    "x64dbg-automate": "the Python part that steers the x64dbg debugger",
    "vgamepad": "the Python part for the pretend gamepad",
    "pix-mcp": "Python parts for the PIX connector",
    "nsight-mcp": "Python parts for the Nsight Graphics connector",
    "trellis2": "Python parts for the TRELLIS.2 model maker",
    "animate": "Python parts for the bone and animation maker",
    "voices": "Python parts for the voice makers",
    "code-health": "Python parts for the check of our own code",
    "TefMeister/hand-freeze-vr": "Hand Freeze, our app that holds a VR hand still while its pose is set",
    "TefMeister/vr-bench": "VR Bench, our robot player for VR games",
    "una-dinosauria/cmu-mocap": "free recorded human movements, for animations",
    "MakitaToki/trellis2-blackwell-wheels": "TRELLIS.2 parts rebuilt for GeForce 50-series cards",
    "superpowers@claude-plugins-official": "a Claude Code plugin from Anthropic's own list: working habits for Claude",
    "ZhengPeng7/BiRefNet": "cuts the thing in a picture free of its background",
    "hexgrad/Kokoro-82M": "a voice model: text into speech",
    "ResembleAI/chatterbox": "a voice model: text into speech, in a given voice",
    "visualbruno/TRELLIS.2-4B-FP8": "the TRELLIS.2 model itself, in a smaller form",
    "visualbruno/dinov3-vitl16-pretrain-lvd1689m": "a model TRELLIS.2 uses to look at the picture",
    "microsoft/TRELLIS-image-large": "the TRELLIS 1 model itself; TRELLIS.2 takes some of its files too",
    "IgorAherne/trellis-stable-projectorz": "TRELLIS 1 made to run on Windows: the 3D maker for smaller graphics cards",
    "IgorAherne/flexicubes-stable-projectorz": "a part of TRELLIS 1 that turns its result into a surface",
    "trellis1": "Python parts for the TRELLIS 1 model maker",
    "EasternJournalist/utils3d#trellis1": "small 3D helpers, at the older state TRELLIS 1 needs",
    "facebookresearch/dinov2": "the code of a model TRELLIS 1 uses to look at the picture",
    "VAST-AI/SkinTokens": "the model that puts bones into a 3D model",
    "Qwen/Qwen3-0.6B": "a small language model one of the AI makers is built on",
    "ClarkCheekyKent/CheekyFoveatedDLSS": "Cheeky Foveated DLSS, sharp in the middle and coarser at the edges for "
                                          "Unreal games in VR; a part of it plugs into every VR game on the PC; at your "
                                          "own risk, only when you tick it",
    "tig3rmast3r/OFXR-Bridge": "OFXR-Bridge, frame generation for PC VR; at your own risk, only when you tick it",
    "sdli1995/dlssg_for_sm86": "dlssg_for_sm86, NVIDIA's frame generation on older cards; at your own risk, only "
                               "when you tick it",
}
FOR_URL = (("realesrgan", "Real-ESRGAN, makes a picture larger and sharper"),
           ("geo-11", "geo-11, the stereo 3D driver for Direct3D 11 games; only when you tick it"),
           ("dinov2_vitl14", "the model TRELLIS 1 uses to look at the picture"),
           ("u2net.onnx", "a model that cuts the thing in a picture free of its background, for TRELLIS 1"),
           ("stable-audio", "a model for sound effects from text"),
           ("flux1-schnell", "the FLUX.1 schnell model: pictures from text"))
KIND_WORDS = {"release": "a ready-made file from the maker's GitHub page, locked by fingerprint",
              "git": "source code, locked to one exact state",
              "url": "one file, locked by fingerprint",
              "pip": "Python parts, every one locked by fingerprint",
              "winget": "a program from Windows' own catalogue, locked to this version",
              "hf": "model files, locked to one exact state",
              "uvx": "a Python tool, locked to this version",
              "plugin": "a Claude Code plugin"}
GROUPS = (("tools", "Tools and programs"), ("makers", "The AI makers (pictures, 3D models, voices, sounds), only when you choose them"),
          ("ours", "Our own apps and notes"))


def catalogues():
    """label and plain words from the lists Lanes already shows at setup: {repo in lower case: (label, what)}"""
    found = {}
    for name in ("outside", "ours"):
        try:
            mod = __import__(name)
        except Exception:  # noqa: BLE001  the page is still made, from FOR alone
            continue
        for tool in getattr(mod, "TOOLS", {}).values():
            if tool.get("repo"):
                found[tool["repo"].lower()] = (tool.get("label", ""), tool.get("what", ""))
    return found


def what_for(e, cats):
    src = e["source"]
    if src in FOR:
        return FOR[src]
    if src.lower() in cats:
        label, what = cats[src.lower()]
        short = what.split(";")[0].split(". ")[0].strip()
        words = ("%s: %s" % (label, short)) if short else label
        return words if len(words) <= FOR_MAX else words[:FOR_MAX].rsplit(" ", 1)[0] + " ..."
    for part, words in FOR_URL:
        if part in src.lower():
            return words
    return ""


def name_and_link(e):
    src, kind = e["source"], e["kind"]
    if kind in ("release", "git"):
        return "[%s](%s%s)" % (src, GH, src)
    if kind == "hf":
        return "[%s](%s%s)" % (src, HF, src)
    if kind == "winget":
        return "`%s` (winget)" % src
    if kind == "url":
        return "[%s](%s)" % (src.rsplit("/", 1)[-1], src)
    if kind == "pip":
        return "`%s` ([the exact list](tools/locks/%s))" % (src, e.get("lock", ""))
    return "`%s`" % src


def locked_to(e):
    if e.get("version"):
        return e["version"]
    if e.get("commit"):
        return "state `%s`" % e["commit"][:10]
    if e.get("sha256"):
        return "fingerprint `%s...`" % e["sha256"][:10]
    if e["kind"] == "pip":
        return "%d parts" % len(L.lock_packages(L.lock_file(e))) if os.path.exists(L.lock_file(e)) else "see the list"
    return "as listed"


def sandbox_words(e):
    s = e.get("sandbox") or {}
    if e["kind"] == "url" and e["source"].lower().endswith(L.MODEL_FILES):
        return "not started: an AI model file, looked into for hidden orders instead"
    if e["kind"] in ("hf",) or (e["kind"] == "url" and not L.needs_box(e)):
        return "not needed: only numbers, cannot run"
    if not L.needs_box(e):
        return "not done: built or put together on your PC from locked parts"
    if not L.boxed(e):
        return "NOT YET (a release waits for it)"
    return "%s: %s" % (s["date"], s.get("words", "tried"))


def scanner_words(e):
    s = e.get("scanners")
    if not s:
        return "not asked yet" if (e.get("files") or e.get("sha256")) else "not asked: no single file to ask about"
    named = L.flagged_by(e)
    if len(named) >= FLAGGED_AT:
        return "**%d of %d name it** (%s), asked %s" % (len(named), s.get("of", 0), ", ".join(named), s.get("date", "?"))
    return "none of %d, asked %s" % (s.get("of", 0), s.get("date", "?"))


def flagged(e):
    return len(L.flagged_by(e)) >= FLAGGED_AT


def their_words(e):
    """what the scanners themselves call it, word for word"""
    rows = sorted({n for names in ((e.get("scanners") or {}).get("files") or {}).values() for n in names})
    return "; ".join(rows)


def group_of(e):
    try:
        import safe_hold
        makers = safe_hold.AI_MAKERS
    except Exception:  # noqa: BLE001
        makers = ()
    if e["source"].startswith("TefMeister/"):
        return "ours"
    if e["source"] in makers or e["kind"] == "hf":
        return "makers"
    return "tools"


def cell(text):
    return str(text).replace("|", "/").replace("\n", " ")


def nameless(data=None):
    cats = catalogues()
    return [e["id"] for e in (data or L.load())["entries"] if not what_for(e, cats)]


def build(data=None):
    data = data or L.load()
    cats = catalogues()
    entries = data["entries"]
    out = ["# What Lanes downloads", "",
           "*This page is made from Lanes' own list of tried downloads by a tool (`tools/safe_page.py`), never by hand. "
           "Lanes is made by one person, Tefa, who is not a programmer, together with Claude. We are not a security company.*", "",
           "Lanes never fetches \"the newest\" of anything. Every one of the %d downloads below is locked to the exact version "
           "that was tried, and a different file is refused." % len(entries), "",
           "## What happens to a download before it is installed", "",
           "**On our side, before a version gets on this list:** somebody else's tool is at least 7 days old (most poisoned versions are "
           "caught within a week), it fits the maker's own fingerprint, Windows' virus scanner finds nothing, Claude reads what changed "
           "where there is source to read, and it is tried on our PC. The columns say what else was done to each one.", "",
           "**On your PC, every time:** the download lands in a holding folder where Windows refuses to start any program. "
           "There it is compared with this list, scanned by your own virus scanner, and its maker's signature is checked; Python parts are "
           "also looked up on a public list of known bad packages. Only then do the installs start, from the very files that were "
           "looked at. Anything that fails is removed and you are told why.", "",
           "**Lanes never asks you to switch your virus scanner off or to make an exception for a file.** If your scanner "
           "stops something from this list, it stays stopped.", "",
           "## What none of this can promise", "",
           "- A new, well-hidden attack that waits out the week, behaves while watched and is unknown to every scanner would pass.",
           "- A ready-made program cannot be read line by line. For those there is the maker's name, the scanners and the Sandbox run.",
           "- \"Sandbox\" means the program was started in Windows Sandbox, a throwaway Windows with no internet, and what it did "
           "there was noted. A program can notice that and behave. A tool that needs a game was only installed there, not used.",
           "- You can check all of it yourself: [AUDIT.md](../../AUDIT.md) says how.", ""]
    warn = [e for e in entries if flagged(e)]
    if warn:
        out += ["## Named by some virus scanners", "",
                "We asked about 70 virus scanners about every ready-made file. A few of them name the files below. Every label "
                "they give is a general one (a guess from the file's shape, such as \"MachineLearning\", \"Generic\" or "
                "\"susgen\"), not the name of one particular known virus. Small, new, unsigned programs get these, and tools "
                "that reach into a running game look like cheats to a scanner. It is no proof either way, so here is exactly "
                "who says what.", ""]
        theirs = [e for e in warn if not L.ours(e)]
        mine = [e for e in warn if L.ours(e)]
        if theirs:
            out += ["**Other people's tools. These never install by themselves:** setup lists them at the very end, with these "
                    "words, and each goes in only on your own yes.", ""]
            out += ["- **%s** %s %s: %s. %s" % (e["id"], e["source"], e.get("version", ""), their_words(e), cell(e.get("flag_note", "")))
                    for e in theirs]
            out.append("")
        if mine:
            out += ["**Our own apps. These install as usual:** we wrote them, their source is public in the repositories "
                    "named, and the download is built from it. We do not pay for a maker's certificate, which is what would "
                    "quieten these guesses.", ""]
            out += ["- **%s** %s %s: %s" % (e["id"], e["source"], e.get("version", ""), their_words(e)) for e in mine]
            out.append("")
    for key, title in GROUPS:
        rows = [e for e in entries if group_of(e) == key]
        if not rows:
            continue
        out += ["## %s" % title, "",
                "| No. | What | What it is for | Locked to | On the list since | How we tried it | Sandbox | Many scanners |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for e in rows:
            out.append("| %s |" % " | ".join(cell(x) for x in (
                e["id"], name_and_link(e), what_for(e, cats) or "?", locked_to(e), e.get("listed", "?"), e.get("tried", "?"),
                sandbox_words(e), scanner_words(e))))
        out.append("")
    out += ["## What the words mean", ""]
    out += ["- **%s:** %s." % (k, v) for k, v in KIND_WORDS.items() if any(e["kind"] == k for e in entries)]
    out += ["- **Many scanners:** the file's fingerprint (never the file) asked at VirusTotal, which holds the answers of about 70 "
            "virus scanners.", "",
            "Found something wrong, or a tool that should not be here? Open an issue on this repository."]
    return "\n".join(out) + "\n"


def main(a):
    what = a[0] if a else "check"
    if what == "show":
        sys.stdout.write(build())
        return 0
    if what == "write":
        missing = nameless()
        if missing:
            print("no plain words yet for: %s (add a line to FOR in safe_page.py)" % ", ".join(missing))
            return 1
        with open(PAGE, "w", encoding="utf-8", newline="\n") as f:
            f.write(build())
        print("the page is written: %d downloads" % len(L.load()["entries"]))
        return 0
    if what == "check":
        missing = nameless()
        if missing:
            print("no plain words for: %s" % ", ".join(missing))
            return 1
        try:
            with open(PAGE, encoding="utf-8") as f:
                same = f.read() == build()
        except OSError:
            same = False
        print("the page fits the list" if same else "the page is not what the list says: python safe_page.py write")
        return 0 if same else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
