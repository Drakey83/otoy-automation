"""Scrolling the grid never leaves a hole where a card should be.

REPORTED as "why am i randomly missing a card", and then pinned down by the owner: "the missing
card happened when scrolling up and down." That second sentence is the whole diagnosis.

BOTH GRIDS WINDOW — they have to, a full queue is every model in the catalogue — so a card
scrolled out of view is REMOVED from the page, and scrolling back MOUNTS IT AGAIN. A fresh mount
played the entrance cascade, and that animation starts at opacity 0 with `both` fill, so the card
is genuinely invisible while it runs: up to 450ms once the grid has revealed, and up to 2.3
seconds before that, since the delay is the card's index times 58ms capped at forty. Scrolling
therefore blanked whatever it brought back, every single time, and the card "popped back in" a
moment later exactly as described.

NOT THE RETIRED BY-POSITION CAP that CLAUDE.md rule 3 forbids, and the distinction matters. That
one asked "is this card's index past a limit" and left the rest with no animation, so the grid
filled from the bottom up with a hole at the top. This asks the grid, once, whether its arrival
sweep has already happened. Every card is treated identically at every moment; what changed is
time, not position.

MEASURED BY ACTUALLY SCROLLING. The interesting quantity is what is on screen mid-scroll, which
no amount of reading the source can tell you — the source has looked correct throughout.
"""

import asyncio
import io
import os
import re
import sys
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


print("1. THE GRID STOPS REPLAYING ITS ARRIVAL")

# Both grids, because both window and both had it. A fix to one is half a fix.
dash = io.open(os.path.join(BASE, "frontend", "src", "pages", "Dashboard.tsx"),
               encoding="utf-8").read()
store = io.open(os.path.join(BASE, "frontend", "src", "pages", "Catalog.tsx"),
                encoding="utf-8").read()
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()

# THE SAME PROPERTY, THE NEW MECHANISM. The flag was a useRef, which died with the mount —
# and App.tsx remounts the page on every tab switch, so it reset and the grid became "never
# swept" again. It is a page-lifetime latch now (useArrivalSweep), read as `hasRevealed`.
chk("the queue grid stops animating once it has revealed",
    "animate={!hasRevealed}" in dash,
    "a card the window scrolls back into view replays the entrance, which starts at opacity 0 — "
    "that is the hole")
chk("  and the catalogue grid does too",
    "!hasRevealed" in store,
    "the same grid, the same remount, the same blank card")
chk("  and the card starts settled when it is told not to animate",
    "useState(!animate)" in card,
    "the flag is passed and ignored, so nothing changes")

# AND THE FIRST SWEEP IS STILL THERE. Removing the cascade entirely would pass every check above
# and quietly delete a deliberate piece of the interface.
chk("  but the first arrival still cascades",
    "animate-card-in" in card and "hasRevealed ? 0 : thisIndex" in dash,
    "the entrance animation is gone altogether rather than being played once")

print("2. AND IN A RUNNING APP, SCROLLING LEAVES NOTHING BLANK")
try:
    urllib.request.urlopen("http://127.0.0.1:8765/api/status", timeout=3).read()
    up = True
except Exception:
    up = False


def _served():
    try:
        html = urllib.request.urlopen("http://127.0.0.1:8765/_ui/index.html", timeout=5).read()
        m = re.search(rb"assets/(index-[A-Za-z0-9_-]+\.js)", html)
        return m.group(1).decode() if m else None
    except Exception:
        return None


def _built():
    try:
        html = io.open(os.path.join(BASE, "_ui", "index.html"), encoding="utf-8").read()
        m = re.search(r"assets/(index-[A-Za-z0-9_-]+\.js)", html)
        return m.group(1) if m else None
    except OSError:
        return None


served, built = (_served(), _built()) if up else (None, None)
if up and served and built and served != built:
    print("   SECTION SKIPPED: the running app serves an older build (%s, this repo builds %s) — "
          "close it and deploy to measure the current one" % (served, built))
elif not up:
    print("   SECTION SKIPPED: no app running on 8765 — the scroll check needs one")
else:
    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            try:
                pg = await b.new_page(viewport={"width": 1700, "height": 1000})
                await pg.goto("http://127.0.0.1:8765/_ui/index.html",
                              wait_until="domcontentloaded")
                await pg.wait_for_timeout(5000)

                # SCROLL AWAY AND BACK, then look immediately. Waiting first would let any
                # animation finish and report a clean grid whatever the truth — the complaint is
                # about what is on screen DURING the scrolling.
                blank = await pg.evaluate("""async () => {
                    const grid = [...document.querySelectorAll('div')].filter(d => {
                        const cs = getComputedStyle(d)
                        return cs.overflowY !== 'visible'
                               && d.scrollHeight > d.clientHeight + 20
                               && d.querySelector('[data-name]')
                    }).pop()
                    if (!grid) return {noGrid: true}
                    const worst = {count: 0, sample: null, cards: 0}
                    const look = () => {
                        const cards = [...document.querySelectorAll('[data-name]')]
                        worst.cards = Math.max(worst.cards, cards.length)
                        const faint = cards.filter(c =>
                            parseFloat(getComputedStyle(c).opacity) < 0.35)
                        if (faint.length > worst.count) {
                            worst.count = faint.length
                            worst.sample = faint[0].dataset.name
                        }
                    }
                    for (const to of [1200, 2400, 600, 0, 1800, 0]) {
                        grid.scrollTop = to
                        for (let i = 0; i < 6; i++) {
                            await new Promise(r => requestAnimationFrame(r))
                            look()
                        }
                        await new Promise(r => setTimeout(r, 120))
                        look()
                    }
                    return worst
                }""")
                if blank.get("noGrid"):
                    print("   SECTION SKIPPED: no scrolling card grid on screen")
                    return
                if blank["cards"] < 8:
                    print("   SECTION SKIPPED: only %d cards — too few to window"
                          % blank["cards"])
                    return
                chk("no card goes invisible while scrolling (%d cards watched)" % blank["cards"],
                    blank["count"] == 0,
                    "%d card(s) were at under a third opacity mid-scroll, e.g. %r — that is the "
                    "hole in the grid, and it is the entrance animation replaying on a card the "
                    "window just brought back" % (blank["count"], blank["sample"]))
            finally:
                await b.close()

    asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
