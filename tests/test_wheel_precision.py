"""One wheel notch moves exactly one value — no sticking, no skipping three.

Reported: the wheels "either get stuck on a number or skip like 3 numbers, you can't hone
into exactly what you want to select". Cause: a mouse notch reports ~100px of scroll, which
is 3.5 rows at 28px, and mandatory snapping then dragged it back to a row already passed.

Driven with real wheel events at real deltas (Chromium sends 100 per notch on Windows;
trackpads send small streams), plus arrow keys and clicks.
"""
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

PORT = 8789
PREFS = os.path.join(SCRATCH, "ui_prefs_wp.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
SCHED = os.path.join(SCRATCH, "sch_wp.json")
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

PANEL = 'div[role="dialog"][aria-label="Choose a time"]'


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
        await pg.wait_for_timeout(2400)
        await dismiss(pg)
        await pg.wait_for_timeout(800)
        await pg.locator("[aria-label='Schedule a new run']").first.click()
        await pg.wait_for_timeout(700)

        time_btn = pg.locator("button[aria-haspopup='dialog']").nth(1)
        await time_btn.click()
        await pg.wait_for_timeout(400)

        async def set_time(text):
            box = pg.locator(f"{PANEL} input[aria-label='Type a time']")
            await box.fill(text)
            await box.press("Enter")
            await pg.wait_for_timeout(300)
            await time_btn.click()
            await pg.wait_for_timeout(400)

        async def selected():
            return await pg.evaluate(f"""() => {{
              const ws = document.querySelectorAll('{PANEL} [role=listbox]')
              return [...ws].map(w => w.querySelector('[aria-selected=true]')?.textContent)
            }}""")

        async def notch(n, delta=100.0, gap=260):
            """`n` real wheel notches over the minute column, one at a time."""
            for _ in range(abs(n)):
                await pg.evaluate(f"""() => {{
                  const w = document.querySelectorAll('{PANEL} [role=listbox]')[1]
                  w.dispatchEvent(new WheelEvent('wheel', {{
                    deltaY: {delta if n > 0 else -delta}, deltaMode: 0,
                    bubbles: true, cancelable: true }}))
                }}""")
                await pg.wait_for_timeout(gap)

        print("1) one mouse notch = one minute (was skipping ~3)")
        await set_time("2:30 am")
        chk("starting at 30", (await selected())[1] == "30", await selected())
        await notch(1)
        got = (await selected())[1]
        chk("one notch down → 31", got == "31", got)
        await notch(-1)
        got = (await selected())[1]
        chk("one notch back up → 30", got == "30", got)

        print("\n2) three notches move three, and land exactly")
        await notch(3)
        got = (await selected())[1]
        chk("30 → 33", got == "33", got)

        print("\n3) a fast spin doesn't drop notches")
        await set_time("2:30 am")
        await notch(8, gap=30)
        await pg.wait_for_timeout(700)
        got = (await selected())[1]
        chk("eight quick notches → 38", got == "38", got)

        print("\n4) it can't be pulled past the ends")
        await set_time("2:59 am")
        await notch(4, gap=120)
        await pg.wait_for_timeout(500)
        got = (await selected())[1]
        chk("stops at 59, no wrap-around", got == "59", got)
        await set_time("2:00 am")
        await notch(-4, gap=120)
        await pg.wait_for_timeout(500)
        got = (await selected())[1]
        chk("stops at 00", got == "00", got)

        print("\n5) a trackpad's small deltas need a deliberate push, not a twitch")
        await set_time("2:30 am")
        await notch(1, delta=6.0, gap=120)          # a twitch
        got = (await selected())[1]
        chk("a 6px twitch changes nothing", got == "30", got)
        await notch(4, delta=6.0, gap=120)          # 24px total — a real push
        await pg.wait_for_timeout(400)
        got = (await selected())[1]
        chk("24px of travel moves exactly one", got == "31", got)

        print("\n6) arrow keys step one at a time")
        await set_time("2:30 am")
        await pg.evaluate(f"""() => document.querySelectorAll('{PANEL} [role=listbox]')[1].focus()""")
        for _ in range(3):
            await pg.keyboard.press("ArrowDown")
            await pg.wait_for_timeout(200)
        got = (await selected())[1]
        chk("three presses → 33", got == "33", got)
        await pg.keyboard.press("ArrowUp")
        await pg.wait_for_timeout(250)
        got = (await selected())[1]
        chk("and back up → 32", got == "32", got)

        print("\n7) clicking a visible row still jumps straight to it")
        await pg.locator(f"{PANEL} [role=listbox]").nth(1).locator(
            "[role=option]", has_text="34").first.click()
        await pg.wait_for_timeout(500)
        got = (await selected())[1]
        chk("clicked 34", got == "34", got)

        print("\n8) the wheel doesn't scroll the dialog behind it")
        before = await pg.evaluate("""() => {
          const d = [...document.querySelectorAll('div.fixed.inset-0')].find(x => x.scrollHeight > x.clientHeight)
          return d ? d.scrollTop : 0 }""")
        await notch(3, gap=120)
        after = await pg.evaluate("""() => {
          const d = [...document.querySelectorAll('div.fixed.inset-0')].find(x => x.scrollHeight > x.clientHeight)
          return d ? d.scrollTop : 0 }""")
        chk("the page behind stayed put", before == after, (before, after))

        os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "wheel_precise.png"))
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
