#!/usr/bin/env bash
# lane-claim.sh - the per-job LIVE claim that stops /pd and /lm colliding on one job.
#
# 0.4.0 (2026-09-10): the tandem seat is gone. Pairing now happens INSIDE one /lm
# session (a background reader agent), so there is no second session to seat. One
# claim kind, LIVE, and nothing else.
#
# WHY THIS EXISTS (2026-09-06)
#   /pd and /lm are the SAME lane. Until today the only thing keeping them off one game
#   was a behavioural rule ("skip a game whose status file was touched today"), and naming
#   the game on the /pd command line overrode it. On one occasion a /pd named a project,
#   saw an /lm commit from 27 minutes earlier, judged that session finished, and undid its
#   fix. Git was fine; the collision was semantic, so no git rule could catch it. A claim
#   that is WRITTEN at session start and CHECKED by a script (and by a prompt hook) is
#   the structural version of that rule: the check is the same for every session, and the
#   override has to be typed by the user ("force"), never inferred by the model.
#
# THE CLAIM
#   One line in <board>/status/<project>.md, directly above the "OPEN (date):" line:
#
#       LIVE: /lm 2026-09-06 14:02 PC1
#       LIVE: <lane> <YYYY-MM-DD> <HH:MM> <machine label>
#
#   The machine label is this PC's plain name (see machine_label below), never the
#   computer's real name. Older claims may still carry a real name; they parse the same.
#
#   Taken by the session at its start (one commit, one push - the push IS the claim, and a
#   rejected push means someone else got there first). Released by the same session in its
#   write-up. A claim older than MAX_AGE_H hours is STALE: the session that wrote it most
#   likely died, so it warns but does not block, and the next taker replaces it.
#
#   Why in the status file and not a lock file: the status file is already the one
#   per-project file every lane reads at session start, gate-scan.sh already parses it from
#   origin/main in every SessionStart, and it lives in git, so the claim is visible from
#   BOTH machines and the whole history of who held what is in the log.
#
# COMMANDS
#   lane-claim.sh check   <prefix>...              exit 1 if any FRESH claim exists
#   lane-claim.sh take    <lane> <prefix> [--force] write the claim, commit, push
#   lane-claim.sh release <lane> <prefix> [--force] remove this lane's claim, commit, push
#   lane-claim.sh list                              every claim on origin/main
#
#   Options anywhere: --repo <path-to-board-clone>   --max-age <hours>   --no-fetch
#   `check` and `list` read origin/main only (fetch, never pull) so they are safe from anywhere.
#   `take` and `release` commit in the board's one copy on this PC (`board =` in lanes.conf), whatever
#   folder they are typed in (F-813, 0.146.1: the old words "from your own lane root" sent /pd windows
#   to a second copy of the board in their clone root, while every other tool wrote to the real one).

set -uo pipefail

MAX_AGE_H="${LANE_CLAIM_MAX_AGE_H:-12}"
REPO=""
FORCE=0
DO_FETCH=1
ORIG=("$@")
ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --repo)     REPO="$2"; shift 2 ;;
    --max-age)  MAX_AGE_H="$2"; shift 2 ;;
    --force)    FORCE=1; shift ;;
    --no-fetch) DO_FETCH=0; shift ;;
    *)          ARGS+=("$1"); shift ;;
  esac
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

CMD="${1:-}"; shift || true

# ---- where is the board? --------------------------------------------------
# Same resolution order as gate-scan.sh, and deliberately no built-in guesses:
#   --repo <path>, then $LANES_BOARD, then `board = <path>` in the config file,
#   then the current directory if it is itself a board clone.
if [ -z "$REPO" ]; then REPO="${LANES_BOARD:-}"; fi
if [ -z "$REPO" ]; then
  for conf in "${LANES_CONFIG:-}" "$HOME/.claude/lanes.conf" "$HOME/.config/lanes/lanes.conf"; do
    [ -n "$conf" ] && [ -f "$conf" ] || continue
    REPO=$(sed -n 's/^[[:space:]]*board[[:space:]]*=[[:space:]]*//p' "$conf" | head -1 |
           sed 's/[[:space:]]#.*$//; s/[[:space:]]*$//; s/^"//; s/"$//')   # a trailing "# note" is not the path (0.121.0)
    [ -n "$REPO" ] && break
  done
fi
if [ -z "$REPO" ] && [ -d "./status" ] && [ -d "./.git" ]; then REPO="."; fi
# F-813 (0.146.1): typed inside ANOTHER copy of the board (one in a lane's clone root): say which copy is used
if [ -n "$REPO" ] && [ "$REPO" != "." ] && [ -d "./status" ] && [ -e "./.git" ] \
    && [ "$(cd "$REPO" 2>/dev/null && pwd -P)" != "$(pwd -P)" ] \
    && [ "$(git -C . config --get remote.origin.url 2>/dev/null)" = "$(git -C "$REPO" config --get remote.origin.url 2>/dev/null)" ]; then
  echo "lane-claim: this folder is a second copy of the board; the board Lanes works in is the one lanes.conf names, and that one is used. Read and edit board files there, not here." >&2
fi
if [ -z "$REPO" ] || [ ! -d "$REPO/status" ]; then
  echo "lane-claim: no board found. Pass --repo <path>, set LANES_BOARD, or write" >&2
  echo "              board = /path/to/board-repo" >&2
  echo "            into ~/.claude/lanes.conf." >&2
  exit 2
fi

detect_role() {
  if [ -n "${GATE_ROLE:-}" ]; then echo "$GATE_ROLE"; return; fi
  local r="" conf
  for conf in "${LANES_CONFIG:-}" "$HOME/.claude/lanes.conf" "$HOME/.config/lanes/lanes.conf"; do
    [ -n "$conf" ] && [ -f "$conf" ] || continue
    r=$(sed -n 's/^[[:space:]]*role[[:space:]]*=[[:space:]]*//p' "$conf" | head -1 | sed 's/[[:space:]]#.*$//' |
        sed 's/[[:space:]][[:space:]]*#.*$//; s/[[:space:]]*$//; s/^"//; s/"$//')
    [ -n "$r" ] && break
  done
  echo "${r:-DEV}"
}

# ---- what this PC is CALLED in anything written down (0.24.0) -------------------------------
# Never the computer's real name: that breaks the naming rule (PROTOCOL.md section 12), and an
# outside audit of 0.22.0 found claims and reminders were writing it into the board and commits.
# The name comes from machine-name.py: chosen in /lanes:setup, or PC1, PC2 ... taken automatically.
# Kept inline, not in a shared file, because copies of these scripts are run on their own.
machine_label() {
  local conf v py here confs
  if [ -n "${LANES_CONFIG:-}" ]; then confs=("$LANES_CONFIG")   # a test's scratch file is the ONLY one
  else confs=("$HOME/.claude/lanes.conf" "$HOME/.config/lanes/lanes.conf"); fi
  for conf in "${confs[@]}"; do
    [ -f "$conf" ] || continue
    v=$(sed -n 's/^[[:space:]]*machine_name[[:space:]]*=[[:space:]]*//p' "$conf" | head -1 |
        sed 's/[[:space:]][[:space:]]*#.*$//; s/[[:space:]]*$//; s/^"//; s/"$//' | tr -cd 'A-Za-z0-9._-')
    [ -n "$v" ] && { echo "$v"; return; }
  done
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  if [ -f "$here/machine-name.py" ]; then
    for py in python3 python py; do
      command -v "$py" >/dev/null 2>&1 && "$py" -c "" >/dev/null 2>&1 || continue
      v=$(LANES_BOARD="${REPO:-${BOARD:-${LANES_BOARD:-}}}" "$py" "$here/machine-name.py" 2>/dev/null | tr -cd 'A-Za-z0-9._-')
      [ -n "$v" ] && { echo "$v"; return; }
    done
  fi
  echo "$1"   # last resort: the role (HOME, DEV ...), still never the computer's name
}

HOST=""   # worked out only by take/release: working it out can save a name and push machines.txt
MARK="LIVE"
NOW=$(date +%s)
MAX_AGE_S=$(( MAX_AGE_H * 3600 ))

fetch_ref() {
  REF=origin/main
  if [ "$DO_FETCH" -eq 1 ]; then
    git -C "$REPO" fetch -q --no-write-fetch-head origin 2>/dev/null || echo "lane-claim: warning - fetch failed, reading last-known origin/main" >&2
  fi
  git -C "$REPO" rev-parse --verify -q "$REF" >/dev/null 2>&1 || REF=HEAD
}

# classify_line "<LIVE line>" -> sets C_STATE (FRESH|STALE|MALFORMED), C_LANE, C_WHEN, C_HOST, C_AGE_H
classify_line() {
  local line="$1" lane d t host when
  C_STATE=MALFORMED; C_LANE=""; C_WHEN=""; C_HOST=""; C_AGE_H=""
  # LIVE: /lm 2026-09-06 14:02 PC1
  if [[ "$line" =~ ^(LIVE):[[:space:]]+(/[a-z]+)[[:space:]]+([0-9]{4}-[0-9]{2}-[0-9]{2})[[:space:]]+([0-9]{2}:[0-9]{2})[[:space:]]+([^[:space:]]+)[[:space:]]*$ ]]; then
    lane="${BASH_REMATCH[2]}"; d="${BASH_REMATCH[3]}"; t="${BASH_REMATCH[4]}"; host="${BASH_REMATCH[5]}"
    when=$(date -d "$d $t" +%s 2>/dev/null) || return 0
    C_LANE="$lane"; C_WHEN="$d $t"; C_HOST="$host"
    C_AGE_H=$(( (NOW - when) / 3600 ))
    if [ $(( NOW - when )) -lt "$MAX_AGE_S" ]; then C_STATE=FRESH; else C_STATE=STALE; fi
  fi
}

# claim_of_blob <prefix> -> prints the LIVE line from origin/main (empty if none)
# 0.131.0: a claim made on THIS PC that no open Claude window here holds any more (2026-12-02/03: finished sessions'
# claims stayed LIVE for hours and stopped the next /lm and Lanes' own update). Said in one line with the command that
# clears it; never released by itself, since a quiet window may still be working.
orphan_note() {
  nobody_holds "$1" && printf '%-28s        no open window on this PC holds it now: if that session is over, free it with: lane-claim.sh release %s %s --force\n' "" "$C_LANE" "$1"
  return 0
}

# this plugin's python program (path from its own folder), with a python that really runs; 9 = there is none
run_py() {
  local f py
  f="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../$1"; shift
  [ -f "$f" ] || return 9
  for py in python3 python py; do
    command -v "$py" >/dev/null 2>&1 && "$py" -c "" >/dev/null 2>&1 || continue
    "$py" "$f" "$@" >/dev/null 2>&1
    return $?
  done
  return 9
}

# the claim just read was made on this PC, and no window open here holds that project any more
nobody_holds() {
  local here
  here=$(machine_label_quiet)
  [ -n "$here" ] && [ "$C_HOST" = "$here" ] || return 1
  run_py hooks/project-guard.py held "$1"
  [ $? -eq 1 ]
}

# 0.141.2 (F-619): --force was taken at its word, though the rule at the top says only the person may type it. A living
# claim is taken over or thrown out only when the person typed "force" in this window, or nobody holds it any more. A
# window whose log cannot be read (exit 3) is believed, as before.
force_is_real() {
  run_py tools/said.py --word force
  [ $? -ne 1 ] || nobody_holds "$1"
}

machine_label_quiet() {   # this PC's chosen name from lanes.conf only: never picks or pushes one
  local conf confs v
  if [ -n "${LANES_CONFIG:-}" ]; then confs=("$LANES_CONFIG"); else confs=("$HOME/.claude/lanes.conf" "$HOME/.config/lanes/lanes.conf"); fi
  for conf in "${confs[@]}"; do
    [ -f "$conf" ] || continue
    v=$(sed -n 's/^[[:space:]]*machine_name[[:space:]]*=[[:space:]]*//p' "$conf" | head -1 |
        sed 's/[[:space:]][[:space:]]*#.*$//; s/[[:space:]]*$//; s/^"//; s/"$//' | tr -cd 'A-Za-z0-9._-')
    [ -n "$v" ] && { echo "$v"; return; }
  done
}

claim_of_blob() {
  git -C "$REPO" show "$REF:status/$1.md" 2>/dev/null | grep -m1 -E '^LIVE:' || true
}

report_one() {
  local prefix="$1" line="$2"
  if [ -z "$line" ]; then
    printf '%-28s NONE\n' "$prefix"
    return 0
  fi
  classify_line "$line"
  case "$C_STATE" in
    FRESH) printf '%-28s FRESH  %s since %s on %s (%sh ago) - the same lane is on this job NOW\n' "$prefix" "$C_LANE" "$C_WHEN" "$C_HOST" "$C_AGE_H"
           orphan_note "$prefix"; return 1 ;;
    STALE) printf '%-28s STALE  %s since %s on %s (%sh ago, >%sh) - that session most likely died; the next take replaces it\n' "$prefix" "$C_LANE" "$C_WHEN" "$C_HOST" "$C_AGE_H" "$MAX_AGE_H"; return 0 ;;
    *)     printf '%-28s MALFORMED  "%s" - expected "LIVE: /lane YYYY-MM-DD HH:MM machine"; treated as live until fixed\n' "$prefix" "$line"; return 1 ;;
  esac
}

case "$CMD" in
  check)
    [ $# -gt 0 ] || { echo "usage: lane-claim.sh check <prefix>..." >&2; exit 2; }
    fetch_ref
    rc=0
    for p in "$@"; do
      if ! git -C "$REPO" cat-file -e "$REF:status/$p.md" 2>/dev/null; then
        printf '%-28s NO STATUS FILE on %s\n' "$p" "$REF"
        continue
      fi
      report_one "$p" "$(claim_of_blob "$p")" || rc=1
    done
    exit $rc
    ;;

  list)
    fetch_ref
    any=0
    while IFS= read -r f; do
      p=$(basename "$f" .md)
      [ $# -eq 0 ] || [[ " $* " == *" $p "* ]] || continue     # list <project ...>: only those (F-738)
      line=$(claim_of_blob "$p")
      [ -n "$line" ] || continue
      any=1
      report_one "$p" "$line" || true
    done < <(git -C "$REPO" ls-tree --name-only "$REF" status/ | grep -E '\.md$' | grep -v '_headlines-archive\.md')
    [ "$any" -eq 1 ] || echo "(no LIVE claims on $REF)"
    exit 0
    ;;

  take|release)
    # 0.138.1 (F-524, F-527): in the same queue as every other save to this board. gitsave.py runs this very script
    # again as its child while it holds the queue (the name in LANES_GIT_HOLD says we are that child).
    # Git Bash turns an argument like /pd into a folder path on its way to a Windows program; not these ones.
    if [ -n "${LANES_CLAIM_IN_TURN:-}" ]; then unset MSYS2_ARG_CONV_EXCL
    elif [ -f "$(dirname "$0")/gitsave.py" ]; then
      for py in python3 python py; do
        command -v "$py" >/dev/null 2>&1 && "$py" -c "" >/dev/null 2>&1 || continue
        MSYS2_ARG_CONV_EXCL="${1:-/pd}" LANES_CLAIM_IN_TURN=1 exec "$py" "$(dirname "$0")/gitsave.py" run "$REPO" -- "${BASH:-bash}" "$0" "${ORIG[@]}"
      done
    fi
    # fetch + rebase, never `git pull`: a fetch of another window in this clone makes a pull say "Cannot rebase onto
    # multiple branches" (F-562, tools/gitsave.py)
    level_with_github() {
      git -C "$1" fetch -q --no-write-fetch-head 2>/dev/null && git -C "$1" rebase -q '@{u}' >/dev/null 2>&1 && return 0
      git -C "$1" rebase --abort >/dev/null 2>&1
      return 1
    }
    # F-025 (Workshop 2026-11-24): a release was refused once while another Lanes save held the clone for a moment
    # (git's index.lock); the retry a second later worked. Wait for such a save, a few seconds at most.
    pull_waiting() {
      local tries=0 gitdir
      gitdir="$(git -C "$1" rev-parse --absolute-git-dir 2>/dev/null)"
      while :; do
        level_with_github "$1" && return 0
        tries=$((tries + 1))
        [ "$tries" -ge 6 ] && return 1
        [ -n "$gitdir" ] && [ -e "$gitdir/index.lock" ] || [ "$tries" -lt 2 ] || return 1
        sleep 1
      done
    }
    HOST="$(machine_label "$(detect_role)")"
    lane="${1:-}"; prefix="${2:-}"
    [[ "$lane" =~ ^/[a-z]+$ ]] && [ -n "$prefix" ] || { echo "usage: lane-claim.sh $CMD </lane> <prefix> [--force]" >&2; exit 2; }
    file="status/$prefix.md"
    [ -f "$REPO/$file" ] || { echo "lane-claim: $REPO/$file does not exist" >&2; exit 2; }

    # A dirty status file here means another session is mid-edit in THIS root - the one
    # thing the one-root-per-lane rule exists to prevent. Stop, do not stash, do not pull.
    if ! git -C "$REPO" diff --quiet -- "$file" || ! git -C "$REPO" diff --cached --quiet -- "$file"; then
      # F-812 (0.146.1): the editor is often the releasing session itself (it wrote its last board lines, then let go);
      # "another session is editing it" sent it looking for a window that did not exist. Say the way out.
      echo "lane-claim: $file has uncommitted changes in this copy of the board - this session's own last edits, or another window's. Not touching it." >&2
      echo "lane-claim: if they are yours, save them first, then run this again:  python \"$(dirname "$0")/gitsave.py\" save board -m \"<what changed>\" -- $file" >&2
      exit 1
    fi
    CLEAN_PATH=1
    if [ -n "$(git -C "$REPO" status --porcelain --untracked-files=no 2>/dev/null)" ] \
        && ! [ -e "$(git -C "$REPO" rev-parse --git-dir)/rebase-merge" ] && ! [ -e "$(git -C "$REPO" rev-parse --git-dir)/rebase-apply" ] \
        && ! [ -e "$(git -C "$REPO" rev-parse --git-dir)/MERGE_HEAD" ]; then
      CLEAN_PATH=0     # another window's unsaved files elsewhere in this clone: claim without the working tree (below)
    elif ! pull_waiting "$REPO"; then
      echo "lane-claim: git pull --rebase refused in $REPO (dirty tree or conflict). That is git protecting someone else's work - resolve or use a different clone." >&2
      # 0.130.0: one window's unsaved board edit blocked every other window's claim (2026-12-03, f4decomp). Name what is
      # unsaved and a clean copy of the board on this PC to claim through instead.
      dirty=$(git -C "$REPO" status --porcelain 2>/dev/null | head -3 | sed 's/^...//' | tr '\n' ' ')
      [ -n "$dirty" ] && echo "lane-claim: unsaved there (another window's work, leave it): $dirty" >&2
      for alt in "$HOME"/github-backups*/"$(basename "$REPO")" "$HOME/$(basename "$REPO")"; do
        [ -d "$alt/.git" ] || continue
        [ "$(cd "$alt" && pwd -P)" = "$(cd "$REPO" && pwd -P)" ] && continue
        if [ -z "$(git -C "$alt" status --porcelain 2>/dev/null)" ]; then
          echo "lane-claim: a clean copy of the board: run the same command with --repo \"${alt/#$HOME/\~}\"" >&2
          break
        fi
      done
      exit 1
    fi

    stamp="$(date '+%Y-%m-%d %H:%M')"
    if [ "$CMD" = take ]; then
      msg="claim: $lane live on $prefix ($HOST $stamp)"
    else
      msg="claim: $lane released $prefix ($HOST $stamp)"
    fi
    # CONVENTIONS.md -> "Every commit says which lane wrote it". These commits are
    # GENERATED, so they can never adopt the rule by a session reading it - the
    # trailer has to be emitted here. Without it /gs check 8's coverage carries a
    # permanent ceiling below 100% that is not any lane's fault and reads as
    # non-adoption on every sweep. $lane already holds the command name ("/pd"),
    # $prefix the project, which is exactly the trailer's shape.
    msg="$msg

Lane: $lane $prefix"

    # decide_claim <copy of the status file>: refuse (exit) when the claim may not be taken or released
    decide_claim() {
      existing=$(grep -m1 -E "^$MARK:" "$1" || true)
      if [ -n "$existing" ]; then
        classify_line "$existing"
        if [ "$FORCE" -eq 1 ] && [ "$C_STATE" = FRESH ] && ! force_is_real "$prefix"; then
          echo "REFUSED: $prefix is claimed - \"$existing\" (FRESH), and nobody typed \"force\" in this window. Only the user takes over a living session: they type \"$lane force $prefix\"." >&2
          exit 1
        fi
        if [ "$CMD" = take ] && [ "$FORCE" -eq 0 ] && { [ "$C_STATE" = FRESH ] || [ "$C_STATE" = MALFORMED ]; }; then
          echo "REFUSED: $prefix is claimed - \"$existing\" ($C_STATE). The same lane is already on this job. Wait for it to finish, or the user types \"$lane force $prefix\" to take over." >&2
          exit 1
        fi
        if [ "$CMD" = release ] && [ "$FORCE" -eq 0 ] && [ "$C_LANE" != "$lane" ] && [ "$C_STATE" = FRESH ]; then
          echo "REFUSED: the claim on $prefix belongs to $C_LANE (\"$existing\"), not $lane. Not releasing someone else's live session." >&2
          exit 1
        fi
      elif [ "$CMD" = release ]; then
        echo "lane-claim: no LIVE claim on $prefix - nothing to release."
        exit 0
      fi
    }

    # rewrite_claim <status file in> <file out>: drop any LIVE line; for take, insert the new one above the first
    # OPEN line (or, failing that, after the first "## " heading, or at the top).
    rewrite_claim() {
      local src="$1" tmp="$2"
      awk -v cmd="$CMD" -v mark="$MARK" -v newline="$MARK: $lane $stamp $HOST" '
        $0 ~ ("^" mark ":") { next }
        cmd=="take" && !done && /^OPEN[[:space:]]*\(/ { print newline; done=1 }
        { print }
        END {
          if (cmd=="take" && !done) { }
        }' "$src" > "$tmp"
      if [ "$CMD" = take ] && ! grep -q -E '^LIVE:' "$tmp"; then
        # no OPEN line: put it after the first heading, else at the top
        awk -v newline="LIVE: $lane $stamp $HOST" '
          !done && /^## / { print; print ""; print newline; done=1; next }
          { print }
          END { if (!done) print newline }' "$src" > "$tmp"
        if ! grep -q -E '^LIVE:' "$tmp"; then { printf '%s\n' "LIVE: $lane $stamp $HOST"; cat "$src"; } > "$tmp"; fi
      fi
    }

    claimed_said() {
      if [ "$CMD" = take ]; then
        echo "CLAIMED: LIVE: $lane $stamp $HOST -> $file (pushed). Release it in your write-up: lane-claim.sh release $lane $prefix"
        # 0.138.1 (F-538): this window now holds the game on this PC, its board page and saved prompt included
        PG="$(dirname "$0")/../hooks/project-guard.py"
        for py in python3 python py; do
          command -v "$py" >/dev/null 2>&1 && "$py" -c "" >/dev/null 2>&1 || continue
          [ -f "$PG" ] && MSYS2_ARG_CONV_EXCL='*' "$py" "$(cygpath -m "$PG" 2>/dev/null || echo "$PG")" claim-project "$prefix" "$lane" 2>/dev/null
          break
        done
      else
        echo "RELEASED: $lane no longer claims $prefix (pushed)."
        # 0.119.1: the project guard's hold on this project ends with the claim (Developer PC, 2026-11-20)
        # 0.133.0: (1) `python3` on Windows is often the Store's stub: found, but it runs nothing, and the loop
        # stopped at it, so the hold was NEVER given back (2026-12-09 and 12-10: "the claim said NONE, the guard said
        # taken"). Each candidate must really run. (2) The window also gives back its clash-guard locks (the game
        # lock of /lm and /ms) through letgo.py: a released claim means the run is over.
        PG="$(dirname "$0")/../hooks/project-guard.py"
        LG="$(dirname "$0")/letgo.py"
        for py in python3 python py; do
          command -v "$py" >/dev/null 2>&1 && "$py" -c "" >/dev/null 2>&1 || continue
          [ -f "$PG" ] && "$py" "$PG" release-project "$prefix" 2>/dev/null
          [ -f "$LG" ] && "$py" "$LG" "$prefix" 2>/dev/null
          break
        done
      fi
    }

    if [ "$CLEAN_PATH" -eq 0 ]; then
      # 0.131.0: another window's unsaved work elsewhere in this clone stopped the pull, and so every claim (2026-12-03,
      # f4decomp). The claim touches one file only, so it is committed straight onto GitHub's copy of the board
      # without the working tree: nothing of the other window's is read, moved or stashed.
      for attempt in 1 2 3; do
        git -C "$REPO" fetch -q --no-write-fetch-head origin 2>/dev/null || { echo "lane-claim: GitHub could not be reached." >&2; exit 1; }
        base=$(git -C "$REPO" rev-parse -q --verify 'origin/main^{commit}') || { echo "lane-claim: no origin/main in $REPO" >&2; exit 1; }
        src=$(mktemp); tmp=$(mktemp); idx=$(mktemp -u)
        git -C "$REPO" show "$base:$file" > "$src" 2>/dev/null || { echo "lane-claim: $file is not on GitHub's copy" >&2; exit 2; }
        decide_claim "$src"
        rewrite_claim "$src" "$tmp"
        if cmp -s "$src" "$tmp"; then echo "lane-claim: nothing changed on $file."; rm -f "$src" "$tmp"; exit 0; fi
        blob=$(git -C "$REPO" hash-object -w --path "$file" "$tmp")
        GIT_INDEX_FILE="$idx" git -C "$REPO" read-tree "$base"
        GIT_INDEX_FILE="$idx" git -C "$REPO" update-index --cacheinfo "100644,$blob,$file"
        tree=$(GIT_INDEX_FILE="$idx" git -C "$REPO" write-tree)
        commit=$(git -C "$REPO" commit-tree "$tree" -p "$base" -m "$msg")
        rm -f "$src" "$tmp" "$idx"
        if [ -n "$commit" ] && git -C "$REPO" push -q origin "$commit:refs/heads/main" 2>/dev/null; then
          git -C "$REPO" fetch -q --no-write-fetch-head origin 2>/dev/null
          git -C "$REPO" merge -q --ff-only origin/main 2>/dev/null \
            || echo "lane-claim: this clone holds another window's unsaved work, so it was left behind GitHub; its own next pull brings the claim in." >&2
          claimed_said
          exit 0
        fi
      done
      echo "lane-claim: push rejected 3 times on $file - giving up; check origin/main by hand." >&2
      exit 1
    fi

    attempt=0
    while :; do
      attempt=$((attempt+1))
      decide_claim "$REPO/$file"
      tmp=$(mktemp)
      rewrite_claim "$REPO/$file" "$tmp"
      # Preserve the file's own line endings (this repo checks out CRLF on Windows).
      if head -c 4000 "$REPO/$file" | grep -q $'\r'; then sed -i 's/\r$//; s/$/\r/' "$tmp"; fi
      cp "$tmp" "$REPO/$file"; rm -f "$tmp"

      git -C "$REPO" add -- "$file"
      if git -C "$REPO" diff --cached --quiet -- "$file"; then
        echo "lane-claim: nothing changed on $file."
        exit 0
      fi
      git -C "$REPO" commit -q -m "$msg" -- "$file" || { echo "lane-claim: commit failed" >&2; exit 1; }

      if git -C "$REPO" push -q 2>/dev/null; then
        claimed_said
        exit 0
      fi

      # Push rejected: someone landed first. Undo OUR commit (only this file is touched),
      # rebase onto theirs, and look again - if they claimed the game, we lost the race.
      git -C "$REPO" reset -q --soft HEAD~1
      git -C "$REPO" restore --staged --worktree -- "$file" 2>/dev/null || git -C "$REPO" checkout -q HEAD -- "$file"
      if ! level_with_github "$REPO"; then
        echo "lane-claim: push rejected and the rebase after it failed - leaving $REPO as is. Run git status there." >&2
        exit 1
      fi
      if [ "$attempt" -ge 3 ]; then
        echo "lane-claim: push rejected 3 times on $file - giving up; check origin/main by hand." >&2
        exit 1
      fi
      # loop: re-read the file (now at origin/main) and re-apply
    done
    ;;

  *)
    sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
