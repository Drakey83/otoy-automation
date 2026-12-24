"""A repair that could not be applied is reported, not swallowed.

WHY THIS SUITE EXISTS. Meshy v5 (Multi) was rejected three times in one run for turning PBR on
without texturing. The healer read the rejection correctly, worked out which switch to flip,
went looking for it, and could not find it - because a wording change had it hunting a control
called 'texturingfirst'. It printed exactly that, to stdout, into a console log nobody opens.

What reached the screen was three identical failures with no sign the mechanism built to prevent
them had run at all. So the same defect was read as a site problem three times over, when the
name in that message gives it away instantly to anyone who sees it.

The lesson is not about texturing. It is that a self-healing layer whose misses are invisible
cannot be trusted to be working - "we have a healer for that" stays true on paper while being
false in fact. Every gap now travels to the card with the failure.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
failures = []


def read(f):
    return io.open(os.path.join(BASE, f), encoding="utf-8").read()


print("1. THE JOURNAL BEHAVES")
import oa_current_model as cm                                            # noqa: E402

cm.take_heal_gaps()                       # start clean
cm.note_heal_gap("first thing")
cm.note_heal_gap("first thing")
cm.note_heal_gap("second thing")
got = cm.take_heal_gaps()
if got != ["first thing", "second thing"]:
    failures.append(f"the journal did not dedupe or ordered wrongly: {got}")
else:
    print("   records, dedupes and keeps order")

# TAKEN, NOT READ. A note left behind would attach to a later model that had nothing to do with
# it - a wrong explanation is worse than the silence this replaces.
if cm.take_heal_gaps() != []:
    failures.append("taking the notes did not clear them, so they can land on the wrong model")
else:
    print("   and taking them clears them, so they cannot land on the next model")

# It must never be the thing that breaks a run.
try:
    cm.note_heal_gap(None)
    cm.note_heal_gap(object())
    print("   and it cannot raise, whatever it is handed")
except Exception as e:
    failures.append(f"note_heal_gap raised on odd input: {e}")

# A run must not accumulate forever.
for i in range(40):
    cm.note_heal_gap(f"note {i}")
kept = cm.take_heal_gaps()
if len(kept) > 4:
    failures.append(f"the journal kept {len(kept)} notes - it is unbounded")
else:
    print(f"   and it keeps only the last {len(kept)}")

print("2. THE HEALER WRITES TO IT")
fp = read("oa_form_prefill.py")
if "note_heal_gap(" not in fp:
    failures.append(
        "oa_form_prefill no longer records a heal gap. A miss that only prints is a miss "
        "nobody sees - that is the whole defect this replaced")
else:
    print("   the prerequisite healer records when it cannot find the switch")

# THE NAME MUST BE IN THE MESSAGE. That is what gives a wording bug away: "texturingfirst" is
# visibly wrong on sight, and a note saying only "could not heal" would have hidden it just as
# effectively as printing to a log.
# THE NAME MUST BE IN THE MESSAGE WHEN THERE IS ONE. This looked for "{needs}" in a fixed window
# of characters after `_msg =`, which broke the moment the message grew a second branch for the
# case where no name could be worked out at all — a check pinned to how the code is laid out
# rather than to what it says. Both branches are found and judged now.
# ANCHORED ON THE MESSAGE, not on where it sits. A window measured from the first `_msg =` broke
# twice: once when the message grew a branch, and again when a SECOND message (the ambiguous case)
# was added above it. What matters is that the switch name is interpolated into the sentence the
# card will show — so that is what is looked for, wherever it lives.
if "tried to turn on '{needs}'" not in fp or "the site says '{trigger}'" not in fp:
    failures.append(
        "the note no longer names the switch it looked for. The name is the evidence - without "
        "it the message says only that something failed")
else:
    print("   and names the control it looked for, which is the evidence")

print("3. A FAILURE CARRIES IT TO THE CARD")
w = read("oa_watcher.py")
if "take_heal_gaps(err)" not in w:
    failures.append(
        "the watcher no longer attaches heal gaps to a failure, so they stop reaching the "
        "screen and go back to living only in the console log")
else:
    print("   the watcher attaches them to the failure it reports")

# Attached BEFORE the update, or the card is told the error and the note goes nowhere.
i_take, i_update = w.find("take_heal_gaps(err)"), w.find("'failed', error=err, duration=dur")
if i_take < 0 or i_update < 0 or i_take > i_update:
    failures.append(
        "the notes are gathered after the card has already been told the error, so they never "
        "appear on it")
else:
    print("   before the card is told, not after")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: a repair that could not be applied reaches the screen")
