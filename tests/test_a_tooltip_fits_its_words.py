"""A tooltip bubble is as tall as the words inside it.

REPORTED WITH A SCREENSHOT: the second line of a category pill's explanation hanging out through
the bottom of its bubble.

IT WAS A SPECIFICITY BUG, not a layout one, which is why reading the stylesheet did not find it.
The base bubble rule is `:where(...)[data-tip]:not([data-tip=""])::after` — `:where()` adds
nothing, but two attribute selectors make it (0,2,0). The flip-downward variant was
`.hover-tip--below::after`, a single class at (0,1,0). So the base rule won, its
`bottom: calc(100% + 7px)` stayed, and the variant's `top: calc(100% + 7px)` was added on top:
BOTH offsets live at once.

An absolutely positioned box with both offsets set and `height: auto` is STRETCHED to its
containing block instead of sized to its content. The containing block is one row of pills, so
the bubble came out 16px tall — under a single 16.5px line — and any tip long enough to wrap
spilled out of the bottom. Measured before the fix: `inset: 32px 970px 32px 0px`.

THIS MEASURES THE RENDERED BOX, NOT THE CSS. A source check would have read `bottom: auto` sitting
right there in the file and concluded it applied — which is exactly the mistake that let this
ship. The only honest test renders a tip long enough to wrap and asks how tall the box came out.
"""

import asyncio
import glob
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


sheets = sorted(glob.glob(os.path.join("_ui", "assets", "*.css")))
if not sheets:
    print("SUITE SKIPPED: no built stylesheet on this machine — run build.bat")
    sys.exit(0)
CSS = io.open(sheets[0], encoding="utf-8").read()

# Long enough to wrap at the bubble's own max-width, which is the whole point — a tip that fits on
# one line cannot show this bug, and the shipped tips are mostly two lines.
LONG = "Text to Video &mdash; describe something in words, get a video clip."

# Every placement a wrapping tip can land in. `--below` is the one that broke; the others are here
# so the next variant somebody adds cannot repeat it quietly somewhere else.
CASES = [
    ("pill, flipped below", "hover-tip hover-tip--row hover-tip--below"),
    ("pill, default above", "hover-tip"),
    ("info tip, below", "info-tip info-tip--below"),
    ("info tip, default", "info-tip"),
]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for label, classes in CASES:
                pg = await b.new_page(viewport={"width": 1000, "height": 500})
                await pg.set_content(
                    '<!doctype html><html data-theme="dark"><head><style>' + CSS
                    + '</style></head><body style="padding:120px 40px">'
                    + '<div class="tip-row flex flex-wrap gap-1">'
                    + '<button id="t" data-tip="' + LONG + '" class="' + classes
                    + ' rounded-control border px-2 py-1 text-ui-2xs">T2V</button>'
                    + '</div></body></html>')
                await pg.hover("#t")
                await pg.wait_for_timeout(250)
                m = await pg.evaluate(
                    '() => { const cs = getComputedStyle(document.getElementById("t"), "::after");'
                    ' return {h: parseFloat(cs.height), lh: parseFloat(cs.lineHeight),'
                    ' pt: parseFloat(cs.paddingTop), pb: parseFloat(cs.paddingBottom),'
                    ' top: cs.top, bottom: cs.bottom, w: parseFloat(cs.width)}; }')
                h, lh, top, bot = m["h"], m["lh"], m["top"], m["bottom"]
                # THE CONTENT BOX, not the border box. `height` is border-box here, so the padding
                # would be counted as text and a one-line bubble would read as nearly two lines —
                # which is precisely the margin this check has to be able to see.
                text_h = h - m["pt"] - m["pb"]
                lines = (text_h / lh) if lh else 0.0
                chk("%s: the bubble holds %.1f lines of a tip that wraps to two"
                    % (label, lines), lines >= 1.9,
                    "the box has room for %.1f line(s), so the rest of the text spills out of it. "
                    "Measured top=%s bottom=%s — both being live is what stretches it"
                    % (lines, top, bot))
                # WHY THE OFFSETS ARE NOT ASSERTED HERE, having tried: getComputedStyle RESOLVES an
                # `auto` offset to the used number once the box is laid out, so top and bottom both
                # come back as pixels whether the CSS said `auto` or not. A check on that reads as
                # precise and is measuring nothing. The height above is the honest question.
                # AND IT IS STILL NARROW ENOUGH TO WRAP AT ALL. Letting the bubble grow to the full
                # sentence would make every assertion above pass while producing a 330px tip
                # hanging off the side of a 228px sidebar — the reason the max-width exists.
                chk("  and stays within its own max width", m["w"] <= 240,
                    "the bubble is %.0fpx wide; it is meant to wrap rather than run off the edge"
                    % m["w"])
                await pg.close()
        finally:
            await b.close()


asyncio.run(main())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
