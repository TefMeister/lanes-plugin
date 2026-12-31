"""outside_test.py - other people's tools as optional downloads (0.92.0), with a made-up release in a temporary folder:
nothing is fetched from the internet and nothing is installed. Exit 0 = pass."""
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
        os.environ["LANES_OUTSIDE_DIR"] = os.path.join(t, "tools")
        os.environ["LANES_CONFIG"] = os.path.join(t, "lanes.conf")
        os.environ["LANES_STATE_DIR"] = os.path.join(t, "state")
        open(os.environ["LANES_CONFIG"], "w").write("outside_uevr_renderdoc = on\n")
        z = os.path.join(t, "Thing-v2.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("inside.txt", "hello")
        good = hashlib.sha256(open(z, "rb").read()).hexdigest()
        sums = os.path.join(t, "SHA256SUMS.txt")
        fake = os.path.join(t, "fake.json")

        def release(tag, digest):
            open(sums, "w").write(f"{digest} *Thing-v2.zip\n")
            K.add(t, "release", "elliotttate/UEVR-RenderDoc-Capture", tag, {"Thing-v2.zip": digest})      # the fingerprint on our list
            json.dump({"elliotttate/UEVR-RenderDoc-Capture": {"tag_name": tag, "assets": [
                {"name": "Thing-v2.zip", "browser_download_url": "file:" + z},
                {"name": "SHA256SUMS.txt", "browser_download_url": "file:" + sums}]}}, open(fake, "w"))
        os.environ["LANES_OUTSIDE_FAKE"] = fake
        import outside
        import features
        K.use(t)

        release("v2", "0" * 64)
        try:
            outside.get("uevr_renderdoc")
            check(False, "a download that is not the file we tried is refused")
        except RuntimeError as e:
            check("not the file we tried" in str(e) and not outside.got("uevr_renderdoc"),
                  "a download that is not the file we tried is refused, and nothing is noted as got")
        release("v2", good)
        lines = outside.get("uevr_renderdoc")
        check(outside.got("uevr_renderdoc") == "v2" and os.path.isfile(
            os.path.join(t, "tools", "uevr_renderdoc", "v2", "inside.txt")), f"a checked zip is unpacked ({lines[0]})")
        check(outside.newer() == [], "nothing newer when the newest is got")
        release("v3", good)
        check(any("v2 -> v3" in n for n in outside.newer()), "a newer release is named")
        check(outside.is_on("uevr_renderdoc") and not outside.is_on("xrfps"),
              "each tool is its own extra, on or off by lanes.conf")
        f = features.FEATURES.get("outside_obs_mirror", {})
        check(f.get("link", "").endswith("elliotttate/OpenXR-Layer-OBSMirror") and f.get("ask_on_update"),
              "its extra links to the maker's GitHub and is asked before it is on")
        check(not features.lint(), "the extras list stays complete: " + "; ".join(features.lint()))
        link = outside.get("uevr_6dof_window")
        check("github.com/elliotttate/UEVR-6DOF-Window" in link[0], "a link-only tool prints its link")

        # 0.143.0: a program from Windows' catalogue, and an archive from its maker's own web address
        d, g = features.FEATURES["outside_dlss_swapper"], features.FEATURES["outside_geo_11"]
        check(d["link"].endswith("beeradmoore/dlss-swapper") and g["link"].startswith("https://helixmod.blogspot.com/"),
              "each of the two links to its maker's own page, GitHub or not")
        check(d.get("recommended") is False and g.get("recommended") is False
              and not {"outside_dlss_swapper", "outside_geo_11"} & set(features.recommended_names()),
              "neither is in setup's recommended set: only its own tick gets it")
        own_risk = ("cheeky_foveated_dlss", "ofxr_bridge", "dlssg_for_sm86")
        check(all(features.FEATURES["outside_" + n].get("recommended") is False
                  and outside.TOOLS[n]["what"].startswith("at your own risk")
                  and outside.TOOLS[n]["kind"] == "zip" for n in own_risk)
              and not {"outside_" + n for n in own_risk} & set(features.recommended_names()),
              "the three own-risk tools say so first, are only unpacked, and are got only by their own tick")
        cheeky, older = (outside.TOOLS[n]["what"].lower() for n in ("cheeky_foveated_dlss", "dlssg_for_sm86"))
        check("plugs into every vr game" in cheeky and "take it off" in cheeky and "one game at a time" in older,
              "Cheeky says it plugs into every VR game and how to take it off; the older-cards one is per game (0.143.2)")
        check(outside.installed_version("Name Id Version Available Source\n---\nDLSS Swapper beeradmoore.dlss-swapper "
                                        "1.2.7.0 1.2.8.0 winget", "beeradmoore.dlss-swapper") == "1.2.7.0",
              "the version on the PC is read, not the newer one on offer beside it")
        wid = outside.TOOLS["dlss_swapper"]["winget"]

        def pc(**words):
            json.dump(words, open(fake, "w"))
        pc(**{"winget:" + wid: "1.2.7.0"})
        try:
            outside.get("dlss_swapper")
            check(False, "a catalogue program that is not on our list is not installed")
        except RuntimeError as e:
            check("not on our list" in str(e) and not outside.got("dlss_swapper"),
                  "a catalogue program that is not on our list is not installed")
        K.add(t, "winget", wid, "1.2.8.0")
        pc(**{"winget:" + wid: "1.2.7.0", "winget installs": False})
        try:
            outside.get("dlss_swapper")
            check(False, "an install that did not take is said, not noted as got")
        except RuntimeError as e:
            check("did not install" in str(e) and not outside.got("dlss_swapper"),
                  "an install that did not take is said, not noted as got")
        asked, real_run, real_has = [], outside.hidden.run, outside.winget_has
        os.environ.pop("LANES_OUTSIDE_FAKE")
        try:
            outside.hidden.run = lambda cmd, **k: asked.append(cmd)
            for there in (True, False):
                outside.winget_has = lambda w, version="": there
                if os.name == "nt":
                    outside.winget_install(wid)
        finally:
            outside.hidden.run, outside.winget_has = real_run, real_has
            os.environ["LANES_OUTSIDE_FAKE"] = fake
        check(os.name != "nt" or ("--upgrade" in asked[0] and "--upgrade" not in asked[1]),
              "F-715: one that is there at an older version is asked for as an update")
        pc(**{"winget:" + wid: "1.2.7.0"})
        lines = outside.get("dlss_swapper")
        check(outside.got("dlss_swapper") == "1.2.8.0" and json.load(open(fake))["winget:" + wid] == "1.2.8.0",
              f"an older copy is brought to exactly the listed version ({lines[0]})")
        K.add(t, "winget", wid, "1.2.9.0")
        check(any("1.2.8.0 -> 1.2.9.0" in n for n in outside.newer()), "a newer version on our list is named")
        K.add(t, "winget", wid, "1.2.8.0")

        # 0.145.0: the heat program gets its settings before its first start, and the collector is told where it writes
        heat = outside.TOOLS["heat_program"]
        real = dict(heat)
        hz = os.path.join(t, "LibreHardwareMonitor.zip")
        with zipfile.ZipFile(hz, "w") as f:
            f.writestr("LibreHardwareMonitor.exe", "not a program")
        K.add(t, "release", heat["repo"], "v0.9.6", {"LibreHardwareMonitor.zip": hashlib.sha256(open(hz, "rb").read()).hexdigest()})
        K.add(t, "winget", "namazso.PawnIO", "2.2.0")
        pc(**{heat["repo"]: {"tag_name": "v0.9.6", "assets": [
            {"name": "LibreHardwareMonitor.NET.10.zip", "browser_download_url": "file:" + hz + ".wrong"},
            {"name": "LibreHardwareMonitor.zip", "browser_download_url": "file:" + hz}]}})
        try:
            heat["found_at"] = os.path.join(t, "elsewhere", "*.exe")
            lines = outside.get("heat_program")
            out = os.path.join(t, "tools", "heat_program", "v0.9.6")
            words = open(os.path.join(out, "LibreHardwareMonitor.config"), encoding="utf-8").read()
            check('"logSensorsMenuItem" value="true"' in words and '"runWebServerMenuItem" value="false"' in words,
                  "the heat program starts with writing on and its web page off")
            check('"logger.fileRotation" value="1"' in words, "... and with one table a day, by the name this version reads")
            check("temp_log_glob" in open(os.environ["LANES_CONFIG"]).read() and
                  "LibreHardwareMonitorLog-" in (outside.conf_value("temp_log_glob") or ""), "the collector is told where it writes")
            check(any("installed namazso.PawnIO" in x for x in lines) and any("Yes click" in x for x in lines),
                  "its driver goes in first, and the person hears about the one start by hand")
            shutil.rmtree(os.path.join(t, "tools", "heat_program"))
            open(os.path.join(t, "there.exe"), "w").close()
            heat["found_at"] = os.path.join(t, "th*.exe")
            lines = outside.get("heat_program")
            check("already" in lines[0] and not os.path.isdir(out), "one that is on the PC by another way is left alone")
            check(not any("LibreHardwareMonitor" in x for x in outside.newer()), "... and never offered an update")
        finally:
            heat.clear()
            heat.update(real)

        if outside.seven_zip():
            arch = os.path.join(t, "thing_v1.7z").replace(os.sep, "/")     # a web address has forward slashes
            with zipfile.ZipFile(arch, "w") as f:
                f.writestr("x64/readme.txt", "hello")
            geo = outside.TOOLS["geo_11"]
            real = dict(geo)
            geo.update(url=arch, version="v1", needs=[])

            def listed(digest):
                K.add(t, "url", arch, "v1")
                data = json.load(open(os.path.join(t, "list.json")))
                next(e for e in data["entries"] if e["source"] == arch)["sha256"] = digest
                json.dump(data, open(os.path.join(t, "list.json"), "w"))
            try:
                listed("0" * 64)
                try:
                    outside.get("geo_11")
                    check(False, "an archive that is not the file we tried is refused")
                except RuntimeError as e:
                    check(not outside.got("geo_11") and not os.path.isdir(os.path.join(t, "tools", "geo_11", "v1")),
                          f"an archive that is not the file we tried is refused, nothing unpacked ({str(e)[:60]})")
                listed(hashlib.sha256(open(arch, "rb").read()).hexdigest())
                lines = outside.get("geo_11")
                check(outside.got("geo_11") == "v1" and os.path.isfile(
                    os.path.join(t, "tools", "geo_11", "v1", "x64", "readme.txt")),
                    f"a checked archive is unpacked beside nothing of a game ({lines[0]})")
                geo["version"] = "v2"
                check(any("v1 -> v2" in n for n in outside.newer()), "a newer archive on our list is named")
            finally:
                geo.clear()
                geo.update(real)
        else:
            print("  skip  the archive tests: no 7-Zip on this PC")
    finally:
        shutil.rmtree(t, ignore_errors=True)
    print(f"outside: {'FAIL' if fails else 'all passed'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
