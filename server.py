"""
Local web server for OTOY Automation.
Serves static files (dashboard, catalog) and handles:
  POST /api/save-models    — saves full model active/inactive set
  POST /api/toggle-model   — toggle a single model (no full-overwrite race)
  POST /api/run-discovery  — launches discover_models.py in a new window
"""
import browser_session as _bsess
import asyncio
import ctypes
import gzip as _gzip
import http.server, json, os, socketserver, subprocess, sys, threading
import environment_config as _env_cfg
import slack_notify as _slack_notify
import schedule_tasks as _schedule_tasks
import server_state as _state

# THE FILE-AND-FLAG LAYER, which used to be defined here. Imported by name rather than with a
# star so this list IS the record of what the server depends on.
#
# TWO SPELLINGS, AND THE DIFFERENCE MEANS SOMETHING. A name imported here is one only this module
# reads; `_state.NAME` further down marks one that a SECOND module reads too. That distinction is
# load-bearing rather than stylistic: importing copies the value into this namespace, so a test
# that redirects a path by rebinding it reaches this module's copy and not the other's — which
# either fails confusingly or, worse, passes while asserting against the live file. Anything read
# in more than one place therefore has exactly one binding, in server_state, and exactly one
# place to redirect. When a constant below starts being read elsewhere, it moves to the other
# spelling; tests/test_structural_budget.py checks that it did.
from server_state import (  # noqa: F401
    _BadRequest, PORT, _DASHBOARD_PREFS, _SCHEDULES, _STALE_FLAG_GRACE_S, _atomic_write_json,
    _bundled_py, _claim_running_flag, _discovered_file, _edit_round_wanted, _flag_is_live,
    _launch_lock, _models_lock, _persistent_logs_dir, _pid_is_alive, _pinned_env, _result_lock,
    _revert_pending_switch, _rollback_flag, _rotate_log, _scan_progress_lock, _schedules_lock,
    _stamp_flag_pid,
)

# RUN'S ROUTES, which used to be defined here. Inherited, not imported:
# they are request handlers and need this class's own _ok/_body/_error.
from server_routes_run import RunRoutes  # noqa: F401

# DISCOVERY'S ROUTES, which used to be defined here. Inherited, not imported:
# they are request handlers and need this class's own _ok/_body/_error.
from server_routes_discovery import DiscoveryRoutes  # noqa: F401

# SCAN, which used to be defined here.
from server_scan import (  # noqa: F401
    _busy_reason, _revert_to_scan_progress_from_env, _start_scan_progress,
    _watch_scan_completion, _wipe_thumb_cache, _write_scan_progress,
)

# THE CATALOGUE'S ROUTES, which used to be defined here. Inherited rather than imported:
# they are request handlers and need this class's own _ok/_body/_error.
from server_routes_models import ModelRoutes, _catalog_for_ui, _model_costs_file  # noqa: F401

# CHILDREN, which used to be defined here.
from server_children import (  # noqa: F401
    _enforce_cancel, _launch_hidden_batch, _spawn_edit_round, _watch_run_for_edit_round,
    _write_edit_queue,
)

# READING THE RUN LOG, which used to be defined here. Imported by name so this line is
# the record of what the server asks of it.
from server_runlog import (  # noqa: F401
    _SCHED_EXIT_RE, _confirmed_success_names, _forget_results_for,
    _history_from_log, tidy_interrupted_run,
)


# When launched by Electron, skip opening a browser — Electron manages the window.
_ELECTRON_MODE = '--no-browser' in sys.argv


# Suppress console-window flashes from helper subprocesses (Playwright's internals,
# tasklist checks, and anything else that doesn't ask for a window of its own).
#
# This used to activate ONLY when the browsers/ folder was present, i.e. only in the
# packaged build — so running from the repo flashed a burst of black terminal windows
# on the desktop, several in a row, each too brief to read. They were reported as
# appearing "so fast you can barely see them", which is exactly what an unsuppressed
# helper process looks like.
#
# There was never a reason for the dev build to behave differently here: the console
# a developer actually reads is the one the server was STARTED from, which this cannot
# affect, and the windows that are genuinely wanted (the discovery views) ask for
# CREATE_NEW_CONSOLE explicitly and are left alone by the check below.
#
# Now one shared module rather than a copy living here. This was the only copy for a long
# time, which is precisely why it did not work: the processes that spawn the most helpers
# — the automation, the scanner, the sync, the tray watcher — never import server, so none
# of them were covered. Importing no_console is the whole effect.
import no_console  # noqa: F401,E402

# The real path, kept separately because tests reassign _SCHEDULES to an isolated copy.
# Comparing the two is how the startup sync knows not to reconcile Windows' own task
# list against a file that isn't the user's — see _sync_schedule_tasks.
_UI_SCHEDULES_REAL = _SCHEDULES









































def _report_hosting_status():
    """configured/repo only — the token never travels, the same as every credential here."""
    try:
        import report_hosting as _rh
        cfg = _rh.load_config()
        return {"configured": bool(cfg.get("github_token")), "repo": cfg.get("repo", "")}
    except Exception:
        return {"configured": False, "repo": ""}


def _claude_status():
    """What the interface needs to know about Claude on this machine, and nothing more.

    THE KEY IS NEVER IN HERE. Same write-only rule the Slack bot token follows: a secret that
    goes out over an API can end up in a log or a devtools panel, and the panel only ever needs
    to overwrite it, never to read it back. So this reports the ROUTE and a sentence, not the
    credential.

    Never raises — the status endpoint is polled, and a machine with nothing connected is the
    normal case rather than an error.
    """
    try:
        import claude_help
        return {
            "route": claude_help.how_it_would_ask(),      # 'cli' | 'api' | None
            "available": claude_help.is_available(),
            "detail": claude_help.describe(),
            # Whether a key is stored, so the panel can say "saved" without ever showing it.
            "key_saved": bool((claude_help.load_config() or {}).get("api_key")),
            # WHETHER IT HAS EVER ACTUALLY ANSWERED. 'ok', 'failed', or None for never asked.
            # The route alone only says the command line is INSTALLED, and a green light from
            # something that has never worked is the one kind of wrong worth designing against.
            "last": claude_help.last_outcome(),
            # AND WHETHER ANYBODY TURNED IT ON. Both default to off: until these existed, a
            # machine with Claude Code installed had every run ask it, which nobody opted into.
            # The interface hides its whole Claude page when the first is off.
            "enabled": claude_help.is_switched_on(),
            "on_runs": claude_help.may_a_run_ask(),
        }
    except Exception:
        return {"route": None, "available": False, "key_saved": False,
                "enabled": False, "on_runs": False,
                "detail": "Claude could not be checked on this machine."}


def _site_the_cards_came_from():
    """Which site the results on screen belong to — not necessarily the one selected now.

    The environment can be switched after a run, and the cards do not move with it: a dev run's
    failure opened on Beta-Prod would search a history that has never seen it. Any recorded
    result link carries the site it came from, so that is the honest answer. The active
    environment is the fallback only for a run log with no links at all — nothing has run yet,
    or every single model failed.
    """
    try:
        import urllib.parse as _up
        with open(_state._RUN_LOG, encoding="utf-8") as f:
            log = json.load(f) or {}
        for block in ("results", "edit_results"):
            for r in (log.get(block) or {}).values():
                u = (r or {}).get("result_url")
                if u:
                    parts = _up.urlparse(u)
                    if parts.scheme and parts.netloc:
                        return f"{parts.scheme}://{parts.netloc}"
    except Exception:
        # torn-read-ok: reads the run log to answer one question and never writes it. An
        # unreadable log falls through to the active environment, which is the same answer
        # this gives for a run log with no result links in it.
        pass
    return _env_cfg.base_url(_env_cfg.get_active_environment_key())



















def load_schedules():
    """The saved scheduled runs, as a list. Module-level (not a handler method)
    so the firing engine can read the same list without going through HTTP.

    Shape per entry — see also ScheduleFormModal.tsx, which writes these:
      id        unique key, generated client-side
      label     free-text name shown in the agenda/calendar
      env       'dev' | 'betaprod' | 'prod'
      date      'YYYY-MM-DD'   (local date, not UTC — see the note in the UI)
      time      'HH:MM'        (24h, local)
      repeat    'once' | 'daily' | 'weekly'
      source    which models to run: 'active' (whatever's active at run time),
                'popular' | 'favorites' | 'my_favorites' | 'unpublished'
                (resolved live from the catalog at run time), 'custom' or
                'snapshot' (both use the frozen `models` list below)
      models    explicit model names — only meaningful for custom/snapshot
      enabled   paused schedules stay in the list but never fire
    """
    try:
        if os.path.exists(_SCHEDULES):
            with open(_SCHEDULES, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
            # Tolerate a {"schedules": [...]} wrapper in case a future version
            # needs to store sibling keys alongside the list.
            if isinstance(data, dict) and isinstance(data.get("schedules"), list):
                return data["schedules"]
    except Exception:
        # torn-read-ok: reading empty is only half the danger and the other half is guarded
        # below — an unreadable file returns no schedules so the app still starts, and
        # _schedules_are_readable stops anything from ACTING on that emptiness.
        pass
    return []


def _schedules_are_readable():
    """False when schedules.json exists but will not parse.

    An unreadable schedules file reads as "no schedules at all", and two separate things then
    treat that as the user's intent:

      * saving — the endpoints below read the list, change one entry and write it back, so a
        torn read means one schedule replacing all of them;
      * the startup sync — it PRUNES every registered Windows task the file does not mention,
        so an empty read deregisters the lot. The long comment on _sync_schedule_tasks is
        there because that exact deletion already happened twice from a different cause. This
        is the third way in.

    Both callers ask here first. Neither can tell the difference on its own: an empty list is
    a perfectly ordinary answer, which is what made this invisible.
    """
    _, safe = _env_cfg.read_json(_SCHEDULES, [], label="schedules.json")
    return safe


def _write_schedules(schedules):
    if not _schedules_are_readable():
        raise _BadRequest(
            "Your scheduled runs could not be read from disk, so this change was not saved — "
            "saving now would have replaced every schedule you have with just this one. A copy "
            "of the unreadable file has been kept next to it, ending in .corrupt.")
    _atomic_write_json(_SCHEDULES, schedules)






def _backfill_run_history():
    """Give any schedule with no recorded runs the history its log already proves.

    One pass at startup, and only ever ADDS to schedules that have nothing — a live
    record written by run_scheduled.py is always more trustworthy than a parsed log,
    so it is never overwritten.
    """
    try:
        with _schedules_lock:
            schedules = load_schedules()
            changed = False
            for s in schedules:
                if s.get("runs") or s.get("last_run"):
                    continue
                history = _history_from_log(s.get("id"))
                if history:
                    s["runs"] = history
                    s["last_run"] = history[-1]
                    changed = True
            if changed:
                _write_schedules(schedules)
        if changed:
            print("Scheduled runs: recovered past run history from the run logs")
    except Exception as e:
        print(f"Scheduled runs: history backfill skipped ({e})")


# ── Threaded server: each request runs in its own thread so one slow
#    file-write can never block the accept loop and cause ERR_CONNECTION_REFUSED
class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    request_queue_size = 64   # default is 5 — keep more connections in the backlog




# Bodies this long or longer leave _ok gzipped when the client accepts it (B32). Under it the
# encoding header outweighs the saving; ~150-byte status answers stay as they are.
_GZIP_FROM = 4096


class Handler(RunRoutes, DiscoveryRoutes, ModelRoutes, http.server.SimpleHTTPRequestHandler):
    # KEEP THE CONNECTION OPEN. BaseHTTPRequestHandler defaults to HTTP/1.0, which closes the
    # socket after every response — and this app polls itself several times a second for hours,
    # with a fresh thread per request behind ThreadingMixIn. That is tens of thousands of TCP
    # handshakes and thread spawns per overnight run, most of them to deliver an unchanged
    # 155-byte body that the ETag machinery has already decided not to send.
    #
    # Safe here because every response this class writes sets Content-Length — `_ok`, `_error`
    # and the 304 path all do, and SimpleHTTPRequestHandler sets it for static files. A
    # keep-alive response without a length is the one way this bites, and there isn't one.
    protocol_version = "HTTP/1.1"
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=_state.BASE_DIR, **kwargs)

    def log_message(self, format, *args):
        pass  # suppress access logs

    def end_headers(self):
        # THE POLICY WAS BACKWARDS, and it cost the most on the file it was trying hardest to
        # protect. `no-store` was stamped on every .js — including the bundle, which Vite names
        # by the hash of its own contents. A content-hashed filename cannot go stale: if the
        # contents change, so does the name. So `no-store` forced a full re-download of ~400 KB
        # on every launch, with no 304 even possible, to guarantee freshness the filename already
        # guaranteed. Meanwhile the file that genuinely does change every second got no directive
        # at all and fell into the browser's own guesswork.
        #
        # Hashed assets are immutable and say so. index.html has no hash — it is the thing that
        # NAMES the current bundle — so it must always be revalidated, and `no-cache` (ask first)
        # is the right instruction rather than `no-store` (never keep it).
        _p = self.path.split('?')[0]
        if _p.endswith('.html'):
            self.send_header('Cache-Control', 'no-cache')
        elif '/assets/' in _p and _p.endswith(('.js', '.css')):
            self.send_header('Cache-Control', 'public, max-age=31536000, immutable')
        elif _p.endswith('.js'):
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    # FIX: path-traversal guard — ensure static-file requests stay inside _state.BASE_DIR
    def translate_path(self, path):
        result = super().translate_path(path)
        real_result = os.path.realpath(result)
        real_base   = os.path.realpath(_state.BASE_DIR)
        if real_result != real_base and not real_result.startswith(real_base + os.sep):
            # Escape attempt detected — serve the base directory instead
            return real_base
        return result

    def do_GET(self):
        # AN ERROR BOUNDARY, which this verb had none of. An exception here escaped into the
        # request thread, so the interface saw a dropped connection — indistinguishable from the
        # server being gone — and nothing was written down anywhere.
        try:
            self._dispatch_get()
        except Exception as e:
            _state.log_problem(f"GET {self.path}", e)
            try:
                self._error(str(e))
            except Exception:
                pass

    def _dispatch_get(self):
        if self.path == "/" or self.path == "":
            self.send_response(302)
            self.send_header("Content-Length", "0")      # keep-alive needs a length, even for a redirect
            # v1.2: the React app (_ui/) is the primary UI. The legacy
            # dashboard.html/catalog.html remain on disk as a fallback and
            # are still directly reachable by their own URLs.
            self.send_header("Location", "/_ui/index.html")
            self.end_headers()
        elif self.path.startswith("/api/model-catalog"):
            self._get_model_catalog()
        elif self.path.startswith("/api/all-models"):
            self._get_all_models()
        elif self.path.startswith("/api/status"):
            self._get_status()
        elif self.path.startswith("/api/get-ui-prefs"):
            self._get_ui_prefs()
        elif self.path.startswith("/api/environments"):
            self._get_environments()
        elif self.path.startswith("/api/scan-progress"):
            self._get_scan_progress()
        elif self.path.startswith("/api/claude-conversations"):
            self._get_claude_conversations()
        elif self.path.startswith("/api/failure-writeup"):
            self._get_failure_writeup()
        elif self.path.startswith("/api/model-costs"):
            self._get_model_costs()
        elif self.path.startswith("/api/source-counts"):
            self._get_source_counts()
        elif self.path.startswith("/api/env-models"):
            self._get_env_models()
        elif self.path.startswith("/api/schedules"):
            self._get_schedules()
        elif self.path.split("?")[0] == "/run_log.json":
            self._get_run_log()
        elif self.path.startswith("/api/"):
            # AN UNKNOWN /api PATH IS NOT A MISSING FILE. Falling through sent it to the static
            # file server, which answers with an HTML 404 page — so anything calling the API got
            # markup where it expected an object, and the only thing it could report was a JSON
            # parse error. The POST side had the same hole. Static paths still fall through
            # below, which is what that branch is actually for.
            self._error(f"no such route: {self.path}", status=404)
        else:
            super().do_GET()




    def _get_ui_prefs(self):
        """Arbitrary small UI preferences (e.g. default output view), stored
        separately from dashboard_prefs.json so they survive window-bounds writes."""
        try:
            with _state._ui_prefs_lock:
                if os.path.exists(_state._UI_PREFS):
                    with open(_state._UI_PREFS, encoding="utf-8") as f:
                        prefs = json.load(f)
                else:
                    prefs = {}
            self._ok(prefs)
        except Exception as e:
            self._error(str(e))


    def do_POST(self):
        # ONE PLACE TURNS A BAD REQUEST INTO A 400. Wrapping the dispatch rather than each
        # handler means a route added tomorrow gets the behaviour without being told about it —
        # which is the only version of this that stays true.
        try:
            self._dispatch_post()
        except _BadRequest as e:
            self._error(str(e), status=400)
        except Exception as e:
            # Same reasoning as GET above. Each handler has its own try/except, but a failure
            # BETWEEN them — in the dispatch itself — had nowhere to go.
            _state.log_problem(f"POST {self.path}", e)
            try:
                self._error(str(e))
            except Exception:
                pass

    def _dispatch_post(self):
        if self.path == "/api/save-models":
            self._save_models()
        elif self.path == "/api/delete-model":
            self._delete_model()
        elif self.path == "/api/delete-models":
            self._delete_models()
        elif self.path == "/api/toggle-model":
            self._toggle_model()
        elif self.path == "/api/claude-command":
            self._claude_command()
        elif self.path == "/api/run-discovery":
            self._run_discovery()
        elif self.path == "/api/run-discovery-full":
            self._run_discovery_full()
        elif self.path == "/api/run-automation":
            self._run_automation()
        elif self.path == "/api/run-edit-test":
            self._run_edit_test()
        elif self.path == "/api/minimize-tray":
            self._minimize_tray()
        elif self.path == "/api/flash-taskbar":
            self._flash_taskbar()
        elif self.path == "/api/claude-test":
            self._claude_test()
        elif self.path == "/api/claude-sign-in":
            self._claude_sign_in()
        elif self.path == "/api/open-recordings-folder":
            self._open_recordings_folder()
        elif self.path == "/api/open-url":
            self._open_url()
        elif self.path == "/api/open-generation":
            self._open_generation()
        elif self.path == "/api/prewarm-viewer":
            self._prewarm_viewer()
        elif self.path == "/api/sync-popular-favorites":
            self._run_sync()
        elif self.path == "/api/cancel-automation":
            # 20s of grace: long enough for a cooperative stop to finish the step it is
            # on and shut its browser cleanly, short enough that Cancel still feels like
            # it did something. A generation can take minutes, so waiting for the current
            # model to finish is not an option — that is what made Cancel look broken.
            # BOTH ownership flags: a run hands the first over to the second when its queue
            # is submitted, and Cancel pressed after that saw no flag, decided the run had
            # stopped politely, and killed nothing.
            # 20s of grace, and that is not the slow part — checked with the owner, who said
            # "20 seconds is fine, i just dont want to have to wait for a clean up that takes
            # forever". The grace lets a run that heard the flag put its browser down properly;
            # what made Cancel feel endless was the END-OF-RUN TIDYING that ran afterwards
            # regardless, so that is where the fix is. See _backfill_result_pictures.
            self._cancel("stop_automation.flag",
                         owner_flag=("automation_running.flag", "automation_draining.flag"),
                         grace_s=20)
        elif self.path == "/api/cancel-discovery":
            self._cancel_discovery()
        elif self.path == "/api/cancel-sync":
            self._cancel("stop_sync.flag")
        elif self.path == "/api/my-favorites":
            self._save_my_favorites()
        elif self.path == "/api/clear-run-log":
            self._clear_run_log()
        elif self.path == "/api/reorder-models":
            self._reorder_models()
        elif self.path == "/api/reclassify-profiles":
            self._reclassify_profiles()
        elif self.path == "/api/save-ui-prefs":
            self._save_ui_prefs()
        elif self.path == "/api/switch-environment":
            self._switch_environment()
        elif self.path == "/api/set-environment-url":
            self._set_environment_url()
        elif self.path == "/api/save-credentials":
            self._save_credentials()
        elif self.path == "/api/save-schedule":
            self._save_schedule()
        elif self.path == "/api/delete-schedule":
            self._delete_schedule()
        elif self.path == "/api/clear-schedules":
            self._clear_schedules()
        elif self.path == "/api/save-slack-config":
            self._save_slack_config()
        elif self.path == "/api/save-report-hosting":
            self._save_report_hosting()
        elif self.path == "/api/claude-conversation":
            self._claude_conversation()
        elif self.path == "/api/claude-chat":
            self._claude_chat()
        elif self.path == "/api/claude-chat-stream":
            self._claude_chat_stream()
        elif self.path == "/api/save-claude-config":
            self._save_claude_config()
        elif self.path == "/api/test-slack":
            self._test_slack()
        else:
            # JSON, like every other answer this server gives. `send_error` writes an HTML page,
            # which anything calling an API can only read as a parse failure.
            self._error(f"no such route: {self.path}", status=404)

    def _save_credentials(self):
        """POST {username, password} — save the dev HTTP Basic Auth login to
        THIS user's own credentials.json. Once set, the automation passes it to
        the browser on every run, so dev's native sign-in dialog never appears
        again (matches how a dev checkout with credentials.json already behaves).
        Per-user and local — never bundled or shared."""
        try:
            payload = self._body()
            username = (payload.get("username") or "").strip()
            password = payload.get("password") or ""
            if not username:
                self._error("Username is required")
                return
            _env_cfg.save_http_credentials(username, password)
            self._ok({"saved": True, "has_credentials": _env_cfg.credentials_present()})
        except Exception as e:
            self._error(str(e))

    def _get_schedules(self):
        """GET: this machine's scheduled runs + whether Slack is set up.

        The Slack BOT TOKEN is deliberately never returned — only whether one is
        saved, plus the channel ID (not a secret). A token that goes out over an
        API can end up in a log or a devtools panel; the UI never needs to read
        it back, only to overwrite it, so it stays write-only."""
        try:
            with _schedules_lock:
                schedules = load_schedules()
            slack_cfg = _slack_notify.load_slack_config()
            self._ok({
                "schedules": schedules,
                "slack": {
                    "configured": bool(slack_cfg.get("bot_token") and slack_cfg.get("channel_id")),
                    "channel_id": slack_cfg.get("channel_id", ""),
                },
                # WHETHER THE REPORT FILES GET DOWNLOAD LINKS — configured/not and the repo
                # name only, never the token, same write-only rule as everything above.
                "report_hosting": _report_hosting_status(),
                # WHICH ROUTE TO CLAUDE THIS MACHINE HAS, and never the key itself — the same
                # write-only rule the bot token above follows, and for the same reason: a
                # secret that goes out over an API can end up in a log or a devtools panel,
                # and the panel only ever needs to overwrite it, never to read it back.
                "claude": _claude_status(),
            })
        except Exception as e:
            self._error(str(e))

    def _save_schedule(self):
        """POST a single schedule object — upserts by `id` (same id = edit in
        place, new id = append). One-at-a-time rather than replacing the whole
        list, so two quick saves can't silently drop each other's work."""
        try:
            entry = self._body()
            if not isinstance(entry, dict) or not entry.get("id"):
                self._error("a schedule object with an 'id' is required"); return
            with _schedules_lock:
                schedules = load_schedules()
                for i, existing in enumerate(schedules):
                    if existing.get("id") == entry["id"]:
                        schedules[i] = entry
                        break
                else:
                    schedules.append(entry)
                _write_schedules(schedules)
            # Hand it to Windows' Task Scheduler so it fires even with the app
            # closed. Best-effort and reported, never fatal: the schedule is
            # already saved, and some managed machines block task creation
            # outright — the user needs to be told that, not have the save fail.
            ok, msg = _schedule_tasks.register(entry)
            if not ok:
                print(f"schedule {entry['id']}: Windows task NOT registered — {msg}")
            self._ok({"saved": True, "schedules": schedules,
                      "task_registered": ok, "task_message": msg})
        except Exception as e:
            self._error(str(e))

    def _clear_schedules(self):
        """Remove EVERY schedule, and every Windows task behind them.

        Deleting the list alone would be worse than doing nothing: the tasks Windows
        holds would keep firing on their own, launching runs for schedules that no
        longer exist. sync([]) reconciles Windows against an empty list, so each task
        in our folder is removed. Reports how many were cleared and whether Windows
        cooperated — on a machine where task removal is blocked the user needs to know
        the tasks are still there.
        """
        try:
            with _schedules_lock:
                existing = load_schedules()
                count = len(existing)
                _write_schedules([])
            # Remove each task BY ID rather than leaning on the sync to prune whatever it
            # no longer recognises. The sync deliberately no longer does that — it was
            # deleting the OTHER copy of the app's schedules — so Clear All has to name
            # what it is clearing. Which is right anyway: "clear all" means the ones the
            # user is looking at, not every task that happens to be in the folder.
            result = {"registered": [], "removed": [], "failed": []}
            for s in existing:
                sid = s.get("id")
                if not sid:
                    continue
                ok, msg = _schedule_tasks.remove(sid)
                (result["removed"] if ok else result["failed"]).append(f"{sid}: {msg}")
            failed = result.get("failed") or []
            if failed:
                print(f"cleared {count} schedule(s); some Windows tasks remain: {failed}")
            self._ok({"cleared": count, "schedules": [],
                      "tasks_removed": len(result.get("removed") or []),
                      "task_failures": failed})
        except Exception as e:
            self._error(str(e))

    def _delete_schedule(self):
        """POST {id} — remove one schedule."""
        try:
            sched_id = (self._body() or {}).get("id")
            if not sched_id:
                self._error("'id' is required"); return
            with _schedules_lock:
                schedules = [s for s in load_schedules() if s.get("id") != sched_id]
                _write_schedules(schedules)
            ok, msg = _schedule_tasks.remove(sched_id)
            if not ok:
                print(f"schedule {sched_id}: Windows task NOT removed — {msg}")
            self._ok({"deleted": True, "schedules": schedules,
                      "task_removed": ok, "task_message": msg})
        except Exception as e:
            self._error(str(e))

    def _get_failure_writeup(self):
        """The newest end-of-run failure write-up, as a plain text file to save or read.

        ASKED FOR IN THIS SHAPE: "a pre written TXT file to review that I could download,
        review, and then copy and paste if i agree that they are a bug." So it is served as
        text/plain with a filename, which is what makes a browser offer to save it — the same
        information rendered inside the interface would be a thing nobody can hand to anybody.

        NEWEST BY THE RUN IT DESCRIBES, not by file time. The name carries the run's own start
        time, so sorting on the name keeps the answer stable even if an older run's write-up is
        rewritten later.
        """
        try:
            import glob
            here = os.path.dirname(os.path.abspath(_state._RUN_LOG))
            files = sorted(glob.glob(os.path.join(here, "qa_report_*.txt")))
            if not files:
                # NOT an error. No run has finished on this machine yet, which is the ordinary
                # state of a fresh install — an error here would light the interface up over
                # nothing being wrong.
                body = ("No failure write-up yet. One is written at the end of every run, "
                        "beside the run log.").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            newest = files[-1]
            with open(newest, "rb") as fh:
                body = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition",
                             'attachment; filename="%s"' % os.path.basename(newest))
            self.send_header("Content-Length", str(len(body)))
            # One write-up never changes, but WHICH ONE is newest does — so this URL's answer
            # changes and must not be reused from cache.
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            self._error(str(e))

    def _claude_chat(self):
        """POST {message, history} — ask Claude a question about this app, and answer it.

        WHY IT GOES THROUGH HERE rather than the page talking to Claude itself: the page runs in
        a browser and has no way to reach a command line, and the whole point of the cheap route
        is that most machines already have Claude Code signed in. This side also holds the only
        honest account of what the app is doing, which is what makes an answer worth having.

        REFUSES UNLESS SOMEBODY TURNED IT ON. Not an error — a plain sentence saying which switch
        is off, because a chat box that silently does nothing is worse than one that says why.

        SLOW ON PURPOSE AND THAT IS FINE. The command line takes ten to twenty-five seconds. The
        server handles each request on its own thread, so the rest of the app stays live while an
        answer is coming; the page shows that it is waiting.

        NOTHING IS ACTED ON. This returns words. Queueing a model, changing a setting or pressing
        Create are not things a chat can do here, deliberately: an action needs its own
        confirmation and its own record.
        """
        try:
            import claude_help
            body = self._body() or {}
            question = (body.get("message") or "").strip()
            if not question:
                self._ok({"answer": "", "refused": "there was no question"})
                return
            if not claude_help.is_switched_on():
                self._ok({"answer": "", "refused":
                          "Claude is switched off for this machine. Turn it on beside the "
                          "Claude row in the sidebar."})
                return
            if not claude_help.is_available():
                self._ok({"answer": "", "refused": claude_help.describe()})
                return
            import claude_chat
            prompt = claude_chat.build_prompt(
                question, history=body.get("history") or [],
                env_key=_env_cfg.get_active_environment_key())
            answer = claude_help.ask(prompt)
            if not answer:
                self._ok({"answer": "", "refused":
                          "Claude did not answer. %s" % claude_help.describe()})
                return
            self._ok({"answer": answer, "claude": _claude_status()})
        except Exception as e:
            self._error(str(e))

    def _claude_chat_stream(self):
        """POST {message, history} — the same answer, written out as it arrives.

        WHY THIS EXISTS. Reported as "it took a very long time to answer, thats why i thought
        that" — the owner had assumed the app could not be talked to while a question was in
        flight, because the page showed nothing at all for half a minute. Measured on one
        question, before choosing a remedy:

            plain, as it asked                  every character at 11.9s, all at once
            streaming the deltas                first words 13.7s, done 18.4s
            and without MCP servers or a
              session file                      first words  4.4s, done  8.8s

        So the wait was never the tool starting (2.4s); it was the answer being written, with
        nothing on screen while it was. This does not make it finish sooner — it makes the first
        words appear in about four seconds, which is what was actually being complained about.

        SERVER-SENT EVENTS, one line per piece, because that is the one streaming shape a browser
        reads without a library. The server handles each request on its own thread, so nothing
        else in the app waits for this.

        THE PLAIN ROUTE STAYS, and the page falls back to it: a streamed answer is a nicety, an
        answer is not.
        """
        try:
            import claude_help
            body = self._body() or {}
            question = (body.get("message") or "").strip()

            def refuse(why):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")   # a stream has no length: close, do not keep alive
                self.end_headers()
                self.wfile.write(("data: %s\n\n" % json.dumps({"refused": why})).encode("utf-8"))
                self.wfile.flush()

            if not question:
                refuse("there was no question")
                return
            if not claude_help.is_switched_on():
                refuse("Claude is switched off for this machine. Turn it on beside the Claude "
                       "row in the sidebar.")
                return
            if not claude_help.is_available():
                refuse(claude_help.describe())
                return

            import claude_chat
            prompt = claude_chat.build_prompt(
                question, history=body.get("history") or [],
                env_key=_env_cfg.get_active_environment_key())

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")       # a stream has no length: close, do not keep alive
            self.end_headers()

            def send(piece):
                # A DEAD SOCKET MUST NOT KILL THE ASK. Somebody closing the page mid-answer is
                # ordinary; the write fails, and the rest of the answer is simply not sent.
                try:
                    self.wfile.write(
                        ("data: %s\n\n" % json.dumps({"text": piece})).encode("utf-8"))
                    self.wfile.flush()
                except Exception:
                    pass

            whole = claude_help.ask_streaming(prompt, send)
            # REMEMBERED HERE, not by the page. The page cannot be trusted to write history back
            # — it is the thing that gets navigated away from mid-answer, which is exactly the
            # case being fixed.
            saved_to = None
            try:
                import claude_history
                if whole:
                    saved_to = claude_history.remember(
                        (body.get("conversation_id") or "").strip() or None, question, whole)
            except Exception:
                pass
            # THE WHOLE ANSWER AT THE END, always. The pieces are what makes it feel alive, and
            # the complete text is the authority — if the two ever disagree the page replaces
            # what it showed with this.
            try:
                self.wfile.write(("data: %s\n\n" % json.dumps(
                    {"done": True, "answer": whole or "",
                     # WHICH CONVERSATION THIS LANDED IN, so a page that asked without one gets
                     # the id of the conversation its question just created.
                     "conversation_id": saved_to,
                     "claude": _claude_status()})).encode("utf-8"))
                self.wfile.flush()
            except Exception:
                pass
        except Exception as e:
            try:
                self._error(str(e))
            except Exception:
                pass

    def _get_claude_conversations(self):
        """GET — the list of saved conversations, or one conversation's turns with ?id=.

        ASKED FOR: "it should persistently remember our conversations until they are cleared,
        meaning if you switch to a different page and back it should still remember the
        conversation" — plus a sidebar of past ones. Both need the same store, so both come
        through here.
        """
        try:
            import claude_history
            import urllib.parse as _up
            query = _up.parse_qs(_up.urlparse(self.path).query)
            wanted = (query.get("id") or [""])[0].strip()
            if wanted:
                self._ok({"id": wanted, "turns": claude_history.get(wanted)})
                return
            self._ok({"conversations": claude_history.listing()})
        except Exception as e:
            self._error(str(e))

    def _claude_conversation(self):
        """POST {action: 'new' | 'rename' | 'delete' | 'clear', id, title} — the saved
        conversations.

        One route for the four of them because they are one decision from the page's point of
        view, and four routes would be four places to keep the store's name.
        """
        try:
            import claude_history
            body = self._body(allow_empty=True) or {}
            action = (body.get("action") or "new").strip().lower()
            if action == "new":
                self._ok({"id": claude_history.start()})
                return
            if action == "rename":
                # ASKED FOR: "I think I should be able to rename the conversation."
                self._ok({"conversations": claude_history.rename(
                    (body.get("id") or "").strip(), body.get("title") or "")})
                return
            if action == "delete":
                claude_history.forget((body.get("id") or "").strip() or None)
                self._ok({"conversations": claude_history.listing()})
                return
            if action == "clear":
                claude_history.forget()
                self._ok({"conversations": []})
                return
            self._error("unknown action %r" % action)
        except Exception as e:
            self._error(str(e))

    def _save_claude_config(self):
        """POST {api_key} — save THIS machine's own Anthropic key.

        Per-user by design, exactly like the Slack token: never committed, never bundled, and
        never returned by any route. An empty key is not a disconnect here and is not treated
        as one — claude_help.save_config keeps whatever is stored, because the panel cannot
        pre-fill a secret it never receives back, and saving with the field blank is what wiped
        a working Slack token and stopped posting with nothing on screen to explain it.
        """
        try:
            import claude_help
            body = self._body() or {}
            claude_help.save_config(body.get("api_key", ""))
            self._ok({"saved": True, "claude": _claude_status()})
        except Exception as e:
            self._error(str(e))

    def _save_report_hosting(self):
        """POST {github_token, repo} — save THIS machine's report-hosting credentials.

        The same rules as the Slack token, because it is the same kind of thing: per-user,
        gitignored, never bundled, and WRITE-ONLY — no route returns it. It exists so the
        Slack report can carry real download hyperlinks to the LOG and FAILURES files,
        which was asked for repeatedly and is not the same feature as Slack-native
        attachments: "i want to auto upload it somewhere that can be downloaded from a
        hyperlink that is placed in the Slack message."
        """
        try:
            import report_hosting as _rh
            body = self._body() or {}
            cfg = _rh.save_config(body.get("github_token", ""), body.get("repo", ""))
            self._ok({"saved": True,
                      "configured": bool(cfg.get("github_token")),
                      "repo": cfg.get("repo", "")})
        except Exception as e:
            self._error(str(e))

    def _save_slack_config(self):
        """POST {bot_token, channel_id} — save THIS machine's own Slack
        credentials (see slack_notify.py: per-user by design, never bundled).

        An empty bot_token means "disconnect", which is a legitimate action, so
        it's allowed through rather than validated away."""
        try:
            # STRICT, unlike the other Slack route below. Saving the config with no body at
            # all is not a thing anyone means to do, and it would write an empty channel id over
            # a working one. (The token is already protected — save_slack_config refuses to
            # overwrite a stored token with a blank — but the channel had no such guard.)
            body = self._body() or {}
            cfg = _slack_notify.save_slack_config(body.get("bot_token", ""), body.get("channel_id", ""))
            self._ok({
                "saved": True,
                "configured": bool(cfg.get("bot_token") and cfg.get("channel_id")),
                "channel_id": cfg.get("channel_id", ""),
            })
        except Exception as e:
            self._error(str(e))

    def _test_slack(self):
        """POST — send a real test message so the user gets immediate proof their
        token/channel work, instead of finding out days later when a scheduled
        run's report silently never arrived.

        Accepts an optional {bot_token, channel_id} to test values the user has
        typed but not saved yet; falls back to whatever is already saved."""
        try:
            body = self._body(allow_empty=True) or {}
            token, channel = body.get("bot_token"), body.get("channel_id")
            if token and channel:
                # Test the typed-but-unsaved pair without committing it to disk:
                # a "Send Test Message" that silently saved a wrong token would
                # be worse than one that just reports the failure.
                ok, detail = _slack_notify.post_message_with(
                    token, channel,
                    "\U0001F537 Test message from *OTOY Automation* — Slack is connected. "
                    "Scheduled-run reports will arrive here.",
                    # Grey, deliberately — NOT "success". Green is the icon for a run in
                    # which every model passed, and a connectivity check is not a run at
                    # all; wearing it planted a "run succeeded" marker in the channel for
                    # something that ran nothing.
                    #
                    # The plain brand icon (status=None) is the semantically pure choice
                    # for "no verdict", but it is a dusty red and reads as a problem at
                    # channel-list size — the opposite mistake rather than a fix. Grey
                    # says "nothing to celebrate, nothing broke", which is exactly what a
                    # test message is, and needs no fourth asset hosting. It is shared
                    # with "run stopped early", and that is an accepted overlap: a test
                    # message is triggered by hand and read immediately, and its own text
                    # says what it is.
                    status="stopped",
                )
            else:
                ok, detail = _slack_notify.post_message(
                    "\U0001F537 Test message from *OTOY Automation* — Slack is connected. "
                    "Scheduled-run reports will arrive here.",
                    # Grey, deliberately — NOT "success". Green is the icon for a run in
                    # which every model passed, and a connectivity check is not a run at
                    # all; wearing it planted a "run succeeded" marker in the channel for
                    # something that ran nothing.
                    #
                    # The plain brand icon (status=None) is the semantically pure choice
                    # for "no verdict", but it is a dusty red and reads as a problem at
                    # channel-list size — the opposite mistake rather than a fix. Grey
                    # says "nothing to celebrate, nothing broke", which is exactly what a
                    # test message is, and needs no fourth asset hosting. It is shared
                    # with "run stopped early", and that is an accepted overlap: a test
                    # message is triggered by hand and read immediately, and its own text
                    # says what it is.
                    status="stopped",
                )
            self._ok({"sent": ok, "detail": detail})
        except Exception as e:
            self._error(str(e))

    def _save_ui_prefs(self):
        """Merge posted keys into ui_prefs.json (read-merge-write) rather than
        overwriting the whole file, so unrelated prefs added later don't clobber
        each other."""
        try:
            updates = self._body()
            if not isinstance(updates, dict):
                self._error("body must be a JSON object"); return
            with _state._ui_prefs_lock:
                if os.path.exists(_state._UI_PREFS):
                    with open(_state._UI_PREFS, encoding="utf-8") as f:
                        prefs = json.load(f)
                else:
                    prefs = {}
                prefs.update(updates)
                _atomic_write_json(_state._UI_PREFS, prefs)
            self._ok(prefs)
        except Exception as e:
            self._error(str(e))
















    def _claude_test(self):
        """Ask Claude one trivial question now, and answer with the refreshed status.

        WHAT THE SIDEBAR COULD NOT DO BEFORE. Whether the route works was discovered only when a
        run finished, so one bad ask — a write-up that ran past its clock on a hundred-failure
        run — sat there for days telling the owner to go and fix a sign-in that was fine. There
        was no way to ask "is that still true".

        Returns the whole status rather than just a yes, so the row, its bubble and the setup
        window all update from one press without a second request."""
        try:
            import claude_help
            result = claude_help.test_connection()
            self._ok({**result, "claude": _claude_status()})
        except Exception as e:
            self._error(str(e))

    def _claude_sign_in(self):
        """Open a terminal already running `claude`, for the case where it really is the sign-in.

        Asked for directly, and it is the right question: "isnt there a way we can add a sign in
        button that brings you to the correct url or screen". There is no URL — Claude Code signs
        in through its own command line, which opens the browser itself — so this opens that."""
        try:
            import claude_help
            self._ok(claude_help.open_sign_in())
        except Exception as e:
            self._error(str(e))

    def _open_recordings_folder(self):
        """Show this run's screen recordings in the file manager.

        WHY A BUTTON AND NOT A PATH. Every run is recorded so a failure can be watched back; if
        nothing failed the footage is deleted. Both were entirely silent, so the recordings
        existed only for somebody who already knew where to look. The completion popup now says
        which happened — and printing a path there would leave the reader retyping it, when the
        thing they want is the folder open.

        CONFINED TO OUR OWN FOLDER on purpose. The path is not taken from the request: this
        opens the app's recordings directory and nothing else, so no caller can turn it into
        "open any folder on this machine"."""
        try:
            folder = os.path.join(_env_cfg.ARTIFACTS_DIR, "videos")
            os.makedirs(folder, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(folder)          # noqa: S606 — a fixed, app-owned path
            else:
                subprocess.Popen(["xdg-open", folder])
            self._ok({"opened": True})
        except Exception as e:
            self._error(str(e))

    def _open_url(self):
        """Open a URL in the user's real default browser. The dashboard runs
        inside the Tauri webview, where a plain target=_blank link to an
        external site doesn't open anything — so the result-card link POSTs the
        URL here and the server opens it with the OS browser instead. Only
        http(s) URLs are honored."""
        try:
            payload = self._body(allow_empty=True) or {}
            url = (payload.get("url") or "").strip()
            if url.lower().startswith(("http://", "https://")):
                import webbrowser
                webbrowser.open(url)
                self._ok({"opened": True})
            else:
                self._ok({"opened": False, "reason": "not an http(s) url"})
        except Exception as e:
            self._error(str(e))

    def _open_generation(self):
        """Open a result IN OUR OWN BROWSER, with the generation already open on screen.

        The site has no address for a single generation, so the plain link can only get as far
        as that model's filtered list — the last click is not something a URL can express. But
        we drive a browser ourselves, so we can simply perform it. See open_generation.py.

        THE APP MUST NOT WAIT FOR THE BROWSER. Handing an already-open window a new target is a
        loopback message and returns at once; starting one is a detached process. Neither
        navigates before this replies, so a slow site can never make a card feel dead.

        FALLS BACK TO THE ORDINARY LINK. If the viewer cannot be reached or started, the OS
        browser opens the same filtered page — which is exactly what this replaced, so the
        worst case is the old behaviour rather than a card that does nothing.
        """
        try:
            payload = self._body(allow_empty=True) or {}
            url = (payload.get("url") or "").strip()
            search = (payload.get("search") or "").strip()
            if not url and search:
                # A FAILURE HAS NO LINK. The site never produced a result for it, so nothing
                # was ever recorded to follow — which is why clicking a failed card used to do
                # nothing at all. The address is built here rather than on the card because
                # only this side knows which site is active; the card knows only the model.
                import urllib.parse as _up
                # status=failed as well as the name: a failure has no preview and therefore
                # no way to be identified among that model's other generations, so the filter
                # has to do the narrowing that an identifier would otherwise do.
                url = (f"{_site_the_cards_came_from()}"
                       f"/history?search={_up.quote(search)}"
                       + ("&status=failed" if payload.get("edit") else ""))
            if not url.lower().startswith(("http://", "https://")):
                self._ok({"opened": False, "reason": "no url and no model to search for"})
                return
            target = {"url": url,
                      "gid": (payload.get("generation_id") or None),
                      "thumb": (payload.get("thumb") or None),
                      "edit": bool(payload.get("edit")),
                      "env": _env_cfg.get_active_environment_key()}
            try:
                if _state.BASE_DIR not in sys.path:
                    sys.path.insert(0, _state.BASE_DIR)
                import open_generation as _viewer
                if _viewer.hand_to_viewer(target):
                    self._ok({"opened": True, "how": "existing window"})
                    return
                self._spawn_result_viewer(target)
                self._ok({"opened": True, "how": "new window"})
                return
            except Exception as e:
                print(f"  [viewer] falling back to the ordinary browser: {e}")
            import webbrowser
            webbrowser.open(url)
            self._ok({"opened": True, "how": "default browser"})
        except Exception as e:
            self._error(str(e))

    def _prewarm_viewer(self):
        """Start the result viewer ahead of the first click, hidden, with the site loaded.

        MEASURED, WHICH IS WHY THIS EXISTS. Opening a result in a window that is already up takes
        2.5s; the first one takes 6.8s, and 5.8 of those are the site booting its own history
        page. Our share is about a second either way. The only saving left is to have that boot
        already done when the click arrives.

        IDEMPOTENT AND SILENT. If a viewer is already listening there is nothing to do, and a
        failure here must never surface: this is an optimisation, and the click path works
        without it exactly as it did before.
        """
        try:
            if _state.BASE_DIR not in sys.path:
                sys.path.insert(0, _state.BASE_DIR)
            import open_generation as _viewer
            if _viewer.viewer_is_running():
                self._ok({"warmed": False, "why": "a viewer is already open"})
                return
            self._spawn_result_viewer({"prewarm": True,
                                       "env": _env_cfg.get_active_environment_key()})
            self._ok({"warmed": True})
        except Exception as e:
            self._ok({"warmed": False, "why": str(e)})

    def _spawn_result_viewer(self, target):
        """Start the viewer detached, with its own log. Never inherits this server's console:
        a stray console window popping up over the app on a card click is not acceptable."""
        logs_dir = os.path.join(_state.BASE_DIR, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        _rotate_log(logs_dir, "console_log_viewer")
        out = open(os.path.join(logs_dir, "console_log_viewer.txt"), "w", encoding="utf-8")
        try:
            env = _pinned_env()
            if _state.BROWSERS_DIR:
                env["PLAYWRIGHT_BROWSERS_PATH"] = _state.BROWSERS_DIR
            args = [_state.PYTHON_EXE, "-X", "utf8", os.path.join(_state.BASE_DIR, "open_generation.py")]
            if target.get("prewarm"):
                # NOTHING TO OPEN YET. The viewer starts hidden with the site already loaded, so
                # the first real click costs a search rather than a cold browser — 2.5s instead
                # of 6.8s, of which 5.8s was the site booting its own history page.
                args += ["--prewarm"]
            else:
                args += ["--url", target["url"]]
            if target.get("gid"):
                args += ["--gid", str(target["gid"])]
            if target.get("thumb"):
                args += ["--thumb", str(target["thumb"])]
            if target.get("env"):
                args += ["--env", str(target["env"])]
            if target.get("edit"):
                args += ["--edit"]
            si = subprocess.STARTUPINFO()
            si.dwFlags = subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            subprocess.Popen(args, cwd=_state.BASE_DIR, env=env, stdout=out, stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=si)
        finally:
            try: out.close()
            except OSError: pass

    def _minimize_tray(self):
        """Drop the tray-minimize signal file. Two watchers act on it: the
        desktop shell hides its own window, and the running automation sends its
        Chrome window to the tray (see TRAY_MINIMIZE_FLAG / _watch_tray_minimize
        in otoy_automation.py). Going through the server — instead of a direct
        Tauri command call from the page — sidesteps Tauri 2's block on IPC from
        the http:// origin the UI is served over (the reason the button did
        nothing before). Restoring is handled by clicking the tray icon."""
        try:
            with open(os.path.join(_state.BASE_DIR, "tray_minimize.flag"), 'w'):
                pass
            self._ok({"minimized": True})
        except Exception as e:
            self._error(str(e))

    def _flash_taskbar(self):
        """Drop the flash-taskbar signal file, so the desktop shell lights this app's taskbar
        button. Same route and same reason as _minimize_tray above: Tauri 2 blocks IPC from the
        http:// origin the UI is served over, so a command the page invoke()s cannot be reached.

        THE COMPLETION POPUP WAS ALREADY FIRING. Reported as "why isn't the run giving me the
        success pop up?" — the app's own record showed it announced the finished run at the exact
        minute it ended, and the dialog was still open waiting to be dismissed. It was drawn
        inside a window sitting behind a maximised browser on another monitor, and nothing in the
        app has ever asked Windows for attention in any form. A run takes an hour; going and
        doing something else is the point.

        Best-effort by design: a flash that fails must never turn a finished run into an error."""
        try:
            with open(os.path.join(_state.BASE_DIR, "flash_taskbar.flag"), 'w'):
                pass
            self._ok({"flashed": True})
        except Exception as e:
            self._error(str(e))




    def _get_environments(self):
        """GET: the full environment config (labels/URLs/is_master) plus
        which one is currently active — everything the environment selector
        UI needs to render its 3 buttons and prefill the Edit-URL fields."""
        # POLLED CONTINUOUSLY AND ALWAYS SENT IN FULL. Three parts of the interface read this,
        # and it changes only when somebody switches environment or edits a URL — so nearly
        # every request was a complete rebuild and a complete body for an answer that had not
        # moved. The two files it is derived from are environments.json and ui_prefs.json, so
        # their modification times answer "has anything changed?" without reading either.
        #
        # Same helper every other polled endpoint here uses, so an unchanged poll costs two
        # os.stat calls and a header.
        try:
            _tags = []
            for _p in (_env_cfg.ENVIRONMENTS_FILE, _env_cfg.UI_PREFS_FILE):
                _t = self._file_etag(_p)
                if _t is None:
                    _tags = None            # cannot answer cheaply — send the whole thing
                    break
                _tags.append(_t.strip('"'))
            if _tags and self._answered_not_modified('"envs-' + "-".join(_tags) + '"'):
                return
            envs = _env_cfg.load_environments()
            active = _env_cfg.get_active_environment_key()
            # Tag each env with whether its catalog is populated — a CHEAP size
            # check (no 5MB parse). Empty/missing = first switch after an Update
            # All (which wipes the non-Dev catalogs), which does a full copy from
            # master and runs longer; the switch dialog uses this to warn once.
            for _k, _cfg in envs.items():
                try:
                    _p = _env_cfg.models_file_path(_k)
                    _cfg["populated"] = os.path.exists(_p) and os.path.getsize(_p) > 2000
                except Exception:
                    _cfg["populated"] = True   # unknown → don't nag
            self._ok({"environments": envs, "active": active, "order": _env_cfg.ENVIRONMENT_KEYS,
                      "has_credentials": _env_cfg.credentials_present()})
        except Exception as e:
            self._error(str(e))

    def _switch_environment(self):
        """Switch the active environment, then trigger its reconcile scan by
        reusing the EXACT SAME launch path as the 'Update New Models' button
        — discover_models.py is fully environment-aware (reads the
        activeEnvironment we just set) and runs the Dev-as-master reconcile
        automatically. Blocked while ANY run/discovery/sync is in progress —
        switching mid-flight could point an in-progress job at the wrong
        environment or corrupt in-flight state."""
        try:
            payload = self._body()
            env_key = payload.get("env", "")
            if env_key not in _env_cfg.ENVIRONMENT_KEYS:
                self._error(f"Unknown environment '{env_key}'")
                return

            with _launch_lock:
                # _state._RUNNING_FLAG, not a second copy of its path. The two lines under this one
                # already use their names; this one rebuilt the same path by hand, so a test
                # pointing _state._RUNNING_FLAG at a sandbox would have had this single check — the one
                # that decides whether a run is refused as "already running" — still reading the
                # real flag in the installed folder.
                automation_running = _flag_is_live(_state._RUNNING_FLAG)
                discovery_running  = _flag_is_live(_state._DISCOVERY_FLAG)
                sync_running       = _flag_is_live(_state._SYNC_FLAG)
                if automation_running or discovery_running or sync_running:
                    self._ok({"started": False, "reason": "already running"})
                    return
                # AND the two states the three flags above cannot see: a run still
                # confirming with its browser open, and a scheduled run. Switching
                # environment underneath either one points a live browser at a
                # different site mid-run — and it is the one door left open to the
                # follow-on edit round running against the wrong account.
                busy = _busy_reason()
                if busy:
                    self._ok({"started": False, "reason": busy})
                    return
                # Record what we're switching FROM before committing the
                # change — discover_models.py/sync_popular_favorites.py both
                # need the NEW environment active immediately (they read it
                # at their own startup), so this can't wait until the scan
                # finishes. Instead, this marker is how a future app restart
                # knows whether the switch actually completed (see run()'s
                # startup check + _watch_scan_completion's clear_pending_switch).
                previous_env = _env_cfg.get_active_environment_key()
                # scan=false: move the active environment and nothing else.
                #
                # For going BACK to an environment you were in moments ago — closing the
                # schedule form returns you to the one the Dashboard was on. Its catalog
                # was current when you left it and nothing has touched it since, so
                # re-running the reconcile would be minutes of work to rediscover what is
                # already known, and would drag a browser up in front of someone who only
                # closed a dialog.
                #
                # No _state.PENDING_SWITCH_FILE either: that marker exists so a restart mid-SCAN
                # can tell whether the switch completed. With no scan there is no window
                # to be interrupted — this has already finished by the time it returns.
                if payload.get("scan") is False:
                    _env_cfg.set_active_environment_key(env_key)
                    self._ok({"started": True, "scanned": False, "env": env_key})
                    return
                _atomic_write_json(_state.PENDING_SWITCH_FILE, {"from": previous_env, "to": env_key})
                _env_cfg.set_active_environment_key(env_key)

            # _run_discovery() sends its own response ({"started": true} or a
            # claim-race "already running") — nothing more to send after this.
            # Popular/Favorited/Unpublished for the newly-activated
            # environment get refreshed as part of THIS SAME call now (see
            # _run_discovery's own docstring) — no separate sync chained on.
            target_label = _env_cfg.get_environment(env_key)["label"]
            self._run_discovery(kind="env_switch", label=f"Switching to {target_label}",
                                 from_env=previous_env)
        except Exception as e:
            self._error(str(e))

    def _set_environment_url(self):
        """POST {env, url} — the 'Edit URL' control. Persists to
        environments.json; takes effect on the NEXT launched run/discovery,
        not retroactively for anything already in flight."""
        try:
            payload = self._body()
            env_key = payload.get("env", "")
            url = payload.get("url", "")
            updated = _env_cfg.set_environment_url(env_key, url)
            self._ok({"env": env_key, "environment": updated})
        except ValueError as e:
            self._error(str(e))
        except Exception as e:
            self._error(str(e))




    # FIX: CORS restricted to localhost only — wildcard "*" allowed any webpage
    # to POST to /api/run-automation and trigger automation with the user's creds.
    def _cors_origin(self):
        origin = self.headers.get("Origin", "")
        # :5173 is the Vite dev server (npm run dev / dev:electron) — still
        # localhost-only, just a second port for fast local iteration.
        allowed = {
            f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}",
            "http://localhost:5173", "http://127.0.0.1:5173",
        }
        return origin if origin in allowed else f"http://localhost:{PORT}"

    def _file_etag(self, path):
        """A tag for a file's CURRENT contents: environment, modification time, size.

        The environment is in there because these caches are per-environment and the same path
        holds a different file after a switch — a tag built from mtime alone would report "not
        changed" across a switch that changed everything.

        None when the file is missing or unreadable, which the caller treats as "cannot answer
        cheaply, send the whole thing" rather than as an error."""
        try:
            st = os.stat(path)
        except OSError:
            return None
        return _env_cfg.etag_for_stat(st)

    def _json_at_its_etag(self, path, default):
        """Read a JSON file and return (data, etag) taken from the SAME snapshot of it.

        THE RACE THIS CLOSES (A23, 2026-09-10). _get_model_costs computed its tag twice with the
        read in between; a rewrite between the read and the second stat sent the NEW tag with
        the OLD body, the next poll answered 304, and the browser kept the stale costs until the
        file changed again. Stat, read, stat again: if the file moved in between, read again;
        after three moves, hand back the body with NO tag, so the client simply asks again next
        time rather than caching a body under a tag that describes a different file.
        Missing or unreadable: (default, None) - the caller keeps working, nothing is cached."""
        for _ in range(3):
            try:
                before = os.stat(path)
            except OSError:
                return default, None
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return default, None
            try:
                after = os.stat(path)
            except OSError:
                return data, None
            if (before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size):
                return data, _env_cfg.etag_for_stat(before)
        return data, None

    def _answered_not_modified(self, etag):
        """Send 304 and return True when the caller already has this exact version.

        THE POINT OF EXTRACTING THIS. The 304 reply is five lines that have to agree with each
        other and with _ok's header — response code, the same ETag back, CORS, end_headers, and
        crucially NO BODY. Written out per endpoint, the second copy is where one of those goes
        missing, and a 304 with a body is the kind of thing that works in one client and hangs
        in another. There is one copy now, and endpoints ask a question instead of building a
        reply."""
        if not etag or self.headers.get("If-None-Match") != etag:
            return False
        self.send_response(304)
        self.send_header("ETag", etag)
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.end_headers()
        return True

    def _ok(self, data, etag=None):
        body = json.dumps(data).encode()
        # COMPRESSED WHEN IT IS WORTH IT AND THE CLIENT ASKED (B32, 2026-09-10). The run log
        # had its own gzip; everything answered here went out raw - including the catalogue
        # (185 KB) and the cost cache (483 KB), both polled and both sent whole on every
        # change. Below 4 KB the header costs more than it saves (most answers here are ~150 B).
        # The 304 path is untouched: a body-less answer has nothing to compress.
        if len(body) >= _GZIP_FROM and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body = _gzip.compress(body, 3)
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        # Lets the caller ask "has this changed?" next time and get a 304 instead of megabytes.
        #
        # no-cache is NOT "do not cache" — it is "cache this, but always ask before reusing it",
        # which is the whole point. Without it a response carrying an ETag and no freshness
        # information falls into the browser's heuristic caching, where it may reuse the body
        # for a while WITHOUT asking. For a poll whose entire job is to notice a change, being
        # served a stale answer without a question is the one outcome worse than being slow.
        # ALWAYS, not only when there is an ETag. no-cache does not mean "do not cache" — it
        # means "cache this, but ask before reusing it". Without it a JSON reply carrying no
        # freshness information falls into the browser's heuristic caching, where it may reuse
        # the body WITHOUT asking; that is why six polls in the interface appended Date.now() to
        # their URL, which fixed staleness by making every request unique and unconditional.
        # Saying it here lets those URLs go back to being cacheable AND correct.
        self.send_header("Cache-Control", "no-cache")
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.end_headers()
        self.wfile.write(body)

    def _body(self, *, allow_empty=False):
        """The request body as an object — the one place that reads and parses one.

        Eighteen handlers did this themselves in five spellings that disagreed about an empty
        body, a malformed body and a null. The disagreement was visible from outside: fifteen
        routes answered a non-JSON body with 500, which tells a caller the server broke when in
        fact the request did, and one answered with an HTML traceback page that the interface
        could only read as a JSON syntax error.

        `allow_empty` for the handlers that have a real default — "start a run" with no options
        is a legitimate request. It is opt-in rather than the default because the permissive
        reading is dangerous in the general case: `_save_models` takes the set of active models
        from the body, so treating an absent body as `{}` would deactivate the whole catalogue.
        """
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw.strip():
            if allow_empty:
                return {}
            raise _BadRequest("a JSON body is required")
        try:
            parsed = json.loads(raw)
        except ValueError as e:
            raise _BadRequest(f"body is not valid JSON: {e}") from e
        return {} if parsed is None and allow_empty else parsed

    def _error(self, msg, status=500):
        # A 500 means something broke here, and the stack is the only thing that explains it.
        # 4xx is the caller's problem and needs no traceback.
        if status >= 500:
            try:
                _state.log_problem(f"{self.command} {self.path}", RuntimeError(msg))
            except Exception:
                pass
        body = json.dumps({"error": msg}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")          # the invariant protocol_version rests on
        self.send_header("Access-Control-Allow-Origin", self._cors_origin())
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def _open_dashboard_browser():
    """Open dashboard in a Playwright window snapped to the right half of the screen."""

    # Calculate initial window position BEFORE launching so Chrome opens in the
    # correct spot immediately — no visible left→right jump.
    try:
        _u32 = ctypes.windll.user32
        _sw  = _u32.GetSystemMetrics(0)
        _sh  = _u32.GetSystemMetrics(1)
    except Exception:
        _sw, _sh = 1920, 1080

    _init_x, _init_y = _sw // 2, 0
    _init_w, _init_h = _sw - _init_x, _sh

    if os.path.exists(_DASHBOARD_PREFS):
        try:
            with open(_DASHBOARD_PREFS) as _f:
                _saved = json.load(_f)
            _b   = _saved.get("bounds", {})
            _ssc = _saved.get("screen", {})
            # FIX: use a 200px tolerance instead of comparing OS pixels against
            # JS availHeight — they differ on multi-monitor setups. The JS-based
            # post-launch check is authoritative and will override if needed.
            if (abs(_ssc.get("aw", 0) - _sw) <= 200 and
                    abs(_ssc.get("ah", 0) - _sh) <= 200 and
                    _b.get("width", 0) > 0 and _b.get("height", 0) > 0):
                _init_x = _b.get("left", _init_x)
                _init_y = _b.get("top",  _init_y)
                _init_w = _b.get("width",  _init_w)
                _init_h = _b.get("height", _init_h)
        except Exception:
            pass

    async def _run():
        # FIX: wrap entire coroutine so an unhandled exception doesn't silently
        # kill the daemon thread and leave Chromium processes orphaned.
        try:
            from playwright.async_api import async_playwright
            profile = os.path.join(_state.BASE_DIR, ".dashboard_profile")
            async with async_playwright() as p:
                ctx = await p.chromium.launch_persistent_context(
                    user_data_dir=profile,
                    headless=False,
                    no_viewport=True,
                    args=_bsess.launch_args([
                        f"--window-position={_init_x},{_init_y}",
                        f"--window-size={_init_w},{_init_h}",
                    ]),
                )
                page = await ctx.new_page()

                # Close any extra tabs Chrome restored from the previous session
                for _p in list(ctx.pages):
                    if _p != page:
                        try:
                            await _p.close()
                        except Exception:
                            pass

                await asyncio.sleep(1.5)  # let HTTP server finish binding
                # 127.0.0.1, not localhost — see main.cjs's loadURL comment:
                # 'localhost' resolves to ::1 first on this machine, and since
                # nothing listens there the OS eats a ~2s timeout before
                # falling back to IPv4.
                await page.goto(f"http://127.0.0.1:{PORT}/_ui/index.html", wait_until="domcontentloaded", timeout=10000)
                await asyncio.sleep(0.5)  # brief settle

                cdp = wid = None
                try:
                    cdp = await ctx.new_cdp_session(page)
                    info = await cdp.send("Browser.getWindowForTarget")
                    wid = info["windowId"]

                    sc = await page.evaluate("() => ({aw: screen.availWidth, ah: screen.availHeight})")
                    aw, ah = int(sc["aw"]), int(sc["ah"])

                    bounds = None
                    if os.path.exists(_DASHBOARD_PREFS):
                        try:
                            with open(_DASHBOARD_PREFS) as f:
                                data = json.load(f)
                            if "screen" in data and "bounds" in data:
                                ssc = data["screen"]
                                if abs(ssc.get("aw", 0) - aw) <= 10 and abs(ssc.get("ah", 0) - ah) <= 10:
                                    b = data["bounds"]
                                    if b.get("width", 0) > 0 and b.get("height", 0) <= ah:
                                        bounds = b
                        except Exception:
                            pass

                    if not bounds:
                        bounds = {"left": aw // 2, "top": 0, "width": aw // 2, "height": ah, "windowState": "normal"}

                    await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": bounds})
                    print(f"  Dashboard → {bounds['width']}x{bounds['height']} at ({bounds['left']},{bounds['top']})")

                except Exception as e:
                    print(f"  (Dashboard window positioning unavailable: {e})")

                # FIX: guard ctx.pages access inside the loop condition — if the
                # browser is killed externally, ctx.pages raises TargetClosedError
                # which would crash the daemon thread silently.
                while True:
                    try:
                        if not ctx.pages or page.is_closed():
                            break
                    except Exception:
                        break  # browser closed externally — exit cleanly
                    await asyncio.sleep(5)
                    if cdp and wid:
                        try:
                            if page.is_closed():
                                break
                            result = await cdp.send("Browser.getWindowBounds", {"windowId": wid})
                            b = result.get("bounds", {})
                            if b.get("windowState") == "normal" and b.get("width"):
                                sc2 = await page.evaluate("() => ({aw: screen.availWidth, ah: screen.availHeight})")
                                _atomic_write_json(_DASHBOARD_PREFS, {"bounds": b, "screen": sc2})
                        except Exception:
                            pass
        except Exception as e:
            print(f"  (Dashboard browser session ended: {e})")

    threading.Thread(target=asyncio.run, args=(_run(),), daemon=True).start()



# WHICH ENVIRONMENT THIS PROCESS STARTS IN, and why it might not be the home one.
#
# A scheduled run BORROWS an environment: it switches, runs, and switches back. If the app
# starts while that is in progress it must stay where it is rather than "restoring" home
# underneath a run that is using it — the run would then be pointed at one site while its
# results were being read from another.
class _SkipReconcile(Exception):
    """Not an error — "leave the environment exactly as it is".

    An exception rather than a flag because the decision is made in the middle of a
    sequence and everything after it must be skipped. It lived INSIDE the startup
    function and was left behind when the reconcile moved out — ruff named it
    immediately, which is the whole reason that check runs before every commit.
    """


def _announce_starting_environment():
    try:
        if _env_cfg.borrow_is_live():
            print(f"Environment: staying on {_env_cfg.get_active_environment_key()} — "
                  f"a scheduled run is using it (home is "
                  f"{_env_cfg.get_home_environment_key()}, restored when it finishes)")
            raise _SkipReconcile
        _home = _env_cfg.get_home_environment_key()
        if _home != _env_cfg.get_active_environment_key():
            # No scan: this is the environment they were already in, so its catalog is as
            # current as it was when they left. See /api/switch-environment's scan:false.
            _env_cfg.set_active_environment_key(_home)
            print(f"Environment: returned to {_home} (a scheduled run had borrowed another)")
        # The owner is gone either way, so drop the stale stamp.
        _env_cfg.clear_environment_borrow()
    except _SkipReconcile:
        pass
    except Exception as e:
        print(f"Environment: could not reconcile to home ({e})")



def _sync_schedule_tasks():
    """Make Windows' Task Scheduler match schedules.json. Returns the reason it declined, or
    None if it went ahead.

    They CAN drift: a schedule edited or deleted while the app was closed, a task removed by
    hand in Task Scheduler, a machine restored from a backup, or a first launch after the
    schedules file was copied from another install. Reconciling at startup means the saved
    schedules are the single source of truth and a stale task cannot keep firing.

    AT MODULE LEVEL RATHER THAN NESTED INSIDE run(), which is not cosmetic. Nested, there was
    no way to call it, so the three refusals below — the whole reason this function is careful
    — could only ever be checked by reading the source. It is now driven directly by
    tests/test_a_torn_read_never_wipes_the_file.py. Nothing here closed over anything local to
    run(); being nested bought no encapsulation and cost the only seam.

    THE PRUNE IS THE DANGEROUS PART. `sync` deregisters every task the list does not mention,
    so passing it a list that is not the user's deletes their scheduled runs. Three separate
    ways in, each of which has actually happened:

    1. A test's isolated copy. Suites point _SCHEDULES at a scratch file, so simply starting a
       test server unregistered the user's own scheduled runs. They survived in schedules.json
       and came back at the next real startup, but a daily schedule quietly failed to fire in
       the meantime.

    2. The other install. OTOY_NO_TASK_SYNC is the belt to that braces, and it is the one that
       actually holds. Relying on each test to remember to isolate its schedules file did NOT
       work: three suites start a server without doing so, and a routine test run deleted a
       schedule the user had just created in the installed app — twice, before it was spotted.
       The two copies of this app share ONE Windows task folder but keep separate schedule
       lists, so whichever syncs last prunes the other's tasks. A single switch the test runner
       sets for every child cannot be forgotten by a new test.

    3. A file that will not parse. It reads as no schedules at all, which is indistinguishable
       from "the user deleted them all" right up to the moment the tasks are gone.

    Only the WINDOWS side is skipped in each case: the backfill below is pure in-app history
    and is exercised by the tests, so returning before it broke them.
    """
    try:
        _backfill_run_history()      # before the read below, so the UI sees it
        if os.environ.get("OTOY_NO_TASK_SYNC"):
            print("Scheduled runs: task sync skipped (OTOY_NO_TASK_SYNC)")
            return "OTOY_NO_TASK_SYNC"
        if os.path.abspath(_UI_SCHEDULES_REAL) != os.path.abspath(_SCHEDULES):
            print("Scheduled runs: task sync skipped (schedules file is isolated)")
            return "isolated"
        if not _schedules_are_readable():
            print("Scheduled runs: task sync skipped — schedules.json could not be read, "
                  "and syncing now would unregister every scheduled run")
            return "unreadable"
        with _schedules_lock:
            saved = load_schedules()
        if not saved and not _schedule_tasks.list_registered():
            return None                     # nothing to do, stay silent
        r = _schedule_tasks.sync(saved)
        print(f"Scheduled runs: {len(r['registered'])} registered, "
              f"{len(r['removed'])} removed"
              + (f", {len(r['failed'])} FAILED: {r['failed']}" if r["failed"] else ""))
    except Exception as e:
        print(f"Scheduled runs: task sync skipped ({e})")
        return f"error: {e}"
    return None


def run():
    # Clear flag files left over from a previous crashed run — but ONLY the ones with no live
    # process behind them. Deleting these unconditionally was a real hazard: a SCHEDULED run
    # started while the app was closed is still alive and still holding its flag, so wiping it
    # let the user press Start Run and put a second automation on the same browser profile
    # (both driving one signed-in Chrome session). _flag_is_live checks the PID written inside
    # the flag and removes it only when that process is genuinely gone, so a crashed run is
    # still cleaned up exactly as before.
    #
    # automation_draining and scheduled_run belong in this list for the same reason: both
    # mean "something still owns the browser profile", and both can outlive the app.
    # main_browser_open.flag belongs in this list for the same reason as the rest, and was
    # missing from it. A run that is force-killed never reaches its atexit handler, so the
    # marker survives with a dead PID behind it — and the next edit-test round then waits a
    # full three minutes for a browser that closed long ago before giving up and carrying on.
    # It holds a PID like the others, so _flag_is_live already judges it correctly; it simply
    # was never asked. (Found after a killed run left one behind.)
    for flag in ("automation_running.flag", "automation_draining.flag", "scheduled_run.flag",
                 "discovery_running.flag", "sync_running.flag", "main_browser_open.flag"):
        path = os.path.join(_state.BASE_DIR, flag)
        if not os.path.exists(path):
            continue
        if _flag_is_live(path):
            print(f"Keeping {flag}: a live process still owns it")
        else:
            print(f"Cleared stale flag: {flag}")

    # STOP-REQUEST flags are different from the ownership flags above: they are a message
    # to a running process, so once the server is starting fresh there is by definition
    # nobody left to receive one. Clearing them unconditionally is therefore always right,
    # and leaving them behind is actively harmful.
    #
    # This is real debris with real consequences. Cancelling a run and then closing the
    # app with the X - which is exactly what happens when Cancel appears not to work -
    # left stop_automation.flag on disk. click_create refuses to press Create while that
    # file exists, so it silently disables submitting for anything that reads the flag
    # without going through the run endpoint. A leftover from 11:32 was still there hours
    # later, and it made a passing test start failing with no code change behind it.
    for flag in ("stop_automation.flag", "stop_discovery.flag", "stop_sync.flag"):
        path = os.path.join(_state.BASE_DIR, flag)
        if os.path.exists(path):
            try:
                os.remove(path)
                print(f"Cleared leftover stop request: {flag}")
            except OSError as e:
                print(f"Could not clear {flag}: {e}")

    # Threaded because schtasks is a subprocess per task and must not delay the server
    # accepting connections. See _sync_schedule_tasks for why it is allowed to decline.
    threading.Thread(target=_sync_schedule_tasks, daemon=True).start()

    # OPEN INTO THE ENVIRONMENT THE USER LEFT ON, never the one a scheduled run borrowed.
    #
    # A scheduled run switches to its target and switches back when it finishes, but a run
    # that is killed — machine sleep, a forced reboot, Task Manager — never reaches its
    # restore. Whatever it had borrowed was then simply what the app opened into, so
    # sitting down to Production because a run died there overnight was a real outcome,
    # with nothing on screen suggesting the environment was not deliberately chosen.
    #
    # Home is only ever written by a deliberate choice (the Dashboard's Environment
    # button); a scheduled run borrows with remember=False. Reconciling here means the app
    # repairs itself on the next launch however badly the last run ended.

    # …EXCEPT while a scheduled run is still holding the environment it borrowed. A
    # closed-app run switches environment and THEN launches this app, so reconciling
    # unconditionally reverted the borrow: a run provably executing in Development while
    # the maximised window said Beta-Prod, the environment it was on before it closed.
    # The borrow now carries its owner's pid, so "is the run still going" is answerable
    # instead of assumed. A dead owner still reconciles, which is the case this guard was
    # written for in the first place.
    _announce_starting_environment()

    # Stale progress from a previous crashed/force-closed run — nothing can
    # still be running if the server itself just started, so a leftover file
    # here can only be wrong (the ScanProgressBar would show a scan stuck
    # forever "in progress").
    if os.path.exists(_state.SCAN_PROGRESS_FILE):
        try:
            os.remove(_state.SCAN_PROGRESS_FILE)
            print("Cleared stale scan progress")
        except OSError:
            pass

    # A MODEL LEFT MID-GENERATION by a run that never got to finish.
    #
    # Same reasoning as the scan progress above: nothing can still be generating if the
    # server itself has only just started, so a model recorded as 'running' can only be
    # left over. A run killed outright — machine sleep, a forced close, Task Manager, or
    # the app being restarted underneath it — never reaches the code that would tidy up,
    # so its in-flight model stays marked running and its card says "Generating..." for
    # ever. Observed exactly that: a card still animating thirteen minutes after the run
    # behind it had been killed, which reads as the app generating without being asked.
    #
    # Cancel already handles its own case (see RunCancelled in otoy_automation.py). This is
    # the case nothing can handle from the inside, because the process is gone.
    #
    # Back to 'waiting', which is what it truthfully is: interrupted before producing
    # anything, no result either way.
    # Clearing the whole log, not just the stuck model — the user's own rule: when models
    # go back to the queue, Reset should have been pressed too.
    #
    # It is also the more honest outcome. Half-tidying leaves a run on screen that reports
    # "2 succeeded" out of ten with the rest sitting queued, which invites the reading that
    # eight are still to come when in fact the run is over and will never resume. Deleting
    # the log is precisely what Reset does, so the dashboard goes back to plain queued cards
    # and the run is simply finished. Nothing is lost: the Slack report has already gone out
    # (that is the record), and a scheduled run keeps its own history.
    tidy_interrupted_run()

    # DISARM "Send to Slack" for a run that is no longer happening.
    #
    # That switch arms exactly ONE hand-started run, and the automation clears it when that
    # run finishes — the whole point being that a throwaway test cannot quietly post weeks
    # later because a switch was left on. A run that is interrupted never reaches the clear,
    # and the flag lives in ui_prefs.json, so it survived closing and reopening the app: the
    # switch sat there showing ON, armed, for a run that had ended long ago.
    #
    # Startup is the right place, for the same reason as the sweeps above: nothing can be
    # running when the server has only just started, so an armed flag can only be left over.
    # The user's rule, in their words — it flips back after the end of a run, an
    # interruption, a failure, a cancellation, whatever; and closing the app counts as an
    # interruption.
    try:
        _prefs_path = _state._UI_PREFS
        if os.path.exists(_prefs_path):
            with open(_prefs_path, encoding="utf-8") as f:
                _p = json.load(f)
            if isinstance(_p, dict) and _p.get("slackReportManualRun") is True:
                _p["slackReportManualRun"] = False
                _atomic_write_json(_prefs_path, _p)
                print("Disarmed 'Send to Slack' — it was left armed by a run that ended")
    except (OSError, ValueError) as e:
        print(f"Could not disarm the Slack report flag: {e}")

    # A pending environment switch that's STILL sitting here means the app
    # itself was force-closed (or crashed) after the switch committed but
    # before the reconcile+sync chain provably finished — the SAME-SESSION
    # case (scan failed/was cancelled while the app kept running) is now
    # also caught live by _watch_scan_completion; this is only the leftover
    # case where the whole app went down before that watcher thread could
    # run at all. Roll the active environment back to whatever it was
    # before that switch, rather than leaving the UI pointed at one that may
    # never have been fully reconciled.
    _revert_pending_switch("never completed (app closed mid-switch)")

    # A LAUNCH ALWAYS SHOWS THE WINDOW. tray_minimize.flag is a SIGNAL - 'hide now' - and the
    # only things that cleared it were clicking the tray icon and a login prompt needing to be
    # seen. Nothing cleared it at startup, so closing the app while it was in the tray left the
    # file on disk and the NEXT launch went straight back to the tray: the process starts, the
    # server answers, and no window ever appears. On Windows 11 a new tray icon is hidden by
    # default, so there is nothing on screen at all - the app reads as failing to open.
    #
    # Reproduced exactly that way: launched, server answering on 8765, process responding, and
    # the window title empty because there was no window.
    #
    # It is cleared rather than honoured because it was never a saved preference. Nothing writes
    # it to mean 'start minimised', and the way back is documented as clicking the tray icon -
    # which a person cannot do if they do not know the app is running.
    try:
        _tray_flag = os.path.join(_state.BASE_DIR, 'tray_minimize.flag')
        if os.path.exists(_tray_flag):
            os.remove(_tray_flag)
            print('  cleared a leftover tray-minimize flag — a launch always shows the window')
    except OSError as _e:
        print(f'  could not clear the tray-minimize flag ({_e}) — the window may start hidden')

    # FROM HERE ON, EVERYTHING PRINTED IS ALSO ON DISK. Opened as late as possible so a startup
    # failure above still shows in a console, and early enough to capture the whole serving life.
    _state.start_server_log()
    server = ThreadedHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Dashboard server running on http://localhost:{PORT}")
    if not _ELECTRON_MODE:
        _open_dashboard_browser()
    server.serve_forever()

if __name__ == "__main__":
    run()
