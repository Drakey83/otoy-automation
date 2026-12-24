"""A late-discovered edit-round failure must still get its remaining attempts.

THE FAILURE, live: LTX 2.3 : 22B (Reference) hit the site's "We're experiencing a technical
issue. Please try again in a few moments" during edit verification and was never retried —
while its own card read "Slight hiccup — retrying". One attempt, then abandoned.

WHY the existing 2-attempt loop didn't cover it: that loop only sees errors run_edit_test
RAISES, during the model's own turn. This failure was found MINUTES later by the background
watcher reading the site's history, long after the loop had moved on. The watcher wrote it
to delayed_failures.json with phase="edit" and printed "will retry" — and nothing ever read
those entries. _drain_delayed_failures' own docstring said edit entries were "left untouched
for main_edit_test()'s equivalent loop to pick up"; that loop did not exist.

So there were two retry systems for the main run (in-turn retries AND a delayed-failure
requeue) and only the first of them for the edit round.
"""
import os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import otoy_automation as oa

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# The engine is many files now. Read every one, so a rule this suite enforces cannot be
# satisfied merely by the code having moved to another file.
import glob as _glob
src = ""
for _f in ["otoy_automation.py"] + sorted(_glob.glob(os.path.join(BASE, "oa_*.py"))):
    with open(os.path.join(BASE, os.path.basename(_f)), encoding="utf-8") as _fh:
        src += _fh.read() + chr(10)
# AND ONE OF THEM SPELLS THINGS DIFFERENTLY. The edit-verification phase moved out on 13 August
# and reaches back into the engine as `_oa.thing` — the same call to the same function, through
# the parent module so it cannot hold a stale copy. A check comparing a literal line of code would
# otherwise see a different string and report a change that did not happen.
src = src.replace("_oa.", "")



print("1) the site error that started this is classified as retryable")
LTX_ERROR = ("We're experiencing a technical issue. Please try again in a few moments. "
             "If the problem persists, contact support.")
chk("it is TRANSIENT", oa.classify_error(LTX_ERROR) == "TRANSIENT",
    oa.classify_error(LTX_ERROR))
# A transient error must not burn an attempt, or a flaky site would exhaust a healthy model.
#
# ASKED OF THE BEHAVIOUR, NOT OF THE SPELLING. This used to look for one of two exact lines of
# code, so it failed the moment the rule moved into a shared function — reporting a regression
# where there was an improvement, and it would equally have passed if the spelling had survived
# while the meaning changed. The accounting is now one function, and it can simply be run.
import oa_watcher as _w                                       # noqa: E402
_w._model_fail_counts.clear(); _w._model_transient_counts.clear()
_w._may_requeue("Some Model", LTX_ERROR)
_w._may_requeue("Some Model", LTX_ERROR)
chk("and transient failures don't consume the attempt cap",
    _w._model_fail_counts.get("Some Model", 0) == 0,
    f"two transient site errors burnt {_w._model_fail_counts.get('Some Model', 0)} attempts")
# ...and are still bounded, because "does not count" once meant "is never counted at all" and
# that re-queued for ever, spending real credits each time.
_bounded = any(not _w._may_requeue("Some Model", LTX_ERROR)[0] for _ in range(200))
chk("  but they are still bounded", _bounded,
    "an unbounded transient retry spends credits until somebody notices")

print("\n2) the edit round now has a requeue for late failures")
chk("the edit drain helper exists", "_drain_delayed_edit_failures" in src,
    "this is the loop whose absence caused the bug")
i = src.index("async def _drain_delayed_edit_failures")
helper = src[i:src.index("\nasync def ", i + 10)]
# ASKED, NOT READ. This matched the drain's own spelling of its filter, so it broke when the rule
# moved into a function and would have passed if the spelling had stayed while the meaning changed.
from oa_learning import claim_delayed as _claim  # noqa: E402
# THE PROBE NEEDS A MODEL THIS ROUND IS NOT RUNNING, or it cannot tell scope from phase. Its first
# version used one name throughout, so deleting the scope rule from the engine changed nothing here
# and the mutation passed — a probe that cannot fail is a check that is not one.
_probe = [
    {"phase": "edit", "name": "A"},     # mine
    {"phase": "edit", "name": "Z"},     # edit, but not in this round's queue
    {"phase": "main", "name": "A"},     # another phase
    {"name": "A"},                      # no phase at all — a main-run record, it predates the field
]
_claimed, _left = _claim(_probe, "edit", {"A"})
chk("it claims only edit-phase entries, for models in this round",
    _claimed == [{"phase": "edit", "name": "A"}], _claimed)
chk("  ...and leaves the other three alone", len(_left) == 3, _left)
chk("it re-runs the edit test itself", "run_edit_test(" in helper)
chk("it respects the same attempt cap", "MAX_MODEL_ATTEMPTS" in helper)
# Claim-before-retry: two passes must never both pick up the same entry.
chk("it claims entries before retrying so nothing double-processes",
    "save_delayed_failures(" in helper.split("run_edit_test(")[0],
    "claiming after the retry would let a second pass resubmit the same model")

print("\n3) it is actually wired into the edit round")
# THE WHOLE PHASE, not one function. The structural pass split the edit round into named
# steps — waiting for its generations, retrying its failures, finishing up — so reading only
# main_edit_test's own text now misses the very loops this is about. The guarantee is about
# the PHASE: somewhere in it the drain is called during the wait and again in bounded rounds
# afterwards. Which function holds each is not the guarantee.
def _phase_text(*names):
    out = []
    for nm in names:
        key = f"async def {nm}("
        if key in src:
            j = src.index(key)
            nxt = [x for x in (src.find("\nasync def ", j + 10),
                               src.find("\ndef ", j + 10)) if x != -1]
            out.append(src[j:min(nxt)] if nxt else src[j:])
    return "\n".join(out)


edit_main = _phase_text("main_edit_test", "_wait_for_the_edit_generations",
                        "_retry_the_edit_failures", "_finish_the_edit_round")
chk("called during the drain wait, so a failure retries within seconds",
    edit_main.count("_drain_delayed_edit_failures") >= 2,
    "once inside the wait and once in the rounds afterwards")
chk("bounded by the attempt cap so it cannot spin",
    "_e_round < MAX_MODEL_ATTEMPTS" in edit_main)
chk("it waits for what it resubmitted before judging again",
    "load_pending_confirmations()" in edit_main.split("_e_round += 1")[1][:1200],
    "without this the round ends before the watcher can report")

print("\n4) both halves of the run are now equally protected")
# The main run's promise is 3 total attempts per model via the same two mechanisms.
chk("the main run still has its own delayed-failure drain",
    "_drain_delayed_failures" in src)
for phase, fn in (("main", "_drain_delayed_failures"),
                  ("edit", "_drain_delayed_edit_failures")):
    k = src.index(f"async def {fn}")
    b = src[k:src.index("\nasync def ", k + 10)]
    chk(f"the {phase} drain caps retries per model",
        "MAX_MODEL_ATTEMPTS" in b and "_model_fail_counts" in b)

print("\n5) the watcher records edit failures where the drain can find them")
# The data was always being written; only the reader was missing.
chk("watcher writes edit-phase entries to delayed_failures",
    '_requeue_later(name, err, phase)' in src and '"phase": phase' in src)   # one writer since E18

print()
import io as _io2  # noqa: E402
import os as _os2  # noqa: E402

print("DRIVEN — the retry accounting, not the words describing it")
# IT SAID "DRIVEN" AND IT RE-ENACTED. This section used to define `_drain_order()`, which wrote
# the file, did the phase partition, rewrote the remainder and called its own `retry` — twenty
# lines of the test testing themselves. No production code ran. Invert the two lines that
# actually matter in the engine and all three assertions below stayed green, on the check whose
# stated purpose is proving a model cannot be submitted — and charged for — twice.
#
# It is split in two now, because the two halves are testable in different ways and pretending
# otherwise is what produced the re-enactment.

# ── HALF ONE: THE PARTITION, run for real. ───────────────────────────────────────────────────
# claim_delayed is a pure function shared by both drains, so there is nothing to fake.
ENTRIES = [
    {"name": "Mine A", "phase": "edit"},
    {"name": "Not Mine", "phase": "main"},
    {"name": "Mine B", "phase": "edit"},
    {"name": "Ancient", "phase": "edit"},          # not in this round's queue
]
KNOWN = {"Mine A", "Mine B", "Not Mine"}
_mine, _rest = _claim(ENTRIES, "edit", KNOWN)
chk("only this phase's failures are claimed",
    [e["name"] for e in _mine] == ["Mine A", "Mine B"], _mine)
chk("  the other phase is left behind for its own drain",
    "Not Mine" in [e["name"] for e in _rest], _rest)
chk("  and a model this round is not running is left where it is",
    "Ancient" in [e["name"] for e in _rest],
    "retrying a leftover from an earlier queue spends credits on a model nobody asked for")
chk("  nothing is lost or duplicated between the two halves",
    sorted(e["name"] for e in _mine + _rest) == sorted(e["name"] for e in ENTRIES),
    f"{_mine} / {_rest}")

# ── HALF TWO: THE ORDER, asked of the syntax tree. ───────────────────────────────────────────
# This is the safety property — the claim must leave the file BEFORE the retry runs, or a crash
# mid-retry leaves it claimable and the model goes out twice. It cannot be driven without a
# browser, and re-enacting it is what this section did for months.
#
# So it is asked of the PARSER, precisely: inside each drain, find the call to
# save_delayed_failures and the loop that retries, and require the save to come first. That is a
# structural claim honestly labelled, not a substring hoping to stand in for behaviour.
import ast as _ast  # noqa: E402

DRAINS = [("otoy_automation.py", "_drain_delayed_failures"),
          ("oa_edit_round.py", "_drain_delayed_edit_failures")]
for _file, _fn_name in DRAINS:
    _src = _io2.open(_os2.path.join(BASE, _file), encoding="utf-8").read()
    _fn = next((n for n in _ast.walk(_ast.parse(_src))
                if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef))
                and n.name == _fn_name), None)
    chk(f"{_file}: {_fn_name} was found", _fn is not None)
    if _fn is None:
        continue
    _saves = [n.lineno for n in _ast.walk(_fn) if isinstance(n, _ast.Call)
              and getattr(n.func, "id", getattr(n.func, "attr", "")) == "save_delayed_failures"]
    _loops = [n.lineno for n in _ast.walk(_fn)
              if isinstance(n, (_ast.For, _ast.AsyncFor))]
    chk("  it saves the remainder and it loops", bool(_saves) and bool(_loops),
        f"saves={_saves} loops={_loops}")
    if _saves and _loops:
        chk("  the claim is written away BEFORE the retry loop", min(_saves) < min(_loops),
            f"save at {min(_saves)}, loop at {min(_loops)} — a crash mid-retry would leave the "
            f"entry claimable and the model would be submitted, and charged for, twice")
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
