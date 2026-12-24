"""What the run log says — read here, so that nothing serving HTTP has to know its shape.

FOUR QUESTIONS, all about a log rather than about a request: what happened during a run, which
models genuinely succeeded and are therefore worth re-running through their Edit form, how to
forget the results of a model that has been deleted, and how to tidy a log left behind by a run
that was interrupted.

THE CONFIRMED-SUCCESS ONE IS THE ONE TO BE CAREFUL WITH. It decides what the edit round spends
credits on, so "succeeded" has to mean succeeded in THIS run: a log from a previous run describes
work already paid for, and re-running it would spend real credits against a stale answer. That is
why it takes a start time and refuses a log that cannot prove which run it belongs to.

It reads state through server_state and imports nothing else of ours, so it stays a leaf.
"""
import json
import os
import re

import server_state as _state
from server_state import (  # noqa: F401
    _atomic_write_json, _flag_is_live,
)
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from server_scan import _wipe_thumb_cache

def _confirmed_success_names(started_after=None):
    """The models THIS run confirmed successful — exactly the list an edit round re-runs.

    Same test the dashboard used to apply before this moved off the page (it filtered
    `r.status === 'success'`), read from the run log rather than from React state.

    started_after IS NOT OPTIONAL IN PRACTICE — pass the launch time.
    -------------------------------------------------------------------
    Nothing clears run_log.json when a run starts. So a run that produced nothing at all — it
    crashed before its browser opened, it was killed, the queue resolved empty — leaves the
    PREVIOUS run's log sitting there, and reading it hands back yesterday's nine successes.
    The follow-on then re-generates all nine, for real money, and files the results under the
    old run.

    run_scheduled.py already had this exact guard, with the incident recorded above it: "A run
    that did nothing reported a clean sweep of whatever last happened to succeed." The same
    check belongs here, because this path SPENDS CREDITS on what it reads rather than merely
    reporting it.

    60s of grace, matching the scheduler's: the child stamps its own start a moment after we
    launch it.
    """
    path = _state._RUN_LOG
    try:
        with open(path, encoding="utf-8") as f:
            log = json.load(f) or {}
    except (OSError, ValueError):
        return []
    if started_after is not None:
        stamp = log.get("start_time")
        if not stamp:
            print("  [server] the run log has no start time — refusing to re-run anything "
                  "from it")
            return []
        try:
            import datetime as _dt
            if _dt.datetime.fromisoformat(stamp).timestamp() < started_after - 60:
                print(f"  [server] the run log is from {stamp}, before this run started — "
                      f"refusing to spend credits re-running a previous run's successes")
                return []
        except (ValueError, TypeError) as e:
            print(f"  [server] could not read the run log's start time ({e}) — refusing to "
                  f"re-run anything from it")
            return []
    results = log.get("results") or {}
    return [n for n, r in results.items()
            if isinstance(r, dict) and r.get("status") == "success"]


def _forget_results_for(changed_names, why=""):
    """A model whose place in the queue just changed must not keep last run's card.

    THE REPORT: "when i loaded it back up a lot of them still had thumbnails from the previous
    run — if i switch model queue cards it should reset the cards."

    PRECISE, NOT WHOLESALE. Only the models whose queue membership actually changed are
    forgotten — added or removed. Everything left untouched keeps its result, so adding one
    model to a finished run's queue does not erase the other eighty. Replacing the queue
    outright changes every membership, so that clears everything, which is what it should do.

    This was briefly made wholesale, on the grounds that a new queue overlapping the old one
    leaves shared models wearing their previous results and so looks like nothing happened. It
    is back to the precise version deliberately: "you said you made decisions without asking,
    lets keep them that way." Anything more aggressive is what Reset is for.

    NEVER DURING A RUN. Results are being written into this file as the run goes; deleting
    entries from underneath it takes live cards off the screen. A queue edit mid-run is for the
    NEXT run anyway.

    Never raises — housekeeping must not fail the request it rode in on."""
    try:
        names = {str(n) for n in (changed_names or [])}
        if not names:
            return 0
        if (_flag_is_live(_state._RUNNING_FLAG) or _flag_is_live(_state._DRAINING_FLAG)
                or _flag_is_live(_state._SCHEDULED_FLAG)):
            return 0
        path = _state._RUN_LOG
        if not os.path.exists(path):
            return 0
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        dropped = 0
        for key in ("results", "edit_results"):
            block = data.get(key)
            if not isinstance(block, dict):
                continue
            for n in list(block):
                if n in names:
                    del block[n]
                    dropped += 1
        if dropped:
            _atomic_write_json(path, data)
            print(f"  [queue] cleared {dropped} stale card(s) — {why or 'the queue changed'}")
        return dropped
    except Exception as e:
        print(f"  [queue] could not clear stale cards (non-fatal): {e}")
        return 0


# Matches run_scheduled.py's own completion line, e.g.
#   [2026-07-29 23:50:24] automation exited rc=0 after 322s
_SCHED_EXIT_RE = re.compile(
    r"\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] automation exited rc=(-?\d+)")


def _history_from_log(schedule_id):
    """Run history recovered from a schedule's own log file, oldest first.

    Runs only started being recorded into schedules.json on 2026-07-30, so anything
    that fired before then left no entry and the calendar had no way to know it had
    happened — the first thing the user saw was a successful run reading as though it
    never ran. The log has said so all along, so read it rather than lose the history.

    Counts come from the automation's own end-of-run summary in the console log
    (the same 'Succeeded:'/'Failed:' lines the terminal shows). Only ONE console log
    exists per schedule — it's overwritten each fire — so only the most recent run can
    have real counts. Earlier fires are recorded as having happened, with counts left
    unknown, which is still far better than claiming they never ran.

    Never raises: this is a nicety on top of the live records, and a malformed old log
    must not stop the app from starting.
    """
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(schedule_id))
    log_path = os.path.join(_state.BASE_DIR, "logs", f"scheduled_{safe}.txt")
    if not os.path.exists(log_path):
        return []
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception:
        return []

    finishes = _SCHED_EXIT_RE.findall(text)
    if not finishes:
        return []

    # The counts belong to the LAST fire only (see above).
    succeeded = failed = None
    console = os.path.join(_state.BASE_DIR, "logs", f"scheduled_{safe}_console.txt")
    if os.path.exists(console):
        try:
            with open(console, encoding="utf-8", errors="replace") as f:
                ctext = f.read()
            for label, pat in (("s", r"Succeeded:\s*(\d+)"), ("f", r"Failed:\s*(\d+)")):
                m = re.findall(pat, ctext)
                if m:
                    if label == "s":
                        succeeded = int(m[-1])
                    else:
                        failed = int(m[-1])
        except Exception:
            pass

    history = []
    for i, (day, clock, rc) in enumerate(finishes):
        last = i == len(finishes) - 1
        known = last and succeeded is not None
        s = succeeded if known else 0
        f_ = (failed or 0) if known else 0
        # rc=0 means the automation itself exited cleanly, which is all we know for the
        # older fires. Where the counts survive, they decide it — same rule the live
        # recorder uses (nothing failed AND something succeeded).
        ok = rc == "0" and (f_ == 0 and s > 0 if known else True)
        history.append({
            # The log records when the run FINISHED. Without a recorded start we can't
            # know the occurrence for a run that crossed midnight, so this is a best
            # guess for old runs only — every new run stamps its own occurrence.
            "occurrence": day,
            "at": f"{day}T{clock}",
            "succeeded": s,
            "failed": f_,
            "ok": ok,
            "recovered": True,        # from the log, not stamped live — for debugging
        })
    return history[-60:]


def tidy_interrupted_run(run_log_path=None):
    """Clear the run log if a run died mid-generation. Returns the names that were stuck.

    LIFTED OUT OF STARTUP so it can be called — and therefore tested. It used to sit inline
    inside run(), which meant the suite that claimed to cover it contained its own
    hand-written copy of these six lines and tested the copy. Deleting this entire block
    would not have failed a single check, while the symptom is unmissable: every model that
    was mid-generation shows 'Generating…' forever, on every launch, until someone clears it
    by hand.

    `run_log_path` is for the test, which must never touch the real file. Defaults to the
    real one, so the caller in run() reads exactly as before.
    """
    path = run_log_path or _state._RUN_LOG
    try:
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        stuck = [
            name
            for key in ("results", "edit_results")
            for name, rec in (data.get(key) or {}).items()
            if isinstance(rec, dict) and rec.get("status") == "running"
        ]
        if stuck:
            os.remove(path)
            # AND ITS THUMBNAILS: the cache belongs to the results just cleared (147 MB over
            # 53 cards, measured) and nothing else would ever reclaim it (A25, 2026-09-10).
            try:
                _wipe_thumb_cache("an interrupted run was tidied")
            except Exception as _e:
                print(f"Could not clear the interrupted run's thumbnails: {_e}")
            print(f"A run was interrupted mid-generation ({', '.join(stuck[:3])}"
                  f"{'…' if len(stuck) > 3 else ''}) — cleared its results, "
                  "the same as pressing Reset")
        return stuck
    except (OSError, ValueError) as e:
        # A damaged log must not stop the app starting. Reported rather than swallowed
        # silently, because 'the app forgot the last run' with no explanation is worse than
        # the error itself.
        print(f"Could not tidy an interrupted run: {e}")
        return []
