"""Three ways a scheduled run spent credits it should not have.

All from the same adversarial audit, all confirmed in the code, all in the same family: the
scheduler was written against an older idea of what "a run is in progress" means.

1. IT STARTED ON TOP OF A MANUAL RUN THAT WAS STILL FINISHING. The engine deletes
   automation_running.flag the moment its last model is submitted — deliberately, so the
   dashboard's Running light is not held hostage by the confirmations — and then keeps a
   browser open for up to forty minutes. The flag is free that whole time. The web endpoints
   were given _busy_reason() for exactly this; the scheduler never was, and this module's own
   docstring promised the two "can never overlap". Two Chromiums on one profile, both
   spending, and afterwards the environment is whatever the second one left behind.

2. CANCEL COULD NOT STOP IT. Pressing Cancel ends the main round, and then a few minutes
   later a whole second wave of generations ran anyway over every model that had already
   succeeded. Nothing on the scheduled path ever asked whether the run had been cancelled —
   the manual path remembers it in the server's own memory, which a separate scheduler
   process cannot see.

3. A FINISHING RUN DELETED SOMEBODY ELSE'S FLAG. Releases were unconditional deletes. The
   instant a manual run let the lock go, a waiting scheduled run claimed the same file and
   stamped its own PID in — and the manual run's exit handler, a fraction of a second later,
   deleted it. The lock was then open to a third contender while two runs were live.
"""
import io
import os
import re
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
os.environ["OTOY_NO_SLACK"] = "1"
sys.argv.append("--no-browser")

import otoy_automation as oa
import server
# The redirectable paths and flags live in server_state, which is the ONLY place holding
# them: more than one module reads each, so rebinding one module's copy would leave the
# others pointed at the real files.
import server_state

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


def code_only(text):
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("#"))


sch = code_only(read("run_scheduled.py"))


# THE ENGINE IS TWO FILES, AND THE SECOND ONE SPELLS THINGS DIFFERENTLY. The edit-verification
# phase moved out on 13 August and reaches back as `_oa.thing` — the same call to the same
# function, through the parent module so it cannot hold a stale copy. Every check here that
# compares a literal line of code would otherwise see a different string and report a change that
# did not happen, so the qualifier comes off before comparing.
def engine_source():
    return (read("otoy_automation.py") + read("oa_edit_round.py")).replace("_oa.", "")


print("1) the scheduler asks the same question the web endpoints ask")
chk("it consults _busy_reason", "_busy_reason()" in sch,
    "claiming the running flag alone lets it start during the 40-minute drain")
m = re.search(r"while server\._busy_reason\(\) is not None or not server\._claim_running_flag", sch)
chk("and does so INSIDE the wait loop, not once before it", m is not None,
    "checked once, an overrunning manual run would be missed a second later")
chk("it still WAITS rather than skipping the occurrence",
    "WAIT_FOR_LOCK_SECONDS" in sch,
    "the user's choice: a manual run that overruns should DELAY the schedule, not cancel it")

print("\n2) BEHAVIOUR — a run still confirming really does hold the scheduler off")
tmp = tempfile.mkdtemp(prefix="otoy_sched_overlap_")
_real = (server_state._RUNNING_FLAG, server_state._DRAINING_FLAG, server_state._SCHEDULED_FLAG)
try:
    server_state._RUNNING_FLAG   = os.path.join(tmp, "automation_running.flag")
    server_state._DRAINING_FLAG  = os.path.join(tmp, "automation_draining.flag")
    server_state._SCHEDULED_FLAG = os.path.join(tmp, "scheduled_run.flag")

    # A manual run past its submission boundary: the running flag is GONE (that is the whole
    # point of it going early) and only the draining flag says anything is happening.
    with open(server_state._DRAINING_FLAG, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    chk("the running flag is absent, exactly as during a real drain",
        not os.path.exists(server_state._RUNNING_FLAG))
    chk("the old test — 'can I claim the lock?' — would have said YES",
        server._claim_running_flag(server_state._RUNNING_FLAG),
        "which is precisely how a second run started on the same browser profile")
    os.remove(server_state._RUNNING_FLAG)      # undo the probe claim
    chk("the new test says NO", server._busy_reason() is not None, server._busy_reason())
    chk("and names the drain, so the log says why it waited",
        "confirming" in (server._busy_reason() or ""), server._busy_reason())
finally:
    (server_state._RUNNING_FLAG, server_state._DRAINING_FLAG, server_state._SCHEDULED_FLAG) = _real
    shutil.rmtree(tmp, ignore_errors=True)

print("\n3) Cancel reaches the second half")
chk("the scheduler looks for the stop flag before the edit round",
    "stop_automation.flag" in sch and "_was_cancelled" in sch)
# THE ORDER IS NOW A CALL, NOT A FILE POSITION. The launch decision moved into
# _run_the_edit_round_after, which is defined ABOVE main — so comparing byte offsets in the
# file started reporting the decision as "earlier" than the guard while the runtime order was
# untouched. What actually matters: main computes the cancel flag, and only then hands it to
# the function that decides. Both halves are checked, because either alone can be satisfied
# while the guarantee is broken — a flag computed and never passed, or a decision that reads
# something else.
i_main = sch.index("def main(")
main_txt = sch[i_main:]
i_guard = main_txt.index("_was_cancelled = os.path.exists")
i_call = main_txt.index("_run_the_edit_round_after(")
chk("main reads the cancel flag before handing it over", i_guard < i_call,
    "computed after the call, the edit round would decide on a stale value")
chk("and the decision is made from that flag",
    'sched.get("editVerification") is True and not _was_cancelled' in sch,
    "a cancelled run has no verified successes worth re-running, and starting a second phase "
    "on an unattended machine after the user said stop is the opposite of what Cancel means")
chk("the edit round is gated on it",
    'sched.get("editVerification") is True and not _was_cancelled' in sch,
    "stopping the running half and then spending on the other half is not stopping")
chk("and it says so in the log rather than silently skipping",
    "skipping edit verification" in read("run_scheduled.py"))

print("\n4) BEHAVIOUR — a run only releases a flag it still owns")
tmp2 = tempfile.mkdtemp(prefix="otoy_flagown_")
try:
    p = os.path.join(tmp2, "automation_running.flag")
    with open(p, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    oa._release_flag_if_ours(p)
    chk("our own flag is released", not os.path.exists(p))

    with open(p, "w", encoding="utf-8") as f:
        f.write("999999")                       # somebody else claimed it in the meantime
    oa._release_flag_if_ours(p)
    chk("a flag another process now owns is LEFT ALONE", os.path.exists(p),
        "deleting it hands the lock to a third run while two are already live")

    with open(p, "w", encoding="utf-8") as f:
        f.write("")                             # mid-claim, PID not written yet
    oa._release_flag_if_ours(p)
    chk("an empty flag is treated as ours and cleared", not os.path.exists(p),
        "our own flag is empty for a moment at startup; leaving those would jam the app")
finally:
    shutil.rmtree(tmp2, ignore_errors=True)

print("\n5) EVERY endpoint that takes the browser asks the same question")
# Six things compete for one signed-in browser profile: a run, an edit round, a discovery, a
# full refresh, a sync, and an environment switch. Only the first two consulted _busy_reason;
# the other four claimed a flag that is legitimately absent through a run's whole 40-minute
# drain, so any of them could start on top of a live run.
import ast as _ast

# THE SERVER IS SIX MODULES NOW, and this asks about its behaviour rather than about one
# file — so it reads all of them. Naming server.py meant every extraction reported a
# regression that had not happened: seven suites in one afternoon, on the last cut alone.
from _server_source import server_source
_srv_src = server_source()
_tree = _ast.parse(_srv_src)
_lines = _srv_src.splitlines()
for fn in ("_run_automation", "_run_edit_test", "_run_discovery", "_run_discovery_full",
           "_run_sync", "_switch_environment"):
    seg = ""
    for node in _ast.walk(_tree):
        if isinstance(node, _ast.FunctionDef) and node.name == fn:
            seg = "\n".join(_lines[node.lineno - 1:node.end_lineno])
    # THROUGH A SHARED HELPER COUNTS. The two scan endpoints used to carry 46 byte-identical
    # lines of this guard each; they are one _may_launch_a_scan now, so asking whether the
    # endpoint's own text says "_busy_reason()" reports a dedupe as a missing guard. The
    # question is whether the endpoint asks — directly or through the one helper that does.
    _asks = "_busy_reason()" in seg or "_may_launch_a_scan(" in seg
    chk(f"{fn} refuses while the browser is busy", _asks,
        "claiming a flag is not the same question as 'is the profile free?'")

print("\n6) every release goes through the ownership check")
# THE ENGINE IS TWO FILES. The edit-verification round moved into oa_edit_round.py on 13
# August; the behaviour checked below spans both, so both are read. A check that reads
# only the file the code used to be in reports a clean pass about nothing.
eng = code_only(engine_source())
chk("no unconditional remove of the running flag remains",
    "_os.remove(_RUNNING_FLAG)" not in eng,
    "one blind delete is all it takes")
chk("the atexit handlers use it",
    eng.count("_atexit.register(lambda: _release_flag_if_ours(_RUNNING_FLAG))") == 2,
    "both the main run and the edit round register one")
chk("and the drain boundary uses it",
    eng.count("_release_flag_if_ours(_RUNNING_FLAG)") >= 4,
    "2 atexit + 2 drain boundaries")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
