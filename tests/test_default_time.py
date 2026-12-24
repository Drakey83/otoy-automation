"""A brand-new schedule defaults to 1:00 AM, in the deployed UI the app actually loads."""
import asyncio, json, os, sys, threading, time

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

PORT = 8791
PREFS = os.path.join(SCRATCH, "ui_prefs_dflt.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
SCHED = os.path.join(SCRATCH, "sch_dflt.json")
json.dump([], open(SCHED, "w", encoding="utf-8"))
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


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1376, "height": 1076})
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(2400)
        for _ in range(4):
            if await pg.locator("div.fixed.inset-0").count() == 0:
                break
            await pg.evaluate("""() => {
                const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
                if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
            }""")
            await pg.wait_for_timeout(600)
        await pg.wait_for_timeout(700)

        await pg.locator("[aria-label='Schedule a new run']").first.click()
        await pg.wait_for_timeout(900)
        shown = await pg.locator("button[aria-haspopup='dialog']").nth(1).inner_text()
        print(f"        the TIME field reads: {shown.strip()!r}")
        chk("a new schedule defaults to 1:00 AM", "1:00 AM" in shown, shown)
        chk("and no longer to 2:00 AM", "2:00 AM" not in shown, shown)

        # The wheel should agree with the field.
        await pg.locator("button[aria-haspopup='dialog']").nth(1).click()
        await pg.wait_for_timeout(500)
        sel = await pg.evaluate("""() => {
          const ws = document.querySelectorAll('div[role="dialog"][aria-label="Choose a time"] [role=listbox]')
          return [...ws].map(w => w.querySelector('[aria-selected=true]')?.textContent)
        }""")
        chk("the wheels show 1 / 00 / AM", sel == ["1", "00", "AM"], sel)

        os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "default_1am.png"))
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, SCHED):
        if os.path.exists(f):
            os.remove(f)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
