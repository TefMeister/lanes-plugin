#!/usr/bin/env python3
"""cmd_text_test.py - what a command line really runs (tools/cmd_text.py, 0.141.1; F-610, F-641, F-648). Reads text only."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cmd_text as C  # noqa: E402

bad = 0


def check(what, ok):
    global bad
    bad += not ok
    print(("ok    " if ok else "FAIL  ") + what)


W = "BOOM now"          # a stand-in for whatever a guard looks for
OUT = ["grep '%s' x", "cd y && grep -rn \"%s\" .", "rg -n '%s'", "git commit -q -m '%s'", "git -C x log --grep '%s'", "echo '%s'",
       "echo '%s' > f.txt", "cat > f <<'E'\n%s\nE", "bash -c \"grep '%s' x\"", "X='a|%s'; grep -E \"$X\" y", "find . -exec grep '%s' {} +",
       "python tools/faults.py add lanes '%s'", "gh issue create -t x -b '%s'", "timeout 5 grep '%s' x", "(grep '%s' x)"]
IN = ["%s", "x; %s", "echo '%s' | bash", "bash -c '%s'", "bash -c \"bash -c '%s'\"", "bash <<'E'\n%s\nE", "cat <<'E' | bash\n%s\nE",
      "X='a|%s'; eval \"$X\"", "X='a|%s'; $X", "echo \"$(%s)\"", "grep x y # don't\n%s\n# it's", "grep x y; %s", "python run.py '%s'",
      "grep 'x\\' y; %s", "powershell -Command \"%s\"", "cmd /c \"%s\"", "echo \"a `%s` b\"", "grep it\\'s x\n%s\necho it\\'s",
      "X='a|%s'; echo \"$X\" | sh", "ssh box '%s'"]
for t in OUT:
    check("taken out: " + t.replace("\n", "\\n"), W not in C.runs(t % W))
for t in IN:
    check("stays in:  " + t.replace("\n", "\\n"), W in C.runs(t % W))
check("PowerShell: a path that ends in \\ closes its quotes", W in C.runs('Select-String "C:\\x\\" y; %s; echo "z"' % W, True))
check("PowerShell: a here-string is text", W not in C.runs("$x = @'\n%s\n'@\nSet-Content f $x" % W, True))
lines = C.python_commands("import os\n# git a\nrun(['git', 'b', flag])\nos.system('x & git c')\nnote = 'never use git d'\n"
                          "s = '''one\ngit e\n'''\nf(f'git f {x}')\n")
got = " ".join(C.commands_named(lines, "git"))
check("Python: lists, strings behind &, lines of a longer text and f-strings count", all(x in got for x in ("git b", "git c", "git e", "git f")))
check("Python: a remark and a sentence do not", "git a" not in got and "git d" not in got)
check("Python: an argument that only shows later is marked", "git b $?" in lines)
check("not Python: said so", C.python_commands("1 +") is None and C.fed_to_python("python - <<E\n1 +\nE") == ["1 +"])
check("only what Python itself reads", not C.fed_to_python("cat > x.py <<E\na = 'b'\nE") and "b" in C.fed_to_python("py -3 - <<E\na = 'b'\nE"))
start = time.time()
for long in ("a" * 100000, "a/" * 50000, "grep 'a|b' x; " * 4000, "'" * 20001, "bash -x " * 10000, "echo 'x'\n" * 5000):
    C.runs(long)
check("a very long command is read in a moment (%.1f s for six)" % (time.time() - start), time.time() - start < 20)
print("cmd_text_test: %s" % ("all right" if not bad else "%d wrong" % bad))
sys.exit(1 if bad else 0)
