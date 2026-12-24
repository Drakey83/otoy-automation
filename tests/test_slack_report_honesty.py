"""A Slack report must never claim a run succeeded when it did not.

The reported failure, verbatim from the channel:

    Automation Run Complete
    Environment: dev - "Untitled run"
    All 67 models succeeded - 1m - 0 credits

Not one of those 67 models had run. The environment was down, the run was stopped a
minute in, and run_log.json held one model 'running' and sixty-six 'waiting' - zero
successes and zero failures. The report counted every recorded model into its total and
then took "nothing is marked failed" as "everything passed", so the team was told
everything was fine at the exact moment it was not.

Nothing here posts to Slack; it builds the message text and reads it.
"""
import os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import slack_notify  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def results(**counts):
    """{status: how many} -> a run_log-shaped results dict."""
    out, i = {}, 0
    for status, n in counts.items():
        for _ in range(n):
            i += 1
            out[f"Model {i}"] = {"status": status,
                                 "error": "boom" if status == "failed" else "",
                                 "duration": 1.0}
    return out


print("1) the exact reported case — stopped before anything ran")
text, status = slack_notify.build_run_report(
    results(running=1, waiting=66), env_label="dev", duration="1m", credits_spent=0)
print("     " + text.replace("\n", "\n     "))
chk("it does NOT say everything succeeded", "All 67 models succeeded" not in text, text)
chk("it does not claim to be complete", "Run Complete" not in text, text)
chk("it says the run stopped early", "Stopped" in text, text)
# 67, not 66: the model that was mid-flight produced no result either, so it is
# just as unfinished as the ones that never started.
chk("it says how many didn't finish", "67 didn't finish" in text, text)
# Grey, not red: nothing about the models failed, and dressing a dev outage in the
# same red as a real failure teaches the channel to distrust red.
chk("flagged 'stopped', not success and not failure", status == "stopped", status)

print("\n2) a genuinely clean run still reads as a clean run")
text, status = slack_notify.build_run_report(results(success=9), env_label="dev")
chk("all-success still says so", "All 9 models succeeded" in text, text)
chk("and is flagged a success", status == "success", status)
chk("and is still called complete", "Run Complete" in text, text)

print("\n3) real failures are unchanged")
text, status = slack_notify.build_run_report(results(success=7, failed=2), env_label="dev")
chk("failures are counted", "2 failed" in text, text)
chk("successes alongside them", "7 succeeded" in text, text)
chk("flagged a failure", status == "failure", status)

print("\n4) stopped PART way — reports what happened and what didn't")
text, status = slack_notify.build_run_report(
    results(success=4, failed=1, waiting=10), env_label="dev")
print("     " + text.replace("\n", "\n     "))
chk("the work that did happen is reported", "4 succeeded" in text, text)
chk("the failure is reported", "1 failed" in text, text)
chk("and so is the work that never happened", "10 didn't finish" in text, text)
chk("headline is that it stopped, not that it finished",
    "Stopped after 5 of 15" in text, text)
chk("flagged 'failure' — real failures outrank stopping", status == "failure", status)

print("\n5) an empty run is still not a success story")
text, status = slack_notify.build_run_report({}, env_label="dev")
chk("says no models were run", "No models were run" in text, text)


print("\n6) the three verdicts each pick their own icon")
import slack_notify as sn
chk("success has its own icon", sn.ICON_SUCCESS.endswith("success_512.png"), sn.ICON_SUCCESS)
chk("failure has its own icon", sn.ICON_FAILURE.endswith("failure_512.png"), sn.ICON_FAILURE)
chk("stopped has its own icon", sn.ICON_STOPPED.endswith("stopped_512.png"), sn.ICON_STOPPED)
chk("all three are different images",
    len({sn.ICON_SUCCESS, sn.ICON_FAILURE, sn.ICON_STOPPED}) == 3)
# The neutral icon is brand RED, which is why "stopped" could not just reuse it.
chk("stopped is not the neutral icon", sn.ICON_STOPPED != sn.ICON_NEUTRAL)


# ---------------------------------------------------------------------------
# When Edit Verification is on, the report must cover BOTH rounds.
#
# Reported as "the slack message got sent after the first 5 were complete and didn't
# mention the edit verification run". The report was innocent — the edit round was
# crashing before it produced anything, so there were no edit results to report — but
# nothing here covered the edit section, so a report that silently dropped it would
# have passed this suite. Now it can't.
# ---------------------------------------------------------------------------
print("\nedit verification is reported alongside the main run")
_main = {"A": {"status": "success", "duration": 1.0},
         "B": {"status": "success", "duration": 1.0},
         "C": {"status": "failed", "error": "site 500", "duration": 1.0}}
_edit = {"A": {"status": "success", "duration": 1.0},
         "B": {"status": "failed", "error": "edit form empty", "duration": 1.0}}

_text, _status = sn.build_run_report(_main, env_label="betaprod", duration="3m",
                                     credits_spent=59, edit_results=_edit)
print("     " + _text.replace("\n", "\n     "))
chk("the edit round is named", "Edit verification" in _text, _text)
chk("its own counts are given, separate from the main run",
    "1 failed" in _text.split("Edit verification")[1]
    and "1 succeeded" in _text.split("Edit verification")[1], _text)
chk("the failing edit model is named with its error",
    "B" in _text and "edit form empty" in _text, _text)
chk("the main run's own failure is still reported", "site 500" in _text, _text)

# An all-good pair must still mention the second round, or "5 models succeeded"
# reads as though only five generations happened when ten did.
_all_ok = {"A": {"status": "success", "duration": 1.0},
           "B": {"status": "success", "duration": 1.0}}
_t2, _s2 = sn.build_run_report(_all_ok, env_label="betaprod", duration="2m",
                               credits_spent=20, edit_results=dict(_all_ok))
chk("a clean run still reports the edit round", "Edit verification" in _t2, _t2)
chk("and is flagged success", _s2 == "success", _s2)

# AND THE EDIT ROUND HONOURS THE SAME THREE COUNTS AS THE MAIN RUN.
#
# The main-run half of this file has refused to count success_pending as a success three times
# over (see the twenty-line comment in slack_notify). The edit-round section had its own copy of
# the counting rule and got it wrong: an edit round whose one model was never confirmed finished
# printed "All 2 re-ran cleanly". The same fixture on the main-run side prints "1 unconfirmed".
# One predicate pair decides now (oa_verdicts), and this is the assertion that was missing.
_unc = {"A": {"status": "success", "duration": 1.0},
        "B": {"status": "success_pending", "duration": 1.0}}
_t3, _s3 = sn.build_run_report(dict(_unc), env_label="dev", duration="2m",
                               credits_spent=20, edit_results=dict(_unc))
_edit_part = _t3.split("Edit verification")[1] if "Edit verification" in _t3 else ""
chk("an unconfirmed edit model is NOT reported as 're-ran cleanly'",
    "re-ran cleanly" not in _edit_part, _edit_part)
chk("  and is named as unconfirmed in the edit section", "1 unconfirmed" in _edit_part, _edit_part)
chk("  while the confirmed one still counts", "1 succeeded" in _edit_part, _edit_part)
chk("  and it is not folded into 'didn't finish' either — that would flip the heading",
    "didn't finish" not in _edit_part and "Stopped Early" not in _t3, _t3)

# NO COUNTER MAY SPELL THE RULE OUT AGAIN. Every place a verdict is counted asks the shared
# predicate; a literal comparison against the status string is how the edit round drifted.
import ast as _ast, io as _io, os as _os                                # noqa: E401,E402
# BY SYNTAX TREE, NOT BY LINE. The first version looked for `sum(` on the same line as the
# status literal — and the edit round's counter puts `sum(` on one line and the literal on the
# next, so putting the defect back there left this check GREEN. Found by mutation. A COUNT is
# the shape that drifted: the literal inside a sum(...), or as the test of an `if` whose body
# does `+= 1`. A membership test that decides whether a model may get a THUMBNAIL is deliberately
# inclusive (an unconfirmed model may well have produced one) and is not a verdict; it has
# neither shape.
#
# AND THE SHAPE IS "GROUPED WITH success", not "mentioned in a count". Two honest counts name the
# literal inside a sum: slack_notify's site-error grouping counts failed OR unconfirmed as
# "still failing" (unconfirmed is not called a success there), and the dashboard's thumbnail
# backfill counts success OR unconfirmed as "has a result worth a picture". Neither is a verdict.
# The false green is exactly one thing: 'success_pending' sitting beside 'success' in the same
# tuple inside a count — so that is what is refused, and the dashboard (whose only verdict
# counter now uses the predicates) is out of the scan.
_spellers = []
for _f in ("slack_notify.py", "oa_edit_round.py", "run_scheduled.py"):
    _tree = _ast.parse(_io.open(_os.path.join(BASE, _f), encoding="utf-8").read())
    _parent = {}
    for _n in _ast.walk(_tree):
        for _c in _ast.iter_child_nodes(_n):
            _parent[_c] = _n
    for _n in _ast.walk(_tree):
        if not (isinstance(_n, _ast.Constant) and _n.value == "success_pending"):
            continue
        _grp = _parent.get(_n)
        if not (isinstance(_grp, (_ast.Tuple, _ast.List, _ast.Set))
                and any(isinstance(e, _ast.Constant) and e.value == "success" for e in _grp.elts)):
            continue
        _up, _hops = _parent.get(_n), 0
        while _up is not None and _hops < 8:
            if isinstance(_up, _ast.Call) and getattr(_up.func, "id", "") == "sum":
                _spellers.append(f"{_f}:{_n.lineno} (inside sum)")
                break
            if isinstance(_up, _ast.If) and any(isinstance(b, _ast.AugAssign) for b in _up.body):
                _spellers.append(f"{_f}:{_n.lineno} (if … += )")
                break
            _up, _hops = _parent.get(_up), _hops + 1
chk(f"no verdict counter spells success_pending out again ({len(_spellers)})", not _spellers,
    "; ".join(_spellers) + " — use oa_verdicts.is_a_confirmed_success / is_unconfirmed")

# Both halves must be presented as equals. The edit round used to get one bare line next
# to a main run with a duration and a credit count, and the main run's own figures had no
# title at all — so it read as one summary plus a footnote, not two halves of one job.
print("\nboth halves are titled and carry their own figures")
_m = {f"M{i}": {"status": "success", "duration": 70.0, "error": ""} for i in range(5)}
_e = {f"M{i}": {"status": "success", "duration": 45.0, "error": ""} for i in range(5)}
_t5, _ = sn.build_run_report(_m, env_label="dev", duration="6m", credits_spent=241,
                             edit_results=_e)
chk("the main run is titled when there is an edit round", "*Main run*" in _t5, _t5)
chk("the edit round is titled", "*Edit verification*" in _t5, _t5)
_edit_line = [l for l in _t5.splitlines() if "Edit verification" in l][0]
chk("the edit round states its own elapsed time", "3m" in _edit_line, _edit_line)
chk("the edit round states its own counts", "All 5" in _edit_line, _edit_line)
# Credits are only claimed when recorded — a guessed spend figure is worse than none.
chk("no credit figure is invented for the edit round",
    "credits" not in _edit_line, _edit_line)
# The edit round's spend is MEASURED from the account balance as it began, not summed
# from per-model fields — those carry no credit figure, which is why the section showed a
# duration and no cost at all.
_t6, _ = sn.build_run_report(_m, env_label="dev", duration="6m", credits_spent=241,
                             edit_results=_e, edit_credits=1290)
_edit_paid = [l for l in _t6.splitlines() if "Edit verification" in l][0]
chk("but it IS stated when the run measured it", "1,290 credits" in _edit_paid, _edit_paid)

# Without an edit round there is nothing to distinguish, so no title is added.
_t7, _ = sn.build_run_report(_m, env_label="dev", duration="6m", credits_spent=241)
chk("a run with no edit round keeps its untitled summary",
    "*Main run*" not in _t7, _t7)

# No edit round → no phantom section.
_t3, _ = sn.build_run_report(_all_ok, env_label="betaprod", duration="2m",
                             credits_spent=20)
chk("edit verification off = no edit section at all", "Edit verification" not in _t3, _t3)
_t4, _ = sn.build_run_report(_all_ok, env_label="betaprod", duration="2m",
                             credits_spent=20, edit_results={})
chk("an empty edit round adds no section either", "Edit verification" not in _t4, _t4)

print("\n7) A JOB NOBODY COULD CONFIRM IS NOT A SUCCESS")
# THE STATUS THIS SUITE NEVER NAMED. `success_pending` means the site confirmed the job STARTED
# generating and never confirmed it finished; the watcher re-checks for a full hour and then
# gives up, leaving the status exactly as it is. So a `success_pending` reaching a report means
# "we asked for sixty minutes and got no answer".
#
# It was counted as succeeded. The comment defending that said only "a rare 60-min give-up
# straggler" would land there — which is true, and is exactly the case worth being honest about,
# because rare is when a false green tick does its damage: the channel is told a model works on
# the one occasion nobody could establish that it does.
#
# This suite's own docstring is "A Slack report must never claim a run succeeded when it did
# not", and `success_pending` appeared in zero of its assertions — in zero assertions anywhere
# in the 107 suites. The one status capable of making the report dishonest was the one nothing
# looked at.
text, status = slack_notify.build_run_report(
    results(success=8, success_pending=1), env_label="dev", duration="4m")
print("     " + text.replace("\n", "\n     "))
chk("a clean sweep is not claimed while one job is unresolved",
    "All 9 models succeeded" not in text, text)
chk("  the unresolved one is named as unconfirmed", "1 unconfirmed" in text, text)
chk("  and the eight that really did finish are still credited",
    "8 succeeded" in text, text)

# NOT A FAILURE EITHER, and not "didn't finish". Folding it into `unfinished` would title a run
# that reached the end of its queue "Stopped Early" — a different lie, in the other direction.
chk("  it is not counted as a failure", "failed" not in text.lower(), text)
chk("  and the run is not described as stopping early", "Stopped Early" not in text, text)

# THE NEGATIVE CONTROL. Without one, every assertion above would also pass on a report that
# simply never mentions numbers.
text_clean, status_clean = slack_notify.build_run_report(results(success=9), env_label="dev")
chk("  a run with no stragglers still reads as a clean sweep",
    "All 9 models succeeded" in text_clean and status_clean == "success", text_clean)

# AND IT MUST NOT SILENTLY VANISH. A model in the queue is in exactly one of four states; if
# `success_pending` were dropped rather than counted, the totals would stop adding up and the
# report would under-state the run without saying so.
text_mixed, _ = slack_notify.build_run_report(
    results(success=5, success_pending=2, failed=1), env_label="dev")
print("     " + text_mixed.replace("\n", "\n     "))
chk("  every model is accounted for when the outcomes are mixed",
    "5 succeeded" in text_mixed and "2 unconfirmed" in text_mixed
    and "1 failed" in text_mixed, text_mixed)


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
