"""What counts as a success — decided once, imported everywhere a verdict is counted.

A LEAF ON PURPOSE. slack_notify imports nothing but the standard library because a separate
process (the Windows scheduled runner) imports it and must start fast; oa_dashboard is the engine's
run-log writer and imports half the engine. Both count verdicts, and so do the edit round and the
scheduled runner's calendar stamp. The one place all four can reach without adding an edge to the
module graph is a module that imports nothing — which is this.

THE RULE. `success_pending` means the site confirmed the job STARTED and never confirmed it
finished; the watcher asks for an hour and gives up, leaving the status as it is. It is neither a
success nor an unfinished model: three outcomes, three counts. slack_notify learned that lesson
three times for the MAIN run and says so in a twenty-line comment — and the edit round's console
summary, the edit-round Slack section and the schedule calendar's history stamp each
re-implemented the count, and each counted it as a success. A run whose one unverifiable model is
reported as verified is the exact false green an app whose only job is "which of these are
broken" cannot afford. tests/test_slack_report_honesty.py refuses any counter that spells the rule
out again.
"""


def is_a_confirmed_success(rec):
    """The site confirmed this generation FINISHED. Nothing less counts."""
    return (rec or {}).get("status") == "success"


def is_unconfirmed(rec):
    """Started, never confirmed finished — its own count, never folded into success or unfinished."""
    return (rec or {}).get("status") == "success_pending"
