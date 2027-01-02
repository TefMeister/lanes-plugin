---
description: "(Full auto) Works the named games one after the other while you are away: each in its own window, saved, then the next."
argument-hint: "<game>[, <game> ...]   or   --continue"
---

`/fullauto` — **the named games, one after the other, nobody at the PC.** Asked for by the maintainer, 2026-11-19:
*"we need a slash command for this /fullauto followed by the name or names of the games i need you to work on by
yourself, opening and closing sessions as you see fit."* `tools/fullauto.py` keeps the run's list; the hand-on
(`/lanes:next`, `tools/handon.py`) opens each next window and closes the finished one. On or off: `fullauto`
(features.py); it needs `hand_on` on too.

Typing `/fullauto` hands the PC over, like `/lm`: launch, drive, rebuild and close games without asking. **Except:**
if the person said to ask before a test game runs (for example because another window is working on a game), ask
first, once, with the game's name, and wait.

## 1. Start the run (the window the person typed it in)

```bash
python "${CLAUDE_PLUGIN_ROOT}/tools/fullauto.py" start <game>, <game> ...
```
It matches each name to a project (several-word names separated by commas) and writes the list. A name it cannot tell
is said with its candidates: ask once, then go on. `--continue` (a run cut off half way, offered at session start):
skip this step. Then `fullauto.py next` names the first game: work it in THIS window (step 2).

## 2. Work one game (every window of the run)

`fullauto.py next` must say `RUNNING <project>` (or `NEXT <project>`) for this window's game. Then, as `/lm` does it
(read `commands/lm.md` and follow it: Claude drives):
1. **The claim and the pre-flight**: `lane-claim.sh check <project>`; held by another window (FRESH) = leave the game
   (`fullauto.py stop <project> "held by another window"`) and go to step 3. The pull, the inbox, the board's OPEN
   block, the game's saved next prompt, the ideas list (`ideas.py sync` + `list`), the MODEL and GATE lines.
2. **The game, run by you**, with the tools every time: Menu-o-matiC / Backstage to start it, State-o-matiC before any
   picture, the live connector (the game's MCP bridge) to see it from within, the pretend headset (VR Bench / the
   OpenXR Simulator) for what needs a headset, the BeG0nE reports after a VR run, the live checker. A tool that falls
   short gets its small fix or its KNOWN.md line the same session.
3. **What the person asked of every game:** tidy up the code (the Inspector's notes answered), the work on the board
   that needs no person (PD, FLAT, VR CLAUDE rows, cheapest first), the ideas list gone through (the game's own ideas
   only: reminders that apply to every project and wait for the person are skipped, not worked; nothing settled or
   killed on your own), the board tidied (stale rows re-dated, done rows closed only on the person's words, feature
   IDs on new test rows).
4. **Close the game** with its own quit, and when it will not start again: `python "${CLAUDE_PLUGIN_ROOT}/tools/game_wait.py" done
   <project>` (a waiting window may start, 0.144.0); then **name every build this window installed** in the game folder:
   `builds.py snap <project> "<title>"` (saved builds, PROTOCOL §14), so the next start's `builds.py which` names it,
   and `deployed.sh record <prefix> <file>...` too where the board has that tool (0.135.4, F-082: an unstamped Silent
   Hill 2 b048 read as "something replaced it" at the next start); then the game's full save: notes, the board's OPEN block, the game's
   `next/<project>.md` prompt, everything committed and handed over / pushed as the lane says.
5. `fullauto.py done <project> "<what moved, one line>" --waits "<what now waits for the person, if anything>"`.

**The person's word during the run (0.130.0):** between steps, `fullauto.py notes <project>` prints anything the person
left for this game (`fullauto.py note <game> "<text>"`, from any window); a note changes the job from that point on.

**Leave a game** (`fullauto.py stop <project> "<why>"`, save what there is, go to step 3) when: what is left needs the
person in the headset or at the PC; its next job is a Fable job and this window is not; a full scan is running; another
window holds it; the usage limit is close (save first, then stop the whole run with `cancel`); the same fault came back
three times. A test that fails is NOT a reason: it is a finding, written down.

## 3. Hand on to the next game

1. `fullauto.py next`: `NEXT <project>` = there is another game; `ALL DONE` = go to step 4.
2. `fullauto.py prompt <project>` writes that game's hand-on prompt and prints its path; read it, add anything this
   window knows that the next one needs. It carries the new-window rule by itself (0.146.0), with the run's list as
   its chain: a window that grows long on one game hands the same game on the same way.
3. `handon.py start "<that path>" --name "fullauto <project>"` opens the new window (the `/lanes:next` hand-on), with
   `/lanes:fullauto --continue` as its job. Say it in two plain lines and end the reply with no question: this window
   closes by itself once its save is on GitHub.

## 4. The end of the run

`fullauto.py summary` prints one line per game: what moved, what waits for the person, which were left and why. Put it
at the top of the last reply, then the usual end (save, the light line or the close-out box). The last window stays
open so the person can read it.
