"""Every cascade runs at the pills' pace, and no cascade happens with animations off.

Reads the browser's own computed animation values, so it checks what actually runs rather
than what the stylesheet appears to say.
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

PORT = 8793
PREFS = os.path.join(SCRATCH, "ui_prefs_casc.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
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

# Every element carrying a staggered entrance, with the value the browser resolved.
PROBE = """() => {
  const out = {}
  for (const cls of ['animate-card-in', 'animate-chip-in']) {
    const els = [...document.querySelectorAll('.' + cls)]
    out[cls] = els.slice(0, 12).map(el => {
      const cs = getComputedStyle(el)
      return {
        name: cs.animationName,
        dur: cs.animationDuration,
        delay: cs.animationDelay,
        idx: cs.getPropertyValue('--stagger-index').trim(),
        opacity: cs.opacity,
      }
    })
    out[cls + '_count'] = els.length
  }
  out.step = getComputedStyle(document.documentElement).getPropertyValue('--cascade-step').trim()
  out.rise = getComputedStyle(document.documentElement).getPropertyValue('--cascade-rise').trim()
  return out
}"""


async def dismiss(pg):
    for _ in range(4):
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
                await page.wait_for_timeout(1200)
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
        await pg.wait_for_timeout(2500)
        await dismiss(pg)
        await pg.wait_for_timeout(900)

        # Open the Add-Models panel so the chips (the pills) are on the page too.
        try:
            await pg.get_by_text("Add Models to Queue", exact=False).first.click()
            await pg.wait_for_timeout(1200)
        except Exception:
            pass
        chip_probe = await pg.evaluate(PROBE)

        # Queue cards DROP the entrance class the moment it finishes, so they have to be
        # caught just after a load rather than seconds later.
        await pg.reload()
        await pg.wait_for_timeout(500)

        print("1) animations ON — one tempo for every cascade")
        # The cards hold the entrance class only while the cascade is playing, so poll for them
        # rather than betting on one fixed wait (the sweep is window-sized now, so its length
        # varies with the viewport).
        st = await pg.evaluate(PROBE)
        for _ in range(14):
            if st["animate-card-in_count"] > 0:
                break
            await pg.wait_for_timeout(120)
            st = await pg.evaluate(PROBE)
        st["animate-chip-in"] = chip_probe["animate-chip-in"]
        st["animate-chip-in_count"] = chip_probe["animate-chip-in_count"]
        print(f"        shared tempo: step={st['step']} rise={st['rise']}")
        # Sized to the window by useCascadeCap; 58ms is the upper bound, not a constant.
        step_ms = float(st["step"].replace("ms", ""))
        chk(f"the shared step is set and no slower than 58ms ({st['step']})",
            0 < step_ms <= 58, st["step"])
        chk("the shared rise is the pills' 0.45s",
            st["rise"] in ("0.45s", ".45s"), st["rise"])

        cards, chips = st["animate-card-in"], st["animate-chip-in"]
        chk("cards are on the page", st["animate-card-in_count"] > 0, st["animate-card-in_count"])
        chk("chips (the pills) are on the page", st["animate-chip-in_count"] > 0,
            st["animate-chip-in_count"])

        for label, group in (("card", cards), ("chip", chips)):
            if not group:
                continue
            durs = {g["dur"] for g in group}
            chk(f"every {label} rises over the same 0.45s", durs == {"0.45s"}, durs)
            # (computed animation-duration is always normalised to "0.45s" by the browser,
            #  even where the stylesheet stores it as ".45s")
            # The delay must be the index times the shared step.
            bad = [g for g in group
                   if g["idx"].isdigit()
                   and abs(float(g["delay"].rstrip('s')) * 1000 - int(g["idx"]) * step_ms) > 1.5]
            chk(f"every {label}'s delay is its position x {step_ms:g}ms", not bad,
                [(g['idx'], g['delay']) for g in bad][:4])

        if cards and chips:
            chk("cards and chips now share the same pace",
                cards[0]["dur"] == chips[0]["dur"], (cards[0]["dur"], chips[0]["dur"]))

        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "cascade_on.png"))

        print("\n2) animations OFF — no cascade at all, and nothing left invisible")
        await pg.evaluate("""() => {
            localStorage.setItem('otoy-animations', 'off')
            document.documentElement.setAttribute('data-no-anim', 'true')
        }""")
        await pg.wait_for_timeout(500)
        off = await pg.evaluate(PROBE)
        for label, group in (("card", off["animate-card-in"]), ("chip", off["animate-chip-in"])):
            if not group:
                continue
            chk(f"no {label} entrance animation runs",
                all(g["name"] == "none" for g in group),
                {g["name"] for g in group})
            chk(f"no {label} is delayed",
                all(g["delay"] in ("0s", "0ms") for g in group),
                {g["delay"] for g in group})
            chk(f"every {label} is fully visible (not stranded transparent)",
                all(g["opacity"] == "1" for g in group),
                {g["opacity"] for g in group})

        # And on a fresh load with the toggle already off, still nothing.
        await pg.reload()
        await pg.wait_for_timeout(2200)
        await dismiss(pg)
        await pg.wait_for_timeout(700)
        fresh = await pg.evaluate(PROBE)
        grp = fresh["animate-card-in"]
        chk("still no cascade after a fresh load with it turned off",
            bool(grp) and all(g["name"] == "none" for g in grp),
            {g["name"] for g in grp} if grp else "no cards found")
        chk("and everything is visible", bool(grp) and all(g["opacity"] == "1" for g in grp),
            {g["opacity"] for g in grp} if grp else "-")
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "cascade_off.png"))
        await b.close()


os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    if os.path.exists(PREFS):
        os.remove(PREFS)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
