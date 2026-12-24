"""The queue grid can be scrolled to its last card.

REPORTED: "I can't scroll to the very bottom of my queue, the scroll bar won't let me — it goes
down but then pops back up."

THE CAUSE, measured in the running app rather than reasoned about. Queue cards came in two content
heights, 97px and 107px, and a grid row stretches to its tallest card — so rows were 122px or
132px depending on what happened to land in them. The windower that decides which rows are worth
building reserves space as `rows x ONE measured row height`, because rows in a card grid are
supposed to be uniform. With two heights in play the reserved total disagreed with the real one,
and the disagreement CHANGED as the window moved: asking for the bottom landed past where the
content actually ended, so the browser clamped the scroll back up.

Measured before the fix: 49 cards at 122px and 21 at 132px, and scrollHeight moving from 2431 to
2391 during a single scroll to the end. A height that changes underneath a scroll is the whole
mechanism.

WHY THE FIX IS UNIFORM CARDS rather than cleverer arithmetic. The windower's assumption is the
right one for a card grid — it is what makes the scrollbar correct from the first frame, which is
the objection that sank windowing here once before. Making the assumption TRUE is cheaper and more
honest than teaching it to cope with rows of unknown height, and it fixes the ragged look that was
separately complained about.

THIS MEASURES A RENDERED GRID. The interesting quantity is where the scroll actually lands, which
no amount of reading the stylesheet can tell you.
"""

import io
import os
import re
import sys
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


print("1. THE CARD RESERVES ONE HEIGHT")
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()
card = re.sub(r"/\*.*?\*/", "", card, flags=re.S)
chk("the queue card asks for the shared height", "min-h-qcard" in card,
    "without it a card sizes to its own content, rows stretch to their tallest card, and the "
    "windower's uniform-row arithmetic stops matching what is on screen")

css = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()
chk("  and that height is a named token", "--height-qcard:" in css,
    "the height went back to a raw literal, which nobody can find and nothing explains")

# AND IT IS BIG ENOUGH FOR THE TALLEST CARD. Reserving less than the content needs puts the
# variation straight back — the taller cards would overflow their reservation and stretch the row
# again, which is the original bug with an extra step.
m = re.search(r"--height-qcard:\s*(\d+)px", css)
if m:
    chk("  and it is at least as tall as the tallest card (%spx)" % m.group(1),
        int(m.group(1)) >= 132,
        "the tallest queue card measured 132px; reserving less lets it stretch its row again")

print("1b. AND BOTH SPACERS STAY IN THE GRID, EVEN AT ZERO HEIGHT")

# THE SECOND WAY THE SAME SYMPTOM CAME BACK, found by the measurement below and worth naming
# here because the rendered check needs a running app and this one does not.
#
# Each spacer is a full-width grid row, so it costs a row GAP as well as its own height. The
# bottom one was rendered only while its height was above zero — so at the very end of the
# scroll it disappeared and took a 10px gap with it, the grid got 10px shorter at exactly the
# moment the scroll arrived, and the browser clamped the position back up. Measured: 3291px
# everywhere else, 3281px at the end. The top spacer was already unconditional; this is the
# same rule applied to its twin.
for _page, _tag in (("Dashboard.tsx", "queueWin.padBottom"), ("Catalog.tsx", "win.padBottom")):
    _src = io.open(os.path.join(BASE, "frontend", "src", "pages", _page), encoding="utf-8").read()
    _src = re.sub(r"\{/\*[\s\S]*?\*/\}", "", _src)
    chk("%s keeps its bottom spacer" % _page, (_tag + " > 0") not in _src,
        "the spacer is dropped once it reaches zero height, which removes a row gap and makes "
        "the grid shrink underneath a scroll that has just reached the end")

print("2. IN A RUNNING APP, EVERY ROW IS THE SAME HEIGHT AND THE BOTTOM IS REACHABLE")
try:
    urllib.request.urlopen("http://127.0.0.1:8765/api/status", timeout=3).read()
    up = True
except Exception:
    up = False

# AND IT HAS TO BE RUNNING THIS BUILD. The app serves the INSTALLED interface, which is only
# refreshed by a deploy — and a deploy needs the app closed. So a running app is routinely a few
# minutes behind the repo, and measuring it would report a fixed defect as still broken. Comparing
# the served bundle with the built one is exact: same filename means same build, because vite
# hashes the contents into the name.
def _served_bundle():
    try:
        html = urllib.request.urlopen('http://127.0.0.1:8765/_ui/index.html', timeout=5).read()
        m2 = re.search(rb'assets/(index-[A-Za-z0-9_-]+\.js)', html)
        return m2.group(1).decode() if m2 else None
    except Exception:
        return None


def _built_bundle():
    try:
        html = io.open(os.path.join(BASE, '_ui', 'index.html'), encoding='utf-8').read()
        m2 = re.search(r'assets/(index-[A-Za-z0-9_-]+\.js)', html)
        return m2.group(1) if m2 else None
    except OSError:
        return None


_served, _built = (_served_bundle(), _built_bundle()) if up else (None, None)
if up and _served and _built and _served != _built:
    up = False
    print('   SECTION SKIPPED: the running app is serving an older build '
          '(%s, this repo builds %s) — close it and deploy to measure the current one'
          % (_served, _built))
elif not up:
    print("   SECTION SKIPPED: no app running on 8765 — the rendered check needs one")
else:
    import asyncio

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            try:
                pg = await b.new_page(viewport={"width": 1700, "height": 1000})
                await pg.goto("http://127.0.0.1:8765/_ui/index.html",
                              wait_until="domcontentloaded")
                await pg.wait_for_timeout(4000)
                m = await pg.evaluate("""() => {
                    const cards = [...document.querySelectorAll('[data-name]')];
                    if (cards.length < 8) return {few: cards.length};
                    const hs = {};
                    for (const c of cards) {
                        const h = Math.round(c.getBoundingClientRect().height);
                        hs[h] = (hs[h] || 0) + 1;
                    }
                    return {heights: hs, cards: cards.length};
                }""")
                if m.get("few") is not None:
                    print(f"   SECTION SKIPPED: only {m['few']} cards queued — too few to scroll")
                    return
                heights = sorted(int(h) for h in m["heights"])
                chk(f"every card is the same height ({heights[0]}px x {m['cards']})",
                    len(heights) == 1,
                    f"heights on screen: {m['heights']} — a grid row stretches to its tallest "
                    f"card, so two card heights means two row heights")

                # THE SCROLL ITSELF. Ask for the very bottom, wait, and ask again: a height that
                # shrinks underneath the scroll is what throws the position back up.
                s = await pg.evaluate("""async () => {
                    const g = [...document.querySelectorAll('div')].filter(d => {
                        const cs = getComputedStyle(d);
                        return cs.overflowY !== 'visible'
                               && d.scrollHeight > d.clientHeight + 20
                               && d.querySelector('[data-name]');
                    }).pop();
                    if (!g) return null;
                    const before = g.scrollHeight;
                    g.scrollTop = g.scrollHeight;
                    await new Promise(r => setTimeout(r, 800));
                    const landed = g.scrollTop;
                    await new Promise(r => setTimeout(r, 800));
                    return {before, after: g.scrollHeight, landed, settled: g.scrollTop,
                            max: g.scrollHeight - g.clientHeight};
                }""")
                if not s:
                    print("   SECTION SKIPPED: no scrolling grid found")
                    return
                chk(f"the grid's height does not change during a scroll "
                    f"({s['before']} -> {s['after']})", s["before"] == s["after"],
                    "the content got shorter while scrolling, so the browser clamps the position "
                    "back — this is the pop-back exactly")
                chk("the scroll stays where it landed",
                    abs(s["settled"] - s["landed"]) <= 1,
                    f"it landed at {s['landed']} and settled at {s['settled']}")
                chk("and the bottom is actually reachable",
                    abs(s["settled"] - s["max"]) <= 2,
                    f"the furthest it will go is {s['settled']} of a possible {s['max']}")
            finally:
                await b.close()

    asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
