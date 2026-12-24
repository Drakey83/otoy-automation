"""Borrowing an environment to build a schedule, and handing it straight back.

The workflow this protects:

  the app lives on whatever the Dashboard's Environment button selected (say Dev)
  -> open "Schedule a Run", pick Beta-Prod
  -> a full environment switch + sync scan runs THEN, so Popular/Favourites/Unpublished
     are that environment's real, current state (and it forces the sign-in there, at a
     desk, rather than at 2am when the run fires)
  -> build the schedule against numbers that can be trusted
  -> close the form -> straight back to Dev, with NO second scan, because you were just
     there and nothing has touched it since

The return trip is the part with teeth. Re-running the reconcile to go back would be
minutes of work rediscovering what is already known, and would put a browser window in
front of someone who only closed a dialog.

Everything is restored afterwards, verified.
"""
import json, os, subprocess, sys, threading, time, urllib.error, urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
os.environ["OTOY_NO_TASK_SYNC"] = "1"        # never touch real Windows tasks
import environment_config as ec  # noqa: E402
import server  # noqa: E402
# The redirectable paths live in server_state, which is the ONLY place holding them:
# more than one module reads each, so rebinding one module's copy leaves the others
# pointed at the real files.
import server_state

PORT = 8823
SCHED = os.path.join(SCRATCH, "sch_roundtrip.json")
json.dump([], open(SCHED, "w", encoding="utf-8"))
# BOTH NAMES. server.py re-imports _SCHEDULES, so patching server's copy alone used to
# be enough — nothing in server_state read it back. The schedules lock does now (it
# resolves the path on every acquire, so a test's isolated copy is what gets guarded),
# which means server_state's binding is live and this suite would otherwise lock and
# read the user's REAL schedules.json. test_structural_budget catches exactly this.
server_state._SCHEDULES = server._SCHEDULES = SCHED
server.PORT = PORT

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def post(path, payload):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()[:200]}


# STAND DOWN IF THE APP IS OPEN.
#
# This one genuinely moves the REAL active environment and writes the REAL run flag —
# there is no isolated copy of either, because what it is checking is the live switch
# path. With the app running that cuts both ways: the app's own startup sweep and polling
# fight the test (it failed in a suite run for exactly this reason while passing on its
# own), and worse, the test would be yanking the environment around underneath someone
# using the app.
#
# Skipping is the honest outcome. Reporting a pass would be a lie, and reporting a
# failure would send someone hunting a bug that isn't there.
def _app_is_running():
    if os.name != "nt":
        return False
    try:
        r = subprocess.run(["tasklist"], capture_output=True, text=True, timeout=20,
                           creationflags=0x08000000)
        names = (r.stdout or "").lower()
        return "otoy-automation-shell.exe" in names or "otoy-automation.exe" in names
    except Exception:
        return False


if _app_is_running():
    # WAS "ALL PASS", and the app being open is the NORMAL state of this machine — so the
    # deploy gate has been counting this as a passing suite that verified nothing, most of
    # the time, since it was written. A skip is its own answer now: reported by name, and
    # never mistaken for a check that ran.
    print("SUITE SKIPPED — the app is open, and this test moves the real active environment.")
    print("  Close the app and re-run it to exercise the switch path.")
    sys.exit(0)

start_env = ec.get_active_environment_key()
threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)

try:
    home = start_env
    away = next(k for k in ec.ENVIRONMENT_KEYS if k != home)
    print(f"  home={home}  away={away}")

    # The return trip, which is the behaviour being pinned. Done first and on its own so
    # it is measured without a reconcile scan running in the background.
    r = post("/api/switch-environment", {"env": away, "scan": False})
    chk("a no-scan switch is accepted", r.get("started") is True, r)
    chk("it reports that it did NOT scan", r.get("scanned") is False, r)
    chk("the active environment really moved", ec.get_active_environment_key() == away,
        ec.get_active_environment_key())
    chk("and it left no pending-switch marker",
        not os.path.exists(server_state.PENDING_SWITCH_FILE),
        "that marker exists to survive an interrupted SCAN; there is no scan here")

    t0 = time.time()
    r = post("/api/switch-environment", {"env": home, "scan": False})
    took = time.time() - t0
    chk("closing the form hands the app straight back", r.get("started") is True, r)
    chk("you are back where the Dashboard had you",
        ec.get_active_environment_key() == home, ec.get_active_environment_key())
    chk("and it is immediate, not a scan", took < 3.0, f"{took:.1f}s")

    # A scan-less switch must still refuse mid-run: pointing an in-flight job at another
    # environment is exactly what the guard on the scanning path exists to prevent.
    flag = os.path.join(BASE, "automation_running.flag")
    had_flag = os.path.exists(flag)
    if not had_flag:
        with open(flag, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))       # a live PID, so the flag reads as genuine
    try:
        r = post("/api/switch-environment", {"env": away, "scan": False})
        chk("it still refuses while a run is in progress", r.get("started") is False, r)
        chk("and the environment did not move",
            ec.get_active_environment_key() == home, ec.get_active_environment_key())
    finally:
        if not had_flag and os.path.exists(flag):
            os.remove(flag)
finally:
    ec.set_active_environment_key(start_env)
    if os.path.exists(SCHED):
        os.remove(SCHED)
    chk("restored the environment you started in",
        ec.get_active_environment_key() == start_env)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
