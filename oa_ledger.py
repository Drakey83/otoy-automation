"""The submission ledger: one permanent line per press of Create, and per job it produced.

Console logs rotate and get overwritten. A double-charge is exactly the thing you find out
about days later, so this has to still be readable then.

It exists because a real double-create could only be diagnosed by querying the site's
generations API and comparing epoch-milliseconds embedded in queue job ids —
job_1785706529996 and job_1785706528372, 1.6s apart, one requested run. Nothing in our own
logs recorded that a second press had happened. That is now recorded here at the moment it
happens, by the code that does it.

One JSON object per line, appended, never rewritten:
    {"t": iso, "event": "create_press",  "model": ..., "phase": ..., "press": 2,
     "caller": "resubmit_guard"}
    {"t": iso, "event": "queue_job",     "model": ..., "job_id": "job_...", ...}
    {"t": iso, "event": "DOUBLE_SUBMIT", "model": ..., "job_ids": [...],
     "gap_seconds": 1.62}

Lives beside the run logs — %LOCALAPPDATA% on an install — so it survives uninstall and
reinstall the way they do.

WHY THIS IS ITS OWN FILE. Two callers that have nothing else in common both need to write a
line: the run engine, and the window/tray code that records when a browser window is hidden.
Leaving the writer in otoy_automation.py meant the window module would have had to import
the engine back, which is the circular import tests/test_binding_cohesion.py refuses — for
good reason, since it is how a moved function ends up reading a stale copy of a global. A
leaf module both can depend on costs nothing and breaks the cycle.

Deliberately only the WRITER lives here. _ledger_press and _ledger_queue_scan stay in the
engine: they read which model is currently running and which phase this is, and those are
run-varying globals that must not be split from the code that sets them.
"""
import json
import os as _os
from datetime import datetime

import environment_config as _env_cfg

# Fallback root for the ledger when the per-user config dir cannot be used. Mirrors the
# engine's own artifacts root — all runtime output under one gitignored folder rather than
# scattered across the project root.
_ARTIFACTS_DIR = _env_cfg.ARTIFACTS_DIR       # one name, shared (B48)


def _ledger_path():
    # A TEST MUST NOT WRITE INTO THE FILE IT IS TESTING. This ledger's whole purpose is to be
    # readable days later when a real double charge is being investigated, and the end-to-end suite
    # was appending probe rows — including a fabricated double-press warning for a model that does
    # not exist — straight into the live file, interleaved with the day's real submissions. The one
    # artefact whose value is that you can trust it, made untrustworthy by the thing checking it.
    #
    # An env var rather than a flag passed down through six call sites: the ledger is written from
    # deep inside the run and the writer has no idea a test is happening.
    override = _os.environ.get("OTOY_LEDGER_DIR")
    if override:
        try:
            _os.makedirs(override, exist_ok=True)
            return _os.path.join(override, "submissions.jsonl")
        except OSError:
            return None
    try:
        d = _os.path.join(_env_cfg.CONFIG_DIR, "logs")
        _os.makedirs(d, exist_ok=True)
    except Exception:
        d = _os.path.join(_ARTIFACTS_DIR, "logs")
        try:
            _os.makedirs(d, exist_ok=True)
        except OSError:
            return None
    return _os.path.join(d, "submissions.jsonl")


def _ledger(event, model=None, **fields):
    """Append one line to the submission ledger. Never raises, never blocks a
    run — a diagnostic that can break the thing it diagnoses is worse than none."""
    try:
        rec = {"t": datetime.now().isoformat(timespec="milliseconds"), "event": event}
        if model:
            rec["model"] = model
        rec.update(fields)
        p = _ledger_path()
        if not p:
            return
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        pass
