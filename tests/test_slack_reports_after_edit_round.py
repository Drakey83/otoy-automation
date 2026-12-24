"""A hand-started run with Edit Verification ON must reach Slack.

THE FAILURE, reported live: "Scheduled Slack summaries are being sent out, but I just did a
non-scheduled run with Send to Slack turned on and it didn't send out the results... manual
run with no edit verification just got sent to Slack no problem."

CAUSE: _post_slack_report_for_manual_run deliberately HOLDS the report when an edit round is
coming, so the channel gets one message covering both halves instead of a premature "all
succeeded" at half time. It leaves the switch armed and relies on the edit process to post
when it finishes. But the CALL only ever existed in main() — main_edit_test() never had one.
So the main run went quiet on purpose and the edit round had no way to speak.

Why it hid: manual + Edit Verification OFF reports from main(), and scheduled runs report from
run_scheduled.py. Manual + Edit Verification ON was the one combination nothing covered.

The double-post hazard this creates, and its guard: a scheduled run's edit child is launched
with only --edit-test, so the --queue-file guard that keeps main() quiet does not apply to it.
Now that the edit child reports, an armed switch left over from a hand-started run would have
made a scheduled run post twice. run_scheduled.py marks both children with OTOY_SCHEDULED_RUN.
"""
import os, re, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return open(os.path.join(BASE, p), encoding="utf-8").read()


# THE ENGINE IS TWO FILES. The edit-verification round moved into oa_edit_round.py on 13
# August; the behaviour checked below spans both, so both are read. A check that reads
# only the file the code used to be in reports a clean pass about nothing.
# THE ENGINE IS TWO FILES. The edit-verification round moved into oa_edit_round.py on 13
# August; the behaviour checked below spans both, so both are read. A check that reads
# only the file the code used to be in reports a clean pass about nothing.
src = (read("otoy_automation.py") + read("oa_edit_round.py")).replace("_oa.", "")
lines = src.split("\n")
defs = [(i + 1, l) for i, l in enumerate(lines) if re.match(r"(async )?def \w+\(", l)]


def enclosing(lineno):
    """Name of the top-level function a line sits in."""
    prior = [d for d in defs if d[0] < lineno]
    return re.search(r"def (\w+)", prior[-1][1]).group(1) if prior else "?"


print("1) BOTH run entry points report")
# Matched by call, not by exact "()" — the main run passes its Dashboard in so the hold
# decision can be made from live results rather than re-read from disk.
calls = [i for i, l in enumerate(lines, 1)
         if re.search(r"_post_slack_report_for_manual_run\(", l) and not l.strip().startswith("def ")]
owners = {enclosing(i) for i in calls}


def phase_covers(entry, owners_):
    """Does this run PHASE report — itself, or through a helper it calls?

    Asked of the phase rather than of one function, because the structural pass split both
    entry points into named steps: the edit round's report now happens inside
    _finish_the_edit_round, which main_edit_test calls. The guarantee is unchanged — a phase
    that runs must post its own report, or the main run ends up holding one for a round that
    never posts — but "which function holds the call" is not the guarantee, and asserting it
    made this file fail for a move that changed no behaviour at all.
    """
    if entry in owners_:
        return True
    body = src[src.index(f"async def {entry}("):]
    stops = [e for e in (body.find("\nasync def ", 10), body.find("\ndef ", 10)) if e != -1]
    body = body[:min(stops)] if stops else body
    return any(f"{o}(" in body for o in owners_ if o not in ("main", "main_edit_test"))


chk("main() reports", phase_covers("main", owners))
chk("the edit round reports", phase_covers("main_edit_test", owners),
    "this is the bug: the main run holds the report for an edit round that never posts")
# The wrapper now lives in run_edit_round_cli() rather than inside __main__ — extracted so a
# test can actually CALL it, which is what tests/test_edit_round_behaviour.py now does. The
# guarantee is the same; it is simply reachable.
# ANCHORED TO THE NEXT DEFINITION, NOT TO THE FILE'S ENDING. This sliced up to `if __name__`,
# which worked only while this function happened to be the last one in the engine. It moved
# into oa_edit_round.py on 13 August, that file has no command-line block, and the slice
# raised. The same lesson is recorded in test_edit_drain_cannot_spin's body_of helper: an
# anchor that depends on a function's POSITION breaks the first time anything moves.
_cli = src[src.index("def run_edit_round_cli("):]
_ends = [i for i in (_cli.find(chr(10) + "async def ", 10),
                     _cli.find(chr(10) + "def ", 10),
                     _cli.find(chr(10) + "if __name__")) if i != -1]
_cli = _cli[:min(_ends)] if _ends else _cli
chk("the edit process reports even if the round never reaches its end",
    "finally:" in _cli and "_post_slack_report_for_manual_run()" in _cli,
    "an empty queue, no browser, a stop or a crash all exit early — and the main run has "
    "already gone quiet expecting this process to speak")
chk("and __main__ goes through that function",
    "run_edit_round_cli(_args.slow_mo)" in src,
    "if __main__ stopped calling it, the tested guarantee would not be the shipped one")

print("\n2) the hold is what makes the second call load-bearing")
fn = src[src.index("def _post_slack_report_for_manual_run"):]
fn = fn[:fn.index("\nasync def ")]
chk("the main run holds when an edit round is coming",
    'if not PHASE.is_edit_test and _get_ui_pref("editVerificationEnabled"' in fn)
chk("and leaves the switch armed by returning before the clear",
    fn.index("editVerificationEnabled") < fn.index('_clear_ui_pref("slackReportManualRun")'),
    "clearing before the hold would disarm the edit round's report")

print("\n2b) it holds only when a round will ACTUALLY run")
# THE SECOND HALF OF THE SAME BUG. Holding on the setting alone meant a run where nothing
# was confirmed went quiet for a round that never started: nothing posted, and the armed
# switch survived to be spent by an unrelated later run.
chk("the hold asks whether a round is coming, not whether the setting is on",
    "_edit_round_is_coming(" in fn,
    "the setting being on does not mean a round will run")
chk("the test matches the dashboard's own, which is what launches the round",
    "'status') == \"success\"" in src or '"status") == "success"' in src,
    "App.tsx filters status === 'success'; anything looser goes silent, anything "
    "stricter reports at half time")
# Sliced to the END OF THE FUNCTION, not to a line that happens to follow it. The old
# boundary was the module-level `_SLACK_REPORT_POSTED = False` two functions down — so when
# that moved onto PHASE, .index() raised ValueError and this suite CRASHED instead of printing
# a clean FAIL, which reads as a broken environment rather than a broken assertion.
_ecr = src.index("def _edit_round_is_coming")
_end = src.find("\ndef ", _ecr + 10)
chk("an unreadable log resolves towards reporting, not silence",
    "return False" in src[_ecr:_end if _end != -1 else len(src)])
chk("and it says so in the log when it reports instead of holding",
    "instead of going silent" in fn)

print("\n2c) exactly one message per run")
# The flag's HOME moved to oa_phase.py — it is a field on an object now, not a module global
# in the engine, precisely because the two flags beside it were assigned under
# `if __name__ == "__main__"` and read False forever in any importing process. Assert it where
# it actually lives, and that it starts False.
_phase_src = open(os.path.join(BASE, "oa_phase.py"), encoding="utf-8").read()
chk("a posted flag exists, and starts unset",
    "self.slack_report_posted = False" in _phase_src)
chk("it short-circuits a second call", "if PHASE.slack_report_posted:" in fn)
# WHICHEVER WAY THE MESSAGE LEAVES. This named post_message specifically, and the report goes
# out through send_report_with_files now — the same post with the run's two files attached under
# it — so the check read as the flag never being set at all. The property has not changed: the
# flag goes up before anything is dispatched, whatever the dispatch is called.
_dispatch = min((fn.index(_c) for _c in ("slack_notify.send_report_with_files(",
                                         "slack_notify.post_message(") if _c in fn),
                default=-1)
chk("the report is dispatched somewhere in here", _dispatch >= 0,
    "nothing in this function sends anything, so the ordering below is meaningless")
chk("and is set BEFORE the message is dispatched",
    0 <= fn.index("PHASE.slack_report_posted = True") < _dispatch,
    "setting it afterwards means a crash mid-post lets the catch-all send a duplicate")

print("\n2d) it never invents a clean run")
chk("an unreadable run log posts nothing at all",
    "if not results and not edit_results:" in fn,
    "read_run_summary degrades to empty, and a report built from empty claims a clean sweep")
chk("the edit half's credits are passed", "edit_credits=edit_credits," in fn)
chk("the planned round size is passed", "edit_total=_edit_total," in fn)
chk("and the nothing-to-verify case is explained in the message", "note=(" in fn)

print("\n2e) the report itself stays honest about a round that died early")
sn = read("slack_notify.py")
chk("build_run_report accepts the planned size", "edit_total=None" in sn)
chk("the edit section appears even with no results yet", "if _has_edit:" in sn,
    "keying off edit_results alone hid a round that crashed before its first model")
chk("the total is the larger of planned and recorded",
    "max(len(edit_results), _planned_edit)" in sn,
    "otherwise a round that died after 2 of 9 reports 'all 2 re-ran cleanly'")
chk("a caller-supplied note is rendered", "if note:" in sn)

print("\n3) a scheduled run still reports exactly once")
chk("--queue-file children stay quiet", "if PHASE.queue_file_override:" in fn)
chk("so does a child marked as scheduled",
    '_os.environ.get("OTOY_SCHEDULED_RUN") == "1"' in fn,
    "the scheduled EDIT child carries no --queue-file, so it needs its own marker")
rs = read("run_scheduled.py")
chk("the runner sets that marker", 'env["OTOY_SCHEDULED_RUN"] = "1"' in rs)
# It must be set before EITHER child is launched.
chk("set before the main child launches",
    rs.index('env["OTOY_SCHEDULED_RUN"]') < rs.index("proc = subprocess.Popen(cmd"))
chk("set before the edit child launches",
    rs.index('env["OTOY_SCHEDULED_RUN"]') < rs.index("_eproc = subprocess.Popen(_ecmd"))
# THE SAME RENAME, in the other caller. What matters is that the scheduled runner sends the
# report ITSELF rather than leaving it to a child — not which of the two send functions it uses.
chk("the runner still reports for both halves itself",
    any(c in rs for c in ("slack_notify.send_report_with_files(text, status",
                          "slack_notify.post_message(text, status=status)")),
    "the scheduled path stopped reporting, so a scheduled run's two halves go unannounced")

print("\n4) the edit round reports AFTER its results are final")
tail = src[src.index("EDIT VERIFICATION COMPLETE"):]
chk("report follows the completed-log line",
    tail.index("Full log saved to") < tail.index("_post_slack_report_for_manual_run()"),
    "reporting before the log is written would summarise a stale file")

print("\n5) the armed switch corrects itself in the UI")
hook = read("frontend/src/hooks/useSlackManualReport.ts")
# ASKED AS A BEHAVIOUR, NOT AS AN IMPLEMENTATION. This used to require the literal text
# `window.setInterval(reload`, so it failed the moment the hook moved to the shared
# skip-while-hidden helper — which was an improvement, not a regression. A check that names one
# mechanism forbids every better one; what matters is that the hook re-asks on a repeat while
# armed, and stops when it is not.
chk("it re-checks while armed", "reload, 3000)" in hook,
    "a single running->idle edge is easy to miss; the switch then lies about being armed")
chk("and only while armed", "if (!enabled) return" in hook,
    "polling when off would fight the user's own click")
chk("the repeat is cleaned up",
    "return visibleInterval(" in hook or "clearInterval" in hook,
    "visibleInterval returns its own stop; returning it from the effect IS the cleanup")

print("\n6) BEHAVIOUR — the decisions and the message, actually executed")
# Not source-text assertions: these run the real functions. The bug this file exists for
# shipped with a green suite precisely because nothing here ever ran anything.
sys.argv.append("--no-browser")
import slack_notify as sn_mod
import otoy_automation as oa

class _FakeDash:
    def __init__(self, statuses):
        self.results = {f"m{i}": {"status": s} for i, s in enumerate(statuses)}

chk("a run with a confirmed success says a round IS coming",
    oa._edit_round_is_coming(_FakeDash(["success", "failed"])) is True)
chk("a run where everything failed says NO round is coming",
    oa._edit_round_is_coming(_FakeDash(["failed", "failed"])) is False,
    "this is the silent-run bug: holding here means nobody ever reports")
chk("a still-pending success does not count",
    oa._edit_round_is_coming(_FakeDash(["success_pending"])) is False,
    "the dashboard only re-runs 'success', so holding for one would wait forever")
chk("no results at all says no round is coming",
    oa._edit_round_is_coming(_FakeDash([])) is False)

_clean = {"a": {"status": "success"}, "b": {"status": "success"}}

# A round that never produced anything must still be visible in the message.
_txt, _st = sn_mod.build_run_report(_clean, edit_results={}, edit_total=9)
chk("a round that died before its first model is still reported",
    "stopped after 0 of 9" in _txt,
    f"message was: {_txt!r}")
chk("and such a report is not green", _st != "success", f"status was {_st}")
chk("the heading says stopped, not complete",
    "Stopped Early" in _txt.split("\n")[0],
    f"heading was: {_txt.split(chr(10))[0]!r} — the heading is the first thing anyone reads")

# A round that got partway.
_partial = {"a": {"status": "success"}, "b": {"status": "failed", "error": "boom"}}
_txt2, _st2 = sn_mod.build_run_report(_clean, edit_results=_partial, edit_total=9)
chk("a round that died partway reports the real fraction",
    "stopped after 2 of 9" in _txt2, f"message was: {_txt2!r}")

# The nothing-to-verify explanation.
_txt3, _ = sn_mod.build_run_report(
    _clean, note="Edit Verification was on, but no model was confirmed successful.")
chk("the nothing-to-verify note reaches the message",
    "no model was confirmed successful" in _txt3, f"message was: {_txt3!r}")

# And a plain run with no edit round must be untouched by all of this.
_txt4, _st4 = sn_mod.build_run_report(_clean)
chk("a plain run still reads as before", "All 2 models succeeded" in _txt4 and _st4 == "success",
    f"message was: {_txt4!r}")
chk("with no edit section and no main-run title",
    "Edit verification" not in _txt4 and "Main run" not in _txt4,
    f"message was: {_txt4!r}")

# The once-only guarantee, exercised rather than read.
oa.PHASE.slack_report_posted = True
_calls = []
oa._get_ui_pref = lambda *a, **k: _calls.append(a) or True   # would arm it if reached
oa._post_slack_report_for_manual_run()
chk("a second call after a dispatched report does nothing",
    not _calls, "the catch-all would have sent a duplicate")
oa.PHASE.slack_report_posted = False

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
