"""setup_scan_test.py - pieces of tools/setup-scan.py that need no real PC state (0.135.10). Exit 0 = pass."""
import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("setup_scan", os.path.join(HERE, "..", "setup-scan.py"))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


# F-022 (Workshop 2026-11-24): the game-bridge connector pointed at a file in an old clone root, so it failed at every
# start and nothing said so. The scan names every connector whose program or script is gone.
d = tempfile.mkdtemp()
real = os.path.join(d, "server.py")
open(real, "w").close()
servers = {
    "alive": {"command": "python", "args": [real]},
    "gone": {"command": "python", "args": ["D:/claude video game stuff/github-backups/bridge/server/bridge_mcp.py"]},
    "gone-exe": {"command": os.path.join(d, "nothere", "server.exe"), "args": []},
    "by-name": {"command": "uvx", "args": ["mcp-for-blender"]},
    "remote": {"type": "http", "url": "https://example.invalid/mcp"},
    "flag": {"command": "node", "args": ["--port", "8080"]},
}
broken = dict(S.broken_connectors(servers))
check(set(broken) == {"gone", "gone-exe"}, "the two connectors whose file is gone are named, nothing else: %s" % sorted(broken))
check(broken.get("gone", "").endswith("bridge_mcp.py"), "and the missing file is named")
print("setup_scan_test.py: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
