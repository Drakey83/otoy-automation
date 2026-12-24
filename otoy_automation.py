"""
OTOY dev.example.com Model Automation
======================================
Runs random generations across all active models on dev.example.com.
Handles batching (10 at a time), error capture, and live dashboard.

Usage:
    python otoy_automation.py

Requirements:
    pip install playwright
    playwright install chromium
"""

import browser_session as _bsess
import sys
import no_console  # noqa: F401  (import applies it; stops helper subprocesses
                   #  flashing console windows - see the module docstring)
# line_buffering=True so console output flushes on every newline even when the
# server redirects stdout to a file (default block-buffering made the run's
# console_log.txt lag ~10 min behind, making live diagnosis impossible).
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)

import asyncio
import csv
import random
import re
import time
import json
from datetime import datetime
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout

# ─────────────────────────────────────────────
# CONFIG — edit these if needed
# ─────────────────────────────────────────────
import environment_config as _env_cfg
from profile_classifier import apply_multiview_upgrade  # shared multi-view 3D routing rule

# ─────────────────────────────────────────────
# GETTING A FILE INTO A SLOT  →  oa_upload.py
# ─────────────────────────────────────────────
# The biggest single job in the automation and the one with the most ways to fail:
# finding the slots, working out what each accepts, choosing local file vs the site's
# picker, driving the chooser and crop dialog, and proving the upload actually resolved.
from oa_slot_boundary import with_slot_stop
from oa_upload import reset_slot_record, BASE_URL, _describe_required_media_we_never_filled, _ensure_upload_tracker, _fill_tryon_upload_images, _slot_media_types_present, _verify_and_fix_file_types, _wait_uploads_idle, clear_all_file_fields
from oa_platform_picks import _ensure_schema_file_inputs, _populate_all_empty_file_slots, select_audio_from_platform, select_video_from_platform, upload_image_from_platform, _MODEL_MEDIA_ROLL, set_local_roll_quota, _replace_ghost_prefill
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from login_overlay import wait_until_signed_in  # noqa: E402
MAX_CONSECUTIVE_FAILURES = 999  # auto-skip disabled — always attempt every model

# What each model last actually SAID when an attempt failed, for the whole run. Filled the
# moment a model is parked for a later retry, read once at the end by
# _settle_the_books_on_unfinished. It exists because 'waiting' has to mean two things at
# different times — "queued, not started" and "parked between retries" — and a run that ends
# while a model is in the second sense used to report it as the first, with its real error
# discarded (2026-08-25: seven models, three of them with genuine site messages nobody saw).
_LAST_ATTEMPT_ERROR = {}


def _settle_the_books_on_unfinished(dashboard):
    """Before the summary: a model that was tried and never got a verdict gets one.

    'waiting' at the end of a run means one of two very different things, and only one of
    them is honest: never attempted (report it as never attempted), or attempted, failed,
    parked for a retry that never resolved — which is a FAILURE with a real message, and
    reporting it as 'waiting' hides both the failure and the message. This converts the
    second kind using what the model last said, so the failure list, the QA report and the
    Slack summary all see it. Never raises: it runs on the way out.
    """
    settled = 0
    try:
        for name, rec in (dashboard.results or {}).items():
            if not isinstance(rec, dict) or rec.get("status") != "waiting":
                continue
            err = _LAST_ATTEMPT_ERROR.get(name)
            if not err:
                continue                      # genuinely never attempted — leave it saying so
            try:
                dashboard.update(name, "failed",
                                 error=f"{err} (no attempt ever completed — the run ended "
                                       f"with this model still between retries)")
                settled += 1
            except Exception:
                pass
        if settled:
            print(f"  Settled {settled} model(s) that were tried but never reached a verdict "
                  f"— their real errors are in the failure list rather than lost")
    except Exception:
        pass
    return settled

# HOW MANY TIMES ONE MODEL IS SUBMITTED before it is called failed. Three, and it was
# argued down to two once and put back: "i still want 3 attempts and to not give up on
# anything, i just dont want to be sitting there waiting on nothing." Only the FIRST is
# inline; the rest are deferred to the end-of-run queue where they block nothing.
#
# A CONSTANT RATHER THAN A LOCAL, and that is a fix rather than tidying: it used to be
# assigned inside the queue loop and read by the retry drain AFTERWARDS, so a run whose
# queue was empty left it unbound. Nothing raised only because the drain happens to be
# guarded by a queue that is also empty in that case — one guard away from a NameError
# at the end of a run.
SUBMIT_ATTEMPTS = 3

import os as _os

# ─────────────────────────────────────────────
# THE RUN LOG  →  oa_dashboard.py
# ─────────────────────────────────────────────
# One object holding the state of a run, written to run_log.json after every change. The
# interface polls that file — there is no live connection, the file IS the protocol.
from oa_dashboard import (
    DASHBOARD_LOG_FILE, read_run_digest as _read_run_digest, Dashboard, _backfill_all_result_urls, _clear_thumb_cache, _update_run_log_balance, load_models,
)
# One path, from the module that owns the file — the engine used to compute its own from
# __file__, which ignores the OTOY_BASE_DIR override every other reader honours.

# ─────────────────────────────────────────────
# WHAT EACH MODEL HAS TAUGHT US  →  oa_learning.py
# ─────────────────────────────────────────────
# Recorded when the site rejects something, saved to model_hints.json, read back next
# run so the same mistake is not repeated. The half that ACTS on a lesson — clicking a
# different option, swapping a file — stays here, because it needs a live page.
#
# The containers are mutated in place and never reassigned, so importing them by name is
# safe: every module holds the same object. _model_fail_counts especially — the main loop
# and the confirmation watcher both read it, and it is what enforces the attempt cap.
from oa_learning import (
    MAX_MODEL_ATTEMPTS, _DOUBLE_REPORTED, _HEAL_MEANINGS, _LAST_SUBMITTED_TEXT_VALUES, _LEARNED_FORMATS, _heal_means, _model_fail_counts, has_attempts_left, retry_guard_limit, claim_delayed, classify_error, load_hints, learn_from_failure, learn_from_success, media_census_text, print_media_census,
)
# ─────────────────────────────────────────────
# PRESSING CREATE  →  oa_create.py
# ─────────────────────────────────────────────
# Everything before this click is free; everything after it costs credits. Guards against
# pressing twice, pressing too early, and reading a banner as if it were an error.
from oa_create import (
    _SUBMIT_PRESSES,
    PENDING_CONFIRMATIONS_FILE, _clear_overlays_before_create, _finalize_form_against_create, _install_submit_recorder, _ledger_press, _ledger_queue_scan, _what_the_form_looked_like, click_create, get_page_errors, load_pending_confirmations,
)
# ─────────────────────────────────────────────
# PROVING A GENERATION FINISHED  →  oa_watcher.py
# ─────────────────────────────────────────────
# Watches the site's own account queue from a separate hidden browser. Submitted is not done,
# and the two can be an hour apart. Two-stage: started when the job appears, succeeded only
# when the queue says so.
from oa_watcher import (
    _settle_the_stragglers,
    DELAYED_FAILURES_FILE, _fetch_account_queue, _queue_buckets, confirm_without_a_browser, _launch_hidden_history_watcher, _match_queue_job, _parse_credits, _read_credit_balance, _record_model_cost, _resubmit_if_queue_says_nothing_started, ensure_history_list_view, load_delayed_failures, save_delayed_failures, save_pending_confirmations, watch_pending_confirmations,
)
EDIT_TEST_QUEUE_FILE       = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "edit_test_queue.json")
# (TRAY_MINIMIZE_FLAG lives in oa_windows.py now, with every reader of it, and is
#  re-exported below where that module is imported.)
# Present while the MAIN run's browser is open on browser_profile. The edit run
# waits for it to disappear before launching its own browser — otherwise it
# attaches as a tab in the main run's still-closing browser and dies with it
# (the "white tab then crash" at the Phase 1 → Phase 2 handoff).
MAIN_BROWSER_FLAG          = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "main_browser_open.flag")
# Present while a run is STILL FINISHING after its "Running" light has gone out.
#
# automation_running.flag is deleted on purpose the moment the last model has been
# submitted (see "clear the running-flag HERE"), so the dashboard stops saying "Running"
# while a handful of slow confirmations resolve. But that flag is also the ONLY answer
# anything else has to "is a run live?" — so for the whole confirmation drain, which is
# routinely half an hour, the app believed nothing was happening at all. Two things went
# wrong with that, both observed:
#   * relaunching the app killed the run — the desktop shell asks the already-running
#     server "is anything in progress?", got "no", and ended the process tree on a server
#     whose child was mid-drain with a browser open;
#   * a second run could be claimed on the same browser_profile, which is two Chromiums
#     on one profile and double credits.
# So the two questions get two answers. This one means "this process still owns the
# browser profile", and it is cleared only once the browser is actually closed.
DRAINING_FLAG              = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "automation_draining.flag")
# The "a run is submitting models" flag, named once. It was built inline where it is
# written and nowhere else could refer to it — including the one-owner guard below,
# which has to read it before the run starts.
_RUNNING_FLAG_PATH         = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "automation_running.flag")


# THE FILES THE SLACK REPORT CARRIES, filled in when the report is written and read when it is
# posted — two steps that happen far apart in a run, which is why this is not a local.
_report_files = []


def _refuse_if_another_engine_owns_the_profile():
    """One run per browser profile — enforced HERE, not only by whoever launched us.

    Two Chromiums on one profile is the failure the draining flag was invented for: the
    second launch cannot open the profile, dies during browser startup, and (before the
    reason-printing below) said nothing at all — a 21:10 sweep on 2026-08-25 ended in
    fifty-seven lines that read like a completed run. The app's server already refuses to
    start a run while either flag is live; a hand-started engine, a scheduled child, or
    anything else run from a terminal had no such guard, and the profile lock is not a
    polite error.

    Both flags are checked because they answer different questions: automation_running is
    cleared EARLY (the moment the last model is submitted) so the dashboard stops saying
    Running, while automation_draining means "this process still owns the browser" and is
    cleared only when the browser is closed. A flag whose owner is gone is stale and is
    removed here rather than blocking forever — the same self-healing the server does.

    Returns True when it is safe to run. Prints and returns False when it is not.
    """
    for _flag, _what in ((_RUNNING_FLAG_PATH, "a run is submitting models"),
                         (DRAINING_FLAG, "a run still owns the browser profile")):
        try:
            if not _os.path.exists(_flag):
                continue
            with open(_flag, encoding="utf-8") as _f:
                _pid_text = _f.read().strip()
            # OUR OWN PID IS NOT A RIVAL, and missing this stopped every run from starting.
            # The server stamps THIS process's PID into the flag the instant it spawns us
            # (_stamp_flag_pid, so the flag has a live owner from t=0 instead of self-healing
            # as stale during a long startup). Reading that back, this guard found a live PID
            # and refused — naming the very process it was refusing. A race, so it survived for
            # weeks; when the stamp started winning, every Start died with "REFUSING TO START
            # ... in process 24836", 24836 being itself. A different PID each attempt is the
            # tell — a genuine second run names the same one twice.
            if _pid_text.isdigit() and int(_pid_text) == _os.getpid():
                continue
            if _pid_text.isdigit() and _env_cfg.pid_is_alive(int(_pid_text)):
                print(f"\n!! REFUSING TO START: {_what} in process {_pid_text}, and two runs "
                      f"cannot share one browser profile — the second cannot open it and dies "
                      f"during startup. Wait for that run to finish (its flag clears itself), "
                      f"or stop it, then start this one.")
                return False
            _os.remove(_flag)      # stale: its owner is gone
            print(f"  cleared a stale {_os.path.basename(_flag)} left by process {_pid_text or '?'}")
        except OSError:
            pass
    return True


def _claim_draining_flag():
    """Hand over from automation_running.flag to DRAINING_FLAG, stamped with our PID so a
    hard-killed run's flag self-heals exactly like every other one."""
    try:
        with open(DRAINING_FLAG, "w", encoding="utf-8") as _df:
            _df.write(str(_os.getpid()))
    except OSError:
        pass


def _release_draining_flag():
    _release_flag_if_ours(DRAINING_FLAG)


def _release_flag_if_ours(path):
    """Remove an ownership flag ONLY while it still names this process.

    A run deletes its flags on the way out, and used to do so unconditionally. But the whole
    point of these flags is that whoever holds one next may be somebody else: the moment a
    manual run releases the lock, a scheduled run waiting on it claims the same file and
    stamps its own PID in. A blind delete a fraction of a second later — from an atexit
    handler, or the drain boundary — threw away the SCHEDULER's freshly-claimed flag and
    reopened the lock to a third contender, which is two automations on one browser profile
    and double credits.

    Reading the PID back before deleting makes the release mean "release MINE". Anything
    unreadable is left alone; _flag_is_live on the server side clears a genuinely dead one
    within a poll, so nothing can jam.
    """
    try:
        if not _os.path.exists(path):
            return
        with open(path, encoding="utf-8") as _f:
            owner = _f.read().strip()
        if owner and owner != str(_os.getpid()):
            print(f"  [flags] leaving {_os.path.basename(path)} alone — it belongs to "
                  f"process {owner} now, not us")
            return
        _os.remove(path)
    except OSError:
        pass
    except ValueError:
        pass

# Usage History's Category column text, per catalog `type` code — verified
# directly against models_discovered.json's own `url_path` field (e.g. I2I's
# url_path is "/image-to-image"), which already matches the Category column
# shown live on the site exactly. run_model() derives category from the
# model's own url_path directly; run_edit_test() only has `type` (see
# load_edit_test_queue()'s docstring for why), so it goes through this map.
CATEGORY_BY_TYPE = {
    "T2I": "text-to-image", "I2I": "image-to-image",
    "T2V": "text-to-video", "I2V": "image-to-video", "V2V": "video-to-video",
    "I23D": "image-to-3d",
    "T2A": "text-to-audio", "A2A": "audio-to-audio",
}

# THE PREFERENCES FILE BELONGS TO environment_config, which declares it and reads it in half a
# dozen places. The engine had grown its own private read-merge-write against a file it does not
# own; these three are that module's now, and these lines are all that is left here.
_get_ui_pref = _env_cfg.get_ui_pref
_set_ui_pref = _env_cfg.set_ui_pref
_clear_ui_pref = _env_cfg.clear_ui_pref




# All runtime artifacts (videos, logs) live under a single gitignored root —
# ./test-results/ — instead of scattering run_videos/, console_*.txt, etc.
# across the project root. run_videos/ once grew to 5.2GB unnoticed because
# every session's full recording was kept forever.
_ARTIFACTS_DIR = _env_cfg.ARTIFACTS_DIR       # one name, shared with the watcher, the ledger and the server (B48)
_VIDEO_DIR     = _os.path.join(_ARTIFACTS_DIR, "videos")
_os.makedirs(_VIDEO_DIR, exist_ok=True)


# ---------------------------------------------------------------------------
# SUBMISSION LEDGER  →  oa_ledger.py
#
# The WRITER moved out, because two callers with nothing else in common both need it: this
# engine, and the window/tray code that records when a browser window is hidden. With the
# writer in here, that window code would have had to import this file back — the circular
# import tests/test_binding_cohesion.py refuses, and refuses for a good reason. A leaf module
# both can depend on breaks the cycle and costs nothing.
#
# What STAYS here is everything that reads which model is running or which phase this is:
# _ledger_press and _ledger_queue_scan below. Those globals must not be split from the code
# that sets them — see oa_ledger.py's own note.
from oa_ledger import _ledger, _ledger_path
# The current model, as an object that is NEVER reassigned — see oa_current_model.
# Imported by identity, so every file that holds RUN sees every field change.
from oa_current_model import RUN
# Which HALF of the run this process is — also an object, also never reassigned.
from oa_phase import PHASE
import oa_timing as _timing








# Retention policy: keep at most this many recent session videos. Applied at
# startup (in main) so a crashed run's video still survives for debugging.
_VIDEO_KEEP_LAST = 10


def _prune_old_videos():
    """Delete all but the newest _VIDEO_KEEP_LAST files in the video dir."""
    try:
        files = sorted(
            (_os.path.join(_VIDEO_DIR, f) for f in _os.listdir(_VIDEO_DIR)
             if _os.path.isfile(_os.path.join(_VIDEO_DIR, f))),
            key=_os.path.getmtime, reverse=True,
        )
        for old in files[_VIDEO_KEEP_LAST:]:
            try:
                _os.remove(old)
            except OSError:
                pass
        if len(files) > _VIDEO_KEEP_LAST:
            print(f"  Pruned {len(files) - _VIDEO_KEEP_LAST} old session video(s) from {_VIDEO_DIR}")
    except OSError:
        pass

# ─────────────────────────────────────────────
# CHOOSING A FILE TO UPLOAD  →  oa_media_pools.py
# ─────────────────────────────────────────────
# The curated pools and the rules for picking from them, plus the ffmpeg trimming and
# format conversion that makes a chosen file acceptable to a particular model.
from oa_media_pools import (
    _AUDIO_EXTS, _INPUT_MEDIA_MIN_SECONDS, _TRIMMED_DIR, _VIDEO_EXTS, _allowed_exts_for, _media_fitting_duration, _model_needs_speech_video, _pick_local_media, _writable_format,
)
# Subtitle/caption family (caption, subtitle(s), transcribe/transcription,
# closed-caption, and the .srt/.vtt/.sdh subtitle formats): these models
# transcribe SPOKEN audio in the video into on-screen text, so they need a clip
# that actually contains speech — media_upload/videos_speech/ — not the silent
# b-roll a random pick from the general pool usually is (confirmed live:
# "Workflow Utilities (Auto-subtitle)" rejected every general-pool video).
# Deliberately NOT matching bare "avatar" — AI Avatar tools mostly need a
# clear FACE in a still image (a different, unrelated failure mode: "couldn't
# detect a face"/"couldn't identify the main subject"), not a pre-existing
# video with speech in it. Conflating the two would misdirect them to the
# speech pool for no benefit.


# ─────────────────────────────────────────────
# WHAT WE KNOW ABOUT A MODEL  →  oa_model_knowledge.py
# ─────────────────────────────────────────────
# Schemas, numeric constraints, character limits, upload-clip durations, costs, and the
# face/voice/music detection built from the site's own field descriptions. None of it
# touches a page — it reads files and parses what the site says about itself.
#
# This is where the LAST of the engine's run-varying module globals lived. They could not
# move until the current-model state became an object, because `global` binds per module:
# a reader left behind here would have silently read a stale cache. Cache and readers now
# live together, which is the rule the binding gate enforces.
from oa_model_knowledge import (
    load_model_costs, _load_model_requirements, _build_constraint_sets, _learned_constraints_path, _media_duration, _merge_schema_numeric_constraints, _model_speaks_its_text, _start_schema_prefetch,
)





















































# ─────────────────────────────────────────────
# WINDOWS WINDOW / TRAY MANAGEMENT  →  oa_windows.py
# ─────────────────────────────────────────────
# Nine hundred lines of win32 that have nothing to do with driving a web form: finding which
# Chrome window is ours rather than the user's own, sending it to the tray without leaving a
# taskbar button, dragging a window back on screen, holding the login prompt up until the
# login is cached, and placing the automation on the left half of the primary monitor.
#
# It moved as ONE piece deliberately. Three bits of state belong to it — the handle of the
# window last hidden, whether a login is being waited for, and the off-screen X — and every
# reader of all three is in that file. Splitting a writer from a reader across files is the
# silent bug tests/test_binding_cohesion.py exists to prevent: `global` binds per module, so
# the two halves would be different variables, both working, one stale.
#
# TRAY_MINIMIZE_FLAG moved with them for the same reason, and is re-exported here so
# discover_models.py and sync_popular_favorites.py, which read
# otoy_automation.TRAY_MINIMIZE_FLAG, keep working untouched.
from oa_windows import (
    _force_close_browser, _mark_browser_profile_clean, _no_throttle_args,
    TRAY_MINIMIZE_FLAG,
    _apply_window_position, _ensure_browser_icon_branded, _login_wait_finished,
    _offscreen_args, _remember_tray_hidden, _surface_for_login, _wait_for_profile_free,
    _watch_tray_minimize, _win_find_automation_hwnd,
    _win_set_tray_hidden,
)




# ─────────────────────────────────────────────
# STYLE OPTIONS + PROMPT BANK  →  oa_text_banks.py
# ─────────────────────────────────────────────
# The prose the automation types lives in its own file now. 618 lines of prompts and phrase
# banks sat between the login code and the field-filling code, and every search through this
# file scrolled past all of it. Nothing there knows anything about a run — no state, no
# functions — so it was the one part that could be lifted out with no risk of the binding
# problem tests/test_binding_cohesion.py exists to catch.
#
# Imported by NAME rather than with a wildcard, so what the engine actually uses can be read
# here, and so a name that stops being used shows up as an unused import instead of hiding.
# These re-export from this module, so anything already reading otoy_automation.STYLES (the
# scanners do) is unaffected.
from oa_text_banks import (
    _SPEECH_PHRASES, _SINGABLE_PHRASES,
)

# (The current model's five fields live on RUN — see oa_current_model.py, which carries
#  the documentation that used to be here. They were module globals, which is what made
#  every function that reads them unmovable: `global` binds per MODULE, so a reader in a
#  new file would have silently held a stale copy. An attribute cannot do that.)

                             # ACCEPTED (model succeeded) for a secondary text field on
                             # a prior run; reused first next time. "" (blank) is a valid
                             # learned value (e.g. Style Id works empty). Loaded by
                             # load_hints from each hint's text_field_values.

# ─────────────────────────────────────────────
# LOAD MODELS FROM CONFIG
# ─────────────────────────────────────────────
# (Which half of the run this process IS — the edit-test flag and the --queue-file override —
#  lives on PHASE now, see oa_phase.py, which carries the documentation that was here.
#
#  These two were the worst of the module globals, not merely unmovable. They were assigned
#  inside `if __name__ == "__main__":`, so anything importing this file in the same process
#  got a SECOND module object where that block never ran and both read False forever — and
#  between them they decide whether a run reports to Slack at all and whether it uses the
#  user's queue or the scheduler's list. On an object in a leaf module there is exactly one
#  PHASE however many module objects exist.)

# (RUN.step — which step of our own sequence is running, stamped by the submit recorder onto
#  each generation request. Its initial value is set in oa_current_model's reset_for_run;
#  assigning it here as well would be a second source of truth for the same field.)

# (The double-charge guard's two timestamps live on RUN now — see oa_current_model. They were
#  the most fragile binding in this file: written by a Playwright network callback, read two
#  thousand lines away, and a `global` inside a nested function. An attribute cannot bind in
#  the wrong module.)


def _site_submitted_before_create():
    """True when the site started a generation for THIS model before we pressed anything.

    Extracted so the double-charge guard can actually be TESTED. Its only coverage set the two
    module attributes and then evaluated this comparison in the test body — so it would have
    passed identically with the guard deleted outright. That is the most fragile binding in
    the file (written by a Playwright network callback, read two thousand lines away), and it
    had no real test at all.

    The expression is unchanged.
    """
    return RUN.last_observed_submit_at > RUN.work_started_at > 0


# ─────────────────────────────────────────────
# SETTING ONE CONTROL  →  oa_widgets.py
# ─────────────────────────────────────────────
# Buttons, the prompt box, styles, sliders, dropdowns and button groups. This site builds its
# controls from divs rather than real form elements, so each of these carries the specific
# workaround that made a fake widget behave like a real one.
from oa_selfheal import (
    _ensure_main_prompt_not_blank, _learn_constraint_from_error,
    _reactive_self_heal,
)
from oa_widgets import (
    _set_radix_slider, fill_prompt, refresh_prompt_pool,
)





# ─────────────────────────────────────────────
# PER-MODEL RECIPES  →  oa_profiles.py
# ─────────────────────────────────────────────
# The 34 models whose form does something the generic path gets wrong. A handler is only
# added when the generic path has been SHOWN to fail on that model.
from oa_profiles import (
    _SPOKEN_MIN_CHARS, _snap_to_step, _speech_fill_text, fill_missing_required_groups, profile_birefnet_v2, profile_bria_bg_remove, profile_csm_1b, profile_elevenlabs_eleven_v3, profile_flux_2_pro, profile_flux_dev, profile_flux_lora_edit, profile_flux_lora_i2i, profile_flux_lora_multiple_angles, profile_flux_lora_t2i, profile_flux_pro_kontext, profile_flux_pro_v11, profile_flux_pro_v11_ultra, profile_flux_schnell, profile_generic, profile_gpt_image_2, profile_gpt_image_2_edit, profile_hunyuan3d_multiview, profile_hyper3d_rodin, profile_kling_image_v3, profile_kling_v25_turbo, profile_kling_v26_pro, profile_kling_v3, profile_nano_banana, profile_nano_banana_2, profile_nano_banana_pro, profile_nano_banana_pro_2_edit, profile_qwen_image_v2, profile_seedance_2, profile_seedream_v45_edit, profile_seedvr_upscale, profile_wan_v2v, profile_xai_grok, profile_z_image_turbo,
)

# ─────────────────────────────────────────────
# MODEL HINTS — learned per-model fixes across runs
# ─────────────────────────────────────────────












# ─────────────────────────────────────────────
# DELAYED-FAILURE TRACKING
# ─────────────────────────────────────────────
# run_model()'s own success check only watches ~40-80s after clicking Create
# for a "generating" signal — real generation for some models takes minutes,
# and the server can still reject the job long after we've moved on to the
# next model. Without this, a job that fails 10 minutes in is silently
# recorded as a success forever. These two files let a background watcher
# (see watch_pending_confirmations) revisit /history for the REAL final
# outcome without blocking the main per-model loop.



def add_pending_confirmation(name, category, submitted_at, phase="main", search_name=None):
    # phase="edit" marks a Phase-2 edit-test submission, so the shared
    # watcher below knows to resolve it against dashboard.edit_results
    # instead of dashboard.results. One shared watcher/file for both phases
    # — see _check_pending_confirmations_once — rather than a parallel
    # system, since /history row-matching is already shared infrastructure.
    #
    # `category` (the model's url_path with the leading slash stripped, e.g.
    # "image-to-video") is required alongside `name` for matching — several
    # catalog entries share one literal site-side model name across input-type
    # variants (e.g. "XAI - Grok Imagine (Edit)" for both its I2I and I2V
    # forms; our own catalog disambiguates with a "[I2V]" suffix that never
    # appears in Usage History's Model Name column at all). Category is the
    # only thing that actually distinguishes them there.
    #
    # `started_confirmed` tracks whether Usage History has ever shown ANY row
    # for this submission yet (Generating or resolved) — confirmed live that
    # a model can click Create, show no error, and still never create a real
    # generation at all (ElevenLabs - Eleven v3, phantom "success_pending"
    # with nothing behind it). The watcher now requires real Usage History
    # evidence before ever reporting a start as confirmed.
    items = load_pending_confirmations()
    # Dedup: a fresh submission of this model SUPERSEDES any still-pending entry
    # for the same (name, phase). Without this, rapid re-submits of a model that
    # never registers pile up multiple entries that all time out on the same
    # cycle (seen live: 3 identical "never appeared" fails at one timestamp),
    # each spawning its own retry → a re-submission storm.
    items = [it for it in items if not (it.get("name") == name and it.get("phase", "main") == phase)]
    items.append({
        "name": name, "category": category, "submitted_at": submitted_at,
        "attempts": 1, "phase": phase, "started_confirmed": False,
        # THE CHOICES THIS SUBMISSION CARRIED, recorded HERE rather than read when the
        # failure comes back — and the distinction is the whole point.
        #
        # The watcher confirms a job minutes later, by which time the current model is a
        # different one, so reading the live record at that moment would attribute this
        # model's rejection to another model's settings. Written at submit, travelling with
        # the submission, read when it fails.
        #
        # What it buys: "The feature you're trying to use isn't supported yet" is a sentence
        # nobody can act on, and Kling Video v1 [Standard] Effects and v1.5 [Pro] Effects
        # spent three attempts each on it while v1.6 — offering the identical eight effects —
        # succeeded. The answer was always which of the eight, and neither end could name it.
        "enum_choices": dict(RUN.enum_choices or {}),
        # WHERE ITS UPLOADS CAME FROM, for the same reason and by the same route: the force-local
        # latch is judged when the failure comes back, minutes later, when the live record
        # belongs to another model. (A17)
        "upload_sources": dict(RUN.upload_sources or {}),
        # The EXACT name the site's Usage History shows for this model
        # (its platform_name). Our `name` may carry a "[TYPE]" disambiguation
        # suffix (e.g. "Kling Image v3 [I2I]") that NEVER appears in the
        # history's Model Name column — so searching/matching history by
        # `name` finds nothing, leaving the job stuck "generating" and then
        # falsely retried. The watcher searches + matches on this instead;
        # category + timestamp disambiguate variants that share one site name.
        "search_name": search_name or name,
    })
    save_pending_confirmations(items)








async def _read_credits_required(page):
    """Read the model form's 'CREDITS REQUIRED: N' cost label (the ESTIMATE for
    the currently-filled form), as an int. None if the label isn't present.

    TIGHT by construction (fixed after a live false-read): FLUX.1 Kontext [Pro]
    once returned 1000 instead of the true 6 — the old version allowed elements
    with up to 3 children, which matched a wrapping container whose combined
    text mashed together the Prompt box's "148 / 1000" character counter WITH
    "CREDITS REQUIRED: 6", and the parser grabbed the first digit run it found
    (1000) rather than the real cost (6). Now: (a) only LEAF elements (zero
    children) are considered, so a multi-number wrapping container can never
    match, and (b) the number is extracted ONLY from immediately after the
    literal "required", not from anywhere else in the matched text.

    SETTLES before trusting the value: a live diagnostic caught the label
    reading 5 immediately after navigation/selection, then settling to the
    true 6 about a second later (the site itself hadn't finished computing the
    cost yet). So this reads twice, ~350ms apart, and trusts the SECOND read —
    giving the site a moment to finish before we cache anything."""
    async def _once():
        try:
            txt = await page.evaluate(with_slot_stop(r"""() => {
                VIS_DECL
                for (const el of document.querySelectorAll('span,div,p,button,label,small')) {
                    if (!vis(el) || el.children.length !== 0) continue;
                    const t = (el.textContent || '').trim();
                    if (/credits?\s*required/i.test(t) && /\d/.test(t)) return t;
                }
                return null;
            }"""))
            if not txt:
                return None
            import re as _re
            m = _re.search(r'required\s*:?\s*([\d][\d,]*)', txt, _re.I)
            return _parse_credits(m.group(1)) if m else None
        except Exception:
            return None

    first = await _once()
    await page.wait_for_timeout(350)
    second = await _once()
    return second if second is not None else first







async def refresh_balance_only(page):
    """Read the current balance from an already-loaded, signed-in page and
    persist it — safe to call any time (sync, environment switch), not just
    during a real automation run. Best-effort: silently no-ops on failure,
    since this is a nice-to-have freshness bump, not something that should
    ever break the caller's own flow."""
    try:
        bal = await _read_credit_balance(page)
        if bal is not None:
            _update_run_log_balance(bal, _env_cfg.get_active_environment_key())
    except Exception:
        pass

# ─────────────────────────────────────────────
# CANCEL  →  oa_cancel.py
# ─────────────────────────────────────────────
# The stop flag, the checks, and RunCancelled. Twenty-six lines, moved out because EVERYTHING
# depends on them — they were the single reason several large self-contained parts of this
# file could not be lifted, each reaching back for this and nothing else.
from oa_cancel import RunCancelled, _STOP_FLAG, _clear_stop_flag, _raise_if_cancelled, _stop_requested, the_run_was_cancelled




def _get_model_timeout(model, hints=None):
    name = model.get('name', '')
    model_type = model.get('type', 'T2I')
    # Learned override takes priority (escalated after a previous timeout)
    if hints:
        override = (hints.get(name) or {}).get('timeout_override')
        if override:
            return override
    # LoRA models are slow on the server (~100s generation time)
    if 'LoRA' in name:
        return 180
    # Video models take longer by nature; V2V also processes existing video
    if model_type in ('T2V', 'I2V', 'V2V'):
        return 180
    # Audio and 3D models can take up to 80s to confirm; add headroom above the poll window
    if model_type in ('T2A', 'A2A', 'I23D'):
        return 210
    return 120





# ─────────────────────────────────────────────
# MODEL AUTOMATION PROFILES
# ─────────────────────────────────────────────





# Hard-code profile keys for specific model names so we don't depend on
# models_discovered.json having the profile field set correctly.
# Profile assignments are now canonical in models_discovered.json (set by
# profile_classifier.py during discovery and batch migration).  This dict
# is a small manual-override layer for the rare cases where the classifier
# produces the wrong result for a specific model name.  Leave empty unless
# a specific model needs a hard override.
_MODEL_NAME_PROFILE_OVERRIDE: dict[str, str] = {
    # FLUX [Dev] Redux is I2I but inherits the T2I 'flux_dev' profile key —
    # route it through generic so multi-slot upload logic applies.
    "FLUX [Dev] Redux": "generic",
    # Multi-image / multi-view 3D models. Their "Image Files" (plural) or
    # "Front Image File" required field is a multi-perspective dropzone, but the
    # single-image hyper3d_rodin profile only knows the label "INPUT IMAGE FILE",
    # so it never matched and fell through to the random platform picker. Route
    # them through hunyuan3d_multiview, which discovers the slot(s) dynamically
    # and feeds them the front/back/left/right dragon reference set.
    # (Verified via models_discovered.json field intel — each has image slots.)
    "Meshy v5 (Multi)":               "hunyuan3d_multiview",
    "Meshy v6 (Multi Image)":         "hunyuan3d_multiview",
    "Meshy v6 (Multi Image) Preview": "hunyuan3d_multiview",
    "Tripo3d h3.1 (Multi-view)":      "hunyuan3d_multiview",
    "Tripo3d v2.5 (Multiview to 3d)": "hunyuan3d_multiview",
    "ReconViaGen v0.5":               "hunyuan3d_multiview",
    # Hunyuan3d V3 has front + LEFT/RIGHT/BACK VIEW slots (proven live by
    # "We couldn't access the left view image from the provided URL"), but the
    # name-based classifier sent it to the SINGLE-image hyper3d_rodin profile,
    # which fills only the main slot — leaving the view slots for the generic
    # sweep to drop a URL into, which the dev backend can't fetch. Route it to
    # multiview so each view slot gets a distinct LOCAL angle image (never a URL).
    # NOTE: exact-name match, so "Hunyuan3d V3 (Sketch-to-3d)" (needs line-art,
    # not the photo reference set) stays on hyper3d_rodin as before.
    "Hunyuan3d V3":                   "hunyuan3d_multiview",
    # The other multi-view 3D models the catalog scan flagged (directional view
    # slots or an "Image Files" dropzone) but that were still on the single-image
    # profile. Added explicitly per user request for an immediate fix without a
    # full "Update All Models" re-scan. (The run-time apply_multiview_upgrade
    # check already routes these from their scanned labels — this list is the
    # belt-and-suspenders version so it's visible and certain.)
    "Hunyuan-3d v3.1 [Pro] Image":    "hunyuan3d_multiview",
    "Hunyuan-3d v3.1 [Rapid] Image":  "hunyuan3d_multiview",
    "Hunyuan3d v2":                   "hunyuan3d_multiview",
    "Hyper3d - Rodin v2.5":           "hunyuan3d_multiview",
    "Hyper3d - Rodin v2.5 (Fast)":    "hunyuan3d_multiview",
    "Trellis (Multi)":                "hunyuan3d_multiview",
    # ElevenLabs Eleven v3 uses a DialogueBlock UI — generic fill_prompt
    # targets the wrong textarea and never populates the required 'Inputs' field.
    "ElevenLabs - Eleven v3": "elevenlabs_eleven_v3",
}





# ══════════════════════════════════════════════════════════════════════════
# CONSTRAINT-LEARNING LAYER
# ══════════════════════════════════════════════════════════════════════════
# The goal (per the "any failure should be impossible" directive): never submit
# a numeric field with a value the server will reject, and never fail the same
# way twice.
#
# Two halves, sharing one parser:
#   • PROACTIVE — before every Create, clamp each number input / slider whose
#     label matches a KNOWN limit. Known limits come from two sources merged:
#       1. help-tooltip text captured during discovery (e.g. Cosmos Predict's
#          "Number of Frames … Must be between 9 and 93") — ~hundreds of fields.
#       2. limits LEARNED from past errors (learned_constraints.json).
#   • REACTIVE — when a submit is rejected with a descriptive validation error
#     (e.g. Chrono's "must be 12 or less"), parse the field + limit out of the
#     error text and PERSIST it, so the proactive pass applies it from then on.
#     The dynamic queue re-runs models, so a learned model self-corrects.
#
# Escalation order the user asked for is honoured: page data (tooltips) first,
# then errors, both automated here; only genuinely un-parseable failures fall
# through to a human.




















# ─────────────────────────────────────────────
# TEXT BOXES THAT ARE NOT THE PROMPT  →  oa_text_fields.py
# ─────────────────────────────────────────────
# Style ids, labels, negative prompts, and the awkward one: text a model reads ALOUD, whose
# length has to cover the video being generated rather than being picked.
from oa_text_fields import (
    _apply_smart_text_values, _pad_if_spoken_aloud, _promote_main_prompt, _verify_spoken_text_before_create,
)


# ─────────────────────────────────────────────
# FILLING FROM WHAT WE KNOW  →  oa_form_prefill.py
# ─────────────────────────────────────────────
# Pulling every number into the range the site says it accepts, and filling the fields the
# schema marks required — both BEFORE Create, because both are knowable in advance.
from oa_form_prefill import (
    _enforce_published_field_rules, _apply_constraints_before_create, _apply_text_limits_before_create, _describe_empty_required_on_page, _describe_unfilled_required, _enforce_schema_enum_selection, _ensure_prompt_and_required_filled, _ensure_schema_fields, _fill_required_from_schema_defaults, media_urls_must_match_their_fields)
from oa_form_fillers import (
    _fill_avatar_preset, _fill_ffmpeg_form, _fill_mask_slots, _fill_paired_frame_images, _fill_reference_names, _open_optional_lora_group)
from oa_text_fields import (
    _sole_numeric_label,
)






                          # confirmed by hand that over-long text is simply TRUNCATED while too
                          # little text is the only thing that fails. Any model declaring a shorter
                          # maximum is still clamped to it by the numeric-constraint pass.




# ─────────────────────────────────────────────
# THE CATCH-ALL SWEEP  →  oa_randomize.py
# ─────────────────────────────────────────────
# Fills whatever controls are left after the named work is done. A sweep rather than a list,
# because there are ~1,100 models and the site adds more weekly.
from oa_randomize import (
    _randomize_remaining_elements, _speech_bank,
)











# ── Button group picker — used by profile_generic ────────────────────────────
import re as _re_btn





# Installed into the page via add_init_script (runs on every navigation). It
# makes the CREDITS pill, the ACCOUNT avatar, and the NOTIFICATIONS button
# PHYSICALLY UNCLICKABLE — a capture-phase listener swallows any click on them
# before React can react. Nothing the automation does (a stray sweep, a
# coordinate click, a mis-scanned "settings" group) can open the Purchase-
# Credits dialog or the account menu, which only ever break a run. Scoped to
# genuine clickable controls whose aria/id/class identify them as those buttons,
# so ordinary controls are unaffected. Belt to the label-based guards' braces.
_BLOCK_ACCOUNT_CLICKS_JS = r"""
(() => {
  if (window.__otoyAcctBlockInstalled) return;
  window.__otoyAcctBlockInstalled = true;
  // POSITIVE identification by ACCESSIBLE NAME ONLY (aria-label). These exact
  // phrases belong to the credits pill / account avatar / notifications button
  // and never to a form control.
  //
  // WHY NO class/id/data-testid matching (the v1 bug): the previous version also
  // matched /credit|purchase|.../ against class/id, and a PAID-model Create
  // button can legitimately carry a "purchase"-flavored class — so the guard
  // swallowed Create's own clicks and broke every paid run. Name-only matching
  // cannot make that mistake.
  const ARIA = /credits?\s*(?:available|remaining|left)|click to purchase|purchase (?:credits|more)|signed in as|sign\s*out|\bnotifications?\b|account settings|open account|account menu|your account/i;
  // HARD EXCLUSION: never neutralize the primary action or any core form
  // control, even if ARIA somehow matched — a second, independent safety net so
  // this can NEVER be what stops a Create/Generate/Submit click.
  const SAFE = /\b(create|generate|submit|confirm|continue|upload|browse|reset|sample|use selected|fit bounds|ok)\b/i;
  // AUTH controls (sign in / log in / sign up / OAuth "continue with") are a
  // SPECIAL CASE. The credits/account ARIA below also matches "Sign in to your
  // account" (via "your account"), so the guard used to swallow the user's own
  // login click during the pre-run login wait — the button "did nothing".
  // But the user explicitly wants this control BLOCKED while the automation is
  // running (clicking it pops the account/credits menu over Create — a bug that
  // took ages to fix). So auth clicks pass ONLY during the login phase, flagged
  // in localStorage (survives the OAuth navigation round-trip, unlike a window
  // var). Set to '1' while waiting for login, '0'/absent once the run starts.
  const AUTH = /\bsign\s*in\b|\blog\s*in\b|\blogin\b|\bsign\s*up\b|continue with/i;
  const authAllowed = () => { try { return localStorage.getItem('__otoyAuthAllowed') === '1'; } catch (_) { return false; } };
  const nameOf = (n) => ((n.getAttribute('aria-label') || '') + ' ' + (n.textContent || '')).trim();
  const isBlocked = (n) => {
    if (!n || !n.getAttribute) return false;
    const clickable = n.tagName === 'BUTTON' || n.tagName === 'A' || n.getAttribute('role') === 'button';
    if (!clickable) return false;
    if (SAFE.test(nameOf(n))) return false;                 // never touch a primary action
    // Auth control (sign in / log in / OAuth): let the USER click it while
    // we're waiting for login; block it once the run is going.
    if (AUTH.test(nameOf(n))) return !authAllowed();
    return ARIA.test(n.getAttribute('aria-label') || '');
  };
  const findBlocked = (start) => {
    for (let n = start; n && n !== document.body; n = n.parentElement) {
      if (isBlocked(n)) return n;
    }
    return null;
  };
  // Intercept the CLICK event only (capture phase) — enough to stop the button's
  // action, without swallowing pointerdown/mousedown/focus, which the v1 version
  // did and which can interfere with React's own pointer/drag/focus handling.
  document.addEventListener('click', (e) => {
    try {
      const b = findBlocked(e.target);
      if (b) {
        e.preventDefault(); e.stopImmediatePropagation(); e.stopPropagation();
        console.log('[otoy-guard] blocked click on account/credits control: ' +
                    (b.getAttribute('aria-label') || '').slice(0, 70));
      }
    } catch (_) {}
  }, true);
})();
"""


# THE DOUBLE-SUBMIT DEFUSAL, at the browser level, for REAL clicks.
#
# An unmarked <button> inside a <form> is type="submit", and a genuine mouse click on
# one natively submits the form. Our fill and randomize passes press form buttons with
# real coordinate clicks (aspect ratios, durations, switches, Browse, the Use-URL
# toggle) — so on models whose form is a real <form> element, one of those presses
# quietly submits the whole form, and the Create press then submits it AGAIN. That is
# the Hunyuan I2V double-submit (one human click = one job, because a human presses
# only Create), and it reproduced on demand on 2026-08-22: the moment the Use-URL
# toggle began being clicked on other models, Gemini Omni Flash started double-
# submitting in the same run, with the ledger catching both pairs.
#
# The earlier defusal patched OUR synthetic .click() calls one call-site at a time and
# could never cover coordinate clicks, which the site sees as the user's own. This
# rewrites the buttons themselves: every button inside a form becomes type="button"
# except the real Create button (data-testid="submit-for-generation-button"), watched
# continuously because the site mounts form controls as React pleases. The site's own
# handlers are unaffected — its buttons act through onClick, and Create is untouched.
_DEFUSE_FORM_SUBMITS_JS = r"""
(() => {
  if (window.__otoyDefuseInstalled) return;
  window.__otoyDefuseInstalled = true;
  const CREATE = 'submit-for-generation-button';
  const defuse = () => {
    for (const b of document.querySelectorAll('form button:not([data-otoy-defused])')) {
      b.setAttribute('data-otoy-defused', '1');
      if (b.getAttribute('data-testid') === CREATE) continue;
      const t = (b.getAttribute('type') || 'submit').toLowerCase();
      if (t === 'submit') b.type = 'button';
    }
  };
  new MutationObserver(defuse).observe(document.documentElement,
                                       {childList: true, subtree: true});
  if (document.readyState !== 'loading') defuse();
  else addEventListener('DOMContentLoaded', defuse);

  // THE WIRE TRACER. Two generations, one press, the extra job ~3s BEFORE the press,
  // fired during the LOCAL fill path (Hunyuan 2026-08-22 12:38, Gemini 19:07, Luma
  // 19:11) — through a transport the Playwright request recorder never sees and with
  // no form-submit event (the guard above logged nothing). Whatever the channel, it
  // starts as one of these three calls, and a stack trace at that instant names the
  // site handler — and therefore the exact control our fill touched. Console lines
  // are forwarded into the run log, so the next occurrence identifies itself.
  const trace = (kind, url) => {
    try {
      if (!/generat|queue\/job|inference|submit/i.test(String(url))) return;
      if (/estimate|price|validate|telemetry|analytics/i.test(String(url))) return;
      const stk = (new Error().stack || '').split('
').slice(2, 7).join(' | ');
      console.log('[OTOY-WIRE] ' + kind + ' -> ' + String(url).slice(0, 120)
                  + ' :: ' + stk.slice(0, 500));
    } catch (e) {}
  };
  const _fetch = window.fetch;
  window.fetch = function(u, o) { trace('fetch' + (o && o.method ? ':' + o.method : ''), (u && u.url) || u); return _fetch.apply(this, arguments); };
  const _open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function(m, u) { trace('xhr:' + m, u); return _open.apply(this, arguments); };
  if (navigator.sendBeacon) {
    const _beacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = function(u, d) { trace('beacon', u); return _beacon(u, d); };
  }

  // BELT OVER THE REWRITE: block any form submission that Create did not initiate.
  // Hunyuan I2V run 3 (2026-08-22 12:38): job #1's id decodes to the moment the crop
  // modal's OK was clicked, 8.5s before the single Create press that made job #2 —
  // so something in that handler submits the form through a path the type rewrite
  // above cannot reach (its transport is also invisible to the request recorder).
  // click_create stamps __otoyCreateWindow just before pressing; inside that window,
  // or with the real Create button as the submitter, submission passes untouched.
  // Everything else is cancelled and NAMED on the console, which the run forwards
  // into its own log — so the next occurrence identifies itself.
  document.addEventListener('submit', ev => {
    const within = window.__otoyCreateWindow
                   && (Date.now() - window.__otoyCreateWindow) < 15000;
    const sub = ev.submitter;
    const isCreate = sub && sub.getAttribute
                     && sub.getAttribute('data-testid') === CREATE;
    if (isCreate || within) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    console.log('[OTOY-GUARD] blocked a form submission Create did not initiate — submitter: '
                + (sub ? (sub.outerHTML || '').slice(0, 140) : '(none)'));
  }, true);
})();
"""


















# WHICH PROFILE HANDLES WHICH MODEL — a lookup table, not logic.
#
# AT MODULE LEVEL because it is data. Built inside run_profile it was reconstructed from
# scratch for every model in the queue: sixty-odd dictionary entries per generation, for a
# mapping that cannot change while the process is running. Every name in it comes from
# oa_profiles, imported far above, so it resolves at import rather than on first use.
#
# A model with no entry here is not an error — it goes to the generic profile, which is what
# covers the roughly eleven hundred models nobody has written a special case for.

_PROFILE_HANDLERS = {
    'nano_banana_2':         profile_nano_banana_2,
    'nano_banana_pro_2_edit': profile_nano_banana_pro_2_edit,
    'gpt_image_2':           profile_gpt_image_2,
    'gpt_image_2_edit':      profile_gpt_image_2_edit,
    'nano_banana_pro':       profile_nano_banana_pro,
    'flux_schnell':          profile_flux_schnell,
    'flux_dev':              profile_flux_dev,
    'kling_v3':              profile_kling_v3,
    'nano_banana':           profile_nano_banana,
    'seedance_2':            profile_seedance_2,
    'seedream_v45_edit':     profile_seedream_v45_edit,
    'flux_2_pro':            profile_flux_2_pro,
    'flux_pro_v11':          profile_flux_pro_v11,
    'flux_pro_kontext':      profile_flux_pro_kontext,
    'kling_v25_turbo':       profile_kling_v25_turbo,
    'seedvr_upscale':        profile_seedvr_upscale,
    'flux_lora_t2i':         profile_flux_lora_t2i,
    'flux_lora_edit':        profile_flux_lora_edit,
    'flux_lora_i2i':         profile_flux_lora_i2i,
    'flux_lora_multiple_angles': profile_flux_lora_multiple_angles,
    'flux_pro_v11_ultra':    profile_flux_pro_v11_ultra,
    'birefnet_v2':           profile_birefnet_v2,
    'xai_grok':              profile_xai_grok,
    'bria_bg_remove':        profile_bria_bg_remove,
    'kling_v26_pro':         profile_kling_v26_pro,
    'hunyuan3d_multiview':   profile_hunyuan3d_multiview,
    'hyper3d_rodin':         profile_hyper3d_rodin,
    'csm_1b':                profile_csm_1b,
    'wan_v2v':               profile_wan_v2v,
    'elevenlabs_eleven_v3':  profile_elevenlabs_eleven_v3,
    'qwen_image_v2':         profile_qwen_image_v2,
    'kling_image_v3':        profile_kling_image_v3,
    'z_image_turbo':         profile_z_image_turbo,
}


# ─────────────────────────────────────────────────────────────────────────────────────────────
# WHICH STEP OF A FILL IS SLOW — because the engine could not say, and I spent an afternoon
# guessing at it.
#
# The stage timer reports `fill` as ONE number. On a run of audio models it read 46 to 91 seconds
# a model, while the SAME fill run on its own took 11.5 — headless or headed, on a machine with
# eighty gigabytes free. Six candidates were eliminated by measurement (the duration cache, the
# upload drain, the schema fetch, the form's size, the Sample button, the media pick) and none of
# them was it.
#
# Reading gaps between log lines does not answer it either: the watcher and the result-processing
# print from their own tasks, so a gap before a line says nothing about what came before it. That
# mistake was made twice in one afternoon.
#
# So each step of the fill says its own name when it takes real time. QUIET BY DEFAULT — nothing
# is printed under the threshold, so an ordinary run reads exactly as it did before, and a slow
# one names the step instead of leaving it to be inferred.
_SLOW_STEP_S = 3.0


async def _timed(label, fn, *args, **kwargs):
    """Run a fill step, and say so if it was slow. Never changes what the step does.

    TAKES THE FUNCTION, not a coroutine already built. Handing over `foo(page)` creates a
    coroutine at the call site, and a call whose result is a coroutine is indistinguishable from
    one that was discarded — which is exactly what the awaited-coroutine gate exists to catch,
    and it caught this in twenty-eight places.
    """
    _t0 = time.monotonic()
    try:
        return await fn(*args, **kwargs)
    finally:
        _dt = time.monotonic() - _t0
        if _dt >= _SLOW_STEP_S:
            print(f"    [slow] {label}: {_dt:.1f}s")


async def run_profile(page, profile, model_type, model_name, dashboard, settings=None, platform_name=None):
    """Dispatch to the correct profile handler.

    To add a new model: just add it to models_config.csv with active=YES and the correct
    name/url_path/type. Set profile=generic and it will run style+prompt+(image if needed)
    automatically — no code changes required.
    """
    _raise_if_cancelled()   # abort before starting the (long) fill if Cancel was clicked
    # ── Step 0: universal pre-clear ───────────────────────────────────────────
    # The model has just been selected. Models that share a route keep the previous
    # model's uploaded file in their upload slots (React state is not reset on model
    # switch). First fire the site's own Reset button (restores every field to its
    # DEFAULT — keeps the model, may grey out Create for models with required
    # fields, which our fill below re-enables). This is the site's clean-slate and
    # catches leftovers the coordinate-based clear can miss. Then still run
    # clear_all_file_fields as a belt-and-suspenders for any file slot Reset didn't
    # clear. Flow: open model → RESET → clear stray files → detect required → populate.
    # RESET IS REQUIRED FOR AUDIO TOO: on models like ElevenLabs Dubbing the
    # site's Reset is what POPULATES the correct text defaults (Target Lang "es"
    # / Source Lang "en") — it does not blank them. The earlier audio-field
    # breakage was a TIMING bug, not the reset: our secondary-field fill could
    # run before those defaults finished landing, see empty boxes, and overwrite
    # them with prompt text. The fix lives in fill_secondary_textareas (settle
    # wait so the defaults are present, then skip any already-populated field) —
    # NOT skipping the reset.
    # Attach the in-flight-upload counter now (idempotent per page) so every
    # file upload during this fill — via ANY of the 8+ upload paths — is
    # tracked, and _wait_uploads_idle can drain them all before Create.
    _ensure_upload_tracker(page)
    await _timed('reset_form', reset_form, page)
    await _timed('clear_all_file_fields', clear_all_file_fields, page)
    # A GROUP THE FORM KEEPS CLOSED HAS NO SLOT TO FILL. Nano Banana Lite (Edit) and Minimax
    # H3 (Reference) hide their only image slot behind an optional "Image Files" group. The
    # opener further down ran AFTER the handler had looked for a slot, found none, and given
    # the image up — three attempts on 2026-10-02, "At least one image URL is required" each
    # time, the group opened a step too late every time. Asked here first, so the slot exists
    # before anything looks for it; the later call stays for groups a profile reveals, and
    # both are idempotent (a group with an item, or marked neither Required nor media on a
    # form with no slot, is left alone).
    await _timed('fill_missing_required_groups', fill_missing_required_groups, page)
    # Fill any "First Frame"/"Last Frame" file-upload slots FIRST, before any
    # profile handler's own file-filling logic runs — otherwise a generic
    # fallback fills these slots with a random pool image first and this then
    # has to immediately re-upload over it (harmless but a wasted upload).
    await _timed('_fill_paired_frame_images', _fill_paired_frame_images, page)
    # Same reasoning for Virtual Try-on's Garment/Human Image upload slots.
    await _timed('_fill_tryon_upload_images', _fill_tryon_upload_images, page)
    handlers = _PROFILE_HANDLERS
    # Profiles that use Playwright native fill() must run AFTER _randomize_remaining_elements,
    # because setVal synthetic events in that sweep could overwrite controlled-form values.
    POST_RANDOM_PROFILES = frozenset(['csm_1b'])

    # DRIFT INSTRUMENTATION: the user observed a model (Cosmos) that was
    # selected correctly, then flipped to the page default (VEED) "right at the
    # very end". Log the selected model after each fill stage so the log pins
    # down exactly which step switches it. Cheap (one DOM read per stage).
    # Asked with the SITE's name for this model, never our catalog name — the comparison is
    # exact now, and the site does not render our '[T2V]' suffix, so asking with model_name
    # would report drift on every suffixed model in the catalog.
    _site_name = platform_name or model_name

    async def _drift_check(stage):
        if not await _selected_model_matches(page, _site_name):
            seen = await _read_selected_model_name(page)
            print(f"  ⚠️  MODEL DRIFT after {stage}: expected '{_site_name}', page now shows '{seen}'")

    await _drift_check("select (pre-fill)")

    handler = handlers.get(profile)
    if handler and profile not in POST_RANDOM_PROFILES:
        await _timed('handler', handler, page)
    elif not handler:
        await _timed('profile_generic', profile_generic, page, model_type, settings=settings, model_name=model_name)
    await _drift_check("profile fill")

    # ARCHITECTURAL FIX: a required repeatable group (e.g. FLUX '(LoRA)' models'
    # "LoRAs", FFMpeg "Images") renders as just an "Add another X" button with no
    # item until clicked once — nothing downstream can fill a field that isn't in
    # the DOM yet. profile_generic already opens these (it calls this internally),
    # but DEDICATED profiles bypassed it, so their required groups never opened
    # (root cause of FLUX.2 [klein] (LoRA) never queueing). Call it here in the
    # shared path so BOTH generic and dedicated profiles get the group opened
    # before the sweep/schema passes fill it. Idempotent (only adds when zero
    # items + marked Required), so the extra call on generic models is a no-op.
    await _timed('fill_missing_required_groups', fill_missing_required_groups, page)
    # ADDITIVE: force-open FLUX.2 [klein]'s OPTIONAL "Loras" group (not marked
    # Required, so the line above skips it) so the "(LoRA)" variant actually uses
    # a LoRA. Klein-scoped; the sweep below fills the revealed URL. See
    # _open_optional_lora_group.
    await _timed('_open_optional_lora_group', _open_optional_lora_group, page)
    # After every profile, sweep for any remaining unfilled interactive elements.
    # This catches controls the specific profile handler didn't explicitly set,
    # and ensures the Create button is never blocked by an empty required field.
    with _timing.stage('sweep'):
        await _timed('_randomize_remaining_elements', _randomize_remaining_elements, page)
    await _drift_check("randomize sweep")

    # ADDITIVE: give each reference image a UNIQUE name (ref1/ref2/…). Must run
    # after the generic sweep (which otherwise copies the placeholder "character"
    # into every ref-name field → duplicate-name rejection). No-op unless a
    # Ref-Name field is present. See _fill_reference_names.
    await _timed('_fill_reference_names', _fill_reference_names, page)
    # ADDITIVE: fill a "Mask" file slot (Sam 3 (3d Objects) etc.) with the SAME
    # image as the main image slot — the site leaves it optional but the backend
    # needs it to segment (user-confirmed fix). No-op unless a mask slot exists.
    await _timed('_fill_mask_slots', _fill_mask_slots, page)
    # ADDITIVE: set an "Avatar" preset field to its valid placeholder preset (the
    # sweep otherwise puts a phrase there → HeyGen silently rejects). No-op unless
    # an Avatar field is present. See _fill_avatar_preset.
    await _timed('_fill_avatar_preset', _fill_avatar_preset, page)
    # API-guided guarantee: every enum (choice) field this model exposes is
    # populated — the authoritative fix for "most models won't generate if any
    # dropdown/button-group is left blank" (e.g. BiRefNet's required 'Model'
    # picker). Runs LAST so it catches anything the profile + generic sweep
    # missed. See _ensure_schema_fields / the inputSchema notes above.
    await _timed('_ensure_schema_fields', _ensure_schema_fields, page, platform_name or model_name)
    # CORRECTIVE: some enum groups render with decorated button text ("Auto",
    # "Landscape16:9") that the exact-match setter above can't bind, leaving an
    # out-of-enum value (e.g. "Auto") active → "Validation failed for field
    # Aspect Ratio". Force a real allowed value (schema default) via substring
    # matching, only when the active selection isn't already valid. See
    # _enforce_schema_enum_selection.
    await _timed('_enforce_schema_enum_selection', _enforce_schema_enum_selection, page, platform_name or model_name)
    # AFTER the enum pass and after the random sweep, deliberately: this exists to UNDO an
    # illegal combination the sweep just created, so it has to run once everything else has
    # had its say. It only ever turns a switch off, and only when the site's own field
    # description names a sibling that is currently on.
    await _timed('_enforce_published_field_rules', _enforce_published_field_rules, page, platform_name or model_name)
    # Schema safety net for REQUIRED file inputs the profile missed (mis-typed
    # models like Nemotron ASR — typed T2A but needs an audio input). Guarded:
    # only fills a required slot that's still empty, so no double-uploads.
    await _timed('_ensure_schema_file_inputs', _ensure_schema_file_inputs, page, platform_name or model_name)
    # NOTE (2026-07-14): a URL-mode image fallback used to run here, but a live
    # manual test proved the DEV generation backend cannot fetch ANY external
    # image URL — pasting the model's OWN documented example URL (verified live,
    # 200 from everywhere else) still returns "couldn't access the file from the
    # URL you provided". So on dev the only working image path is a real LOCAL
    # upload to the site's own storage; a URL fallback can never succeed and
    # only turns an honest "missing value" into a misleading "couldn't access".
    # Removed. (If prod/betaprod backends CAN fetch external URLs, revisit as an
    # env-gated option — but do not re-enable it for dev.)
    # Final guarantee: any REQUIRED text/number box still empty gets a VALID
    # value (the model's own default when it has one) so Create is never left
    # disabled by an empty required field. See _fill_required_from_schema_defaults.
    await _timed('_fill_required_from_schema_defaults', _fill_required_from_schema_defaults, page, platform_name or model_name)
    # UNIVERSAL backstop: no file slot may hold a wrong-type file at submit time,
    # for ANY model/path (stale scan, dedicated profile, etc.). Replaces any
    # mismatch with a correct-type local file. See _verify_and_fix_file_types.
    await _timed('_verify_and_fix_file_types', _verify_and_fix_file_types, page)
    # FAILSAFE (does NOT replace the in-depth per-model fill above — runs only
    # AFTER it): any file slot the main logic left EMPTY gets populated with a
    # file matching THAT slot's own accepted type (image→image, video→video,
    # audio→audio). This is what fills e.g. Wan v2.6 [T2V]'s optional audio-
    # driven slot with real audio instead of leaving it blank. No-op when every
    # slot is already filled (the common case) or the model has no file input.
    await _timed('_populate_all_empty_file_slots', _populate_all_empty_file_slots, page)
    # AND THE LORA PATH, ASSERTED AGAIN AFTER THE FORM HAS SETTLED.
    #
    # The group is opened and its path filled early, and the site then rehydrates its own
    # remembered state OVER it — reset_form says as much in the same run ("the form rehydrated
    # its remembered state after the press"). Minimax H3 (Reference : LoRA) arrived at Create
    # holding 'it' in a box we had written a real URL into, with no pass attributable to the
    # change because it was the page restoring itself rather than any code here.
    #
    # Idempotent and cheap: it only writes a box that is empty or holding something that is
    # plainly not a link, so a path already correct is untouched.
    await _timed('_open_optional_lora_group', _open_optional_lora_group, page)
    # EFFECTS FAILSAFE: models with an "Effect Scene" selector (Kling '… Effects')
    # expose TWO effect-specific image slots and mark only ONE "Required", so the
    # normal single upload can leave the chosen effect's OWN slot empty → server
    # "Missing value for field Image Url". When such a control is present, fill
    # EVERY still-empty typed slot (aggressive). Gated on the Effect-Scene control
    # so single-image / mutually-exclusive-visual models are never touched. Runs
    # BEFORE the Create-truth check below so Create is then re-verified with all
    # effect images present.
    if await _has_effect_scene_control(page):
        await _timed('_populate_all_empty_file_slots', _populate_all_empty_file_slots, page, aggressive=True)
    # FFMpeg timeline models (Compose Tracks/Keyframes, Images): set valid Id/Type/
    # Duration/Frames on the nested array the generic filler can't satisfy. Runs
    # before the Create-truth check so the aggressive image-fill below then
    # populates the per-keyframe File slots. See _fill_ffmpeg_form.
    await _timed('_fill_ffmpeg_form', _fill_ffmpeg_form, page)
    # CREATE IS THE SOURCE OF TRUTH: make sure the form is actually submittable
    # (fill what's missing if not), and — like a curious human — occasionally add
    # a few optional inputs, each verified to keep Create enabled. See
    # _finalize_form_against_create.
    await _timed('_finalize_form_against_create', _finalize_form_against_create, page)
    # SAY WHAT WE ASKED FOR AND DID NOT GET, once, after the last thing that could still fill
    # it. Every one of these was already known at the moment it happened and thrown away — the
    # uploaders return "still empty" and forty-two call sites discarded it as a bare statement.
    #
    # Deliberately AFTER create-truth, because create-truth genuinely repairs most of them: a
    # missing REQUIRED input leaves Create disabled and its part A fills every empty slot. So
    # what survives to here is the real residue — an input a profile explicitly asked for, that
    # nothing managed to supply, on a form the site is nonetheless willing to submit.
    #
    # A NOTE, NOT A FAILURE. The generation is valid and will run; what is wrong is that the
    # model is about to be reported as working without the input it exists to exercise. Failing
    # it here would invent a failure the site never gave, which is the opposite of this app's
    # job.
    if RUN.media_upload_failures:
        _missing = ", ".join(sorted(set(RUN.media_upload_failures)))
        print(f"  ⚠️  submitting {RUN.platform_name!r} WITHOUT {_missing} — it was asked for "
              f"and could not be supplied, so this result does not cover that input")
    await _drift_check("schema fields")

    # Second pass for profiles whose native fill() values must not be overwritten
    if profile in POST_RANDOM_PROFILES and profile in handlers:
        await handlers[profile](page)





async def _has_effect_scene_control(page):
    """True when the form has an "Effect Scene" selector (Kling '… Effects'
    family). Those models expose TWO effect-specific image inputs — e.g.
    "Input Image Files" (hug/kiss/heart_gesture) and "Image File" (squish/
    expansion) — and WHICH slot is required depends on the chosen effect, but
    the site marks only one "Required". So the single upload can leave the
    effect's own slot empty → server "Missing value for field Image Url".
    Detecting this control gates the effects-only aggressive top-up below."""
    try:
        return bool(await page.evaluate(r"""() =>
            Array.from(document.querySelectorAll('*')).some(
                e => e.children.length === 0 && /effect\s*scene/i.test(e.textContent || ''))"""))
    except Exception:
        return False






async def reset_form(page):
    """Click the form's own 'Reset' button to clear ALL fields to default.

    The site provides a Reset (↺) at the TOP of the model form (confirmed via
    screenshot) that clears every field — prompt, images, settings — while
    KEEPING the selected model. This is the site's own clean-slate mechanism and
    is far more reliable than clearing individual file slots by coordinate, so we
    fire it right after selecting a model, before filling. It wipes any leftover
    value/file the previous model left in a shared-route form (a known cause of
    'Create stayed disabled' failures).

    Best-effort: returns True if the Reset button was found and clicked. Scoped to
    the FORM (left panel) — never the results/history panel on the right.
    Uses a real mouse click (React ignores JS .click()).
    """
    # Forget which slot held what — the form is empty now, and a stale record would
    # vouch for a file that is no longer there.
    reset_slot_record()
    try:
        coords = await page.evaluate(with_slot_stop("""() => {
            // The results/history panel is identified by its search box; exclude it.
            let resultsPanel = null;
            const rs = document.querySelector('input[placeholder*="Search prompts"]');
            if (rs) {
                let p = rs.parentElement;
                for (let i = 0; i < 10 && p && p !== document.body; i++) {
                    if (p.getBoundingClientRect().height > 400) { resultsPanel = p; break; }
                    p = p.parentElement;
                }
            }
            const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
            const btns = Array.from(document.querySelectorAll('button'))
                .filter(b => VISIBLE(b) &&
                             !(resultsPanel && resultsPanel.contains(b)));
            // exact 'reset' (icon + text collapses to 'reset'); avoid 'reset password' etc.
            let el = btns.find(b => norm(b.textContent) === 'reset');
            if (!el) el = btns.find(b => {
                const t = norm(b.textContent);
                return t === 'reset' || t.replace(/[^a-z]/g, '') === 'reset';
            });
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }"""))
        if not coords:
            return False
        await page.mouse.click(coords['x'], coords['y'])
        # SPEED: some resets pop a confirm dialog ("Reset all fields?"). Wait
        # briefly for it to render — returning the instant it appears — instead
        # of a blind 400ms pause. If none shows within the short cap, the reset
        # applied directly and we proceed immediately.
        try:
            await page.wait_for_selector('[role="dialog"]', state="visible", timeout=300)
        except Exception:
            pass
        # Accept the confirm dialog if one is present.
        try:
            confirmed = await page.evaluate(with_slot_stop("""() => {
                const dlg = document.querySelector('[role="dialog"]');
                if (!VISIBLE(dlg)) return null;
                const b = Array.from(dlg.querySelectorAll('button')).find(x => {
                    const t = (x.textContent || '').trim().toLowerCase();
                    return VISIBLE(x) &&
                           (t === 'reset' || t === 'confirm' || t === 'yes' || t === 'ok');
                });
                if (!b) return null;
                const r = b.getBoundingClientRect();
                return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
            }"""))
            if confirmed:
                await page.mouse.click(confirmed['x'], confirmed['y'])
                await page.wait_for_timeout(300)
        except Exception:
            pass
        # VERIFY THE OUTCOME, NOT THE CLICK — and re-press on a settled form when needed.
        #
        # "cleared all fields" was printed on nothing more than a successful click, and on
        # the heavier forms it was false: this presses Reset the instant the model is
        # selected, and the site is still REHYDRATING its remembered state — so the old
        # image reappears a beat after our press and every later layer inherits it (Kling
        # v3 [Standard] Turbo, 2026-08-22: "clear_slot: thumbnail persists", a preview
        # button mistaken for a picker card, a form that never submitted). The owner
        # pinned the truth in one line: "it 100% of the time clears for me when I
        # manually clear it" — because a human presses Reset on a form that has finished
        # loading. So: check the file slots after a settle; if any still carries a file,
        # press Reset once more (the form is settled now, like the human's press) and
        # check again. The print reports what was MEASURED, either way.
        _slots_full_js = with_slot_stop(r"""() => {
            let full = 0;
            for (const f of document.querySelectorAll('input[type="file"]')) {
                let p = f.parentElement, empty = false;
                for (let d = 0; d < 8 && p; d++) {
                    if (SLOT_STOP(p)) break;
                    if (/click to upload|drag & drop/i.test(p.textContent || '')) {
                        empty = true; break;
                    }
                    p = p.parentElement;
                }
                if (!empty) full++;
            }
            return full;
        }""")
        try:
            await page.wait_for_timeout(600)
            _full = await page.evaluate(_slots_full_js)
            if _full:
                print(f"  reset_form: Reset pressed but {_full} file slot(s) still hold a"
                      " file (the form rehydrated its remembered state after the press) —"
                      " pressing Reset again on the settled form")
                await page.mouse.click(coords['x'], coords['y'])
                try:
                    await page.wait_for_selector('[role="dialog"]', state="visible",
                                                 timeout=300)
                    _c2 = await page.evaluate(with_slot_stop("""() => {
                        const dlg = document.querySelector('[role="dialog"]');
                        if (!VISIBLE(dlg)) return null;
                        const b = Array.from(dlg.querySelectorAll('button')).find(x => {
                            const t = (x.textContent || '').trim().toLowerCase();
                            return VISIBLE(x) && (t === 'reset' || t === 'confirm'
                                                  || t === 'yes' || t === 'ok');
                        });
                        if (!b) return null;
                        const r = b.getBoundingClientRect();
                        return {x: r.left + r.width / 2, y: r.top + r.height / 2};
                    }"""))
                    if _c2:
                        await page.mouse.click(_c2['x'], _c2['y'])
                except Exception:
                    pass
                await page.wait_for_timeout(600)
                _full = await page.evaluate(_slots_full_js)
            if _full:
                print(f"  reset_form: {_full} file slot(s) STILL hold the previous file"
                      " after two Reset presses — leaving it to the per-slot clears, and"
                      " saying so instead of claiming a clean form")
            else:
                print("  reset_form: cleared all fields via site Reset button —"
                      " VERIFIED: every file slot shows its empty state")
        except Exception:
            # The verification must never break the reset it verifies.
            print("  reset_form: Reset pressed (slot verification unavailable)")
        return True
    except Exception as _e:
        print(f"  reset_form: skipped ({_e})")
        return False











# ─────────────────────────────────────────────
# GETTING TO THE RIGHT PAGE  →  oa_navigation.py
# ─────────────────────────────────────────────
# Opening a model's page, waiting for it, recognising the site being down, and proving the
# model now showing is the one we asked for. Liftable only once Cancel became a leaf: a
# two-line file check was the sole tie between six hundred lines of this and the engine.
from oa_navigation import (
    _norm_name, _navigate_with_retry,
    _read_selected_model_name, _selected_model_matches, _wait_for_page_ready,
    _wait_for_site_recovery, ensure_table_view_and_close_nav,
    recover_if_the_page_crashed, select_model_on_page, start_crash_watchdog,
    the_page_is_dead,
)










# The site gives the Create/Generate button a STABLE test id (added 2026-07-20).
# Preferred over matching button TEXT ("Create"/"Generate"), which is fragile —
# it can match "Regenerate"/"Recreate", depends on the visible label, and picks
# "the last such button" as a guess. The text match is kept only as a fallback
# for any page/state where the id isn't present yet.






click_create.last_reason = 'disabled'





# Counts visible "Generating"/"Queued"/etc. status-badge elements that live
# inside a card-sized ancestor (>=80x80px) — matches the OTOY Studio results
# panel's animated "Generating" thumbnail and excludes model description
# text, nav labels, and any other incidental status words on the page.
# Shared by _confirm_generation_started()'s pre/post-click comparison: the
# count must strictly increase, not just be non-zero, so an already-in-flight
# UNRELATED job's own "Generating" badge can't be mistaken for confirmation
# that THIS submission started.
_GENERATING_BADGE_COUNT_JS = """() => {
    const STATUS = ['generating', 'queued', 'processing', 'in queue',
                    'waiting', 'running', 'uploading', 'rendering',
                    'in progress', 'pending'];
    return Array.from(document.querySelectorAll('*')).filter(el => {
        if (el.children.length > 1) return false;
        const t = el.textContent.trim().toLowerCase();
        if (t.length > 35 || t.length < 3) return false;
        if (!VISIBLE(el)) return false;
        const isStatus = STATUS.some(s =>
            t === s || t.startsWith(s + ' ') || t.startsWith(s + '…') || t.startsWith(s + '...'));
        if (!isStatus) return false;
        let anc = el.parentElement;
        for (let i = 0; i < 8; i++) {
            if (!anc) break;
            const r = anc.getBoundingClientRect();
            if (r.width >= 80 && r.height >= 80) return true;
            anc = anc.parentElement;
        }
        return false;
    }).length;
}"""





async def _capture_post_click_error(page):
    """Look for error toasts, alerts, or banners that appeared after clicking Create."""
    try:
        return await page.evaluate(with_slot_stop("""() => {
            const selectors = [
                '[role="alert"]',
                '[class*="toast"]',
                '[class*="snackbar"]',
                '[class*="notification"]',
                '[class*="error-message"]',
                '[class*="error-text"]',
                '[class*="banner"][class*="error"]',
            ];
            for (const sel of selectors) {
                const els = Array.from(document.querySelectorAll(sel))
                    .filter(el => VISIBLE(el));
                for (const el of els) {
                    const t = el.textContent.trim();
                    if (t.length > 5 && t.length < 300) return t;
                }
            }
            return null;
        }"""))
    except Exception:
        return None

async def diagnose_failure(page, model_name, error_msg):
    """
    Inspect the page after a failure to understand what went wrong.
    Returns a human-readable diagnosis string and prints it.
    """
    error_type = classify_error(error_msg)
    print(f"\n  [Diagnosis] '{model_name}' — error type: {error_type}")
    print(f"  [Diagnosis] Error: {error_msg}")

    try:
        state = await page.evaluate(with_slot_stop("""() => {
            const body = document.body ? document.body.innerText : '';

            // Credits
            const lowCredits = body.includes('insufficient') ||
                               (body.includes('credits') && /\\b0\\b/.test(body));

            // Visible alerts
            const alerts = Array.from(document.querySelectorAll('[role="alert"], [class*="error"]'))
                .filter(el => VISIBLE(el))
                .map(el => el.textContent.trim().slice(0, 120))
                .filter(t => t.length > 0);

            // Model picker — what is selected?
            // FIX: was 'button[aria-haspopup="dialog"]' with no further scoping —
            // the top-nav "Purchase Credits" button also has aria-haspopup="dialog"
            // and appears earlier in the DOM, so querySelector always matched THAT
            // instead of the model picker. Every diagnosis was misreporting "Model
            // mismatch — page shows 'Purchase Credits'" and "this model costs
            // credits, top up your account" regardless of the real cause — live-
            // confirmed against a real 831k-credit account. Scope to the actual
            // picker's distinguishing aria-label instead.
            const picker = document.querySelector('button[aria-label*="Selected model"]');
            const selectedModel = picker ? picker.innerText.trim().split('\\n')[0] : null;

            // Generate/Create button state — prefer the stable test id, fall
            // back to an exact text match.
            const genBtn = document.querySelector('[data-testid="submit-for-generation-button"]')
                || Array.from(document.querySelectorAll('button'))
                    .find(b => ['Create', 'Generate'].includes(b.textContent.trim()));
            const genBtnState = genBtn
                ? (genBtn.disabled ? 'DISABLED' : 'ENABLED')
                : 'NOT_FOUND';

            // File inputs (image upload areas)
            const fileInputs = document.querySelectorAll('input[type="file"]').length;

            // Any loading spinner?
            const loading = body.includes('Loading') || body.includes('loading');

            // Account-wide concurrent-generation cap (e.g. "Maximum 10 concurrent
            // generations reached") — a disabled Create button here means "queue is
            // full", not "a required field is missing".
            const capMatch = body.match(/Maximum\\s+(\\d+)\\s+concurrent generations reached/i);

            return { lowCredits, alerts, selectedModel, genBtnState, fileInputs, loading,
                      atConcurrencyCap: !!capMatch, concurrencyCapLimit: capMatch ? capMatch[1] : null };
        }"""))

        if state.get('atConcurrencyCap'):
            print(f"  [Diagnosis] !! Account hit its {state.get('concurrencyCapLimit')}-concurrent-generation "
                  "cap — Create button disabled because the queue was full, NOT a missing field")
        if state.get('lowCredits'):
            print("  [Diagnosis] !! LOW CREDITS detected — automation may be blocked")
        if state.get('alerts'):
            print(f"  [Diagnosis] !! Page alerts: {state['alerts']}")
        if state.get('genBtnState') == 'DISABLED' and not state.get('atConcurrencyCap'):
            print("  [Diagnosis] !! Generate button is DISABLED — likely a required field is missing")
        if state.get('genBtnState') == 'NOT_FOUND':
            print("  [Diagnosis] !! Generate button not found — page may not have loaded correctly")
        if state.get('loading'):
            print("  [Diagnosis] Page was still loading when the error occurred")

        model_on_page = state.get('selectedModel', 'unknown')
        if model_on_page and model_on_page.lower() != model_name.lower():
            print(f"  [Diagnosis] !! Model mismatch — page shows '{model_on_page}', expected '{model_name}'")
        else:
            print(f"  [Diagnosis] Model on page: {model_on_page}")

        if model_on_page and 'purchase credits' in (model_on_page or '').lower():
            print("  [Diagnosis] !! A 'Purchase Credits' dialog appeared when trying to generate")
            print("  [Diagnosis] → This model costs credits. Top up your account to use it.")

        if error_type == "AUTOMATION_TIMEOUT":
            # OURS, NOT THE SITE'S. Say so plainly: this app failing to drive the page is
            # the one thing that must never be reported to the web team as their problem.
            print("  [Diagnosis] → OUR automation could not find something on the page. "
                  "This is a bug in this app, not the site — the model has NOT been judged.")
        elif error_type == "TIMEOUT":
            print("  [Diagnosis] → Will increase timeout for this model on next run")
        elif error_type == "NO_GENERATING":
            print("  [Diagnosis] → Generation never started — check generate button state above")
        elif error_type == "MODEL_NOT_FOUND":
            print("  [Diagnosis] → Model name may have changed on the site — verify in catalog")
        elif error_type == "INSUFFICIENT_CREDITS":
            print("  [Diagnosis] → Model requires credits — skipped until account is topped up")

    except Exception as e:
        print(f"  [Diagnosis] Could not inspect page: {e}")

    print()

# ─────────────────────────────────────────────
# PROFILE HANDLERS
# ─────────────────────────────────────────────






















    # NOTE: the required 'MODEL' picker (and every other enum dropdown/button
    # group) is now filled generically for ALL models by _ensure_schema_fields()
    # in run_profile(), driven by each model's API inputSchema — no per-model
    # dropdown code needed here.


















    # Do NOT call set_seed() — Rodin rejects float/large integer seeds










# Shared with discovery and the Popular/Favourites sync — see login_overlay.py. It used
# to be defined only here, so only a RUN ever showed it.
from login_overlay import (  # noqa: E402
    _LOGIN_OVERLAY_JS,
    already_signed_in as _already_signed_in,
    show_credentials_refused as _show_credentials_refused,
    the_gate_refused_our_login as _the_gate_refused_our_login,
    wait_for_a_new_login as _wait_for_a_new_login,
    wait_until_signed_in as _wait_until_signed_in,
)


_LOGIN_OVERLAY_REMOVE_JS = """() => {
    const el = document.getElementById('__otoy_login_overlay__');
    if (el) el.remove();
    // Also forget any dismissal. This runs when login has been DETECTED (or the wait
    // ended), so the next genuine session expiry must get a fresh prompt rather than
    // being suppressed by the button someone pressed during the previous one.
    try { delete window.__otoyLoginOverlayDismissedAt; } catch (e) {}
    try { sessionStorage.removeItem('__otoyLoginOverlayDismissed'); } catch (e) {}
}"""






# Failing to draw it is never interesting — the page may be mid-navigation — so the swallow is
# the whole body, and three copies of that is just noise in three places.
async def _show_the_login_overlay(page):
    try:
        await page.evaluate(_LOGIN_OVERLAY_JS)
    except Exception:
        pass


async def _ensure_logged_in(page):
    """Check for an active OTOY session; if the session has expired, show a
    browser overlay, pause, and wait up to 10 minutes for re-login."""
    # FIRST rule out a broken SITE page (Cloudflare worker error / Error 1xxx
    # returned with HTTP 200). Those have no "credits available" element, so
    # without this the login check below would misread a site outage as an
    # expired session — popping the wrong overlay and blocking up to 10 min on
    # a problem re-login can't fix. _wait_for_site_recovery no-ops instantly on
    # a healthy page and was written precisely to gate this check.
    await _wait_for_site_recovery(page, BASE_URL)
    # The SHARED test for "are we signed in", not a narrower private one. This used to look
    # for '[aria-label*="credits available"]' only, while every other sign-in check in the app
    # accepted "Signed in" as well — so a page that rendered the account label but not the
    # credits element read as signed OUT here, and this function then drew the session-expired
    # overlay and blocked for up to ten minutes on a browser that was signed in throughout,
    # before raising "Login timeout". It runs before EVERY model, so that was a whole run.
    if await _already_signed_in(page):
        return  # session is active — nothing to do

    # AND RULE OUT THE THIRD CAUSE before blaming the session, the same way a broken site is
    # ruled out above. A refused username and password produces a page with no "Signed in" on
    # it, exactly like an expired session, and the overlay below then asks the person to log
    # back in — on a page served by the gate, which has no sign-in control on it at all. The
    # run sat there for the full ten minutes and failed the model.
    #
    # The recovery lives in the queue loop, which is the only place holding the handle to
    # reopen the browser; this is the mid-model case, where the password changed while a model
    # was already running. So: say the true thing, and fail this ONE model with the real reason
    # rather than "Login timeout". The loop parks and re-opens before the next one.
    if await _the_gate_refused_our_login(page, BASE_URL):
        await _show_credentials_refused(page)
        _raise_if_cancelled()
        raise Exception("The saved login for this environment was refused — "
                        "enter the new one in the app window.")

    print("\n" + "=" * 60)
    print("  SESSION EXPIRED — please log back in to OTOY Studio")
    print("  Automation is paused and will resume automatically")
    print("  once you are logged in (up to 10-minute wait).")
    print("=" * 60 + "\n")

    # login phase: unblock the Sign-in control so the user can actually click it
    # (see _BLOCK_ACCOUNT_CLICKS_JS). Restored to blocked once re-logged-in.
    # PUTTING THE SIGN-IN OVERLAY UP, written out three times with its own try/except each time.
    async def _auth_phase(allow):
        try:
            await page.evaluate("(v) => { try { localStorage.setItem('__otoyAuthAllowed', v); } catch(e){} }",
                                '1' if allow else '0')
        except Exception:
            pass

    await _auth_phase(True)
    await _show_the_login_overlay(page)

    # THE SHARED WAIT. This was the fourth hand-written copy of the same polling loop, and the
    # only one of the four that never shared the session on the way out — so a mid-run
    # re-login taught the scan's and the sync's browsers nothing, and the user was asked again
    # in a different window for no visible reason. page.context is the run's own browser
    # context, which is all the sharing needs.
    #
    # What is genuinely this caller's own stays here: the auth phase (so the account control
    # is clickable while the user signs in, and blocked again the moment they are done), and
    # the ten-minute ceiling, which is a run-only rule — a run that cannot get its session
    # back has to fail the model rather than sit forever.
    async def _keep_the_prompt_up():
        await _auth_phase(True)   # re-assert: survives the site's own reload/redirect
        await _show_the_login_overlay(page)

    signed_in = await _wait_until_signed_in(
        page, page.context, redraw=_keep_the_prompt_up, why="the run",
        stop_requested=_stop_requested, deadline_s=10 * 60)

    await _auth_phase(False)
    try: await page.evaluate(_LOGIN_OVERLAY_REMOVE_JS)
    except Exception: pass

    if signed_in:
        print("Logged in — resuming automation.\n")
        return
    _raise_if_cancelled()          # a Cancel is RunCancelled, never a recordable Exception (A18)
    raise Exception("Login timeout: session not restored within 10 minutes.")






# EVERY LAST WRITE TO THE FORM, immediately before Create is pressed.
#
# MUST BE AWAITED. This is seven awaits in a row, and if a caller ever loses the `await`, Python
# builds the coroutine, throws it away, raises nothing at all — and Create is pressed on a
# half-filled form. The failure then surfaces hundreds of lines later as a site rejection with
# no connection to its cause. That is the single most dangerous thing about this block existing
# as a function rather than inline, and it is why it says so here.
#
# WHAT EACH ONE IS FOR, because none of them is theoretical:
#   required fields filled      an empty required field greys out Create, or lets it submit and
#                               do nothing — the silent no-submit bug
#   smart secondary text        each scanned non-prompt box gets a value from its OWN tooltip
#                               rather than a random sentence stuffed into a Style Id
#   main prompt not blank       the pass above deliberately blanks what it cannot classify, and
#                               that is exactly how a filled prompt got wiped a moment before
#                               Create ("It looks like you haven't typed anything yet!")
#   learned constraints         clamp numbers and sliders to what this model has accepted before
#   text limits                 shorten anything past a known maximum
#   spoken text verified        the voice models need enough words to say
#   a pre-emptive self-heal     when this model failed last time with an error whose fix is
#                               spelled out in the message, apply the fix BEFORE submitting.
#                               Many of those are DELAYED failures the post-click handler never
#                               sees, so this is what actually closes the loop on them.
async def _finalize_form_before_create(page):
    # FAILSAFE: guarantee the prompt + every required text field is populated
    # right before we click Create — fixes the greyed-out-Create / silent
    # no-submit bug caused by an empty (often cleared-and-not-repopulated)
    # required field.
    await _ensure_prompt_and_required_filled(page)

    # INTELLIGENT secondary-text pass: set each scanned non-prompt text box to a
    # human-sensible value from its own tooltip/label (a caption, a language code,
    # a colour, tags…), preferring a value already LEARNED to work for this model,
    # and leaving it blank only when the field wants something we can't supply
    # (e.g. HeyGen's Style Id — "template ID from an endpoint") or can't classify.
    # This is what stops us stuffing random sentences into fields like Style Id —
    # driven entirely by the scan, so every new model is covered automatically.
    await _apply_smart_text_values(page)

    # LAST WORD on the main prompt. The pass above is authoritative for secondary
    # boxes and deliberately blanks ones it can't classify — which is exactly how a
    # filled prompt came to be wiped a moment before Create, the server answering
    # "It looks like you haven't typed anything yet!" (Kling Video v1 - TTS). The
    # promotion in _promote_main_prompt stops that at the source; this makes it
    # impossible regardless of which filler ran, or didn't.
    await _ensure_main_prompt_not_blank(page)

    # PROACTIVE constraint clamp: pull any number/slider whose label matches a
    # known limit (from help tooltips or previously-learned errors) into range,
    # so we never submit a value the server will reject (e.g. Chrono's "12 or
    # less"). No-op for models with no known constraints.
    await _apply_constraints_before_create(page, RUN.model_name, RUN.platform_name)

    # PROACTIVE text-length clamp: truncate any field to the char limit its own
    # tooltip stated ("Max 2500 characters"), so we never submit an over-long
    # prompt and hit "your message is too long" (covers ~72 models with a stated
    # limit; the reactive too-long self-heal then rarely needs to fire).
    await _apply_text_limits_before_create(page, RUN.model_name, RUN.platform_name)

    # LAST-MOMENT CHECK that the spoken line SURVIVED, not merely that we typed it.
    await _verify_spoken_text_before_create(page)

    # PROACTIVE self-heal on a RETRY: if this model already failed once THIS run
    # with an error whose fix is spelled out in the message (invalid voice/enum,
    # over-long text, wrong discrete number), apply that correction BEFORE we
    # submit — so the retry doesn't just re-make the same mistake and burn
    # another attempt. Many of these are DELAYED failures (the job "starts" then
    # the server rejects it seconds later), which the post-click reactive block
    # never sees; catching them here is what actually closes the loop on them.
    if RUN.model_name:
        try:
            _h = load_hints().get(RUN.model_name, {})
            # heal if it failed THIS run (in-memory counter) OR carries a known
            # unresolved failure from a PRIOR run (persistent hint) — the latter
            # fixes it on attempt 1 of future runs instead of burning one attempt.
            _known_bad = (_model_fail_counts.get(RUN.model_name, 0) > 0
                          or _h.get("consecutive_failures", 0) > 0)
            if _known_bad:
                # Replay EVERY accumulated distinct error (a model can have more
                # than one defaulted-wrong field), falling back to last_error for
                # older hint files that predate heal_errors. self-heal is the LAST
                # write before Create — deliberately do NOT re-run
                # _ensure_prompt_and_required_filled afterward, or it could
                # re-fill a field we just corrected.
                _errs = _h.get("heal_errors") or ([_h["last_error"]] if _h.get("last_error") else [])
                for _e in _errs:
                    await _reactive_self_heal(page, _e)
        except Exception:
            pass



# WATCH FOR THE SECOND CONFIRMATION, and stop the moment it arrives.
#
# A generation is not accepted because Create was pressed. TWO independent signals are needed:
# the site's own generating badge, and a row carrying this model's name with a status dot. One
# alone has been wrong in both directions — a badge that belongs to someone else's job, a name
# match on a row from a previous run.
#
# Polled a quarter-second at a time rather than slept: it exits the instant both agree, and the
# fifteen-second ceiling is a backstop for a site that never answers, not a wait anyone pays in
# the normal case.
async def _watch_for_the_second_confirmation(page, _ident, pre_click_count, pre_named_count, _named_generating_count):
    confirmed_how = None
    _last_look = None          # (buckets, status, job) from the queue poll that ended the loop, if one did
    for poll_i in range(60):   # ~15s ceiling (60 x 250ms); exits the instant confirmed
        if _stop_requested():
            break
        if poll_i > 0:
            await page.wait_for_timeout(250)
        # Authoritative queue-API check every ~1s (every 4th poll at 250ms). This
        # is the signal that lets us advance to the next model, so checking it
        # twice as often directly shortens the gap between models.
        if _ident is not None and poll_i % 4 == 0:
            try:
                _q = await _fetch_account_queue(page)
                if _q:
                    _jbs = _queue_buckets(_q)
                    _st, _job = _match_queue_job(_ident, _jbs, set())
                    _last_look = (_jbs, _st, _job)
                    # THE LEDGER CALL THAT USED TO BE HERE HAS MOVED below the loop. Here it
                    # only ran when this particular signal won the race, which made the
                    # duplicate detector a passenger on one of three routes; it now runs on
                    # every press. Leaving a copy here as well would log the same job twice
                    # for the presses this route does win.
                    if _st in ("inProgress", "completed", "notStarted"):
                        confirmed_how = f"queue API ({_st})"
                        break
                    if _st == "failed":
                        confirmed_how = "queue API (failed — watcher will record it)"
                        break
            except Exception:
                pass
        # DOM fallback signals (cheap).
        try:
            if await _named_generating_count() > pre_named_count:
                confirmed_how = "name-matched (category view)"
                break
            if await page.evaluate(with_slot_stop(_GENERATING_BADGE_COUNT_JS)) > pre_click_count:
                confirmed_how = "new generating card (category view)"
                break
        except Exception:
            pass

    # THE DOUBLE-CHARGE CHECK RUNS WHATEVER CONFIRMED IT, and until now it did not.
    #
    # There are three ways out of the loop above: the site's own queue API, a row carrying this
    # model's name, and a new generating badge. It takes whichever arrives first, which is right
    # — the two page-reading routes are much quicker than the queue check, which only runs on
    # every fourth poll.
    #
    # But the duplicate detector was a PASSENGER on the queue route. It only ever ran when that
    # particular signal happened to win. Measured on the run that reported this: 15 of 51
    # presses. The other 36 were confirmed the fast way and never checked for a second job at
    # all.
    #
    # That is exactly how the reported double charge got through. Kling Video o3 [4k] Reference
    # was rejected with "Unsupported file type" AND started a generation anyway; the run read the
    # error as a failure and pressed again. Two jobs, two charges, on a model whose first job was
    # sitting in the site's own queue the whole time — the detector simply was not asked.
    #
    # So it is its own step now, after the loop, on every press. One queue LOOK per model,
    # against a check whose entire purpose is catching the thing that costs money - and when
    # the queue poll is what ended the loop, its answer is the look (B29, 2026-09-10): that
    # answer is milliseconds old and describes the queue right after this press, which is
    # exactly the question; fetching it again was a second request for the same page of the
    # same account. A press confirmed by the DOM still asks the queue, as before.
    if _ident is not None:
        try:
            if _last_look is None:
                _q = await _fetch_account_queue(page)
                if _q:
                    _jbs = _queue_buckets(_q)
                    _st, _job = _match_queue_job(_ident, _jbs, set())
                    _last_look = (_jbs, _st, _job)
            if _last_look is not None:
                _jbs, _st, _job = _last_look
                # Passed even when nothing matched: the duplicate hunt inside works off the
                # model name and the submission time, not off our match, so a press we could
                # not tie to a job is precisely the one worth looking at twice.
                _ledger_queue_scan(_ident, _jbs, matched_job=_job, status=_st)
        except Exception:
            # Never fatal. This is a detector; a detector that can fail a submission is worse
            # than no detector.
            pass

    # WHICH signal confirmed it, not just that one did — the caller records it, and
    # 'confirmed by the badge' and 'confirmed by the named row' fail in different ways.
    return confirmed_how



# THE SITE REJECTED IT — try to fix what it complained about, then say so.
#
# The rejection usually DESCRIBES its own fix ("please choose WebP or PNG", "must be at least
# 3 seconds"), so the healer is given a chance before the failure is recorded. Two things make
# that safe rather than a guessing game: it only acts on a message it can actually parse into
# a change, and the words it matches are checked against the transient list so a momentary
# site error is not "healed" by rewriting a form that was never wrong.
# The words that make a post-Create message a REJECTION rather than a status line — one list,
# read before the heal and again after the re-press, so the two readings cannot drift apart.
_REJECTION_WORDS = ('error', 'fail', 'invalid', 'required', 'cannot', 'unable', 'wrong',
                    'unsupported', 'not supported', 'rejected')


async def _try_to_heal_the_rejection(page, error_text):
    if error_text:
        _e = error_text.lower()
        if any(w in _e for w in _REJECTION_WORDS):
            # REACTIVE self-repair: the error often DESCRIBES the fix. Two
            # mechanisms, tried in order, then re-submit ONCE. Runs here —
            # BEFORE on_submitted registration — so a successful retry is the
            # ONLY thing that ever gets registered.
            #   1. numeric limit ("must be 12 or less") → learn+persist+re-clamp
            #   2. self-heal (invalid enum choice / wrong discrete number /
            #      over-long text) → apply the fix the message spells out
            _healed = False
            # THE ONE NUMERIC FIELD, when the form has exactly one. A rejection stating a bound
            # but naming no field is unattachable in general - and not on a form with a single
            # number input, where there is nothing to guess between. HeyGen Avatar 3 and 4 failed
            # three times each on "must be <= 2" with no field named, against a form whose only
            # number is voice.speed, which the site itself advertises as 0 to 9999.
            _only_num = await _sole_numeric_label(page)
            if _learn_constraint_from_error(RUN.model_name, error_text, _only_num):
                print("  reactive-retry: learned a field limit from the error — re-clamping")
                await _apply_constraints_before_create(page, RUN.model_name, RUN.platform_name)
                _healed = True
            # TWO ANSWERS, ONE LICENCE. True is "the page is different now" and is the only
            # answer that presses Create again. LEARNED (oa_selfheal) is "I wrote a lesson down
            # for the next attempt; the form is as it was" — pressing again on the same inputs
            # sent the identical file back and, when the first press had actually gone through,
            # spent a second charge. Asked with `is True`, never for mere truth: both are truthy
            # so that the heal's own search stops at whichever cure spoke first.
            _the_heal_said = await _reactive_self_heal(page, error_text)
            if _the_heal_said is True:
                _healed = True
            elif _the_heal_said:
                print("  self-heal: lesson kept for the NEXT attempt; form unchanged, so Create is not pressed again")
            if _healed:
                await page.wait_for_timeout(300)
            # A press after self-healing an error message. Legitimate — but if
            # the FIRST press had actually submitted and the error was
            # unrelated, this is a second charge. The ledger's double-submit
            # check is what will catch that, from the site's own queue.
            if _healed and await click_create(page, caller="after_self_heal"):
                try:
                    await page.wait_for_selector('[role="alert"]:visible', timeout=1000)
                except Exception:
                    pass
                retry_err = await _capture_post_click_error(page)
                if retry_err and any(w in retry_err.lower() for w in _REJECTION_WORDS):
                    raise Exception(f"Server rejected generation (after self-heal retry): {retry_err[:150]}")
                error_text = None   # cleared — fall through to registration
            else:
                # Not healed, only a lesson learned, or Create would not press: the site's
                # rejection stands as this attempt's failure.
                raise Exception(f"Server rejected generation: {error_text[:150]}")



# CREATE WOULD NOT PRESS — say WHY, in the words that name the real cause.
#
# Never a bare "could not click Create". That message is the single most repeated dead end in
# this project's history: it is what a concurrency cap, a disabled button, a required field
# left empty and a stale overlay ALL looked like, and none of them is fixable from those words.
# The button records its own reason for refusing, and this turns each into a sentence that
# names the actual problem.
async def _explain_why_create_would_not_press(page, created):
    if not created:
        if click_create.last_reason == 'concurrency_cap':
            raise Exception(
                "Could not click Create button — account's concurrent-generation "
                "cap never cleared even after waiting; queue is likely genuinely backed up"
            )
        # FALLBACK (user request 2026-07-20): Create staying disabled almost
        # always means a file slot the model needs is still empty — and the site
        # doesn't reliably mark every such slot "Required", so our required-only
        # fill can leave one blank. As a last resort, populate EVERY empty file
        # slot with a type-appropriate local file (even un-flagged ones), settle
        # the uploads, and retry Create ONCE before giving up.
        n_filled = await _populate_all_empty_file_slots(page, aggressive=True)
        if n_filled:
            print(f"  Create-fallback: populated {n_filled} empty file slot(s) — "
                  "verifying types, settling uploads, retrying Create")
            await _verify_and_fix_file_types(page)
            await _wait_uploads_idle(page)
            created = await click_create(page, caller="after_filling_file_slots")
        if not created:
            # Not every stuck form is a missing FILE. A required TEXT/URL box left
            # empty produces the identical dead Create button, and the file-only
            # fallback above can do nothing about it — which is how
            # "Bria - Fibo (Edit : Replace Object by Text)" (required `instruction`)
            # and "Trellis v2 (Retexture)" (required `mesh_url`) both failed with
            # the same opaque message in a single run. Re-run the schema-driven
            # required-fill here as well: it is authoritative about WHICH fields are
            # required, it only touches boxes that are still empty, and by this
            # point the form is fully rendered (a field that was late to appear, or
            # that another pass cleared, gets its value now).
            await _fill_required_from_schema_defaults(page, RUN.platform_name or RUN.model_name)
            await _wait_uploads_idle(page)
            created = await click_create(page, caller="after_schema_defaults")
            if created:
                print("  Create-fallback: succeeded — Create enabled after filling required text/URL field(s)")
        if created:
            if n_filled:
                print("  Create-fallback: succeeded — Create enabled after filling empty file slot(s)")
        else:
            # Still disabled → name the missing required field(s) from the API
            # schema so the failure is actionable, not opaque. Schema is keyed by
            # platform_name, so pass that (falls back to name).
            missing = await _describe_unfilled_required(page, RUN.platform_name or RUN.model_name)
            if missing:
                raise Exception(f"Create stayed disabled — required field(s) not filled: {missing}")
            # THE SCHEMA CANNOT DESCRIBE EVERY FORM, so when it comes back with nothing,
            # ask the page. A model whose fields are NESTED — FFMpeg API (Compose) is
            # Tracks[] each holding Keyframes[] — has a schema whose required list names
            # 'tracks' and a page with no label saying "Tracks", so the check above finds
            # nothing and the failure below claims every required field is filled. The
            # click loop had already said the opposite in the same run, and the click loop
            # was right. This asks the form which controls IT marks Required and are empty.
            on_page = await _describe_empty_required_on_page(page)
            if on_page:
                raise Exception("Create stayed disabled — the form still wants: " + on_page)
            # NOTHING IS EMPTY, SO ASK THE SITE WHY.
            #
            # "a required field is likely missing or invalid" is a guess, and it has been the
            # whole of what this failure said for a long time - which is why the same message
            # keeps being reported as unexplained. The diagnostic above only asks whether a
            # required field is EMPTY. When every one is filled and Create is still dead, the
            # value is being REJECTED, and the form almost always says so on screen: Kandinsky v5
            # displays "The image you uploaded isn't the right size. Please use an image that is
            # 768 pixels wide and 512 pixels tall" right there, and we threw it away and reported
            # a guess instead.
            #
            # get_page_errors already existed and was never consulted here. Same words the site
            # shows a person, on the card, so the next occurrence is actionable rather than a
            # mystery to be reported again.
            _site_says = []
            try:
                _site_says = await get_page_errors(page)
            except Exception:
                pass
            if _site_says:
                # get_page_errors returns ONE STRING (already '; '-joined), not a list —
                # slicing it took the first two CHARACTERS, so a full on-screen explanation
                # shipped as "the site says: I | n" (two models in the 2026-08-24 run, both
                # of which had a complete sentence on screen the whole time).
                raise Exception("Create stayed disabled — the site says: "
                                + str(_site_says)[:300])
            # AND BEFORE CLAIMING EVERYTHING IS FILLED, ask about the FILE slots — the one
            # question this chain never asked.
            #
            # Everything above asks the schema about text and URL boxes, asks the form which
            # controls IT marks Required, and asks the page for an error message. A model
            # whose only unmet requirement is a picture answers none of those, so it fell
            # through to the sentence below — and the sentence is wrong, which is worse than
            # vague. Six failures in the run of 20 August said "every required field is
            # filled" about forms whose image slot was empty, and the site said so plainly
            # about the same models when it bothered to answer at all: 'Missing value for
            # field "Image Url"'.
            never_filled = await _describe_required_media_we_never_filled(
                page, RUN.platform_name or RUN.model_name)
            if never_filled:
                raise Exception(
                    "Create stayed disabled — this model requires " + never_filled
                    + " and nothing of ours ever went into it (a leftover preview from the "
                      "previous model can look filled while the site sees it as empty)")
            # NOTHING WE KNOW HOW TO ASK EXPLAINS THIS, so write down what the form looked
            # like before giving up. Three models ended the run of 25 August here — Decart -
            # Lucy2 VTON (Realtime), Meshy v6 (Multi Image), Minimax Video-01 (Director) —
            # and the report carried the sentence below and NOTHING else, so the next run
            # begins exactly as blind as the last one. A failure that records no evidence
            # cannot be diagnosed by anyone, and that is our fault rather than the site's.
            #
            # Read-only and only on this path, so it costs a working model nothing.
            _dump = await _what_the_form_looked_like(page)
            raise Exception("Could not click Create button — every required field is filled and "
                            "the site gave no reason on the page" + (f" · {_dump}" if _dump else ""))



async def _confirm_generation_started(page, on_submitted=None, search_name=None, category=None, submitted_iso=None):
    """Click Create, then require TWO independent confirmations before
    handing off — this page's own DOM and, later, Usage History (via the
    hidden watcher, see watch_pending_confirmations) — rather than trusting
    either alone.

    `on_submitted` (optional callback): invoked ONLY after this attempt is
    CONFIRMED to have started a generation (a name-matched "Generating" card
    appeared, or the total generating count rose over baseline). It registers
    the job for the Usage-History watcher. We deliberately register LATE — a
    failed attempt must NOT leave a phantom pending entry, because each attempt
    that fails to start is retried from the top (up to 3 attempts) by run_model.

    Local half (this function) — AUTHORITATIVE: a NEW "Generating"-type card
    for THIS model must appear on the category page's results panel. Confirmed
    by a NAME-MATCHED card (the card's text contains this model's name), or, as
    a fallback that can't false-positive on a pre-existing job, by the total
    generating count rising over the pre-click baseline. If neither appears
    within the ~30s window, THIS ATTEMPT FAILED and we RAISE so run_model
    re-runs the whole flow — the model is only marked Failed after 3 attempts.

    Usage-History half: the watcher (via on_submitted → add_pending_confirmation)
    independently confirms final success/failure, matched by name + category +
    timestamp.

    Raises on: credits dialog, an error toast, OR no generation appearing for
    this model within the window (a failed attempt). Returns None once confirmed.
    """
    # GUARD (the VEED-instead-of-Cosmos fix): never click Create if the selected
    # model has drifted away from the one we intended. The user saw a correctly-
    # selected model flip to the page default right before submit; submitting it
    # would run the WRONG model and the watcher would then search history for a
    # name that never generated ("never appeared → failed"). Abort instead so
    # run_model retries the whole flow fresh (re-select + re-fill).
    # THE SITE'S NAME, not ours. This guard reads the selector button, which shows the site's
    # name for the model; our catalog name may carry a '[T2V]' disambiguation suffix that the
    # website never renders. The comparison is exact now (it used to compare bracket-stripped
    # prefixes, which accepted 1,522 wrong-model pairs on the live catalog — 'FLUX.2 [Dev]'
    # passed while the page showed 'FLUX.2 [Max]'), and an exact comparison against the wrong
    # one of the two names would abort every suffixed model in the queue.
    _expect_on_page = RUN.platform_name or RUN.model_name
    if _expect_on_page and not await _selected_model_matches(page, _expect_on_page):
        seen = await _read_selected_model_name(page)
        raise Exception(
            f"Model drifted before Create — expected '{_expect_on_page}', "
            f"page shows '{seen}'. Aborting to avoid submitting the wrong model."
        )

    await _finalize_form_before_create(page)

    pre_click_count = await page.evaluate(with_slot_stop(_GENERATING_BADGE_COUNT_JS))

    # NAME + DOT confirmation. The results panel shows each generation as a row
    # with the model NAME and a colored STATUS DOT on its thumbnail (green =
    # done, yellow = generating, red = failed) — the always-visible signal. So we
    # count rows that contain THIS model's name AND carry a status dot, exactly
    # like reading the list by eye. (Earlier this looked for the word
    # "Generating" as text, which many rows don't render — that's why it kept
    # missing real generations like Ideogram.)
    # THE SITE'S NAME, matched EXACTLY. Two changes, one cause.
    #
    # This used to take our catalog name and strip it at the first '[', on the theory that the
    # bracket was always our own '[T2V]' suffix — but real site names contain brackets, so on
    # the live catalog 43 stripped strings each covered two or more distinct models ('flux.2'
    # covered 26). Then it matched with `includes`, so a SIBLING VARIANT'S row counted as this
    # model's: with a 'FLUX.2 [Pro]' job generating, 'FLUX.2 [Dev]' read as already in flight.
    #
    # Equality rather than `includes` is also just what the filter above it says it wants —
    # "elements whose own text is (roughly) just the model name". With `includes`, the row for
    # 'FLUX.2 [Dev] Edit' satisfies a search for 'FLUX.2 [Dev]' no matter how exact the name is.
    #
    # This is a FALLBACK signal; the authoritative one is the queue API, checked first and more
    # often. So the cost of being strict here is at worst that a cheap DOM shortcut stops firing
    # and the API confirms instead — where the cost of being loose is confirming someone else's
    # generation as ours.
    _site_name = _norm_name(RUN.platform_name or RUN.model_name)
    async def _named_generating_count():
        try:
            return await page.evaluate(with_slot_stop("""(core) => {
                VIS_DECL
                const DOT = '[class*="bg-green-500"],[class*="bg-yellow-500"],[class*="bg-red-500"]';
                // Elements whose own text IS the model name — a name label.
                const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
                const nameEls = Array.from(document.querySelectorAll('*')).filter(el => {
                    if (!vis(el) || el.children.length > 2) return false;
                    return norm(el.textContent) === core;
                });
                const rows = new Set();
                for (const el of nameEls) {
                    // Walk UP from the name label until we reach the row that also
                    // contains the status dot. The dot sits on the thumbnail, in a
                    // SIBLING subtree of the name's text column — so we must keep
                    // climbing past the text column (which has no dot) to the full
                    // row. Stop before the whole list (height > 300) so we match
                    // the individual row, not the panel.
                    let anc = el.parentElement;
                    for (let i = 0; i < 10 && anc; i++) {
                        const r = anc.getBoundingClientRect();
                        if (r.height > 300) break;              // climbed past the row into the list
                        if (anc.querySelector(DOT)) { rows.add(anc); break; }  // row with name + dot
                        anc = anc.parentElement;
                    }
                }
                return rows.size;
            }"""), _site_name) or 0
        except Exception:
            return 0
    pre_named_count = await _named_generating_count()

    # DIAGNOSTIC (temporary): capture the exact submit-time state so we can
    # tell WHY a silent no-submit happens — is the prompt field empty? are
    # there multiple/duplicate Create buttons? does the click actually change
    # anything? Written to submit_debug.json (readable live; stdout is buffered).
    try:
        _probe = await page.evaluate(with_slot_stop("""() => {
            const tas = Array.from(document.querySelectorAll('textarea'));
            const inputs = Array.from(document.querySelectorAll('input[type="text"], input:not([type])'));
            const btns = Array.from(document.querySelectorAll('button')).filter(b =>
                (b.textContent||'').trim().match(/create|generate/i) && VISIBLE(b));
            return {
                textareaCount: tas.length,
                firstTextareaLen: tas[0] ? (tas[0].value||'').length : null,
                firstTextareaPreview: tas[0] ? (tas[0].value||'').slice(0,60) : null,
                textInputVals: inputs.slice(0,4).map(i => (i.value||'').slice(0,40)),
                createButtons: btns.map(b => ({
                    text: (b.textContent||'').trim().slice(0,30),
                    disabled: b.disabled || b.getAttribute('aria-disabled')==='true',
                })),
                preBadge: null,
            };
        }"""))
    except Exception as e:
        _probe = {"probe_error": str(e)}

    # Credits-awareness: record this model's ESTIMATED cost (the filled-form
    # "CREDITS REQUIRED" label) right before Create, when it reflects the exact
    # settings we're about to submit. Best-effort; never blocks the submit.
    try:
        _est = await _read_credits_required(page)
        if _est is not None:
            _record_model_cost(RUN.model_name, estimated=_est)
    except Exception:
        pass

    # Never Create while a file upload is still landing on the server — the
    # generation backend fetches each uploaded file's URL and can't until its
    # finalize request returns. This is the central, path-agnostic fix for
    # "We couldn't access the file from the URL you provided" / "Missing value
    # for field Image Url" surfacing AFTER the job starts.
    await _wait_uploads_idle(page)
    _raise_if_cancelled()   # abort before clicking Create if Cancel came in during upload-settle

    # DID THE SITE ALREADY START ONE BY ITSELF?
    #
    # On XAI - Grok Imagine the site begins generating the moment a setting is chosen,
    # before Create is pressed at all. Measured twice on dev with a one-model queue: the
    # site received two /api/generate calls, the first stamped with our own
    # 'randomize_settings' step and carrying the settings only half-applied (the format
    # already changed, the image count not yet), the second from the single Create press.
    # Two jobs, two charges, one requested run — and the ledger and queue API both confirm
    # Create was pressed exactly once, so this was never a double click.
    #
    # Asking "has a job for this model just appeared?" fixes the whole class rather than
    # this one model: whatever makes the site submit early, pressing Create afterwards can
    # only ever add a second charge. So if a job is already in flight, that IS this model's
    # submission — adopt it and skip the press.
    #
    # Deliberately NOT silent. The run log says plainly that the site did this, because it
    # is a site bug that charges any user who changes that setting by hand, and it must stay
    # visible to the web team even though the automation now refuses to pay for it twice.
    # FIRST, THE SIGNAL THAT CANNOT LAG: did we SEE a generation request go out for this
    # model, before Create was pressed?
    #
    # The queue-API check below is real but it is second-hand — Veo 3.1 double-charged
    # (360 credits at 11:01:26, then 240 at 11:01:28, same prompt) because the site
    # submitted on a setting change and the queue had not listed that job in the two
    # seconds before Create. The guard looked, saw nothing, and pressed.
    #
    # _install_submit_recorder watches the browser's own network traffic, so it knows the
    # instant a real /api/generate leaves. If one went out after this model's work began
    # and before we pressed anything, the site submitted by itself and pressing Create can
    # only add a second charge.
    if _site_submitted_before_create():
        _gap = RUN.last_observed_submit_at - RUN.work_started_at
        print(f"    THE SITE ALREADY SUBMITTED A GENERATION on its own "
              f"({_gap:.1f}s into this model, seen on the network) — SITE BUG: changing a "
              f"setting on this model submits by itself. NOT pressing Create, which would "
              f"be a second generation and a second charge.")
        _ledger("SITE_SUBMITTED_WITHOUT_CREATE", model=search_name,
                detected="network request", seconds_into_model=round(_gap, 2),
                phase="edit" if PHASE.is_edit_test else "main")
        if on_submitted:
            try:
                on_submitted()
            except Exception:
                pass
        return "site started it before Create (setting-change auto-submit — site bug)"

    _pre_existing = None
    if search_name and submitted_iso:
        try:
            _pq = await _fetch_account_queue(page)
            if _pq:
                _pj = {"notStarted": _pq.get("notStartedJobs") or [],
                       "inProgress": _pq.get("inProgressJobs") or []}
                _pst, _pjob = _match_queue_job(
                    {"name": search_name, "search_name": search_name,
                     "category": category or "", "submitted_at": submitted_iso}, _pj, set())
                # Only a job queued in the last ~45s can be one we just caused. Anything
                # older belongs to an earlier run and must not suppress this model's press.
                if _pst and _pjob:
                    _q = (_pjob.get("timestamps") or {}).get("queuedAt") or _pjob.get("timestamp")
                    try:
                        _age = datetime.now().timestamp() * 1000 - float(_q)
                    except Exception:
                        _age = None
                    if _age is not None and 0 <= _age <= 45000:
                        _pre_existing = _pjob
        except Exception:
            _pre_existing = None

    if _pre_existing is not None:
        print(f"    THE SITE ALREADY STARTED A GENERATION before Create was pressed "
              f"(job {_pre_existing.get('id')}) — SITE BUG: choosing a setting on this "
              f"model submits by itself. Adopting that job instead of pressing Create, "
              f"which would be a second generation and a second charge.")
        _ledger("SITE_SUBMITTED_WITHOUT_CREATE", model=search_name,
                job_id=_pre_existing.get("id"),
                phase="edit" if PHASE.is_edit_test else "main")
        if on_submitted:
            try:
                on_submitted()
            except Exception:
                pass
        return "site started it before Create (setting-change auto-submit — site bug)"

    # THE LAST WORD ON WHAT GETS SUBMITTED. The site remembers the last file used on a form
    # and re-inserts it at unpredictable moments — after our reset's verify, sometimes after
    # our whole fill — and the rehydrated file SURVIVES the x ("clicked but thumbnail
    # persists"). Clearing earlier cannot beat an adversary that re-adds later; the one
    # moment that decides what a generation uses is this one. So the ownership rule lives
    # here, once: a file we did not choose for THIS model is replaced with our own pick
    # (the upload replaces what the x cannot remove). Three of the 2026-08-24 run's
    # thirteen local-image cards were exactly this ghost.
    try:
        if await _replace_ghost_prefill(page):
            print("  pre-create: the site's remembered file was replaced with our own pick")
    except Exception:
        pass

    # AND EVERY MEDIA URL MUST BE THE KIND ITS FIELD ASKS FOR. The site answers "Invalid
    # content type: image/png. Expected: video/" to this, and said it four times in the run
    # of 2026-08-25 — three FFMpeg models whose schema literally reads "URL of the video
    # file to use as the video track", and one that wanted an image and got a .flac. Both
    # halves of that were knowable here, before a credit is spent.
    try:
        await media_urls_must_match_their_fields(page)
    except Exception:
        pass

    created = await click_create(page, caller="first_press")
    # click_create returns False (not raises) when Cancel interrupted its
    # wait-for-a-free-slot loop; turn that into a clean cancel rather than the
    # "Could not click Create" failure path below.
    _raise_if_cancelled()

    try:
        _post_badge = await page.evaluate(with_slot_stop(_GENERATING_BADGE_COUNT_JS))
    except Exception:
        _post_badge = None
    _write_submit_debug(RUN.model_name, {
        "pre_click_badge": pre_click_count,
        "post_click_badge": _post_badge,
        "click_create_returned": created,
        "click_reason": getattr(click_create, "last_reason", None),
        **_probe,
    })

    await _explain_why_create_would_not_press(page, created)

    credits_js = r"""() => {
        // Only a GENUINE "you can't afford this" signal blocks a submit. Do NOT
        // match the normal "CREDITS REQUIRED: N" cost label — EVERY paid model
        // shows it — nor a stray top-nav "Purchase Credits" button. Matching
        // those falsely failed paid models (Kling v3 / Motion Control) while
        // 800k+ credits sat unused (user-confirmed there is NO confirm dialog).
        // Require an explicit insufficiency phrase in a VISIBLE dialog or alert.
        const INSUFF = /insufficient credits|not enough credits|don'?t have enough|need more credits|out of credits|no credits (?:remaining|left)|purchase more credits/i;
        return Array.from(document.querySelectorAll('[role="dialog"],[role="alert"]'))
            .some(el => VISIBLE(el) && INSUFF.test(el.textContent || ''));
    }"""

    # Immediate rejection check — wait up to 1 s for an error toast, then
    # check for a credits dialog. These are the two ways Create is rejected
    # OUTRIGHT (job never starts), so they must raise BEFORE we register for
    # confirmation — otherwise the watcher would waste its miss-window on a
    # job that provably never began.
    try:
        await page.wait_for_selector('[role="alert"]:visible', timeout=1000)
    except Exception:
        pass
    error_text = await _capture_post_click_error(page)
    # "COULD NOT ASK" MUST NOT READ AS "PLENTY OF CREDITS". This was a bare
    # `except: _credits_immediate = False`, and the exception it swallowed is the likely one —
    # evaluating in a context the credits dialog's own re-render just destroyed. The single case
    # the probe exists to catch was also the case most able to silence it. Asked twice now, and an
    # unanswerable probe is SAID rather than rounded down to "fine": Create is already pressed, so
    # what matters is that no clean credits check is recorded that never happened. (OPEN_DEFECTS A2)
    _credits_immediate = False
    _credits_known = False
    for _attempt in range(2):
        try:
            _credits_immediate = await page.evaluate(with_slot_stop(credits_js))
            _credits_known = True
            break
        except Exception as _ce:
            if _attempt == 0:
                await page.wait_for_timeout(400)
                continue
            print(f"    ⚠️  could not check for a credits rejection ({type(_ce).__name__}) — "
                  f"this is NOT a clean bill. If this model fails, the cause may be credits "
                  f"and not the site.")
    # The warning above IS the record: it lands in the run's console log, which is captured and is
    # what gets read when a result is disputed. Stashing it on RUN was the first instinct and was
    # wrong twice over — RUN uses __slots__ specifically to reject a field nobody declared, so it
    # would have raised on the submit path, and nothing reads such a field anyway. An unread
    # attribute is the exact dead state those __slots__ exist to prevent.
    if _credits_immediate:
        # A GENUINE insufficiency message (NOT the normal "CREDITS REQUIRED: N"
        # cost label — the tightened credits_js above no longer matches that).
        # This tool serves the whole team, so a real "not enough credits" MUST
        # fail honestly, not be swallowed. False positives are already prevented
        # two ways: the cost label is ignored, and the automation can no longer
        # OPEN a spurious credits dialog itself (the credits button is
        # click-blocked), so reaching here means the site truly reported a
        # shortage for whoever is signed in.
        try:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(300)
        except Exception:
            pass
        raise Exception("Insufficient credits — the signed-in account doesn't have enough credits to run this model")
    await _try_to_heal_the_rejection(page, error_text)

    # Create was accepted with NO immediate credits/error rejection. REGISTER for
    # the Usage-History watcher NOW — and from this point we must NEVER raise.
    # WHY: once Create is accepted the job may already be running on the server,
    # so a raise here would trigger run_model's retry loop, which RE-CLICKS Create
    # → DUPLICATE submissions. That is exactly the bug that marked 3 genuine
    # successes as 'failed' and created 3 duplicate generations. The watcher
    # (which reads the real Usage-History status dots) is the AUTHORITATIVE
    # success/failure verdict; the local category-view check below is only a fast
    # POSITIVE confirmation, never a gate that can fail a real success.
    if on_submitted is not None:
        try:
            on_submitted()
        except Exception as _reg_err:
            # This registers the accepted job for the watcher; if it fails the
            # job goes untracked (dashboard stuck 'running', possible duplicate
            # resubmit). save_pending_confirmations now retries file locks and
            # raises on real failure — so surface it here instead of silently
            # swallowing, so a genuine registration failure is at least visible
            # in the log rather than a silent stuck job.
            print(f"  ⚠️  on_submitted registration FAILED for '{RUN.model_name}': {_reg_err} "
                  f"— job may be untracked by the watcher")

    # Local category-view confirmation (best-effort, ~20s). Two accepted signals,
    # both meaning "a generation started right after our Create":
    #   1. a NAME-MATCHED generating card for THIS model, or
    #   2. any NEW generating card over the pre-click baseline (count increase).
    # This is the category-view half of the two-view check; the watcher (usage
    # history) is the authoritative other half. A MISS here is NOT a failure —
    # some models/pages render the "Generating" state in a way the local scrape
    # doesn't catch (e.g. Ideogram: succeeded 3/3 yet the name-match missed it),
    # so we simply DEFER to the watcher rather than false-fail or re-submit.
    # PRIMARY start-confirmation is now the authoritative queue API: the job
    # appears in the account queue (notStarted/inProgress/completed) for this
    # model+category within a second or two of Create, matched exactly the way
    # the watcher matches (closest queuedAt to our submission). That's faster
    # AND more reliable than scraping a category-view "Generating" card — and
    # env-agnostic. The DOM card scrape stays as a secondary signal for when the
    # API is momentarily behind/unavailable. A miss on BOTH is NOT a failure —
    # defer to the background watcher (never raise here).
    _ident = ({"name": search_name, "search_name": search_name,
               "category": category or "", "submitted_at": submitted_iso}
              if search_name and submitted_iso else None)
    confirmed_how = None
    confirmed_how = await _watch_for_the_second_confirmation(page, _ident, pre_click_count, pre_named_count, _named_generating_count)

    if confirmed_how:
        print(f"    generation confirmed started — {confirmed_how}; watcher will verify via Usage History")
    else:
        # No local "Generating" appeared. Clear any transient overlay in case one
        # sat over Create and swallowed the click (only logs if the account menu
        # was genuinely on-screen, which is rare).
        if await _clear_overlays_before_create(page):
            print("    !! account menu was genuinely open over Create — may have blocked the click; cleared it.")
        print("    no local 'Generating' seen in ~20s — checking the queue API before giving up")
        # PRESS CREATE AGAIN when the account queue positively says nothing was submitted.
        #
        # This block used to defer to the watcher and walk away, deliberately: a DOM
        # "Generating" miss is common and harmless, and re-submitting on a false miss would
        # double-charge credits. But the queue API is authoritative — if it answers, and our
        # job is not in it, the click genuinely did not submit. Observed live: AI Avatar's
        # second attempt filled the form correctly, Create reported OK, no job ever
        # appeared, the run gave up — and pressing Create by hand submitted the very same
        # form and it succeeded. So the click, not the form, was the problem.
        #
        # Guarded so it can never fire on a false miss: it needs the identity fields, a
        # queue reply we actually received, and our job absent from every one of its lists.
        if await _resubmit_if_queue_says_nothing_started(page, _ident):
            confirmed_how = "resubmitted after the queue API confirmed nothing had started"
        else:
            print("    deferring to the Usage-History watcher (authoritative)")



async def run_model(page, model, dashboard):
    # No `global` needed any more: the five current-model fields are attributes on RUN,
    # and _LAST_SUBMITTED_TEXT_VALUES is only ever mutated IN PLACE — its declaration
    # here was decorative even before this change.
    name = model['name']
    url_path = model['url_path']
    profile = _MODEL_NAME_PROFILE_OVERRIDE.get(name, model.get('profile', 'generic'))
    model_type = model.get('type', 'T2I')
    # Systemic multi-view routing — SAME rule discovery uses (apply_multiview_upgrade):
    # correct an already-catalogued single-image profile at run time when the
    # model's scanned labels reveal directional view slots / an Image Files
    # dropzone, so models discovered before this rule existed are covered without
    # a re-scan. The explicit override list still wins (checked first). Strictly
    # additive — only upgrades I23D models with the multi-view signal.
    if name not in _MODEL_NAME_PROFILE_OVERRIDE:
        _mv_labels = [t.get('label', '') for t in (model.get('help_tooltips') or [])] + \
                     [s.get('label', '') for s in (model.get('settings') or [])]
        profile = apply_multiview_upgrade(profile, model_type, _mv_labels)
    # Start the stopwatch at the same instant this becomes the current model, so the stages
    # below have somewhere to record into. WITHOUT THIS EVERY STAGE SILENTLY RECORDS NOTHING
    # — the timer returns early when no model has begun. That is exactly the shape of
    # failure this instrumentation exists to expose, and it had already happened once here:
    # the stages were added, the begin() was lost in a later edit, and the whole feature was
    # dead while looking wired. Asserted by its own test now.
    _timing.begin(name)
    # Wrap this page's waits ONCE so every pause is recorded with its file and line.
    _timing.install_wait_tracer(page)
    RUN.begin_model(
        name=name,
        platform_name=model.get('platform_name', name),
        model_type=model_type,
        # Scanned per-field intelligence for the intelligent secondary-text filler:
        # which text boxes this model has + the site's own description of each.
        text_fields=_promote_main_prompt(model.get('text_fields', []) or [], name),
        help_tooltips=model.get('help_tooltips', []) or [],
        # Anything the site submits after this instant belongs to THIS model — the basis of
        # the "did the site submit before we pressed Create" check.
        started_at=time.time())
    # Reset only THIS model's submitted-text record (keyed by name) — the watcher
    # confirms success asynchronously, so other models' pending entries must
    # survive until their own record_success reads them.
    _LAST_SUBMITTED_TEXT_VALUES[name] = {}
    settings = model.get('settings', [])

    dashboard.update(name, 'running')
    start = time.time()

    try:
        # Cancel checks between each slow step so a Cancel click aborts this
        # model within ~1s (at the next step boundary) instead of running it to
        # completion. RunCancelled is caught below (not recorded as a failure)
        # and re-raised for the main loop to stop the whole run.
        _raise_if_cancelled()
        # Navigate with automatic retry on HTTP 5xx / Chrome error pages.
        # _navigate_with_retry raises cleanly if all attempts fail, which
        # bubbles up to the outer except and records a failure for this model.
        # TIMED. This was outside every stage, so it showed up only as "unaccounted" — a
        # median of 4 seconds per model that nothing claimed. The point of the stopwatch is
        # that no part of a model is invisible, and an untimed step is exactly where a
        # regression hides.
        with _timing.stage('navigate'):
            await _navigate_with_retry(page, f"{BASE_URL}{url_path}")
            await _wait_for_page_ready(page, url_path)
            # If auth-redirected away from the target path, navigate again with retry
            if url_path not in page.url:
                await _navigate_with_retry(page, f"{BASE_URL}{url_path}")
                await _wait_for_page_ready(page, url_path)

        # Verify the session is still active before spending time on this model.
        # If the cookie expired mid-run, pause here and wait for re-login.
        with _timing.stage('login'):
            await _ensure_logged_in(page)
        _raise_if_cancelled()

        # Close the nav drawer (if it slid open) and force table view before
        # we start interacting with the page.
        with _timing.stage('select'):
            await ensure_table_view_and_close_nav(page)

            # Select this model (use platform_name if the stored name has a disambiguation suffix)
            await select_model_on_page(page, model.get('platform_name', name))
        _raise_if_cancelled()

        # Run the profile (randomize settings) — the longest step; it checks for
        # Cancel internally at its own loop boundaries too.
        with _timing.stage('fill'):
            await run_profile(page, profile, model_type, name, dashboard, settings=settings,
                              platform_name=model.get('platform_name', name))
        _raise_if_cancelled()

        # Re-assert table view + closed nav drawer right before submitting,
        # in case any interaction above reopened the drawer or flipped the view.
        # Counted against 'create', which is what it is preparing for.
        with _timing.stage('create'):
            await ensure_table_view_and_close_nav(page)

        # Click Create and require a genuinely new local 'Generating' signal
        # (or defer to the watcher if that alone doesn't show up — see
        # _confirm_generation_started's docstring for the full two-check
        # design). Only a credits dialog or an explicit error is a hard
        # local failure. Registration for Usage-History confirmation happens
        # via the on_submitted callback the INSTANT Create is accepted (before
        # the local poll), so a timeout-cancellation during the poll can't
        # strand this submission unregistered — the hidden watcher then
        # promotes 'running' → 'success_pending' → 'success'/'failed'.
        _category = url_path.lstrip('/')
        _submitted_iso = datetime.now().isoformat()
        _search_name = model.get('platform_name') or name  # exact name Usage History shows
        def _register_pending():
            # WHEN THE SITE ACTUALLY TOOK IT, not when we were about to offer it.
            #
            # THE REGRESSION THIS FIXES, and it was mine, from today. _submitted_iso above is
            # stamped just before Create is pressed — and pressing Create can WAIT, for minutes,
            # when the account is at the site's ten-job limit (see _wait_out_the_site_concurrency
            # _cap). On a 3D run every job takes minutes, so the queue is permanently full and
            # that wait is the normal case.
            #
            # Confirmation matches a queue job to a submission by how close their times are, and
            # a ceiling was added today so a generation made much later could not be adopted.
            # Measured from a stamp taken before a multi-minute wait, that ceiling threw away the
            # job that WAS ours: the model then looked absent from the queue, and the rule for a
            # job that vanishes called it a success while it was still generating. Reported as
            # "some of these models are still generating yet they are marked as confimed" and
            # "some of the queue cards not having thumbnails when they are marked as confimed" —
            # one cause, and the second follows from the first, because a generation that has not
            # finished has no picture to find.
            #
            # RUN.last_observed_submit_at is written by the request interceptor the instant a
            # real /api/generate leaves the browser, which is the honest moment. Falls back to
            # the earlier stamp when nothing was observed, so this can only ever be more
            # accurate than before.
            _accepted = _submitted_iso
            try:
                _seen = getattr(RUN, "last_observed_submit_at", 0) or 0
                if _seen > 0:
                    _seen_iso = datetime.fromtimestamp(_seen).isoformat()
                    if _seen_iso > _submitted_iso:
                        _accepted = _seen_iso
            except Exception:
                pass
            add_pending_confirmation(name, _category, _accepted, search_name=_search_name)
        with _timing.stage('create'):
            await _confirm_generation_started(page, on_submitted=_register_pending,
                                              search_name=_search_name, category=_category, submitted_iso=_submitted_iso)
        # Read the stopwatch out here rather than in main()'s retry loop: this is the one
        # point every path through a model's SUBMIT reaches, so a model cannot finish
        # without its timings being recorded.
        try:
            _phases = _timing.finish()
            if _phases:
                dashboard.record_timing(name, _phases)
        except Exception:
            pass          # a stopwatch must never be able to fail a run
        # No fixed throttle between models (speed-first): pacing is handled by
        # the concurrency-aware gating in main() (submit while the account
        # queue is under its concurrentJobLimit), not a blind sleep.

    except RunCancelled:
        # User cancelled mid-model — NOT a real failure. Leave this model's
        # status as-is (it never finished) and re-raise so the main loop stops
        # the whole run cleanly instead of marking it failed or retrying it.
        raise
    except Exception as e:
        duration = time.time() - start
        page_error = await get_page_errors(page)
        error_msg = page_error or str(e)[:150]
        dashboard.update(name, 'failed', error=error_msg, duration=duration)
        raise  # propagate so main() can call diagnose_failure and record_failure







# Pipelining: how many generations to keep in flight at once. The site's own
# cap (queue.concurrentJobLimit) is 10; pipelining is now proven, so we run at
# the full site limit. The main loop submits the next model only while the
# account queue's active jobs (inProgress + notStarted) are under this number.
# NOTE: the single browser still fills one form at a time, so this bounds how
# many jobs may be AWAITING confirmation concurrently, not parallel form-fills.
MAX_CONCURRENT_SUBMISSIONS = 10


















async def _active_job_count(page):
    """How many generations are currently in flight account-wide (inProgress +
    notStarted), read from the authoritative queue API. Returns None if the API
    is unavailable, so the caller can proceed rather than stall. Env-agnostic.
    Used by main()'s pipelined submission gate."""
    q = await _fetch_account_queue(page)
    if q is None:
        return None
    return len(q.get("inProgressJobs") or []) + len(q.get("notStartedJobs") or [])













SUBMIT_DEBUG_FILE = _os.path.join(_ARTIFACTS_DIR, "submit_debug.json")      # beside the run's other diagnostics (B48)

def _write_submit_debug(model_name, data):
    """Temporary diagnostic: captures the exact submit-time page state (prompt
    field content, Create-button inventory, generating-badge before/after the
    click) for each model, so a silent no-submit can be diagnosed live from a
    readable file instead of waiting on buffered stdout."""
    try:
        entries = []
        if _os.path.exists(SUBMIT_DEBUG_FILE):
            try:
                with open(SUBMIT_DEBUG_FILE, encoding="utf-8") as f:
                    entries = json.load(f)
            except Exception:
                # torn-read-ok: a rolling 60-entry diagnostic of the last few submits, kept
                # only because stdout is buffered and unreadable while a run is live. It is
                # already discarding older entries by design; losing it costs nothing.
                entries = []
        entries.append({"time": datetime.now().strftime('%H:%M:%S'), "model": model_name, **data})
        entries = entries[-60:]
        _env_cfg.atomic_write_json(SUBMIT_DEBUG_FILE, entries, default=str)
    except Exception:
        pass





# ─────────────────────────────────────────────
# MAIN RUNNER
# ─────────────────────────────────────────────

async def _drain_delayed_failures(page, dashboard, hints, by_name):
    """Retry every Phase-1 ("main") entry currently sitting in
    delayed_failures.json — up to 2 more real tries each (the original
    submission was attempt 1, so this gives a genuine 3 total, no exceptions).

    CALLED AFTER EVERY MODEL in the main queue loop (not just once at the very
    end) — a watcher-detected "never appeared" / delayed failure used to sit
    unretried until the ENTIRE queue drained, which could be many minutes
    after the failure was actually known. Since the watcher runs concurrently
    and can flag a failure while we're mid-processing a totally different
    model, checking after every single model turn means a flagged failure
    gets its remaining attempts within moments, not at the end of the run.

    `by_name`: the current model-name → model-dict map (caller re-reads
    load_models() once per call site; passed in so this stays cheap to call
    frequently). Only consumes entries that still exist in `by_name` and belong
    to phase "main" — edit-phase entries are left untouched for
    main_edit_test()'s equivalent loop to pick up.
    """
    # THE CLAIM AND ITS ORDER LIVE IN oa_learning, shared with the edit round's drain, so the
    # suites that check this can call it rather than re-enact it.
    delayed, _rest = claim_delayed(load_delayed_failures(), "main", by_name)
    if not delayed:
        return hints
    save_delayed_failures(_rest)  # claim these before retrying, so nothing double-processes them

    print(f"\n{'═'*40}")
    print(f"Retrying {len(delayed)} delayed-failure model(s) immediately...")
    print(f"{'═'*40}")
    for entry in delayed:
        if _stop_requested():
            # Leave the stop flag SET (do NOT clear it) so the CALLER's own
            # _stop_requested() check sees it and actually ends the run — clearing
            # it here silently swallowed the Stop, and the main queue then kept
            # submitting because its next stop check found no flag. Same rule as
            # the RunCancelled branch below (which deliberately leaves it set).
            print("\n!! Stop requested — cancelling remaining delayed retries.")
            break
        name = entry["name"]
        model = by_name[name]
        # Respect the per-run attempt cap — a genuinely broken/flaky model must
        # not be resubmitted forever (this is what burned credits before).
        if _model_fail_counts.get(name, 0) >= MAX_MODEL_ATTEMPTS:
            print(f"  ⏭  Skipping retry of '{name}' — already hit the {MAX_MODEL_ATTEMPTS}-attempt cap this run.")
            # GIVING UP IS A VERDICT. This used to `continue` on a model still marked
            # 'waiting', so the run ended reporting it as never attempted and its real
            # error — the site's own words, three attempts running — went nowhere.
            _giving_up = entry.get("error") or _LAST_ATTEMPT_ERROR.get(name)
            if _giving_up:
                try:
                    dashboard.update(name, "failed",
                                     error=f"{_giving_up} (gave up after "
                                           f"{MAX_MODEL_ATTEMPTS} attempts)")
                except Exception:
                    pass
            continue
        print(f"  ↻ Retrying '{name}' (attempt {_model_fail_counts.get(name,0)+1}/{MAX_MODEL_ATTEMPTS}): {entry.get('error','')[:80]}")
        # Computed BEFORE the try so the timeout handler can name the limit it hit.
        #
        # A RETRY GETS AT LEAST WHAT THE FIRST ATTEMPT GOT. This used to cap at 150s, which
        # threw away the headroom the policy had just granted: a 3D model is allowed 210s (and
        # video/LoRA 180s), so anything slow enough to need retrying was handed LESS time than
        # the attempt that had already failed, and could only fail again the same way. That is
        # what killed Meshy v6 (Multi Image) — "Timed out on retry after 150s", on a model
        # whose own budget is 210s and which uploads several images before it can even submit.
        #
        # The other retry path (the pending-retries drain) already escalates by half again;
        # they now agree, and the shape of the failure — a model that times out repeatedly at
        # exactly the cap — cannot come from us shortening its clock.
        _to = int(_get_model_timeout(model, hints) * 1.5)
        _retry_started = time.time()
        try:
            await _submit_with_a_hard_ceiling(page, model, dashboard, _to)
            # Submitted + start-confirmed only — the WATCHER decides success/fail
            # (started != succeeded under pipelining). Do NOT record_success here:
            # that false "recovery" reset is exactly what let a broken model retry
            # forever. If it fails again the watcher re-counts it against the cap.
        except RunCancelled:
            # Cancel during a delayed-failure retry — stop draining and return.
            # The stop flag stays set, so the main loop's own stop check ends the
            # run on its next pass.
            break
        except asyncio.TimeoutError:
            # A TIMEOUT IS NOT A BLANK FAILURE, AND IT IS NOT ALWAYS A FAILURE.
            #
            # asyncio.TimeoutError stringifies to the EMPTY STRING, so this used to fall into
            # the generic handler below: the model was recorded as failed with no reason at
            # all, its type came out UNKNOWN, and — because nothing told the dashboard — its
            # card sat on "Generating…" for the rest of the session. It appeared in neither
            # the succeeded nor the failed count, so a finished run was headlined "Stopped
            # after 19 of 20", and on the next app start the whole run's results were
            # discarded because something was still "running". One silent branch, four
            # visible symptoms. main() has handled this correctly 700 lines away the whole
            # time; this drain did not.
            #
            # And the guard main_edit_test already has: if the model DID register a pending
            # confirmation then Create WAS accepted and the job is genuinely running on the
            # site — our local wait is what expired. Marking that failed would contradict the
            # watcher and could send a second submission at a job already in flight.
            _submitted = any(p.get("name") == name for p in load_pending_confirmations())
            if _submitted:
                print(f"  ⏳ '{name}' retry submit-wait timed out, but it DID submit — "
                      f"leaving the outcome to the watcher.")
            else:
                _model_fail_counts[name] = _model_fail_counts.get(name, 0) + 1
                err = f'Timed out on retry after {_to}s — model may be unavailable'
                try:
                    dashboard.update(name, 'failed', error=err,
                                     duration=time.time() - _retry_started)
                except Exception:
                    pass
                await diagnose_failure(page, name, err)
                hints = learn_from_failure(hints, name, err, _to)
        except Exception as e:
            # Didn't even submit — count it against the cap and record the error.
            _model_fail_counts[name] = _model_fail_counts.get(name, 0) + 1
            # NEVER a blank reason. Some exceptions carry no message at all, and a failure
            # with an empty error reads on the card as a failure with no explanation and
            # classifies as UNKNOWN, which is the one bucket nothing can learn from.
            err = str(e) or f'{type(e).__name__} while retrying (no message given)'
            try:
                dashboard.update(name, 'failed', error=err,
                                 duration=time.time() - _retry_started)
            except Exception:
                pass
            await diagnose_failure(page, name, err)
            hints = learn_from_failure(hints, name, err, 0)
        for _ in range(2):
            if _stop_requested():
                break
            await page.wait_for_timeout(500)
    return hints










def _install_dialog_autodismiss(context):
    """Dismiss any native browser dialog the moment it appears, on every tab.

    THE reason a run can come to a dead stop after someone touches the automation's own
    window: while an alert / confirm / "leave site?" box is on screen, Playwright blocks
    EVERY call to that page — clicks, reads, even closing it — and waits forever. Nothing
    in the run is broken; it is simply stuck behind a box no code was watching for. Once
    an unhandled dialog exists, Playwright's own default is to keep it open.

    Handled at the CONTEXT level, so tabs opened later are covered too, and it prints what
    it dismissed rather than swallowing it silently — a beforeunload we auto-accepted is
    worth seeing in the log.
    """
    def _on_dialog(dialog):
        try:
            kind, text = dialog.type, (dialog.message or "")[:120]
            print(f"  auto-dismissed a browser '{kind}' dialog so the run could carry on"
                  + (f": {text}" if text else ""))
            # accept() for a leave-page prompt (staying would strand us mid-navigation),
            # dismiss() for everything else — declining is the safer default for anything
            # asking us to confirm an action we did not initiate.
            asyncio.ensure_future(dialog.accept() if kind == "beforeunload"
                                  else dialog.dismiss())
        except Exception:
            pass

    try:
        context.on("dialog", _on_dialog)
    except Exception:
        pass


async def _finishing_step(coro, seconds, what):
    """Await one end-of-run tidy-up step, giving up after `seconds`.

    Every step between "the queue is done" and "print the summary" talks to the browser,
    and a wedged browser makes those awaits hang FOREVER. try/except does not help: it
    catches errors, not a call that simply never returns.

    That cost a whole run's report. The user clicked Create by hand in the automation's own
    window mid-run, which left a dialog on the page; Playwright then blocked on the next
    page call, and because the summary and the Slack post come after these steps, neither
    ever ran even though every result had already been recorded. A run that has finished its
    work must always finish reporting it.

    Returns the step's result, or None if it timed out or failed — every caller here is
    best-effort by design.
    """
    try:
        return await asyncio.wait_for(coro, timeout=seconds)
    except asyncio.TimeoutError:
        print(f"  ⚠️  gave up trying to {what} after {seconds}s — finishing the run anyway")
    except Exception as _e:
        print(f"  ⚠️  couldn't {what}: {str(_e)[:120]}")
    return None


async def _set_auth_phase(page, allow):
    """Whether the user's own click on the account control is permitted right now.

    The guard that blocks that control exists because the account menu opens OVER the Create
    button and swallowed the click mid-run. But during a login wait, that same control is the
    one thing the user MUST be able to press. So it is phase-aware rather than absolute:
    allowed while waiting to sign in, blocked for the rest of the run.

    Kept in localStorage because the OAuth redirect round-trip throws away everything else —
    see _BLOCK_ACCOUNT_CLICKS_JS, which reads it.
    """
    try:
        await page.evaluate(
            "(v) => { try { localStorage.setItem('__otoyAuthAllowed', v); } catch(e){} }",
            '1' if allow else '0')
    except Exception:
        pass


async def _ensure_signed_in(page, context, already_logged_in, what="automation", reopen=None):
    """Return once the browser is signed in, waiting for the user if it is not.

    Returns (signed_in, page) from EVERY exit — a bare bool here crashes the caller's unpack.

    ONE COPY, TWO CALLERS. The main run and the edit round each had their own version of this,
    identical apart from the wording. They had already drifted: the edit round's copy never
    shared the session afterwards, so signing in during an edit round taught nothing to any
    other browser and the user was asked again next time. `what` covers the only real
    difference between them.

    THE SIGN-IN IS SHARED IN BOTH DIRECTIONS. Whether the session was already active or the
    user has just typed it in, it is written to the shared jar afterwards. Sharing has to work
    both ways or they are still asked twice, just in the other order — see browser_session.
    """
    if already_logged_in:
        await _set_auth_phase(page, False)   # run phase: keep the account control blocked
        try:
            await _bsess.save_async(context, "session already active")
        except Exception:
            pass
        print("Session active — starting automatically, no login needed.")
        # THE PAGE COMES BACK HERE TOO. This early exit kept the old single-value contract
        # after the other one gained a page, so `already_logged_in, page = await ...` raised
        # "cannot unpack non-iterable bool" five seconds into every run whose session was
        # already active — which is every run after the first. The browser opened and the
        # crash closed it, so it read as the browser force-closing rather than as a crash.
        # The page is unchanged on this path; it is returned so both exits have one shape.
        return True, page

    # A VISUAL overlay, not just console text. This console is a different window from the
    # browser the user is looking at, which is exactly the gap that caused the confusion when
    # switching to an environment they had not signed into: the script was correctly waiting,
    # and nothing in the BROWSER said so.
    #
    # Nothing can be typed into a window minimized to the tray, so come out of it BEFORE
    # asking — see _surface_for_login.
    _surface_for_login("waiting for you to sign in")
    print("\nBrowser opened. Please log in to OTOY Studio in the browser window.")
    print(f"{what[:1].upper()}{what[1:]} will start automatically once you are logged in...")
    await _set_auth_phase(page, True)    # login phase: let the user click Sign in
    await _show_the_login_overlay(page)

    # THE SHARED WAIT — see login_overlay.wait_until_signed_in. This was the fourth copy of
    # the same polling loop; the sharing of the session on the way out lives there now, for
    # every caller, rather than being remembered separately in each. The only thing that stays
    # here is the auth phase, which is this browser's own concern: the account control has to
    # stay clickable while the user is signing in and blocked for the rest of the run.

    async def _keep_the_account_control_clickable():
        await _set_auth_phase(page, True)   # re-asserted each cycle: reloads and the OAuth
                                            # redirect both throw it away

    # THE PAGE CAN CHANGE UNDERNEATH THIS WAIT, in exactly one case: the gate refused the login
    # this browser was opened with, a new one was saved, and the only way it can take effect is
    # a new browser. The wait hands us that page back through this holder, so the two lines
    # after it — and main's own `page` — talk to the browser that exists rather than the one
    # that was closed. Without it they would be addressing a dead context, quietly.
    _newest = {"page": page}

    async def _reopen_with_the_new_login():
        _newest["page"] = await reopen()
        return _newest["page"]

    already_logged_in = await wait_until_signed_in(
        page, context, redraw=_keep_the_account_control_clickable, why=what,
        reopen=(_reopen_with_the_new_login if reopen is not None else None))
    page = _newest["page"]

    await _set_auth_phase(page, False)   # signed in → block the account control for the run
    try:
        await page.evaluate(_LOGIN_OVERLAY_REMOVE_JS)
    except Exception:
        pass
    # The session is cached now, so the tray may behave normally again: this run stayed
    # visible only for as long as it needed something from the user.
    _login_wait_finished()
    print(f"Logged in — starting {what}!\n")
    # The page comes back too, because it may not be the one that went in — see the holder
    # above. main keeps its own `page` in step through the returned value.
    return already_logged_in, page


def _announce_run(slow_mo):
    """The opening banner, lifted out so the two things that matter next are not buried."""
    print("=" * 50)
    print("OTOY Model Automation")
    print(f"Starting at {datetime.now().strftime('%H:%M:%S')}")
    if slow_mo:
        print(f"[SLOW MODE] slow_mo={slow_mo}ms — for testing only")
    print("=" * 50)


def _clear_last_runs_state():
    """Everything a NEW run must not inherit from the last one.

    Gathered into one place because that is exactly what it is: a set of individually obvious
    lines that is easy to leave one out of. Each has a real bug behind it.

    THE STOP FLAG. The server removes it before launching us, but a hard kill — crash, power
    loss, Task Manager — leaves stop_automation.flag on disk, and a direct
    `python otoy_automation.py` has nothing else to clear it. The very first stop check would
    then abort the run before a single model ran, indistinguishable from the user pressing
    Stop. A brand-new run has, by definition, no pending stop request.

    THE IN-FLIGHT TRACKING. A leftover delayed-failure or pending-confirmation entry gets
    picked up early by the in-loop drain and submitted OUT of the visible queue order — the
    "model #8 generates 2nd" bug. This does NOT affect live drag-reorder: the main loop
    re-reads the queue before every pick, so reordering cards mid-run still takes effect at
    once.
    """
    RUN.reset_for_run()          # nothing may read the PREVIOUS run's current model
    _clear_stop_flag()
    _model_fail_counts.clear()   # fresh per-run attempt tally (see MAX_MODEL_ATTEMPTS)
    _clear_thumb_cache()         # last run's cached thumbnails; this run's replace them
    save_delayed_failures([])
    save_pending_confirmations([])


def _load_queue_and_history():
    """What to run, and what previous runs learned about it.

    Returns (models, hints, dashboard) — or (None, None, None) when the queue is empty, which
    is not an error, just nothing to do.
    """
    models = load_models()
    if not models:
        print("\nNo active models to run. Exiting.")
        return None, None, None
    print(f"\nLoaded {len(models)} active models")
    # THE LOCAL QUOTA, sized to this exact queue: at most 25% of the models the owner is
    # about to count may roll local. Dice alone deal 6-7 locals to a 25-model run every
    # third night, and the owner counts per run, not in expectation (2026-08-24).
    set_local_roll_quota(len(models))
    _load_model_requirements()
    _build_constraint_sets()   # tooltip + learned numeric field limits (proactive clamp)

    hints = load_hints()
    if hints:
        print(f"Loaded hints for {len(hints)} model(s) from previous runs")
        for name, h in hints.items():
            cf = h.get('consecutive_failures', 0)
            to = h.get('timeout_override')
            if cf >= MAX_CONSECUTIVE_FAILURES:
                print(f"  ! '{name}' -- {cf} consecutive failures, will be skipped")
            elif to:
                print(f"  ^ '{name}' -- using learned timeout of {to}s")

    dashboard = Dashboard(models)
    if PHASE.resume_from:
        # The finished half of the interrupted run comes onto the board BEFORE the first
        # write, so the interface never sees a run that looks like it started from zero.
        dashboard.seed_from_interrupted(PHASE.resume_from)
    print(f"Log file: {DASHBOARD_LOG_FILE}\n")
    return models, hints, dashboard


# SHUT THE WATCHER DOWN AND READ THE FINAL BALANCE.
#
# The watcher owns a hidden browser of its own and is the sole source of both "did it start"
# and "did it finish" for every model, so it is stopped only once the queue and every retry
# are genuinely done — and it is asked to stop before its browser is closed, or the close
# races the request it is mid-way through.
#
# EVERY STEP HAS A DEADLINE. A finishing step that hangs holds a COMPLETED run open forever,
# with the app showing "running" and the user unable to start another. Each is given a limit
# and the run carries on without it rather than waiting.
#
# The balance is read now, at the true end. Against the figure frozen at run start, the drop
# between the two is the real credits spent — in the same unit as the pre-run estimate, which
# is the only way the two numbers can be compared at all.
async def _stop_the_watcher_and_read_the_balance(page, dashboard, watcher_stop,
                                                 watcher_task, current_watcher_browser):
    """Stop the watcher, close ITS browser, and read the final credit balance.

    THE BROWSER IS FETCHED AFTER THE WAIT, NOT PASSED IN, and that is the whole point of the
    callable. This used to take the browser itself — evaluated at the call site, before the
    30-second wait below. The watcher relaunches its own browser when its page dies, rebinding
    the caller's variable through `nonlocal`, and a relaunch can land during exactly that wait
    (it is bounded at 120s, so a watcher caught mid-relaunch does not even finish inside the
    30). The snapshot then named the DEAD browser: closing it was a no-op, and the live
    Chromium was left running with nothing left to close it.
    """
    watcher_stop.set()
    try:
        await asyncio.wait_for(watcher_task, timeout=30)
    except Exception:
        pass
    # Read it NOW — after the watcher has stopped and any in-flight relaunch has settled.
    watcher_browser = current_watcher_browser()
    if watcher_browser is not None:
        await _finishing_step(watcher_browser.close(), 60, "close the watcher browser")

    # Credits-awareness: refresh the balance now that the run is genuinely
    # done — combined with the frozen credit_balance_start (captured at run
    # start), the drop between the two is the real "credits spent this
    # run," in the same unit as the pre-run estimate. Best-effort.
    _bal_end = await _finishing_step(_read_credit_balance(page), 60, "read the credit balance")
    if _bal_end is not None:
        dashboard.set_balance(_bal_end)



# CACHE THE RESULT PICTURES, CLOSE THE BROWSER, AND KEEP OR DISCARD THE VIDEO.
#
# Everything after the report has been sent. The order matters and is not arbitrary:
#
#   1. PICTURES FIRST, while the browser is still open — they are fetched through the signed
#      session, and the links expire in about three days. Skipped for a cancelled run, and
#      skipped when the environment is about to switch back (those results are cleared anyway,
#      so caching them is work thrown away).
#   2. THE VIDEO PATHS ARE COLLECTED BEFORE THE CLOSE, because the recording is only finalised
#      when the context closes and the paths are unreachable afterwards.
#   3. THEN the browser closes, under a deadline like every other finishing step.
#   4. A RUN WITH NO FAILURES DELETES ITS RECORDING. The video exists to explain a failure; a
#      clean run's is dead weight, and these are large.
#
# The draining flag is released last: it is what tells the desktop shell the browser is finally
# nobody's, and letting go of it early invites a new run to start on top of this one.
async def _finish_up_and_close(page, context, dashboard, cancelled):
    _skip_thumbs = _os.environ.get("OTOY_SKIP_LOCAL_THUMBS") == "1"
    if _skip_thumbs:
        print("  [result-links] skipped — this run's results are cleared when the "
              "environment hands back, so local previews would be discarded unseen")
    if not cancelled and not _skip_thumbs:
        # 5 minutes is a CEILING, not a wait. This already breaks out the moment every
        # preview has been found, so a run whose thumbnails render promptly ends
        # promptly — which is what was wanted.
        #
        # It was briefly cut to 30s to make the end of a run quick. That was the wrong
        # lever: it did not make the common case faster (that was already fast), it just
        # made it give up on previews that were still coming. The reason a run could sit
        # here for minutes is a single model whose thumbnail never renders at all — the
        # loop kept retrying that one until the ceiling while everything else was long
        # since done. That is fixed where it belongs, in the give-up rule below.
        await _finishing_step(_backfill_all_result_urls(page, dashboard), 5 * 60,
                              "backfill result links and previews")

    # Failure-only video retention: the session recording exists to debug
    # failures. If every model succeeded there's nothing to debug — delete
    # this session's videos instead of letting run_videos-style bloat
    # accumulate (5.2GB before this policy existed). Paths must be
    # captured BEFORE context.close(); the files are finalized after.
    _session_video_paths = []

    async def _collect_video_paths():
        out = []
        for _pg in context.pages:
            if _pg.video:
                out.append(await _pg.video.path())
        return out
    _session_video_paths = await _finishing_step(
        _collect_video_paths(), 60, "collect the session video paths") or []

    if await _finishing_step(context.close(), 45, "close the browser") is None:
        # Timed out. Leaving it open strands a browser window on screen for the rest
        # of the session — reported live — so end it the blunt way instead.
        _force_close_browser()
    # Main-run browser is fully closed → profile is free. Clear the marker so
    # the edit run can safely launch its own browser now.
    try:
        if _os.path.exists(MAIN_BROWSER_FLAG):
            _os.remove(MAIN_BROWSER_FLAG)
    except Exception:
        pass
    # The profile is genuinely free now, so stop claiming it. Deliberately BEFORE
    # set_phase('complete'): 'complete' is what lets an edit round be launched, and it
    # must not arrive while something is still saying the profile is busy.
    _release_draining_flag()

    # NOW say it is complete — this is what fires the completion popup.
    #
    # Deliberately here, after the browser has actually closed, rather than when the
    # results became final. The popup appearing while the browser was still on screen,
    # the environment still switched, and Slack still silent was the reported problem:
    # it announced an ending that had not happened yet, and then nothing moved for
    # minutes. From this point there is nothing left but deleting videos, so the popup,
    # the environment handback and the Slack report all land together.
    # A model that was tried and never reached a verdict gets one now, so the failure list,
    # the write-up and the Slack report all carry its real error instead of a silence.
    dashboard.set_phase('complete')

    _had_failures = any(r.get('status') == 'failed' for r in dashboard.results.values())
    if not _had_failures:
        for _vp in _session_video_paths:
            try:
                _os.remove(_vp)
            except OSError:
                pass
        if _session_video_paths:
            print(f"  Zero failures — deleted {len(_session_video_paths)} session video(s).")
        dashboard.videos = {"kept": 0, "deleted": len(_session_video_paths),
                            "folder": _VIDEO_DIR}
    else:
        # Something failed, so the footage is the evidence. Say how much and where, because a
        # recording nobody knows about is a recording nobody watches.
        dashboard.videos = {"kept": len(_session_video_paths), "deleted": 0,
                            "folder": _VIDEO_DIR}
    try:
        dashboard.flush_log()
    except Exception:
        pass



# RETRY WHAT FAILED, UNTIL NOTHING NEW COMES BACK.
#
# ROUNDS, NOT ONE PASS. A retry can itself fail and become a fresh delayed failure, so the
# drain is repeated until a round produces nothing new — bounded by the same per-model attempt
# cap the rest of the run uses, so a model that genuinely cannot succeed stops rather than
# looping.
#
# THE HALF-HOUR DEADLINE IS A BACKSTOP, not the normal exit. It exists for a site that keeps
# handing back fresh failures indefinitely; in an ordinary run the loop ends because there is
# nothing left to retry.
#
# Interruptible at the top of every round: a Stop pressed during a long retry phase should not
# have to wait out a generation.
async def _retry_the_failures_until_dry(page, dashboard, hints, cancelled):
    # RETURNS hints, AND THAT IS THE WHOLE POINT OF THE SIGNATURE.
    # The learning writers return the dict they were handed — today the SAME object, mutated in
    # place (the earlier wording here, "returns a new dict rather than mutating", was wrong; see
    # tests/test_a_parked_model_still_learns) — and every caller threads that return so the
    # contract holds whatever a future writer does. With no return here, a caller that trusted
    # the contract would keep the dict from before this ran. With no return, every
    # timeout escalation, accepted format and learned constraint discovered during the main run's
    # final retry rounds was thrown away at the closing brace. The app re-learned them the next
    # night, by failing the same way again.
    #
    # The edit round's twin, `oa_edit_round._retry_the_edit_failures`, returns hints and carries a
    # comment explaining exactly this trap. The main run — the one every user exercises — did not.
    # That is this project's recurring shape: the fix lands on one of a pair and the duplication
    # hides that the other still has the bug.
    _retry_round = 0
    _retry_all_deadline = time.time() + 30 * 60
    while not cancelled and _retry_round < MAX_MODEL_ATTEMPTS:
        if _stop_requested() or time.time() > _retry_all_deadline:
            break
        delayed_now = [d for d in load_delayed_failures() if d.get("phase", "main") == "main"]
        if not delayed_now:
            break
        _retry_round += 1
        if _retry_round > 1:
            print(f"\n  a retry failed while being confirmed — going again "
                  f"(round {_retry_round}), {len(delayed_now)} model(s) still have attempts left")
        hints = await _drain_delayed_failures(page, dashboard, hints, {m['name']: m for m in load_models()})

        # Wait for what was just resubmitted BEFORE deciding whether to go round
        # again. This wait has to live inside the loop: the whole point is that a
        # failure discovered during it gets another attempt, and the next round can't
        # judge anything until the watcher has had time to report.
        #
        # (It also fixes an older bug, kept fixed here: the retry loop resubmits models
        # through add_pending_confirmation() like any other submission, and without a
        # wait afterwards the code went straight to shutting the watcher down and
        # declaring 'complete'. Seven of fifteen models in one overnight run stuck at
        # 'running' forever that way, most of which had actually succeeded.)
        _retry_names = {e["name"] for e in delayed_now}
        if [d for d in load_pending_confirmations() if d["name"] in _retry_names]:
            print(f"\n{'═'*40}")
            print("Delayed-failure retries submitted — confirming before finishing...")
            print(f"{'═'*40}")
            # Shorter bound than the main drain (10 min, not 40) since this only ever
            # covers a handful of retried stragglers, not the whole queue.
            _retry_drain_deadline = time.time() + 10 * 60
            while time.time() < _retry_drain_deadline:
                if _stop_requested():
                    break
                _still = [d for d in load_pending_confirmations() if d["name"] in _retry_names]
                if not _still:
                    break
                print(f"  ...{len(_still)} retried generation(s) still pending confirmation")
                await asyncio.sleep(30)
    return hints



# WAIT FOR THE GENERATIONS THAT ARE STILL RUNNING.
#
# The queue being submitted is not the run being finished: a generation continues on the site
# after Create returns, and the watcher confirms it minutes later. This is the wait for the
# last of those, and without it a run reports its own results before the site has produced
# them — which reads as failures that are not failures.
#
# THE DEADLINE IS PER-RUN, not per-model, and it is a backstop: the loop normally ends the
# moment nothing is pending. What it prevents is one wedged generation holding a finished run
# open indefinitely.
#
# Skipped entirely for a cancelled run — there is nothing to wait for, and making someone who
# pressed Stop wait out a drain is the opposite of what Stop means.
async def _wait_for_the_last_generations(page, dashboard, hints, cancelled):
    if not cancelled:
        print(f"\n{'═'*40}")
        # THE STATISTIC THE OWNER COUNTS, printed by the run itself: every landing and
        # its mechanism, per model against its roll, with a LEAK line for any mismatch.
        try:
            print_media_census(rolls=_MODEL_MEDIA_ROLL)
        except Exception:
            pass
        print("Main queue complete — confirming delayed results in the background...")
        print(f"{'═'*40}")
        _drain_deadline = time.time() + 40 * 60
        # Check the shared pending list every 5s (NOT 60s) so the run
        # finishes promptly once the background watcher has confirmed
        # everything — the watcher resolves on its own ~12s cycle, so a 60s
        # re-check here just added up to ~55s of dead wait at the end of
        # every run for no reason. Pure responsiveness; reliability is
        # entirely the watcher's job and is unchanged.
        # The drain's four clocks, set together because they start together.
        _last_pend, _last_reload = None, 0.0
        _last_beat = _stuck_since = time.time()
        # WHAT THE OWNER SEES IS THE BOARD, so the board is what this waits on.
        #
        # This asked only `load_pending_confirmations()`, which is the list of generations whose
        # confirmation is outstanding — a different thing from the set of CARDS with no verdict.
        # A row can sit at 'running' or 'success_pending' with nothing in that list, and then
        # the drain ends, the completion popup fires, and the report goes out while four cards
        # are still spinning with no thumbnail. Reported exactly that way: "My run just ended
        # before all of the generations had completed, the 'success pop up' popped up and not
        # all of the queue cards even have thumbnails because they were still generating."
        # The board it ended on had three at success_pending and one still at running.
        #
        # Two sources of truth for "is this run finished" is one too many. It finishes when
        # neither has anything left.
        _unsettled_since, _last_unsettled = time.time(), None
        while time.time() < _drain_deadline:
            _pending = load_pending_confirmations()
            _unsettled = [n for n, r in (dashboard.results or {}).items()
                          if (r or {}).get('status') in ('running', 'success_pending')]
            if _unsettled != _last_unsettled:
                _last_unsettled, _unsettled_since = _unsettled, time.time()
            if _stop_requested() or (not _pending and not _unsettled):
                break
            # A WEDGED CARD MUST NOT HOLD A FINISHED RUN OPEN. With nothing pending and the
            # board unmoved for six minutes, the rest will not resolve by waiting — and
            # _settle_the_books_on_unfinished states them honestly rather than as passes.
            if not _pending and time.time() - _unsettled_since > 6 * 60:
                print("  ...%d card(s) have not moved in six minutes and nothing is pending — "
                      "finishing, and they will be reported as unconfirmed rather than passed"
                      % len(_unsettled))
                break
            # Cosmetic refresh of the (now-idle) generating browser so the
            # site's stale "Generating" rows (a known site display bug)
            # don't visibly pile up while the user watches. Throttled to at
            # most once every ~30s so the frequent 5s pending-checks don't
            # reload the page constantly. Best-effort/guarded; the separate
            # watcher browser's own per-cycle reload keeps confirmations
            # correct regardless.
            if time.time() - _last_reload > 30:
                try:
                    await page.reload(wait_until="domcontentloaded", timeout=15000)
                except Exception:
                    pass
                _last_reload = time.time()
            if len(_pending) != _last_pend:  # only log when the count changes, not every 5s
                print(f"  ...{len(_pending)} generation(s) still pending confirmation")
                _last_pend, _stuck_since = len(_pending), time.time()

            # A SECOND CONFIRMER, because this wait had no way of knowing the first one was
            # gone. Reported as the run sitting there with nothing generating and nothing
            # remaining, taking five to ten minutes to admit it was finished — the watcher's
            # browser had died, so the pending list nothing else could clear was the only thing
            # holding the run open, and this loop would have waited its full forty minutes.
            #
            # The watcher itself now confirms without a browser, which covers a dead PAGE. This
            # covers a dead TASK: asking the site is one authenticated request and needs nothing
            # from either browser, so the drain can simply ask for itself. Once every two
            # minutes of no movement, not on every five-second tick — it is a safety net, not a
            # second poller competing with the first.
            if time.time() - _stuck_since > 120:
                _stuck_since = time.time()
                print("  ...nothing has been confirmed for two minutes — asking the site "
                      "directly, in case the watcher is not answering")
                await confirm_without_a_browser(dashboard, hints)
            # SAY THAT WE ARE STILL HERE, on a timer rather than only when something changes.
            #
            # The run log's end_time is written on every save, and a save happens when a MODEL'S
            # STATUS changes. During the drain nothing changes for as long as the last generation
            # takes — Sora v2 [Pro] ran for sixteen minutes after the queue emptied. The
            # dashboard treats a log older than two minutes as stale and stops believing the run
            # is active, so the header swapped Cancel for "Start Run" while a generation was
            # still in flight and this process still owned the browser. Pressing it starts a
            # second run.
            #
            # The interface now also trusts the drain FLAG, which cannot go stale, so this is the
            # second of two independent answers rather than the only one. It is worth having on
            # its own account: the elapsed readout is computed from this timestamp too, so
            # without it a long drain shows a time that stopped moving.
            if time.time() - _last_beat > 30:
                try:
                    dashboard._save_log(force=True)
                except Exception:
                    pass
                _last_beat = time.time()
            # Retry delayed failures RIGHT HERE, inside the wait — not only
            # after it. Otherwise a model that fails during the drain has to
            # wait for every OTHER still-pending job (e.g. a 3-minute 3D
            # generation) to finish confirming before it even gets its next
            # try. Interleaving it means the failed model retries within
            # seconds of being flagged, regardless of what else is slow.
            if not _stop_requested():
                # "DUE" MUST MEAN WHAT THE DRAIN MEANS — the same defect the edit round
                # had, in the run everyone uses. _drain_delayed_failures only consumes
                # entries whose model is still in `by_name` and returns immediately when
                # none are; this test asked only about the phase. A note naming a model no
                # longer in the queue — removed from it, or left by an earlier run —
                # therefore sent us round this loop with nothing consumed and no sleep: a
                # tight loop for the full forty minutes at the very end of a run, pegging a
                # core and starving the watcher whose confirmations it is waiting for.
                #
                # Matching the conditions removes the cause; the sleep before `continue`
                # removes the class.
                _by_name_now = {m['name']: m for m in load_models()}
                _dl_now = [d for d in load_delayed_failures()
                           if d.get("phase", "main") == "main" and d.get("name") in _by_name_now]
                if _dl_now:
                    hints = await _drain_delayed_failures(page, dashboard, hints, _by_name_now)
                    await asyncio.sleep(2)
                    continue  # re-check pending immediately after resubmitting
            await asyncio.sleep(5)



# RUN ONE MODEL, WITH ITS RETRIES. Returns (cancelled, hints).
#
# Every attempt for a single model lives here, and the reason it is attempts rather than one
# try is that most failures on this site are not the model's fault: a transient server error, a
# slow upload, a rejection whose own message names the fix. The loop stops the moment one
# succeeds.
#
# WHAT DECIDES WHETHER TO GO AGAIN:
#   * a TRANSIENT error retries — that is the site having a moment, not the model failing;
#   * a DETERMINISTIC rejection does not retry blindly. The self-heal gets a chance first,
#     because repeating an identical submission burns an attempt to learn nothing;
#   * a TIMEOUT is put on the timeout-retry queue rather than failed outright, and gets a
#     longer deadline on the second pass — models legitimately differ by minutes.
#
# THE ATTEMPT CAP IS PER MODEL and shared with the rest of the run, so a model that genuinely
# cannot succeed stops costing credits instead of looping.
#
# BOTH RETURN VALUES MATTER. `cancelled` because a Stop pressed mid-model has to stop the queue
# too, and `hints` because the learning writers return the dict and every caller threads that
# return (they mutate in place today — the older "rebinds" wording here was wrong — but the
# contract is the return, and a version that dropped it would lose everything this model
# learned the moment a writer ever did rebind).
async def _site_already_generating(page, since_ts):
    """The id of a job the SITE already holds for the current model, queued since `since_ts`.

    Asked before a retry, because "our attempt reported an error" and "the site did not start a
    generation" are not the same fact, and the gap between them is billable. A model can be
    rejected on screen and queued anyway — observed on Kling Video o3 [4k] Reference, whose form
    complained about an unsupported file type and whose job appeared two seconds later.

    MATCHED ON THE SITE'S OWN NAME, never the catalog's. The catalog carries a "[I2V]"-style
    suffix the website has never shown, so comparing that to what the queue reports matches
    nothing and hands back a confident "no job" for every model that has one — which would make
    this read as safe while doing nothing at all.

    Returns None when the queue cannot be read. That is deliberately the same answer as "no job
    found": this guard exists to PREVENT a press, and a guard that blocks work whenever the
    network hiccups would cost more than the thing it is preventing.
    """
    site_name = (RUN.platform_name or RUN.model_name or "").strip().lower()
    if not site_name:
        return None
    # SWALLOWED HERE, not left to the caller. The docstring above promises None when the queue
    # cannot be read, and the first version promised it while letting the exception straight out
    # — safe only because the one existing call site happened to wrap it. A guard on the submit
    # path that can throw is a guard that will one day fail a submission it was added to protect.
    try:
        q = await _fetch_account_queue(page)
    except Exception as e:
        print(f"    (could not ask the site whether it already has a job for this model: "
              f"{str(e)[:80]} — proceeding)")
        return None
    if not q:
        return None
    since_ms = since_ts * 1000
    for bucket in ("inProgressJobs", "notStartedJobs", "completedJobs", "failedJobs"):
        for j in (q.get(bucket) or []):
            if (j.get("model") or j.get("label") or "").strip().lower() != site_name:
                continue
            queued = (j.get("timestamps") or {}).get("queuedAt") or j.get("timestamp")
            # A job from BEFORE this model's work began belongs to an earlier run or an
            # earlier model of the same name; only one queued since we started is ours.
            if queued is not None and queued >= since_ms:
                return j.get("id")
    return None


async def _retry_would_pay_twice(page, name, model_start, attempt, max_attempts, local_err):
    """True when pressing Create again would buy a second generation of something already going.

    THIS IS THE ONE THAT COSTS MONEY, and it was reported by the owner watching it happen. Kling
    Video o3 [4k] Reference was rejected on screen — "Unsupported file type. Supported formats:
    JPG, JPEG, PNG" — and the site queued the job two seconds later anyway. The run had an error
    in hand, called the attempt failed, and pressed Create again. Two generations, two charges,
    for one requested run.

    NONE OF THE THREE EXISTING GUARDS COVERED IT. The pre-Create guard asks whether the site
    submitted BEFORE we pressed; this one submitted because we pressed. The submit-TIMEOUT path
    does ask "did it really submit?" — but only there, and only against our own pending
    confirmations, which cannot answer on this path: the premise of being here is that we believe
    nothing was submitted, so nothing was ever recorded. And the double-submit detector looks for
    two jobs within forty seconds of ONE submission, tuned for a genuine double-press 1.6s apart;
    these were two minutes forty-six apart, an attempt and its retry, and it would never have
    flagged them.

    So it asks the site, which is the only thing that knows.

    ONLY WHEN THERE IS A RETRY LEFT TO SUPPRESS. On the final attempt the answer cannot change
    what happens next, and this costs a queue read per model.

    A SUPPRESSED PRESS LEAVES NO OTHER TRACE, which is why it is written to the ledger. Without
    that record, a model showing one job against two attempts is unexplainable afterwards.
    """
    if attempt >= max_attempts or _stop_requested():
        return False
    try:
        existing = await _site_already_generating(page, model_start)
    except Exception:
        return False
    if not existing:
        return False
    print(f"  ✋ '{name}' reported an error, but the site ALREADY HAS a job for it "
          f"({existing}) queued since this model started. NOT pressing Create again — that "
          f"would be a second generation and a second charge. Treating it as submitted; the "
          f"watcher confirms the outcome.")
    _ledger("RETRY_SUPPRESSED_JOB_ALREADY_EXISTS", model=RUN.platform_name or name,
            job_id=existing, attempt=attempt, reported_error=(local_err or "")[:120],
            phase="edit" if PHASE.is_edit_test else "main")
    return True


async def _submit_with_a_hard_ceiling(page, model, dashboard, timeout):
    """asyncio.wait_for(run_model(...)), except the cancellation cannot be held hostage.

    THE OVERNIGHT STALL (2026-08-24 → 25): the site's page locked itself into an infinite
    re-render — its own console threw React error #185 over and over, captured in
    site_crash_evidence.jsonl — and a renderer whose main thread never yields never answers
    another protocol call. The wait_for timeout DID fire; but a timeout is a cancellation,
    a cancellation unwinds through the model's cleanup, and the cleanup awaited that same
    frozen page. Six hours of silence, 899 models never attempted, while the watcher polled
    happily beside it on its own page. Recovered live by killing the spun renderer process
    by hand — which is what this automates, from the browser's side of the wire.

    Shape: bounded wait → cancel → bounded grace for the cleanup → if the cleanup is ALSO
    stuck, force the renderer down with CDP Page.crash (delivered by the BROWSER process,
    not the spinning renderer), which rejects every pending protocol call and lets the
    cancellation finish — then reload the crashed page so the queue continues on the very
    same page object (rebinding `page` across four call frames is how a fix like this
    breaks the next thousand models). Raises asyncio.TimeoutError exactly like the
    wait_for it replaces, so every existing timeout handler stays right.
    """
    task = asyncio.ensure_future(run_model(page, model, dashboard))
    done, _ = await asyncio.wait({task}, timeout=timeout)
    if done:
        return task.result()                       # re-raises the model's own exception
    task.cancel()
    done, _ = await asyncio.wait({task}, timeout=25)
    if not done:
        print("  !! the page has stopped answering — even the timeout's cleanup is stuck on "
              "it. Forcing the renderer down so the run can continue (the overnight-stall "
              "fix; the site's own crash evidence is already recorded).")
        try:
            _cdp = await asyncio.wait_for(page.context.new_cdp_session(page), 15)
            await asyncio.wait_for(_cdp.send("Page.crash"), 10)
        except Exception as _e:
            # Page.crash "failing" with a crashed-target error IS it working.
            print(f"    (Page.crash said: {str(_e)[:90]})")
        done, _ = await asyncio.wait({task}, timeout=25)
        if not done:
            print("  !! the stuck task survived even a forced renderer crash — orphaning it; "
                  "the run moves on")
        try:
            await asyncio.wait_for(page.reload(wait_until="domcontentloaded"), 30)
        except Exception:
            pass
    if done:
        try:
            task.result()
        except asyncio.CancelledError:
            pass
        except Exception:
            pass                                   # the timeout is the story; report it as one
    raise asyncio.TimeoutError()


async def _run_one_model_with_retries(page, dashboard, hints, model, name, *,
                                      max_attempts, attempts_spent, model_start,
                                      submit_timeout, model_timeout, timeout_retry_queue,
                                      cancelled):
    for _attempt in range(1, max_attempts + 1):
        _locally_submitted = False
        _local_err = None
        _was_timeout = False
        try:
            await _submit_with_a_hard_ceiling(page, model, dashboard, submit_timeout)
            _locally_submitted = True
        except RunCancelled:
            # User hit Cancel mid-model — stop the whole run NOW instead of
            # finishing this model. Not a failure.
            #
            # But it must not be left mid-flight either. "Leave its status be"
            # meant the model stayed marked as running, so its card went on saying
            # "Generating..." indefinitely after the run had stopped. Reported ten
            # minutes after a cancel: the user believed models were still being
            # generated without their say-so, and the card was the only evidence
            # they had. Nothing was running; the screen was simply wrong.
            #
            # Back to waiting, which is what it truthfully is: interrupted before
            # it produced anything, no result either way. That also keeps the
            # figures consistent with the summary this run prints — nothing
            # succeeded, nothing failed, so nothing should look in progress.
            try:
                dashboard.update(name, 'waiting')
            except Exception:
                pass
            print(f"\n!! Cancel requested — stopping the run (was setting up '{name}').")
            _clear_stop_flag()
            cancelled = True
            break
        except asyncio.TimeoutError:
            _was_timeout = True
            # If the model already registered a pending confirmation,
            # Create WAS accepted and the job is really running on the
            # site — the timeout just cancelled our local wait, not the
            # generation. Treat it the same as a normal submission and
            # fall through to the watcher-confirmation wait below,
            # rather than mis-reporting a live job or double-submitting it.
            _already_submitted = any(
                p["name"] == name and p.get("phase", "main") == "main"
                for p in load_pending_confirmations()
            )
            if _already_submitted:
                print(f"  ⏳ '{name}' submit-wait timed out but it DID submit — moving on; watcher confirms async.")
                _locally_submitted = True
            else:
                _local_err = f'Timed out after {model_timeout}s'
        except Exception as e:
            _local_err = str(e)

        if not _locally_submitted:
            # AN ERROR ON SCREEN IS NOT THE SAME FACT AS "the site started nothing", and
            # the gap between them is billable. The reasoning, and the live double charge
            # that prompted it, are in _retry_would_pay_twice.
            if await _retry_would_pay_twice(page, name, model_start, _attempt,
                                            max_attempts, _local_err):
                _locally_submitted = True
                # AND TAKE THE FAILURE BACK OFF THE CARD, because it is already on it.
                #
                # The error was recorded inside run_model, several steps before this guard
                # gets to look at the site — so the card said FAILED and this decided the
                # opposite a second later, and nothing reconciled the two. Verbatim from one
                # run, in this order:
                #
                #   FAIL Kling Video v2.5 [Pro] Turbo · Could not click Create button —
                #        every required field is filled and the site gave no reason
                #   ✋   reported an error, but the site ALREADY HAS a job for it … Treating
                #        it as submitted; the watcher confirms the outcome.
                #
                # It generated. The run reported it as a failure anyway, and a reported
                # failure is what somebody goes and investigates — so this is not a cosmetic
                # mismatch, it is the app inventing work for the web team out of a job that
                # worked. Back to running, which is what it truthfully is: submitted, and
                # waiting on the watcher for the real outcome.
                try:
                    (dashboard.update_edit if PHASE.is_edit_test else dashboard.update)(
                        name, 'running', error=None)
                except Exception:
                    pass
                # AND REGISTER IT, or the adoption is a dead end: the card was flipped to
                # running but no pending confirmation existed, so the watcher had nothing
                # to check and the card hung unresolved for good — the owner's Hunyuan
                # showed neither started nor confirmed while the site held its finished
                # generations (2026-08-22 20:01). Adopting a job means adopting the
                # paperwork too.
                try:
                    add_pending_confirmation(
                        name, model.get('type', '') or '',
                        datetime.now().isoformat(),
                        phase="edit" if PHASE.is_edit_test else "main",
                        search_name=RUN.platform_name or name)
                except Exception:
                    pass

        if not _locally_submitted:
            # BEFORE BLAMING THE MODEL, IS THE PAGE ALIVE? The catch-all for a crash that
            # happened anywhere in this attempt rather than at one known moment.
            #
            # The pre-Create check catches the common case. This catches the rest: a crash
            # during the fill, during model selection — which is what "Model selection never
            # switched … page still shows 'unknown' after 3 attempts" is, there being no
            # selector to read on a dead page — or while an upload was settling. Recovering
            # here is worth more than the one attempt it saves, because a crashed page left
            # crashed takes every model after it too.
            #
            # Costs one question to the page per failed attempt, which is the rarest path in
            # the run, and returns immediately unless the answer is the site's own crash.
            try:
                if await asyncio.wait_for(
                        recover_if_the_page_crashed(page, where=f"after '{name}' failed"), 30):
                    _ledger("SITE_CRASHED", model=RUN.platform_name or name,
                            our_step=RUN.step, where="during the model's work",
                            storage=getattr(recover_if_the_page_crashed, 'last_storage', None),
                            reported_error=(_local_err or "")[:120],
                            phase="edit" if PHASE.is_edit_test else "main")
            except Exception:
                pass
            # Never even got Create accepted this attempt.
            _dur = time.time() - model_start

            # A DISABLED CREATE BUTTON IS NOT WORTH THREE ATTEMPTS.
            #
            # The site disables Create for exactly one reason we can be sure of: a
            # required field on the form is still empty. That is a fact about the
            # form, not a flaky moment — nothing about waiting and doing it again
            # changes which fields the model demands.
            #
            # Measured on a live 123-model run rather than assumed. Three models hit
            # it, all three spent the full three attempts, and NONE of the nine
            # attempts ever succeeded: 946 seconds — sixteen minutes — of a run in
            # which the pipeline was submitting nothing, so the number of generations
            # in flight drained to zero. That is what "it looks stalled" was.
            #
            # One retry is kept, not zero. The fill randomises, so a second pass CAN
            # legitimately land a value the first one missed, and this is one run's
            # evidence — enough to stop paying for the third attempt, not enough to
            # claim a retry never helps.
            #
            # NOT a skip and NOT a deactivation. The model still fails, with the same
            # message, and stays in the queue for next time: a site-side problem has
            # to stay visible. It just stops costing five minutes to say so.
            # ALL THREE ATTEMPTS, ALWAYS. An earlier version stopped at two when
            # Create stayed disabled, on the evidence that a third had never once
            # worked. Overruled, and the instruction is the right one: keep three
            # attempts and give up on nothing — the complaint was never about doing
            # the work, it was about sitting and waiting on nothing.
            #
            # Those are two different things and only the second was ever the
            # problem. Stopping early saves time by doing LESS work; deferring saves
            # the same time by doing the SAME work somewhere it blocks nothing. The
            # second is strictly better, so the attempt is given back.
            _cap = max_attempts

            if _attempt < _cap:
                # RETRY LATER, NOT NOW. This is the change that stops the queue
                # being held hostage.
                #
                # It used to `continue` — retry the SAME model immediately, in line,
                # while the rest of the queue waited. A model that cannot be filled
                # takes 60-90 seconds to discover that, so two or three attempts back
                # to back is three or four minutes in which nothing is submitted and
                # the number of generations in flight falls to ZERO. Reported exactly
                # that way, with the screen as proof: 82 started, 82 confirmed, 31
                # still to go, and nothing running.
                #
                # The queue is the thing that must keep moving. A failed model has
                # already cost its minute; making 31 healthy models wait behind it
                # buys nothing, because the retry is no more likely to work in ten
                # seconds than in ten minutes.
                #
                # So: hand it to the retry queue that already exists for timed-out
                # models and drains at the end of the run, and go straight to the
                # next model.
                #
                # HONEST ABOUT THE COST: a model now gets its first attempt here and
                # its second in the end-of-run drain — two, where the inline loop
                # gave three. That is a deliberate trade and it is backed by the
                # numbers from the run that reported this: of the models that failed
                # to submit, not one was ever rescued by a third attempt, and the
                # third attempts alone accounted for several minutes of a queue
                # standing still. Nothing is skipped and nothing is hidden — the
                # model still runs twice and still reports its failure.
                attempts_spent[name] = attempts_spent.get(name, 0) + 1
                timeout_retry_queue.append((model, model_timeout))
                print(f"  ↻ {name}: attempt {_attempt} failed "
                      f"({(_local_err or '?')[:60]}) — queued for retry at the end, "
                      f"moving on so the queue keeps feeding")
                # 'waiting', NOT 'running', AND THIS IS WHAT "THE RUN IS STALLING" LOOKS LIKE.
                #
                # The model has just been parked for the end-of-run drain. Nothing is happening
                # to it and nothing will until the queue empties — possibly hours. Marking it
                # 'running' made its card read "Generating…" for that entire time, so three
                # cards sat spinning while the run worked steadily through everything else. From
                # the outside that is indistinguishable from a run that has hung, which is
                # exactly how it was reported.
                #
                # 'waiting' is the status this already means: it draws as "Queued", which is the
                # literal truth — it is queued, for the drain. The error rides along and the card
                # shows it, so the card says the model failed once and will be tried again,
                # instead of claiming to be busy.
                #
                # Display only. What actually gets retried is timeout_retry_queue, appended
                # above; nothing reads a status back to decide what to run, so this cannot
                # change what the run does.
                # AND IT CARRIES THE REAL REASON. "Attempt 1 failed" on its own told nobody
                # anything: the actual cause went to the console, and the console is fully
                # buffered when the app redirects it to a file, so during a live run that text
                # does not exist yet. Three models parked together and the only way to find out
                # why was to wait for the process to exit. The reason is right here in
                # _local_err; putting it on the card costs nothing.
                _why = (_local_err or "").strip().splitlines()[0][:80] if _local_err else ""
                dashboard.update(name, 'waiting',
                                 error=(f'Attempt {_attempt} failed — will retry later'
                                        + (f': {_why}' if _why else '')))
                # KEEP THE REAL REASON. 'waiting' is the right status while a retry is still
                # coming — the card reads Queued, which is true — but it is also the status
                # that means "never attempted", and a model whose retries all end here dies
                # in that state with its actual error nowhere: seven models finished the run
                # of 2026-08-25 as 'waiting', so Pixelcut's "Could not click Create",
                # FFMpeg Compose's "Invalid content type" and FlowEdit's "Validation failed
                # for field" appeared in NO failure list and in NO QA report. Whatever the
                # retries do, the run now knows what this model last said (see
                # _settle_the_books_on_unfinished, which uses it at the end).
                if _local_err:
                    _LAST_ATTEMPT_ERROR[name] = str(_local_err)

                # AND IT LEARNS FROM IT HERE. classify_error already understood "Unsupported
                # file type" and record_failure already knew to force local uploads and narrow
                # the model's formats — but the only callers were the final-failure branch and
                # the end-of-run drain. This is where a FIRST failure actually goes, so a model
                # learned nothing unless it exhausted every attempt, and nothing at all if the
                # drain then picked a good file by luck. Reported twice in one day as the same
                # Kling rejection returning. Recorded BEFORE the retry so the drain benefits.
                #
                # AND PERSISTED, WHICH IT WAS NOT. This was the one record_failure in the repo
                # with no save_hints beside it, and the drain's pre-emptive healer reads
                # load_hints() from DISK — so the lesson recorded here never reached the very
                # retry it was recorded for, and that retry re-made the same mistake. The
                # chokepoint writes as it records; nothing can separate the two again.
                if _local_err:
                    hints = learn_from_failure(hints, name, _local_err, model_timeout)
                break
            else:
                err = _local_err or (f'Timed out after {model_timeout}s — '
                                     f'failed after {_attempt} attempt(s)')
                dashboard.update(name, 'failed', error=err, duration=_dur)
                await diagnose_failure(page, name, err)
                hints = learn_from_failure(hints, name, err, model_timeout)
                if _was_timeout:
                    timeout_retry_queue.append((model, model_timeout))
                break

        # Locally submitted — Create was accepted and (via run_model's
        # queue-API start-confirm) the job is in flight. PIPELINED: do
        # NOT block here waiting for the watcher to finish confirming.
        # Advance to the next model immediately (gated by the concurrency
        # check at the top of the loop). The background watcher records
        # the real success/failure and updates the dashboard, and any job
        # it later flags "never appeared" is retried asynchronously by
        # _drain_delayed_failures (below + in the end-of-run drains) —
        # preserving the full 3-attempt guarantee without serializing the
        # whole queue on a per-model confirmation wait. (This is what
        # lets up to MAX_CONCURRENT_SUBMISSIONS run at once.)
        _succeeded = True
        break
    # BOTH travel back. `cancelled` because a Stop pressed mid-model has to stop the
    # queue as well, and `hints` because the learning writers return the dict and callers
    # thread it (they mutate in place today; the older "REBINDS" wording here was wrong) —
    # returning only the flag would break that contract for everything this model just learned.
    return cancelled, hints



# FINISH THE MODELS THAT RAN OUT OF TIME. Returns (cancelled, hints).
#
# A timeout is not a failure — it is "this one needs longer", and models on this site
# legitimately differ by minutes. Rather than fail them, the queue defers them to here and
# gives each a raised deadline.
#
# WALKED AS A QUEUE, NOT A SNAPSHOT, and that distinction is the bug this shape exists to
# prevent: iterating a copy gives every model exactly ONE more try, while the messages promise
# three. Entries are popped from the front and re-appended, so a model can come back for its
# third attempt.
#
# THE ATTEMPT COUNT IS KEPT OUTSIDE THE LOOP for the same reason. Held in a loop variable it
# resets, and a deferred model gets one retry while every message on screen claims three.
#
# The runaway guard is a backstop against a model that neither succeeds nor exhausts its
# attempts — not the normal exit, which is the queue emptying.
async def _finish_the_timed_out_models(page, dashboard, hints, timeout_retry_queue, *,
                                       attempts_spent, max_attempts, cancelled):
    if timeout_retry_queue and not cancelled:
        print()
        print(f"{'═'*40}")
        _n_left = len({m['name'] for m, _t in timeout_retry_queue})
        print(f"Finishing the remaining attempts for {_n_left} model(s)...")
        print(f"{'═'*40}")
        _pending_retries = list(timeout_retry_queue)
        _retry_guard = 0
        while _pending_retries and not cancelled:
            # A hard ceiling on retry rounds — see retry_guard_limit for why it exists.
            _retry_guard += 1
            if _retry_guard > retry_guard_limit(len(timeout_retry_queue), max_attempts):
                print("  !! retry accounting looks wrong — stopping rather than looping")
                break
            model, original_timeout = _pending_retries.pop(0)
            if _stop_requested():
                # Set cancelled (like the main loop's own stop handler) so the
                # drain phase below — guarded by `not cancelled` — is skipped
                # and the run ends. Previously this cleared the flag WITHOUT
                # setting cancelled, so the wind-down kept running past Stop.
                print("\n!! Stop requested — cancelling remaining retries.")
                _clear_stop_flag()
                cancelled = True
                break
            name = model['name']
            _spent = attempts_spent.get(name, 1)
            if not has_attempts_left(name, attempts_spent, max_attempts):
                continue          # already had its three
            attempts_spent[name] = _spent + 1
            retry_timeout = int(original_timeout * 1.5)
            print(f"  ↻ {name} — attempt {_spent + 1} of {max_attempts} (timeout raised to {retry_timeout}s)")
            _retry_start = time.time()
            try:
                await _submit_with_a_hard_ceiling(page, model, dashboard, retry_timeout)
                # Do NOT record_success here: run_model now only confirms the
                # generation STARTED (pipelining), not that it succeeded —
                # calling record_success on a mere submit would prematurely
                # reset consecutive_failures for a job that may still fail
                # server-side. The background watcher (via the on_submitted
                # registration inside run_model) records the real terminal
                # success/failure, exactly as the main drain path does
                # (which deliberately omits record_success for this reason).
                pass
            except RunCancelled:
                # Same as the main loop: a model interrupted mid-retry must not be
                # left looking like it is still generating. See that comment.
                try:
                    dashboard.update(name, 'waiting')
                except Exception:
                    pass
                print("\n!! Cancel requested — stopping remaining retries.")
                _clear_stop_flag()
                cancelled = True
                break
            except asyncio.TimeoutError:
                _dur = time.time() - _retry_start
                err = f'Timed out on retry after {retry_timeout}s — model may be unavailable'
                if attempts_spent.get(name, max_attempts) < max_attempts:
                    # Still owed an attempt: put it BACK on the queue rather than filing
                    # it as final. Without this the model got one retry while every
                    # message claimed it had three.
                    _pending_retries.append((model, original_timeout))
                    dashboard.update(name, 'running',
                                     error=f'Attempt {attempts_spent[name]} timed out — '
                                           f'one more to come')
                    print(f"    {name}: timed out — {max_attempts - attempts_spent[name]} "
                          f"attempt(s) still to come")
                else:
                    dashboard.update(name, 'failed', error=err, duration=_dur)
                    await diagnose_failure(page, name, err)
                    hints = learn_from_failure(hints, name, err, retry_timeout)
            except Exception as e:
                err = str(e)
                if attempts_spent.get(name, max_attempts) < max_attempts:
                    _pending_retries.append((model, original_timeout))
                    dashboard.update(name, 'running',
                                     error=f'Attempt {attempts_spent[name]} failed — '
                                           f'one more to come')
                    print(f"    {name}: {str(e)[:60]} — "
                          f"{max_attempts - attempts_spent[name]} attempt(s) still to come")
                else:
                    await diagnose_failure(page, name, err)
                    hints = learn_from_failure(hints, name, err, retry_timeout)
            for _ in range(4):  # 2 s cooldown, interruptible
                if _stop_requested():
                    break
                await page.wait_for_timeout(500)
    # Both, for the same reasons as the per-model loop: a Stop here must stop
    # everything after it, and hints is rebound rather than mutated.
    return cancelled, hints



# WORK THROUGH THE QUEUE. Returns (cancelled, hints).
#
# THE QUEUE IS RE-READ BEFORE EVERY PICK, and that is the whole reason this is a while loop
# over a live list rather than a for loop over a snapshot: dragging the cards into a new order
# mid-run takes effect on the very next model. A snapshot would show a reordered dashboard
# running in the old order, which is worse than not offering the feature.
#
# ALREADY-PROCESSED NAMES ARE REMEMBERED so a model cannot be picked twice when the queue is
# re-read — the same list is being consulted repeatedly, and without this a slow model could
# come round again while its first attempt is still in flight.
#
# CONCURRENCY IS THE SITE'S, NOT OURS. Submissions keep going while earlier generations run;
# the ceiling is the account's own concurrent-generation cap, which the site enforces and
# which this reads back rather than guessing at. Waiting for each result before submitting
# the next is what left the pipeline empty for minutes at a time.
async def _work_through_the_queue(page, dashboard, hints, processed_names,
                                  timeout_retry_queue, attempts_spent, cancelled,
                                  relaunch=None):
    # Counted here rather than passed in: it exists only to print 'Model 7 — 12 remaining'
    # every so often, and nothing outside this loop has ever read it.
    run_count = 0
    # How many extra passes the loop may make over models that never produced a verdict
    # (see the 'touched is not tried' block below). A list so the closure-free inner code
    # can decrement it without a `global`/`nonlocal` dance.
    _second_passes = [2]
    while not cancelled:
        if _stop_requested():
            print("\n!! Stop requested — shutting down gracefully.")
            _clear_stop_flag()
            cancelled = True
            break

        # Re-read to get the current queue order (reflects any live reorders)
        current_models = load_models()

        # Keep dashboard in sync with any additions or reorders.
        # Sync results dict for any new models, but keep models list stable
        # so _save_log always emits the full original model_list.
        for m in current_models:
            if m['name'] not in dashboard.results:
                dashboard.results[m['name']] = {'status': 'waiting', 'error': None, 'duration': None}

        # Pick the first active model not yet processed this run
        model = next(
            (m for m in current_models if m['name'] not in processed_names),
            None
        )
        if model is None:
            # TOUCHED IS NOT TRIED, and this loop's definition of "done" used to be the
            # former: every model has been through here once. On 2026-08-25 that let a run
            # declare itself complete with 277 models still sitting at 'waiting' — the page
            # had died, ~180 models were selected and instantly failed on it, each was
            # queued "for retry at the end", and the drain re-tried them on the same dead
            # page until their attempt cap ran out. Every one was processed. None was tried.
            #
            # So before ending: anything still showing 'waiting' has produced no verdict at
            # all, and gets another pass — the top of this loop rebuilds a dead browser
            # first, which is what makes the second pass worth anything. Bounded, because a
            # model that cannot produce a verdict must not spin here forever; when the passes
            # are spent the run ends and SAYS what it never tried, instead of implying they
            # were fine.
            _never_tried = [m for m in current_models
                            if (dashboard.results.get(m['name'], {}) or {}).get('status')
                            == 'waiting']
            if _never_tried and _second_passes[0] > 0 and not _stop_requested():
                _second_passes[0] -= 1
                print(f"\n!! {len(_never_tried)} model(s) never got a real attempt — they are "
                      f"still queued after the whole list was walked. Going round again "
                      f"({_second_passes[0]} more pass(es) allowed).")
                for m in _never_tried:
                    processed_names.discard(m['name'])
                continue
            if _never_tried:
                print(f"\n!! ENDING WITH {len(_never_tried)} MODEL(S) NEVER TRIED: "
                      f"{', '.join(m['name'] for m in _never_tried[:6])}"
                      f"{'…' if len(_never_tried) > 6 else ''} — the run is not claiming "
                      f"these are fine, it is saying it could not get to them.")
            break  # All active models processed

        processed_names.add(model['name'])
        name = model['name']
        run_count += 1

        if run_count == 1 or run_count % 10 == 1:
            remaining = sum(1 for m in current_models if m['name'] not in processed_names) + 1
            print(f"\n{'─'*40}")
            print(f"Model {run_count} — {remaining} remaining")
            print(f"{'─'*40}")

        # IS THE BROWSER STILL THERE? Asked once per model, before anything is spent on it.
        #
        # ASKED TWICE BY THE OWNER: "what happens if i accidentally close the secondary
        # browser when its in the middle of a run?" It ended the run — every model after it
        # failing on a page that no longer existed — while the hidden watcher had rebuilt
        # itself on the same fault for months. The asymmetry was an oversight, not a design.
        #
        # Costs one closed-check per model, which is a local flag rather than a round trip.
        # Anything already submitted is untouched: it keeps generating on the site and the
        # watcher confirms it from its own browser, which is a different one.
        # A CRASHED PAGE IS NOT A CLOSED PAGE, and this guard used to ask only whether it was
        # closed. On 2026-08-25 the ceiling above forced a wedged renderer down (correctly),
        # the page object survived as "not closed" and permanently unusable, and this check
        # waved through ~180 models in forty seconds — each selected, each instantly "Page
        # crashed", none of them actually tried. the_page_is_dead asks the page a real
        # question instead, so any dead page — closed, crashed, frozen, whoever caused it —
        # lands on the relaunch that was already sitting here.
        if relaunch is not None:
            if await the_page_is_dead(page):
                try:
                    page = await relaunch()
                except Exception as _e:
                    print(f"  [browser] could not reopen the run browser ({_e}) — stopping")
                    cancelled = True
                    break

        # AND WAS OUR LOGIN REFUSED? Asked in the same breath as "is the browser still there",
        # because the answer needs the same thing: this is the one place in the run holding the
        # handle that reopens the browser, and a new username and password cannot reach a
        # Chromium that is already open — it is handed them once, when it is created.
        #
        # THE CHEAP QUESTION GATES THE EXPENSIVE ONE. `already_signed_in` is one querySelector
        # in a page that is open anyway; the probe below is a real request, and it only ever
        # happens on a page that already looks signed out. On the healthy path — every model of
        # a normal run — this costs one round trip and stops.
        if relaunch is not None and not await _already_signed_in(page):
            if await _the_gate_refused_our_login(page, BASE_URL):
                if not await _wait_for_a_new_login(page):
                    cancelled = True
                    break
                try:
                    page = await relaunch()
                except Exception as _e:
                    print(f"  [browser] could not reopen the run browser ({_e}) — stopping")
                    cancelled = True
                    break

        # AND IS THE SITE STILL THERE? Asked once per model, in the same breath as asking whether
        # the browser is.
        #
        # REPORTED WITH THE PAGE ON SCREEN: "keeps getting stuck on this, why isnt it refreshing
        # faster?" — the site's own "Application error: a client-side exception has occurred"
        # filling the window while the run carried on around it. The recovery for that page
        # already existed and was reached from exactly two places: immediately before pressing
        # Create, and after a model had already failed. So a page that threw while a form was
        # being filled, or while a model was being selected, sat there until the next Create
        # attempt walked into it — every step in between working against a dead page and failing
        # for reasons that had nothing to do with the model.
        #
        # One check per model, at the point where nothing has been spent yet. It costs a single
        # page evaluation, and it is the difference between one model losing to a crash and
        # twenty of them doing so.
        try:
            if await asyncio.wait_for(
                    recover_if_the_page_crashed(page, where=f"before starting '{name}'"), 30):
                print(f"  [site] the page had thrown before '{name}' began — recovered")
        except Exception:
            pass

        # Skip models that have failed too many times in a row
        if (hints.get(name) or {}).get('consecutive_failures', 0) >= MAX_CONSECUTIVE_FAILURES:
            msg = f"Skipped — failed {MAX_CONSECUTIVE_FAILURES}+ times consecutively (see model_hints.json)"
            print(f"  !! Skipping '{name}': {msg}")
            dashboard.update(name, 'failed', error=msg)
            continue

        model_timeout = _get_model_timeout(model, hints)

        # PIPELINING GATE: don't submit while the account queue is already at
        # our concurrency ceiling. The authoritative queue API (inProgress +
        # notStarted) paces submissions precisely — submit the instant a slot
        # frees, never a blind sleep, never over the cap. API unavailable
        # (None) → proceed (the watcher still tracks everything).
        # AND IT SAYS SO WHEN IT WAITS. This loop was silent, which made the ONE state
        # we actually want look exactly like the failure we spent an evening chasing:
        # from outside, "the site is full and we are waiting for a slot" and "the app is
        # stalled doing nothing" are the same thing — a screen where nothing happens.
        #
        # They could not be more different. Sitting at the site's limit means we are
        # feeding it faster than it can generate, which is the goal. Reported live the
        # moment it started happening ("we are having to wait for some to generate so
        # that we can generate more because of the 10/10 queue") — and the log had
        # nothing to say about it, because the only cap message in the codebase comes
        # from a different path that never fired.
        _cap_waited_from = None
        while not _stop_requested():
            _active = await _active_job_count(page)
            if _active is None or _active < MAX_CONCURRENT_SUBMISSIONS:
                if _cap_waited_from is not None:
                    print(f"  ✓ slot free after {time.time() - _cap_waited_from:.0f}s — "
                          f"{_active} of {MAX_CONCURRENT_SUBMISSIONS} generating, submitting "
                          f"'{name}'")
                break
            if _cap_waited_from is None:
                _cap_waited_from = time.time()
                print(f"  ⏸ AT THE SITE'S LIMIT — {_active} of {MAX_CONCURRENT_SUBMISSIONS} "
                      f"generating. Waiting for one to finish before starting '{name}'. "
                      f"This is the queue being FULL, not the app being stuck.")
            await page.wait_for_timeout(2500)
        if _stop_requested():
            print("\n!! Stop requested — shutting down gracefully.")
            _clear_stop_flag(); cancelled = True; break

        # run_model now only fills + submits + confirms START (fast), so bound
        # its wait to a SUBMIT budget, not a generation budget — a hung fill
        # must not stall the pipeline for minutes.
        _submit_timeout = min(model_timeout, 150)
        _model_start = time.time()
        _succeeded = False
        # KEYWORD ARGUMENTS. Six of these are same-typed and adjacent — two timeouts,
        # two counters, a start time and a cap — and a positional call with any two
        # swapped raises nothing at all; it just gives a model the wrong deadline.
        cancelled, hints = await _run_one_model_with_retries(
            page, dashboard, hints, model, name,
            max_attempts=SUBMIT_ATTEMPTS, attempts_spent=attempts_spent,
            model_start=_model_start, submit_timeout=_submit_timeout,
            model_timeout=model_timeout, timeout_retry_queue=timeout_retry_queue,
            cancelled=cancelled)

        # PIPELINED: no per-model confirmation wait here — as soon as a model
        # is submitted we loop back and (subject to the concurrency gate at
        # the top) submit the next one, keeping up to MAX_CONCURRENT_SUBMISSIONS
        # in flight. The background watcher confirms each generation.
        if _stop_requested():
            break
        # An unconditional 300 ms per model (5.7 min a run) sat here, right before a concurrency gate that already waits only when the account is at its cap.
        # Drain any watcher-flagged delayed failures RIGHT NOW, not at the
        # end of the whole queue. A "never appeared in Usage History"
        # verdict can land minutes after its submission, while we're
        # already on to unrelated models — deferring its retry to the very
        # end of a 15+ model queue meant a real failure sat unretried far
        # longer than necessary. Every model gets its full 3 attempts
        # (1 original + up to 2 here), no exceptions, as soon as the
        # failure is known.
        if not cancelled:
            hints = await _drain_delayed_failures(page, dashboard, hints, {m['name']: m for m in load_models()})
    # A Stop must stop the phases after this one too, and hints is rebound
    # rather than mutated — see _run_one_model_with_retries.
    return cancelled, hints



def _end_the_run_even_if_it_crashed(dashboard, already_reported):
    """The run is over by ANY route — finished, cancelled, or died on its face — and this is
    what makes sure it says so.

    WHAT WENT WRONG WITHOUT IT. The interface learns that a run has ended from one thing: the
    phase in the run log reaching 'complete'. That was set on the last line of the happy path,
    so an automation that threw anywhere before it left the phase on 'main' or 'draining'
    forever. The completion popup waits on that phase and so does the Slack report, which means
    the single worst case — a queue left running overnight that died at 3am — was also the case
    that told you NOTHING. No popup, no message; just a window that had stopped.

    THE OTHER TWO THINGS A CRASH WAS SUPPOSED TO STRAND ARE ALREADY SAFE, and it is worth
    writing down which, because it is the difference between a real gap and a guessed one. The
    run flag holds the owning process id and the server's status poll clears a flag whose owner
    is gone, within about two seconds. The browser is inside a context manager, so it tears down
    on the way out whether that way out is a return or an exception. The phase was the only one
    with no second path.

    NOTHING HERE MAY RAISE. It runs from a finally, so an exception thrown out of it would
    replace whatever actually went wrong with a confusing error from the cleanup — hiding the
    real fault behind the very thing meant to report it.

    AND IT IS NOT A COVER-UP. A run that stopped early reaches the popup with models still
    queued, and the popup already says exactly that: "Stopped before finishing — N models
    skipped." The traceback still goes to the log, because a crash here is an automation-side
    bug and those stay visible.
    """
    try:
        if getattr(dashboard, "run_phase", None) == 'complete':
            return                     # the happy path already did all of this
        # AND SAY WHAT ENDED IT. This ran from a `finally`, so whatever went wrong is still
        # in flight and can simply be asked for — and asking is the difference between a
        # diagnosis and an evening: a browser that could not open its profile produced this
        # exact line and NOTHING else, and the fifty-seven-line log that resulted read like
        # a run that had finished (2026-08-25). The docstring above promised "the traceback
        # still goes to the log"; for an exception the process never re-raises, it did not.
        _dying_of = sys.exc_info()[1]
        print("\n  the run ended before it finished tidying up — marking it complete so the "
              "interface stops waiting and reports what did happen"
              + (f"\n  what ended it: {type(_dying_of).__name__}: {str(_dying_of)[:400]}"
                 if _dying_of is not None else
                 "\n  (no error in flight — the run returned early rather than crashing)"))
        _settle_the_books_on_unfinished(dashboard)
        dashboard.set_phase('complete')
    except Exception as e:
        print(f"  could not mark the run complete: {e}")
    if not already_reported:
        try:
            _settle_the_books_on_unfinished(dashboard)
            dashboard.print_summary()
            # SLACK BEFORE THE WRITE-UP, because the report is the thing this run exists to
            # deliver and the write-up is what it learns for next time. Ordered the other way
            # round, a slow or unanswering `claude` command inside _learn_from_our_own_failures
            # sat in front of it: measured at 195 seconds on 2026-08-31, and the run of
            # 07:50 that day finished 165 models and posted NOTHING to Slack — the config was
            # fine, the report was never reached. Both are wrapped together, so an exception in
            # either used to cost the other as well.
            #
            # They do not depend on each other: the report is built from the dashboard, which is
            # complete by now, and the write-up reads the same place. Nothing is lost by
            # sending first.
            _post_slack_report_for_manual_run(dashboard)
            _write_the_failure_writeup(dashboard)
        except Exception as e:
            print(f"  could not send the end-of-run report: {e}")
def _forward_guard_log(msg):
    """Forward ONLY the account-click guard's own console lines into the run log (see
    _BLOCK_ACCOUNT_CLICKS_JS); module-level so the bring-up below can attach it to every page."""
    try:
        t = msg.text
        if t and t.startswith("[otoy-guard]"):
            print(f"  {t}")
    except Exception:
        pass


async def open_a_browser_for(p, profile_dir, which, *, slow_mo, http_credentials):
    """The visible run browser, opened the one way - a browser and a page, nothing else. Shared
    by the main run, its rebuild after a close, and the edit round (E17), whose hand copy lacked
    the trim, the session restore and the crash watchdog. The once-only steps around the FIRST
    launch (pending clear, run-log reset, main-browser flag) stay with the caller, on purpose."""
    _ledger("browser_open", which=which, hidden=_os.path.exists(TRAY_MINIMIZE_FLAG))
    # THE PROFILE IS TRIMMED HERE, with no browser on it yet. It had reached 717MB of which
    # 633MB was rebuildable cache - weeks of runs accumulating in a profile a person's browser
    # would never resemble. Chromium holds these files open while it runs, so before a launch
    # is the only safe moment. The sign-in and the site's own storage are never touched.
    _bsess.trim_profile_caches(profile_dir)
    _ctx = await p.chromium.launch_persistent_context(
        user_data_dir=profile_dir, headless=False, slow_mo=slow_mo, no_viewport=True,
        args=_bsess.launch_args(_offscreen_args(), _no_throttle_args()),
        ignore_https_errors=False, http_credentials=http_credentials,
        record_video_dir=_VIDEO_DIR, record_video_size={"width": 1280, "height": 720},
    )
    try:
        await _bsess.restore_async(_ctx, "run browser")
    except Exception as _e:
        print(f"  [session] shared session unavailable ({_e})")
    for _script in (_BLOCK_ACCOUNT_CLICKS_JS, _DEFUSE_FORM_SUBMITS_JS):
        try:
            await _ctx.add_init_script(_script)
        except Exception:
            pass
    _pg = await _ctx.new_page()
    # THE CRASH WATCHDOG, from birth. The checkpoint recoveries only look at this page between
    # models; the site's error screen can appear during a long wait and sit there - "why is
    # this not getting refreshed in the secondary browser whenever it shows up?" This looks
    # every few seconds for the page's whole life.
    start_crash_watchdog(_pg, where="on the run's page")
    _pg.on("console", _forward_guard_log)
    _install_dialog_autodismiss(_ctx)
    _install_submit_recorder(_ctx)
    for _round in range(2):
        for _p2 in list(_ctx.pages):
            if _p2 != _pg:
                try:
                    await _p2.close()
                except Exception:
                    pass
        if _round == 0:
            await _pg.wait_for_timeout(700)
    return _ctx, _pg


async def _bridge_stop_flag(stop_event):
    """Set a watcher's stop event the moment the run's Stop flag appears - one bridge for the
    main run's watcher and the edit round's, which had none and so could not hear Stop (E17)."""
    while not stop_event.is_set():
        if _stop_requested():
            stop_event.set()
            break
        await asyncio.sleep(0.5)


async def main(slow_mo: int = 0):
    _already_reported = False   # see "REPORT NOW, tidy up afterwards" below
    # BEFORE ANYTHING IS SPENT: one run per browser profile. Checked here rather than only in
    # the app's launcher, because the engine is started three ways (the app, the scheduler,
    # a terminal) and only one of them was asking.
    if not _refuse_if_another_engine_owns_the_profile():
        return
    _announce_run(slow_mo)
    _clear_last_runs_state()
    models, hints, dashboard = _load_queue_and_history()
    if models is None:
        return

    try:
        async with async_playwright() as p:

            # A SINGLE shared browser profile across all 3 environments — cookies
            # are domain-scoped by the browser itself, so dev/betaprod/prod each
            # keep their own independent session within the one profile dir.
            # No separate per-environment profile directories needed.
            profile_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "browser_profile")

            # HTTP Basic Auth (the browser-level password popup before the site
            # even loads) — ONLY dev needs this; betaprod/prod pass None and
            # simply never see that gate at all. See environment_config.py.
            http_credentials = _env_cfg.get_http_credentials()
            if http_credentials:
                print(f"HTTP credentials loaded for '{_env_cfg.get_active_environment_key()}' environment")
            elif _env_cfg.get_active_environment().get("needs_basic_auth"):
                print("credentials.json found but not filled in — will prompt for login.")
            else:
                print(f"No HTTP Basic Auth needed for '{_env_cfg.get_active_environment_key()}' environment.")

            # Bake the OTOY icon into the Chromium exe (before launch) so every window
            # it opens is BORN wearing our icon — no runtime swap needed. Idempotent.
            _ensure_browser_icon_branded(p.chromium.executable_path)
            _mark_browser_profile_clean(profile_dir)

            # The guard-console forwarder lives beside open_a_browser_for now (module level),
            # which attaches it to every page it makes - the run's, a rebuilt one, the edit round's.

            # ── MAKING THE RUN BROWSER, once at the start and again if it is closed ──────
            #
            # ASKED TWICE: "what happens if i accidentally close the secondary browser when
            # its in the middle of a run?" The answer was that the run ended — the hidden
            # watcher rebuilds itself when its page dies and the visible browser did not,
            # for no better reason than that nobody had hit it. An overnight run should not
            # be lost to a stray click.
            #
            # ONE DEFINITION, called from both places, because the alternative is two copies
            # of a hundred lines of browser setup drifting apart — and the last time this
            # project had window flags fixed in one launch and not the others, eleven
            # browsers kept asking "Restore pages?" for months.
            #
            # DELIBERATELY NOT EVERYTHING that happens around the first launch. Three of
            # those steps must happen exactly once and would do real harm on a rebuild:
            # save_pending_confirmations([]) would throw away every generation still waiting
            # to be confirmed, the run-log reset would erase the run so far, and the
            # main-browser flag is already written. So this makes a browser and a page, and
            # nothing else.

            async def _relaunch_run_browser():
                """Rebuild the visible run browser after it was closed. Returns a live page.

                Mirrors the watcher's own relaunch, including the nonlocal rebind — end-of-run
                cleanup has to close the CURRENT context, not the dead one it was handed at
                the start.
                """
                nonlocal context, http_credentials
                print("  [browser] the run browser is gone — reopening it")
                _ledger("RUN_BROWSER_REOPENED", which="main_run")
                # RE-READ THE LOGIN, because a reopen is the only moment a new one can take
                # effect: Chromium is handed its credentials when the context is created and
                # keeps them for life. This is what lets a refused password be replaced without
                # stopping the run. A read that comes back empty is IGNORED rather than used —
                # an unreadable or half-written credentials file is not a reason to reopen the
                # browser with no login at all, which would turn a fixable stop into every
                # request being refused.
                _fresh = _env_cfg.get_http_credentials()
                if _fresh and _fresh != http_credentials:
                    print("  [browser] using the login saved since this run started")
                    http_credentials = _fresh
                try:
                    await context.close()
                except Exception:
                    pass
                context, _pg = await open_a_browser_for(p, profile_dir, "main_run", slow_mo=slow_mo, http_credentials=http_credentials)
                try:
                    await _apply_window_position(_pg, context)
                except Exception:
                    pass
                try:
                    await _pg.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)
                except Exception as _e:
                    print(f"  [browser] reopened, but the first load did not settle ({_e})")
                return _pg

            # The one definition above, so the first launch and any rebuild cannot
            # drift apart. The session restore, the account-click guard, the console
            # forwarder, the dialog and submit recorders and the extra-tab sweep all
            # live inside it — they are needed identically both times.
            context, page = await open_a_browser_for(p, profile_dir, "main_run", slow_mo=slow_mo, http_credentials=http_credentials)

            # Mark the main-run browser as OPEN so the edit run waits for it to close
            # before launching (see MAIN_BROWSER_FLAG). atexit-remove it too, so a hard
            # crash doesn't leave the edit run waiting on a stale marker forever.
            try:
                with open(MAIN_BROWSER_FLAG, 'w', encoding="utf-8") as _mbf:
                    _mbf.write(str(_os.getpid()))
                import atexit as _atexit_mb
                _atexit_mb.register(lambda: _os.path.exists(MAIN_BROWSER_FLAG) and _os.remove(MAIN_BROWSER_FLAG))
            except Exception:
                pass


            # Stale pending-confirmations from a crashed/killed previous run
            # would otherwise get checked against THIS run's fresh history rows
            # under an old timestamp — start clean.
            save_pending_confirmations([])

            # Snap the window to the left half NOW, before navigating — otherwise it
            # sits at Chrome's small default (top-left) for the ~3s the page takes to
            # load. It already wears our icon natively (branded above), so no icon swap.
            try:
                await _apply_window_position(page, context)
            except Exception:
                pass

            try:
                await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)
                for _ in range(10):  # 3 s settle for Chrome's window_placement restore, interruptible
                    if _stop_requested():
                        break
                    await page.wait_for_timeout(300)
            except Exception as e:
                print(f"Note: Initial page load issue: {e}")

            # Re-apply after load — Chrome can nudge the window during session-restore.
            cdp_session, window_id = await _apply_window_position(page, context)

            await _wait_for_site_recovery(page, BASE_URL)

            # Check if already logged in to OTOY by looking for a logged-in UI element.
            # If the session cookie is still valid this will be instant and need no prompt.
            already_logged_in = False
            try:
                already_logged_in = await page.evaluate("""() => {
                const el = document.querySelector('[aria-label*=\"Signed in\"], [aria-label*=\"credits available\"]');
                return !!el;
            }""")
            except Exception:
                pass

            _prune_old_videos()
            print(f"  Recording video to: {_VIDEO_DIR}\\")
            # Auth-guard phase flag: allow the user's sign-in click ONLY while we're
            # waiting for login. Cleared to '0' the moment we're logged in so the
            # account/credits control is blocked for the whole run (the popup-over-
            # Create bug). Stored in localStorage so it survives the OAuth redirect
            # round-trip. _set_auth_phase toggles it; guard reads it (see
            # _BLOCK_ACCOUNT_CLICKS_JS).
            # `page` is reassigned because the sign-in wait may have had to rebuild the browser:
            # the environment's gate can refuse the login this one was opened with, and a new
            # login only reaches a browser that is opened after it was saved.
            already_logged_in, page = await _ensure_signed_in(
                page, context, already_logged_in, reopen=_relaunch_run_browser)

            # Hidden (headless — genuinely no window, not just minimized)
            # background watcher: the sole source of both "did it start" and
            # "did it finish" confirmation for every model. Launched only now,
            # after login is confirmed, since it needs a real logged-in session
            # to export via storage_state — see _launch_hidden_history_watcher().
            _watcher_browser, _watcher_page = await _launch_hidden_history_watcher(p, context, http_credentials)
            _watcher_stop = asyncio.Event()

            async def _relaunch_watcher():
                """Self-heal: rebuild the hidden watcher browser+page after a crash or
            wedge (see watch_pending_confirmations' self-heal loop). Reassigns
            _watcher_browser so end-of-run cleanup always closes the CURRENT
            browser, and returns the fresh page for the watcher loop to adopt."""
                nonlocal _watcher_browser
                try:
                    await _watcher_browser.close()
                except Exception:
                    pass
                _watcher_browser, _new_page = await _launch_hidden_history_watcher(p, context, http_credentials)
                return _new_page

            _watcher_task = asyncio.create_task(
                watch_pending_confirmations(_watcher_page, dashboard, _watcher_stop, hints,
                                            relaunch=_relaunch_watcher)
            )

            # THE STOP BUTTON REACHES THE WATCHER, finally. _watcher_stop was created and
            # passed and NOTHING EVER SET IT — the confirmation phase literally could not
            # hear Stop, which is most of "it was stuck for like 5-8 minutes" (2026-08-24;
            # 'we have fixed this multiple times' — the fixes landed on the fill loops,
            # never on this phase). One tiny task bridges the user's stop FILE to the
            # watcher's stop EVENT, at the same half-second cadence Cancel uses elsewhere.
            asyncio.create_task(_bridge_stop_flag(_watcher_stop))

            # Just mirror the shell's tray state onto our Chrome window — do NOT clear
            # the flag. The SHELL owns it: it writes it on Minimize-to-Tray, removes it
            # on Restore, and already deletes a stale one on its own startup. Clearing
            # it here was the bug behind the browser POPPING UP when a run was started
            # while minimized to tray — it wiped the flag even though the user really
            # was in the tray, so _watch_tray_minimize never hid the Chrome window.
            _tray_task = asyncio.create_task(_watch_tray_minimize(page, context))

            # Kick off the model cheat-sheet fetch in the BACKGROUND now (right after
            # login), so it's ready by the time the first model reaches its schema
            # checks — instead of stalling that model's Create click on a cold ~15s
            # API call. See _start_schema_prefetch / _load_model_schemas.
            _start_schema_prefetch(page)

            # Credits-awareness: read the account's current balance now so the
            # dashboard can show it and (later) check affordability before a run.
            try:
                _bal = await _read_credit_balance(page)
                dashboard.set_balance(_bal)
                if _bal is not None:
                    print(f"  Credit balance: {_bal:,}")
            except Exception:
                pass

            _RUNNING_FLAG = _RUNNING_FLAG_PATH
            with open(_RUNNING_FLAG, 'w', encoding="utf-8") as _rf:
                _rf.write(str(_os.getpid()))
            # atexit guarantees cleanup even on Ctrl+C or unhandled exception.
            import atexit as _atexit
            # Only ours — see _release_flag_if_ours. A blind delete here handed the lock away
            # from whichever process had claimed it in the meantime.
            _atexit.register(lambda: _release_flag_if_ours(_RUNNING_FLAG))
            _atexit.register(_release_draining_flag)
            timeout_retry_queue = []  # (model, used_timeout) pairs to retry after all models
            # Attempts ALREADY SPENT on each model, by name. The retries are deferred out of the
            # main loop now, so the count cannot live in the loop variable any more — without
            # this a deferred model would silently get one retry instead of the two it is owed.
            _attempts_spent = {}
            cancelled = False
            processed_names = set()

            # Dynamic queue loop — re-reads models_discovered.json before each pick so
            # that drag-drop reorders from the dashboard take effect immediately.
            cancelled, hints = await _work_through_the_queue(
                page, dashboard, hints, processed_names, timeout_retry_queue,
                _attempts_spent, cancelled, relaunch=_relaunch_run_browser)

            # EVERY MODEL GETS ITS FULL THREE ATTEMPTS — they just happen HERE, not inline.
            #
            # This used to be "retry the timed-out models once". It is now where the second and
            # third attempts of anything that failed to submit also live, because doing them in
            # the main loop is what made the queue stand still for minutes with nothing
            # generating. Same work, same number of attempts, nothing given up on — moved to the
            # one place where blocking costs nothing, because there is nothing left to block.
            #
            # Walked as a QUEUE, not a for-loop over a snapshot: a model that fails its second
            # attempt is pushed back on for its third, and _attempts_spent (keyed by name, so it
            # survives the deferral out of the main loop) decides when a model is finished. A
            # plain for-loop would have given exactly one retry while the comment claimed three.
            cancelled, hints = await _finish_the_timed_out_models(
                page, dashboard, hints, timeout_retry_queue,
                attempts_spent=_attempts_spent, max_attempts=SUBMIT_ATTEMPTS,
                cancelled=cancelled)

            # FIX: clear the running-flag HERE, before the drain phase below, not
            # after. The dashboard/UI's "is a run in progress" signal is just this
            # flag file's existence (see server.py _get_status) — the main queue
            # and its normal retries are genuinely done at this point, and a user
            # watching the dashboard shouldn't have that "Running" indicator held
            # hostage by however long it takes a handful of slow/stuck jobs to
            # resolve after the fact. That confirmation work below is real and
            # worth doing, it just shouldn't block the "are we done" signal for a
            # small everyday queue the way it would for a big validation sweep.
            _release_flag_if_ours(_RUNNING_FLAG)
            # ...but say, in a way anything can read, that this process is NOT finished and
            # still owns the browser profile. See DRAINING_FLAG for what went wrong without it.
            _claim_draining_flag()
            dashboard.set_phase('draining')

            # Drain phase: give the watcher time to resolve every job it's still
            # tracking before we decide the run is really done. Bounded to 40 min
            # total so a handful of stuck/slow jobs can't hang the whole run
            # forever — anything still unresolved past that point keeps its
            # original tentative-success status (the most honest fallback, since
            # we genuinely don't know its real outcome).
            await _wait_for_the_last_generations(page, dashboard, hints, cancelled)

            # Final safety-net sweep: retry anything the watcher flagged as a
            # delayed failure DURING the drain wait above (after the last
            # interleaved call inside the main loop, so this should usually find
            # nothing — the per-model drain calls handle the common case within
            # moments of a failure being detected, per the "no exceptions, retry
            # immediately" requirement). Same shared helper, same 3-total-attempts
            # guarantee.
            # Retry-then-confirm, as a LOOP rather than a single pass.
            #
            # BUG: this used to be one drain followed by one confirmation wait, so a retry that
            # FAILED during that wait had nowhere to go. The watcher duly wrote it back to
            # delayed_failures.json and printed "will retry" — and then the run ended and
            # nothing ever read the file again. Observed live: AI Avatar failed attempt 1,
            # attempt 2 was submitted and failed during the confirm wait with "will retry", and
            # attempt 3 never happened. The 3-attempts-per-model promise was quietly broken for
            # any model whose SECOND attempt failed, which is exactly the case where the extra
            # attempt matters most.
            #
            # Rounds are bounded by MAX_MODEL_ATTEMPTS, and each pass consumes the entries it
            # claims, so this cannot spin: a model at the attempt cap is dropped by
            # _drain_delayed_failures itself. The overall deadline is a backstop for a site
            # that keeps handing back fresh failures.
            hints = await _retry_the_failures_until_dry(page, dashboard, hints, cancelled)

            # A callable, not the browser: the watcher may replace its own browser during the
            # shutdown wait, and a value captured here would name the dead one.
            await _stop_the_watcher_and_read_the_balance(
                page, dashboard, _watcher_stop, _watcher_task, lambda: _watcher_browser)

            # Phase 1 (queue + confirmation drain + delayed-failure retries) is
            # genuinely done now — this is the frontend's signal that it's safe
            # to offer the edit-verification rerun prompt (nothing left pending).
            # NOT 'complete' yet — that is what fires the completion popup, and the popup must
            # not appear while the browser is still open and the environment has not switched
            # back. Reported exactly that way: "the success popup just happened and the
            # secondary browser is still open, I'm still on the scheduler environment, and the
            # slack message hasn't been sent". Below this point the run still spends up to five
            # minutes backfilling preview images and then closes the browser, and for a
            # SCHEDULED run the environment handback and the Slack report only happen once this
            # process exits. The popup is set at the end instead — see set_phase('complete')
            # after the browser close.
            #
            # 'draining' keeps the dashboard honestly saying it is still finishing rather than
            # claiming a completion it has not reached.
            dashboard.set_phase('draining')

            # REPORT NOW, tidy up afterwards.
            #
            # The results are final at this instant. Everything below — backfilling thumbnails,
            # collecting video paths, closing the browser — is cosmetic housekeeping, and it used to
            # run BEFORE the summary and the Slack report. Observed live: the backfill hit its 300s
            # limit and the browser close its 90s limit, so a finished run sat silent for six and a
            # half minutes before saying a word. The user was watching a completed run with nothing
            # in Slack.
            #
            # Nothing in the report depends on the housekeeping, so the order was simply wrong.
            #
            # SETTLE THE BOOKS FIRST, and this line is where "report now" and "settle at the
            # end" collided: the settle lived in _finish_up_and_close, which the line above
            # deliberately moved to AFTER the report. So the summary, the write-up and Slack
            # all went out while seven tried-and-parked models still read as 'waiting', and
            # the run announced "NEVER TRIED: 7" about models whose real errors it was
            # holding (2026-08-25, twice — the second time with the settle already written).
            # The results are final at this instant; making them honest belongs at this
            # instant too, not three steps later.
            await _report_this_run(dashboard, hints)
            _already_reported = True

            # EXPERIMENTAL (result links): now that the completion modal has fired,
            # keep the session open a bit longer to reliably backfill every success's
            # result + thumbnail URL — video poster thumbnails render AFTER the job
            # completes, so this polls until they exist. The frontend shows each one
            # the moment it lands.
            # SKIP ENTIRELY when the results are about to be thrown away.
            #
            # A scheduled run that changes environment hands the environment back and clears the
            # run's results seconds after this finishes (see run_scheduled.py) — precisely so the
            # cards do not show another environment's outcome. Downloading local copies of
            # previews for cards that are about to be wiped is pure cost: it delays the browser
            # close, the completion popup, the Slack report and the handback, and not one of
            # those thumbnails is ever looked at.
            #
            # run_scheduled sets this only when it knows it will be switching back. A scheduled
            # run in the environment you were already in keeps its results on screen, so it keeps
            # its thumbnails too.
            await _finish_up_and_close(page, context, dashboard, cancelled)

    # Fallback only: the normal path reports the instant the run completes (see "REPORT NOW,
    # tidy up afterwards"). This covers a run that ended some other way — cancelled, or an
    # early return — so a run can never finish without saying anything.
        if not _already_reported:
            await _report_this_run(dashboard, hints)
            _already_reported = True          # or the finally below reports it a second time (B43)





    finally:
        # ANY way out of the run — returned, cancelled, or thrown — ends with the interface being
        # told. See _end_the_run_even_if_it_crashed for what happened instead of that.
        _end_the_run_even_if_it_crashed(dashboard, _already_reported)
# (The once-only report guard is PHASE.slack_report_posted — see oa_phase.py. Set the instant
#  a report is actually dispatched, so the belt-and-braces call on the way out of the edit
#  process cannot post a second copy of the same run.)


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


def _claude_asker(purpose=""):
    """(an ask callable, None) when this machine has a route to Claude, else (None, why not).

    `purpose` labels the ask for the end-of-run heartbeat ('write-up', 'learning', …) so the
    run can state what was asked and what answered instead of a bare count.

    Resolved here rather than inside the report for the reason the report's docstring gives: it
    stays a leaf. And resolved at CALL time rather than at import, because a teammate can
    connect Claude while the app is open and should not have to restart it to get a better
    write-up on the next run.

    THE REASON TRAVELS WITH THE ANSWER, and that is the fix rather than a nicety. This returned
    a bare None for three different situations, and the write-up printed the same sentence for
    all of them: "Claude is not connected on this machine". Reported flatly — "this is not true,
    claude was connected" — and it was not true: measured on that machine, Claude was available
    and the app had it enabled; what was off was the separate ask-on-runs switch. So the report
    named the wrong cause AND hid the one-click remedy. Anything that can be empty for several
    reasons has to say which.
    """
    # STOP MEANS STOP, and nothing after it is worth waiting for.
    #
    # Reported as the app "taking forever to cancel" and force-closed. The engine was innocent:
    # the console shows "Cancel requested" and the run summary in the same breath, 139 seconds
    # in. What ran on afterwards was this — four separate asks (the failure write-up, the
    # plain-English digest, fresh prompts for future runs, the saved-question pass), each with
    # its own timeout, about a run holding nothing: 0 succeeded, 38 never tried.
    #
    # Gated HERE because this is the one door all four go through, so there is no fifth ask to
    # remember. The write-up and the digest both fall back to their own templates when there is
    # no asker, which is exactly the right outcome for an abandoned run: it still gets a report,
    # immediately, saying what actually happened.
    if the_run_was_cancelled():
        return None, ("This run was stopped, so it did not ask Claude anything — the report "
                      "below is the app's own, written without waiting.")
    try:
        import claude_help
        # AND ONLY IF SOMEBODY TURNED IT ON FOR RUNS. Until this check existed, a machine with
        # Claude Code installed had EVERY run ask it — nobody opted in, and the first anyone
        # would know was the usage. Asked for in as many words: "i also want there to be an on
        # and off button for clause because some people might not want to spend their credits on
        # every automated run." Read fresh from the interface's own switch, so flipping it does
        # not need the app restarted; a run is its own process either way.
        if not claude_help.may_a_run_ask():
            if claude_help.is_available():
                return None, ("Claude is connected on this machine, but the \"Ask Claude about "
                              "each run\" switch is off, so this run did not ask. Turn it on "
                              "beside Claude in the sidebar, or in the schedule dialog.")
            return None, ("Claude is not connected on this machine, and the \"Ask Claude about "
                          "each run\" switch is off as well.")
        if claude_help.is_available():
            print(f"  Claude: {claude_help.describe()}")
            if purpose:
                # **kw, BECAUSE THE WRAPPER MUST NOT NARROW WHAT IT WRAPS. Taking only the
                # prompt made every caller's timeout unreachable: refresh_prompt_pool asks for
                # 40 seconds — it runs behind every finished run and must never hold the report
                # — got a TypeError from this lambda, fell back to asking without one, and
                # waited claude_help's 180-second default anyway. A wrapper that silently drops
                # an argument is worse than no wrapper, because the caller's intent looks honoured.
                return (lambda p, _pu=purpose, **kw: claude_help.ask(p, purpose=_pu, **kw)), None
            return claude_help.ask, None
        return None, "Claude is not connected on this machine."
    except Exception as exc:
        return None, ("Claude could not be reached on this machine (%s)."
                      % type(exc).__name__)


def _the_build_this_run_tested(dashboard):
    """The site build string this run recorded, or None. Never raises.

    OFF THE DASHBOARD IF IT IS STILL IN HAND, and off the run log otherwise — the early-exit
    paths call the write-up with no dashboard at all, and those are exactly the runs somebody
    wants a ticket from.
    """
    got = getattr(dashboard, "site_build", None)
    if got:
        return got
    try:
        with open(DASHBOARD_LOG_FILE, encoding="utf-8") as f:
            return (json.load(f) or {}).get("site_build") or None
    except Exception:
        return None


# ONE COPY OF THE END-OF-RUN SEQUENCE. These five calls were written out twice, and the order
# is not arbitrary: the settle has to run BEFORE the summary, or a tried-and-parked model is
# announced as "never tried" — the bug the comment at the first call site describes at length,
# and which happened twice. An ordering that subtle, written out twice, is one edit away from
# disagreeing: the same shape as the three hand-written add-button tests found the same
# afternoon, which disagreed and cost four models four runs.
async def _report_this_run(dashboard, hints=None):
    # WAIT FOR A VERDICT BEFORE PUBLISHING ONE. Inside the helper rather than at each call
    # site, so a future third way of ending a run cannot report a number that is already stale.
    await _settle_the_stragglers(dashboard, hints or {})
    _settle_the_books_on_unfinished(dashboard)
    dashboard.print_summary()          # says where the log was saved, as part of saying it
    _write_the_failure_writeup(dashboard)
    _post_slack_report_for_manual_run(dashboard)


def _write_the_failure_writeup(dashboard=None):
    """Write this run's failures to a text file, sorted by whose problem they are.

    ASKED FOR AS EXACTLY THIS SHAPE: "a pre written TXT file to review that I could download,
    review, and then copy and paste if i agree that they are a bug." Not a panel, not a filed
    ticket — nothing leaves the machine and nothing reaches the web team without being read
    first.

    WRITTEN ON EVERY RUN, deliberately unlike the Slack report. That one is armed by a switch
    because it posts to a shared channel and a throwaway test must not reach the team. This is
    a local file that costs nothing and tells nobody, so gating it would only mean the run you
    most wanted it for is the one that did not write it.

    AND FROM ALL THREE PLACES A RUN CAN FINISH, including the early exits. A run stopped by
    hand is exactly when somebody wants to know what went wrong — the run that prompted this
    was stopped at 57 passed and 11 failed with "I am getting WAY too many errors" — so a
    write-up that only appeared after a clean finish would miss its own reason for existing.

    Never raises and never blocks: a run that finished must not be turned into a failure by the
    thing describing it.
    """
    try:
        # Imported here, like its neighbour does — the engine does not carry either at module
        # level, so a reporting dependency can never stop the engine from starting.
        import slack_notify
        import qa_report as _qa
        results, _credits, _e_results, _e_credits, _e_total = slack_notify.read_run_summary(
            DASHBOARD_LOG_FILE)
        if not results:
            return None
        started = getattr(slack_notify.read_run_summary, "last_started", None)
        # DOES THIS LOG BELONG TO THIS RUN? A process that ran nothing must write nothing.
        #
        # Caught by the repo, not by reasoning: a suite that merely STARTS the engine reached a
        # cleanup path, this read the run log left over from a previous day, and wrote a
        # write-up for that old run into the source tree — where it was then committed. The
        # same class as the ledger being polluted by the suite that tested it: the artefact
        # whose value is that you can trust it, made untrustworthy by something checking it.
        #
        # The dashboard's start_time is stamped when THIS process built it, and the log's is
        # written from that same value, so a mismatch means the log is somebody else's. This
        # also makes the file's own claim true rather than nearly true: it describes the run it
        # is named after, always.
        try:
            _mine = getattr(getattr(dashboard, "start_time", None), "isoformat", lambda: None)()
        except Exception:
            _mine = None
        if _mine and started and str(started) != str(_mine):
            return None
        _asker, _why_no_claude = _claude_asker(purpose='run write-up')
        path = _qa.write_qa_report(
            results,
            out_dir=_os.path.dirname(_os.path.abspath(DASHBOARD_LOG_FILE)),
            env_label=_env_cfg.get_active_environment_key(),
            started_iso=started,
            ledger_rows=_qa.read_ledger_since(started),
            # THE RUN'S OWN EVENT LOG, so a clip can be cut from the moment each model went
            # RUNNING to the moment it went FAILED — the settings being filled, then straight
            # to the refusal, with the wait between them removed.
            history=getattr(slack_notify.read_run_summary, "last_history", None),
            video_dir=_VIDEO_DIR,
            clip_dir=_os.path.join(_ARTIFACTS_DIR, "bug_clips"),
            # AND CLAUDE, IF THIS MACHINE HAS A WAY TO ASK. Passed in rather than imported by
            # the report, so the thing that writes the file never depends on the thing that
            # connects to Claude — and a machine with nothing connected still gets the whole
            # file from the app's own rules. The reason travels with it so the file can say
            # which of the several "no answer" situations it is in.
            ask=_asker, claude_note=_why_no_claude,
            # WHICH BUILD OF THE SITE THIS RUN TESTED, read off its own footer during the
            # run. Every ticket used to ask the reader to fill this in by hand.
            site_build=_the_build_this_run_tested(dashboard))
        # THE RUN, IN PLAIN ENGLISH — one paragraph, template-first so a machine with no
        # Claude still gets a true one; Claude (when connected) only makes it read better.
        # Written to its own small file too, because the scheduled runner posts Slack from
        # its own process and reads it from there.
        _digest = None
        try:
            _census_now = media_census_text(rolls=_MODEL_MEDIA_ROLL)
            _digest, _dhow = _qa.plain_english_digest(
                results,
                ask=_claude_asker(purpose='digest')[0],
                env_label=_env_cfg.get_active_environment_key(),
                census_line=next((ln.strip() for ln in (_census_now or "").splitlines()
                                  if "split over rollable" in ln), None),
                credits=getattr(dashboard, "credits_spent", None))
            print(f"  Run digest ({_dhow}): {_digest}")
            with open(_os.path.join(_os.path.dirname(_os.path.abspath(DASHBOARD_LOG_FILE)),
                                    "run_digest_last.txt"), "w", encoding="utf-8") as _df:
                _df.write(_digest or "")
        except Exception:
            pass
        # The heartbeat snapshot for the FILE — taken after the write-up and digest asks so
        # it covers them; the learning ask lands later and is covered by the console line.
        _heartbeat = ""
        try:
            import claude_help as _chb2
            _heartbeat = _chb2.heartbeat_line()
        except Exception:
            pass
        # AND THE PLAIN-TEXT RUN LOG BESIDE IT, which is the app's own LOG button as a file.
        # Written here rather than by the interface because a scheduled run has no interface —
        # and it is what the Slack report attaches alongside the failure write-up.
        try:
            _log_txt = _qa.write_run_log_text(
                results,
                _os.path.join(_os.path.dirname(_os.path.abspath(DASHBOARD_LOG_FILE)),
                              "run_log_%s.txt" % (str(started or "")[:19]
                                                  .replace(":", "-").replace("T", "-"))),
                env_label=_env_cfg.get_active_environment_key(),
                started_iso=started,
                edit_results=getattr(dashboard, "edit_results", None),
                # THE TWO SECTIONS THAT LEFT SLACK. They live in this file now, so the pointer
                # in the channel leads to them rather than to nothing.
                history=getattr(slack_notify.read_run_summary, "last_history", None),
                costs=_load_costs_for_report(),
                # FRESH at write time rather than a stash of the console print, so landings
                # from the edit passes are in the file's copy too — and the Claude heartbeat
                # rides with it, so the file states what was asked and what answered.
                census=((media_census_text(rolls=_MODEL_MEDIA_ROLL) or "")
                        + ("\n\n" + _heartbeat if _heartbeat else "")).strip(),
                digest=_digest)
            _report_files.clear()
            _report_files.extend([f for f in (path, _log_txt) if f])
        except Exception:
            pass
        if path:
            print(f"Failure write-up saved to: {path}")
        # AND THE RUN TEACHES THE APP WHAT ITS OWN FAILURES TAUGHT, after the report rather than
        # before it: the report is the deliverable and must not wait on anything, and the learner
        # reads the same ownership rulebook the report's two lists come from, so it can only ever
        # touch failures the report already called the app's own.
        _learn_from_our_own_failures(results)
        return path
    except Exception as _e:
        print(f"Note: the failure write-up could not be written ({_e}) — the run is unaffected.")
        return None



def _learn_from_our_own_failures(results):
    """One question after a run: which of OUR failures can the app fix by remembering something.

    ASKED FOR: "can we also build in a self learning routine for any errors that are on our side
    after each run? Activly, automatically, fix our program to be better." This is that, and its
    limits are written where it lives — see oa_selflearn: a closed set of levers, every value
    validated against the site's own schema before it is written, nothing touched on a site-side
    failure, and everything recorded so a change that did not help is taken back out on the next
    run rather than left to rot.

    AFTER EVERYTHING ELSE, in its own try, and never able to fail a run: a learner that could
    break a finished run would be a poor trade for a value remembered.
    """
    try:
        import oa_selflearn as _learn
        import qa_report as _q
        said = _learn.learn_from_this_run(
            results,
            whose=_q.whose_problem,
            # THE ASKER, NOT THE PAIR. _claude_asker returns (ask, why-not) since the report
            # learned to say which situation it is in — and this call site kept passing the
            # whole pair where a callable is expected, inside a try that swallowed the
            # failure. Claude's half of the learning was silently off from the moment of that
            # refactor until "SINCE THATS WHAT I TOLD YOU TO DO!!!!" — the learner itself was
            # fine the entire time.
            ask=_claude_asker(purpose='failure learning')[0],
            known_models=set((load_models() or {}).keys()) if isinstance(load_models(), dict)
            else {m.get("name") for m in (load_models() or []) if isinstance(m, dict)},
            schemas=_model_schemas_snapshot(),
        )
        # AND THE QUESTIONS SAVED WHILE CLAUDE WAS UNREACHABLE — a failure on a machine
        # that could not ask still becomes a lesson at the first run that can (the owner's
        # "not make the same mistakes twice no matter if … connected to Claude").
        # FRESH PROMPTS FOR FUTURE RUNS, while Claude is already on the line — the banks
        # stay the floor, this only adds variety on top (owner: "as capable and as
        # intelligent as it can be").
        try:
            refresh_prompt_pool(_claude_asker(purpose='prompt variety')[0])
        except Exception:
            pass
        said += _learn.answer_queued_questions(
            ask=_claude_asker(purpose='saved questions')[0],
            known_models=set((load_models() or {}).keys()) if isinstance(load_models(), dict)
            else {m.get("name") for m in (load_models() or []) if isinstance(m, dict)},
            schemas=_model_schemas_snapshot(),
        )
        if said:
            print("\nWHAT THE APP LEARNED FROM ITS OWN FAILURES")
            for line in said:
                print(line)
    except Exception as _e:
        print(f"Note: the learning pass did not run ({_e}) — the run and its report are "
              f"unaffected.")
    # THE HEARTBEAT, after everything that could ask has asked: what Claude was asked this
    # run and what answered — so "Claude: on" can never quietly mean "Claude: broken" (that
    # silence once lasted from a refactor until the owner noticed by hand).
    try:
        import claude_help as _chb
        print("  " + _chb.heartbeat_line())
    except Exception:
        pass


def _model_schemas_snapshot():
    """The schemas already loaded this run, or an empty map. The referee for any learned option.

    Asked of the module that owns them rather than read out of it — see all_schemas there for
    why. Not fetched: this runs after the site work is finished, and a learner is not a reason to
    talk to the site again.
    """
    try:
        from oa_model_knowledge import all_schemas
        return all_schemas()
    except Exception:
        return {}


def _post_slack_report_for_manual_run(dashboard=None):
    """Post this run's report to Slack if the sidebar's "Send to Slack" switch was
    armed for it. Scheduled runs always report and don't come through here.

    The switch arms ONE run and is cleared below once used, which is the user's
    explicit choice: a throwaway test can never quietly reach the team channel
    weeks later because someone left a toggle on. Clearing it here rather than in
    the UI means it happens even if the dashboard was reloaded mid-run.

    Deliberately skipped when --queue-file is set: that means run_scheduled.py
    launched us, and IT posts the report once we exit. Posting here as well would
    put every scheduled run in the channel twice.

    Everything is inside one try: a Slack outage, missing credentials or a
    malformed report must not change the exit status of a run that already
    finished. The report is built from run_log.json, so it says exactly what the
    dashboard shows.
    """
    if PHASE.slack_report_posted:
        return
    if PHASE.queue_file_override:
        return
    # Same reason as --queue-file above, for the phase that does not carry one: the edit
    # child of a scheduled run is launched with only --edit-test, so this env marker is
    # what identifies it. run_scheduled.py reports for both halves itself.
    if _os.environ.get("OTOY_SCHEDULED_RUN") == "1":
        return
    if not _get_ui_pref("slackReportManualRun", False):
        return

    # WAIT FOR THE EDIT ROUND when one is coming, so the report covers BOTH.
    #
    # With Edit Verification on, every confirmed success is resubmitted through its Edit
    # form once the main run finishes — that is a second half of the same job, and it spends
    # roughly as much again. This posted the moment the FIRST half ended, so the channel got
    # "All 5 models succeeded · 68 credits" with no mention that a second round was about to
    # start, and nothing at all when it did. Reported exactly that way.
    #
    # The edit round runs as its own process (--edit-test), so this one cannot wait for it.
    # Instead it stays quiet and leaves the switch ARMED: the edit process comes through
    # here too when it finishes, and by then run_log.json holds both halves, so the report
    # it builds covers both. Whichever process is last to finish is the one that reports.
    #
    # Keyed on whether a round will ACTUALLY run, not merely on the setting — see
    # _edit_round_is_coming. Holding on the setting alone is what made a run where nothing
    # was confirmed go permanently silent.
    _nothing_to_verify = False
    if not PHASE.is_edit_test and _get_ui_pref("editVerificationEnabled", False):
        if _edit_round_is_coming(dashboard):
            print("  [slack] holding the report — Edit Verification is on, so the edit round "
                  "will report both halves when it finishes")
            return
        _nothing_to_verify = True
        print("  [slack] Edit Verification is on, but no model was confirmed successful, so "
              "no edit round will start — reporting now instead of going silent")

    # Disarm FIRST, so a crash while posting still can't leave the switch on and
    # silently report the next run too.
    _clear_ui_pref("slackReportManualRun")
    try:
        import slack_notify
        if not slack_notify.is_configured():
            print("\nSlack: this run was set to report, but no credentials are "
                  "saved on this machine — nothing posted.")
            return
        (results, credits, edit_results, edit_credits,
         _edit_total) = slack_notify.read_run_summary(DASHBOARD_LOG_FILE)
        # A report built from nothing announces "All 0 models succeeded". read_run_summary
        # degrades to empty rather than raising when the log is missing or corrupt, which is
        # right for it and wrong for us: better to say nothing than to tell the channel a run
        # went perfectly when we cannot read what happened.
        if not results and not edit_results:
            print("\nSlack report skipped — the run log could not be read, and a report built "
                  "from nothing would claim a clean run.")
            return
        # THE FILES GO UP FIRST, so their links can be written INTO the message rather than
        # discovered after it is posted. Asked for repeatedly, in the end as: "i want to auto
        # upload it somewhere that can be downloaded from a hyperlink that is placed in the
        # Slack message." A failed or unconfigured upload costs the links and nothing else.
        _report_links, _links_why = slack_notify.links_for_report_files(
            list(_report_files),
            stamp=getattr(slack_notify.read_run_summary, "last_started", None))
        if _report_links:
            print("  report files uploaded: " + ", ".join(u for _n, u in _report_links))
        elif _links_why and "no hosting" not in _links_why:
            print("  report files not uploaded: " + _links_why)
        text, status = slack_notify.build_run_report(
            results,
        # THE RUN, IN PLAIN ENGLISH — written by the engine at run end (Claude-polished when
        # connected, the rules' template when not); read from its file because this builder
        # stays file-access-free by design and this caller is the one that reads.
        digest=_read_run_digest(),
            # WHAT THE SITE SAID, including on models the app recovered — nine of one run's
            # ten failures were retried away and never reached the team.
            history=getattr(slack_notify.read_run_summary, "last_history", None),
            # AND WHEN THIS RUN BEGAN, so the "generated twice" section
            # can only report duplicates from THIS run and not weeks of ledger.
            started_iso=getattr(slack_notify.read_run_summary,
                                "last_started", None),
            # AND EACH MODEL'S OWN HISTORY, so one that got markedly slower than it
            # used to be is named — the one regression a run cannot see in itself.
            costs=_load_costs_for_report(),
            env_label=_env_cfg.get_active_environment_key(),
            schedule_label="Manual run",
            # WORDED FROM WHAT WILL ACTUALLY HAPPEN, and the first choice is the one that was
            # asked for repeatedly: REAL DOWNLOAD HYPERLINKS in the message, to copies of the
            # two files the app uploads for itself (see report_hosting). Slack-native
            # attachment is the fallback when hosting is not set up; the in-app pointer is the
            # fallback to that.
            files_note=(slack_notify.files_note_from_links(_report_links)
                        or ("attached to this message."
                            if slack_notify.files_are_attachable() else None)),
            credits_spent=credits,
            edit_results=edit_results,
            # Was missing, so a hand-started run's edit half showed a duration and no cost
            # while the scheduled path showed both.
            edit_credits=edit_credits,
            edit_total=_edit_total,
            note=("Edit Verification was on, but no model was confirmed successful — there was "
                  "nothing to verify, so no second round ran." if _nothing_to_verify else None),
        )
        # Before the post, not after: a crash mid-post must not let the belt-and-braces call
        # in __main__ send a second copy.
        PHASE.slack_report_posted = True
        ok, detail = (slack_notify.post_message(text, status=status) if _report_links
                      else slack_notify.send_report_with_files(text, status,
                                                               list(_report_files)))
        print(f"\nSlack report: {'sent' if ok else 'not sent'} ({detail})")
        _record_slack_outcome(ok, detail, _links_why if not _report_links else "")
    except Exception as e:
        print(f"\nSlack report skipped ({e})")
        _record_slack_outcome(False, "%s: %s" % (type(e).__name__, e), "")


def _record_slack_outcome(ok, detail, links_why):
    """Leave a record of what the Slack report actually did, and re-arm after a failure.

    "Slack didn't work again", three times, unanswerable every time: this path speaks only to
    stdout and nothing captures stdout. The switch is consumed BEFORE the post (deliberately —
    a crash mid-post must not let the next run report itself), so a failed post left no switch,
    no message and no reason, which from outside is identical to never having armed it. I read
    that absence as "it was never armed" and said so, and was wrong.

    RE-ARMED ONLY ON FAILURE, which is not what the disarm-first rule guards against: that rule
    stops a run that HAS reported reporting twice, and a run that reported nothing still owes
    one. Never raises — a reporting problem must not change a finished run's outcome."""
    try:
        _env_cfg.atomic_write_json(
            _os.path.join(_env_cfg.BASE_DIR, "slack_last_report.json"), {
                "when": datetime.now().isoformat(timespec="seconds"), "sent": bool(ok),
                "detail": str(detail or "")[:400],
                "files": str(links_why or "")[:200],
            }, attempts=2, delay=0.1)
    except Exception:
        pass
    if not ok:
        try:
            _set_ui_pref("slackReportManualRun", True)
            print("  [slack] the report did not go out — the switch is left ON so the next "
                  "run reports, and the reason is saved in slack_last_report.json")
        except Exception:
            pass

















    # THE SUMMARY AND THE REPORT NOW LIVE INSIDE the browser session above, before the
    # housekeeping — see "REPORT NOW, TIDY UP AFTERWARDS". They used to sit here, after three
    # unbounded awaits, which is how a wedged browser could swallow a whole round's report.
    #
    # There is deliberately no second call here: __main__ wraps this entire coroutine in a
    # try/finally that reports on every early exit, and PHASE.slack_report_posted makes the pair
    # add up to exactly one message.






# ── The edit-verification round moved out on 13 August ────────────────────────────────────────
# Re-exported here so every existing caller — the server, the scheduled runner, the CLI, the
# tests — keeps working unchanged. A split that forces its callers to be edited on the same day
# is two changes pretending to be one, and the August split shipped fourteen broken references
# doing exactly that.
#
# Imported at the BOTTOM on purpose. oa_edit_round imports this module back, and the cycle only
# resolves if this module is fully defined before that import runs.
from oa_edit_round import (
    _edit_round_is_coming, load_edit_test_queue, run_edit_round_cli,
)

if __name__ == "__main__":
    import argparse as _ap
    _parser = _ap.ArgumentParser()
    _parser.add_argument("--slow-mo", type=int, default=0,
                         help="Playwright slow_mo delay in ms (0 = full speed)")
    _parser.add_argument("--edit-test", action="store_true",
                         help="Run the Phase 2 edit-verification queue (edit_test_queue.json) "
                              "instead of the normal model queue")
    _parser.add_argument("--queue-file", default=None,
                         help="JSON file holding the model names to run ({\"models\": [...]}), "
                              "instead of the catalog's active flags. Used by scheduled runs so "
                              "they never modify the queue the user set up by hand.")
    _parser.add_argument("--resume-from", default=None,
                         help="run_log.json of an INTERRUPTED run to continue: its finished "
                              "results are carried onto the board and only the models that never "
                              "finished are queued. Born 2026-08-25, when a Windows restart killed "
                              "a 1,135-model run 613 successes in.")
    _args = _parser.parse_args()
    if _args.queue_file:
        PHASE.queue_file_override = _args.queue_file
    if _args.resume_from:
        PHASE.resume_from = _args.resume_from
    if _args.edit_test:
        PHASE.is_edit_test = True
        run_edit_round_cli(_args.slow_mo)
    else:
        asyncio.run(main(slow_mo=_args.slow_mo))
