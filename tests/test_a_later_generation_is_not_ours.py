"""A generation made after ours is never mistaken for ours.

THE FALSE SUCCESS THIS PINS, and it is the worst output this app can produce, because a
"Confirmed" is the one thing the web team trusts:

    Tada 1B was reported as Confirmed on a run where, in the owner's words, "from everything i
    can see it never even ran". The generation the app had latched onto was one THEY had made BY
    HAND, nineteen minutes later, to check whether the model worked at all.

HOW. A waiting model is matched to a queue job by name, by category, and then by whichever job is
CLOSEST IN TIME to our submission. There was a floor on that — a job queued more than a minute
BEFORE we pressed Create is an older job, not ours — and no ceiling at all. Closest-in-time with
no ceiling eventually matches anything: press Create, get nothing, and the next same-named job to
appear on that account is adopted however long afterwards it shows up.

A NEW RULE, NOT A NEW GUESS. Our own job reaches the queue in the same breath as the press — the
press IS the queueing — so a ceiling here is slack for a slow site rather than a real window. Past
it, the app already has an honest answer it knows how to give and gave to other models in the same
run: "no matching job ever appeared in the account queue — the job likely never actually started."
Which is what happened.

WHAT THIS SUITE MUST NOT DO is pass by making the matcher timid. A run submits hundreds of jobs
and every one of them has to be matched, so the first section is the ordinary case working — and
it is deliberately first, because a ceiling set too tight would break every confirmation in the
app while making the interesting case below go green.
"""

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


import oa_watcher as W                                                    # noqa: E402

NOW = datetime.now()


def job(seconds_after, jid="j", status_name="Tada 1B"):
    """A queue job for this model, queued this many seconds after we pressed Create."""
    return {"id": jid, "model": status_name,
            "timestamps": {"queuedAt": (NOW + timedelta(seconds=seconds_after)).timestamp()
                           * 1000}}


def match(seconds_after, **kw):
    idx = W._index_queue_jobs({"completed": [job(seconds_after, **kw)]})
    return W._match_queue_job(
        {"name": "Tada 1B", "search_name": "Tada 1B", "submitted_at": NOW.isoformat()},
        idx, set())


print("1) THE ORDINARY CASE STILL WORKS, which is most of what the app does")
for secs, why in ((0, "queued by the press itself"), (2, "two seconds later"),
                  (30, "half a minute later"), (-5, "five seconds before, clock skew"),
                  (-45, "45 seconds before, worse skew")):
    st, _j = match(secs)
    chk("  %-34s -> matched" % why, st == "completed",
        "a real submission went unconfirmed, which is a stalled run for every model")

print()
print("2) BUT A JOB THAT TURNS UP MUCH LATER IS SOMEBODY ELSE'S")
for secs, why in ((19 * 60, "the manual one, 19 minutes later"),
                  (5 * 60, "five minutes later"),
                  (10 * 60, "ten minutes later")):
    st, _j = match(secs)
    chk("  %-34s -> not ours" % why, st is None,
        "adopted as this submission's success — the exact false Confirmed that was reported")

print()
print("3) AND AN OLDER JOB IS STILL REFUSED, which was already true and must stay true")
st, _j = match(-10 * 60)
chk("  a same-named job from ten minutes earlier", st is None,
    "this account accumulates same-named jobs all day; adopting an old completed one is a "
    "false success from the other direction")

print()
print("4) THE CEILING IS A REAL NUMBER, NAMED WHERE IT IS USED")
ceiling = W._A_JOB_THIS_LATE_IS_NOT_OURS_MS / 1000.0
chk("it is stated once, in seconds anybody can read (%gs)" % ceiling,
    isinstance(W._A_JOB_THIS_LATE_IS_NOT_OURS_MS, (int, float)) and ceiling > 0)
chk("  comfortably longer than the site has ever needed", ceiling >= 60,
    "%gs is tight enough that a slow site would lose real confirmations" % ceiling)
chk("  and far shorter than the gap that caused this", ceiling < 19 * 60,
    "%gs would still adopt a generation made nineteen minutes later" % ceiling)
# AND LONGER THAN THE POINT AT WHICH WE ALREADY GIVE UP ON A JOB. If the ceiling were the
# tighter of the two, there would be a window where a job is refused as too late while the app
# still believes it might yet appear — waiting for something it has already decided to ignore.
chk("  and longer than the grace period for a job that never appeared",
    ceiling > W.QUEUE_API_MISS_GRACE_S,
    "a job can be refused as too late while the app is still waiting for it (%gs vs %gs)"
    % (ceiling, W.QUEUE_API_MISS_GRACE_S))

print()
print("5) A JOB WITH NO TIME ON IT IS STILL MATCHED, because the alternative is worse")
# The site has always sent these; a job with no queuedAt scores 0 and wins on name alone. Left
# exactly as it was: refusing them would strand real submissions, and this suite exists to say
# that is a deliberate choice rather than an oversight.
idx = W._index_queue_jobs({"completed": [{"id": "no-time", "model": "Tada 1B"}]})
st, _j = W._match_queue_job(
    {"name": "Tada 1B", "search_name": "Tada 1B", "submitted_at": NOW.isoformat()}, idx, set())
chk("a job the site gave no queue time for is still matched", st == "completed",
    "the ceiling was applied to jobs it cannot be computed for, which strands real work")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
