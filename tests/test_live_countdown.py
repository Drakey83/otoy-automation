"""The calendar's countdown keeps up with the clock instead of freezing when opened.

The reported symptom: a run due at 11:15 AM still read "in 8 min" at 12:16 PM, because
the full calendar captured the time once when it opened and never looked again.

Uses Playwright's clock emulation to move the page's own clock forward, so this proves
the behaviour in seconds rather than waiting real minutes.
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

PORT = 8781
PREFS = os.path.join(SCRATCH, "ui_prefs_tick.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
SCHED = os.path.join(SCRATCH, "sch_tick.json")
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

# Pin the page's clock so the assertions are exact. 10:00 today, run due at 10:45.
FAKE_NOW = dt.datetime.combine(dt.date.today(), dt.time(10, 0, 0))
SEED = [{"id": "tick_soon", "label": "Ticking run", "env": "dev",
         "date": dt.date.today().isoformat(), "time": "10:45", "repeat": "once",
         "source": "active", "enabled": True}]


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
        # Install slightly BEFORE the target, then pause exactly on it: the clock can
        # only ever be moved forward.
        await pg.clock.install(time=FAKE_NOW - dt.timedelta(minutes=1))
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.clock.pause_at(FAKE_NOW)
        await pg.wait_for_timeout(400)
        await pg.clock.run_for(3000)          # let the app boot under the fake clock
        await dismiss(pg)
        await pg.clock.run_for(2000)

        async def row_text():
            modal = pg.locator("div[data-dialog-overlay]").last
            return await modal.inner_text()

        await pg.locator("[aria-label='Open the full calendar']").first.click()
        await pg.clock.run_for(1500)
        opened = await row_text()
        print(f"        at 10:00 the calendar reads: in 45 min -> {'in 45 min' in opened}")
        chk("opens with the right countdown", "in 45 min" in opened, opened[:300])

        # 40 minutes pass with the calendar sitting open — the exact situation that
        # left "in 8 min" on screen an hour after the run was due.
        await pg.clock.fast_forward("40:00")
        await pg.clock.run_for(20_000)
        later = await row_text()
        chk("the countdown followed the clock (in 5 min)", "in 5 min" in later, later[:300])
        chk("it is NOT still showing the countdown from when it opened",
            "in 45 min" not in later, later[:300])

        # Past the due time: a one-off with no occurrence left moves to 'No upcoming run'.
        await pg.clock.fast_forward("10:00")
        await pg.clock.run_for(20_000)
        past = await row_text()
        chk("once the time passes it stops claiming a countdown",
            "in 5 min" not in past and "No upcoming run" in past, past[:300])

        os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "countdown_after.png"),
                            clip={"x": 330, "y": 60, "width": 700, "height": 700})
        await b.close()


json.dump(SEED, open(SCHED, "w", encoding="utf-8"), indent=2)
threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for _id in [s["id"] for s in SEED]:
        st.remove(_id)
    for f in (PREFS, SCHED):
        if os.path.exists(f):
            os.remove(f)
    print("\n  cleaned up")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
