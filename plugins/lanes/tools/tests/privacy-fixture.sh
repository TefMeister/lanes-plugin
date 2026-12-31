#!/usr/bin/env bash
# privacy-fixture.sh - tools/privacy-guard.py (0.95.0) against every gap the 2026-10-28 test day found: home paths in
# lower case, under WSL's /mnt and under Documents and Settings; the person's real e-mail when git's own is the noreply
# address (the private list); a word inside a longer word; a line added by a commit the pre-commit check never saw,
# refused at push; and the audit naming a personal e-mail in what a remote already holds. All names are made up.
# Exit 0 = all passed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PG="$HERE/../privacy-guard.py"
PY=""
for cand in python3 python py; do command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1 && { PY="$cand"; break; }; done
[ -n "$PY" ] || { echo "privacy-fixture: no working Python"; exit 1; }
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $1"; fi; }

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
T="$(cygpath -m "$T" 2>/dev/null || printf '%s' "$T")"
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1     # never this PC's real git settings
git config --global user.email "1+someone@users.noreply.github.com"; git config --global user.name someone
git config --global init.defaultBranch main
printf 'display_name = Someone\nroot = %s/root\n' "$T" > "$T/lanes.conf"
env_run() { USERNAME=someone LANES_CONFIG="$T/lanes.conf" LANES_STATE_DIR="$T/state" "$PY" "$PG" "$@"; }
refused() { printf '%s\n' "$1" | env_run text ${2:-} >/dev/null 2>&1; [ $? -eq 1 ]; }

check "a lower-case home path is refused" 'refused "c:\\users\\GEORGEX\\notes"'   # privacy-guard:allow scrub-scan:allow (made-up names)
check "a WSL home path is refused" 'refused "/mnt/c/Users/hankx/notes"'            # privacy-guard:allow scrub-scan:allow (made-up names)
check "a Documents and Settings path is refused" 'refused "C:\\Documents and Settings\\erinx\\x"'   # privacy-guard:allow scrub-scan:allow (made-up names)
check "the display name, ~ and placeholders still pass" '! refused "C:\\Users\\Someone\\x ~/y C:/Users/Public/z %USERPROFILE%"'   # scrub-scan:allow (placeholders)

check "a real e-mail passes while nothing knows it" '! refused "write to fake.person@example.org"'
mkdir -p "$T/state"
printf 'fake.person@example.org' | env_run private-words add >/dev/null
check "the private list refuses it everywhere, private repos too" 'refused "write to fake.person@example.org"'
check "private-words never prints the word itself" '! env_run private-words | grep -q fake.person'
printf 'BOXNAME\n' > "$T/state/never-publish.txt"
check "a never-publish word is refused in public text" 'refused "built on BOXNAME today" --public'
check "but not inside a longer word" '! refused "the D3D9DrvBOXNAME renderer" --public'
printf '!boxname[ -]?\\d\n' >> "$T/state/never-publish.txt"
check "a ! pattern lets a product name through (a card called BOXNAME 5080)" '! refused "the BOXNAME 5080 card" --public'
check "while the bare word is still refused beside it" 'refused "BOXNAME 5080 inside BOXNAME" --public'

# push: a line that never passed the commit check (a commit made with --no-verify) is refused at push
git init -q --bare "$T/remote.git"
git clone -q "$T/remote.git" "$T/root/r" 2>/dev/null
cd "$T/root/r" || exit 2
git config lanes.visibility private
git config core.hooksPath "$T/nohooks"
echo ok > a.txt; git add a.txt; git commit -q -m one; git push -q origin HEAD:main 2>/dev/null
echo "see C:/Users/hiddenx/secret" > b.txt; git add b.txt; git commit -q -m two   # privacy-guard:allow scrub-scan:allow (made-up name)
L="$(git rev-parse HEAD)"; R="$(git rev-parse origin/main)"
out="$(printf 'refs/heads/main %s refs/heads/main %s\n' "$L" "$R" | env_run push origin https://github.com/x/y.git 2>&1)"
check "a home path in a pushed commit is refused at push" 'printf "%s" "$out" | grep -q "b.txt:1"'
echo "fine now" > b.txt; git commit -q -am three
L="$(git rev-parse HEAD)"
out="$(printf 'refs/heads/main %s refs/heads/main %s\n' "$L" "$R" | env_run push origin https://github.com/x/y.git 2>&1)"
check "and still refused when a later commit takes it out (history keeps it)" 'printf "%s" "$out" | grep -q "b.txt:1"'

# audit: a commit the remote holds with the person's own e-mail as author is named, masked
git reset -q --hard "$R"
echo mail > c.txt; git add c.txt; git -c user.email=fake.person@example.org commit -q -m four
git push -q origin HEAD:main 2>/dev/null; git fetch -q
out="$(env_run audit 2>&1)"
check "the audit names a pushed commit carrying the person's e-mail" 'printf "%s" "$out" | grep -q "r (private): 1 older commit"'
check "and never prints the address" '! printf "%s" "$out" | grep -q "fake.person@"'
cd "$HERE"

# gh hook (0.99.0): a body kept in a FILE is read too (until then --body-file, -F, a gist file or a release zip went up unread).
# Relative names only: the temp folder itself sits under the real home folder, which the made-up display name does not own.
printf 'privacy_guard = on\n' >> "$T/lanes.conf"
HOOK="$HERE/../../hooks/privacy-hook.py"
printf 'notes\nsee C:/Users/hiddenx/secret\n' > "$T/leak.md"   # privacy-guard:allow scrub-scan:allow (made-up name)
printf 'nothing personal here\n' > "$T/clean.md"
"$PY" -c "import zipfile,sys;z=zipfile.ZipFile(sys.argv[1],'w');z.write(sys.argv[2],'docs/readme.txt');z.close()" "$T/leak.zip" "$T/leak.md"
gh_refused() { "$PY" -c "import json,sys;print(json.dumps({'tool_name':'Bash','cwd':sys.argv[2],'tool_input':{'command':sys.argv[1]}}))" "$1" "$T" \
  | USERNAME=someone LANES_CONFIG="$T/lanes.conf" LANES_STATE_DIR="$T/state" "$PY" "$HOOK" >/dev/null 2>&1; [ $? -eq 2 ]; }
check "gh: --body-file with a home path is refused" 'gh_refused "gh issue create -t x --body-file leak.md"'
check "gh: -F file is refused" 'gh_refused "gh pr create -t x -F leak.md"'
check "gh: release notes from a file are refused" 'gh_refused "gh release create v1 --notes-file leak.md"'
check "gh: a gist file is refused" 'gh_refused "gh gist create leak.md"'
check "gh: api @file is refused" 'gh_refused "gh api repos/a/b/issues -F body=@leak.md"'
check "gh: a release zip holding a home path is refused" 'gh_refused "gh release upload v1 leak.zip"'
check "gh: cat file | gh is refused" 'gh_refused "cat leak.md | gh issue create -t x -F -"'
check "gh: a clean file passes" '! gh_refused "gh issue create -t x --body-file clean.md"'
# 0.135.2 (F-134): a clean file named by its full path in the home folder passes: only its text goes up
check "gh: a clean file named by a home-folder path passes" '! gh_refused "gh issue create -t x --body-file $T/clean.md"'
check "gh: ... and a leaking one named that way is still refused" 'gh_refused "gh issue create -t x --body-file $T/leak.md"'
check "gh: a label is checked too" 'gh_refused "gh label create C:/Users/hiddenx/x"'   # privacy-guard:allow scrub-scan:allow (made-up name)

# 0.141.1: a text typed into the command itself (a heredoc) goes up as well, and was not read until then
HD_LEAK="$(printf 'gh issue create -t x -F - <<EOF\nsee C:/Users/hiddenx/secret\nEOF')"   # privacy-guard:allow scrub-scan:allow (made-up name)
HD_CAT="$(printf 'cat <<EOF | gh issue create -t x -F -\nsee C:/Users/hiddenx/secret\nEOF')"   # privacy-guard:allow scrub-scan:allow (made-up name)
HD_FINE="$(printf 'gh issue create -t x -F - <<EOF\nnothing personal here\nEOF')"
check "gh: a body typed as a heredoc is read" 'gh_refused "$HD_LEAK" && gh_refused "$HD_CAT"'
check "gh: ... and a clean one passes" '! gh_refused "$HD_FINE"'

# F-610 (0.141.1): an example of skipping the checks (in a file being written, a search, a message) is not the thing itself
EX_FILE="$(printf 'cat > n.md <<EOF\ngit commit --no-verify -m x\nEOF')"
EX_PY="$(printf 'python - <<EOF\nimport os\nos.system("git commit --no-verify -m x")\nEOF')"
EX_SAY="$(printf 'python - <<EOF\nrow = "never use git commit --no-verify here"\nEOF')"
check "git: an example written to a file passes" '! gh_refused "$EX_FILE"'
check "git: a sentence about it in Python passes" '! gh_refused "$EX_SAY"'
check "git: a search and a message about it pass" "! gh_refused \"grep -rn 'git commit --no-verify' .\" && ! gh_refused \"git commit -m 'never git push --no-verify'\""
check "git: the real thing beside such an example is refused" "gh_refused \"grep -rn 'git commit --no-verify' .; git push --no-verify\""
check "git: the real thing from Python is refused" 'gh_refused "$EX_PY"'
check "git: the real thing inside bash -c is refused" "gh_refused \"bash -c 'git push --no-verify'\""

check "git: push --no-verify is refused" 'gh_refused "git push --no-verify"'
check "git: commit -nm is refused" 'gh_refused "git commit -nm x"'
check "git: a one-off core.hooksPath is refused" 'gh_refused "git -c core.hooksPath=nowhere push"'
check "git: a plain push and push -n (dry run) pass" '! gh_refused "git push -u origin main" && ! gh_refused "git push -n"'

# binary files (0.99.1): a picture's hidden text and a binary's paths are checked; chance words in compressed bytes are not
mkdir -p "$T/root/bin"; cd "$T/root/bin" || exit 2; git init -q; git config lanes.visibility public; git config core.hooksPath "$T/nohooks"
"$PY" - <<'PYEOF'
import struct, zlib
def chunk(k, b): return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xffffffff)
def png(text):
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    body = chunk(b"IHDR", ihdr) + (chunk(b"tEXt", text) if text else b"") + chunk(b"IDAT", zlib.compress(b"\0\0")) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body
open("render.png", "wb").write(png(b"File\0C:\\Users\\hiddenx\\guns\\gun.blend"))   # privacy-guard:allow scrub-scan:allow (made-up name)
open("clean.png", "wb").write(png(b"Software\0Blender"))
open("tool.dll", "wb").write(b"MZ\0\0" + b"\0" * 64 + b"C:\\Users\\hiddenx\\src\\tool.pdb\0" + b"\0" * 16)   # privacy-guard:allow scrub-scan:allow (made-up name)
open("noise.bin", "wb").write(b"\0\x01\x02 BOXNAME q\x01\0" * 4)
open("vendor.dll", "wb").write(b"MZ\0\0" + b"\0" * 64 + b"/home/buildbot-x/out/dlss/model.cpp\0" + b"\0" * 16)   # privacy-guard:allow scrub-scan:allow (made-up name)
open("ours.dll", "wb").write(b"MZ\0\0" + b"\0" * 64 + b"/home/loginx/src/tool.cpp\0" + b"\0" * 16)   # privacy-guard:allow scrub-scan:allow (made-up login)
open("ourwin.dll", "wb").write(b"MZ\0\0" + b"\0" * 64 + b"C:\\Users\\loginx\\src\\tool.pdb\0" + b"\0" * 16)   # privacy-guard:allow scrub-scan:allow (made-up login)
open("otherpc.dll", "wb").write(b"MZ\0\0" + b"\0" * 64 + b"C:\\Users\\homepcx\\src\\tool.pdb\0" + b"\0" * 16)   # privacy-guard:allow scrub-scan:allow (made-up login)
PYEOF
mkdir -p "$T/state"; printf 'homepcx\n' > "$T/state/private-words.txt"   # the other PC's login, as private words hold it
staged_refused() { git add -A >/dev/null 2>&1; env_run staged >/dev/null 2>&1; r=$?; git reset -q; [ $r -eq 1 ]; }
only() { for f in render.png clean.png tool.dll noise.bin vendor.dll ours.dll ourwin.dll otherpc.dll; do [ "$f" = "$1" ] || mv "$f" "../$f.away" 2>/dev/null; done; }
back() { for f in render.png clean.png tool.dll noise.bin vendor.dll ours.dll ourwin.dll otherpc.dll; do [ -f "../$f.away" ] && mv "../$f.away" "$f"; done; }
only render.png; check "binary: a PNG whose hidden text names a home folder is refused" 'staged_refused'; back
only clean.png;  check "binary: a PNG with harmless hidden text passes" '! staged_refused'; back
only tool.dll;   check "binary: another maker's Windows build path (.pdb) inside a dll passes (REFramework, 2026-11-05)" '! staged_refused'; back
only otherpc.dll; check "binary: a dll built in the OTHER PC's home folder (a private word) is still refused" 'staged_refused'; back
only noise.bin;  check "binary: a never-publish word by chance in other bytes passes" '! staged_refused'; back
only vendor.dll; check "binary: another maker's Linux build path inside a dll passes (NVIDIA DLSS, 2026-11-05)" '! staged_refused'; back
staged_refused_as() { git add -A >/dev/null 2>&1; USERNAME="$1" LANES_CONFIG="$T/lanes.conf" LANES_STATE_DIR="$T/state" "$PY" "$PG" staged >/dev/null 2>&1; r=$?; git reset -q; [ $r -eq 1 ]; }
only ours.dll;   check "binary: a Linux path holding this PC's login is still refused" 'staged_refused_as loginx'; back
only ourwin.dll; check "binary: a dll built in this PC's own home folder is still refused" 'staged_refused_as loginx'; back
only render.png; git add -A; git commit -q -m pic; L="$(git rev-parse HEAD)"
out="$(printf 'refs/heads/main %s refs/heads/main %s\n' "$L" "0000000000000000000000000000000000000000" | env_run push origin https://github.com/x/y.git 2>&1)"
check "binary: the push check finds the picture's hidden text too" 'printf "%s" "$out" | grep -q "render.png (hidden text"'
back
# a release zip holding a pk3 (itself a zip) whose model file names a home folder: found inside both layers
"$PY" - "$T" <<'PYEOF'
import io, sys, zipfile
def z(members):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as f:
        for n, d in members: f.writestr(n, d)
    return b.getvalue()
pk3 = z([("modeldef.gun", "Path C:/Users/hiddenx/guns/models\nFrameIndex GUN A 0 0\n")])   # privacy-guard:allow scrub-scan:allow (made-up name)
open(sys.argv[1] + "/rel.zip", "wb").write(z([("mod/gun.pk3", pk3), ("README.txt", "install it")]))
open(sys.argv[1] + "/relclean.zip", "wb").write(z([("mod/gun.pk3", z([("modeldef.gun", "Path models\n")])), ("README.txt", "ok")]))
PYEOF
mkdir -p "$T/root/zips"; cd "$T/root/zips" || exit 2; git init -q; git config lanes.visibility public; cp "$T/rel.zip" .
check "zip: a pk3 inside a zip naming a home folder is refused at commit" 'staged_refused'
cd "$HERE"
check "zip: gh release upload of that zip is refused" 'gh_refused "gh release upload v1 rel.zip"'
check "zip: a clean release zip passes" '! gh_refused "gh release upload v1 relclean.zip"'
# 0.126.0 (issue #8): a display name holding the login as one of its words
D2="$T/lanes-dn.conf"; printf 'display_name = bobx Workshop\n' > "$D2"
dn_refused() { printf '%s\n' "$1" | USERNAME=bobx LANES_CONFIG="$D2" LANES_STATE_DIR="$T/state" "$PY" "$PG" text >/dev/null 2>&1; [ $? -eq 1 ]; }
check "a display name holding the login: the login as a word passes" '! dn_refused "Notes by bobx Workshop."'   # privacy-guard:allow scrub-scan:allow (made-up name)
check "a display name holding the login: a home path naming it is still refused" 'dn_refused "C:\\Users\\bobx\\notes"'   # privacy-guard:allow scrub-scan:allow (made-up name)
printf 'display_name = Workshop\n' > "$D2"
check "the login alone is still refused when the display name does not hold it" 'dn_refused "notes by bobx"'   # privacy-guard:allow scrub-scan:allow (made-up name)

echo "privacy-fixture: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
