"""Shared multi-environment configuration.

The single place that knows about dev/betaprod/prod's base URLs, model
catalogs, and hint files. Used by otoy_automation.py, discover_models.py, and
server.py so all three agree on the same environment definitions and the same
"currently active" selection — one source of truth instead of three copies
that could drift apart.

Design (see AUTOMATION_BLUEPRINT.md / project memory for the full reasoning):
  - models_discovered.json is the MASTER catalog — a single source of truth
    for every model ever discovered on ANY environment, full profile data,
    never touched by routine reconcile traffic. Dev, Beta-Prod, and Prod each
    get their OWN file (dev's is NEW — models_discovered_dev.json; Dev used
    to share the master file directly, which meant routine Dev reconcile
    could silently delete master data. Splitting them out means Dev is
    handled by the exact same code path as Beta-Prod/Prod).
  - Each environment's own file remembers every model it has ever seen there
    — shown or hidden, never deleted. A model missing from that site gets
    flagged hidden, not removed; if it reappears, no rescan is needed since
    its full profile is already known. Only a model genuinely unknown to the
    master catalog ever gets a real (expensive) scan.
  - "Update All Models" (Dev-only) is the sole nuclear option: wipes ALL
    FOUR files and rebuilds the master from a real, full rescan of Dev's
    site. Manually deleting a model (the existing delete button) removes it
    from all four files too — a deliberate "forget this one, relearn it"
    action, not permanent data loss, since it just makes that one model look
    brand-new again on the next scan that encounters it.
  - Only Dev needs HTTP Basic Auth. credentials.json's existing FLAT shape is
    left completely untouched (several dev-only utility scripts read it
    directly and are out of scope for this feature) — betaprod/prod simply
    never request credentials at all.
  - model_hints.json (learned timeouts/failure counts) is per-environment,
    since dev/beta/prod can genuinely have different reliability
    characteristics. learned_constraints.json (numeric field limits) stays
    SHARED across all three — a field's constraint is a property of the
    model's form, not the environment.
  - Environment URLs live in environments.json specifically so they're
    editable by hand (or via the dashboard's "Edit URL" control) without
    touching code, in case OTOY's environment hostnames change.
"""
import contextlib
import ctypes
import json
import os
import tempfile
import threading
import time


def pid_is_alive(pid: int) -> bool:
    """Is this process still RUNNING — not merely still known to Windows?

    OpenProcess succeeding is NOT the same question, and treating it as the answer was a
    real bug. Windows keeps a process object alive until the last handle to it closes, so a
    child that has already exited still opens successfully for as long as anyone holds a
    handle — and the server holds one for every child it launches. Measured: a child was
    terminated and reaped, and OpenProcess kept reporting it for as long as the test watched.

    Everything downstream inverts from that. _flag_is_live only self-heals a flag whose PID
    is gone, so a crashed or force-killed run kept its flag indefinitely: the interface stayed
    stuck on "running", Cancel looked broken, and no new run, scan or sync could be started —
    the exact failure the self-heal exists to prevent, surviving until the app was restarted
    (which drops the handle, which is why it always seemed to fix itself).

    GetExitCodeProcess distinguishes the two: STILL_ACTIVE means running, anything else means
    it has exited and only the bookkeeping remains. (A process that genuinely exits with code
    259 reads as alive; that is the documented caveat and it needs a restart to clear.)

    LIVES HERE, not in server_state where it was written, because the cross-process lock below
    needs it and server_state imports this module rather than the other way round. It is one
    definition either way — server_state re-exports this one under its old name, so nothing
    that already calls it had to change.
    """
    if not hasattr(ctypes, "windll"):
        return True          # not Windows: cannot ask - never guess "dead" and free a live profile
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True     # could not ask — never guess "dead" and free a live profile
        return code.value == STILL_ACTIVE
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


# How long to wait for another process to finish its read-modify-write, and how old a lock has
# to be before it is assumed abandoned. Every critical section this guards is a small read plus
# one atomic write — milliseconds — so both numbers are generous by orders of magnitude.
#
# THE TIMEOUT IS DELIBERATELY LONGER THAN THE STALE WINDOW, and that ordering is the whole point.
# There are two ways out of a long wait: steal a lock whose holder has plainly wedged, or give up
# and write without it. The first keeps exclusion. The second loses whatever the other writer was
# doing. So the stale window has to expire FIRST, which makes stealing the outcome and makes
# proceeding-unlocked something that effectively never happens.
#
# It was the other way round — 10s timeout, 30s stale — and a full sweep caught it: six processes
# appending under real load lost three of thirty-six updates, because waiters reached the
# ten-second timeout and wrote anyway. Nothing was wedged; the machine was simply busy. The
# suite passed on the next run, which is the worse symptom: a lock that only sometimes locks.
_LOCK_STALE_S = 30.0
_LOCK_TIMEOUT_S = 35.0


@contextlib.contextmanager
def cross_process_lock(path, *, timeout=_LOCK_TIMEOUT_S, label=None):
    """Hold a lock on `path` against OTHER PROCESSES, not just other threads.

    THE FAILURE THIS PREVENTS. A scheduled run is a separate process, launched by Windows Task
    Scheduler, that imports the server module to reuse its schedule helpers. It then stamped
    its run history with `with server._schedules_lock:` around a read-modify-write — and that
    is a threading.Lock, constructed fresh in whichever process imported it. The scheduled
    run's copy and the app's copy are different objects that know nothing about each other, so
    the lock read as held while excluding nothing at all. Its docstring said "written under
    the server's own lock", which is what made it invisible: the code looked careful.

    What that costs: a 23:45 schedule finishing while someone edits their schedules in the app
    means both processes read the same file, each changes its own part, and whichever writes
    second erases the other's change. A deleted schedule reappears; a new one vanishes; a
    recorded run is lost.

    HOW. `O_CREAT | O_EXCL` is the one filesystem operation that is atomic across processes on
    Windows without any extra machinery: it creates the file or fails, and exactly one caller
    can win. The winner's PID goes in it so an abandoned lock can be told from a held one.

    BEST-EFFORT ON PURPOSE, and this is the important design decision. If the lock cannot be
    taken within `timeout` it proceeds anyway, loudly. Blocking or raising would mean a stuck
    lock file could stop the user from editing their own schedules, and there is no way for
    them to know why or clear it. Proceeding degrades to exactly the behaviour that shipped for
    months — an uncoordinated write — rather than to a jammed interface. Two independent
    escapes stop that being reached in practice: a lock whose PID is dead is stolen at once,
    and any lock older than the stale window is stolen regardless.
    """
    lock_path = path + ".lock"
    name = label or os.path.basename(path)
    deadline = time.time() + timeout
    fd = None
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            pass
        except OSError:
            # A TRANSIENT ERROR MEANS TRY AGAIN, NOT GIVE UP — and reading it the other way is
            # how this lock lost four of sixteen updates the first time a full sweep put real
            # load on it. On Windows, opening with O_EXCL against a lock file another process is
            # in the middle of DELETING raises PermissionError, not FileExistsError. That is the
            # busiest possible moment, and it is precisely when exclusion matters; treating it as
            # "cannot use a lock file here at all" abandoned locking exactly when contention was
            # highest, silently, and let simultaneous writers straight through.
            #
            # Retrying costs one more 50ms turn round this loop. The deadline below still bounds
            # the genuinely impossible case — a read-only directory, a path that cannot exist —
            # so nothing hangs; it just stops treating a busy moment as a permanent one.
            pass
        # Held by someone. Steal it if that someone is gone, or if it is simply too old —
        # a machine that hibernates mid-section, or a process killed between create and
        # unlink, must not lock the file forever.
        steal = False
        try:
            with open(lock_path, encoding="utf-8") as f:
                owner = int((f.read() or "0").strip() or 0)
            steal = owner > 0 and not pid_is_alive(owner)
        except (OSError, ValueError):
            pass                           # unreadable or mid-write; fall through to age
        try:
            if time.time() - os.path.getmtime(lock_path) > _LOCK_STALE_S:
                steal = True
        except OSError:
            pass
        if steal:
            try:
                os.unlink(lock_path)
                continue
            except OSError:
                pass
        if time.time() >= deadline:
            print(f"  ⚠️  {name}: another process has held the lock for {timeout:.0f}s. "
                  f"Going ahead without it — a simultaneous change could be lost.")
            break
        time.sleep(0.05)
    try:
        if fd is not None:
            try:
                os.write(fd, str(os.getpid()).encode())
            except OSError:
                pass
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                os.unlink(lock_path)
            except OSError:
                pass


class ProcessSafeLock:
    """`with` this instead of a threading.Lock when the file it guards is also written by
    ANOTHER PROCESS — a scheduled run, a scan, the second install of the app.

    Composes rather than replaces: the threading lock still does the in-process work, and the
    file lock extends the same critical section across processes.

    RE-ENTRANT IN BOTH HALVES, which took two goes. The threading half is an RLock, so a nested
    `with` on the same lock in one thread is free. The file half is NOT re-entrant by nature —
    O_EXCL cannot tell its own holder from a stranger — so the first version took a fresh file
    lock on every acquire, found its OWN lock file, waited out the full ten-second timeout, and
    then printed a warning about a simultaneous change to the user. A nested acquire is not a
    race with anything; the depth count makes the outermost `with` the one that owns the file
    lock, which is what the RLock already means for threads.

    The path is resolved on every acquire, deliberately, because the test suites rebind the
    module constant to an isolated copy. A lock that captured the path at construction time
    would have gone on guarding the real file while the test wrote to a scratch one.
    """

    def __init__(self, path_getter, *, label=None):
        self._path_getter = path_getter
        self._label = label
        self._threads = threading.RLock()
        self._depth = 0
        self._file_cm = None

    def __enter__(self):
        self._threads.acquire()
        try:
            if self._depth == 0:
                self._file_cm = cross_process_lock(self._path_getter(), label=self._label)
                self._file_cm.__enter__()
            self._depth += 1
        except Exception:
            self._file_cm = None
            self._threads.release()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self._depth -= 1
            if self._depth == 0 and self._file_cm is not None:
                cm, self._file_cm = self._file_cm, None
                cm.__exit__(*exc)
        finally:
            self._threads.release()
        return False



# The parsed catalogue, keyed by path and stamped with its modification time. One environment at
# a time, so it never grows.
_CATALOG_CACHE = {}


def read_catalog(path):
    """The environment's catalogue, parsed at most once per file version.

    LIVES HERE, not in oa_dashboard where it was written, because FOUR separate lazy builders
    parse this same 5.9MB file and only one of them could reach the cache. oa_dashboard imports
    oa_model_knowledge, so the other three could not import the cache back without making the
    module graph a cycle — which tests/test_structural_budget.py forbids, and rightly. Moving it
    down to the leaf both sides already depend on is the only version of this that is one cache
    rather than two.

    WHAT THE CACHE ALREADY COST WHEN IT WAS MISSED ONCE: `load_models()` has two branches, and
    the queue-file branch parsed the file itself and returned before reaching the cache. That is
    the branch every SCHEDULED run takes, and load_models is called twice per model — roughly
    2,300 re-parses a run, about 78 seconds of pure parsing and 13 GB of reads, with the browser
    sitting idle throughout.

    Stamped on mtime rather than held for the process's life: discovery rewrites this file while
    the engine is running, and a run that went on using the version it saw at startup would be
    reasoning about models that had since changed.
    """
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        stamp = None
    hit = _CATALOG_CACHE.get(path)
    if hit and stamp is not None and hit[0] == stamp:
        return hit[1]
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if stamp is not None:
        _CATALOG_CACHE.clear()          # one environment at a time; never grows
        _CATALOG_CACHE[path] = (stamp, data)
    return data


def read_json(path, default, *, label=None):
    """Read a JSON file, and say whether it is SAFE TO WRITE BACK OVER.

    Returns `(value, safe)`.

    THE FAILURE THIS PREVENTS, which is the mirror image of atomic_write_json's.
    ────────────────────────────────────────────────────────────────────────────────────────
    Four loaders in this app did the same thing: on any exception, fall back to an empty
    default and cache it. Every one of them is paired with a saver that later writes the
    cached value back. So a single unparseable read — a torn file, a half-finished copy, a
    disk hiccup — silently became:

        load  -> file will not parse -> cache {}          (nobody is told)
        save  -> atomically write {} over the real file   (perfectly, durably)

    The write side was made bulletproof and the read side was left able to hand it nothing to
    write. Months of learned field limits, every measured per-model credit cost, or the whole
    1,147-model catalogue, replaced by one entry — and the more reliable the writer, the more
    reliably the loss is committed.

    MISSING IS NOT THE SAME AS UNREADABLE, and that distinction is the whole design. A file
    that does not exist yet is ordinary: first run, fresh checkout, a cache not built. It gets
    the default and `safe=True`, because writing a default over nothing loses nothing.

    A file that EXISTS and will not parse is data loss in progress. It gets the default so the
    caller can keep working, `safe=False` so the caller must refuse to save over it, and the
    damaged bytes are preserved beside it as `<name>.corrupt` — once, never overwritten, so the
    first (and most recoverable) copy survives even if the situation repeats.
    """
    if not os.path.exists(path):
        return (json.loads(json.dumps(default)), True)
    try:
        with open(path, encoding="utf-8") as f:
            return (json.load(f), True)
    except Exception as e:
        name = label or os.path.basename(path)
        keep = path + ".corrupt"
        kept = ""
        try:
            if not os.path.exists(keep):
                # Copied, not moved: leaving the original in place means a later run that CAN
                # read it (a transient lock, a partial flush that has since completed) still
                # finds it, and nothing has been taken away on a guess.
                with open(path, "rb") as _src, open(keep, "wb") as _dst:
                    _dst.write(_src.read())
                kept = f" A copy of the damaged file is at {os.path.basename(keep)}."
        except OSError:
            pass
        print(f"  ⚠️  {name} exists but could not be read ({e}). Using an empty default for now "
              f"and REFUSING to save over it, so what is on disk is not replaced by nothing."
              f"{kept}")
        return (json.loads(json.dumps(default)), False)


def atomic_write_json(path, data, *, indent=2, ensure_ascii=False, attempts=10, delay=0.5,
                      separators=None, default=None):
    """Write JSON so an interruption can NEVER leave a half-written file behind.

    THE FAILURE THIS PREVENTS. Four of this app's most expensive files were written with a
    plain truncating `open(path, "w")` — the per-environment catalogs and the master catalog
    (rewritten once per model during a scan, so multi-megabyte files sat truncated hundreds
    of times per scan), the learned field limits, and the window prefs. Anything that
    interrupts the process mid-write — Cancel, the app closing, the machine sleeping, a power
    cut — leaves the file truncated. Worse, every reader of those files swallows the parse
    error and degrades to an EMPTY catalog or an empty constraint set, so the damage presents
    as "the app has forgotten everything it learned" rather than as a corrupt file. There is
    no backup.

    Write-then-rename means the real path only ever holds a complete file: either the old one
    or the new one. os.replace is atomic on Windows when both are on the same drive, which
    they are — the temp file is deliberately created in the SAME directory, not %TEMP%.

    The PermissionError retry is for Windows file locks, not for corruption: the dashboard
    polls these files over HTTP, so a save can collide with a read handle. Retrying is what
    the catalog writer already did and it stays.

    Returns the os.stat_result of the file it wrote (truthy) on success - taken on the temp file
    before the rename, which keeps the file's timestamps, so a caller that caches what it just
    wrote can key the cache on the stat the next reader will see (B34, 2026-09-10). Raises the
    last PermissionError if the file stayed locked, so a caller can report a skipped save rather
    than believing one happened.
    """
    payload = json.dumps(data, indent=indent, ensure_ascii=ensure_ascii,
                          separators=separators, default=default)
    dir_name = os.path.dirname(os.path.abspath(path)) or "."
    last_lock_error = None
    for _ in range(max(1, attempts)):
        fd, tmp = tempfile.mkstemp(dir=dir_name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            written = os.stat(tmp)
            os.replace(tmp, path)
            return written
        except PermissionError as e:
            last_lock_error = e
            try:
                os.unlink(tmp)
            except OSError:
                pass
            time.sleep(delay)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    if last_lock_error is not None:
        raise last_lock_error
    return False

# Honours OTOY_BASE_DIR for the same reason server.py does: a smoke test starts a real
# server against copies of the data, and an override that only half the modules obey is
# not a sandbox — the untouched half keeps reading and writing the live files.
BASE_DIR = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))
# THE ARTIFACTS ROOT — run videos, bug clips, the ledger's logs and the rolling submit and watcher
# diagnostics — named once, so the engine that writes there and the server that lists it agree
# on where it is, under the override as well as beside the module. Three modules each spelled it
# out for themselves before (B48), and two more wrote their diagnostics into the program folder.
ARTIFACTS_DIR = os.path.join(BASE_DIR, "test-results")
ENVIRONMENTS_FILE = os.path.join(BASE_DIR, "environments.json")
UI_PREFS_FILE = os.path.join(BASE_DIR, "ui_prefs.json")


# ── ONE PREFERENCE AT A TIME ────────────────────────────────────────────────────────────────
# These three lived in otoy_automation.py, which is not the module whose job this is: this one
# already declares UI_PREFS_FILE above and reads the file in half a dozen places. The engine
# had grown its own private copies of read/merge/write against a file it does not own.
#
# READ-MERGE-ATOMIC-WRITE, all three, because server.py owns this file and writes it too. A
# plain rewrite from here would drop whatever the dashboard saved in the meantime — the theme,
# the active environment, the output view.


def get_ui_pref(key, default=False):
    """Read one preference saved from the dashboard's ui_prefs.json.

    A missing file, unreadable JSON, or absent key all yield `default`: a preference we cannot
    read must never be able to fail a run.
    """
    try:
        # torn-read-ok: this only ever RETURNS the default — it writes nothing, so a half-written
        # file costs one preference reading as unset and can destroy nothing.
        with open(UI_PREFS_FILE, encoding="utf-8") as f:
            return json.load(f).get(key, default)
    except Exception:
        return default


def set_ui_pref(key, value):
    """Write one preference, leaving every other key alone."""
    try:
        try:
            with open(UI_PREFS_FILE, encoding="utf-8") as f:
                prefs = json.load(f)
        except FileNotFoundError:
            # torn-read-ok: a file that does not exist yet is not a torn one, and starting from
            # {} is the only way the first preference can ever be written. Every OTHER failure
            # to read — including a half-written file — falls to the outer except and writes
            # nothing at all.
            prefs = {}
        if not isinstance(prefs, dict):
            return
        prefs[key] = value
        _write_prefs(prefs)
    except Exception:
        pass


def clear_ui_pref(key):
    """Remove one preference, leaving every other key alone. Silently does nothing on any
    error — failing to tidy up a flag must never fail a finished run."""
    try:
        with open(UI_PREFS_FILE, encoding="utf-8") as f:
            prefs = json.load(f)
        if key not in prefs:
            return
        prefs.pop(key, None)
        _write_prefs(prefs)
    except Exception:
        # torn-read-ok: every write sits INSIDE this try and after the read, so a file that
        # will not parse skips them all. The read-merge-write shape is what makes this safe —
        # nothing here writes a value the read did not produce.
        pass


def _write_prefs(prefs):
    """The write half both setters share, through a temp file so no reader sees a partial."""
    tmp = UI_PREFS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(prefs, f, indent=2)
    os.replace(tmp, UI_PREFS_FILE)

# credentials.json holds the dev HTTP Basic Auth login. In a PACKAGED install it
# MUST outlive an uninstall/reinstall: the uninstaller wipes the whole install
# folder, so a credentials.json kept beside the exe was destroyed on every
# reinstall — forcing the login to be re-entered on literally every run after a
# reinstall. So for packaged builds it lives in a stable per-user config dir
# OUTSIDE the install folder (%LOCALAPPDATA%\OTOY Automation\), which uninstall
# never touches — set the dev login once and it persists across every future
# reinstall. A dev checkout (no bundled browsers/ dir) keeps it beside the code
# as before, so the repo's existing credentials.json keeps working unchanged.
_IS_PACKAGED = os.path.exists(os.path.join(BASE_DIR, "browsers"))
if _IS_PACKAGED and os.environ.get("LOCALAPPDATA"):
    CONFIG_DIR = os.path.join(os.environ["LOCALAPPDATA"], "OTOY Automation")
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
    except OSError:
        CONFIG_DIR = BASE_DIR
else:
    CONFIG_DIR = BASE_DIR
CREDENTIALS_FILE = os.path.join(CONFIG_DIR, "credentials.json")

# The single source of truth for every model ever discovered on ANY
# environment — a FIXED path, independent of which environment is active or
# flagged "is_master" (that flag now only gates permission to run the
# Dev-only nuclear full-rescan; it no longer means "this environment's own
# file doubles as the master"). See master_models_file_path() below.
MASTER_MODELS_FILE = "models_discovered.json"

# Keys, in display order — the frontend's 3-button selector follows this order.
ENVIRONMENT_KEYS = ["dev", "betaprod", "prod"]

DEFAULT_ENVIRONMENTS = {
    "dev": {
        "label": "Development",
        "base_url": "https://dev.example.com",
        "models_file": "models_discovered_dev.json",
        "hints_file": "model_hints.json",
        "costs_file": "model_costs.json",
        "needs_basic_auth": True,
        "is_master": True,
    },
    "betaprod": {
        "label": "Beta-Prod",
        "base_url": "https://betaprod.example.com",
        "models_file": "models_discovered_betaprod.json",
        "hints_file": "model_hints_betaprod.json",
        "costs_file": "model_costs_betaprod.json",
        "needs_basic_auth": False,
        "is_master": False,
    },
    "prod": {
        "label": "Production",
        "base_url": "https://sandbox.example.com",
        "models_file": "models_discovered_prod.json",
        "hints_file": "model_hints_prod.json",
        "costs_file": "model_costs_prod.json",
        "needs_basic_auth": False,
        "is_master": False,
    },
}


def load_environments():
    """Load environments.json, creating it with the defaults above if missing.
    Backfills any keys a hand-edited file is missing (e.g. someone only kept
    'base_url' and deleted the rest) so a partial manual edit can't crash
    anything downstream."""
    if not os.path.exists(ENVIRONMENTS_FILE):
        save_environments(DEFAULT_ENVIRONMENTS)
        return json.loads(json.dumps(DEFAULT_ENVIRONMENTS))
    try:
        with open(ENVIRONMENTS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        for key, defaults in DEFAULT_ENVIRONMENTS.items():
            merged = dict(defaults)
            merged.update(data.get(key) or {})
            data[key] = merged
        return data
    except Exception:
        return json.loads(json.dumps(DEFAULT_ENVIRONMENTS))



def write_machine_json(path, data, **kw):
    """Write a file that only code ever reads — no indentation, no padding.

    WHICH FILES THESE ARE, and it is a short list on purpose: the model catalogue, the run log
    and, since 2026-09-10 (B33), the per-model cost cache. All are generated, all are rewritten
    constantly, and none is ever opened by a person. Everything else this module writes — environments.json, ui_prefs.json,
    schedules.json, credentials.json — stays indented, because those ARE read and edited by
    hand, and environments.json exists in that shape specifically so it can be.

    Measured on the real catalogue: 88.5ms and 5.44MB at indent=2, against 17.5ms and 3.42MB
    compact. Eighty per cent faster to write and a third smaller to read — and the catalogue is
    rewritten on every queue change, so that cost lands on a card click.

    A NAMED FUNCTION rather than passing indent=None at each site, because "which files may be
    compact" is a judgement about the file, not about the call. Spelled out per call site it
    would drift the first time someone copied a line.
    """
    kw.setdefault("indent", None)
    kw.setdefault("separators", (",", ":"))
    return atomic_write_json(path, data, **kw)

def _atomic_write_json(path, data):
    """Durably write JSON so a reader — or a concurrent writer in another process —
    can never observe a torn/partial file. A partial ui_prefs.json made
    get_active_environment_key() fall back and silently reset the active
    environment to 'dev'; a partial environments.json would lose the saved base
    URLs the same way.

    Delegates to atomic_write_json above rather than repeating it. It used to be a
    near-copy that skipped the fsync and the Windows-lock retry, which meant these
    two files — the ones that decide which site the app talks to — had the WEAKEST
    guarantees of the three writers in the app, not the strongest."""
    atomic_write_json(path, data)


def save_environments(envs):
    _atomic_write_json(ENVIRONMENTS_FILE, envs)


def set_environment_url(env_key, new_url):
    """Update just one environment's base_url (the 'Edit URL' control) and
    persist it. Raises ValueError for an unknown key or an obviously-invalid
    URL — the caller is expected to surface that as a user-facing error."""
    if env_key not in ENVIRONMENT_KEYS:
        raise ValueError(f"Unknown environment '{env_key}'")
    new_url = (new_url or "").strip().rstrip("/")
    if not (new_url.startswith("https://") or new_url.startswith("http://")):
        raise ValueError("URL must start with http:// or https://")
    envs = load_environments()
    envs[env_key]["base_url"] = new_url
    save_environments(envs)
    return envs[env_key]


# How long the active-environment answer may be reused when the file looks unchanged. Short
# enough that a switch is seen effectively at once, long enough to collapse the interface's
# continuous polling into one read.
_MEMO_MAX_AGE_S = 0.5
# A file whose modification time is older than this is SETTLED: no write that has not happened
# yet can share its clock tick, so its (mtime, size) stamp identifies it completely and the
# ceiling above is not consulted (B31, 2026-09-10). One second is ~60 Windows clock ticks.
_FRESH_FILE_NS = 1_000_000_000


def etag_for_stat(st):
    """The one HTTP tag format for a per-environment file: environment, modification time, size.

    Shared by server._file_etag (the cheap 304 check) and server_routes_models._catalog_for_ui
    (which stats the catalogue once for its cache and hands the tag back WITH the body), so a
    body and the tag sent with it can never come from two different stats (A23, 2026-09-10)."""
    return f'"{get_active_environment_key()}-{st.st_mtime_ns}-{st.st_size}"'


def get_active_environment_key():
    """Read the currently-selected environment key from ui_prefs.json.
    Defaults to 'dev' — so an existing single-environment setup (or a fresh
    install that's never touched this feature) behaves exactly as it always
    has, with zero migration needed.

    A CHILD PROCESS TOLD ITS ENVIRONMENT EXPLICITLY WINS OVER THE FILE.

    ui_prefs.json is shared mutable state that anything can rewrite mid-run, and a
    scheduled run's phases are separate processes started minutes apart. The edit round
    was launched after the app's startup had reset the file to home, so it read Beta-Prod
    and ran a whole verification phase there — against a paid account — when the schedule
    said Development. Reading a global at the moment you happen to start is not a safe way
    for a child to learn something its parent already knew, so the parent now states it in
    the child's own environment where nothing else can touch it.
    """
    forced = os.environ.get("OTOY_ACTIVE_ENV")
    if forced and forced in ENVIRONMENT_KEYS:
        return forced

    # CACHED AGAINST THE FILE'S OWN MTIME, because this sits on a hot path and does not look
    # like it. The server builds its 304 ETag out of the active environment, so every
    # conditional request — and the interface polls several endpoints continuously — opened
    # and JSON-parsed ui_prefs.json. The whole point of a 304 is to be cheaper than sending
    # the body, and this made the cheap answer do file I/O the expensive one also did.
    #
    # An os.stat instead of an open-and-parse. Invalidating on mtime rather than on a timer
    # keeps a switch instant: set_active_environment_key rewrites the file, so the next read
    # sees a different mtime and re-parses. Nothing is stale for longer than it takes to
    # write the file.
    #
    # On the FUNCTION rather than in a module global: this is a memo of a value, not state
    # anyone should reach for, and tests/test_binding_cohesion.py counts this project's
    # globals for good reasons.
    # MTIME ALONE IS NOT A FINGERPRINT, and st_mtime_ns reads as though it were. Windows
    # updates a file's timestamp on the system clock tick — about 15ms by default — so two
    # writes inside one tick are indistinguishable, and the memo hands back the value from
    # BEFORE the second one. That is exactly the staleness this cache's own comment says it
    # does not have ("nothing is stale for longer than it takes to write the file"), and it is
    # not a cosmetic error: this function decides which account a run spends credits on. The
    # commit gate caught it as an intermittent failure of the suite that switches environments
    # and switches straight back — which is the shape of the bug, not a flaky test.
    #
    # The size joins the stamp because a switch almost always changes the file's length, and a
    # short ceiling covers the case where it does not. Half a second still collapses the
    # hundreds of reads a second the interface's polling produces, which is the whole reason
    # this memo exists.
    #
    # THE CEILING APPLIES ONLY WHILE THE FILE IS FRESH (B31, 2026-09-10). Every poller in the
    # interface is two seconds or more apart, so a ceiling of half a second meant the stamp
    # never got to answer: every poll re-parsed the file, about once a second for the life of
    # the app. But the case the ceiling guards - two writes inside one clock tick, same size -
    # is only possible while the file's own timestamp is within a tick of now. A file written
    # more than a second ago cannot share its tick with any write that has not happened yet,
    # so for it the (mtime, size) stamp is a complete fingerprint and the ceiling is not
    # consulted. A switch is still seen at once: the write moves the mtime.
    try:
        _st = os.stat(UI_PREFS_FILE)
        stamp = (_st.st_mtime_ns, _st.st_size)
    except OSError:
        stamp = None
    _now = time.monotonic()
    memo = getattr(get_active_environment_key, "_memo", None)
    _settled = stamp is not None and time.time_ns() - stamp[0] > _FRESH_FILE_NS
    if (memo is not None and stamp is not None and memo[0] == stamp
            and (_settled or _now - memo[2] < _MEMO_MAX_AGE_S)):
        return memo[1]
    key = "dev"
    try:
        with open(UI_PREFS_FILE, encoding="utf-8") as f:
            prefs = json.load(f)
        key = prefs.get("activeEnvironment", "dev")
    except Exception:
        # torn-read-ok: reads only, never writes, and falls back to Development — the one
        # environment with unlimited credits. Every writer of this file goes through
        # set_active_environment_key, which uses read_json and declines when it cannot read.
        pass
    key = key if key in ENVIRONMENT_KEYS else "dev"
    if stamp is not None:
        get_active_environment_key._memo = (stamp, key, _now)
    return key


def set_active_environment_key(env_key, remember=True):
    """Point the app at an environment.

    `remember=True` also records it as HOME — the environment the user chose and expects
    to find when they next open the app. `remember=False` is a temporary borrow: a
    scheduled run switching to its target and back.

    The distinction exists because there was only one value before, so a scheduled run
    that was killed mid-flight left whatever it had borrowed as the thing the app opened
    into. The user would sit down to Production because a run had died there overnight.
    Home is only ever written by a deliberate choice, so the app can always get back to
    it — see get_home_environment_key, which startup reconciles against.
    """
    if env_key not in ENVIRONMENT_KEYS:
        raise ValueError(f"Unknown environment '{env_key}'")
    # An unreadable prefs file must not be replaced by one holding only the key we came to set.
    # Theme, window bounds, the edit-verification switch and every other preference live here.
    prefs, _prefs_safe = read_json(UI_PREFS_FILE, {}, label="ui_prefs.json")
    if not isinstance(prefs, dict):
        prefs, _prefs_safe = {}, False
    if not _prefs_safe:
        print("  ui_prefs: NOT saving the environment switch — the file could not be read, and "
              "writing it now would drop every other preference in it.")
        return
    prefs["activeEnvironment"] = env_key
    if remember:
        prefs["homeEnvironment"] = env_key
        # A deliberate choice ends any borrow — the user is now driving.
        prefs.pop("borrowPid", None)
    else:
        # STAMP WHO IS BORROWING, so a live borrow can be told from a dead run's leftover.
        #
        # Startup used to reconcile to home whenever active != home, on the assumption that
        # a server only starts when nothing is running. That is false for the case this
        # feature exists for: a closed-app scheduled run switches environment and THEN
        # launches the app, so startup reverted the borrow and the window showed the old
        # environment while the run was demonstrably running in the new one.
        #
        # With the borrower's pid recorded, startup can ask the only question that matters
        # — is that process still alive? Alive means the borrow is real and must stay
        # visible; gone means the run died without restoring and home is correct.
        prefs["borrowPid"] = os.getpid()
    _atomic_write_json(UI_PREFS_FILE, prefs)


def clear_environment_borrow():
    """Forget any recorded borrow (the run restored, or its owner is gone)."""
    try:
        with open(UI_PREFS_FILE, encoding="utf-8") as f:
            prefs = json.load(f)
        if isinstance(prefs, dict) and "borrowPid" in prefs:
            prefs.pop("borrowPid", None)
            _atomic_write_json(UI_PREFS_FILE, prefs)
    except Exception:
        # torn-read-ok: the write is INSIDE the try and after the read, so a file that will
        # not parse skips the write entirely. Nothing is saved over anything.
        pass


def borrow_is_live():
    """True while the process that borrowed the current environment is still running.

    No pid recorded → no borrow → False. A pid that no longer exists → the run died
    before restoring → False, so the caller reconciles to home as before.
    """
    try:
        with open(UI_PREFS_FILE, encoding="utf-8") as f:
            prefs = json.load(f)
        pid = (prefs or {}).get("borrowPid")
        if not isinstance(pid, int):
            return False
    except Exception:
        return False
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return str(pid) in (out.stdout or "")
    except Exception:
        # Can't tell → assume the borrow is live. Showing the borrowed environment for one
        # extra launch is harmless; stomping a running run's environment is not.
        return True


def get_home_environment_key():
    """The environment the USER last chose — never what a scheduled run borrowed.

    Falls back to the active one when it has never been recorded, so an existing install
    upgrades silently instead of jumping somewhere unexpected on first launch.
    """
    try:
        with open(UI_PREFS_FILE, encoding="utf-8") as f:
            prefs = json.load(f)
        key = prefs.get("homeEnvironment")
        if key in ENVIRONMENT_KEYS:
            return key
    except Exception:
        # torn-read-ok: reads only, never writes. Falls through to the active environment,
        # which is itself guarded above.
        pass
    return get_active_environment_key()


def get_active_environment():
    """Full config dict for the currently-active environment."""
    envs = load_environments()
    return envs[get_active_environment_key()]


def get_environment(env_key):
    return load_environments()[env_key]


def get_http_credentials(env_key=None):
    """HTTP Basic Auth creds for the given environment (default: the active
    one). Returns None whenever the environment doesn't need basic auth at
    all (betaprod/prod, per design) — credentials.json's existing flat shape
    is read as-is and otherwise left untouched."""
    env_key = env_key or get_active_environment_key()
    env = get_environment(env_key)
    if not env.get("needs_basic_auth"):
        return None
    if not os.path.exists(CREDENTIALS_FILE):
        return None
    try:
        with open(CREDENTIALS_FILE, encoding="utf-8") as f:
            c = json.load(f)
    except Exception:
        return None
    user = c.get("basic_auth_username", "")
    pwd = c.get("basic_auth_password", "")
    if user in (None, "", "YOUR_USERNAME_HERE"):
        return None
    return {"username": user, "password": pwd}


def save_http_credentials(username, password):
    """Persist HTTP Basic Auth creds to credentials.json (the flat shape the
    rest of the app already reads). Entered once in the app UI, per user — this
    is what makes a fresh packaged install behave like a dev checkout that
    already has credentials.json: the automation feeds these to the browser
    context up front, so dev's native sign-in dialog never appears again.
    NEVER bundled/shared — each user's credentials.json stays local."""
    # Overwrites an unreadable file rather than refusing, unlike every other saver here, and
    # that is the right call for this one file: the two keys set below are the only keys any
    # reader in the app ever asks for, so a complete rewrite loses nothing recoverable — and
    # this runs because a person is sitting there typing their login in, which is exactly the
    # moment to repair a broken credentials file rather than block on it. read_json still
    # keeps a copy of the damaged bytes beside it in case something hand-written was in there.
    data, _safe = read_json(CREDENTIALS_FILE, {}, label="credentials.json")
    if not isinstance(data, dict):
        data = {}
    data["basic_auth_username"] = username or ""
    data["basic_auth_password"] = password or ""
    # Atomic: a truncated credentials file reads as {} and the app then cannot sign in,
    # with nothing saying why.
    atomic_write_json(CREDENTIALS_FILE, data, ensure_ascii=True)


def credentials_present():
    """True if credentials.json has a usable basic-auth username filled in —
    lets the UI show 'saved' vs 'set login' without exposing the password."""
    if not os.path.exists(CREDENTIALS_FILE):
        return False
    try:
        with open(CREDENTIALS_FILE, encoding="utf-8") as f:
            c = json.load(f)
    except Exception:
        return False
    u = c.get("basic_auth_username", "")
    return bool(u) and u != "YOUR_USERNAME_HERE"


def models_file_path(env_key=None):
    env_key = env_key or get_active_environment_key()
    return os.path.join(BASE_DIR, get_environment(env_key)["models_file"])


def hints_file_path(env_key=None):
    env_key = env_key or get_active_environment_key()
    return os.path.join(BASE_DIR, get_environment(env_key)["hints_file"])


def costs_file_path(env_key=None):
    """Per-environment model-cost cache path (model_costs.json for dev,
    model_costs_betaprod.json / model_costs_prod.json for the others) — mirrors
    hints_file_path(). Dev/Beta-Prod/Production can be separate accounts with
    independent credit pools and different per-model prices, so costs must
    never be shared across environments (see project_otoy_feature_backlog
    memory for the incident this fixes)."""
    env_key = env_key or get_active_environment_key()
    return os.path.join(BASE_DIR, get_environment(env_key)["costs_file"])


def base_url(env_key=None):
    env_key = env_key or get_active_environment_key()
    return get_environment(env_key)["base_url"]


def is_master(env_key=None):
    """Whether env_key (default: active) is Dev — the only environment
    allowed to trigger the nuclear full-rescan ('Update All Models'). This is
    now a PERMISSION check only; it no longer means "this environment's own
    file IS the master" (see master_models_file_path — that's a fixed,
    separate path for every environment, Dev included)."""
    env_key = env_key or get_active_environment_key()
    return bool(get_environment(env_key).get("is_master"))


def master_models_file_path():
    """The single master catalog — every model ever discovered on any
    environment. A fixed path, independent of which environment is active."""
    return os.path.join(BASE_DIR, MASTER_MODELS_FILE)
