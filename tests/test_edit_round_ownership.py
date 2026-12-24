"""Who starts the edit round, and what counts as "a run is still going".

Three live problems, one root cause: the app had exactly ONE signal for "is anything
happening" — automation_running.flag — and that flag is deleted ON PURPOSE the moment the
last model is submitted, so the dashboard's Running light isn't held hostage by however
long the confirmations take. Everything else read the same flag and therefore believed the
machine was idle for the whole confirmation drain, which routinely runs half an hour.

 1. RELAUNCHING THE APP KILLED A RUN. The desktop shell asks a server it finds on the port
    "is anything in progress?" before deciding whether to replace it. During the drain the
    answer was no, so it ended the process tree of a run that had a browser open and
    generations in flight. The app was never closed; the run just died.

 2. A SCHEDULED RUN'S EDIT ROUND RAN TWICE when the app happened to be open. The page
    launched one at the phase edge and run_scheduled.py launched its own — two browsers on
    one profile, double credits — and the page's copy did not carry the schedule's
    environment, so it could re-run the whole verification pass against a paid account.

 3. A REFRESH LOST THE EDIT ROUND ENTIRELY. The page only launched it on a live
    'draining' -> 'complete' transition it had to be watching at that instant. Reload
    during the drain, or drop the connection for a moment, and the run finished with the
    second half never happening and nothing to say why.

The fix is two things: a separate automation_draining.flag meaning "this process still
owns the browser profile", and moving the edit-round launch off the web page and into the
server, whose lifetime actually matches "the app is open". That last part is also what
makes the user's rule hold without a special case — close the app and the shell ends the
server's tree, so nothing resumes; a scheduled run is untouched because it is not a child
of the server.
"""
import io
import json
import os

# THE SERVER IS SIX MODULES NOW, and this asks about its behaviour rather than about one file —
# so it reads all of them. Naming server.py here meant every extraction reported a regression
# that had not happened: seven suites in one afternoon, on the last cut alone.
from _server_source import server_source
import re
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
os.environ["OTOY_NO_SLACK"] = "1"

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


def strip_comments(text, marker):
    """Source text minus its comment lines — so a test cannot pass by matching the
    comment that explains the thing it is looking for."""
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith(marker))


sys.argv.append("--no-browser")
import server
# server_state is where the redirectable paths live now, and it is the ONLY place:
# more than one module reads them, so rebinding one module's copy would leave the
# others pointed at the real files.
import server_state
# PATCHED ON server_children, NOT ON server. The functions under test call each other
# inside server_children, and a function resolves module globals in ITS OWN module — so
# rebinding server's re-imported copy is a no-op for the code being exercised. server.py
# imports them back for its own use, which is why the wrong spelling still resolves and
# fails as a silent no-op rather than an AttributeError.
import server_children


class FakeProc:
    """A run that has already finished."""
    def __init__(self, pid=4242):
        self.pid = pid
        self.returncode = 0
        self.waited = False

    def wait(self):
        self.waited = True
        return 0


tmp = tempfile.mkdtemp(prefix="otoy_editown_")
_real = (server_state._RUNNING_FLAG, server_state._DRAINING_FLAG, server_state._SCHEDULED_FLAG,
         server_children._spawn_edit_round, server_children._write_edit_queue, server_children._confirmed_success_names)
try:
    server_state._RUNNING_FLAG   = os.path.join(tmp, "automation_running.flag")
    server_state._DRAINING_FLAG  = os.path.join(tmp, "automation_draining.flag")
    server_state._SCHEDULED_FLAG = os.path.join(tmp, "scheduled_run.flag")

    def live(path):
        """A flag with a real live owner — this process."""
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))

    def dead(path):
        """A flag left behind by a process that no longer exists."""
        with open(path, "w", encoding="utf-8") as f:
            f.write("999999")

    def clear():
        for p in (server_state._RUNNING_FLAG, server_state._DRAINING_FLAG, server_state._SCHEDULED_FLAG):
            try: os.remove(p)
            except OSError: pass

    print("1) BEHAVIOUR — 'is a run still going' now includes the confirmation drain")
    clear()
    chk("nothing running -> nothing in the way", server._busy_reason() is None,
        server._busy_reason())
    live(server_state._DRAINING_FLAG)
    chk("a run still confirming blocks a new one", server._busy_reason() is not None)
    chk("and says so in words a person can read",
        "confirming" in (server._busy_reason() or ""), server._busy_reason())
    clear()
    live(server_state._SCHEDULED_FLAG)
    chk("a scheduled run blocks a new one", server._busy_reason() is not None)
    chk("named as a scheduled run, not as a drain",
        "scheduled" in (server._busy_reason() or ""), server._busy_reason())
    clear()
    dead(server_state._DRAINING_FLAG)
    chk("a flag whose process is gone does NOT jam the app",
        server._busy_reason() is None, server._busy_reason())

    print("\n2) BEHAVIOUR — the server starts the edit round, and only when it should")
    launches = []
    server_children._spawn_edit_round = lambda run_env=None: launches.append(run_env) or FakeProc()
    server_children._write_edit_queue = lambda names: [{"name": n} for n in names]
    successes = ["Model A", "Model B"]
    server_children._confirmed_success_names = lambda started_after=None: list(successes)

    # The switch's live value decides, so pin it for these cases rather than depending on
    # whatever the real preferences file happens to say.
    _real_wanted = server_children._edit_round_wanted
    wanted = [True]
    server_children._edit_round_wanted = lambda launch_time_value=True: wanted[0]

    clear()
    server_state._run_cancelled.clear()
    server_children._watch_run_for_edit_round(FakeProc(), {"OTOY_ACTIVE_ENV": "development"})
    chk("a finished run with confirmed successes gets its edit round", len(launches) == 1,
        f"{len(launches)} launch(es)")
    chk("and it inherits the run's own environment",
        launches and launches[0].get("OTOY_ACTIVE_ENV") == "development", launches)
    chk("the running flag is claimed for it", os.path.exists(server_state._RUNNING_FLAG))

    launches.clear(); clear()
    server_state._run_cancelled.set()
    server_children._watch_run_for_edit_round(FakeProc(), {})
    chk("a CANCELLED run gets no edit round", not launches,
        "the stop flag is cleared by the run on its way out, so cancellation has to be "
        "remembered here or a cancelled run silently starts a second half")
    server_state._run_cancelled.clear()

    launches.clear(); clear()
    live(server_state._SCHEDULED_FLAG)
    server_children._watch_run_for_edit_round(FakeProc(), {})
    chk("a SCHEDULED run's edit round is left to the scheduler", not launches,
        "this is the double-charge: the scheduler launches its own")

    launches.clear(); clear()
    successes = []
    server_children._watch_run_for_edit_round(FakeProc(), {})
    chk("nothing confirmed successful -> nothing to re-run", not launches)
    successes = ["Model A"]

    launches.clear(); clear()
    live(server_state._RUNNING_FLAG)
    server_children._watch_run_for_edit_round(FakeProc(), {})
    chk("something else already holds the run flag -> stand down", not launches)

    launches.clear(); clear()
    dead(server_state._DRAINING_FLAG)
    server_children._watch_run_for_edit_round(FakeProc(), {})
    chk("a stale drain flag does not stall the follow-on", len(launches) == 1)

    launches.clear(); clear()
    wanted[0] = False
    server_children._watch_run_for_edit_round(FakeProc(), {})
    chk("Edit Verification switched off -> no edit round", not launches)
    wanted[0] = True
    server_children._edit_round_wanted = _real_wanted

    print("\n2d) BEHAVIOUR — a run that wrote no log of its own re-runs NOTHING")
    # Nothing clears run_log.json when a run starts, so a run that died before its browser
    # opened leaves the PREVIOUS run's log in place. Reading that hands back yesterday's
    # successes and re-generates every one of them, for real money, filed under the old run.
    # run_scheduled.py already guards this; the follow-on SPENDS on what it reads, so it must.
    server_children._confirmed_success_names = _real[5]
    # POINTED AT THE RUN LOG, not at the whole installation. This used to move server_state.BASE_DIR,
    # which redirected every path the module builds from it — the flags, the prefs, the queue,
    # the ledger — to isolate ONE file. It worked only because the run-log path was rebuilt from
    # BASE_DIR at each call; the moment that path got a name of its own, moving BASE_DIR stopped
    # moving the file and this section quietly started reading the real run log.
    #
    # Which is the argument for the named path. A test that has to relocate the entire
    # installation to say "pretend this one file says X" is holding a very blunt instrument, and
    # the blast radius is invisible until something else starts depending on one of the paths it
    # moved.
    _logp = os.path.join(tmp, "run_log.json")
    _real_log = server_state._RUN_LOG
    try:
        server_state._RUN_LOG = _logp
        json.dump({"start_time": "2020-01-01T00:00:00",
                   "results": {"Old Model": {"status": "success"}}},
                  open(_logp, "w", encoding="utf-8"))
        chk("a log from before this run is refused",
            server_children._confirmed_success_names(started_after=9e9) == [])
        chk("and a log from THIS run is accepted",
            server_children._confirmed_success_names(started_after=0) == ["Old Model"])
        json.dump({"results": {"Old Model": {"status": "success"}}},
                  open(_logp, "w", encoding="utf-8"))
        chk("a log with no start time at all is refused",
            server_children._confirmed_success_names(started_after=0) == [],
            "no way to tell whose run it describes, so it must not be spent against")
    finally:
        server_state._RUN_LOG = _real_log
    server_children._confirmed_success_names = lambda started_after=None: list(successes)

    print("\n2b) BEHAVIOUR — the switch is read LIVE, so flipping it mid-run still works")
    prefs = os.path.join(tmp, "ui_prefs.json")
    # PATCHED WHERE THE FUNCTION READS IT, not where the test happens to import it from.
    # `_edit_round_wanted` moved to server_state along with the path it reads, and a function
    # reads module globals from ITS OWN module — so rebinding `server_state._UI_PREFS` stopped
    # reaching it. It failed loudly here, which is the good version of that mistake; the same
    # pattern has previously kept passing while asserting against the real file.
    _real_prefs = server_state._UI_PREFS
    try:
        server_state._UI_PREFS = prefs
        for on in (True, False):
            json.dump({"editVerificationEnabled": on}, open(prefs, "w", encoding="utf-8"))
            chk(f"the file says {on} and that is the answer",
                server_children._edit_round_wanted(not on) is on)
        os.remove(prefs)
        chk("no preferences file -> fall back to what Start was pressed with",
            server_children._edit_round_wanted(True) is True
            and server_children._edit_round_wanted(False) is False)
    finally:
        server_state._UI_PREFS = _real_prefs
finally:
    (server_state._RUNNING_FLAG, server_state._DRAINING_FLAG, server_state._SCHEDULED_FLAG,
     server_children._spawn_edit_round, server_children._write_edit_queue,
     server_children._confirmed_success_names) = _real
    server_state._run_cancelled.clear()
    shutil.rmtree(tmp, ignore_errors=True)

print("\n2c) BEHAVIOUR — Cancel can still end a run that is only draining")
# The reason this matters twice over: the drain flag now REFUSES new runs, so a Cancel that
# cannot end a wedged drain would leave Start Run refused for up to forty minutes.
tmp2 = tempfile.mkdtemp(prefix="otoy_cancelown_")
_real_kill = server.subprocess.run
killed = []
try:
    server.subprocess.run = lambda *a, **k: killed.append(a[0]) or type(
        "R", (), {"returncode": 0, "stdout": b"", "stderr": b""})()
    only_drain = os.path.join(tmp2, "automation_draining.flag")
    with open(only_drain, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    running = os.path.join(tmp2, "automation_running.flag")   # deliberately absent
    server_children._enforce_cancel((running, only_drain), grace_s=0)
    chk("a run in its drain phase is actually ended", any("taskkill" in str(c) for c in killed),
        f"kill calls: {killed}")
    chk("and the whole tree goes, not just python",
        any("/T" in str(c) for c in killed), killed)
    killed.clear()
    server_children._enforce_cancel((running, os.path.join(tmp2, "nothing.flag")), grace_s=0)
    chk("no owner at all -> nothing is killed", not killed, killed)
finally:
    server.subprocess.run = _real_kill
    shutil.rmtree(tmp2, ignore_errors=True)

srv_cancel = server_source()
_c = srv_cancel.index("self._cancel(\"stop_automation.flag\"")
chk("Cancel watches BOTH ownership flags",
    "automation_draining.flag" in srv_cancel[_c:_c + 400],
    "watching only automation_running.flag is why Cancel during a drain reported success "
    "and killed nothing")

print("\n3) the drain is reported, and the desktop shell counts it")
srv = server_source()
chk("/api/status publishes automation_draining", '"automation_draining":' in srv)
rs = read("frontend/src-tauri/src/main.rs")
keys = re.search(r'for key in \[([^\]]+)\]', rs)
chk("the shell's in-progress check was found", keys is not None)
if keys:
    listed = set(re.findall(r'"([a-z_]+)"', keys.group(1)))
    chk("it asks about automation_draining", "automation_draining" in listed, sorted(listed))
    chk("and still about the other three",
        {"automation_running", "discovery_running", "sync_running"} <= listed, sorted(listed))

print("\n4) the run hands over from 'running' to 'draining' rather than going silent")
# THE ENGINE IS TWO FILES. The edit-verification round moved into oa_edit_round.py on 13
# August; the behaviour checked below spans both, so both are read. A check that reads
# only the file the code used to be in reports a clean pass about nothing.
# THE ENGINE IS TWO FILES. The edit-verification round moved into oa_edit_round.py on 13
# August; the behaviour checked below spans both, so both are read. A check that reads
# only the file the code used to be in reports a clean pass about nothing.
eng = (read("otoy_automation.py") + read("oa_edit_round.py")).replace("_oa.", "")
chk("there is one shared claim helper", "def _claim_draining_flag" in eng)
chk("and one shared release", "def _release_draining_flag" in eng)
# BOTH phases: main() and main_edit_test() each clear the running flag before their drain,
# and each was equally able to be killed by a relaunch.
_calls = lambda fn: len(re.findall(r"(?<!def )\b" + fn + r"\(\)",
                                   strip_comments(eng, "#")))
chk("both the main run and the edit round claim it", _calls("_claim_draining_flag") == 2,
    f"found {_calls('_claim_draining_flag')} call(s)")
chk("both release it", _calls("_release_draining_flag") >= 2,
    f"found {_calls('_release_draining_flag')} call(s)")
for phase, anchor in (("main run", "dashboard.set_phase('draining')"),
                      ("edit round", "dashboard.set_phase('edit_draining')")):
    i = eng.index(anchor)
    chk(f"the {phase} claims it before it says it is draining",
        "_claim_draining_flag()" in eng[max(0, i - 600):i],
        "claiming it after the phase is announced leaves a window where the app thinks "
        "nothing is running")

print("\n5) the web page no longer launches the edit round")
app = strip_comments(read("frontend/src/App.tsx"), "//")
chk("App.tsx does not POST to /api/run-edit-test", "/api/run-edit-test" not in app,
    "a page can be reloaded or closed mid-run; the launch must not depend on one being open")
chk("the run is started WITH the edit-round intent", "editRound" in read("frontend/src/App.tsx"))
hook = read("frontend/src/hooks/useRunStatus.ts")
chk("and the start request actually sends it", "editRound" in hook and "run-automation" in hook)
chk("the server wires the follow-on onto the run it just launched, with its launch time",
    "_watch_run_for_edit_round" in srv and "args=(_proc, _run_env, edit_round," in srv)

print("\n6) a scheduled run says it owns the whole sequence")
sch = read("run_scheduled.py")
chk("it writes scheduled_run.flag", "scheduled_run.flag" in sch)
chk("stamped with its own pid so it self-heals like every other flag",
    "str(os.getpid())" in sch)
chk("and releases it when the sequence ends",
    "released scheduled_run.flag" in sch)
chk("the server refuses to start anything while it is live",
    "_SCHEDULED_FLAG" in srv and "def _busy_reason" in srv)
_i = srv.index("def _busy_reason")
_body = srv[_i:_i + 500]
chk("the scheduled run is checked BEFORE the drain, so it names the real reason",
    _body.index("_SCHEDULED_FLAG") < _body.index("_DRAINING_FLAG"))

print("\n7) both launch endpoints ask, not just one")
for name in ("_run_automation", "_run_edit_test"):
    i = srv.index(f"def {name}(self)")
    body = srv[i:i + 3000]
    chk(f"{name} refuses while the profile is busy", "_busy_reason()" in body,
        "claiming the running flag is not enough — it is legitimately absent during the "
        "drain, which is exactly when a second run must not start")

print()
print("THE TWO BLIND SPOTS — both on the single line that attaches the round to a run")
# This suite genuinely drives the app, which is why it survived an audit that found six
# hollow ones. But it never looked at the ONE line that starts the follow-up round, and both
# ways that line can break are silent.
import ast as _ast  # noqa: E402

# Every module the server is made of — the line that attaches the follow-up round to a run
# lives in the run-control routes now, and naming one file made this report that the round was
# never started at all.
_src = server_source()
_tree = _ast.parse(_src)

# 1) IS IT ACTUALLY STARTED? A thread that is created and never started does nothing at all,
#    and reads identically in a diff. Delete the last four characters — .start() — and the
#    follow-up round never runs again after ANY run begun from the app, with nothing in any
#    log to explain it.
_started = [n for n in _ast.walk(_tree)
            if isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)
            and n.func.attr == 'start'
            and isinstance(n.func.value, _ast.Call)
            and getattr(n.func.value.func, 'attr', '') == 'Thread']
_watchers = [n for n in _started
             if any(getattr(a, 'id', '') == '_watch_run_for_edit_round'
                    for a in _ast.walk(n))]
chk('the follow-up round is STARTED, not merely constructed', bool(_watchers),
    'a Thread that is created and never started is a no-op that looks correct')

# 2) IS IT TOLD WHEN THE RUN BEGAN? The timestamp is what stops the round reading the
#    PREVIOUS run's results — i.e. paying to regenerate models that already succeeded. Pass
#    nothing and the guard is off, silently.
_call = _watchers[0] if _watchers else None
_args = list(getattr(getattr(_call, 'func', None), 'value', None).args) if _call else []
_kw = {k.arg for k in getattr(getattr(_call, 'func', None), 'value', _ast.Call()).keywords} \
    if _call else set()
chk('it is handed the run-start timestamp', bool(_call) and ('args' in _kw or 'kwargs' in _kw
                                                            or len(_args) >= 1),
    'without it the round can read the PREVIOUS run and pay to regenerate what already passed')

# And the reader must refuse to answer without one, rather than defaulting to everything.
_conf = getattr(server, '_confirmed_success_names', None)
chk('the results reader takes a started_after argument', callable(_conf)
    and 'started_after' in _conf.__code__.co_varnames,
    'a reader with no time bound cannot tell this run from the last one')
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
