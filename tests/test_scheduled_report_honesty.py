"""Three ways a SCHEDULED run reported dishonestly, or not at all.

Scheduled runs are the ones nobody watches, so a wrong or missing report there is the most
expensive kind. All three were confirmed by reading the code, not guessed.

1. THE FALSE GREEN, still live on the scheduled path after the manual path was fixed.
   run_scheduled.py called build_run_report with edit_results and edit_credits but never
   edit_total, so a scheduled edit round that died after 2 of 9 reported "1 failed · 1 succeeded
   (2 total)" — silent about the seven that never ran. Fixed at the class level: read_run_summary
   now RETURNS edit_total, so a caller cannot omit it without the unpack failing loudly, and the
   hand-rolled re-read in the other caller is gone.

2. A CRASHED SCHEDULED RUN VANISHED. The module-level `except BaseException` handler called
   log(...) — a local of main() — so it raised NameError, which its own `except Exception: pass`
   swallowed. The handler whose comment says "so this is never a silent disappearance again"
   wrote nothing and posted nothing; only a stderr print survived, and a scheduled task has no
   console. Now a module-level _LOG, plus a red Slack post.

3. A RUN WITH NOTHING TO DO POSTED YESTERDAY'S RESULTS. main() returns at "No active models to
   run" BEFORE constructing a Dashboard, so no log is written — and nothing clears the previous
   one. The scheduler read the old log and posted it with today's label, today's duration and a
   green tick. Now the log's own start_time is checked against this run's launch.
"""
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
os.chdir(BASE)
os.environ["OTOY_NO_SLACK"] = "1"

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return open(os.path.join(BASE, p), encoding="utf-8").read()


import slack_notify as sn

print("1) BEHAVIOUR — the reader returns the planned round size on every path")
tmp = tempfile.mkdtemp(prefix="otoy_sched_")
try:
    good = os.path.join(tmp, "run_log.json")
    json.dump({"results": {"A": {"status": "success"}}, "edit_results": {},
               "edit_total": 9, "start_time": "2026-08-05T12:00:00"},
              open(good, "w", encoding="utf-8"))
    for label, path in (("a good log", good), ("a missing log", os.path.join(tmp, "nope.json"))):
        got = sn.read_run_summary(path)
        chk(f"{label} returns five values", len(got) == 5, f"got {len(got)}")
    open(os.path.join(tmp, "bad.json"), "w").write("{ not json")
    chk("a corrupt log returns five values",
        len(sn.read_run_summary(os.path.join(tmp, "bad.json"))) == 5)
    chk("and the planned size comes through", sn.read_run_summary(good)[4] == 9,
        f"got {sn.read_run_summary(good)[4]}")

    print("\n2) BEHAVIOUR — a round that died after 2 of 9 says so")
    results = {"A": {"status": "success"}}
    partial = {"A": {"status": "success"}, "B": {"status": "failed", "error": "boom"}}
    text, status = sn.build_run_report(results, edit_results=partial, edit_total=9)
    chk("the message names the real fraction", "stopped after 2 of 9" in text,
        f"{[l for l in text.splitlines() if 'Edit' in l]}")
    chk("and counts what never ran", "7 didn't finish" in text)
    chk("the heading is not 'Complete'", "Stopped Early" in text.splitlines()[0],
        f"{text.splitlines()[0]}")
    # And the old shape, to prove the assertion above is sensitive.
    old_text, _ = sn.build_run_report(results, edit_results=partial)
    chk("without the planned size it hid the seven", "didn't finish" not in old_text,
        "if this fails the fix is not what makes the difference")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n3) the scheduler passes it, and does not re-read it by hand")
rs = read("run_scheduled.py")
chk("the scheduler passes the planned size", "edit_total=edit_total," in rs)
chk("it unpacks five values", "edit_total) = slack_notify.read_run_summary(RUN_LOG)" in rs)
oa = read("otoy_automation.py")
chk("the other caller unpacks five too",
    "_edit_total) = slack_notify.read_run_summary(DASHBOARD_LOG_FILE)" in oa)
chk("and its hand-rolled re-read is gone",
    'int(json.load(_f).get("edit_total") or 0)' not in oa,
    "two ways to obtain the same number is how one of them came to be forgotten")

print("\n4) the crash handler can actually speak")
chk("there is a module-level log handle", "\n_LOG = None" in rs)
chk("main() assigns it", "global _LOG" in rs and "_LOG = log" in rs)
chk("the handler uses that, not a function-local",
    '_LOG("RUNNER DIED' in rs and 'log("RUNNER DIED' not in rs,
    "calling the local raised NameError, which its own except swallowed")
chk("and it tells Slack, not just a log file nobody is reading",
    "Scheduled run CRASHED" in rs,
    "a scheduled run that dies has nobody watching the log")
# The handler must not depend on anything that may not exist yet.
_h = rs[rs.index("except BaseException:"):]
chk("the handler guards the handle being unset", "if _LOG is not None:" in _h,
    "a crash before main() got that far must not raise inside the handler")

print("\n5) a stale run log is never posted as this run's results")
chk("the log's own start time is checked", "_stale_reason" in rs)
chk("against this run's launch", "started - 60" in rs,
    "`started` is recorded at the top of the run, so this costs nothing")
chk("the results are dropped rather than reported",
    "results, edit_results, edit_total = {}, {}, 0" in rs)
chk("the message says why", "No results were reported for this run" in rs)
chk("and such a report is never green",
    'if _stale_reason and status == "success":' in rs,
    "the 'No models were run' branch would otherwise still return success")

print("\n6) BEHAVIOUR — the staleness arithmetic")
# THE COMMENT HERE USED TO READ "Exactly the comparison the scheduler makes, so a change to
# either side shows up here" — above a re-implementation of that comparison. Nothing linked the
# two. Flipping the real operator, or changing the 60-second grace, left every case below green:
# the only arithmetic under test was the arithmetic in this file.
#
# `_run_log_is_stale` reads one file and returns a reason or None, so it can be driven directly
# — write a run log saying what we want it to say, and ask it.
import run_scheduled  # noqa: E402


def is_stale(log_started_iso, run_started_epoch):
    """Run the REAL check against a run log with a given start time."""
    tmp = tempfile.mkdtemp(prefix="otoy_stale_")
    path = os.path.join(tmp, "run_log.json")
    payload = {"results": {}}
    if log_started_iso:
        payload["start_time"] = log_started_iso
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    real = run_scheduled.RUN_LOG
    run_scheduled.RUN_LOG = path
    try:
        return run_scheduled._run_log_is_stale(run_started_epoch) is not None
    finally:
        run_scheduled.RUN_LOG = real
        shutil.rmtree(tmp, ignore_errors=True)


now = dt.datetime(2026, 8, 5, 3, 0, 0)
launch = now.timestamp()
chk("yesterday's log is stale",
    is_stale((now - dt.timedelta(days=1)).isoformat(), launch))
chk("a log written 10 minutes before the launch is stale",
    is_stale((now - dt.timedelta(minutes=10)).isoformat(), launch))
chk("a log stamped a few seconds AFTER the launch is fine",
    not is_stale((now + dt.timedelta(seconds=5)).isoformat(), launch),
    "the child stamps its own start a moment after we launch it")
chk("a log stamped 30s before the launch is still fine (grace)",
    not is_stale((now - dt.timedelta(seconds=30)).isoformat(), launch))
chk("a log with no start time is stale", is_stale(None, launch))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
