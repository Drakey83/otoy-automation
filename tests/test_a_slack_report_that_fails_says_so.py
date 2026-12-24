"""A Slack report that does not go out leaves a switch, a reason, and a record.

"Slack didn't work again" has been reported three times and could not be answered once, because
the whole reporting path speaks only to stdout and nothing captures stdout. The switch that arms
a manual report is consumed BEFORE the post — deliberately, so a crash mid-post cannot let the
next run report itself — so a failed post left no switch, no message and no reason. From the
outside that is identical to never having armed the switch at all, and I read the absence that
way and told the owner the switch had not been armed. It had.

Two things are held here:

  * a FAILED post re-arms the switch. The disarm-first rule exists so a run that HAS reported
    cannot report twice; a run that reported nothing has nothing to double-post, and still owes
    the report.
  * either way the outcome is written down, so the next "it didn't work" has an answer.

AND THE UPLOAD THAT FED IT. The download links in the message come from GitHub's Contents API,
which refuses a write over a path that already exists unless it is given that file's sha:

    GitHub refused qa_report_2026-08-31-15-51-50.txt (Invalid request. "sha" wasn't supplied.)

So the first upload of a name worked and every repeat failed — a retry after a flaky post, or a
report rebuilt for the same run — and the message silently fell back to "in the app, under the
run log" with no links in it, which is exactly what was reported: "where are the download links,
we designed all of that!?"
"""
import io
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import otoy_automation as OA                                             # noqa: E402

_PREFS = OA._env_cfg.UI_PREFS_FILE    # the engine's own alias of this is gone (E16)
_RECORD = os.path.join(os.path.dirname(_PREFS), "slack_last_report.json")
_saved = io.open(_PREFS, encoding="utf-8").read() if os.path.exists(_PREFS) else None
_saved_rec = io.open(_RECORD, encoding="utf-8").read() if os.path.exists(_RECORD) else None


def _prefs():
    try:
        return json.load(io.open(_PREFS, encoding="utf-8"))
    except Exception:
        return {}


def _record():
    try:
        return json.load(io.open(_RECORD, encoding="utf-8"))
    except Exception:
        return {}


try:
    print("A REPORT THAT DID NOT GO OUT RE-ARMS THE SWITCH")
    OA._clear_ui_pref("slackReportManualRun")
    OA._record_slack_outcome(False, "channel_not_found", "")
    chk("the switch is on again", _prefs().get("slackReportManualRun") is True,
        "otherwise the report is simply lost and the next run is silent too")
    r = _record()
    chk("  and the failure is written down", r.get("sent") is False)
    chk("  with the reason the site gave", "channel_not_found" in str(r.get("detail")),
        "this is the whole point — stdout is not captured anywhere")
    chk("  and when it happened", bool(r.get("when")))

    print("\nA REPORT THAT WENT OUT DOES NOT")
    OA._clear_ui_pref("slackReportManualRun")
    OA._record_slack_outcome(True, "sent", "")
    chk("the switch stays off", "slackReportManualRun" not in _prefs(),
        "a one-shot switch that re-armed itself after a SUCCESS would report every run")
    chk("  and the success is recorded too", _record().get("sent") is True,
        "'it worked last time' has to be answerable as well")

    print("\nAND WRITING A PREFERENCE LEAVES THE OTHERS ALONE")
    # server.py owns this file and writes it too — a plain rewrite would drop the theme and the
    # active environment, which is why _clear_ui_pref reads-merges-writes and this must as well.
    OA._set_ui_pref("someUnrelatedThing", "keep me")
    OA._set_ui_pref("slackReportManualRun", True)
    p = _prefs()
    chk("an unrelated preference survives", p.get("someUnrelatedThing") == "keep me")
    chk("  alongside the one just written", p.get("slackReportManualRun") is True)
    OA._clear_ui_pref("someUnrelatedThing")
    chk("  and clearing one leaves the other", "slackReportManualRun" in _prefs()
        and "someUnrelatedThing" not in _prefs())
finally:
    # Never leave the owner's real preferences changed by a test run.
    if _saved is None:
        if os.path.exists(_PREFS):
            os.remove(_PREFS)
    else:
        io.open(_PREFS, "w", encoding="utf-8").write(_saved)
    if _saved_rec is None:
        if os.path.exists(_RECORD):
            os.remove(_RECORD)
    else:
        io.open(_RECORD, "w", encoding="utf-8").write(_saved_rec)

print("\nAND THE UPLOAD CAN WRITE OVER A FILE THAT IS ALREADY THERE")
_rh = io.open(os.path.join(BASE, "report_hosting.py"), encoding="utf-8").read()
_i = _rh.index("def upload_for_links")
_body = _rh[_i:_i + 3000]
chk("it asks for the existing sha before writing", '"sha"' in _body and '"GET"' in _body,
    'GitHub answers a blind overwrite with: Invalid request. "sha" wasn\'t supplied.')
chk("  and only sends one when there is something there",
    '_s == 200' in _body and 'body["sha"]' in _body,
    "sending a sha for a path that does not exist is its own error")
chk("  and the sha comes from the same path it is about to write",
    _body.index('"GET"') < _body.index('_api("PUT"'),
    "reading it afterwards would be reading the write it has not made yet")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
