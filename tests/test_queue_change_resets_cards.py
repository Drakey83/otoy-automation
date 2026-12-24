"""Changing the queue clears the cards of the models you changed — and only those.

THE REPORT: "when i loaded it back up a lot of them still had thumbnails from the previous
run — if i switch model queue cards it should reset the cards."

Nothing cleared the run log except the Reset button. So a model taken out of the queue and put
back still carried last run's status, duration and thumbnail, and the dashboard showed a result
for a run that had not happened. That is the worst kind of wrong, because it looks like real
data — a green tick and a picture, for work nobody did.

PRECISE, NOT WHOLESALE, and that distinction is the reason this file has more than one test.
Wiping the whole log on any queue edit would mean adding one model to a finished run's queue
erased the other eighty results — a fix that destroys more than the bug did. Only the models
whose membership actually changed are forgotten. Replacing the queue outright changes every
membership, so that does clear everything, which is what was asked for.

NEVER DURING A RUN. Results are written into this file as the run goes; deleting entries from
under it takes live cards off the screen. A queue edit mid-run is for the next run anyway.
"""
import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import server  # noqa: E402
# server_state is where the path lives now, and it is the ONLY place: two modules read it,
# so rebinding one module's copy would leave the other pointed at the real run log — which
# is the shape of a test that passes while asserting against live data.
import server_state

# THE SERVER IS SIX MODULES NOW, and this asks about its behaviour rather than about one
# file — so it reads all of them. Naming server.py meant every extraction reported a
# regression that had not happened: seven suites in one afternoon, on the last cut alone.
from _server_source import server_source

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


SANDBOX = tempfile.mkdtemp(prefix="otoy_queuereset_")
_REAL_BASE = server_state.BASE_DIR
# TWO SEAMS, BECAUSE THIS SUITE TOUCHES TWO THINGS. The thumbnail cache is found under BASE_DIR
# and has no name of its own, so moving BASE_DIR is the only way to isolate it. The run log DOES
# have a name now, and pointing that at the sandbox is what actually redirects it — moving
# BASE_DIR alone stopped working the moment the path was computed once at import instead of
# rebuilt on every call, and this section silently began reading the real run log.
_REAL_LOG = server_state._RUN_LOG


def arm(results, edit_results=None):
    """A run log with results, in a sandbox — the real one is never touched."""
    server_state.BASE_DIR = SANDBOX
    path = os.path.join(SANDBOX, "run_log.json")
    server_state._RUN_LOG = path
    # AND THE RUN FLAGS POINT AT THE SANDBOX TOO. _forget_results_for refuses to touch anything
    # while a run is live — deleting entries from underneath a run takes live cards off the
    # screen — which is right, and meant this suite reported a real defect whenever a run
    # happened to be going on the machine. It failed three times in one night for that reason
    # and nothing was wrong. The flags are part of the world this suite is meant to control.
    for _f in ("_RUNNING_FLAG", "_DRAINING_FLAG", "_SCHEDULED_FLAG"):
        setattr(server_state, _f, os.path.join(SANDBOX, "no-run-here", _f + ".flag"))
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump({"results": dict(results), "edit_results": dict(edit_results or {}),
                   "log": [], "phase": "main"}, f)
    return path


def read(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


FINISHED = {
    "Meshy v6":   {"status": "success", "duration": 30, "local_thumb": "/_thumb_cache/a.jpg"},
    "Tripo3d":    {"status": "success", "duration": 20, "local_thumb": "/_thumb_cache/b.jpg"},
    "Kling v2":   {"status": "failed",  "error": "site said no"},
}

try:
    print("1) A MODEL PUT BACK IN THE QUEUE starts blank")
    p = arm(FINISHED)
    server._forget_results_for(["Meshy v6"], why="test")
    after = read(p)["results"]
    chk("its old result is gone", "Meshy v6" not in after, list(after))
    chk("the models you did not touch keep theirs",
        set(after) == {"Tripo3d", "Kling v2"}, list(after))

    print()
    print("2) REPLACING THE QUEUE clears everything, because every membership changed")
    p = arm(FINISHED)
    server._forget_results_for(list(FINISHED), why="test")
    chk("no stale cards survive", read(p)["results"] == {}, read(p)["results"])

    print()
    print("3) ADDING ONE MODEL does not erase the other eighty")
    # Briefly made wholesale, because an overlapping queue leaves shared models wearing their
    # old results and reads as "queue change doesnt seem to reset the cards". Put back on
    # purpose: "you said you made decisions without asking, lets keep them that way." Anything
    # more aggressive is what Reset is for.
    p = arm(FINISHED)
    server._forget_results_for(["Something New"], why="test")
    chk("a name with no result is a no-op", set(read(p)["results"]) == set(FINISHED))
    chk("nothing else is disturbed", read(p)["results"]["Tripo3d"]["duration"] == 20)

    print()
    print("4) THE EDIT-TEST CARDS are cleared too")
    p = arm(FINISHED, {"Meshy v6": {"status": "success", "duration": 9}})
    server._forget_results_for(["Meshy v6"], why="test")
    d = read(p)
    chk("both phases forget it",
        "Meshy v6" not in d["results"] and "Meshy v6" not in d["edit_results"],
        f"{list(d['results'])} / {list(d['edit_results'])}")


    print("\n5) NEVER DURING A RUN — live cards are not pulled off the screen")
    p = arm(FINISHED)
    flag = os.path.join(SANDBOX, "automation_running.flag")
    _real_running = server_state._RUNNING_FLAG
    server_state._RUNNING_FLAG = flag
    try:
        io.open(flag, "w").write(str(os.getpid()))
        dropped = server._forget_results_for(list(FINISHED), why="test")
        chk("nothing is cleared while a run is going", dropped == 0 and read(p)["results"] != {},
            "a queue edit mid-run is for the NEXT run; wiping now takes results off a live "
            "dashboard")
    finally:
        server_state._RUNNING_FLAG = _real_running

    print("\n6) IT CANNOT BREAK THE REQUEST IT RODE IN ON")
    server_state.BASE_DIR = os.path.join(SANDBOX, "does-not-exist")
    server_state._RUN_LOG = os.path.join(SANDBOX, "does-not-exist", "run_log.json")
    chk("a missing run log is survivable", server._forget_results_for(["x"]) == 0)
    server_state.BASE_DIR = SANDBOX
    server_state._RUN_LOG = os.path.join(SANDBOX, "run_log.json")
    io.open(os.path.join(SANDBOX, "run_log.json"), "w", encoding="utf-8").write("{ not json")
    chk("an unreadable run log is survivable", server._forget_results_for(["x"]) == 0)
    chk("an empty change list does nothing", server._forget_results_for([]) == 0)

    print()
    print("6b) RESET ALSO THROWS AWAY THE PICTURES")
    # The cached stills, video frames and mesh renders only ever describe the run that produced
    # them. Left behind after a Reset they are dead weight — this cache reached 147 MB across
    # 53 cards in one session, including a 92 MB animated GIF the site had returned as a
    # "thumbnail".
    _cache = os.path.join(SANDBOX, "_thumb_cache")
    os.makedirs(_cache, exist_ok=True)
    for _n in ("a.jpg", "b.jpg", "c.jpg"):
        io.open(os.path.join(_cache, _n), "wb").write(b"x" * 32)
    server_state.BASE_DIR = SANDBOX
    chk("the cache starts with files in it", len(os.listdir(_cache)) == 3)
    gone = server._wipe_thumb_cache("test")
    chk("wiping reports what it removed", gone == 3, gone)
    chk("and the directory is actually gone", not os.path.isdir(_cache))
    chk("wiping an already-empty cache is harmless", server._wipe_thumb_cache("test") == 0)

    _reset_src = server_source()
    _reset = _reset_src[_reset_src.index("def _clear_run_log"):][:900]
    chk("Reset clears the pictures as well as the log", "_wipe_thumb_cache(" in _reset,
        "clearing the cards but keeping their pictures leaves the cache growing forever")

    print("\n7) EVERY PATH THAT CHANGES THE QUEUE goes through it")
    # BOTH FILES. The catalogue's routes moved into their own module, and reading only server.py
    # made this look like three regressions when nothing had regressed — the same shape as the
    # binding-cohesion check, and the reason a source-text assertion should name the SUBJECT it
    # is checking rather than one file that happens to contain it today.
    src = server_source()
    chk("saving the whole queue", "_forget_results_for(was_active ^ active_set" in src,
        "the symmetric difference is what makes it precise: added OR removed, nothing else")
    chk("toggling one model", "_forget_results_for([name]" in src)
    chk("deleting models", '_forget_results_for(names, why="deleted from the catalogue")' in src)
finally:
    server_state.BASE_DIR = _REAL_BASE
    server_state._RUN_LOG = _REAL_LOG
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
