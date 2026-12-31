#!/usr/bin/env python3
"""outside.py - other people's tools that help flat-to-VR work, each an optional download with its link (0.92.0).

The maintainer, 2026-10-27, after a look through elliotttate's GitHub: "just bake anything you think we can use into
Lanes plugin as optional downloads with the links and descriptions and use all of them, as i see it there is no 'too
many tools'". Each tool here is also an extra in features.py (set "outside"), so a PC switches it on or off there;
this file knows how to get it.

    python outside.py list [--json]          every tool: on or off, got or not, the newest release, the link
    python outside.py get <name>|on          download and install one (or every one switched on); safe to re-run
    python outside.py newer                  the tools got here that our list has a newer version of (exit 0 = none)

HOW EACH ONE IS GOT ("kind"), every one through the two download checks (safe_get.py, 0.140.0: exactly the version on
our list of tried downloads, then this PC's own look at it):
  setup   the release's installer, then run (it may ask for admin)
  zip     the release's zip, unpacked into <outside_dir>/<name>
  git     the source at the listed commit, in <outside_dir>/<name>
  mcp     git, then its own Python environment (.venv) from its lock file, then `claude mcp add --scope user`
  link    nothing to download: the link and what to do are printed
  winget  a program from Windows' catalogue (`winget`: its id), at exactly the version on our list, through the
          no-click installer (0.143.0)
  7z      one archive from its maker's own web address (`url`), locked by fingerprint on our list, unpacked into
          <outside_dir>/<name>/<version>; a tool with no GitHub page names its maker's page in `link` (0.143.0)
  "recommended": False keeps a tool out of setup's recommended way: it is got only when its own box is ticked.
  `needs` is what has to be on the PC first (a program from winget, or a download only its maker offers); get says so
  and, for winget ids, installs it.
WHERE: `outside_dir =` in lanes.conf, else ~/Documents/Lanes outside tools. Each folder gets lanes-release.txt.
Tests: LANES_OUTSIDE_DIR, LANES_OUTSIDE_FAKE (a JSON file standing in for the GitHub answers), LANES_CONFIG.
"""
import json
import os
import shutil
import sys
import zipfile
sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # hidden.py sits beside this file
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)
import safe_get  # noqa: E402  the one door every download goes through (0.140.0)

HERE = os.path.dirname(os.path.abspath(__file__))
RUN_TIMEOUT_S = 900
# mcp 2.x renamed FastMCP and both of elliotttate's frame-tool connectors crashed at start ("No module named
# mcp.server.fastmcp", home PC and dev PC, 2026-11-05): their lock files (tools/locks) hold it at 1.x.
GH = "https://github.com/"

# name: what it is. `feature` is its features.py name; `repo` its GitHub home; `asset` the release file to take.
TOOLS = {
    "obs_mirror": {"label": "OpenXR OBS Mirror", "maker": "elliotttate", "repo": "elliotttate/OpenXR-Layer-OBSMirror",
                   "kind": "setup", "asset": "Setup.exe", "needs": ["OBS Studio"],
                   "what": "lets OBS record what the headset is shown, in Direct3D 11 and 12 OpenXR games and SteamVR; "
                           "the BeG0nE recording then films the headset view beside the game window (the Resident Evil "
                           "games included)"},
    "xrfps": {"label": "xrFPS", "maker": "elliotttate", "repo": "elliotttate/xrFPS", "kind": "setup",
              "asset": "Setup.exe",
              "what": "turn a controller upside down in any OpenXR game to see the frame rate and frame times as a "
                      "graph, inside the headset"},
    "openxr_cas": {"label": "OpenXR CAS", "maker": "elliotttate", "repo": "elliotttate/OpenXR-CAS", "kind": "zip",
                   "asset": ".zip", "after": "run Install-Layer.ps1 from its folder as administrator to switch it on",
                   "what": "sharpens the headset picture (AMD's FidelityFX CAS) and adjusts colour in any OpenXR game; "
                           "changes what every test sees, so it is downloaded, not switched on"},
    "pix_mcp": {"label": "PIX MCP", "maker": "elliotttate", "repo": "elliotttate/pix-mcp", "kind": "mcp",
                "mcp": "pix", "exe": "pix-mcp", "needs": ["winget:Microsoft.PIX"], "lock": "pix-mcp",
                "what": "takes apart one captured frame of a Direct3D 12 game, draw by draw, through Microsoft PIX: "
                        "which pass drew what, with which textures and numbers (the RE Engine games are Direct3D 12)"},
    "nsight_mcp": {"label": "Nsight Graphics MCP", "maker": "elliotttate", "repo": "elliotttate/nsight-graphics-mcp",
                   "kind": "mcp", "mcp": "nsight-graphics", "exe": "nsight-graphics-mcp", "lock": "nsight-mcp",
                   "needs": ["NVIDIA Nsight Graphics, from https://developer.nvidia.com/nsight-graphics (an NVIDIA "
                             "graphics card only)"],
                   "what": "the same for NVIDIA's frame tool: capture a frame of a D3D11, D3D12 or Vulkan game and "
                           "read every draw, resource and timing from it"},
    "melon_mcp": {"label": "MelonMCP", "maker": "elliotttate", "repo": "elliotttate/MelonMCP", "kind": "git",
                  "after": "build it with `dotnet build -c Release` when a Unity game with MelonLoader comes along",
                  "what": "a live connection into Unity games through MelonLoader: inspect and change the running "
                          "game, the Unity cousin of the RE Engine and UEVR connectors"},
    "uevr_comfort": {"label": "UEVR cutscene comfort", "maker": "elliotttate",
                     "repo": "elliotttate/uevr-cutscene-comfort", "kind": "git",
                     "after": "build with CMake + Visual Studio 2022 against a UEVR source checkout; copy "
                              "CutsceneComfort.dll into the game's UEVR profile plugins folder",
                     "what": "a UEVR plugin that puts the camera back after a cutscene by itself, and can show "
                             "cutscenes on a still screen in the room, for Unreal games such as Silent Hill 2"},
    "uevr_renderdoc": {"label": "UEVR RenderDoc Capture", "maker": "elliotttate",
                       "repo": "elliotttate/UEVR-RenderDoc-Capture", "kind": "zip", "asset": ".zip",
                       "what": "UEVR with RenderDoc built in: grab one real Direct3D 12 frame, flat or stereo, from an "
                               "Unreal game and open it in RenderDoc"},
    "uevr_6dof_window": {"label": "UEVR 6DOF window", "maker": "elliotttate", "repo": "elliotttate/UEVR-6DOF-Window",
                         "kind": "link",
                         "after": "a whole UEVR fork; build it only if its comfort window is wanted for a game",
                         "what": "a UEVR fork with a comfort mode that shows the game in a stereo window you can lean "
                                 "around, for games that are uncomfortable in full VR"},
    "dlss_swapper": {"label": "DLSS Swapper", "maker": "beeradmoore", "repo": "beeradmoore/dlss-swapper",
                     "kind": "winget", "winget": "beeradmoore.dlss-swapper", "recommended": False,
                     "after": "open DLSS Swapper, pick the game and the DLSS version; it keeps the game's own file "
                              "so the change can be undone there",
                     "what": "swaps the DLSS file a game ships with for a newer or older one from NVIDIA, without "
                             "waiting for the game to update; a newer DLSS can give a sharper, steadier picture at "
                             "the same frame rate (NVIDIA graphics cards). It changes a file in the game's folder, so "
                             "it is installed, never used by Lanes by itself"},
    "heat_program": {"label": "LibreHardwareMonitor", "maker": "LibreHardwareMonitor",
                     "repo": "LibreHardwareMonitor/LibreHardwareMonitor", "kind": "zip",
                     "asset": "LibreHardwareMonitor.zip", "needs": ["winget:namazso.PawnIO"], "local": True,
                     "found_at": "%LOCALAPPDATA%/Microsoft/WinGet/Packages/LibreHardwareMonitor.*/LibreHardwareMonitor.exe",
                     "settings": "heat", "hands": True,
                     "after": "start LibreHardwareMonitor.exe once (Windows asks for a Yes click: only an administrator may read "
                              "these sensors) and tick Options > Run On Windows Startup. From then on it sits small beside the "
                              "clock; writing the temperatures down is switched on already",
                     "what": "the free, open-source program that reads how hot the processor, the memory and the drives get. The "
                             "heat watch needs it to see more than the graphics card. It brings a small Windows driver (PawnIO), "
                             "which is how it may ask the processor"},
    "geo_11": {"label": "geo-11", "maker": "davegl1234 and bo3b", "kind": "7z", "recommended": False,
               "link": "https://helixmod.blogspot.com/2022/06/announcing-new-geo-11-3d-driver.html",
               "url": "https://bo3b.s3.us-east-1.amazonaws.com/geo-11/geo-11_v0.7.15.7z", "version": "v0.7.15",
               "needs": ["winget:7zip.7zip"],
               "after": "nothing is switched on: for one game, copy the contents of x64 (or x32) beside the game's "
                        ".exe and set the output in d3dxdm.ini; its ReadMe says how, and Uninstall.bat there takes "
                        "it out again",
               "what": "the stereo 3D driver for Direct3D 11 games, the successor of 3Dmigoto and the HelixMod "
                       "fixes: it draws the game once per eye, side by side or top and bottom, for 3D screens and "
                       "for a headset through a 3D screen app. It does not make a game VR by itself. Good to know: "
                       "its makers publish no source, no signature and no fingerprint, so what Lanes can promise is "
                       "this: it is the very file their own page linked on the day we looked, and Windows' own "
                       "scanner found nothing in it"},
    # 0.143.0: three more, each "at your own risk" (the maintainer, 2026-12-27): fetched and unpacked, never switched on
    "cheeky_foveated_dlss": {"label": "Cheeky Foveated DLSS", "maker": "ClarkCheekyKent",
                             "repo": "ClarkCheekyKent/CheekyFoveatedDLSS", "kind": "zip",
                             "asset": "UEVR-TEST-SIGNED.zip", "recommended": False,
                             "after": "nothing is switched on. It installs a PC-wide OpenXR layer: run "
                                      "OpenXR/CheekyOpenXRSetup.exe from its folder yourself (Windows asks for a Yes "
                                      "click, for the install and for the uninstall), then copy the plugins and "
                                      "scripts folders into the game's UEVR profile; its page says how",
                             "what": "at your own risk. IT PLUGS INTO EVERY VR GAME ON THE PC, not into one title: a "
                                     "part of it (an OpenXR layer) goes in once for the whole PC, and every VR game "
                                     "that runs through OpenXR loads it from then on. The picture changes only in a "
                                     "game you also copy its plugin into. To take it off every game again: Windows "
                                     "Settings, Apps, Cheeky OpenXR Support. What it does: on an NVIDIA card with DLSS, "
                                     "DLSS draws the middle of each eye's picture sharp and the edges coarser, to "
                                     "win frame rate. This is the build for Unreal games in VR through UEVR; the one "
                                     "for games with DLSS of their own is on its page. Good to know: its files carry "
                                     "the maker's own test certificate, not one Windows knows, and a Windows with "
                                     "strict app control may refuse to start its installer (ours did, in the test "
                                     "Windows). Tried beside our Silent Hill 2 mod: it ran, with no gain there"},
    "ofxr_bridge": {"label": "OFXR-Bridge", "maker": "tig3rmast3r", "repo": "tig3rmast3r/OFXR-Bridge", "kind": "zip",
                    "asset": "-signed.zip", "recommended": False,
                    "after": "nothing is switched on: start OFXRBridgeTray.exe from its folder when you want it; its "
                             "OpenXR layers are there only while it runs and are gone when you close it",
                    "what": "at your own risk. Frame generation for PC VR: the game draws half the frames and the "
                            "bridge makes the ones in between (45 drawn, 90 shown), through OptiScaler's upscalers "
                            "and frame makers. A small program beside the clock, nothing installed PC-wide; its "
                            "program is signed by its maker. Tried beside our Silent Hill 2 mod: it worked"},
    "dlssg_for_sm86": {"label": "dlssg_for_sm86", "maker": "sdli1995", "repo": "sdli1995/dlssg_for_sm86",
                       "kind": "zip", "asset": "-x64.zip", "recommended": False,
                       "after": "nothing is copied into a game: that is your step, per game, as its manual says. "
                                "Single-player games only, never a game with anti-cheat (its maker's own warning)",
                       "what": "at your own risk. NVIDIA's frame generation (DLSS-G) on older graphics cards that do "
                               "not have it (GeForce 20 and 30 series). It works in one game at a time: you put its "
                               "files beside that game's .exe, and no other game is touched. Good to "
                               "know: it is signed only with its maker's own certificate, not one Windows knows, it carries NVIDIA's own DLSS files and closed parts nobody "
                               "can read, so Lanes fetches it from its maker and never hands on a copy; one of 74 "
                               "online scanners gives it a general label, so it comes in only on your own yes. We "
                               "have not used it ourselves (our card has frame generation already). Single-player "
                               "only, never with anti-cheat"},
}


def conf_path():
    return os.environ.get("LANES_CONFIG") or os.path.join(os.path.expanduser("~"), ".claude", "lanes.conf")


def conf_value(key):
    try:
        for line in open(conf_path(), encoding="utf-8"):
            k, _, v = line.partition("=")
            if k.strip() == key:
                return v.split(" #")[0].strip().strip('"')
    except OSError:
        pass
    return None


def root():
    return (os.environ.get("LANES_OUTSIDE_DIR") or conf_value("outside_dir")
            or os.path.join(os.path.expanduser("~"), "Documents", "Lanes outside tools"))


def feature_name(name):
    return "outside_" + name


def link(t):
    """where to read more: the maker's own page when the tool has no GitHub home"""
    return t.get("link") or GH + t["repo"]


def is_on(name):
    sys.path.insert(0, HERE)
    import features
    return features.is_on(feature_name(name))


def latest(repo):
    """the newest release WE TRIED (0.140.0), not whatever the page holds today; None when it cannot be read"""
    fake = os.environ.get("LANES_OUTSIDE_FAKE")
    if fake:
        return json.load(open(fake, encoding="utf-8")).get(repo)
    try:
        return safe_get.release(repo)
    except safe_get.Refused:
        raise
    except Exception:
        return None


def releases(repo):
    """F-495 (0.137.6): the repo's last 30 releases, newest first ([] when GitHub does not answer)."""
    fake = os.environ.get("LANES_OUTSIDE_FAKE")
    if fake:
        return json.load(open(fake, encoding="utf-8")).get(repo + " releases") or []
    try:                # F-652: through the reader that asks with the sign-in once the open door has had enough
        out = safe_get.gh_json(f"{repo}/releases?per_page=30")
        return out if isinstance(out, list) else []
    except Exception:
        return []


def got(name):
    try:
        return open(os.path.join(root(), name, "lanes-release.txt"), encoding="utf-8").read().strip()
    except OSError:
        return None


def mark(name, release):
    d = os.path.join(root(), name)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "lanes-release.txt"), "w", encoding="utf-8").write(release + "\n")


def checked_download(name, repo, rel, pattern):
    """the release file whose name ends with `pattern`, in <root>/<name>/downloads, through both checks; returns its
    path, or raises"""
    pick = next((a["name"] for a in rel.get("assets", []) if a["name"].endswith(pattern)), None)
    if not pick:
        raise RuntimeError(f"release {rel.get('tag_name')} has no file ending {pattern}")
    return safe_get.take(repo, pick, os.path.join(root(), name, "downloads"), rel)


def run(cmd, cwd=None):
    r = hidden.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
    if r.returncode != 0:
        raise RuntimeError(((r.stderr or r.stdout).strip().splitlines() or ["failed"])[-1][:200])
    return r.stdout


def winget_has(wid, version=""):
    """is this catalogue program on the PC (at this version, when one is named)?"""
    fake = os.environ.get("LANES_OUTSIDE_FAKE")
    if fake:
        have = json.load(open(fake, encoding="utf-8")).get("winget:" + wid)
    else:
        listed = hidden.run(["winget", "list", "--id", wid, "-e"], capture_output=True, text=True)
        have = installed_version(listed.stdout or "", wid)
    return bool(have) and (not version or have.lower() == version.lower())


def installed_version(text, wid):
    """the version `winget list` names right after the id (the next column is the newer one on offer, not this one)"""
    words = text.split()
    at = next((i for i, w in enumerate(words) if w.lower() == wid.lower()), None)
    return words[at + 1] if at is not None and at + 1 < len(words) else ""


def winget_install(wid):
    """exactly the version on our list: the no-click installer where it is set up (0.110.0), else winget itself"""
    fake = os.environ.get("LANES_OUTSIDE_FAKE")
    if fake:
        d = json.load(open(fake, encoding="utf-8"))
        if d.get("winget installs", True):                      # tests: False = the install does not take
            d["winget:" + wid] = safe_get.need("winget", wid)["version"]
            json.dump(d, open(fake, "w", encoding="utf-8"))
        return
    quiet = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quiet_install.py")
    if os.name == "nt" and os.path.isfile(quiet):       # no Yes click when its task is set up, and never a wait for ever
        hidden.run([sys.executable, quiet, "run", "winget:" + wid] + (["--upgrade"] if winget_has(wid) else []))
    else:
        run(["winget", "upgrade" if winget_has(wid) else "install", "--id", wid, "-e", "--accept-package-agreements",
             "--accept-source-agreements", "--silent", "--version", safe_get.need("winget", wid)["version"]])


def seven_zip():
    """7-Zip's own program, or None"""
    return shutil.which("7z") or next((p for p in (os.path.join(os.environ.get(v, ""), "7-Zip", "7z.exe")
                                                   for v in ("ProgramFiles", "ProgramFiles(x86)")) if os.path.isfile(p)), None)


def needs(t):
    """install what winget can; say what only its maker offers"""
    notes = []
    for n in t.get("needs", []):
        if n.startswith("winget:"):
            wid = n[len("winget:"):]
            if not winget_has(wid):
                winget_install(wid)
                notes.append(f"installed {wid}")
        else:
            notes.append(f"needs {n}")
    return notes


HEAT_SETTINGS = {          # what the heat program is told before its first start; everything else stays its own default
    "logSensorsMenuItem": "true", "loggingInterval": "1",          # write the temperatures down, every 2 seconds
    # one table a day. Without it the program starts a new one at every hiccup, 1,500 to 4,000 a day on the Build PC. The
    # name is the one version 0.9.6 reads (its MainForm.cs); an older name for it does nothing there.
    "logger.fileRotation": "1",
    "startMinMenuItem": "true", "minTrayMenuItem": "true", "minCloseMenuItem": "true",
    "runWebServerMenuItem": "false"}                               # its web page would answer other PCs too


def heat_settings(folder):
    """0.145.0: logging on before the first start, and the collector told where the tables will be"""
    p = os.path.join(folder, "LibreHardwareMonitor.config")
    if not os.path.isfile(p):
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write('<?xml version="1.0" encoding="utf-8"?>\n<configuration>\n  <appSettings>\n' + "".join(
                '    <add key="%s" value="%s" />\n' % kv for kv in HEAT_SETTINGS.items()) + "  </appSettings>\n</configuration>\n")
    import features
    features.set_conf("temp_log_glob", os.path.join(folder, "LibreHardwareMonitorLog-*.csv"), "where the heat program writes")


HERE_ALREADY = "here already"      # its note when the person has it by another way: never updated or replaced by Lanes


def here_already(t):
    """the program is on this PC by another way (installed from Windows' own catalogue, say)"""
    import glob
    return bool(t.get("found_at")) and bool(glob.glob(os.path.expandvars(t["found_at"])))


def unpack_to(name, tag):
    """where a zip goes: beside the others, or, for a program that writes a lot, on this PC only (Documents may be a folder
    that is copied to the internet)"""
    local = os.environ.get("LOCALAPPDATA")
    if TOOLS[name].get("local") and local and not os.environ.get("LANES_OUTSIDE_DIR"):
        return os.path.join(local, "Lanes outside tools", name, tag)
    return os.path.join(root(), name, tag)


def clone(name, repo):
    d = os.path.join(root(), name, "src")
    return d, safe_get.git_at(repo, d)[:7]


def get(name):
    t = TOOLS[name]
    if here_already(t):
        mark(name, HERE_ALREADY)
        return [f"{t['label']}: on this PC already, nothing downloaded"]
    notes = needs(t)
    kind = t["kind"]
    if kind == "link":
        mark(name, "link only")
        return [f"{t['label']}: {link(t)} ({t.get('after', '')})"] + notes
    if kind == "winget":
        want = safe_get.winget(t["winget"])            # refuses by itself when the listed version turned bad
        if not want:
            raise RuntimeError("it is not on our list of tried downloads")
        if not winget_has(t["winget"], want):
            winget_install(t["winget"])
            if not winget_has(t["winget"], want):
                raise RuntimeError(f"version {want} did not install (Windows may be waiting for a Yes click, or the "
                                   "program is open: close it and try again)")
            notes.append(f"installed {t['winget']} {want}")
        mark(name, want)
    elif kind == "7z":
        f = safe_get.url_file(t["url"], os.path.join(root(), name, "downloads"))
        exe = seven_zip()
        if not exe:
            raise RuntimeError("7-Zip is needed to unpack it and is not on this PC")
        out = os.path.join(root(), name, t["version"])
        run([exe, "x", "-y", "-o" + out, f])
        notes.append(f"unpacked to {out}")
        mark(name, t["version"])
    elif kind in ("setup", "zip"):
        safe_get.need("release", t["repo"], t["label"])
        rel = latest(t["repo"])
        if not rel:
            raise RuntimeError("could not read its release from GitHub")
        f = checked_download(name, t["repo"], rel, t["asset"])
        if kind == "setup":
            hidden.Popen([f])          # the maker's installer: it shows its own steps (and may ask for admin)
            notes.append("its installer is open: click through it")
        else:
            out = unpack_to(name, rel["tag_name"])
            with zipfile.ZipFile(f) as z:
                z.extractall(out)
            if t.get("settings") == "heat":
                heat_settings(out)
            notes.append(f"unpacked to {out}")
        mark(name, rel["tag_name"])
    else:
        d, head = clone(name, t["repo"])
        if kind == "mcp":
            venv = os.path.join(d, ".venv")
            if not os.path.isdir(venv):
                run([sys.executable, "-m", "venv", venv])
            py = os.path.join(venv, "Scripts", "python.exe") if os.name == "nt" else os.path.join(venv, "bin", "python")
            safe_get.pip_venv(py, t["lock"])       # its parts, and what it is built with, at the versions we tried
            run([py, "-m", "pip", "install", "-q", "--no-deps", "--no-build-isolation", "-e", d])
            exe =os.path.join(os.path.dirname(py), t["exe"] + (".exe" if os.name == "nt" else ""))
            listed = hidden.run(["claude", "mcp", "list"], capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
            if f"{t['mcp']}:" not in (listed.stdout or ""):
                run(["claude", "mcp", "add", "--scope", "user", t["mcp"], "--", exe])
                notes.append(f"connector '{t['mcp']}' added: it works after Claude Code restarts")
        mark(name, "git " + head)
    if t.get("after"):
        notes.append(t["after"])
    return [f"{t['label']}: got ({got(name)})"] + notes


def newer():
    out = []
    for name, t in TOOLS.items():
        have = got(name)
        if have == HERE_ALREADY:
            continue
        if have and t["kind"] in ("winget", "7z"):          # the version our list holds, never whatever is newest
            want = safe_get.winget(t["winget"]) if t["kind"] == "winget" else t["version"]
            if want and want != have:
                out.append(f"{t['label']}: {have} -> {want} ({link(t)})")
            continue
        if not have or t["kind"] not in ("setup", "zip"):
            continue
        rel = latest(t["repo"])
        if rel and safe_get.is_newer(rel.get("tag_name"), have):
            out.append(f"{t['label']}: {have} -> {rel['tag_name']} ({GH}{t['repo']}/releases)")
    return out


def rows():
    return [{"name": n, "label": t["label"], "maker": t["maker"], "link": link(t), "what": t["what"],
             "on": is_on(n), "got": got(n)} for n, t in TOOLS.items()]


def main(a):
    cmd = a[0] if a else "list"
    if cmd == "list":
        r = rows()
        if "--json" in a:
            print(json.dumps(r, indent=1))
        else:
            for x in r:
                print(f"{x['name']:17} {'ON ' if x['on'] else 'off'}  {x['got'] or '-':18} {x['label']} by "
                      f"{x['maker']}: {x['link']}")
        return 0
    if cmd == "get" and len(a) > 1:
        names = [n for n in TOOLS if is_on(n)] if a[1] == "on" else [a[1]]
        bad = 0
        for n in names:
            if n not in TOOLS:
                print(f"no outside tool called {n}; known: {', '.join(TOOLS)}")
                return 2
            try:
                print("\n  ".join(get(n)))
            except Exception as e:
                print(f"{TOOLS[n]['label']}: NOT got: {e}")
                bad += 1
        return 1 if bad else 0
    if cmd == "newer":
        n = newer()
        print("\n".join(n) or "every outside tool here is the newest")
        return 1 if n else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):   # a character the console cannot show prints as ? (0.94.2)
        try:
            _stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
