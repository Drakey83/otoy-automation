"""Two silent ways a run reported numbers nothing had confirmed.

Both from the audit, both confirmed in the code, both in the same shape: a branch that looks
handled and does nothing.

1. THE EDIT ROUND'S WATCHER COULD NOT HEAL ITSELF. Every confirmation in either phase comes
   from one hidden headless browser. When it wedges, watch_pending_confirmations rebuilds it —
   but BOTH recovery paths are gated on a `relaunch` callable being passed in. main() passes
   one. main_edit_test() passed nothing, with no comment recording that as a decision, so in
   Phase 2 the self-heal was dead code. A watcher browser that died took every edit-round
   confirmation with it: the round sat at "confirming results" for the full forty minutes with
   a healthy-looking heartbeat, then reported results nothing had ever confirmed.

2. A TIMED-OUT RETRY RECORDED A BLANK ERROR. asyncio.TimeoutError stringifies to the EMPTY
   STRING, so the delayed-failure drain's generic `except Exception as e` recorded
   str(e) == "". The model was filed as failed with no reason, its type classified as UNKNOWN,
   and nothing told the dashboard — so the card sat on "Generating…" for the rest of the
   session, counted in neither the succeeded nor the failed total. A finished run was
   headlined "Stopped after 19 of 20", and on the next app start the whole run's results were
   discarded because something was still "running". main() has handled this correctly 700
   lines away the entire time.

The second fix carries a guard worth keeping: if the model DID register a pending
confirmation then Create was accepted and the job is really running — the local wait is what
expired. Marking that failed would contradict the watcher and risk a second submission at a
job already in flight.
"""
import ast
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


# The engine is many files now. Read every one, so a rule this suite enforces cannot be
# satisfied merely by the code having moved to another file.
import glob as _glob
SRC = ""
for _f in ["otoy_automation.py"] + sorted(_glob.glob(os.path.join(BASE, "oa_*.py"))):
    with open(os.path.join(BASE, os.path.basename(_f)), encoding="utf-8") as _fh:
        SRC += _fh.read() + chr(10)
LINES = SRC.splitlines()
TREE = ast.parse(SRC)


def body_of(fn):
    for n in ast.walk(TREE):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn:
            return "\n".join(LINES[n.lineno - 1:n.end_lineno])
    return ""


print("1) BOTH phases start a watcher that can rebuild itself")
for fn in ("main", "main_edit_test"):
    b = body_of(fn)
    chk(f"{fn} starts the confirmation watcher", "watch_pending_confirmations(" in b)
    chk(f"{fn} passes it a relaunch callable", "relaunch=_relaunch_watcher" in b,
        "both of the watcher's recovery paths are gated on this — without it they are dead "
        "code and a wedged watcher strands every confirmation in that phase")
    chk(f"{fn} defines that callable", "async def _relaunch_watcher" in b)
    chk(f"{fn}'s relaunch reassigns the browser it closes",
        "nonlocal _watcher_browser" in b,
        "otherwise end-of-run cleanup closes the DEAD browser and leaves the live one open")

print("\n2) the watcher's recovery really is gated on it")
w = body_of("watch_pending_confirmations")
chk("the parameter exists with a None default", "relaunch=None" in w)
# The PROPERTY, not the spelling. This matched the literal `await relaunch()` and went red the
# day that call was wrapped in a timeout — a correct change, and the behaviour it cares about
# (recovery happens, and only when a relaunch callable was supplied) was never in question.
chk("and recovery is conditional on it",
    "relaunch is not None" in w and "relaunch()" in w,
    "if this were unconditional the omission would have crashed instead of going quiet")
chk("and the recovery is bounded, so it cannot hang the loop it lives in",
    "asyncio.wait_for(relaunch()" in w,
    "it was the one unbounded await in a loop that bounds everything else, and it begins by "
    "reading state from the browser whose wedging caused the relaunch")

print("\n3) a timed-out retry is handled as a timeout, not as a blank exception")
d = body_of("_drain_delayed_failures")
chk("there is an explicit TimeoutError branch", "except asyncio.TimeoutError:" in d,
    "asyncio.TimeoutError is an Exception subclass whose str() is empty, so without this it "
    "silently became a failure with no reason")
i_to = d.index("except asyncio.TimeoutError:")
i_gen = d.index("except Exception as e:")
chk("and it comes BEFORE the generic handler", i_to < i_gen,
    "after it, the generic branch catches the timeout first and the specific one never runs")
chk("the recorded reason names the timeout and its limit",
    "Timed out on retry after" in d and "{_to}s" in d)
chk("the card is told, so it cannot sit on 'Generating' forever",
    "dashboard.update(name, 'failed'" in d,
    "recording the failure without updating the dashboard is what stranded the card")

print("\n4) a retry that DID submit is left to the watcher")
chk("it checks for a pending confirmation first",
    "load_pending_confirmations()" in d and "_submitted" in d,
    "Create was accepted and the job is live — only our local wait expired")
chk("and says so rather than marking it failed", "DID submit" in d)
i_sub = d.index("_submitted = any")
chk("that check happens before anything is recorded", i_sub < d.index("_model_fail_counts[name] = "
                                                                     "_model_fail_counts.get(name, 0) + 1",
                                                                     i_to))

print("\n5) no failure can be recorded with an empty reason")
chk("the generic handler substitutes a real message when there is none",
    "str(e) or f'{type(e).__name__}" in d,
    "an empty error reads on the card as a failure with no explanation and classifies as "
    "UNKNOWN, the one bucket nothing can learn from")

print("\n6) BEHAVIOUR — an empty exception message really does become a real one")
class _Blank(Exception):
    pass

chk("a bare exception stringifies to nothing", str(_Blank()) == "",
    "this is the premise of the bug; if it ever stops being true the fix is moot")
chk("and asyncio.TimeoutError does too", str(__import__("asyncio").TimeoutError()) == "",
    "which is exactly why the timeout was recorded as a blank failure")
_e = _Blank()
chk("the substitution produces something a person can read",
    (str(_e) or f'{type(_e).__name__} while retrying (no message given)')
    == "_Blank while retrying (no message given)")

print()
print("7) DRIVEN, NOT READ — the watcher really does rebuild a page that dies")
# THIS SECTION WAS NAMED FOR WHAT IT WAS NOT DOING. It called itself DRIVEN, NOT READ and then
# defined its own try/except that called its own relaunch stub, and asserted the stub had been
# called once. Every line of the thing under test could have been deleted and it would still
# have passed — the only code it exercised was written twelve lines above the assertion.
#
# That is worse than a source check, because a source check does not claim otherwise. The
# sections above are honest about reading the engine's text; this one claimed to have proved
# the behaviour, so it was the reason nobody went looking for a real one.
#
# The real loop takes its page, its stop event and its relaunch callable as arguments, so it
# can be driven directly: hand it a page that reports itself closed, let it turn over exactly
# once, and ask whether IT called relaunch and adopted what came back. The interval it sleeps
# on is a module constant, so it is turned down for the duration rather than waited out.
import asyncio as _asyncio  # noqa: E402
import oa_watcher as _ow  # noqa: E402


class _Page:
    """A watcher page that reports whether it is closed, and remembers being asked."""

    def __init__(self, closed):
        self._closed = closed
        self.asked = 0

    def is_closed(self):
        self.asked += 1
        return self._closed


async def _drive_the_loop(page, give_back, turns=1):
    """Run the real watcher loop until it has done `turns` passes. → what it did.

    STOPPED FROM OUTSIDE rather than by turning the interval down, because the interval is a
    local inside the function and not a module constant — there is nothing to patch. The loop
    parks on `wait_for(stop_event.wait(), timeout=12)` between passes, so setting the event
    releases it immediately and the whole thing takes milliseconds either way."""
    calls = {"n": 0}
    stop = _asyncio.Event()

    async def relaunch():
        calls["n"] += 1
        stop.set()
        return give_back

    saved = {n: getattr(_ow, n) for n in
             ("_write_watcher_debug", "load_pending_confirmations")}
    _ow._write_watcher_debug = lambda *a, **k: None
    _ow.load_pending_confirmations = lambda *a, **k: []
    task = _asyncio.ensure_future(
        _ow.watch_pending_confirmations(page, None, stop, {}, relaunch))
    try:
        # Long enough for the loop to make its pass and reach the wait; it does no I/O here.
        await _asyncio.sleep(0.35)
        stop.set()
        await _asyncio.wait_for(task, timeout=20)
    except Exception as e:                                # noqa: BLE001 - reported, not raised
        calls["error"] = repr(e)
        task.cancel()
    finally:
        for n, v in saved.items():
            setattr(_ow, n, v)
    return calls


fresh = _Page(closed=False)
dead = _asyncio.run(_drive_the_loop(_Page(closed=True), fresh))
chk("a page that reports itself closed makes the real loop rebuild",
    dead.get("n") == 1, dead)
chk("  ...and the loop asks the REPLACEMENT whether it is alive, not the corpse",
    fresh.asked > 0,
    "rebuilding without adopting the new page leaves the loop polling a dead one forever, "
    "and end-of-run cleanup closing the wrong browser")

# AND IT MUST NOT REBUILD A HEALTHY ONE. A liveness check that always says "dead" would pass
# every assertion above while relaunching the browser every twelve seconds for the whole run.
alive = _asyncio.run(_drive_the_loop(_Page(closed=False), _Page(closed=False)))
chk("a page that is fine is left alone", alive.get("n", 0) == 0, alive)

# The signature is checked too, because the sections above read the engine's text and a comment
# mentioning relaunch would satisfy them.
import inspect as _inspect  # noqa: E402

_sig = _inspect.signature(_ow.watch_pending_confirmations)
chk("watch_pending_confirmations really takes a relaunch callable",
    "relaunch" in _sig.parameters, str(_sig))
chk("and it defaults to None, so omitting it is silent rather than a crash",
    _sig.parameters["relaunch"].default is None,
    "which is exactly why main_edit_test could omit it for months without anyone noticing")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
