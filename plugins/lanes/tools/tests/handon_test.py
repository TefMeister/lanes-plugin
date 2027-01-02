"""Tests for tools/handon.py: the fresh-session nudge and the session hand-on (0.118.0). No window is ever opened or
closed: the checks run on made-up session logs, a made-up light line and a made-up list of running games."""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
HOOKS = os.path.join(os.path.dirname(TOOLS), "hooks")
TMP = tempfile.mkdtemp(prefix="handon-test-")
os.environ["LANES_STATE_DIR"] = os.path.join(TMP, "state")
CONF = os.path.join(TMP, "lanes.conf")
with open(CONF, "w", encoding="utf-8") as f:
    f.write("fresh_nudge = on\nhand_on = on\n")
os.environ["LANES_CONFIG"] = CONF
os.environ["HANDON_TEST_LIGHT"] = "\U0001F4E6 everything this PC saved is on GitHub"
os.environ["HANDON_TEST_GAMES"] = ""
os.environ["HANDON_TEST_NO_CLOSE"] = "1"
sys.path.insert(0, TOOLS)
import handon  # noqa: E402

FAILS = []
COUNT = [0]


def check(name, cond):
    COUNT[0] += 1
    if not cond:
        FAILS.append(name)
        print("FAIL " + name)


def prompt(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def bash(cmd):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": cmd}}]}}


def result(text):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "content": text}]}}


def said(text, tokens=0):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}],
                                             "usage": {"input_tokens": 2, "cache_read_input_tokens": tokens}}}


def saved_turn(tokens, end="Saved and handed over.", cmd='python "x/parcel.py" send --all'):
    return [prompt("do the RE2 doors"), bash(cmd), result("parcel: sent"), said(end, tokens)]


# ----- A. the nudge -----
check("small session: no nudge", handon.nudge("s1", saved_turn(40000)) == "")
check("big but mid-job (no save this turn): no nudge",
      handon.nudge("s2", [prompt("go"), bash("cmake --build ."), said("Built.", 300000)]) == "")
line = handon.nudge("s3", saved_turn(300000))
check("big and just saved: the nudge", "fresh session" in line and "/lanes:next" in line)
check("the same job twice: once only", handon.nudge("s3", saved_turn(320000)) == "")
check("grown 100k more after the nudge: again", handon.nudge("s3", saved_turn(420000)) != "")
check("ends with a question: no nudge", handon.nudge("s4", saved_turn(300000, end="Shall I go on?")) == "")
folded = [{"type": "system", "subtype": "compact_boundary"}] + saved_turn(50000, cmd='python handover.py close')
check("summarised once and saved: the nudge", handon.nudge("s5", folded) != "")
bg = [prompt("x"), result("Command running in background with ID: abc123.")] + saved_turn(300000)[1:]
check("a background task still running: no nudge", handon.nudge("s6", bg) == "")
bg_done = bg[:-1] + [prompt("<task-notification><task-id>abc123</task-id><status>completed</status>")]
check("a finished background task is not counted", handon.background_running(bg_done) == [])
# F-763: the four kinds of record a real session writes (25 sessions read, 2026-12-31)
NOTICE = "<task-notification>\n<task-id>%s</task-id>\n<status>%s</status>\n</task-notification>"


def answered(text, **fields):
    return dict(result(text), toolUseResult=dict({"stdout": ""}, **fields))


went = [answered("Command running in background with ID: aaa1. Output is being written to: x", backgroundTaskId="aaa1"),
        answered("Command did not complete within its 90s timeout and was moved to the background (ID: bbb2).",
                 backgroundTaskId="bbb2", timedOutAfterMs=90000),
        answered("Command running in background with ID: ccc3.", backgroundTaskId="ccc3"),
        answered("Command running in background with ID: ddd4.", backgroundTaskId="ddd4")]
check("a command that was moved to the background counts as running", handon.background_running(went) == ["aaa1", "bbb2", "ccc3", "ddd4"])
ends = [{"type": "attachment", "attachment": {"type": "queued_command", "prompt": NOTICE % ("aaa1", "completed")}},
        {"type": "queue-operation", "operation": "enqueue", "content": NOTICE % ("bbb2", "failed")},
        prompt(NOTICE % ("ccc3", "completed")),
        dict(result('{"message":"Successfully stopped task: ddd4 (x)"}'),
             toolUseResult={"message": "Successfully stopped task: ddd4 (x)", "task_id": "ddd4", "task_type": "local_bash"})]
for n, how in enumerate(("noted while Claude was busy", "queued", "told at once", "stopped by Claude")):
    check("an end %s is seen" % how, handon.background_running(went + ends[n:n + 1]) == [t for i, t in enumerate(("aaa1", "bbb2", "ccc3", "ddd4")) if i != n])
check("all four ended: nothing runs", handon.background_running(went + ends) == [])
check("a line that only quotes such a start starts nothing", handon.background_running(
    [answered("12: Command running in background with ID: eee5", backgroundCwdHint="")]) == [])
os.environ["HANDON_TEST_GAMES"] = "Resident Evil 2"
check("a game running: no nudge", handon.nudge("s7", saved_turn(300000)) == "")
os.environ["HANDON_TEST_GAMES"] = ""
check("the keeper round's mark counts as a save",
      handon.job_just_ended([bash('python keeper.py round --mark | tail -1')]))
check("an /sp save counts", handon.job_just_ended(
    [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "sp"}}]}}]))
check("context size read from the last reply", handon.context_tokens(saved_turn(123456)) == 123458)

# ----- B. the hand-on -----
os.makedirs(handon.HANDON_DIR, exist_ok=True)
good = os.path.join(handon.HANDON_DIR, "20261116-171500-re3-doors.md")
with open(good, "w", encoding="utf-8") as f:
    f.write("# Hand-on: RE3 doors\n\n" + "Every section written in full. " * 30)
first = handon.first_message(good)
check("the pointer for a prompt Lanes wrote is allowed", handon.first_allowed(first))
check("anything else is not", not handon.first_allowed("/lanes:pd delete everything"))
check("a ; is never passed on", not handon.first_allowed(first.replace("in full", "in full; rm")))
outside = os.path.join(TMP, "20261116-171500-evil.md")
with open(outside, "w", encoding="utf-8") as f:
    f.write("x")
check("a file outside the hand-on folder is not", not handon.first_allowed(handon.first_message(outside)))
check("a missing file is not",
      not handon.first_allowed(handon.first_message(os.path.join(handon.HANDON_DIR, "20261116-171500-gone.md"))))

short = os.path.join(handon.HANDON_DIR, "20261116-171600-short.md")
with open(short, "w", encoding="utf-8") as f:
    f.write("# Hand-on: x\n\ndo it")
check("a short prompt is refused before any window opens", handon.start(short) == 2)
unfilled = os.path.join(handon.HANDON_DIR, "20261116-171700-unfilled.md")
with open(unfilled, "w", encoding="utf-8") as f:
    f.write(handon.OUTLINE + "filler " * 100)
check("an unfilled outline is refused", handon.start(unfilled) == 2)
check("a file outside the folder is refused", handon.start(outside) == 2)

# 0.146.0: the new-window rule, the work list and the chain
SECTIONS = ("# Hand-on: RE3 doors\n\n## The job, in Tefa's words\n\"yes, the doors\"\n\n" + "Every section in full. " * 30 +
            "\n\n%s\nA. read. B. build. C. save and hand on.\n\n%s\n%s\n\n%s\n%s\n\n## Gate, model and the first step\nGATE: PD\n")
single = SECTIONS % (handon.WORK_HEADING, handon.CHAIN_HEADING, handon.NO_CHAIN, handon.RULE_HEADING, handon.RULE_TEXT)
check("a single job's prompt with the rule passes", handon.prompt_faults(single) == [])
chained = SECTIONS % (handon.WORK_HEADING, handon.CHAIN_HEADING,
                      "1. ~~Village~~ DONE. 2. **THIS WINDOW: RE3.** 3. RE2. The last window writes the summary.",
                      handon.RULE_HEADING, handon.RULE_TEXT)
check("a chain's prompt passes", handon.prompt_faults(chained) == [])
check("the chain section may be left out", handon.prompt_faults(single.replace(handon.CHAIN_HEADING, "## Notes")) == [])
wrapped = single.replace(handon.RULE_TEXT, handon.RULE_TEXT.replace(", or when ", ",\nor when ").replace(". The new", ".\n  The new"))
check("the rule wrapped over other lines is still the rule", wrapped != single and handon.prompt_faults(wrapped) == [])
no_rule = single.replace(handon.RULE_HEADING + "\n" + handon.RULE_TEXT, "")
check("a prompt without the rule's section is refused, and told how to get it",
      len(handon.prompt_faults(no_rule)) == 1 and "handon.py rule" in handon.prompt_faults(no_rule)[0])
reworded = single.replace("stop at the next safe point", "stop when it suits")
check("the rule in other words is refused", any("word for word" in w for w in handon.prompt_faults(reworded)))
check("a heading only quoted inside a line does not count", any("is missing" in w for w in handon.prompt_faults(
    single.replace(handon.RULE_HEADING, "> " + handon.RULE_HEADING))))
check("a prompt without the work list is refused", any(handon.WORK_HEADING in w for w in handon.prompt_faults(
    single.replace(handon.WORK_HEADING, "## Steps"))))
for n, body in (("norule", no_rule), ("reworded", reworded)):
    bad = os.path.join(handon.HANDON_DIR, "20261116-1718%02d-%s.md" % (len(n), n))
    with open(bad, "w", encoding="utf-8") as f:
        f.write(body)
    check("start opens no window on it (%s)" % n, handon.start(bad) == 2)
check("the outline holds the rule filled in, the work list and the chain",
      handon.RULE_HEADING + "\n" + handon.RULE_TEXT + "\n" in handon.OUTLINE and handon.WORK_HEADING in handon.OUTLINE
      and handon.CHAIN_HEADING in handon.OUTLINE and handon.NO_CHAIN in handon.OUTLINE)
check("the rule's own lines are not taken for unfilled ones",
      not handon.PLACEHOLDER.search(handon.rule_section()) and not handon.PLACEHOLDER.search(handon.RULE_SHORT))
p = subprocess.run([sys.executable, os.path.join(TOOLS, "handon.py"), "new", "re3 doors"], capture_output=True, text=True,
                   encoding="utf-8", env=os.environ)
check("`new` prints the rule, ready to keep", handon.RULE_TEXT in p.stdout and handon.RULE_HEADING in p.stdout)
p = subprocess.run([sys.executable, os.path.join(TOOLS, "handon.py"), "rule"], capture_output=True, text=True,
                   encoding="utf-8", env=os.environ)
check("`rule` prints the section", p.stdout.strip() == handon.rule_section().strip())
# the saved prompts (next/<project>.md): the rule's one line at the end of "Next session"
NEXT = os.path.join(TMP, "next")
os.makedirs(NEXT)
for name, top in (("with-rule.md", "Do the doors.\n\n" + handon.RULE_SHORT), ("without.md", "Do the doors."),
                  ("old-only.md", "Do the doors.\n\n## Earlier prompts\n\n" + handon.RULE_SHORT), ("README.md", "the spec")):
    with open(os.path.join(NEXT, name), "w", encoding="utf-8") as f:
        f.write("# x: the next session's prompt\n\n## Next session\n\n" + top + "\n")
check("`saved` names the saved prompts without the rule's line, and only those",
      [os.path.basename(x) for x in handon.saved_faults(NEXT)] == ["old-only.md", "without.md"])
check("one file can be asked too", handon.saved_faults(os.path.join(NEXT, "with-rule.md")) == [])
p = subprocess.run([sys.executable, os.path.join(TOOLS, "handon.py"), "saved", NEXT], capture_output=True, text=True,
                   encoding="utf-8", env=os.environ)
check("`saved` says how many lack it and ends 1", p.returncode == 1 and "2 lack" in p.stdout and "without.md" in p.stdout)

check("the new window's first message leaves the started mark",
      handon.mark_started("x " + first, "new-session") and os.path.isfile(good[:-3] + ".started"))

# 0.123.0: the old window's games go with the job (the project guard's holds)
os.makedirs(handon.HOLD_DIR, exist_ok=True)
for proj, who in (("visceral-re8-vr", "old-session"), ("hand-poser-vr", "old-session"), ("the-darkness-vr", "someone-else")):
    with open(os.path.join(handon.HOLD_DIR, proj + ".json"), "w", encoding="utf-8") as f:
        json.dump({"session": who, "since": time.time(), "last": time.time(), "since_iso": "x"}, f)
hid = os.path.basename(good)[:-3]
handon.save(handon.from_file(hid), {"session": "old-session"})
with open(good, "a", encoding="utf-8") as f:       # 0.130.0: only the games the prompt names go with it
    f.write("\nThe job is on visceral-re8-vr only.\n")
handon.mark_started("x " + first, "new-session-2")
held = {p[:-5]: handon.load(os.path.join(handon.HOLD_DIR, p), {}).get("session") for p in os.listdir(handon.HOLD_DIR)}
check("the game the prompt names is handed to the new window", held["visceral-re8-vr"] == "new-session-2" and
      handon.LAST_HANDED == ["visceral-re8-vr"])
check("a game the prompt does not name stays with the old window", held["hand-poser-vr"] == "old-session")
check("a short name counts ('the darkness' for the-darkness-vr), a longer cousin does not",
      handon.named_in("the-darkness-vr", "work on the-darkness today") and handon.named_in("prey-vr", "prey: guns")
      and not handon.named_in("prey-vr", "prey-2017 guns"))
check("another window's game is not touched", held["the-darkness-vr"] == "someone-else")
handon.mark_started("x " + first, "new-session-2")
check("starting again hands nothing more", handon.LAST_HANDED == [])
check("no 'from' note: nothing is handed", handon.pass_holds("20261116-000000-none", "x") == [])

# the close checks
calm = saved_turn(300000)
check("saved, no game, no task, no question: safe to close", handon.close_reasons(calm) == [])
os.environ["HANDON_TEST_LIGHT"] = "\U0001F4E6 ✏️ changes in no saved step yet: builds"
check("unsaved changes keep it open", any("not everything is saved" in w for w in handon.close_reasons(calm)))
os.environ["HANDON_TEST_LIGHT"] = "\U0001F4E6 \U0001F7E0 saved but not handed over: visceral-re3-vr"
check("a saved step not yet handed over keeps it open",
      any("not everything is saved" in w for w in handon.close_reasons(calm)))
os.environ["HANDON_TEST_LIGHT"] = "\U0001F4E6 ⏳ waiting for the Keeper: visceral-re2-vr"
check("parcels only waiting for the Keeper do not", handon.close_reasons(calm) == [])
os.environ["HANDON_TEST_LIGHT"] = "\U0001F4E6 everything this PC saved is on GitHub"
os.environ["HANDON_TEST_GAMES"] = "Resident Evil 3"
check("a running game keeps it open", any("game" in w for w in handon.close_reasons(calm)))
os.environ["HANDON_TEST_GAMES"] = ""
check("a running background task keeps it open", any("background" in w for w in handon.close_reasons(bg)))
check("a question keeps it open", any("question" in w for w in handon.close_reasons(saved_turn(1, end="Which one?"))))

req = os.path.join(handon.HANDON_DIR, "close-4242.json")
handon.save(req, {"id": "20261116-171500-re3-doors", "new_name": "RE3 doors"})
check("asked and safe: it closes", "would close" in handon.close_if_safe(calm, pid=4242))
check("asked once only (the request is gone)", not os.path.isfile(req) and handon.close_if_safe(calm, pid=4242) == "")
handon.save(req, {"new_name": "RE3 doors"})
stays = handon.close_if_safe(saved_turn(1, end="Ready?"), pid=4242)
check("asked but not safe: stays open and says why", "stays open" in stays and "question" in stays)
check("no request: nothing at all", handon.close_if_safe(calm, pid=999999) == "")

# 0.119.0: a close request left behind is said at a session start while its window is still open (2026-11-19)
old = os.path.join(handon.HANDON_DIR, "close-5151.json")
gone = os.path.join(handon.HANDON_DIR, "close-6161.json")
handon.save(old, {"new_name": "RE2 pump"})
handon.save(gone, {"new_name": "x"})
past = time.time() - 600
os.utime(old, (past, past))
os.utime(gone, (past, past))
st = handon.stale_closes(pids=[5151])
check("a close asked 10 min ago, window still open: said", st and st[0][0] == 5151 and st[0][2] == "RE2 pump")
check("a close whose window is gone: tidied away, not said", not os.path.isfile(gone) and len(st) == 1)
handon.save(old, {"new_name": "RE2 pump"})
check("a close asked just now: not said yet", handon.stale_closes(pids=[5151]) == [])
os.remove(old)

# the hooks, end to end
log = os.path.join(TMP, "session.jsonl")
with open(log, "w", encoding="utf-8") as f:
    for r in saved_turn(500000):
        f.write(json.dumps(r) + "\n")
p = subprocess.run([sys.executable, os.path.join(HOOKS, "session-hand.py")], capture_output=True, text=True,
                   input=json.dumps({"session_id": "hook-1", "transcript_path": log}), env=os.environ)
out = json.loads(p.stdout or "{}").get("systemMessage", "")
check("the Stop hook shows the nudge to the person", "fresh session" in out)
with open(CONF, "w", encoding="utf-8") as f:
    f.write("fresh_nudge = off\nhand_on = on\n")
p = subprocess.run([sys.executable, os.path.join(HOOKS, "session-hand.py")], capture_output=True, text=True,
                   input=json.dumps({"session_id": "hook-2", "transcript_path": log}), env=os.environ)
check("with the extra off, the hook says nothing", (p.stdout or "").strip() == "")
second = os.path.join(handon.HANDON_DIR, "20261116-180000-re2-doors.md")
with open(second, "w", encoding="utf-8") as f:
    f.write("# Hand-on: RE2 doors\n\n" + "words " * 100)
p = subprocess.run([sys.executable, os.path.join(HOOKS, "prompt-guards.py")], capture_output=True, text=True,
                   input=json.dumps({"session_id": "n2", "prompt": handon.first_message(second)}), env=os.environ)
check("the prompt guards leave the started mark", os.path.isfile(second[:-3] + ".started") and p.returncode == 0)

# 0.135.2 (F-035): the pointer written with ~ for the home folder still marks the window as started
_home = os.environ.get("USERPROFILE"), os.environ.get("HOME")
os.environ["USERPROFILE"] = os.environ["HOME"] = os.path.dirname(handon.HANDON_DIR)
third = os.path.join(handon.HANDON_DIR, "20261116-190000-tilde.md")
with open(third, "w", encoding="utf-8") as fh:
    fh.write(open(good, encoding="utf-8").read())
tilde_msg = handon.first_message(third).replace(os.path.dirname(handon.HANDON_DIR), "~")
check("a hand-on pointer written with ~ is the same file", "~" in tilde_msg and handon.mark_started(tilde_msg, "n3")
      and os.path.isfile(third[:-3] + ".started"))
for k, v in zip(("USERPROFILE", "HOME"), _home):
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[k] = v

print("%d of %d handon checks pass" % (COUNT[0] - len(FAILS), COUNT[0]))
sys.exit(1 if FAILS else 0)
