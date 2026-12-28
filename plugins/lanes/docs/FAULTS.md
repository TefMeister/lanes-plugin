# Faults found, and what happened to them

Every fault found in this plugin, in one place, so nobody has to read commit messages to know what
state it is in. **Kept honest deliberately**: a tool whose whole subject is claim hygiene cannot
have a hidden defect list.

Add a row the moment a fault is found — before it is fixed, not after.

## Legend

| | |
| --- | --- |
| ✅ | fixed, and something now prevents it coming back |
| ⚠️ | known, not fixed — see "Known limitations" in the README |
| 🔍 | investigated and found NOT to be a fault |

---

## Fixed

### ✅ 1. The board silently stopped checking whether a job was taken

**Found** 2026-09-08, in the original, before the port. **What it did:** `gate-scan.sh` looked for
`lane-claim.sh` next to itself. A copy of the script placed anywhere else found no claim tool,
reported **no claims at all**, and would happily recommend a job another session was holding — with
no warning line and no error. Observed live: a stray copy recommended a project a `/pd` was on.

**Why it mattered more than it looks:** the failure is invisible in the output. Everything reads
normal; the check simply did not happen.

**Fix:** it now refuses to run and says why. **Prevented by:** `smoke-test.sh` runs a stray copy
and asserts it both complains and exits non-zero.

### ✅ 2. The session-start hook would have pasted a Microsoft Store advert into every session

**Found** 2026-09-09, during the port. **What it did:** the hook picked a Python interpreter by
finding one on `PATH`. On a clean Windows machine, `python3` and `python` resolve to Microsoft
Store "app execution alias" stubs, which exist, print an advertisement to stdout and exit
non-zero. That advertisement would have been injected as session context.

**Fix:** candidates are now tested by **running** them, not by existence. **Prevented by:** the
same check is used in both hook launchers, and the hook exits silently when no interpreter works.

### ✅ 3. Two hook scripts would have arrived broken on any fresh Windows checkout

**Found** 2026-09-09. **What it did:** `board-brief` and `py-hook` are extensionless on purpose, so
neither the `*.sh` nor the `*.py` line-ending rule caught them, and git was about to hand a fresh
Windows checkout CRLF copies. Bash rejects those. The symptom would have been "the hooks just
don't work", with nothing to point at.

**Fix:** named explicitly in `.gitattributes`. **Prevented by:** verified against the **committed
blobs** rather than the working tree — zero CR bytes — and re-checked after a real install.

### ✅ 4. The plugin's own test moved a live session's lock aside

**Found** 2026-09-09, immediately after writing the test. **What it did:** `hooks-test.sh` deleted
`~/.claude/pd-session.lock`, ran its assertions, then restored it. A real `/pd` prompt landing in
that window would have got the wrong answer.

**Fix:** `pd-guard.py` takes a `$LANES_PD_LOCK` override and the test uses a throwaway path.
**Prevented by:** an assertion that the real lock was never touched.

**Worth stating plainly:** the test was the dangerous thing, not the code under test.

### ✅ 5. A modifier would have been read as a project name

**Found** 2026-09-09. **What it did:** `/lm i launch` sent name resolution hunting for a project
called "i launch". `force` had the same latent problem and had simply never been typed with an
ambiguous name.

**Fix:** both are named as modifiers to strip before resolving. **Note:** the prompt guard was
unaffected — two tokens matching no project resolve to nothing and it passes silently, which is its
fail-open behaviour working as designed.

### ✅ 7. A shipped tool gave the OPPOSITE answer about whether a correction was still pending

**Found** 2026-09-10, by running the lane it belongs to against the real estate rather than a
fixture. **What it did:** `tools/gs-scan.sh` check 2 reports, for every correction found, whether
the thing it corrects is **still pending** (drain both together, the correction wins) or
**already drained** (go hunt the curated docs for a claim that may now be live). Those two verdicts
prescribe **opposite actions**. A target written relative to the lane — `Supersedes: inbox/<file>.md`, the form the conventions’ own examples use — was probed at
`.../inbox/inbox/<file>.md`, missed, and fell through to **already drained** while **check 1 in the
same run listed that very file as pending**. The scan contradicted itself on one screen. **2 of 4
live rows were wrong on the day it was found.**

**Not introduced here — inherited.** The line dates from the original tool’s first commit,
**2026-08-28**, twelve days before this repo existed; the extraction copied it faithfully. Recorded
anyway, because it **shipped in 0.2.0 and was giving wrong answers to anyone who installed it**,
and because "we copied the bug correctly" is not a defence a user of the plugin cares about.

**Fix:** the check now also tries the basename — but **only when the target’s own leading folder
names the directory being scanned**, so a `topics/<file>.md` target is still correctly reported as a
curated doc even when a same-named file happens to sit in the inbox. Fixed upstream and here in the
same session, so `/pt`’s tool-vs-original diff stays clean.

**What prevents it coming back:** the upstream fixture
(`claude-memory/tools/tests/gs-scan-2-supersedes-fixture.sh`) gains case **(d)**, the regression
itself, and case **(e)**, a **narrowness control** proving the fallback does not reach into another
folder. It was proved able to fail before the fix went in: reverted to the old classifier it reports
`1 CHECK(S) FAILED`; restored, `ALL CHECKS PASSED`. ⚠️ **The old fixture could not have caught
this** — every target it used was a bare filename, so the one form that breaks was the one form it
never tested. That is the transferable lesson: a fixture built from the shapes you thought of
reports green about the shapes you did not.

### ✅ 6. The tandem seat's most important restriction was written down but nothing enforced it

**Found** 2026-09-10, by `/pt`, from the git record rather than from reading the code.

`commands/pd.md` already says it, in a table, in bold: in the tandem seat, `/pd` may **never** edit
the curated notes or the status file. **Nothing checks.** It is a rule a session applies to itself,
and sessions have not applied it:

| When | What happened |
| --- | --- |
| 2026-09-05 | `/lm` re-gated the OPEN block at 11:36 ("bad tags fixed"); `/pd` reintroduced three bad gate tags at 12:03; `/lm` was still live at 13:20. Caught by `gate-scan --check` about two hours later `[verified-numerically 2026-09-05, from the commit timeline]` |
| 2026-09-09 17:11 | a 7-minute tandem run on doom-2016-vr; both lanes wrote `status/doom-2016-vr.md` `[verified-numerically 2026-09-10]` |

**What it does to someone:** two edits that each rebase cleanly, the later silently undoing the
earlier one's fix. **Git behaves perfectly throughout** — no conflict, no revert, nothing lost from
git's point of view. The damage is semantic, so no git rule would ever catch it, and the person who
loses work gets no warning at all.

**The collision surface is exactly one file.** Every tandem clash on record — all three — is
`status/<project>.md` and nothing else. Not source, not notes, not recon evidence. Those never
overlap, because the two lanes genuinely do different work.

**Measured, not asserted:** `tools/run-log.sh` scores every `/pd` + `/lm` overlap in the history.
**18 SEPARATE runs, all clean. 0 clean TANDEM runs**, from every tandem window long enough to
count. The shape that shares a project has never once completed cleanly.

**Fixed 2026-09-10, the same day**, by `hooks/tandem-guard.py`. **No rule was rewritten and no rule
was added** — the written one got a machine instead of a memory. A session that types `/pd … tandem`
is marked; while marked, a write to any `<board>/status/*.md` is refused with a reason and exit 2.
The mark is dropped by a bare `/pd` (which keeps full rights, deliberately), by `/lm`, and at
`SessionEnd`.

**It stays narrow on purpose.** All three collisions on record are that one path shape, so that is
all it guards. Source, notes and recon evidence never overlap, because the two lanes genuinely do
different work. A guard that grew to cover things it had no evidence for would be the tangle it
exists to prevent.

**Prevented by:** 14 assertions in `hooks-test.sh` — that it blocks the write, explains itself, names
the inbox as the way to hand the finding over, treats a Windows backslash path in the wrong case as
the same file, leaves everything outside `status/` alone, does not touch another session in the same
window, catches a Bash redirect but **not** a Bash read, drops the seat on a bare `/pd` and at
`SessionEnd`, and **fails OPEN with no board configured**. The real marker file's size and mtime are
recorded before the run and compared after, so the suite cannot repeat fault 4.

**Worth stating plainly:** the rule was already correct and already written in bold. Being written
down is not a control.

---

### ✅ 8. The block message handed you the one command that undid the tandem latch

**Found** 2026-09-10, by `/pt`, against a live `/lm` + tandem `/pd` pair on one project.

`lane-claim-guard.py` refuses a `/pd <job> tandem` prompt whenever an `/lm` already holds a FRESH
claim on that job, and prints one remedy: **`type exactly: /pd force <job>`**. It builds that string
as `lane + " force " + jobs`, so **every other token is dropped — including the word `tandem`.**

**What it does to someone.** They wanted the passenger seat. They are told to type a command that is
not the passenger seat. `tandem-guard.py` latches only on a prompt matching `tandem`, so the
suggested command seats nobody: the session lands on a job a live `/lm` owns with **full write
rights over `<board>/status/<project>.md`** — precisely the state fault 6 exists to prevent, reached
by following the guard's own instruction. The two guards shipped in the same release and neither
knows about the other.

**Verified live, twice** `[verified-live 2026-09-10, n=2]`:

| Prompt | claim-guard | tandem seat after |
| --- | --- | --- |
| `/pd manhunt-2003-vr tandem` | **exit 2**, blocked | — |
| `/pd force manhunt-2003-vr` *(the printed remedy)* | exit 0 | **`{}` — no seat, full rights** |
| `/pd manhunt-2003-vr tandem force` | exit 0 | seat taken correctly |

So a working incantation exists — keep `tandem` **and** add `force` — but it is neither documented
nor what the block tells you to type. Driven from payload files with `hook_event_name` present
(fault 🔍 E), and with `$LANES_TANDEM_MARKER` pointed at a throwaway path; the real marker's size
and mtime were unchanged across the whole run (fault ✅ 4).

**Inherited in part.** The original guard blocks the same prompt with the same wording
`[verified-live 2026-09-10, n=1]`, so the tool-vs-original diff stays clean — but the original ships
no latch, so the *consequence* is new in 0.3.0.

**Not obviously one bug.** `commands/pd.md` says **"`/pd` goes first"**, so refusing a late joiner may
be the intended order rather than a defect; the live pair seated itself in that order, `/pd` at
12:23:06 and `/lm` 33 seconds later, and the seat was granted. What is **not** defensible either way
is the remedy text. Left open rather than fixed: `/pt` may not edit anything outside this file and
the checklist, and which half to change — the ordering rule, the message, or both — is the owner's
call.

**Suggested shape of a fix, for whoever takes it:** rebuild the remedy from the original tokens
rather than from `lane + force + jobs`, so `tandem` survives; and if late joining is meant to be
refused, say so in the message instead of offering `force`.

**Update, later the same day:** the user approved deleting the two-session tandem seat entirely
(`docs/specs/2026-09-10-one-session-reader-design.md`). Most of this fault dissolves with it — no
`tandem` keyword, nothing for the message to drop. ⚠️ **The token-dropping itself is real and
survives:** the same line also discards `skip:` arguments and any other modifier. Keep that half.

Known **limitations** — things that work as designed but are narrower than they could be — are
listed in the README rather than here.

**Closed 2026-09-10, in 0.4.0, in two halves.** The *latch* half **dissolved**: the tandem seat was
deleted (`docs/specs/2026-09-10-one-session-reader-design.md`), so there is no keyword for the
message to drop and no seat to land unlatched in — and blocking a `/pd` on a job a live `/lm` holds
is now simply correct. The *remedy* half was **fixed**: `lane-claim-guard.py` now rebuilds the
suggested command from the user's **own tokens** (`lane + " force " + <what they typed>`), so
`skip:` lists, `i launch` and any future modifier survive into the printed remedy. The ordering
question the entry left open ("is refusing a late joiner a defect?") is moot: there are no joiners.

### ✅ 9. The test lane's instructions were not updated for what 0.4.0 added

**Found** 2026-09-10, by `/pt`, just after 0.4.0 was committed; narrowed the same hour (the first
version overstated it — see the correction kept below). **What it did:** `commands/pt.md` had not
been touched since the day it was written. 0.4.0 deleted the tandem seat and added the **reader**
and `hooks/reader-guard.py`, and neither was named in the test lane's checklist. The guard itself
*was* covered — `hooks-test.sh` carries 16 reader-guard assertions — but nothing told `/pt` to check
the reader **live** (that a real `/lm` starts exactly one, announces it, relays findings, stays
read-only), nothing mentioned the `A1r` bar or `run-log.sh --reader`, and the framing ("a third
window beside `/pd` and `/lm`") described only the separate-projects shape.

**Fix (2026-09-15, 0.6.2):** `pt.md` gained a §4b — four live checks on the reader, plus the note
that a silent refusal log is the *expected* state and not evidence the reader never ran — §5 now
names `run-log.sh --reader` as part of re-checking the counts, the intro and §4 heading cover both
shapes, and the closing report line carries the reader count. **Prevented by:** nothing mechanical
— it is wording. What stops it recurring is the lesson written into the entry: *when a release
changes what the product does, the thing that tests it is part of the release.*

#### Kept from the original entry — the correction of 2026-09-10

The first version claimed a `/pt` run following the checklist would finish and report clean
*"having never once exercised the reader or its guard."* That was wrong and checkable in under a
minute: § 1 of `pt.md` runs both suites, and the hooks suite covers the guard
`[verified-live 2026-09-10, n=1]`. Recorded rather than quietly edited, because the overstatement
had the shape this plugin keeps punishing: a confident negative asserted without running the thing
that would have disproved it.

### ✅ 10. The reader bar counted sessions that ran before the reader existed

**Found** 2026-09-10, by `/pt`, the first time `run-log.sh --reader` ran against real history.
**What it did:** it reported **3 / 20 clean** where the true figure was **1**. The cutoff was a
bare hand-typed date, `SINCE="2026-09-10"` — but 0.4.0 shipped at **15:35:09** that afternoon
(commit `f0c6a4e`), so two `/lm` windows from earlier the same day (10:00 and 12:23, one of them
the very tandem pair 0.4.0 deleted) were counted as reader runs. A whole day of granularity hid a
15-hour gap. The output was entirely truthful line by line and the total was wrong — and it would
have been the README's headline number.

**Fix (2026-09-15, 0.6.2):** the default cutoff is no longer typed. `run-log.sh --reader` reads
the **exact commit timestamp** that first added `hooks/reader-guard.py`, from the plugin's own git
history. **One honest limit found while fixing it:** a plugin installed from the marketplace is a
plain versioned folder with **no `.git`** (`~/.claude/plugins/cache/<marketplace>/lanes/<version>/`,
checked 2026-09-15), so from an installed copy there is no history to read. For that case only it
falls back to `tools/reader-since.txt` — one ISO timestamp, committed once, to be touched again
only if the reader is ever rebuilt from scratch, never on a version bump. Either source is named in
the report. Re-harvested with the fix: **24 / 20**, the two pre-reader windows gone
`[verified-numerically 2026-09-15]`.

**Prevented by:** `smoke-test.sh` builds a throwaway board with one `/lm` window either side of
that exact moment and asserts the earlier one is **excluded** — the precise failure above — asserts
the date is read from git and printed as a full timestamp, asserts `reader-since.txt` **equals**
the git-derived value (so the fallback file cannot drift), and runs a `.git`-less copy to prove the
fallback fires and says so. 8 assertions, all passing `[verified-numerically 2026-09-15]`.

**The "no refusal log" wording** the entry also flagged is unchanged and still reads as a warning
about the wrong thing; it is cosmetic, and `pt.md` §4b now tells the tester what that silence means.

### ✅ 11. Every release after 0.5.1 was invisible to `claude plugin update`

**Found** 2026-09-18 on the dev PC, by the author trying to install the version the board said to install.
`claude plugin marketplace update tefmeister-plugins` succeeded, and then
`claude plugin update lanes@tefmeister-plugins` answered **"lanes is already at the latest version
(0.6.4)"** — while the repo was at **0.11.0** `[verified-live 2026-09-18, n=1]`.

**What it did:** the plugin's version lives in **two** files, and only one of them was ever bumped.
`plugins/lanes/.claude-plugin/plugin.json` went 0.5.1 → 0.11.0 across eighteen releases;
`.claude-plugin/marketplace.json` — **the file the installer actually reads** — still said `0.5.1`.
Its last touch was commit `1c6babc`, the 0.5.1 release itself. So the updater compared the installed
0.6.4 against an offered 0.5.1, correctly concluded there was nothing newer, and said so.

**Why it mattered more than it looks — three ways, and the third is the worst:**

1. **The failure is a success message.** Nothing errors, nothing warns. The updater says the
   reassuring thing, and the only way to notice is to know the real version independently.
2. **It silently ate six weeks of releases** — everything from 0.5.2 to 0.11.0, including the
   `[PD]`-visible ones the boards told people to install.
3. ⚠️ **It made a board claim false without anyone lying.** `STATUS.md` said the home PC was on
   0.10.0 and the dev PC owed an update. The dev PC then ran exactly the two commands it was told to
   and was told it was up to date. **A machine can now be recorded as updated when its updater
   refused to update it** — which is the standing "deployed is prose, not evidence" trap arriving
   through a new door. ⚠️ **The home PC's recorded 0.10.0 has NOT been re-checked against its real
   installed version** and should be treated as `[reported]` until it is; if it was installed the same
   way, it is not on 0.10.0 either.

**Fix:** `marketplace.json` now carries 0.11.0, and its description is copied from `plugin.json` so
the two cannot drift in wording either.

**Prevented by:** `smoke-test.sh` now reads the lanes entry out of `marketplace.json` and asserts it
**equals** `plugin.json`, beside the existing CHANGELOG and banner version checks — the three files a
release must move together. The assertion was proved to fail on the real defect by putting `0.5.1`
back and watching it report the exact sentence above `[verified-live 2026-09-18, n=1]`; the suite is
green with the fix. An installed copy carries no `marketplace.json`, so the check skips there and says
so, the same way the banner check does.

**No version bump.** Nothing the plugin *does* changed — this is the release metadata plus a test.
0.11.0 is now genuinely offered, which is the whole point.

**Also fixed, because it is the actual root cause:** `RELEASE-CHECKLIST.md` never mentioned
`marketplace.json` — not once, in 16 KB of checklist. Bumping only `plugin.json` was the documented
procedure, so eighteen releases followed it correctly. There is now a step for it.


### ✅ 12. The update check answered about a repo checkout, not about this machine

**Found** 2026-09-18 on the dev PC, running `/lanes:update` immediately after fault 11 was fixed.
The check reported `installed: 0.12.0` and `newer: false` — a clean "you are up to date" — while the
newest copy actually installed under `~/.claude/plugins/cache/` was **0.11.2**
`[verified-live 2026-09-18, n=1]`.

**What it did:** `update-check.py` set `PLUGIN_ROOT` to its own location
(`os.path.dirname(os.path.dirname(os.path.abspath(__file__)))`) and read the version out of that.
`/lanes:update` invokes it as `${CLAUDE_PLUGIN_ROOT}/tools/update-check.py`, and **for a marketplace
registered as a local directory Claude Code sets `CLAUDE_PLUGIN_ROOT` to the marketplace directory**
— a repo checkout. So the check read the repo's `plugin.json`, found no `cache` segment in the path,
concluded there was no marketplace at all, and compared the repo against nothing.

**Why it mattered:** it is fault 11's shape again, one layer up. The answer is `newer: false`, which
is the same answer a genuinely up-to-date machine gets, so there is no symptom to notice. Worse,
this one *reads* the reassuring value from a file that is by definition always current — a repo
checkout of the plugin is the newest version by construction, so it can never report an update is
needed.

**The general lesson, and it is the third time this estate has met it:** *a check that reports on
itself will always pass.* The fix is not care, it is making the thing under test a different object
from the thing testing.

**Fixed in 0.12.1** (`update-check.py`): `in_cache()` decides whether a root is an installed copy,
and `newest_installed()` walks `~/.claude/plugins/cache/*/lanes/*` to find the real one when it is
not. The JSON now carries `installed_root` and `ran_from_repo`, so the answer says which copy it is
about. `smoke-test.sh` asserts the discriminator against four paths; confirmed to fail against the
old code before the fix was kept.

---

### ✅ 13. The installer read a stale clone and called it "already at the latest version"

**Found** 2026-09-18, minutes after fault 12, while installing 0.12.0. The check correctly said
0.12.0 was available; `claude plugin update lanes@tefmeister-plugins` then answered **"lanes is
already at the latest version (0.11.2)"** `[verified-live 2026-09-18, n=1]`. Two commands, run in
the order the command file gives them, one promising an update and the next denying it exists.

**What it did:** the two halves read different things.

- `update-check.py` runs `git fetch` in the marketplace clone and reads the manifest from
  **`origin/main`** — so it sees a release the moment it is pushed.
- `claude plugin update` installs from that clone's **working tree**.

This marketplace is registered as `source: directory` pointing at one specific clone of the repo. The
0.12.0 release had been pushed from a **different clone root**, so the marketplace's clone was two
commits behind and its working tree still held 0.11.2. Everything reported success.

**⚠️ This is a standing hazard of the one-clone-root-per-lane rule, not a one-off.** The marketplace
can only point at one root; every other lane pushes somewhere else. So **any lane that releases the
plugin leaves the installer reading a stale tree** unless that root is pulled first. Nothing about
the lane rules is wrong — they partition working trees on purpose — but this is the one place where
a tool outside the lanes reads one of those trees directly.

**Fixed in 0.12.1** (`update-check.py`): `commits_behind()` measures the gap when the marketplace
source is a directory, and a `git -C "<clone>" pull --ff-only` is then prepended to
`update_commands`, so the pull is part of the update rather than a step someone has to know about.
`commands/update.md` also now says to re-check the version after updating rather than trusting the
installer's own summary. `smoke-test.sh` covers both the stale case and that a `github`-sourced
marketplace is *not* given a pointless pull; both confirmed to fail against the old code.

### ✅ 14–24. The 2026-10-28 security, privacy and storage test day (all fixed in 0.95.0)

**Found** by a `/pt` run the maintainer asked for before 1.0: "one thing that CANNOT fail is the security and
privacy of it". Every repo on GitHub was read branch by branch (and the issues, releases, descriptions and gists),
every clone in every root compared with GitHub, and the guard fed made-up leaks. Public repos' files, issues,
releases, descriptions and gists were clean apart from what is listed here `[verified-live 2026-10-28]`.

- **14. The privacy guard did not know the person's real e-mail address.** It learned the address from git's
  settings, and the usual, safe set-up has git's address set to the GitHub noreply one, so on the dev PC a line
  carrying the real address passed every check. *Fixed:* a refuse-everywhere list kept on the PC only
  (`private-words.txt`, never printed, never published); the session start asks for it once when it is empty.
- **15. Home-folder paths in lower case, under WSL's `/mnt/c/Users/` and under `Documents and Settings` passed.**
  Windows writes `c:\users\<user>` in many logs. *Fixed:* one pattern, any letter case, all three forms.
- **16. The push check read only authors and messages, never the files.** A rebase, cherry-pick, merge, a commit
  made with `--no-verify` or before the guard existed reached GitHub with nothing checking its content. *Fixed:*
  the pre-push hook reads the lines every pushed commit adds, including ones taken out again later (history keeps
  them).
- **17. Nothing checked what GitHub already held.** Four side branches of the private `staging` repo still held the
  home PC's login (about 50 lines of paths) and the old contact e-mail, after the 2026-10-23 and 2026-10-25
  clean-ups had both reported every branch clean; and one commit on the public profile repo, made on github.com
  on 2026-10-27, carries the real address as its author (GitHub's own e-mail setting, nothing on a PC). *Fixed:*
  `privacy-guard.py audit` reads every branch of every repo and the authors of every commit; a quick form runs at
  session start and tells each new finding once. The four branches were scrubbed and pushed the same day; the
  GitHub setting is the maintainer's to switch.
- **18. 823 old tags from before the history clean-up stayed in every clone on the dev PC.** The move tool moved
  branches, not tags, so each clone still held the old commits with the old e-mail. A `git push --tags` would have
  been refused by the e-mail check, so nothing leaked, but they were one forced push away. *Fixed:*
  `privacy-guard.py drop-old-tags` swaps each for GitHub's cleaned tag of the same name; done on the dev PC, the
  audit counts any that remain.
- **19. The handover light skipped two clone roots and every side branch.** It knew the lane roots `-pd -gr -sr
  -gs` but not `-gu -gd`, so 24 clones were never checked, and it counted only the checked-out branch, so work on
  a split branch or a worktree left it green. *Fixed:* both roots (and `gd_root`) are read, and every other local
  branch counts, except one whose every change GitHub already holds in rewritten form (an old copy: `git cherry`).
- **20. The Inspector's carried-over notes named the project but not the copy.** Three notes listed for the
  plugin at session start were already answered: they sat in the tool check's copy, eleven commits behind.
  *Fixed:* the line names the copy and says when it is behind GitHub.
- **21. The games check (the maintainer's own, outside the plugin) matched games by name.** It called classic
  DOOM + DOOM II "DOOM (2016)", installed, and missed Ashes 2063 and Brutal Doom on the dev PC; its session-start
  half compared that wrong answer with a record made by the same matcher, so it stayed silent. *Fixed:* the new
  `tools/games.py` matches by the store's own id and checks at session start.
- **22. A never-publish word matched inside longer words** (a short machine name inside a renderer's or a mod's
  name in a credit), so a real credit would have been refused. *Fixed:* whole words only.
- **23. The guard's refusal printed the full e-mail address**, into terminals and so into session write-ups.
  *Fixed:* masked to its first two letters and the domain.
- **24. The privacy hook's status line said "Loading the tools rule".** *Fixed.*

Tests: `tools/tests/privacy-fixture.sh` (13 checks) and `tools/tests/games-fixture.sh` (14), both run by the
smoke test.

---

## Investigated, not a fault

### 🔍 I. "SAVED" while a clone held 32 commits on no remote branch (2026-10-28)

A side branch in the-evil-within-vr held 32 commits GitHub did not have by id. All 32 were old copies from before
the history clean-up (`git cherry` against GitHub's branch: every one already there as an equal change), so there
was nothing to save and green was the right answer. Since 0.95.0 the light counts side branches and leaves out
exactly this case; the audit names such branches because they still carry the old e-mail.

### 🔍 J. Three Out of Date findings on the first run (2026-10-28)

Grip Zones, Hand Poser and Window View each changed after their newest download. Checked against GitHub: true,
all three had program changes that day. Real findings for those projects, not a fault in `/od`.

### 🔍 A. Two hard errors in a port comparison

`unbound variable` and `command not found`, which looked exactly like a botched port. Cause: the
scripts were **rewritten while the test was still executing them**. Bash reads a script
incrementally and resumed at a shifted byte offset. Re-run clean, no errors.

Recorded because it is a convincing false positive, and because the lesson generalises: **do not
edit a script while something is running it.**

### 🔍 B. Two file ages differing by one day between two runs

Looked like the ported scanner disagreeing with the original. Cause: both files had been committed
at 19:11 and 19:12 five days earlier, and the two runs straddled that minute — so one saw 4 days
and the other 5. Confirmed against the commit timestamps.

Recorded because the honest response to a one-line diff is to find the cause, not to wave it away
as noise — and in this case the cause was checkable in about a minute.

---

### 🔍 C. A new command did not appear after being added

Not a fault in the plugin — a fact about developing one. An installed plugin is a **snapshot in a
cache**, so adding a command to the source folder changes nothing until the **version number**
changes; `claude plugin update` will otherwise report "already at the latest version" and do
nothing. Confusingly, `claude plugin details` reads the source and *does* list the new component,
so the inventory says yes while the running session says no.

**Bump the version whenever a component is added or removed.** Recorded here because the failure is
silent and the diagnostic output actively misleads.

### 🔍 D. A 134-line "difference" between the ported hygiene scan and the original

**Found** 2026-09-10, by `/pt`. The ported `gs-scan.sh` produced 213 lines where the original
produced 79 — the original's output was a strict prefix, which reads exactly like a port that
crashes half way through a check.

**Cause: the test harness judged a file that was still being written to.** The waiter polled
`pgrep -f gs-scan.sh`, which matches nothing under MSYS because the process shows as `/usr/bin/bash`,
so the wait fell through and the diff ran while the original was still on check 3b. Left to finish,
both runs produced 213 lines.

Recorded because this is fault ✅ 4's shape again — **the test was the dangerous thing, not the code
under test** — and because a prefix-shaped diff is the single most convincing false positive this
lane can produce. **Wait on the writer's own exit, never on a process-name guess.**

### 🔍 E. The `/pd` lock guard appeared to let a second session straight through

**Found** 2026-09-10. Driven by hand, `pd-guard.py` exited 0 for every prompt — including a second
`/pd` from a different session, which should have been blocked. The fixture suite passed at the same
moment.

**Cause: the hand-written payloads omitted `hook_event_name`.** The guard keys off it and correctly
does nothing without it; Claude Code always sends it. Re-driven with the field present, the whole
sequence is right: lock taken, second session blocked with a reason and exit 2, holder allowed to
continue, `/lm` unaffected, `force` steals and says so, `SessionEnd` releases.

Recorded because "the guard is dead" and "my payload was malformed" look identical from the outside,
and the fixture suite is the tie-breaker: **when hand-driving disagrees with the suite, suspect the
hand-driving.**

**It happened again the same day, fitting the tandem latch.** A hand-typed payload carrying a
Windows path is **invalid JSON** — a lone backslash is not a legal escape — so `json.load` raised
and the guard failed OPEN, looking exactly like a latch that does not work. The suite's own
backslash-path assertion passed throughout. **Twice now the tie-breaker has been right.** Drive a
hook from a FILE, not from a shell string.

### 🔍 F. Two more self-inflicted results from the same run

`emit_context.py` echoed a hook payload back as session context — it is a **filter**, not a hook entry
point, and `hooks.json` wires `board-brief`, which pipes the scan's output through it. Feeding it
hook JSON is not a path that exists.

An "unconfigured machine" test pointed `$LANES_CONFIG` at an empty file and still got a full board.
`read_conf` takes the first config that **defines the key**, not the first that exists, so it fell
through to the real one. That is the documented fallback chain working; reproducing C6 needs `$HOME`
moved, not an empty file.

Recorded together because both are the same error — **testing a shape the product never produces** —
and both cost more time than the real checks did.

### 🔍 G. Two tool comparisons that disagreed, on a board that moved underneath them

**Found** 2026-09-10, by `/pt`. `--next` and `--check` differed between the installed copy and the
original by whole lines, not wording: the original announced a tandem seat and listed a live claim,
the installed copy showed neither. That is the shape of a port that lost the claim filter — fault
✅ 1 exactly.

**Cause: the board gained a claim between the two runs.** The installed copy ran at 12:21, the
`/pd … --tandem` claim commit landed at 12:23:06 and the `/lm` claim at 12:23:39, and the original
ran after both. Confirmed from the commit timestamps, not assumed. Re-run back to back with a
same-copy control pair, the two agree on every line except the wording swaps.

Recorded because this lane runs beside live lanes **on purpose**, so a board that moves mid-run is
its normal condition rather than bad luck — and because "the ported tool lost its claim filter" is
the most alarming diff it can produce. **Always run the two copies back to back, and keep a
same-copy pair as the drift control.**


### 🔍 H. The ported tools and the originals have started to diverge, and it does not show

**Not a fault.** The design's § 7.5 warned that after 0.4.0 the plugin's `lane-claim.sh` and
`gate-scan.sh` would no longer match the originals in the user's own `claude-memory/tools/`, and that
the next `/pt` run would report a difference that is not one.

**Checked, and it has not happened.** The rendezvous was removed upstream too; one `--tandem` mention
survives in the upstream `lane-claim.sh` but changes no output. All four comparisons run against the
live board — `--brief`, `--next`, `--check` and the claim listing — differ only in the expected
wording swaps, each with a zero-line same-copy drift control `[verified-live 2026-09-10, n=1]`.

Recorded so the next run does not re-chase a divergence that was predicted but never arrived — and so
that if it *does* arrive later, there is a dated baseline saying when it did not.

### 🔍 I. Two oddities from the home PC's `/lm` in the second two-PC test (2026-10-28)

- **`lane-claim.sh release` refused once.** Cause: the session's own `deployed/` stamp was uncommitted in that clone,
  so the release's `git pull --rebase` stopped, and the tool said so ("dirty tree or conflict"). Committing the stamp
  let it release. That is the tool refusing to rebase over unsaved work, as designed. Worth one line in `/lm`'s
  write-up order: commit the deploy stamp before the release.
- **`gate-scan.sh --check the-darkness-vr` said "no claude-memory clone found".** Cause: `--check` takes no
  project; its one argument is the path of the board clone, so a project name is read as a folder that does not
  exist. Used as `/lm` §10 writes it (`gate-scan.sh --check`, no argument) it works `[verified-live 2026-10-28, n=1]`.
  The message could name the argument it did not find; a wording fix, not a fault. **Since 0.143.3 (F-738) a project's
  name works**, and a name or folder it cannot find is said by name.

---

## Still open

### The home PC's computer name is in about 70 lines across 24 public repos (found 2026-10-28)

Mostly notes such as "home PC (<name>)" and "verified on <name>" written before the iron rule, plus one setting in
BeG0nE. The rule says public repos never carry machine names; this name is also a common graphics-card word, so it
identifies little. Waiting on the maintainer: scrub them all, or leave the old notes. `privacy-guard.py audit` lists
each line.

### Two PCs copying the same ideas leave a project repo stuck mid-rebase (found 2026-09-26)

**What happened.** `ideas.py sync --commit` ran on both PCs for the same ideas. Each wrote the same idea file with a
different `copied <date>` line, so the second PC's `pull --rebase` hit an add/add conflict and stopped. 24 project
repos on one PC were left mid-rebase, unnoticed for days. Every clashing copy was identical apart from that line;
they were resolved by keeping one copy. Nothing was lost `[verified-live 2026-09-26, n=24 repos]`.

**Fix to make.** Write nothing machine- or date-specific into the idea file, so two PCs produce byte-identical
files and git merges them silently. And have `git_commit` in `ideas.py` abort the rebase and say so when it fails,
instead of leaving the repo stuck.

### The front-page check reads stale clones, and counts planned dates as work done (found 2026-09-29)

**What happened.** A cross-PC sweep on 2026-09-29 (after two false start-up warnings about the other PC, both
caused by the estate's own checks reading a clone nobody had pulled yet) found the same pattern in
`frontpage-scan.sh`: it reads the board and the front page straight off disk, without fetching, so at session
start it compares whatever the two clones last pulled. It stayed silent that morning although the front page was
behind the boards. It also takes the newest ISO date *anywhere* on a board, so a planned date ("User tests it on
2026-09-30") counts as work already done and makes the page look behind until that day passes
`[verified-live 2026-09-29, n=1]`.

**Fix to make.** Fetch both repos and read them through `git show origin/main:<path>` (as `gate-scan.sh` and
`owed.sh` already do), and ignore dates later than today. Same family as fault 13.

**Seen again 2026-10-28, in the close-out box's 🪧 Front page row (0.94.2).** A `/pd` session refreshed a project's
row in its own lane root's copy of the front page and pushed it; the close-out box kept saying the row was not
refreshed, because `frontpage =` in `lanes.conf` names the modding root's copy, which had not been pulled. After a pull
of that copy the row read "1 row refreshed today" `[verified-live 2026-10-28, n=1]`. Harm: a session that did the job
is told it did not, and is sent to do it twice in a clone that is not its own lane's. Same fix: read `origin/main`.

### "Every app of ours here is the newest" while Hand Freeze was a version behind (found 2026-10-28)

**What happened.** `ours.py newer` answered "every app of ours here is the newest" on the dev PC, which had Hand Freeze
v3.2 while v4 had been out a day; both PCs' app notes said v3.2 `[verified-live 2026-10-28, n=1]`. Cause: Hand Freeze
has its own installer, so it is not in `ours.py`'s list, and only `/gu` (weekly) asks `hand-freeze.py status`. Harm: a
fix the person asked for (v4's right-stick click) sits uninstalled for up to a week while a check says all is current.
**Fixed** on `next`: `newer` also asks Hand Freeze's installer, and says that VR Bench is checked by its own updater.

### The app notes keep a renamed app (found 2026-10-28)

**What happened.** The home PC's `installed/PC1.json` lists both **Grab Zones** (2026-10-25) and **Grip Zones**
(2026-10-28), though the Grip Zones installer removes Grab Zones; the dev PC's start-up line then says "PC1 has Grab
Zones; this PC does not" `[verified-live 2026-10-28, n=1]`. Harm: small, a ghost app in the other-PC line. **Fix to
make:** `installed.py scan` drops an app whose program is no longer there, or knows the rename.

### Out of Date passed two front pages that still said UNTESTED (found 2026-10-28)

**What happened.** `/od` reported "nothing found by the checks" on GitHub's texts, while Window View's description and
front page still opened with **UNTESTED ... proven on the OpenXR Simulator only** (worn in a headset since 2026-10-24),
and Hand Poser's said **UNTESTED** while it was in use with Visceral RE8; both apps' own release notes said otherwise
`[verified-live 2026-10-28, n=2]`. Harm: a visitor, or Lanes' own offer list ("Hand Poser (untested)"), keeps telling
people a tool is unproven after it is in daily use, which is exactly what `/od` exists to catch. Fixed by hand the same
day (descriptions, both READMEs, the Lanes labels). **Fix to make:** section 3 should flag a description or README
that says untested/unproven while the repo's newest release notes, or the board, say it was worn or used.

### `owed.sh done` refused the name `list` shows, minus `.md` (found and fixed 2026-10-28)

**What happened.** In the first two-PC test both PCs cleared a reminder with the name as a person (or a session)
naturally types it, without `.md`; `done` answered "no such item", although `list` prints the same name on the line
below the title `[verified-live 2026-10-28, n=2]`. Harm: a reminder that was done stays open, so the other PC is
greeted with it again and may plan around work already finished (the same harm as the Hand Freeze reminder of
2026-10-14). **Fixed** on the `next` branch and in the estate copy: `done` now accepts the name with or without `.md`.

### The other PC sees a stale red light for up to an hour (found and fixed 2026-11-01)

**What happened.** In the second two-PC test the home PC wrote NOT SAVED at 10:43, saved, and at 11:23 a new session
start printed SAVED but wrote nothing, because a start report is held back for an hour by the file's age
`[verified-live 2026-11-01, n=1]`. Harm: the other PC tells its person to check work that is already on GitHub.
**Fixed** on `lanes-next`: a change of light is always written, and the hour is counted from the report's last commit
(a checkout or rebase moves the file's modified time). `handover-fixture.sh` has two checks that fail on the old code.

### Every warning sign at session start arrives as broken text on Windows (found and fixed 2026-11-01)

**What happened.** The ⚠️ in the handover lines reached the session as `âš ...` on both PCs
`[verified-live 2026-11-01, n=2]`: `hooks/emit_context.py` read stdin with the ANSI code page, while the tools write
UTF-8. Harm: every hook that passes through it could garble any non-ASCII text, and the warning that marks a line as
needing attention was the part lost. **Fixed** on `lanes-next`: it reads the bytes as UTF-8, falling back to the code
page only for input that is not UTF-8.

### On a PC with many repos, most session-start checks are cancelled (found 2026-11-01, not fixed)

**What happened.** On the dev PC (314 repos) about 25 SessionStart hooks run at once, several walking every repo, and
they hit their time limits: 9 of 15 were `hook_cancelled` at exactly their own limits this morning, and all 22 full
starts in the last 25 session records lost 3 to 13 checks; the handover light was among them 6 times
`[verified-numerically 2026-11-01, n=22 starts]`. Harm: the session starts without the board, the owed list or the
save light, and the other PC is never told this PC's state (it showed "last seen 2 days ago, NOT SAVED" while every
repo was pushed). **Fix to choose:** write the save report from a background hook so a cancelled light still reports,
and walk the repos once for all the board checks instead of once per check.

### A second `/pd` on the same PC was not stopped (found 2026-11-01, cause not proven)

**What happened.** While one `/pd` session held `~/.claude/pd-session.lock` (2.5 h old, under the 6 h limit), Tefa
typed a bare `/pd` in a second session on the same PC, on purpose, to test it. It ran: it committed the first
session's unsaved work in the shared `-pd` root, taking it for abandoned `[verified-live 2026-11-01, n=1]`. The lock
still names the first session, and the second session's record holds NO UserPromptSubmit hook entry at all, so
`pd-guard.py` never ran on that prompt (had it run, it would have blocked or taken the lock). That prompt arrived
1.5 s after the session's start hooks finished, 11 of them cancelled `[hypothesis]`: a prompt typed while start-up
is still running skips the prompt hooks. **Next test:** start a session, wait until start-up is over, then type
`/pd`; it should be blocked. If it is, the hole is the start-up window only.

### The close-out box claims other sessions' pushes as this session's (2026-11-01, dev PC)

Seen at the end of a long session (started 10:58) while a `/fullscan` ran in another window on the same PC: the
box listed about 200 repos in the /gr, /sr, /gu and /gd roots as "pushed · N new commits" (claude-memory 341,
TefMeister 114), and its 🪧 Front page row then asked this session to refresh about 50 profile rows it never
touched. So it counts every commit landed since the session started, in every root, not the commits this session
made. Fix idea: count only commits carrying this session's `Claude-Session:` trailer (or made from this session's
lane root), and build the front-page row from those. `[measured 2026-11-01, n=1]`

**Fixed** on `next` (2026-11-02, after it happened again: about 70 rows, the /gs and /gu copies with hundreds of
"new commits", the front-page row naming the same rows five times; Tefa: *"i like the compact way ... instead of a
bunch of things saying nothing, please keep doing that and add this to lanes"*). A repo gets a row only for commits
MADE in that clone since the session began, read from its HEAD reflog (a commit, amend or merge; never a pull or a
rebase); the start snapshot now keeps the start time. The front-page row looks only at those commits' files and
names each row once. Real data, same session: 9 rows instead of about 70. Left: a second session working in the
SAME clone root at the same time still counts as this one (git cannot tell them apart; the lane rules already forbid
it). The `Claude-Session:` trailer was not used: it is not the same id as the session the hooks see.
handover-fixture.sh checks that work pulled during the session gets no row. `[verified-numerically 2026-11-02]`

### No guard has ever stopped anything on Windows: the hook launcher threw the "stop" away (2026-11-01, dev PC)

**Supersedes:** the hypothesis under "second /pd not stopped" (prompt hooks skipped during start-up). Disproved.

The /pd lock test ran a second time on purpose (this session held the lock, 5.4 h old, still fresh): the second
`/pd` ran again. Run by hand, `pd-guard.py` refuses (exit 2, "PD GUARD: another /pd session already holds the
lock"), and so does `py-hook` and `bash run-hook.cmd`. Through `run-hook.cmd` run the way Claude Code runs it on
Windows (cmd.exe), the exit code is **0** [measured 2026-11-01]. The cause: each branch ended with
`exit /b %ERRORLEVEL%` inside `( )`, and cmd.exe fills `%ERRORLEVEL%` in when it reads the block, before bash
runs, so it is always 0. A bare `exit /b` is 0 there too. Measured five shapes, CRLF and LF:
`call exit /b %%ERRORLEVEL%%` (and a flat line, and goto) keep the 2; the old form and the bare one do not.

**What it means:** on Windows every Lanes refusal reached Claude Code as "all fine": the /pd lock, the live-claim
guard, the repo guard (no visibility flag), the update hold, the privacy hook, the reader guard, the BeG0nE
raw-data guard. The refusal text was still printed, so a session may have read it as a note, which is why some
looked like they worked. The privacy guard's git hooks are separate (git runs them, not this launcher) and did
refuse (two-PC test B6). The same launcher shape is in the Superpowers plugin it came from, where only
SessionStart hooks use it, so it does no harm there.

**Fixed on lanes-next:** `call exit /b %%ERRORLEVEL%%` in all three branches; `hooks-test.sh` now sends a refusal
and a pass through the real launcher on Windows (the old launcher gives 0 for both). Every start and end hook ends
`exit 0`, so nothing that used to pass starts failing.

### Releasing a claim on a quiet project was refused for a folder the release check had just made (2026-11-01, dev PC)

Seen in the two-PC test (test 2, same-second claim race) right after the launcher fix made guards real: releasing
the test claim on doom-2016-vr was held: "the notes in doom-2016-vr (dev-archive/inspector/) are answered but not
committed". The project has no notes. The release check looks in every lane's copy, and for each it saved the notes
record first, which CREATED an empty notes folder (README and empty lists), then refused because that folder was
not committed. Measured: moved the folder aside, ran the check, the folder came back and the refusal with it. The
2026-10-25 folder in the live root was most likely made the same way. **Fixed on lanes-next:** a copy with no notes
folder and nothing noted is skipped; a real notes folder that is not committed still holds the release. Three checks
in `inspector_faults_test.py` (two fail on the old code). Before the launcher fix this refusal never reached Claude
Code, which is why it was never seen. `[measured 2026-11-01, n=1]`

### Offline, three start-up checks say nothing about not reaching GitHub (2026-11-01, dev PC, minor)

Two-PC test 3: with no network, the save line warns that GitHub could not be reached, but the board summary, the
owed reminders and the ideas check quietly use the last downloaded copy. Harmless for one start, misleading after
days offline. Wanted: one line "GitHub not reached; shown as of <last fetch>" from each. Not fixed yet.
`[measured 2026-11-01, n=1]`

### The lane guards only read typed commands; /ms was never checked at all (2026-11-02, dev PC)

Two-PC test Run 4, real new windows (headless `claude -p` on the test build). When the prompt reached Claude as
something other than a slash command (here Git Bash had turned "/pd" into a file path), Claude started the pd and lm
skills with the Skill tool, and neither prompt guard ran. The same happens when the person writes "do a pd". And the
claim guard matched only /pd and /lm, so a typed `/ms <game>` on a job another session holds went ahead.
**Fixed on lanes-next:** new `hooks/skill-lane-guard.py` (PreToolUse on Skill) puts pd, lm and ms skills through
the same two guards as a typed command, with the session's own id; `lane-claim-guard.py` now matches /ms too.
13 checks in hooks-test (skill guard 12, typed /ms 1). `[measured 2026-11-02, n=1]`

### Release audit for 0.99 (2026-11-02, dev PC): six holes in privacy and saving, all fixed

Tefa asked for leaks and lost work to be ruled out before 1.0. Probed on the dev PC, each fixed on lanes-next with
checks in the test suites:
- **The gh guard never opened files.** A body in `--body-file`, `-F`, `--notes-file`, `--input`, `@file`, a gist
  file, a release upload or `cat file | gh` went to GitHub unread (14 of 16 probe commands passed). Now every word
  of the command that names a file is opened and checked, a zip member by member; `gh label` and `gh variable` are
  covered too. `[measured 2026-11-02]`
- **Nothing stopped a session from skipping git's checks** (`--no-verify`, `commit -n`, a one-off
  `-c core.hooksPath=`), which skips the privacy guard's commit and push checks. Now refused, unless the privacy
  guard is switched off. `[measured 2026-11-02]`
- **A session summary naming the home folder** was refused by the privacy guard and then sat unsaved on the PC.
  session-log.py now writes `~` for the home folder before saving. `[measured 2026-11-02]`
- **A stash was invisible to the save light.** One from a 2026-10-23 tidy-up sat unseen for ten days in a lane root
  (it was backed up in full and cleared). The save light now names stashes. `[measured 2026-11-02, n=1]`
- **Uninstalling deleted the person's private word lists** (never-publish, private-words), so a reinstall's privacy
  guard ran without them, and git's machine-wide hook setting was left pointing at the deleted folder. The lists now
  stay; the hook setting is put back first. `[measured 2026-11-02]`
- **Two unzips** (Hand Freeze, OpenXR Simulator) would let a zip entry named with a drive letter land outside the
  folder. Refused now. `[inferred-static]`

Also checked, nothing wrong: every public repo's whole history (52 repos) and every clone's current files carry no
login, home path or private word in their TEXT (only made-up test names; pictures, programs and zips were not read
then, see the follow-up below); conversation copies stay on the PC; the session-logs
repo is private and clean; every place Lanes deletes files keeps a copy or acts only on its own temporary folders;
lane-claim and builds only undo their own commit after a refused push; downloaded zips cannot escape their folder.

**Not Lanes, found on the way (for Tefa):** commits made on the GitHub website carry Tefa's real e-mail address
unless GitHub's "Keep my email addresses private" setting is on. One such commit (2026-10-27) is public on the profile
repo; two on the private ideas repo are from 2026-10-28. Older private-repo history keeps the address by the
2026-10-25 decision.

### Release audit follow-up (2026-11-02, after 0.99.0): the guard never read pictures, programs or zips

The text check above was blind to anything binary, so a second sweep read every public repo's pictures, programs and
release downloads the way the new check does:
- **Blender writes the .blend file's full path into every rendered picture** (hidden text inside the PNG). 19
  progress pictures on the public Ashes weapons repo named the home folder and login this way. The current files
  were cleaned the same day (pixels unchanged); the history is cleaned in a copy, waiting for Tefa's push.
  `[measured 2026-11-02]`
- **Programs built on a PC keep that PC's folders** (the debug-file path inside an .exe or .dll), and model
  definitions inside a .pk3 can too. The two public Ashes release downloads carried the home folder this way;
  both were replaced with cleaned copies of the same size and re-checked after download. `[measured 2026-11-02]`
- **A code comment naming the home PC by its machine name** sat in ten public Village Scope downloads (one line of
  a script). Cleaned copies are ready, waiting for Tefa's upload. `[measured 2026-11-02]`
- **The profile repo's history** held Tefa's real e-mail on one website commit and a machine name in old notes;
  rewritten on Tefa's yes (Tefa ran the push). `[measured 2026-11-02]`
- **Fixed in the guard (0.99.1):** staged and pushed binaries are now read: a picture's hidden text exactly, other
  binaries as their readable strings (where a never-publish word may be chance and is let through), and zips member
  by member, three layers deep (a .pk3 inside a release zip). The gh guard uses the same check for release uploads.
  Checks in privacy-fixture.sh. `[measured 2026-11-02]`
- **Still open:** old history of about 31 public repos names the PCs by machine name in old notes (current files
  are clean). Cleaning it is Tefa's decision.

## 2026-11-03 — the ideas copier worked from a stale, locked ideas clone

- **What happened:** `ideas.py sync` reads the ideas clone named by `ideas =` in lanes.conf. On the dev PC that
  clone had three empty lock files left from 2026-11-01 and 2026-11-02, so every pull failed quietly and it fell 6
  commits behind. The sync then missed a just-filed idea, and re-copied ideas the home PC had already copied, with
  a new "copied" date; 14 game repos stopped mid-rebase on those clashes. In every clash the copy already on GitHub
  was the fuller one (it carried "Chosen by Tefa"), so it was kept. Nothing was lost. `[measured 2026-11-03]`
- **Also:** `sync <name>` wants the REPO name (`ashes-2063-weapons`); given the page name (`ashes-2063`) it says
  "nothing new" instead of "no such repo". `[measured 2026-11-03]`
- **To fix (open):** sync should pull its ideas clone first and stop with a plain line if that fails; a clash that
  differs only in the "copied" date should keep the GitHub copy by itself; an unknown name should be named.

### The BeG0nE rider died on a Ghost Hand file the game still held (2026-11-04, home PC, twice)
- **What happened:** at 21:25 and again at 22:46 the rider stopped. After filing a finished Ghost Hand recording it
  moved the file into `done\`, and that move sat outside the rider's safety net: the game still had the file open,
  Windows refused the move (`PermissionError`), and the whole loop ended. Everything after it went uncollected, the
  second time a whole headset run of Village. `[reported 2026-11-04, n=2]` by the home session.
- **Also:** on the OpenXR Simulator the Lua Ghost Hand recorder writes `game=?`, and the rider then asked for a video
  folder named `?`, which Windows does not allow (WinError 123). `[reported 2026-11-04]`
- **Fixed (lanes-fixes branch, 2026-11-05, dev PC; waits for the next tested bulk):** a held file is tried three
  times two seconds apart, then left for a later pass, which only retries the move and never files it twice; a
  "never got going" file that cannot be removed is left too; every pass now runs inside a net, so whatever fails in
  one pass is written to the rider's log and the next pass runs; `game=?` is named after the collector's one open run
  (the VR one when two run), else `unknown-game`, never `?`. New `tools/tests/rider_test.py` (17 checks, in the smoke
  test) holds a file open the way the game does. `[verified-numerically 2026-11-05, n=1]` on the dev PC; not yet on
  the home PC with a real game.

### The privacy guard refused NVIDIA's DLSS file in every Village build (2026-11-04, home PC)
- **What happened:** since 0.99.1 the guard reads the strings inside programs. NVIDIA's `nvngx_dlss.dll` (56 MB, in
  each Village build) holds a Linux home folder of one of NVIDIA's own build machines (`/home/<user>/...`),
  so every `builds.py snap` of Village was refused, and the home PC took the file out of b059-b062 by hand.
  `[reported 2026-11-04]`; reproduced on the dev PC with the copy in an older Village build `[measured 2026-11-05]`.
- **Fixed (lanes-fixes branch, 2026-11-05; waits for the next tested bulk):** inside a program's strings a `/home/`
  path is another maker's build machine and no longer refuses. Our PCs are Windows, so our own folders show as
  `C:\Users\<user>`, still refused; a `/home/` path of ours would hold our login, which the word check still refuses;
  pictures keep the full check. Two new checks in `privacy-fixture.sh` (38 pass), and the real NVIDIA file passes.
  `[verified-numerically 2026-11-05, n=1]`; the `builds.py snap visceral-re8-vr` run itself is for the home PC once
  the bulk is installed.
- **Left:** the guard is 820 lines, past the 800 soft limit; split its binary and zip reading into its own file,
  move-only, once the frozen test is over (Inspector I-0001, `status/code-health.md`).

### Neither PC ever recorded a session END on GitHub (2026-11-02 to 11-05, both PCs)
- **What happened:** the session-start line said for days that the other PC "has not reported a session end since
  2026-11-02", on both PCs. On the dev PC every end report since 11-02 began and none finished: 12 "began" lines and
  no "done" in this PC's end log `[measured 2026-11-05]`. The end report runs as the session closes (the SessionEnd
  hook) and first checks every clone on the PC, which takes about 36 s here with ~320 repos `[measured 2026-11-05]`;
  the session is gone before it gets to write `[inferred-static]`. Meanwhile the close-out box, which every session
  prints at its end and which already knows SAVED or NOT SAVED, never wrote anything to the board: on 2026-11-04 the
  home PC sent four "SAVED" close-outs and GitHub's record only ever showed new STARTs `[measured 2026-11-04, n=4]`.
- **Fixed (lanes-fixes branch, 2026-11-05; waits for the next tested bulk):** `handover.py close` now writes and
  pushes this PC's END record right after the box (one line under it says so), and marks the end report finished in
  the end log. The SessionEnd hook stays as a second chance. `--no-write` leaves the board alone. New checks in
  `handover-fixture.sh` (all pass): the close-out pushes its end, GitHub's record is an END, the end log says done.
  `[verified-numerically 2026-11-05, n=1]`; on the real board after the bulk is installed.
