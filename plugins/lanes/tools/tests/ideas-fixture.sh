#!/usr/bin/env bash
# ideas-fixture.sh - asserts the ideas tool does what its safety rules promise.
# Builds a throwaway ideas repo, board and project clones in a temp folder, and never reads or
# writes the real lanes.conf (LANES_CONFIG points at a scratch file).
#   bash tools/tests/ideas-fixture.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOL="$(cd "$HERE/.." && pwd)/ideas.py"
PY=""
for cand in python3 python py; do
  command -v "$cand" >/dev/null 2>&1 || continue
  "$cand" -c "" >/dev/null 2>&1 || continue
  PY="$cand"; break
done
[ -n "$PY" ] || { echo "ideas-fixture: no working python"; exit 2; }

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
FAILED=0; N=0
ok()   { N=$((N+1)); printf '  ok    %s\n' "$1"; }
fail() { N=$((N+1)); printf '  FAIL  %s\n' "$1"; FAILED=1; }
has()  { case "$2" in *"$1"*) ok "$3" ;; *) fail "$3 (expected: $1)" ;; esac; }
hasnt(){ case "$2" in *"$1"*) fail "$3 (did NOT expect: $1)" ;; *) ok "$3" ;; esac; }

I="$T/ideas"; R="$T/root"; B="$T/board"
mkdir -p "$I/inbox" "$I/pages" "$R/proj-a" "$R/proj-b" "$R/proj-c" "$R/proj-frozen" "$B/status"
git -C "$I" init -q
printf 'display_name = Tester\nideas_skip = proj-frozen\n' > "$T/lanes.conf"
export LANES_CONFIG="$T/lanes.conf" LANES_IDEAS="$I" LANES_ROOT="$R" LANES_BOARD="$B"
# 0.110.0: its own state folder too. Without it the fixture read this PC's real clash locks, and a lock left by a
# session that was cut off ("filing ideas is running on this PC") failed twenty checks here that had nothing wrong.
export LANES_STATE_DIR="$T/state"
for p in proj-a proj-b proj-frozen; do printf '# %s\n\nOPEN (2026-01-01): none\n' "$p" > "$B/status/$p.md"; done
printf '# proj-c\n\n\xe2\x8f\xb8\xef\xb8\x8f **PAUSED 2026-01-01:** someone else is making it\n' > "$B/status/proj-c.md"
printf -- '- **\xe2\x8f\xb8\xef\xb8\x8f PAUSED once, long ago** - resumed since\n' >> "$B/status/proj-b.md"
printf '# DUMP\n\nWrite below.\n\n<!-- write below this line -->\n' > "$I/DUMP.md"
run() { "$PY" "$TOOL" "$@" 2>&1; }

echo "check"
out=$(run check --no-issues); [ -z "$out" ] && ok "silent when nothing waits" || fail "silent when nothing waits (got: $out)"
printf '[a] first idea\n[b] second idea\n' >> "$I/DUMP.md"
out=$(run check --no-issues); has "2 line(s) in DUMP.md" "$out" "counts the waiting lines"
has "/lanes:ideas" "$out" "tells the session how to file them"
out=$(LANES_IDEAS="$T/nowhere" "$PY" "$TOOL" check --no-issues 2>&1; echo "rc=$?")
has "rc=0" "$out" "a missing ideas repo never fails the check"
hasnt "Traceback" "$out" "and prints no error"

echo "clear"
printf '[a] first idea\n\nfiled to pages/a.md\n' > "$I/inbox/2026-01-01-first.md"
out=$(run clear --from inbox/2026-01-01-first.md)
has "cleared 1 line" "$out" "clears the line that was saved"
has "[b] second idea" "$(cat "$I/DUMP.md")" "keeps the line that was NOT saved"
hasnt "[a] first idea" "$(cat "$I/DUMP.md")" "the saved line is gone from DUMP.md"
has "<!-- write below this line -->" "$(cat "$I/DUMP.md")" "the marker survives"
printf '[b] second idea\n' > "$T/outside.md"
out=$(run clear --from "$T/outside.md"); has "inbox/" "$out" "refuses a file outside inbox/"
has "[b] second idea" "$(cat "$I/DUMP.md")" "and clears nothing"

echo "sync"
cat > "$I/pages/a.md" <<'P'
# A
## Features
### Wanted thing
`[raw]` · `[not judged]`
body
### Already decided
`[settled]` · `[looks doable]`
### Sub-heading with no tags
text
P
cat > "$I/pages/all.md" <<'P'
# Everyone
### Shared thing
`[raw]` · `[not judged]`
P
printf 'a\tproj-a\nall\t*\nnone\t-\n' > "$I/repos.tsv"
out=$(run sync)
has "proj-a: 2 new" "$out" "a project gets its own raw idea plus the shared one"
has "proj-b: 1 new" "$out" "* reaches another active project, even one whose history mentions a pause"
hasnt "proj-c" "$out" "* skips a PAUSED project"
hasnt "proj-frozen" "$out" "* skips a project in ideas_skip"
[ -f "$R/proj-a/ideas/fresh/a--wanted-thing.md" ] && ok "the idea file is written" || fail "the idea file is written"
[ ! -f "$R/proj-a/ideas/fresh/a--already-decided.md" ] && ok "a settled idea is not offered" || fail "a settled idea is not offered"
out=$(run sync); has "nothing new" "$out" "a second sync adds nothing"

echo "list + pick"
out=$(run list proj-a)
has "1. Wanted thing" "$out" "list numbers the ideas in page order"
has "(every-project reminder, not new)" "$out" "a shared idea is marked as a reminder, not new"
has "dropped for proj-a only" "$out" "the header says a drop is for this project only"
out=$(run pick proj-a 1)
has "CHOSEN" "$out" "the picked number is kept"
has "DROPPED" "$out" "the rest are dropped"
has "Chosen by Tester" "$(cat "$R/proj-a/ideas/chosen/a--wanted-thing.md")" "the display name is recorded"
has "[settled]" "$(cat "$I/pages/a.md")" "a single-project idea's tag follows the pick"
has "Shared thing" "$(cat "$I/decisions.md")" "the decision is logged in the ideas repo"
[ -f "$R/proj-b/ideas/fresh/all--shared-thing.md" ] && ok "a shared idea answered in one project stays waiting in the others" || fail "a shared idea answered in one project stays waiting in the others"
out=$(run sync proj-a); has "nothing new" "$out" "a dropped idea is never offered again"
out=$(run pick proj-b 7); has "no idea numbered" "$out" "a wrong number is refused"
[ -f "$R/proj-b/ideas/fresh/all--shared-thing.md" ] && ok "and nothing is dropped" || fail "and nothing is dropped"

echo "sync downloads the ideas copy first (0.107.0: an idea filed from another copy was 'nothing new')"
g() { git -c user.name=t -c user.email=t@example.invalid "$@" >/dev/null 2>&1; }
g init -q --bare "$T/ideas-remote.git"; g -C "$T/ideas-remote.git" symbolic-ref HEAD refs/heads/main
g -C "$I" add -A; g -C "$I" commit -q -m "the ideas so far"; g -C "$I" branch -M main
g -C "$I" remote add origin "$T/ideas-remote.git"; g -C "$I" push -q -u origin main
g clone -q "$T/ideas-remote.git" "$T/ideas-second"       # the copy `ideas =` names; nobody works in it
printf '\n### Filed from the other copy\n`[raw]` \xc2\xb7 `[not judged]`\nA new idea.\n' >> "$I/pages/a.md"
g -C "$I" add -A; g -C "$I" commit -q -m "one more idea"; g -C "$I" push -q
out=$(LANES_IDEAS="$T/ideas-second" "$PY" "$TOOL" sync proj-a 2>&1)
[ -f "$R/proj-a/ideas/fresh/a--filed-from-the-other-copy.md" ] && ok "an idea pushed from another copy reaches the project's list" \
  || fail "an idea pushed from another copy reaches the project's list (got: $out)"
out=$(LANES_IDEAS="$T/ideas-second" LANES_IDEAS_NO_PULL=1 "$PY" "$TOOL" sync proj-a 2>&1)
has "nothing new" "$out" "and is offered once"

echo "sync --commit on the PC that builds (0.113.3)"
# with the Keeper extra on and this PC the Developer side, the new step is handed over as a parcel, never pushed
g init -q --bare "$T/proj-k-remote.git"; g -C "$T/proj-k-remote.git" symbolic-ref HEAD refs/heads/main
mkdir -p "$R/proj-k"; g -C "$R/proj-k" init -q; printf '# k\n' > "$R/proj-k/README.md"
g -C "$R/proj-k" add -A; g -C "$R/proj-k" commit -q -m first; g -C "$R/proj-k" branch -M main
g -C "$R/proj-k" remote add origin "$T/proj-k-remote.git"; g -C "$R/proj-k" push -q -u origin main
printf '# proj-k\n\nOPEN (2026-01-01): none\n' > "$B/status/proj-k.md"
printf 'k\tproj-k\n' >> "$I/repos.tsv"
printf '# k\n\n### Something for k\n`[raw]` `[not judged]`\nA new idea.\n' > "$I/pages/k.md"
mkdir -p "$T/transfer"; TW=$(cygpath -m "$T/transfer" 2>/dev/null || echo "$T/transfer")
printf 'display_name = Tester\nideas_skip = proj-frozen\nkeeper = on\nkeeper_mode = other_pc\nkeeper_role = developer\ntransfer = %s\n' \
  "$TW" > "$T/lanes-dev.conf"
before=$(git -C "$T/proj-k-remote.git" rev-parse main)
printf 'half done\n' > "$R/proj-k/other-window.txt"; g -C "$R/proj-k" add other-window.txt    # F-627: staged by another window
out=$(LANES_CONFIG="$T/lanes-dev.conf" LANES_IDEAS_NO_PULL=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid \
      GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid "$PY" "$TOOL" sync proj-k --commit 2>&1)
has "handed over proj-k" "$out" "the new step is handed over"
out=$(git -C "$R/proj-k" log --name-only --format= -3)
hasnt "other-window.txt" "$out" "a file another window had staged is not saved with the ideas (0.141.1, F-627)"
has "A  other-window.txt" "$(git -C "$R/proj-k" status --porcelain)" "... it is still there, staged"
g -C "$R/proj-k" rm -q --cached other-window.txt; rm -f "$R/proj-k/other-window.txt"
[ "$(git -C "$T/proj-k-remote.git" rev-parse main)" = "$before" ] && ok "and nothing was pushed from this PC" \
  || fail "and nothing was pushed from this PC"
ls "$T/transfer/parcels/outbox/"proj-k__*.json >/dev/null 2>&1 && ok "a parcel for the Keeper waits in the transfer folder" \
  || fail "a parcel for the Keeper waits in the transfer folder (got: $out)"

echo "an idea killed on its page after it was handed out (0.138.1, F-522)"
mkdir -p "$R/proj-b/ideas/fresh"
[ -f "$R/proj-b/ideas/fresh/all--shared-thing.md" ] || printf '# Shared thing\n\nOrder: 0\nShared: yes\n\nx\n' > "$R/proj-b/ideas/fresh/all--shared-thing.md"
has "Shared thing" "$(run list proj-b)" "it is offered while it is open"
sed -i 's/^`\[raw\]` · `\[not judged\]`$/`[killed]` · `[not judged]` - not for any game/' "$I/pages/all.md"
hasnt "Shared thing" "$(run list proj-b)" "killed on its page: the list no longer offers it"
out=$(run sync)
has "proj-b: 1 killed idea(s) taken off its list: Shared thing" "$out" "sync takes the waiting copy out and says so"
[ ! -f "$R/proj-b/ideas/fresh/all--shared-thing.md" ] && ok "the copy is gone" || fail "the copy is gone"
has 'killed `all--shared-thing`' "$(cat "$R/proj-b/ideas/decided.md")" "with a line in decided.md"
has "nothing new" "$(run sync)" "a second sync has nothing to do"

echo "a filing that was cut off (0.143.1, F-677)"
for x in one two; do
  mkdir -p "$R/proj-$x"; g -C "$R/proj-$x" init -q; printf '# %s\n' "$x" > "$R/proj-$x/README.md"
  mkdir -p "$R/proj-$x/ideas/fresh"; printf '# Old\n\nx\n' > "$R/proj-$x/ideas/fresh/x--old.md"
  g -C "$R/proj-$x" add -A; g -C "$R/proj-$x" commit -q -m first
  printf '# proj-%s\n\nOPEN (2026-01-01): none\n' "$x" > "$B/status/proj-$x.md"
done
printf 'x\tproj-one proj-two\n' >> "$I/repos.tsv"
printf '# x\n\n### Old\n`[killed]` `[not judged]`\nx\n\n### Brand new\n`[raw]` `[not judged]`\ny\n' > "$I/pages/x.md"
rm "$R/proj-one/ideas/fresh/x--old.md"; printf -- '- killed `x--old`, killed `x--brand-new`\n' > "$R/proj-one/ideas/decided.md"
printf 'display_name = Tester\nideas_skip = proj-frozen\n' > "$T/lanes-cut.conf"
sync_cut() { LANES_CONFIG="$T/lanes-cut.conf" LANES_IDEAS_NO_PULL=1 GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid \
  GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid "$PY" "$TOOL" --ideas "$I" --root "$R" sync --commit proj-one proj-two 2>&1; }
out=$(sync_cut)
has "proj-one: changes an earlier filing left unsaved are saved now" "$out" "what a cut-off filing left is saved by the next one"
[ -z "$(git -C "$R/proj-one" status --porcelain)" ] && ok "... nothing of it is left loose" || fail "... nothing of it is left loose"
has "proj-two: 1 new idea(s)" "$out" "another project gets its new idea"
has "proj-two: 1 killed idea(s)" "$out" "... and loses the killed one"
[ "$(git -C "$R/proj-two" log --oneline | wc -l)" = 2 ] && [ -z "$(git -C "$R/proj-two" status --porcelain)" ] \
  && ok "... in one saved step" || fail "... in one saved step ($(git -C "$R/proj-two" status --porcelain))"
has "nothing new" "$(sync_cut)" "after that there is nothing to do"
has "NOT saved" "$(printf '\n### Third\n`[raw]` `[not judged]`\nz\n' >> "$I/pages/x.md"; run sync proj-two)" "without --commit it says that nothing is saved"

echo "sync --commit brings the project copy level first (0.135.2, F-071: an add/add clash left a copy mid-rebase)"
g init -q --bare "$T/proj-m-remote.git"; g -C "$T/proj-m-remote.git" symbolic-ref HEAD refs/heads/main
mkdir -p "$R/proj-m"; g -C "$R/proj-m" init -q; printf '# m\n' > "$R/proj-m/README.md"
g -C "$R/proj-m" add -A; g -C "$R/proj-m" commit -q -m first; g -C "$R/proj-m" branch -M main
g -C "$R/proj-m" remote add origin "$T/proj-m-remote.git"; g -C "$R/proj-m" push -q -u origin main
printf '# proj-m\n\nOPEN (2026-01-01): none\n' > "$B/status/proj-m.md"
printf 'm\tproj-m\n' >> "$I/repos.tsv"
printf '# m\n\n### Something for m\n`[raw]` `[not judged]`\nA new idea.\n' > "$I/pages/m.md"
g clone -q "$T/proj-m-remote.git" "$T/proj-m-other"                # the other PC files it first, a day earlier
mkdir -p "$T/proj-m-other/ideas/fresh"
printf '# Something for m\n\nOrder: 0\nFrom: the ideas repo, copied 2026-01-01\n\nA new idea.\n' > "$T/proj-m-other/ideas/fresh/m--something-for-m.md"
g -C "$T/proj-m-other" add -A; g -C "$T/proj-m-other" commit -q -m "ideas from the other PC"; g -C "$T/proj-m-other" push -q
printf 'display_name = Tester\n' > "$T/lanes-plain.conf"
out=$(LANES_CONFIG="$T/lanes-plain.conf" GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid \
      GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid "$PY" "$TOOL" sync proj-m --commit 2>&1)
hasnt "PUSH FAILED" "$out" "no clash: the copy was brought level before sync decided what is new"
[ ! -d "$R/proj-m/.git/rebase-merge" ] && [ ! -d "$R/proj-m/.git/rebase-apply" ] && ok "and the copy is not left mid-rebase" \
  || fail "and the copy is not left mid-rebase"

echo
[ "$FAILED" = 0 ] && echo "ideas-fixture: $N checks, 0 failed" || { echo "ideas-fixture: FAILED"; exit 1; }
