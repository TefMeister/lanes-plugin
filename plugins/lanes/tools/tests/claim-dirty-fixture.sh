#!/usr/bin/env bash
# claim-dirty-fixture.sh - one window's unsaved board edit no longer blocks another window's claim (0.131.0).
# 2026-12-03, Build PC: a /pd claim was refused because the f4decomp window had an unsaved board edit in the same
# clone ("git pull --rebase refused"). Now the claim is committed straight onto GitHub's copy, the other window's
# files are not read, moved or stashed, and the claim's own file being edited still refuses.
#   bash tools/tests/claim-dirty-fixture.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOLS="$(cd "$HERE/.." && pwd)"
T="$(mktemp -d)"; T="$(cygpath -m "$T" 2>/dev/null || echo "$T")"; trap 'rm -rf "$T"' EXIT
FAILED=0; N=0
ok()   { N=$((N+1)); printf '  ok    %s\n' "$1"; }
fail() { N=$((N+1)); printf '  FAIL  %s\n' "$1"; FAILED=1; }
unset GATE_ROLE LANES_BOARD
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
export LANES_SAID_LOG=""                 # never this window's own talk
export LANES_STATE_DIR="$T/own-state"   # never this PC's real locks and holds (own_state_test.py)

git init -q -b main "$T/seed" 2>/dev/null || { git init -q "$T/seed"; git -C "$T/seed" checkout -q -b main; }
mkdir -p "$T/seed/status"
printf '# demo\n\nOPEN (2026-01-01): none\n' > "$T/seed/status/demo.md"
printf '# other\n\nOPEN (2026-01-01): none\n' > "$T/seed/status/other.md"
git -C "$T/seed" add -A && git -C "$T/seed" commit -qm init
git clone -q --bare "$T/seed" "$T/origin.git"
git clone -q "$T/origin.git" "$T/pc"; git clone -q "$T/origin.git" "$T/look"
printf 'role = HOME\nmachine_name = PC1\nboard = %s\n' "$T/pc" > "$T/a.conf"
claim() { LANES_CONFIG="$T/a.conf" bash "$TOOLS/lane-claim.sh" "$@" --repo "$T/pc" 2>&1; }
on_github() { git -C "$T/origin.git" show "main:status/$1.md"; }

echo "another window's unsaved edit elsewhere in the clone"
printf '# other\n\nOPEN (2026-01-02): a half-written row\n' > "$T/pc/status/other.md"   # the f4decomp window's work
out=$(claim take /pd demo); rc=$?
[ $rc -eq 0 ] && ok "the claim is taken (exit 0)" || fail "the claim was refused: $out"
echo "$out" | grep -q "CLAIMED: LIVE: /pd" && ok "and says CLAIMED" || fail "no CLAIMED line: $out"
on_github demo | grep -q '^LIVE: /pd' && ok "the claim is on GitHub" || fail "not on GitHub: $(on_github demo)"
grep -q "a half-written row" "$T/pc/status/other.md" && ok "the other window's unsaved edit is untouched" \
  || fail "the other window's edit was lost"
[ -z "$(git -C "$T/pc" stash list)" ] && ok "nothing was stashed" || fail "something was stashed"
on_github other | grep -q "a half-written row" && fail "the unsaved edit went to GitHub" || ok "the unsaved edit stayed off GitHub"
grep -q '^LIVE: /pd' "$T/pc/status/demo.md" && ok "the clone itself caught up (its own files were not in the way)" \
  || fail "the clone did not catch up: $(cat "$T/pc/status/demo.md")"

echo "a second claim while the edit is still there"
out=$(claim take /pd demo); rc=$?
[ $rc -ne 0 ] && echo "$out" | grep -q "REFUSED" && ok "a live claim on the same game is still refused" || fail "rc=$rc $out"
echo "taking over by force needs the person's own word (0.141.2, F-619)"
export LANES_PG_ANY_OS=1
mkdir -p "$LANES_STATE_DIR/projects-held"
printf '{"session": "x", "since": %s, "last": %s}\n' "$(date +%s)" "$(date +%s)" > "$LANES_STATE_DIR/projects-held/demo.json"
typed() { printf '{"type": "user", "origin": {"kind": "human"}, "message": {"content": "%s"}}\n' "$1" > "$T/talk.jsonl"; }
typed "go on please"
out=$(LANES_SAID_LOG="$T/talk.jsonl" claim take /lm demo --force); rc=$?
[ $rc -ne 0 ] && echo "$out" | grep -q "nobody typed" && ok "--force nobody typed is refused while a window holds the game" || fail "rc=$rc $out"
out=$(LANES_SAID_LOG="$T/talk.jsonl" claim release /lm demo --force); rc=$?
[ $rc -ne 0 ] && on_github demo | grep -q '^LIVE: /pd' && ok "... and so is throwing the claim out" || fail "rc=$rc $out"
typed "/lm force demo"
out=$(LANES_SAID_LOG="$T/talk.jsonl" claim take /lm demo --force); rc=$?
[ $rc -eq 0 ] && on_github demo | grep -q '^LIVE: /lm' && ok "the person typed force: taken over" || fail "rc=$rc $out"
typed "go on please"; rm -f "$LANES_STATE_DIR/projects-held/demo.json"
out=$(LANES_SAID_LOG="$T/talk.jsonl" claim take /pd demo --force); rc=$?
[ $rc -eq 0 ] && on_github demo | grep -q '^LIVE: /pd' && ok "a claim no open window holds may still be freed without it" || fail "rc=$rc $out"
unset LANES_PG_ANY_OS

out=$(claim release /pd demo); rc=$?
[ $rc -eq 0 ] && ! on_github demo | grep -q '^LIVE:' && ok "release works the same way" || fail "release: rc=$rc $out"

echo "a claim pushed from elsewhere first"
git -C "$T/look" pull -q
printf '# demo\n\nLIVE: /lm 2099-01-01 10:00 PC9\nOPEN (2026-01-01): none\n' > "$T/look/status/demo.md"
git -C "$T/look" commit -qam "claim: /lm live on demo" && git -C "$T/look" push -q 2>/dev/null
out=$(claim take /pd demo); rc=$?
[ $rc -ne 0 ] && echo "$out" | grep -q "REFUSED" && ok "GitHub's newer claim is read, not the clone's stale copy" || fail "rc=$rc $out"

echo "a claim no open window holds gets a one-line way out (0.131.0)"
export LANES_STATE_DIR="$T/state"; mkdir -p "$LANES_STATE_DIR"
out=$(LANES_CONFIG="$T/a.conf" bash "$TOOLS/lane-claim.sh" check demo --repo "$T/pc" 2>&1)
echo "$out" | grep -q "no open window" && fail "another PC's claim (PC9) got the note: $out" || ok "another PC's claim gets no note"
git -C "$T/look" pull -q
printf '# demo\n\nLIVE: /lm 2099-01-01 10:00 PC1\nOPEN (2026-01-01): none\n' > "$T/look/status/demo.md"
git -C "$T/look" commit -qam "claim: /lm live on demo (PC1)" && git -C "$T/look" push -q 2>/dev/null
out=$(LANES_CONFIG="$T/a.conf" LANES_PG_ANY_OS=1 bash "$TOOLS/lane-claim.sh" check demo --repo "$T/pc" 2>&1)
echo "$out" | grep -q "no open window on this PC holds it now" && echo "$out" | grep -q "release /lm demo --force" \
  && ok "this PC's claim with no window holding it: one line with the release command" || fail "no note: $out"
mkdir -p "$LANES_STATE_DIR/projects-held"
printf '{"session": "x", "since": %s, "last": %s}\n' "$(date +%s)" "$(date +%s)" > "$LANES_STATE_DIR/projects-held/demo.json"
out=$(LANES_CONFIG="$T/a.conf" LANES_PG_ANY_OS=1 bash "$TOOLS/lane-claim.sh" check demo --repo "$T/pc" 2>&1)
echo "$out" | grep -q "no open window" && fail "a held game got the note: $out" || ok "a game a window still holds gets no note"
export LANES_STATE_DIR="$T/own-state"

echo "the claim's own file being edited still refuses"
git -C "$T/pc" checkout -q -- status/other.md
git -C "$T/pc" pull -q --rebase 2>/dev/null

echo "another Lanes save busy in the same clone for a moment (F-025, Workshop 2026-11-24)"
git -C "$T/look" pull -q; printf 'note\n' > "$T/look/notes.txt"
git -C "$T/look" add notes.txt && git -C "$T/look" commit -qm "another PC's save" && git -C "$T/look" push -q 2>/dev/null
touch "$T/pc/.git/index.lock"
( sleep 2; rm -f "$T/pc/.git/index.lock" ) &
out=$(claim take /pd other); rc=$?
wait
[ $rc -eq 0 ] && echo "$out" | grep -q "CLAIMED" && ok "a claim waits a moment for the other save and goes through" \
  || fail "refused while another save held the clone for 2 s: rc=$rc $out"
claim release /pd other >/dev/null

# F-813 (0.146.1): typed inside a second copy of the board, the claim says which copy it uses (and uses the real one)
git clone -q "$T/pc" "$T/second" 2>/dev/null; git -C "$T/second" remote set-url origin "$(git -C "$T/pc" config --get remote.origin.url)"
out=$(cd "$T/second" && claim list 2>&1)
echo "$out" | grep -q "second copy of the board" && ok "F-813: a claim typed in a second copy of the board says the real one is used" || fail "F-813: no word about the second copy: $out"
out=$(cd "$T/pc" && claim list 2>&1)
echo "$out" | grep -q "second copy of the board" && fail "F-813: the real board was called a second copy" || ok "F-813: in the board itself nothing is said"

printf 'an edit\n' >> "$T/pc/status/demo.md"
out=$(claim take /pd demo --force); rc=$?
[ $rc -ne 0 ] && echo "$out" | grep -q "uncommitted changes" && ok "refused: another session is editing that game's board" || fail "rc=$rc $out"
# F-812 (0.146.1): the refusal says the editor may be this very session, and the exact way out
echo "$out" | grep -q "this session's own last edits, or another window's" && echo "$out" | grep -q 'gitsave.py" save board -m' && echo "$out" | grep -q -- "-- status/" \
  && ok "F-812: the refusal names the way out: save the board file first, then run it again" || fail "F-812: the refusal does not say how to go on: $out"

echo
[ "$FAILED" = 0 ] && echo "claim-dirty-fixture: $N checks, 0 failed" || { echo "claim-dirty-fixture: FAILED"; exit 1; }
