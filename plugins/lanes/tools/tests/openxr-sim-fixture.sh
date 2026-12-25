#!/usr/bin/env bash
# openxr-sim-fixture.sh - tools/openxr-sim.py (0.73.0) against a scratch "GitHub": a release zip with one top folder
# and its SHA-256 file. Not on the PC -> installs into the default folder, unpacked flat, release noted; finds it again
# through lanes.conf when it lives elsewhere; a file that is not the one we tried installs nothing; decline is remembered.
# Exit 0 = all passed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TOOL="$HERE/../openxr-sim.py"
PY=""
for cand in python3 python py; do command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1 && { PY="$cand"; break; }; done
[ -n "$PY" ] || { echo "openxr-sim-fixture: no working Python"; exit 1; }
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $1"; fi; }

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
# a release zip with one top folder holding both runtimes, plus its checksum, plus a fake GitHub answer
"$PY" - "$T" <<'EOF'
import hashlib, json, os, sys, zipfile
t = sys.argv[1]
z = os.path.join(t, "sim.zip")
with zipfile.ZipFile(z, "w") as f:
    for n in ("OpenXR-Simulator/openxr_simulator.dll", "OpenXR-Simulator/openxr_simulator.json",
              "OpenXR-Simulator/openxr_simulator-32.dll", "OpenXR-Simulator/mcp-server/helper.py"):
        f.writestr(n, "x" + n)
h = hashlib.sha256(open(z, "rb").read()).hexdigest()
open(z + ".sha256", "w").write(h + "  sim.zip\n")
def rel(tag, sha):
    return {"tag_name": tag, "assets": [{"name": "sim.zip", "browser_download_url": z},
                                        {"name": "sim.zip.sha256", "browser_download_url": sha}]}
json.dump({"original": rel("v9.0", z + ".sha256"), "fork": rel("v9.1", z + ".sha256")}, open(os.path.join(t, "rel.json"), "w"))
EOF
# our list of tried downloads (0.140.0): the fingerprint that counts is ours; bad/ holds another one
mkdir -p "$T/bad"; W="$T"; command -v cygpath >/dev/null 2>&1 && W="$(cygpath -m "$T")"
for r in "elliotttate/OpenXR-Simulator v9.0" "webhead2oo9/OpenXR-Simulator v9.1"; do
  "$PY" "$HERE/known_good_stand_in.py" "$W" release $r "sim.zip=$W/sim.zip"
  "$PY" "$HERE/known_good_stand_in.py" "$W/bad" release $r "sim.zip=0000000000000000000000000000000000000000000000000000000000000000"
done
export LANES_KNOWN_GOOD="$W/list.json" LANES_SAFE_FAKE="$W/fake.json"
export LANES_OPENXRSIM_NOREG=1 LANES_STATE_DIR="$T/state" LANES_CONFIG="$T/none.conf"
run() { LANES_OPENXRSIM_DIR="$T/default" LANES_OPENXRSIM_RELEASE="$T/${REL:-rel.json}" "$PY" "$TOOL" "$@"; }

out="$(run status --json)"
check "nothing there: not installed, newest release read" '[[ "$out" == *"\"installed\": false"* && "$out" == *"v9.0"* ]]'
LANES_KNOWN_GOOD="$W/bad/list.json" run install >"$T/o" 2>&1
check "a file that is not the one we tried installs nothing" '[ ! -e "$T/default/openxr_simulator.dll" ] && grep -q "not the file we tried" "$T/o"'
out="$(run install)"
check "install unpacks flat into the default folder" '[ -f "$T/default/openxr_simulator.dll" ] && [ -f "$T/default/mcp-server/helper.py" ]'
check "install notes the source and release" 'grep -q "original v9.0" "$T/default/lanes-release.txt"'
check "install says it is not switched on" '[[ "$out" == *"NOT switched on"* ]]'
out="$(run status --json)"
check "status: installed, both runtimes, up to date" '[[ "$out" == *"\"installed\": true"* && "$out" == *"\"has_32bit\": true"* && "$out" == *"\"newer\": false"* ]]'
mkdir -p "$T/elsewhere"; cp "$T/default/openxr_simulator.dll" "$T/elsewhere/"; rm -rf "$T/default"
ELSE="$T/elsewhere"; command -v cygpath >/dev/null 2>&1 && ELSE="$(cygpath -m "$ELSE")"   # a path Windows Python can read
printf 'openxr_sim = %s\n' "$ELSE" > "$T/c.conf"
out="$(LANES_CONFIG="$T/c.conf" run status)"
check "a copy named in lanes.conf is found, release unknown" '[[ "$out" == *"release unknown"* ]]'
# 2026-11-06: a copy put in by hand was never called out of date, so the dev PC sat on 1.5.x while 1.6.0 added the
# frame checks a real headset makes (Silent Hill 2's "Early" frames: black in the headset, fine in the simulator).
check "a copy of unknown release names the newest release" '[[ "$out" == *"v9.0"* ]]'
out="$(LANES_CONFIG="$T/c.conf" run status --json)"
check "a copy of unknown release counts as maybe out of date" '[[ "$out" == *"\"newer\": true"* && "$out" == *"\"release_unknown\": true"* ]]'
out="$(LANES_CONFIG="$T/c.conf" run install --fork)"
check "install --fork updates the copy where it is" 'grep -q "fork v9.1" "$T/elsewhere/lanes-release.txt" && [ ! -e "$T/default" ]'
check "the copy it replaced is kept beside it" '[ -f "$T/elsewhere.before-v9.1/openxr_simulator.dll" ] && [[ "$out" == *"kept"* ]]'
out="$(LANES_CONFIG="$T/c.conf" run status --json)"
check "after a Lanes install the release is known again" '[[ "$out" == *"\"release_unknown\": false"* ]]'
# 0.105.2 (2026-11-06): a help request never installs (install --help replaced the home PC's simulator)
rm -rf "$T/helpdir"
out="$(LANES_OPENXRSIM_DIR="$T/helpdir" LANES_OPENXRSIM_RELEASE="$T/rel.json" "$PY" "$TOOL" install --help)"; rc=$?
check "install --help prints help, exit 0, installs nothing" '[ $rc -eq 0 ] && [[ "$out" == *"FINDING A COPY"* ]] && [ ! -e "$T/helpdir" ]'
out="$(LANES_OPENXRSIM_DIR="$T/helpdir" LANES_OPENXRSIM_RELEASE="$T/rel.json" "$PY" "$TOOL" install --frok)"; rc=$?
check "an unknown flag changes nothing" '[ $rc -eq 1 ] && [[ "$out" == *"Nothing was changed"* ]] && [ ! -e "$T/helpdir" ]'
# 0.105.2: two copies (the lanes.conf one and the default one) are both reported, and install updates both
mkdir -p "$T/default"; cp "$T/elsewhere/openxr_simulator.dll" "$T/default/"; printf 'original v8.0\n' > "$T/default/lanes-release.txt"
out="$(LANES_CONFIG="$T/c.conf" run status)"
check "two copies: both are listed" '[[ "$out" == *"2 copies"* ]]'
out="$(LANES_CONFIG="$T/c.conf" run status --json)"
check "two copies: the old default one makes it 'newer'" '[[ "$out" == *"\"newer\": true"* ]]'
LANES_CONFIG="$T/c.conf" run install >/dev/null
check "install updates both copies, each from its own source" 'grep -q "fork v9.1" "$T/elsewhere/lanes-release.txt" && grep -q "original v9.0" "$T/default/lanes-release.txt"'
# 0.141.2 (F-619): a copy nothing points at that somebody unpacked themselves is theirs; one with Lanes' note is brought along
mkdir -p "$T/drive/theirs" "$T/drive/ours"
for d in theirs ours; do printf 'their own build' > "$T/drive/$d/openxr_simulator.dll"; done
printf 'original v8.0\n' > "$T/drive/ours/lanes-release.txt"
out="$(LANES_OPENXRSIM_SEARCH="$T/drive" run install)"
check "a stray copy Lanes put there is updated" 'grep -q "original v9.0" "$T/drive/ours/lanes-release.txt"'
check "somebody's own stray copy is left alone and named" '[ "$(cat "$T/drive/theirs/openxr_simulator.dll")" = "their own build" ] && [[ "$out" == *"Left alone"* && "$out" == *"--to"* ]]'
run decline >/dev/null
out="$(run status --json)"
check "decline is remembered" '[[ "$out" == *"\"declined\": true"* ]]'
echo "openxr-sim-fixture: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
