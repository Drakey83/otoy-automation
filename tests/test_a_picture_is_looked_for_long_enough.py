"""A result's picture is looked for long enough, a bad moment does not end the search, and
giving up says why.

REPORTED TWICE FROM ONE LIVE RUN, both times with the evidence attached — the generation open on
the site, finished, thumbnail plainly there:

    Emu v3.5 Image             c4ce9f76-04dd-4b73-9029-766319d776b5   624s to generate
    FLUX.2 [klein] 9B (LoRA)   beea2697-765b-478c-af1d-053e809ad186    33s to generate

Three of that run's fifty-eight successes ended as a green card with no picture at all.

THREE THINGS WERE WRONG, and only the first two are certainly the cause here.

  1. THE WINDOW WAS EIGHTEEN SECONDS — six tries, three seconds apart — shared with the six to
     eight other models in flight and the queue poll, all on the watcher's one connection. Miss
     it and the card stays blank for the rest of the run.

  2. ONE BAD MOMENT ENDED IT OUTRIGHT. The loop's `except` returned rather than continued, so a
     single error, on the first try of six, cost that model its picture permanently. This is the
     one that makes a slow lookup into a lost one.

  3. GIVING UP WAS SILENT, which is why this read as a fault in the CARD rather than in the
     lookup: a model whose picture was never found looked exactly like one that never finished.

AND AN HONEST LIMIT ON THE DIAGNOSIS. The second report does not fit "the picture was not ready
yet": it had taken 33 seconds and the record was long since complete. So either our exact
generation never appeared in the history search we do by model name, or it appeared without a
thumbnail_url. Nothing in the log could tell those apart, and they need opposite fixes — so the
give-up path now asks once more WITHOUT the queue id and says which of the two it was. The next
occurrence will name its own cause instead of needing to be guessed at.

THE QUEUE ID WAS ALSO IN MEMORY ONLY. It is the one field saying WHICH generation is ours, and it
was written straight into the results dict without saving — so the end-of-run pass could see it,
but a restarted app could not, and neither could anyone reading the log afterwards.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


src = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
fn = src[src.index("async def find_and_record_the_picture"):]
fn = fn[:fn.index(chr(10) + "async def ", 10)]

print("0. EVERY PATH THAT MARKS A SUCCESS ASKS FOR THE PICTURE")
# THE ACTUAL CAUSE, and it was not the timing. Three places in this watcher mark a model
# successful — the queue API reporting it completed, the job ageing out of the live queue, and
# confirmation from Usage History — and only the FIRST asked for a thumbnail. Eight of one
# run's 125 successes came out blank, and seven of the eight had no queue id: the fingerprint
# of the two callers that never got here.
#
# Checked by position rather than by reading the code, so a fourth path added later has to ask
# too. Anything within a short distance after the success counts as asking.
_lines = src.split(chr(10))
_marks = [i for i, l in enumerate(_lines) if "'success', duration=dur" in l]
_asks = [i for i, l in enumerate(_lines) if "find_and_record_the_picture(" in l]
chk("there are success paths to check (%d)" % len(_marks), len(_marks) >= 3,
    "the check found fewer paths than the three known ones, so it is measuring the wrong thing")
# COUNTED IN STATEMENTS, not in lines. The queue-API path explains itself at length between
# the two — a dozen lines of comment about matching by queue id — and a raw line distance
# called that path silent when it was the one path that always worked. Comments and blanks do
# not push the ask further away in any sense that matters.
def _statements_between(a, b):
    return sum(1 for l in _lines[a + 1:b]
               if l.strip() and not l.strip().startswith("#"))


_silent = [m + 1 for m in _marks
           if not any(a > m and _statements_between(m, a) <= 8 for a in _asks)]
chk("  every one of them asks for the picture", not _silent,
    "the success path(s) at line(s) %s record a success and never look for a thumbnail — a "
    "green card that says Confirmed and shows nothing, which is exactly how this was reported "
    "five times in one run" % _silent)
print()
# Comments explain the fix at length; a check that reads them passes on the prose.
code = re.sub(r"^\s*#.*$", "", fn, flags=re.M)

print("1. THE WINDOW IS LONG ENOUGH TO BE WORTH HAVING")
m = re.search(r"_waits = \(([^)]*)\)", code)
chk("the retry delays are stated as a schedule", bool(m),
    "back to a fixed sleep, so the window is however many tries times that number")
if m:
    waits = [float(x) for x in m.group(1).replace(" ", "").split(",") if x]
    total = sum(waits)
    chk("  the whole search lasts at least 90s (%ds over %d tries)" % (total, len(waits)),
        total >= 90,
        "eighteen seconds is what lost three pictures in one run, on generations that had "
        "taken ten minutes and were long since ready")
    chk("  and it backs off rather than hammering (%s…)" % waits[:4],
        waits[-1] > waits[0],
        "a longer window of tight retries multiplies the contention that caused this — the "
        "watcher has one connection and eight models share it")
    chk("  but still tries quickly at first (%ss)" % waits[0], waits[0] <= 3,
        "the ordinary case is a picture that is ready within a few seconds; making everything "
        "wait for a slow path is a regression for every model that was working")

print()
print("2. AND A BAD MOMENT DOES NOT END THE SEARCH")
_exc = code[code.index("except Exception"):]
_exc = _exc[:200]
chk("an error does not abandon the lookup", "return" not in _exc.split("await")[0],
    "one busy moment on the first of twelve tries throws away the other eleven — which is what "
    "made this permanent rather than merely slow")

print()
print("3. AND GIVING UP IS SAID OUT LOUD")
chk("running out of tries prints something", "[thumb]" in fn and "could not be found" in fn,
    "a silent give-up is indistinguishable from a model that never finished, which is exactly "
    "why a blank green card was read as a bug in the card")
chk("  and it says the end-of-run pass will try again",
    "end-of-run" in fn or "try again" in fn,
    "it reports a dead end when there is in fact another attempt coming, which invites somebody "
    "to go looking for a bug that is already handled")

print()
print("4. AND THE ID THAT IDENTIFIES THE GENERATION IS SAVED")
chk("the queue id goes through a setter", "dashboard.set_queue_id(" in src,
    "written straight into the results dict, so it never reaches the log — the field that says "
    "WHICH generation is ours, held in memory only")
dash = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
setter = dash[dash.index("def set_queue_id"):]
setter = setter[:setter.index("\n    def ", 5)]
chk("  and that setter persists it", "_save_log()" in setter,
    "it records the id and never writes it out, which is the state this replaced")
chk("  and does not rewrite the log when nothing changed",
    "== queue_id" in setter and "return" in setter,
    "the log is written on every confirmation whether or not the value moved — this file is "
    "written on a coalescing schedule precisely to avoid that")
chk("  and honours the edit phase", "edit_results if phase == 'edit'" in setter,
    "an edit-round result writes into the main results instead, so the edit view's cards stay "
    "blank and a main card gets an id that is not its own")

print()
print("5. AND THE GIVE-UP SAYS WHICH OF THE TWO THINGS HAPPENED")
# The message used to say only that nothing was found, and the two causes need opposite fixes:
# either the site has no history record under the name we search by, or it has records and none
# of them matches this run's queue id. A second report of this arrived with the generation
# visible on the site and finished, which ruled out "not ready yet" and left no way to tell the
# remaining two apart from the log.
chk("it asks again without the queue id before giving up", "queue_id=None" in fn,
    "the message names no cause, so the next occurrence is as undiagnosable as this one was")
chk("  and distinguishes 'no records for that name' from 'no record with that id'",
    "NO history records" in fn and "queue id" in fn,
    "both causes print the same sentence, which is what made two reports of this produce no "
    "more information than one")
# rindex, not index: `queue_id=None` is also the function's own default now, which sits
# ABOVE the loop — so the first occurrence proves nothing. What matters is that the LAST one,
# the deliberate id-less lookup, comes after the retries are exhausted.
chk("  and the extra request happens ONLY on the give-up path",
    fn.rindex("queue_id=None") > fn.index("for _try in range")
    and "queue_id=queue_id" in fn,
    "an extra lookup on the normal path doubles the traffic on the one connection every other "
    "model's lookup shares — which is what caused this class of failure in the first place")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
