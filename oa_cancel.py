"""Cancel: the flag on disk, and the exception that gets out of the way of everything.

Five tiny things, and they are here because EVERYTHING needs them. Pressing Cancel writes a
file; every slow step in a run checks for it and raises. That single dependency was the only
reason several large, otherwise self-contained parts of the engine could not be lifted out —
699 lines of page-navigation code, for instance, reached back into the engine for exactly
this and nothing else.

A small leaf whose lines are mostly this explanation, and which unlocks far more than its size.
Deliberately a leaf: it imports nothing
of ours, so anything at all may depend on it without creating a cycle.

WHY RunCancelled SUBCLASSES BaseException — do not "fix" this. Ordinary exceptions are caught
by the countless `try/except Exception` blocks scattered through the fill and upload code, and
a Cancel swallowed by one of those is a Cancel that does nothing. Subclassing BaseException,
the way asyncio's own CancelledError does, means it sails straight past them to the two
handlers that explicitly want it: run_model, which then records no failure, and the run loop,
which stops cleanly. That is the whole difference between a user pressing Cancel and a real
error.
"""
import os as _os

from oa_phase import PHASE


_STOP_FLAG = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "stop_automation.flag")

_RUNNING_FLAG = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                              "automation_running.flag")
# How long a Stop is allowed to be polite before it stops asking. Long enough for a model to
# finish the step it is on and unwind normally; short enough that nobody sits watching a dead
# button. Measured against the incident that prompted it: the engine ignored Stop for over
# three minutes and had to be killed by hand.
_STOP_GRACE_S = 25


def _stop_requested():
    # LATCHED, because the flag does not outlive the run and the question does. Everything
    # after the queue stops — the failure write-up, the plain-English digest, the prompt
    # refresh, the saved-question pass — asks Claude, and the flag is cleared before any of
    # them run, so none of them could tell they were working on a run somebody had stopped.
    #
    # On PHASE rather than as a module global here: that object exists precisely so a fact
    # about "which run this process is" has one home however many module objects exist, and
    # the globals audit is right to keep pushing new ones onto it.
    if _os.path.exists(_STOP_FLAG):
        PHASE.was_cancelled = True
        return True
    return False


def the_run_was_cancelled():
    """Did somebody press Stop during this process's run?

    Reported as the app "taking forever to cancel", and force-closed. The engine itself was
    innocent: the console shows "Cancel requested" and the run summary printed in the same
    breath, 139 seconds in. What kept the app busy afterwards was the post-run work — four
    separate Claude asks about a run with nothing in it (0 succeeded, 38 never tried), each
    with its own timeout.

    Pressing Stop means stop. A digest of a run that was abandoned is worth nothing, and
    waiting minutes for one is the opposite of what the button says.
    """
    return PHASE.was_cancelled


def make_sure_the_stop_lands(grace_s=_STOP_GRACE_S):
    """Once Stop is pressed, guarantee the run really ends. Idempotent; starts one thread.

    EVERY OTHER STOP CHECK IS COOPERATIVE, and cooperation is exactly what fails here. The flag
    is polled in dozens of places and each one ends the run promptly — but only if the engine
    reaches it. Anything that blocks and does not look (a site call that never answers, a wait
    with no stop check in it, a step nobody thought about) holds the whole run past a Stop the
    owner has already pressed, and from outside that is a button that does nothing:

        "I tried to cancel and its not working"
        "i want to be able to cancel a run and it not be unresponsive"

    So this is NOT another polite check. It is a daemon thread that watches the flag, gives the
    clean path a real chance to unwind, and then ends the process itself. The grace period is
    what keeps it a safety net rather than a hazard: a run that stops properly is never touched
    by it, because the process is already gone.

    The running flag goes first, so the interface never shows a run that no longer exists.
    """
    import threading as _th
    # THE THREAD IS ITS OWN RECORD. A module flag saying "already started" is one more piece of
    # mutable global state for something the runtime can simply be asked about.
    if any(t.name == "stop-enforcer" for t in _th.enumerate()):
        return

    def _watch():
        import time as _t
        pressed_at = None
        while True:
            try:
                if _os.path.exists(_STOP_FLAG):
                    if pressed_at is None:
                        pressed_at = _t.monotonic()
                    elif _t.monotonic() - pressed_at > grace_s:
                        try:
                            if _os.path.exists(_RUNNING_FLAG):
                                _os.remove(_RUNNING_FLAG)
                        except OSError:
                            pass
                        print("\n  STOP: the run did not end within %ds of being asked — "
                              "ending it here so the button is never a lie." % grace_s,
                              flush=True)
                        _os._exit(1)
                else:
                    pressed_at = None
            except Exception:
                pass
            _t.sleep(0.5)

    _th.Thread(target=_watch, name="stop-enforcer", daemon=True).start()

def _clear_stop_flag():
    # AND THIS IS WHERE A RUN BEGINS, which is why the enforcer is armed here rather than by a
    # separate call the next entry point can forget. Three places start a run and all three
    # clear the flag first; none of them has to know the enforcer exists.
    make_sure_the_stop_lands()
    if _os.path.exists(_STOP_FLAG):
        _os.remove(_STOP_FLAG)


class RunCancelled(BaseException):
    """Raised the instant a Cancel is detected mid-model, to abort the current
    model's long setup (fill/upload/wait-for-Create) immediately instead of
    letting it run to completion.

    Subclasses BaseException (NOT Exception) on purpose — like asyncio's own
    CancelledError — so the countless `try/except Exception` blocks scattered
    through the fill/upload code can't accidentally swallow it: it sails past
    them straight up to the handlers that explicitly catch RunCancelled
    (run_model, which then doesn't record a failure, and the main run loop,
    which stops the whole run cleanly). That's the difference between a user
    Cancel and a real error."""
    pass


async def _sleep_unless_stopped(seconds, slice_s=0.05):
    """Sleep, but come back the instant Cancel is pressed. True if it was.

    WHY THIS EXISTS. Cancel works by a file appearing, and every slow step is supposed to look
    for it. Nine polling loops did not: the model picker could sit for twenty seconds, the media
    browse for fifteen, the upload drain for twenty, each one sleeping in quarter- and
    half-second slices and never once asking. A Cancel pressed at the wrong moment therefore did
    nothing at all until whichever loop it landed in ran out of attempts — and they compound,
    because a model goes through several of them in a row.

    Reported as Cancel taking "forever". It is not a mystery once the loops are counted: worst
    case is their sum, not any one of them.

    SLICED RATHER THAN SLEPT, twenty times a second. The flag is a single file-existence check —
    microseconds — so the poll costs nothing measurable next to the browser work these loops are
    waiting on, and it makes the worst case one twentieth of a second instead of twenty seconds.
    Asked for directly: "the cancel needs to be as fast as possible".

    RETURNS rather than raising, deliberately. Some of these loops are in the watcher and the
    thumbnail capture, which run after a run is over and must finish their work rather than be
    torn out of it. The submit path already has _raise_if_cancelled() at its own boundaries; what
    these loops need is to stop looping.
    """
    import asyncio as _asyncio
    remaining = float(seconds)
    while remaining > 0:
        if _os.path.exists(_STOP_FLAG):
            return True
        await _asyncio.sleep(min(slice_s, remaining))
        remaining -= slice_s
    return _os.path.exists(_STOP_FLAG)


def _raise_if_cancelled():
    """Abort the current model's work immediately if Cancel was clicked. Sprinkled
    through the slow per-model steps (run_profile, click_create's wait, between
    run_model's steps) so Cancel takes effect in ~1s instead of after the current
    model finishes. Cheap — just a file-existence check."""
    if _os.path.exists(_STOP_FLAG):
        raise RunCancelled()
