"""Where this app's state lives on disk, and how its pieces coordinate through it.

WHY THIS IS A MODULE. server.py was 3,274 lines holding two different jobs: answering HTTP, and
being the place every path, flag and lock happened to be defined. The second job is what this
file is. It is not "the leftovers" — it is one subject, and the test for whether something belongs
here is whether it answers "where does a piece of state live, or how do two threads agree about
it".

THE FLAG FILES ARE THE INTERESTING PART. Several separate processes have to agree about what is
happening: the app, the engine it launches, the scheduled runner Windows starts with the app
closed, and the native shell drawing the tray icon. They cannot share memory, so they agree
through files — a flag's PRESENCE means a run is in progress, and its contents name the process
that claimed it. Which is why these are not simply `os.path.exists` calls: a flag left behind by
a process that died has to be told apart from one held by a process still running, and that is
what `_flag_is_live` and `_stamp_flag_pid` are for.

IT IMPORTS NOTHING OF OURS EXCEPT environment_config, and it must stay that way. Everything else
in the project may import this; this may import nothing that imports back. That is what lets the
logic still sitting in server.py — reading the run log, launching children, tracking a scan — be
moved out at all, since each of those needs this layer and none of them can depend on the server.
"""
import json
import os
import sys
import threading
import time as _time

import environment_config as _env_cfg


# LIVES HERE, NOT ON THE SERVER, because more than one module raises it now. Putting it
# in server.py and importing it back from a route module was a circular import — the
# exact failure this project has been bitten by before, caught here at import time
# rather than at run time only because the route modules are imported eagerly.

class _BadRequest(BaseException):
    """The CALLER sent something wrong, not the server. Raised by `_body` and turned into a 400
    by the one place that dispatches, so no handler has to remember to do it.

    SUBCLASSES BaseException, NOT Exception, and that is the whole reason it works. Every one of
    the eighteen handlers wraps its work in `except Exception as e: self._error(str(e))`. A plain
    Exception was therefore caught by the very handler that raised it and reported as a 500 before
    it could ever reach the dispatcher — the message improved and the status did not change at
    all, which is exactly what the endpoint suite showed on the first attempt.

    This is the same idiom, for the same reason, as the engine's own RunCancelled: a signal that
    must cross a `try/except Exception` intact rather than be mistaken for a failure of the work
    it was interrupting."""

# ── WHAT THE SERVER LEAVES BEHIND ─────────────────────────────────────────────────────────────
#
# NOTHING, until this existed. Forty-seven prints, no logging, and `traceback` never imported, so
# every failure answered the interface with `str(e)` and discarded the stack. That is survivable
# in a dev checkout where a console is open; in the packaged app the shell is built as a Windows
# GUI program and the server inherits null handles, so those prints go nowhere whatsoever. An app
# misbehaving on a teammate's machine at 2am left them nothing to send back.
#
# TEE'D RATHER THAN REWRITTEN. Routing forty-seven print sites through a logger one at a time
# would be a large diff and would miss the forty-eighth. Everything written to stdout or stderr
# goes to the console AND to the file, so every existing message is captured and every future one
# is too, without anybody having to remember.
_SERVER_LOG = None


class _Tee:
    """Writes to the real stream and to the log. Never raises: a logging failure must not be able
    to take down the thing it is logging, which is the classic way this feature causes an outage
    rather than explaining one."""

    def __init__(self, stream, fh):
        self._stream, self._fh = stream, fh

    def write(self, text):
        try:
            if self._stream:
                self._stream.write(text)
        except Exception:
            pass
        try:
            self._fh.write(text)
            self._fh.flush()          # a crash must not lose the lines that explain it
        except Exception:
            pass
        return len(text)

    def flush(self):
        for t in (self._stream, self._fh):
            try:
                t.flush()
            except Exception:
                pass

    def isatty(self):
        try:
            return bool(self._stream and self._stream.isatty())
        except Exception:
            return False


def start_server_log():
    """Open this server's log, rotating the previous one. Safe to call twice."""
    global _SERVER_LOG
    if _SERVER_LOG is not None:
        return _SERVER_LOG
    try:
        d = _persistent_logs_dir()
        _rotate_log(d, "server")
        _SERVER_LOG = open(os.path.join(d, "server.txt"), "a", encoding="utf-8", errors="replace")
        _SERVER_LOG.write(f"=== server started {_time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        _SERVER_LOG.flush()
        sys.stdout = _Tee(sys.stdout, _SERVER_LOG)
        sys.stderr = _Tee(sys.stderr, _SERVER_LOG)
    except Exception:
        _SERVER_LOG = None            # never let logging stop the server starting
    return _SERVER_LOG


def log_problem(where, exc):
    """Record a failure WITH its stack. `str(e)` alone is what the interface shows the operator;
    this is what somebody debugging it needs, and it was being thrown away."""
    try:
        import traceback
        print(f"  [error] {where}: {exc.__class__.__name__}: {exc}")
        print(traceback.format_exc().rstrip())
    except Exception:
        pass


# BOTH OVERRIDABLE BY ENVIRONMENT, AND ONLY FOR TESTS. The defaults are what ships and what the
# native shell, the scheduler and every teammate's install use; nothing sets these in normal
# operation.
#
# The alternative was what the suites were already doing: reaching in and reassigning
# `server.BASE_DIR` after import to point the server at a sandbox. That worked only for as long as
# every path was rebuilt from BASE_DIR at each use — the moment run_log.json got a name of its own,
# computed once at import, two suites carried on passing while asserting against the REAL run log.
# A supported override cannot rot that way, and it is what lets a smoke test start a whole server
# on a spare port against copies of the data rather than the live files.
PORT = int(os.environ.get("OTOY_PORT") or 8765)


BASE_DIR = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))


# Bundled distribution: use embedded Python + browsers when present
_bundled_py = os.path.join(BASE_DIR, "python", "python.exe")


PYTHON_EXE   = _bundled_py if os.path.exists(_bundled_py) else sys.executable


BROWSERS_DIR = os.path.join(BASE_DIR, "browsers") if os.path.exists(os.path.join(BASE_DIR, "browsers")) else None


_DASHBOARD_PREFS = os.path.join(BASE_DIR, "dashboard_prefs.json")


# Deliberately NOT stored in dashboard_prefs.json: that file is overwritten
# wholesale (not merged) by the window-bounds tracker below on every
# move/resize, which would silently wipe any other key living in it.
_UI_PREFS = os.path.join(BASE_DIR, "ui_prefs.json")


# Scheduled automation runs. Per-machine (never shared/committed) so every
# teammate running their own install keeps their own schedule list, matching how
# Slack credentials work — see slack_notify.py's module docstring.
_SCHEDULES = os.path.join(BASE_DIR, "schedules.json")


# THE LAST RUN'S RESULTS, and it needed a name for the same reason the two above have one.
#
# Its path was rebuilt inline in six places, so unlike prefs and schedules there was nothing for a
# test to point somewhere else — and this file decides whether the app throws a completion popup
# up over whatever is on screen. That popup arrives on a status POLL, not on a click, so it can
# land at any moment: two browser suites that open the schedule form were failing because it
# appeared between the form opening and the next line of the test, on some runs and not others.
#
# The suites were not wrong about the app. The app really does do that, and a person really can be
# interrupted by it. What the suites could not do was choose to be testing something else.
_RUN_LOG = os.path.join(BASE_DIR, "run_log.json")


def _discovered_file():
    """Path to the CURRENTLY ACTIVE environment's model catalog. Re-resolved
    on every call (never cached) — server.py is a long-lived process, unlike
    otoy_automation.py/discover_models.py (fresh subprocess per run), so it
    must react to a live environment switch without restarting."""
    return _env_cfg.models_file_path()


# FIX: separate locks per concern so they don't block each other
_models_lock = threading.Lock()   # guards models_discovered.json reads/writes


_result_lock = threading.Lock()   # guards atomic read+delete of discovery_result.json


_launch_lock = threading.Lock()   # prevents concurrent automation/discovery launches


_ui_prefs_lock = threading.Lock() # guards ui_prefs.json reads/writes


# CROSS-PROCESS, unlike every other lock in this file, because schedules.json is the one piece
# of state a SEPARATE PROCESS also read-modify-writes: a scheduled run is launched by Windows
# Task Scheduler, imports this module to reuse the schedule helpers, and stamps its own run
# history into the file. Its `threading.Lock` was therefore a different object from the app's
# and excluded nothing — see environment_config.cross_process_lock for what that cost.
#
# Every existing `with _schedules_lock:` — seven of them across the app and the scheduled
# runner — is now cross-process without a single one of them changing, which is the only
# reason this is safe to do at all. A fix that needed seven edits would have missed one.
#
# The path is looked up on each acquire rather than captured here: the suites rebind
# _SCHEDULES to an isolated copy, and a lock holding the original path would have guarded
# the user's real file while the test wrote somewhere else.
_schedules_lock = _env_cfg.ProcessSafeLock(lambda: _SCHEDULES, label="schedules.json")


# FIX: a *_running.flag file existing doesn't mean anything is actually
# running — if the subprocess it claims to represent crashes before writing
# its own PID into the file (or is killed externally), the empty/stale flag
# was previously permanent: /api/status would report running=true forever,
# the dashboard would show Cancel instead of Start with nothing to cancel,
# and every future launch attempt would be refused as "already running".
# Self-heal instead of trusting the file's mere existence.
_STALE_FLAG_GRACE_S = 20  # room for a just-launched subprocess to write its PID


# The three flags that together answer "is the browser profile in use?".
#
#   automation_running.flag   — a run is submitting models. Cleared EARLY, on purpose, so
#                               the dashboard's "Running" light goes out when the queue is
#                               done rather than half an hour later.
#   automation_draining.flag  — that same run is still confirming results with its browser
#                               open. Written by the run as it clears the one above.
#   scheduled_run.flag        — run_scheduled.py owns a whole sequence (main round, then
#                               possibly an edit round) and nothing else may start one.
#
# Asking only the first is what let the app kill its own run on relaunch, and what left a
# gap where a second automation could be started onto the same profile. Ask all three.
_RUNNING_FLAG   = os.path.join(BASE_DIR, "automation_running.flag")


# Named beside its siblings instead of being rebuilt with os.path.join at each of the seven
# places that needed it — one of which spelled the check differently and could not self-heal.
_DISCOVERY_FLAG = os.path.join(BASE_DIR, "discovery_running.flag")


_SYNC_FLAG      = os.path.join(BASE_DIR, "sync_running.flag")


_DRAINING_FLAG  = os.path.join(BASE_DIR, "automation_draining.flag")


_SCHEDULED_FLAG = os.path.join(BASE_DIR, "scheduled_run.flag")


# A run that is stopped dead because the environment's own username and password were refused.
# A FLAG RATHER THAN A ONE-SHOT RESULT, deliberately. discovery_result and sync_result are read
# and deleted in the same breath by /api/status, which is right for an answer that is shown once;
# this is a CONDITION, and the window has to keep showing it on every poll until a new login is
# saved. It carries the engine's PID like every other flag here, so `_flag_is_live` clears it
# within one poll if the run behind it dies — otherwise a crash would leave a dialog on screen
# asking for a password that nothing is waiting for.
_CREDENTIALS_REFUSED_FLAG = os.path.join(BASE_DIR, "credentials_refused.flag")


# MOVED DOWN to environment_config, and re-exported here under the name everything already
# calls. The cross-process lock needs to ask whether a lock's owner is still alive, and
# environment_config cannot import this module — it is the other way round. Copying the
# function would have left two of them to drift; this leaves one, in the lower module, with
# every existing caller untouched. The reasoning it carries is worth reading before changing
# anything about flag liveness.
_pid_is_alive = _env_cfg.pid_is_alive


def _flag_is_live(flag_path: str) -> bool:
    """Read-only liveness check that also self-heals: deletes the flag if
    it's stale (dead PID, or empty past the startup grace period) and
    returns whether it's still genuinely live. Called on every /api/status
    poll so a crashed/force-killed automation process can't leave the UI
    stuck reporting "running" (and Cancel looking broken) forever — it now
    clears itself within one 2s poll instead of only being caught the next
    time someone tries to *start* a new run."""
    if not os.path.exists(flag_path):
        return False
    try:
        with open(flag_path, encoding="utf-8") as f:
            pid_text = f.read().strip()
        if pid_text and _pid_is_alive(int(pid_text)):
            return True  # real, live owner
        # Empty (subprocess hasn't written its PID yet) gets a short grace
        # period so a launch that's still mid-startup isn't treated as stale.
        if not pid_text and (_time.time() - os.path.getmtime(flag_path)) < _STALE_FLAG_GRACE_S:
            return True
        os.remove(flag_path)
        print(f"  [server] Clearing stale flag (no live process behind it): {flag_path}")
    except (ValueError, OSError):
        # We could not READ the owner — the file was locked mid-write, or holds something that
        # isn't a PID. That is not evidence the run is dead, and answering "not running" here is
        # what let a claim overwrite a live run's flag and put two automations on one browser
        # profile. Fail safe: assume it is still owned, but only inside the same grace window
        # used above, so a permanently corrupt flag still clears itself instead of jamming the
        # app forever.
        try:
            if (_time.time() - os.path.getmtime(flag_path)) < _STALE_FLAG_GRACE_S:
                return True
            os.remove(flag_path)
            print(f"  [server] Clearing unreadable flag past its grace period: {flag_path}")
        except OSError:
            return True          # can't even stat it — never guess "dead"
    return False


def _rollback_flag(flag_path: str) -> None:
    """Undo a flag claim after a launch FAILED — without stealing it from a process that
    actually did start. Every launch handler stamps the child's PID into the flag before it
    finishes replying, so an exception thrown after the child was spawned (a disconnected
    client breaking the reply, for instance) used to roll back a flag whose process was alive
    and working, leaving nothing to stop a second run on the same browser profile. Deleting
    only an unowned flag keeps the rollback honest in both directions."""
    if not os.path.exists(flag_path):
        return
    if _flag_is_live(flag_path):
        print(f"  [server] Launch reported an error but its process is alive — keeping "
              f"{os.path.basename(flag_path)}")
        return
    try:
        os.remove(flag_path)
    except OSError:
        pass


def _claim_running_flag(flag_path: str) -> bool:
    """Returns True if a fresh claim was written (caller should proceed),
    False if a genuinely live process already holds the flag."""
    if _flag_is_live(flag_path):
        return False
    open(flag_path, 'w').close()
    return True


def _stamp_flag_pid(flag_path: str, pid: int):
    """Write the just-launched child's PID into the running-flag IMMEDIATELY, so
    _flag_is_live has a real live owner to check from t=0. Otherwise the flag sits
    EMPTY through the child's startup — which can be long, e.g. discovery's
    unbounded wait for the user to sign in — the 20s empty-grace expires, the flag
    self-heals as 'stale', and a second launch slips through: two automation
    processes double-spending credits, or two discoveries corrupting the catalog.
    The child still overwrites this with its own PID later (harmless — same owner)."""
    try:
        with open(flag_path, "w", encoding="utf-8") as f:
            f.write(str(pid))
    except OSError:
        pass


def _persistent_logs_dir():
    """Run logs live in a PERSISTENT per-user folder (%LOCALAPPDATA%\\OTOY
    Automation\\logs on a packaged install) instead of inside the install
    folder — so they survive an uninstall/reinstall and recent troubleshooting
    history isn't lost. Dev checkouts fall back to the repo's test-results/logs."""
    try:
        base = _env_cfg.CONFIG_DIR
    except Exception:
        base = _env_cfg.ARTIFACTS_DIR
    d = os.path.join(base, "logs")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = os.path.join(_env_cfg.ARTIFACTS_DIR, "logs")
        os.makedirs(d, exist_ok=True)
    return d


def _rotate_log(logs_dir, base, keep=6):
    """Before a fresh run overwrites <base>.txt, archive the previous one to a
    timestamped copy and keep only the newest `keep` — so the last several runs'
    logs are always on hand for troubleshooting instead of just the latest."""
    cur = os.path.join(logs_dir, base + ".txt")
    try:
        if os.path.exists(cur) and os.path.getsize(cur) > 0:
            os.replace(cur, os.path.join(logs_dir, f"{base}.{_time.strftime('%Y%m%d_%H%M%S')}.txt"))
    except OSError:
        pass
    try:
        prefix = base + "."
        archives = sorted(f for f in os.listdir(logs_dir)
                          if f.startswith(prefix) and f.endswith(".txt") and f != base + ".txt")
        for old in archives[:-keep] if len(archives) > keep else []:
            try:
                os.remove(os.path.join(logs_dir, old))
            except OSError:
                pass
    except OSError:
        pass


SCAN_PROGRESS_FILE = os.path.join(BASE_DIR, "scan_progress.json")


_scan_progress_lock = threading.Lock()


# Written by _switch_environment() right before it flips the active
# environment, deleted only once the reconcile+sync chain PROVABLY finishes
# successfully (see _watch_scan_completion). If the app is force-closed mid-
# switch, this file is still sitting there on the next launch — run()'s
# startup check treats that as "the switch never actually completed" and
# rolls the active environment back to whichever one it was before, rather
# than leaving the UI pointed at an environment that may never have been
# fully reconciled.
PENDING_SWITCH_FILE = os.path.join(BASE_DIR, "pending_env_switch.json")


def _revert_pending_switch(reason):
    """Roll the active environment back to whatever PENDING_SWITCH_FILE says
    it was before the in-flight switch, then remove the marker. Shared by
    run()'s startup check (a previous session's switch never finished) and
    _watch_scan_completion's failure branch (this session's switch just
    failed/was aborted — see its own docstring). Returns the previous
    environment's key on a real revert, else None — lets the live-session
    caller report WHICH environment it's back on instead of just "reverted"."""
    if not os.path.exists(PENDING_SWITCH_FILE):
        return None
    reverted_to = None
    try:
        with open(PENDING_SWITCH_FILE, encoding="utf-8") as f:
            pending = json.load(f)
        previous_env = pending.get("from")
        if previous_env in _env_cfg.ENVIRONMENT_KEYS:
            _env_cfg.set_active_environment_key(previous_env)
            print(f"Environment switch {reason} — reverted to '{previous_env}'")
            reverted_to = previous_env
    except Exception:
        pass
    finally:
        try:
            os.remove(PENDING_SWITCH_FILE)
        except OSError:
            pass
    return reverted_to


def _pinned_env():
    """os.environ plus OTOY_ACTIVE_ENV set to the environment that is active RIGHT NOW.

    STATE THE ENVIRONMENT, DO NOT LEAVE THE CHILD TO LOOK IT UP. A run and its follow-on edit
    round are separate processes started minutes apart, and each used to read the environment
    out of a shared, mutable file when it happened to start. run_scheduled.py learned this the
    expensive way and pins it — its comment records an edit round that ran "an entire
    verification phase against a paid account when the schedule said Development."

    Nothing pinned it for a HAND-STARTED run. The follow-on was passed the parent's environment
    block and a comment claiming that settled it, which was a false reassurance: the parent's
    block does not carry OTOY_ACTIVE_ENV unless the scheduler put it there. Anything that
    switches environment between the two halves — the schedule form's environment pills are
    ungated and trigger a real switch — moved the second half onto another account.

    Never overrides an override: if the variable is already set, the scheduler set it, and it
    knows better than we do.
    """
    env = os.environ.copy()
    if not env.get("OTOY_ACTIVE_ENV"):
        try:
            env["OTOY_ACTIVE_ENV"] = _env_cfg.get_active_environment_key()
        except Exception as e:
            print(f"  [server] could not pin the environment for this launch ({e}) — the "
                  f"child will read it from the shared config as before")
    return env


# Set by /api/cancel-automation so the follow-on below knows the run was stopped on
# purpose. The stop flag itself is not enough: the run CLEARS it on its way out, so by
# the time the process exits there is nothing left on disk saying it was cancelled.
_run_cancelled = threading.Event()


def _edit_round_wanted(launch_time_value):
    """Is Edit Verification on? Read LIVE, at the moment the run ends.

    The switch can be flipped while a run is going, and it used to be read at the very end
    (by the page, at the phase edge) — so turning it on mid-run worked. Reading only the
    value captured at Start would quietly take that away. The launch-time value is the
    fallback for when the preferences file cannot be read at all.
    """
    try:
        with _ui_prefs_lock:
            with open(_UI_PREFS, encoding="utf-8") as f:
                prefs = json.load(f)
        if isinstance(prefs.get("editVerificationEnabled"), bool):
            return prefs["editVerificationEnabled"]
    except (OSError, ValueError, AttributeError):
        pass
    return launch_time_value


# ONE durable JSON write for the whole app. This used to be a third private copy
# with a third set of guarantees: it renamed atomically but never fsync'd and had
# no retry, so a lock (the dashboard polls these very files over HTTP) failed the
# save outright and a power cut could land an empty file under a valid name. The
# catalogs written through here are the multi-megabyte ones the app cannot rebuild
# cheaply. Same-name alias, so every existing call site gets the fsync and the
# PermissionError retry without being touched.
_atomic_write_json = _env_cfg.atomic_write_json
# The compact writer, for files only code reads — the catalogue and the run log. See
# environment_config.write_machine_json for which files qualify and why.
write_machine_json = _env_cfg.write_machine_json
