"""A scheduled run must put the QUEUE in step with itself before it starts.

The failure this prevents: a schedule set to run a Quick Group resolved 9 models and ran
all 9 successfully, while the dashboard went on showing a different, 15-model queue. Every
figure on screen was then counted against the wrong list - "Total 15 - Remaining 7 -
8 succeeded" for a run that had in fact finished everything it was asked to do. It looked
exactly like a run that had died partway through.

Leaving the queue alone was deliberate once, on the reasoning that it was the user's own
setup. The cost was a dashboard that described a different run from the one happening.

Everything here works on COPIES in the scratch folder. The real catalog is never opened
for writing.
"""
import json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import run_scheduled  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


CATALOG = os.path.join(SCRATCH, "models_sync.json")


def build_catalog(active_names, all_names, hidden_names=()):
    models = [{"name": n, "active": n in active_names, "hidden": n in hidden_names}
              for n in all_names]
    with open(CATALOG, "w", encoding="utf-8") as f:
        json.dump({"models": models}, f, indent=2)


def read_catalog():
    with open(CATALOG, encoding="utf-8") as f:
        return json.load(f)["models"]


def run_sync(names):
    lines = []
    missing, previous = run_scheduled.sync_queue_to_run(names, lines.append)
    return missing, previous, lines


# Point the module at our copy, never the real catalog.
run_scheduled.env_cfg.models_file_path = lambda *a, **k: CATALOG

QUEUE = [f"Queue Model {i}" for i in range(1, 16)]          # the 15 on the dashboard
EXTRA = ["Veed - Lipsync", "Group Only Model"]              # in the run, NOT in the queue
ALL = QUEUE + EXTRA

print("\n1) the reported case — a group run that shares only some models with the queue")
build_catalog(active_names=set(QUEUE), all_names=ALL)
RAN = QUEUE[:7] + EXTRA
missing, previous, lines = run_sync(RAN)
after = read_catalog()
active_after = {m["name"] for m in after if m["active"]}
chk("the queue becomes exactly the run's list", active_after == set(RAN),
    sorted(active_after ^ set(RAN)))
chk("queue entries the run doesn't use are cleared",
    not (active_after & set(QUEUE[7:])), sorted(active_after & set(QUEUE[7:])))
chk("models the run needs are queued even if they weren't before",
    set(EXTRA) <= active_after, sorted(set(EXTRA) - active_after))
chk("nothing is reported missing when everything exists", missing == [], missing)
chk("the previous queue is handed back, not silently lost",
    set(previous) == set(QUEUE), len(previous))

print("\n2) a model the run needs but which is hidden gets un-hidden")
build_catalog(active_names=set(), all_names=ALL, hidden_names={"Veed - Lipsync"})
missing, _prev, lines = run_sync(["Veed - Lipsync", "Queue Model 1"])
after = {m["name"]: m for m in read_catalog()}
chk("a hidden model the run needs is un-hidden",
    after["Veed - Lipsync"]["hidden"] is False, after["Veed - Lipsync"])
chk("and it is active", after["Veed - Lipsync"]["active"] is True, after["Veed - Lipsync"])

print("\n3) a name the catalog has never heard of is REPORTED, not silently dropped")
build_catalog(active_names=set(QUEUE), all_names=ALL)
missing, _prev, lines = run_sync(["Queue Model 1", "A Model That Does Not Exist"])
chk("the unknown name comes back as missing", missing == ["A Model That Does Not Exist"],
    missing)
chk("and it is written to the log where it can be seen",
    any("NOT IN CATALOG" in ln for ln in lines), lines)
chk("the models that DO exist are still queued",
    {m["name"] for m in read_catalog() if m["active"]} == {"Queue Model 1"},
    {m["name"] for m in read_catalog() if m["active"]})

print("\n4) an already-correct queue is left alone")
build_catalog(active_names={"Queue Model 1", "Queue Model 2"}, all_names=ALL)
before_raw = open(CATALOG, encoding="utf-8").read()
missing, _prev, lines = run_sync(["Queue Model 1", "Queue Model 2"])
chk("a queue that already matches is not rewritten",
    open(CATALOG, encoding="utf-8").read() == before_raw)
chk("and nothing is reported missing", missing == [], missing)

print("\n5) the queue the user built is handed back when the run is over")
build_catalog(active_names=set(QUEUE), all_names=ALL, hidden_names={"Group Only Model"})
RAN = QUEUE[:3] + EXTRA
_missing, previous, _lines = run_sync(RAN)
mid = read_catalog()
chk("during the run the queue is the run's list",
    {m["name"] for m in mid if m["active"]} == set(RAN))
chk("and a hidden model the run needed was un-hidden",
    {m["name"]: m for m in mid}["Group Only Model"]["hidden"] is False)

# What the finally block does when the run ends — including after a crash, which is
# why it lives in a finally and not after the happy path.
run_scheduled.sync_queue_to_run(previous, lambda *_: None, unhide=False,
                                what="the queue you had before")
back = read_catalog()
chk("afterwards the user's own queue is back",
    {m["name"] for m in back if m["active"]} == set(QUEUE),
    sorted({m["name"] for m in back if m["active"]} ^ set(QUEUE)))
chk("restoring does NOT re-hide what the run un-hid",
    {m["name"]: m for m in back}["Group Only Model"]["hidden"] is False,
    "a restore that changed visibility would not be a restore")

print("\n6) a missing catalog cannot crash the run")
if os.path.exists(CATALOG):
    os.remove(CATALOG)
missing, previous, lines = run_sync(["Queue Model 1"])
chk("everything is reported missing rather than raising",
    missing == ["Queue Model 1"] and previous == [], (missing, previous))

for f in (CATALOG,):
    if os.path.exists(f):
        os.remove(f)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
