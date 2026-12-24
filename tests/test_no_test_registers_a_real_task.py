"""A test run must never leave a Windows scheduled task behind — checked at the door.

WHY THIS EXISTS. Sixty-nine tasks accumulated in the owner's Task Scheduler in a single day,
every one created by a test sweep, every one scheduled to fire. They had to be deleted by hand.

The switch that was supposed to prevent it existed and was set correctly: `run_all.py` puts
`OTOY_NO_TASK_SYNC=1` into the environment of every child process, and the endpoint suite sets it
again itself. It was CHECKED in exactly one place — server.py's startup sync — which is one of
four code paths that reach Windows. `/api/save-schedule` calls `schedule_tasks.register()`
directly and was never covered, so a suite that posts to that route registered a real task on the
owner's machine every time it ran.

That is the same shape as most defects found in this codebase: a guard applied at one of several
call sites rather than at the point where the side effect happens. The fix moved the check INTO
`schedule_tasks.register`, so `register`, `sync` (which calls it) and anything added later are all
covered by one condition that cannot be forgotten.

WHAT THIS CHECKS, AND WHY IT IS NOT THE OBVIOUS THING. It would be easy to write "count the tasks
before and after, assert no change" — and that is exactly the check that already exists in
`test_tasks_untouched.py` and is vacuous on any machine with no tasks registered, because
`set() <= set()` is true. So this asserts the MECHANISM instead: with the switch on, the register
call refuses and nothing appears in Task Scheduler. That holds on a fresh machine, in CI, and on
a laptop with fifty real schedules.

`remove` deliberately still works under the switch. Cleaning up is always safe, and a suite that
tidies after itself must be able to.
"""
import io
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import schedule_tasks as st                                              # noqa: E402

PROBE = "probe_no_task_registers"


def task_exists(sid):
    p = subprocess.run(["schtasks", "/Query", "/TN", st.task_name(sid)],
                       capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p.returncode == 0


print("1) THE GUARD IS AT THE DOOR, NOT AT THE CALLERS")
src = io.open(os.path.join(BASE, "schedule_tasks.py"), encoding="utf-8").read()
tree_ok = re.search(r"def register\(schedule\):.*?OTOY_NO_TASK_SYNC", src, re.S)
chk("schedule_tasks.register checks OTOY_NO_TASK_SYNC itself", bool(tree_ok),
    "a switch checked only by a caller is not a switch — /api/save-schedule bypassed it for "
    "months and registered a real task on the owner's machine every sweep")

# EVERY PLACE THAT CREATES A TASK MUST SIT BEHIND THE GUARD — asked by reachability, not by
# counting. My first version of this check counted occurrences of `/Create` and demanded there be
# at most one; there are three, and all three are fine: two live in `_register_from_xml`, which
# only `register` calls, and the third is inside `register` itself. Counting strings would have
# forced a pointless refactor to satisfy a check that was measuring the wrong thing.
#
# What matters is whether a create can be reached WITHOUT passing the guard.
import ast                                                               # noqa: E402

st_src = io.open(os.path.join(BASE, "schedule_tasks.py"), encoding="utf-8").read()
st_tree = ast.parse(st_src)
funcs = {n.name: (n.lineno, n.end_lineno) for n in ast.walk(st_tree)
         if isinstance(n, ast.FunctionDef)}


def callers_of(name):
    out = set()
    for n in ast.walk(st_tree):
        if not isinstance(n, ast.FunctionDef):
            continue
        for c in ast.walk(n):
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == name:
                out.add(n.name)
    return out


def guarded(fn_name, seen=None):
    """Is every route into this function through register()?"""
    seen = seen or set()
    if fn_name in seen:
        return True
    if fn_name == "register":
        return True
    seen.add(fn_name)
    ups = callers_of(fn_name)
    return bool(ups) and all(guarded(u, seen) for u in ups)


unguarded = []
for fn in sorted(f for f in os.listdir(BASE) if f.endswith(".py")):
    body = io.open(os.path.join(BASE, fn), encoding="utf-8", errors="replace").read()
    for m in re.finditer(r'schtasks[^\n]*?/Create', body):
        line = body[:m.start()].count(chr(10)) + 1
        if fn != "schedule_tasks.py":
            unguarded.append(f"{fn}:{line} (outside schedule_tasks)")
            continue
        owner = next((nm for nm, (a, b) in funcs.items() if a <= line <= b), "<module>")
        if not guarded(owner):
            unguarded.append(f"{fn}:{line} in {owner}()")
chk(f"every task-creating call is behind register() ({len(unguarded)} unguarded)",
    not unguarded, "; ".join(unguarded)
    + " — reachable without passing the OTOY_NO_TASK_SYNC check, which is exactly how "
      "/api/save-schedule created sixty-nine real tasks")


print("\n2) WITH THE SWITCH ON, NOTHING IS REGISTERED")
prev = os.environ.get("OTOY_NO_TASK_SYNC")
try:
    os.environ["OTOY_NO_TASK_SYNC"] = "1"
    existed_before = task_exists(PROBE)
    chk("the probe task is not already there", not existed_before,
        "a leftover from a previous run — this suite cannot judge cleanly")

    accepted, msg = st.register({"id": PROBE, "date": "2026-12-31", "time": "23:59",
                                 "repeat": "once", "enabled": True, "label": "probe"})
    chk(f"register reports success without doing it ({msg!r})", accepted,
        "it must not fail the save — a blocked task is reported, never fatal")
    chk("  and it says why", "OTOY_NO_TASK_SYNC" in str(msg),
        "a silent no-op is indistinguishable from a working registration")
    chk("  and Windows has no such task", not task_exists(PROBE),
        "the switch is on and a real scheduled task was created anyway")

    # sync() reaches Windows only through register(), so one guard covers it.
    summary = st.sync([{"id": PROBE, "date": "2026-12-31", "time": "23:59",
                        "repeat": "daily", "enabled": True, "label": "probe"}])
    chk("sync is covered by the same guard", not task_exists(PROBE),
        f"sync registered one anyway: {summary}")
finally:
    # Whatever happened above, do not leave anything behind. This is the failure this file is
    # named for, and a suite that commits it while testing for it would be its own worst example.
    try:
        st.remove(PROBE)
    except Exception:
        pass
    if prev is None:
        os.environ.pop("OTOY_NO_TASK_SYNC", None)
    else:
        os.environ["OTOY_NO_TASK_SYNC"] = prev

chk("the probe left nothing behind", not task_exists(PROBE),
    "remove() must work even under the switch, precisely so cleanup cannot be skipped")


print("\n3) THE SWEEP SETS IT FOR EVERY CHILD")
runner = io.open(os.path.join(BASE, "tests", "run_all.py"), encoding="utf-8").read()
chk("run_all.py exports OTOY_NO_TASK_SYNC before running anything",
    re.search(r'os\.environ\["OTOY_NO_TASK_SYNC"\]\s*=', runner) is not None,
    "per-suite opt-in was tried and three suites forgot")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
