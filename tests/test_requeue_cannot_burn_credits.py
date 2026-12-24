"""No model can be put back in the queue an unlimited number of times.

WHY THIS IS A CREDIT PROBLEM, not a tidiness one. Every re-queue submits to the site again, and
every submission spends real credits. A loop with no ceiling is a loop that spends money until
somebody notices — overnight, with nobody watching, which is the documented way to run this.

THE RULE THE CODE MEANT, and still means: a TRANSIENT failure ("high demand, try again in a few
moments") is the site having a moment, not this model failing, so it must not consume one of the
model's three real attempts. Three bad minutes should not permanently give up on a healthy model.

WHAT IT DID INSTEAD. "Does not consume an attempt" was written as "is not counted at all":

    if transient or under_the_cap:
        re-queue

so a transient re-queued unconditionally, for ever. If the site spent a night answering "high
demand" — precisely the condition that branch exists for — one model looped all night.

THIS PROJECT HAS FIXED "RETRIES FOREVER" THREE TIMES ALREADY, in three different branches, each
time after it happened, each fix bounded to the branch it was found in; two of those fixes carry
comments saying so. That is what makes this worth a test rather than a fourth patch: what is
asserted here is that every path asks ONE shared rule, and that the rule has a ceiling on both
kinds of failure.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_watcher                                            # noqa: E402
from oa_learning import MAX_MODEL_ATTEMPTS                   # noqa: E402

SRC = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()


print("1) BEHAVIOUR — a site that never stops saying 'try again' does not run for ever")
# The real classifier decides what TRANSIENT means; this is its own wording, so the test is
# exercising the same path a real run would.
TRANSIENT_ERR = "The service is experiencing high demand. Please try again in a few moments."
oa_watcher._model_transient_counts.clear()
oa_watcher._model_fail_counts.clear()

allowed = 0
for _i in range(200):
    requeue, note = oa_watcher._may_requeue("A Model", TRANSIENT_ERR)
    if not requeue:
        break
    allowed += 1
else:
    allowed = 999

chk(f"a transient failure stops being re-queued ({allowed} times, then stopped)",
    allowed < 200,
    "it re-queued 200 times without stopping — each one submits to the site and spends credits")
chk(f"  and the ceiling is generous, not stingy ({allowed})",
    allowed >= MAX_MODEL_ATTEMPTS,
    "a transient must not be as strict as a real failure, or a site hiccup gives up on a "
    "healthy model")
chk("  the refusal explains which ceiling was hit",
    "transient" in note.lower(),
    f"the message said {note!r} — at 3am, 'gave up' and 'gave up for a different reason' "
    f"need telling apart")

print("\n2) AND A TRANSIENT STILL DOES NOT SPEND ONE OF THE THREE REAL ATTEMPTS")
# The original reasoning is right and must survive the fix: the site having a moment is not this
# model's fault. Only the unboundedness was wrong.
oa_watcher._model_transient_counts.clear()
oa_watcher._model_fail_counts.clear()
oa_watcher._may_requeue("B Model", TRANSIENT_ERR)
oa_watcher._may_requeue("B Model", TRANSIENT_ERR)
chk("two transient failures leave the real attempt count untouched",
    oa_watcher._model_fail_counts.get("B Model", 0) == 0,
    f"the model has burnt {oa_watcher._model_fail_counts.get('B Model', 0)} of its "
    f"{MAX_MODEL_ATTEMPTS} attempts on the site's bad day")

print("\n3) A REAL FAILURE STILL STOPS AT THREE")
oa_watcher._model_transient_counts.clear()
oa_watcher._model_fail_counts.clear()
REAL_ERR = "This model requires an input image."
real_allowed = 0
for _ in range(50):
    requeue, _note = oa_watcher._may_requeue("C Model", REAL_ERR)
    if not requeue:
        break
    real_allowed += 1
chk(f"a real failure is re-queued {MAX_MODEL_ATTEMPTS - 1} times, then stops ({real_allowed})",
    real_allowed == MAX_MODEL_ATTEMPTS - 1,
    f"expected {MAX_MODEL_ATTEMPTS - 1} re-queues before giving up")

print("\n4) EVERY PATH ASKS THE ONE RULE")
# THE POINT OF THE WHOLE CHANGE. Four separate branches can re-queue a model, and each one grew
# its own copy of the accounting — which is why the same bug has been found and fixed three
# times in three places. A branch that decides for itself is a branch that will drift again.
requeue_sites = re.findall(r"save_delayed_failures\(", SRC)
asks_the_rule = re.findall(r"_may_requeue\(", SRC)
chk(f"the shared rule exists and is used more than once ({len(asks_the_rule)} call sites)",
    len(asks_the_rule) >= 3,           # the definition plus at least two callers
    "if only one path asks it, it is not a shared rule")
chk("no branch re-queues on a bare transient test any more",
    not re.search(r'==\s*"TRANSIENT"\s+or\s+_n\s*<', SRC),
    "`if transient or under_the_cap` is the unbounded form — that is the defect")
print(f"   ({len(requeue_sites)} places put something back in the queue)")


print("\n5) AND OUR OWN FAILURES ARE NOT BLAMED ON THE SITE")
# THE WHOLE POINT OF THIS APP is telling the web team which failures are theirs. Any message
# containing "timeout" used to become a SITE timeout, which raises the model's time limit by 50%
# and re-queues it. Playwright says "Timeout 30000ms exceeded" when it cannot find a button —
# that is this app failing to drive the page. Absorbing it did three things wrong at once: hid
# our defect, raised a limit that was never the problem so the same failure took longer to reach,
# and re-queued the model, spending credits on a submission that fails identically.
from oa_learning import classify_error                       # noqa: E402

OURS = [
    'locator.click: Timeout 30000ms exceeded waiting for locator("button")',
    "page.wait_for_selector: Timeout 15000ms exceeded",
    "TimeoutError: Timeout 5000ms exceeded while waiting for locator",
]
THEIRS = [
    "Generation timed out after 180s",
    "The request timed out",
]
for _m in OURS:
    chk(f"  ours: {_m[:44]}…", classify_error(_m) == "AUTOMATION_TIMEOUT",
        f"classified as {classify_error(_m)} — our bug reported as the site being slow")
for _m in THEIRS:
    chk(f"  theirs: {_m[:44]}", classify_error(_m) == "TIMEOUT",
        f"classified as {classify_error(_m)} — a real site timeout must still escalate and retry")

learn = io.open(os.path.join(BASE, "oa_learning.py"), encoding="utf-8").read()
_after = learn[learn.index('elif error_type == "AUTOMATION_TIMEOUT":'):]
_after = _after[:_after.index('elif error_type == "TIMEOUT":')]
chk("  and ours does not raise the model's time limit",
    "timeout_override" not in _after,
    "the limit was never the problem; raising it only makes the same failure take longer")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
