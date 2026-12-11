"""update_lines_test.py - the update note names EVERY version in between, one short line each (F-363, 2026-12-11:
the Workshop's newcomer was told 8 of 15 versions, "seven earlier versions are in the update too, but their notes
weren't shown"). Reads this copy's own changelog; nothing is fetched. Exit 0 = pass."""
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
fails = 0


def check(ok, what):
    global fails
    print(("  ok    " if ok else "FAIL: ") + what)
    fails += not ok


def main():
    spec = importlib.util.spec_from_file_location("update_check", os.path.join(TOOLS, "update-check.py"))
    uc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(uc)
    if not hasattr(uc, "changes_text"):
        check(False, "update-check.changes_text exists (one line for every version)")
        print(f"update_lines_test: {fails} FAILED")
        return 1
    changes = []
    with open(os.path.join(os.path.dirname(TOOLS), "CHANGELOG.md"), encoding="utf-8") as f:
        for line in f:
            m = uc.CHANGELOG_LINE_RE.match(line.strip())
            if m:
                changes.append((m.group(1), m.group(2).strip()))
    missed = changes[:15]
    text = uc.changes_text(missed)
    lines = text.splitlines()
    check(len(lines) == 15, f"F-363: fifteen versions in between give fifteen lines ({len(lines)})")
    check(all(re.match(r"  \d+\.\d+", ln) for ln in lines), "each line starts with its version")
    check(max(len(ln) for ln in lines) <= uc.HEADLINE_MAX + 12, "each line is short (the changelog headline)")
    check("more" not in text.split("\n")[-1] or "+" not in text, "no '(+N more)'")
    sys.path.insert(0, TOOLS)
    import auto_update
    auto = auto_update.changes_text({"changes": missed})
    check(all(f"{v}: " in auto for v, _ in missed) and "more)" not in auto,
          "F-363: the automatic update's note names all fifteen too")
    print("update_lines_test: %s" % ("all passed" if not fails else f"{fails} FAILED"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
