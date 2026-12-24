"""A submission is never confirmed by a job from an earlier run.

WHY THIS EXISTS. `_match_queue_job` finds which job in the account queue belongs to a pending
submission, matched on name, category, and the queue time closest to when we submitted. The time
is the only thing separating our job from an older same-named one — and during testing this
account accumulates many same-named jobs, most of them already finished.

The reference time came from `datetime.fromisoformat(item["submitted_at"])` inside a bare
`except: submitted_ms = None`. With None:

    if submitted_ms is not None and q is not None:   <- skipped entirely
        ...
        if delta < -60000: continue                  <- the age rejection, NOT APPLIED
        score = abs(delta)
    else:
        score = 0                                    <- every candidate ties

and `if best is None or score < best[0]` then keeps the FIRST one, because nothing can beat a tie.
So a completed job from an earlier run was matched and recorded as this submission's success.

That is the worst output this app can produce. Its entire job is telling the web team which models
are broken; a false success is the one failure that cannot be noticed downstream.

THE SAME FIELD WAS PARSED IN FOUR PLACES, WITH THREE ANSWERS. The confirmation pass fell back to
`datetime.now()`, so an item looked brand new forever and the never-appeared path could not fire.
Two more sites had no guard at all and simply raised. One helper answers it now.

WHAT THIS SUITE DRIVES. The real `_match_queue_job` against real queue payloads. Not a copy — the
function is imported and called, and every case here fails if the fix is removed.
"""
import io
import os
import re
import sys
from datetime import datetime, timedelta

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


import oa_watcher as W                                                   # noqa: E402

NOW = datetime.now()


def job(jid, name, queued_at, category="text-to-image"):
    return {"id": jid, "name": name, "category": category,
            "timestamps": {"queuedAt": int(queued_at.timestamp() * 1000)}}


def index(*pairs):
    """(status, job) pairs in the shape _index_queue_jobs produces."""
    out = {}
    for status, j in pairs:
        out.setdefault(j["name"].strip().lower(), []).append((status, j))
    return out


def pending(submitted_at, name="Some Model", category="text-to-image"):
    return {"name": name, "category": category, "submitted_at": submitted_at,
            "phase": "main"}


print("1) THE ORDINARY CASE STILL WORKS")
ours = job("ours", "Some Model", NOW - timedelta(seconds=4))
status, matched = W._match_queue_job(
    pending((NOW - timedelta(seconds=6)).isoformat()), index(("running", ours)), set())
chk("our own job, queued seconds after we submitted, is matched",
    matched is not None and matched["id"] == "ours", str(matched))
chk("  and its status comes back", status == "running", str(status))


print("\n2) AN OLDER SAME-NAMED JOB IS REFUSED — the reported failure")
stale = job("stale", "Some Model", NOW - timedelta(hours=1))
status, matched = W._match_queue_job(
    pending((NOW - timedelta(seconds=5)).isoformat()), index(("completed", stale)), set())
chk("a completed job from an hour ago is not claimed", matched is None,
    f"claimed {matched} — that is a previous run's result recorded as this submission's success")

# And with both present, ours wins rather than merely "one of them".
status, matched = W._match_queue_job(
    pending((NOW - timedelta(seconds=5)).isoformat()),
    index(("completed", stale), ("running", ours)), set())
chk("with a stale job AND ours in the queue, ours is chosen",
    matched is not None and matched["id"] == "ours", str(matched))

# Order must not decide it. The old code kept the FIRST candidate on a tie, so a stale job listed
# first won purely by position.
status, matched = W._match_queue_job(
    pending((NOW - timedelta(seconds=5)).isoformat()),
    index(("running", ours), ("completed", stale)), set())
chk("  and the answer does not depend on which is listed first",
    matched is not None and matched["id"] == "ours", str(matched))

# TWO CANDIDATES THAT BOTH PASS THE AGE FILTER — the case that actually tests "closest".
# Mutation testing caught this gap: replacing `score < best[0]` with plain first-wins passed
# everything above, because the age filter already rejects a stale job before it can be chosen.
# The tie-break only does work when two jobs were BOTH queued after we submitted, which happens
# whenever a model is queued twice in quick succession.
mine = job("mine", "Some Model", NOW - timedelta(seconds=3))
someone_elses = job("later", "Some Model", NOW + timedelta(seconds=40))
sub = pending((NOW - timedelta(seconds=5)).isoformat())
for order, label in ((index(("running", someone_elses), ("running", mine)), "later listed first"),
                     (index(("running", mine), ("running", someone_elses)), "mine listed first")):
    _s, m = W._match_queue_job(sub, order, set())
    chk(f"  of two jobs both queued after we submitted, the CLOSEST wins ({label})",
        m is not None and m["id"] == "mine",
        f"chose {m and m['id']} — picking by position instead of by time attributes one "
        f"submission's result to another")


print("\n3) AN UNREADABLE submitted_at CANNOT CONFIRM ANYTHING OLD")
# This is the exact input that produced the defect. It must not resolve to a stale job.
for bad in (None, "", "not-a-date", "2026-13-45T99:99:99", 12345):
    item = pending(bad)
    status, matched = W._match_queue_job(item, index(("completed", stale)), set())
    chk(f"  submitted_at={bad!r} does not claim the stale job", matched is None,
        f"claimed {matched}")

# It also must not crash, and it must leave a usable record behind for the age checks that follow.
item = pending("not-a-date")
W._match_queue_job(item, index(("completed", stale)), set())
try:
    datetime.fromisoformat(item["submitted_at"])
    repaired = True
except Exception:
    repaired = False
chk("the unreadable record is repaired in place, so it parses afterwards", repaired,
    f"{item.get('submitted_at')!r} — an item whose age cannot be measured strands at 'running' "
    f"forever, because the never-appeared path needs an age to fire")


print("\n4) ONE HELPER, NOT FOUR ANSWERS")
src = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
raw = re.findall(r'fromisoformat\(\s*item\[\s*["\']submitted_at["\']\s*\]', src)
chk(f"nothing parses submitted_at directly any more ({len(raw)} raw parses)", not raw,
    "four sites parsed it and gave three different answers to bad input — two of them raised")
chk("the shared helper exists", "def submitted_time(item):" in src)
users = len(re.findall(r"submitted_time\(item\)", src))
chk(f"and every caller uses it ({users})", users >= 4, str(users))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
