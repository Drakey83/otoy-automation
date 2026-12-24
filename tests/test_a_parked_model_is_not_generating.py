"""A model waiting for the end-of-run retry never says it is generating.

REPORTED LIVE, as "the run is stalling making generations again", with a run that was in fact
working steadily: 48 successes, 0 failures, a Create press every 40 seconds. What had actually
happened was three cards reading "Generating…" and never changing.

THE PATH. When a model's first attempt fails, it is NOT retried inline — it is appended to the
end-of-run drain queue and the run moves straight on, so one bad model cannot hold thirty
healthy ones behind it. That trade is deliberate and well argued where it is made. What it then
did was:

    dashboard.update(name, 'running', error='Attempt 1 failed — will retry later')

'running' is the status the card draws as "Generating…". So a model that had been parked, with
nothing happening to it and nothing due to happen for possibly hours, presented as the one being
worked on. Three of them at once, while only one model can ever be running — and from outside,
a card that says "Generating…" and never finishes is indistinguishable from a hung run.

'waiting' is the status that already means this. It draws as "Queued", which is literally true:
it is queued, for the drain. The error rides along and is shown, so the card says the model
failed once and will be tried again rather than claiming to be busy.

WHAT THIS SUITE IS NOT. It does not check that the retry happens — tests/
test_retries_never_block_the_queue.py owns that, and it passed throughout, because the retry
worked correctly the whole time. Only the reporting was wrong. That is the trap worth naming:
the mechanism was right and the thing the operator could see was not, so every test of the
mechanism was green while the app looked broken.
"""
import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


print("1) THE PARK ITSELF REPORTS 'waiting', NOT 'running'")
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(src)

# Found from the message rather than a line number, so moving the code does not silently retire
# this check — and asserted on the CALL's own arguments, so a status computed elsewhere and
# passed in still has to be the right one at the point it is handed over.
parked = [n for n in ast.walk(tree)
          if isinstance(n, ast.Call)
          and isinstance(n.func, ast.Attribute) and n.func.attr == "update"
          and any("will retry later" in (ast.get_source_segment(src, k.value) or "")
                  for k in n.keywords if k.arg == "error")]
chk(f"the deferred-retry update was found ({len(parked)})", len(parked) == 1,
    "either it moved and this check is now guarding nothing, or there is more than one place "
    "parking a model and they can disagree")

if parked:
    status_arg = parked[0].args[1] if len(parked[0].args) > 1 else None
    literal = getattr(status_arg, "value", None)
    chk("a parked model is reported as waiting", literal == "waiting",
        f"reported as {literal!r} — 'running' draws the card as 'Generating…' for the rest of "
        f"the run, which is what got reported as the run stalling")
    chk("  and it still says why", any(k.arg == "error" for k in parked[0].keywords),
        "a queued card with no error looks identical to one that has never been tried")


print("\n2) 'running' AND 'waiting' STILL MEAN WHAT THAT DEPENDS ON")
# The fix is only correct while these two labels say what they say. If 'waiting' ever starts
# drawing a spinner, or 'running' stops meaning "being worked on right now", this moves the
# problem rather than fixing it.
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()
label = card[card.index("function statusLabel"):]
label = label[:label.index("\n}") + 2]
chk("'running' is the one that reads as generating",
    re.search(r"status === 'running'\s*\)\s*return 'Generating", label) is not None,
    "if this changed, the reasoning above needs re-checking rather than assuming")
chk("a queued card with no error reads as Queued", "return 'Queued'" in label)
chk("  and one carrying an error says what went wrong instead",
    re.search(r"result\?\.error\s*\)\s*return result\.error", label) is not None,
    "otherwise a model that failed once looks exactly like one that has never been tried")


print("\n3) NOTHING DECIDES WHAT TO RUN FROM A DISPLAYED STATUS")
# This is what makes the change safe to make at all: if the run picked its work from these
# strings, moving a model from 'running' to 'waiting' could put it back in the queue and loop.
# It does not — the drain works from timeout_retry_queue, which is appended right above the
# call — but that is worth pinning rather than remembering.
# The park happens in _run_one_model_with_retries, not in main — found by asking which function
# encloses the update rather than by naming one, so this keeps pointing at the right code if it
# moves again.
owner = {}
for _f in ast.walk(tree):
    if isinstance(_f, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for _k in ast.walk(_f):
            owner[_k] = _f
holder = owner.get(parked[0]) if parked else None
chk("the function that parks a model was found", holder is not None)
if holder:
    body = "\n".join(src.splitlines()[holder.lineno - 1:holder.end_lineno])
    chk(f"the parked model is handed to the retry queue ({holder.name})",
        "timeout_retry_queue.append(" in body,
        "if the drain ever reads statuses instead, a parked model marked 'waiting' could be "
        "picked up again immediately and loop")
    reads = re.findall(r"==\s*['\"](?:running|waiting|success|failed)['\"]", body)
    chk(f"and it never branches on a displayed status ({len(reads)})", not reads,
        f"{reads[:3]} — the dashboard's strings are for the operator, not for control flow")


print("")
print("4) AND THE CARD SAYS SO, IN ITS OWN WORDS")
# Reported as: two Kling cards reading "Generating..." with nothing in Usage History behind
# them. The status was the cause; these three are what the operator actually sees once it is
# fixed, and each is a separate way of getting it wrong.
chk("a parked card is recognised as such",
    "parkedForRetry" in card and "will retry later" in card,
    "without this it reads as a plain Queued card and the reason is reachable nowhere")
chk("  its full reason is on the card, not only in a buffered console",
    "|| parkedForRetry" in card.split("const hasFullError")[1][:300],
    "hasFullError gates the hover tip; a waiting card was excluded from it")
chk("  and its caption does not promise an imminent retry",
    "retrying at the end of the run" in card,
    "'Slight hiccup - retrying' is right for the transient case, which presses again within "
    "seconds; this one waits for the whole queue to empty and saying otherwise is a small lie")
# It must NOT be counted as a failure: it has not finished, and it has another attempt coming.
prog = io.open(os.path.join(BASE, "frontend", "src", "hooks", "useRunProgress.ts"),
               encoding="utf-8").read()
counted_failed = re.findall(r"status === '(\w+)'\s*\)\s*\{\s*failed\+\+", prog)
chk(f"  and only a real failure counts as one ({counted_failed})",
    counted_failed == ["failed"],
    "if 'waiting' ever counts as failed, parking a model shows a failure that has not happened "
    "— and the operator's FAILED number is the one they check first")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
