"""The run log is written once a second, not eight times a model — and nothing is lost.

WHAT THIS IS ABOUT. Every status, timing, generation id, thumbnail note, thumbnail url, local
thumb and local clip used to rewrite the ENTIRE run log: every result, every log line, the model
list, the type map and a per-model costs lookup, at indent=2. Roughly eight times per model. On a
1,147-model run that file grows to around 1.9 MB, so it is some nine thousand full rewrites on
the engine's own thread, colliding with the interface downloading the same file every two
seconds.

THE ONLY THING THAT MAKES BATCHING SAFE IS THAT NOTHING IS LOST, and that is what this checks.
Every write serialises current state rather than a delta, so folding ten saves into one loses
nothing by construction — but "by construction" is the kind of claim that stops being true when
somebody adds an eleventh call site. So:

  * a burst of updates still ends with every one of them on disk;
  * a phase change is never batched, because the server reads it to decide whether the edit
    round starts, and a second's delay is a second of reading the old phase;
  * the flush is registered for interpreter exit, which is what covers the tail of a run.

Deliberately NOT checked: that exactly N writes happen for M updates. That is the implementation,
not the promise, and pinning it would make the timing window untunable.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import oa_dashboard  # noqa: E402

SANDBOX = tempfile.mkdtemp(prefix="otoy_coalesce_")
LOG = os.path.join(SANDBOX, "run_log.json")
_REAL = oa_dashboard.DASHBOARD_LOG_FILE
oa_dashboard.DASHBOARD_LOG_FILE = LOG

MODELS = [{"name": f"Model {i}", "type": "T2V"} for i in range(1, 6)]


def on_disk():
    """What the file says right now, or None if it has not been written yet."""
    if not os.path.exists(LOG):
        return None
    with io.open(LOG, encoding="utf-8") as fh:
        return json.load(fh)


def writes_during(fn):
    """How many times the real writer ran while fn() executed."""
    n = {"count": 0}
    real = oa_dashboard.Dashboard._write_log_now

    def counting(self):
        n["count"] += 1
        return real(self)

    oa_dashboard.Dashboard._write_log_now = counting
    try:
        fn()
    finally:
        oa_dashboard.Dashboard._write_log_now = real
    return n["count"]


try:
    print("1) A BURST OF UPDATES IS NOT A BURST OF WRITES")
    d = oa_dashboard.Dashboard(MODELS)
    burst = writes_during(lambda: [d.update(m["name"], "running") for m in MODELS])
    chk(f"five updates in a row cost fewer than five writes ({burst})", burst < 5,
        f"{burst} writes for 5 updates — the batching is not doing anything")

    print("\n2) AND NOTHING IS LOST — the point of the whole thing")
    # The tail is the dangerous part: the last update lands inside the quiet window, so it is
    # the one a naive batcher drops.
    d.update("Model 5", "success", duration=12.0)
    d.flush_log()
    disk = on_disk()
    chk("the file exists after a flush", disk is not None)
    if disk:
        chk("  every model in the queue is present", len(disk["results"]) == len(MODELS),
            sorted(disk["results"]))
        chk("  and the LAST update is the one on disk",
            disk["results"]["Model 5"]["status"] == "success",
            disk["results"].get("Model 5"))
        chk("  with its detail intact", disk["results"]["Model 5"]["duration"] == 12.0,
            disk["results"].get("Model 5"))

    print("\n3) A PHASE CHANGE IS NEVER BATCHED")
    # The server polls this to decide whether the edit round starts. Batching it means a window
    # in which the server reads the previous phase and either starts nothing or starts twice.
    d.update("Model 1", "success")           # opens the quiet window
    n = writes_during(lambda: d.set_phase("draining"))
    chk("setting the phase writes immediately", n == 1, f"{n} writes")
    disk = on_disk()
    chk("  and the new phase is on disk at once", (disk or {}).get("phase") == "draining",
        (disk or {}).get("phase"))

    print("\n4) THE QUIET WINDOW REALLY DOES EXPIRE")
    # Otherwise "batched" would mean "written once and then never again", which is the failure
    # this whole file would not otherwise notice.
    d.update("Model 2", "success")
    # A BOUNDED WAIT, deliberately not `_COALESCE_S + a bit`. Reading the window out of the
    # thing under test means a change that widens it makes this suite HANG rather than fail —
    # and a suite that hangs is worse than one that is wrong, because the runner's timeout kills
    # it after three minutes with no finding and the engine left mutated on disk. Verified: that
    # is exactly what happened the first time this was mutation-proven.
    time.sleep(min(oa_dashboard.Dashboard._COALESCE_S, 2.0) + 0.15)
    n = writes_during(lambda: d.update("Model 3", "success"))
    chk("an update after the window writes straight away", n == 1, f"{n} writes")
    disk = on_disk()
    chk("  and both models are on disk",
        (disk or {})["results"]["Model 2"]["status"] == "success"
        and (disk or {})["results"]["Model 3"]["status"] == "success",
        {k: v["status"] for k, v in (disk or {}).get("results", {}).items()})

    print("\n5) THE FLUSH IS REGISTERED FOR EXIT")
    # This is what covers the tail of a real run: the process ends a moment after the last
    # status update, and without this the coalesced write never happens.
    src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
    chk("the constructor registers a flush at exit",
        "_atexit.register(self.flush_log)" in src,
        "without it, a run that ends inside the quiet window loses its last update")
    chk("  and flushing when nothing is pending is harmless",
        writes_during(lambda: (d.flush_log(), d.flush_log())) == 0,
        "a flush with nothing outstanding must not write")
finally:
    oa_dashboard.DASHBOARD_LOG_FILE = _REAL
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
