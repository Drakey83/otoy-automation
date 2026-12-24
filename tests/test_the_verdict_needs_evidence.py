"""How the watcher decides a generation succeeded — the one judgement the whole app exists for.

WHY THIS FILE EXISTS. `_resolve_pending_via_queue_api` is the primary confirmation pass: it reads
the site's own queue and decides, per model, success / failed / still waiting. Everything the
operator sees and everything posted to the team channel comes from that decision. It had no test.
Not a weak one — none: `TERMINAL_STREAK_REQUIRED`, `seen_in_queue` and `_match_queue_job` appeared
in zero assertions across the whole suite.

AND IT WAS WRONG. oa_watcher states its own rule at length — "NO terminal verdict is ever recorded
from a single observation… a terminal verdict must be observed on TWO consecutive checks" — and
applied it to the DOM fallback only. The queue path recorded a terminal `success` the first time a
job it had previously seen was missing from every bucket, reasoning that a real failure would
still be listed under failedJobs.

That reasoning is sound and the evidence is not: absence is also what a dropped API response looks
like, and what a name collision looks like when a twin in the other phase claims the job id first.
This is the weakest evidence behind any verdict the watcher records — everywhere else something
was SEEN (a dot, an error string, a cost, a status field), and here nothing was.

WHAT IS DRIVEN HERE. The real function, against fabricated queue payloads, with the dashboard and
the four state files faked at their own boundaries. No re-implementation: if the decision changes,
these go red.
"""
import asyncio
import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import oa_watcher as w  # noqa: E402

SANDBOX = tempfile.mkdtemp(prefix="otoy_verdict_")


class FakeDashboard:
    """Records the verdicts it is handed, in order."""

    def __init__(self):
        self.calls = []

    def update(self, name, status, error=None, duration=None):
        self.calls.append((name, status))

    def update_edit(self, name, status, error=None, duration=None):
        self.calls.append((name, status))

    def statuses(self, name):
        return [s for n, s in self.calls if n == name]


def _now_z():
    """Now, in the site's own format — UTC with a Z, which is what it really sends."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def job(name, job_id="j1"):
    # THE FIELD NAMES ARE THE SITE'S, not ours. _match_queue_job reads `model` (or `label`) and
    # nothing else — a fixture using `name` matches no job at all, which presents as "the queue
    # was empty" and quietly turns every case below into the same case. Worth stating because
    # that is exactly how the first version of this file passed section 4 for the wrong reason.
    return {"id": job_id, "model": name, "cost": "12"}


def run_cycles(queues, pending, site_has_it=True):
    """Drive the REAL resolver once per queue payload. → (dashboard, final pending list).

    site_has_it is WHAT THE SITE ACTUALLY PRODUCED, which the resolver asks about before it
    calls a vanished job a success. That question is the subject of section 2: the old rule
    inferred success from absence, and a run whose watcher had been dead for eleven minutes
    turned that inference into a Confirmed card for a generation the site never had.
    site_has_it=False is that run.

    Everything it reaches for outside itself is redirected: the queue fetch returns our payload,
    the pending file is held in memory, and the side channels (hints, delayed failures, credits,
    costs, debug) are stubbed so the decision is the only thing under test.
    """
    dash = FakeDashboard()
    state = {"pending": [dict(p) for p in pending]}
    saved = {n: getattr(w, n) for n in
             ("_fetch_account_queue", "load_pending_confirmations", "save_pending_confirmations",
              "_write_watcher_debug", "load_delayed_failures", "save_delayed_failures",
              "_refresh_credits_spent", "_record_model_cost", "learn_from_failure",
              "learn_from_success", "_site_json")}

    async def _no_credits(*a, **k):
        return None

    try:
        w.load_pending_confirmations = lambda *a, **k: [dict(p) for p in state["pending"]]
        w.save_pending_confirmations = lambda items, *a, **k: state.update(pending=list(items))
        w._write_watcher_debug = lambda *a, **k: None
        w.load_delayed_failures = lambda *a, **k: []
        w.save_delayed_failures = lambda *a, **k: None
        w._refresh_credits_spent = _no_credits
        w._record_model_cost = lambda *a, **k: None
        # The watcher learns through oa_learning's record-and-persist pair (A11); both are
        # stubbed so no lesson from a fake failure reaches the real model_hints.json.
        w.learn_from_failure = lambda *a, **k: {}
        w.learn_from_success = lambda *a, **k: {}

        # THE SITE'S OWN RECORD OF WHAT IT PRODUCED. A vanished job is a success only if the
        # site has a generation for it; inference from absence is what produced a Confirmed card
        # for a generation that never existed.
        async def _site(page, path, shaped=None):
            if not site_has_it:
                return {"data": []}
            return {"data": [{"id": "r", "meta": {"generation_history": {"queue_id": "j1"}},
                              "attributes": {"failureMessage": None, "createdAt": _now_z()}}]}

        w._site_json = _site
        for payload in queues:
            async def _fetch(*a, _p=payload, **k):
                return _p
            w._fetch_account_queue = _fetch
            asyncio.run(w._resolve_pending_via_queue_api(None, dash, {}))
    finally:
        for n, v in saved.items():
            setattr(w, n, v)
    return dash, state["pending"]


IN_QUEUE = {"inProgressJobs": [job("Model A")], "notStartedJobs": [],
            "completedJobs": [], "failedJobs": []}
EMPTY = {"inProgressJobs": [], "notStartedJobs": [], "completedJobs": [], "failedJobs": []}
PENDING = [{"name": "Model A", "search_name": "Model A", "phase": "main",
            "submitted_at": "2026-08-14T00:00:00", "seen_in_queue": True,
            "started_confirmed": True}]

try:
    print("1) A SEEN JOB THAT VANISHES ONCE IS NOT YET A SUCCESS")
    dash, still = run_cycles([EMPTY], PENDING)
    chk("one empty cycle records no terminal verdict",
        "success" not in dash.statuses("Model A"), dash.calls)
    chk("  and the model is still being watched", len(still) == 1, still)

    print("\n2) TWICE IN A ROW IS")
    # AND ONLY WHEN THE SITE HAS THE GENERATION, which is new. This used to be the whole rule:
    # seen once, gone twice, therefore finished. It reads as sound and it was, while the watcher
    # was polling — its own reasoning says as much, "a failure would still be in failedJobs,
    # which we poll every cycle". After an eleven-minute blackout that premise is gone and the
    # conclusion is not, which is how Tada 1B was reported Confirmed on a run where the site
    # holds no generation of it at all. So the resolver asks now, and both answers are covered.
    dash, still = run_cycles([EMPTY, EMPTY], PENDING)
    chk("two consecutive empty cycles confirm success",
        "success" in dash.statuses("Model A"), dash.calls)
    dash_none, _still_none = run_cycles([EMPTY, EMPTY], PENDING, site_has_it=False)
    chk("  but NOT when the site has no generation for it",
        "success" not in dash_none.statuses("Model A"), dash_none.calls)
    chk("  it is recorded as a failure instead",
        "failed" in dash_none.statuses("Model A"),
        "left pending forever is not honest either — a run has to say what happened")
    chk("  and it stops being watched", len(still) == 0, still)

    print("\n3) A SIGHTING IN BETWEEN BREAKS THE RUN")
    # THE DIFFERENCE BETWEEN "TWO CONSECUTIVE" AND "TWO". A job that disappears, comes back, and
    # disappears again has been seen alive in the middle — that is a flapping queue, not a
    # finished job, and counting the two absences together is the bug this guards.
    dash, still = run_cycles([EMPTY, IN_QUEUE, EMPTY], PENDING)
    chk("absence either side of a sighting does not add up to a verdict",
        "success" not in dash.statuses("Model A"), dash.calls)
    chk("  and it is still being watched", len(still) == 1, still)

    print("\n4) A REAL FAILURE IS STILL A FAILURE, FIRST TIME")
    FAILED = {"inProgressJobs": [], "notStartedJobs": [], "completedJobs": [],
              "failedJobs": [dict(job("Model A"), errorMessage="site said no")]}
    dash, _still = run_cycles([FAILED], PENDING)
    chk("a job in failedJobs is recorded as failed",
        "failed" in dash.statuses("Model A"), dash.calls)
    chk("  and never as a success", "success" not in dash.statuses("Model A"), dash.calls)

    print("\n5) A JOB NEVER SEEN IN THE QUEUE IS NOT CONFIRMED BY ITS ABSENCE")
    # `seen_in_queue` is what makes absence meaningful. Without it, absence means the job may
    # never have been created at all — the opposite conclusion.
    never = [dict(PENDING[0], seen_in_queue=False, started_confirmed=False)]
    dash, _still = run_cycles([EMPTY, EMPTY], never)
    chk("absence alone never yields a success",
        "success" not in dash.statuses("Model A"), dash.calls)

    print("\n6) THE RULE IS THE ONE THE FILE STATES")
    chk("the streak requirement is shared, not written out twice",
        w.TERMINAL_STREAK_REQUIRED >= 2, w.TERMINAL_STREAK_REQUIRED)
    src = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
    # AT THE COMPARISON, not "somewhere in the file". A window of N characters after the first
    # mention is a guess about how long the surrounding comment is, and this file's comments are
    # long — the first version of this check failed for that reason alone.
    # THE COMPARISON LINE ITSELF, and the neighbourhood is not good enough. A window of a few
    # hundred characters passed on a version where the comparison said `< 2` — because the log
    # line two rows down still mentioned TERMINAL_STREAK_REQUIRED, so the constant was present
    # and the threshold was still hard-coded. Proximity is not use.
    import re as _re
    _cmp = _re.search(r"if\s+\w+\s*<\s*([A-Za-z_0-9]+)\s*:", src[src.index("aged_out_streak"):])
    chk("  the queue path compares the streak against something", _cmp is not None,
        "the primary confirmation path is not applying the streak rule at all")
    if _cmp:
        chk("  and against the shared constant, not a number of its own",
            _cmp.group(1) == "TERMINAL_STREAK_REQUIRED",
            f"compares against {_cmp.group(1)!r} — a copied threshold is how the two "
            f"confirmation paths drift apart, which is the bug this file exists for")
finally:
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
