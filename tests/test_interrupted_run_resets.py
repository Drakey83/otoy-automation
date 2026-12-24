"""A run killed mid-generation is cleared away, exactly as Reset would.

A card sat animating "Generating..." thirteen minutes after the run behind it had been
killed. It reads as the app generating models unasked, because the card is the only thing
on screen saying anything about it.

Cancel tidies up its own in-flight model. This is the case nothing can handle from the
inside - a run killed outright (machine sleep, forced close, Task Manager, the app
restarted underneath it) never reaches any cleanup code, so its model stays marked running
for ever.

The whole log is cleared rather than just the stuck model, which is the user's own rule:
when models go back to the queue, Reset should have been pressed too. It is also more
honest - half-tidying leaves "2 succeeded" of ten with the rest queued, inviting the
reading that eight are still to come when the run is over and will never resume.

Works on a copy in a scratch directory; the real run log is never touched.
"""
import json, os, shutil, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def make_log(statuses):
    return {
        "start_time": "2026-08-02T22:55:00", "end_time": "",
        "results": {f"Model {i}": {"status": s, "error": "", "duration": 1.0}
                    for i, s in enumerate(statuses, 1)},
        "edit_results": {}, "phase": "main", "log": [],
        "model_list": [f"Model {i}" for i in range(1, len(statuses) + 1)],
        "model_types": {}, "credit_balance": None,
        "credit_balance_start": None, "credit_balance_env": None,
    }


# The repair reads and deletes BASE_DIR/run_log.json, so it is exercised against a
# temporary copy of the project path rather than the real file.
TMP = tempfile.mkdtemp(prefix="otoy_interrupted_")
RL = os.path.join(TMP, "run_log.json")


# THE REAL FUNCTION, not a copy of it.
#
# This suite used to contain its own hand-written version of the cleanup and test that. Every
# check passed against six lines that lived only in this file — so deleting the real cleanup
# from the app outright, or changing the single word it looks for, would not have failed
# anything here. The symptom it is supposed to guard is unmissable: every model that was
# mid-generation shows "Generating…" forever, on every launch, until someone clears it by hand.
#
# The app's version was inline inside startup, which is why a copy was written in the first
# place. It is a named function now, purely so this can call it.
sys.argv.append("--no-browser")          # importing server must not open a browser window
import server  # noqa: E402


def repair(log_data):
    """Write a log, run the APP'S OWN cleanup over it, report what happened."""
    with open(RL, "w", encoding="utf-8") as f:
        json.dump(log_data, f)
    stuck = server.tidy_interrupted_run(RL)
    return stuck, os.path.exists(RL)


try:
    print("1) a run killed mid-generation is cleared away")
    stuck, still_there = repair(make_log(["success", "success", "running",
                                          "waiting", "waiting"]))
    chk("the interrupted model is spotted", stuck == ["Model 3"], stuck)
    chk("and the whole log is cleared, as Reset would", not still_there,
        "leaving partial results invites 'the rest are still coming'")

    print("\n2) a run that FINISHED is left completely alone")
    stuck, still_there = repair(make_log(["success", "success", "failed"]))
    chk("nothing is treated as interrupted", stuck == [], stuck)
    chk("its results survive", still_there,
        "a finished run's results must not be wiped on every app start")

    print("\n3) a run stopped cleanly (nothing mid-flight) is also left alone")
    # What Cancel leaves behind now: its in-flight model already returned to waiting.
    stuck, still_there = repair(make_log(["success", "waiting", "waiting"]))
    chk("nothing looks interrupted", stuck == [], stuck)
    chk("and its results survive", still_there)

    print("\n4) an interrupted EDIT round counts too")
    d = make_log(["success"])
    d["edit_results"] = {"Model 1": {"status": "running", "error": "", "duration": None}}
    stuck, still_there = repair(d)
    chk("the edit round's stuck model is spotted", stuck == ["Model 1"], stuck)
    chk("and the log is cleared", not still_there)
finally:
    shutil.rmtree(TMP, ignore_errors=True)
    chk("the real run log was never touched", not os.path.exists(RL))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
