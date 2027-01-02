#!/usr/bin/env bash
# builds-fixture.sh - asserts builds.py keeps every build, keeps two PCs' numbers apart, and never
# pushes a local-only file. Plays two PCs against one bare "GitHub" repo in a temp folder, and never
# reads or writes the real lanes.conf (LANES_CONFIG points at a scratch file).
#   bash tools/tests/builds-fixture.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOL="$(cd "$HERE/.." && pwd)/builds.py"
PY=""
for cand in python3 python py; do
  command -v "$cand" >/dev/null 2>&1 || continue
  "$cand" -c "" >/dev/null 2>&1 || continue
  PY="$cand"; break
done
[ -n "$PY" ] || { echo "builds-fixture: no working python"; exit 2; }

T="$(mktemp -d)"; T="$(cygpath -m "$T" 2>/dev/null || echo "$T")"; trap 'rm -rf "$T"' EXIT
FAILED=0; N=0
ok()   { N=$((N+1)); printf '  ok    %s\n' "$1"; }
fail() { N=$((N+1)); printf '  FAIL  %s\n' "$1"; FAILED=1; }
has()  { case "$2" in *"$1"*) ok "$3" ;; *) fail "$3 (expected: $1)" ;; esac; }
hasnt(){ case "$2" in *"$1"*) fail "$3 (did NOT expect: $1)" ;; *) ok "$3" ;; esac; }

export GIT_AUTHOR_NAME=fixture GIT_AUTHOR_EMAIL=fixture@example.invalid
export GIT_COMMITTER_NAME=fixture GIT_COMMITTER_EMAIL=fixture@example.invalid
git init -q --bare -b main "$T/remote.git"
git clone -q "$T/remote.git" "$T/pc1" 2>/dev/null
git -C "$T/pc1" commit -q --allow-empty -m start && git -C "$T/pc1" push -q -u origin main 2>/dev/null
git clone -q "$T/remote.git" "$T/pc2" 2>/dev/null

APP="$T/app"; mkdir -p "$APP/mods/data" "$APP/mods/edited"
echo game > "$APP/game.exe"; echo v1 > "$APP/mod.dll"; echo cfg > "$APP/mods/data/a.txt"
echo edited-game-file > "$APP/mods/edited/level.pak"; echo noise > "$APP/mods/log.txt"
printf 'builds_app.proj = %s\n' "$APP" > "$T/lanes.conf"
export LANES_CONFIG="$T/lanes.conf"
pc() { local who="$1"; shift; LANES_BUILDS="$T/$who" "$PY" "$TOOL" "$@" 2>&1; }

echo "init + snap"
out=$(pc pc1 init proj --app "$APP" --ours mod.dll --ours mods --skip log.txt --local-only mods/edited --series 1.0.0)
has "PROJECT.conf" "$out" "init writes the project settings"
out=$(pc pc1 snap proj "first" --note "the first build")
has "v1.0.0-b001 - first" "$out" "first build is b001"
has "github: pushed" "$out" "the build is pushed"
B1="$T/pc1/proj/v1.0.0-b001 - first"
[ -f "$B1/mod.dll" ] && ok "our file is copied" || fail "our file is copied"
[ -f "$B1/game.exe" ] && fail "the app's own file is NOT copied" || ok "the app's own file is NOT copied"
[ -f "$B1/mods/log.txt" ] && fail "skipped file is not copied" || ok "skipped file is not copied"
[ -f "$B1/mods/edited/level.pak" ] && ok "local-only file is kept on the PC" || fail "local-only file is kept on the PC"
tracked=$(git -C "$T/pc1" ls-files)
hasnt "level.pak" "$tracked" "local-only file is never committed"
has "mods/data/a.txt" "$tracked" "an ordinary file of ours is committed"
has "mods/edited/level.pak" "$(cat "$B1/MANIFEST.sha256")" "local-only file is still in the manifest"

echo "which"
out=$(pc pc1 which proj); has "holds v1.0.0-b001" "$out" "which: the app folder matches b001"
# F-372 (0.136.3): a text file that differs only in its line endings is the same file
printf 'cfg\r\n' > "$APP/mods/data/a.txt"
out=$(pc pc1 which proj); has "holds v1.0.0-b001" "$out" "which: only line endings changed still matches b001"
echo cfg > "$APP/mods/data/a.txt"
echo v2 > "$APP/mod.dll"
out=$(pc pc1 which proj); has "matches NO saved build" "$out" "which: an unsaved change is reported"

echo "two PCs make the same number at the same moment"
git -C "$T/pc2" pull -q --rebase 2>/dev/null
out=$(pc pc1 snap proj "pc1 change" --note "from pc1"); has "b002" "$out" "pc1 makes b002 and pushes"
# pc2 has not seen it: skip its pull, the way a push from the other PC lands between pull and push
out=$(LANES_BUILDS_TEST_SKIP_FIRST_PULL=1 pc pc2 snap proj "pc2 change" --note "from pc2")
has "had already used b002" "$out" "pc2's push is refused and it notices the clash"
has "b003 - pc2 change" "$out" "pc2's build moves to b003"
has "github: pushed" "$out" "and is then pushed"
git -C "$T/pc1" pull -q --rebase 2>/dev/null
dups=$(ls "$T/pc1/proj" | grep -o '^v1.0.0-b[0-9]*' | sort | uniq -d)
[ -z "$dups" ] && ok "no two builds share a number" || fail "no two builds share a number ($dups)"

echo "result"
out=$(pc pc1 result proj 1 "worked fine"); has "result recorded" "$out" "result is recorded"
has "worked fine" "$(cat "$T/pc1/proj/INDEX.md")" "the index shows the result"

echo "restore on the other PC"
git -C "$T/pc2" pull -q --rebase 2>/dev/null
out=$(pc pc2 restore proj 1); has "dry run" "$out" "restore without --yes changes nothing"
has "kept on the other PC only" "$out" "restore names the local-only file that is missing"
out=$(pc pc2 restore proj 1 --yes); has "stopped: files missing" "$out" "restore refuses while a file is missing"
echo v9 > "$APP/mod.dll"
has "saved as a build first" "$(pc pc1 restore proj 1)" "dry run warns when the app folder is unsaved"
out=$(LANES_BUILDS_TEST_LOCKED=mod.dll pc pc1 restore proj 1 --yes)
has "stopped before changing anything" "$out" "a file still in use: restore stops before touching anything (F-018)"
has "mod.dll" "$out" "and names the file"
hasnt "Traceback" "$out" "and no Python error"
mkdir -p "$T/noapp"; printf 'builds_app.proj = %s\n' "$T/noapp/Game" > "$T/lanes-noapp.conf"
out=$(LANES_CONFIG="$T/lanes-noapp.conf" pc pc1 restore proj 1 --yes)
has "holds no game here" "$out" "a game folder that is not on this PC: restore refuses (F-030)"
[ ! -d "$T/noapp/Game" ] && ok "and makes no folder" || fail "and makes no folder"
out=$(pc pc1 restore proj 1 --yes)
has "done: the app folder holds v1.0.0-b001" "$out" "restore puts b001 back"
[ "$(cat "$APP/mod.dll")" = "v1" ] && ok "the restored file is b001's" || fail "the restored file is b001's"
[ -f "$APP/game.exe" ] && ok "the app's own file is untouched" || fail "the app's own file is untouched"
has "before restoring b001" "$(ls "$T/pc1/proj")" "the unsaved app folder was kept as a build first"

echo "check (session start, 0.28.0)"
# pc1's app folder holds b001 while newer builds exist: an informational line, and no path in it
out=$(pc pc1 check)
has "a newer build" "$out" "check: says a newer build is saved when the folder holds an older one"
hasnt "$T" "$out" "check: never prints a folder path"
has "builds.py back proj 1" "$out" "check: says how to mark going back as on purpose"

echo "going back on purpose (0.32.0)"
out=$(pc pc1 back proj 99 "no such build"); has "no build b099" "$out" "back: refuses a build that does not exist"
out=$(pc pc1 back proj 1 "   "); has "say why" "$out" "back: refuses an empty reason"
out=$(pc pc1 back proj 1 "the later ones were tests that did not work")
has "stays on b001 on purpose" "$out" "back: notes the build"
has "github: pushed" "$out" "back: the note is pushed, so the other PC knows too"
has "b001 held on purpose while b" "$(cat "$T/pc1/proj/HELD.txt")" "back: HELD.txt carries the note"
out=$(pc pc1 check); [ -z "$out" ] && ok "check: silent while the folder holds the build noted as on purpose" \
                                  || fail "check: silent while the folder holds the build noted as on purpose (got: $out)"
has "noted as on purpose" "$(pc pc1 which proj)" "which: says staying behind is on purpose"
SRC="$T/newer-src"; mkdir -p "$SRC"; echo v-newer > "$SRC/mod.dll"
pc pc1 snap proj "made after the note" --note "a build saved after going back" --source "$SRC" >/dev/null
out=$(pc pc1 check)
has "a newer build" "$out" "check: a build saved AFTER the note is reported again"
echo v-unsaved > "$APP/mod.dll"
out=$(pc pc1 check)
has "matches NO saved build" "$out" "check: a swapped file is reported"
has "- proj:" "$out" "check: names the project"
hasnt "$T" "$out" "check: still no folder path when something differs"
pc pc1 snap proj "saved now" --note "the unsaved change, saved" >/dev/null
out=$(pc pc1 check); [ -z "$out" ] && ok "check: silent when the folder holds the newest build" \
                                  || fail "check: silent when the folder holds the newest build (got: $out)"
mv "$APP" "$T/app-moved"
out=$(pc pc1 check); has "is not there any more" "$out" "check: a missing app folder named in lanes.conf is reported"
mv "$T/app-moved" "$APP"
out=$(LANES_BUILDS="" LANES_CONFIG="$T/none.conf" "$PY" "$TOOL" check 2>&1)
[ -z "$out" ] && ok "check: silent when no builds repo is set" || fail "check: silent when no builds repo is set (got: $out)"

echo "a brand-new, empty builds repo (the first push sets it up)"
git init -q --bare -b main "$T/fresh.git"
mkdir -p "$T/fresh" && git -C "$T/fresh" init -q -b main && git -C "$T/fresh" remote add origin "$T/fresh.git"
pc fresh init proj --app "$APP" --ours mod.dll >/dev/null
out=$(pc fresh snap proj "first" --note "first ever"); has "github: pushed" "$out" "the first build is pushed to an empty repo"
out=$(pc fresh snap proj "second" --note "and again"); has "github: pushed" "$out" "and the next one pulls and pushes normally"

echo "one folder per feature (0.46.0)"
out=$(pc pc1 snap proj "ladder first try" --note "a feature build" --feature "Ladder climb")
has "Ladder climb/v1.0.0-b" "$out" "snap --feature saves into the feature's folder"
[ -d "$T/pc1/proj/Ladder climb" ] && ok "the feature folder exists" || fail "the feature folder exists"
FNUM=$(echo "$out" | grep -o 'b[0-9]\{3\} - ladder' | head -1 | grep -o '[0-9]\{3\}')
out=$(pc pc1 snap proj "after the feature" --note "a build with no feature")
NEXT=$(echo "$out" | grep -o 'b[0-9]\{3\} - after' | head -1 | grep -o '[0-9]\{3\}')
[ "$((10#$NEXT))" -eq "$((10#$FNUM + 1))" ] && ok "numbers run on across folders" || fail "numbers run on across folders ($FNUM then $NEXT)"
has "ladder first try" "$(pc pc1 list proj --feature "Ladder climb")" "list --feature shows that feature's builds"
hasnt "after the feature" "$(pc pc1 list proj --feature "Ladder climb")" "list --feature leaves the others out"
has "Ladder climb: 1 build(s)" "$(pc pc1 features proj)" "features: counts each folder"
has "Feature:** Ladder climb" "$(cat "$T/pc1/proj/Ladder climb/"*/CHANGES.md)" "CHANGES.md names the feature"
has "holds v1.0.0-b$NEXT" "$(pc pc1 which proj)" "which still works with feature folders"
out=$(pc pc1 restore proj "$((10#$FNUM))" --yes); has "done: the app folder holds Ladder climb/" "$out" "restore finds a build in a feature folder"
pc pc1 restore proj "$((10#$NEXT))" --yes >/dev/null
# F-490 (0.137.4): a --feature in another letter case joins the existing folder under ITS spelling, and is committed
out=$(pc pc1 snap proj "ladder case try" --note "same feature, other case" --feature "ladder CLIMB")
has "Ladder climb/v1.0.0-b" "$out" "snap --feature in another letter case uses the existing folder's spelling"
untracked=$(git -C "$T/pc1" status --porcelain --untracked-files=all)
hasnt "ladder case try" "$untracked" "the other-case feature build is committed, nothing left untracked"
has "Ladder climb: 2 build(s)" "$(pc pc1 features proj)" "features: one folder, not two spellings"
has "ladder case try" "$(pc pc1 list proj --feature "LADDER climb")" "list --feature ignores letter case"
pc pc1 restore proj "$((10#$NEXT))" --yes >/dev/null

echo "the originals (0.46.0)"
echo original-settings > "$APP/mods/data/settings.ini"
out=$(pc pc1 vanilla proj mods/data/settings.ini); has "saved    mods/data/settings.ini" "$out" "vanilla: saves the original"
has "the hash list only" "$out" "vanilla: pushes the hash list"
V="$T/pc1/proj/_vanilla"
[ "$(cat "$V/mods/data/settings.ini")" = "original-settings" ] && ok "the copy is the original" || fail "the copy is the original"
tracked=$(git -C "$T/pc1" ls-files)
has "proj/_vanilla/MANIFEST.sha256" "$tracked" "the hash list is committed"
hasnt "_vanilla/mods" "$tracked" "an original file is NEVER committed"
echo modded-settings > "$APP/mods/data/settings.ini"
out=$(pc pc1 vanilla proj mods/data/settings.ini); has "first copy wins" "$out" "vanilla: never overwrites the first copy"
[ "$(cat "$V/mods/data/settings.ini")" = "original-settings" ] && ok "the original survives a second save" || fail "the original survives a second save"
out=$(pc pc1 vanilla proj mod.dll); has "matches one of our saved builds" "$out" "vanilla: refuses a file that is already ours"
pc pc1 snap proj "with modded settings" --note "settings changed" >/dev/null
has "holds" "$(pc pc1 which proj)" "a build after a vanilla save still matches"
out=$(pc pc1 vanilla-restore proj); has "dry run" "$out" "vanilla-restore without --yes changes nothing"
[ -f "$APP/mod.dll" ] && ok "dry run left our files in place" || fail "dry run left our files in place"
out=$(pc pc1 vanilla-restore proj --yes); has "1 original(s) put back" "$out" "vanilla-restore puts the original back"
[ "$(cat "$APP/mods/data/settings.ini")" = "original-settings" ] && ok "the app file is the original again" || fail "the app file is the original again"
[ -f "$APP/mod.dll" ] && fail "our files are gone after vanilla-restore" || ok "our files are gone after vanilla-restore"
[ -f "$APP/game.exe" ] && ok "the app's own other files are untouched" || fail "the app's own other files are untouched"
pc pc1 snap proj "plain app" --note "a build holding an untouched original" >/dev/null
hasnt "plain app/mods/data/settings.ini" "$(git -C "$T/pc1" ls-files)" "a build file identical to an original is never committed"
echo original-settings-2 > "$APP/mods/data/other.ini"
pc pc1 vanilla proj mods/data/other.ini >/dev/null
git -C "$T/pc2" pull -q --rebase 2>/dev/null
out=$(LANES_BUILDS="$T/pc2" "$PY" "$TOOL" check 2>&1); has "saved on the other PC but not on this one" "$out" "check: the other PC hears an original is missing there"
hasnt "$T" "$out" "check: no folder path in the originals line"
out=$(pc pc2 vanilla proj --fill); has "this PC's copy of the original" "$out" "vanilla --fill saves it on the other PC"
out=$(pc pc1 restore proj "$((10#$FNUM))" --yes); has "original app file(s) put back" "$out" "restore puts back an original a removed folder of ours held"

echo "a build kept on this PC (--no-push) no longer blocks the next pull (0.111.2)"
# 2026-11-12, Developer PC: Silent Hill 2 b006 saved with --no-push left an untracked folder and an INDEX.md row,
# and every later which / result / snap stopped at "cannot pull with rebase: You have unstaged changes".
git -C "$T/pc2" pull -q --rebase 2>/dev/null
SRC2="$T/kept-src"; mkdir -p "$SRC2"; echo v-kept > "$SRC2/mod.dll"
out=$(pc pc2 snap proj "kept here" --note "saved on this PC only" --source "$SRC2" --no-push)
has "kept on this PC only" "$out" "snap --no-push says the build stays on this PC for now"
KNUM=$(echo "$out" | grep -o 'b[0-9]\{3\} - kept' | head -1 | grep -o '[0-9]\{3\}')
out=$(pc pc2 check); has "saved on this PC only, not on GitHub yet" "$out" "check: names the build kept on this PC"
has "builds.py push" "$out" "check: says how to send it up"
hasnt "$T" "$out" "check: no folder path in that line"
SRC3="$T/other-src"; mkdir -p "$SRC3"; echo v-other > "$SRC3/mod.dll"
out=$(pc pc1 snap proj "pc1 meanwhile" --note "the other PC takes the same number" --source "$SRC3")
has "b$KNUM - pc1 meanwhile" "$out" "meanwhile the other PC saves a build with the same number"
out=$(pc pc2 which proj)
hasnt "unstaged changes" "$out" "which: no longer stopped by the kept build"
has "kept on this PC until now, sent up" "$out" "which: sends the kept build up first"
has "github: pushed" "$out" "the kept build is pushed"
has "kept here" "$(git -C "$T/remote.git" log --format=%s -3)" "the kept build is on GitHub"
git -C "$T/pc1" pull -q --rebase 2>/dev/null
dups=$(ls "$T/pc1/proj" | grep -o '^v1.0.0-b[0-9]*' | sort | uniq -d)
[ -z "$dups" ] && ok "the kept build moved to a free number" || fail "the kept build moved to a free number ($dups)"
rows=$(grep -c "kept here" "$T/pc1/proj/INDEX.md"); [ "$rows" = "1" ] && ok "the index lists the kept build once" \
                                                                      || fail "the index lists the kept build once ($rows)"
has "saved on this PC only" "$(grep 'kept here' "$T/pc1/proj/INDEX.md")" "its row keeps the note from CHANGES.md"
[ -z "$(git -C "$T/pc2" status --porcelain)" ] && ok "the store is clean afterwards" || fail "the store is clean afterwards"
out=$(pc pc2 push); has "every saved build is on GitHub" "$out" "push: says when nothing is kept"
echo "a hand edit" >> "$T/pc2/proj/PROJECT.conf"
out=$(pc pc2 result proj 1 "still fine")
has "no saved build explains" "$out" "a change no build explains: the tool stops and says so"
has "proj/PROJECT.conf" "$out" "and names the file"
has "git stash" "$out" "and says what to do with it"
git -C "$T/pc2" checkout -q -- proj/PROJECT.conf

echo "a long title is shortened to fit Windows' path limit, and a cut-off copy is never kept (0.116.0)"
# 2026-11-14, Developer PC: a long build title made a path too long; the copy stopped half way (WinError 3), the half
# build stayed, and the next snap pushed it as a build (Village holsters b119, 176 of 322 files, no manifest).
mkpath() { "$PY" - "$1" "$2" <<'EOF'
import os, sys
base, total = sys.argv[1], int(sys.argv[2])
rel = "mods/" + "d" * 40 + "/"
rel += "f" * (total - len(os.path.abspath(base)) - 1 - len(rel) - 4) + ".txt"
full = os.path.join(base, rel); os.makedirs(os.path.dirname(full), exist_ok=True)
open(full, "w").write("x")
EOF
}
LS="$T/ls"; mkdir -p "$LS/mods"; echo v-long > "$LS/mod.dll"; mkpath "$LS" 180
LONGT="a very long build title that goes on and on about holsters and seated play and the left hand docking again"
out=$(pc pc2 snap proj "$LONGT" --note "long title" --source "$LS")
has "shortened to fit" "$out" "a title too long for the path limit is shortened"
has "github: pushed" "$out" "and the build is saved and pushed"
newest=$(ls "$T/pc2/proj" | grep '^v1.0.0-b' | sort | tail -1)
[ -f "$T/pc2/proj/$newest/MANIFEST.sha256" ] && ok "the shortened build is complete" || fail "the shortened build is complete"
# 0.135.2 (F-033, Village b157 2026-11-23): "stopped at 585 of 649 files" after "shortened to fit": a folder may be
# only 247 characters long on Windows (12 fewer than a file), so a deep folder with a short file name ran out first
LS3="$T/l3"; mkdir -p "$LS3/mods"; echo v-l3 > "$LS3/mod.dll"
"$PY" - "$LS3" <<'EOF2'
import os, sys
base = sys.argv[1]; d = "mods/" + "d" * (175 - len(os.path.abspath(base)) - 6)
os.makedirs(os.path.join(base, d), exist_ok=True); open(os.path.join(base, d, "f.txt"), "w").write("x")
EOF2
out=$(pc pc2 snap proj "$LONGT" --note "deep folder" --source "$LS3")
has "github: pushed" "$out" "a deep folder with a short file name: the title is shortened enough for the folder too"
newest=$(ls "$T/pc2/proj" | grep '^v1.0.0-b' | sort | tail -1)
[ -f "$T/pc2/proj/$newest/MANIFEST.sha256" ] && ok "and that build is complete" || fail "and that build is complete"
LS2="$T/l2"; mkdir -p "$LS2/mods"; echo v-l2 > "$LS2/mod.dll"; mkpath "$LS2" 250
before=$(ls "$T/pc2/proj" | wc -l)
out=$(pc pc2 snap proj "too deep" --note "no room" --source "$LS2")
has "no room for a title" "$out" "with no room even for a short title, snap refuses"
[ "$(ls "$T/pc2/proj" | wc -l)" = "$before" ] && ok "and copies nothing" || fail "and copies nothing"
out=$(LANES_BUILDS_TEST_FAIL_AFTER=1 pc pc2 snap proj "cut off" --note "copy fails half way" --source "$LS")
has "Nothing was kept or sent up" "$out" "a copy that stops half way says so"
[ -z "$(ls "$T/pc2/proj" | grep 'cut off')" ] && ok "and leaves no half build behind" || fail "and leaves no half build behind"
HB="$T/pc2/proj/v1.0.0-b099 - half"; mkdir -p "$HB"; echo part > "$HB/mod.dll"   # an old half build, no manifest
out=$(pc pc2 which proj)
has "NOT sent up" "$out" "an old half build found in the store is not sent up"
hasnt "b099 - half" "$(git -C "$T/remote.git" log --format=%s -5)" "it never reaches GitHub"
[ -f "$T/pc2/.half-builds/proj/v1.0.0-b099 - half/mod.dll" ] && ok "it is kept aside on this PC" || fail "it is kept aside on this PC"
[ -z "$(git -C "$T/pc2" status --porcelain)" ] && ok "and the store is clean" || fail "and the store is clean"

echo "a build saved from a half-empty --source folder keeps the previous build's other files (0.131.0)"
# 2026-12-05, Build PC: prototype-vr b012 was snapped from a folder holding only d3d9.dll; the build counted
# openxr_loader.dll and prototype_vr.ini as removed, and restoring it took them out of the game.
git -C "$T/pc1" pull -q --rebase 2>/dev/null
FULL="$T/full-src"; mkdir -p "$FULL/mods"; echo f1 > "$FULL/mod.dll"; echo loader > "$FULL/mods/loader.dll"; echo ini > "$FULL/mods/mod.ini"
pc pc1 snap proj "full set" --note "three files" --source "$FULL" >/dev/null
HALF="$T/half-src"; mkdir -p "$HALF"; echo f2 > "$HALF/mod.dll"
out=$(pc pc1 snap proj "only the dll" --note "one file given" --source "$HALF")
has "carried over from the previous build" "$out" "snap --source says it carried the missing files over"
newest=$(ls "$T/pc1/proj" | grep '^v1.0.0-b' | sort | tail -1)
[ -f "$T/pc1/proj/$newest/mods/loader.dll" ] && [ -f "$T/pc1/proj/$newest/mods/mod.ini" ] \
  && ok "the new build still holds the files the folder lacked" || fail "the new build still holds the files the folder lacked"
[ "$(cat "$T/pc1/proj/$newest/mod.dll")" = "f2" ] && ok "and the given file is the new one" || fail "and the given file is the new one"
has "**Removed:** 0" "$(cat "$T/pc1/proj/$newest/CHANGES.md")" "CHANGES.md counts nothing removed"
out=$(pc pc1 snap proj "dll alone" --note "really without them" --source "$HALF" --drop-missing)
newest=$(ls "$T/pc1/proj" | grep '^v1.0.0-b' | sort | tail -1)
[ ! -f "$T/pc1/proj/$newest/mods/loader.dll" ] && ok "--drop-missing leaves them out on purpose" || fail "--drop-missing leaves them out on purpose"
has "dropped on purpose" "$(cat "$T/pc1/proj/$newest/CHANGES.md")" "and CHANGES.md says so"
pc pc1 snap proj "full again" --note "three files" --source "$FULL" >/dev/null
newest=$(ls "$T/pc1/proj" | grep '^v1.0.0-b' | sort | tail -1)
git -C "$T/pc1" update-index --skip-worktree "proj/$newest/mods/loader.dll"   # as if only its record were on this PC
rm -f "$T/pc1/proj/$newest/mods/loader.dll"
out=$(pc pc1 snap proj "cannot carry" --note "a file not on this PC" --source "$HALF")
has "cannot be carried over" "$out" "a missing file this PC does not hold either: snap refuses and names it"
has "loader.dll" "$out" "naming the file"
git -C "$T/pc1" update-index --no-skip-worktree "proj/$newest/mods/loader.dll"; git -C "$T/pc1" checkout -q -- "proj/$newest/mods/loader.dll" 2>/dev/null

echo "another mod's files standing in our folder (F-814, 0.146.1)"
GUEST="$T/guest-src"; mkdir -p "$GUEST/mods"; echo f3 > "$GUEST/mod.dll"; echo loader > "$GUEST/mods/loader.dll"; echo ini > "$GUEST/mods/mod.ini"
echo other > "$GUEST/mods/othermod_test.dll"; echo other > "$GUEST/mods/othermod_probe.txt"
out=$(pc pc1 snap proj "with guests" --note "two guest files stand there" --source "$GUEST")
has "NEW in this build, 2 file(s): mods/othermod_probe.txt, mods/othermod_test.dll" "$out" "a file new to a build is named when it is saved"
has "--leave" "$out" "and the way to save without it is said"
out=$(pc pc1 snap proj "guests left" --note "without them" --source "$GUEST" --leave "othermod_*")
newest=$(ls "$T/pc1/proj" | grep '^v1.0.0-b' | sort | tail -1)
has "left out of this build (--leave): 2 file(s)" "$out" "--leave says what it left out"
[ ! -f "$T/pc1/proj/$newest/mods/othermod_test.dll" ] && [ -f "$T/pc1/proj/$newest/mods/loader.dll" ] \
  && ok "--leave keeps the guest files out and ours in" || fail "--leave keeps the guest files out and ours in"
echo newer > "$GUEST/mods/third_mod.bin"
out=$(pc pc1 snap proj "only listed" --note "nothing new" --source "$GUEST" --only-listed)
newest=$(ls "$T/pc1/proj" | grep '^v1.0.0-b' | sort | tail -1)
has "not in the previous build" "$out" "--only-listed says what it left out"
[ ! -f "$T/pc1/proj/$newest/mods/third_mod.bin" ] && [ ! -f "$T/pc1/proj/$newest/mods/othermod_test.dll" ] && [ -f "$T/pc1/proj/$newest/mod.dll" ] \
  && ok "--only-listed takes only what the previous build had" || fail "--only-listed takes only what the previous build had"
hasnt "NEW in this build" "$out" "and then nothing is new"

echo "leftover locks of a cut-off save are cleared (F-795, 0.145.2)"
touch -d "2 days ago" "$T/pc2/.git/AUTO_MERGE.lock" "$T/pc2/.git/packed-refs.lock"; : > "$T/pc2/.git/fresh.lock"
out=$(pc pc2 list proj; LANES_BUILDS="$T/pc2" "$PY" -c "import sys; sys.path.insert(0, sys.argv[1]); import builds; builds.pull(sys.argv[2])" "$(dirname "$TOOL")" "$T/pc2" 2>&1)
has "cleared 2 lock file(s)" "$out" "two old empty locks go, and it says so"
[ ! -f "$T/pc2/.git/AUTO_MERGE.lock" ] && [ ! -f "$T/pc2/.git/packed-refs.lock" ] && ok "they are gone" || fail "they are gone"
[ -f "$T/pc2/.git/fresh.lock" ] && ok "a lock of this moment is left alone" || fail "a lock of this moment is left alone"
rm -f "$T/pc2/.git/fresh.lock"

echo
[ "$FAILED" -eq 0 ] && echo "builds-fixture: $N checks, 0 failed" || echo "builds-fixture: FAILURES above ($N checks)"
exit "$FAILED"
