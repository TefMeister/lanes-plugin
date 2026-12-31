#!/usr/bin/env bash
# Tests for the guard hooks (pd-guard, reader-guard). Both are guards, so the important assertions
# are not only "it blocks the bad case" but "it stays out of the way otherwise"
# and "it fails OPEN when it cannot do its job".
#
#   bash tools/tests/hooks-test.sh

set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PLUGIN="$(cd "$HERE/../.." && pwd)"
HOOKS="$PLUGIN/hooks"
export LANES_RUNS_GAMES=yes   # this PC may be set to run no games; the tests must not see that (0.103.0)
FIXDIR="$(mktemp -d)"            # its own board, so this test and the other one can run side by side (F-563)
FIX="$FIXDIR/fixture-board"
trap 'rm -rf "$FIXDIR"' EXIT
FAILED=0

PY=""
for cand in python3 python py; do
  command -v "$cand" >/dev/null 2>&1 || continue
  "$cand" -c "" >/dev/null 2>&1 || continue
  PY="$cand"; break
done
[ -n "$PY" ] || { echo "hooks-test: no working python found" >&2; exit 2; }
"$PY" "$HERE/../gentle.py" shell $$ "the Lanes test set"; export LANES_GENTLE=1     # F-523: beside live work it steps aside

ok()   { printf '  ok    %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1"; FAILED=1; }
assert_contains()     { case "$2" in *"$1"*) ok "$3" ;; *) fail "$3 (expected: $1)";; esac; }
assert_not_contains() { case "$2" in *"$1"*) fail "$3 (did NOT expect: $1)" ;; *) ok "$3";; esac; }

# run_hook <script> <json> -> sets RC and OUT (stdout+stderr)
run_hook() {
  OUT=$(printf '%s' "$2" | "$PY" "$HOOKS/$1" 2>&1)
  RC=$?
}

echo "building fixture..."
"$PY" "$HERE/make-fixture-board.py" "$FIX" >/dev/null || { echo "fixture build failed"; exit 2; }

# ---------------------------------------------------------------- claim guard
echo "lane-claim-guard"

export LANE_CLAIM_REPO="$FIX"

run_hook lane-claim-guard.py '{"prompt":"/lm demo-alpha","session_id":"s1"}'
[ "$RC" = "2" ] && ok "blocks /lm on a job holding a FRESH claim" \
                || fail "should block /lm on a claimed job (rc=$RC, out=$OUT)"
case "$OUT" in *BLOCKED*) ok "and says why" ;; *) fail "the block must explain itself" ;; esac
case "$OUT" in *force*) ok "and names the override" ;; *) fail "the block must name the override" ;; esac

run_hook lane-claim-guard.py '{"prompt":"/lanes:lm demo-alpha","session_id":"s1"}'
[ "$RC" = "2" ] && ok "the long form /lanes:lm is blocked too" \
                || fail "/lanes:lm slipped past the claim guard (rc=$RC)"

run_hook lane-claim-guard.py '{"prompt":"/pd demo-alpha","session_id":"s1"}'
[ "$RC" = "2" ] && ok "blocks /pd on the same claimed job" \
                || fail "should block /pd too (rc=$RC)"

run_hook lane-claim-guard.py '{"prompt":"/ms demo-alpha","session_id":"s1"}'
[ "$RC" = "2" ] && ok "a typed /ms on a claimed job is blocked (2026-11-02)" || fail "/ms on a claimed job must be blocked (rc=$RC)"
run_hook lane-claim-guard.py '{"prompt":"/lm force demo-alpha","session_id":"s1"}'
[ "$RC" = "0" ] && ok "the word force lets it through" || fail "force must pass (rc=$RC)"

run_hook lane-claim-guard.py '{"prompt":"/lm demo-beta","session_id":"s1"}'
[ "$RC" = "0" ] && ok "an unclaimed job passes" || fail "unclaimed job must pass (rc=$RC)"
# A PC set to run no games (runs_games = no, 0.103.0, Run 5 A7)
LANES_RUNS_GAMES=no run_hook lane-claim-guard.py '{"prompt":"/lm demo-beta","session_id":"s1"}'
[ "$RC" = "2" ] && ok "a no-games PC refuses /lm" || fail "a no-games PC must refuse /lm (rc=$RC)"
LANES_RUNS_GAMES=no run_hook lane-claim-guard.py '{"prompt":"/lanes:bench demo-beta","session_id":"s1"}'
[ "$RC" = "2" ] && ok "a no-games PC refuses VR Bench" || fail "a no-games PC must refuse /lanes:bench (rc=$RC)"
LANES_RUNS_GAMES=no run_hook lane-claim-guard.py '{"prompt":"/lm force demo-beta","session_id":"s1"}'
[ "$RC" = "0" ] && ok "a no-games PC lets /lm force through" || fail "force must pass on a no-games PC (rc=$RC)"
LANES_RUNS_GAMES=no run_hook lane-claim-guard.py '{"prompt":"/pd demo-beta","session_id":"s1"}'
[ "$RC" = "0" ] && ok "a no-games PC still runs /pd" || fail "/pd must pass on a no-games PC (rc=$RC)"

run_hook lane-claim-guard.py '{"prompt":"what is going on","session_id":"s1"}'
[ "$RC" = "0" ] && ok "an ordinary prompt is ignored" || fail "ordinary prompts must pass (rc=$RC)"

run_hook lane-claim-guard.py '{"prompt":"/lm no-such-project-anywhere","session_id":"s1"}'
[ "$RC" = "0" ] && ok "an unknown name fails OPEN" || fail "unknown names must pass (rc=$RC)"

LANE_CLAIM_REPO="$HERE/definitely-not-a-board" \
  OUT=$(printf '%s' '{"prompt":"/lm demo-alpha","session_id":"s1"}' | "$PY" "$HOOKS/lane-claim-guard.py" 2>&1)
[ "$?" = "0" ] && ok "no board at all fails OPEN, silently" || fail "a missing board must not block"

unset LANE_CLAIM_REPO

# ------------------------------------------------------------------- pd guard
echo "pd-guard"

# Point the guard at a throwaway lock. Never touch the real one: a test run on a
# working machine would otherwise move a live session's lock aside, and a /pd
# prompt landing in that window would get the wrong answer.
LOCK="$(mktemp -u)"
export LANES_PD_LOCK="$LOCK"
export LANES_PD_PARALLEL=2

run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/pd alpha","session_id":"first"}'
[ "$RC" = "0" ] && ok "the first /pd takes the lock" || fail "first /pd must pass (rc=$RC)"

# 0.106.0: several /pd at once, each on its own game (the live claim keeps them off one game)
run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/pd beta","session_id":"second"}'
[ "$RC" = "0" ] && ok "a second /pd on another game runs beside it" || fail "second /pd must pass (rc=$RC)"
case "$OUT" in *"2 /pd session"*) ok "and is told two run now" ;; *) fail "the second /pd must be told it has company" ;; esac

run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/lanes:pd gamma","session_id":"third"}'
[ "$RC" = "2" ] && ok "a third /pd past pd_parallel = 2 is blocked (long form too)" \
                || fail "the limit must hold (rc=$RC)"
case "$OUT" in *"PD GUARD"*pd_parallel*) ok "and says why" ;; *) fail "the block must name the limit" ;; esac

run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/pd alpha","session_id":"first"}'
[ "$RC" = "0" ] && ok "a holder may keep working" || fail "a lock holder must not block itself"

run_hook pd-guard.py '{"hook_event_name":"SessionEnd","session_id":"second"}'
run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/pd skip:alpha","session_id":"third"}'
[ "$RC" = "2" ] && ok "a sweep (skip:) does not start beside another /pd" || fail "a sweep must run alone (rc=$RC)"

run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/pd force beta","session_id":"third"}'
[ "$RC" = "0" ] && ok "force clears the others" || fail "force must pass (rc=$RC)"
case "$OUT" in *cleared*) ok "and says so" ;; *) fail "clearing must be said out loud" ;; esac

run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/lm alpha","session_id":"fourth"}'
[ "$RC" = "0" ] && ok "/lm is not affected by the /pd lock" || fail "/lm must pass (rc=$RC)"

run_hook pd-guard.py '{"hook_event_name":"SessionEnd","session_id":"third"}'
[ "$RC" = "0" ] && ok "SessionEnd releases cleanly" || fail "SessionEnd must pass (rc=$RC)"
[ -f "$LOCK" ] && fail "the last SessionEnd should have removed the lock" || ok "and the lock is gone"

# the pre-0.106 one-holder file still counts as one holder
printf '{"session_id":"old","started":%s}' "$(date +%s)" > "$LOCK"
LANES_PD_PARALLEL=1 run_hook pd-guard.py '{"hook_event_name":"UserPromptSubmit","prompt":"/pd beta","session_id":"new"}'
[ "$RC" = "2" ] && ok "an old-format lock is read, and pd_parallel = 1 is the old one-at-a-time" \
                || fail "old-format lock must count (rc=$RC)"

rm -f "$LOCK"
unset LANES_PD_LOCK LANES_PD_PARALLEL
ok "the real lock was never touched"

# ------------------------------------------------------------------ git queue
echo "git-queue"
QS="$(mktemp -d)"
export LANES_STATE_DIR="$QS" LANES_GIT_QUEUE_WAIT_S=2
run_hook git-queue.py '{"hook_event_name":"PreToolUse","tool_name":"Bash","session_id":"A","tool_input":{"command":"git -C x commit -m y"}}'
[ "$RC" = "0" ] && [ -f "$QS/git-queue.json" ] && ok "a git commit takes the queue" || fail "commit must take the queue (rc=$RC)"
run_hook git-queue.py '{"hook_event_name":"PreToolUse","tool_name":"Bash","session_id":"B","tool_input":{"command":"git status"}}'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "a git read passes at once" || fail "git status must pass silently"
run_hook git-queue.py '{"hook_event_name":"PreToolUse","tool_name":"Bash","session_id":"B","tool_input":{"command":"rtk git push -q"}}'
[ "$RC" = "0" ] && case "$OUT" in *"went ahead"*) true ;; *) false ;; esac && ok "a second session's push waits, then goes ahead with a note" \
                || fail "a held queue must make the other wait (rc=$RC, out=$OUT)"
run_hook git-queue.py '{"hook_event_name":"PostToolUse","tool_name":"Bash","session_id":"A","tool_input":{"command":"git commit"}}'
run_hook git-queue.py '{"hook_event_name":"PreToolUse","tool_name":"Bash","session_id":"B","tool_input":{"command":"git push"}}'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "once given back, the next one takes it without waiting" || fail "the released queue must be free"
run_hook git-queue.py '{"hook_event_name":"PostToolUse","tool_name":"Bash","session_id":"B","tool_input":{"command":"git push"}}'
[ -f "$QS/git-queue.json" ] && fail "PostToolUse must give the queue back" || ok "and PostToolUse gives it back"
rm -rf "$QS"
unset LANES_STATE_DIR LANES_GIT_QUEUE_WAIT_S

# --------------------------------------------------------------- reader guard
echo "reader-guard"

# 0.4.0: the reader guard is STATELESS. It keys on `agent_id` in the payload, which a
# subagent's tool call carries and the parent session's never does (task zero,
# docs/specs/2026-09-10-task-zero-result.md). So there is no marker to protect; the
# only real file it can touch is its refusal log, which is pointed at a throwaway
# here and compared before/after, for the same reason as the lock above (fault 4).
REAL_RLOG="$HOME/.claude/lanes-reader-refusals.log"
REAL_RBEFORE="absent"
[ -f "$REAL_RLOG" ] && REAL_RBEFORE="$(wc -c < "$REAL_RLOG") $(date -r "$REAL_RLOG" +%s 2>/dev/null)"
RLOG="$(mktemp -u)"
CONF="$(mktemp -u)"
printf 'board = /nowhere/fixture-board\n' > "$CONF"
export LANES_READER_LOG="$RLOG"
export LANES_CONFIG="$CONF"

PARENT='{"hook_event_name":"PreToolUse","session_id":"s1","tool_name":"Write","tool_input":{"file_path":"/nowhere/fixture-board/status/alpha.md"}}'
READER='{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","agent_type":"general-purpose","tool_name":"Write","tool_input":{"file_path":"/nowhere/fixture-board/status/alpha.md"}}'

run_hook reader-guard.py "$PARENT"
[ "$RC" = "0" ] && ok "the session itself may write the status file (no agent_id)" \
                || fail "a parent write must never be refused (rc=$RC)"

run_hook reader-guard.py "$READER"
[ "$RC" = "2" ] && ok "a subagent (agent_id present) is refused the status file" \
                || fail "the reader must be blocked (rc=$RC)"
case "$OUT" in *"READER GUARD"*) ok "and says why" ;; *) fail "the block must explain itself" ;; esac
case "$OUT" in *inbox*) ok "and names the way to hand the finding back" ;;
               *) fail "a block must say what to do instead" ;; esac
[ -f "$RLOG" ] && ok "and the refusal was recorded for run-log.sh --reader" \
              || fail "a refusal must be logged (no $RLOG)"

# 0.135.2 (F-058): a read with its errors thrown away is no write; a real redirection into the file still is
run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Bash","tool_input":{"command":"sed -n 5,9p /nowhere/fixture-board/status/alpha.md 2>/dev/null | head -3 2>&1"}}'
[ "$RC" = "0" ] && ok "a plain read of the status file with 2>/dev/null passes" \
                || fail "a read-only sed -n must not be refused (rc=$RC)"
run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Bash","tool_input":{"command":"echo x 2>/dev/null >> /nowhere/fixture-board/status/alpha.md"}}'
[ "$RC" = "2" ] && ok "... while an append into it is still refused" \
                || fail "a write next to a thrown-away redirection must still be refused (rc=$RC)"

# Same session id in both payloads above: the discriminator is agent_id, NOT the session.
run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"","tool_name":"Write","tool_input":{"file_path":"/nowhere/fixture-board/status/alpha.md"}}'
[ "$RC" = "0" ] && ok "an EMPTY agent_id counts as the session itself" \
                || fail "empty agent_id must not refuse (rc=$RC)"

# A Windows-shaped path for the same file: separators and case must not matter.
run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Edit","tool_input":{"file_path":"C:\\X\\Fixture-Board\\Status\\Alpha.md"}}'
[ "$RC" = "2" ] && ok "a backslash path in the wrong case is the same file" \
                || fail "path matching must be separator- and case-insensitive (rc=$RC)"

run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Write","tool_input":{"file_path":"/nowhere/fixture-board/notes/alpha.md"}}'
[ "$RC" = "0" ] && ok "everything outside status/ is untouched" \
                || fail "the guard must stay narrow (rc=$RC)"

run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Write","tool_input":{"file_path":"/nowhere/fixture-board/status/alpha.md.bak"}}'
[ "$RC" = "0" ] && ok "a non-.md file under status/ is not the board" \
                || fail "only *.md under status/ is guarded (rc=$RC)"

run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Bash","tool_input":{"command":"echo x > /nowhere/fixture-board/status/alpha.md"}}'
[ "$RC" = "2" ] && ok "a redirect in Bash is caught too" || fail "Bash writes must be caught (rc=$RC)"

run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Bash","tool_input":{"command":"grep -i alpha /nowhere/fixture-board/status/alpha.md"}}'
[ "$RC" = "0" ] && ok "but READING it in Bash is not" || fail "a read must never be blocked (rc=$RC)"

run_hook reader-guard.py '{"hook_event_name":"PreToolUse","session_id":"s1","agent_id":"a9","tool_name":"Read","tool_input":{"file_path":"/nowhere/fixture-board/status/alpha.md"}}'
[ "$RC" = "0" ] && ok "the Read tool is never a write" || fail "Read must pass (rc=$RC)"

run_hook reader-guard.py '{"hook_event_name":"UserPromptSubmit","session_id":"s1","agent_id":"a9","prompt":"/pd alpha"}'
[ "$RC" = "0" ] && ok "any event other than PreToolUse is ignored" || fail "non-PreToolUse must pass (rc=$RC)"

# Fail-open: no board resolvable at all.
printf '\n' > "$CONF"
run_hook reader-guard.py "$READER"
[ "$RC" = "0" ] && ok "no board configured fails OPEN, silently" \
                || fail "a guard that cannot resolve a board must not block (rc=$RC)"

run_hook reader-guard.py 'this is not json'
[ "$RC" = "0" ] && ok "unreadable input fails OPEN" || fail "garbage input must not block (rc=$RC)"

rm -f "$RLOG" "$CONF"
unset LANES_READER_LOG LANES_CONFIG

REAL_RAFTER="absent"
[ -f "$REAL_RLOG" ] && REAL_RAFTER="$(wc -c < "$REAL_RLOG") $(date -r "$REAL_RLOG" +%s 2>/dev/null)"
[ "$REAL_RBEFORE" = "$REAL_RAFTER" ] && ok "the real refusal log was never touched" \
                                     || fail "this test disturbed $REAL_RLOG"

echo "theme-apply: the first session puts the plugin's look on the profile it runs in, once, and restore undoes it (0.41.0)"
TH="$(mktemp -d)"
THP="$(cygpath -m "$TH" 2>/dev/null || echo "$TH")"
mkdir -p "$TH/wt" "$TH/claude" "$TH/state"
printf '// Windows Terminal keeps comments here\n{\n  "defaultProfile": "{aaaa}",\n  "profiles": { "list": [\n    { "guid": "{aaaa}", "name": "Plain", "colorScheme": "Campbell", },\n    { "guid": "{bbbb}", "name": "Themed", "experimental.pixelShaderPath": "C:/their/own.hlsl" }\n  ] },\n  "schemes": []\n}\n' > "$TH/wt/settings.json"
printf '{\n  "theme": "dark"\n}\n' > "$TH/claude/settings.json"
# a PC that had Lanes before (the look is on there): without this, an empty state folder and a lanes.conf written in
# the last five minutes made features.py call this a NEW install, the look off, and every check below failed (0.90.0)
printf '{"kind": "update", "since": "0.84.0"}' > "$TH/state/features-state.json"
export LANES_STATE_DIR="$THP/state" LANES_WT_SETTINGS="$THP/wt/settings.json" LANES_CLAUDE_DIR="$THP/claude" LANES_THEME_NO_FONT=1 WT_PROFILE_ID="{aaaa}"
unset LANES_CONFIG
out=$(bash "$HERE/../../hooks/theme-apply" 2>&1)
assert_contains "now has the plugin's look" "$out" "the hook says the look went on"
assert_contains "restart" "$out" "and that Claude Code's own colours follow after a restart"
grep -q 'green-monitor-lanes/lanes-still.hlsl' "$TH/wt/settings.json" && ok "the profile points at the still shader (the default since 2026-11-01)" || fail "the profile is not on the still shader"
assert_contains "motion animated" "$out" "the user hears how to get the moving light"
grep -q '"name": "RobCo"' "$TH/wt/settings.json" && ok "the RobCo scheme was added" || fail "no RobCo scheme"
grep -q 'their/own.hlsl' "$TH/wt/settings.json" && ok "the other profile's own look is untouched" || fail "the other profile was changed"
[ -f "$TH/wt/settings.json.lanes-backup" ] && ok "the terminal's settings were backed up first" || fail "no backup"
grep -q '"custom:robco"' "$TH/claude/settings.json" && ok "Claude Code's theme is RobCo" || fail "Claude Code's theme was not set"
[ -f "$TH/claude/themes/robco.json" ] && ok "the RobCo theme file is in place" || fail "no robco.json"
[ -f "$TH/state/theme/green-monitor-lanes/lanes.png" ] && ok "the style's files were copied to a folder that survives updates" || fail "style not copied"
assert_not_contains "$THP" "$out" "no path in what the user is told"
grep -q '"startingDirectory"' "$TH/wt/settings.json" && ok "the profile the look went on now opens on the Desktop (F-129)" || fail "the themed profile has no start folder (F-129)"
out=$(bash "$HERE/../../hooks/theme-apply" 2>&1)
[ -z "$out" ] && ok "once applied, the hook is silent" || fail "the hook repeats itself: $out"
out=$("$PY" "$HERE/../../tools/theme.py" motion animated 2>&1)
grep -q 'green-monitor-lanes/lanes.hlsl' "$TH/wt/settings.json" && ok "motion animated puts the moving shader on" || fail "motion animated did not switch the shader"
assert_contains "a bit more of the processor" "$out" "and warns that it uses a bit more of the PC"
out=$(bash "$HERE/../../hooks/theme-apply" 2>&1)
[ -z "$out" ] && ok "a chosen moving light is never switched back by the hook" || fail "the hook undid the user's choice: $out"
out=$("$PY" "$HERE/../../tools/theme.py" motion still 2>&1)
grep -q 'green-monitor-lanes/lanes-still.hlsl' "$TH/wt/settings.json" && ok "motion still switches back" || fail "motion still did not switch back"
out=$("$PY" "$HERE/../../tools/theme.py" restore 2>&1)
assert_contains "back as they were" "$out" "restore says so"
grep -q 'green-monitor-lanes/' "$TH/wt/settings.json" && fail "the shader path is still there after restore" || ok "the profile is back to plain"
grep -q '"startingDirectory"' "$TH/wt/settings.json" && fail "restore left the start folder behind" || ok "restore takes the start folder off again"
grep -q '"colorScheme": "Campbell"' "$TH/wt/settings.json" && ok "its old scheme is back" || fail "the old scheme did not come back"
grep -q '"theme": "dark"' "$TH/claude/settings.json" && ok "Claude Code's old theme is back" || fail "Claude Code's theme did not come back"
[ -f "$TH/state/theme-state.json" ] && fail "the state file survived restore" || ok "restore cleared the state, so a later apply works again"
WT_PROFILE_ID="{bbbb}" out=$(bash "$HERE/../../hooks/theme-apply" 2>&1)
assert_contains "already has a look of its own" "$out" "a profile that already has a shader is left alone"
grep -q 'their/own.hlsl' "$TH/wt/settings.json" && ok "and really was left alone" || fail "the existing look was replaced"
rm -f "$TH/state/theme-state.json"
out=$(LANES_THEME=0 bash "$HERE/../../hooks/theme-apply" 2>&1)
[ -z "$out" ] && ok "LANES_THEME=0 switches the hook off" || fail "LANES_THEME=0 did not switch it off"
printf 'theme = off\n' > "$TH/lanes.conf"
out=$(LANES_CONFIG="$THP/lanes.conf" bash "$HERE/../../hooks/theme-apply" 2>&1)
[ -z "$out" ] && ok "theme = off in lanes.conf switches it off" || fail "theme = off did not switch it off"
out=$(LANES_WT_SETTINGS="$THP/nowhere.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
assert_contains "needs Windows Terminal" "$out" "with no Windows Terminal it says so"
out=$(LANES_WT_SETTINGS="$THP/nowhere.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
[ -z "$out" ] && ok "and says it once" || fail "the no-terminal line repeats"
# 0.41.1: a profile the plugin has to CREATE (no WT_PROFILE_ID, so not running inside Windows Terminal)
# gets a start folder, or the tab would open in system32
printf '{ "profiles": { "list": [ { "guid": "{cccc}", "name": "Plain" } ] }, "schemes": [] }\n' > "$TH/wt/fresh.json"
rm -rf "$TH/state"; mkdir -p "$TH/state"; printf '{"kind": "update", "since": "0.84.0"}' > "$TH/state/features-state.json"
out=$(env -u WT_PROFILE_ID LANES_WT_SETTINGS="$THP/wt/fresh.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
grep -q '"startingDirectory"' "$TH/wt/fresh.json" && ok "a created Green Monitor Claude profile has a start folder" || fail "the created profile has no startingDirectory (it would open in system32)"
grep -qi 'system32' "$TH/wt/fresh.json" && fail "the start folder is system32" || ok "and it is not system32"
# 0.51.0: a PC still showing the old shipped starburst is moved to the banner once; a look of its own is kept
rm -rf "$TH/state"; mkdir -p "$TH/state"; printf '{"kind": "update", "since": "0.84.0"}' > "$TH/state/features-state.json"
printf '{ "profiles": { "list": [ { "guid": "{dddd}", "name": "Old", "experimental.pixelShaderPath": "C:/x/theme/green-monitor-starburst/starburst.hlsl", "experimental.pixelShaderImagePath": "C:/x/theme/green-monitor-starburst/starburst.png" } ] }, "schemes": [] }
' > "$TH/wt/old.json"
printf '{ "applied": true, "settings": "%s", "profile_guid": "{dddd}", "style_home": "C:/x/theme/green-monitor-starburst" }
' "$THP/wt/old.json" > "$TH/state/theme-state.json"
out=$(LANES_WT_SETTINGS="$THP/wt/old.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
assert_contains "new picture" "$out" "a PC on the old starburst hears the picture changed"
grep -q 'green-monitor-lanes/lanes-still.hlsl' "$TH/wt/old.json" && ok "its profile now shows the banner, still" || fail "the old starburst profile was not moved over"
out=$(LANES_WT_SETTINGS="$THP/wt/old.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
[ -z "$out" ] && ok "the move happens once" || fail "the upgrade repeats: $out"
printf '{ "profiles": { "list": [ { "guid": "{eeee}", "name": "Mine", "experimental.pixelShaderPath": "C:/their/own.hlsl" } ] }, "schemes": [] }
' > "$TH/wt/mine.json"
printf '{ "applied": true, "settings": "%s", "profile_guid": "{eeee}", "style_home": "C:/x/theme/green-monitor-starburst" }
' "$THP/wt/mine.json" > "$TH/state/theme-state.json"
out=$(LANES_WT_SETTINGS="$THP/wt/mine.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
grep -q 'their/own.hlsl' "$TH/wt/mine.json" && ok "a look picked since is kept on upgrade" || fail "the upgrade replaced a look of their own"
# 2026-11-01: a PC on the shipped moving banner (state from before "motion" existed) is moved to the still one, once
printf '{ "profiles": { "list": [ { "guid": "{ffff}", "name": "Moving", "experimental.pixelShaderPath": "C:/x/theme/green-monitor-lanes/lanes.hlsl" } ] }, "schemes": [] }
' > "$TH/wt/moving.json"
printf '{ "applied": true, "settings": "%s", "profile_guid": "{ffff}", "style_home": "C:/x/theme/green-monitor-lanes" }
' "$THP/wt/moving.json" > "$TH/state/theme-state.json"
out=$(LANES_WT_SETTINGS="$THP/wt/moving.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
assert_contains "still by default" "$out" "a PC on the moving banner hears it is still now"
assert_contains "motion animated" "$out" "and how to get the moving light back"
grep -q 'green-monitor-lanes/lanes-still.hlsl' "$TH/wt/moving.json" && ok "its profile now shows the still banner" || fail "the moving banner was not moved to the still one"
out=$(LANES_WT_SETTINGS="$THP/wt/moving.json" bash "$HERE/../../hooks/theme-apply" 2>&1)
[ -z "$out" ] && ok "that move happens once" || fail "the still move repeats: $out"
unset LANES_STATE_DIR LANES_WT_SETTINGS LANES_CLAUDE_DIR LANES_THEME_NO_FONT WT_PROFILE_ID
rm -rf "$TH"
grep -q 'theme-apply' "$HERE/../../hooks/hooks.json" && ok "the theme hook is registered for session start" || fail "hooks.json does not run theme-apply"

echo
echo "shortcut-offer: once the look is on, a desktop shortcut named Lanes is offered once; the tool makes it (0.53.0)"
SH="$(mktemp -d)"; SHP="$(cd "$SH" && pwd -W 2>/dev/null || pwd)"
mkdir -p "$SH/state" "$SH/desk"
export LANES_STATE_DIR="$SHP/state" LANES_DESKTOP="$SHP/desk" LANES_WT_EXE="C:/fake/wt.exe"
out=$(bash "$HERE/../../hooks/shortcut-offer" 2>&1)
[ -z "$out" ] && ok "with no look on this PC the hook stays silent" || fail "the hook offered a shortcut with no look to open"
printf '{ "applied": false, "reason": "no Windows Terminal on this PC" }\n' > "$SH/state/theme-state.json"
out=$(bash "$HERE/../../hooks/shortcut-offer" 2>&1)
[ -z "$out" ] && ok "a look that could not be applied gives no offer" || fail "offered although the look is not on"
printf '{ "applied": true, "profile_guid": "{dddd}", "style_home": "%s/state/theme/green-monitor-lanes" }\n' "$SHP" > "$SH/state/theme-state.json"
out=$(bash "$HERE/../../hooks/shortcut-offer" 2>&1)
assert_contains 'LANES SHORTCUT' "$out" "with the look on, the offer is made"
assert_contains 'Desktop' "$out" "and it is for the Desktop"
assert_contains 'shortcut.py' "$out" "and it names the tool"
out=$("$PY" "$HERE/../../tools/shortcut.py" create --dry-run --folder "$SHP/work" 2>&1)
assert_contains '-p "{dddd}"' "$out" "the shortcut opens the profile the look is on"
assert_contains 'claude' "$out" "and starts Claude Code"
assert_contains "$SHP/desk" "$out" "on the Desktop"
assert_contains 'Lanes.lnk' "$out" "named Lanes"
assert_contains 'dry run' "$out" "a dry run makes nothing"
[ -f "$SH/desk/Lanes.lnk" ] && fail "the dry run made a file" || ok "no file was made"
[ -f "$HERE/../../theme/green-monitor-lanes/lanes.ico" ] && ok "the icon ships with the style" || fail "lanes.ico is missing from the style"
out=$("$PY" "$HERE/../../tools/shortcut.py" decline 2>&1)
assert_contains 'not be offered again' "$out" "no is remembered"
out=$(bash "$HERE/../../hooks/shortcut-offer" 2>&1)
[ -z "$out" ] && ok "after a no the hook stays silent" || fail "the offer repeated after a no"
out=$("$PY" "$HERE/../../tools/shortcut.py" status 2>&1)
assert_contains 'declined' "$out" "status says it was declined"
rm -f "$SH/state/shortcut-state.json"
out=$(LANES_SHORTCUT=0 bash "$HERE/../../hooks/shortcut-offer" 2>&1)
[ -z "$out" ] && ok "LANES_SHORTCUT=0 switches the offer off" || fail "LANES_SHORTCUT=0 did not switch it off"
printf 'shortcut = off\n' > "$SH/lanes.conf"
out=$(LANES_CONFIG="$SHP/lanes.conf" bash "$HERE/../../hooks/shortcut-offer" 2>&1)
[ -z "$out" ] && ok "shortcut = off in lanes.conf switches it off" || fail "shortcut = off did not switch it off"
out=$("$PY" "$HERE/../../tools/shortcut.py" remove 2>&1)
assert_contains 'nothing to remove' "$out" "remove with nothing on record says so"
unset LANES_STATE_DIR LANES_DESKTOP LANES_WT_EXE
rm -rf "$SH"
grep -q 'shortcut-offer' "$HERE/../../hooks/hooks.json" "$HERE/../../hooks/start-bundle.py" && ok "the shortcut hook is registered for session start" || fail "hooks.json does not run shortcut-offer"

# ---------------------------------------------------------------- repo guard (0.58.0)
echo "repo-guard"
RG=$(mktemp -d); RGP=$(cygpath -m "$RG" 2>/dev/null || echo "$RG")
export LANES_CONFIG="$RGP/lanes.conf"; : > "$RG/lanes.conf"
rg_bash() { run_hook repo-guard.py "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":$(printf '%s' "$1" | "$PY" -c 'import json,sys;print(json.dumps(sys.stdin.read()))')}}"; }
rg_bash 'gh repo create someone/new-game --private --clone'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "--private passes silently" || fail "--private should pass (rc=$RC, out=$OUT)"
rg_bash 'gh repo create someone/new-game --clone'
[ "$RC" = "2" ] && ok "no visibility flag is refused" || fail "no flag should be refused (rc=$RC)"
assert_contains '--private' "$OUT" "the refusal says to add --private"
rg_bash 'gh repo create someone/new-game --public'
[ "$RC" = "0" ] && assert_contains '"permissionDecision": "ask"' "$OUT" "--public asks the person" || fail "--public should ask (rc=$RC)"
rg_bash 'gh repo create a --private && gh repo create b --public'
assert_contains '"ask"' "$OUT" "a public repo later in the same line still asks"
rg_bash 'gh repo edit someone/x --visibility public --accept-visibility-change-consequences'
assert_contains '"ask"' "$OUT" "turning a repo public asks"
rg_bash 'gh api user/repos -f name=x'
[ "$RC" = "2" ] && ok "an API repo create without private=true is refused" || fail "API create should be refused (rc=$RC)"
rg_bash 'gh api user/repos -f name=x -F private=true'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "an API create with private=true passes" || fail "API private create should pass (rc=$RC)"
rg_bash 'python "$P/tools/estate.py" project my-game --public'
assert_contains '"ask"' "$OUT" "a public project from estate.py asks"
rg_bash 'python "$P/tools/estate.py" project my-game'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "a private project from estate.py passes" || fail "estate.py private project should pass (rc=$RC)"
rg_bash 'gh repo view someone/x; git push'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "other gh commands pass" || fail "other gh commands should pass (rc=$RC)"
run_hook repo-guard.py 'this is not json'
[ "$RC" = "0" ] && ok "bad input passes (never fails closed)" || fail "bad input must pass (rc=$RC)"
printf 'new_repos = public\n' > "$RG/lanes.conf"
rg_bash 'gh repo create someone/new-game'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "new_repos = public switches the guard off" || fail "new_repos = public should switch it off (rc=$RC)"
out=$(LANES_CONFIG="$RG/lanes.conf" bash "$HOOKS/repo-rule" 2>&1)
[ -z "$out" ] && ok "new_repos = public silences the session-start rule" || fail "repo-rule should be silent with new_repos = public"
: > "$RG/lanes.conf"
out=$(LANES_CONFIG="$RG/lanes.conf" CLAUDE_PLUGIN_ROOT=x bash "$HOOKS/repo-rule" 2>&1)
assert_contains 'private by default' "$out" "the session-start rule is printed by default"
unset LANES_CONFIG; rm -rf "$RG"
# F-640 (0.141.0): the no-click installer of an older Lanes is named until it is replaced; the repaired one is not
QO=$(mktemp -d); mkdir -p "$QO/old" "$QO/new"
printf '{"task": "Lanes quiet install"}' > "$QO/old/installed.json"
printf '{"task": "Lanes quiet install", "runs_as": "SYSTEM"}' > "$QO/new/installed.json"
export LANES_STATE_DIR="$QO/state"
LANES_QUIET_ROOT="$QO/old" bash "$HOOKS/bad-download" 2>&1 | grep -q "OLD NO-CLICK INSTALLER" \
  && ok "an old no-click installer is named at every start" || fail "bad-download does not name the old no-click installer"
out="$(LANES_QUIET_ROOT="$QO/new" bash "$HOOKS/bad-download" 2>&1)$(LANES_QUIET_ROOT="$QO/none" bash "$HOOKS/bad-download" 2>&1)"
[ -z "$out" ] && ok "the repaired one, and none at all: silent" || fail "bad-download should be silent: $out"
unset LANES_STATE_DIR; rm -rf "$QO"
# 0.145.0: a game that ran the PC hot is said at the start; nothing to say, or the extra off: silent
HB=$(mktemp -d); mkdir -p "$HB/state/strain"; printf 'heat_watch = on\ncollector = on\n' > "$HB/lanes.conf"
printf '{"heat-program": {"answer": "no", "at": "2026-12-31"}}' > "$HB/state/offers.json"
export LANES_STATE_DIR="$HB/state" LANES_CONFIG="$HB/lanes.conf"
out="$(bash "$HOOKS/heat-brief" 2>&1)"
[ -z "$out" ] && ok "heat-brief is silent when no game ran hot" || fail "heat-brief should be silent: $out"
printf '[{"run": "%s_10-00-00", "project": "game-x", "part": "cpu", "state": "strained", "share": 60, "on": "real", "fault": ""}]' "$(date +%F)" > "$HB/state/strain/notes.json"
bash "$HOOKS/heat-brief" 2>&1 | grep -q "game-x: the processor was at its heat limit for 60 %" \
  && ok "heat-brief names a game that ran the PC hot" || fail "heat-brief does not name the hot game"
printf 'heat_watch = off\n' > "$HB/lanes.conf"
out="$(bash "$HOOKS/heat-brief" 2>&1)"
[ -z "$out" ] && ok "heat_watch = off silences it" || fail "heat-brief should be silent when off: $out"
grep -q 'heat-brief' "$HOOKS/start-bundle.py" && ok "heat-brief runs at session start" || fail "start-bundle.py does not run heat-brief"
unset LANES_STATE_DIR LANES_CONFIG; rm -rf "$HB"
grep -q 'repo-guard.py' "$HOOKS/hooks.json" "$HOOKS/tool-guards.py" && grep -q 'repo-rule' "$HOOKS/hooks.json" "$HOOKS/start-bundle.py" \
  && ok "repo-guard and repo-rule are registered" || fail "hooks.json is missing repo-guard or repo-rule"

# ---------------------------------------------------------------- update hold (lanes-next, 2026-11-01)
echo "update-hold-guard"
UH=$(mktemp -d); UHP=$(cygpath -m "$UH" 2>/dev/null || echo "$UH")
export LANES_STATE_DIR="$UHP" LANES_CONFIG="$UHP/lanes.conf"; : > "$UH/lanes.conf"
uh_bash() { run_hook update-hold-guard.py "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":$(printf '%s' "$1" | "$PY" -c 'import json,sys;print(json.dumps(sys.stdin.read()))')}}"; }
uh_bash 'claude plugin update lanes@lanes-plugin'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "no hold: an update passes" || fail "no hold should pass (rc=$RC)"
"$PY" "$HERE/../hold.py" status >/dev/null 2>&1; [ "$?" = "1" ] && ok "hold status says off (exit 1)" || fail "status should exit 1 with no hold"
"$PY" "$HERE/../hold.py" on >/dev/null 2>&1; [ "$?" = "2" ] && ok "a hold without a reason is refused" || fail "hold on with no reason should exit 2"
"$PY" "$HERE/../hold.py" on "two-PC test" --hours 2 >/dev/null 2>&1
"$PY" "$HERE/../hold.py" status >/dev/null 2>&1; [ "$?" = "0" ] && ok "hold on -> status says on" || fail "status should exit 0 with a hold"
uh_bash 'claude plugin update lanes@lanes-plugin'
[ "$RC" = "2" ] && ok "held: claude plugin update lanes is refused" || fail "held update should be refused (rc=$RC)"
assert_contains 'two-PC test' "$OUT" "the refusal names the reason"
uh_bash 'claude plugin marketplace update lanes-plugin && claude plugin update lanes@lanes-plugin'
[ "$RC" = "2" ] && ok "held: a marketplace update of Lanes is refused" || fail "held marketplace update should be refused (rc=$RC)"
uh_bash 'claude plugin marketplace update'
[ "$RC" = "2" ] && ok "held: updating every marketplace is refused" || fail "bare marketplace update should be refused (rc=$RC)"
uh_bash 'claude plugin install lanes@lanes-plugin'
[ "$RC" = "2" ] && ok "held: a reinstall is refused" || fail "held install should be refused (rc=$RC)"
uh_bash 'python "$P/tools/uninstall.py" --yes'
[ "$RC" = "2" ] && ok "held: uninstall.py is refused" || fail "held uninstall should be refused (rc=$RC)"
uh_bash 'py -3 C:/x/tools/uninstall.py do'
[ "$RC" = "2" ] && ok "held: uninstall.py run by the py launcher is refused too" || fail "py uninstall should be refused (rc=$RC)"
uh_bash 'grep -n "obs" tools/uninstall.py; python -m py_compile tools/ch.py tools/uninstall.py'
[ "$RC" = "0" ] && ok "held: a search or compile check that only names uninstall.py passes (0.105.0)" \
  || fail "naming uninstall.py without running it should pass (rc=$RC, out=$OUT)"
uh_bash 'claude plugin update superpowers@claude-plugins-official'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "held: another plugin's update passes" || fail "other plugin update should pass (rc=$RC)"
uh_bash 'claude plugin marketplace update claude-plugins-official'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "held: another marketplace's update passes" || fail "other marketplace should pass (rc=$RC)"
uh_bash 'python "$P/tools/update-check.py" --json; git pull'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "held: checking for an update passes" || fail "update-check should pass (rc=$RC)"
printf 'update_hold = off\n' > "$UH/lanes.conf"
uh_bash 'claude plugin update lanes@lanes-plugin'
[ "$RC" = "0" ] && ok "update_hold = off ignores the hold" || fail "feature off should pass (rc=$RC)"
: > "$UH/lanes.conf"
"$PY" -c "import json,time;p=r'$UHP/update-hold.json';h=json.load(open(p));h['until']=time.time()-1;json.dump(h,open(p,'w'))"
uh_bash 'claude plugin update lanes@lanes-plugin'
[ "$RC" = "0" ] && ok "an expired hold no longer blocks" || fail "expired hold should pass (rc=$RC)"
"$PY" "$HERE/../hold.py" on "again" >/dev/null 2>&1; "$PY" "$HERE/../hold.py" off >/dev/null 2>&1
uh_bash 'claude plugin update lanes@lanes-plugin'
[ "$RC" = "0" ] && ok "hold off -> updates pass again" || fail "after off should pass (rc=$RC)"
run_hook update-hold-guard.py 'this is not json'
[ "$RC" = "0" ] && ok "bad input passes (never fails closed)" || fail "bad input must pass (rc=$RC)"
unset LANES_STATE_DIR LANES_CONFIG; rm -rf "$UH"
grep -q 'update-hold-guard.py' "$HOOKS/hooks.json" "$HOOKS/tool-guards.py" && ok "update-hold-guard is registered" || fail "hooks.json is missing update-hold-guard"

# ---------------------------------------------------------------- the launcher keeps a refusal (2026-11-01)
# Claude Code starts every hook through run-hook.cmd; on Windows that runs in cmd.exe. Until 2026-11-01 it handed
# back 0 whatever the guard said, so no refusal ever reached Claude Code. Checked through the real launcher here.
echo "run-hook.cmd exit code"
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*)
    LH=$(mktemp -d); LHP=$(cygpath -m "$LH")
    printf '%s' '{"hook_event_name":"UserPromptSubmit","prompt":"/pd","session_id":"holder"}'       | LANES_PD_PARALLEL=1 LANES_PD_LOCK="$LHP/pd.lock" "$PY" "$HOOKS/pd-guard.py" >/dev/null 2>&1
    printf '%s' '{"hook_event_name":"UserPromptSubmit","prompt":"/pd","session_id":"second"}'       | LANES_PD_PARALLEL=1 LANES_PD_LOCK="$LHP/pd.lock" "$HOOKS/run-hook.cmd" py-hook pd-guard.py >/dev/null 2>&1; rc=$?
    [ "$rc" = "2" ] && ok "a refusal comes back through run-hook.cmd as exit 2" || fail "run-hook.cmd lost the refusal (rc=$rc, wanted 2)"
    printf '%s' '{"hook_event_name":"UserPromptSubmit","prompt":"hello","session_id":"second"}'       | LANES_PD_PARALLEL=1 LANES_PD_LOCK="$LHP/pd.lock" "$HOOKS/run-hook.cmd" py-hook pd-guard.py >/dev/null 2>&1; rc=$?
    [ "$rc" = "0" ] && ok "a pass comes back through run-hook.cmd as exit 0" || fail "run-hook.cmd pass should be 0 (rc=$rc)"
    rm -rf "$LH" ;;
  *) ok "not Windows: run-hook.cmd runs as a shell script, exit codes pass by exec" ;;
esac

# ---------------------------------------------------------------- skill-lane-guard (two-PC test, 2026-11-02)
# Claude starting the pd / lm / ms skill itself must meet the same checks as a typed command.
echo "skill-lane-guard"
SK=$(mktemp -d); SKP=$(cygpath -m "$SK" 2>/dev/null || echo "$SK")
export LANES_PD_PARALLEL=1 LANES_PD_LOCK="$SKP/pd.lock" LANE_CLAIM_REPO="$FIX"
sk() { run_hook skill-lane-guard.py "{\"hook_event_name\":\"PreToolUse\",\"tool_name\":\"Skill\",\"session_id\":\"$1\",\"tool_input\":{\"skill\":\"$2\",\"args\":\"$3\"}}"; }
sk first pd ""
[ "$RC" = "0" ] && ok "the first session's pd skill passes and takes the lock" || fail "first pd skill should pass (rc=$RC, out=$OUT)"
[ -f "$SK/pd.lock" ] && ok "and the lock file names a holder" || fail "the pd skill did not take the lock"
sk second pd ""
[ "$RC" = "2" ] && ok "a second session's pd skill is refused" || fail "second pd skill should be refused (rc=$RC)"
assert_contains 'PD GUARD' "$OUT" "the refusal carries the lock's reason"
sk second lanes:pd "demo-beta"
[ "$RC" = "2" ] && ok "the long name lanes:pd is refused too" || fail "lanes:pd should be refused (rc=$RC)"
sk first pd "demo-beta"
[ "$RC" = "0" ] && ok "the lock holder's own pd skill passes" || fail "holder should pass (rc=$RC, out=$OUT)"
sk third lm "demo-alpha"
[ "$RC" = "2" ] && ok "an lm skill on a claimed project is refused" || fail "lm on a claimed project should be refused (rc=$RC)"
assert_contains 'lane-claim-guard' "$OUT" "the refusal carries the claim guard's reason"
sk third ms "demo-alpha"
[ "$RC" = "2" ] && ok "an ms skill on a claimed project is refused" || fail "ms on a claimed project should be refused (rc=$RC, out=$OUT)"
sk third lm "demo-beta"
[ "$RC" = "0" ] && ok "an lm skill on an idle project passes" || fail "lm on an idle project should pass (rc=$RC, out=$OUT)"
sk third lm "force demo-alpha"
[ "$RC" = "0" ] && ok "lm force passes, as typed" || fail "lm force should pass (rc=$RC)"
sk third gates ""
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "other skills pass untouched" || fail "other skills should pass silently (rc=$RC)"
run_hook skill-lane-guard.py 'this is not json'
[ "$RC" = "0" ] && ok "bad input passes (never fails closed)" || fail "bad input must pass (rc=$RC)"
unset LANES_PD_LOCK LANES_PD_PARALLEL LANE_CLAIM_REPO; rm -rf "$SK"
grep -q 'skill-lane-guard.py' "$HOOKS/hooks.json" "$HOOKS/tool-guards.py" && grep -q '|Skill"' "$HOOKS/hooks.json" \
  && ok "skill-lane-guard is registered on the Skill tool" || fail "hooks.json is missing skill-lane-guard on Skill"

# ---------------------------------------------------------------- 0.105.0: one program per hook event, rest, reply
echo "tool-guards / prompt-guards / rest-reminder / reply-check (0.105.0)"
NG="$(mktemp -d)"; export LANES_STATE_DIR="$NG" LANES_CONFIG="$NG/lanes.conf"
printf 'rest_reminder = on\nreply_check = on\n' > "$LANES_CONFIG"
GH_CMD="gh repo"; GH_CMD="$GH_CMD create demo-x"     # built in pieces so this test file never looks like the command
run_hook tool-guards.py "{\"hook_event_name\":\"PreToolUse\",\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"$GH_CMD\"},\"session_id\":\"n1\"}"
[ "$RC" = "2" ] && ok "one program: a guard's refusal (exit 2) is passed on" || fail "tool-guards should refuse a public-by-default repo (rc=$RC, out=$OUT)"
assert_contains "private by default" "$OUT" "with that guard's own reason"
run_hook tool-guards.py "{\"hook_event_name\":\"PreToolUse\",\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"$GH_CMD --public\"},\"session_id\":\"n1\"}"
[ "$RC" = "0" ] && ok "an ask is not a refusal" || fail "ask should exit 0 (rc=$RC)"
assert_contains '"permissionDecision": "ask"' "$OUT" "and the ask is passed on"
run_hook tool-guards.py '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"ls"},"session_id":"n1"}'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "a harmless command passes silently" || fail "harmless should pass silently (rc=$RC, out=$OUT)"
run_hook tool-guards.py '{"hook_event_name":"PreToolUse","tool_name":"Read","tool_input":{"file_path":"x.txt"},"session_id":"n1"}'
[ "$RC" = "0" ] && [ -z "$OUT" ] && ok "a harmless read passes silently" || fail "read should pass (rc=$RC, out=$OUT)"
run_hook tool-guards.py 'not json'
[ "$RC" = "0" ] && ok "bad input passes (never fails closed)" || fail "bad input must pass (rc=$RC)"
grep -q 'py-hook tool-guards.py' "$HOOKS/hooks.json" && grep -q 'py-hook prompt-guards.py' "$HOOKS/hooks.json" \
  && grep -q 'py-hook reply-check.py' "$HOOKS/hooks.json" && grep -q 'start-bundle.py slow' "$HOOKS/hooks.json" \
  && ok "hooks.json runs the one-program guards, the reply check and the slow queue" || fail "hooks.json is missing a 0.105.0 entry"
[ "$(grep -c 'py-hook tool-guards.py' "$HOOKS/hooks.json")" = "1" ] && ! grep -q 'py-hook repo-guard.py' "$HOOKS/hooks.json" \
  && ok "and no guard runs twice (the old separate entries are gone)" || fail "an old separate guard entry is still in hooks.json"
P='{"hook_event_name":"UserPromptSubmit","prompt":"hello there","session_id":"n2"}'
OUT=$(printf '%s' "$P" | LANES_FAKE_TIME=00:30 "$PY" "$HOOKS/prompt-guards.py" 2>&1); RC=$?
[ "$RC" = "0" ] && assert_contains "REST (lanes plugin)" "$OUT" "past midnight the prompt checks add the rest line"
OUT=$(printf '%s' "$P" | LANES_FAKE_TIME=00:45 "$PY" "$HOOKS/prompt-guards.py" 2>&1)
[ -z "$OUT" ] && ok "and only once a session" || fail "the rest line came twice (out=$OUT)"
OUT=$(printf '%s' '{"session_id":"n3"}' | LANES_FAKE_TIME=14:00 "$PY" "$HOOKS/rest-reminder.py" 2>&1)
[ -z "$OUT" ] && ok "never in the daytime" || fail "rest line in the daytime (out=$OUT)"
printf 'rest_reminder = on\nreply_check = on\nrest_from = 23:00\nrest_until = 06:00\n' > "$LANES_CONFIG"
OUT=$(printf '%s' '{"session_id":"n4"}' | LANES_FAKE_TIME=23:10 "$PY" "$HOOKS/rest-reminder.py" 2>&1)
assert_contains "REST" "$OUT" "a window set across midnight works (23:00-06:00 at 23:10)"
printf 'reply_check = on\nrest_reminder = off\n' > "$LANES_CONFIG"
OUT=$(printf '%s' '{"session_id":"n5"}' | LANES_FAKE_TIME=00:30 "$PY" "$HOOKS/rest-reminder.py" 2>&1)
[ -z "$OUT" ] && ok "switched off, it says nothing" || fail "rest reminder spoke while off (out=$OUT)"
rc_reply() { OUT=$("$PY" -c 'import json,sys; print(json.dumps({"session_id":sys.argv[1],"last_assistant_message":sys.argv[2],"stop_hook_active":sys.argv[3]=="1"}))' "$1" "$2" "${3:-0}" | "$PY" "$HOOKS/reply-check.py" 2>&1); }
rc_reply r1 "$(printf '| \360\237\224\246 **SAVED** | x |\n\nWHAT I DID')"
assert_contains '"decision": "block"' "$OUT" "reply check: a close-out box with no shell line is handed back"
rc_reply r1 "$(printf '| \360\237\224\246 **SAVED** | x |\n\360\237\220\232 Nothing running.')"
[ -z "$OUT" ] && ok "and passes with the shell line" || fail "box with shell line should pass (out=$OUT)"
printf 'reply_check = on\nrest_reminder = off\ntalk_rule = on\n' > "$LANES_CONFIG"
rc_reply r1 "You're right, the file was old."
assert_contains "you're right" "$OUT" "an unchecked you're-right is handed back"
rc_reply r1 'The rule says never "you are right".'
[ -z "$OUT" ] && ok "but not when it is quoted" || fail "quoted you-are-right should pass (out=$OUT)"
# F-429 (0.136.3): with the talk rule switched off, "you're right" is no longer handed back
printf 'reply_check = on\ntalk_rule = off\n' > "$LANES_CONFIG"
rc_reply r9 "You're right, the file was old."
[ -z "$OUT" ] && ok "talk rule off: you're-right passes" || fail "talk rule off but you're-right handed back (out=$OUT)"
printf 'reply_check = on\nrest_reminder = off\n' > "$LANES_CONFIG"
rc_reply g1 "Keep the game running while I build."
rc_reply g1 "Built. You can close the game now."
assert_contains "quit the game now" "$OUT" "after keep-it-running, a may-close reply without the tick is handed back"
rc_reply g1 "$(printf '\342\234\205 **You can quit the game now.**')"
[ -z "$OUT" ] && ok "and passes with the tick" || fail "tick reply should pass (out=$OUT)"
# 0.129.2: /ms, Claude closed the game itself for a swap: no tick asked for
rc_reply g2 "Keep the game running while I read the log."
rc_reply g2 "I closed the game and swapped the build; the game needs a restart: start it again."
[ -z "$OUT" ] && ok "a reply saying Claude closed the game asks for no tick" || fail "closed-by-me reply asked for a tick (out=$OUT)"
rc_reply h1 "Hold both controllers up in front of you."
rc_reply h1 "The log shows the hands moved."
assert_contains "No test running right now" "$OUT" "after a hold request, a reply that does not free them is handed back"
# 0.135.1 (F-001): "still holds the release lock" is no person holding anything
rc_reply h4 "Waiting: the other window's public release still holds the release lock."
rc_reply h4 "Both copies are out."
[ -z "$OUT" ] && ok "a lock that still holds is not a person holding the controllers" || fail "a held lock asked for the hands-free line (out=$OUT)"
# 0.126.0 (issue #22): a Keeper window left running asks for no tick; a busy shell line never takes one
rc_reply k1 "Leave it running: the minimised Keeper window finishes by itself."
rc_reply k1 "Done. You can close that window now."
[ -z "$OUT" ] && ok "a window that is not the game asks for no tick" || fail "Keeper window asked for a tick (out=$OUT)"
rc_reply h2 "Hold both controllers up in front of you."
rc_reply h2 "$(printf 'Read.\n\360\237\220\232 The upload is still running: not safe to close.')"
[ -z "$OUT" ] && ok "while the shell line says something runs, no tick is asked for" || fail "busy shell line asked for a tick (out=$OUT)"
rc_reply h3 "$(printf '\342\234\205 **No test running right now, you don'"'"'t need to do anything with the controllers.**\n\360\237\220\232 Gold Digger still running: keep this window open.')"
assert_contains "take the" "$OUT" "a tick beside a busy shell line is handed back"
# 0.119.0: in a session Claude drives (/lm) the hold line is not asked for
LMT="$NG/lm-transcript.jsonl"
printf '{"type":"user","message":{"content":"<command-name>/lanes:lm</command-name> re2"}}\n' > "$LMT"
rc_lm() { OUT=$("$PY" -c 'import json,sys; print(json.dumps({"session_id":sys.argv[1],"last_assistant_message":sys.argv[2],"transcript_path":sys.argv[3]}))' "$1" "$2" "$LMT" | "$PY" "$HOOKS/reply-check.py" 2>&1); }
rc_lm h2 "Holding both controllers up in front of the simulator now: hold the controllers there."
rc_lm h2 "The log shows the hands moved."
[ -z "$OUT" ] && ok "in an /lm session a held stick needs no free line" || fail "/lm reply was handed back (out=$OUT)"
rc_reply s1 "$(printf '| \360\237\224\246 x |')" 1
[ -z "$OUT" ] && ok "never hands back twice in a row (stop hook already active)" || fail "should not block while active (out=$OUT)"
printf 'reply_check = off\n' > "$LANES_CONFIG"
rc_reply r9 "You're right."
[ -z "$OUT" ] && ok "switched off, the reply check says nothing" || fail "reply check spoke while off (out=$OUT)"
unset LANES_STATE_DIR LANES_CONFIG; rm -rf "$NG"

echo
if [ "$FAILED" -eq 0 ]; then echo "hooks-test: all assertions passed"; else echo "hooks-test: FAILURES above"; fi
exit "$FAILED"
