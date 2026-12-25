#!/usr/bin/env python3
"""cmd_text.py - what a command line really runs, without the words it only searches for, prints or writes down (0.141.1).

Three guards read the text of a command: the download guard, the switch-off guard and the privacy guard's "never skip the
checks". All three took example text for the real thing (F-610, F-641, F-648, 2026-12-25): a search for `curl|iex` in a
folder of source files, a fault row that quoted Windows' switch-off command, a note with a commit command in it. The person
hit hardest is the careful one, who searches a download before installing it, as AUDIT.md asks.

  runs(cmd, powershell=False)   the command text with these taken out:
      words inside quotes given to a program that only searches, prints or notes them (grep, rg, findstr, Select-String,
      echo that is not piped into a shell, git commit -m, git log --grep, gh issue ..., Lanes' own note tools)
      a quoted value with | in it that is only put in a variable, unless that variable is run
      a heredoc or here-string, unless a shell reads it (fed_to_python(cmd) gives what stands in one that Python reads)
    and with these put in: what stands inside bash -c "...", cmd /c "...", powershell -Command "..." (three deep)
  python_commands(source)       the texts in a Python program that could be handed to a shell: its strings, line by line,
      and its lists of words joined by spaces. None when it does not read as Python.
  commands_named(lines, program)   of such lines, what stands from each place where `program` is started
Whatever is in doubt stays in: "$(...)" and backticks inside double quotes run, so such a string is never taken out. This
reads text, it is not a shell: a determined trick gets past it, an honest session does not trip over it.
"""
import ast
import re

HEREDOC = re.compile(r"^([^\n]*)<<-?[ \t]*(['\"]?)(\w+)\2([^\n]*)\n(.*?)\n\s*\3\b", re.S | re.M)     # (^: a long line is read once)
TO_SHELL = re.compile(r"(?:^|[;&|(]\s*)(?:bash|sh|zsh|dash)(?:\.exe)?\b[^;&|]*$")
PIPE_TO_SHELL = re.compile(r"\|\s*(?:sudo\s+)?(?:bash|sh|zsh|dash|powershell|pwsh|cmd|iex|Invoke-Expression)\b", re.I)
TO_PYTHON = re.compile(r"(?:^|[;&|(\s/\\\"'])(?:python[\d.]*|pythonw|py)(?:\.exe)?[\"']?(?:\s+-[\w.]+)*\s*-?\s*$", re.I)
HERE_STRING = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@", re.S)
LEAD = r"\s*(?:(?:\w+=(?:\"[^\"]*\"|'[^']*'|[^\s\"']*)|sudo|time|env|command|then|do|else|elif|if|while|until|exec|!|\()\s+)*\(?"
WRAPPED = re.compile(r"(?:^\s*|(?<!\\)[;&|({\n!]\s*|\b(?:sudo|time|env|then|do|else|exec|nohup|winpty)\s+|\btimeout\s+\S+\s+)(?:\w+=\S*\s+)*"
                     r"(?:\S*[/\\])?(?:(?:bash|sh|zsh|dash)(?:\.exe)?\s+(?:-\S+\s+)*?-\w*c|"
                     r"(?:powershell|pwsh)(?:\.exe)?\s+[^;&|\n]*?-c(?:ommand)?|cmd(?:\.exe)?\s+/{1,2}[ck])\s+"
                     r"(?:\"((?:[^\"\\]|\\.)*)\"|'([^']*)')", re.I | re.S)
NOTE_TOOLS = r"(?:faults|featureid|shiptest|gitsave|inbox|owed|thanks|parcel|ideas|keeper|workshop|footage|board)\.py"
SEARCHES = re.compile(LEAD + r"(?:xargs\s+(?:-\S+\s+(?:\d+\s+)?)*|find\b.*?-exec\s+|timeout\s+\S+\s+)?(?:\S*[/\\])?(?:"
                      r"(?:e|f|z)?grep|rg|ag|ack|findstr|Select-String|sls|"
                      r"git(?:\.exe)?(?:\s+-[cC]\s+(?:\"[^\"]*\"|'[^']*'|\S+))*\s+(?:grep|log|commit|tag|show|diff|stash|notes)|"
                      r"gh(?:\.exe)?\s+(?:issue|pr|release|search|label)|sed\s+-n)(?:\.exe)?(?=[\s\"']|$)", re.I | re.S)
NOTES = re.compile(LEAD + r"[\"']?\S*(?:python[\d.]*|pythonw|py)(?:\.exe)?[\"']?\s+(?:-\S+\s+)*[\"']?[^\s\"']*" + NOTE_TOOLS
                   + r"(?=[\s\"'])", re.I)
PRINTS = re.compile(LEAD + r"(?:echo|printf|Write-Output|Write-Host)(?=[\s\"']|$)", re.I)
ASSIGNS = re.compile(r"(?:\s*(?:export|local|declare)\s+|\s*)\$?(\w+)\s*=\s*$")
SHELLS_AND_KIN = (r"(?:eval|iex|Invoke-Expression|source|bash|sh|zsh|dash|cmd|powershell|pwsh|python[\d.]*|node|"
                  r"Start-Process)(?:\.exe)?")
GONE = " "


def _parts(text, powershell):
    """[(start, end, the separator after it, [(start, end) of each quoted string])]: the simple commands of a line"""
    parts, quotes, start, i, n = [], [], 0, 0, len(text)
    skip = "`" if powershell else "\\"
    while i < n:
        ch = text[i]
        if ch == skip:
            i += 2
            continue
        if ch == "#" and (i == 0 or text[i - 1].isspace()):        # an apostrophe in a remark opens nothing
            i = text.find("\n", i) if "\n" in text[i:] else n
            continue
        if ch in "\"'":
            j = i + 1
            while j < n and text[j] != ch:
                j += 2 if text[j] == skip and ch == '"' else 1
            if j < n:                       # one that never closes is no quoted string: nothing is taken out for it
                quotes.append((i, j + 1))
                i = j
            i += 1
            continue
        if ch in ";|&\n":
            parts.append((start, i, ch, quotes))
            start, quotes = i + 1, []
        i += 1
    parts.append((start, n, "", quotes))
    return parts


def _is_run(name, text):
    """is the variable `name` run anywhere, instead of only looked at?"""
    var = r"[\"']?\$\{?" + re.escape(name) + r"\b"
    return bool(re.search(r"(?:^|[;&|(\n]|\b(?:then|do|else|exec|sudo|env)\s)\s*" + var, text)
                or re.search(r"\b" + SHELLS_AND_KIN + r"\b[^\n;|&]*" + var, text, re.I)
                or re.search(var + r"[^\n;&]*\|\s*" + SHELLS_AND_KIN + r"\b", text, re.I))


def _blank(text, powershell, whole):
    """take the words out that are only searched for, printed or noted (whole: the command they all come from)"""
    cut = []
    for a, b, sep, quotes in _parts(text, powershell):
        if not quotes:
            continue
        said = text[a:b]
        words = bool(SEARCHES.match(said) or NOTES.match(said))
        if not words and PRINTS.match(said):
            words = not (sep == "|" and PIPE_TO_SHELL.match("|" + text[b + 1:b + 60]))
        for s, e in quotes:
            inside = text[s + 1:e - 1]
            if text[s] == '"' and ("$(" in inside or ("`" in inside and not powershell)):
                continue
            var = ASSIGNS.match(text[a:s])
            if words or (var and "|" in inside and not _is_run(var.group(1), whole)):
                cut.append((s + 1, e - 1))
    for s, e in reversed(cut):
        text = text[:s] + GONE + text[e:]
    return text


def _heredoc(m):
    head = m.group(1) + " " + m.group(4) + "\n"
    return head + (m.group(5) if TO_SHELL.search(m.group(1)) or PIPE_TO_SHELL.search(m.group(4)) else "")


def fed_to_python(cmd):
    """the lines of python_commands() for each heredoc that Python itself reads; its raw lines when it is not readable"""
    out = []
    for m in HEREDOC.finditer(cmd):
        if TO_PYTHON.search(m.group(1)):
            found = python_commands(m.group(5))
            out += m.group(5).splitlines() if found is None else found
    return out


def runs(cmd, powershell=False):
    out, whole = [], HERE_STRING.sub(" ", HEREDOC.sub(_heredoc, cmd))
    layer = whole
    for deep in range(4):                   # a wrapper in a wrapper; deeper than this nobody writes by accident
        inner = [m for m in WRAPPED.finditer(layer) if m.group(m.lastindex or 1)]
        shell = layer
        for m in reversed(inner if deep < 3 else []):           # read as a layer of its own, so not here a second time
            if "$(" not in m.group(m.lastindex) and "`" not in m.group(m.lastindex):
                shell = shell[:m.start(m.lastindex)] + GONE + shell[m.end(m.lastindex):]
        out.append(_blank(shell, powershell, whole))
        layer = "\n".join(m.group(m.lastindex).replace('\\"', '"') for m in inner)
        if not layer:
            break
    return "\n".join(out)


STARTS = re.compile(r"(?=(?:^|[;&|\n]|\$\(|\bcmd(?:\.exe)?\s+/{1,2}c\b|\s-c(?:ommand)?\b|\bStart-Process(?:\s+-FilePath)?\b)\s*[\"']?"
                    r"(?:[\w:.$%{}\\/~-]*[\\/])?([\w-]+)(?:\.exe|\.cmd)?(?=[\s\"']|$))", re.I)


def python_commands(source):
    """Every text in a Python program that could be a command, one line each; a list of words is joined by spaces. Names it
    calls come along; its comments do not. None: this does not read as Python."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    out, joined = [], set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            words = [x.value if isinstance(x, ast.Constant) and isinstance(x.value, str) else "$?" for x in node.elts]
            if len(words) > 1 and len(words[0].split()) == 1:       # a program and its words, not a list of sentences
                joined.update(id(x) for x in node.elts)
                out.append(" ".join(words))                         # ($? = one that only shows when it runs)
        elif isinstance(node, ast.Attribute):
            out.append(node.attr)
        elif isinstance(node, ast.Name):
            out.append(node.id)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in joined:
            out += node.value.splitlines()
    return [x for x in (y.strip() for y in out) if x]


def commands_named(lines, program):
    """of these lines, what stands from each place where `program` is started: a sentence that mentions it is left out"""
    out = []
    for line in lines:
        for m in STARTS.finditer(line):
            if re.fullmatch(program, m.group(1), re.I):
                out.append(line[m.start(1):])
    return out
