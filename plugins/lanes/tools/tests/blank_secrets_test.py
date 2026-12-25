"""blank_secrets_test.py - passwords and keys are taken out before a copy is kept (F-625). Exit 0 = pass.
Every "key" here is made up and put together from pieces, so that no whole one stands in the repo."""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
T = tempfile.mkdtemp(prefix="lanes-blank-")
os.environ.update(LANES_CONFIG=os.path.join(T, "lanes.conf"), LANES_STATE_DIR=os.path.join(T, "state"),
                  LANES_CLAUDE_JSON=os.path.join(T, "claude.json"), LANES_MACHINE="TESTPC")
os.environ.pop("LANES_GD_DIR", None)
sys.path.insert(0, TOOLS)
import blank_secrets as B  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what)


R = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"
# (the text, the secret in it)
OUT = [
    ("token gh" + "p_" + R, "gh" + "p_" + R), ("use sk-" + R + " here", "sk-" + R),
    ("Authorization: Bear" + "er " + R, R), ("https://me:hunter2@example.org/x", "hunter2"),
    ('"password": "two words here"', "two words here"), ("password=hunter2", "hunter2"), ("Passwd : hunter2", "hunter2"),
    ('{\\"api_key\\": \\"' + R + '\\"}', R), ("MESHY_API_KEY=" + R, R), ("game.exe -AUTH_PASSWORD=" + R + " -x", R),
    ("tool --password hunter2 --fast", "hunter2"), ("tool --token " + R + " run", R), ("the password is `hunter`.", "hunter"),
    ("my password was hunter2.", "hunter2"), ("access_token: ab12cd34", "ab12cd34"),
    ("-----BEGIN OPENSSH PRIVATE " + "KEY-----\nAAAA\nBBBB\n-----END OPENSSH PRIVATE " + "KEY-----", "BBBB"),
]
for text, secret in OUT:
    new = B.blank("before\n" + text + "\nafter\n")
    check(secret not in new and B.GONE in new and new.startswith("before\n") and new.endswith("\nafter\n"),
          "blanked: %s" % new.split("\n")[1][:70])
# what a game's log, a script or a sentence says that is no secret at all
STAY = ["pass = 3", "pass: shadow map 12", "password: none", "PWD=/c/games/x", "metadata token=0x06001234", "Token: 100663300",
        "tokenizer = sentencepiece-model-large-v2", "key=F5", "AccessKey: Numpad5", "keyboard layout: qwerty-1234567", "secrets found: 3",
        "the password is typed at each release", "a password on the signing key, typed at each release", "ticket: 12",
        "monkey=banana12345", "https://github.com/me/repo", "password = $SECRET", "bypass=enabled1234", "[blanked]",
        "render pass: opaque_geometry_pass_01"]
for text in STAY:
    check(B.blank(text) == text, "left alone: %s" % text)

big = ("[12:00:01] render pass 7 done in 3.2 ms, key frame 12, object 0x1234abcd\n" * 140000)
t = time.time()
new = B.blank(big + "password=hunter2\n")
took = time.time() - t
check(new == big + "password=" + B.GONE + "\n" and took < 15, "a 10 MB log, a word on every line: %.1f s" % took)
t = time.time()
B.blank("password" * 200000 + "\n" + "token_" * 200000 + "\n" + "a" * 2000000 + " key")
check(time.time() - t < 20, "no trick line makes it hang: %.1f s" % (time.time() - t))

# a file: in place, its date and its other bytes kept
p = os.path.join(T, "game.ini")
raw = "[net]\r\nname=J\u00f6rg\r\npassword=hunter2\r\nvolume=0.5\r\n"
with open(p, "wb") as f:
    f.write(raw.encode("latin-1"))
os.utime(p, (1e9, 1e9))
check(B.blank_file(p) == 1, "a settings file: one place")
with open(p, "rb") as f:
    check(f.read() == raw.replace("hunter2", B.GONE).encode("latin-1") and os.path.getmtime(p) == 1e9, "all its other bytes and its date kept")
check(B.blank_file(p) == 0, "a second time: nothing left to do")
with open(p, "wb") as f:
    f.write(b"\0\1\2password=hunter2")
check(B.blank_file(p) is None, "a program's own data file is not touched")
with open(p, "wb") as f:
    f.write("password=hunter2\n".encode("utf-16"))
check(B.blank_file(p) == 1 and open(p, encoding="utf-16").read() == "password=" + B.GONE + "\n", "a two-byte text too")

# the shelves (gd.py): a copy on the shelf is blanked, the game's own file is not
import gd  # noqa: E402
shared = os.path.join(T, "transfer")
os.makedirs(shared)
with open(os.environ["LANES_CONFIG"], "w") as f:
    f.write("transfer = %s\nmachine_name = TESTPC\n" % shared.replace("\\", "/"))
own = os.path.join(T, "settings.ini")
with open(own, "w") as f:
    f.write("password=hunter2\nfov=90\n")
row = gd.shelve_one("a-game", own, "logs", set(), "TESTPC", "test")
text = open(os.path.join(gd.game_dir("a-game"), row["item"])).read()
check("hunter2" not in text and "fov=90" in text and "hunter2" in open(own).read(), "the shelf's copy is blanked, the game's own file is not")
dump = os.path.join(T, "game.exe.1.dmp")
with open(dump, "wb") as f:
    f.write(b"MDMP" + b"the game's memory: hunter2" * 50)
row = gd.shelve_one("a-game", dump, "crashes", set(), "TESTPC", "test")
kept = os.path.join(gd.game_dir("a-game"), row["item"])
text = open(kept, encoding="utf-8").read()
check(kept.endswith(".dmp.txt") and "hunter2" not in text and "stays on this PC" in text, "a crash dump: the shared shelf gets its record, not the memory")
here = gd.dumps_dir("a-game")
check(len(os.listdir(here)) == 1 and not here.startswith(shared) and os.path.getsize(os.path.join(here, os.listdir(here)[0])) == os.path.getsize(dump),
      "and the whole dump is kept on this PC")
for i in range(gd.DUMPS_KEPT + 3):
    with open(dump, "wb") as f:
        f.write(b"MDMP" + bytes(str(i), "ascii") * 50)
    gd.shelve_one("a-game", dump, "crashes", set(), "TESTPC", "test")
check(len(os.listdir(here)) == gd.DUMPS_KEPT, "at most %d of them a game" % gd.DUMPS_KEPT)
os.environ["LANES_GD_DIR"] = os.path.join(T, "shelves-here")
row = gd.shelve_one("a-game", dump, "crashes", set(), "TESTPC", "test")
check(row["item"].endswith(".dmp"), "shelves that are not in the shared folder keep the dump itself, as before")

# a session's summary
logs = os.path.join(T, "logs")
os.makedirs(logs)
with open(os.environ["LANES_CONFIG"], "a") as f:
    f.write("session_logs = %s\n" % logs.replace("\\", "/"))
r = subprocess.run([sys.executable, os.path.join(TOOLS, "session-log.py"), "write", "a-game", "x"], capture_output=True, text=True,
                   input="We set MESHY_API_KEY=" + R + " and the gun works.\n")
name = os.listdir(os.path.join(logs, "a-game"))[0]
text = open(os.path.join(logs, "a-game", name), encoding="utf-8").read()
check(R not in text and "the gun works" in text, "a session's summary is blanked before it is saved")

# the connectors' own file: gone again once the window has read it
import connectors as C  # noqa: E402
with open(os.environ["LANES_CLAUDE_JSON"], "w") as f:
    json.dump({"mcpServers": {"meshy": {"command": "a", "env": {"MESHY_API_KEY": R}}}}, f)
with open(os.environ["LANES_CONFIG"], "a") as f:
    f.write("connectors_a-game = meshy\n")
path = C.window_args("a-game").split('"')[1]
check(R in open(path, encoding="utf-8").read(), "a window's list holds what the helper needs")
C.forget()
check(os.path.exists(path), "a list written a moment ago stays: its window may still be starting")
os.utime(path, (time.time() - C.READ_BY_S - 5,) * 2)
C.brief()
check(not os.path.exists(path), "the next look takes it away")
path = C.window_args("a-game").split('"')[1]
C.forget(path)
check(not os.path.exists(path), "and the window that was opened takes its own away at once")
with open(os.path.join(TOOLS, "doorman.py"), encoding="utf-8") as f:
    check("connectors.forget_later(loads)" in f.read(), "doorman asks for that")
path = C.window_args("a-game").split('"')[1]
said = subprocess.run([sys.executable, os.path.join(TOOLS, "connectors.py"), "forget", path, "0"]).returncode
other = subprocess.run([sys.executable, os.path.join(TOOLS, "connectors.py"), "forget", os.environ["LANES_CONFIG"], "0"]).returncode
check(said == 0 and not os.path.exists(path) and other == 2 and os.path.exists(os.environ["LANES_CONFIG"]),
      "a program of its own does it, and takes away nothing but such a list")

print("blank_secrets_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
