"""A run is not finished while a card still has no verdict.

Reported live, at the end of a thirty-three model run:

    "My run just ended before all of the generations had completed, the 'success pop up' popped
     up and not all of the queue cards even have thumbnails because they were still generating."

The board it stopped on had one row at 'running' and three at 'success_pending' — exactly the
four cards with no thumbnail. The completion popup, the summary, the failure write-up and the
Slack report all went out about a run that was still going.

WHY IT COULD HAPPEN. The end-of-run drain waited on `load_pending_confirmations()` — the list
of generations whose confirmation is outstanding. That is not the same set as the cards with no
verdict, and it is the cards the owner is looking at. A row can be at 'running' with nothing in
that list, and then the drain sees an empty list and calls the run done.

Two sources of truth for "is this run finished" is one too many. This checks the drain consults
both, and that a wedged card still cannot hold a finished run open forever — the escape is what
keeps the fix from turning a four-card straggle into a forty-minute wait.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
start = src.index("async def _wait_for_the_last_generations")
drain = src[start:start + 6000]

print("THE DRAIN ASKS THE BOARD, NOT ONLY THE PENDING LIST")
chk("it reads the board's own unresolved rows",
    "dashboard.results" in drain and "_unsettled" in drain,
    "it can only see generations it is already tracking")
chk("  and counts BOTH states a card can be stuck in",
    "'running'" in drain and "'success_pending'" in drain,
    "success_pending is a card with no verdict just as much as running is")
_break = re.search(r"if _stop_requested\(\) or \((.*)\):", drain)
chk("  the finish condition needs both to be empty", bool(_break), "the break was rewritten")
if _break:
    cond = _break.group(1)
    chk("    the pending list is empty: %r" % cond, "not _pending" in cond)
    chk("    AND the board has nothing unresolved", "_unsettled" in cond and " and " in cond,
        "an `or` here would finish on either, which is the bug")
# CODE ONLY — the comment above the loop quotes the call by name while explaining it.
_calls = [L for L in drain.splitlines()
          if "load_pending_confirmations()" in L and not L.strip().startswith("#")]
chk("  and the pending list is fetched ONCE per tick, not three times: %d" % len(_calls),
    len(_calls) == 1, "each call re-reads a file; the tick runs every five seconds")

print("\nAND STOP STILL MEANS STOP")
chk("pressing Stop breaks out immediately", "_stop_requested() or" in drain,
    "making someone who pressed Stop wait out a drain is the opposite of what Stop means")

print("\nBUT A WEDGED CARD CANNOT HOLD A FINISHED RUN OPEN")
# Without this, the fix above trades one complaint for a worse one: a row that will never
# resolve would keep a completed run sitting there for the full forty-minute deadline.
chk("there is an escape when nothing is pending and nothing moves",
    "_unsettled_since >" in drain)
chk("  bounded by a wait shorter than the drain deadline",
    "6 * 60" in drain and "40 * 60" in drain,
    "the escape must be well inside the backstop or it never fires")
chk("  and it says so rather than exiting quietly",
    "have not moved in six minutes" in drain)
chk("  and it only applies with an EMPTY pending list",
    "if not _pending and time.time() - _unsettled_since" in drain,
    "a generation the site is still working on is not wedged")

print("\nAND THE TIMER RESTARTS WHENEVER THE BOARD MOVES")
# Otherwise a run that resolves a card every five minutes would still be declared wedged.
chk("progress resets the six-minute clock",
    "_last_unsettled, _unsettled_since = _unsettled, time.time()" in drain)
chk("  and that reset is guarded on the board actually changing",
    "if _unsettled != _last_unsettled" in drain,
    "resetting every tick would mean the escape never fires")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
