#!/usr/bin/env bash
# gs-scan-since-fixture.sh - does /gs start its window at the NEWEST sweep-log entry?
#
#     bash tools/tests/gs-scan-since-fixture.sh
#
# WHY THIS EXISTS
#   Until 2026-12-02 gs-scan.sh took the first `## YYYY-MM-DD` line of gs-sweep-log.md (`head -1`). The log is
#   appended at the bottom, so that was the OLDEST entry and the delta window never moved: the 2026-12-02 full
#   scan swept from 2026-11-21 although 11-29 was logged. The newest date must win, whichever way a log is ordered.
#
# Builds a throwaway root with a board repo in a temp dir (HOME too, so no real lanes.conf is read) and checks
# the scan's "delta since:" line. Touches nothing else.
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
SCAN="${GS_SCAN:-$HERE/../gs-scan.sh}"
[ -f "$SCAN" ] || { echo "cannot find gs-scan.sh"; exit 1; }

TMP=$(mktemp -d 2>/dev/null || echo "${TMPDIR:-/tmp}/gssince.$$")
mkdir -p "$TMP/fakehome/.claude" "$TMP/root/board"
trap 'rm -rf "$TMP"' EXIT
git -C "$TMP/root/board" init -q

fail=0
check() {  # check <name> <expected date> <log body>
  printf '%s\n' "$3" > "$TMP/root/board/gs-sweep-log.md"
  got=$(HOME="$TMP/fakehome" USERPROFILE="$TMP/fakehome" bash "$SCAN" "$TMP/root" 2>/dev/null | grep -m1 'delta since:' | awk '{print $3}')
  if [ "$got" = "${2}T00:00:00" ]; then echo "ok   $1"; else echo "FAIL $1: got '$got', want ${2}T00:00:00"; fail=1; fi
}

check "appended at the bottom (oldest first)" 2026-11-29 $'# log\n\n## 2026-11-21 (first)\n- a\n\n## 2026-11-29 (second)\n- b'
check "newest first"                          2026-11-29 $'# log\n\n## 2026-11-29 (second)\n- b\n\n## 2026-11-21 (first)\n- a'
check "one entry"                             2026-10-01 $'# log\n\n## 2026-10-01\n- a'

# F-837 (2027-01-02): an inbox that is a record for ever (the ideas, word for word) was counted as 244 stalled hand-overs
for r in ideas game; do
  mkdir -p "$TMP/root/$r/inbox"; git -C "$TMP/root/$r" init -q
  printf 'note\n' > "$TMP/root/$r/inbox/2026-01-01-gr-note.md"
done
mkdir -p "$TMP/root/ideas/modding-notes/inbox"; printf 'note\n' > "$TMP/root/ideas/modding-notes/inbox/2026-01-01-gr-real.md"
printf 'inbox_records = ideas, other   # kept for ever\n' > "$TMP/fakehome/.claude/lanes.conf"
said=$(HOME="$TMP/fakehome" USERPROFILE="$TMP/fakehome" LANES_CONFIG="$TMP/fakehome/.claude/lanes.conf" bash "$SCAN" "$TMP/root" 2>/dev/null |
       sed -n '/^--- 1\./,/^--- 2\./p')
has() { case "$said" in *"$1"*) [ "$2" = yes ] ;; *) [ "$2" = no ] ;; esac && echo "ok   $3" || { echo "FAIL $3"; fail=1; }; }
has "  ideas/inbox/2026-01-01-gr-note.md" no "an inbox kept for ever is not counted as waiting"
has "kept for ever, not counted: ideas/inbox" yes "... and the scan says it left it out"
has "game/inbox/2026-01-01-gr-note.md" yes "another repo's inbox still is"
has "ideas/modding-notes/inbox/2026-01-01-gr-real.md" yes "and so is a lane's own inbox inside that repo"

[ "$fail" = 0 ] && echo "gs-scan since: all passed" || { echo "gs-scan since: FAILED"; exit 1; }
