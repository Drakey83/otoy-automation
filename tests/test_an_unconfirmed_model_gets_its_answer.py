"""A model the watcher gave up on still gets the site's answer, if the site gave one.

QWEN IMAGE v3 finished a run as "unconfirmed — started, but the site never confirmed it
finished". The site had confirmed it. Read back off the API afterwards, every attempt looked the
same: queued and started at the same second, FINISHED SIXTEEN MINUTES LATER, and failed with

    We're having trouble processing your request.

The watcher was right to give up — it cannot hold a run open for a quarter of an hour per model.
What was wrong is what happened next: the end-of-run pass fetched that very record to get a
thumbnail off it, and read everything on it EXCEPT the field that said it had failed. So the card
ended the run carrying a picture from a failed generation while calling itself unconfirmed, and
the one model nobody could verify was the one model reported as unverifiable rather than as
broken.

The verdict is now taken from the record already in hand, so it costs no extra request.

ONE DIRECTION ONLY, which is the part worth guarding. This can turn UNCONFIRMED into FAILED and
nothing else. A confirmed success is never revisited — that verdict came from the watcher
watching it happen — and no site record can promote a failure into a success.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_dashboard as od                                                # noqa: E402

print("1. THE VERDICT IS READ OFF THE RECORD AND KEPT")
# Driven, not read: the map and its accessor are what the backfill consults, and a lookup that
# silently returns nothing would leave every unconfirmed model exactly as it was.
od._SITE_VERDICT.clear()
od._SITE_VERDICT["Qwen Image v3"] = "We're having trouble processing your request."
od._SITE_VERDICT["job_123"] = "a different failure entirely"

chk("a verdict is found by the model's site name",
    od.site_verdict_for("Qwen Image v3", queue_id=None)
    == "We're having trouble processing your request.")
chk("  and the queue job wins when there is one",
    od.site_verdict_for("Qwen Image v3", queue_id="job_123") == "a different failure entirely",
    "two variants can share one site name, so the job id has to win or a card inherits its "
    "neighbour's verdict")
chk("  and a model the site never failed has none",
    od.site_verdict_for("Something Else") is None,
    "every model would be marked failed")

print("2. IT IS CAPTURED WHERE THE RECORD IS ALREADY BEING READ")
src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
fetch = src[src.index("async def _fetch_generation_result_url"):]
fetch = fetch[:fetch.index("\nasync def ", 10)] if "\nasync def " in fetch[10:] else fetch
chk("the fetcher stores the failure message", "_SITE_VERDICT[str(search_name)]" in fetch,
    "the verdict is fetched separately, which doubles the requests this pass makes — or not at "
    "all, which is the original bug")
chk("  keyed by the queue job as well", "_SITE_VERDICT[str(queue_id)]" in fetch,
    "same reason as the id beside it: variants share a site name")

print("3. AND IT ONLY EVER TURNS UNCONFIRMED INTO FAILED")
back = src[src.index("async def _backfill_all_result_urls"):]
chk("the backfill consults the verdict", "site_verdict_for(" in back,
    "nothing acts on it, so the model is still reported as unconfirmed")
chk("  and acts only on a pending model",
    "== 'success_pending'" in back,
    "a confirmed success can be overwritten by a stale record — the watcher SAW that one "
    "finish, and this pass matches by name when there is no queue id")
chk("  and only ever marks it failed",
    re.search(r"nm, 'failed', error=_verdict", back) is not None,
    "it writes some other status; the only thing a failureMessage can tell us is that the "
    "generation failed")

# AND THE MODEL'S OWN DURATION IS KEPT. Rewriting it would report the sixteen minutes the site
# spent as time this app spent, and every timing average would drift.
chk("  and keeps the duration already recorded",
    "duration=(_st.get(nm) or {}).get('duration')" in back,
    "the card's timing is replaced or blanked, which is a second wrong number to explain")

print("\nAND THE REPORT WAITS FOR IT, RATHER THAN REPORTING A NUMBER THAT GOES STALE")
# Bytedance - Lynx went to Slack as "1 unconfirmed". Eleven minutes later the app asked the
# site directly, got the answer — it had failed, "your request took too long to process" — and
# recorded it correctly. The app was right; the only thing anybody reads was wrong, because the
# report is sent the instant the queue empties.
#
# The owner chose to WAIT rather than send a follow-up, knowing the report is then as late as
# the slowest straggler. That is the trade; the ceiling is what stops it becoming "never".
import asyncio as _aio                                                   # noqa: E402
import io as _io_s                                                       # noqa: E402
import os as _os_s                                                       # noqa: E402
import time as _time_s                                                   # noqa: E402
import sys as _sys_s                                                     # noqa: E402

_sys_s.argv.append("--no-browser")
import otoy_automation as _A                                             # noqa: E402
# _unsettled_names and the wait itself live in oa_watcher — confirming a generation is
# that module's job, and they sit directly above confirm_without_a_browser, which they
# call. The engine imports the wait and awaits it; it does not own it.
import oa_watcher as _W                                                  # noqa: E402


class _Board:
    def __init__(self, results):
        self.results, self.edit_results = results, {}


chk("a card with no verdict is spotted, in either state",
    sorted(_W._unsettled_names(_Board({"a": {"status": "success"},
                                       "b": {"status": "success_pending"},
                                       "c": {"status": "running"}}))) == ["b", "c"])
chk("  and a fully-decided board has none",
    _W._unsettled_names(_Board({"a": {"status": "success"},
                                "b": {"status": "failed"}})) == [])

# A CLEAN BOARD MUST COST NOTHING. Every ordinary run ends with every card decided, and making
# those runs pay even one poll would be a tax on the common case to fix the rare one.
_t0 = _time_s.time()
_aio.run(_W._settle_the_stragglers(_Board({"a": {"status": "success"}}), {}))
chk("a run with nothing outstanding reports immediately (%.2fs)" % (_time_s.time() - _t0),
    _time_s.time() - _t0 < 1.0)

_main = _io_s.open(_os_s.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
_watch = _io_s.open(_os_s.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
chk("both report paths wait first",
    _main.count("await _report_this_run(dashboard, hints)") == 2,
    "the fallback path is the one a cancelled or crashed run takes")
# INSIDE THE REPORT, not beside it. Two call sites each doing "wait, then report" is two places
# to get the order right and one to forget — and a third way of ending a run would start from
# neither. The wait is the report's own first act.
chk("  and the wait is the report's first act, so no exit can skip it",
    _main.index("await _settle_the_stragglers(dashboard, hints or {})")
    < _main.index("_settle_the_books_on_unfinished(dashboard)\n    dashboard.print_summary()"),
    "waiting after the report is not waiting")
chk("  bounded, so one wedged model cannot hold a finished run open",
    "_STRAGGLER_CEILING_S" in _watch and "15 * 60" in _watch)
chk("  and Stop still gets out of it",
    "if _stop_requested():" in _watch[_watch.index("async def _settle_the_stragglers"):
                                      _watch.index("def _unsettled_names")],
    "making someone who pressed Stop wait out a poll is what Stop is not")
chk("  and giving up says so rather than quietly reporting the stale number",
    "so the report says unconfirmed and means it" in _watch)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
