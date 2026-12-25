"""vb_install - install or update the VR Bench layer from its public GitHub releases (TefMeister/vr-bench).

The same shape as hand-freeze.py: ask GitHub's API for the newest release (no sign-in), download its zip into a fresh
temporary folder, unzip it, run the zip's own install.ps1 (which copies the layer to %LOCALAPPDATA%\\Programs\\VRBench
and writes its manifests), note the release beside it, and tell the board (installed.py) so the other PC knows.
Installing registers NOTHING with OpenXR: `vrbench.py start` does that per run, for the game's bitness only.
It refuses while a run is on, because Windows will not replace a layer a game has loaded.

Tests set LANES_VRBENCH_LAYER_DIR (the install folder) and LANES_VRBENCH_RELEASE (a JSON file standing in for
GitHub's answer); then the files are copied instead of running PowerShell.
"""
import json
import os
import shutil
import sys
import tempfile
import zipfile

import vb_layer
import vb_settings as S
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import hidden  # noqa: E402  the one way Lanes starts a program: never a black window (0.125.1)
import safe_get  # noqa: E402  the one door every download goes through (0.140.0)

REPO = "TefMeister/vr-bench"
MARKER = "lanes-release.txt"
INSTALLED_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installed.py")


def installed_tag():
    """None = not installed; "" = installed, but not by this tool (release unknown)"""
    if not os.path.isfile(os.path.join(S.LAYER_DIR, S.LAYER_DLL64)) and \
            not os.path.isfile(os.path.join(S.LAYER_DIR, S.LAYER_DLL32)):
        return None
    try:
        with open(os.path.join(S.LAYER_DIR, MARKER), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def latest_release():
    fake = os.environ.get("LANES_VRBENCH_RELEASE")
    if fake:
        with open(fake, encoding="utf-8") as f:
            return json.load(f)
    rel = safe_get.release(REPO)                     # the newest release on our list (0.140.0)
    if not rel:
        raise RuntimeError("its release could not be read")
    return rel


def status():
    have = installed_tag()
    if os.environ.get("LANES_OPENXRSIM_OFFLINE") or os.environ.get("LANES_VRBENCH_OFFLINE"):   # start-up checks
        return {"installed": have is not None, "release": have or None, "latest_release": None, "newer": False,
                "error": None}
    rel = None
    try:
        rel = latest_release()
        latest, err = rel.get("tag_name", ""), None
    except Exception as e:   # network down, rate limit: say so, never guess
        latest, err = "", str(e)
    if have == "" and latest:   # 0.126.0 (issue #10): installed from its own page: judged by the layer's date
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import release_date
        dll = os.path.join(S.LAYER_DIR, S.LAYER_DLL64)
        if not os.path.isfile(dll):
            dll = os.path.join(S.LAYER_DIR, S.LAYER_DLL32)
        have = release_date.judge(S.LAYER_DIR, dll, rel, MARKER)
    return {"installed": have is not None, "release": have or None, "latest_release": latest or None,
            "newer": bool(latest) and have is not None and safe_get.is_newer(latest, have), "error": err}


def _unzip(zpath, out_dir):
    with zipfile.ZipFile(zpath) as z:
        for m in z.infolist():
            name = m.filename.replace("\\", "/")   # a zip made on Windows may use its separators
            if name.endswith("/") or ".." in name.split("/"):
                continue
            dest = os.path.join(out_dir, *name.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(m) as i, open(dest, "wb") as o:
                o.write(i.read())


def install():
    testing = bool(os.environ.get("LANES_VRBENCH_RELEASE"))
    if sys.platform != "win32" and not testing:
        print("VR Bench is for Windows; nothing to do here.")
        return 2
    if vb_layer.registered():
        print("A VR Bench run is on (the layer is in the OpenXR list): stop it first with `vrbench.py stop`, "
              "close the game, then run this again.")
        return 1
    try:
        rel = latest_release()
    except Exception as e:
        print(f"Could not reach GitHub: {e}")
        return 1
    tag = rel.get("tag_name", "")
    zips = [a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".zip")]
    if not zips:
        print(f"The newest VR Bench release ({tag}) has no zip to install.")
        return 1
    work = tempfile.mkdtemp(prefix="vrbench-")
    try:
        try:
            zpath = safe_get.take(REPO, zips[0]["name"], work, rel)
        except (RuntimeError, OSError) as e:       # Refused is one: which check said no, in plain words
            print(e)
            return 1
        out_dir = os.path.join(work, "unzipped")
        _unzip(zpath, out_dir)
        scripts = [os.path.join(d, "install.ps1") for d, _, fs in os.walk(out_dir) if "install.ps1" in fs]
        if not scripts:
            print("The release zip has no install.ps1; nothing was installed.")
            return 1
        folder = os.path.dirname(scripts[0])
        if testing:   # copy instead of running PowerShell
            os.makedirs(S.LAYER_DIR, exist_ok=True)
            for f in os.listdir(folder):
                shutil.copyfile(os.path.join(folder, f), os.path.join(S.LAYER_DIR, f))
        else:
            r = hidden.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", scripts[0],
                                "-From", folder], capture_output=True, text=True)
            if r.returncode != 0 or installed_tag() is None:
                print("The installer did not finish:\n" + (r.stderr or r.stdout).strip())
                return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    with open(os.path.join(S.LAYER_DIR, MARKER), "w", encoding="utf-8") as f:
        f.write(tag + "\n")
    print(f"VR Bench {tag} installed. Nothing is switched on: `vrbench.py start <game>` does that for one run.")
    if not testing or os.environ.get("LANES_BOARD"):   # tell the other PCs: a note on the board
        hidden.run([sys.executable, INSTALLED_PY, "record", "VR Bench", tag])
    return 0


def uninstall():
    if vb_layer.registered():
        print("A VR Bench run is on: stop it first with `vrbench.py stop`.")
        return 1
    vb_layer.stop()
    if os.path.isdir(S.LAYER_DIR):
        shutil.rmtree(S.LAYER_DIR)
    print("VR Bench layer removed. Its runs and pictures stay where they are.")
    return 0
