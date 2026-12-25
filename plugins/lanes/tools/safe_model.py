#!/usr/bin/env python3
"""safe_model.py - a look inside model files that can hold hidden code, before anything loads them (0.141.0, 2026-12-25).

Asked for by the maintainer, 2026-12-25 (the security of every download "as number one above all else"): AI models often
come in Python's own storage format ("pickle": .ckpt, .pt, .pth, .bin, .pkl, .npy with objects). Loading such a file
follows the orders in it, and an order may be "start this program". A virus scanner does not look at those orders.

    python safe_model.py <file or folder>      what is in it; exit 0 = only numbers, 1 = something else

HOW IT LOOKS: the file is walked through by Python's own reader, the very one that would load it, in a separate short-lived
process, with one change: whatever name the file asks for ("os.system", "torch.FloatStorage"), it is handed an empty
stand-in and the name is written down. So nothing it asks for ever runs, and what it would have started is known.
  only names that make plain numbers (OK)            clean
  a name that starts programs, reads files ... (BAD) bad: never used
  any other name                                     unknown: the person decides, or our list names it (`loads`)
  not to be read, or a kind we cannot look into      unknown
A file that is not in this format at all is left alone: a program that wants a model stops at it, with nothing run.

safe_get.py asks this for everything it lets in (check_two), so every model Lanes fetches is looked at before its first use.
"""
import ast
import io
import json
import os
import pickle
import pickletools
import re
import sys
import zipfile

CLEAN, BAD, UNKNOWN = "clean", "bad", "unknown"
# ---- settings (named numbers, one place) ----------------------------------------------------------
WALK_S = 60                     # one batch of files may take this long; then the file at hand counts as unreadable
MAX_STREAM = 512 << 20          # orders longer than this are not a model's
MAX_MEMO = 20_000_000           # a file may not ask for more numbered slots than this (memory bomb)
MAX_HEADER = 1 << 20
TORCH_MAGIC = 0x1950a86a20f9469cfc6c        # the old PyTorch format: five stores in a row, then the numbers
NAMES_SHOWN = 5
SUFFIXES = (".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".joblib", ".dill", ".npy", ".npz", ".pyt", ".mar")
CLOSED = (".h5", ".hdf5", ".keras", ".nemo")        # can hold code too, in ways this does not read
SKIP_FOLDERS = (".git",)

# what a file of plain numbers asks for: the same names PyTorch itself lets through in its safe way of loading
OK = re.compile(r"""^(
    collections\.(OrderedDict|defaultdict|Counter) | _codecs\.encode | copyreg\._reconstructor
  | builtins\.(set|frozenset|list|dict|tuple|int|float|complex|bool|str|bytes|bytearray|slice|range|object)
  | datetime\.(datetime|date|time|timedelta|timezone) | pathlib\.(Pure)?(Posix|Windows)?Path
  | torch\.(Size|device|dtype|Tensor|[A-Z][A-Za-z0-9]*Storage)
  | torch\.((u?int|float|complex)[0-9]*|float8_[a-z0-9]+|bfloat16|double|half|long|short|bool|qu?int[0-9x]+|cfloat|cdouble|chalf)
  | torch\.storage\.(UntypedStorage|TypedStorage|_UntypedStorage|_TypedStorage)
  | torch\._utils\._rebuild_(tensor|tensor_v2|tensor_v3|parameter|parameter_with_state|qtensor|sparse_tensor|meta_tensor_no_storage)
  | torch\._tensor\._rebuild_from_type_v2 | torch\.nn\.parameter\.(Parameter|Buffer|UninitializedParameter)
  | numpy\.(ndarray|dtype|(u?int|float|complex)[0-9]*_?|(bool|str|bytes|object|void|unicode|string)_?|bool8|half|single|double
           |longdouble|u?(byte|short|intc|intp|long|longlong)|datetime64|timedelta64) | numpy\._?core\.(multiarray\.(_reconstruct|scalar)|numeric\._frombuffer)
  | numpy\.dtypes\.[A-Za-z0-9]+DType
)$""", re.X)
# names no model has a use for: they start programs, run text as code, reach files or the internet
BAD_MODULES = {"os", "nt", "posix", "subprocess", "sys", "runpy", "importlib", "imp", "socket", "ssl", "http", "urllib", "requests",
               "urllib3", "httpx", "aiohttp", "ftplib", "smtplib", "shutil", "ctypes", "_ctypes", "cffi", "pty", "webbrowser", "code",
               "codeop", "commands", "marshal", "types", "platform", "tempfile", "pip", "ensurepip", "venv", "asyncio",
               "multiprocessing", "threading", "_thread", "signal", "winreg", "_winapi", "msvcrt", "pdb", "bdb", "timeit", "trace",
               "cProfile", "profile", "zipimport", "pkgutil", "pydoc", "distutils", "setuptools", "idlelib", "test", "lib2to3",
               "pickle", "_pickle", "dill", "cloudpickle", "shelve", "inspect", "gc", "atexit", "site", "sysconfig", "operator",
               "_operator", "functools", "logging"}
BAD_INSIDE = {"os", "nt", "posix", "sys", "subprocess", "builtins", "importlib", "socket", "shutil", "ctypes", "runpy", "pty"}
BAD_NAMES = {"builtins." + n for n in ("eval", "exec", "compile", "open", "getattr", "setattr", "delattr", "__import__", "globals",
                                       "locals", "vars", "input", "breakpoint", "apply", "execfile", "file", "map", "filter")}
BAD_NAMES |= {"torch.load", "torch.save", "torch.storage._load_from_bytes", "torch.jit.load", "torch.classes", "torch.ops"}
BAD_STARTS = ("torch.hub.", "torch.package.", "torch.utils.cpp_extension", "torch.distributed.", "torch.multiprocessing",
              "torch.utils.data.", "torch._inductor.", "torch.fx.", "numpy.testing.", "numpy.f2py.", "numpy.distutils.",
              "numpy.ctypeslib.")


def plain(name):
    """Python 2's names for the same things"""
    for old, new in (("__builtin__.", "builtins."), ("copy_reg.", "copyreg."), ("cPickle.", "pickle.")):
        if name.startswith(old):
            return new + name[len(old):]
    return name


def judge(names, listed=()):
    """(state, the names that made it so)"""
    names = sorted({plain(n) for n in names})
    bad = [n for n in names if n in BAD_NAMES or n.split(".")[0] in BAD_MODULES or n.startswith(BAD_STARTS)
           or BAD_INSIDE & set(n.split(".")[1:])]           # "torch.serialization.os.system" is os.system
    if bad:
        return BAD, bad
    other = [n for n in names if not OK.match(n) and n not in listed]
    return (UNKNOWN, other) if other else (CLEAN, [])


# ---- the walk (runs in a process of its own) ------------------------------------------------------
def make_walker(names):
    class Nothing:
        """stands in for everything a file asks for: can be made, called, filled and set, and does nothing"""
        def __new__(cls, *a, **k):
            return object.__new__(cls)

        def __init__(self, *a, **k):
            pass

        def __call__(self, *a, **k):
            return Nothing()

        def __setstate__(self, state):
            pass

        def __setitem__(self, k, v):
            pass

        def append(self, *a):
            pass
        extend = add = update = append

    class Walker(pickle.Unpickler):
        def find_class(self, module, name):
            names.add("%s.%s" % (module, name))
            return Nothing

        def persistent_load(self, pid):
            return Nothing()

    return Walker


def bomb(data):
    """does it ask for an absurd number of slots? (read only as far as it can be read)"""
    try:
        for op, arg, _ in pickletools.genops(data):
            if op.name in ("LONG_BINPUT", "PUT", "LONG_BINGET", "GET") and int(arg) > MAX_MEMO:
                return True
    except Exception:  # noqa: BLE001 - the walk itself says what is wrong with it
        pass
    return False


def walk_stream(f, size, names, more=True):
    """every store in a row in this stream -> "" (read to its end), "not ours" (nothing of it is this format), or what is wrong"""
    if size > MAX_STREAM:
        head = f.read(MAX_STREAM)       # numbers follow the orders in the old formats: the orders are at the front
    else:
        head = f.read()
    if bomb(head):
        return "it asks for an absurd amount of memory"
    s, first, count, want = io.BytesIO(head), None, 0, None
    walker = make_walker(names)
    while s.tell() < len(head):
        at = s.tell()
        try:
            got = walker(s, encoding="latin-1").load()
        except Exception as e:  # noqa: BLE001 - anything it trips over is an answer
            if count == 0:
                return "it stops halfway (%s)" % type(e).__name__ if names else "not ours"
            return "" if want == 0 else "there is something behind it that cannot be read"
        count += 1
        if s.tell() <= at:
            return "it does not move on"
        if count == 1:
            first = got
            want = 4 if isinstance(first, int) and first == TORCH_MAGIC else None
        elif want is not None:
            want -= 1
        if want == 0 or not more:
            return ""
    return "" if not want else "it ends too early"


def npy(f, size, names):
    if f.read(6) != b"\x93NUMPY":
        return "not ours"
    major = f.read(2)[0]
    n = int.from_bytes(f.read(2 if major == 1 else 4), "little")
    if n > MAX_HEADER:
        return "its first line is absurdly long"
    head = ast.literal_eval(f.read(n).decode("latin-1"))
    if "O" not in str(head.get("descr")):
        return ""
    return walk_stream(f, size, names)


def walk_zip(path, names):
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        seen = [i.filename for i in entries]
        if len(seen) != len(set(seen)):
            return "it holds two files of the same name, so a look at one says nothing about the other"
        if any("/code/" in "/" + n for n in seen):
            return "it holds a program of its own (TorchScript), which this cannot look into"
        tops = {n.rsplit("/", 1)[0] for n in seen if n.rsplit("/", 1)[-1] == "data.pkl"}
        found = False
        for i in entries:
            if i.is_dir() or any(re.match(re.escape(t + "/data/") + r"\d+$", i.filename) for t in tops):
                continue                                # PyTorch takes these for bare numbers, whatever is in them
            with z.open(i) as f:
                start = f.read(6)
            low = i.filename.lower()
            with z.open(i) as f:
                if start == b"\x93NUMPY":
                    said = npy(f, i.file_size, names)
                elif low.endswith((".pkl", ".pickle")) or (len(start) > 1 and start[0] == 0x80 and 2 <= start[1] <= 5):
                    said = walk_stream(f, i.file_size, names)
                    if said == "not ours":
                        said = "%s in it cannot be read" % i.filename
                else:
                    continue
            found = True
            if said and said != "not ours":
                return said
        return "" if found else "not ours"


def walk(path):
    """{"names", "problem"}; problem "" = read to its end, "not ours" = not this format at all"""
    names = set()
    try:
        with open(path, "rb") as f:
            start = f.read(6)
            f.seek(0)
            if start[:4] in (b"PK\x03\x04", b"PK\x05\x06") or zipfile.is_zipfile(path):
                said = walk_zip(path, names)
            elif start == b"\x93NUMPY":
                said = npy(f, os.path.getsize(path), names)
            else:
                f.seek(257)
                if f.read(5) == b"ustar":
                    said = "an old kind of model file (tar), which this cannot look into"
                else:
                    f.seek(0)
                    said = walk_stream(f, os.path.getsize(path), names)
    except Exception as e:  # noqa: BLE001
        said = "it cannot be read (%s)" % type(e).__name__
    return {"names": sorted(names), "problem": said}


def child():
    """the separate process: file names come in on stdin, one answer per line goes out"""
    for line in sys.stdin.buffer.read().decode("utf-8").splitlines():
        print(json.dumps(walk(line)), flush=True)


# ---- the question ---------------------------------------------------------------------------------
def by_content(path):
    """a file with some other name that is in this format all the same"""
    try:
        with open(path, "rb") as f:
            start = f.read(4)
        if start[:1] == b"\x80" and len(start) > 1 and 2 <= start[1] <= 5:
            return True
        if start == b"PK\x03\x04":
            with zipfile.ZipFile(path) as z:
                return any(n.rsplit("/", 1)[-1] == "data.pkl" for n in z.namelist())
    except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError):
        pass
    return False


def wanted(path):
    """the files in it that a loader could take for this format"""
    if os.path.isfile(path):
        files = [path]
    else:
        files = [os.path.join(d, f) for d, dirs, fs in os.walk(path) if not dirs.__setitem__(
            slice(None), [x for x in dirs if x not in SKIP_FOLDERS]) for f in fs]
    return sorted(f for f in files if f.lower().endswith(SUFFIXES + CLOSED) or by_content(f))


def ask(files):
    """walk(file) for each, in a process of their own; one that kills or stalls it counts as unreadable"""
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
    import hidden
    import subprocess
    out, left = [], list(files)
    while left:
        try:
            r = hidden.run([hidden.python_exe(), "-I", os.path.abspath(__file__), "--walk"], input="\n".join(left).encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=WALK_S)
            said = r.stdout
        except subprocess.TimeoutExpired as e:
            said = e.stdout or e.output or b""
        rows = [json.loads(x) for x in said.decode("utf-8", "replace").splitlines() if x.endswith("}")][:len(left)]
        out += rows
        left = left[len(rows):]
        if left:
            out.append({"names": [], "problem": "looking into it broke off"})
            left.pop(0)
    return list(zip(files, out))


def look(path, listed=()):
    """(state, plain words) for a file or a folder; None when nothing in it is of this kind. listed: names our list knows"""
    files = wanted(path)
    if not files:
        return None
    closed = [f for f in files if f.lower().endswith(CLOSED)]
    unsure, read = [(f, "a kind of model file this cannot look into") for f in closed], 0
    for f, r in ask([f for f in files if f not in closed]):
        state, which = judge(r["names"], listed)
        name = os.path.basename(f)
        if state == BAD:
            return BAD, "%s is no plain model: loading it would call %s" % (name, ", ".join(which[:NAMES_SHOWN]))
        if r["problem"] == "not ours":
            continue
        read += 1
        if r["problem"]:
            unsure.append((f, r["problem"]))
        elif state == UNKNOWN:
            unsure.append((f, "loading it also calls %s, which we do not know" % ", ".join(which[:NAMES_SHOWN])))
    if unsure:
        return UNKNOWN, "%s: %s%s" % (os.path.basename(unsure[0][0]), unsure[0][1],
                                      " (and %d more)" % (len(unsure) - 1) if len(unsure) > 1 else "")
    return (CLEAN, "%d model file(s) looked into: only numbers, no hidden code" % read) if read else None


def main(a):
    if a[:1] == ["--walk"]:
        child()
        return 0
    if len(a) != 1 or not os.path.exists(a[0]):
        print(__doc__)
        return 2
    state, words = look(a[0]) or (CLEAN, "no model file in Python's own format in there")
    print("%s: %s" % ({CLEAN: "GREEN", BAD: "RED", UNKNOWN: "YELLOW"}[state], words))
    return 0 if state == CLEAN else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
