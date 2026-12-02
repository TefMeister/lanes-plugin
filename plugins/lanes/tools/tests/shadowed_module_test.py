"""shadowed_module_test.py - no tool function hides a module it uses behind a local name of the same spelling.

Found by the one-PC stress test on the Workshop PC, 2026-12-01: 0.125.1 moved doorman.py to `hidden.Popen` (the module
hidden.py), but `open_session()` also says `hidden = minimize_new(...)` further down. Python then treats `hidden` as a
local for the WHOLE function, so `hidden.Popen` raised UnboundLocalError, parcel.py swallowed it, and on one PC the
Keeper window never opened. This reads every tools/*.py (nothing is run or imported) and fails on any function that
assigns to the name of a module imported at the top of its file, unless the function imports it itself.
Exit 0 = pass."""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
fails = 0


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


def top_imports(tree):
    """names bound by `import x` / `import x as y` at the top level of a file (modules, not `from` names)"""
    names = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                names.add((a.asname or a.name).split(".")[0])
    return names


def shadows(func, modules):
    """names in `modules` that this function assigns to without importing them itself"""
    assigned, imported = set(), set()
    for node in ast.walk(func):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            assigned.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                imported.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.arg):
            assigned.add(node.arg)
    return sorted((assigned & modules) - imported)


found = []
for name in sorted(os.listdir(TOOLS)):
    if not name.endswith(".py"):
        continue
    path = os.path.join(TOOLS, name)
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    modules = top_imports(tree)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for bad in shadows(node, modules):
                found.append("%s:%d %s() assigns to `%s`, the module imported at the top" % (name, node.lineno,
                                                                                         node.name, bad))
for line in found:
    print("  " + line)
check(not found, "no tool function hides an imported module behind a local of the same name")

# the case that was found, so this test is known to catch it
sample = ast.parse("import hidden\ndef open_session():\n    hidden.Popen('x')\n    hidden = 1\n")
check(shadows(sample.body[1], top_imports(sample)) == ["hidden"], "the doorman.py case of 0.125.1 is caught")

print()
print("shadowed_module_test.py: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
