#!/usr/bin/env bash
# engine-mcp-fixture.sh - tools/engine-mcp.py (0.82.0) in a scratch folder, offline: the game-side half puts exactly
# the listed files in and takes exactly those out again, refuses a game without REFramework's C# support, and
# status reports what is there. Exit 0 = all passed.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY=""
for cand in python3 python py; do command -v "$cand" >/dev/null 2>&1 && "$cand" -c "" >/dev/null 2>&1 && { PY="$cand"; break; }; done
[ -n "$PY" ] || { echo "engine-mcp-fixture: no working Python"; exit 1; }
pass=0; fail=0
check() { if [ "$1" = "$2" ]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $3 (got $1, wanted $2)"; fi; }
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export LANES_ENGINEMCP_HOME="$T/apps" LANES_UEVR_APPDATA="$T/appdata" LANES_CLAUDE_JSON="$T/claude.json"
export LANES_STATE_DIR="$T/state" LANES_ENGINEMCP_OFFLINE=1
EM="$HERE/../engine-mcp.py"

# stand-in installs of both servers
mkdir -p "$T/apps/re-engine-mcp/reframework/plugins/source/WebAPI" "$T/apps/re-engine-mcp/mcp-server/bin/Release/net10.0"
cat > "$T/apps/re-engine-mcp/reframework/plugins/source/TestWebAPI.cs" <<'CS'
class TestWebAPI {
    static int s_port = 8899;

    static void HandleRequest(HttpListenerContext ctx) {
        if (s_cts.IsCancellationRequested) return;
        bool calledGameApi = false;
        try {
            var path = ctx.Request.Url.AbsolutePath;
            response.Headers.Add("Access-Control-Allow-Origin", "*");
            WriteJson(ctx.Response, path);
        } catch (Exception) { }
    }
}
CS
echo "<html>" > "$T/apps/re-engine-mcp/reframework/plugins/source/WebAPI/index.html"
touch "$T/apps/re-engine-mcp/mcp-server/bin/Release/net10.0/McpServer.dll"
mkdir -p "$T/apps/uevr-mcp/bin"; touch "$T/apps/uevr-mcp/bin/UevrMcpServer.exe" "$T/apps/uevr-mcp/bin/uevr_mcp.dll"
echo '{"mcpServers": {"uevr": {"command": "x"}}}' > "$T/claude.json"

# an RE Engine game: REFramework without C# support is refused
G="$T/game"; mkdir -p "$G/reframework/plugins/source"; echo "ours" > "$G/reframework/plugins/source/keep.cs"
"$PY" "$EM" game re "$G" >/dev/null; check $? 1 "a game without csharp-api is refused"
touch "$G/reframework/plugins/REFramework.NET.dll"
"$PY" "$EM" game re "$G" >/dev/null; check $? 0 "the plugin goes in"
[ -f "$G/reframework/plugins/source/WebAPI/index.html" ]; check $? 0 "the WebAPI folder is copied"
# F-645: the copy in the game refuses web pages; the maker's own file on this PC stays as it was
W="$G/reframework/plugins/source/TestWebAPI.cs"; O="$T/apps/re-engine-mcp/reframework/plugins/source/TestWebAPI.cs"
check "$(grep -c FromAnotherPage "$W")" 2 "the copy in the game looks where a request comes from"
check "$(grep -c 'Allow-Origin' "$W")" 0 "and no longer tells every page it may read the answer"
check "$(grep -A1 '        try {' "$W" | grep -c FromAnotherPage)" 1 "it looks before anything else happens"
check "$(grep -c FromAnotherPage "$O")" 0 "the maker's own file is not changed"
"$PY" "$EM" status | grep -q "still answers web pages"; check $? 1 "status has nothing to say about it"
cp "$O" "$W"; "$PY" "$EM" status | grep -q "still answers web pages"; check $? 0 "an older copy in a game is named by status"
echo "// something else" > "$O"; out=$("$PY" "$EM" game re "$G")
case "$out" in *CAREFUL*"web page"*) check 0 0 "";; *) check 1 0 "a version Lanes cannot close: the risk is said";; esac
"$PY" "$EM" game re "$G" --remove >/dev/null; check $? 0 "remove runs"
[ -e "$G/reframework/plugins/source/TestWebAPI.cs" ]; check $? 1 "the plugin file is gone"
[ -d "$G/reframework/plugins/source/WebAPI" ]; check $? 1 "the folder it made is gone"
[ -f "$G/reframework/plugins/source/keep.cs" ]; check $? 0 "a file that was not ours stays"

# an Unreal game: the plugin goes into UEVR's profile, dumper mode only on request
"$PY" "$EM" game uevr "$T/MyGame-Win64-Shipping.exe" --dumper >/dev/null; check $? 0 "uevr plugin goes in"
P="$T/appdata/UnrealVRMod/MyGame-Win64-Shipping"
[ -f "$P/plugins/uevr_mcp.dll" ] && [ -f "$P/dumper_mode" ]; check $? 0 "dll and dumper_mode are written"
out=$("$PY" "$EM" status); check $? 0 "status runs"
case "$out" in *"dumper mode ON"*) check 0 0 "";; *) check 1 0 "status names dumper mode";; esac
case "$out" in *"RE Engine MCP: installed"*"Not registered"*) check 0 0 "";; *) check 1 0 "status says re is not registered";; esac
"$PY" "$EM" game uevr "$T/MyGame-Win64-Shipping.exe" --remove >/dev/null
[ -e "$P/plugins/uevr_mcp.dll" ] || [ -e "$P/dumper_mode" ]; check $? 1 "remove takes both out"
"$PY" "$EM" game uevr "$T/bad;name.exe" >/dev/null; check $? 1 "an odd program name is refused"

# F-698: a game installed afresh lost our plugin with everything else; the list must not go on saying it is there
"$PY" "$EM" game re "$G" >/dev/null; "$PY" "$EM" game re "$G" --check | grep -q "plugin: in the game"; check $? 0 "check: in the game"
rm -rf "$G/reframework/plugins/source"; mkdir -p "$G/reframework/plugins/source"
"$PY" "$EM" game re "$G" --check | grep -q "not in the game"; check $? 0 "a wiped game folder: check says it is not in the game"
"$PY" "$EM" game uevr "$T/Other-Win64-Shipping.exe" >/dev/null; rm -rf "$T/appdata/UnrealVRMod/Other-Win64-Shipping"
"$PY" "$EM" status | grep -qi "No longer in a game: .*other-win64"; check $? 0 "status says a plugin is gone, once"
"$PY" "$EM" status | grep -qi "other-win64"; check $? 1 "... and has taken it off the list"

# "a newer one is out" only when it really is (Workshop PC 2026-11-21: v1.0.0 called newer than v1.0.0 + a commit)
nv() { "$PY" -c "import importlib.util as u,sys; s=u.spec_from_file_location('em', sys.argv[1]); m=u.module_from_spec(s); s.loader.exec_module(m); print(m.is_newer(sys.argv[2], sys.argv[3]))" "$EM" "$1" "$2"; }
check "$(nv v1.0.0 'v1.0.0 + 8cf1053 (breadcrumb throttle)')" False "the same release plus a commit is not older"
check "$(nv v1.0.0 v1.0.0)" False "the same release is not newer"
check "$(nv v1.1.0 'v1.0.0 + 8cf1053')" True "a later release is newer"
check "$(nv v0.9.0 v1.0.0)" False "an older tag upstream is not newer"
check "$(nv abc123def456 abc123def456)" False "the same commit is not newer"
check "$(nv 0123456789ab abc123def456)" True "another commit is"

echo "engine-mcp-fixture: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
