#!/usr/bin/env bash
# installed-fixture.sh - tools/installed.py (0.65.0) with two scratch PCs sharing one scratch board: the PC with
# Hand Freeze notes it, the note travels through git, and the other PC's start-up line says it has it; a PC whose
# apps match says nothing. Also owed.sh: another machine's reminder clears only with the person's words.
# Exit 0 = all passed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TOOL="$HERE/../installed.py"
OWED="$HERE/../owed.sh"
PY=""
for cand in python3 python py; do command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1 && { PY="$cand"; break; }; done
[ -n "$PY" ] || { echo "installed-fixture: no working Python"; exit 1; }
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $1"; fi; }

T="$(mktemp -d)"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid
trap 'rm -rf "$T"' EXIT
git init -q --bare "$T/remote.git"
git clone -q "$T/remote.git" "$T/a" 2>/dev/null
git -C "$T/a" checkout -q -b main 2>/dev/null; git -C "$T/a" commit -q --allow-empty -m start; git -C "$T/a" push -q -u origin main 2>/dev/null
git clone -q "$T/remote.git" "$T/b" 2>/dev/null
mkdir -p "$T/a/status" "$T/hf"
printf x > "$T/hf/HandFreeze.exe"; echo v9 > "$T/hf/lanes-release.txt"
printf 'machine_name = PCA\n' > "$T/a.conf"; printf 'machine_name = PCB\n' > "$T/b.conf"
export LANES_INSTALLED_NO_SIM=1   # this PC's own simulator copies are not part of the fixture (0.137.1)

out="$(LANES_BOARD="$T/a" LANES_CONFIG="$T/a.conf" LANES_HANDFREEZE_DIR="$T/hf" "$PY" "$TOOL" brief)"
check "the PC with the app writes its note" '[ -f "$T/a/installed/PCA.json" ] && grep -q v9 "$T/a/installed/PCA.json"'
check "0.135.2 (F-141): the note saves itself, and nothing is left for the close-out box" '[ -z "$(git -C "$T/a" status --porcelain -- installed)" ] && git -C "$T/remote.git" log main --format=%s -1 2>/dev/null | grep -q "PCA app note"'
check "and says nothing about saving it" '! printf "%s" "$out" | grep -q "saved"'

out="$(LANES_BOARD="$T/b" LANES_CONFIG="$T/b.conf" LANES_HANDFREEZE_DIR="$T/none" "$PY" "$TOOL" brief)"
check "the other PC learns it from GitHub's copy" 'printf "%s" "$out" | grep -q "PCA has Hand Freeze (v9"'

out="$(LANES_BOARD="$T/a" LANES_CONFIG="$T/a.conf" LANES_HANDFREEZE_DIR="$T/hf" "$PY" "$TOOL" brief)"
check "a PC that matches everyone says nothing" '[ -z "$out" ]'

mkdir -p "$T/a/owed/OTHERPC"; echo "# Install X" > "$T/a/owed/OTHERPC/2026-10-14-x.md"
LANES_BOARD="$T/a" GATE_ROLE=DEV bash "$OWED" done 2026-10-14-x.md OTHERPC >/dev/null 2>&1
check "another machine's reminder does not clear without the person's words" '[ -f "$T/a/owed/OTHERPC/2026-10-14-x.md" ]'
LANES_BOARD="$T/a" GATE_ROLE=DEV bash "$OWED" done 2026-10-14-x.md OTHERPC "tested it there" >/dev/null 2>&1
check "and clears with them" '[ ! -f "$T/a/owed/OTHERPC/2026-10-14-x.md" ]'

# 0.137.1 (F-419): every simulator copy is named, with the one games are pointed at; a stray copy on another drive
# is found; install's own kept copy (".before-") is not a copy; copies of one release are one line, no warning
unset LANES_INSTALLED_NO_SIM
S="$T/sim"; mkdir -p "$S/default" "$S/drive/tools/OpenXR-Simulator" "$S/drive/tools/OpenXR-Simulator.before-v1.7.1" "$S/state"
for d in "$S/default" "$S/drive/tools/OpenXR-Simulator" "$S/drive/tools/OpenXR-Simulator.before-v1.7.1"; do
  printf x > "$d/openxr_simulator.dll"; printf '{}' > "$d/openxr_simulator.json"; done
echo "fork v1.5.1" > "$S/default/lanes-release.txt"; echo "original v1.7.1" > "$S/drive/tools/OpenXR-Simulator/lanes-release.txt"
sim() { LANES_BOARD="$T/a" LANES_CONFIG="$T/a.conf" LANES_HANDFREEZE_DIR="$T/hf" LANES_STATE_DIR="$S/state" \
        LANES_OPENXRSIM_NOREG=1 LANES_OPENXRSIM_DIR="$S/default" LANES_OPENXRSIM_SEARCH="$S/drive" \
        LANES_OPENXRSIM_ACTIVE="$S/default/openxr_simulator.json" "$PY" "$TOOL" "$@"; }
out="$(sim brief)"
check "two simulator copies of different releases are flagged at the start" 'echo "$out" | grep -q "OPENXR SIMULATOR: this PC has 2 copies"'
check "... both releases are named" 'echo "$out" | grep -q "fork v1.5.1 + original v1.7.1"'
check "... and the one games are pointed at" 'echo "$out" | grep -q "games are pointed at fork v1.5.1"'
check "... install's own kept copy is not counted" '! echo "$out" | grep -q "3 copies"'
check "... and no folder name goes into the note" '! grep -q "drive\|sim/" "$T/a/installed/PCA.json"'
echo "original v1.7.1" > "$S/default/lanes-release.txt"
out="$(sim brief)"
check "two copies of the same release say nothing" '! echo "$out" | grep -q "OPENXR SIMULATOR"'
export LANES_INSTALLED_NO_SIM=1

# F-495 (0.145.2): an app that got a new name stayed on the note under its old one, "release unknown", for ever
printf '{"Gun Poser": {"release": "release unknown", "since": "2026-12-08"}}' > "$T/a/installed/PCA.json"
LANES_BOARD="$T/a" LANES_CONFIG="$T/a.conf" LANES_HANDFREEZE_DIR="$T/hf" "$PY" "$TOOL" brief >/dev/null 2>&1
check "a scan drops the old name of a renamed app" '! grep -q "Gun Poser" "$T/a/installed/PCA.json"'
printf '{"Gun Poser": {"release": "v1", "since": "2026-12-08"}, "Weapon Poser": {"release": "v2", "since": "2026-12-25"}}' > "$T/a/installed/PCC.json"
git -C "$T/a" add installed && git -C "$T/a" commit -q -m c && git -C "$T/a" push -q origin HEAD:main 2>/dev/null
out="$(LANES_BOARD="$T/b" LANES_CONFIG="$T/b.conf" LANES_HANDFREEZE_DIR="$T/none" "$PY" "$TOOL" brief)"
check "another PC's note is read by the new name only" 'echo "$out" | grep -q "PCC has Weapon Poser (v2\|Weapon Poser: PCC has v2" && ! echo "$out" | grep -q "Gun Poser"'

echo "installed-fixture: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
