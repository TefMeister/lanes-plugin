"""doc_rules_test.py - rules that live only in the plugin's own instructions (commands, skills, readmes), each one
added by a fix round for a named fault. A rule that is cut out of its file again fails here (0.135.6, 2026-12-11).
Exit 0 = pass."""
import os
import sys

PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
fails = 0

# (fault, file inside the plugin, words that must be there)
RULES = [
    ("F-345", "commands/lm.md", "no heavy work while you time frames"),
    ("F-353", "commands/lm.md", "the front page is not yours"),
    ("F-353", "commands/pd.md", "the front page is not yours"),
    ("F-353", "commands/ms.md", "never write it yourself; F-353"),
    ("F-353", "commands/keeper.md", "the row's date moves to the"),
    ("F-023", "commands/menu.md", "only when `menu_o_matic.py share` says SHARE"),
]


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        fails += 1


for fault, rel, words in RULES:
    path = os.path.join(PLUGIN, rel)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read().lower()
    except OSError:
        text = ""
    check(words.lower() in text, "%s: %s says \"%s\"" % (fault, rel, words))

print()
print("doc_rules_test.py: %s" % ("all passed" if not fails else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
