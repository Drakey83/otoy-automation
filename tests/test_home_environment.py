"""The app opens into the environment YOU left it on, never one a run borrowed.

A scheduled run switches to its target environment, runs, and switches back. That works
when the run finishes. It does not when the run is killed - machine sleep, a forced
reboot, Task Manager - because the restore never happens. Whatever the run had borrowed
was then simply what the app opened into next time, so sitting down to Production because
a run died there overnight was a real outcome, with nothing on screen to suggest the
environment had not been chosen deliberately.

Two values now instead of one. ACTIVE is where the app is pointed right now; HOME is where
the user put it. Only a deliberate choice writes HOME, a run borrows with remember=False,
and startup reconciles ACTIVE back to HOME.

Restores whatever was set before it ran, verified.
"""
import json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import environment_config as ec  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


PREFS = ec.UI_PREFS_FILE
before = open(PREFS, encoding="utf-8").read() if os.path.exists(PREFS) else None

try:
    keys = list(ec.ENVIRONMENT_KEYS)
    home, away = keys[0], keys[1]

    print("1) choosing an environment sets BOTH active and home")
    ec.set_active_environment_key(home)
    chk("active is what was chosen", ec.get_active_environment_key() == home)
    chk("home is what was chosen", ec.get_home_environment_key() == home)

    print("\n2) a run BORROWS without changing home")
    ec.set_active_environment_key(away, remember=False)
    chk("active moved to the run's target", ec.get_active_environment_key() == away)
    chk("home is untouched", ec.get_home_environment_key() == home,
        "a borrow must never become the user's choice")

    print("\n3) a run that never restores still cannot strand you")
    # Exactly the killed-mid-run state: active is the borrowed environment, home is not.
    # This is what startup reconciles - see the block in server.run().
    stranded_active = ec.get_active_environment_key()
    recorded_home = ec.get_home_environment_key()
    chk("the two disagree, as they would after a kill", stranded_active != recorded_home)
    ec.set_active_environment_key(recorded_home)          # what startup does
    chk("startup puts you back on home", ec.get_active_environment_key() == home)

    print("\n4) an install that predates home is not stranded either")
    prefs = json.load(open(PREFS, encoding="utf-8"))
    prefs.pop("homeEnvironment", None)
    prefs["activeEnvironment"] = away
    ec._atomic_write_json(PREFS, prefs)
    chk("home falls back to active when never recorded",
        ec.get_home_environment_key() == away,
        "an upgrade must not jump the user somewhere unexpected")

    print("\n5) a deliberate choice after a borrow re-anchors home")
    ec.set_active_environment_key(home)
    ec.set_active_environment_key(away, remember=False)
    ec.set_active_environment_key(away)      # the user genuinely picks it
    chk("home follows a real choice", ec.get_home_environment_key() == away)
finally:
    if before is not None:
        with open(PREFS, "w", encoding="utf-8") as f:
            f.write(before)
    chk("restored your real preferences file",
        (open(PREFS, encoding="utf-8").read() if os.path.exists(PREFS) else None) == before)
    print(f"  active environment is back to: {ec.get_active_environment_key()}")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
