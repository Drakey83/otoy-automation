"""Shared rig for running the REAL edit-verification round in a test.

WHY. The bug that started this whole effort shipped with a green suite: the Edit Verification
round is a separate program, nothing in the suite ever executed it, and the regression test
written for it only checked that a line of code sat in the right part of the file — it would
still have passed with the bug fully reachable.

WHAT THIS MAKES POSSIBLE. main_edit_test resolves `async_playwright` through its own module
namespace at call time, so rebinding that one name runs the REAL function — all of it — against
a fake browser factory. No website, no login, no credits, no window, in under a second.

WHAT IT DOES NOT COVER, and this must be said out loud so a green suite is never over-read: the
thousands of lines of form-filling, uploading and confirmation behind run_edit_test are NOT
exercised. What is proven here is that the process always speaks, that its retry arithmetic
terminates, and that its finishing order holds.

THREE GUARDS, each because the design review found a way the tests would otherwise pass while
proving nothing:

  1. FAKE BOTH CLOCKS, TOGETHER. There are unconditional `await asyncio.sleep(...)` calls and
     wall-clock deadlines inside the round. Faking only one leaves a multi-second floor on every
     case; faking sleep but not time.time() turns the drain wait into a real forty-minute spin.
     Both are module-level names in otoy_automation, so both are rebound — on ITS namespace, not
     on the real modules, so nothing else in the process is affected.

  2. A CRASHED HARNESS LOOKS LIKE A SUCCESSFUL REPORT. The round calls asyncio.create_task on
     its watchers outside any try. Stub one as a plain lambda and you get "a coroutine was
     expected", which propagates out and reaches the reporting finally — so a case asserting "it
     reported" passes with nothing under test having run. The proxy therefore keeps create_task
     REAL, and every case must also assert a positive count.

  3. REDIRECTION MUST BE PROVEN, NOT ASSUMED. tripwire() writes through each redirected path and
     checks the bytes land in the temp directory. A renamed constant would otherwise silently
     leave a suite writing to the real run log, prefs and stop flag — and the stop flag is
     actively dangerous: the round DELETES it on entry, which would cancel a stop the user had
     just requested on a live run.
"""
import json
import os
import sys

# ── Environment, before the app is imported ────────────────────────────────────────────────
# run_all.py sets the first two for its CHILDREN; a suite run by hand has no such protection,
# and these two are the difference between a test and a message in the team's Slack channel.
os.environ["OTOY_NO_SLACK"] = "1"
os.environ["OTOY_NO_TASK_SYNC"] = "1"
# If this is set, _post_slack_report_for_manual_run returns immediately and every reporting
# assertion below becomes a silent no-op that passes.
os.environ.pop("OTOY_SCHEDULED_RUN", None)
# A deterministic environment label in the report, without reading the real prefs.
os.environ.setdefault("OTOY_ACTIVE_ENV", "dev")

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
if BASE not in sys.path:
    sys.path.insert(0, BASE)

# Deliberately NOT sys.argv.append("--no-browser"): only server.py reads that flag, and adding
# it here just invites the habit of importing server into suites that do not need it.


class Clock:
    """A virtual clock. Only sleeping moves it, so a forty-minute deadline costs no real time.

    Rebound onto otoy_automation's own `time` and `asyncio` names, never onto the real modules.
    Everything except time()/sleep() delegates to the genuine article — including create_task,
    because faking that is how a harness crash gets mistaken for a working report.
    """

    def __init__(self, start=1_700_000_000.0):
        self.t = start
        self.slept = []          # every sleep, so a case can assert it did not spin
        self.real_time = None
        self.real_asyncio = None

    # -- the two faked primitives ----------------------------------------------------------
    def time(self):
        return self.t

    async def sleep(self, seconds, *a, **k):
        try:
            s = float(seconds)
        except (TypeError, ValueError):
            s = 0.0
        self.slept.append(s)
        self.t += s
        # Yield to the loop so other tasks still interleave — a sleep that never awaits
        # anything would deadlock code that expects to be descheduled here.
        await self.real_asyncio.sleep(0)

    # -- installation ----------------------------------------------------------------------
    def install(self, oa):
        import asyncio as _real_asyncio
        import time as _real_time
        self.real_asyncio = _real_asyncio
        self.real_time = _real_time
        clock = self

        class _TimeProxy:
            def __getattr__(self, name):
                return getattr(_real_time, name)

            def time(self):
                return clock.t

            def monotonic(self):
                return clock.t

            def sleep(self, seconds):        # blocking sleeps must not block either
                clock.t += float(seconds or 0)

        class _AsyncioProxy:
            def __getattr__(self, name):
                return getattr(_real_asyncio, name)

            async def sleep(self, seconds, *a, **k):
                await clock.sleep(seconds, *a, **k)

        # ON EVERY MODULE THE ROUND SLEEPS IN, WHICH IS NOW TWO. The edit round moved into
        # oa_edit_round.py on 13 August and imports `time` and `asyncio` itself — deliberately, so
        # its code reads `time.time()` rather than reaching through the engine for the standard
        # library. The consequence for this harness is that binding a fake clock onto the engine
        # alone stopped reaching the sleeps that matter: the round ran at real speed, its waits
        # returned instantly because nothing was actually being awaited on the virtual clock, and
        # the suite reported "0 sleeps totalling 0 virtual seconds" — a round that never waited.
        #
        # Every module that sleeps gets the same two proxy objects, so the clock they share is one
        # clock. Missing one is not a wrong number; it is a forty-minute deadline in real time.
        self._targets = [oa]
        try:
            import oa_edit_round as _round
            self._targets.append(_round)
        except ImportError:
            pass          # not split in this checkout — the engine still owns the round
        self._saved = [(m, m.time, m.asyncio) for m in self._targets]
        _t, _a = _TimeProxy(), _AsyncioProxy()
        for m in self._targets:
            m.time = _t
            m.asyncio = _a
        return self

    def restore(self, oa):
        for _m, _time, _async in self._saved:
            _m.time, _m.asyncio = _time, _async


def isolate(oa, tmpdir):
    """Point every path the round writes to at `tmpdir`. Returns a restore callable.

    The list is explicit rather than clever: each entry is a file the round genuinely writes,
    and one of them — the stop flag — is deleted on entry, so leaving it pointed at the real
    one would cancel a stop the user had just requested.
    """
    saved = {}
    redirect = {
        "DASHBOARD_LOG_FILE": "run_log.json",
        # The preference helpers live in environment_config and read ITS constant; the engine's
        # own alias of it (_UI_PREFS_FILE) was read by nothing and is gone (E16, 2026-09-11) -
        # redirecting it was exactly the trap described below, one module further out.
        "UI_PREFS_FILE": "ui_prefs.json",
        "HINTS_FILE": "model_hints.json",
        "PENDING_CONFIRMATIONS_FILE": "pending_confirmations.json",
        "DELAYED_FAILURES_FILE": "delayed_failures.json",
        "EDIT_TEST_QUEUE_FILE": "edit_test_queue.json",
        "_STOP_FLAG": "stop_automation.flag",
        "_VIDEO_DIR": "videos",
        "_ARTIFACTS_DIR": "artifacts",
        # AND THE BROWSER PROFILE, which was the one thing here that stayed real.
        #
        # The round waits for that profile to be free before it launches, and left pointing at
        # the live one it waits on a profile the rest of the machine is using. In a full sweep
        # on 19 August something else held it: this suite hung for its whole 180-second
        # timeout and was reported as a failure, while passing perfectly on its own. A suite
        # that only passes when nothing else is running is one everybody learns to ignore, and
        # the next real failure hides behind it.
        #
        # Nothing holds a directory that has just been created, so the wait returns at once.
        "_PROFILE_DIR": "browser_profile",
    }
    # REDIRECT ON EVERY MODULE THAT HOLDS THE NAME, not just the engine.
    #
    # As the engine was split, these constants moved out to the modules that use them — the run
    # log to oa_dashboard, the hints file to oa_learning — and the engine merely re-exports
    # them. Setting the attribute on the engine alone then changes a name NOTHING reads: the
    # real writer resolves it in its own module and carries on writing to the real file, while
    # the test reads the temp one and sees a log frozen at whatever it was.
    #
    # That is not hypothetical. It is exactly how this suite started reporting a round stuck at
    # "draining" that had in fact completed — the completion was written to the real run_log,
    # and the assertion was reading an empty temp copy. Same trap the binding gate exists for,
    # in the one file the gate does not scan.
    import sys as _sys
    # environment_config is in this list for the same reason oa_* are: it OWNS ui_prefs.json
    # and credentials, so a path left real there is a test writing the live files.
    engine_mods = [m for name, m in list(_sys.modules.items())
                   if m is not None and (name in ("otoy_automation", "environment_config")
                                         or name.startswith("oa_"))]
    for attr, leaf in redirect.items():
        target = os.path.join(tmpdir, leaf)
        for mod in engine_mods:
            if hasattr(mod, attr):
                saved.setdefault((mod.__name__, attr), getattr(mod, attr))
                setattr(mod, attr, target)

    # Flags that must NOT exist: their absence is what skips the 180-second wait for the main
    # run's browser and the tray/CDP branches, none of which a test can satisfy.
    for attr in ("TRAY_MINIMIZE_FLAG", "MAIN_BROWSER_FLAG"):
        target = os.path.join(tmpdir, f"absent_{attr.lower()}")
        for mod in engine_mods:
            if hasattr(mod, attr):
                saved.setdefault((mod.__name__, attr), getattr(mod, attr))
                setattr(mod, attr, target)

    # Every module that derived its own BASE_URL — several do, because importing it from the
    # engine would be the cycle the gate refuses.
    for mod in engine_mods:
        if hasattr(mod, "BASE_URL"):
            saved.setdefault((mod.__name__, "BASE_URL"), mod.BASE_URL)
            mod.BASE_URL = "http://127.0.0.1:9/never-reached"   # port 9 = discard

    # REDIRECTED ON oa_ledger, NOT ON oa. The ledger's writer moved into its own leaf module
    # so the window/tray code could append to it without importing the engine; setting
    # oa._ledger_path after that still SUCCEEDS and does nothing — _ledger resolves the name in
    # its own module and goes on appending to the real forensic ledger. Which is the point of
    # that file: it is the permanent record used to prove a double charge days later, and every
    # suite here was polluting it while every assertion stayed green.
    import oa_ledger as _oal
    _saved_ledger_path = _oal._ledger_path
    _oal._ledger_path = lambda: os.path.join(tmpdir, "submissions.jsonl")

    def restore():
        import sys as _s
        for (mod_name, attr), value in saved.items():
            mod = _s.modules.get(mod_name)
            if mod is not None:
                setattr(mod, attr, value)
        _oal._ledger_path = _saved_ledger_path
    return restore


def tripwire(oa, tmpdir):
    """Prove the redirection took. Returns a list of problems; empty means safe to proceed.

    A renamed constant would otherwise leave a suite quietly writing to the REAL run log and
    prefs while every assertion still passed.
    """
    problems = []
    for attr in ("DASHBOARD_LOG_FILE", "PENDING_CONFIRMATIONS_FILE",
                 "DELAYED_FAILURES_FILE", "EDIT_TEST_QUEUE_FILE", "_STOP_FLAG"):
        path = getattr(oa, attr, None)
        if not isinstance(path, str) or os.path.abspath(tmpdir) not in os.path.abspath(path):
            problems.append(f"{attr} is not inside the temp directory ({path})")
    # And a real write, through the app's own writer, must land there.
    try:
        oa.save_pending_confirmations([{"name": "tripwire", "phase": "edit"}])
        landed = os.path.exists(oa.PENDING_CONFIRMATIONS_FILE)
        if not landed:
            problems.append("save_pending_confirmations did not write to the temp path")
        oa.save_pending_confirmations([])
    except Exception as e:
        problems.append(f"save_pending_confirmations raised ({e})")

    # THE LEDGER, checked THROUGH ITS OWN WRITER rather than by reading a path.
    #
    # This is the check that was missing, and its absence let the exact bug it exists to catch
    # go live: the redirect was being applied to the engine's module while the writer had moved
    # to oa_ledger, so it was inert and every suite appended to the real forensic ledger. A
    # path comparison would not have caught it either — oa._ledger_path looked correctly
    # redirected. Only calling the writer and seeing where the bytes land can tell.
    try:
        import oa_ledger as _oal
        oa._ledger("tripwire", model="tripwire")
        _landed = _oal._ledger_path()
        if not isinstance(_landed, str) or os.path.abspath(tmpdir) not in os.path.abspath(_landed):
            problems.append(f"the ledger writer is not redirected — it is writing to {_landed}")
        elif not os.path.exists(_landed):
            problems.append("_ledger wrote nothing to the temp ledger")
    except Exception as e:
        problems.append(f"_ledger raised ({e})")
    return problems


def seed_run_log(oa, models, phase="draining", statuses=None):
    """A run log shaped like one a finished main run leaves behind."""
    statuses = statuses or {}
    results = {m: {"status": statuses.get(m, "success"), "error": None, "duration": 1.0}
               for m in models}
    payload = {
        "phase": phase,
        "model_list": models,
        "model_types": {m: "T2V" for m in models},
        "results": results,
        "edit_results": {},
        "log": [],
        "start_time": "2026-08-05T00:00:00",
        "credit_balance": 100,
        "credit_balance_start": 200,
    }
    with open(oa.DASHBOARD_LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    return payload


def seed_edit_queue(oa, models):
    """The queue file the round reads, in the OBJECT shape the writers produce."""
    with open(oa.EDIT_TEST_QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump({"models": [{"name": m, "type": "T2V"} for m in models]}, f)


def arm_slack(oa, armed=True, edit_verification=True):
    """Arm the per-run 'Send to Slack' switch, and set the Edit Verification toggle.

    Written straight to the prefs file: the app has _get_ui_pref and _clear_ui_pref but no
    setter — the dashboard is the only thing that writes this key in production. Reading is what
    matters here, and the preference helpers resolve environment_config.UI_PREFS_FILE through
    that module's namespace, so the redirection in isolate() applies.
    """
    prefs = {}
    if os.path.exists(oa._env_cfg.UI_PREFS_FILE):
        try:
            with open(oa._env_cfg.UI_PREFS_FILE, encoding="utf-8") as f:
                prefs = json.load(f)
        except Exception:
            prefs = {}
    prefs["slackReportManualRun"] = bool(armed)
    prefs["editVerificationEnabled"] = bool(edit_verification)
    with open(oa._env_cfg.UI_PREFS_FILE, "w", encoding="utf-8") as f:
        json.dump(prefs, f)


class FakeLaunchAlwaysFails:
    """A browser factory whose launch always raises.

    This is the path B's catch-all reporting was written for and the one no test could reach:
    the round tries six times, gives up, and must still report rather than exiting in silence.
    """

    def __init__(self, exc=None):
        self.attempts = 0
        self.exc = exc or RuntimeError("fake: no browser available")

    def __call__(self):
        return self

    async def __aenter__(self):
        outer = self

        class _Chromium:
            executable_path = os.path.join(BASE, "does-not-exist", "chrome.exe")

            async def launch_persistent_context(self, **kwargs):
                outer.attempts += 1
                raise outer.exc

        class _P:
            chromium = _Chromium()

        return _P()

    async def __aexit__(self, *a):
        return False
