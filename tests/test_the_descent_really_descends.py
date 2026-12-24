"""The picker browses deep enough to reach past its own newest results.

THE BIAS THIS EXISTS FOR. Seventy per cent of platform picks are delivered by clicking the
picker window (the owner's choice: "a regular customer would click on the website file they
wanted"), and that window is an infinite loader. The descent used to be
`random.randint(0, 10)` page-loads, which against ~15,855 generations reaches roughly the
newest few hundred — and during a run the newest items are THAT RUN'S OWN OUTPUT. So one
model's result sat near the top of the grid for every model after it, and the same picture
came back again and again: "Still not seeing enough randomness when it comes to upload
selection."

Deepened on the owner's decision of 31 August, knowingly trading run time for reach.

AND THE JAVASCRIPT IS DRIVEN, NOT GREPPED. The two programs the descent runs were three
copies of one panel-finding preamble and are now one shared constant spliced into each — a
splice that produces invalid JavaScript would leave the descent silently doing nothing, which
looks exactly like the bug it was written to fix. So both are evaluated in a real browser
against a real scroller here.
"""
import asyncio
import io
import os
import random
import statistics
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_platform_picks as U                                            # noqa: E402

print("THE DEPTH REACHES PAST THE NEWEST FEW HUNDRED, AND MOSTLY GOES MOST OF THE WAY")
rnd = random.Random(20260831)
depths = [int(U._DESCENT_MAX_STEPS * (rnd.random() ** 0.5)) for _ in range(20000)]
mean = statistics.mean(depths)
chk(f"the ceiling is well past the old ten ({U._DESCENT_MAX_STEPS})", U._DESCENT_MAX_STEPS >= 30)
chk(f"  and the average browse is far deeper than the old five ({mean:.1f})", mean >= 20,
    "a uniform draw would average half the ceiling and leave the top over-sampled")
chk("  with most browses reaching at least half way",
    sum(1 for d in depths if d >= U._DESCENT_MAX_STEPS // 2) / len(depths) > 0.6)
chk("  and a shallow browse still possible (a human does not always scroll)", min(depths) == 0)

print("\nBUT ONE PICK CAN NEVER RUN AWAY WITH THE RUN")
chk("there is a wall-clock budget", isinstance(U._DESCENT_BUDGET_S, (int, float)))
chk(f"  and it is seconds, not minutes ({U._DESCENT_BUDGET_S}s)", 0 < U._DESCENT_BUDGET_S <= 30)
_src = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
chk("  and the loop actually reads the clock", "_time.monotonic() > _until" in _src)
chk("  and still stops the moment the list stops growing",
    "break          # the list stopped growing" in _src,
    "the end of the library must cost nothing, however high the ceiling is")

print("\nAND THE TWO PROGRAMS THE DESCENT RUNS ARE REAL JAVASCRIPT")
# The panel-finding preamble is spliced in from one shared constant. A splice that produced
# invalid JS would throw on first use and the descent would quietly never scroll.
chk("the shared panel finder is spliced into both",
    "let panel" in U._DIALOG_SCROLL_TO_BOTTOM_JS and "let panel" in U._DIALOG_LIST_GREW_JS)
chk("  and no marker was left unexpanded",
    "_FIND_THE_PANEL_JS" not in U._DIALOG_SCROLL_TO_BOTTOM_JS
    and "VIS_DECL" not in U._DIALOG_SCROLL_TO_BOTTOM_JS,
    "an unexpanded marker reaches the browser as a syntax error")

PANEL = """
<!doctype html><html><body>
  <div role="dialog" style="width:600px;height:300px">
    <div role="tab">Generated Media</div>
    <div id="scroller" style="height:240px;overflow-y:auto">
      <div id="inner" style="height:3000px"></div>
    </div>
  </div>
</body></html>
"""


async def drive():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(PANEL)

        before = await page.evaluate("() => document.getElementById('scroller').scrollTop")
        height = await page.evaluate(U._DIALOG_SCROLL_TO_BOTTOM_JS)
        after = await page.evaluate("() => document.getElementById('scroller').scrollTop")
        chk("scroll-to-bottom runs and returns a height", isinstance(height, (int, float))
            and height > 0, repr(height))
        chk("  and it really moved the scroller", after > before, f"{before} -> {after}")

        # ...and the growth check answers honestly both ways, which is what ends the descent.
        same = await page.evaluate(U._DIALOG_LIST_GREW_JS, height)
        chk("no growth reads as no growth", not same,
            "a descent that always thinks it grew burns its whole budget on every pick")
        await page.evaluate("() => { document.getElementById('inner').style.height = '9000px'; }")
        grew = await page.evaluate(U._DIALOG_LIST_GREW_JS, height)
        chk("  and real growth reads as growth", bool(grew),
            "a descent that never thinks it grew stops after one step — the original bug")

        # THE POLLS READ THE STAMP, NOT THE TREE (B45). Every poll of the descent used to walk
        # every descendant of the panel — with a style read for each one that overflows — for
        # the same answer the step had just found: 4.2 walks a step on a fast stand-in loader,
        # up to nine on the site's grid. The step stamps the scroller it chose; a poll asks that
        # element and walks nothing. Counted on the real programs, on a real page.
        await page.evaluate("""() => {
            window.__walks = 0;
            const q = Element.prototype.querySelectorAll;
            Element.prototype.querySelectorAll = function (s) {
                if (s === '*') window.__walks++;
                return q.call(this, s);
            };
        }""")
        await page.evaluate(U._DIALOG_SCROLL_TO_BOTTOM_JS)
        stamped = await page.evaluate(
            "() => (document.querySelector('[data-otoy-scroller]') || {}).id || null")
        chk("the step stamps the scroller it chose", stamped == "scroller", repr(stamped))
        walked = await page.evaluate("() => window.__walks")
        chk(f"  having walked the panel once itself ({walked})", walked == 1, walked)
        for _ in range(3):
            await page.evaluate(U._DIALOG_LIST_GREW_JS, height)
        chk("  and three polls after it walk the tree not once",
            await page.evaluate("() => window.__walks") == walked,
            "a poll that walks is the cost this pin exists to hold at zero")
        await page.evaluate(
            "() => document.querySelector('[data-otoy-scroller]').removeAttribute('data-otoy-scroller')")
        still = await page.evaluate(U._DIALOG_LIST_GREW_JS, height)
        chk("  while a poll with no stamp to read walks once and still answers",
            bool(still) and await page.evaluate("() => window.__walks") == walked + 1,
            "a rebuilt list has no stamp; the poll must fall back to the walk, not to silence")
        await browser.close()


asyncio.run(drive())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
