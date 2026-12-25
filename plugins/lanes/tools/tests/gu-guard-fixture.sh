#!/usr/bin/env bash
# gu-guard-fixture.sh - tools/gu_guard.py (0.83.0): updates sorted into build-critical and low risk, a baseline, an
# update that breaks a check caught by `after`, one that breaks nothing passing, and `putback` naming the old
# version. No installer is ever run (LANES_GUARD_FAKE_VERSIONS). Exit 0 = all passed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TOOL="$HERE/../gu_guard.py"
PY=""
for cand in python3 python py; do command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1 && { PY="$cand"; break; }; done
[ -n "$PY" ] || { echo "gu-guard-fixture: no working Python"; exit 1; }
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $1"; fi; }

T="$(mktemp -d)"
command -v cygpath >/dev/null 2>&1 && T="$(cygpath -m "$T")"
trap 'rm -rf "$T"' EXIT
export LANES_STATE_DIR="$T/state" LANES_CONFIG="$T/lanes.conf" LANES_GUARD_FAKE_VERSIONS="$T/versions.json"
mkdir -p "$T/proj"
printf '{"winget:MartinStorsjo.LLVM-MinGW.UCRT": "20260908", "pip:mcp": "1.29.0"}' > "$T/versions.json"
# the "build": passes while broken.txt is absent
printf '#!/bin/bash\n[ ! -f broken.txt ] && echo built || { echo "error: the compiler moved"; exit 1; }\n' > "$T/proj/build.sh"
cat > "$T/lanes.conf" <<EOF
build_check = proj | $T/proj | bash build.sh
build_check = always fails | - | bash -c "exit 3"
critical = 7zip | a test entry: named critical by hand
gu_hold = pip:pycparser>=3.12 | breaks angr 9.3.3
EOF
export LANES_CLAUDE_JSON="$T/no-claude.json"   # 0.127.0: no MCP servers to import-test in the fixture

# 0.127.0 (issue #25): held updates, and a program's major jump
out=$("$PY" "$TOOL" risk pip:pycparser:2.22:3.12 pip:pycparser:2.22:2.23 winget:OBSProject.OBSStudio:32.2.2:33.0.3 winget:Telegram.TelegramDesktop:5.9.0:6.3.1 2>&1)
check "a held update is HELD with its reason" 'echo "$out" | grep -q "^HELD	pip:pycparser:2.22:3.12	breaks angr 9.3.3"'
check "a version below the hold is offered" 'echo "$out" | grep -q "^low	pip:pycparser:2.22:2.23"'
check "a program our tools use is build-critical (OBS)" 'echo "$out" | grep -q "^BUILD-CRITICAL	winget:OBSProject.OBSStudio:32.2.2:33.0.3	OBS"'
check "0.130.0: a major jump of a program nothing of ours uses is low, with the reason" 'echo "$out" | grep -q "^low	winget:Telegram.TelegramDesktop:5.9.0:6.3.1	a major version"'

out=$("$PY" "$TOOL" risk winget:MartinStorsjo.LLVM-MinGW.UCRT winget:RARLab.WinRAR winget:7zip.7zip pip:mcp:1.29.0:2.3.0 pip:pillow:12.1:12.2 winget:Microsoft.VisualStudio.2022.BuildTools winget:Microsoft.VisualStudioCode 2>&1)
check "the compiler is build-critical" 'echo "$out" | grep -q "^BUILD-CRITICAL	winget:MartinStorsjo.LLVM-MinGW.UCRT"'
check "an archiver is low risk" 'echo "$out" | grep -q "^low	winget:RARLab.WinRAR	no known risk"'
check "lanes.conf critical = adds one" 'echo "$out" | grep -q "^BUILD-CRITICAL	winget:7zip.7zip	a test entry"'
check "a pip major jump is build-critical" 'echo "$out" | grep -q "^BUILD-CRITICAL	pip:mcp:1.29.0:2.3.0	a major version"'
check "a pip minor bump is low risk" 'echo "$out" | grep -q "^low	pip:pillow"'
check "Visual Studio build tools are build-critical" 'echo "$out" | grep -q "^BUILD-CRITICAL	winget:Microsoft.VisualStudio"'
check "VS Code (an editor) is low risk" 'echo "$out" | grep -q "^low	winget:Microsoft.VisualStudioCode	no known risk"'

out=$("$PY" "$TOOL" checks 2>&1)
check "checks lists both" 'echo "$out" | grep -q "proj: bash build.sh" && echo "$out" | grep -q "always fails"'

out=$("$PY" "$TOOL" before winget:MartinStorsjo.LLVM-MinGW.UCRT 2>&1)
check "before notes the version replaced" 'echo "$out" | grep -q "now 20260908"'
check "before: the project builds" 'echo "$out" | grep -q "proj: builds"'
check "before: an already-failing check is named" 'echo "$out" | grep -q "Already failing before any update (they cannot judge it): always fails"'

out=$("$PY" "$TOOL" after 2>&1); rc=$?
check "after with nothing broken says SAFE (exit 0)" '[ $rc -eq 0 ] && echo "$out" | grep -q "^SAFE"'
check "a check failing before AND after is not blamed on the update" '! echo "$out" | grep -q "BROKEN"'

# 0.135.2 (F-106): a check that fails once and builds on the second run is not blamed on the update
printf '#!/bin/bash\nif [ -f flaky.txt ]; then rm flaky.txt; echo "error: a one-off"; exit 1; fi\n[ ! -f broken.txt ] && echo built || { echo "error: the compiler moved"; exit 1; }\n' > "$T/proj/build.sh"
touch "$T/proj/flaky.txt"
out=$("$PY" "$TOOL" after 2>&1); rc=$?
check "a check that fails once then builds: SAFE, and said" '[ $rc -eq 0 ] && echo "$out" | grep -q "failed once, then built on a second run" && echo "$out" | grep -q "^SAFE"'
# 0.135.2 (F-105): the old version installed beside the newer one counts as put back
out=$(cd "$HERE/.." && "$PY" -c "import gu_guard as g; print(g.put_back_said('5.2.3', ['5.3.0', '5.2.3']))" 2>&1)
check "put back beside the newer one is put back, and says the newer stays" 'echo "$out" | grep -q "True" && echo "$out" | grep -q "stays installed beside it"'
out=$(cd "$HERE/.." && "$PY" -c "import gu_guard as g; print(g.put_back_said('5.2.3', ['5.3.0']))" 2>&1)
check "only the newer one listed: NOT put back" 'echo "$out" | grep -q "False" && echo "$out" | grep -q "NOT put back"'
touch "$T/proj/broken.txt"
out=$("$PY" "$TOOL" after 2>&1); rc=$?
check "after a breaking update: exit 1, names the check" '[ $rc -eq 1 ] && echo "$out" | grep -q "BROKEN BY THE UPDATE: proj"'
check "after shows what broke" 'echo "$out" | grep -q "the compiler moved"'
check "after names the version to go back to" 'echo "$out" | grep -q "winget:MartinStorsjo.LLVM-MinGW.UCRT: back to 20260908"'

out=$("$PY" "$TOOL" putback winget:MartinStorsjo.LLVM-MinGW.UCRT 2>&1)
check "putback installs the exact old version" 'echo "$out" | grep -q "would run: winget install --id MartinStorsjo.LLVM-MinGW.UCRT --exact --version 20260908 --force"'
out=$("$PY" "$TOOL" putback pip:never-noted 2>&1); rc=$?
check "putback of something not noted refuses" '[ $rc -eq 2 ] && echo "$out" | grep -q "cannot be put back"'

# 0.126.0 (issue #1): several updates kept one after another; the one that breaks is the only one named
rm -f "$T/proj/broken.txt"
printf '{"winget:MartinStorsjo.LLVM-MinGW.UCRT": "20260908", "pip:psutil": "6.1.0"}' > "$T/versions.json"
"$PY" "$TOOL" before winget:MartinStorsjo.LLVM-MinGW.UCRT pip:psutil >/dev/null 2>&1
printf '{"winget:MartinStorsjo.LLVM-MinGW.UCRT": "20261101", "pip:psutil": "6.1.0"}' > "$T/versions.json"
out=$("$PY" "$TOOL" after 2>&1); rc=$?
check "the first update kept: SAFE" '[ $rc -eq 0 ]'
printf '{"winget:MartinStorsjo.LLVM-MinGW.UCRT": "20261101", "pip:psutil": "7.0.0"}' > "$T/versions.json"
touch "$T/proj/broken.txt"
out=$("$PY" "$TOOL" after 2>&1); rc=$?
check "the second update breaks it: only psutil is to go back" 'echo "$out" | grep -q "pip:psutil: back to 6.1.0" && ! echo "$out" | grep -q "LLVM-MinGW.UCRT: back to"'
check "the update proved safe earlier is named as not suspected" 'echo "$out" | grep -q "not suspected: winget:MartinStorsjo.LLVM-MinGW.UCRT"'

# 0.135.1 (F-050): a PC with no build checks: "after" says nothing was compared, never "run before first"
printf 'gu_ask = yes\n' > "$T/nochecks.conf"
out=$(LANES_CONFIG="$T/nochecks.conf" LANES_STATE_DIR="$T/state-nc" "$PY" "$TOOL" before winget:7zip.7zip 2>&1; LANES_CONFIG="$T/nochecks.conf" LANES_STATE_DIR="$T/state-nc" "$PY" "$TOOL" after 2>&1)
check "no build checks: after says nothing was compared and keeps the update" 'echo "$out" | grep -q "nothing to compare before and after" && ! echo "$out" | grep -q "No baseline"'

# F-653: a helper behind a stand-in is looked through: the real one is started and asked for its tools
cat > "$T/helper.py" <<'PYEOF'
import json, os, sys
import colorsys   # stands for the package an update takes away
n = int(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "count.txt")).read())
for line in sys.stdin:
    m = json.loads(line)
    if m.get("id"):
        r = {"tools": [{"name": "t%d" % i} for i in range(n)]} if m["method"] == "tools/list" else {"serverInfo": {}}
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
PYEOF
printf 'import json, sys\n' > "$T/standin.py"
printf '3' > "$T/count.txt"
REAL="$("$PY" -c 'import sys; print(sys.executable.replace(chr(92), "/"))')"
cat > "$T/claude.json" <<EOF
{"mcpServers": {"helper": {"command": "$REAL", "args": ["$T/standin.py", "run", "helper", "--idle", "0", "--", "$REAL", "$T/helper.py"]},
                "fetched": {"command": "uvx", "args": ["something@1"]}, "online": {"type": "http", "url": "https://example.invalid"}}}
EOF
printf 'gu_ask = yes\n' > "$T/mcp.conf"
mcp() { LANES_CLAUDE_JSON="$T/claude.json" LANES_CONFIG="$T/mcp.conf" LANES_STATE_DIR="$T/state-mcp" "$PY" "$TOOL" "$@" 2>&1; }
out=$(mcp checks)
check "the real helper is looked at, not its stand-in" 'echo "$out" | grep -q "answers: helper" && echo "$out" | grep -q "imports: helper"'
check "a helper that fetches itself is not started" '! echo "$out" | grep -q "fetched"'
out=$(mcp before pip:mcp)
check "it is really started and names its tools" 'echo "$out" | grep -q "answers: helper: builds"'
out=$(mcp after)
check "nothing changed: safe" 'echo "$out" | grep -q "^SAFE"'
sed -i 's/^import colorsys/import a_part_that_went_away/' "$T/helper.py"
out=$(mcp after)
check "an update that takes its part away is caught, by the import and by the start" 'echo "$out" | grep -q "BROKEN BY THE UPDATE: imports: helper, answers: helper" && echo "$out" | grep -q "a_part_that_went_away"'
sed -i 's/^import a_part_that_went_away/import colorsys/' "$T/helper.py"; printf '1' > "$T/count.txt"
out=$(mcp after)
check "a helper that starts but names fewer tools is caught too" 'echo "$out" | grep -q "BROKEN BY THE UPDATE: answers: helper"'

echo "gu-guard-fixture: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
