"""ours_test.py - our own apps and libraries as optional downloads (0.93.0), with a made-up release in a temporary
folder: nothing is fetched from the internet and nothing is installed. Exit 0 = pass."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import known_good_stand_in as K  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("  ok    " if ok else "FAIL: ") + what)
    fails += not ok


def main():
    t = tempfile.mkdtemp()
    try:
        os.environ["LANES_OURS_DIR"] = os.path.join(t, "ours")
        os.environ["LANES_OURS_APPS"] = os.path.join(t, "Programs")
        os.environ["LANES_CONFIG"] = os.path.join(t, "lanes.conf")
        os.environ["LANES_STATE_DIR"] = os.path.join(t, "state")
        open(os.environ["LANES_CONFIG"], "w").write("ours_window_view = on\n")
        z = os.path.join(t, "WindowView-v1.2.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("WindowView/install.ps1", "# stand-in")
            f.writestr("WindowView/WindowView.exe", "not really a program")
        good = hashlib.sha256(open(z, "rb").read()).hexdigest()
        sums = os.path.join(t, "SHA256SUMS.txt")
        fake = os.path.join(t, "fake.json")

        def release(tag, digest):
            open(sums, "w").write(f"{digest} *WindowView-v1.2.zip\n")
            K.add(t, "release", "TefMeister/window-view-vr", tag, {"WindowView-v1.2.zip": digest})      # the fingerprint on our list
            json.dump({"TefMeister/window-view-vr": {"tag_name": tag, "assets": [
                {"name": "WindowView-v1.2.zip", "browser_download_url": "file:" + z},
                {"name": "SHA256SUMS.txt", "browser_download_url": "file:" + sums}]}}, open(fake, "w"))
        os.environ["LANES_OURS_FAKE"] = fake
        import ours
        import features
        K.use(t)
        # 2026-11-24: the test installs into a pretend folder, so the real Window View being open (Tefa in the headset)
        # must not stop it; the release's smoke test failed on exactly that
        ours.app_running = lambda exe: False

        release("v1.2", "0" * 64)
        try:
            ours.get("window_view")
            check(False, "an app that is not the file we tried is refused")
        except RuntimeError as e:
            check("not the file we tried" in str(e) and not ours.got("window_view"),
                  "an app that is not the file we tried is refused, and nothing is noted as got")
        release("v1.2", good)
        lines = ours.get("window_view")
        check(ours.got("window_view") == "v1.2" and os.path.isfile(
            os.path.join(t, "Programs", "WindowView", "WindowView.exe")), f"a checked app is installed ({lines[0]})")
        check("LANES_OUTSIDE_DIR" not in os.environ, "the temporary download folder is not left behind as a setting")
        check(ours.newer() == [], "nothing newer when the newest is got")
        release("v1.3", good)
        check(any("v1.2 -> v1.3" in n for n in ours.newer()), "a newer release is named")
        none = ours.get("hand_poser")
        check("no release to download yet" in none[0] and not ours.got("hand_poser"),
              "an app with no release says so and installs nothing")
        check(ours.is_on("window_view") and not ours.is_on("hand_poser"), "each one is its own extra, by lanes.conf")
        f = features.FEATURES.get("ours_cross_engine_library", {})
        check(f.get("link", "").endswith("TefMeister/flat-to-vr-cross-engine-research") and f.get("ask_on_update")
              and f.get("set") == "ours", "its extra links to our GitHub, sits in our set and is asked before it is on")
        check(not any(n in ours.TOOLS for n in ("game_bridge", "out_of_focus", "hand_freeze", "vr_bench")),
              "private apps and the ones with their own installers are not listed twice")
        check(not features.lint(), "the extras list stays complete: " + "; ".join(features.lint()))
    finally:
        shutil.rmtree(t, ignore_errors=True)
    # 0.130.0: `list` judges a by-hand install the way `newer` does
    import ours as _o
    import release_date as _rd
    _name = next(n for n, t in _o.TOOLS.items() if t["kind"] == "app" and t.get("exe"))
    _keep = (_o.latest, _rd.judge)
    try:
        _o.latest = lambda repo: {"tag_name": "v9.9"}
        _rd.judge = lambda folder, prog, rel, marker="": "v9.9"
        check(_o.by_hand_state(_name) == "v9.9", "list: a by-hand app judged to be the newest release shows its tag")
        _rd.judge = lambda folder, prog, rel, marker="": ""
        check(_o.by_hand_state(_name) == "own/older build", "list: a by-hand app that is not the newest release says so")
        # 0.131.0: list and newer use the same words, short enough for list's column
        _keep2 = (_o.installed_by_hand, _o.got)
        try:
            _o.installed_by_hand = lambda n: n == _name
            _o.got = lambda n: None
            state = _o.by_hand_state(_name)
            line = [x for x in _o.newer() if x.startswith(_o.TOOLS[_name]["label"] + ":")]
            check(bool(line) and (": %s -> v9.9" % state) in line[0] and len(state) <= 18,
                  "newer says the same words as list, and they fit list's column (%r / %r)" % (state, line))
        finally:
            _o.installed_by_hand, _o.got = _keep2
    finally:
        _o.latest, _rd.judge = _keep
    # F-495 (0.137.6): an app installed from its own download, older than the newest release, names the release that
    # was out when its file was written (not "release unknown"), and installed.py reads that with no network
    t2 = tempfile.mkdtemp()
    _keep3 = (_o.latest, _o.releases, _o.apps_dir, os.environ.get("LANES_STATE_DIR"), os.environ.get("LANES_OURS_APPS"))
    try:
        os.environ["LANES_STATE_DIR"] = os.path.join(t2, "state")
        os.environ["LANES_OURS_APPS"] = os.path.join(t2, "Programs")
        _t = _o.TOOLS[_name]
        d = os.path.join(t2, "Programs", _t["folder"])
        os.makedirs(d)
        prog = os.path.join(d, _t["exe"])
        open(prog, "w").write("program")
        day = 86400
        import time as _time
        now = _time.time()
        os.utime(prog, (now - 40 * day, now - 40 * day))
        stamp = lambda ago: _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime(now - ago * day))
        rels = [{"tag_name": "v1.17", "published_at": stamp(2)}, {"tag_name": "v1.15", "published_at": stamp(45)},
                {"tag_name": "v1.14", "published_at": stamp(90)}]
        _o.apps_dir = lambda: os.path.join(t2, "Programs")
        _o.latest = lambda repo: rels[0]
        _o.releases = lambda repo: rels
        state = _o.by_hand_state(_name)
        check(state == "v1.15 by date" and len(state) <= 18, "a by-hand app older than the newest names its release by date (%r)" % state)
        import installed as _inst
        finder = _inst.app_found(_t["folder"], _t["exe"])
        check(finder() == "v1.15 by date", "installed.py names it too, with no network (%r)" % finder())
        open(prog, "w").write("a new install")
        check(finder() == "release unknown", "a changed program file is not given the old judgement")
        os.utime(prog, (now - 200 * day, now - 200 * day))
        check(_o.by_hand_state(_name) == "own/older build", "older than every release still says so")
    finally:
        _o.latest, _o.releases, _o.apps_dir = _keep3[:3]
        for k, v in (("LANES_STATE_DIR", _keep3[3]), ("LANES_OURS_APPS", _keep3[4])):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(t2, ignore_errors=True)
    print(f"ours: {'FAIL' if fails else 'all passed'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
