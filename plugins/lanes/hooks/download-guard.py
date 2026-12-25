"""download-guard.py -- what Claude itself downloads or installs goes through the two download checks too (0.140.0).

Wired in hooks/tool-guards.py (PreToolUse on Bash|PowerShell). Asked for by the maintainer, 2026-12-25: a double check
"whenever downloading, installing or updating something". Lanes' own tools use tools/safe_get.py; this guard is for the
commands a session types by itself, outside them.

WHAT IT STOPS (exit 2, with what to do instead), when what is fetched is not on our list, not the person's own and not
allowed by them before:
  git clone <address> / gh repo clone          pip install|download|wheel, uv pip install, uvx / uv tool / pipx <tool>
  winget install|upgrade <id>, choco, scoop    npm|pnpm|yarn install|add <package>, npx <tool>
  cargo install, dotnet tool install, go install     claude plugin install | marketplace add, claude mcp add ... uvx|npx
  a download piped straight into a shell or Python (curl ... | bash, irm ... | iex): always, listed or not
WHAT PASSES, silent
  the person's own GitHub (the account `gh` is signed in with), a folder on this PC, a repo that is here already
  what our list names (tools/known-good.json), what the person said yes to (safe_get.py allow)
  pip install -r <file>, npm ci, cargo build ...: a project's own parts at the versions it wrote down
  everything that only looks: winget show, npm install --dry-run, git fetch, gh release list, and --help where it is the
  installer's own. NOT a look (0.140.1): `uvx x --help` and `npx x --version` fetch x and run it, and pip's --dry-run,
  download and wheel run a package's own setup code, unless --only-binary :all: keeps such packages out
A plain download of a file (curl -o, gh release download) passes with a line of advice: nothing of it runs yet.

It never asks with a pop-up, because nobody may be there to answer: it tells the session to look (safe_get.py look),
ask the person, or leave it out and say so. Best effort: it reads the command text. Its own errors let a command
through, except when an install was recognised and the list cannot be read: then it stops, because that is exactly when
the checks are not working. On or off: the extra `safe_downloads`.
Tests set LANES_KNOWN_GOOD, LANES_STATE_DIR, LANES_CONFIG and LANES_DOWNLOAD_OWNER (the signed-in account).
"""
import json
import os
import re
import sys

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, TOOLS)

END = r"[^;&|\n]*"
PY = r"(?:python3?|pythonw|py)(?:\.exe)?[\"']?(?:\s+-[\w.]+)*"
START = r"(?:^|[;&|(\n]\s*|\b(?:sudo|time|env|call|then|do|else)\s+|&\s*[\"']?)"
QUOTED_BODY = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\b", re.S)       # a heredoc holds text, not commands
HERE_STRING = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@", re.S)
PIP_GETS = r"(?:install|download|wheel)\b"
RULES = [                      # (kind, pattern; its last group holds the arguments)
    ("git", re.compile(START + r"git(?:\.exe)?(?:\s+-[cC]\s+\S+)*\s+clone\b(" + END + ")", re.I)),
    ("git", re.compile(START + r"gh(?:\.exe)?\s+repo\s+clone\b(" + END + ")", re.I)),
    ("pip", re.compile(START + r"(?:\S*[/\\])?(?:" + PY + r"\s+-m\s+)?pip3?(?:\.exe)?[\"']?\s+" + PIP_GETS + "(" + END + ")", re.I)),
    ("pip", re.compile(START + r"\"?\S*" + PY + r"\s+-m\s+pip\s+" + PIP_GETS + "(" + END + ")", re.I)),
    ("pip", re.compile(START + r"uv(?:\.exe)?\s+(?:pip\s+install|add)\b(" + END + ")", re.I)),
    ("tool", re.compile(START + r"uvx(?:\.exe)?\b(" + END + ")", re.I)),
    ("tool", re.compile(START + r"uv(?:\.exe)?\s+tool\s+(?:install|run)\b(" + END + ")", re.I)),
    ("tool", re.compile(START + r"pipx\s+(?:install|run)\b(" + END + ")", re.I)),
    ("winget", re.compile(START + r"winget(?:\.exe)?\s+(?:install|upgrade|add|update)\b(" + END + ")", re.I)),
    ("other", re.compile(START + r"(?:choco|scoop)\s+(?:install|upgrade)\b(" + END + ")", re.I)),
    ("other", re.compile(START + r"(?:cargo|go|dotnet\s+tool)\s+install\b(" + END + ")", re.I)),
    ("npm", re.compile(START + r"(?:npm|pnpm|yarn|bun)\s+(?:install|i|add)\b(" + END + ")", re.I)),
    ("npm", re.compile(START + r"(?:npx|pnpx|bunx)\b(" + END + ")", re.I)),
    ("plugin", re.compile(START + r"claude(?:\.exe|\.cmd)?\s+plugins?\s+(?:marketplace\s+add|install|i)\b(" + END + ")", re.I)),
]
OWN_UPDATE = re.compile(START + r"claude(?:\.exe|\.cmd)?\s+plugins?\s+update\b" + END + r"\blanes\b", re.I)
MCP = re.compile(START + r"claude(?:\.exe|\.cmd)?\s+mcp\s+add\b" + END + r"\s(uvx|npx)\s+(" + END + ")", re.I)
PIPED = re.compile(r"\b(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^;&\n]*\|\s*(?:sudo\s+)?"
                   r"(?:bash|sh|zsh|iex|Invoke-Expression|python3?|py|node|powershell|pwsh)\b(?!\s+(?:-I\s+)?-c\b)"
                   r"(?!\s+-m\s+json)|\b(?:iex|Invoke-Expression)\b[^;\n]*\b(?:irm|iwr|DownloadString|"
                   r"Invoke-RestMethod|Invoke-WebRequest)\b", re.I)
OVERRIDE = re.compile(r"\b(?:LANES_KNOWN_GOOD|LANES_SAFE_FAKE|LANES_SAFE_RELEASES)\s*=")
HELP = re.compile(r"(?:^|\s)(?:--help|-h)(?=\s|$)", re.I)
DRY = re.compile(r"(?:^|\s)--dry-run(?=\s|$)", re.I)
NO_SETUP_CODE = re.compile(r"--only-binary[=\s]+[\"']?:all:", re.I)
RUNS_IT = re.compile(r"\b(?:uvx|npx|pnpx|bunx)\b|\b(?:tool|pipx)\s+run\b", re.I)      # what follows the name goes to the tool
VALUE_FLAGS = {   # flags whose next word is a value, not a package
    "-b", "--branch", "--depth", "-o", "--origin", "-c", "-i", "--index-url", "--extra-index-url", "-t", "--target", "--python",
    "-v", "--version", "--source", "-s", "--scope", "-f", "--find-links", "--constraint", "--prefix", "--index",
    "--exclude-newer", "--with", "--from", "--reference", "-j", "--jobs", "--filter", "--root", "--override", "-l",
    "--location", "--architecture", "-a", "--log", "--custom", "--index-strategy", "-e", "--env",
    "--only-binary", "--no-binary", "-d", "--dest", "-w", "--wheel-dir"}
OFFICIAL = "@claude-plugins-official"


def words_of(text):
    return [w.strip("\"'") for w in re.findall(r"\"[^\"]*\"|'[^']*'|\S+", text)]


def names_in(text):
    """the words of a command that name something, without flags and what belongs to them"""
    out, skip = [], False
    for w in words_of(text):
        if skip:
            skip = False
        elif w in (">", ">>", "2>", "1>") or w.startswith(("2>", ">", "<")):
            skip = w in (">", ">>", "2>", "1>")
        elif w.startswith("-"):
            skip = "=" not in w and w.lower() in VALUE_FLAGS
        else:
            out.append(w)
    return out


def flag_value(text, *flags):
    w = words_of(text)
    for i, x in enumerate(w):
        if x.lower() in flags and i + 1 < len(w):
            return w[i + 1]
        for f in flags:
            if x.lower().startswith(f + "="):
                return x.split("=", 1)[1]
    return ""


def owner():
    """the GitHub account this PC is signed in with: what is there is the person's own"""
    if "LANES_DOWNLOAD_OWNER" in os.environ:
        return os.environ["LANES_DOWNLOAD_OWNER"].lower()
    path = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/.config"),
                        "GitHub CLI" if os.name == "nt" else "gh", "hosts.yml")
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r"^\s+user:\s*(\S+)", f.read(), re.M)
        return m.group(1).lower() if m else ""
    except OSError:
        return ""


def local(w):
    return bool(re.match(r"^(?:[a-zA-Z]:[/\\]|[/~.]|\$|%|file:)", w)) or w.endswith((".whl", ".tar.gz", ".zip"))


def github(w):
    m = re.search(r"(?:github\.com[:/])?([A-Za-z0-9][\w.-]*)/([\w.-]+?)(?:\.git)?(?:[/@#].*)?$", w)
    return (m.group(1) + "/" + m.group(2)) if m and ("github.com" in w or re.match(r"^[\w.-]+/[\w.-]+$", w)) else ""


class List:
    def __init__(self):
        import safe_get
        import safe_list
        self.entries = safe_list.load()["entries"]           # not readable: the caller stops the install
        self.allow = {k.lower() for k in safe_get._read("allowed.json", {})}
        self.pip = {}
        for e in self.entries:
            if e["kind"] == "pip" and not e.get("bad"):
                for n, v in safe_list.lock_packages(safe_list.lock_file(e)):
                    self.pip.setdefault(re.sub(r"[-_.]+", "-", n).lower(), set()).add(v)

    def entry(self, kind, source):
        return next((e for e in self.entries if e["kind"] == kind and e["source"].lower() == source.lower()), None)

    def yes(self, thing, version=None):
        """The person's yes. It was for the one version they were told about, so where a command can name a version
        (`version` given, '' = it names none) only that one passes; a source copy cannot name one."""
        p = thing.lower()
        if version is None:
            return any(k == p or k.startswith((p + "@", p + "==")) for k in self.allow)
        return p in self.allow or (version != "" and bool({p + "@" + version.lower(), p + "==" + version.lower()} & self.allow))


def problem(kind, args, li):
    """(what is fetched, how to look at it), or None when it may go on"""
    names = names_in(args)
    if kind == "git":
        src = names[0] if names else ""
        if not src or local(src):
            return None
        repo = github(src)
        if repo and (repo.split("/")[0].lower() == owner() or "/" not in repo):
            return None
        if repo and (li.yes("git:" + repo) or (li.entry("git", repo) and not li.entry("git", repo).get("bad"))):
            return None
        return src, "github:" + repo if repo else ""
    if kind == "pip":
        if re.search(r"(?:^|\s)(?:-r|--requirement|-e|--editable)\b", args):
            names = [n for n in names if not local(n) and not n.endswith((".txt", ".toml", ".in"))]
        for n in names:
            if local(n) or n == ".":
                continue
            repo = github(n) if "github.com" in n else ""
            if repo:
                if repo.split("/")[0].lower() == owner() or li.entry("git", repo) or li.yes("git:" + repo):
                    continue
                return n, "github:" + repo
            m = re.match(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?(.*)$", n)
            name = re.sub(r"[-_.]+", "-", m.group(1)).lower() if m else n
            exact = re.match(r"^==([\w.+!-]+)$", m.group(2)) if m else None
            if li.yes("pip:" + name, exact.group(1) if exact else "") or (
                    exact and exact.group(1).split("+")[0] in li.pip.get(name, ())):
                continue
            if name in li.pip:
                return "%s without our listed version (%s)" % (n, ", ".join(sorted(li.pip[name]))), ""
            return n, "pip:" + name + (exact.group(0) if exact else "")
        return None
    if kind == "tool":
        n = flag_value(args, "--from") or (names[0] if names else "")
        name, _, ver = n.partition("@")
        name, ver = (name.split("==")[0], ver or (name.split("==") + [""])[1])
        e = li.entry("uvx", name)
        if not n or local(n) or li.yes("pip:" + name, ver) or (e and not e.get("bad") and ver == e["version"]):
            return None
        if e:
            return "%s without our listed version (%s@%s)" % (n, name, e["version"]), ""
        return n, "pip:" + name
    if kind == "winget":
        n = flag_value(args, "--id") or (names[0] if names else "")
        if not n and "--all" not in args:
            return None
        if not n:
            return "every program at once", ""
        e, ver = li.entry("winget", n), flag_value(args, "--version", "-v")
        if li.yes("winget:" + n, ver) or (e and not e.get("bad") and ver == e["version"]):
            return None
        if e:
            return "%s without our listed version (--version %s)" % (n, e["version"]), ""
        return n, "winget:" + n
    if kind == "plugin":
        n = names[0] if names else ""
        if not n or local(n) or n.lower().endswith(OFFICIAL) or n.lower().endswith("@lanes-plugin"):
            return None
        repo = github(n)
        if repo and (repo.lower() == "tefmeister/lanes-plugin" or repo.split("/")[0].lower() == owner()
                     or li.yes("git:" + repo)):
            return None
        if "@" in n and not repo:
            return None                 # from a marketplace that was added, and so judged, before
        return n, "github:" + repo if repo else ""
    if not names or all(local(n) for n in names):
        return None                     # npm install with nothing named: the project's own lock file
    n = names[0]
    return None if li.yes("%s:%s" % (kind, n)) else (n, "")


def looks_only(kind, whole, args):
    """does this command only look? Never when it runs what it fetches: there a flag behind the name is the tool's own"""
    if RUNS_IT.search(whole[:len(whole) - len(args)]):
        return False                    # `uvx --help` names nothing, so problem() lets it go on
    if HELP.search(args):
        return True
    return bool(DRY.search(args)) and (kind == "npm" or (kind == "pip" and bool(NO_SETUP_CODE.search(args))))


def judge(cmd):
    """(refusal, advice) for one command"""
    text = HERE_STRING.sub(" ", QUOTED_BODY.sub(" ", cmd))
    if OVERRIDE.search(text) and "tests" not in text:
        return "Lanes: this command would swap the list or the answers of the download checks. That is for the tests only.", ""
    if PIPED.search(text):
        return ("Lanes: this runs a download straight from the internet, so nobody can check it first. Download it to a "
                "file, look at it (safe_get.py look file:<path>), read it, tell the person what it does, and run it only "
                "on their yes."), ""
    if OWN_UPDATE.search(text):
        return ("Lanes: update Lanes through its own updater, which first checks that the new version carries its maker's "
                "signature: python \"%s\" start --wait --skill, then the same with `status`."
                % os.path.join(TOOLS, "auto_update.py").replace("\\", "/")), ""
    found = []
    for kind, rx in RULES:
        found += [(kind, m.group(m.lastindex)) for m in rx.finditer(text)
                  if not looks_only(kind, m.group(0), m.group(m.lastindex))]
    found += [("tool" if m.group(1).lower() == "uvx" else "npm", m.group(2)) for m in MCP.finditer(text)]
    if not found:
        return "", ""
    tool = os.path.join(TOOLS, "safe_get.py").replace("\\", "/")
    try:
        li = List()
    except Exception as e:  # noqa: BLE001 - an install, and the checks do not work: this is the moment to stop
        return ("Lanes: an install was stopped because the list of tried downloads cannot be read (%s). Run "
                "python \"%s\" lint and tell the person." % (e.__class__.__name__, tool)), ""
    for kind, args in found:
        p = problem(kind, args, li)
        if not p:
            continue
        what, how = p
        text = "Lanes download check: %s is not on our list of tried downloads, so it does not go in by itself." % what
        if "listed version" in what:
            text = "Lanes download check: %s. Name that version, or ask the person first about another one." % what
        if how:
            text += (" Look first (installs nothing): python \"%s\" look \"%s\". Then tell the person in plain words what "
                     "it is, why it is needed and what the look said, and ask. Their yes: the `allow` line it prints, "
                     "with their own words; then run your command again." % (tool, how))
        elif "listed version" not in what:
            text += (" Tell the person what it is and why, and ask. Their yes: python \"%s\" allow \"%s:%s\" --quote "
                     "\"<their words>\"." % (tool, kind, what))
        return text + " Nobody there to ask: do without it, and say at the end that it waits for their yes.", ""
    return "", ""


def main():
    raw = sys.stdin.read()
    cmd = (json.loads(raw or "{}").get("tool_input") or {}).get("command") or ""
    if not re.search(r"clone|install|upgrade|\badd\b|\bi\b|uvx|npx|pipx|bunx|uv\s+tool|\bpip|curl|wget|iwr|irm|Invoke-|iex|update|LANES_",
                     cmd, re.I):
        return 0
    refusal, _ = judge(cmd)
    if not refusal:
        return 0
    import features
    if not features.is_on("safe_downloads"):
        return 0
    sys.stderr.write(refusal + "\n")
    return 2


if __name__ == "__main__":
    try:
        code = main()
    except Exception:  # noqa: BLE001 - never fail closed on its own errors
        code = 0
    sys.exit(code)
