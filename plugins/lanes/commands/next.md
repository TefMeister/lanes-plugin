---
description: "(Next) Hands the next job on to a fresh window: writes a long, exact prompt, opens the window, closes this one when safe."
---

`/next` — **the session hand-on.** Asked for by the maintainer, 2026-11-16: *"start a new session, type in a lengthy
and accurate prompt for the re3 job and close the re2 one, when it is safe to do so"*. A long session rereads its whole
history for every reply, so a new job in a fresh window costs less and starts clean. `tools/handon.py` says how it
works. On or off: `hand_on` (features.py); its partner `fresh_nudge` says when a fresh window is worth it.

**Only on the person's yes to a next job**, when the current one has ended (they typed `/lanes:next <job>`, or said yes
to doing the next job). Never in the middle of a job, never to get away from a hard one. Two cases need no new yes
(0.146.0): **a chain the person ordered in advance** (several jobs named in one go, "do these while I am away"): their
yes to the chain is the yes to each hand-on in it, and a chain's windows never end on a question, they decide, write the
decision down with its reason and carry on; and **the same job going on** in a new window because this one grew long
(summarised once, or slow replies): the yes to the job covers it, said to the person in one line.

1. **Finish this job first:** its end steps as the lane says (notes, board row, save and hand over: `parcel.py send`
   on the Developer PC, the close-out box elsewhere). The new window starts from what is saved, not from this chat.
   The project's saved prompt (`next/<project>.md` on the board) ends with the rule's one line too:
   `handon.py rule --short` prints it, `handon.py saved <the next folder>` names the saved prompts that lack it.
2. `python "${CLAUDE_PLUGIN_ROOT}/tools/handon.py" new "<the next job in a few words>"` prints the file to write and
   its outline.
3. **Write the prompt there** (the Write tool), every section of the outline in full: the job in the person's words
   (quoted), what is decided, what to read first by name, the builds and what is installed where (worn or not), what
   NOT to redo, **the work for this window, in order** (lettered steps, the last one the save and the hand-on of what
   is left), **the chain** (one line "Not part of a chain."; or the whole list the person ordered, what is done struck
   off, which one this window is, and what the last window does at the very end), the gate, the model and the first
   step. It is the new window's only memory of this one: long and exact beats short. **The new-window rule is already
   in the outline, filled in, under `## When this window gets long, or the work changes: a new window`: leave it as it
   stands, word for word** (the person, 2027-01-01: *"put in the prompt please that when the session gets too long or
   you change the game, to start it in a new window"*), so the next window does the same and writes it into its own
   next prompt; `handon.py rule` prints it again. **A question that only the next job needs is written in here as that job's first step**, with what each
   answer changes, so the new window opens by asking it; it is never asked at the end of this session (F-746). No `<...>` line of the outline may be left; `start` refuses a prompt that is short, unfilled, without the work list, or
   without the new-window rule in its own words, and says which.
4. `python "${CLAUDE_PLUGIN_ROOT}/tools/handon.py" start "<that file>" --name "<a short window name>"` opens the new
   window with a first message pointing at the prompt, and waits (up to three minutes) until it has started on it.
4b. `python "${CLAUDE_PLUGIN_ROOT}/tools/letgo.py"`: this window gives back what it still holds on this PC (its game
   lock, its holds on projects' files), so the new window is never refused because this one is still open (0.133.0).
5. **Say it in two plain lines:** the new window's name and what it is doing; and that this window closes by itself
   when this reply ends, if it is safe. End the reply there, with no question (a question keeps the window open).

When the reply ends, the Stop hook closes this window with the normal `/exit` (its end steps run), but only when all
of these hold: everything this PC saved is on GitHub (or the light line names only what waits), no game is running, no
background task of this session is still running, and the reply does not end with a question. If one fails, the
window stays open and one line says which. If `start` reports that the new window did not start, this window stays
open: say so and leave the prompt file where it is, so it can be started again.
