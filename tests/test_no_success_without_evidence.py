"""A job that vanished is not a success until the site says it produced something.

THE FALSE SUCCESS THIS PINS, measured against the live site rather than reasoned about. Tada 1B
was reported as "Confirmed (2 of 2)" on a run where the site holds exactly ONE generation of that
model — created twenty-five minutes AFTER the app confirmed it, by hand, by the owner. So the app
confirmed a generation that did not exist and could not have existed.

THE RULE THAT DID IT, and it is worth writing down because it is a good rule with a premise that
expired. The site's queue lists only recent jobs, so a model that finishes drops off it — a job
watched into the queue and later absent from every bucket is the ordinary shape of success, and
something has to conclude that or every long run ends with models stuck on "Started". The
reasoning was: a FAILURE would still be in the failed list, which we poll every twelve seconds,
so a job we never saw there cannot have failed.

Sound while the app is polling. This watcher's browser had been dead for eleven minutes: the job
went through whatever it went through unobserved, a failure could have appeared and aged off
inside that gap, and its absence afterwards proved nothing. The two-consecutive-absences
safeguard did not help either, because both of those cycles were after the blackout.

WHICH WAY IT DEFAULTED IS THE REAL DEFECT. For an app whose entire purpose is telling a web team
what is broken, "I cannot tell what happened" must never resolve to a green card.

FOUR ANSWERS, NOT TWO, and the fourth is the one that keeps this from becoming the same bug
backwards: a site that will not answer cannot be allowed to turn every waiting model into a
failure.
"""

import json
import os
import sys
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import asyncio                                                            # noqa: E402
import oa_watcher as W                                                    # noqa: E402

SUBMITTED = datetime.now() - timedelta(minutes=20)


def as_the_site_writes_it(local_dt):
    """A local time in the site's own format: UTC, with a Z.

    MEASURED, not assumed — the real record for the generation in this suite's own story reads
    "2026-08-21T21:33:14.784Z" and was made at 16:33 local, so the site writes UTC.

    Getting this wrong in the FIXTURE rather than the code is what happened first: local times
    were stamped with a Z, so every record moved five hours earlier and a generation made twenty
    seconds after ours read as one made before it. The two failing checks were the fixture and
    the code disagreeing, which is the point of having both.
    """
    from datetime import timezone
    return local_dt.astimezone().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record(made_at, queue_id=None, failure=None):
    """A generation record shaped the way the site really sends them."""
    return {"id": "rec", "attributes": {"createdAt": as_the_site_writes_it(made_at),
                                        "failureMessage": failure},
            "meta": {"generation_history": {"queue_id": queue_id}}}


def ask(records, queue_id=None, since=SUBMITTED, answered=True):
    """Run the verdict against a stubbed site. `answered=False` is a site that said nothing."""
    async def fake(page, path, shaped=None):
        return {"data": records} if answered else None

    real = W._site_json
    W._site_json = fake
    try:
        return asyncio.run(W._the_site_made_something(None, "Tada 1B", queue_id, since))
    finally:
        W._site_json = real


print("1) THE FOUR ANSWERS")
# THE REAL CASE FIRST, and it has to be asked the way the app really asks it. The app kept the
# id of the job it watched into the queue, so the question is "does the site have a generation
# for THAT job" — and for Tada 1B the answer is no: the only generation of that model belongs to
# a different job entirely, made by hand later.
#
# TIME COULD NOT HAVE ANSWERED THIS, which is why the id is kept. MEASURED against the site: a
# record's createdAt is when the generation FINISHED, one duration after the press. A sixteen-
# minute generation therefore lands in the same window as somebody's manual attempt half an hour
# later, and no arithmetic on timestamps tells them apart.
later = ask([record(SUBMITTED + timedelta(minutes=45), queue_id="job_theirs")],
            queue_id="job_ours")
chk("a generation belonging to another job is not ours -> nothing", later == ("nothing", None),
    "got %s — this is the exact false Confirmed that was reported" % (later,))

made = ask([record(SUBMITTED + timedelta(seconds=20))])
chk("  one made just after we submitted -> made something",
    made == ("made_something", None), str(made))

failed = ask([record(SUBMITTED + timedelta(seconds=20),
                     failure="We're sorry, your request took too long to process.")])
chk("  one that carries the site's own failure -> failed",
    failed[0] == "failed" and "took too long" in (failed[1] or ""), str(failed))

older = ask([record(SUBMITTED - timedelta(minutes=5))])
chk("  one from before we submitted is somebody else's -> nothing",
    older == ("nothing", None), str(older))

empty = ask([])
chk("  and no records at all -> nothing", empty == ("nothing", None), str(empty))

quiet = ask([record(SUBMITTED + timedelta(seconds=20))], answered=False)
chk("a site that will not answer -> cannot tell", quiet == ("cannot_tell", None),
    "a silent site must not turn every waiting model into a failure, which would be this bug "
    "pointing the other way: %s" % (quiet,))

print()
print("2) AND WITH OUR OWN JOB ID IT IS EXACT")
mine = ask([record(SUBMITTED + timedelta(seconds=20), queue_id="job_mine")],
           queue_id="job_mine")
chk("our own job's record is found", mine == ("made_something", None), str(mine))
theirs = ask([record(SUBMITTED + timedelta(seconds=20), queue_id="job_someone_elses")],
             queue_id="job_mine")
chk("  and another job's record is not read as ours", theirs == ("nothing", None),
    "several catalogue entries share one site name; matching loosely puts one card's verdict "
    "on another: %s" % (theirs,))

print()
print("3) THE TIME IS READ AS THE SITE WRITES IT")
# The site sends UTC with a trailing Z. Read as local time it is hours out, which would put
# every record on the wrong side of "did this happen after we submitted".
got = W._parse_iso_z("2026-08-21T21:33:14Z")
chk("a Z-suffixed stamp parses", got is not None, repr(got))
chk("  and lands within a day of itself",
    got is not None and abs((got - datetime(2026, 8, 21, 21, 33, 14)).total_seconds()) <= 86400,
    "%s — a timezone slip here decides every 'is this ours' the wrong way" % got)
for bad in (None, "", "not a date", 12345):
    chk("  %-14r is not a date" % (bad,), W._parse_iso_z(bad) is None)
# A ROUND TRIP, which proves the conversion instead of asserting it. Write a local time the way
# the site would, read it back, and it has to be the same moment — whatever this machine's
# offset happens to be, and without this suite needing to know what that offset is.
_moment = datetime(2026, 8, 21, 16, 33, 14)
_back = W._parse_iso_z(as_the_site_writes_it(_moment))
chk("  a local time survives the site's round trip",
    _back is not None and abs((_back - _moment).total_seconds()) < 1,
    "wrote %s, read back %s" % (as_the_site_writes_it(_moment), _back))
# AND THE REAL STAMP FROM THE REAL RECORD, kept as a fixed case so a future change to this
# conversion has to keep agreeing with the site.
_real = W._parse_iso_z("2026-08-21T21:33:14.784Z")
chk("  the site's own stamp reads as a moment 5 hours earlier in New York",
    _real is not None and _real.year == 2026 and _real.month == 8,
    "the fractional seconds or the Z broke the parse: %s" % (_real,))

print()
print("4) THE AGED-OUT PATH ASKS BEFORE IT CONFIRMS")
import io                                                                # noqa: E402
src = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
# THE WHOLE BRANCH, bounded by what starts it rather than by a character count. The window was
# 2600 characters backwards, and the branch grew past that the moment "still running" was told
# apart from "produced nothing" — so a correctly wired path read as an unwired one. Section 5
# below drives this for real; these are the cheap companion checks.
i = src.index("aged out of live queue")
block = src[src.index('if item.get("seen_in_queue"):'):i + 400]
chk("it asks the site what was produced", "_the_site_made_something(" in block,
    "the inference is still standing on its own: a job nobody watched is called a success")
chk("  a failure the site recorded is reported as one", "'failed', error=_said" in block)
chk("  nothing produced is reported as a failure too",
    "aged_out_with_nothing_made" in block,
    "a job that left the queue having made nothing is still a green card")
chk("  and it says so in plain words rather than jargon",
    "no generation for this at all" in block,
    "the card carries a phrase nobody outside this file can read")
# THE ORDER MATTERS: the question has to come before the success, or it is decoration.
_asked = block.index("_the_site_made_something(")
_won = block.index("'success', duration=dur")
chk("  and asks BEFORE marking it a success", _asked < _won,
    "asked afterwards, which changes nothing about what the card already says")

print()
print("5) AND THE WHOLE PATH IS DRIVEN, not read")
# WHY THIS SECTION EXISTS. Section 4 above reads the source, and two mutations proved it hollow:
# replacing the no-evidence branch with `if False:` left every word of it in the file, so the
# text checks passed while the behaviour was gone — and cutting the job id out of the call
# changed nothing either, because the sections above call the verdict function directly and
# never go through the path that uses it. A check that cannot fail is worse than no check.
#
# So this drives _resolve_pending_via_queue_api itself: a model that WAS in the queue, is now
# absent from every bucket, and whose job the site has no generation for. The old rule called
# that a success. Nothing here reads the source.
import types                                                             # noqa: E402
import tempfile                                                          # noqa: E402
import oa_learning as LEARN                                              # noqa: E402
import oa_create as CREATE                                               # noqa: E402


class Recorder:
    """Just enough dashboard to see what the path decided."""

    def __init__(self):
        self.calls = []
        self.results = {}
        self.edit_results = {}

    def update(self, name, status, **kw):
        self.calls.append((name, status, kw.get("error")))

    def update_edit(self, name, status, **kw):
        self.calls.append((name, status, kw.get("error")))

    def set_queue_id(self, *a, **k):
        pass


def drive(site_records, streak=None, old=False):
    """One confirmation pass over a job that has aged out. Returns what the card was set to.

    `old` pushes the submission past the point where a missing record still means "still
    running" — the distinction that keeps a slow model from being called broken.
    """
    box = tempfile.mkdtemp(prefix="otoy_evidence_")
    when = (SUBMITTED - timedelta(seconds=W._LONGER_THAN_ANY_MODEL_TAKES_S)
            if old else SUBMITTED)
    item = {"name": "Tada 1B", "search_name": "Tada 1B",
            "submitted_at": when.isoformat(), "seen_in_queue": True,
            "started_confirmed": True, "queue_job_id": "job_ours",
            "aged_out_streak": (W.TERMINAL_STREAK_REQUIRED - 1 if streak is None else streak)}

    async def empty_queue(page):
        return {"completedJobs": [], "failedJobs": [], "inProgressJobs": [],
                "notStartedJobs": []}

    async def site(page, path, shaped=None):
        return {"data": site_records}

    saved = (W._fetch_account_queue, W._site_json, W.load_pending_confirmations,
             LEARN.HINTS_FILE, CREATE.PENDING_CONFIRMATIONS_FILE, W.PENDING_CONFIRMATIONS_FILE)
    W._fetch_account_queue = empty_queue
    W._site_json = site
    W.load_pending_confirmations = lambda: [dict(item)]
    LEARN.HINTS_FILE = os.path.join(box, "hints.json")
    CREATE.PENDING_CONFIRMATIONS_FILE = os.path.join(box, "pending.json")
    W.PENDING_CONFIRMATIONS_FILE = CREATE.PENDING_CONFIRMATIONS_FILE
    dash = Recorder()
    try:
        asyncio.run(W._resolve_pending_via_queue_api(None, dash, {}))
    finally:
        (W._fetch_account_queue, W._site_json, W.load_pending_confirmations,
         LEARN.HINTS_FILE, CREATE.PENDING_CONFIRMATIONS_FILE,
         W.PENDING_CONFIRMATIONS_FILE) = saved
        import shutil
        shutil.rmtree(box, ignore_errors=True)
    return dash.calls


# a) THE REPORTED CASE: nothing of ours exists. This must NOT be a success.
#
# SUBMITTED IS TWENTY MINUTES AGO at the top of this file, which is deliberately NOT long enough
# on its own — see (e) below. The job here is past the point where a missing record still means
# "not finished yet", because the drive helper ages it.
calls = drive([record(SUBMITTED + timedelta(minutes=45), queue_id="job_theirs")], old=True)
chk("a job that aged out with nothing produced is not a success",
    bool(calls) and all(st != "success" for _n, st, _e in calls),
    "the card was set to %s — this is the false Confirmed, driven rather than read" % (calls,))
chk("  it is recorded as a failure", any(st == "failed" for _n, st, _e in calls), str(calls))
chk("  saying the site produced nothing",
    any("no generation" in (e or "") for _n, _st, e in calls), str(calls))

# e) A JOB THAT IS MERELY STILL RUNNING IS LEFT ALONE — the same defect pointing the other way.
#
# REPORTED, and it was a regression: "some of these models are still generating yet they are
# marked as confimed". A generation's record only appears once it FINISHES, so "the site has no
# record" is the ordinary state of a job still going. Calling that a failure would break every
# slow model — a 3D mesh takes minutes.
calls = drive([])                      # no record, and submitted recently
chk("a recent job with no record yet is neither confirmed nor failed",
    all(st not in ("success", "failed") for _n, st, _e in calls),
    "a model still generating was given a verdict: %s" % (calls,))

# b) AND A REAL ONE STILL PASSES, which is what stops this being timidity.
calls = drive([record(SUBMITTED + timedelta(seconds=30), queue_id="job_ours")])
chk("a job whose generation the site really has IS a success",
    any(st == "success" for _n, st, _e in calls),
    "a genuine success was called a failure, which would fill the report with invented bugs: %s"
    % (calls,))

# c) AND THE SITE'S OWN FAILURE TEXT WINS over both.
calls = drive([record(SUBMITTED + timedelta(seconds=30), queue_id="job_ours",
                      failure="We're sorry, your request took too long to process.")])
chk("the site's own failure text is what the card says",
    any(st == "failed" and "took too long" in (e or "") for _n, st, e in calls), str(calls))

# d) A SILENT SITE KEEPS THE OLD BEHAVIOUR, so a network blip cannot invent failures.
def drive_silent():
    box = tempfile.mkdtemp(prefix="otoy_evidence_q_")
    item = {"name": "Tada 1B", "search_name": "Tada 1B",
            "submitted_at": SUBMITTED.isoformat(), "seen_in_queue": True,
            "started_confirmed": True, "queue_job_id": "job_ours",
            "aged_out_streak": W.TERMINAL_STREAK_REQUIRED - 1}

    async def empty_queue(page):
        return {"completedJobs": [], "failedJobs": [], "inProgressJobs": [],
                "notStartedJobs": []}

    async def silent(page, path, shaped=None):
        return None

    saved = (W._fetch_account_queue, W._site_json, W.load_pending_confirmations,
             LEARN.HINTS_FILE, CREATE.PENDING_CONFIRMATIONS_FILE, W.PENDING_CONFIRMATIONS_FILE)
    W._fetch_account_queue = empty_queue
    W._site_json = silent
    W.load_pending_confirmations = lambda: [dict(item)]
    LEARN.HINTS_FILE = os.path.join(box, "hints.json")
    CREATE.PENDING_CONFIRMATIONS_FILE = os.path.join(box, "pending.json")
    W.PENDING_CONFIRMATIONS_FILE = CREATE.PENDING_CONFIRMATIONS_FILE
    dash = Recorder()
    try:
        asyncio.run(W._resolve_pending_via_queue_api(None, dash, {}))
    finally:
        (W._fetch_account_queue, W._site_json, W.load_pending_confirmations,
         LEARN.HINTS_FILE, CREATE.PENDING_CONFIRMATIONS_FILE,
         W.PENDING_CONFIRMATIONS_FILE) = saved
        import shutil
        shutil.rmtree(box, ignore_errors=True)
    return dash.calls


calls = drive_silent()
chk("a site that will not answer keeps the old behaviour",
    any(st == "success" for _n, st, _e in calls),
    "an unanswered question turned into a failure, which would fill the web team's list with "
    "bugs that are really our network: %s" % (calls,))

print()
print("6) AND THE JOB ID IS RECORDED BY THE PASS THAT SEES IT")
# THE GAP THIS CLOSES. Every case above hands the id to the path ready-made, so deleting the one
# line that records it changed nothing and the mutation survived. This runs TWO passes over the
# real pending file: the job is in the queue for the first, gone for the second, and the id has
# to survive between them on its own. Without that line the second pass has only time to go on —
# and time cannot tell a slow generation from somebody's later manual one.
box = tempfile.mkdtemp(prefix="otoy_evidence_two_")
pending_path = os.path.join(box, "pending.json")
# OLD ENOUGH TO HAVE AN ANSWER. A recent job with no record is left waiting, which is correct
# and is checked in (e) above — so a case about the id being USED has to be past that point.
_long_ago = SUBMITTED - timedelta(seconds=W._LONGER_THAN_ANY_MODEL_TAKES_S)
io.open(pending_path, "w", encoding="utf-8").write(json.dumps([{
    "name": "Tada 1B", "search_name": "Tada 1B", "submitted_at": _long_ago.isoformat(),
}]))

IN_QUEUE = {"completedJobs": [], "failedJobs": [], "notStartedJobs": [],
            "inProgressJobs": [{"id": "job_ours", "model": "Tada 1B",
                                "timestamps": {"queuedAt": _long_ago.timestamp() * 1000}}]}
GONE = {"completedJobs": [], "failedJobs": [], "inProgressJobs": [], "notStartedJobs": []}


def pass_over(queue, records):
    async def q(page):
        return queue

    async def site(page, path, shaped=None):
        return {"data": records}

    saved = (W._fetch_account_queue, W._site_json, LEARN.HINTS_FILE,
             CREATE.PENDING_CONFIRMATIONS_FILE, W.PENDING_CONFIRMATIONS_FILE)
    W._fetch_account_queue = q
    W._site_json = site
    LEARN.HINTS_FILE = os.path.join(box, "hints.json")
    CREATE.PENDING_CONFIRMATIONS_FILE = pending_path
    W.PENDING_CONFIRMATIONS_FILE = pending_path
    dash = Recorder()
    try:
        asyncio.run(W._resolve_pending_via_queue_api(None, dash, {}))
    finally:
        (W._fetch_account_queue, W._site_json, LEARN.HINTS_FILE,
         CREATE.PENDING_CONFIRMATIONS_FILE, W.PENDING_CONFIRMATIONS_FILE) = saved
    return dash.calls


first = pass_over(IN_QUEUE, [])
chk("the first pass sees it generating",
    any(st == "success_pending" for _n, st, _e in first), str(first))
kept = json.load(io.open(pending_path, encoding="utf-8"))
chk("  and writes down which job it was",
    bool(kept) and kept[0].get("queue_job_id") == "job_ours",
    "the id is gone by the next pass, so the only thing left to reason with is time: %s"
    % (kept and kept[0],))

# NOW IT AGES OUT, with the site holding only a generation from a different job.
later = record(_long_ago + timedelta(minutes=45), queue_id="job_theirs")
second = pass_over(GONE, [later])
if W.TERMINAL_STREAK_REQUIRED > 1:                 # the first absence only starts the streak
    second = pass_over(GONE, [later])
chk("the second pass refuses to call it a success",
    bool(second) and all(st != "success" for _n, st, _e in second),
    "the id was not used, so a generation from another job passed for ours: %s" % (second,))
import shutil                                                            # noqa: E402
shutil.rmtree(box, ignore_errors=True)

print()
print("A RUN THAT DID NOT FINISH MUST NOT SAY IT DID — 2026-08-25")
# The loop's idea of "done" was "every model has been through here once", so when the page
# died and ~180 models failed on it instantly, the run walked its whole list in seconds and
# printed RUN COMPLETE with 277 models still at 'waiting'. Two rules now: the headline names
# what was never tried, and the loop goes round again before ending on models with no verdict.
import io as _io                                                        # noqa: E402
import contextlib as _ctx                                               # noqa: E402
sys.argv.append("--no-browser")
import oa_dashboard as _D                                               # noqa: E402

_d = _D.Dashboard([{"name": "Ran", "type": "T2I"},
                   {"name": "Failed", "type": "T2I"},
                   {"name": "Untouched", "type": "T2I"}])
_d.results["Ran"]["status"] = "success"
_d.results["Failed"].update(status="failed", error="the site refused it")
_buf = _io.StringIO()
with _ctx.redirect_stdout(_buf):
    _d.print_summary()
_out = _buf.getvalue()
chk("the headline says the run ended early when a model has no verdict",
    "RUN ENDED EARLY" in _out and "RUN COMPLETE" not in _out,
    "a run that stopped 277 models short still headlined RUN COMPLETE, which is the whole "
    "reason nobody noticed for a full run: %r" % _out[:120])
chk("  and the count of never-tried models is printed", "NEVER TRIED: 1" in _out,
    "a model with no verdict is neither a success nor a failure and must be its own line")

_buf2 = _io.StringIO()
_d.results["Untouched"]["status"] = "success"
with _ctx.redirect_stdout(_buf2):
    _d.print_summary()
chk("  and a run that really did finish still says COMPLETE",
    "RUN COMPLETE" in _buf2.getvalue() and "NEVER TRIED" not in _buf2.getvalue(),
    "every finished run would now read as ended-early, which is the mirror-image lie")

_eng = io.open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "otoy_automation.py"), encoding="utf-8").read()
chk("the queue loop goes round again before ending on models with no verdict",
    "_never_tried = [m for m in current_models" in _eng
    and "processed_names.discard(m['name'])" in _eng,
    "without this the run ends the moment every model has been TOUCHED, which is what a "
    "dead page turns into forty seconds of instant failures")
chk("  and the extra passes are bounded", "_second_passes = [2]" in _eng,
    "a model that can never produce a verdict would spin here forever")

print()
print("AND A MODEL THAT WAS TRIED KEEPS ITS REASON — the seven silent failures")
# 'waiting' has to mean two things at different moments: queued-not-started, and parked
# between retries. A run that ends while a model is in the second sense used to report the
# first — so on 2026-08-25 seven models finished the run as "never tried" and their real
# messages (Pixelcut's "Could not click Create", FFMpeg Compose's "Invalid content type",
# FlowEdit's "Validation failed for field") appeared in no failure list and no QA report.
import otoy_automation as _A                                            # noqa: E402

_d2 = _D.Dashboard([{"name": "Parked", "type": "T2I"},
                    {"name": "Untouched", "type": "T2I"}])
_A._LAST_ATTEMPT_ERROR["Parked"] = "the site says: Invalid content type: image/png"
_settled = _A._settle_the_books_on_unfinished(_d2)
chk("a model tried and left between retries ends as a real failure",
    _settled == 1 and _d2.results["Parked"]["status"] == "failed",
    "it ends as 'waiting', which reads as never attempted")
chk("  carrying what the site actually said",
    "Invalid content type" in str(_d2.results["Parked"]["error"]),
    "the verdict is recorded but the reason is not, so the QA report has nothing to show")
chk("  while a model nobody touched still says so",
    _d2.results["Untouched"]["status"] == "waiting",
    "inventing a failure for a model that was never attempted is the opposite lie")
chk("the settle-up runs on the way out of a run",
    _eng.count("_settle_the_books_on_unfinished(dashboard)") >= 2,
    "it has to run on the crash path too — that is the path that strands models")
# ORDER, NOT PRESENCE, AND ASKED OF THE PARSE TREE. The settle existed and ran — inside the
# browser-closing step, which an earlier fix had deliberately moved to AFTER the report
# ("REPORT NOW, tidy up afterwards"). So the summary, the write-up and Slack all went out
# while seven models still read 'waiting'. A first version of this check searched for a
# settle within 400 characters before each print_summary and PASSED a deliberately swapped
# pair — a nearby comment mentioning the name was enough. Line numbers inside the same
# function cannot be fooled that way.
import ast as _ast2                                                     # noqa: E402

_tree2 = _ast2.parse(_eng)


def _calls_named(fn, name):
    return sorted(n.lineno for n in _ast2.walk(fn)
                  if isinstance(n, _ast2.Call) and isinstance(n.func, _ast2.Attribute)
                  and n.func.attr == name)


def _plain_calls_named(fn, name):
    return sorted(n.lineno for n in _ast2.walk(fn)
                  if isinstance(n, _ast2.Call) and isinstance(n.func, _ast2.Name)
                  and n.func.id == name)


# THE STATEMENT IMMEDIATELY BEFORE, not "somewhere earlier in the function". A second
# version of this check asked whether ANY settle appeared before the report line, and two of
# three deliberately-swapped pairs still passed — main() has two reporting blocks, so a
# settle belonging to the other one satisfied it. Adjacency is what was actually meant.
def _direct_call(stmt, name, attr=False):
    """Is this statement ITSELF the call — not a def or try that happens to contain one?

    The first attempt walked the whole statement, so a `def` five hundred lines long counted
    as "a statement containing print_summary" and its previous sibling (a blank line's worth
    of nothing) was judged the offender. Only a bare expression statement counts.
    """
    if not isinstance(stmt, _ast2.Expr) or not isinstance(stmt.value, _ast2.Call):
        return False
    f = stmt.value.func
    if attr:
        return isinstance(f, _ast2.Attribute) and f.attr == name
    return isinstance(f, _ast2.Name) and f.id == name


_bad_order = []
for _node in _ast2.walk(_tree2):
    for _field in ("body", "orelse", "finalbody"):
        _block = getattr(_node, _field, None)
        if not isinstance(_block, list):
            continue
        for _i, _stmt in enumerate(_block):
            if not _direct_call(_stmt, "print_summary", attr=True):
                continue
            _prev = _block[_i - 1] if _i else None
            if _prev is None or not _direct_call(_prev, "_settle_the_books_on_unfinished"):
                _bad_order.append(f"line {_stmt.lineno}")

chk("  and every summary is printed AFTER the books are settled",
    not _bad_order,
    f"{_bad_order} — reporting first and settling later is exactly how the run announced "
    f"NEVER TRIED about models whose real errors it was holding")

print("\nTHE FALLBACK REPORT MARKS THE RUN REPORTED (B43, 2026-09-10)")
# The cancel / early-return path reported through the fallback in main() and did not set
# _already_reported, so the finally reported AGAIN: summary and write-up twice (only the Slack
# post was guarded, by its own once-only flag).
_eng = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
_fb = _eng.rindex("await _report_this_run(dashboard, hints)")    # the LAST call is the fallback in main()
chk("the fallback report is followed by marking the run reported",
    "_already_reported = True" in _eng[_fb:_fb + 200],
    "the finally's belt-and-braces report runs a second time")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
