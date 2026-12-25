"""safe_model_test.py - model files with something hidden in them are caught, plain ones pass (0.141.0, 2026-12-25).

Every trap made here would only write a file into this test's own folder; the last check is that none of them ever did.
Nothing is loaded for real, and PyTorch is not needed. Exit 0 = pass."""
import io
import os
import pickle
import shutil
import struct
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, TOOLS)
import known_good_stand_in as K  # noqa: E402
import safe_model as M  # noqa: E402

W = tempfile.mkdtemp(prefix="model-")
SPRUNG = os.path.join(W, "sprung.txt")
CMD = "echo sprung> \"%s\"" % SPRUNG
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += not ok


def put(name, data):
    p = os.path.join(W, "files", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def zipped(name, entries, twice=False):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in entries:
            z.writestr(n, d)
    return put(name, b.getvalue())


def text(s):
    return b"X" + struct.pack("<I", len(s)) + s.encode()


def short(s):
    return b"\x8c" + bytes([len(s)]) + s.encode()


# orders written by hand, so every way of naming a function is in here
OLD = b"cos\nsystem\n(S'" + CMD.replace("\\", "\\\\").encode() + b"'\ntR."
NEW = b"\x80\x04" + short("os") + short("system") + b"\x93" + text(CMD) + b"\x85R."
MEMO = (b"\x80\x04" + short("system") + b"q\x070" + short("os") + b"q\x090" + b"h\x09h\x07\x93" + text(CMD) + b"\x85R.")
INST = b"(S'" + CMD.replace("\\", "\\\\").encode() + b"'\nios\nsystem\n."
PY2 = b"c__builtin__\neval\n(S'1'\ntR."
DOTTED = b"\x80\x04" + short("torch") + short("serialization.os.system") + b"\x93" + text(CMD) + b"\x85R."
GETATTR = b"\x80\x04" + short("builtins") + short("getattr") + b"\x93."
NESTED = b"\x80\x02ctorch.storage\n_load_from_bytes\nU\x01x\x85R."
TENSOR = (b"\x80\x02}q\x00" + text("weight") + b"ctorch._utils\n_rebuild_tensor_v2\n((" + text("storage")
          + b"ctorch\nFloatStorage\n" + text("0") + text("cpu") + b"K\x04tQK\x00K\x04\x85K\x01\x85\x89ccollections\nOrderedDict\n)RtRs.")
OTHER = b"\x80\x02cmylib.model\nThing\n)R."
BOMB = b"\x80\x02K\x01r\xff\xff\xff\x7f."
PLAIN = pickle.dumps({"a": [1, 2.5, "x"], "b": (None, True)}, 2)


def state(p, listed=()):
    r = M.look(p, listed)
    return (r[0] if r else None), (r[1] if r else "")


for what, name, data in (
        ("the old way of writing it", "old.ckpt", OLD), ("the new way", "new.pt", NEW),
        ("the name put together out of two memory slots", "memo.pth", MEMO), ("the oldest opcode", "inst.bin", INST),
        ("Python 2's names", "py2.pkl", PY2), ("behind the name of a harmless module", "dotted.pt", DOTTED),
        ("getattr, the key to everything", "getattr.pkl", GETATTR), ("a model inside the model", "nested.pt", NESTED),
        ("a harmless start, the trap behind it", "second.pkl", PLAIN + NEW),
        ("under a name nobody expects", "weights.dat", NEW)):
    s, words = state(put(name, data))
    check(s == M.BAD and "would call" in words, "a trap is caught: %s (%s)" % (what, words[:70]))
s, words = state(zipped("evil.ckpt", [("m/data.pkl", NEW), ("m/data/0", b"\0" * 16)]))
check(s == M.BAD and "os.system" in words, "a trap in a real PyTorch file is caught, and named")
s, _ = state(zipped("extra.pt", [("m/data.pkl", TENSOR), ("m/more.pkl", OLD)]))
check(s == M.BAD, "a trap in a second part of the file is caught")
s, _ = state(zipped("odd-name.model", [("m/data.pkl", NEW)]))
check(s == M.BAD, "a PyTorch file under another name is still looked into")
magic = pickle.dumps(M.TORCH_MAGIC, 2) + pickle.dumps(1001, 2) + pickle.dumps({"little_endian": True}, 2)
s, _ = state(put("legacy-evil.pth", magic + TENSOR + NEW + b"\0" * 64))
check(s == M.BAD, "the old PyTorch format: a trap in its last part is caught")


def npy(body, descr):
    head = ("{'descr': '%s', 'fortran_order': False, 'shape': (1,), }" % descr).encode()
    head += b" " * (63 - (10 + len(head)) % 64) + b"\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(head)) + head + body


check(state(put("evil.npy", npy(NEW, "|O")))[0] == M.BAD, "a trap in a NumPy file is caught")
check(state(zipped("evil.npz", [("arr_0.npy", npy(OLD, "|O"))]))[0] == M.BAD, "and in a bundle of them")

s, words = state(zipped("good.ckpt", [("m/data.pkl", TENSOR), ("m/data/0", NEW), ("m/version", b"3")]))
check(s == M.CLEAN and "only numbers" in words, "a plain model passes (what lies in its number part is never run)")
check(state(put("legacy.pth", magic + TENSOR + pickle.dumps(["0"], 2) + b"\x05\0\0\0" * 9))[0] == M.CLEAN, "so does an old one")
check(state(put("plain.npy", npy(b"\0" * 8, "<f8")))[0] == M.CLEAN and state(put("plain.pkl", PLAIN))[0] == M.CLEAN,
      "so do plain numbers and lists")
check(state(put("firmware.bin", bytes(range(256)) * 9)) == (None, "") and state(put("words.bin", b"hello there")) == (None, ""),
      "a .bin that is something else altogether is left alone")
s, words = state(put("other.pt", OTHER))
check(s == M.UNKNOWN and "mylib.model.Thing" in words, "a part we do not know: the person decides, and it is named")
check(state(put("other.pt", OTHER), ["mylib.model.Thing"])[0] == M.CLEAN, "unless our list names it for this download")
check(state(put("evil.pt", NEW), ["os.system"])[0] == M.BAD, "our list cannot excuse a name that starts programs")
s, words = state(zipped("script.pt", [("m/data.pkl", TENSOR), ("m/code/x.py", b"")]))
check(s == M.UNKNOWN and "TorchScript" in words, "a model with a program of its own is not called clean")
with zipfile.ZipFile(os.path.join(W, "two.pt"), "w") as z:
    z.writestr("m/data.pkl", TENSOR)
    sys.stderr, keep = io.StringIO(), sys.stderr
    import warnings
    warnings.simplefilter("ignore")
    z.writestr("m/data.pkl", TENSOR)
    sys.stderr = keep
check(state(os.path.join(W, "two.pt"))[0] == M.UNKNOWN, "two parts of the same name: not called clean")
raw = bytearray(open(zipped("bent.pt", [("m/data.pkl", TENSOR)]), "rb").read())
raw[raw.index(b"\x80\x02}") + 4] ^= 0xFF
check(state(put("bent.pt", bytes(raw)))[0] == M.UNKNOWN, "a damaged one: not called clean")
check(state(put("bomb.pkl", BOMB))[0] == M.UNKNOWN, "one that asks for an absurd amount of memory: not called clean")
check(state(put("net.h5", b"x"))[0] == M.UNKNOWN, "a kind we cannot look into: said, not called clean")
stop = os.path.join(W, "files", "stop")
os.makedirs(stop)
for n, d in (("a.pt", TENSOR), ("b.pt", NEW)):
    shutil.copy(put(n, d), stop)
check(M.look(stop)[0] == M.BAD, "a folder: one trap among good ones is enough")
check(M.look(TOOLS) is None, "a folder without any such file: nothing to say")

# ----- the door asks it: what does not pass does not stay -----
import safe_checks as C  # noqa: E402
import safe_get as G  # noqa: E402
K.add(W, "hf", "some/model", "1", None)
K.use(W)
os.environ["LANES_STATE_DIR"] = os.path.join(W, "state")
C.signatures = lambda *a, **k: (C.CLEAN, "(test)")
got = put("hf/m.ckpt", NEW)
put("hf/config.json", b"{}")
G.need = lambda *a, **k: {"id": "DL-001", "kind": "hf", "source": "some/model", "commit": "c" * 40}
try:
    G.hf_check("some/model", os.path.dirname(got))
    check(False, "a model with a trap is refused at the door")
except G.Refused as e:
    check(e.color == G.RED and "would call" in e.why, "a model with a trap is refused at the door")
check(not os.path.exists(got) and os.path.exists(os.path.join(os.path.dirname(got), "config.json")), "and only that file is taken away")
got = put("hf/m.ckpt", OTHER)
try:
    G.hf_check("some/model", os.path.dirname(got))
    check(False, "one with an unknown part waits for the person")
except G.Refused as e:
    check(e.color == G.YELLOW, "one with an unknown part waits for the person")
G.need = lambda *a, **k: {"id": "DL-001", "kind": "hf", "source": "some/model", "commit": "c" * 40, "loads": ["mylib.model.Thing"]}
got = put("hf/m.ckpt", OTHER)
G.hf_check("some/model", os.path.dirname(got))
check(os.path.exists(got), "one our list names that part for comes in")

check(not os.path.exists(SPRUNG), "and not one of the traps ever went off")
shutil.rmtree(W, ignore_errors=True)
print("safe_model_test: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
