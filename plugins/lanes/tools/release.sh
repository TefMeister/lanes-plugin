#!/usr/bin/env bash
# release.sh - publish a lanes version ONLY if every check passes. The one way to release.
#
#   bash plugins/lanes/tools/release.sh X.Y.Z "one-line release notes"     check, then publish
#   bash plugins/lanes/tools/release.sh X.Y.Z --check                       check only, publish nothing
#
# Why this exists (2026-09-28): 0.31.1 was published with a person's name in it. The privacy scan DID catch it,
# but the release ran in the same command line as the checks, behind a pipe that hid their failure. A check that
# does not stop the release is decoration. Here every check runs on its own, its exit code is read, and nothing
# is tagged or published unless all of them passed.
#
# What it checks, in order (it stops at the first failure and says which):
#   1. the version is X.Y.Z in all four places: plugin.json, marketplace.json, the newest CHANGELOG line,
#      and the front page (the installer reads marketplace.json; RELEASE-CHECKLIST B8)
#   2. everything is committed (nothing unsaved could slip past the checks)
#   3. the tag vX.Y.Z does not exist yet, and (0.69.2) GitHub has nothing this copy lacks (another PC's release)
#   4. the privacy scan finds nothing that identifies a person
#   5. the smoke test and the hooks test pass
#   6. no black windows: every process start goes through hidden.py (window-scan.py), and a live run shows none
#   7. the list of tried downloads is whole (safe_get.py lint) and the signing key is here (0.140.0)
# Then it signs every file (release_sign.py: without a good signature no user's PC takes the update), pushes, tags vX.Y.Z, pushes the tag, and creates the GitHub Release marked Latest.
set -uo pipefail

VERSION="${1:-}"
NOTES="${2:-}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: release.sh X.Y.Z \"notes\" | --check"; exit 2; }
[ -n "$NOTES" ] || { echo "give one line of release notes, or --check"; exit 2; }

HERE="$(cd "$(dirname "$0")" && pwd)"
PLUGIN="$(cd "$HERE/.." && pwd)"
ROOT="$(cd "$PLUGIN/../.." && pwd)"
cd "$ROOT" || exit 2
REL="${PLUGIN#$ROOT/}"   # the plugin folder relative to the repo, so Windows Python can open it
PY=""
SHOW_LINES=20   # how many lines of a failed check are printed
PULL_RETRY_S=20  # wait before the second try of a pull that failed
for cand in python3 python py; do
  command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1 && { PY="$cand"; break; }
done
[ -n "$PY" ] || { echo "STOP: no python found"; exit 1; }
# F-523, F-824: a release never runs beside a game; the two test sets look again on the way
"$PY" "$HERE/gentle.py" shell $$ "the release's check" --until-closed \
  || { echo "STOP: a game never closed. Nothing was tagged or published."; exit 1; }
export LANES_GENTLE=1

stop() { echo; echo "STOP: $*"; echo "Nothing was tagged or published."; exit 1; }
ok() { echo "  ok    $*"; }

# The clash guard (tools/clash.py): one release at a time on either PC, and none while /ch tidies or /od publishes.
if "$PY" "$REL/tools/features.py" is-on clash_guard; then
  line=$("$PY" "$REL/tools/clash.py" take release "--shell-pid=$$") || stop "$line"
  trap '"$PY" "$REL/tools/clash.py" release release >/dev/null 2>&1' EXIT
fi
# every command, hook, tool and extra says whether it clashes with anything
"$PY" "$REL/tools/clash.py" audit >/dev/null || stop "$("$PY" "$REL/tools/clash.py" audit)"

echo "Checking lanes $VERSION before any release"

# 1. the version in all four places
pv=$("$PY" -c "import json; print(json.load(open('$REL/.claude-plugin/plugin.json'))['version'])")
mv=$("$PY" -c "import json; print([p['version'] for p in json.load(open('.claude-plugin/marketplace.json'))['plugins'] if p['name']=='lanes'][0])")
cv=$(grep -m1 -oE '^- \*\*[0-9]+\.[0-9]+\.[0-9]+\*\*' "$REL/CHANGELOG.md" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')
grep -q "\`$VERSION\`" README.md && rv="$VERSION" || rv="(not found)"
[ "$pv" = "$VERSION" ] || stop "plugin.json says $pv, not $VERSION"
[ "$mv" = "$VERSION" ] || stop "marketplace.json says $mv, not $VERSION (this is the one the installer reads)"
[ "$cv" = "$VERSION" ] || stop "the newest CHANGELOG line is $cv, not $VERSION"
[ "$rv" = "$VERSION" ] || stop "the front page does not name $VERSION"
# every feature is optional (0.84.0, PROTOCOL section 32): the CHANGELOG line names its on/off switch
grep -m1 -E '^- \*\*[0-9]+\.[0-9]+\.[0-9]+\*\*' "$REL/CHANGELOG.md" | grep -q "On or off:" \
  || stop "the CHANGELOG line for $VERSION does not end with \"On or off: \`<extra>\`.\" (or \"On or off: nothing new.\"): every new feature is an extra in tools/features.py"
ok "version $VERSION in plugin.json, marketplace.json, CHANGELOG and the front page"

# 2. everything committed
[ -z "$(git status --porcelain)" ] || { git status --short | head; stop "there are unsaved changes; commit them first so the checks see what is published"; }
ok "everything is committed"

# 3. the tag is new
git fetch -q --tags origin 2>/dev/null
git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null && stop "the tag v$VERSION already exists"
ok "tag v$VERSION is new"

# 3b. nothing on GitHub that this copy lacks (0.69.2). Another PC may have released while this session worked;
# the checks below must run on top of that version, never on an older copy merged in afterwards.
git fetch -q origin 2>/dev/null
BEHIND=$(git rev-list --count HEAD..@{upstream} 2>/dev/null || echo 0)
[ "$BEHIND" = "0" ] || stop "GitHub has $BEHIND commit(s) this copy does not (another PC released?). Run git pull --rebase, keep both sides' changes, put this version's CHANGELOG line above theirs, then release again"
ok "this copy has everything on GitHub"

# 4. privacy
if ! out=$("$PY" "$REL/tools/scrub-scan.py" . 2>&1); then
  printf '%s\n' "$out" | head -"$SHOW_LINES"
  stop "the privacy scan found something that identifies a person"
fi
ok "privacy scan clean"

# 5. tests
# side by side since 0.138.1 (F-563: each makes its own test board now)
SAID="$(mktemp -d)"
bash "$HERE/tests/smoke-test.sh" > "$SAID/smoke" 2>&1 & smoke_pid=$!
bash "$HERE/tests/hooks-test.sh" > "$SAID/hooks" 2>&1 & hooks_pid=$!
smoke_rc=0; hooks_rc=0
wait "$smoke_pid" || smoke_rc=$?
wait "$hooks_pid" || hooks_rc=$?
smoke_said="$(cat "$SAID/smoke")"; hooks_said="$(cat "$SAID/hooks")"; rm -rf "$SAID"
if [ "$smoke_rc" -ne 0 ]; then
  printf '%s\n' "$smoke_said" | grep -E "FAIL" | head -"$SHOW_LINES"
  stop "the smoke test failed"
fi
ok "smoke test passed"
if [ "$hooks_rc" -ne 0 ]; then
  printf '%s\n' "$hooks_said" | grep -E "FAIL" | head -"$SHOW_LINES"
  stop "the hooks test failed"
fi
ok "hooks test passed"

"$PY" "$HERE/gentle.py" hold "the release's check" || stop "a game never closed"

# 6. no black windows (0.125.1, 2026-11-26: they came back with new versions three times, each new tool repeating the
# mistake). Every process start goes through tools/hidden.py, and a live run proves no console window shows.
if ! out=$("$PY" "$REL/tools/window-scan.py" "$REL" 2>&1); then
  printf '%s\n' "$out" | head -"$SHOW_LINES"
  stop "a process start does not go through hidden.py, so it could open a black window on the desktop"
fi
ok "every process start goes through hidden.py"
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*|Windows_NT)
    if ! out=$("$PY" "$REL/tools/tests/no_window_live.py" 2>&1); then
      printf '%s\n' "$out" | head -"$SHOW_LINES"
      stop "the live check saw a console window (or could not run): no version with a black window ships"
    fi
    ok "the live check saw no console window"
    ;;
esac

# 7. the two download checks (0.140.0, PROTOCOL section 59)
out=$("$PY" "$REL/tools/safe_get.py" lint) || stop "the list of tried downloads is not whole: $out"
out=$("$PY" "$REL/tools/safe_record.py" unboxed) || stop "a ready-made download has no Windows Sandbox run on file (safe_record.py sandbox <DL-number>): $out"
out=$("$PY" "$REL/tools/safe_page.py" check) || stop "the page 'What Lanes downloads' is behind the list: $out"
"$PY" "$REL/tools/release_sign.py" have-key || stop "the signing key is not on this PC: users would refuse this version"
ok "the list of tried downloads is whole, and the signing key is here"

if [ "$NOTES" = "--check" ]; then
  echo; echo "All checks passed. --check: nothing was published."
  exit 0
fi

echo "All checks passed. Publishing lanes $VERSION"
# once (2026-11-16) a pull here failed with "Cannot rebase onto multiple branches" and worked a minute later: try twice
# 2026-12-25: a branch that held merges was replayed step by step though GitHub had nothing new, stuck on a clash, and left
# the copy every open window runs from half-done. Nothing new on GitHub = nothing to do; a clash is undone on the spot.
level() {    # never `git pull` (F-562, tools/gitsave.py)
  git fetch -q --no-write-fetch-head || return 1
  git merge-base --is-ancestor '@{u}' HEAD && return 0
  git rebase -q '@{u}' && return 0
  git rebase --abort 2>/dev/null
  return 1
}
level || { sleep "$PULL_RETRY_S"; level; } || stop "could not bring the branch up to date"
"$PY" "$REL/tools/release_sign.py" sign . || stop "could not sign this version"
git add "$REL/.claude-plugin/release.manifest" "$REL/.claude-plugin/release.manifest.sig"
git diff --cached --quiet || git commit -q -m "Lanes $VERSION: signed" || stop "could not save the signature"
"$PY" "$REL/tools/release_sign.py" verify-ref . HEAD || stop "the signature does not fit what would be published"
git push -q || stop "push failed"
git tag "v$VERSION" && git push -q origin "v$VERSION" || stop "could not push the tag"
gh release create "v$VERSION" --verify-tag --latest --title "$VERSION" --notes "$NOTES" || stop "the tag is pushed but the GitHub Release failed; run: gh release create v$VERSION --verify-tag --latest"
echo "Published lanes $VERSION"

# 0.113.1: a test copy that is not the public one (2026-11-12: 0.112.0 was released on the test copy alone and called
# public). With `release_public = <the public copy's folder>` in lanes.conf, the last line names the step still to do.
CONF="${LANES_CONFIG:-$HOME/.claude/lanes.conf}"
PUB=$(sed -n 's/^release_public *= *//p' "$CONF" 2>/dev/null | head -n 1 | tr -d '\r' | sed 's/[[:space:]][[:space:]]*#.*$//; s/[[:space:]]*$//')
if [ -n "$PUB" ] && [ -d "$PUB" ]; then
  HERE_TOP=$(git rev-parse --show-toplevel 2>/dev/null)
  PUB_TOP=$(git -C "$PUB" rev-parse --show-toplevel 2>/dev/null)
  if [ -n "$PUB_TOP" ] && [ "$HERE_TOP" != "$PUB_TOP" ]; then
    echo "NEXT: this was the test copy. The public copy is NOT released yet: carry $VERSION's changes into it"
    echo "      (plugins/lanes and the two version spots), commit there, and run tools/release.sh $VERSION there."
    exit 0
  fi
fi
# 0.145.1 (F-767): out for everybody, and every test has just passed: a written Lanes fix with a test of its own is proven and
# leaves the fault list. Never stops a release: the list is this PC's own.
"$PY" "$REL/tools/faults.py" proven "$VERSION" 2>/dev/null || true
