"""All THREE cascades behave identically — the queue, the Add-Models pills, and Catalog.

The user's requirement: "I want all of them to act just like each other." There are three places
this animation happens, and they had drifted apart in ways that changed how it reads:

  * the stagger stopped after 40 items for the pills but 200 for both card grids
  * the pills animated only their leading 40 items; the card grids animated every single one,
    so a card at position 65 drifted in ~3.8s after the first while a pill at 65 arrived with
    the 40th

This reads the delay the browser resolved for each item in each of the three places and requires
them to agree exactly.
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

PORT = 8809
PREFS = os.path.join(SCRATCH, "ui_prefs_parity.json")
CATALOG = os.path.join(SCRATCH, "models_parity.json")
prefs = json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8"))
prefs["animationsEnabled"] = True
json.dump(prefs, open(PREFS, "w", encoding="utf-8"))
data = json.load(open(env_cfg.models_file_path(), encoding="utf-8"))
models = [m for m in data.get("models", []) if not m.get("hidden")]
for i, m in enumerate(models):
    m["active"] = i < 70          # 70 queue cards, so the cap is actually exercised
data["models"] = models
json.dump(data, open(CATALOG, "w", encoding="utf-8"))
env_cfg.models_file_path = lambda *a, **k: CATALOG
server_state._UI_PREFS = PREFS
server.PORT = PORT

# THE VIEWPORT IS PART OF WHAT THIS TESTS, and for a long time it was the one size where the
# cascade's worst bug could not appear. Both suites ran at 1600x1000, where about fifty cards fit
# on screen — inside the first mount chunk, so a boundary at card 48 is always below the fold. The
# owner reported a hole in the grid three times from a 4K screen while these ran green.
#
# 4K, then, because that is where the app is used and where the cards outnumber the first chunk.
VIEWPORT = {"width": 3840, "height": 2160}

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False

# For every animated item: its position and the delay the browser resolved.
READ = """(sel) => [...document.querySelectorAll(sel)].map(el => {
  const cs = getComputedStyle(el)
  return {
    idx: parseInt(cs.getPropertyValue('--stagger-index') || '-1', 10),
    delay: Math.round(parseFloat(cs.animationDelay) * 1000),
    dur: Math.round(parseFloat(cs.animationDuration) * 1000),
    name: cs.animationName,
  }
}).filter(x => x.idx >= 0)"""


def profile(items):
    """position -> delay, plus the duration used, so two places can be compared directly."""
    return ({i["idx"]: i["delay"] for i in items},
            sorted({i["dur"] for i in items}),
            sorted({i["name"] for i in items}))


async def read_cascade(pg, sel, timeout_s=8.0):
    """Read a cascade while it is actually running.

    These animation classes are TRANSIENT — every one of the three places drops them
    the moment its entrance finishes. So a fixed sleep has to land inside a window it
    cannot see: too early and the items do not exist yet, too late and the class is
    already gone. Both read as zero items, which is exactly the intermittent
    "(55, 0, 0)" this test used to fail with on a busy machine — two of the three
    reads missing their window while the third caught it.

    Polling removes the guess. Keep the fullest snapshot seen, and stop once the count
    has stopped growing, so the read lands inside the window wherever the window falls.
    """
    best, stable = [], 0
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        items = await pg.evaluate(READ, sel)
        if len(items) > len(best):
            best, stable = items, 0
        elif best:
            stable += 1
            if stable >= 3:            # settled — waiting longer cannot improve on it
                break
        await pg.wait_for_timeout(60)
    return best


async def dismiss(pg):
    for _ in range(5):
        if await pg.locator("div.fixed.inset-0").count() == 0:
            break
        await pg.evaluate("""() => {
            const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
            if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
        }""")
        await pg.wait_for_timeout(600)





# Robust tab switch: the label is CSS-transformed and a plain locator click has timed out here.
# Wait for it, then click by coordinates — the same approach the automation itself uses on this
# site, for the same reason (some synthetic clicks are swallowed).
async def go_catalog(page):
    import re as _re
    for _ in range(3):
        loc = page.locator("button, a").filter(has_text=_re.compile("catalog", _re.I))
        try:
            await loc.first.wait_for(state="visible", timeout=8000)
            box = await loc.first.bounding_box()
            if box:
                await page.mouse.click(box["x"] + box["width"] / 2,
                                       box["y"] + box["height"] / 2)
                # Only long enough for the click to register. Settling is left to
                # read_cascade — sitting here for a second could itself overshoot the
                # entrance animation this test exists to measure.
                await page.wait_for_timeout(150)
                return True
        except Exception:
            pass
        await page.wait_for_timeout(700)
    return False


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport=VIEWPORT)
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(2600)
        await dismiss(pg)
        # The queue DROPS its class the moment its entrance finishes, so reload and start
        # reading straight away — otherwise there is nothing left to measure.
        await pg.reload()
        queue = await read_cascade(pg, '.animate-card-in')
        # The reload brings the startup overlay BACK, and it sits over everything clicked
        # from here on. It could not be dismissed any earlier than this without missing the
        # queue's entrance above, which is why this is here and not beside the first
        # dismiss. Leaving it out was the actual cause of the intermittent failure — not
        # the animation timing it looked like — and it got worse, not better, once the read
        # above stopped sleeping for a fixed second and started clicking sooner.
        await dismiss(pg)
        # 2. The Add-Models pills.
        opened = False
        try:
            await pg.get_by_text("Add Models to Queue", exact=False).first.click()
            opened = True
        except Exception:
            pass
        # Say so rather than reporting an empty cascade: a panel that never opened and a
        # cascade that genuinely has no items look the same from the numbers alone.
        chk("the Add-Models panel opened", opened)
        pills = await read_cascade(pg, '.animate-chip-in')
        # 3. Catalog.
        # The nav labels are CSS-transformed, so match the accessible name loosely.
        chk("switched to Catalog", await go_catalog(pg))
        store = await read_cascade(pg, '.animate-card-in')

        shared = await pg.evaluate("""() => {
            const cs = getComputedStyle(document.documentElement)
            return {step: cs.getPropertyValue('--cascade-step').trim(),
                    rise: cs.getPropertyValue('--cascade-rise').trim(),
                    cap: cs.getPropertyValue('--cascade-cap').trim()}
        }""")
        print(f"  shared values: step {shared['step']}, rise {shared['rise']}, "
              f"cap {shared['cap']} items")
        print(f"  animated items found — queue {len(queue)}, pills {len(pills)}, "
              f"catalog {len(store)}")

        chk("all three places have animated items",
            len(queue) > 5 and len(pills) > 5 and len(store) > 5,
            (len(queue), len(pills), len(store)))

        qd, qdur, qname = profile(queue)
        pd, pdur, pname = profile(pills)
        sd, sdur, sname = profile(store)

        print("\n1) the same rise duration everywhere")
        chk("one duration in all three", qdur == pdur == sdur == [450], (qdur, pdur, sdur))

        print("\n2) the same delay for the same position")
        common = sorted(set(qd) & set(pd) & set(sd))
        chk("the three lists overlap in position", len(common) >= 5, len(common))
        bad = [(i, qd[i], pd[i], sd[i]) for i in common if not (qd[i] == pd[i] == sd[i])]
        chk("every shared position has an identical delay", not bad, bad[:5])
        if common:
            sample = common[:6] + common[-3:]
            print("     position -> delay (queue / pills / catalog)")
            for i in sample:
                print(f"       {i:3d} -> {qd[i]:5d} / {pd[i]:5d} / {sd[i]:5d} ms")

        print("\n3) the stagger stops at the same place in all three")
        cap = int(shared["cap"])
        for label, d in (("queue", qd), ("pills", pd), ("catalog", sd)):
            past = [v for i, v in d.items() if i >= cap]
            chk(f"{label}: everything past {cap} shares one delay",
                len(set(past)) <= 1, sorted(set(past))[:4])
            inside = {i: v for i, v in d.items() if i < cap}
            # The step is sized to the window now (see useCascadeCap), so the invariant is
            # "position x the SHARED step", not a fixed 58ms. 58 is only its upper bound.
            step_ms = round(float(shared["step"].replace("ms", "")))
            wrong = [(i, v) for i, v in inside.items() if v != i * step_ms]
            chk(f"{label}: delay is position x the shared {step_ms}ms step", not wrong, wrong[:3])

        print("\n4) the sweep never runs longer than the cap allows")
        # Items past the cap still animate — they just all share the capped delay (checked in 3),
        # so the whole sweep can never last longer than cap x step however many items there are.
        # That ceiling is the property worth pinning, not the absence of the class.
        ceiling = cap * step_ms
        for label, d in (("queue", qd), ("pills", pd), ("catalog", sd)):
            longest = max(d.values()) if d else 0
            chk(f"{label}: the last item waits no longer than {ceiling:.0f}ms",
                longest <= ceiling + 1, longest)
        await b.close()


threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, CATALOG):
        if os.path.exists(f):
            os.remove(f)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
