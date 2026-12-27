#!/usr/bin/env python3
"""said.py - did the person really type these words in this window? (0.141.2, F-619)

Why: a yes, a closed test and a claim taken over all rest on the person's own words, handed on by Claude as `--quote
"..."` or `--force`, and the tools believed whatever stood there. Claude Code's own log of this window marks what a human
typed, so the words can be looked up.

    python said.py "<words>"          exit 0 = typed (or chosen in a question) in this window, 1 = not found, 3 = cannot tell
    python said.py --word force       the same for one whole word, whatever stands around it

"Cannot tell" (no log of this window: another app, a test, a very old Claude Code) never stops anything by itself; each
tool says what it does then. What a skill, a summary, a notification, another window or a program put into the talk does
not count as typed. A typed line is one the log marks as the person's: `origin.kind` "human", or (F-712, 0.143.0) no
`origin` and `turnOrigin` "human", the mark newer Claude Code versions write.
Tests and tools without a window of their own: LANES_SAID_LOG names the log to read.
"""
import glob
import json
import os
import re
import sys

NOTE = "not found in what was typed in this window"


def log_path():
    if "LANES_SAID_LOG" in os.environ:
        return os.environ["LANES_SAID_LOG"]
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", sid):
        return ""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    found = glob.glob(os.path.join(glob.escape(base), "projects", "*", sid + ".jsonl"))
    return max(found, key=os.path.getmtime) if found else ""


def typed(path):
    """every text the person typed or chose, or None when this log does not mark who wrote what"""
    out, marked = [], False
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"user"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") != "user" or d.get("isMeta") or d.get("isCompactSummary"):
                continue
            result = d.get("toolUseResult")
            if isinstance(result, dict) and isinstance(result.get("answers"), dict):     # ticked or typed in a question
                out += [str(v) for v in result["answers"].values()]
            origin = d.get("origin")
            if isinstance(origin, dict):
                marked = True
                if origin.get("kind") != "human":
                    continue
            elif d.get("turnOrigin") == "human":    # F-712 (0.143.0): newer Claude Code marks a typed line this way,
                marked = True                       # with no origin block; a peer or a notification still carries one
            else:
                continue
            c = (d.get("message") or {}).get("content")
            out.append(c if isinstance(c, str) else " ".join(
                str(x.get("text", "")) for x in c or [] if isinstance(x, dict) and x.get("type") == "text"))
    return [re.sub(r"<system-reminder>.*?</system-reminder>", " ", t, flags=re.S) for t in out] if marked else None


def plain(text):
    """letters and digits only, so quotes, dots and line ends never decide"""
    return " " + " ".join(re.findall(r"\w+", text.lower())) + " "


def said(words, whole_word=False):
    """True / False / None (cannot tell). A quote may leave parts out with ... : every part must have been typed."""
    path = log_path()
    try:
        texts = typed(path) if path and os.path.isfile(path) else None
    except OSError:
        texts = None
    if texts is None:
        return None
    have = [plain(t) for t in texts]
    parts = [words] if whole_word else re.split(r"\.\.\.|…|\[[^\]]*\]", words)
    parts = [p for p in (plain(p) for p in parts) if p.strip()]
    return bool(parts) and all(any(p in t for t in have) for p in parts)


def main(a):
    whole = "--word" in a
    words = " ".join(x for x in a if x != "--word").strip()
    if not words:
        print(__doc__)
        return 2
    answer = said(words, whole)
    print({True: "typed in this window", False: NOTE, None: "cannot tell: no log of this window"}[answer])
    return {True: 0, False: 1, None: 3}[answer]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
