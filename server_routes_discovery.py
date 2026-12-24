"""The routes that go and look at the site: discovery, a full re-scan, and the sync.

FOUR TRIGGERS, ONE PROGRESS BAR. "Update New Models", "Update All Models", the popular/favourites
sync and an environment switch all open a browser and walk the site, and from the interface's
point of view they are one bar at the bottom of the screen. They are separate routes because they
mean different things, and they share their progress reporting because the person watching does
not care which one is running — only how far it has got.

REFUSING IS MOST OF THE WORK. A scan deletes and rewrites the catalogue that a run reads before
every model, so starting one during a run would pull the ground out from under it. Each of these
asks what is already happening first, and says so in a sentence the interface can show — "busy"
on its own being the least useful answer a program can give.
"""
import json
import os

import environment_config as _env_cfg
import server_state as _state
import threading

from server_state import (  # noqa: F401
    _atomic_write_json, _claim_running_flag, _flag_is_live, _launch_lock, _persistent_logs_dir,
    _revert_pending_switch, _rollback_flag, _rotate_log, _scan_progress_lock, _stamp_flag_pid,
)
from server_children import _launch_hidden_batch
from server_scan import (  # noqa: F401
    _busy_reason, _revert_to_scan_progress_from_env, _start_scan_progress,
    _watch_scan_completion, _write_scan_progress,
)

class DiscoveryRoutes:
    def _get_scan_progress(self):
        """GET: live progress for whichever of the 4 scan triggers (env
        switch, Update New Models, Update All Models, Sync Popular &
        Favorites) is currently running — powers the bottom ScanProgressBar
        on both Dashboard and Catalog. {"active": false} when nothing has
        ever run or the last run's "done" state has already been consumed."""
        try:
            with _scan_progress_lock:
                if not os.path.exists(_state.SCAN_PROGRESS_FILE):
                    self._ok({"active": False})
                    return
                with open(_state.SCAN_PROGRESS_FILE, encoding="utf-8") as f:
                    data = json.load(f)
            data["active"] = True
            self._ok(data)
        except Exception as e:
            self._error(str(e))

    def _cancel_discovery(self):
        """Cancel a running discovery / Update New / Update All / environment-
        switch scan. Sets the stop flag (the script polls it and exits), and —
        if an ENVIRONMENT SWITCH is in flight — rolls the active environment
        back to the original IMMEDIATELY. Aborting a switch means "stay where I
        was", and we do it here rather than waiting on the script's exit code so
        the fallback is instant and independent of how the script winds down.
        (_revert_pending_switch removes _state.PENDING_SWITCH_FILE, so the later
        _watch_scan_completion pass sees nothing to do — no double revert.)"""
        try:
            with open(os.path.join(_state.BASE_DIR, "stop_discovery.flag"), 'w'):
                pass
            reverted = _revert_pending_switch("cancelled")
            if not reverted:
                # _state.PENDING_SWITCH_FILE may already be gone if the switch committed
                # in the poll-gap before the UI hid Cancel — fall back to the
                # from_env stamped in scan_progress so the user's Cancel is still
                # honored. See _revert_to_scan_progress_from_env.
                reverted = _revert_to_scan_progress_from_env("cancelled")
            if reverted:
                # Reflect the rollback in the ScanProgressBar right away.
                with _scan_progress_lock:
                    try:
                        data = {}
                        if os.path.exists(_state.SCAN_PROGRESS_FILE):
                            with open(_state.SCAN_PROGRESS_FILE, encoding="utf-8") as f:
                                data = json.load(f)
                        data["done"] = True
                        data["failed"] = True
                        data["label"] = f"Reverting to {_env_cfg.get_environment(reverted)['label']}"
                        data["detail"] = "Cancelled — rolled back to the previous environment"
                        _atomic_write_json(_state.SCAN_PROGRESS_FILE, data)
                    except Exception:
                        pass
            self._ok({"stopping": True, "reverted_to": reverted})
        except Exception as e:
            self._error(str(e))

    def _may_launch_a_scan(self, running_flag):
        """Claim the machine for a scan, or answer the request explaining why not.

        ONE COPY OF A GUARD THAT WAS WRITTEN TWICE, byte for byte, in _run_discovery and
        _run_discovery_full. It is the thing that stops two Chromium processes opening the same
        browser profile, and that class of bug has already shipped twice here — so a fix applied
        to one copy and missed in the other is the obvious next instance. Forty-six duplicated
        lines is precisely the shape that invites it.

        Returns True when the caller may go ahead. Every False has ALREADY answered the request,
        so the caller must simply return.

        A SCAN NEEDS THE BROWSER PROFILE TOO. The running flag is legitimately absent through a
        run's whole 40-minute confirmation drain and while a scheduled run holds the machine, so
        claiming it was never proof the machine was free — the launch endpoints for RUNS were
        given this guard and the scan endpoints were not.

        AND THE OTHER CLAIMANT ON THIS PROFILE. A Popular & Favourites sync opens
        browser_profile_discovery too, and Chromium permits exactly one process per profile
        directory. _run_sync has always refused to start during a scan; the same question was
        never asked in this direction, so Sync -> Update New Models launched a second Chromium
        onto a locked profile — reachable in one click, with the button not greyed out. The
        second scan dies on the lock, the .bat's `if errorlevel 1 exit /b 1` propagates, and the
        user is shown a failed scan whose real cause (a sync three minutes ago) appears nowhere.

        ASKED HERE RATHER THAN FOLDED INTO _busy_reason(). That helper answers the question about
        the RUN's profile, and run_scheduled calls it inside a three-hour lock-wait loop — adding
        scan/sync to it would make a nightly run sit out a scan that never conflicted and then
        post "skipped" to the team channel.

        AND NOT WHILE A RUN IS LIVE, which is a policy decision rather than a bug fix and was
        raised rather than assumed. It is NOT a profile conflict — a run and a scan use different
        profile directories on purpose. It is the CATALOG: "Update All Models" deletes the master
        catalog and every per-environment one outright, and even "Update New Models" rewrites the
        active environment's as it goes, while the run re-reads that same file before picking
        every model.
        """
        with _launch_lock:
            busy = _busy_reason()
            if busy:
                self._ok({"started": False, "reason": busy})
                return False
            if _flag_is_live(_state._SYNC_FLAG):
                self._ok({"started": False, "reason": "sync running"})
                return False
            if _flag_is_live(_state._RUNNING_FLAG):
                self._ok({"started": False, "reason": "a run is in progress"})
                return False
            if not _claim_running_flag(running_flag):
                self._ok({"started": False, "reason": "already running"})
                return False
        return True

    def _run_discovery(self, kind="update_new", label=None, from_env=None):
        """Scan the site for models not already in the catalogue — "Update New Models".

        kind/label feed the ScanProgressBar — _switch_environment()
        overrides both; the plain "Update New Models" button leaves the
        defaults.

        Popular/Favorited/Unpublished refresh: this used to take an
        also_sync param, set ONLY by _switch_environment(), that chained a
        full sync_popular_favorites.py run afterward (its own separate
        8-page loop re-reading those 3 flags for every model). Removed —
        discover_models.py's own verify_catalog_deep() ("Catalog
        verification" at the end of ITS run, unconditional) now reads and
        applies those same flags in a single "All"-filter pass instead, so
        every call here already gets that refresh without a second script.
        The standalone "Sync Popular & Favorites" sidebar button is
        unaffected — see _run_sync, which still launches
        sync_popular_favorites.py directly on its own."""
        if label is None:
            label = "Update New Models"
        running_flag = _state._DISCOVERY_FLAG
        stop_flag    = os.path.join(_state.BASE_DIR, "stop_discovery.flag")
        bat          = os.path.join(_state.BASE_DIR, "_run_discovery.bat")

        # FIX: atomic check-and-claim under _launch_lock prevents two concurrent
        # discovery processes from starting and corrupting models_discovered.json.
        if not self._may_launch_a_scan(running_flag):
            return
        try:
            try: os.remove(stop_flag)
            except OSError: pass
            discover = os.path.join(_state.BASE_DIR, "discover_models.py")
            trainer  = os.path.join(_state.BASE_DIR, "auto_trainer.py")
            pipeline = os.path.join(_state.BASE_DIR, "run_scan_pipeline.py")
            with open(bat, "w", encoding="utf-8") as f:
                f.write("@echo off\n")
                # FIX: without this, Python's stdout defaults to the system's
                # ANSI codepage (cp1252 here) whenever it's redirected to a
                # file/pipe instead of a real console — and every one of
                # these scripts prints Unicode box-drawing characters
                # (── / →) for section headers, which crash immediately with
                # UnicodeEncodeError the moment stdout isn't a real console.
                # This never surfaced before _launch_hidden_batch (which
                # redirects stdout to a log file) — a real Windows console
                # (the old cmd /k, visible-window behavior) supports full
                # Unicode via the Win32 console API regardless of codepage,
                # but a file/pipe redirect doesn't. _run_automation/
                # _run_edit_test never hit this because they pass `-X utf8`
                # directly to python; PYTHONUTF8=1 is the env-var equivalent,
                # set once here so it applies to every line in this bat.
                f.write('SET "PYTHONUTF8=1"\n')
                if _state.BROWSERS_DIR:
                    # FIX: SET "VAR=value" syntax handles paths with spaces/special chars
                    f.write(f'SET "PLAYWRIGHT_BROWSERS_PATH={_state.BROWSERS_DIR}"\n')
                f.write(f'"{_state.PYTHON_EXE}" "{discover}"\n')
                # Plain sequential .bat lines run regardless of whether the
                # PREVIOUS line failed — with no gate here, closing discover's
                # browser windows (a nonzero exit) still let every later step,
                # including a second sync scan the user never asked to see,
                # launch anyway. `if errorlevel 1` is true for ANY nonzero
                # exit code; exit /b propagates that same code out to the
                # whole `cmd /c bat` process, which is also what
                # _watch_scan_completion's failure branch (env-switch revert)
                # keys off of — one signal, both consumers.
                f.write('if errorlevel 1 exit /b 1\n')
                # trainer --resume / the requirements pipeline are Dev-master-
                # scoped concepts (help_tooltips/capability-flag backfill,
                # model_requirements.json) — skip them entirely on Beta-Prod/
                # Production, where discover_models.py's own Dev-as-master
                # reconcile already gives every model a complete profile
                # (copied from Dev, or freshly/fully scanned if genuinely
                # new). Running them there would be pure wasted time.
                if _env_cfg.is_master():
                    f.write(f'"{_state.PYTHON_EXE}" "{trainer}" --resume\n')
                    f.write('if errorlevel 1 exit /b 1\n')
                    f.write(f'"{_state.PYTHON_EXE}" "{pipeline}" --requirements-only\n')
                    f.write('if errorlevel 1 exit /b 1\n')
            _start_scan_progress(kind, label, from_env=from_env)
            proc = _launch_hidden_batch(bat, "discovery_log.txt")
            _stamp_flag_pid(running_flag, proc.pid)
            threading.Thread(
                target=_watch_scan_completion,
                args=(proc,), kwargs={"clear_pending_switch": kind == "env_switch"},
                daemon=True,
            ).start()
            self._ok({"started": True})
        except Exception as e:
            # FIX: clean up both the flag and the bat file so next launch is clean
            _rollback_flag(running_flag)
            try: os.remove(bat)
            except OSError: pass
            self._error(str(e))

    def _run_discovery_full(self):
        """Re-scan every category from scratch — "Update All Models".

        The slow one: it revisits models already in the catalogue rather than only looking for new ones, which is what makes it able to notice a model that CHANGED."""
        # Defense-in-depth: the frontend already hides/disables "Update All
        # Models" whenever Beta-Prod/Production is active, but guard it here
        # too — a full deep-rescan only ever makes sense against Dev, the
        # master catalog every other environment reconciles against.
        if not _env_cfg.is_master():
            self._error(
                f"Full rescan is Dev-only (current environment: "
                f"'{_env_cfg.get_active_environment_key()}'). Switch to Development first."
            )
            return

        running_flag = _state._DISCOVERY_FLAG
        stop_flag    = os.path.join(_state.BASE_DIR, "stop_discovery.flag")
        bat          = os.path.join(_state.BASE_DIR, "_run_discovery_full.bat")

        if not self._may_launch_a_scan(running_flag):
            return
        try:
            try: os.remove(stop_flag)
            except OSError: pass
            discover = os.path.join(_state.BASE_DIR, "discover_models.py")
            trainer  = os.path.join(_state.BASE_DIR, "auto_trainer.py")
            pipeline = os.path.join(_state.BASE_DIR, "run_scan_pipeline.py")
            with open(bat, "w", encoding="utf-8") as f:
                f.write("@echo off\n")
                # See the identical comment in _run_discovery — stdout must
                # be forced to UTF-8 or every Unicode print (── / →) crashes
                # the moment it's redirected to a log file instead of a
                # real console.
                f.write('SET "PYTHONUTF8=1"\n')
                if _state.BROWSERS_DIR:
                    f.write(f'SET "PLAYWRIGHT_BROWSERS_PATH={_state.BROWSERS_DIR}"\n')
                f.write(f'"{_state.PYTHON_EXE}" "{discover}" --full\n')
                # Gate each chained step on the previous one's success — same
                # rationale as _run_discovery. This matters MORE here: --full
                # wipes all 4 catalog files up front, so if the deep rescan
                # exits nonzero (e.g. the user closes the browser mid-scan)
                # the master catalog is left partially rebuilt — letting the
                # trainer/pipeline then run against that half-populated state
                # would bake the incomplete scan in. The gate also makes the
                # bat's overall exit code reflect the REAL failure instead of
                # whatever the last (still-succeeding) step returned, which is
                # what _watch_scan_completion inspects.
                f.write('if errorlevel 1 exit /b 1\n')
                f.write(f'"{_state.PYTHON_EXE}" "{trainer}" --resume\n')
                f.write('if errorlevel 1 exit /b 1\n')
                f.write(f'"{_state.PYTHON_EXE}" "{pipeline}" --requirements-only\n')
                f.write('if errorlevel 1 exit /b 1\n')
            _start_scan_progress("update_all", "Update All Models")
            proc = _launch_hidden_batch(bat, "discovery_full_log.txt")
            _stamp_flag_pid(running_flag, proc.pid)
            threading.Thread(target=_watch_scan_completion, args=(proc,), daemon=True).start()
            self._ok({"started": True})
        except Exception as e:
            _rollback_flag(running_flag)
            try: os.remove(bat)
            except OSError: pass
            self._error(str(e))

    def _run_sync(self):
        """Refresh which models the site currently marks popular, and which this account has favourited."""
        running_flag   = _state._SYNC_FLAG
        discovery_flag = _state._DISCOVERY_FLAG
        stop_flag      = os.path.join(_state.BASE_DIR, "stop_sync.flag")
        bat            = os.path.join(_state.BASE_DIR, "_run_sync.bat")

        with _launch_lock:
            # _flag_is_live, not os.path.exists — this was the one gate in the file that
            # asked the plain question. A force-killed scan leaves its flag behind, and
            # os.path.exists cannot tell that from a live one, so Sync refused forever with
            # "discovery running" and this call site had no way to clear it. _flag_is_live
            # checks the owning PID and deletes the flag when the owner is gone.
            if _flag_is_live(discovery_flag):
                self._ok({"started": False, "reason": "discovery running"})
                return
            busy = _busy_reason()
            if busy:
                self._ok({"started": False, "reason": busy})
                return
            if not _claim_running_flag(running_flag):
                self._ok({"started": False, "reason": "already running"})
                return

        try:
            try: os.remove(stop_flag)
            except OSError: pass
            script = os.path.join(_state.BASE_DIR, "sync_popular_favorites.py")
            with open(bat, "w", encoding="utf-8") as f:
                f.write("@echo off\n")
                # See the identical comment in _run_discovery — stdout must
                # be forced to UTF-8 or every Unicode print (── / →) crashes
                # the moment it's redirected to a log file instead of a
                # real console.
                f.write('SET "PYTHONUTF8=1"\n')
                if _state.BROWSERS_DIR:
                    f.write(f'SET "PLAYWRIGHT_BROWSERS_PATH={_state.BROWSERS_DIR}"\n')
                f.write(f'"{_state.PYTHON_EXE}" "{script}"\n')
            _start_scan_progress("sync", "Syncing Popular & Favorites")
            proc = _launch_hidden_batch(bat, "sync_log.txt")
            _stamp_flag_pid(running_flag, proc.pid)
            threading.Thread(target=_watch_scan_completion, args=(proc,),
                             kwargs={"owner_flag": _state._SYNC_FLAG}, daemon=True).start()
            self._ok({"started": True})
        except Exception as e:
            _rollback_flag(running_flag)
            try: os.remove(bat)
            except OSError: pass
            self._error(str(e))
