"""A retry never presses Create for a model the site has already queued.

THIS ONE COST REAL MONEY, and it was reported by the owner watching it happen:

    16:53:25  ✗ Kling Video o3 [4k] Reference · 44.7s · Unsupported file type.
                Supported formats: JPG, JPEG, PNG…
    16:53:25  ✗ Attempt 2 failed — one more to come
    16:53:27     the site starts a generation anyway
    16:56:13     the retry starts a SECOND one

The site rejected the form on screen AND queued the job regardless. The run had an error in
hand, so it called the attempt failed and pressed Create again. Two generations, two charges,
for one requested run.

WHY NOTHING CAUGHT IT. Three guards exist and none of them covers this:

  * The pre-Create guard asks whether the site submitted BEFORE we pressed anything. This
    submission happened because we pressed.
  * The submit-TIMEOUT path does ask "did it really submit?" — against our own pending
    confirmations. This is the error path, which never asked, and our own bookkeeping could not
    have answered anyway: the premise of being here is that we believe nothing was submitted, so
    nothing was ever recorded.
  * The double-submit detector looks for two jobs within FORTY SECONDS of one submission, tuned
    for a genuine double-press 1.6s apart. These were two minutes forty-six apart — an attempt
    and its retry — and it would never have flagged them. (It was also only running on the
    presses where one particular confirmation signal won a race; that is fixed separately, and
    it would still not have caught this.)

So the question is asked of the SITE, which is the only thing that knows, and it is asked before
the retry rather than after the charge.
"""
import asyncio
import io
import os
import sys
import time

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


import otoy_automation as oa                                             # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

SITE_NAME = "Kling Video o3 [4k] Reference"
STARTED = time.time()


def queue_with(jobs):
    """Stand in for the account queue endpoint."""
    async def _fetch(_page):
        return {"inProgressJobs": jobs, "notStartedJobs": [],
                "completedJobs": [], "failedJobs": []}
    return _fetch


def job(model, queued_at, jid="job_probe"):
    return {"id": jid, "model": model, "timestamps": {"queuedAt": queued_at * 1000}}


real_fetch = oa._fetch_account_queue
RUN.begin_model(name="Kling Video o3 [4k] Reference [I2V]", platform_name=SITE_NAME,
                model_type="I2V", text_fields=[], help_tooltips=[], started_at=STARTED)

print("1) THE JOB THE SITE ALREADY HAS IS FOUND")
try:
    oa._fetch_account_queue = queue_with([job(SITE_NAME, STARTED + 2, "job_theirs")])
    found = asyncio.run(oa._site_already_generating(None, STARTED))
    chk("a job queued after this model started is ours", found == "job_theirs", str(found))

    oa._fetch_account_queue = queue_with([])
    chk("an empty queue finds nothing", asyncio.run(oa._site_already_generating(None, STARTED))
        is None)

    # A job from BEFORE this model began belongs to an earlier run, or to an earlier model of
    # the same site name. Counting it would suppress a legitimate first press forever.
    oa._fetch_account_queue = queue_with([job(SITE_NAME, STARTED - 600, "job_yesterday")])
    chk("a job from before this model began is not ours",
        asyncio.run(oa._site_already_generating(None, STARTED)) is None,
        "counting an older job would block this model from ever being submitted")

    # THE NAME TRAP THIS PROJECT KEEPS PAYING FOR: the catalog name carries a "[I2V]" suffix the
    # website never shows. Matching on it finds nothing and reports a confident "no job" for
    # every model that has one — a guard that reads as working and does nothing.
    oa._fetch_account_queue = queue_with([job(SITE_NAME, STARTED + 2, "job_site_named")])
    chk("matched on the SITE's name, not the catalog's",
        asyncio.run(oa._site_already_generating(None, STARTED)) == "job_site_named",
        "the queue reports the site's name; comparing our suffixed one matches nothing")

    oa._fetch_account_queue = queue_with([job("Some Other Model", STARTED + 2)])
    chk("another model's job is not ours",
        asyncio.run(oa._site_already_generating(None, STARTED)) is None)

    print("\n2) AND AN UNREADABLE QUEUE DOES NOT BLOCK THE RUN")
    # This guard PREVENTS a press. One that fires whenever the network hiccups would cost more
    # than the thing it is preventing, so silence has to mean "go ahead".
    async def _broken(_page):
        raise RuntimeError("queue endpoint down")
    oa._fetch_account_queue = _broken
    raised = False
    try:
        got = asyncio.run(oa._site_already_generating(None, STARTED))
    except Exception:
        raised = True
        got = "raised"
    chk("a failing queue read does not raise into the submit path", not raised, str(got))

    async def _empty(_page):
        return None
    oa._fetch_account_queue = _empty
    chk("  and answers 'no job' so the attempt proceeds",
        asyncio.run(oa._site_already_generating(None, STARTED)) is None)

    print("\n3) THE RETRY PATH ACTUALLY ASKS")
    src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
    # DRIVEN, not read: the decision is its own function now, so the test can ask it directly
    # instead of pattern-matching the retry loop. It came out of that loop partly for this and
    # partly because adding it there pushed the function past the 200-line ratchet.
    oa._fetch_account_queue = queue_with([job(SITE_NAME, STARTED + 2, "job_theirs")])
    chk("with a job already on the site, the retry is suppressed",
        asyncio.run(oa._retry_would_pay_twice(None, "n", STARTED, 1, 3, "Unsupported file type"))
        is True,
        "this is the press that charged twice")

    oa._fetch_account_queue = queue_with([])
    chk("  with no such job, the retry goes ahead",
        asyncio.run(oa._retry_would_pay_twice(None, "n", STARTED, 1, 3, "boom")) is False,
        "suppressing a real retry would lose the model entirely")

    oa._fetch_account_queue = queue_with([job(SITE_NAME, STARTED + 2, "job_theirs")])
    chk("  and it is not asked on the final attempt",
        asyncio.run(oa._retry_would_pay_twice(None, "n", STARTED, 3, 3, "boom")) is False,
        "there is no retry left to suppress, and it costs a queue read per model")

    async def _boom(_page):
        raise RuntimeError("queue down")
    oa._fetch_account_queue = _boom
    chk("  and an unreadable queue lets the attempt proceed",
        asyncio.run(oa._retry_would_pay_twice(None, "n", STARTED, 1, 3, "boom")) is False,
        "a guard that blocks work on a network hiccup costs more than what it prevents")

    code = "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith("#"))
    chk("the retry loop actually consults it",
        "_retry_would_pay_twice(" in code,
        "the function existing and never being called is the same as not having it")
    chk("  and records that it suppressed a press",
        "RETRY_SUPPRESSED_JOB_ALREADY_EXISTS" in code,
        "a press that does NOT happen leaves no other trace")
finally:
    oa._fetch_account_queue = real_fetch

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
