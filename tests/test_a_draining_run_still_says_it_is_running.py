"""The header cannot offer "Start Run" while a generation is still in flight.

REPORTED FROM A LIVE RUN: the queue emptied, the last model (Sora v2 [Pro]) kept generating for
sixteen more minutes, and the header swapped Cancel for "Start Run" partway through. Pressing it
then starts a SECOND run while the first still owns the browser and is still spending credits.

WHY IT HAPPENED, and it is a good example of an assumption written down and never checked. The
interface treats the run log as authoritative while its phase is active, guarded by freshness — a
log older than two minutes is assumed dead. The comment beside that guard says end_time "advances
on every save while anything is happening". It does not: a save happens when a MODEL'S STATUS
changes, and during the drain nothing changes for as long as the last generation takes. So the
timestamp froze, the log went stale two minutes later, and the run stopped claiming to be running
while it was plainly running.

TWO INDEPENDENT ANSWERS, deliberately, because either alone leaves a hole:

  * The interface also trusts `automation_draining` — a FILE the engine holds, checked by the
    server on every poll. It cannot go stale while the process is alive, which is exactly the
    property the timestamp was being asked for and does not have.
  * The drain writes a heartbeat every thirty seconds, so the timestamp tells the truth as well.
    Worth having on its own account: the elapsed readout is computed from it, so without it a long
    drain shows a clock that has stopped.
"""

import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
failures = []


def read(*parts):
    return io.open(os.path.join(BASE, *parts), encoding="utf-8").read()


def code(t):
    """Source with comments removed — these files explain this bug at length, and a check that
    reads its own explanation is this project's most repeated mistake."""
    t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)
    t = re.sub(r"^\s*//.*$", "", t, flags=re.M)
    return re.sub(r"^\s*#.*$", "", t, flags=re.M)


print("1. THE INTERFACE TRUSTS THE LIVE FLAG, NOT ONLY A TIMESTAMP")
hook = code(read("frontend", "src", "hooks", "useRunProgress.ts"))
m = re.search(r"const running = ([^\n]+)", hook)
if not m:
    failures.append("useRunProgress no longer computes `running` — this suite cannot see what it does")
elif "automationDraining" not in m.group(1):
    failures.append(
        "`running` is " + m.group(1).strip() + ". Without the live drain flag it falls back to a "
        "timestamp that stops moving during the drain, and the header offers Start Run while a "
        "generation is still going"
    )
else:
    print("   running = " + m.group(1).strip())

app = code(read("frontend", "src", "App.tsx"))
# IN THE CALL, not merely somewhere in the file. Asking whether the NAME appears passed with the
# argument replaced by a literal false — the name still occurred elsewhere, so the check was
# reading the file rather than the wiring.
_call = re.search(r"useRunProgress\(([^)]*)\)", app, re.S)
if not _call or 'automation_draining' not in _call.group(1):
    failures.append(
        "App never passes automation_draining down, so the hook's parameter defaults to false and "
        "the fix is inert — the shape that makes a repair look done and do nothing"
    )
else:
    print("   and App passes automation_draining down")

print("2. THE ENGINE KEEPS SAYING IT IS ALIVE WHILE IT DRAINS")
eng = read("otoy_automation.py")
drain = None
for n in ast.walk(ast.parse(eng)):
    if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name == "_wait_for_the_last_generations":
        drain = ast.get_source_segment(eng, n) or ""
if drain is None:
    failures.append("_wait_for_the_last_generations is gone or renamed; the drain cannot be checked")
else:
    body = code(drain)
    # THE NAME IS NOT THE MECHANISM. Checking that `_last_beat` appears passed when the timer
    # condition around it was replaced with `if False:` — the initialiser still mentioned it. The
    # question is whether a beat can actually fire, so the CONDITION and the WRITE are checked.
    _beats = re.search(r"if time\.time\(\) - _last_beat > \d+:", body)
    _writes = re.search(r"dashboard\._save_log\(force=True\)", body)
    if not (_beats and _writes):
        failures.append(
            "the drain no longer writes a heartbeat, so its timestamp freezes for as long as the "
            "last generation takes and the elapsed readout stops with it"
        )
    else:
        print("   it writes one on a timer")

    # THE CALL MUST BE REAL. The first version called `dashboard.save()`, which does not exist —
    # inside a try/except, so it would have raised and been swallowed on every beat. A heartbeat
    # that silently does nothing is worse than none: it reads as solved.
    called = re.search(r"dashboard\.(\w+)\(", body)
    import oa_dashboard                                                  # noqa: E402
    names = [m.group(1) for m in re.finditer(r"dashboard\.(\w+)\(", body)]
    missing = [n for n in set(names) if not hasattr(oa_dashboard.Dashboard, n)]
    if missing:
        failures.append(
            "the drain calls dashboard." + ", ".join(sorted(missing)) + "() which does not exist "
            "on the Dashboard. Inside a try/except that is a silent no-op, and the heartbeat "
            "would look present while doing nothing"
        )
    else:
        print("   through a method that exists: " + ", ".join(sorted(set(names))))

print("3. AND THE FLAG IT DEPENDS ON IS ACTUALLY REPORTED")
srv = read("server.py") + read("server_state.py") if os.path.exists(os.path.join(BASE, "server_state.py")) \
    else read("server.py")
if "automation_draining" not in srv:
    failures.append(
        "the server does not report automation_draining any more, so the interface's live signal "
        "silently becomes undefined — which reads as false, which is the original bug"
    )
else:
    print("   the server sends automation_draining")

# AND THE ENGINE ACTUALLY HOLDS IT while draining, or the report is of an empty flag.
if "_claim_draining_flag()" not in code(eng):
    failures.append("the engine no longer claims the draining flag, so the signal is always false")
else:
    print("   and the engine claims it before the drain")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: a run that is still finishing cannot be mistaken for an idle one")
