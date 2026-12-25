---
description: "(Menu-o-matiC) Replays or records a game's menu route from launch to play; launching stays with /lm."
---

`/menu` — **Menu-o-matiC and Move-o-matiC.** Walks an app's menus by itself, and moves a character or car along a
recorded route: start it, get through the intro, the title screen and
the menus to where the work happens, and quit through the menu at the end. Built for game modding, where one
session walks the same menus dozens of times.

**Role: Tester** (one-PC roles, 0.120.0, PROTOCOL §50): the first reply of this window says so in one line, beside the version line: `🎮 Tester — the only role that starts a game, the headset or VR Bench`.

The tool is `python "${CLAUDE_PLUGIN_ROOT}/tools/menu-o-matic/menu_o_matic.py"`, below `mom`. Its own `README.md`
beside it explains the route format. Windows only; needs Pillow (`python "${CLAUDE_PLUGIN_ROOT}/tools/safe_get.py" get pip:python-base`).

> Since 0.66.0 `/lm` drives with this tool's routes first and keeps what it learns per app (`KNOWN.md`, below);
> fast direct driving (`commands/lm.md` §5b) is for the stretches no route covers yet.

## Which lane may use it

- **`/lm`**: yes, all of it, including routes that launch the app (typing `/lm` is the go-ahead to launch).
- **`/ms`**: only if the person asks for it in that session; the person is the hands there.
- **`/pd`, `/gr`, `/sr`, `/gs`**: never run it. They must not launch or drive anything. They may read and edit route
  files.
- Keys only ever go to the named window: the tool brings it to the front before every key and every picture, and
  stops with an error if it cannot. Do not work around that error; find out what is in the way.

## First time on a game: set it up WITH the person

**Before anything else: the game runs in a window, and the person has said so.** Run `mom windowcheck <window>`. If the check cannot tell, ask whether it is windowed at all; no recording, replay or modding until it is, because a fullscreen game hides the session from them. Once it measures as windowed, never ask whether they can see the session (they place the windows themselves); at most ask, without waiting, whether a new window looks the right size. Ask ONCE per game: store their yes with `mom windowcheck <window> --route <route.json> --confirmed`; after that, only measure. (`/lm` §4b has the details.)

Never start by guessing buttons. Poking at a game until something works costs whole sessions and gives wrong
conclusions (a car tapped forward for half an hour that needed the throttle HELD). Do this once per game, together;
the tool's `README.md` → "Setting a game up" has the detail:

1. **Save point:** ask the person to play past the tutorials to a save that always loads in the same spot, and
   which slot it is. Keep their answers with `mom note <route.json> "..."`.
2. **Menus: three goals per game**, each recorded on its own, the quickest way through: **launch → gameplay**,
   **launch → key bindings** (picture the pages, read them once, store the keys in the route's `controls`), and
   **gameplay → desktop**. Record them in this order: goal 1, quit; goal 2, quit; then drive into gameplay with
   goal 1, have them press Home and work back out for goal 3. Replay each goal once before recording the next.
3. **Controls:** ask for the minimum buttons to move and look, and how they behave (held or tapped, how long).
4. **Input check:** `mom probe <window> <key> --seconds 1.5 --region x,y,w,h [--watch-file <mod log>]` for each
   control, on a spot they point at. A key that reaches the game shows there even when nothing seems to happen.
5. **First, a rehearsal (the first recording of a game only).** Ask them to launch the game once themselves,
   when they are ready, and play the route with nothing recording, noting every button each screen needs.
   The recording then has no mistaken presses and no guessing. Say "LISTENING" only once the recorder is live.
6. **They play the route once while `mom record <window> <route.json>` runs, with three keys:** Home = start
   (may be pressed before the game starts, so skippable logos are caught), Page Down = "the next key I press is a
   step" (a picture of the screen is taken and exactly that one key is recorded), End = stop. Nothing else is
   recorded; if it goes wrong, record the goal again. Never the number pad, where our own mods keep their hotkeys. Then `mom mark-image <route.json> N <name> --region x,y,w,h` for each marker, choosing the
   region together. For movement, use `move_o_matic.py` (same commands plus `hold` and `turn`).

   Also teach State-o-matiC the screens that fool it (`state_o_matic.py teach <window> states.json <state> --region ..`):
   menus with a moving 3D scene behind them, and gameplay where nothing moves.

Only after that, run it yourself as often as the tests need. **Not sure what the game is doing?**
`state_o_matic.py watch <window> [--poke <key>] [--states states.json]` says menu, loading, cutscene or gameplay, with the reason.

## Keep what each game teaches you (0.66.0)

Every app's route folder holds a `KNOWN.md`: how a launch starts (which program build and which of our files it loads, and the log line that shows it: check it before believing a mod result; F-121), menu screens and the button for each, controls that work (held or
tapped, how long), the save spot, hazards, what failed, and ideas for the tool. `mom known <folder>` prints it with
the route map (and makes it from a template the first time); `mom known <folder> --add <Section> "..."` adds a dated
line. Read it before every launch; add to it the same session something new is learned; fix a broken route then and
there; and when the tool was missing something, improve it. Only app facts: route folders are often public.
PROTOCOL §22.

## A map of routes per game (0.34.0)

Record more than "launch to gameplay": each route has a start and an end (`mom new ... --from closed --to keybindings`), and `mom routes <folder>` lists a game's map. Early on, record `closed -> keybindings` too: it ends with `picture` steps (`mom add FILE --picture NAME`); read those pictures once and store the keys in the route's `controls`, so no later session has to ask for them. Movement routes follow the same idea: short named trips from a spot the game can restore.

## The rule that keeps it cheap

**Look big once, then only at small patches.** A full screenshot is about 1,200 input tokens at 1280×720; a
half-size one about 300; the patch around a menu often under 100. So:

1. **A route exists?** Look for `routes/<project>/*.json` in the project's control profile or notes. Run it:
   `mom run <route.json> --lost-dir <scratch folder>`. Exit **0**: you are there, no picture was needed.
2. **Exit 3 (gone) or 4 (not responding):** the game crashed, never started, or hung. That is a problem with the
   build or the install, not with the route: read the project's own logs, not the screen.
   **Exit 5 (ask):** the route wants to start something other than a Steam game, and this PC was never asked. Show the
   person exactly what `would_start` says and ask; only on their yes `mom allow <route.json>`, then run it again.
3. **Exit 2 (lost):** the JSON's `reason` says whether the picture was **frozen** or just **different**, and it names
   the checkpoint, its note and two pictures. A frozen picture points at the game or the mod, like exit 3 and 4.
   Otherwise read the **small patch first** (`lost-patch.png`). Only if the patch does not explain it, read the half-size `lost-full.png`. Usual causes: a
   pop-up (a firewall prompt, a news screen), a slower load (rerun with a longer `--timeout`), or the app changed.
   Fix it by hand with `mom press`, then continue with `mom run <route> --from <next step>`. If the app has changed
   for good, re-record that part.
4. **No route yet? Record one while you walk it:**
   - `mom new <route.json> --game "<name>" --window "<part of the window title>" --route <name>`, and
     `mom add <route.json> --launch <how it starts>` if it should start the app.
   - `mom look <window> <file> --scale 0.5` **once**, to see the first screen.
   - `mom press <window> <key> --route <route.json> --changed <crop.png>`: the key is recorded, and the tool saves
     only the patch that changed (it ignores anything that moves by itself). **Read the crop, not the screen.**
   - `mom look <window> <crop.png> --region x,y,w,h` to see that patch again after the next key.
   - A menu that needs the mouse: `mom click <window> x,y --route <route.json>` (x,y as fractions of the window).
   - When a screen is reached, `mom mark <window> <route.json> <name> --region x,y,w,h --note "<what it shows>"`.
     Pick a patch of **text or icons that does not animate**; the note is what a later session reads when lost.
   - Take a bigger picture again only when the patches stop making sense (a new screen, a pop-up).
   - If a key is sometimes ignored because a screen is still fading in, add `"repress": 4` to the wait step after
     it in the route file: the tool presses that key again every 4 seconds until the screen arrives.
5. **Save the route** with the project's control profile (`routes/<project>/<route>.json`) and commit it, **only when `menu_o_matic.py share` says SHARE** (the routes folder is the person's own repo; 0.135.7, F-023: a newcomer's routes and KNOWN.md stay on their PC unless they set up their own repo, never in someone else's). A route
   holds fingerprints only, never a picture of the app, so it is safe to publish. **Never commit the screenshots.**

## Report

Say in one line which route ran and how far it got ("launch → main menu → city, 0 pictures"), or where it got lost
and what fixed it. A lost checkpoint that needed a fix is worth a line in the project's notes, so the route can be
repaired.
