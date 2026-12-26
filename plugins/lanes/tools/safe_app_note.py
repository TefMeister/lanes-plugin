"""Put the 'virus scanners may flag this download' part into an app's README, from Lanes' list of tried downloads.
usage: python readme_note.py <tools folder> <clone root> [--write]"""
import os
import re
import sys

tools, root = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
import safe_list as L  # noqa: E402

HEAD = "## Virus scanners may flag this download"
for e in L.load()["entries"]:
    if not (L.ours(e) and L.flagged_by(e)):
        continue
    repo = e["source"].split("/", 1)[1]
    repo = {"pcvr-performance-optimizer": "the-optimizer"}.get(repo, repo)      # its clone has another name here
    readme = os.path.join(root, repo, "README.md")
    if not os.path.exists(readme):
        print(repo, ": no clone here")
        continue
    s = e["scanners"]
    lines = [HEAD, "",
             "We asked about %d virus scanners about this download (version %s, asked %s). Most find nothing, and neither does "
             "Windows' own scanner. These flag it as possibly not safe:" % (s["of"], e.get("version", "?"), s["date"]), ""]
    for name, sha in e["files"].items():
        rows = s["files"].get(sha, [])
        lines.append("- `%s`: %s" % (name, "; ".join(rows) if rows else "none"))
    lines += ["",
              "Every label above is a general one, a guess from the file's shape, not the name of one particular known virus. "
              "Small, new programs without a paid maker's certificate get such labels, and so do tools that reach into a running "
              "game. We do not pay for a certificate, so this will likely stay.", "",
              "What you can do:", "",
              "- Read the source in this repository; the download is built from it.",
              "- Ask the scanners yourself: look the file's fingerprint (SHA-256) up at virustotal.com.",
              "- A newer version is a new file and can get other answers than the ones above.",
              "- If your own virus scanner stops it, do not switch the scanner off for us. Open an issue here instead.", ""]
    for name, sha in e["files"].items():
        lines.append("Fingerprint of `%s`: `%s`" % (name, sha))
    block = "\n".join(lines) + "\n"
    text = open(readme, encoding="utf-8").read()
    if HEAD in text:                                    # replace the part from an earlier run
        text = re.sub(re.escape(HEAD) + r".*?(?=\n## |\Z)", block.rstrip("\n") + "\n", text, flags=re.S)
    else:
        m = re.search(r"^## (Credits?|Thanks|Licen[sc]e)\b", text, flags=re.M)
        text = (text[:m.start()] + block + "\n" + text[m.start():]) if m else text.rstrip("\n") + "\n\n" + block
    print(repo, ":", len(L.flagged_by(e)), "scanners,", "before a heading" if HEAD in text else "?")
    if "--write" in sys.argv:
        with open(readme, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
