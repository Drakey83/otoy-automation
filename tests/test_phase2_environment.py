"""Both phases of a scheduled run must execute in the environment the schedule named.

The failure, from a closed-app scheduled run set to Development:

  - the main round ran in Development (its generate calls went to dev.example.com)
  - the EDIT VERIFICATION round ran in Beta-Prod, and spent real credits there
    (315 + 315 + 83 + 12 …) on an account that is not free

Cause: the two phases are separate processes started minutes apart, and each read the
environment out of ui_prefs.json at the moment it started. That file is shared and
mutable — the app's own startup reconciles it back to home — so the edit round, launched
after the app came up, read Beta-Prod. Nothing was wrong with the schedule.

Two independent guards, both checked here:
  1. a child told its environment explicitly ignores the file entirely
  2. the app's startup reconcile leaves a LIVE borrow alone (it only repairs dead ones)
"""
import importlib, json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


TMP = os.path.join(BASE, "test-results", "_phase2_env_probe.json")
os.makedirs(os.path.dirname(TMP), exist_ok=True)


def fresh(active, home, **extra):
    """An isolated prefs file — the real one is never touched."""
    import environment_config as ec
    importlib.reload(ec)
    ec.UI_PREFS_FILE = TMP
    d = {"activeEnvironment": active, "homeEnvironment": home}
    d.update(extra)
    with open(TMP, "w", encoding="utf-8") as f:
        json.dump(d, f)
    return ec


print("1) a child told its environment ignores the file")
os.environ["OTOY_ACTIVE_ENV"] = "dev"
try:
    ec = fresh("betaprod", "betaprod")
    chk("resolves to the stated environment, not the file's",
        ec.get_active_environment_key() == "dev", ec.get_active_environment_key())
    chk("and every URL follows it", "dev." in ec.base_url(), ec.base_url())
    # This is the whole point: the edit round could not have hit betaprod.
    chk("the paid environment is not reachable this way", "betaprod" not in ec.base_url())
finally:
    del os.environ["OTOY_ACTIVE_ENV"]

print("\n2) with nothing stated, the file still decides (normal runs unchanged)")
ec = fresh("betaprod", "betaprod")
chk("falls back to the file", ec.get_active_environment_key() == "betaprod")

print("\n3) a junk value can't silently redirect a run")
os.environ["OTOY_ACTIVE_ENV"] = "not-an-environment"
try:
    ec = fresh("betaprod", "betaprod")
    chk("an unknown environment name is ignored, not obeyed",
        ec.get_active_environment_key() == "betaprod", ec.get_active_environment_key())
finally:
    del os.environ["OTOY_ACTIVE_ENV"]

print("\n4) a borrow records its owner, so a live run can be told from a dead one")
ec = fresh("betaprod", "betaprod")
ec.set_active_environment_key("dev", remember=False)
d = json.load(open(TMP, encoding="utf-8"))
chk("the borrow moved the active environment", d["activeEnvironment"] == "dev")
chk("home was NOT overwritten by a borrow", d["homeEnvironment"] == "betaprod")
chk("the borrowing process is recorded", d.get("borrowPid") == os.getpid(), d)
chk("a live borrow reports itself live", ec.borrow_is_live() is True)

print("\n5) a dead borrower must NOT hold the environment hostage")
ec = fresh("dev", "betaprod", borrowPid=999_999_999)
chk("a dead owner reports not-live, so startup reconciles to home",
    ec.borrow_is_live() is False)

ec = fresh("dev", "betaprod")           # no pid at all — e.g. an older install
chk("no recorded borrow is not a live borrow", ec.borrow_is_live() is False)

print("\n6) restoring ends the borrow")
ec = fresh("betaprod", "betaprod")
ec.set_active_environment_key("dev", remember=False)
ec.clear_environment_borrow()
chk("the stamp is gone after a restore", ec.borrow_is_live() is False)
chk("clearing does not disturb the environments themselves",
    json.load(open(TMP, encoding="utf-8"))["activeEnvironment"] == "dev")

print("\n7) a deliberate user choice ends any borrow too")
ec = fresh("betaprod", "betaprod")
ec.set_active_environment_key("dev", remember=False)   # a run borrows
ec.set_active_environment_key("prod", remember=True)   # the user picks something
d = json.load(open(TMP, encoding="utf-8"))
chk("their choice becomes home", d["homeEnvironment"] == "prod")
chk("and no stale borrow is left to override the next launch",
    "borrowPid" not in d, d)

print("\n8) the runner states the environment to BOTH phases")
rs = open(os.path.join(BASE, "run_scheduled.py"), encoding="utf-8").read()
chk("the child env carries the target environment",
    'env["OTOY_ACTIVE_ENV"] = target_env' in rs)
i = rs.index('env["OTOY_ACTIVE_ENV"] = target_env')
for phase, marker in (("main round", "proc = subprocess.Popen(cmd"),
                      ("edit round", "_eproc = subprocess.Popen(_ecmd")):
    chk(f"the {phase} is launched after it is set, so it inherits it",
        marker in rs and rs.index(marker) > i)

try: os.remove(TMP)
except OSError: pass

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
