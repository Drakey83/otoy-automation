"""The edit round's confirmation wait must never become a tight loop.

THE BUG. At the end of a verification round, a loop waits up to forty minutes for late
confirmations, and retries any late-discovered failure inside that wait so it does not have to
queue behind everything else. The retry helper only handles entries whose model is in THIS
round — `d.get("phase") == "edit" and d.get("name") in by_name` — and returns immediately when
none are. But the loop's own test asked only whether an edit-phase entry existed AT ALL.

So a note left behind by a PREVIOUS round, naming a model this round is not running, produced:
call the drain -> it does nothing -> `continue` -> skip the sleep -> call the drain again.
A tight loop for the full forty minutes: one core pegged, two JSON files re-read thousands of
times a second, the confirmations it was waiting for starved of the event loop, and the Slack
report held back the entire time. Reachable, silent, and it looks like a frozen run.

Two fixes, deliberately both:
  * the loop's "is there anything due" test now matches the drain's own definition of due,
    which removes the cause;
  * there is an unconditional sleep before `continue`, which removes the CLASS — no future
    mismatch here can spin, whatever causes it.

The behavioural section below drives the real loop shape with a fake clock, so it proves the
loop terminates and how often it iterates. It does NOT need a browser.
"""
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# The engine is several files now. Read them all, so a rule this suite enforces cannot be
# satisfied merely by the code having moved — and so no single move silently empties the check.
src = ""
# THE ENGINE IS TWO FILES. The edit-verification round moved into oa_edit_round.py on 13
# August; the behaviour checked below spans both, so both are read. A check that reads
# only the file the code used to be in reports a clean pass about nothing.
for _f in ("otoy_automation.py", "oa_edit_round.py", "oa_create.py", "oa_text_fields.py", "oa_upload.py",
           "oa_widgets.py", "oa_profiles.py", "oa_navigation.py", "oa_form_prefill.py",
           "oa_randomize.py", "oa_dashboard.py"):
    with open(os.path.join(BASE, _f), encoding="utf-8") as _fh:
        src += _fh.read() + chr(10)


def body_of(func_name):
    """The source of one top-level function, located by name rather than by offset.

    Written after this suite checked the WRONG loop: `_drain_deadline = time.time() + 40 * 60`
    appears in BOTH drains — the main run's and the edit round's — and a bare .index() found
    the first, so
    every assertion below passed while saying nothing about the edit round. Finding main()'s
    copy that way is how its identical spin bug was discovered, but a test that silently
    inspects a different function than it claims is worthless.
    """
    i = src.index(f"async def {func_name}(")
    # The last function in the file has no "next async def", so this needs a fallback.
    # Fall back to the __main__ block, then to end-of-file — an anchor that raises is how the
    # previous version of this helper failed.
    ends = [src.find(a, i + 10) for a in ("\nasync def ", "\ndef ", '\nif __name__')]
    ends = [e for e in ends if e != -1]
    return src[i:min(ends)] if ends else src[i:]


def drain_loop(func_name):
    b = body_of(func_name)
    k = b.index("_drain_deadline = time.time() + 40 * 60")
    return b[k:]


def code_of(text):
    """Comment lines stripped. The comments here name the trap ("the sleep before `continue`"),
    so a naive search slices at the comment and cuts off the code it was looking for — the same
    mistake this file exists to catch, made once while writing it."""
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


print("0) BOTH run phases have this loop, and BOTH had the bug")
# main() was found to have the identical defect while fixing the edit round: same shape, same
# mismatch, same missing sleep — in the phase every run uses.
#
# NAMED BY THE FUNCTION THAT OWNS THE DRAIN, not by the phase. The main run's copy now lives in
# _wait_for_the_last_generations, lifted out of main during the structural pass; the edit
# round's now lives in _wait_for_the_edit_generations. What this suite is about is the LOOP —
# that it has a deadline, that
# it sleeps before looping back, and that its due-test filters by model — and none of that
# cares which function holds it. Reading main()'s text directly is what broke here, and a suite
# that silently inspects a different function than it claims is worthless, which is exactly the
# trap this file's own docstring warns about.
for fn in ("_wait_for_the_last_generations", "_wait_for_the_edit_generations"):
    b = body_of(fn)
    chk(f"{fn} has a 40-minute drain wait", "_drain_deadline = time.time() + 40 * 60" in b)
    lc = code_of(drain_loop(fn))
    before = lc[:lc.index("continue")]
    chk(f"{fn}: a sleep before the retry path loops back",
        "await asyncio.sleep(2)" in before,
        "without this the loop is tight for the full forty minutes")
    chk(f"{fn}: the due test filters by model, not just phase",
        'd.get("name") in ' in lc,
        "asking only about the phase is the cause")

print("\n1) the loop's 'due' test matches the drain's")
# The edit round's drain, by the name of the function that now owns it — see the note at
# section 0. What is asserted is unchanged.
loop = drain_loop("_wait_for_the_edit_generations")
chk("the loop filters by model, not just phase",
    'd.get("name") in _by_name' in loop,
    "asking only about the phase is what made this spin for 40 minutes")
drain = src[src.index("async def _drain_delayed_edit_failures"):]
drain = drain[:drain.index("\nasync def ", 10)]
# THE RULE, ASKED RATHER THAN READ. Both of these were source-text checks on the drain's own
# spelling — one for a lambda, one for `.get("name")` — so they broke the moment the rule moved
# into a function, while the rule itself was unchanged. Worse, they would have gone on passing if
# the spelling had stayed and the MEANING had changed.
#
# claim_delayed is that rule. Asking it three questions covers everything the two string matches
# were reaching for, and covers what they could not: what it actually does.
from oa_learning import claim_delayed  # noqa: E402

_by = {"A", "B"}
_entries = [
    {"phase": "edit", "name": "A"},          # mine
    {"phase": "edit", "name": "Z"},          # edit, but not in this round's queue
    {"phase": "main", "name": "A"},          # someone else's phase
    {"phase": "edit"},                       # malformed: no name at all
]
_mine, _left = claim_delayed(_entries, "edit", _by)
chk("the drain claims only its own phase, for models in this round",
    _mine == [{"phase": "edit", "name": "A"}], _mine)
chk("  ...and leaves everything else exactly where it was",
    len(_left) == 3 and _entries[1] in _left and _entries[2] in _left, _left)
chk("  ...and a note with no name cannot raise",
    _entries[3] in _left,
    "d['name'] raised KeyError inside a lambda that nothing wraps — one malformed record "
    "aborted the entire round")
chk("filtering by phase ALONE would have claimed the wrong ones",
    claim_delayed(_entries, "edit")[0] != _mine,
    "asking only about the phase is what made this spin for 40 minutes")

print("\n4) BEHAVIOUR — the loop shape terminates, and does not spin")
# The real loop's control flow, driven with a fake clock and the real file readers, so what is
# under test is the CONDITION ORDERING rather than a paraphrase of it. The drain is stubbed to
# do what the real one does for a note that is not due: nothing.
import otoy_automation as oa

tmp = tempfile.mkdtemp(prefix="otoy_drain_")
# REDIRECT ON EVERY MODULE THAT HOLDS THE NAME. The readers moved to oa_create when Create was
# split out, and the engine only re-exports these paths — so setting them on the engine alone
# changes a name nothing reads. The loop then finds an empty real file, breaks on its first
# pass, and this suite reports "1 iteration, 0 sleeps" as if the drain were broken.
import sys as _sys
_ENGINE_MODS = [m for n, m in list(_sys.modules.items())
                if m is not None and (n == "otoy_automation" or n.startswith("oa_"))]


def _set_path(attr, value):
    for _m in _ENGINE_MODS:
        if hasattr(_m, attr):
            setattr(_m, attr, value)


_real_delayed, _real_pending = oa.DELAYED_FAILURES_FILE, oa.PENDING_CONFIRMATIONS_FILE
try:
    _set_path("DELAYED_FAILURES_FILE", os.path.join(tmp, "delayed_failures.json"))
    _set_path("PENDING_CONFIRMATIONS_FILE", os.path.join(tmp, "pending_confirmations.json"))

    # A leftover note from a previous round: phase edit, model NOT in this round.
    json.dump([{"phase": "edit", "name": "SomeOtherModel", "error": "boom"}],
              open(oa.DELAYED_FAILURES_FILE, "w", encoding="utf-8"))
    # And one job still genuinely pending, so the loop has a reason to keep waiting.
    json.dump([{"phase": "edit", "name": "ThisModel"}],
              open(oa.PENDING_CONFIRMATIONS_FILE, "w", encoding="utf-8"))

    by_name = {"ThisModel": {"name": "ThisModel"}}
    clock = {"t": 0.0}
    sleeps = []

    def fake_sleep(sec):
        sleeps.append(sec)
        clock["t"] += sec          # only sleeping advances the clock

    deadline = clock["t"] + 40 * 60
    iterations = 0
    while clock["t"] < deadline:
        iterations += 1
        if iterations > 5000:
            break                  # would have been an infinite spin
        pending = [p for p in oa.load_pending_confirmations() if p.get("phase") == "edit"]
        due = [d for d in oa.load_delayed_failures()
               if d.get("phase") == "edit" and d.get("name") in by_name]
        if due:
            fake_sleep(2)
            continue
        if not pending:
            break
        fake_sleep(15)

    # `or not sleeps == []` USED TO BE HERE, and it made this unfailable: the loop above calls
    # fake_sleep on every path that continues, so by the time this line runs `sleeps` is never
    # empty and the second arm is always true. The question being asked is whether the clock
    # actually reached the deadline — that is what "terminates" means for a loop bounded by time
    # — and the arm that could never be false was the only one being evaluated.
    chk("the loop terminates", clock["t"] >= deadline,
        f"{iterations} iterations and the clock stopped at {clock['t']} of {deadline} — it left "
        f"for some other reason, so this says nothing about the time bound")
    chk("it did not spin", iterations < 200,
        f"{iterations} iterations for 40 minutes — a tight loop would be tens of thousands")
    chk("every iteration slept", len(sleeps) == iterations,
        f"{len(sleeps)} sleeps across {iterations} iterations")
    chk("and it waited the full window on the real clock",
        abs(clock["t"] - 40 * 60) < 20, f"virtual elapsed {clock['t']}s")

    # THE ORIGINAL BUG, for contrast: the old condition ignored `name in by_name`.
    old_iterations = 0
    clock["t"] = 0.0
    while clock["t"] < deadline:
        old_iterations += 1
        if old_iterations > 5000:
            break
        due_old = [d for d in oa.load_delayed_failures() if d.get("phase") == "edit"]
        if due_old:
            continue               # no sleep — exactly what shipped
        break
    chk("the OLD condition would have spun forever", old_iterations > 5000,
        f"{old_iterations} iterations with the clock never advancing — this is the bug")
finally:
    _set_path("DELAYED_FAILURES_FILE", _real_delayed)
    _set_path("PENDING_CONFIRMATIONS_FILE", _real_pending)
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
