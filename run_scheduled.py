"""The job Windows Task Scheduler executes for a scheduled run.

Windows only knows WHEN to fire (see schedule_tasks.py). Everything about WHAT to
run lives here: look the schedule up, resolve its model list, point the automation
at the right environment, run it, then report to Slack.

Runs completely independently of the app — that is the whole point of the feature,
since the app is usually closed when an overnight run fires. It reuses server.py's
flag helpers rather than reimplementing them, so a scheduled run and a
hand-started run contend over exactly the same lock and can never overlap.

Everything is logged to logs/scheduled_<id>.txt: nobody is watching when this
fires, so a failure that leaves no trace is indistinguishable from a run that
never happened.

Usage:  python run_scheduled.py --id <schedule id> [--dry-run]
"""

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time

BASE_DIR = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))  # like every module it talks to (A25)

# ONE COPY OF THE DIGEST READER, from the module that owns the path it lives at.
# This script had its own, deriving the folder a second way — see oa_dashboard.
from oa_dashboard import read_run_digest as _read_run_digest  # noqa: E402
sys.path.insert(0, BASE_DIR)
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
import schedule_tasks  # noqa: E402
os.chdir(BASE_DIR)

import environment_config as env_cfg   # noqa: E402
import server                          # noqa: E402  (import is side-effect free)
# THE CONSTANTS LIVE ON server_state AND ARE READ AS `_state.NAME` — the spelling for a value
# more than one module reads (server.py's own header explains the rule). This file kept reading
# `server.PYTHON_EXE` and `server.BROWSERS_DIR` after the 2026-08-17 split moved them, so every
# scheduled fire that reached the launch line raised AttributeError, was caught by main()'s
# except, and was reported to Slack as a crash. No Windows scheduled run had started since
# 2026-08-03. Guarded by tests/test_structural_budget.py §6 now: every server.NAME a sibling
# process reads must be a name server.py actually binds.
import server_state as _state          # noqa: E402
from oa_model_knowledge import load_model_costs
import slack_notify                    # noqa: E402
from oa_verdicts import is_a_confirmed_success, is_unconfirmed   # noqa: E402

LOG_DIR = os.path.join(BASE_DIR, "logs")
# Presence of this file means "everything to the tray": the desktop shell hides its
# window while it exists, and the automation sends its browser window straight there.
TRAY_FLAG = os.path.join(BASE_DIR, "tray_minimize.flag")

# How long to wait for a run already in progress before giving up on this occurrence.
# Long enough to outlast a full catalogue run (the user's 67-model run took ~55
# minutes), short enough that a delayed overnight run can't drift into the middle of the
# next working day.
WAIT_FOR_LOCK_SECONDS = 3 * 60 * 60
LOCK_POLL_SECONDS = 20
RUN_LOG = os.path.join(BASE_DIR, "run_log.json")
# Set by main() once its Log exists; read by the crash handler, which runs outside main().
_LOG = None
QUEUE_DIR = os.path.join(BASE_DIR, "_scheduled_queues")


def _safe_id(schedule_id):
    """A schedule id reduced to characters that are safe in a filename.

    Ids are generated in the browser, so they are untrusted input that ends up in
    several paths (the log, the console log, the queue file). Sanitising in one
    place keeps those from drifting apart — and keeps a stray '..' or separator
    from writing outside the folder we intend.
    """
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(schedule_id))


def _log_path(schedule_id):
    return os.path.join(LOG_DIR, f"scheduled_{_safe_id(schedule_id)}.txt")


class Log:
    """Writes to the log file AND stdout. Line-buffered and flushed per line so a
    hard kill (machine sleep, forced reboot) still leaves everything up to that
    moment on disk."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.f = open(path, "a", encoding="utf-8")

    def __call__(self, msg):
        line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
        print(line)
        self.f.write(line + "\n")
        self.f.flush()

    def close(self):
        try:
            self.f.close()
        except Exception:
            pass


def load_schedule(schedule_id):
    for s in server.load_schedules():
        if s.get("id") == schedule_id:
            return s
    return None


def resolve_models(schedule, log):
    """The model NAMES this schedule should run, in the target environment.

    'active' and the group sources are resolved HERE, at fire time, so they
    reflect the catalog as it stands now — that is the difference the UI promises
    between them and the frozen 'custom'/'snapshot' lists.
    """
    source = schedule.get("source") or "active"
    if source in ("custom", "snapshot"):
        names = [n for n in (schedule.get("models") or []) if isinstance(n, str)]
        log(f"source={source}: {len(names)} model(s) frozen into the schedule")
        return names

    path = env_cfg.models_file_path()
    if not os.path.exists(path):
        log(f"source={source}: catalog missing for this environment ({path})")
        return []
    catalog = env_cfg.read_catalog(path).get("models", [])       # the shared, cached reader (B26)
    visible = [m for m in catalog if not m.get("hidden")]

    if source == "active":
        picked = [m for m in visible if m.get("active")]
    elif source == "popular":
        picked = [m for m in visible if m.get("popular")]
    elif source == "favorited":
        picked = [m for m in visible if m.get("favorited")]
    elif source == "unpublished":
        picked = [m for m in visible if m.get("unpublished")]
    elif source == "my_favorites":
        fav_path = os.path.join(BASE_DIR, "my_favorites.json")
        favs = set()
        if os.path.exists(fav_path):
            try:
                with open(fav_path, encoding="utf-8") as f:
                    favs = set(json.load(f) or [])
            except Exception as e:
                log(f"my_favorites.json unreadable: {e}")
        picked = [m for m in visible if m.get("name") in favs]
    else:
        log(f"unknown source {source!r} — falling back to the active queue")
        picked = [m for m in visible if m.get("active")]

    names = [m["name"] for m in picked if m.get("name")]
    log(f"source={source}: {len(names)} model(s) resolved from "
        f"{os.path.basename(path)} ({len(visible)} visible)")
    return names


def sync_queue_to_run(names, log, unhide=True, what="this run"):
    """Make the visible queue BE the list this run is about to execute.

    A scheduled run used to leave the queue untouched, on the reasoning that it was the
    user's own setup and not ours to disturb. In practice that meant the dashboard sat
    there describing a completely different set of models from the one actually running,
    and every figure on it was then computed against the wrong list: a 9-model run that
    succeeded completely was displayed as "Total 15 · Remaining 7 · 8 succeeded", which
    reads exactly like a run that died two-thirds of the way through. It was believed to
    be one.

    Swapping the queue to match removes the disagreement at its source rather than
    describing it afterwards — the cards on screen are the run, so they cannot drift
    apart no matter which source the schedule uses.

    Returns (missing, previous) — names that are not in the catalog at all, and the
    active set as it was, so nothing about the previous setup is silently lost.
    """
    path = env_cfg.models_file_path()
    if not os.path.exists(path):
        log(f"cannot sync the queue: catalog missing ({path})")
        return list(names), []
    # A WRITER PARSES ITS OWN COPY. This function flips `active` flags and writes the file back;
    # reading the shared cached dict here would mutate what every other reader in this process
    # holds. The two READ-ONLY sites in this module go through env_cfg.read_catalog (B26).
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    catalog = data.get("models", [])
    by_name = {m.get("name"): m for m in catalog}

    wanted = set(names)
    # A name the catalog has never heard of cannot be queued OR run. Report it rather
    # than letting the run quietly come up short — an unexplained shortfall is the whole
    # problem this is here to prevent.
    missing = [n for n in names if n not in by_name]
    hidden = [n for n in names if n in by_name and by_name[n].get("hidden")]
    previous = [m.get("name") for m in catalog if m.get("active")]

    changed = 0
    for m in catalog:
        should = m.get("name") in wanted
        if bool(m.get("active")) != should:
            m["active"] = should
            changed += 1
        # A model this run needs is no use hidden — it would not show as a card, which
        # is the very mismatch being removed. Unhiding is reversible and affects only
        # visibility, never the model's own settings.
        #
        # Not done when putting the user's own queue back afterwards: that is a restore,
        # and a restore that also changed what was visible would not be one.
        if unhide and should and m.get("hidden"):
            m["hidden"] = False

    if changed or hidden:
        # THE APP'S ONE ATOMIC WRITER, compact (B26, 2026-09-10). This was a hand-rolled tmp+replace
        # at indent=2 - the pretty-printed hot file B3 closed in August, missed here - so the
        # catalogue alternated between 5.4 MB and 3.4 MB depending on who wrote it last, and every
        # reader after a scheduled sync paid the pretty parse. Same atomicity, plus the fsync and
        # the locked-rename retries the server's writer already has.
        env_cfg.write_machine_json(env_cfg.models_file_path(), data)   # named at the call (the compact allow-list)
    log(f"queue synced to {what}: {len(wanted)} model(s) active "
        f"({changed} card(s) changed, was {len(previous)})")
    if hidden:
        log(f"un-hid {len(hidden)} model(s) this run needs: {', '.join(hidden[:6])}")
    if missing:
        log(f"NOT IN CATALOG — cannot be queued or run: {', '.join(missing)}")
    return missing, previous


MAX_RUN_HISTORY = 60


def _record_last_run(schedule_id, results, log, occurrence_date=None):
    """Append what just happened to the schedule's run HISTORY, so the calendar can show
    a day as having run rather than merely being in the past.

    A HISTORY, not just the latest run: a daily schedule that has run for a week has one
    outcome per day, and keeping only the most recent one would leave every earlier day
    it ran looking as though it hadn't. That was the first bug here.

    Each entry records the OCCURRENCE it belongs to — the local date it fired on — not
    just the finish time. Matching a finish time to a calendar day breaks for a run that
    starts at 23:45 and finishes after midnight: the finish lands on the next day and the
    day it was scheduled for reads as never having run. Their 23:45 schedule took five
    minutes, so it missed that by ten. That was the second bug.

    Written under the server's own lock, re-reading fresh so a concurrent edit through
    the UI isn't clobbered. Never raises: failing to record history must not fail a run
    that already succeeded.

    THAT FIRST SENTENCE WAS FALSE FOR MONTHS, and it is the reason nobody looked. This is a
    separate process — Windows Task Scheduler starts it — so importing the server module built
    a brand-new threading.Lock here that shared nothing with the app's. The re-read below was
    real; the exclusion around it was not, so an edit made in the app between this read and
    this write was simply overwritten, and the reverse too. It is a genuine cross-process lock
    now (environment_config.ProcessSafeLock), which took no change at this call site — the
    reason the fix went in one place rather than seven.
    """
    try:
        vals = list((results or {}).values())
        # THREE COUNTS. This stamped success_pending as succeeded and set ok=True on it, so the
        # calendar showed a green "ran, all succeeded" dot for a night whose one model was never
        # confirmed finished — while the Slack post for the same night said "1 unconfirmed".
        # One predicate pair decides (oa_verdicts); ok requires every model CONFIRMED.
        succeeded = sum(1 for r in vals if is_a_confirmed_success(r))
        unconfirmed = sum(1 for r in vals if is_unconfirmed(r))
        failed = sum(1 for r in vals if (r or {}).get("status") == "failed")
        entry = {
            "occurrence": occurrence_date or dt.date.today().isoformat(),
            "at": dt.datetime.now().isoformat(timespec="seconds"),
            "succeeded": succeeded,
            "unconfirmed": unconfirmed,
            "failed": failed,
            "ok": failed == 0 and unconfirmed == 0 and succeeded > 0,
        }
        with server._schedules_lock:
            schedules = server.load_schedules()
            for s in schedules:
                if s.get("id") == schedule_id:
                    history = [r for r in (s.get("runs") or []) if isinstance(r, dict)]
                    # Replace any existing entry for the same occurrence (a retry of the
                    # same day shouldn't accumulate duplicates), then bound the list.
                    history = [r for r in history if r.get("occurrence") != entry["occurrence"]]
                    history.append(entry)
                    s["runs"] = history[-MAX_RUN_HISTORY:]
                    s["last_run"] = entry          # convenience for "when did it last run"
                    break
            else:
                return                      # deleted mid-run; nothing to stamp
            server._write_schedules(schedules)
        log(f"recorded run for {entry['occurrence']}: {succeeded} succeeded, {failed} failed")
    except Exception as e:
        log(f"could not record run history ({e}) — the run itself was unaffected")


# IS THE RUN LOG EVEN FROM THIS RUN?
#
# Returns a plain-English REASON, or None when the log can be trusted. A bool would be a bug:
# both call sites test truthiness so it would still "work", and the reason would silently
# vanish from the Slack report — a correctly-red report with nothing saying why.
#
# WHY THE CHECK EXISTS. A run that finds nothing to do returns before it ever builds a
# dashboard, so it writes no log at all — and nothing clears the previous one. This read
# YESTERDAY's results and posted them under today's schedule label, today's duration and a
# green tick: a run that did nothing reporting a clean sweep of whatever last succeeded.
#
# `started` is this launch's own epoch time. A log whose start_time predates it cannot
# describe this run. Sixty seconds of grace, because the child stamps its own start a
# moment after we launch it.
def _run_log_is_stale(started):
    # IS THIS LOG EVEN FROM THIS RUN?
    #
    # main() returns at "No active models to run" BEFORE it constructs a Dashboard, so
    # such a run writes no log at all — and nothing clears the previous one. This then
    # read YESTERDAY's results and posted them with today's schedule label, today's
    # duration and a green tick. A run that did nothing reported a clean sweep of
    # whatever last happened to succeed.
    #
    # `started` is already recorded at the top of this function, so the check is free:
    # a log whose start_time predates this launch cannot describe this run.
    _stale_reason = None
    try:
        with open(RUN_LOG, encoding="utf-8") as _f:
            _log_started = (json.load(_f) or {}).get("start_time")
        if not _log_started:
            _stale_reason = "the run log has no start time"
        else:
            _log_epoch = dt.datetime.fromisoformat(_log_started).timestamp()
            # 60s of grace: the child stamps its own start a moment after we launch it.
            if _log_epoch < started - 60:
                _stale_reason = (f"the run log is from {_log_started}, before this run "
                                 f"started")
    except FileNotFoundError:
        _stale_reason = "no run log was written"
    except Exception as _e:
        _stale_reason = f"the run log could not be read ({_e})"
    # THE REASON, not a yes/no. It is repeated verbatim in the Slack report, and no caller can
    # reconstruct it — the message names the log's own timestamp, which only exists in here.
    return _stale_reason


# THE SLACK REPORT FOR THIS RUN. Returns (posted_ok, detail).
#
# KEYWORD-ONLY, DELIBERATELY. Four of these arguments come in same-typed adjacent pairs —
# results/edit_results, credits/edit_credits, environment/schedule label. A positional call
# with two of them swapped raises nothing whatsoever: it posts a green report attributed to
# the wrong environment, or the edit round's numbers under the main run's heading. Named
# arguments make that mistake impossible to write.
#
# IT CAN NEVER REPORT GREEN ON A LOG IT COULD NOT TRUST. When the log turns out not to be
# this run's, the report says so in its own words AND the verdict is downgraded — the report
# builder's "no models were run" branch would otherwise still call that a success, which is
# the exact false green this whole path exists to prevent.
def _load_costs_for_report():
    """Each model's measured history, for the report's "slower than it used to be" section.

    Read here rather than inside build_run_report so that function stays free of file access —
    it is called by suites with fabricated data, and a report that reaches for a real file on
    this machine is a report that behaves differently under test than in life.

    Never raises: a missing or unreadable file means no such section, not a failed report.
    """
    try:
        return load_model_costs() or {}
    except Exception:
        return {}


def _post_run_report(*, results, target_env, label, started, credits,
                     edit_results, edit_credits, edit_total, _stale_reason):
    # LINKS FIRST, exactly as the manual path does it — the scheduled run is the one where
    # a download hyperlink matters most, because nobody is at the app to press LOG.
    _links, _links_why = slack_notify.links_for_report_files(
        _report_files_for(started),
        stamp=getattr(slack_notify.read_run_summary, "last_started", None) or started)
    text, status = slack_notify.build_run_report(
        results,
        # THE RUN, IN PLAIN ENGLISH — written by the engine at run end (Claude-polished when
        # connected, the rules' template when not); read from its file because this builder
        # stays file-access-free by design and this caller is the one that reads.
        digest=_read_run_digest(),
        # WHAT THE SITE SAID, on the scheduled path too. A scheduled run is the one nobody
        # watches, so it is the one that most needs the site's own words in its report.
        history=getattr(slack_notify.read_run_summary, "last_history", None),
        # The same start time the manual path passes — a scheduled run must not be
        # the one that reports weeks of ledger history as its own.
        started_iso=getattr(slack_notify.read_run_summary, "last_started", None),
        # AND EACH MODEL'S OWN HISTORY, so one that got markedly slower than it
        # used to be is named — the one regression a run cannot see in itself.
        costs=_load_costs_for_report(),
        env_label=target_env,
        schedule_label=label,
        # THE SAME POINTER THE MANUAL PATH GIVES, and the scheduled run is the one that needs it
        # most: nobody is sitting in front of the app to press LOG or FAILURES.
        files_note=(slack_notify.files_note_from_links(_links)
                    or ("attached to this message."
                        if slack_notify.files_are_attachable() else None)),
        duration=f"{int((time.time() - started) // 60)}m",
        credits_spent=credits,
        edit_results=edit_results,
        edit_credits=edit_credits,
        # WAS MISSING. Without it a scheduled edit round that died after 2 of 9
        # reported "all 2 re-ran cleanly" — the same false green the manual path was
        # fixed to avoid. read_run_summary now returns it so neither caller can forget.
        edit_total=edit_total,
        note=(f"No results were reported for this run — {_stale_reason}. Nothing was "
              f"posted from an older run's log." if _stale_reason else None),
    )
    # Never green when we could not read this run's own results. build_run_report's
    # "No models were run" branch would otherwise still return success.
    if _stale_reason and status == "success":
        status = "stopped"
    # THE RUN'S OWN TWO FILES GO WITH IT. Written by the engine when it wrote its report, in
    # the environment's own folder — found by name rather than passed through, because this
    # process is not the one that made them.
    if _links:
        # The links are already in the message, so a second copy in the thread would be noise.
        return slack_notify.post_message(text, status=status)
    return slack_notify.send_report_with_files(text, status, _report_files_for(started))


# LET GO OF BOTH LOCKS, on the way out and on a crash alike.
#
# BOTH PATHS ARE SEPARATELY GUARDED so a failure to remove the first does not leave the
# second in place. The app coming back to a stuck "run in progress" is the visible cost.
#
# THE TWO PATHS MUST ALREADY EXIST before this is called. Inline, an unbound name still
# released the other flag; as a call, the arguments are evaluated first, so an unbound path
# raises before the call and NEITHER is released. Both are built early in main() and
# deliberately outside the try whose finally this serves — see the note where they are set.
def _release_run_flags(flag, sched_flag, log):
    try:
        if os.path.exists(flag):
            os.remove(flag)
            log("released automation_running.flag")
    except OSError as e:
        log(f"could not remove flag: {e}")
    try:
        if os.path.exists(sched_flag):
            os.remove(sched_flag)
            log("released scheduled_run.flag")
    except OSError as e:
        log(f"could not remove scheduled_run.flag: {e}")



# WAS THE APP ALREADY OPEN, BEFORE THIS RUN TOUCHED ANYTHING?
#
# THE NAME IS THE SAFETY FEATURE. This is a one-shot snapshot with an expiry, not a live
# query: a few lines after it is taken, this run may START the shell itself, at which point
# a re-probe answers the opposite. Its last reader — the one deciding whether to hold a
# completion popup on screen — deliberately wants the PRE-LAUNCH answer, because nobody is
# watching an app that is about to be closed again. Anything called _detect_app_running()
# invites exactly the re-call that inverts it, so it is called this instead. Take it once,
# pass the answer along.
#
# Both executable names are checked. The shell builds as OTOY-Automation-shell.exe while the
# packager copies that same file in as OTOY-Automation.exe; checking one would miss a running
# app and start a second on top of it.
#
# A FALSE HERE MEANS "not seen", which includes "tasklist timed out". That conflation is
# deliberate — the safe direction is to assume the user is not watching.
def _app_was_open_before_run():
    _shell_running = False
    try:
        # Say CREATE_NO_WINDOW explicitly rather than relying on the blanket
        # suppression: this runs on an unattended machine, and a black window
        # blinking onto the desktop is exactly what that is there to avoid.
        _tl = subprocess.run(["tasklist"], capture_output=True, text=True, timeout=10,
                             creationflags=0x08000000)
        _names = (_tl.stdout or "").lower()
        _shell_running = ("otoy-automation-shell.exe" in _names
                          or "otoy-automation.exe" in _names)
    except Exception:
        pass
    return _shell_running


# THE ENVIRONMENT BOTH CHILD PROCESSES INHERIT.
#
# DEFINED ABOVE main() ON PURPOSE, and it is not a style choice. Five assertions across three
# suites (test_phase2_environment, test_popup_waits_for_edit_round, test_slack_reports_after_
# edit_round) compare BYTE OFFSETS in this file — they require these writes to appear earlier
# in the text than the two launches that pass `env=env`. Define this below main() and all five
# fail while the behaviour is unchanged, and not one of the messages mentions a refactor.
#
# WHAT IT CARRIES, and why each matters:
#   the target environment      — a run and its edit round are separate processes started
#                                 minutes apart, and each used to look this up for itself
#   the scheduled-run marker    — so the child knows nobody is watching
#   edit-round-follows          — so a completion popup waits for the second half
#   skip-previews               — a run that ends by switching the environment BACK would
#                                 otherwise cache previews for results about to be cleared
#
# Keep the editVerification guard here rather than hoisting it to the caller: one of those
# assertions requires it within a few hundred characters of the line it guards.
def _build_child_env(target_env, prev_env, sched, log):
    env = os.environ.copy()
    # No getattr guard: it existed only to survive the missing attribute, and what it actually
    # did was hide it — PLAYWRIGHT_BROWSERS_PATH was silently never set for the child, so a
    # scheduled run on an installed copy could not have found its browser even if it had launched.
    if _state.BROWSERS_DIR:
        env["PLAYWRIGHT_BROWSERS_PATH"] = _state.BROWSERS_DIR

    # STATE THE ENVIRONMENT, DON'T LEAVE THE CHILD TO LOOK IT UP.
    #
    # Both phases of this run — the main round and the edit round — are separate
    # processes, started minutes apart, and each used to read the environment out of
    # ui_prefs.json when it happened to start. That file is shared and mutable: the
    # app's own startup resets it to home, so an edit round launched after the app
    # came up read Beta-Prod and ran an entire verification phase against a paid
    # account when the schedule said Development. The main round had already run in
    # Development, which is exactly how confusing that is to read afterwards.
    #
    # This env var is per-process, cannot be rewritten by anything else, and is
    # inherited by both children — so both phases run where the schedule said,
    # whatever the file says by then.
    env["OTOY_ACTIVE_ENV"] = target_env

    # MARK BOTH CHILDREN AS SCHEDULED, so neither posts its own Slack report.
    #
    # A scheduled run reports from HERE, once, covering both halves. The main child
    # was kept quiet by the --queue-file guard, but the edit child is launched
    # without --queue-file, so nothing identified it as scheduled. That did not
    # matter while the edit child had no reporting code at all; now that it reports
    # (which is what fixes manual runs with Edit Verification on), an armed
    # "Send to Slack" switch left over from a hand-started run would have made a
    # scheduled run post twice — once from the edit child, once from here.
    env["OTOY_SCHEDULED_RUN"] = "1"

    # TELL THE RUN THAT AN EDIT ROUND FOLLOWS IT.
    #
    # The dashboard suppresses the completion popup until BOTH halves are done, but
    # it was deciding that from the app's own Edit Verification toggle. A scheduled
    # run carries that setting on the SCHEDULE, so with the toggle off the dashboard
    # had no idea a second half was coming: it popped "all succeeded" the moment the
    # main run ended, and then never announced the edit round at all.
    #
    # The run itself is the only thing that knows, so it records it (see the
    # Dashboard's edit_round_follows, persisted into run_log.json).
    if sched.get("editVerification") is True:
        env["OTOY_EDIT_ROUND_FOLLOWS"] = "1"

    # Tell the run not to bother downloading local copies of the preview images IF
    # this run is going to change environment — because when it does, the results are
    # cleared on the way back out (so the cards never show another environment's
    # outcome). Fetching previews for cards that are about to be wiped delays the
    # browser close, the popup, the Slack report and the handback, and nobody ever
    # sees one of them.
    #
    # A run in the environment you are already in keeps its results on screen, so it
    # keeps its previews and this is not set.
    if prev_env and target_env != prev_env:
        env["OTOY_SKIP_LOCAL_THUMBS"] = "1"
        log("previews will be skipped — this run's results are cleared on the way back")
    return env


def _report_crash(exc, tb_text, schedule_id, log):
    """Write a crash to the log and tell Slack about it.

    THE TRACEBACK IS PASSED IN. traceback.format_exc() reads the interpreter's ambient
    "exception being handled" rather than any argument, so it only works inside a live except
    block — anywhere else it quietly returns "NoneType: None". Taking the text as a parameter
    makes the real input visible in the signature instead of hiding it in global state.

    The Slack notice carries the exception only, not the whole traceback: this is the "it fell
    over" alert, and there is a separate reporter for the longer form. Everything else is in
    the log file, which is the point of having one — nobody is watching when this fires, and a
    failure that leaves no trace is indistinguishable from a run that never happened.
    """
    log(f"UNHANDLED ERROR: {exc}")
    log(tb_text)
    try:
        slack_notify.post_message(
            f"\U0001F537 *Scheduled run crashed* — id `{schedule_id}`\n```{exc}```",
            status="failure")
    except Exception:
        pass


# RUN THE EDIT ROUND AFTER A SCHEDULED RUN, when the schedule asked for one.
#
# ONLY CONFIRMED SUCCESSES ARE ELIGIBLE. Re-editing a generation that never worked tests
# nothing and spends credits doing it, so the list is read back from the run log rather than
# from the queue that was submitted.
#
# NOT AFTER A CANCEL. A run that was stopped has no verified successes worth re-running, and
# starting a second phase on a machine nobody is watching — after the user has already said
# stop — is the opposite of what Cancel means.
#
# The queue is written as model OBJECTS rather than names, because the edit phase reads type
# and platform_name from it; a list of names would send it back to the catalogue for
# information the caller already has.
def _run_the_edit_round_after(sched, env, log, safe_id, _was_cancelled):
    if sched.get("editVerification") is True and not _was_cancelled:
        # PARSED ONCE (B28, 2026-09-10): the same file was opened again sixteen lines below.
        try:
            with open(RUN_LOG, encoding="utf-8") as f:
                _rl = json.load(f)
        except (OSError, ValueError):
            _rl = {}
        _ok_names = [n for n, r in (_rl.get("results") or {}).items()
                     if isinstance(r, dict) and r.get("status") == "success"]
        if _ok_names:
            log(f"edit verification: re-running {len(_ok_names)} confirmed success(es)")
            # The queue holds model OBJECTS, not names — main_edit_test reads
            # model['name'] and model['type'] off each entry. Writing plain strings
            # made it die on its first model with "string indices must be integers",
            # so the round launched, opened a browser, and exited having done nothing;
            # the Slack report then had no edit results to mention, which read as the
            # feature never running at all.
            #
            # Built the same way /api/run-edit-test builds it, including generation_id
            # where the run recorded one — that is what lets the Edit form be opened
            # against the right generation rather than guessed at by name.
            _res = _rl.get("results") or {}
            _cat_path = env_cfg.models_file_path()
            _by_name = {}
            if os.path.exists(_cat_path):
                _by_name = {m.get("name"): m
                            for m in (env_cfg.read_catalog(_cat_path).get("models") or [])}
            _queue = []
            for _n in _ok_names:
                _m = _by_name.get(_n) or {}
                _entry = {"name": _n, "type": _m.get("type", "T2I")}
                if _m.get("platform_name"):
                    _entry["platform_name"] = _m["platform_name"]
                _gid = (_res.get(_n) or {}).get("generation_id")
                if _gid:
                    _entry["generation_id"] = _gid
                _queue.append(_entry)
            # ATOMIC, like every other file this app writes. This was a plain truncating
            # write, and nothing caught it: the check that forbids those looks at one
            # function at a time, and while this lived inside a 648-line main() that
            # function contained an unrelated os.replace elsewhere, which satisfied it.
            # Cutting the edit round out gave the write a function of its own and the
            # check found it immediately.
            #
            # What it protects: the edit round reads this file to know what to re-run.
            # Interrupt the write — Cancel, the machine sleeping, a power cut — and the
            # queue is truncated, so the round either runs a partial list or reads nothing
            # at all and reports having verified everything it was given.
            env_cfg.atomic_write_json(os.path.join(BASE_DIR, "edit_test_queue.json"),
                                      {"models": _queue})
            _ecmd = [_state.PYTHON_EXE, "-X", "utf8", "-u",
                     os.path.join(BASE_DIR, "otoy_automation.py"), "--edit-test"]
            _esi = subprocess.STARTUPINFO()
            _esi.dwFlags = subprocess.STARTF_USESHOWWINDOW
            _esi.wShowWindow = 0        # SW_HIDE — nothing on an unattended desktop
            _econsole = os.path.join(LOG_DIR, f"scheduled_{safe_id}_edit.txt")
            with open(_econsole, "w", encoding="utf-8") as _eout:
                _eproc = subprocess.Popen(_ecmd, cwd=BASE_DIR, env=env,
                                          stdout=_eout, stderr=subprocess.STDOUT,
                                          creationflags=subprocess.CREATE_NEW_CONSOLE,
                                          startupinfo=_esi)
                log(f"edit verification pid={_eproc.pid}; waiting for it")
                _erc = _eproc.wait()
            log(f"edit verification exited rc={_erc}")
        else:
            log("edit verification: nothing confirmed successful — skipping")



# START THE APP IF IT IS NOT ALREADY OPEN. Returns the pid we started, or None.
#
# WHY A SCHEDULED RUN OPENS THE APP AT ALL: the run writes its results to the dashboard, and a
# dashboard nobody launched shows nothing the next morning. It is started minimised to the tray
# so an overnight run leaves the machine exactly as it found it.
#
# THE PID IS RETURNED BECAUSE OF WHAT HAPPENS AT THE END. Only an app THIS run started may be
# closed again; one the user already had open must be left alone. Recording the pid is what
# tells those two apart — the process name cannot, since they are identical.
#
# Two candidate paths, dev layout first, then the packaged exe beside us. The shell builds
# under one name and the packager copies it in under another, and checking only one would
# quietly decide the app does not exist.
def _start_the_app_if_closed(_shell_running, log):
    started_app_pid = None
    if not _shell_running:
        # Dev layout first, then the installed one (the packaged exe sits beside us).
        for _cand in (os.path.join(BASE_DIR, "frontend", "src-tauri", "target", "release",
                                   "otoy-automation-shell.exe"),
                      os.path.join(BASE_DIR, "otoy-automation-shell.exe"),
                      os.path.join(BASE_DIR, "OTOY-Automation.exe")):
            if not os.path.exists(_cand):
                continue
            try:
                _si = subprocess.STARTUPINFO()
                _si.dwFlags = subprocess.STARTF_USESHOWWINDOW
                _si.wShowWindow = 0            # SW_HIDE — straight to the tray
                _app_proc = subprocess.Popen(
                    [_cand], cwd=BASE_DIR, startupinfo=_si,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
                # Remember that WE opened it, so it can be closed again when the
                # run is over. An app the user already had open is never touched.
                started_app_pid = _app_proc.pid
                log(f"started the app in the tray: {os.path.basename(_cand)}")
            except Exception as _e:
                log(f"could not start the app for the tray ({_e}) — the run continues")
            break
        else:
            log("no desktop shell found to start — the run continues without a tray icon")
    # The pid, so the end of the run can tell an app IT opened from one the user
    # already had. The process name cannot: they are the same program.
    return started_app_pid



# RUN THE AUTOMATION AND WAIT FOR IT TO FINISH. Returns its exit code.
#
# WAITS FOR THE PROCESS, NOT FOR THE QUEUE TO EMPTY. The automation keeps working after the
# last model is submitted — polling the site to confirm each generation actually finished —
# and a run is not over until that says so. Waiting on the wrong thing is what made the
# completion banner arrive minutes early and leave the user waiting on the rest with nothing
# explaining why.
#
# The child's pid is stamped onto the run flag so a Cancel from the app can reach a process
# this script started, and so a crashed run can be told from a live one by something better
# than the flag file merely existing.
def _run_the_automation_and_wait(cmd, env, si, console, flag, log, started):
    """Start the automation, wait for it to finish, and report (did it start, exit code).

    THE "DID IT START" HALF IS NOT DECORATION. When this was cut out of main, the process
    object stayed in here and main kept a `proc = None` that nothing ever set again — so
    main's test for "was anything actually launched?" answered NO on every run, including
    runs that launched and completed.

    Two things went wrong from that one stranded value. The log printed "no run was launched"
    on runs that had just finished one, in the only record anybody has of an unattended
    overnight run. And worse, the tray-minimize flag was deleted on the strength of it — while
    the app THIS run started was still open — so the desktop shell, which watches that file
    every 0.4 seconds, brought its window back on screen and focused it. The comment at the
    call site says a run that DID start stays minimized on purpose; that is why.

    A plain bool rather than the process object: main only ever needed to know THAT one
    started, and handing back a live Popen invites someone to wait on or kill an already-
    reaped process.
    """
    with open(console, "w", encoding="utf-8") as out:
        proc = subprocess.Popen(cmd, cwd=BASE_DIR, env=env,
                                stdout=out, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NEW_CONSOLE,
                                startupinfo=si)
        server._stamp_flag_pid(flag, proc.pid)
        log(f"automation pid={proc.pid}; waiting for it to finish")

        # Waits for the process, NOT just for the queue to empty. The automation
        # keeps working after the last model is submitted — polling the site's
        # history to confirm each generation actually finished — and a run is not
        # over until that says so. Everything the user sees (the completion
        # banner, the Slack report, the environment handback) therefore happens
        # together at the end, rather than the banner arriving minutes early and
        # leaving them waiting on the rest with no explanation.
        rc = proc.wait()
    log(f"automation exited rc={rc} after {time.time() - started:.0f}s")
    return True, rc



# WAIT FOR ANY OTHER RUN TO FINISH, then claim the lock. True if we got it.
#
# CHECKED INSIDE THE LOOP, not once before it. A manual run that overruns should DELAY this
# occurrence exactly as the lock does, not cause it to be skipped — and the busy check covers
# the confirmation drain and any other scheduled run, not just a claimed flag.
#
# GIVING UP IS REPORTED, and reported GREY rather than red. Nothing failed: two schedules were
# simply too close together for the first to finish, which is a scheduling decision to revisit
# rather than an automation fault. Red here would teach the channel to distrust red.
#
# A heartbeat every five minutes, because a silent three-hour wait is indistinguishable from a
# job that died on a machine nobody is watching.
def _wait_for_the_lock(flag, label, log, dry_run=False):
    waited = 0
    while server._busy_reason() is not None or not server._claim_running_flag(flag):
        if waited == 0:
            log("another run is in progress — waiting for it to finish "
                f"(up to {WAIT_FOR_LOCK_SECONDS // 60} minutes)")
        if waited >= WAIT_FOR_LOCK_SECONDS:
            log(f"gave up after waiting {waited // 60} minutes")
            if dry_run:                      # A DRY RUN NEVER POSTS - this branch was not swept (A25)
                log("(dry run) would have posted the skip to Slack")
                return 0
            slack_notify.post_message(
                f"🔷 *Scheduled run skipped* — “{label}”\n"
                f"Another run was still going after waiting {waited // 60} "
                "minutes, so this occurrence was skipped.",
                # Grey, not red: nothing failed. Two schedules were simply too close
                # together for the first to finish, which is a scheduling decision to
                # revisit rather than an automation fault.
                status="stopped")
            return 0
        time.sleep(LOCK_POLL_SECONDS)
        waited += LOCK_POLL_SECONDS
        if waited % 300 == 0:        # heartbeat, so the log shows it's alive
            log(f"still waiting for the other run… {waited // 60} minutes so far")
    if waited:
        log(f"lock acquired after waiting {waited // 60} minutes")
    # True means the lock is ours. The caller turns a False into the process exit
    # code, because 'skipped this occurrence' is a successful outcome for the task
    # scheduler — a non-zero exit there shows up as a failed job in Windows.
    return True


def _take_back_the_tray_request_if_nothing_ran(tray_created, launched, log):
    """We asked for the tray and then nothing ran — withdraw the request.

    NOT about a window being left hidden. If nothing launched and the app was never started,
    there is no window on screen at all. It is about the tray_minimize.flag FILE: it means
    "whoever opens the app next, start hidden", and the shell obeys it at launch. Left on disk
    it swallows the USER'S next launch — they double-click the app and it disappears into the
    tray for no reason they could see.

    ONE THING CAN ACTUALLY GET HERE: a failure between writing the flag and the run finishing,
    on a machine where the app was not already open. An empty queue cannot — that exits long
    before the flag is written — and a run that DID start is handled by the shutdown below,
    which closes the app this run opened and takes the flag with it. The comment that used to
    sit here named the empty queue as a cause and described the app "looking like it had
    vanished"; neither was true, and the user spotted it by asking what keeping it open was
    supposed to achieve.

    `launched` is the fact that a run really started, handed back by the launcher. It used to
    be the process object, and when the launch moved into its own function that object went
    with it — leaving this test permanently true, so the flag was cleared while the run's own
    app was still open and the shell popped its window back onto the screen mid-run.
    """
    if not (tray_created and not launched):
        return
    try:
        os.remove(TRAY_FLAG)
        log("nothing ran — took back the tray request so your next launch is not hidden")
    except OSError:
        pass


# NOTHING TO RUN — say so and stop. True when there was nothing.
#
# GREY, NOT RED. The run fired exactly on time and correctly found there was nothing to do,
# usually a group that is empty in THIS environment (Favourites is 9 models on Dev and 0 on
# Beta-Prod). Red would say the automation broke, which it did not, and a channel taught to
# distrust red stops reading the real failures.
#
# A DRY RUN NEVER POSTS. This branch used to be reached BEFORE the dry-run check further down,
# so a verification script quietly announced a skipped run in the team's channel.
def _report_nothing_to_run(args, sched, label, target_env, log):
    log("nothing to run — reporting and stopping")
    if args.dry_run:
        # A dry run must never post. This branch posted before the dry-run
        # check further down was ever reached, so a verification script
        # rehearsing the schedule flow put "Scheduled run had nothing to run"
        # into the team's real Slack channel — twice. A rehearsal that
        # announces itself to everyone is not a rehearsal.
        log("DRY RUN — not posting to Slack")
        return 0
    slack_notify.post_message(
        f"\U0001F537 *Scheduled run had nothing to run* — \"{label}\"\n"
        f"Environment: *{target_env}* · source: {sched.get('source')}\n"
        "No models matched. If this environment's catalogue has never been "
        "populated, switch to it once in the app first.",
        # Grey, not red: nothing failed. The run fired exactly on time and
        # correctly found there was nothing to do — usually a group that is
        # empty in THIS environment (Favourites is 9 on Dev and 0 on
        # Beta-Prod). Red would say the automation broke, which it did not.
        status="stopped")
    return 0



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True, help="schedule id from schedules.json")
    ap.add_argument("--dry-run", action="store_true",
                    help="resolve everything and report, but never launch the automation")
    args = ap.parse_args()

    safe_id = _safe_id(args.id)
    tray_created = False
    launched = False   # only once it really started — see _run_the_automation_and_wait
    # The user's own queue as it stood before this run took it over, so it can be put
    # back afterwards. None means we never got as far as changing it.
    prev_queue = None
    # Set only when THIS run opened the app. An app the user already had open is left
    # exactly as found — closing someone's window out from under them would be worse than
    # any tidiness it bought.
    started_app_pid = None
    log = Log(_log_path(args.id))
    # MODULE-LEVEL COPY, for the crash handler at the bottom of this file. That handler called
    # `log(...)` — a LOCAL of this function — so it raised NameError, which its own
    # `except Exception: pass` swallowed. The handler whose comment says "so this is never a
    # silent disappearance again" therefore wrote nothing anywhere and posted nothing; only a
    # stderr print survived, and a scheduled task has no console to print to. A crashed
    # scheduled run vanished completely.
    global _LOG
    _LOG = log
    started = time.time()
    prev_env = None
    fired_on = dt.date.today().isoformat()
    log("=" * 62)
    log(f"scheduled run fired: id={args.id}{'  (DRY RUN)' if args.dry_run else ''}")

    try:
        sched = load_schedule(args.id)
        if not sched:
            # The Windows task outlived the schedule (deleted while the app was
            # closed). Remove the task so it stops firing, and stop.
            log("no such schedule in schedules.json — removing the orphaned Windows task")
            try:
                log(f"  {schedule_tasks.remove(args.id)}")
            except Exception as e:
                log(f"  could not remove task: {e}")
            return 0

        label = sched.get("label") or "Untitled run"
        target_env = sched.get("env") or env_cfg.get_active_environment_key()
        log(f"label={label!r} env={target_env} source={sched.get('source')} "
            f"repeat={sched.get('repeat')}")

        if not sched.get("enabled", True):
            log("schedule is PAUSED — nothing to do")
            return 0

        # One lock for every kind of run, so a scheduled run can never start on
        # top of a hand-started one (or another scheduled one).
        flag = os.path.join(BASE_DIR, "automation_running.flag")
        # WAITS for the lock rather than skipping (the user's choice): a manual run
        # that overruns into the scheduled slot should DELAY the scheduled run, not
        # cancel it for the night. Bounded, because waiting forever would eventually
        # start an unattended run in the middle of the next working day and spend
        # credits unexpectedly. Windows' own MultipleInstancesPolicy is IgnoreNew, so
        # a later occurrence cannot stack up behind one that is still waiting.
        # ASK THE SAME QUESTION THE WEB ENDPOINTS ASK.
        #
        # _claim_running_flag alone is not enough, and this module's docstring promising the
        # two "can never overlap" was wrong because of it. The engine DELETES
        # automation_running.flag the moment its last model is submitted — on purpose, so the
        # dashboard's Running light is not held hostage by the confirmations — and then keeps a
        # browser open for up to forty minutes finishing. The flag is free that whole time, so
        # a scheduled run claimed it and started a second Chromium on the same profile: two
        # runs spending credits at once, and afterwards the environment is whatever the second
        # one left behind.
        #
        # _busy_reason covers the drain and any other scheduled run. Checked INSIDE the wait
        # loop, so an overrunning manual run delays this occurrence exactly as the lock does
        # rather than skipping it.
        if not _wait_for_the_lock(flag, label, log, dry_run=args.dry_run): return 0
        log("claimed automation_running.flag")

        # SAY OUT LOUD THAT A SCHEDULED RUN OWNS THE WHOLE SEQUENCE.
        #
        # automation_running.flag only covers one child at a time, and both children
        # DELETE it themselves the moment their queue is submitted — so between the main
        # round ending and the edit round starting, and again through each round's long
        # confirmation drain, nothing marked this machine as busy. An app left open could
        # start its own run straight into that gap, onto the same browser profile, and
        # that is exactly how a scheduled Development run ended up with a second
        # verification pass running against a paid account.
        #
        # Held from here until the finally below, across BOTH halves. The server refuses
        # to start anything while it is live (see _busy_reason), and it self-heals off our
        # PID like every other flag, so a crash here cannot jam the app.
        sched_flag = os.path.join(BASE_DIR, "scheduled_run.flag")
        try:
            with open(sched_flag, "w", encoding="utf-8") as _sf:
                _sf.write(str(os.getpid()))
        except OSError as e:
            log(f"could not write scheduled_run.flag: {e}")

        try:
            # Point the automation at the schedule's environment, and put it back
            # afterwards so the app doesn't come back up on the wrong one.
            prev_env = env_cfg.get_active_environment_key()
            if target_env != prev_env:
                log(f"switching environment {prev_env} -> {target_env} (will restore after)")
                env_cfg.set_active_environment_key(target_env, remember=False)   # a BORROW, not
                #  the user's choice - see set_active_environment_key

            names = resolve_models(sched, log)
            if not names: return _report_nothing_to_run(args, sched, label, target_env, log)

            # Put the queue in step with the run BEFORE launching, so the dashboard shows
            # exactly the cards that are about to run and its figures cannot be counted
            # against a different list. Anything the catalog does not have is dropped from
            # the run too — it could not have run anyway, and carrying it forward would
            # produce the unexplained shortfall this exists to prevent.
            missing, prev_queue = sync_queue_to_run(names, log)
            if missing:
                names = [n for n in names if n not in set(missing)]

            os.makedirs(QUEUE_DIR, exist_ok=True)
            queue_file = os.path.join(QUEUE_DIR, f"{safe_id}.json")
            # Atomic: this file IS the run. Truncated, the automation reads no models and
            # the scheduled run does nothing, unattended and silently.
            env_cfg.atomic_write_json(
                queue_file, {"models": names, "schedule": args.id, "label": label})
            log(f"wrote queue file with {len(names)} model(s): {os.path.basename(queue_file)}")

            if args.dry_run:
                log("DRY RUN — not launching the automation")
                log(f"would run: {', '.join(names[:8])}{'…' if len(names) > 8 else ''}")
                # AND PUT THINGS BACK. A dry run used to return here with the environment
                # still switched and the queue still rewritten - the restore block lives
                # further down, on the path a real run takes (A25, 2026-09-10).
                if prev_queue is not None:
                    try:
                        sync_queue_to_run(prev_queue, log, unhide=False,
                                          what="the queue you had before (dry run)")
                    except Exception as e:
                        log(f"could not put the queue back after the dry run: {e}")
                if target_env != prev_env:
                    try:
                        env_cfg.set_active_environment_key(prev_env, remember=False)
                        log(f"restored environment to {prev_env} (dry run)")
                    except Exception as e:
                        log(f"could not restore the environment after the dry run: {e}")
                return 0

            # --queue-file is what the automation actually executes. The catalog's active
            # flags were just brought into line with it (sync_queue_to_run), so the queue
            # on screen and the list being run are the same thing.
            cmd = [_state.PYTHON_EXE, "-X", "utf8", "-u",
                   os.path.join(BASE_DIR, "otoy_automation.py"),
                   "--queue-file", queue_file]
            log(f"launching: {' '.join(cmd)}")

            env = _build_child_env(target_env, prev_env, sched, log)

            # CREATE_NEW_CONSOLE + SW_HIDE, exactly as server.py launches the same
            # script. Playwright's Node driver needs an ALLOCATED console even when
            # it is hidden, so CREATE_NO_WINDOW is not a substitute — and importing
            # server in the packaged build monkeypatches Popen to apply
            # CREATE_NO_WINDOW to any call that doesn't say otherwise, so this has
            # to be explicit or scheduled runs would fail only in the installed
            # build. Doubly so here: the task runs under pythonw.exe, which has no
            # console of its own for the child to inherit.
            # Send everything to the tray for a scheduled run (user request). Writing
            # this flag is the whole mechanism — the shell hides its own window, and the
            # automation checks it as its browser window appears and sends that straight
            # to the tray, so nothing flashes onto the desktop of a machine nobody is
            # sitting at.
            #
            # Deliberately NOT cleared when the run finishes: a run ending at 4am should
            # not pop two windows open. The shell clears a stale flag on its next launch
            # ("a fresh launch must never start hidden") and the tray icon restores
            # immediately, so leaving it costs nothing.
            # WHETHER to hide depends on what the user is looking at RIGHT NOW, so the
            # app has to be checked before the decision, not after.
            #
            # Hiding is for an unattended machine. If someone has the app open and on
            # screen, a scheduled run firing and yanking their window into the tray is a
            # window disappearing while they are using it. So:
            #   app closed          -> hide (it will be started for this run)
            #   app already in tray -> leave it there
            #   app open and VISIBLE-> leave it alone entirely
            # The tray flag existing is itself how "already in the tray" is known.
            #
            # BOTH process names matter: the dev shell runs as otoy-automation-shell.exe,
            # while the packager copies that same exe in as OTOY-Automation.exe. Checking
            # only one would miss a running app and start a second on top of it.
            _shell_running = _app_was_open_before_run()
            _already_hidden = os.path.exists(TRAY_FLAG)
            if _shell_running and not _already_hidden:
                log("the app is open on screen — leaving it and the browser visible")
            elif not _already_hidden:
                try:
                    with open(TRAY_FLAG, "w", encoding="utf-8") as f:
                        f.write("1")
                    tray_created = True
                    log("minimized to tray for this run (the app was not open)")
                except OSError as e:
                    log(f"could not minimize to tray ({e}) — carrying on visibly")
            else:
                log("the app is already in the tray — leaving it there")

            # The tray flag only tells a RUNNING shell to hide itself. With the app closed —
            # which is the whole point of a schedule — there was no shell to hide, so nothing
            # appeared in the tray at all: a browser opened on its own and the machine looked
            # like it had crashed. Confirmed by the user on 2026-07-31 with an empty tray while
            # this very run was succeeding in the background.
            #
            # So start the shell ourselves when it isn't already up. It reads the flag as it
            # launches and starts hidden, giving a tray icon to click and live progress to
            # watch, without anything flashing onto the screen of an unattended machine.
            # _shell_running was established above, where the hide decision needed it.
            started_app_pid = _start_the_app_if_closed(_shell_running, log)

            console = os.path.join(LOG_DIR, f"scheduled_{safe_id}_console.txt")
            si = subprocess.STARTUPINFO()
            si.dwFlags = subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0        # SW_HIDE — nothing appears on the desktop
            launched, rc = _run_the_automation_and_wait(cmd, env, si, console, flag, log,
                                                        started)

            # ORDER MATTERS, and it is the order the user asked for: the browser closes,
            # the completion popup appears, the Slack report goes out, and the environment
            # switches back — all within moments of each other, in that sequence.
            #
            # The first two happen inside the automation before it exits (see
            # set_phase('complete') there). Slack is next, here. The environment handback is
            # last, in the finally block below.
            #
            # An earlier attempt put the handback FIRST to make it feel quicker. That was
            # solving the wrong thing: the wait was never Slack, it was the run spending
            # minutes on preview images before it ended at all. With that shortened, the
            # whole tail takes a couple of seconds and the sequence can simply be correct.
            # EDIT VERIFICATION, if this schedule asked for it when it was set up.
            #
            # Agreed to in the schedule form, deliberately, because a scheduled run fires
            # when nobody is there to answer a prompt — so there is nothing to click through
            # here. Every confirmed success is resubmitted through its Edit form.
            #
            # Run in-process rather than via the server's endpoint: the app may not even be
            # running, and this needs to finish BEFORE the report goes out so the Slack
            # message covers both halves (which is the whole point of reporting once).
            # CANCEL HAS TO REACH THE SECOND HALF TOO.
            #
            # Pressing Cancel stops the main round — the endpoint writes stop_automation.flag
            # and ends the child — and then, a few minutes later, a whole second wave of
            # generations ran anyway on every model that had already succeeded. Nothing here
            # ever asked whether the run had been cancelled, so "stop" meant "stop the half
            # that is running and then spend more credits on the other half".
            #
            # The flag is the signal a person's Cancel leaves behind. The manual path
            # remembers cancellation in the server's own memory, which a separate scheduler
            # process cannot see, so this reads the disk instead.
            _stop_path = os.path.join(BASE_DIR, "stop_automation.flag")
            _was_cancelled = os.path.exists(_stop_path)
            if _was_cancelled:
                log("this run was CANCELLED — skipping edit verification rather than "
                    "spending credits on a run someone asked to stop")
            _run_the_edit_round_after(sched, env, log, safe_id, _was_cancelled)

            (results, credits, edit_results, edit_credits,
             edit_total) = slack_notify.read_run_summary(RUN_LOG)

            _stale_reason = _run_log_is_stale(started)

            if _stale_reason:
                log(f"!! not reporting results: {_stale_reason} — reporting that instead of "
                    f"posting a stale log")
                results, edit_results, edit_total = {}, {}, 0
                credits, edit_credits = None, None

            ok, detail = _post_run_report(
                results=results, target_env=target_env, label=label, started=started,
                credits=credits, edit_results=edit_results, edit_credits=edit_credits,
                edit_total=edit_total, _stale_reason=_stale_reason)

            # LET THE POPUP LAND BEFORE ANYTHING ELSE MOVES — but only if the app is open.
            #
            # The completion popup is the dashboard noticing the run reached 'complete'. It
            # learns that by polling the run log every couple of seconds. The handback below
            # CLEARS that log, and it used to happen within about a second of the automation
            # exiting — so the dashboard never saw the finished state at all and no popup
            # appeared. Reported after a scheduled run watched start to finish with the app
            # open: environment switched, run ran, Slack arrived, no popup.
            #
            # Waiting a few polls' worth means the popup is up BEFORE the environment
            # changes and the cards reset, so both happen behind it — you dismiss the popup
            # and then see the environment you were in. Which is the point: if the app is
            # open you are probably looking at it, and the run should tell you it finished
            # before rearranging what is on screen.
            #
            # Skipped entirely when the app was not open. Nobody is watching an app that is
            # about to be closed again, and delaying its shutdown buys nothing.
            if _shell_running:
                log("app is open — pausing 6s so the completion popup lands before the "
                    "environment switches back behind it")
                time.sleep(6)
            log(f"slack report: {'sent' if ok else 'not sent'} ({detail})")
            _record_last_run(args.id, results, log, occurrence_date=fired_on)
            return 0 if rc == 0 else rc
        finally:
            # Release the lock and restore the environment even on a crash —
            # otherwise the app comes back to a stuck "run in progress" and
            # possibly the wrong environment selected.
            _release_run_flags(flag, sched_flag, log)
            _take_back_the_tray_request_if_nothing_ran(tray_created, launched, log)
            # Give the user their own queue back. The run took it over so the dashboard
            # would show the models actually running; once that is over, leaving someone
            # else's list sitting in place of the one they built is its own surprise.
            #
            # MUST come before the environment is switched back: the queue lives in the
            # catalog of whichever environment is active, so restoring it afterwards
            # would write the target environment's queue into the wrong catalog.
            #
            # Safe to do while the dashboard still shows the results: the run's figures
            # follow the model list the run recorded for itself, not whatever is queued,
            # so putting the queue back cannot make a finished run misreport itself.
            if prev_queue is not None:
                try:
                    sync_queue_to_run(prev_queue, log, unhide=False,
                                      what="the queue you had before")
                except Exception as e:
                    log(f"could not restore the queue: {e}")
            if prev_env and prev_env != (sched.get("env") or prev_env):
                try:
                    env_cfg.set_active_environment_key(prev_env, remember=False)
                    # Restoring is the END of the borrow, so drop the ownership stamp —
                    # otherwise this restore re-stamps THIS process as the borrower and the
                    # next app launch would think a run still held the environment.
                    env_cfg.clear_environment_borrow()
                    log(f"restored environment to {prev_env}")
                except Exception as e:
                    log(f"could not restore environment: {e}")

                # CLEAR THE RUN'S RESULTS with the environment, because they belong to the
                # environment that produced them.
                #
                # Handing the environment back left the cards showing the other
                # environment's outcome — ten successes and their preview images sitting on
                # a queue that had just been restored to a different environment entirely.
                # Every one of those thumbnails was generated somewhere the user was no
                # longer looking at, and nothing on the card said so.
                #
                # Deleting the run log is exactly what the Reset button does, so the
                # dashboard returns to plain queued cards. The results are not lost: the
                # Slack report has already gone out (above), and the schedule's own history
                # keeps the counts. Only for a run that CHANGED environment — a scheduled
                # run in the environment you were already in leaves its results on screen,
                # where they make sense.
                try:
                    if os.path.exists(RUN_LOG):
                        os.remove(RUN_LOG)
                        log("cleared the run results — they belong to the other environment")
                except OSError as e:
                    log(f"could not clear the run results: {e}")
    except Exception as e:
        # THE TRACEBACK IS CAPTURED HERE, not inside the reporter. format_exc() takes no
        # argument — it reads the interpreter's ambient "exception currently being handled",
        # which exists only inside a live except block. Called from a finally, a thread or a
        # test it returns the literal string "NoneType: None", and the reporter's own
        # except-and-carry-on hides that completely. That is the exact shape of the bug that
        # once let a crashed scheduled run vanish leaving no trace at all, which is the one
        # thing this whole file exists to prevent.
        import traceback
        _report_crash(e, traceback.format_exc(), args.id, log)
        return 1
    finally:
        # Close the app again if this run is what opened it — LAST, after the Slack report
        # and after the environment and queue have been handed back, so nothing is cut off
        # mid-restore.
        #
        # The intent is that an overnight run leaves no trace on the machine but the Slack
        # message: you come in, open the app yourself, and it is on the environment you
        # left it on with your own queue, as though nothing had run. An app the user
        # already had open is never touched — only one this run started.
        #
        # Killing the TREE: the shell owns the Python server it started, and ending only
        # the shell would leave that server running with no window attached to it.
        if started_app_pid:
            try:
                subprocess.run(["taskkill", "/PID", str(started_app_pid), "/T", "/F"],
                               capture_output=True, timeout=30,
                               creationflags=0x08000000)
                log(f"closed the app again (pid {started_app_pid}) — it was opened for this run")
            except Exception as e:
                log(f"could not close the app ({e}) — it is still open, which is harmless")
            # And take the tray request with it. It exists so the app STAYS hidden while
            # this run owns it; left behind, the next time the user opens the app
            # themselves it would vanish into the tray for no reason they could see.
            try:
                if os.path.exists(TRAY_FLAG):
                    os.remove(TRAY_FLAG)
                    log("cleared the tray minimize — the next launch is the user's own")
            except OSError:
                pass
        log(f"done in {time.time() - started:.0f}s")
        log.close()


# ABOVE THE LINE THAT STARTS THE PROGRAM. Both of these sat below it, so a scheduled run
# reached the end, went to build its Slack report, and died on a NameError for a function
# written thirty lines further down the same file. Same defect as the engine's own
# _read_run_digest, found by sweeping every script for a name defined after its start line.
def _report_files_for(started):
    """The two files this run wrote, newest first — the failure write-up and the run log.

    FOUND BY NAME, not handed over. The engine writes them in its own folder as part of writing
    its report, and this process is a different one that only knows when the run began — so it
    looks for the pair whose names carry that timestamp, and settles for the newest of each when
    the stamp does not line up (a run whose start moved, an older naming scheme).

    Returns whatever exists, in the order a reader wants them: the failures first.
    """
    import glob
    try:
        folder = os.path.dirname(os.path.abspath(TRAY_FLAG))
        out = []
        for pattern in ("qa_report_*.txt", "run_log_*.txt"):
            found = sorted(glob.glob(os.path.join(folder, pattern)))
            if not found:
                continue
            stamp = str(started or "")[:19].replace(":", "-").replace("T", "-")
            exact = [f for f in found if stamp and stamp in os.path.basename(f)]
            out.append(exact[-1] if exact else found[-1])
        return out
    except Exception:
        return []

if __name__ == "__main__":
    # A scheduled run once vanished between launching the edit round and that round
    # finishing: its log simply stopped, nothing reached Slack, and there was no traceback
    # and no Windows error event to read afterwards. The runner's own crash output had
    # nowhere to go, so whatever killed it left no trace at all.
    #
    # Two nets so that can't repeat. faulthandler catches the kinds of death Python can't
    # raise from (a hard fault, a stack overflow) and dumps the C-level stack; the except
    # catches everything else and writes the traceback into the run's own log file, where
    # the rest of the run's story already is.
    try:
        import faulthandler
        os.makedirs(LOG_DIR, exist_ok=True)
        _fh = open(os.path.join(LOG_DIR, "scheduled_runner_faults.txt"), "a", encoding="utf-8")
        faulthandler.enable(_fh)
    except Exception:
        pass
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        # BaseException, not Exception: a KeyboardInterrupt or a console-close
        # CTRL_CLOSE_EVENT is exactly the sort of thing that would end this process
        # silently, and it is the silence that made the last one undiagnosable.
        import traceback
        _tb = traceback.format_exc()
        try:
            if _LOG is not None:
                _LOG("RUNNER DIED — traceback follows so this is never a silent "
                     "disappearance again")
                for _line in _tb.rstrip().splitlines():
                    _LOG(f"  {_line}")
        except Exception:
            pass
        # AND TELL SLACK. The log file is only useful to someone who already suspects
        # something went wrong; a scheduled run that dies has nobody watching. This is the
        # one case where silence is indistinguishable from "the run never fired".
        try:
            slack_notify.post_message(
                "\U0001F537 *Scheduled run CRASHED*\n"
                "The runner died before it could report. Traceback:\n"
                "```" + _tb.rstrip()[-2500:] + "```",
                status="failure")
        except Exception:
            pass
        print(_tb, file=sys.stderr)
        raise




