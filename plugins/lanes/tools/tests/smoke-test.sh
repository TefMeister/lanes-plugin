#!/usr/bin/env bash
# Smoke test for the lanes tools. Builds a throwaway board and asserts the
# things that have actually broken before, rather than everything that could.
#
# Run it after touching gate-scan.sh or lane-claim.sh:
#   bash tools/tests/smoke-test.sh
#
# Exits non-zero on the first failure and says which assertion failed.

set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOLS="$(cd "$HERE/.." && pwd)"
FIXDIR="$(mktemp -d)"            # its own board, so this test and the other one can run side by side (F-563)
FIX="$FIXDIR/fixture-board"
trap 'rm -rf "$FIXDIR"' EXIT
FAILED=0
export LANES_SAID_LOG=""        # the tests' made-up quotes are never looked up in this window's own talk (said.py)

PY=""
for cand in python3 python py; do
  command -v "$cand" >/dev/null 2>&1 || continue
  "$cand" -c "" >/dev/null 2>&1 || continue
  PY="$cand"; break
done
if [ -z "$PY" ]; then
  echo "smoke-test: no working python found; cannot build the fixture" >&2
  exit 2
fi
. "$HERE/step-aside.sh"          # F-523, F-824: waits while a game runs; `held` looks again on the way

ok()   { printf '  ok    %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1"; FAILED=1; }

# 0.138.1 (F-563): the test files beside this script share nothing, so they run side by side from the start, the longest
# first, and `run_test <file>` below hands over what one said and how it ended when its turn comes. One after another
# they took 26 minutes. SIDE_BY_SIDE=1 runs them one at a time again.
SIDE_BY_SIDE="${SIDE_BY_SIDE:-6}"
RUN_WAIT_S=1800                                             # a test that never ends is a failure, not a wait for ever
RUNS="$FIXDIR/runs"; mkdir -p "$RUNS"
LONGEST="handover-fixture.sh keeper_test.py faults_test.py builds-fixture.sh gu-fixture.sh clash_test.py featureid_test.py shiptest_test.py estate-fixture.sh"
run_all() {
  local n
  for n in $LONGEST $(cd "$HERE" && ls -- *_test.py *-fixture.sh); do
    [ -e "$RUNS/$n.txt" ] && continue
    while [ "$(jobs -rp | wc -l)" -ge "$SIDE_BY_SIDE" ]; do sleep 0.3; done
    held
    : > "$RUNS/$n.txt"
    ( case "$n" in *.py) "$PY" "$HERE/$n" ;; *) bash "$HERE/$n" ;; esac > "$RUNS/$n.txt" 2>&1
      echo $? > "$RUNS/$n.part"; mv "$RUNS/$n.part" "$RUNS/$n.rc" ) &
  done
  wait
}
run_test() {
  local until=$((SECONDS + RUN_WAIT_S)) at
  while [ ! -f "$RUNS/$1.rc" ]; do
    # F-839: the part that runs the tests was stopped, so this one never comes (one more look: it may just have ended)
    kill -0 "$RUN_ALL" 2>/dev/null || [ -f "$RUNS/$1.rc" ] || { echo "FAIL: $1 has no result, the test run was stopped"; return 1; }
    at=$SECONDS; held; until=$((until + SECONDS - at))      # waiting for a game is not the test's time
    [ "$SECONDS" -lt "$until" ] || { echo "FAIL: $1 did not finish in $RUN_WAIT_S s"; return 1; }
    sleep 0.3
  done
  : > "$RUNS/$1.told"; cat "$RUNS/$1.txt"; return "$(cat "$RUNS/$1.rc")"
}
run_all < /dev/null &
RUN_ALL=$!

assert_contains() {
  case "$2" in
    *"$1"*) ok "$3" ;;
    *)      fail "$3 (expected to find: $1)" ;;
  esac
}
assert_not_contains() {
  case "$2" in
    *"$1"*) fail "$3 (did NOT expect: $1)" ;;
    *)      ok "$3" ;;
  esac
}

echo "building fixture..."
"$PY" "$HERE/make-fixture-board.py" "$FIX" >/dev/null || { echo "fixture build failed"; exit 2; }

echo "gate-scan --check"
out=$(bash "$TOOLS/gate-scan.sh" --check "$FIX" 2>&1)
assert_contains "clean" "$out" "a well-formed board reports clean"
assert_contains "LIVE NOW" "$out" "a live claim is reported"
assert_contains "demo-alpha" "$out" "the claim names the project holding it"
assert_not_contains "unbound variable" "$out" "no unset-variable errors"

echo "gate-scan --check <a project's name> (F-738, 2026-12-28: it read the name as a folder and said there is no board)"
named=$(LANES_BOARD="$FIX" bash "$TOOLS/gate-scan.sh" --check demo-alpha 2>&1); named_rc=$?
assert_contains "clean - demo-alpha" "$named" "a project's name checks that one board"
[ "$named_rc" -eq 0 ] && ok "and exits 0" || fail "a clean project's name must exit 0 (rc=$named_rc)"
named=$(LANES_BOARD="$FIX" bash "$TOOLS/gate-scan.sh" --check demo-alph 2>&1)
assert_contains "clean - demo-alpha" "$named" "the start of one project's name is enough"
named=$(LANES_BOARD="$FIX" bash "$TOOLS/gate-scan.sh" --check no-such-game 2>&1); named_rc=$?
assert_contains "no project 'no-such-game'" "$named" "a name that is on no board says so"
assert_not_contains "no board found" "$named" "... and does not blame the settings"
[ "$named_rc" -eq 2 ] && ok "and exits 2" || fail "an unknown project must exit 2 (rc=$named_rc)"
named=$(LANES_BOARD="$FIX" bash "$TOOLS/gate-scan.sh" --check "$FIX/not-here" 2>&1)
assert_contains "no board at '$FIX/not-here'" "$named" "a path with no board names that path"
[ -f "$FIX/.gate-snapshot" ] && snap_was=1 || snap_was=0
named=$(LANES_BOARD="$FIX" bash "$TOOLS/gate-scan.sh" --watch demo-alpha 2>&1); named_rc=$?
[ -f "$FIX/.gate-snapshot" ] && snap_now=1 || snap_now=0
[ "$named_rc" -eq 2 ] && [ "$snap_was" = "$snap_now" ] && ok "--watch looks at the whole board only" || fail "--watch with one project must refuse (rc=$named_rc)"

echo "gate-scan board"
out=$(bash "$TOOLS/gate-scan.sh" "$FIX" 2>&1)
assert_contains "demo-beta" "$out" "an idle project is listed as idle"
assert_not_contains "unbound variable" "$out" "no unset-variable errors"

echo "gate-scan --next --tag FLAT"
out=$(bash "$TOOLS/gate-scan.sh" --next --tag FLAT "$FIX" 2>&1)
assert_not_contains "unbound variable" "$out" "no unset-variable errors"

echo "the claim filter refuses to run silently"
TMPDIR_COPY="$(mktemp -d)"
cp "$TOOLS/gate-scan.sh" "$TMPDIR_COPY/gate-scan.sh"
out=$(bash "$TMPDIR_COPY/gate-scan.sh" --brief "$FIX" 2>&1)
rc=$?
rm -rf "$TMPDIR_COPY"
assert_contains "lane-claim.sh is not beside this script" "$out" \
  "a stray copy refuses rather than reporting no claims"
[ "$rc" -ne 0 ] && ok "and it exits non-zero" || fail "a stray copy must exit non-zero"

echo "no board configured is a clear error, not a guess"
out=$(HOME="$FIX" LANES_CONFIG="$FIX/does-not-exist.conf" bash -c \
      'cd "$1" 2>/dev/null; cd ..; bash "$2" --brief' _ "$FIX" "$TOOLS/gate-scan.sh" 2>&1)
assert_contains "no board found" "$out" "an unconfigured board says so"

echo "the shipped template board passes its own checker"
# Shipping a template that the validator rejects would be the worst kind of
# broken: it fails for the one person who followed the instructions exactly.
TMPL_SRC="$(cd "$HERE/../../template-board" && pwd)"
TMPL="$(mktemp -d)/template-board"
mkdir -p "$TMPL" && cp -r "$TMPL_SRC/." "$TMPL/"
(
  cd "$TMPL" || exit 1
  git init -q -b main
  git config user.email "fixture@example.invalid"
  git config user.name "fixture"
  git add -A && git commit -q -m "template"
  git update-ref refs/remotes/origin/main HEAD
) >/dev/null 2>&1
out=$(bash "$TOOLS/gate-scan.sh" --check "$TMPL" 2>&1)
rc=$?
assert_contains "clean" "$out" "the template validates"
[ "$rc" -eq 0 ] && ok "and exits 0" || fail "the template must exit 0 (rc=$rc)"
out=$(bash "$TOOLS/gate-scan.sh" --brief "$TMPL" 2>&1)
assert_contains "PARALLEL DEVELOPMENT" "$out" "and renders as a board"

echo "every lane that hands over a next step names the model it needs"
# 0.5.0: the MODEL line is wording, not code, so the only thing a test can hold is that the
# wording is still there. Dropping it from one command file is exactly how it would rot.
for f in "$HERE/../../commands/lm.md" "$HERE/../../commands/pd.md" "$HERE/../../commands/gates.md"          "$HERE/../../skills/lanes/SKILL.md" "$HERE/../../docs/PROTOCOL.md"; do
  assert_contains "MODEL:" "$(cat "$f")" "$(basename "$f") carries the MODEL line"
done
rm -rf "$(dirname "$TMPL")"

echo "the front page check reports level, behind, and unconfigured"
# 0.6.0: the rule is "every session adds a line to the public page, whether or not
# anything advanced". A rule nobody can check is a wish, so the tool is what makes
# it checkable -- and these three states are the whole of its behaviour. The
# unconfigured case matters most: an estate with no public page is normal, and a
# check that nagged about it would be turned off, taking the other two with it.
FPTMP=$(mktemp -d)
mkdir -p "$FPTMP/board/status"
printf 'OPEN (2026-09-14):\n  [PD] something\n' > "$FPTMP/board/status/demo.md"

printf 'page last touched 2026-09-14\n' > "$FPTMP/level.md"
out=$(HOME="$FPTMP/home" LANES_CONFIG=/nonexistent LANES_BOARD="$FPTMP/board" LANES_FRONTPAGE="$FPTMP/level.md" \
      bash "$TOOLS/frontpage-scan.sh" 2>&1)
assert_contains "ok" "$out" "a level page reports ok"

printf 'page last touched 2026-08-01\n' > "$FPTMP/stale.md"
out=$(HOME="$FPTMP/home" LANES_CONFIG=/nonexistent LANES_BOARD="$FPTMP/board" LANES_FRONTPAGE="$FPTMP/stale.md" \
      bash "$TOOLS/frontpage-scan.sh" 2>&1)
assert_contains "BEHIND THE WORK" "$out" "a stale page is reported as behind"
assert_contains "2026-08-01" "$out" "and it names the date it is stuck on"

# HOME is isolated here, not just LANES_CONFIG. The tool legitimately falls back to
# ~/.claude/lanes.conf and ~/.config/lanes/lanes.conf, so pointing LANES_CONFIG at a
# dead path does NOT isolate it -- a developer who has configured a real front page
# would see this assertion fail for the right reason and the wrong cause. Caught by
# running the suite from the INSTALLED copy on a machine where the key was set; it had
# passed from the repo an hour earlier only because the key did not exist yet.
out=$(HOME="$FPTMP/home" LANES_CONFIG=/nonexistent LANES_BOARD="$FPTMP/board" LANES_FRONTPAGE="" \
      bash "$TOOLS/frontpage-scan.sh" 2>&1)
rc=$?
assert_contains "no front page configured" "$out" "an unconfigured page says so"
[ "$rc" -eq 0 ] && ok "and exits 0 rather than nagging" || fail "unconfigured must exit 0 (rc=$rc)"

# It must never edit the page - writing the line is the session's job, and an
# auto-generated entry is exactly the bland noise the rule exists to avoid.
before=$(cat "$FPTMP/stale.md")
HOME="$FPTMP/home" LANES_CONFIG=/nonexistent LANES_BOARD="$FPTMP/board" LANES_FRONTPAGE="$FPTMP/stale.md" \
  bash "$TOOLS/frontpage-scan.sh" >/dev/null 2>&1
[ "$(cat "$FPTMP/stale.md")" = "$before" ] && ok "and it never writes to the page" \
  || fail "frontpage-scan must be read-only"
rm -rf "$FPTMP"

echo "run-log --reader dates itself precisely, and never drifts from the truth"
# Fault 10: a hand-typed cutoff ("2026-09-10", a bare DATE) still counted two sessions
# from earlier that same day as reader runs, because the reader actually shipped at
# 15:35:09 that afternoon (commit f0c6a4e) - a whole day of granularity hid a 15-hour
# gap. Fixed by reading the exact commit TIMESTAMP that first added
# hooks/reader-guard.py, straight from this repo's own git history, falling back to
# tools/reader-since.txt only when there is no .git at all (an installed copy). This
# builds a throwaway board with one claim window either side of that exact moment and
# asserts the pre-shipping one is excluded - the precise failure fault 10 described.
RGTMP=$(mktemp -d)
(
  cd "$RGTMP" || exit 1
  git init -q -b main
  git config user.email "fixture@example.invalid"
  git config user.name "fixture"
  commit() { # date message
    echo x >> f.md; git add f.md
    GIT_AUTHOR_DATE="$1" GIT_COMMITTER_DATE="$1" git commit -q -m "$2"
  }
  # one full window BEFORE the reader shipped
  commit "2026-09-10T10:00:00+03:00" "claim: /lm live on demo-before (RIGFIX 10:00)"
  commit "2026-09-10T10:30:00+03:00" "claim: /lm released demo-before (RIGFIX 10:30)"
  # one full window well AFTER it shipped
  commit "2026-09-10T16:00:00+03:00" "claim: /lm live on demo-after (RIGFIX 16:00)"
  commit "2026-09-10T16:30:00+03:00" "claim: /lm released demo-after (RIGFIX 16:30)"
  git update-ref refs/remotes/origin/main HEAD
) >/dev/null 2>&1

# Whichever source the date came from, the WINDOWING must be right. Runs from a
# checkout and from an installed copy alike.
out=$(bash "$TOOLS/run-log.sh" --reader "$RGTMP" 2>&1)
assert_contains "reader shipped 2026-09-10T15:35:09" "$out" \
  "the cutoff is a full timestamp, not a bare date, and it names its source"
assert_contains "demo-after" "$out" "a claim window after the reader shipped is counted"
assert_not_contains "demo-before" "$out" \
  "a claim window from before the reader shipped that same day is excluded (the fault itself)"

# 2026-09-18: reader-since.txt is now the FIRST source and git the fallback, so these assertions
# were inverted with it. When the reader shipped is a historical fact; the file is the record of
# it. Asking git instead answers about THIS repo, and in a repo re-created from scratch every file
# looks added on day one - which would silently reset the reader count at exactly the moment
# someone is trying to prove the plugin is ready.
assert_contains "the recorded date the reader shipped" "$out" \
  "the cutoff comes from the recorded file, so re-creating the repo cannot reset the count"

# The file being authoritative makes the drift check the thing that keeps it honest, so it matters
# MORE than before, not less.
PLUGIN_ROOT="$(cd "$HERE/../.." && pwd)"
RG_ADDED=$(git -C "$PLUGIN_ROOT" log --diff-filter=A --format=%ad --date=iso-strict -- hooks/reader-guard.py 2>/dev/null | tail -1)
RSINCE_FILE="$(head -1 "$TOOLS/reader-since.txt" 2>/dev/null | tr -d '[:space:]')"
if [ -z "$RG_ADDED" ]; then
  ok "(no git history beside this copy - the drift check only runs from a checkout)"
elif [ "$RSINCE_FILE" = "$RG_ADDED" ]; then
  ok "tools/reader-since.txt matches git exactly (has not drifted)"
elif [ "$RG_ADDED" \> "$RSINCE_FILE" ]; then
  # git says the file was added LATER than the recorded date: this history does not go back that
  # far, so it is a re-created repo rather than a drifted file. Exactly the case the reorder is for.
  ok "git history starts after the recorded date - a re-created repo, and the recorded date rightly wins"
else
  fail "tools/reader-since.txt ($RSINCE_FILE) predates git history ($RG_ADDED) - one of them is wrong"
fi

echo "run-log --reader falls back cleanly with no git history at all (an installed copy)"
# Board still needs its own .git (that's a separate requirement, checked earlier in
# the script) - what must be ABSENT here is .git next to run-log.sh itself, which is
# what an install from the marketplace actually looks like. Always runs: an installed
# copy is exactly this shape, and it must not be allowed to skip itself.
NOGIT=$(mktemp -d)
cp -r "$TOOLS" "$NOGIT/tools"
out=$(bash "$NOGIT/tools/run-log.sh" --reader "$RGTMP" 2>&1)
assert_contains "the recorded date the reader shipped" "$out" \
  "with no .git beside the script, the shipped date file still answers, and says where the date came from"
assert_not_contains "cannot tell when the reader shipped" "$out" \
  "the fallback file means an installed copy is never left guessing"
assert_contains "demo-after" "$out" "and the fallback still counts the post-shipping window"
assert_not_contains "demo-before" "$out" "and still excludes the pre-shipping one"
rm -rf "$NOGIT" "$RGTMP"

echo "code-shape-scan flags big files, a Lua file near its locals limit, and loose numbers"
# 2026-09-17: a 6,758-line Lua script was sitting at exactly 200 top-level locals. These are the
# shapes the scan exists to catch, plus the two it must NOT report (generated and archived code).
CSTMP=$(mktemp -d)
(
  cd "$CSTMP" && git init -q . && mkdir -p src archive
  { for i in $(seq 1 1600); do echo "int f$i(void) { return 0; }"; done; } > src/big.c
  { for i in $(seq 1 170); do echo "local v$i = 0"; done; } > src/many_locals.lua
  { for i in $(seq 1 60); do echo "  move(x, 37.5, 900);"; done; } > src/loose.c
  { echo "/* GENERATED FILE - do not edit */"; for i in $(seq 1 1600); do echo "int g$i;"; done; } > src/gen.c
  { for i in $(seq 1 1600); do echo "int old$i;"; done; } > archive/old.c
  git add -A >/dev/null 2>&1
)
out=$("$PY" "$TOOLS/code-shape-scan.py" "$CSTMP" 2>&1)
assert_contains "OVER-HARD" "$out" "a 1,600-line hand-written file is over the hard line"
assert_contains "LUA-LOCALS" "$out" "a Lua file with 170 top-level locals is flagged"
assert_contains "LOOSE-NUMS" "$out" "inline numbers are flagged"
assert_not_contains "gen.c" "$out" "a file that says it is generated is skipped"
assert_not_contains "archive/old.c" "$out" "archived code is skipped"
# A copy of the builds store holds saved builds, not source (2026-11-11: 731 false "over the hard limit").
(
  cd "$CSTMP" && mkdir -p roots && git init -q --bare store.git && git clone -q store.git roots/store 2>/dev/null &&
  cd roots/store && { for i in $(seq 1 1600); do echo "int s$i;"; done; } > saved.c && git add saved.c >/dev/null 2>&1
) >/dev/null 2>&1
out=$(LANES_CONFIG=/nonexistent LANES_BUILDS="$CSTMP/roots/store" "$PY" "$TOOLS/code-shape-scan.py" "$CSTMP/roots" 2>&1)
assert_not_contains "saved.c" "$out" "a copy of the builds store is skipped"
assert_contains "builds store skipped" "$out" "and the skip is said, not silent"
out=$(LANES_CONFIG=/nonexistent LANES_BUILDS="$CSTMP/roots/store" "$PY" "$TOOLS/code-shape-scan.py" --include-builds "$CSTMP/roots" 2>&1)
assert_contains "saved.c" "$out" "--include-builds scans it after all"
rm -rf "$CSTMP"

echo "setup: the scan reports every catalog tool, and the first-run offer is made once per machine"
SUTMP=$(mktemp -d)
out=$(LANES_STATE_DIR="$SUTMP" "$PY" "$TOOLS/setup-scan.py" --json 2>&1)
assert_contains '"id": "blender-mcp"' "$out" "the scan covers Blender MCP"
assert_contains '"id": "ghidrust"' "$out" "the scan covers Ghidrust"
printf '%s' "$out" | "$PY" -c "import json,sys; d=json.load(sys.stdin); assert len(d['tools'])>=20" >/dev/null 2>&1   && ok "the scan's JSON parses and lists the whole catalog" || fail "setup-scan --json is not valid JSON with the full catalog"

# The Blender probe must be able to say NO. A check that can only answer yes would send setup
# straight past the two in-Blender clicks and report a link that is not there.
"$PY" - "$TOOLS/setup-scan.py" <<'PYEOF' >/dev/null 2>&1 && ok "the Blender link probe says no when nothing, or the wrong thing, is listening" || fail "blender_link_live() does not reject a dead or wrong port"
import importlib.util, socket, sys, threading
spec = importlib.util.spec_from_file_location("ss", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.BLENDER_PORT = 9
assert m.blender_link_live() is False, "claimed a live link with nothing listening"
srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
m.BLENDER_PORT = srv.getsockname()[1]
def junk():
    conn, _ = srv.accept(); conn.recv(1024); conn.sendall(b"not json"); conn.close()
threading.Thread(target=junk, daemon=True).start()
assert m.blender_link_live() is False, "claimed a live link from a server that is not Blender"
PYEOF
out=$(LANES_STATE_DIR="$SUTMP" bash "$HERE/../../hooks/setup-nudge" 2>&1)
assert_contains "FIRST RUN of the lanes plugin" "$out" "a machine with no setup state gets the offer"
LANES_STATE_DIR="$SUTMP" "$PY" "$TOOLS/setup-scan.py" --mark-done >/dev/null 2>&1
out=$(LANES_STATE_DIR="$SUTMP" bash "$HERE/../../hooks/setup-nudge" 2>&1)
[ -z "$out" ] && ok "once offered, the hook is silent" || fail "the setup offer repeats after --mark-done: $out"
out=$(LANES_SETUP_NUDGE=0 LANES_STATE_DIR="$(mktemp -d)" bash "$HERE/../../hooks/setup-nudge" 2>&1)
[ -z "$out" ] && ok "LANES_SETUP_NUDGE=0 silences it" || fail "LANES_SETUP_NUDGE=0 did not silence the offer"
while read -r url; do
  case "$url" in https://*) ;; *) fail "catalog link is not https: $url" ;; esac
done < <(grep -o 'https\?://[^ )|`]*' "$HERE/../../docs/TOOLS.md")
ok "every catalog link is https"
rm -rf "$SUTMP"


echo "scrub-scan: nothing shipped identifies a real person, and the check can say no"
# B2 used to be "grep the whole plugin folder", done by hand. Nobody did it for six weeks, and the
# first real audit found a captured hook payload carrying a username, a home path, a working
# directory, two session UUIDs and a slice of a personal settings.json. This is that bar, mechanised.
SCTMP=$(mktemp -d)
printf 'transcript: C:\\Users\\Alice\\.claude\\x.jsonl\n' > "$SCTMP/leaky.md"  # scrub-scan:allow (deliberate fixture)
printf 'write to real.person@gmail.com\n' >> "$SCTMP/leaky.md"  # scrub-scan:allow (deliberate fixture)
printf 'session 7c9e1f20-3a4b-4c5d-8e6f-0a1b2c3d4e5f\n' >> "$SCTMP/leaky.md"  # scrub-scan:allow (deliberate fixture)
printf 'captured on FAKEBOX-9911\n' >> "$SCTMP/leaky.md"  # scrub-scan:allow (deliberate fixture)
out=$("$PY" "$TOOLS/scrub-scan.py" --hostname FAKEBOX-9911 "$SCTMP" 2>&1); rc=$?  # scrub-scan:allow (deliberate fixture)
[ $rc -ne 0 ] && ok "a leaky folder is rejected (exit $rc)" || fail "scrub-scan passed a folder holding a username, an email, a session id and a hostname"
assert_contains "C:\\Users\\Alice" "$out" "it catches a home path naming a real account"  # scrub-scan:allow (deliberate fixture)
assert_contains "real.person@gmail.com" "$out" "it catches a real email address"  # scrub-scan:allow (deliberate fixture)
assert_contains "7c9e1f20" "$out" "it catches a session UUID"  # scrub-scan:allow (deliberate fixture)
assert_contains "FAKEBOX-9911" "$out" "it catches this machine's own hostname"  # scrub-scan:allow (deliberate fixture)

# ...and must not cry wolf over the placeholders that are supposed to be there.
printf 'path C:\\Users\\<user>\\thing, mail fixture@example.invalid\n' > "$SCTMP/clean.md"
printf 'uuid 11111111-1111-4111-8111-111111111111\n' >> "$SCTMP/clean.md"
rm -f "$SCTMP/leaky.md"
out=$("$PY" "$TOOLS/scrub-scan.py" --hostname FAKEBOX-9911 "$SCTMP" 2>&1); rc=$?  # scrub-scan:allow (deliberate fixture)
[ $rc -eq 0 ] && ok "placeholders and example addresses are not flagged" || fail "scrub-scan flagged its own placeholders: $out"

# An explicit allow marker excuses the NEXT line too, because Markdown has no inline comment.
printf 'scrub-scan:allow - deliberate, this is the contact address\n' > "$SCTMP/allowed.md"
printf 'mail **someone@realdomain.com**\n' >> "$SCTMP/allowed.md"
out=$("$PY" "$TOOLS/scrub-scan.py" --hostname FAKEBOX-9911 "$SCTMP" 2>&1); rc=$?  # scrub-scan:allow (deliberate fixture)
[ $rc -eq 0 ] && ok "an allow marker excuses the line under it" || fail "the allow marker did not cover the following line: $out"
assert_contains "allow marker" "$out" "and every allowed line is REPORTED, so the list cannot grow quietly"


# Private names: a nickname, another machine. These have no SHAPE to detect - they are ordinary
# words - so each machine's owner may list them in a PRIVATE file (~/.claude/lanes/never-publish.txt),
# never inside the plugin (0.22.0: a shipped list published the very words it listed).
# The fixture words below are invented; they belong to nobody.
DECL=$(mktemp -d); NAMES="$DECL/never-publish.txt"
printf '# private list
Zorvanna
QUILLBOX-77
' > "$NAMES"
mkdir -p "$DECL/tree"
printf 'the layout was a Zorvanna decision, made on QUILLBOX-77
' > "$DECL/tree/doc.md"
out=$("$PY" "$TOOLS/scrub-scan.py" --hostname NOTTHISBOX --names "$NAMES" "$DECL/tree" 2>&1); rc=$?
[ $rc -ne 0 ] && ok "a privately listed name is caught even though it has no detectable shape" || fail "scrub-scan passed a file holding a privately listed name and machine"
assert_contains "private never-publish list" "$out" "and it says WHY - the word is on this machine's private list"

# ...and a longer word that merely CONTAINS a listed one is left alone (whole words only).
printf 'install with /plugin marketplace add ZorvannaWorks/some-plugin
' > "$DECL/tree/doc.md"
out=$("$PY" "$TOOLS/scrub-scan.py" --hostname NOTTHISBOX --names "$NAMES" "$DECL/tree" 2>&1); rc=$?
[ $rc -eq 0 ] && ok "an account name that merely begins with a listed word is NOT flagged" || fail "scrub-scan flagged a longer word containing a listed one: $out"

# The plugin must never ship such a list again.
[ ! -e "$TOOLS/scrub-names.txt" ] && ok "no word list ships inside the plugin" || fail "tools/scrub-names.txt is back - a shipped never-publish list publishes its own words"
rm -rf "$DECL"

# The naming rule: every session is told to call the person "User" unless they chose a name.
NR=$(mktemp -d)
out=$(LANES_CONFIG="$NR/lanes.conf" "$PY" "$TOOLS/display-name.py"); [ "$out" = "User" ] && ok "with nothing set, the person is User" || fail "display-name default was '$out', not User"
LANES_CONFIG="$NR/lanes.conf" "$PY" "$TOOLS/display-name.py" set "Sam K" >/dev/null
out=$(LANES_CONFIG="$NR/lanes.conf" "$PY" "$TOOLS/display-name.py"); [ "$out" = "Sam K" ] && ok "a chosen display name is saved and read back" || fail "display-name set/get gave '$out'"
LANES_CONFIG="$NR/lanes.conf" "$PY" "$TOOLS/display-name.py" set 'a$b' >/dev/null 2>&1 && fail "display-name accepted a name with a \$ in it" || ok "a display name with odd characters is refused, not mangled"
out=$(LANES_CONFIG="$NR/lanes.conf" CLAUDE_PLUGIN_ROOT="$HERE/../.." bash "$HERE/../../hooks/name-rule")
assert_contains "NAMING RULE" "$out" "the session-start hook emits the naming rule"
assert_contains "Sam K" "$out" "and fills in the chosen name"
LANES_CONFIG="$NR/lanes.conf" "$PY" "$TOOLS/display-name.py" clear >/dev/null
out=$(LANES_CONFIG="$NR/lanes.conf" CLAUDE_PLUGIN_ROOT="$HERE/../.." bash "$HERE/../../hooks/name-rule")
assert_contains '\"User\"' "$out" "and after clearing it, the person is User again"
grep -q 'name-rule' "$HERE/../../hooks/hooks.json" "$HERE/../../hooks/start-bundle.py" && ok "the naming hook is registered for session start" || fail "hooks.json does not run name-rule"

# The talk rule (0.71.0): no "you are right"; check, then say what was found.
# its own settings file with the extra on: a PC that switched the rule off (this one, 2026-12-13) must not fail it
printf 'talk_rule = on\n' > "$NR/talk.conf"
out=$(LANES_CONFIG="$NR/talk.conf" CLAUDE_PLUGIN_ROOT="$HERE/../.." bash "$HERE/../../hooks/talk-rule")
assert_contains "TALK RULE" "$out" "the session-start hook emits the talk rule"
assert_contains "I checked" "$out" "and it says to check and report what was found"
grep -q 'talk-rule' "$HERE/../../hooks/hooks.json" "$HERE/../../hooks/start-bundle.py" && ok "the talk hook is registered for session start" || fail "hooks.json does not run talk-rule"

echo "the BeG0nE tools ship in the plugin, file, read and lock (0.62.0)"
grep -q "begone-ride" "$HERE/../../hooks/hooks.json" && ok "hooks.json runs begone-ride" || fail "hooks.json does not run begone-ride"
grep -q "begone-raw-guard.py" "$HERE/../../hooks/hooks.json" "$HERE/../../hooks/tool-guards.py" && ok "hooks.json runs the raw-number lock" || fail "hooks.json does not run begone-raw-guard.py"
out=$(LANES_BEGONE_RIDE=0 bash "$HERE/../../hooks/begone-ride" 2>&1); rc=$?
[ "$rc" = "0" ] && [ -z "$out" ] && ok "begone-ride is silent when switched off" || fail "begone-ride switched off: rc=$rc out=$out"
n=$(ls "$HERE"/../../begone/*/tool.json 2>/dev/null | wc -l)
[ "$n" -ge 3 ] && ok "$n BeG0nE tools ship in begone/" || fail "only $n BeG0nE tools in begone/"
"$PY" "$HERE/../../begone/ghost-hand/ghost_hand_check.py" selftest >/dev/null 2>&1 && ok "Ghost Hand self-test passes" || fail "Ghost Hand self-test fails"
"$PY" "$HERE/../../begone/camera-jitter/jitter_log_check.py" selftest >/dev/null 2>&1 && ok "Camera Jitter self-test passes" || fail "Camera Jitter self-test fails"
BH="$NR/begone-home"; BS="$NR/begone-state"
mkdir -p "$BH/ghost-hand/data/demo/r1"
printf 'run,game,runtime,date,time,seconds,attempts,finished,jumps,tracking_lost,quality,verdict
r1,demo,test,2026-10-12,10-00-00,5,2,1,0,0,good,rack: 1 of 2 finished
' > "$BH/ghost-hand/data/INDEX.csv"
printf '# demo

rack: 1 of 2 finished
' > "$BH/ghost-hand/data/demo/r1/report.md"
out=$(LANES_BEGONE="$BH" LANES_STATE_DIR="$BS" "$PY" "$TOOLS/begone.py" new)
assert_contains "bookmarked" "$out" "the first look on a PC bookmarks what was already filed"
printf 'r2,demo,test,2026-10-12,11-00-00,5,2,2,0,0,good,rack: 2 of 2 finished
' >> "$BH/ghost-hand/data/INDEX.csv"
out=$(LANES_BEGONE="$BH" LANES_STATE_DIR="$BS" "$PY" "$TOOLS/begone.py" new)
assert_contains "NEW Ghost Hand BeG0nE - demo" "$out" "a report filed after that shows as NEW"
out=$(LANES_BEGONE="$BH" LANES_STATE_DIR="$BS" "$PY" "$TOOLS/begone.py" new)
assert_contains "nothing new" "$out" "and only once"
out=$(LANES_BEGONE="$BH" LANES_STATE_DIR="$BS" "$PY" "$TOOLS/begone.py" report ghost r1)
assert_contains "1 of 2 finished" "$out" "a report is read by name"
out=$("$PY" "$TOOLS/begone.py" for "make the slide rack by hand accurate")
assert_contains "Ghost Hand" "$out" "a hand-gesture job is linked to Ghost Hand"
echo '{"tool_name":"Read","tool_input":{"file_path":"'"$BH"'/ghost-hand/data/demo/r1/summary.json"}}' | LANES_BEGONE="$BH" "$PY" "$HERE/../../hooks/begone-raw-guard.py" >/dev/null 2>&1
[ "$?" = "2" ] && ok "the lock refuses reading a summary.json" || fail "the lock let a summary.json through"
echo '{"tool_name":"Read","tool_input":{"file_path":"'"$BH"'/ghost-hand/data/demo/r1/report.md"}}' | LANES_BEGONE="$BH" "$PY" "$HERE/../../hooks/begone-raw-guard.py" >/dev/null 2>&1
[ "$?" = "0" ] && ok "the lock lets the report through" || fail "the lock refused a report.md"
echo '{"tool_name":"Bash","tool_input":{"command":"cat '"$BH"'/ghost-hand/data/demo/r1/summary.json"}}' | LANES_BEGONE="$BH" "$PY" "$HERE/../../hooks/begone-raw-guard.py" >/dev/null 2>&1
[ "$?" = "2" ] && ok "the lock refuses cat on a summary.json" || fail "the lock let cat through"
rm -rf "$NR"

# The shipped plugin itself must be clean. This is the assertion that matters.
out=$("$PY" "$TOOLS/scrub-scan.py" "$HERE/../.." 2>&1); rc=$?
[ $rc -eq 0 ] && ok "the shipped plugin folder carries no personal identifiers" || fail "scrub-scan found personal data in the plugin that would be published: $out"
rm -rf "$SCTMP"

echo "update check: a newer published version is announced once, with what changed, and never installs anything"
UPTMP=$(mktemp -d)
(
  set -e
  cd "$UPTMP"
  git init -q --bare remote.git
  git clone -q remote.git work 2>/dev/null
  cd work
  mkdir -p plugins/lanes/.claude-plugin
  echo '{"name":"lanes","version":"9.9.0"}' > plugins/lanes/.claude-plugin/plugin.json
  printf '%s\n' '# Changes' '' '- **9.9.0** (2099-01-01): the newest thing.' '- **9.8.0** (2099-01-01): an older thing.' '- **0.0.1** (2000-01-01): ancient.' > plugins/lanes/CHANGELOG.md
  git add -A && git -c user.name=t -c user.email=t@t commit -q -m "lanes 9.9.0: test" && git push -q origin HEAD:main 2>/dev/null
  git -C "$UPTMP/remote.git" symbolic-ref HEAD refs/heads/main
  cd .. && git clone -q remote.git market 2>/dev/null
  mkdir -p installed/.claude-plugin && echo '{"version":"9.7.0"}' > installed/.claude-plugin/plugin.json
) >/dev/null 2>&1
UPENV=(LANES_STATE_DIR="$UPTMP/state" LANES_PLUGIN_ROOT="$UPTMP/installed" LANES_UPDATE_MARKETPLACE=demo-market LANES_UPDATE_MARKETPLACE_DIR="$UPTMP/market")
out=$(env "${UPENV[@]}" "$PY" "$TOOLS/update-check.py" 2>&1)
assert_contains "A NEW VERSION of the lanes plugin is available: 9.9.0 (this machine has 9.7.0)" "$out" "a newer version is announced"
assert_contains "the newest thing" "$out" "it says what changed"
assert_contains "an older thing" "$out" "including every version the machine missed"
assert_not_contains "ancient" "$out" "but not versions it already has"
assert_contains "auto_update.py\" start --wait --skill" "$out" "it names the exact update command, the one that checks the signature"
assert_contains "ASK whether you may update" "$out" "and asks before updating"
assert_contains "New plugin update available! Would you like to install it now?" "$out" "and asks it in the fixed words"
env "${UPENV[@]}" "$PY" "$TOOLS/update-check.py" --dismiss >/dev/null 2>&1
out=$(env "${UPENV[@]}" "$PY" "$TOOLS/update-check.py" 2>&1)
[ -z "$out" ] && ok "after 'not now' it stays quiet about that version" || fail "the update offer repeated after --dismiss: $out"
echo '{"version":"9.9.0"}' > "$UPTMP/installed/.claude-plugin/plugin.json"
out=$(env "${UPENV[@]}" "$PY" "$TOOLS/update-check.py" --force 2>&1)
[ -z "$out" ] && ok "an up-to-date machine hears nothing" || fail "an up-to-date machine was told to update: $out"
out=$(LANES_STATE_DIR="$UPTMP/s3" LANES_PLUGIN_ROOT="$UPTMP/installed" LANES_UPDATE_MARKETPLACE_DIR="$UPTMP/nope" "$PY" "$TOOLS/update-check.py" 2>&1); rc=$?
[ -z "$out" ] && [ $rc -eq 0 ] && ok "no clone / offline: silent, exit 0" || fail "update-check is not silent when it cannot reach the marketplace: $out"

# --- the two ways this check has answered "you are up to date" while being wrong (2026-09-18) ---
# Both were found by running /lanes:update for real: it reported success twice and installed
# nothing. Each failure is invisible, so each gets a test.

# 1. A marketplace registered as a local DIRECTORY installs from that clone's WORKING TREE, while
#    this script reads origin/main. Push a release from a different clone of the same repo and the
#    two disagree: the check promises a new version the installer then refuses to find.
(
  set -e
  cd "$UPTMP/work"
  echo '{"name":"lanes","version":"9.9.1"}' > plugins/lanes/.claude-plugin/plugin.json
  printf '%s\n' '# Changes' '' '- **9.9.1** (2099-01-01): pushed from somewhere else.' '- **9.9.0** (2099-01-01): the newest thing.' > plugins/lanes/CHANGELOG.md
  git add -A && git -c user.name=t -c user.email=t@t commit -q -m "lanes 9.9.1" && git push -q origin HEAD:main
  git -C "$UPTMP/market" fetch -q origin
) >/dev/null 2>&1
echo '{"version":"9.9.0"}' > "$UPTMP/installed/.claude-plugin/plugin.json"
out=$(env "${UPENV[@]}" LANES_UPDATE_MARKETPLACE_SOURCE=directory LANES_STATE_DIR="$UPTMP/s4" \
      "$PY" "$TOOLS/update-check.py" --json --force 2>&1)
assert_contains '"marketplace_behind": 1' "$out" "a stale local-directory marketplace is noticed, not ignored"
assert_contains 'pull --ff-only' "$out" "and pulling it is the FIRST update command, so the install is not a no-op"
first_cmd=$(printf '%s' "$out" | "$PY" -c "import json,sys; print(json.load(sys.stdin)['update_commands'][0])")
case "$first_cmd" in
  git\ -C*) ok "the pull really is first, before either claude command" ;;
  *) fail "the update commands start with '$first_cmd', so the stale tree is installed again" ;;
esac

# A marketplace fetched from GitHub has no such gap, and must not be given a pointless pull.
out=$(env "${UPENV[@]}" LANES_UPDATE_MARKETPLACE_SOURCE=github LANES_STATE_DIR="$UPTMP/s5" \
      "$PY" "$TOOLS/update-check.py" --json --force 2>&1)
assert_not_contains 'pull --ff-only' "$out" "a github marketplace is not told to pull a clone it does not own"

# 2. PLUGIN_ROOT defaults to wherever this file lives, so running the copy inside a REPO CLONE
#    reported the REPO's version as installed and found no marketplace at all - a confident
#    "up to date" about a machine it had never looked at. in_cache() is the discriminator.
out=$("$PY" - "$TOOLS/update-check.py" <<'PYEOF'
import importlib.util, sys
spec = importlib.util.spec_from_file_location("uc", sys.argv[1])
uc = importlib.util.module_from_spec(spec); spec.loader.exec_module(uc)
cases = [
    ("/home/x/.claude/plugins/cache/some-market/lanes/1.2.3", True),
    ("C:\\Users\\x\\.claude\\plugins\\cache\\some-market\\lanes\\1.2.3", True),
    ("/repos/claude-plugins/plugins/lanes", False),
    ("/tmp/lanes", False),
]
bad = [(p, want) for p, want in cases if uc.in_cache(p) != want]
print("BAD" if bad else "GOOD", bad)
PYEOF
)
assert_contains "GOOD" "$out" "an installed copy and a repo checkout are told apart"

# 3. (0.107.0) A PC that loads Lanes from a folder on a TEST BRANCH: the newest version is that branch's on GitHub,
#    not the default branch's, and the copy that runs is the folder, not an old one in the plugin cache. Seen
#    2026-11-10: "latest 0.95.0, up to date" on a PC one version behind its branch.
(
  set -e
  cd "$UPTMP/work"
  git checkout -q -b next
  echo '{"name":"lanes","version":"9.9.4"}' > plugins/lanes/.claude-plugin/plugin.json
  git add -A && git -c user.name=t -c user.email=t@t commit -q -m "lanes 9.9.4 on the test branch" && git push -q origin next
  git -C "$UPTMP/market" fetch -q origin
  git -C "$UPTMP/market" checkout -q -b next --track origin/next
  echo '{"name":"lanes","version":"9.9.5"}' > plugins/lanes/.claude-plugin/plugin.json
  git add -A && git -c user.name=t -c user.email=t@t commit -q -m "lanes 9.9.5 on the test branch" && git push -q origin next
  git -C "$UPTMP/market" fetch -q origin
) >/dev/null 2>&1
echo '{"version":"9.9.4"}' > "$UPTMP/installed/.claude-plugin/plugin.json"
out=$(env "${UPENV[@]}" LANES_UPDATE_MARKETPLACE_SOURCE=directory LANES_STATE_DIR="$UPTMP/s6" \
      "$PY" "$TOOLS/update-check.py" --json --force 2>&1)
assert_contains '"latest": "9.9.5"' "$out" "a folder on a test branch is compared with ITS branch on GitHub, not the default branch"
assert_contains '"newer": true' "$out" "and the newer version there is offered"
assert_contains '"marketplace_behind": 1' "$out" "and how far the folder is behind is counted on that branch"
out=$("$PY" - "$TOOLS/update-check.py" "$UPTMP" <<'PYEOF'
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("uc", sys.argv[1])
uc = importlib.util.module_from_spec(spec); spec.loader.exec_module(uc)
tmp = sys.argv[2]
home = os.path.join(tmp, "home"); folder = os.path.join(tmp, "market")
os.makedirs(os.path.join(home, ".claude", "plugins"), exist_ok=True)
with open(os.path.join(home, ".claude", "plugins", "known_marketplaces.json"), "w") as f:
    json.dump({"demo": {"source": {"source": "directory", "path": folder}, "installLocation": folder},
               "hub": {"source": {"source": "github"}, "installLocation": os.path.join(tmp, "work")}}, f)
uc.HOME = home
inside = uc.directory_market(os.path.join(folder, "plugins", "lanes"))[0] == "demo"
outside = uc.directory_market(os.path.join(tmp, "work", "plugins", "lanes"))[0] is None
uc.PLUGIN_ROOT = os.path.join(folder, "plugins", "lanes")
os.environ.pop("LANES_PLUGIN_ROOT", None)
root, version, from_repo = uc.resolve_root()
print("GOOD" if inside and outside and version == "9.9.4" and not from_repo else "BAD", inside, outside, version, from_repo)
PYEOF
)
assert_contains "GOOD" "$out" "the folder a PC loads Lanes from counts as the installed copy (not an old one in the cache)"

rm -rf "$UPTMP"

echo "root-sync: every lane's clone root ends up holding every repo, and nothing existing is touched"
RSTMP="$(mktemp -d)"
(
  cd "$RSTMP" || exit 1
  for n in alpha beta gamma; do
    git init -q --bare "remote-$n.git"
    git clone -q "remote-$n.git" "seed-$n" 2>/dev/null
    (cd "seed-$n" && echo "$n" > f && git add f && git -c user.name=t -c user.email=t@t commit -q -m init && git push -q origin HEAD 2>/dev/null)
  done
  mkdir clones clones-pd clones-gr
  git clone -q remote-alpha.git clones/alpha 2>/dev/null
  git clone -q remote-beta.git clones/beta 2>/dev/null
  git clone -q remote-alpha.git clones-pd/alpha 2>/dev/null
  git clone -q remote-gamma.git clones-gr/gamma 2>/dev/null
  echo "uncommitted" > clones-pd/alpha/local-work.txt
  mkdir clones/no-remote && git -C clones/no-remote init -q
) >/dev/null 2>&1
RSENV=(LANES_CONFIG=/nonexistent LANES_ROOT="$RSTMP/clones")
out=$(env "${RSENV[@]}" bash "$TOOLS/root-sync.sh" --check 2>&1); rc=$?
[ $rc -eq 1 ] && ok "--check exits 1 when a root is missing repos" || fail "--check exit was $rc: $out"
assert_contains "MISSING  $RSTMP/clones-pd/beta" "$out" "a repo only the live root has is missing from a lane root"
assert_contains "MISSING  $RSTMP/clones/gamma" "$out" "a repo only a lane root has is missing from the live root too"
[ -e "$RSTMP/clones-gr/beta" ] && fail "--check copied something" || ok "--check changes nothing"
out=$(env "${RSENV[@]}" bash "$TOOLS/root-sync.sh" --fix 2>&1); rc=$?
assert_contains "ADDED    $RSTMP/clones-gr/alpha" "$out" "--fix copies the missing repos in"
assert_contains "SKIPPED  $RSTMP/clones-pd/no-remote" "$out" "a repo with no remote is reported, not spread"
u=$(git -C "$RSTMP/clones-pd/beta" remote get-url origin 2>/dev/null)
case "$u" in *remote-beta.git) ok "a copied repo points at the real remote, not the local copy" ;; *) fail "copied origin is '$u'" ;; esac
[ -f "$RSTMP/clones-pd/alpha/local-work.txt" ] && ok "an existing clone's uncommitted work is untouched" || fail "root-sync touched an existing clone"
rm -rf "$RSTMP/clones/no-remote"
out=$(env "${RSENV[@]}" bash "$TOOLS/root-sync.sh" --check 2>&1); rc=$?
[ $rc -eq 0 ] && ok "after --fix, --check is clean" || fail "still missing after --fix: $out"
assert_contains "all 3 clone roots hold all 3 repos" "$out" "and says so in plain words"
# 2026-11-11: `root` named a LANE folder on one PC, and the sync looked for "<lane>-pd" and compared nothing.
out=$(env LANES_CONFIG=/nonexistent LANES_ROOT="$RSTMP/clones-gr" bash "$TOOLS/root-sync.sh" --check 2>&1); rc=$?
assert_contains "all 3 clone roots hold all 3 repos" "$out" "started from a lane folder, it still finds the live folder and its siblings"
# The builds store is not spread into lane folders (it took 25 minutes and made every scan read it).
(
  cd "$RSTMP" || exit 1
  git init -q --bare remote-store.git
  git clone -q remote-store.git clones/store 2>/dev/null
  (cd clones/store && echo b > f && git add f && git -c user.name=t -c user.email=t@t commit -q -m init && git push -q origin HEAD 2>/dev/null)
) >/dev/null 2>&1
out=$(env LANES_CONFIG=/nonexistent LANES_ROOT="$RSTMP/clones" LANES_BUILDS="$RSTMP/clones/store" bash "$TOOLS/root-sync.sh" --check 2>&1)
assert_not_contains "clones-pd/store" "$out" "the builds store is not listed as missing from the lane folders"
out=$(env LANES_CONFIG=/nonexistent LANES_ROOT="$RSTMP/clones" LANES_BUILDS="$RSTMP/clones/store" bash "$TOOLS/root-sync.sh" --check --with-builds 2>&1)
assert_contains "MISSING  $RSTMP/clones-pd/store" "$out" "--with-builds spreads it after all"
rm -rf "$RSTMP"

echo "the newest CHANGELOG line matches plugin.json (every version bump must say what changed)"
cl=$(grep -m1 -o '^- \*\*[0-9][0-9.]*\*\*' "$HERE/../../CHANGELOG.md" | tr -d '*' | sed 's/^- //')
pv=$("$PY" -c "import json,sys; print(json.load(open(sys.argv[1]))['version'])" "$HERE/../../.claude-plugin/plugin.json")
[ "$cl" = "$pv" ] && ok "CHANGELOG.md starts with $pv" || fail "CHANGELOG.md's newest line is '$cl' but plugin.json says $pv"

echo "the marketplace listing matches plugin.json (this is the version the installer actually reads)"
MKT="$HERE/../../../../.claude-plugin/marketplace.json"
if [ -f "$MKT" ]; then
  mkv=$("$PY" -c "
import json,sys
d=json.load(open(sys.argv[1],encoding='utf-8'))
print(next(p['version'] for p in d['plugins'] if p['name']=='lanes'))
" "$MKT" 2>&1)
  [ "$mkv" = "$pv" ] && ok "marketplace.json offers $pv" || fail "marketplace.json offers '$mkv' but plugin.json is $pv - 'claude plugin update' reads the MARKETPLACE, so every release after '$mkv' is invisible to it"
else
  printf '  skip  %s
' "no marketplace.json here (an installed copy does not carry it)"
fi


echo "the repo front page names this version (it is what a visitor reads first)"
RROOT="$HERE/../../../../README.md"
if [ -f "$RROOT" ]; then
  # The lanes row of the Plugins table, e.g. "| [`lanes`](plugins/lanes/) | ... | `0.12.1` - ... |"
  rmv=$(grep -m1 '\[`lanes`\](plugins/lanes/)' "$RROOT" | grep -o '`[0-9][0-9.]*`' | tr -d '`')
  if [ -z "$rmv" ]; then
    fail "the root README has no version in its lanes row - it went stale silently once already"
  else
    # Found 2026-09-18: it said 0.10.1 while the plugin was 0.12.1, four releases behind, and
    # nothing checked it. Same shape as fault 11, on the page a stranger reads before anything else.
    [ "$rmv" = "$pv" ] && ok "the root README says $pv" || fail "the root README says '$rmv' but plugin.json is $pv - the first page anyone reads is advertising a version that does not exist"
  fi
else
  printf '  skip  %s\n' "no root README here (an installed copy does not carry it)"
fi

echo "the front page lists every command (it is where a visitor learns what each one does)"
# Until 0.24.0 the banner carried the command list and this check read it. The banner is now plain
# artwork, so the list lives on the front page and is checked there instead.
if [ -f "$RROOT" ]; then
  missing=""
  for c in "$HERE"/../../commands/*.md; do
    n=$(basename "$c" .md)
    grep -q "\`/$n\`" "$RROOT" || missing="$missing /$n"
  done
  [ -z "$missing" ] && ok "every command is on the front page" || fail "the front page does not list:$missing"
else
  printf '  skip  %s
' "no root README here (an installed copy does not carry it)"
fi

echo "proxy-gen self-test (an export called before DllMain must not crash the app)"
out=$(bash "$TOOLS/proxy-gen/test/run_tests.sh" 2>&1); rc=$?
case $rc in
  0)  assert_contains "ALL TESTS PASSED" "$out" "generated proxies forward every argument, and survive an early call" ;;
  77) printf '  skip  %s
' "$(printf '%s' "$out" | tail -1)" ;;
  *)  fail "proxy-gen self-test failed (exit $rc): $(printf '%s' "$out" | grep -E 'FAIL' | head -3)" ;;
esac

echo "owed.sh - work queued for ONE named machine (0.14.0)"
OWEDBOARD=$(mktemp -d); mkdir -p "$OWEDBOARD/status"; (cd "$OWEDBOARD" && git init -q . 2>/dev/null)
run_owed() { LANES_BOARD="$OWEDBOARD" LANES_CONFIG=/nonexistent GATE_ROLE="$1" bash "$TOOLS/owed.sh" "${@:2}" 2>&1; }

out=$(run_owed DEV check)
[ -z "$out" ] && ok "silent when this machine owes nothing (it is a session-start hook)" \
              || fail "check printed something with an empty queue: $out"

printf 'Why here: the hardware is here\nDone when: it prints PASS\n' | run_owed DEV add HOME "install the thing" >/dev/null
out=$(run_owed HOME check)
assert_contains "install the thing" "$out" "the addressed machine is told"
assert_contains "the hardware is here" "$out" "and told why it has to be that machine"
out=$(run_owed DEV check)
[ -z "$out" ] && ok "the OTHER machine is not nagged by it - the whole point" \
              || fail "an item for HOME showed up on DEV: $out"

# Addressing yourself is the commonest way this turns back into a to-do list nobody owns.
out=$(run_owed HOME add HOME "should be refused"); rc=$?
if [ "$rc" -ne 0 ]; then
  assert_contains "THIS machine" "$out" "refuses to raise an item for the machine you are sitting at"
else
  fail "add let a machine address itself (exit $rc)"
fi

# Fault shape from PROTOCOL 2: a glob deletes an item raised seconds ago and never committed.
out=$(run_owed HOME done "2026-*.md"); rc=$?
if [ "$rc" -ne 0 ]; then
  assert_contains "not a pattern" "$out" "done refuses a pattern, and says so"
else
  fail "done accepted a glob - that can delete an unread item"
fi

name=$(ls "$OWEDBOARD/owed/HOME" | head -1)
run_owed HOME done "$name" >/dev/null
out=$(run_owed HOME check)
[ -z "$out" ] && ok "clearing it makes it stop - a reminder that cannot be cleared is a note" \
              || fail "item survived done: $out"
rm -rf "$OWEDBOARD"

# WHICH BOARD does it write to? (2026-09-18) Every assertion above pins $LANES_BOARD, so none of
# them ever exercised the resolution order -- which is exactly why this shipped broken. The config
# was read BEFORE the tool looked at where it was running, so on a one-clone-per-lane machine every
# lane's copy wrote into whichever clone lanes.conf named. A /pd session raised a reminder and the
# file landed in the live modding session's working tree. A tool that WRITES must default to the
# clone it belongs to.
#
# Two clones, and a config deliberately naming the WRONG one, exactly like the real failure.
OWED_MINE=$(mktemp -d); mkdir -p "$OWED_MINE/tools" "$OWED_MINE/status"; (cd "$OWED_MINE" && git init -q . 2>/dev/null)
OWED_OTHER=$(mktemp -d); mkdir -p "$OWED_OTHER/status"; (cd "$OWED_OTHER" && git init -q . 2>/dev/null)
OWED_CONF=$(mktemp); printf 'board = %s\nrole  = DEV\n' "$OWED_OTHER" > "$OWED_CONF"
cp "$TOOLS/owed.sh" "$OWED_MINE/tools/owed.sh"

# Paths come back Git-Bash style ("/d/x") from a Windows-style argument ("D:/x"); same path.
owed_norm() { printf '%s' "$1" | sed -E 's#^([A-Za-z]):#/\L\1#' | sed 's#/*$##'; }
owed_same() { [ "$(owed_norm "$1")" = "$(owed_norm "$2")" ]; }

# 1. THE BUG: the clone's own copy, run from that clone, must ignore the config.
printf 'Why here: it is here\nDone when: it is done\n' |
  ( cd "$OWED_MINE" && LANES_CONFIG="$OWED_CONF" GATE_ROLE=DEV bash tools/owed.sh add HOME "board resolution" ) >/dev/null 2>&1
if [ -n "$(ls -A "$OWED_MINE/owed/HOME" 2>/dev/null)" ] && [ -z "$(ls -A "$OWED_OTHER/owed" 2>/dev/null)" ]; then
  ok "writes into the clone it belongs to, NOT the one the config names"
else
  fail "owed.sh wrote to the config's board instead of its own clone - the 2026-09-18 fault is back"
fi

# 2. The SessionStart hook's path: an installed copy, outside any clone, run from a non-board
#    directory, must still fall back to the config -- or session start silently stops working.
OWED_ELSEWHERE=$(mktemp -d); mkdir -p "$OWED_ELSEWHERE/tools"; cp "$TOOLS/owed.sh" "$OWED_ELSEWHERE/tools/owed.sh"
OWED_NEUTRAL=$(mktemp -d)
got=$( cd "$OWED_NEUTRAL" && LANES_CONFIG="$OWED_CONF" GATE_ROLE=DEV bash -c '
  eval "$(sed -n "/^is_board()/,/^}$/p" "$1")"
  eval "$(sed -n "/^find_board()/,/^}$/p" "$1")"
  BASH_SOURCE=("$1"); find_board' _ "$OWED_ELSEWHERE/tools/owed.sh" )
if owed_same "$got" "$OWED_OTHER"; then
  ok "an installed copy outside any clone still uses the config, so the hook keeps working"
else
  fail "the config fallback broke; the SessionStart hook would go silent (got '$got')"
fi

# 3. An explicit override still beats everything.
got=$( cd "$OWED_MINE" && LANES_BOARD="$OWED_OTHER" LANES_CONFIG="$OWED_CONF" bash -c '
  eval "$(sed -n "/^is_board()/,/^}$/p" "$1")"
  eval "$(sed -n "/^find_board()/,/^}$/p" "$1")"
  BASH_SOURCE=("$1"); find_board' _ "$OWED_MINE/tools/owed.sh" )
owed_same "$got" "$OWED_OTHER" && ok "\$LANES_BOARD still overrides everything" \
                               || fail "LANES_BOARD no longer wins (got '$got')"

rm -rf "$OWED_MINE" "$OWED_OTHER" "$OWED_ELSEWHERE" "$OWED_NEUTRAL"; rm -f "$OWED_CONF"

echo "machine names - never the computer's real name (0.24.0)"
if out=$(run_test machine-label-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "machine-label-fixture.sh failed"
fi

echo "the Inspector (0.37.0)"
if out=$(run_test claim-dirty-fixture.sh); then
  ok "claim-dirty-fixture.sh: $(echo "$out" | tail -1)"
else
  echo "$out" | tail -15 | sed 's/^/    /'
  fail "claim-dirty-fixture.sh failed (0.131.0: a claim beside another window's unsaved board edit)"
fi
if out=$(run_test inspector-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "inspector-fixture.sh failed"
fi
if out=$(run_test inspector_faults_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "inspector_faults_test.py failed"
fi

if out=$(run_test inspector_summary_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "inspector_summary_test.py failed"
fi

echo "session-name - desk windows: the plain name goes back to a new window, any desk window gets the messages (0.105.1)"
if out=$(run_test session_name_test.py); then
  ok "session_name_test.py: all passed"
else
  printf '%s\n' "$out" | grep FAIL
  fail "session_name_test.py failed"
fi

echo "doc_rules - rules that live only in the plugin's own instructions, one per fault fixed (0.135.6)"
if out=$(run_test doc_rules_test.py); then
  ok "doc_rules_test.py: all passed"
else
  printf '%s\n' "$out" | grep FAIL
  fail "doc_rules_test.py failed"
fi

echo "makers - the free local AI makers: warnings, links, a dry install, no fixed paths (0.136.0)"
if out=$(run_test makers_test.py); then
  ok "makers_test.py: all passed"
else
  printf '%s\n' "$out" | grep -A20 FAIL
  fail "makers_test.py failed"
fi

echo "handover_roots - the close-out box reads each clone once (0.135.10, F-025)"
if out=$(run_test handover_roots_test.py); then
  ok "handover_roots_test.py: all passed"
else
  printf '%s\n' "$out" | grep FAIL
  fail "handover_roots_test.py failed"
fi

echo "setup_scan - a connector whose file is gone is named (0.135.10, F-022)"
if out=$(run_test setup_scan_test.py); then
  ok "setup_scan_test.py: all passed"
else
  printf '%s\n' "$out" | grep FAIL
  fail "setup_scan_test.py failed"
fi

echo "setup_run - setup's recommended way: everything that needs nobody, then one list for the person (0.121.0)"
if out=$(run_test setup_run_test.py); then
  ok "setup_run_test.py: all passed"
else
  printf '%s
' "$out" | grep FAIL
  fail "setup_run_test.py failed"
fi

echo "project-guard - one session writes into a game's files at a time (0.106.1)"
if out=$(run_test switch_off_guard_test.py); then
  ok "switch_off_guard_test.py: all passed"
else
  printf '%s\n' "$out" | grep FAIL
  fail "switch_off_guard_test.py failed"
fi

if out=$(run_test project_guard_test.py); then
  ok "project_guard_test.py: all passed"
else
  printf '%s\n' "$out" | grep FAIL
  fail "project_guard_test.py failed"
fi

echo "vrbench - VR Bench's driver (0.74.0)"
if out=$(run_test vrbench_test.py); then
  ok "vrbench_test.py: $(printf '%s\n' "$out" | grep -E '^Ran ' | head -n 1)"
else
  printf '%s\n' "$out" | grep -E 'FAIL|ERROR'
  fail "vrbench_test.py failed"
fi

echo "ideas.py - the ideas inbox (0.23.0)"
if out=$(run_test ideas-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "ideas-fixture.sh failed"
fi

echo "builds.py - every change a numbered build, on every PC (0.26.0)"
if out=$(run_test builds-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "builds-fixture.sh failed"
fi

echo "switch_off.py - the PC switches off only when every session has finished and saved (0.112.0)"
if out=$(run_test switch-off-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "switch-off-fixture.sh failed"
fi

echo "scan_snapshot.py - the full scan's snapshot before and after, and what changed (0.113.0)"
if out=$(run_test scan-snapshot-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "scan-snapshot-fixture.sh failed"
fi

echo "obs-rec.py - the working-video recorder: no needless video reset, one start at a time (0.113.1)"
if out=$(run_test obs_rec_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "obs_rec_test.py failed"
fi

echo "menu-o-matic - replaying and recording menu routes (0.29.0)"
if out=$(run_test menu-o-matic-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "menu-o-matic-fixture.sh failed"
fi

echo "installed.py - which of our apps each PC has, and clearing another PC's reminder on the person's word (0.65.0)"
if out=$(run_test installed-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "installed-fixture.sh failed"
fi

echo "openxr-sim.py - the OpenXR Simulator downloaded on first setup or an update (0.73.0)"
if out=$(run_test openxr-sim-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "openxr-sim-fixture.sh failed"
fi

echo "offers.py + thanks.py - every offer made once; thanks on GitHub off until a yes (0.75.0)"
if out=$(run_test offers-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "offers-fixture.sh failed"
fi

echo "features.py - the extras a new install chooses at setup; an update keeps them on (0.82.0)"
if out=$(run_test features-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "features-fixture.sh failed"
fi

echo "engine-mcp.py - the two look-inside-the-game servers; the game half in and out exactly (0.82.0)"
if out=$(run_test engine-mcp-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "engine-mcp-fixture.sh failed"
fi

echo "estate.py - a new GitHub account set up the Lanes way, private, never overwriting (0.78.0)"
if out=$(run_test estate-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "estate-fixture.sh failed"
fi

echo "frames.py - a jitter log lined up with the recording of the same session, cut at its jittery seconds (0.76.0)"
if out=$(run_test frames_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "frames_test.py failed"
fi

echo "video_tidy.py - the BeG0nE videos nothing needs any more are taken off, their frames kept (0.90.0)"
if out=$(run_test video_tidy_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "video_tidy_test.py failed"
fi

echo "gu_texts.py - a catalog page that should name every tool of ours says what it misses (0.91.0)"
if out=$(run_test catalog_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "catalog_test.py failed"
fi

echo "keeper.py, parcel.py, doorman.py - the Keeper: hand-overs, one PC and two, regular jobs, the queue (0.108.0)"
if out=$(run_test keeper_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "keeper_test.py failed"
fi

echo "scan_priority.py - the full scan goes first: other sessions save and wait, hand-overs wait (0.110.0)"
if out=$(run_test scan_priority_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "scan_priority_test.py failed"
fi

echo "handon.py - the fresh-session nudge and the hand-on to a new window, closed only when safe (0.118.0)"
if out=$(run_test handon_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "handon_test.py failed"
fi

echo "the test scripts themselves - none can go on in the real copy when its own folder is gone (0.145.2, F-769)"
if out=$(run_test fixture_safety_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "fixture_safety_test.py failed"
fi

echo "auto_update.py - Lanes updates itself with no question, waits for a game, a test or a hold (0.117.0)"
if out=$(run_test auto_update_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "auto_update_test.py failed"
fi

echo "fresh_pc_faults_test.py - a fresh PC's first full scan: no BeG0nE set, a slow gh, a # note in lanes.conf (0.121.1)"
if out=$(run_test fresh_pc_faults_test.py); then
  ok "$(printf '%s
' "$out" | tail -n 1)"
else
  printf '%s
' "$out" | grep FAIL
  fail "fresh_pc_faults_test.py failed"
fi

echo "netcheck.py - the network check reads only, says what is unsafe and what changed (0.116.0)"
if out=$(run_test netcheck_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "netcheck_test.py failed"
fi

echo "spacecheck.py - the space check looks only and never names a kept folder (0.116.0)"
if out=$(run_test spacecheck_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "spacecheck_test.py failed"
fi

echo "quiet_install.py - installs with no Yes click: what an order may carry, the runner's refusals (0.110.0)"
if out=$(run_test quiet_install_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "quiet_install_test.py failed"
fi

echo "git_leftovers.py - a save cut off half-way is named for what it left (two-PC test 4, 2026-11-01)"
if out=$(run_test git_leftovers_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "git_leftovers_test.py failed"
fi

echo "outside.py - other people's tools as optional downloads, checked before they are unpacked (0.92.0)"
if out=$(run_test outside_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "outside_test.py failed"
fi

echo "ours.py - our own apps and libraries as optional downloads, checked before they are installed (0.93.0)"
if out=$(run_test ours_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "ours_test.py failed"
fi

echo "vrbench install - VR Bench downloaded with the simulator, or on its own (0.74.0)"
if out=$(run_test vrbench-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "vrbench-fixture.sh failed"
fi

echo "gu.py - the weekly tool check (0.67.0)"
if out=$(run_test gu-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "gu-fixture.sh failed"
fi
# 0.127.0: tests added with 0.126.0 and 0.127.0 (the Workshop's pull requests #20 and #26, and issue #25)
for t in gu_updates_test.py shadowed_module_test.py gr_checkin_test.py livecheck_test.py strain_test.py player_signs_test.py letgo_test.py faults_test.py shiptest_test.py parcel_sides_test.py safe_get_test.py download_guard_test.py release_sign_test.py safe_hold_test.py safe_model_test.py cmd_text_test.py privacy_look_test.py handover_unread_test.py builds_restore_test.py blank_secrets_test.py mom_starts_test.py doorman_door_test.py last_doors_test.py said_test.py sure_or_not_test.py reply_window_test.py game_wait_test.py; do
  if out=$(run_test "$t"); then ok "$(printf '%s\n' "$out" | tail -n 1)"
  else printf '%s\n' "$out" | grep FAIL; fail "$t failed"; fi
done
for t in gs-scan-since-fixture.sh; do
  if out=$(run_test "$t"); then ok "$(printf '%s\n' "$out" | tail -n 1)"
  else printf '%s\n' "$out" | grep FAIL; fail "$t failed"; fi
done

echo "gs-scan.sh - invented tags (3b) and which lane wrote each file (8, made fast in 0.111.0)"
for fx in gs-scan-3b-fixture.sh gs-scan-8-fixture.sh; do
  if out=$(run_test "$fx"); then
    ok "$fx: $(printf '%s\n' "$out" | tail -n 1)"
  else
    printf '%s\n' "$out" | grep -E "FAIL|MISSING|SHOULD NOT"
    fail "$fx failed"
  fi
done

echo "gd.py - Gold Digger shelves and the full scan's reminder (0.88.0)"
if out=$(run_test gd-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "gd-fixture.sh failed"
fi

echo "ch.py - code health: the working copy, no-caller code, drifted twins (0.89.0)"
if out=$(run_test ch-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "ch-fixture.sh failed"
fi

echo "features.py - every extra has a link and a set, and docs/EXTRAS.md is current (0.84.0)"
if out=$("$PY" "$TOOLS/features.py" lint 2>&1); then ok "$out"; else printf '%s\n' "$out"; fail "features.py lint"; fi
if out=$("$PY" "$TOOLS/features.py" doc --check 2>&1); then ok "$out"; else fail "$out"; fi

echo "gu_guard.py - test build before keeping an update (0.83.0)"
if out=$(run_test gu-guard-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "gu-guard-fixture.sh failed"
fi

echo "compact.py - the early summary that loses nothing (0.63.0)"
grep -q 'compact-hook.py pre' "$HERE/../../hooks/hooks.json" && grep -q '"PreCompact"' "$HERE/../../hooks/hooks.json"   && grep -q '"matcher": "compact"' "$HERE/../../hooks/hooks.json"   && ok "hooks.json runs the summary checkpoint before and after a summary" || fail "hooks.json is missing the compact hooks"
if out=$(run_test compact-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "compact-fixture.sh failed"
fi

echo "session-log.py - every session summary kept, one folder per project (0.44.0)"
if out=$(run_test session-log-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "session-log-fixture.sh failed"
fi

echo "handover.py - the handover light: is it safe to carry on from the other PC? (0.39.0)"
if out=$(run_test handover-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "handover-fixture.sh failed"
fi

echo "privacy-guard.py - the gaps the 2026-10-28 test day found, and the audit of what GitHub holds (0.95.0)"
if out=$(run_test privacy-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "privacy-fixture.sh failed"
fi

echo "games.py - which project games are on this PC, and what changed since its record (0.95.0)"
if out=$(run_test games-fixture.sh); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "games-fixture.sh failed"
fi

# privacy guard (0.86.0): a login or a home path is refused, ~ and the display name pass
PG="$HERE/../../tools/privacy-guard.py"
PGD=$(mktemp -d)
printf 'display_name = Tefa\n' > "$PGD/lanes.conf"
if printf 'see C:/Users/fakeuserq/notes\n' | USERNAME=fakeuserq LANES_CONFIG="$PGD/lanes.conf" LANES_STATE_DIR="$PGD" "$PY" "$PG" text >/dev/null 2>&1; then  # scrub-scan:allow (deliberate fixture)
  fail "privacy-guard let a home-folder path through"
else
  ok "privacy-guard refuses a home-folder path"
fi
if printf 'the login fakeuserq\n' | USERNAME=fakeuserq LANES_CONFIG="$PGD/lanes.conf" LANES_STATE_DIR="$PGD" "$PY" "$PG" text >/dev/null 2>&1; then
  fail "privacy-guard let the login through"
else
  ok "privacy-guard refuses the login"
fi
if printf 'notes in ~/x and C:/Users/Tefa/y and C:/Users/<you>/z\n' | USERNAME=fakeuserq LANES_CONFIG="$PGD/lanes.conf" LANES_STATE_DIR="$PGD" "$PY" "$PG" text >/dev/null 2>&1; then  # scrub-scan:allow (deliberate fixture)
  ok "privacy-guard lets ~, the display name and placeholders through"
else
  fail "privacy-guard refused a clean line"
fi
rm -rf "$PGD"

echo "collector.py - every launch of a project game is collected while it runs and shelved when it closes (lanes-next)"
if out=$(run_test collector_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "collector_test.py failed"
fi

echo "collector temperatures - the logger's lines copied even when a file vanishes, only the run's days, a stalled logger noticed (0.135.12, F-070, F-124)"
if out=$(run_test collector_temperature_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "collector_temperature_test.py failed"
fi

echo "ch.py corrections - the scanner's answer from its own output, which failure it was, every clone root (0.135.12, F-110, F-362)"
if out=$(run_test ch_corrections_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "ch_corrections_test.py failed"
fi

echo "update-check.py - the update note names every version in between, one short line each (0.135.12, F-363)"
if out=$(run_test update_lines_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "update_lines_test.py failed"
fi

echo "backstage.py - a game window goes behind yours from the moment it appears, your click brings it up, the kept pad, the flash log (0.125.0)"
if out=$(run_test backstage_test.py); then
  ok "$(printf '%s
' "$out" | tail -n 1)"
else
  printf '%s
' "$out" | grep FAIL
  fail "backstage_test.py failed"
fi

echo "rider.py - the BeG0nE rider lives through a held file, a broken filer and a failed pass; game=? is never a folder"
if out=$(run_test rider_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "rider_test.py failed"
fi

echo
echo "hidden.py + window-scan.py - every program Lanes starts opens no black window (0.125.1)"
if out=$(run_test hidden_test.py); then
  ok "$(printf '%s
' "$out" | tail -n 1)"
else
  printf '%s
' "$out" | grep FAIL
  fail "hidden_test.py failed"
fi

echo
echo "autosave.py - the rider saves its own reports and nothing else; busy git or a dirty clone is left alone"
if out=$(run_test autosave_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "autosave_test.py failed"
fi

echo
echo "fullscan_lock.py - one full scan at a time, held on GitHub; a left-over claim expires"
if out=$(run_test fullscan_lock_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "fullscan_lock_test.py failed"
fi

echo
echo "od.py - the four false alarms of the 2026-12-14 scan stay gone (0.137.1, F-447)"
if out=$(run_test od_false_alarms_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "od_false_alarms_test.py failed"
fi
echo
echo "standing.py - the front page's sentence reaches the game's own page, and an old page is named (0.138.0, F-556)"
if out=$(run_test standing_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "standing_test.py failed"
fi

echo
echo "clash.py - what must not run at the same time is kept apart, on one PC and across both (lanes-next)"
if out=$(run_test clash_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "clash_test.py failed"
fi
if out=$("$PY" "$TOOLS/clash.py" audit 2>&1); then ok "$out"; else printf '%s\n' "$out"; fail "clash.py audit"; fi
if out=$("$PY" "$TOOLS/clash.py" doc --check 2>&1); then ok "$out"; else fail "$out"; fi

echo
echo "endwork.py + briefcache.py - the end helper's turn file, and a start-up check that waits for its fresh result (0.107.0)"
if out=$(run_test endwork_test.py); then
  ok "$(printf '%s\n' "$out" | tail -n 1)"
else
  printf '%s\n' "$out" | grep FAIL
  fail "endwork_test.py failed"
fi

# 0.138.1 (F-567): 15 test files were named nowhere above, so no release had ever run them. Every one
# without a block of its own is reported here; a new test is picked up by itself.
echo
echo "every test not named above (0.138.1)"
for f in "$HERE"/*_test.py "$HERE"/*-fixture.sh; do
  n="$(basename "$f")"
  [ -e "$RUNS/$n.told" ] && continue
  if out=$(run_test "$n"); then
    ok "$n"
  else
    printf '%s\n' "$out" | grep -E "FAIL|Error" | head -8
    fail "$n failed"
  fi
done

echo
if [ "$FAILED" -eq 0 ]; then
  echo "smoke-test: all assertions passed"
else
  echo "smoke-test: FAILURES above"
fi
exit "$FAILED"
