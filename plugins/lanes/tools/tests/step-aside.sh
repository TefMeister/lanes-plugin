#!/usr/bin/env bash
# step-aside.sh - read by the two test sets (smoke-test.sh, hooks-test.sh), after they have found their Python ($PY).
# The set waits until no game runs before it starts, and looks again on the way: a game started halfway gets the processor
# to itself, and no new test starts until it is closed (F-824, 0.146.3). LANES_GENTLE_WAIT_S=0: beside the game, on purpose.
GENTLE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/gentle.py"
LOOK_AGAIN_S=30        # seconds between two looks on the way
LOOKED_AT=$SECONDS
"$PY" "$GENTLE" shell $$ "the Lanes test set" --until-closed || { echo "FAIL: a game never closed, the tests did not run"; exit 1; }
export LANES_GENTLE=1                                       # F-523: what this set starts does not wait a second time

# held: waits here while a game runs; costs nothing when it looked less than LOOK_AGAIN_S ago
held() {
  [ $((SECONDS - LOOKED_AT)) -lt "$LOOK_AGAIN_S" ] && return 0
  "$PY" "$GENTLE" hold "the Lanes test set" || { echo "FAIL: a game never closed, the tests did not go on"; exit 1; }
  LOOKED_AT=$SECONDS
}
