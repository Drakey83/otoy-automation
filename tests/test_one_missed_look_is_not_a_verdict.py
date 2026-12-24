"""One missed look at the queue is not a verdict, and a pass that dies does not run twice.

TWO WAYS THE QUEUE READER SPENT A REAL RESUBMISSION ON NOTHING.

The first: a job the reader had never seen, older than the 90-second grace, was declared "never
appeared" and failed — then resubmitted — on ONE unmatched observation. The module states its own
rule three screens lower ("Never appeared requires MULTIPLE consecutive misses AND the age
threshold — one hiccup can't strand a model that's actually fine") and applied it to the DOM
fallback only, where three misses over three minutes are demanded. `_match_queue_job` comes up
empty for a category-string mismatch, for a job claimed by the same-named twin in the other
phase, and for one malformed reply — each of them one hiccup, each of them a charge.

The second: when the queue resolver raised part-way through its list, the caller printed
"falling back to DOM scrape" and did exactly that, with the pending snapshot it had taken at the
top of the pass — after the resolver had already recorded failures and queued resubmissions for
the items it did get through. Those items were recorded and resubmitted again by the scrape, and
because the resolver's merge-save never ran, again by the next API cycle.

What is proven here, on the REAL resolver against fabricated queue payloads (the same harness
shape as test_the_verdict_needs_evidence):
  1. the API path counts misses in `api_miss_streak` and gates "never appeared" on the SAME
     constant the DOM path uses (`MISS_STREAK_REQUIRED` — one rule, defined once); a sighting
     resets the count; the DOM path is untouched;
  2. live: one empty look at an old, never-seen job records nothing and keeps watching; three in
     a row fail it exactly once and queue exactly one resubmission; a sighting in between breaks
     the run;
  3. live: when the matcher raises on the second of three items, the first item's verdict is
     saved (it leaves the pending list), the second and third are kept, the exception still
     propagates, and the next cycle does not record the first item again;
  4. the caller ABANDONS the pass on a resolver exception rather than scraping the DOM with a
     stale snapshot — its handler returns None, and the history view is never opened.
"""
import ast
import asyncio
import io
import os
import re
import sys
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import oa_watcher as w                                                   # noqa: E402

SRC = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()


class FakeDashboard:
    def __init__(self):
        self.calls = []

    def update(self, name, status, error=None, duration=None):
        self.calls.append((name, status))

    def update_edit(self, name, status, error=None, duration=None):
        self.calls.append((name, status))

    def statuses(self, name):
        return [s for n, s in self.calls if n == name]


class FakePage:
    """Answers every page call with nothing, so a fall-through into the DOM scrape shows up as
    a FAILED check (the history view was opened) rather than as a stack trace."""
    url = "https://dev.example.com/history"

    async def evaluate(self, *a, **k):
        return True

    def __getattr__(self, name):
        async def _nothing(*a, **k):
            return [] if name.endswith("_all") else None
        return _nothing


def job(name, job_id="j1"):
    return {"id": job_id, "model": name, "cost": "12"}


def payload(**buckets):
    p = {"inProgressJobs": [], "notStartedJobs": [], "completedJobs": [], "failedJobs": []}
    p.update(buckets)
    return p


EMPTY = payload()
IN_QUEUE = payload(inProgressJobs=[job("Model A")])


def old(seconds=600):
    return (datetime.now() - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S")


def never_seen(name="Model A"):
    return {"name": name, "search_name": name, "phase": "main", "submitted_at": old(),
            "seen_in_queue": False, "started_confirmed": False}


STUBBED = ("_fetch_account_queue", "load_pending_confirmations", "save_pending_confirmations",
           "_write_watcher_debug", "load_delayed_failures", "save_delayed_failures",
           "_refresh_credits_spent", "_record_model_cost", "learn_from_failure",
           "learn_from_success", "_site_json", "_match_queue_job", "ensure_history_list_view",
           "_fetch_generation_failure_message", "_resolve_pending_via_queue_api")


def drive(queues, pending, match=None, page=None):
    """The REAL resolver once per payload → (dashboard, final pending, delayed failures, raised)."""
    dash = FakeDashboard()
    state = {"pending": [dict(p) for p in pending], "delayed": []}
    saved = {n: getattr(w, n) for n in STUBBED}
    raised = []

    async def _none(*a, **k):
        return None

    async def _probe_message(*a, **k):
        return "Generation failed: probe"

    try:
        w.load_pending_confirmations = lambda *a, **k: [dict(p) for p in state["pending"]]
        w.save_pending_confirmations = lambda items, *a, **k: state.update(pending=list(items))
        w._write_watcher_debug = lambda *a, **k: None
        w.load_delayed_failures = lambda *a, **k: list(state["delayed"])
        w.save_delayed_failures = lambda items, *a, **k: state.update(delayed=list(items))
        w._refresh_credits_spent = _none
        w._record_model_cost = lambda *a, **k: None
        w.learn_from_failure = lambda *a, **k: {}
        w.learn_from_success = lambda *a, **k: {}
        w._site_json = _none
        w._fetch_generation_failure_message = _probe_message
        if match is not None:
            w._match_queue_job = match
        for p in queues:
            async def _fetch(*a, _p=p, **k):
                return _p
            w._fetch_account_queue = _fetch
            try:
                asyncio.run(w._resolve_pending_via_queue_api(page, dash, {}))
            except Exception as e:                                       # noqa: BLE001
                raised.append(e)
    finally:
        for n, v in saved.items():
            setattr(w, n, v)
    return dash, state["pending"], state["delayed"], raised


# ── 1. one rule, shared ───────────────────────────────────────────────────────────────────
print("1) THE API PATH GATES 'NEVER APPEARED' ON THE SHARED STREAK RULE")
i_age = SRC.find("if age > QUEUE_API_MISS_GRACE_S:")
i_fail = SRC.find("_model_fail_counts[name] = _model_fail_counts.get(name, 0) + 1", i_age)
branch = SRC[i_age:i_fail] if i_age > 0 and i_fail > 0 else ""
chk("the never-appeared branch still exists", bool(branch))
chk("  it counts the misses (api_miss_streak) before failing anyone", "api_miss_streak" in branch)
chk("  and demands MISS_STREAK_REQUIRED of them — the DOM path's own constant",
    "MISS_STREAK_REQUIRED" in branch)
chk("  which is defined exactly once (one rule, not a second copy for the API)",
    len(re.findall(r"^MISS_STREAK_REQUIRED\s*=", SRC, re.M)) == 1
    and not re.search(r"API_MISS_STREAK", SRC))
i_match = SRC.find("status, job = _match_queue_job(item, jobs_index, claimed_ids)")
i_failed = SRC.find('if status == "failed":', i_match)
between = SRC[i_match:i_failed] if i_match > 0 and i_failed > 0 else ""
chk("a sighting in any bucket resets the count", 'item["api_miss_streak"] = 0' in between)
chk("the DOM path is untouched: three misses and 180 s, as before",
    'item["miss_streak"] >= MISS_STREAK_REQUIRED' in SRC and "age > 180" in SRC)

# ── 2. live: the count ────────────────────────────────────────────────────────────────────
print("\n2) LIVE: ONE EMPTY LOOK KEEPS WATCHING; THREE FAIL IT ONCE; A SIGHTING RESETS")
dash, still, delayed, raised = drive([EMPTY], [never_seen()])
chk("one unmatched observation of an old, never-seen job records no verdict",
    "failed" not in dash.statuses("Model A") and not raised, (dash.calls, raised))
chk("  it is still being watched, with one miss on the count",
    len(still) == 1 and still[0].get("api_miss_streak") == 1, still)
chk("  and nothing was queued for resubmission", delayed == [], delayed)

dash, still, delayed, raised = drive([EMPTY, EMPTY, EMPTY], [never_seen()])
chk("three consecutive misses fail it — exactly once",
    dash.statuses("Model A").count("failed") == 1, dash.calls)
chk("  one resubmission is queued", len(delayed) == 1, delayed)
chk("  and it stops being watched", still == [], still)

dash, still, delayed, raised = drive([EMPTY, EMPTY, IN_QUEUE], [never_seen()])
chk("two misses and then a sighting is not a verdict",
    "failed" not in dash.statuses("Model A"), dash.calls)
chk("  the sighting reset the count to zero",
    len(still) == 1 and still[0].get("api_miss_streak") == 0
    and still[0].get("seen_in_queue") is True, still)

# ── 3. live: a pass that dies part-way ────────────────────────────────────────────────────
print("\n3) LIVE: WHEN THE MATCHER RAISES ON ITEM TWO, ITEM ONE IS SAVED AND TWO AND THREE ARE KEPT")
real_match = w._match_queue_job


def match_that_dies_on_two(item, jobs_index, claimed_ids):
    if item["name"] == "Model 2":
        raise RuntimeError("one malformed job")
    return real_match(item, jobs_index, claimed_ids)


THREE = [dict(never_seen("Model 1"), seen_in_queue=True),
         dict(never_seen("Model 2"), seen_in_queue=True),
         dict(never_seen("Model 3"), seen_in_queue=True)]
FAILED_ONE = payload(failedJobs=[dict(job("Model 1", "f1"), status="failed")])
dash, still, delayed, raised = drive([FAILED_ONE], THREE, match=match_that_dies_on_two)
chk("the exception still propagates (the caller must know the pass died)",
    len(raised) == 1 and "malformed" in str(raised[0]), raised)
chk("item one's verdict was recorded", dash.statuses("Model 1") == ["failed"], dash.calls)
chk("  and SAVED: it left the pending list", all(it["name"] != "Model 1" for it in still), still)
chk("  while the item that raised and the one never reached are still waiting",
    sorted(it["name"] for it in still) == ["Model 2", "Model 3"], still)
chk("  with exactly one resubmission queued", len(delayed) == 1, delayed)
# the next cycle, with a well-behaved matcher, must not record item one again
dash2, still2, delayed2, raised2 = drive([FAILED_ONE], still)
chk("the next cycle does not fail item one a second time",
    dash2.statuses("Model 1") == [], dash2.calls)

# ── 4. the caller abandons, never scrapes with a stale snapshot ──────────────────────────
print("\n4) THE CALLER ABANDONS THE PASS ON A RESOLVER EXCEPTION")
tree = ast.parse(SRC)
gather = next((f for f in ast.walk(tree) if isinstance(f, ast.AsyncFunctionDef)
               and f.name == "_gather_history_rows_for_pending"), None)
handler_returns = False
if gather is not None:
    for n in ast.walk(gather):
        if isinstance(n, ast.Try) and any(
                isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_resolve_pending_via_queue_api"
                for st in n.body for c in ast.walk(st)):
            handler_returns = all(h.body and isinstance(h.body[-1], ast.Return) for h in n.handlers)
chk("the handler around the queue resolver ends in a return (abandon), not a fall-through",
    gather is not None and handler_returns)

opened = []


async def _records_the_open(page):
    opened.append(page)


async def _resolver_that_dies(*a, **k):
    raise RuntimeError("the queue reply was malformed")


saved = {n: getattr(w, n) for n in ("_resolve_pending_via_queue_api", "ensure_history_list_view",
                                     "_write_watcher_debug")}
try:
    w._resolve_pending_via_queue_api = _resolver_that_dies
    w.ensure_history_list_view = _records_the_open
    w._write_watcher_debug = lambda *a, **k: None
    try:
        got = asyncio.run(w._gather_history_rows_for_pending(FakePage(), [never_seen()],
                                                             FakeDashboard(), {}))
    except Exception as _e:                                              # noqa: BLE001
        got = f"CRASHED: {_e!r}"        # a fall-through into the scrape, reported as a failure
finally:
    for n, v in saved.items():
        setattr(w, n, v)
chk("live: after the resolver raises, the pass is abandoned (None)", got is None, repr(got))
chk("  and Usage History is never opened for a scrape", opened == [], opened)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
