"""Three attempts for every model, and not one of them in front of the queue.

WHAT WENT WRONG. Reported with a screenshot as proof: 82 models started, 82 confirmed, 31
still to go, and NOTHING generating. Minutes at a time with an empty pipeline.

The cause was not throughput. The retry was INLINE — a model that failed to submit was tried
again immediately, ahead of everything else. Discovering that a form cannot be filled takes
60-90 seconds, so three attempts back to back is three or four minutes in which nothing at
all is submitted and the number of generations in flight falls to zero.

THE FIX IS NOT TO GIVE UP. An earlier version stopped at two attempts when the site kept
Create disabled, on the evidence that a third had never once worked. That was overruled, and
correctly: "i still want 3 attempts and to not give up on anything, i just dont want to be
sitting there waiting on nothing." Those are two different things, and only the second was
ever the problem. Doing less work and doing the same work somewhere it blocks nothing save
the same time; the second keeps every attempt.

So: attempt one runs inline, then the model is handed to the end-of-run queue and the loop
moves on. Attempts two and three happen there, where there is nothing left to block.

WHY THE COUNTING IS THE DANGEROUS PART. The count used to live in the loop variable. Once the
retries are deferred out of that loop, it cannot — it has to survive on a per-model tally, and
the drain has to be walked as a QUEUE (a model failing its second attempt is pushed back for
its third) rather than a for-loop over a snapshot. A for-loop there gives exactly ONE retry
while every message still says three: fewer attempts than promised, silently. The opposite
mistake — a tally that never saturates — spins at the end of a run forever, which looks
exactly like the stall this whole change removes.

This drives the real accounting rather than reading the source, because both failure modes
are arithmetic and both are invisible in the text.
"""
import ast
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# THE RULES ARE THE ENGINE'S; ONLY THE LOOP IS LOCAL, and that split is the whole repair.
#
# This said "the engine's own retry accounting, driven directly". It was not driven directly — it
# was rewritten here, cap and guard and all, so every assertion below described this file rather
# than the engine. The engine could have changed its mind about any of it and this would have gone
# on passing.
#
# The loop genuinely cannot be imported: it lives inside main(), interleaved with browser calls and
# a live page. So the two DECISIONS it makes were extracted into pure functions — is this model
# still owed an attempt, and how many rounds is too many — which the engine now calls and which
# this calls. What remains here is a harness that walks a queue; every judgement inside it is the
# engine's.
from oa_learning import MAX_MODEL_ATTEMPTS as MAX  # noqa: E402
from oa_learning import has_attempts_left, retry_guard_limit  # noqa: E402


def replay(n_models=1, succeeds_on=None, guard_limit=None):
    """Walk the deferred queue the way main() does, asking the engine at every decision.

    Returns the attempts spent per model, the order they happened in, and whether the runaway
    guard tripped.
    """
    spent, order, tripped = {}, [], False
    queue = []
    for i in range(n_models):
        name = f"M{i}"
        spent[name] = spent.get(name, 0) + 1
        order.append((name, 1, "inline"))
        if succeeds_on != 1:
            queue.append(name)
    pending = list(queue)
    guard = 0
    limit = guard_limit if guard_limit is not None else retry_guard_limit(len(queue))
    while pending:
        guard += 1
        if guard > limit:
            tripped = True
            break
        name = pending.pop(0)
        if not has_attempts_left(name, spent):
            continue
        s = spent.get(name, 1)
        spent[name] = s + 1
        order.append((name, s + 1, "deferred"))
        if succeeds_on is not None and spent[name] >= succeeds_on:
            continue                       # submitted — no further attempts
        if has_attempts_left(name, spent):
            pending.append(name)
    return spent, order, tripped


print("1) a model that never submits still gets all THREE attempts")
spent, order, tripped = replay()
chk("exactly three attempts", spent["M0"] == 3, spent)
chk("not two", spent["M0"] != 2, "giving up early was explicitly overruled")
chk("and not more than three", spent["M0"] <= MAX, spent)
chk("the runaway guard did not trip", not tripped)

print("\n2) ONLY THE FIRST is inline — the rest cannot block the queue")
inline = [o for o in order if o[2] == "inline"]
chk("exactly one inline attempt", len(inline) == 1, order)
chk("it is the first attempt", inline and inline[0][1] == 1, order)
chk("attempts two and three are deferred",
    [o[1] for o in order if o[2] == "deferred"] == [2, 3], order)

print("\n3) with many failing models, NONE of them waits behind another")
spent, order, tripped = replay(n_models=5)
chk("every model got three", all(v == MAX for v in spent.values()), spent)
chk("no model was skipped", len(spent) == 5, spent)
# The whole point: every model's FIRST attempt happens before any model's second.
firsts = [i for i, o in enumerate(order) if o[1] == 1]
seconds = [i for i, o in enumerate(order) if o[1] == 2]
chk("every first attempt happens before any second attempt",
    max(firsts) < min(seconds),
    f"{order} — a second attempt before another model's first is the queue being blocked, "
    f"which is the entire defect this exists to prevent")
chk("the guard did not trip on five models", not tripped)

print("\n4) a model that succeeds stops — retries are not spent for the sake of it")
spent, order, _ = replay(succeeds_on=2)
chk("a model that submits on its second attempt spends two", spent["M0"] == 2, spent)
spent, order, _ = replay(succeeds_on=1)
chk("a model that submits first time spends one", spent["M0"] == 1, spent)
chk("and is never queued for a retry", len(order) == 1, order)

print("\n5) the runaway guard is real, not decorative")
# Simulating the accounting bug it exists to survive: a tally that never saturates.
spent, order, tripped = replay(n_models=2, guard_limit=3)
chk("a too-small ceiling stops the loop rather than spinning", tripped,
    "without this, an accounting bug spins at the end of a run forever — and that looks "
    "exactly like the stall this change removes")

print("\n6) the engine really is wired this way")
# Narrow structural checks, only for the things the replay above cannot see: that the retry
# is deferred rather than inline, and that the drain is a queue rather than a snapshot.
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(src)
lines = src.split("\n")
# THE WHOLE RUN PHASE, not just main(). The structural pass moved the per-model attempt
# loop into _run_one_model_with_retries; main() now orchestrates it. Everything asserted
# below is about the run's BEHAVIOUR — a failed attempt queued rather than retried on the
# spot, the attempt count surviving the loop, the drain walked as a queue — and none of
# that is a claim about which function holds the lines.
PHASE = ("main", "_work_through_the_queue", "_run_one_model_with_retries",
         "_finish_the_timed_out_models",
         "_wait_for_the_last_generations", "_retry_the_failures_until_dry")
main_body = ""
for n in ast.walk(tree):
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in PHASE:
        main_body += "\n".join(lines[n.lineno - 1:n.end_lineno]) + "\n"
chk("the run phase was found", bool(main_body))
chk("a failed attempt is QUEUED, not retried on the spot",
    "timeout_retry_queue.append((model, model_timeout))" in main_body,
    "an inline retry is what emptied the pipeline")
chk("the attempt count survives leaving the loop",
    "_attempts_spent" in main_body,
    "kept in the loop variable it would reset, and a deferred model would get one retry "
    "while every message claimed three")
chk("the drain is walked as a queue, so a model can come back for its third",
    "_pending_retries.pop(0)" in main_body and "_pending_retries.append(" in main_body,
    "a for-loop over a snapshot gives exactly one retry")
chk("the drain has a runaway ceiling", "_retry_guard" in main_body)
chk("nothing caps a model below the maximum",
    "_cap = max_attempts" in main_body and "_cap = 2" not in main_body,
    "giving up early was explicitly overruled — keep three. (The cap was _MAX_ATTEMPTS while "
    "this lived inside main; it is the `max_attempts` parameter now that the attempt loop is "
    "its own function — same value, same source, passed in rather than closed over.)")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
