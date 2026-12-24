"""What is running, how far it has got, and how to undo a switch that did not finish.

THE PROGRESS BAR AT THE BOTTOM OF BOTH PAGES reads one file, and this is everything that writes
it. Four different things can be scanning — an environment switch, "Update New Models", "Update
All Models", and the popular/favourites sync — and from the interface's point of view they are
one bar, so they share one shape of progress record.

`_busy_reason` is the other half of the same question, asked the other way round: before starting
anything, what is already going? It answers in a sentence the interface can show, because "busy"
on its own is the least useful thing a program can say.

AND THE ROLLBACK. An environment switch that dies partway through leaves the app pointing at an
environment whose catalogue was never reconciled — the dashboard naming one place while every
action targets another. The pending-switch file is how that is noticed on the next start, and
`_revert_to_scan_progress_from_env` is how it is undone.
"""
import json
import os
import shutil

import environment_config as _env_cfg
import server_state as _state
from server_state import (  # noqa: F401
    _atomic_write_json, _flag_is_live, _revert_pending_switch, _rollback_flag,
    _scan_progress_lock,
)

def _busy_reason():
    """Why a new run cannot start right now, in words the dashboard can show — or None."""
    if _flag_is_live(_state._SCHEDULED_FLAG):
        return "a scheduled run is in progress"
    if _flag_is_live(_state._DRAINING_FLAG):
        return "the previous run is still confirming its results"
    return None


def _write_scan_progress(data):
    with _scan_progress_lock:
        _atomic_write_json(_state.SCAN_PROGRESS_FILE, data)


def _start_scan_progress(kind, label, from_env=None):
    """Called right before launching any of the 4 scan triggers (env switch,
    Update New Models, Update All Models, Sync Popular & Favorites) — sets
    the initial state the ScanProgressBar reads. category_total starts at 0
    (unknown until detect_page_types runs); discover_models.py/
    sync_popular_favorites.py fill in real numbers as they go.

    from_env (env-switch only): the environment we're switching AWAY from,
    stamped here so Cancel can still roll back even if _state.PENDING_SWITCH_FILE has
    already been removed by a fast _watch_scan_completion (the ~1s poll gap
    between the switch committing and the UI hiding the Cancel button — see
    _revert_to_scan_progress_from_env). discover_models.py's _write_progress
    MERGES, so this key survives every progress update it writes afterward."""
    _write_scan_progress({
        "kind": kind,
        "label": label,
        "phase": "discovery" if kind != "sync" else "sync",
        "category_index": 0,
        "category_total": 0,
        "category_label": "",
        "detail": "Starting…",
        "done": False,
        "from_env": from_env,
    })


def _revert_to_scan_progress_from_env(reason):
    """Fallback revert for when _state.PENDING_SWITCH_FILE is already gone. A switch
    can COMMIT (discovery finishes, _watch_scan_completion removes the pending
    marker) in the ~1-second gap between the backend marking the scan done and
    the frontend's next poll hiding the Cancel button — so a Cancel click that
    lands in that window finds no marker to roll back, and the target
    environment wrongly sticks (confirmed live: Dev→Beta-Prod cancel left the
    app on Beta-Prod). The pre-switch environment is ALSO stamped into
    scan_progress.json (see _start_scan_progress's from_env), which outlives the
    marker, so Cancel can still honor the user's intent. Only reverts an
    env-switch progress record, and only when from_env is real and differs from
    the current active env (never a spurious no-op or cross-kind revert).
    Returns the environment key reverted to, else None."""
    try:
        with _scan_progress_lock:
            if not os.path.exists(_state.SCAN_PROGRESS_FILE):
                return None
            with open(_state.SCAN_PROGRESS_FILE, encoding="utf-8") as f:
                data = json.load(f)
    except Exception:
        return None
    if data.get("kind") != "env_switch":
        return None
    from_env = data.get("from_env")
    if (from_env in _env_cfg.ENVIRONMENT_KEYS
            and from_env != _env_cfg.get_active_environment_key()):
        try:
            _env_cfg.set_active_environment_key(from_env)
            print(f"Environment switch {reason} — reverted to '{from_env}' (scan_progress fallback)")
            return from_env
        except Exception:
            return None
    return None


def _watch_scan_completion(proc, clear_pending_switch=False, owner_flag=None):
    """Runs in a daemon thread. The flag files (discovery_running.flag etc.)
    can't reliably tell us when a CHAINED sequence of scripts (e.g.
    discover_models.py then sync_popular_favorites.py in the same .bat) has
    truly finished — each script's own liveness check only tracks ITS OWN
    pid, so the flag looks stale the instant the first script in the chain
    exits, even though the next one is still running. Waiting on the actual
    Popen handle for the whole `cmd /c bat` process is the only signal that's
    accurate regardless of how many commands the bat chains together.

    clear_pending_switch=True is set ONLY for an environment-switch launch
    (discovery + chained sync) — once the WHOLE chain exits with a genuine
    success code, the switch is considered actually complete, and
    _state.PENDING_SWITCH_FILE is removed. A nonzero exit (e.g. the user manually
    closing the discovery/sync browser windows, which makes Playwright raise
    inside the script instead of exiting cleanly) reverts the active
    environment back to whichever one it was before, immediately — this used
    to only be caught on the NEXT app restart's startup check (see run()),
    leaving the UI pointed at a "switched" environment all session even
    though the reconcile never actually happened."""
    try:
        proc.wait()
    except Exception:
        pass

    # THE CHAIN HAS ACTUALLY FINISHED — release the running flag now.
    #
    # This is the other half of the mechanism the docstring above describes. The flag was
    # claimed here, for the whole chain, and discover_models.py used to delete it the moment
    # ITS work was done — ~50 lines before it even closed its own browser, and long before
    # auto_trainer and the requirements pass had run. In that window _busy_reason() answered
    # None, so the interface would start a second discovery or a Popular & Favorites sync,
    # and all of those open browser_profile_discovery — which Chromium permits exactly one
    # process to hold. The stated reason the flag exists is to stop "two concurrent discovery
    # processes from starting and corrupting models_discovered.json".
    #
    # Waiting on the Popen handle is the only accurate signal, however many commands the .bat
    # strings together, and this thread is already doing exactly that. _rollback_flag rather
    # than os.remove: it declines to delete a flag some OTHER live process now owns.
    if owner_flag is None:
        _rollback_flag(_state._DISCOVERY_FLAG)   # a scan chain — discovery owns the whole .bat
    else:
        _rollback_flag(owner_flag)        # a sync — it owns its own flag

    # Figure out the real outcome BEFORE touching scan_progress.json, so the
    # ScanProgressBar can show a genuinely different state for "reverted"
    # instead of always landing on the same "Done!" a success gets.
    reverted_to = None
    if clear_pending_switch:
        # A clean exit code alone is NOT proof the switch should commit: a
        # cancel sets stop_discovery.flag, and discover_models.py can still exit
        # 0 after honoring it. So treat "stop flag present" as cancelled too,
        # not just a nonzero exit — otherwise a cancelled-but-graceful run would
        # commit the target environment anyway. _cancel_discovery already
        # reverts on its own; this is the belt-and-suspenders path for the exit
        # itself, and its fallback covers the poll-gap race where the pending
        # marker was already cleared before Cancel was clicked.
        stop_flagged = os.path.exists(os.path.join(_state.BASE_DIR, "stop_discovery.flag"))
        if proc.returncode == 0 and not stop_flagged:
            try:
                if os.path.exists(_state.PENDING_SWITCH_FILE):
                    os.remove(_state.PENDING_SWITCH_FILE)
            except OSError:
                pass
        else:
            reverted_to = _revert_pending_switch("failed or was cancelled")
            if not reverted_to:
                reverted_to = _revert_to_scan_progress_from_env("failed or was cancelled")

    with _scan_progress_lock:
        try:
            if os.path.exists(_state.SCAN_PROGRESS_FILE):
                with open(_state.SCAN_PROGRESS_FILE, encoding="utf-8") as f:
                    data = json.load(f)
            else:
                data = {}
            data["done"] = True
            if reverted_to:
                data["failed"] = True
                data["label"] = f"Reverting to {_env_cfg.get_environment(reverted_to)['label']}"
            _atomic_write_json(_state.SCAN_PROGRESS_FILE, data)
        except Exception:
            pass


def _wipe_thumb_cache(why=""):
    """Delete the cached pictures — the stills, the video frames and the mesh renders.

    They only ever describe the run that produced them, and the run log they belong to is being
    thrown away by whoever called this. Left behind they are dead weight: this cache reached
    147 MB over 53 cards in one session, including a 92 MB animated GIF the site returned as a
    "thumbnail". Reset is exactly when that should go.

    The uninstaller still preserves this directory — that rule is about not destroying a user's
    data when they remove the app, not about keeping stale pictures across a reset.

    Never raises: clearing a cache must not be able to fail the request it rode in on."""
    try:
        d = os.path.join(_state.BASE_DIR, "_thumb_cache")
        if not os.path.isdir(d):
            return 0
        n = sum(1 for f in os.listdir(d) if os.path.isfile(os.path.join(d, f)))
        shutil.rmtree(d, ignore_errors=True)
        if n:
            print(f"  [reset] cleared {n} cached picture(s) — {why or 'the run log was reset'}")
        return n
    except Exception as e:
        print(f"  [reset] could not clear the picture cache (non-fatal): {e}")
        return 0
