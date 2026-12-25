"""blank_secrets.py - take passwords, keys and sign-in tokens out of a text before Lanes keeps a copy of it (F-625).

Three places in Lanes keep copies of things that can hold one: a session summary (session-log.py; its folder is often a
private GitHub repo), a game's logs, settings files and start line (the collector and Gold Digger's shelves, which sit
in a synced folder when `transfer` is set), and the list of connectors a window is opened with (connectors.py). The
first two pass through here; the third takes its file away again once the window has read it.

    blank(text)          the text with every secret written as [blanked]
    blank_file(path)     the same for a text file, in place; how many places were blanked (0 = the file is untouched)

What counts: the well-known shapes (GitHub, OpenAI, Google, Amazon, Slack, Hugging Face and Meshy keys, sign-in tokens,
private key blocks, a name:password in a web address, a Discord hook), and a value given to something NAMED password,
token, secret, api key and the like. Game logs are full of words like "token" and "key" that are no secret at all, and
those logs are evidence: such a word only counts when its value looks like one (8 characters or more with a digit in it,
or 20 and more), never a plain number or a memory address. A plain `pass =` is no password: tests and renderers say it.
Nothing here is a promise that a text is clean: a secret with no telling name and no known shape is not recognised.
"""
import os
import re

GONE = "[blanked]"
FILE_MAX = 64 * 1024 * 1024            # the collector's own cap for one log is 50 MB

# the shapes: a match is a secret whatever stands around it
SHAPES = re.compile(
    r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}|\bglpat-[\w-]{16,}|\bsk-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b"
    r"|\bAIza[0-9A-Za-z_-]{35}|\bxox[abeprs]-[\w-]{10,}|\bhf_[A-Za-z0-9]{30,}|\bmsy_[A-Za-z0-9]{20,}"
    r"|\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}")
BEARER = re.compile(r"\b((?:Bearer|Basic)\s{1,3})([A-Za-z0-9._~+/=-]{16,})", re.I)
WEB = re.compile(r"(://[^\s/:@\"']{1,80}:)([^\s/@\"']{1,200})(?=@)")
HOOK = re.compile(r"(discord(?:app)?\.com/api/webhooks/\d{1,25}/)([\w-]{20,})", re.I)
KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.{1,20000}?-----END [A-Z ]{0,30}PRIVATE KEY-----", re.S)

# the names: STRONG = whatever stands behind it is the secret; LOOSE = only when the value looks like one
STRONG = r"(?:password|passwd|passphrase|pwd)"
LOOSE = (r"(?:(?:auth|access|refresh|session|login|bearer|id)?[_-]?token(?:value)?|(?:client|app|shared)?[_-]?secret"
         r"|(?:api|access|private|secret|auth|encryption)[_-]?key|authorization|credentials?|session[_-]?id|ticket)")
VALUE = r"""(?:(?P<q>\\*["'`])(?P<in>.{1,400}?)(?P=q)|(?P<bare>[^\s"'`\\,;}&<>]{1,400}))"""
GIVEN = r"""(?![A-Za-z])[\w.-]{0,30}(?:\\*["'`])?\s{0,4}[:=]\s{0,4}"""
STRONG_FIELD = re.compile("(?P<head>" + STRONG + GIVEN + ")" + VALUE, re.I)
LOOSE_FIELD = re.compile("(?P<head>" + LOOSE + GIVEN + ")" + VALUE, re.I)
# a start line: --password hunter2, -token abc...
SWITCH = re.compile(r"(?P<head>(?:^|\s)(?:--?|/)[\w-]{0,30}(?:" + STRONG + "|" + LOOSE + r")\s{1,3})(?![-/])" + VALUE, re.I)
# said in a sentence: the password is `abc`, my token was x1y2z3
SAID = re.compile(r"(?P<head>\b(?:password|passphrase|passcode|pin code|token|api key|secret key)\s{1,3}(?:is|was|=|:)\s{1,3})"
                  + VALUE, re.I)
NOT_ONE = re.compile(r"(?:none|null|nil|true|false|yes|no|on|off|empty|unset|required|missing|optional|hidden|redacted|wrong|"
                     r"invalid|\*+|x+|\.+|\?+|-+|\$.*|%.*%|\{.*\}?|\[.*|\(.*)[.!?)]*$", re.I)
NUMBER = re.compile(r"[-+]?(?:0x[0-9a-f_]+|[\d_.:]+)h?$", re.I)
HINT = re.compile(r"passw|passp|passc|pwd|pin code|token|secret|key|authori|credent|session.?id|ticket|bearer|basic|gh[pousr]_|github_pat|glpat|"
                  r"sk-|akia|aiza|xox|hf_|msy_|eyj|://|webhooks")


def _looks_like_one(value):
    v = value.strip()
    return not NUMBER.match(v) and ((len(v) >= 8 and any(c.isdigit() for c in v) and any(c.isalpha() for c in v))
                                    or len(v) >= 20) and not re.search(r"\s", v)


def _put(m, value):
    q = m.group("q") or ""
    tail = "" if q else value[len(value.rstrip(".)")):]            # the sentence's own full stop stays
    return m.group("head") + q + GONE + q + tail


def _strong(m):
    value = m.group("in") or m.group("bare")
    if NOT_ONE.match(value) or (m.group("head").lower().startswith("pwd") and re.match(r"(?:[A-Za-z]:|[~/\\])", value)):
        return m.group(0)                                          # PWD=/c/games is a folder
    return _put(m, value)


def _loose(m):
    value = m.group("in") or m.group("bare")
    return m.group(0) if NOT_ONE.match(value) or not _looks_like_one(value) else _put(m, value)


def _said(m):
    value = m.group("in") or m.group("bare")
    if NOT_ONE.match(value) or (not m.group("q") and not re.search(r"[\d!@#$%^&*]", value)):
        return m.group(0)                                          # "the password is typed at each release"
    return _put(m, value)


def _line(s):
    s = SHAPES.sub(GONE, s)
    s = BEARER.sub(lambda m: m.group(1) + GONE, s)
    s = WEB.sub(lambda m: m.group(1) + GONE, s)
    s = HOOK.sub(lambda m: m.group(1) + GONE, s)
    s = SAID.sub(_said, s)
    s = STRONG_FIELD.sub(_strong, s)
    s = SWITCH.sub(lambda m: (_strong if re.search(STRONG, m.group("head"), re.I) else _loose)(m), s)
    return LOOSE_FIELD.sub(_loose, s)


def blank(text):
    """the text with its secrets blanked; line ends and everything else stay as they are"""
    if not text:
        return text
    if "PRIVATE KEY-----" in text:
        text = KEY_BLOCK.sub(GONE, text)
    low = text.lower()
    if not HINT.search(low):
        return text
    if len(low) != len(text):                                      # a letter whose small form is longer: no shortcuts
        return "".join(_line(x) for x in text.splitlines(True))
    out, done, at = [], 0, 0
    while True:                                                    # only the lines that hold one of the words are read
        m = HINT.search(low, at)
        if not m:
            break
        start = text.rfind("\n", done, m.start()) + 1 or done
        end = text.find("\n", m.start())
        end = len(text) if end < 0 else end + 1
        out.append(text[done:start])
        out.append(_line(text[start:end]))
        done = at = end
    out.append(text[done:])
    return "".join(out)


def blank_file(path):
    """How many places were blanked in this text file (0 = untouched, None = not a text, too big, or not readable)."""
    try:
        if os.path.getsize(path) > FILE_MAX:
            return None
        with open(path, "rb") as f:
            raw = f.read()
        code = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
        if code == "utf-8" and b"\0" in raw[:4096]:
            return None
        text = raw.decode(code, "strict" if code == "utf-16" else "surrogateescape")
        new = blank(text)
        if new == text:
            return 0
        st = os.stat(path)
        with open(path, "wb") as f:
            f.write(new.encode(code, "strict" if code == "utf-16" else "surrogateescape"))
        os.utime(path, (st.st_atime, st.st_mtime))
        return max(1, new.count(GONE) - text.count(GONE))
    except (OSError, UnicodeError):
        return None
