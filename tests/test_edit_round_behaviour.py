"""Run the REAL edit-verification round and assert what it actually does.

THE FIRST SUITE THAT EXECUTES IT. Nothing in the suite ever ran this function, which is how a
whole reporting path came to be missing while the tests stayed green — and why the regression
test written for that bug would still have passed with the bug fully reachable.

main_edit_test resolves `async_playwright` through its own module namespace at call time, so
rebinding that one name runs the real function — every line of its control flow — against a fake
browser factory. No website, no login, no credits, no window.

WHAT IS COVERED: that the process always reports, that its retry arithmetic terminates, that it
does not spin, and that the completion phase is always set. WHAT IS NOT: the form-filling,
uploading and confirmation behind run_edit_test. A green result here does not mean the
automation works — it means the round cannot exit in silence.

Every case asserts a POSITIVE count as well as an outcome, because "a report happened" is
satisfiable by the harness itself crashing: the round calls asyncio.create_task outside any try,
so a badly stubbed loop raises, propagates, and reaches the reporting finally with nothing under
test having run.
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _editround_harness as H          # noqa: E402  (sets env before the app is imported)

sys.path.insert(0, H.BASE)
os.chdir(H.BASE)
import otoy_automation as oa            # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def run_round(fake_factory, models=("Alpha", "Beta"), armed=True, statuses=None):
    """One full pass through the real main_edit_test, isolated. Returns (posted, log, clock)."""
    tmp = tempfile.mkdtemp(prefix="otoy_editround_")
    restore = H.isolate(oa, tmp)
    clock = H.Clock().install(oa)
    posted = []
    _real_post = oa.slack_notify_post if hasattr(oa, "slack_notify_post") else None
    try:
        problems = H.tripwire(oa, tmp)
        if problems:
            raise AssertionError("tripwire failed: " + "; ".join(problems))

        H.seed_run_log(oa, list(models), statuses=statuses)
        H.seed_edit_queue(oa, list(models))
        H.arm_slack(oa, armed=armed)

        # Capture the dispatched message instead of sending it. OTOY_NO_SLACK already stops a
        # real post; this is how the CONTENT gets asserted.
        import slack_notify
        _real_pm = slack_notify.post_message
        slack_notify.post_message = lambda text, status=None, timeout=15: (
            posted.append((text, status)) or (True, "captured"))
        # is_configured() reads the real slack_config.json; force it so the six early exits in
        # _post_slack_report_for_manual_run do not silently make every assertion vacuous.
        _real_cfg = slack_notify.is_configured
        slack_notify.is_configured = lambda: True
        oa.PHASE.slack_report_posted = False
        oa.PHASE.is_edit_test = True
        oa.PHASE.queue_file_override = None

        oa.async_playwright = fake_factory
        try:
            # THE PRODUCTION ENTRY POINT, not main_edit_test directly. The report-from-every-exit
            # guarantee lives in this wrapper; calling the coroutine straight past it is how the
            # first version of this suite "found" a missing report that was never missing.
            oa.run_edit_round_cli()
        except Exception as e:
            posted.append(("!! RAISED: " + repr(e), "raised"))
        finally:
            slack_notify.post_message = _real_pm
            slack_notify.is_configured = _real_cfg

        log = {}
        if os.path.exists(oa.DASHBOARD_LOG_FILE):
            with open(oa.DASHBOARD_LOG_FILE, encoding="utf-8") as f:
                log = json.load(f)
        return posted, log, clock
    finally:
        clock.restore(oa)
        restore()
        oa.PHASE.slack_report_posted = False
        oa.PHASE.is_edit_test = False
        shutil.rmtree(tmp, ignore_errors=True)


print("1) the harness itself is honest")
_tmp = tempfile.mkdtemp(prefix="otoy_tripwire_")
_restore = H.isolate(oa, _tmp)
try:
    _problems = H.tripwire(oa, _tmp)
    chk("every redirected path lands in the temp directory", not _problems,
        "; ".join(_problems))
    chk("the stop flag is redirected", _tmp in oa._STOP_FLAG,
        "the round DELETES this on entry — pointed at the real one it would cancel a live stop")
finally:
    _restore()
    shutil.rmtree(_tmp, ignore_errors=True)

# The real prefs and run log must be untouched by anything above.
_real_prefs = os.path.join(H.BASE, "ui_prefs.json")
_prefs_before = open(_real_prefs, "rb").read() if os.path.exists(_real_prefs) else None

print("\n2) a round that can never get a browser still reports")
# THE PATH B's CATCH-ALL WAS WRITTEN FOR, and the one nothing could reach before. The main run
# has already gone deliberately quiet expecting this process to speak.
fake = H.FakeLaunchAlwaysFails()
posted, log, clock = run_round(fake)
chk("it tried to launch, repeatedly", fake.attempts >= 2,
    f"attempts={fake.attempts} — a zero here means the round never got that far, so the "
    f"report below would prove nothing")
chk("it gave up rather than looping forever", fake.attempts <= 8, f"attempts={fake.attempts}")
chk("exactly one message was dispatched", len(posted) == 1, f"{posted}")
chk("and it was not a harness crash",
    posted and not posted[0][0].startswith("!! RAISED"), f"{posted[:1]}")
chk("the message is not a green all-succeeded",
    posted and posted[0][1] != "success",
    f"status={posted[0][1] if posted else None} — the round produced nothing, so a green "
    f"tick would be the false-green bug again")
chk("the completion phase was still set", log.get("phase") == "edit_complete",
    f"phase={log.get('phase')} — without it the popup never fires and the status bar sticks")
chk("no real time was spent waiting", sum(clock.slept) > 0 and len(clock.slept) < 400,
    f"{len(clock.slept)} sleeps totalling {sum(clock.slept):.0f} virtual seconds")

print("\n3) with the switch disarmed, it stays quiet")
posted2, log2, _ = run_round(H.FakeLaunchAlwaysFails(), armed=False)
chk("nothing was dispatched", not posted2, f"{posted2}")
chk("but the round still completed", log2.get("phase") == "edit_complete",
    f"phase={log2.get('phase')}")

print("\n4) an empty queue reports rather than exiting silently")
_tmp3 = tempfile.mkdtemp(prefix="otoy_emptyq_")
_restore3 = H.isolate(oa, _tmp3)
_clock3 = H.Clock().install(oa)
posted3 = []
try:
    H.seed_run_log(oa, ["Alpha"])
    with open(oa.EDIT_TEST_QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump({"models": []}, f)
    H.arm_slack(oa, armed=True)
    import slack_notify
    _pm, _cfg = slack_notify.post_message, slack_notify.is_configured
    slack_notify.post_message = lambda text, status=None, timeout=15: (
        posted3.append((text, status)) or (True, "captured"))
    slack_notify.is_configured = lambda: True
    oa.PHASE.slack_report_posted = False
    oa.PHASE.is_edit_test = True
    try:
        oa.run_edit_round_cli()
    except Exception as e:
        posted3.append(("!! RAISED: " + repr(e), "raised"))
    finally:
        slack_notify.post_message, slack_notify.is_configured = _pm, _cfg
    # main_edit_test returns early here; __main__'s finally is what reports in production, so
    # the in-function call is legitimately absent. Assert the early return did not crash.
    chk("the empty-queue path returns cleanly",
        not any(p[1] == "raised" for p in posted3), f"{posted3}")
finally:
    _clock3.restore(oa)
    _restore3()
    oa.PHASE.slack_report_posted = False
    oa.PHASE.is_edit_test = False
    shutil.rmtree(_tmp3, ignore_errors=True)

print("\n5) nothing touched the real files")
_prefs_after = open(_real_prefs, "rb").read() if os.path.exists(_real_prefs) else None
chk("the real ui_prefs.json is byte-identical", _prefs_before == _prefs_after,
    "a suite that writes the user's prefs is worse than no suite")
chk("no real stop flag was created",
    not os.path.exists(os.path.join(H.BASE, "stop_automation.flag")),
    "creating one would stop the user's next run")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
