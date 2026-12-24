"""Typing a date into the picker, in whatever format comes naturally.

07/30/2026, 7/30/26, 7-30-2026, 2026-07-30, "Jul 30 2026" — all should land on the same
day and show in the app's own format.
"""
import asyncio, json, os, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import server  # noqa: E402
# server_state is where the path lives now, and it is the ONLY place: two modules read it,
# so rebinding one module's copy would leave the other pointed at the real run log — which
# is the shape of a test that passes while asserting against live data.
import server_state

PORT = 8787
PREFS = os.path.join(SCRATCH, "ui_prefs_dt.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
SCHED = os.path.join(SCRATCH, "sch_dt.json")
json.dump([], open(SCHED, "w", encoding="utf-8"))
server_state._UI_PREFS = PREFS
# BOTH NAMES. server.py re-imports _SCHEDULES, so patching server's copy alone used to
# be enough — nothing in server_state read it back. The schedules lock does now (it
# resolves the path on every acquire, so a test's isolated copy is what gets guarded),
# which means server_state's binding is live and this suite would otherwise lock and
# read the user's REAL schedules.json. test_structural_budget catches exactly this.
server_state._SCHEDULES = server._SCHEDULES = SCHED
# NO FINISHED RUN IN THIS SANDBOX, so no completion popup can arrive mid-test.
#
# THE FLAKE THIS REMOVES, and it was not the test's fault. The app throws a "Perfect Run!" popup
# whenever run_log.json holds a finished run — and it does that on a status POLL, not on a click,
# so it can appear at any moment. These two suites open the schedule form and then work inside it
# for half a minute; the popup landing in that window either swallowed a click or covered the
# field being read, and it landed on some runs and not others. Six formats through the loop one
# run, none the next.
#
# Dismissing it harder was the wrong answer, tried first: the popup is not a stale dialog to be
# cleared, it is the app correctly reporting a run that really did finish. The suite just should
# not be running against a machine that has one. It has its own empty run log now, the same way it
# already has its own prefs and schedules.
RUNLOG = os.path.join(SCRATCH, "run_log_date.json")
json.dump({}, open(RUNLOG, "w", encoding="utf-8"))
server_state._RUN_LOG = RUNLOG

server.PORT = PORT

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False

PANEL = 'div[role="dialog"][aria-label="Choose a date"]'


async def dismiss(pg):
    for _ in range(4):
        if await pg.locator("div.fixed.inset-0").count() == 0:
            break
        await pg.evaluate("""() => {
            const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
            if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
        }""")
        await pg.wait_for_timeout(600)



# OPENING THE FORM IS NOT ONE CLICK, and treating it as one is why these two suites were flaky.
#
# A fresh profile greets you with the welcome modal AND, whenever run_log.json holds a finished
# run, the completion popup. `dismiss` clears what is on screen when it runs — but the completion
# popup is driven by a status poll, so it can arrive AFTER the dismissal and land on top of the
# schedule form, or swallow the click that was meant to open it. Nothing about that is
# deterministic, which is exactly how it presented: six formats through the loop one run, none the
# next.
#
# So: clear whatever is up, click, and then WAIT FOR THE FORM ITSELF. If something else got there
# first, clear it and try once more. The retry is bounded on purpose — a form that will not open
# twice is a real failure and should be reported as one.
SCHEDULE_FORM = 'div[role="dialog"]:has-text("Schedule a Run")'


async def open_schedule(pg):
    for attempt in range(2):
        await dismiss(pg)
        await pg.locator("[aria-label='Schedule a new run']").first.click()
        try:
            await pg.locator(SCHEDULE_FORM).wait_for(state="visible", timeout=6000)
            return
        except Exception:
            if attempt:
                raise

async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1376, "height": 1076})
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(2400)
        await dismiss(pg)
        await pg.wait_for_timeout(800)
        await open_schedule(pg)

        date_btn = pg.locator("button[aria-haspopup='dialog']").nth(0)

        async def type_date(text):
            # WAIT FOR THE PANEL, NOT FOR 350ms. This slept a fixed 350ms after opening and again
            # after Enter, and the loop below opens and closes the picker eleven times. Six got
            # through and the seventh timed out — not because anything about the seventh date is
            # different, but because a fixed sleep that is usually long enough eventually is not,
            # and once one round starts early every round after it is out of step.
            #
            # Waiting on the panel's own appearance and disappearance makes each round independent
            # of how long the last one took. It is also faster: no round waits longer than it needs.
            await date_btn.click()
            await pg.locator(PANEL).wait_for(state="visible", timeout=8000)
            box = pg.locator(f"{PANEL} input[aria-label='Type a date']")
            await box.fill(text)
            await box.press("Enter")
            await pg.locator(PANEL).wait_for(state="hidden", timeout=8000)
            return await date_btn.inner_text()

        # Every one of these is the same day, written differently.
        for text in ("07/30/2026", "7/30/26", "7-30-2026", "7.30.2026",
                     "2026-07-30", "Jul 30 2026", "July 30, 2026", "30 July 2026",
                     "20260730", "073026"):
            shown = await type_date(text)
            chk(f"{text!r} → Jul 30, 2026", "Jul 30, 2026" in shown, shown)

        # A different day, to prove it isn't just sticking.
        shown = await type_date("12/25/2026")
        chk("'12/25/2026' → Dec 25, 2026", "Dec 25, 2026" in shown, shown)

        # And the calendar grid follows the typed date, not just the button label.
        await date_btn.click()
        await pg.wait_for_timeout(400)
        month = await pg.locator(f"{PANEL}").inner_text()
        chk("the calendar jumped to that month", "December 2026" in month, month[:80])
        sel = await pg.locator(f"{PANEL} button[aria-current='date']").inner_text()
        chk("and highlights that day", sel.strip() == "25", sel)

        # Nonsense is flagged, and the real value survives.
        box = pg.locator(f"{PANEL} input[aria-label='Type a date']")
        await box.fill("2/30/2026")
        await pg.wait_for_timeout(200)
        cls = await box.get_attribute("class")
        chk("an impossible date is flagged", "border-err" in (cls or ""), cls)
        await box.press("Escape")
        await pg.wait_for_timeout(250)
        chk("the real date is kept", "Dec 25, 2026" in await date_btn.inner_text(),
            await date_btn.inner_text())

        os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "date_typing.png"))
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, SCHED):
        if os.path.exists(f):
            os.remove(f)
    print("\n  cleaned up")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
