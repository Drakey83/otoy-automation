"""Schedule management: every schedule reachable, per-row cancel, clear-all (including
the Windows tasks), and the calendar colouring already-run days differently.

Seeds four schedules covering each state: upcoming, ran-ok, ran-with-failures, paused,
and a past one-off that never ran. Isolated schedules file, spare port.
"""
import asyncio, datetime as dt, json, os, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import server  # noqa: E402
# The redirectable paths live in server_state, which is the ONLY place holding them:
# more than one module reads each, so rebinding one module's copy leaves the others
# pointed at the real files.
import server_state
import schedule_tasks as st  # noqa: E402

PORT = 8777
PREFS = os.path.join(SCRATCH, "ui_prefs_mgmt.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
SCHED = os.path.join(SCRATCH, "sch_mgmt.json")
server_state._UI_PREFS = PREFS
# BOTH NAMES. server.py re-imports _SCHEDULES, so patching server's copy alone used to
# be enough — nothing in server_state read it back. The schedules lock does now (it
# resolves the path on every acquire, so a test's isolated copy is what gets guarded),
# which means server_state's binding is live and this suite would otherwise lock and
# read the user's REAL schedules.json. test_structural_budget catches exactly this.
server_state._SCHEDULES = server._SCHEDULES = SCHED
server.PORT = PORT

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False

today = dt.date.today()
yesterday = today - dt.timedelta(days=1)
two_days = today - dt.timedelta(days=2)
tomorrow = today + dt.timedelta(days=1)
IDS = ["mgmt_upcoming", "mgmt_ranok", "mgmt_ranfail", "mgmt_paused", "mgmt_missed"]

SEED = [
    {"id": "mgmt_upcoming", "label": "Upcoming run", "env": "dev",
     "date": tomorrow.isoformat(), "time": "02:00", "repeat": "once",
     "source": "active", "enabled": True},
    {"id": "mgmt_ranok", "label": "Ran fine", "env": "dev",
     "date": yesterday.isoformat(), "time": "02:00", "repeat": "once",
     "source": "active", "enabled": True,
     "last_run": {"at": f"{yesterday.isoformat()}T02:05:00", "succeeded": 9, "failed": 0, "ok": True}},
    {"id": "mgmt_ranfail", "label": "Ran with failures", "env": "dev",
     "date": yesterday.isoformat(), "time": "03:00", "repeat": "once",
     "source": "active", "enabled": True,
     "last_run": {"at": f"{yesterday.isoformat()}T03:07:00", "succeeded": 6, "failed": 3, "ok": False}},
    {"id": "mgmt_paused", "label": "Paused run", "env": "dev",
     "date": tomorrow.isoformat(), "time": "04:00", "repeat": "daily",
     "source": "active", "enabled": False},
    {"id": "mgmt_missed", "label": "Never ran", "env": "dev",
     "date": two_days.isoformat(), "time": "05:00", "repeat": "once",
     "source": "active", "enabled": True},
]


async def dismiss(pg):
    for _ in range(4):
        if await pg.locator("div.fixed.inset-0").count() == 0:
            break
        await pg.evaluate("""() => {
            const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
            if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
        }""")
        await pg.wait_for_timeout(600)


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1376, "height": 1076})
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(2500)
        await dismiss(pg)
        await pg.wait_for_timeout(1400)

        await pg.locator("[aria-label='Open the full calendar']").first.click()
        await pg.wait_for_timeout(1400)
        modal = pg.locator("div[data-dialog-overlay]").last
        body = await modal.inner_text()

        print("1) every schedule is listed, including paused and past ones")
        # inner_text returns RENDERED text and that label is CSS-uppercased.
        chk("header counts all five", "scheduled runs (5)" in body.lower(), body[:200])
        for label in ("Upcoming run", "Ran fine", "Ran with failures", "Paused run", "Never ran"):
            chk(f"{label!r} is listed", label in body)
        chk("a paused one is marked as such", "Paused" in body)
        chk("a past one-off says it has no upcoming run", "No upcoming run" in body)

        print("\n2) each row has visible Edit and Cancel")
        chk("five Edit buttons", await modal.get_by_role("button", name="Edit").count() == 5,
            await modal.get_by_role("button", name="Edit").count())
        chk("five Cancel buttons", await modal.get_by_role("button", name="Cancel").count() == 5,
            await modal.get_by_role("button", name="Cancel").count())

        print("\n3) the calendar colours states differently")
        colours = await pg.evaluate("""() => {
            const out = {}
            for (const el of document.querySelectorAll('div.fixed.inset-0 span')) {
              const st = el.getAttribute('style') || ''
              const m = /background:\\s*([^;]+)/.exec(st)
              if (m && el.getBoundingClientRect().width <= 12) {
                out[m[1].trim()] = (out[m[1].trim()] || 0) + 1
              }
            }
            return out
        }""")
        print(f"        marker colours in use: {colours}")
        chk("more than one colour is in play", len(colours) >= 3, colours)
        chk("a success colour appears", any("--color-ok" in c for c in colours), colours)
        chk("a failure colour appears", any("--color-err" in c for c in colours), colours)
        chk("a didn't-run colour appears",
            any("--color-unpublished" in c for c in colours), colours)
        # The key names the four DOTTED states. 'paused' is deliberately absent: a paused
        # schedule is never dotted on the calendar, so naming its colour would promise
        # something that never appears — it's labelled in the list below instead, which
        # the 'a paused one is marked as such' check above covers.
        chk("the key names every dotted state",
            all(t in body for t in ("upcoming", "ran, all succeeded",
                                    "ran, with failures", "no record of a run")), body[:400])
        chk("the key does not name a state it never draws",
            "paused" not in body.replace("Paused", ""), body[:400])
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "sched_states.png"),
                            clip={"x": 330, "y": 60, "width": 700, "height": 640})

        print("\n4) per-row Cancel asks first, then removes just that one")
        await modal.get_by_role("button", name="Cancel").first.click()
        await pg.wait_for_timeout(400)
        chk("it asks 'Sure?' rather than deleting immediately",
            "Sure?" in (await modal.inner_text()))
        await modal.get_by_role("button", name="No").first.click()
        await pg.wait_for_timeout(400)
        chk("'No' keeps it", len(json.load(open(SCHED, encoding="utf-8"))) == 5)
        await modal.get_by_role("button", name="Cancel").first.click()
        await pg.wait_for_timeout(300)
        await modal.get_by_role("button", name="Yes").first.click()
        await pg.wait_for_timeout(900)
        left = json.load(open(SCHED, encoding="utf-8"))
        chk("'Yes' removes exactly one", len(left) == 4, len(left))

        print("\n5) Clear all confirms, then empties the list AND the Windows tasks")
        # Register real tasks so removal is observable. Dates are forced into the FUTURE:
        # most of these fixtures are deliberately in the past (they carry run history), and
        # a past one-off is now refused registration on purpose — back when Windows' catch-up
        # setting was on, registering one made it fire the instant it was created, which
        # started a real nine-model run on the user's machine out of nowhere. What this
        # section actually needs is tasks that exist so Clear all can be seen removing
        # them, not tasks with any particular date.
        #
        # AND IT OPTS IN BY NAME. Registering a real Windows task is blocked by default under
        # OTOY_NO_TASK_SYNC, which the sweep sets for every child — that block exists because
        # an endpoint suite quietly registered one per sweep until sixty-nine had piled up in
        # the owner's Task Scheduler, every one of them scheduled to fire. This is the single
        # caller that genuinely means it: the thing under test is whether Clear all removes
        # real tasks, and there is nothing to remove otherwise. The opt-in is deliberately
        # narrower than the block, and the `finally` at the bottom of this file takes every
        # one of them back out again.
        #
        # Only the full sweep runs this suite — it drives a browser — so `--fast` reported
        # green for the whole day this was broken. That is what a deferred suite costs.
        import datetime as _d
        _future = (_d.date.today() + _d.timedelta(days=30)).isoformat()
        _prev_allow = os.environ.get("OTOY_ALLOW_TASK_REGISTER")
        os.environ["OTOY_ALLOW_TASK_REGISTER"] = "1"
        try:
            for s in left:
                st.register({**s, "date": _future, "repeat": s.get("repeat") or "once"})
        finally:
            if _prev_allow is None:
                os.environ.pop("OTOY_ALLOW_TASK_REGISTER", None)
            else:
                os.environ["OTOY_ALLOW_TASK_REGISTER"] = _prev_allow
        registered = [i for i in st.list_registered() if i.startswith("mgmt_")]
        chk("tasks registered for the test", len(registered) >= 1, registered)

        await modal.get_by_text("Clear all").first.click()
        await pg.wait_for_timeout(700)
        confirm = pg.locator("div[data-dialog-overlay]").last
        ctext = await confirm.inner_text()
        chk("the confirmation names the count", "4 scheduled runs" in ctext, ctext[:200])
        chk("it says the Windows side is removed too", "Windows" in ctext, ctext[:300])
        await confirm.get_by_role("button", name="Keep them").click()
        await pg.wait_for_timeout(600)
        chk("'Keep them' changes nothing", len(json.load(open(SCHED, encoding="utf-8"))) == 4)

        await pg.locator("div[data-dialog-overlay]").last.get_by_text("Clear all").first.click()
        await pg.wait_for_timeout(600)
        await pg.locator("div[data-dialog-overlay]").last \
            .get_by_role("button", name="Clear all").click()
        await pg.wait_for_timeout(1600)
        chk("the list is empty", json.load(open(SCHED, encoding="utf-8")) == [],
            json.load(open(SCHED, encoding="utf-8")))
        still = [i for i in st.list_registered() if i.startswith("mgmt_")]
        chk("no Windows tasks left behind", not still, still)
        await b.close()


json.dump(SEED, open(SCHED, "w", encoding="utf-8"), indent=2)
threading.Thread(target=server.run, daemon=True).start()
time.sleep(2.5)
try:
    asyncio.run(run())
finally:
    for i in IDS:
        st.remove(i)
    for f in (PREFS, SCHED):
        if os.path.exists(f):
            os.remove(f)
    print("\n  cleaned up (test tasks removed, isolated files deleted)")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
