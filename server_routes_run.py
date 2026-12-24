"""Starting a run, stopping one, and saying what it is doing.

THE TWO EXPENSIVE ONES ARE READS, NOT WRITES. `/api/status` is polled every two seconds for the
whole length of a run and answers from flag files rather than doing any work of its own; the run
log reaches a couple of megabytes on a full catalogue and is answered conditionally and gzipped,
so an unchanged poll costs a stat().

CANCELLING IS NOT ONE THING. Asking a run to stop is the polite path and usually works; a run
that has stopped listening has to be ended the blunt way, and the flag files are how a separate
process is told either way. That is why stopping has more code in it than starting.

STARTING IS DELIBERATELY TOLERANT OF A GARBLED REQUEST. A run with no options is a legitimate
thing to ask for, and refusing to start one because the options could not be parsed would be the
wrong trade — that is the only route here that swallows a bad body rather than answering 400.
"""
import gzip as _gzip
import json
import os
import subprocess
import threading
import time as _time

import server_state as _state
# _BadRequest lives on the server module: it is the signal the dispatcher turns into a
# 400, and it deliberately subclasses BaseException so a handler's own `except
# Exception` cannot swallow it.

from server_state import (  # noqa: F401
    _BadRequest, _claim_running_flag, _edit_round_wanted, _flag_is_live, _launch_lock,
    _persistent_logs_dir, _result_lock, _pid_is_alive, _pinned_env, _rollback_flag,
    _rotate_log, _stamp_flag_pid,
)
from server_children import (  # noqa: F401
    _enforce_cancel, _launch_hidden_batch, _spawn_edit_round, _watch_run_for_edit_round,
    _write_edit_queue,
)
from server_runlog import _confirmed_success_names, tidy_interrupted_run  # noqa: F401
from server_scan import _busy_reason, _wipe_thumb_cache  # noqa: F401

class RunRoutes:
    def _get_run_log(self):
        """The run log, conditionally and compressed.

        THE BIGGEST THING THIS SERVER SENDS, and it had no owner: it fell through to the static
        handler, which stamps cache headers only on .html and .js. So the file the interface
        polls every two seconds — reaching about 1.9 MB on a full run — was sent in full on
        every poll, uncompressed, with no ETag.

        Two separate wins, and they apply at different times. The ETag covers the quiet stretches
        — the confirmation drain, a finished run left on screen, the hours the window sits in the
        tray — where the file does not change and the answer becomes a header. Compression covers
        the rest: this is repetitive JSON, and it is the same bytes whether or not anything moved.

        `Cache-Control: no-cache` means "cache it, but ask first", which is what a poll wants. It
        also closes a real hazard: with a Last-Modified and no directive, a browser is free to
        reuse the body on its own judgement, so the start of a NEW run could be read from a
        cached copy of the last one."""
        path = _state._RUN_LOG
        try:
            st = os.stat(path)
        except OSError:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.send_header("Access-Control-Allow-Origin", self._cors_origin())
            self.end_headers()
            return
        etag = f'"{st.st_mtime_ns}-{st.st_size}"'
        if self._answered_not_modified(etag):
            return
        try:
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError as e:
            self._error(str(e))
            return
        headers = [("Content-Type", "application/json"), ("ETag", etag),
                   ("Cache-Control", "no-cache")]
        if "gzip" in (self.headers.get("Accept-Encoding") or ""):
            # LEVEL 3, NOT 6 (B32, 2026-09-10): on the real file level 3 keeps 87% of level 6's
            # ratio in about 55% of the time, and this runs in the request thread on every change.
            body = _gzip.compress(body, 3)
            headers.append(("Content-Encoding", "gzip"))
        self.send_response(200)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.end_headers()
        self.wfile.write(body)

    def _get_status(self):
        """Whether anything is running right now — a run, a discovery scan, a sync, the edit round — plus the flags the interface uses to decide what to enable.

        Polled every two seconds by the interface, so it stays small and reads flag files rather than doing any work of its own."""
        result_file      = os.path.join(_state.BASE_DIR, "discovery_result.json")
        sync_result_file = os.path.join(_state.BASE_DIR, "sync_result.json")
        discovery_result = None
        sync_result      = None
        # FIX: atomic read+delete under _result_lock so concurrent /api/status
        # polls can't both read the same result or race on os.remove().
        with _result_lock:
            if os.path.exists(result_file):
                try:
                    with open(result_file, encoding="utf-8") as f:
                        discovery_result = json.load(f)
                    os.remove(result_file)
                except Exception:
                    pass
            if os.path.exists(sync_result_file):
                try:
                    with open(sync_result_file, encoding="utf-8") as f:
                        sync_result = json.load(f)
                    os.remove(sync_result_file)
                except Exception:
                    pass
        self._ok({
            "discovery_running":  _flag_is_live(_state._DISCOVERY_FLAG),
            "automation_running": _flag_is_live(_state._RUNNING_FLAG),
            # NOT folded into automation_running — that one drives the "Running" light and
            # is meant to go out early. This is the separate question "does something still
            # own the browser?", which the desktop shell asks before deciding whether the
            # server it found is safe to replace. See _state._DRAINING_FLAG.
            "automation_draining": _flag_is_live(_state._DRAINING_FLAG),
            "sync_running":       _flag_is_live(_state._SYNC_FLAG),
            # THE ENVIRONMENT'S OWN USERNAME AND PASSWORD WERE REFUSED, and the run is parked
            # until a new one is saved. Reported on every poll rather than once, because it is
            # a condition the person has to clear, not an event — see _state's note beside the
            # flag for why it is not a one-shot result like the two above.
            "credentials_refused": _flag_is_live(_state._CREDENTIALS_REFUSED_FLAG),
            "discovery_result":   discovery_result,
            "sync_result":        sync_result,
            # IS THE WINDOW IN THE TRAY? The interface cannot answer this for itself, and it
            # has been guessing wrong.
            #
            # Every poller and animation gate keys off `document.hidden`. The window is hidden
            # by Win32 ShowWindow(SW_HIDE) from the shell's flag-watcher thread, and in WebView2
            # `visibilityState` follows CoreWebView2Controller.IsVisible — which a window-level
            # hide does not necessarily toggle. If it does not, every poll runs at full rate and
            # every animation keeps compositing, all night, to paint a window nobody can see.
            #
            # The flag IS the whole answer, which is what makes this reliable rather than
            # another guess: both Tauri commands that could hide the window (hide_to_tray,
            # minimize_all_to_tray) have no caller at all — Tauri 2 blocks command calls from
            # the http:// origin the interface loads over, which is why the button posts to this
            # server instead. The shell's watcher thread hides on this file existing and shows
            # on it going away, so nothing hides the window without it.
            #
            # One os.path.exists on a request that already does four of them.
            "tray_hidden":        os.path.exists(
                os.path.join(_state.BASE_DIR, "tray_minimize.flag")),
        })

    def _clear_run_log(self):
        """Delete run_log.json so the dashboard resets to show the current queue."""
        try:
            path = _state._RUN_LOG
            if os.path.exists(path):
                os.remove(path)
            # The cards are going; their pictures go with them.
            _wipe_thumb_cache("Reset was pressed")
            self._ok({"cleared": True})
        except Exception as e:
            self._error(str(e))

    def _cancel(self, flag_name, owner_flag=None, grace_s=20):
        """Ask whichever job owns `flag_name` to stop, and MAKE it stop if asking doesn't work.

        SHARED BY EVERY CANCEL ROUTE — the run, the edit round, discovery and the favourites
        sync all come through here, which is why this first line names the flag rather than
        "a run". API.md takes each route's description from the method it dispatches to, so a
        first line saying "ask a RUN to stop" was printed against Cancel Sync as though it
        described cancelling a sync.

        Cancel used to write the stop flag and nothing else. The script polls that flag
        between steps, which is fine right up until it is sitting inside a long wait —
        and it usually is. Reported live: Cancel did nothing at all, and the app had to
        be closed with the X; the run log shows it was 46 seconds into a page wait at the
        time, so the flag simply was not being looked at. Killing the app to stop a run
        then produced a second problem, because nothing recorded that the run had been
        abandoned.

        So: still ask first, because a cooperative stop lets the run close its browser
        and write its results properly. But if the process is still there after the grace
        period, end it. A Cancel button that cannot cancel is worse than no button.
        """
        try:
            with open(os.path.join(_state.BASE_DIR, flag_name), 'w'):
                pass
            if flag_name == "stop_automation.flag":
                # Remember it, because the stop flag itself will not survive: the run
                # CLEARS it on its way out, so by the time the process exits there is
                # nothing on disk left saying this was a cancellation. Without this, a
                # cancelled run still got its edit round.
                _state._run_cancelled.set()
            if owner_flag:
                owners = ((owner_flag,) if isinstance(owner_flag, str) else tuple(owner_flag))
                threading.Thread(
                    target=_enforce_cancel,
                    args=(tuple(os.path.join(_state.BASE_DIR, f) for f in owners), grace_s),
                    daemon=True).start()
            self._ok({"stopping": True})
        except Exception as e:
            self._error(str(e))

    def _run_automation(self):
        """Start a run of the active queue.

        The body is optional — a run with no options is a legitimate request — and a malformed one is deliberately tolerated rather than refused: starting the run is worth doing even if the options could not be read."""
        running_flag = _state._RUNNING_FLAG
        stop_flag    = os.path.join(_state.BASE_DIR, "stop_automation.flag")

        # POST {editRound: true} when the Edit Verification switch is on. The server has to
        # be told, because the server — not the page — is what starts the second half now
        # (see _watch_run_for_edit_round). Read before anything else so the request body is
        # always consumed, whatever happens next.
        try:
            payload = self._body(allow_empty=True) or {}
        except _BadRequest:
            payload = {}          # starting a run is worth doing even with a garbled body
        edit_round = bool(payload.get("editRound"))

        # FIX: atomic check-and-claim prevents two otoy_automation.py processes
        # from running simultaneously and double-spending generation credits.
        # The claim alone is not enough — see _busy_reason for the two windows where the
        # running flag is legitimately absent while the browser profile is still held.
        with _launch_lock:
            busy = _busy_reason()
            if busy:
                self._ok({"started": False, "reason": busy})
                return
            if not _claim_running_flag(running_flag):
                self._ok({"started": False, "reason": "already running"})
                return

        log_out = log_err = None
        try:
            try: os.remove(stop_flag)
            except OSError: pass
            _state._run_cancelled.clear()
            script = os.path.join(_state.BASE_DIR, "otoy_automation.py")
            # FIX: open log files before Popen; close in finally so they are
            # never leaked even when Popen raises (e.g. _state.PYTHON_EXE not found).
            # All runtime logs live under test-results/logs/ (gitignored),
            # keeping the project root free of generated clutter.
            _logs_dir = _persistent_logs_dir()
            _rotate_log(_logs_dir, "console_log")
            _rotate_log(_logs_dir, "console_err")
            log_out = open(os.path.join(_logs_dir, "console_log.txt"), "w", encoding="utf-8")
            log_err = open(os.path.join(_logs_dir, "console_err.txt"), "w", encoding="utf-8")
            _run_env = _pinned_env()
            if _state.BROWSERS_DIR:
                _run_env["PLAYWRIGHT_BROWSERS_PATH"] = _state.BROWSERS_DIR
            _launched_at = _time.time()
            _si = subprocess.STARTUPINFO()
            _si.dwFlags    = subprocess.STARTF_USESHOWWINDOW
            _si.wShowWindow = 0  # SW_HIDE — hidden console satisfies Playwright's Node driver
            _proc = subprocess.Popen(
                # -u (unbuffered) so console_log/err are written line-by-line and
                # are never lost if the process is killed mid-run — without it,
                # block-buffered stdout/stderr vanished on an abnormal exit,
                # leaving 0-byte logs that hid a packaged-only crash (the missing
                # headless-shell watcher failure).
                [_state.PYTHON_EXE, "-X", "utf8", "-u", script],
                cwd=_state.BASE_DIR,
                env=_run_env,
                stdout=log_out,
                stderr=log_err,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
                startupinfo=_si,
            )
            _stamp_flag_pid(running_flag, _proc.pid)
            # ALWAYS watch, and decide at the end. The thread costs nothing while it waits,
            # and deciding here would mean a switch flipped mid-run was ignored — which is
            # a thing people do, and which used to work when the page made this call.
            # _run_env goes with it so the second half runs where the first one did: a
            # round that re-reads the environment from a shared file when it happens to
            # start is how a verification pass once ran against a paid account.
            threading.Thread(target=_watch_run_for_edit_round,
                             args=(_proc, _run_env, edit_round, _launched_at),
                             daemon=True).start()
            self._ok({"started": True})
        except Exception as e:
            _rollback_flag(running_flag)
            self._error(str(e))
        finally:
            # FIX: always close the file handles — Popen duplicates them to the
            # child process, so closing here doesn't affect the child's stdio.
            if log_out is not None:
                try: log_out.close()
                except OSError: pass
            if log_err is not None:
                try: log_err.close()
                except OSError: pass

    def _run_edit_test(self):
        """Phase 2 (edit-verification) on demand: POST {models: [name, ...]}.

        The automatic second half of a run no longer comes through here — the server starts
        that itself when the main run's process ends (see _watch_run_for_edit_round), so it
        survives a page reload and cannot collide with a scheduled run's own. Nothing in the
        UI calls this today; it stays as the way to run a verification pass over a chosen
        set of models without a main run in front of it, and it is the only entry point that
        does the queue-building and the launch in one step for a caller that already knows
        its list.

        Claims the same automation_running.flag — Phase 1 and Phase 2 can never run
        concurrently, both need the same browser_profile.
        """
        running_flag = _state._RUNNING_FLAG

        # Read the body BEFORE claiming anything, so a refusal still consumes the request.
        try:
            payload = self._body(allow_empty=True) or {}
        except _BadRequest:
            payload = {}
        names = payload.get("models", [])
        if not isinstance(names, list) or not names:
            self._ok({"started": False, "reason": "no models specified"})
            return

        with _launch_lock:
            busy = _busy_reason()
            if busy:
                self._ok({"started": False, "reason": busy})
                return
            if not _claim_running_flag(running_flag):
                self._ok({"started": False, "reason": "already running"})
                return

        try:
            queue = _write_edit_queue(names)
            _state._run_cancelled.clear()
            _proc = _spawn_edit_round()
            _stamp_flag_pid(running_flag, _proc.pid)
            self._ok({"started": True, "count": len(queue)})
        except Exception as e:
            _rollback_flag(running_flag)
            self._error(str(e))
