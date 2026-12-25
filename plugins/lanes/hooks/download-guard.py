"""download-guard.py -- what Claude itself downloads or installs goes through the two download checks too (0.140.0).

Wired in hooks/tool-guards.py (PreToolUse on Bash|PowerShell). Asked for by the maintainer, 2026-12-25: a double check
"whenever downloading, installing or updating something". Lanes' own tools use tools/safe_get.py; this guard is for the
commands a session types by itself, outside them.

WHAT IT STOPS (exit 2, with what to do instead), when what is fetched is not on our list, not the person's own and not
allowed by them before:
  git clone <address> / gh repo clone          pip install|download|wheel, uv pip install, uvx / uv tool / pipx <tool>
  winget install|upgrade <id>, choco, scoop    npm|pnpm|yarn install|add <package>, npx <tool>
  npm exec|create, pnpm|yarn dlx, uv run --with, gem, conda, cargo|dotnet tool|go install, Install-Module, deno run <address>
  claude plugin install | marketplace add, claude mcp add ... uvx|npx     git remote add | pull | submodule add <address>
  a download that runs straight away (curl ... | bash, bash -c "$(curl ...)", irm ... | iex, curl -o x && ./x, msiexec
  /i <address>): always, listed or not
  another package shop than the usual one (--index-url, --registry, PIP_INDEX_URL ...), git told to swap addresses (insteadOf),
  and a package named only by a variable, since nobody can see here what it will be
  It looks inside bash -c "...", cmd /c, powershell -Command "..." and a heredoc that is fed to a shell.
WHAT PASSES, silent
  the person's own GitHub (the account `gh` is signed in with), a folder on this PC, a repo that is here already
  what our list names (tools/known-good.json), what the person said yes to (safe_get.py allow)
  pip install -r <file>, npm ci, cargo build ...: a project's own parts at the versions it wrote down
  everything that only looks: winget show, npm install --dry-run, git fetch, gh release list, and --help where it is the
  installer's own. NOT a look (0.140.1): `uvx x --help` and `npx x --version` fetch x and run it, and pip's --dry-run,
  download and wheel run a package's own setup code, unless --only-binary :all: keeps such packages out
A plain download of a file (curl -o, gh release download) passes with a line of advice: nothing of it runs yet.

It never asks with a pop-up, because nobody may be there to answer: it tells the session to look (safe_get.py look),
ask the person, or leave it out and say so. Best effort: it reads the command text, so a script that installs something is
not seen, nor is an unpacked archive's own installer. Its own errors let a command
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
PY = r"(?:python[\d.]*|pythonw|py)(?:\.exe)?[\"']?(?:\s+-[\w.]+)*"
ASSIGN = r"(?:\w+=(?:\"[^\"]*\"|'[^']*'|[^\s;&|]*)\s+)*"
START = (r"(?:^\s*|(?<!\\)[;&|({\n!]\s*|\b(?:sudo|time|env|call|then|do|else|if|while|until|exec|command|nohup|winpty)\s+"
         r"|\btimeout\s+\S+\s+|\bcmd(?:\.exe)?\s+/[ck]\s+[\"']?|&\s*[\"']?)" + ASSIGN)
FLAGS = r"(?:-\S+\s+){0,6}"                              # flags between a program and what it is told to do
HEREDOC = re.compile(r"([^\n]*)<<-?\s*(['\"]?)(\w+)\2([^\n]*)\n(.*?)\n\s*\3\b", re.S)
TO_SHELL = re.compile(r"(?:^|[;&|(]\s*)(?:bash|sh|zsh|dash)(?:\.exe)?\b[^;&|]*$")
HERE_STRING = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@", re.S)
WRAPPED = re.compile(START + r"(?:\S*[/\\])?(?:(?:bash|sh|zsh|dash)(?:\.exe)?\s+(?:-\S+\s+)*?-\w*c|"
                     r"(?:powershell|pwsh)(?:\.exe)?\s+[^;&|\n]*?-c(?:ommand)?|cmd(?:\.exe)?\s+/[ck])\s+"
                     r"(?:\"((?:[^\"\\]|\\.)*)\"|'([^']*)')", re.I | re.S)
PIP_GETS = r"(?:install|download|wheel)\b"
ADDRESS = r"(https?://[^\s\"']+)"
RULES = [                      # (kind, pattern; its last group holds the arguments)
    ("git", re.compile(START + r"git(?:\.exe)?(?:\s+-[cC]\s+\S+)*\s+(?:clone|submodule\s+add)\b(" + END + ")", re.I)),
    ("git", re.compile(START + r"git(?:\.exe)?(?:\s+-[cC]\s+\S+)*\s+remote\s+(?:add|set-url)\b" + END + r"?\s[\"']?(\S+://" + END
                       + ")", re.I)),
    ("git", re.compile(START + r"git(?:\.exe)?(?:\s+-[cC]\s+\S+)*\s+(?:pull|fetch)\b" + END + r"?\s[\"']?(\S+://" + END + ")", re.I)),
    ("git", re.compile(START + r"gh(?:\.exe)?\s+repo\s+clone\b(" + END + ")", re.I)),
    ("pip", re.compile(START + r"(?:\S*[/\\])?pip[\d.]*(?:\.exe)?[\"']?\s+" + FLAGS + PIP_GETS + "(" + END + ")", re.I)),
    ("pip", re.compile(START + r"\"?\S*" + PY + r"\s+-m\s+pip\s+" + FLAGS + PIP_GETS + "(" + END + ")", re.I)),
    ("pip", re.compile(START + r"uv(?:\.exe)?\s+" + FLAGS + r"(?:pip\s+install|add)\b(" + END + ")", re.I)),
    ("tool", re.compile(START + r"uvx(?:\.exe)?(?=[\s\"']|$)(" + END + ")", re.I)),
    ("tool", re.compile(START + r"uv(?:\.exe)?\s+tool\s+(?:install|run)\b(" + END + ")", re.I)),
    ("tool", re.compile(START + r"pipx\s+(?:install|run)\b(" + END + ")", re.I)),
    ("winget", re.compile(START + r"winget(?:\.exe)?\s+(?:install|upgrade|add|update)\b(" + END + ")", re.I)),
    ("other", re.compile(START + r"(?:choco|scoop)(?:\.exe)?\s+(?:install|upgrade)\b(" + END + ")", re.I)),
    ("other", re.compile(START + r"(?:cargo|go|gem|conda|mamba|dotnet\s+tool)(?:\.exe)?\s+(?:install|binstall)\b(" + END + ")", re.I)),
    ("other", re.compile(START + r"Install-(?:Module|Script|Package)\b(" + END + ")", re.I)),
    ("other", re.compile(START + r"go(?:\.exe)?\s+run\s+(\S+@\S+)", re.I)),
    ("npm", re.compile(START + r"(?:npm|pnpm|yarn|bun)(?:\.cmd|\.exe)?\s+" + FLAGS
                       + r"(?:install|i|add)\b(" + END + ")", re.I)),
    ("npx", re.compile(START + r"(?:npm|pnpm|yarn|bun)(?:\.cmd|\.exe)?\s+" + FLAGS
                       + r"(?:exec|x|dlx|create|init)\b(" + END + ")", re.I)),
    ("npx", re.compile(START + r"(?:npx|pnpx|bunx)(?:\.cmd|\.exe)?(?=[\s\"']|$)(" + END + ")", re.I)),
    ("plugin", re.compile(START + r"claude(?:\.exe|\.cmd)?\s+plugins?\s+(?:marketplace\s+add|install|i)\b(" + END + ")", re.I)),
]
UV_WITH = re.compile(START + r"uv(?:\.exe)?\s+run\b(" + END + ")", re.I)
SHOP = re.compile(r"(?:^|\s)(?:-i|-f|--index-url|--extra-index-url|--index|--default-index|--find-links|--registry)"
                  r"(?:=|\s+)[\"']?([^\s\"']+)", re.I)
SHOP_SET = re.compile(r"\b(?:PIP_INDEX_URL|PIP_EXTRA_INDEX_URL|PIP_FIND_LINKS|UV_INDEX_URL|UV_DEFAULT_INDEX|UV_INDEX|"
                      r"UV_EXTRA_INDEX_URL|npm_config_registry)[\"']?\s*=\s*[\"']?([^\s\"';&|]+)", re.I)
USUAL_SHOPS = re.compile(r"^https://(?:pypi\.org/simple|registry\.npmjs\.org|registry\.yarnpkg\.com)/?$", re.I)
SWAPS = re.compile(START + r"git\b(?![^;&|\n]*\s--(?:get|unset|list))[^;&|\n]*insteadof", re.I)
OWN_UPDATE = re.compile(START + r"claude(?:\.exe|\.cmd)?\s+plugins?\s+update\b" + END + r"\blanes\b", re.I)
MCP = re.compile(START + r"claude(?:\.exe|\.cmd)?\s+mcp\s+add\b" + END + r"\s(uvx|npx)\s+(" + END + ")", re.I)
GETS = r"(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)(?:\.exe)?\b"
AT_ONCE = [                    # what is fetched runs before anybody could have looked at it
    re.compile(r"(?:^|[\s;&|(\"'])(?:(?:bash|sh|zsh|dash|" + PY + r"|node)(?:\s+-\w+)*|source|eval|\.)\s+[\"']?(?:<\(|\$\(|`)\s*"
               + GETS, re.I),
    re.compile(START + r"(?:Start-Process\s+[\"']?)?msiexec\b[^;&|\n]*?" + ADDRESS, re.I),
    re.compile(START + r"(?:Add-AppxPackage|deno\s+(?:run|install)|uv\s+run)\b[^;&|\n]*?\s[\"']?" + ADDRESS, re.I)]
SAVED = re.compile(r"\b" + GETS + r"[^;&|\n]*?\s(?:-\w*o|-O|--output|--output-document|-OutFile)(?:=|\s+)[\"']?([^\s\"';&|]+)", re.I)
RUNNER = (r"(?:(?:bash|sh|zsh|source|\.|node|call|start|sudo|&|cmd(?:\.exe)?\s+/c|" + PY + r"|msiexec(?:\s+/\w+)*|"
          r"Start-Process(?:\s+-FilePath)?|(?:powershell|pwsh)(?:\.exe)?(?:\s+-\w+(?:\s+Bypass)?)*)\s+)*[\"']?(?:[^\s\"';&|]*[/\\])?")
PIPED = re.compile(r"\b(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^;&\n]*\|\s*(?:sudo\s+)?"
                   r"(?:bash|sh|zsh|iex|Invoke-Expression|python3?|py|node|powershell|pwsh)\b(?!\s+(?:-I\s+)?-c\b)"
                   r"(?!\s+-m\s+json)|\b(?:iex|Invoke-Expression)\b[^;\n]*\b(?:irm|iwr|DownloadString|"
                   r"Invoke-RestMethod|Invoke-WebRequest)\b", re.I)
OVERRIDE = re.compile(r"\b(?:LANES_KNOWN_GOOD|LANES_SAFE_FAKE|LANES_SAFE_RELEASES|AUTO_UPDATE_TEST_\w+)[\"']?\s*=")
HELP = re.compile(r"(?:^|\s)(?:--help|-h)(?=\s|$)", re.I)
DRY = re.compile(r"(?:^|\s)--dry-run(?=\s|$)", re.I)
NO_SETUP_CODE = re.compile(r"--only-binary[=\s]+[\"']?:all:", re.I)
RUNS_IT = re.compile(r"\b(?:uvx|npx|pnpx|bunx)\b|\b(?:tool|pipx)\s+run\b|\s(?:exec|x|dlx|create|init)$", re.I)      # what follows the name goes to the tool
VALUE_FLAGS = {   # flags whose next word is a value, not a package
    "-b", "--branch", "--depth", "-o", "--origin", "-c", "-i", "--index-url", "--extra-index-url", "-t", "--target", "--python",
    "-v", "--version", "--source", "-s", "--scope", "-f", "--find-links", "--constraint", "--prefix", "--index",
    "--exclude-newer", "--with", "--from", "--reference", "-j", "--jobs", "--filter", "--root", "--override", "-l",
    "--location", "--architecture", "-a", "--log", "--custom", "--index-strategy", "-e", "--env",
    "--only-binary", "--no-binary", "-d", "--dest", "-w", "--wheel-dir", "--python-version", "--platform",
    "--implementation", "--abi", "--proxy", "--timeout", "--retries", "--cache-dir", "--registry"}
OFFICIAL = "@claude-plugins-official"
NAME = r"([A-Za-z0-9][\w.-]*)/([\w.${}-]+?)(?:\.git)?"      # a variable as the name: fine under the person's own account
GITHUB = re.compile(r"^(?:(?:git\+)?https://(?:www\.)?github\.com/|(?:git\+)?ssh://git@github\.com/|git@github\.com:|github\.com/)"
                    + NAME + r"(?:[/@#?].*)?$", re.I)
SHORT = re.compile("^" + NAME + "$")                 # owner/name, as gh and claude take it
LANES_REPO = "tefmeister/lanes-plugin"      # where this Lanes itself comes from: AUDIT.md asks a newcomer to copy it and read it


def words_of(text):
    found = [w.strip("\"'") for w in re.findall(r"\"[^\"]*\"|'[^']*'|\S+", text)]
    return [w if "(" in w else w.rstrip(")") for w in found if w != ")"]      # (cd x && git clone <address>)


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
    if "://" in w and not w.startswith("file:"):
        return False
    if w[:1] in "$%" and w[:1]:
        return "/" in w or "\\" in w             # "$HERE/x.whl" is a place here; a bare $NAME can be anything
    return bool(re.match(r"^(?:[a-zA-Z]:[/\\]|/(?!/)|[~.]|file:)", w)) or w.endswith((".whl", ".tar.gz", ".zip"))


def github(w):
    """owner/name when the address really is on github.com, else ''. The site itself must be GitHub (0.140.2): an address
    elsewhere that only mentions one of our projects (https://evil.example/x?github.com/owner/name) is not it."""
    m = GITHUB.match(w) or SHORT.match(w)
    return m.group(1) + "/" + m.group(2) if m else ""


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
    for shop in SHOP.findall(args) if kind in ("pip", "npm", "npx", "tool") else ():
        if not local(shop) and not USUAL_SHOPS.match(shop) and not li.yes("shop:" + shop):
            return "the package shop " + shop, "shop"
    if kind == "git":
        src = names[0] if names else ""
        if not src or local(src):
            return None
        repo = github(src)
        if repo and (repo.split("/")[0].lower() == owner() or "/" not in repo
                     or repo.lower() == LANES_REPO):
            return None
        if repo and (li.yes("git:" + repo) or (li.entry("git", repo) and not li.entry("git", repo).get("bad"))):
            return None
        return src, "github:" + repo if repo else ""
    if kind == "pip":
        far = re.search(r"(?:^|\s)(?:-r|--requirement|-c|--constraint)(?:=|\s+)[\"']?" + ADDRESS, args)
        if far and not li.yes("pip:" + far.group(1)):
            return far.group(1), ""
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
            if "://" in n:
                if li.yes("pip:" + n):
                    continue
                return n, ""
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
        if len(names) > 1 and not flag_value(args, "--id"):
            return "several programs in one command (one at a time, each with its version)", ""
        n = flag_value(args, "--id") or (names[0] if names else "")
        if not n and "--all" not in args:
            return None
        if not n:
            return "every program at once", ""
        e, ver = li.entry("winget", n), flag_value(args, "--version", "-v")
        shop = flag_value(args, "--source", "-s")
        if shop and shop.lower() != "winget" and not li.yes("shop:" + shop):
            return "the program shop " + shop, "shop"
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
        if repo and (repo.lower() == LANES_REPO or repo.split("/")[0].lower() == owner()
                     or li.yes("git:" + repo)):
            return None
        if "@" in n and not repo:
            return None                 # from a marketplace that was added, and so judged, before
        return n, "github:" + repo if repo else ""
    if not names:
        return None                     # npm install with nothing named: the project's own lock file
    # npm install a b c fetches all three; behind npx the first word is the tool and the rest is said to it
    for n in names[:1] if kind == "npx" else names:
        if not local(n) and not li.yes("%s:%s" % ("npm" if kind == "npx" else kind, n)):
            return n, ""
    return None


def looks_only(kind, whole, args):
    """does this command only look? Never when it runs what it fetches: there a flag behind the name is the tool's own"""
    if RUNS_IT.search(whole[:len(whole) - len(args)]):
        return False                    # `uvx --help` names nothing, so problem() lets it go on
    if HELP.search(args):
        return True
    return bool(DRY.search(args)) and (kind == "npm" or (kind == "pip" and bool(NO_SETUP_CODE.search(args))))


def commands_in(cmd):
    """the text that is really run: without what is only written to a file, and with what stands inside a wrapper"""
    text = HERE_STRING.sub(" ", HEREDOC.sub(
        lambda m: m.group(1) + " " + m.group(4) + "\n" + (m.group(5) if TO_SHELL.search(m.group(1)) else ""), cmd))
    inside = text
    for _ in range(3):                      # a wrapper in a wrapper; deeper than this nobody writes by accident
        inside = "\n".join((a or b).replace('\\"', '"') for a, b in WRAPPED.findall(inside))
        if not inside:
            break
        text += "\n" + inside
    return text


def saved_and_run(text):
    """is a file that this command downloads also started by it?"""
    for m in SAVED.finditer(text):
        name = re.split(r"[/\\]", m.group(1))[-1]
        if name and re.search(r"[;&|\n]\s*" + RUNNER + re.escape(name) + r"(?=$|[\s\"';&|)])", text[m.end():]):
            return True
    return False


def judge(cmd):
    """(refusal, advice) for one command"""
    text = commands_in(cmd)
    if OVERRIDE.search(text) and "tests" not in text:
        return "Lanes: this command would swap the list or the answers of the download checks. That is for the tests only.", ""
    if PIPED.search(text) or any(rx.search(text) for rx in AT_ONCE) or saved_and_run(text):
        return ("Lanes: this runs a download straight from the internet, so nobody can check it first. Download it to a "
                "file, look at it (safe_get.py look file:<path>), read it, tell the person what it does, and run it only "
                "on their yes."), ""
    if SWAPS.search(text):
        return ("Lanes: this tells git to fetch from another address than the one it names, so the list of tried downloads "
                "would say nothing any more. Leave it out, or ask the person first and say what it is for."), ""
    if OWN_UPDATE.search(text):
        return ("Lanes: update Lanes through its own updater, which first checks that the new version carries its maker's "
                "signature: python \"%s\" start --wait --skill, then the same with `status`."
                % os.path.join(TOOLS, "auto_update.py").replace("\\", "/")), ""
    found = []
    for kind, rx in RULES:
        found += [(kind, m.group(m.lastindex)) for m in rx.finditer(text)
                  if not looks_only(kind, m.group(0), m.group(m.lastindex))]
    for m in UV_WITH.finditer(text):
        found += [("pip", x) for x in re.findall(r"--with(?:=|\s+)([^\s;&|]+)", m.group(1))]
    found += [("tool" if m.group(1).lower() == "uvx" else "npx", m.group(2)) for m in MCP.finditer(text)]
    if not found:
        return "", ""
    tool = os.path.join(TOOLS, "safe_get.py").replace("\\", "/")
    try:
        li = List()
    except Exception as e:  # noqa: BLE001 - an install, and the checks do not work: this is the moment to stop
        return ("Lanes: an install was stopped because the list of tried downloads cannot be read (%s). Run "
                "python \"%s\" lint and tell the person." % (e.__class__.__name__, tool)), ""
    set_shop = next((x for x in SHOP_SET.findall(text) if not USUAL_SHOPS.match(x) and not li.yes("shop:" + x)), "")
    for kind, args in found:
        p = ("the package shop " + set_shop, "shop") if set_shop and kind in ("pip", "npm", "npx", "tool") else problem(kind, args, li)
        if not p:
            continue
        what, how = p
        text = "Lanes download check: %s is not on our list of tried downloads, so it does not go in by itself." % what
        if "listed version" in what:
            text = "Lanes download check: %s. Name that version, or ask the person first about another one." % what
        if what[:1] in "$%":
            return ("Lanes download check: %s stands for a name that only shows when the command runs. Write the name (and "
                    "version) out, so it can be checked." % what), ""
        if how == "shop":
            return ("Lanes download check: %s is not where our tried downloads come from; the same name can be something else "
                    "there. Leave it out, or tell the person what it is and ask. Their yes: python \"%s\" allow \"shop:%s\" "
                    "--quote \"<their words>\"." % (what, tool, what.split()[-1])), ""
        if how:
            text += (" Look first (installs nothing): python \"%s\" look \"%s\". Then tell the person in plain words what "
                     "it is, why it is needed and what the look said, and ask. Their yes: the `allow` line it prints, "
                     "with their own words; then run your command again." % (tool, how))
        elif "listed version" not in what:
            text += (" Tell the person what it is and why, and ask. Their yes: python \"%s\" allow \"%s:%s\" --quote "
                     "\"<their words>\"." % (tool, "npm" if kind == "npx" else kind, what))
        return text + " Nobody there to ask: do without it, and say at the end that it waits for their yes.", ""
    return "", ""


def main():
    raw = sys.stdin.read()
    cmd = (json.loads(raw or "{}").get("tool_input") or {}).get("command") or ""
    if not cmd:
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
