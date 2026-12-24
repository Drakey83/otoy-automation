"""--resume-from: an interrupted run CONTINUES; it does not start a smaller new one.

WHY THIS EXISTS. A Windows restart killed a 1,135-model run 613 successes in (2026-08-25).
The app's startup rightly clears a run that died mid-generation — a card cannot say
"Generating…" forever — so the only choices were start over or run the leftovers as a
separate small run, and both threw away the picture of one run. --resume-from is the third
option, and every rule it depends on is asserted here by DRIVING it, not by reading it:

  * what counts as finished (and the one kind of "failure" that does not),
  * that the finished half comes back onto the board with its pictures and its timings,
  * that the run keeps its ORIGINAL start time, so the elapsed figure is the run's,
  * that the carried-over models are in model_list — the interface counts totals off it,
    and without them a resumed run reads as a small new one,
  * that a model queued again is NOT overwritten by its old verdict.
"""

import io
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + ("" if cond else f"   {extra}"))
    ok = ok and bool(cond)


import oa_dashboard as D                                                # noqa: E402

INTERRUPTED = {
    "start_time": "2026-08-25T05:47:16.801046",
    "results": {
        "Finished OK": {"status": "success", "queue_id": "j1",
                        "thumbnail_url": "https://cdn/a.jpg", "duration": 12.5},
        "Finished Bad": {"status": "failed", "error": "the site says: unsupported format"},
        "Crash Casualty": {"status": "failed",
                           "error": "Page.wait_for_timeout: Page crashed"},
        "Mid Flight": {"status": "success_pending"},
        "Never Started": {"status": "waiting"},
        "Ran Again": {"status": "failed", "error": "an old verdict"},
    },
    "model_types": {"Finished OK": "T2I", "Finished Bad": "T2V", "Ran Again": "I2V"},
    "timings": {"Finished OK": {"fill": 3.0}},
    "credit_balance_start": 4242,
}

_path = os.path.join(tempfile.gettempdir(), "otoy_test_resume_source.json")
json.dump(INTERRUPTED, io.open(_path, "w", encoding="utf-8"))

print("1) WHAT COUNTS AS FINISHED")
_done = D.finished_names_in(_path)
chk("a success and a real failure are finished",
    {"Finished OK", "Finished Bad"} <= _done)
chk("  a job still in flight when the process died is NOT",
    "Mid Flight" not in _done,
    "it may or may not have completed on the site; re-running is the honest answer, and "
    "dev credits are unlimited")
chk("  nor is one that never started", "Never Started" not in _done)
chk("  and NOR IS A FAILURE THAT WAS OUR OWN BROWSER DYING",
    "Crash Casualty" not in _done,
    "a crashed page answers every later call 'Page crashed' in milliseconds, so a run that "
    "loses its page marks whatever it touches next as failed at 0.0s — those models were "
    "never tried, and skipping them on resume drops them silently")
chk("an unreadable source resumes nothing rather than raising",
    D.finished_names_in(os.path.join(tempfile.gettempdir(), "no_such_resume.json")) == set())

print()
print("2) THE FINISHED HALF COMES BACK ONTO THE BOARD")
# The queue is what load_models would leave after filtering the finished names out, plus
# one model that IS being run again even though the old log has a verdict for it.
queue = [{"name": "Mid Flight", "type": "I2V"},
         {"name": "Never Started", "type": "T2A"},
         {"name": "Ran Again", "type": "I2V"}]
d = D.Dashboard(queue)
carried = d.seed_from_interrupted(_path)

chk("the finished results are carried over", carried == 2,
    f"carried {carried}; expected the two genuinely-finished ones")
chk("  with their pictures",
    d.results["Finished OK"].get("thumbnail_url") == "https://cdn/a.jpg",
    "a resumed run whose earlier half lost its thumbnails looks like a broken run")
chk("  and their timings", d.timings.get("Finished OK", {}).get("fill") == 3.0)
chk("  and their types", d.model_types.get("Finished OK") == "T2I")
chk("a crash casualty is NOT carried as a verdict",
    "Crash Casualty" not in d.results,
    "it is not finished, so it must come back as a queued model, not a failure")
chk("A MODEL QUEUED AGAIN KEEPS ITS NEW STATE",
    d.results["Ran Again"]["status"] == "waiting",
    "the old verdict overwrote the fresh queue entry, so the model would show a result it "
    "has not produced yet this run")
chk("the run keeps its ORIGINAL start time",
    d.start_time.isoformat().startswith("2026-08-25T05:47:16"),
    f"{d.start_time} — a resumed run that restarts its clock reports minutes of elapsed "
    f"time for a run that has been going for hours")
chk("  and the credit balance it started from", d.credit_balance_start == 4242)

print()
print("3) IT READS AS ONE RUN, NOT A SMALL NEW ONE")
# The writer's own expression, so this cannot pass while the file says something else.
_model_list = list(d.carried_over) + [m["name"] for m in d.models]
chk("model_list holds the carried-over models AND the queue",
    _model_list == ["Finished OK", "Finished Bad", "Mid Flight", "Never Started", "Ran Again"],
    f"{_model_list} — the interface counts Total/Remaining off this list, so leaving the "
    f"earlier half out makes a resumed 1,135-model run report as 461")
_src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
chk("  and the log writer really builds it that way",
    "'model_list': list(self.carried_over) + [m['name'] for m in self.models]" in _src,
    "the check above is then testing an expression this suite invented")

print()
print("4) THE QUEUE ITSELF IS FILTERED, ONCE, WHERE THE MODELS ARE READ")
_dash_src = _src
chk("load_models drops the finished names when resuming",
    "done = finished_names_in(PHASE.resume_from)" in _dash_src
    and "if m.get(\"name\") not in done" in _dash_src,
    "without this the resumed run would re-run everything it already did")
chk("  and it is read fresh on every pass, not snapshotted",
    _dash_src.index("done = finished_names_in(PHASE.resume_from)")
    > _dash_src.index("def load_models"),
    "a snapshot taken once cannot see a model that finishes while the run is going")
_eng = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the engine seeds the board BEFORE the first log write",
    "dashboard.seed_from_interrupted(PHASE.resume_from)" in _eng
    and _eng.index("dashboard.seed_from_interrupted(PHASE.resume_from)")
    < _eng.index("print(f\"Log file: {DASHBOARD_LOG_FILE}"),
    "otherwise the interface sees a run that looks like it started from zero")
chk("--resume-from is a real command-line option",
    '"--resume-from"' in _eng and "PHASE.resume_from = _args.resume_from" in _eng)

try:
    os.remove(_path)
except OSError:
    pass

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
