"""A stopwatch on every stage of a model, so where the time goes is recorded rather than guessed.

WHY THIS EXISTS. Asked directly, and it was the right correction:

    "you need to find a better way to 'see' stuff or make better logs that track these things"

The run was capped at 2-3 generations in flight and nobody could say why. Every attempt to
answer it came from arithmetic on the two timestamps that DO get written — the model started,
the model was submitted — and the difference between them is elapsed time. Elapsed time cannot
tell working apart from waiting, so the first answer ("it is all form-filling") was wrong, and
was corrected by someone who had simply watched the screen: it sits on forms doing nothing.

You cannot fix what you cannot see. This records it.

WHAT IT COSTS. One time.time() at each end of a stage. The measurement itself is free, and it
is deliberately dumb: no sampling, no aggregation, no thresholds. It writes what happened.

WHAT IT IS NOT. Not a profiler and not a debug switch — it is always on. A diagnostic that has
to be turned on is a diagnostic that is off during the run you needed it for, which is exactly
how the last two weeks went.

READING IT. Every model prints one line:

    timing  Reve v2.1  26.4s = login 0.2 · select 8.1 · fill 4.3 · create 11.9   (of which: upload 3.1)

and the same numbers go into run_log.json under `timings`, so a whole run can be totalled
afterwards without re-reading the console.

An UNACCOUNTED figure appears when the stages do not add up to the wall-clock total. That gap
is time inside run_model that no stage covers, and it is the most interesting number here —
it is where the invisible waiting lives.
"""
import time

# Fixed lists rather than free-form strings, so a typo cannot invent a new column that
# reads as a new discovery.
# TOP-LEVEL stages. These must not overlap each other: the "unaccounted" figure below is
# wall-clock minus their sum, and it is only meaningful if nothing is counted twice.
STAGES = ("login", "select", "fill", "create")

# SUB-stages, measured INSIDE one of the above. Reported for their own sake and deliberately
# excluded from the arithmetic — uploading happens during `fill`, so adding it to the sum
# would count that time twice, make `unaccounted` come out negative, and quietly clamp to
# zero. A measurement that silently reads zero when it is wrong is the exact failure this
# whole file exists to stop.
# `fill` is the stage that dominates a slow model — 76 of 83 seconds on the audio models at the
# tail of a 67-model run, against about a second to actually press Create. Knowing it is "fill"
# is not enough to fix it, so fill now reports its own breakdown: the per-model profile, the
# generic sweep over whatever the profile did not touch, the schema passes, and uploads. Same
# rule as `upload` — measured inside `fill` and excluded from the sum, so nothing is counted
# twice and `unaccounted` cannot be quietly clamped to zero.
SUBSTAGES = ("upload", "profile", "sweep", "schema")


class ModelTiming:
    """Stage timings for ONE model. Created fresh by begin(); never shared."""

    __slots__ = ("name", "started_at", "stages", "_open")

    def __init__(self, name):
        self.name = name
        self.started_at = time.time()
        self.stages = {}
        self._open = {}

    def total(self):
        return time.time() - self.started_at

    def unaccounted(self):
        """Wall clock minus the sum of the TOP-LEVEL stages. Time nothing claims
        responsibility for — the most interesting number here, because it is where waiting
        that no step admits to shows up."""
        return max(0.0, self.total() - sum(v for k, v in self.stages.items() if k in STAGES))

    def summary(self):
        parts = " · ".join(f"{s} {self.stages.get(s, 0.0):.1f}" for s in STAGES
                           if self.stages.get(s))
        sub = " · ".join(f"{s} {self.stages.get(s, 0.0):.1f}" for s in SUBSTAGES
                         if self.stages.get(s))
        if sub:
            parts += f"   (of which: {sub})"
        gap = self.unaccounted()
        tail = f" · UNACCOUNTED {gap:.1f}" if gap >= 1.0 else ""
        return f"{self.total():.1f}s = {parts}{tail}"

    def as_dict(self):
        d = {s: round(self.stages[s], 2) for s in STAGES + SUBSTAGES if s in self.stages}
        d["total"] = round(self.total(), 2)
        gap = self.unaccounted()
        if gap >= 0.5:
            d["unaccounted"] = round(gap, 2)
        return d


# The timing for the model currently being worked on. A module global for the same reason RUN
# is one: the stages are entered from a dozen different modules and threading a timer through
# every signature would be a far larger change than the measurement is worth. Rebound once per
# model by begin(), and read through the functions below only — never imported by name, so no
# module can end up holding a stale one.
_CURRENT = None


def begin(name):
    """Start the stopwatch for a model, and forget the previous one's waits."""
    global _CURRENT
    _CURRENT = ModelTiming(name)
    _WAITS.clear()          # per MODEL, not per run — see the wait tracer below
    return _CURRENT


def current():
    return _CURRENT


class stage:
    """Time one stage:  with oa_timing.stage("select"): ...

    Re-entrant by ACCUMULATION, not by nesting: entering "upload" three times for three files
    adds all three durations to one number, which is what you want to read. Nested use of the
    SAME stage would double-count, so it is guarded.

    Never raises and never swallows: an exception inside the block still records the time
    spent before it, then propagates. A failed stage is the one whose duration matters most.
    """

    __slots__ = ("name", "_t0", "_skip")

    def __init__(self, name):
        self.name = name
        self._t0 = None
        self._skip = False

    def __enter__(self):
        t = _CURRENT
        if t is None or self.name in t._open:
            self._skip = True
            return self
        t._open[self.name] = True
        self._t0 = time.time()
        return self

    def __exit__(self, *exc):
        if self._skip:
            return False
        t = _CURRENT
        if t is not None:
            t.stages[self.name] = t.stages.get(self.name, 0.0) + (time.time() - self._t0)
            t._open.pop(self.name, None)
        return False            # never suppress an exception

    # Same object works for `async with`, so call sites do not have to care which they are in.
    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, *exc):
        return self.__exit__(*exc)


def finish():
    """Print the line and return the dict for the run log. Safe to call twice."""
    t = _CURRENT
    if t is None:
        return None
    print(f"  timing  {t.name}  {t.summary()}")

    # WHERE THE WAITING WENT. Printed underneath the stages because it is the answer to a
    # different question: the stages say WHICH PART of the model was slow, this says how much
    # of that part was the app standing still, and at which line.
    total_wait, rows = waits_summary()
    out = t.as_dict()
    if total_wait >= 1.0:
        pct = int(total_wait * 100 / max(t.total(), 0.001))
        print(f"          waited {total_wait:.1f}s of that ({pct}%) — "
              + " · ".join(f"{site} {sec:.1f}s x{n}" for site, sec, n in rows))
        out["waited"] = round(total_wait, 2)
        out["wait_sites"] = {site: [round(sec, 2), n] for site, sec, n in rows}
    return out


# ---------------------------------------------------------------------------
# THE WAIT TRACER — every pause the automation takes, and where it took it.
#
# ASKED FOR DIRECTLY, and it is the right ask:
#
#   "i need you to have better tools to be able to see what the automation is doing during
#    the form filling periods and 'see' for yourself how long and how many times it sits
#    there doing absolutely nothing"
#
# The console log cannot answer that, and no amount of parsing it will. It prints when
# something HAPPENS; the gaps between prints are exactly the thing in question, and from the
# outside a 200ms settle and a twelve-second poll that found nothing look identical — a gap.
# Every wrong answer about this app's speed came from trying to infer the gaps.
#
# So the automation records its own pauses. There are 172 fixed waits across the engine plus
# every poll loop, and none of them is going to be edited by hand — so this wraps
# page.wait_for_timeout ONCE, at the point the page is created, and every one of them is
# captured with no call site touched.
#
# WHAT IT COSTS: one time.time() and one stack frame read per wait. The frame read is the only
# real cost and it is taken from an already-materialised traceback, not by walking the stack.
#
# WHAT IT ANSWERS, per model, in the run log and on screen:
#   * how many seconds this model spent waiting, in total
#   * which FILE AND LINE those seconds went to, biggest first
#   * how many times each of those waits fired
#
# That is "how long and how many times it sits there doing nothing", as a number, per model.

import os as _os

# {"oa_upload.py:1024": [total_seconds, times_called]} for the CURRENT model. Reset by begin().
_WAITS = {}
# Waits below this are not worth a line in the report — they are the ordinary 100-200ms
# settles between clicks, and listing hundreds of them would bury the ones that matter. They
# are still counted in the TOTAL, so nothing is hidden, only summarised.
_REPORT_FLOOR_S = 0.5


def _note_wait(site, seconds):
    rec = _WAITS.get(site)
    if rec is None:
        _WAITS[site] = [seconds, 1]
    else:
        rec[0] += seconds
        rec[1] += 1


def install_wait_tracer(page):
    """Wrap this page's wait_for_timeout so every pause is recorded. Idempotent per page.

    Deliberately wraps rather than asking 172 call sites to cooperate: a call site that has to
    opt in is a call site that will be forgotten, and the forgotten one is always the one
    holding the seconds you are looking for.
    """
    # EVERYTHING here is inside the guard, including reading the attribute off the page.
    # The first version put `original = page.wait_for_timeout` above the try, so a page object
    # that raised on attribute access took the whole run down — a measuring instrument
    # breaking the thing it measures, which is the one outcome it must never have. Caught by
    # this function's own test, which is why that test hands it a deliberately hostile object.
    try:
        if getattr(page, "_otoy_wait_traced", False):
            return page
        original = page.wait_for_timeout
    except Exception:
        return page

    async def traced(ms, *a, **kw):
        t0 = time.time()
        try:
            return await original(ms, *a, **kw)
        finally:
            try:
                import traceback
                # The caller of wait_for_timeout — [-1] is this wrapper, [-2] is them.
                fr = traceback.extract_stack(limit=3)[-2]
                site = f"{_os.path.basename(fr.filename)}:{fr.lineno}"
                _note_wait(site, time.time() - t0)
            except Exception:
                pass

    try:
        page.wait_for_timeout = traced
        page._otoy_wait_traced = True
    except Exception:
        pass          # a diagnostic must never be able to break a run

    # AND A BROKEN IN-PAGE PROGRAM IS LOUD, WHOEVER CATCHES IT.
    #
    # The browser reports a program that calls a name nobody defined as a ReferenceError, and
    # this codebase wraps 242 of its page.evaluate calls in a try — 147 of them with a handler
    # that says nothing (measured 2026-09-10). Each of those reads a crash as "nothing to do".
    # Two whole passes were dead that way and nobody could see it: the randomize sweep called a
    # helper that was never written, and the discovery deep scan went out with its markers
    # unexpanded, so every newly discovered model was recorded blank.
    #
    # One place, not 147 edits: the exception still propagates exactly as before — callers'
    # behaviour is unchanged — but the run log now carries a line naming the program and the
    # missing name, so a dead pass can no longer look like an empty form. Only ReferenceError,
    # because that is the shape that means OUR program is malformed; a TypeError from the
    # site's own DOM changing under us is the callers' business and already theirs to handle.
    try:
        if getattr(page, "_otoy_eval_traced", False):
            return page
        _evaluate = page.evaluate
    except Exception:
        return page

    async def loud_evaluate(expression, *a, **kw):
        try:
            return await _evaluate(expression, *a, **kw)
        except Exception as ex:
            try:
                msg = str(ex)
                if "ReferenceError" in msg or "is not defined" in msg:
                    import traceback
                    fr = traceback.extract_stack(limit=3)[-2]
                    head = str(expression).replace("\n", " ").strip()[:90]
                    first = msg.splitlines()[0][:140]
                    print(f"  [page] A PROGRAM THE APP SENT IS BROKEN — {first}\n"
                          f"         sent from {_os.path.basename(fr.filename)}:{fr.lineno}, "
                          f"begins: {head!r}\n"
                          f"         (the caller may swallow this; the program is still broken)")
            except Exception:
                pass
            raise

    try:
        page.evaluate = loud_evaluate
        page._otoy_eval_traced = True
    except Exception:
        pass
    return page


def waits_summary(top=6):
    """(total_seconds, [(site, seconds, times), ...]) for the current model, biggest first."""
    total = sum(v[0] for v in _WAITS.values())
    rows = sorted(((k, v[0], v[1]) for k, v in _WAITS.items() if v[0] >= _REPORT_FLOOR_S),
                  key=lambda r: -r[1])
    return total, rows[:top]
