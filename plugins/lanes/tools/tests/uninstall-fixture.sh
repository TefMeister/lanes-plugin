#!/usr/bin/env bash
# uninstall-fixture.sh - tools/uninstall.py (0.61.0) on a scratch "PC": the plan lists what is there, `do` takes
# away exactly Lanes' own pieces, puts the settings aside rather than deleting them, keeps them with
# --keep-settings, and never touches a repo or note sitting next to them. No other tool and no `claude` command is
# run (LANES_UNINSTALL_DRY_TOOLS=1). Exit 0 = all passed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TOOL="$HERE/../uninstall.py"
PY=""
for cand in python3 python py; do command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1 && { PY="$cand"; break; }; done
[ -n "$PY" ] || { echo "uninstall-fixture: no working Python"; exit 1; }
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $1"; fi; }

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
make_pc() {
  rm -rf "$T/pc"; mkdir -p "$T/pc/.claude/lanes" "$T/pc/.claude/lanes-inspector" "$T/pc/work/repo/.git"
  echo '{"applied": false}' > "$T/pc/.claude/lanes/theme-state.json"
  echo '{"choices": {"uv": "installed-by-claude", "7zip": "user"}}' > "$T/pc/.claude/lanes/setup-state.json"
  printf 'display_name = Someone  # a note\nmachine_name = PC1\n' > "$T/pc/.claude/lanes.conf"
  echo log > "$T/pc/.claude/lanes-reader-refusals.log"
  echo "my notes" > "$T/pc/work/repo/notes.md"
}
export LANES_STATE_DIR="$T/pc/.claude/lanes" LANES_CONFIG="$T/pc/.claude/lanes.conf"
export LANES_INSPECTOR_HOME="$T/pc/.claude/lanes-inspector" LANES_UNINSTALL_DRY_TOOLS=1
# 0.120.0: the PC-wide pieces are looked for in scratch places, never this PC's own
export APPDATA="$T/appdata" LANES_QUIET_ROOT="$T/programdata/LanesQuietInstall" LANES_UNINSTALL_FAKE_LOOK=0
# 0.135.6 (F-355): VR Bench's folders and registry entries are scratch ones too, never this PC's
export LANES_VRBENCH_DIR="$T/local/VRBench" LANES_VRBENCH_LAYER_DIR="$T/local/Programs/VRBench" LANES_VRBENCH_FAKEREG="$T/fakereg.json"

make_pc
out="$("$PY" "$TOOL" plan)"
check "plan lists the state folder as present" 'printf "%s" "$out" | grep -q "yes  Lanes. own state folder"'
check "plan lists the settings file" 'printf "%s" "$out" | grep -q "yes  the settings file"'
check "plan names the tool setup installed" 'printf "%s" "$out" | grep -q "installed for you: uv"'
check "plan does not list a tool the person installed" '! printf "%s" "$out" | grep -q "7zip"'
check "plan changed nothing" '[ -d "$LANES_STATE_DIR" ] && [ -f "$LANES_CONFIG" ]'

out="$("$PY" "$TOOL" do)"; rc=$?
check "do exits 0" '[ "$rc" -eq 0 ]'
check "state folder gone" '[ ! -d "$LANES_STATE_DIR" ]'
check "reader log gone" '[ ! -f "$T/pc/.claude/lanes-reader-refusals.log" ]'
check "default Inspector folder gone" '[ ! -d "$LANES_INSPECTOR_HOME" ]'
check "settings not read any more" '[ ! -f "$LANES_CONFIG" ]'
check "no 'kept lanes.conf' line without --keep-settings (F-133)" '! printf "%s" "$out" | grep -q "kept  lanes.conf"'
check "settings put aside, not deleted" 'ls "$T/pc/.claude/" | grep -q "^lanes.conf.uninstalled-"'
check "the plugin removal is the last step" 'printf "%s" "$out" | grep -q "claude plugin uninstall lanes@lanes-plugin"'
check "the person's own notes untouched" '[ "$(cat "$T/pc/work/repo/notes.md")" = "my notes" ]'

# 0.135.6 (F-355): VR Bench is taken off: the layer, its OpenXR entry and its scratch files; its run reports stay
make_pc
mkdir -p "$LANES_VRBENCH_LAYER_DIR" "$LANES_VRBENCH_DIR/runs"
echo dll > "$LANES_VRBENCH_LAYER_DIR/vrbench_layer.dll"; echo log > "$LANES_VRBENCH_DIR/layer.log"; echo r > "$LANES_VRBENCH_DIR/runs/r1.json"
printf '{"%s/vrbench_layer.json": 0, "C:/other/their_layer.json": 0}' "$LANES_VRBENCH_LAYER_DIR" > "$LANES_VRBENCH_FAKEREG"
out="$("$PY" "$TOOL" plan)"
check "plan lists VR Bench" 'printf "%s" "$out" | grep -F "VR Bench" | grep -q "yes"'
out="$("$PY" "$TOOL" do)"
check "VR Bench's layer folder and log are gone" '[ ! -e "$LANES_VRBENCH_LAYER_DIR" ] && [ ! -e "$LANES_VRBENCH_DIR/layer.log" ]'
check "VR Bench's OpenXR entry is gone, another maker's stays" '! grep -q vrbench_layer "$LANES_VRBENCH_FAKEREG" && grep -q their_layer "$LANES_VRBENCH_FAKEREG"'
check "VR Bench's run reports stay" '[ -f "$LANES_VRBENCH_DIR/runs/r1.json" ]'
rm -rf "$T/local" "$LANES_VRBENCH_FAKEREG"

# 0.135.6 (F-133): an Inspector folder the person chose is named once, as kept, never also "not here"
make_pc
printf 'inspector_home = %s\n' "$T/pc/my-inspector" >> "$LANES_CONFIG"; mkdir -p "$T/pc/my-inspector"; rm -rf "$LANES_INSPECTOR_HOME"
out="$("$PY" "$TOOL" plan)"
check "a chosen Inspector folder is said once, as kept" 'printf "%s" "$out" | grep -q "kept  the Inspector folder you chose" && ! printf "%s" "$out" | grep -q "Inspector.s session folder"'

# 0.135.6 (F-133): the backups Lanes made of Claude Code's settings.json are put aside too; the person's own stay
make_pc
echo s > "$T/pc/.claude/settings.json.lanes-before-remote-control"; echo s > "$T/pc/.claude/settings.json.bak-lanes-1"
echo mine > "$T/pc/.claude/settings.json.bak-mine"
"$PY" "$TOOL" do >/dev/null
check "Lanes' settings.json backups put aside, the person's own left" '[ ! -e "$T/pc/.claude/settings.json.lanes-before-remote-control" ] && [ ! -e "$T/pc/.claude/settings.json.bak-lanes-1" ] && [ -f "$T/pc/.claude/settings.json.bak-mine" ] && ls "$T/pc/.claude/"lanes.conf-backups.uninstalled-*/ | grep -q settings.json.bak-lanes-1'

# 0.99.0: the person's own private word lists survive an uninstall, so a reinstall's privacy guard still knows them
make_pc
printf 'BOXNAME
' > "$LANES_STATE_DIR/never-publish.txt"; printf 'secret-word
' > "$LANES_STATE_DIR/private-words.txt"
out="$("$PY" "$TOOL" do)"
check "never-publish list kept" '[ "$(cat "$LANES_STATE_DIR/never-publish.txt")" = "BOXNAME" ]'
check "private-words list kept" '[ -f "$LANES_STATE_DIR/private-words.txt" ]'
check "everything else in the state folder gone" '[ "$(ls "$LANES_STATE_DIR" | wc -l)" -eq 2 ]'

make_pc
"$PY" "$TOOL" do --keep-settings --keep-plugin >/dev/null
check "--keep-settings keeps lanes.conf" '[ -f "$LANES_CONFIG" ]'
check "--keep-plugin does not remove the plugin" '! "$PY" "$TOOL" do --keep-settings --keep-plugin | grep -q "claude plugin uninstall"'

# 0.120.0: what the first real uninstall test (the Workshop PC, 2026-11-21) found left behind
make_pc
mkdir -p "$T/appdata/Microsoft/Windows/Start Menu/Programs/Startup" "$LANES_QUIET_ROOT"
echo x > "$T/appdata/Microsoft/Windows/Start Menu/Programs/Startup/Lanes doorman.lnk"
mkdir -p "$T/pc/.claude/lanes-sessions" "$T/pc/.claude/plugins/cache/lanes-plugin/x" "$T/pc/.claude/plugins/data/lanes-lanes-plugin"          "$T/pc/.claude/plugins/data/other-plugin" "$T/pc/.claude/lanes-transcripts"
echo '{}' > "$T/pc/.claude/lanes-tandem.json"
echo a > "$T/pc/.claude/lanes.conf.bak-1"; echo b > "$T/pc/.claude/lanes.conf.bak-before-one-pc"
echo talk > "$T/pc/.claude/lanes-transcripts/s.jsonl"
out="$(LANES_UNINSTALL_FAKE_RULE=1 LANES_UNINSTALL_FAKE_LOOK=1 "$PY" "$TOOL" plan)"
for what in "the doorman" "the doorman's firewall rule" "Lanes quiet install" "sessions' saved state"             "2 backup(s) of the settings file" "copies of the plugin" "Lanes' look files"; do
  check "plan lists: $what" 'printf "%s" "$out" | grep -F "$what" | grep -q "yes"'
done
check "plan keeps the conversation logs, with their size" 'printf "%s" "$out" | grep -q "kept  your full conversation logs"'
out="$(LANES_UNINSTALL_FAKE_RULE=1 LANES_UNINSTALL_FAKE_LOOK=1 "$PY" "$TOOL" do)"
check "the doorman, the task and the look are taken off by their own tools"   'printf "%s" "$out" | grep -q "doorman.py uninstall" && printf "%s" "$out" | grep -q "quiet_install.py uninstall" && printf "%s" "$out" | grep -q "theme.py sweep"'
check "the sessions' saved state is gone" '[ ! -e "$T/pc/.claude/lanes-sessions" ] && [ ! -e "$T/pc/.claude/lanes-tandem.json" ]'
check "the settings backups are put aside, not deleted"   '[ ! -e "$T/pc/.claude/lanes.conf.bak-1" ] && [ -f "$T/pc/.claude/lanes.conf-backups.uninstalled-"*/lanes.conf.bak-1 ]'
check "Claude Code's copies of the plugin are gone, another plugin's data stays"   '[ ! -e "$T/pc/.claude/plugins/cache/lanes-plugin" ] && [ ! -e "$T/pc/.claude/plugins/data/lanes-lanes-plugin" ] && [ -d "$T/pc/.claude/plugins/data/other-plugin" ]'
check "the conversation logs stay" '[ -f "$T/pc/.claude/lanes-transcripts/s.jsonl" ]'
check "the firewall rule is printed for the person, with the exact line" 'printf "%s" "$out" | grep -q "netsh advfirewall firewall delete rule"'

# theme.py sweep on a scratch terminal settings file: the look comes off, the person's profile stays
mkdir -p "$T/wt"; WT="$T/wt/settings.json"
printf '{"profiles": {"list": [
 {"name": "Matrix Claude", "colorScheme": "RobCo", "experimental.pixelShaderPath": "%s/lanes.hlsl", "experimental.pixelShaderImagePath": "%s/lanes-sheet.png"},
 {"name": "Green Monitor Claude", "experimental.pixelShaderPath": "%s/lanes-still.hlsl"},
 {"name": "PowerShell"}]}}
' "$T/wt" "$T/wt" "$T/wt" > "$WT"
echo s > "$T/wt/lanes.hlsl"; echo s > "$T/wt/lanes-still.hlsl"; echo s > "$T/wt/lanes-sheet.png"; echo s > "$T/wt/mine.hlsl"
out="$(LANES_WT_SETTINGS="$WT" LANES_CLAUDE_DIR="$T/pc/.claude" "$PY" "$HERE/../theme.py" sweep)"
check "sweep: the person's profile stays, without Lanes' shader"   '"$PY" -c "import json,sys; d=json.load(open(sys.argv[1])); p=[x for x in d[\"profiles\"][\"list\"] if x[\"name\"]==\"Matrix Claude\"][0]; sys.exit(0 if \"experimental.pixelShaderPath\" not in p and p[\"colorScheme\"]==\"RobCo\" else 1)" "$WT"'
check "sweep: the profile Lanes made is removed, others untouched"   '! grep -q "Green Monitor Claude" "$WT" && grep -q "PowerShell" "$WT"'
check "sweep: Lanes' look files deleted, the person's own shader kept"   '[ ! -e "$T/wt/lanes.hlsl" ] && [ ! -e "$T/wt/lanes-sheet.png" ] && [ -f "$T/wt/mine.hlsl" ] && [ -f "$WT.before-lanes-uninstall" ]'

echo "uninstall-fixture: $pass checks, $fail failed"
[ "$fail" -eq 0 ]
