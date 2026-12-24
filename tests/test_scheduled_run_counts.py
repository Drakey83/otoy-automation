"""A run's figures must describe THAT RUN, not whatever is sitting in the queue.

Reported after a scheduled run: 9 models were scheduled, all 9 succeeded, and the
dashboard reported "Total 15 · Remaining 7 · 8 succeeded". It read exactly like a run
that had died two-thirds of the way through, and it was believed to be one.

Nothing had gone wrong with the run. The figures were counted against whatever happened
to be active in the queue at the time, which is only the same list when the run was
started by pressing Start Run. A scheduled run carries its own list — the Quick Group or
custom set chosen when the schedule was made — and comparing one to the other went wrong
in both directions at once:

  * six queue entries the run was never asked to touch were counted as still to do, and
  * a model that WAS in the run but is not in the visible queue was invisible to the
    count, so nine successes were reported as eight.

The run log records the list it was given, and that is what the figures must follow.

The log is stubbed in the browser rather than written to disk, so this touches none of
the real run state.
"""
import asyncio, json, os, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import environment_config as env_cfg  # noqa: E402
import server  # noqa: E402
# The redirectable paths live in server_state, which is the ONLY place holding them:
# more than one module reads each, so rebinding one module's copy leaves the others
# pointed at the real files.
import server_state

PORT = 8811
PREFS = os.path.join(SCRATCH, "ui_prefs_counts.json")
CATALOG = os.path.join(SCRATCH, "models_counts.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))

# 15 models in the queue, standing in for the dashboard the user was looking at.
data = json.load(open(env_cfg.models_file_path(), encoding="utf-8"))
models = [m for m in data.get("models", []) if not m.get("hidden")]
for i, m in enumerate(models):
    m["active"] = i < 15
data["models"] = models
json.dump(data, open(CATALOG, "w", encoding="utf-8"))
env_cfg.models_file_path = lambda *a, **k: CATALOG
server_state._UI_PREFS = PREFS
# Point the schedule store at an empty file of our own. Starting the server syncs
# schedules.json into Windows Task Scheduler, so without this a test run would reach
# out and re-register the user's REAL schedules as a side effect of merely importing.
SCHED = os.path.join(SCRATCH, "sch_counts.json")
json.dump([], open(SCHED, "w", encoding="utf-8"))
# BOTH NAMES. server.py re-imports _SCHEDULES, so patching server's copy alone used to
# be enough — nothing in server_state read it back. The schedules lock does now (it
# resolves the path on every acquire, so a test's isolated copy is what gets guarded),
# which means server_state's binding is live and this suite would otherwise lock and
# read the user's REAL schedules.json. test_structural_budget catches exactly this.
server_state._SCHEDULES = server._SCHEDULES = SCHED
server.PORT = PORT

QUEUE = [m["name"] for m in models if m.get("active")]
# The scheduled run: six of the queue's models, plus THREE it does not contain at all —
# the case that made nine successes report as eight.
RAN = QUEUE[:6] + ["Veed - Lipsync", "Some Model Not In The Queue", "Another Absent One"]

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def stub_log(statuses):
    """A run_log.json for a run over RAN, with the given per-model statuses."""
    return {
        "start_time": "2026-08-01T09:31:00", "end_time": "2026-08-01T09:45:00",
        "results": {n: {"status": s, "error": "", "duration": 12.0}
                    for n, s in zip(RAN, statuses)},
        "edit_results": {}, "phase": "complete", "log": [],
        "model_list": RAN, "model_types": {},
        "credit_balance": None, "credit_balance_start": None,
        "credit_balance_env": None,
    }


async def metrics(pg):
    """The four/six figures across the top, read by their own labels."""
    return await pg.evaluate("""() => {
      const out = {}
      for (const el of document.querySelectorAll('div')) {
        const kids = el.children
        if (kids.length < 2) continue
        const label = (kids[0].textContent || '').trim().toUpperCase()
        if (!['TOTAL','STARTED','CONFIRMED','FAILED','REMAINING'].includes(label)) continue
        const num = (kids[1].textContent || '').trim()
        if (/^\\d+$/.test(num) && !(label in out)) out[label] = parseInt(num, 10)
      }
      return out
    }""")


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()

        async def page_with(log):
            pg = await b.new_page(viewport={"width": 1600, "height": 1000})
            # Serve our own run log in place of the real one — nothing on disk is touched.
            async def handler(route):
                await route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(log))
            await pg.route("**/run_log.json*", handler)
            await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
            await pg.wait_for_timeout(2600)
            for _ in range(5):
                if await pg.locator("div.fixed.inset-0").count() == 0:
                    break
                await pg.evaluate("""() => {
                    const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
                    if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
                }""")
                await pg.wait_for_timeout(600)
            await pg.wait_for_timeout(700)
            return pg

        # 1. The reported case: every model in the scheduled run succeeded.
        pg = await page_with(stub_log(["success"] * len(RAN)))
        m = await metrics(pg)
        print(f"  queue holds {len(QUEUE)}, the run covered {len(RAN)} — reported: {m}")
        chk("Total is the RUN's size, not the queue's",
            m.get("TOTAL") == len(RAN), (m.get("TOTAL"), len(RAN), len(QUEUE)))
        chk("a fully successful run has nothing Remaining",
            m.get("REMAINING") == 0, m.get("REMAINING"))
        chk("models outside the queue still count as confirmed",
            m.get("CONFIRMED") == len(RAN), (m.get("CONFIRMED"), len(RAN)))
        chk("nothing is reported as failed", m.get("FAILED") == 0, m.get("FAILED"))
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "counts_all_success.png"))
        await pg.close()

        # 2. A run that genuinely is part-done must still say so — the fix must not
        #    simply force Remaining to zero.
        part = ["success"] * 4 + ["failed"] + ["waiting"] * (len(RAN) - 5)
        pg = await page_with(stub_log(part))
        m = await metrics(pg)
        print(f"  part-done run reported: {m}")
        chk("a part-done run still reports what is left",
            m.get("REMAINING") == len(RAN) - 5, (m.get("REMAINING"), len(RAN) - 5))
        chk("and reports the real failure", m.get("FAILED") == 1, m.get("FAILED"))
        chk("Total is still the run's size", m.get("TOTAL") == len(RAN), m.get("TOTAL"))
        await pg.close()

        # 3. A run killed before anything happened must not go on being reported.
        #    Reported live: a run stopped a minute in (the environment was down) left
        #    67 models recorded as 'waiting', and the idle dashboard showed
        #    "Total 67 · Remaining 67" over a 15-card queue — 67 jobs still to do,
        #    with nothing running and nothing that had ever run.
        killed = stub_log([])
        killed["results"] = {n: {"status": "waiting", "error": "", "duration": None}
                             for n in RAN}
        killed["results"][RAN[0]] = {"status": "running", "error": "", "duration": None}
        killed["phase"] = "main"
        pg = await page_with(killed)
        m = await metrics(pg)
        print(f"  killed-before-anything-ran reported: {m}")
        chk("an abandoned run does not keep reporting itself",
            m.get("TOTAL") == len(QUEUE), (m.get("TOTAL"), len(QUEUE), len(RAN)))
        chk("and does not claim its models are still to do",
            m.get("REMAINING") == len(QUEUE), m.get("REMAINING"))
        await pg.close()

        # 3b. A run that got PART way and was then stopped is still the subject — it
        #     really did do that work, and hiding it would be its own dishonesty.
        part_killed = stub_log([])
        part_killed["results"] = {n: {"status": "waiting", "error": "", "duration": None}
                                  for n in RAN}
        for n in RAN[:3]:
            part_killed["results"][n] = {"status": "success", "error": "", "duration": 9.0}
        pg = await page_with(part_killed)
        m = await metrics(pg)
        print(f"  killed-after-3-ran reported: {m}")
        chk("a partly-done run IS still reported against its own list",
            m.get("TOTAL") == len(RAN), (m.get("TOTAL"), len(RAN)))
        chk("with the work it actually did", m.get("CONFIRMED") == 3, m.get("CONFIRMED"))
        await pg.close()

        # 4. With no run yet, the figures fall back to the queue — otherwise a fresh
        #    dashboard would show a Total of zero.
        empty = stub_log([])
        empty["model_list"] = []
        empty["results"] = {}
        pg = await page_with(empty)
        m = await metrics(pg)
        print(f"  no run yet reported: {m}")
        chk("with no run recorded, Total falls back to the queue",
            m.get("TOTAL") == len(QUEUE), (m.get("TOTAL"), len(QUEUE)))
        await pg.close()
        await b.close()


os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)
    print("\n  cleaned up")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
