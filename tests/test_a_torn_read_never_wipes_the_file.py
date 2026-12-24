"""An unreadable file is never replaced by the empty default we fell back to.

THE SHAPE, WHICH FOUR LOADERS SHARED. Each one was paired with a saver that writes the cached
value back:

    load  -> file will not parse -> cache {}            (nobody is told)
    save  -> atomically write {} over the real file     (perfectly, durably)

The write side of this app is genuinely bulletproof — `atomic_write_json` does mkstemp in the
target directory, fsync, `os.replace`, ten lock retries, and raises rather than pretending. The
read side could still hand it nothing to write, and the better the writer, the more reliably the
loss is committed.

What was at stake per file: every numeric field limit the system has paid for with failed
generations (shared across all three environments, no backup); every measured per-model credit
cost; the 1,147-model catalogue; and every interface preference including theme and window
bounds. None of it looks like corruption afterwards — an empty catalogue looks like the app
forgot every model.

`learned_constraints`' saver carried a comment describing this exact loss — "the reader swallows
the parse error and returns {}, so the next save would replace months of learning with a single
entry behind one printed line nobody sees" — and then did it. Only the torn-WRITE half had ever
been fixed.

WHY NO TEST CAUGHT IT. `tests/test_atomic_writes.py` is thorough and drives the failure at the
one instant that matters — but it only ever tests WRITING. Nothing in the suite had ever handed a
loader a truncated file. This does.

MISSING IS NOT UNREADABLE, and that distinction is what makes the fix usable rather than
obstructive: a file that does not exist yet is ordinary (first run, fresh checkout) and must still
get a default and save normally. Both halves are checked here, because a guard that also blocks
the ordinary case gets removed within a week.
"""
import io
import json
import os
import shutil
import sys
import tempfile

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


import environment_config as ec                                          # noqa: E402

TORN = '{"Real Model": {"steps": {"max": 50}}, "Another"'    # a genuinely half-written file


print("1) THE SHARED READER TELLS THE TWO CASES APART")
tmp = tempfile.mkdtemp(prefix="otoy_torn_")
try:
    missing = os.path.join(tmp, "not_here.json")
    val, safe = ec.read_json(missing, {"models": []})
    chk("a file that does not exist gives the default", val == {"models": []}, str(val))
    chk("  and is SAFE to write — there is nothing to lose", safe is True)

    good = os.path.join(tmp, "good.json")
    io.open(good, "w", encoding="utf-8").write('{"a": 1}')
    val, safe = ec.read_json(good, {})
    chk("a readable file gives its contents", val == {"a": 1}, str(val))
    chk("  and is safe to write", safe is True)

    torn = os.path.join(tmp, "torn.json")
    io.open(torn, "w", encoding="utf-8").write(TORN)
    val, safe = ec.read_json(torn, {})
    chk("a file that will not parse gives the default so work can continue", val == {}, str(val))
    chk("  but is NOT safe to write over", safe is False,
        "this is the whole fix — the caller must refuse to save")
    chk("  and the damaged bytes are preserved beside it",
        os.path.exists(torn + ".corrupt"), "the only copy of the data is gone otherwise")
    chk("  and the original is left in place, not moved",
        os.path.exists(torn), "a later run that CAN read it should still find it")

    # Preserved ONCE. A repeat must not overwrite the first, most-recoverable copy with a
    # later, possibly worse one.
    io.open(torn + ".corrupt", "w", encoding="utf-8").write("FIRST COPY")
    ec.read_json(torn, {})
    chk("  and a second failure does not overwrite the first copy",
        io.open(torn + ".corrupt", encoding="utf-8").read() == "FIRST COPY")
finally:
    shutil.rmtree(tmp, ignore_errors=True)


print("\n2) EVERY LOADER THAT CACHES-AND-SAVES REFUSES TO WRITE AFTER A TORN READ")
# Driven against the REAL loaders and the REAL savers, in a sandbox. Each case writes a
# half-finished file, loads it, asks the saver to record something, and then checks that what is
# on disk is still the half-finished file rather than a one-entry replacement.
import oa_model_knowledge as mk                                          # noqa: E402

CASES = []

# learned_constraints — every field limit paid for with a failed generation
sandbox = tempfile.mkdtemp(prefix="otoy_torn_lc_")
lc = os.path.join(sandbox, "learned_constraints.json")
io.open(lc, "w", encoding="utf-8").write(TORN)
_real_path_fn = mk._learned_constraints_path
try:
    mk._learned_constraints_path = lambda: lc
    mk._LEARNED_CONSTRAINTS = None
    mk._load_learned_constraints()
    mk._save_learned_constraint("Probe", "Steps", {"max": 4})
    after = io.open(lc, encoding="utf-8").read()
    chk("learned_constraints is not replaced by a one-entry file", after == TORN,
        f"on disk now: {after[:70]!r}")
finally:
    mk._learned_constraints_path = _real_path_fn
    mk._LEARNED_CONSTRAINTS = None
    mk._LEARNED_CONSTRAINTS_SAFE = True
    shutil.rmtree(sandbox, ignore_errors=True)

# model costs — every measured per-model credit cost
sandbox = tempfile.mkdtemp(prefix="otoy_torn_mc_")
mc = os.path.join(sandbox, "model_costs.json")
io.open(mc, "w", encoding="utf-8").write(TORN)
_real_costs = mk.COSTS_FILE
try:
    mk.COSTS_FILE = mc
    mk._MODEL_COSTS = None
    mk.load_model_costs()
    mk._MODEL_COSTS["Probe"] = {"cost": 1}
    mk._save_model_costs()
    after = io.open(mc, encoding="utf-8").read()
    chk("model costs are not replaced by a one-entry file", after == TORN,
        f"on disk now: {after[:70]!r}")
finally:
    mk.COSTS_FILE = _real_costs
    mk._MODEL_COSTS = None
    mk._MODEL_COSTS_SAFE = True
    shutil.rmtree(sandbox, ignore_errors=True)


# the master catalog — the record of every model ever found on ANY environment
import oa_learning as L                                                  # noqa: E402
sandbox = tempfile.mkdtemp(prefix="otoy_torn_hints_")
hints_file = os.path.join(sandbox, "model_hints.json")
io.open(hints_file, "w", encoding="utf-8").write(TORN)
_real_hints_file, _real_hints_cache, _real_hints_safe = L.HINTS_FILE, dict(L._HINTS_CACHE), L._HINTS_SAFE
try:
    L.HINTS_FILE = hints_file
    L._HINTS_CACHE.update(stamp=None, hints=None)
    h = L.load_hints()
    L.learn_from_failure(h, "Probe", "Unsupported file type. Supported formats: PNG.", 0)
    after = io.open(hints_file, encoding="utf-8").read()
    chk("model_hints is not replaced by a one-model file", after == TORN,
        f"on disk now: {after[:70]!r}")
finally:
    L.HINTS_FILE = _real_hints_file
    L._HINTS_CACHE.clear(); L._HINTS_CACHE.update(_real_hints_cache)
    L._HINTS_SAFE = _real_hints_safe
    shutil.rmtree(sandbox, ignore_errors=True)
import discover_models as dm                                             # noqa: E402

sandbox = tempfile.mkdtemp(prefix="otoy_torn_master_")
master = os.path.join(sandbox, "models_master.json")
io.open(master, "w", encoding="utf-8").write(TORN)
_real_master_fn = dm._env_cfg.master_models_file_path
try:
    dm._env_cfg.master_models_file_path = lambda: master
    in_memory = dm._load_master_catalog()
    dm._add_to_master_catalog(in_memory, {"name": "Probe [T2V]", "platform_name": "Probe",
                                          "type": "T2V"})
    after = io.open(master, encoding="utf-8").read()
    chk("the master catalog is not replaced by a one-model file", after == TORN,
        f"on disk now: {after[:70]!r}")
finally:
    dm._env_cfg.master_models_file_path = _real_master_fn
    shutil.rmtree(sandbox, ignore_errors=True)

# the scanner's catalogue — which stops rather than declining at the end
import auto_trainer as at                                                # noqa: E402

sandbox = tempfile.mkdtemp(prefix="otoy_torn_at_")
cat = os.path.join(sandbox, "models_discovered.json")
io.open(cat, "w", encoding="utf-8").write(TORN)
_real_cat = at.DISCOVERED_FILE
try:
    at.DISCOVERED_FILE = cat
    stopped = ""
    try:
        at.load_discovered()
    except SystemExit as e:
        stopped = str(e)
    chk("the scanner refuses to START on an unreadable catalogue",
        "could not be read" in stopped,
        "it would otherwise scan for hours and then decline to save: " + repr(stopped[:60]))
    chk("  and says where the preserved copy is", ".corrupt" in stopped)
finally:
    at.DISCOVERED_FILE = _real_cat
    shutil.rmtree(sandbox, ignore_errors=True)

# scheduled runs — and the Windows tasks that are pruned to match them
os.environ["OTOY_NO_TASK_SYNC"] = "1"          # never touch the real Windows task folder
import server                                                            # noqa: E402
import server_state                                                      # noqa: E402

sandbox = tempfile.mkdtemp(prefix="otoy_torn_sched_")
sched = os.path.join(sandbox, "schedules.json")
io.open(sched, "w", encoding="utf-8").write(TORN)
_real_sched = server_state._SCHEDULES
try:
    server_state._SCHEDULES = server._SCHEDULES = sched
    chk("an unreadable schedules file is reported as unreadable",
        server._schedules_are_readable() is False)
    chk("  and it still reads as an empty list, so the app starts",
        server.load_schedules() == [], str(server.load_schedules()))
    # _BadRequest, specifically, not Exception — it subclasses BaseException on purpose so the
    # endpoint handlers' blanket `except Exception` cannot swallow it into a 500. Catching
    # Exception here would let the refusal sail straight past this check.
    refused = False
    try:
        server._write_schedules([{"time": "09:00", "repeat": "daily"}])
    except server_state._BadRequest as e:
        refused = "could not be read" in str(e)
    chk("  and saving a schedule is refused, in words the user can act on", refused)
    after = io.open(sched, encoding="utf-8").read()
    chk("  so what is on disk is untouched", after == TORN, f"on disk now: {after[:70]!r}")

    # AND THE MORE EXPENSIVE HALF: the startup sync reconciles Windows' own task list against
    # this file and DEREGISTERS every task the file does not mention. An unreadable file reads
    # as no schedules, so without a gate the sync deletes the user's real scheduled runs — the
    # same deletion that has already happened twice here from a different cause.
    #
    # Driven for real, not read from the source. Two things have to be neutralised to get at
    # it: OTOY_NO_TASK_SYNC (set above, and it refuses FIRST — which is correct, and would
    # have masked this check entirely), and the real-file comparison, which this test's
    # sandbox path would otherwise trip. Both are lifted so the readability gate is the one
    # under test, and schedule_tasks.sync is replaced by a tripwire so that a regression
    # deletes nothing while proving it would have.
    import schedule_tasks as st                                          # noqa: E402
    pruned = []
    _saved_env = os.environ.pop("OTOY_NO_TASK_SYNC", None)
    _saved_real, _saved_sync = server._UI_SCHEDULES_REAL, st.sync
    try:
        server._UI_SCHEDULES_REAL = sched
        st.sync = lambda saved: pruned.append(saved) or {"registered": [], "removed": [],
                                                         "failed": []}
        reason = server._sync_schedule_tasks()
        chk("  and the startup task sync declines, naming the reason",
            reason == "unreadable", f"returned {reason!r}")
        chk("  so nothing is ever handed to the prune", pruned == [],
            f"sync was called with {pruned!r} — that call deregisters every task not in it")
    finally:
        server._UI_SCHEDULES_REAL, st.sync = _saved_real, _saved_sync
        if _saved_env is not None:
            os.environ["OTOY_NO_TASK_SYNC"] = _saved_env
finally:
    server_state._SCHEDULES = server._SCHEDULES = _real_sched
    shutil.rmtree(sandbox, ignore_errors=True)


print("\n3) AND THE ORDINARY CASE STILL SAVES")
# A guard that also blocks the normal path is a guard somebody deletes. This is the control.
sandbox = tempfile.mkdtemp(prefix="otoy_ok_mc_")
mc = os.path.join(sandbox, "model_costs.json")
io.open(mc, "w", encoding="utf-8").write('{"Existing": {"cost": 7}}')
_real_costs = mk.COSTS_FILE
try:
    mk.COSTS_FILE = mc
    mk._MODEL_COSTS = None
    mk.load_model_costs()
    mk._MODEL_COSTS["Probe"] = {"cost": 1}
    mk._save_model_costs()
    after = json.load(io.open(mc, encoding="utf-8"))
    chk("a readable file still accepts a new entry", "Probe" in after, str(after)[:80])
    chk("  and keeps what was already there", after.get("Existing") == {"cost": 7}, str(after)[:80])
finally:
    mk.COSTS_FILE = _real_costs
    mk._MODEL_COSTS = None
    mk._MODEL_COSTS_SAFE = True
    shutil.rmtree(sandbox, ignore_errors=True)

sandbox = tempfile.mkdtemp(prefix="otoy_ok_sched_")
sched = os.path.join(sandbox, "schedules.json")
io.open(sched, "w", encoding="utf-8").write('[{"time": "07:00", "repeat": "daily"}]')
_real_sched = server_state._SCHEDULES
try:
    server_state._SCHEDULES = server._SCHEDULES = sched
    server._write_schedules(server.load_schedules() + [{"time": "09:00", "repeat": "once"}])
    after = json.load(io.open(sched, encoding="utf-8"))
    chk("a readable schedules file still accepts a new schedule", len(after) == 2, str(after))
finally:
    server_state._SCHEDULES = server._SCHEDULES = _real_sched
    shutil.rmtree(sandbox, ignore_errors=True)


print("\n4) NO LOADER STILL DEGRADES SILENTLY")
# THE CLASS, NOT THE FOUR INSTANCES. Any loader that falls back to an empty default on a parse
# error is a candidate for this bug; whether it IS the bug depends on what happens next, which
# only a person can judge. So the rule is not "never do this" — it is "having done this, say
# why it is safe", in a `# torn-read-ok:` note on the spot.
#
# Requiring the note rather than banning the shape is deliberate. Four of the sites this first
# found are genuinely fine (a progress bar's position, two read-only lookups, a ship-with-the-app
# cache nothing writes) and a check that failed on those would have been switched off inside a
# week. What it actually catches is a NEW loader added without anyone thinking about the save
# that pairs with it — which is precisely how all four originals got here.
#
# The note has to be a sentence. A bare marker is a way of not answering the question.
import re                                                                # noqa: E402

SUSPECT = re.compile(
    r"except[^\n]*:\s*\n(?P<body>(?:[ \t]*#[^\n]*\n)*)[ \t]*"
    r"(?:pass\b|[A-Za-z_][\w.]*\s*=\s*(?:\{\}|\[\]|None))", re.M)
watched = {"oa_model_knowledge.py", "discover_models.py", "environment_config.py",
           "otoy_automation.py", "server.py", "oa_watcher.py", "auto_trainer.py"}
offenders = []
exempt = 0
for fn in sorted(watched):
    body = io.open(os.path.join(BASE, fn), encoding="utf-8").read()
    for m in SUSPECT.finditer(body):
        window = body[max(0, m.start() - 400):m.start()]
        if "json.load" not in window and "read_json" not in window:
            continue                      # not a JSON read at all
        note = m.group("body")
        if "read_json" in window and "torn-read-ok" not in note:
            continue                      # already routed through the guarded reader
        line = body[:m.start()].count("\n") + 1
        reason = "".join(note.split("torn-read-ok:")[1:]).replace("#", " ")
        if len(reason.split()) >= 8:
            exempt += 1
            continue
        offenders.append(f"{fn}:{line}"
                         + (" (the note is too short to be a reason)" if note.count("torn-read-ok")
                            else ""))
chk(f"every loader that falls back to an empty default has been thought about "
    f"({exempt} justified, {len(offenders)} not)",
    not offenders, "; ".join(offenders)
    + " — either route it through environment_config.read_json so the paired saver can refuse, "
      "or write a '# torn-read-ok:' note there saying what makes it safe")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
