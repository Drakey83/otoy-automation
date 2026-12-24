"""Which half of a run this process IS, as one object that is never replaced.

Three facts, decided once at launch and read all over the engine:

    PHASE.is_edit_test         this process was started with --edit-test
    PHASE.queue_file_override  an explicit model list from --queue-file, or None
    PHASE.slack_report_posted  the once-only guard on the end-of-run Slack message

THE BUG THIS ENDS, WHICH IS WORSE THAN THE ORDINARY ONE
--------------------------------------------------------
The first two were module-level names assigned inside `if __name__ == "__main__":`. When the
engine runs as a script it IS `sys.modules["__main__"]` — so anything that does
`import otoy_automation` in the same process gets a SECOND module object where that block
never ran, and both flags read False there forever.

That is not theoretical. Between them these decide whether a run reports to Slack at all, and
whether it uses the user's queue or the scheduler's explicit list. A reader on the wrong module
object silently answers "main run" and "no queue file" — the two answers most likely to look
normal.

Putting them on an object in a leaf module removes the whole class: `oa_phase` is imported once
and lives in sys.modules under one name, so there is exactly one PHASE no matter how many
module objects the engine ends up with.

THE ONE RULE: PHASE IS NEVER REASSIGNED — same as RUN in oa_current_model, for the same
reason, and tests/test_binding_cohesion.py fails the build if anyone does it. Set the FIELDS.
"""


class _Phase:
    # __slots__ so PHASE.is_edit_tset = True raises instead of quietly creating a dead
    # attribute that nothing reads — the failure mode this whole exercise is about.
    __slots__ = ("is_edit_test", "queue_file_override", "slack_report_posted", "resume_from",
                 # names a --queue-file asked for that this environment does not have. The
                 # run carries on with the rest; the SUMMARY names them, because a line
                 # printed before the run starts is a line nobody reads.
                 "queue_file_missing",
                 # LATCHED ONCE STOP IS SEEN, and it has to live somewhere that outlives
                 # the flag: the flag is cleared before the post-run work runs, so
                 # nothing after the queue could tell the run had been stopped. On the
                 # object rather than as a module global, for the reason this class exists.
                 "was_cancelled")

    def __init__(self):
        # True only when this process was launched with --edit-test, i.e. it IS the edit
        # round. Used so the Slack report is held by the main run and posted by the edit
        # round, which is the only process that can see BOTH halves in run_log.json.
        self.is_edit_test = False
        # Optional explicit queue for THIS process, set by --queue-file.
        #
        # A scheduled run has to run a specific set of models WITHOUT touching the queue the
        # user has set up by hand — flipping `active` flags in the catalog to stage a run and
        # flipping them back afterwards would corrupt the user's own selection if the run
        # crashed, and would be visible in the UI while it ran. Instead the scheduler writes
        # the resolved list to a file and points this at it. None means "use the catalog's
        # active flags", i.e. the normal behaviour.
        self.queue_file_override = None
        self.queue_file_missing = []
        self.was_cancelled = False
        # Set BEFORE the message is dispatched, so a failure mid-send cannot produce a second
        # attempt. One report per run, whatever path the run exits by.
        self.slack_report_posted = False
        # Path of an interrupted run's run_log.json to CONTINUE (--resume-from, 2026-08-25:
        # a Windows restart killed a 1,135-model run 613 successes in, and there was no way
        # to carry on but from the top). Its finished results are carried onto the board and
        # only the unfinished models are queued. None for every ordinary run.
        self.resume_from = None


PHASE = _Phase()
